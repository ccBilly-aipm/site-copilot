"""One-line FastAPI adapter exposing the site-copilot HTTP + SSE API."""
from __future__ import annotations

import asyncio
from contextlib import aclosing
import inspect
import json
import re
import time
from typing import Any, Awaitable, Callable
import uuid

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .bridges.base import AgentBridge, BridgeTurnRequest
from .models import ModelSettings, Principal, validate_page_context
from .router import Router, build_system_prompt
from .security import (
    ConcurrencyGuard,
    CopilotError,
    PermissionDeniedError,
    ValidationError,
    build_redacted_trace,
    redact_error,
    sanitize_history_for_model,
    validate_origin_and_csrf,
)
from .stores import ConversationStore, MemoryConversationStore
from .tool_bridge import ToolBridge

PrincipalResolver = Callable[[Request], Awaitable[Principal] | Principal]
CsrfValidator = Callable[[str | None], bool]

_TURN_ID_RE = re.compile(r"^[a-fA-F0-9_-]{8,64}$")


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")


async def _resolve_principal(request: Request, resolver: PrincipalResolver | None) -> Principal:
    if resolver is None:
        return Principal(id="anonymous", roles=("viewer",), scopes=frozenset({"site:read"}))
    result = resolver(request)
    if inspect.isawaitable(result):
        result = await result
    if not isinstance(result, Principal):
        raise PermissionDeniedError("Invalid principal resolved")
    return result


async def _read_json(request: Request, max_bytes: int = 64 * 1024) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > max_bytes:
        raise ValidationError("Request payload too large")
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationError("Malformed JSON payload") from exc
    if not isinstance(parsed, dict):
        raise ValidationError("JSON body must be an object")
    return parsed


def _raise_http(exc: BaseException) -> None:
    code, msg = redact_error(exc)
    status = exc.http_status if isinstance(exc, CopilotError) else 500
    raise HTTPException(status_code=status, detail=msg, headers={"X-Copilot-Error-Code": code})


def mount_site_copilot(
    app: FastAPI,
    *,
    prefix: str = "/api/copilot",
    bridge: AgentBridge,
    router: Router,
    tool_bridge: ToolBridge,
    store: ConversationStore | None = None,
    principal_resolver: PrincipalResolver | None = None,
    concurrency_guard: ConcurrencyGuard | None = None,
    allowed_origins: set[str] | None = None,
    csrf_validator: CsrfValidator | None = None,
    enable_trace: bool = True,
    title: str = "Site Copilot",
) -> APIRouter:
    """Mount all site-copilot endpoints onto a FastAPI application in one call."""
    conv_store = store or MemoryConversationStore()
    guard = concurrency_guard or ConcurrencyGuard(max_concurrent_turns=4)
    tool_bridge.bind_skills(router.skills)
    clean_prefix = "/" + prefix.strip("/")
    api_router = APIRouter(prefix=clean_prefix, tags=["site-copilot"])

    def _sanitize_ui_for_storage(ui_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        safe: list[dict[str, Any]] = []
        for item in ui_items:
            if not isinstance(item, dict):
                continue
            cleaned = dict(item)
            if cleaned.get("type") == "confirm":
                cleaned.pop("token", None)
                cleaned["expired"] = True
            safe.append(cleaned)
        return safe

    def _check_mutating_security(request: Request) -> None:
        validate_origin_and_csrf(
            origin=request.headers.get("origin"),
            allowed_origins=allowed_origins,
            csrf_token=request.headers.get("x-csrf-token"),
            csrf_validator=csrf_validator,
        )

    @api_router.get("")
    @api_router.get("/")
    async def get_state(request: Request) -> dict[str, Any]:
        try:
            principal = await _resolve_principal(request, principal_resolver)
            catalog_data = await bridge.catalog()
            saved = conv_store.get_settings(principal.id)
            models = catalog_data.get("models") or []
            selected = next(
                (m for m in models if saved.provider and m.get("provider") == saved.provider and m.get("id") == saved.model),
                None,
            )
            current = selected or catalog_data.get("default_model") or {}
            effective = {
                "provider": current.get("provider", ""),
                "model": current.get("id", ""),
                "thinking": saved.thinking if selected else catalog_data.get("default_thinking", ""),
            }
            return {
                "name": title,
                "engine": bridge.name,
                "paused": bridge.is_paused,
                "models": models,
                "settings": effective,
                "conversations": conv_store.list_conversations(principal.id),
            }
        except Exception as exc:
            _raise_http(exc)

    @api_router.patch("/settings")
    async def patch_settings(request: Request) -> dict[str, Any]:
        try:
            _check_mutating_security(request)
            principal = await _resolve_principal(request, principal_resolver)
            body = await _read_json(request, 4096)
            provider = body.get("provider", "")
            model = body.get("model", "")
            thinking = body.get("thinking", "")
            if not all(isinstance(v, str) for v in (provider, model, thinking)):
                raise ValidationError("Invalid settings fields")
            if len(provider) > 120 or len(model) > 200 or len(thinking) > 40:
                raise ValidationError("Settings field too long")
            catalog_data = await bridge.catalog()
            models = catalog_data.get("models") or []
            if provider and model:
                matched = next(
                    (m for m in models if m.get("provider") == provider and m.get("id") == model),
                    None,
                )
                if matched is None:
                    raise ValidationError("Selected model is not available")
                saved = conv_store.save_settings(
                    principal.id, ModelSettings(provider=provider, model=model, thinking=thinking)
                )
            else:
                default_model = catalog_data.get("default_model") or {}
                saved = conv_store.save_settings(
                    principal.id,
                    ModelSettings(
                        provider=default_model.get("provider", ""),
                        model=default_model.get("id", ""),
                        thinking=catalog_data.get("default_thinking", ""),
                    ),
                )
            return {"settings": saved.to_dict()}
        except Exception as exc:
            _raise_http(exc)

    @api_router.post("/conversations")
    async def create_conversation(request: Request) -> JSONResponse:
        try:
            _check_mutating_security(request)
            principal = await _resolve_principal(request, principal_resolver)
            body = await _read_json(request, 2048)
            raw_title = body.get("title", "New Conversation")
            if not isinstance(raw_title, str) or len(raw_title) > 120:
                raise ValidationError("Invalid title")
            conv = conv_store.create_conversation(principal.id, title=raw_title.strip() or "New Conversation")
            return JSONResponse({"conversation": conv}, status_code=201)
        except Exception as exc:
            _raise_http(exc)

    @api_router.get("/conversations/{conversation_id}")
    async def get_conversation(conversation_id: str, request: Request) -> dict[str, Any]:
        try:
            principal = await _resolve_principal(request, principal_resolver)
            summary, messages = conv_store.get_conversation(principal.id, conversation_id)
            return {"conversation": summary, "messages": messages}
        except Exception as exc:
            _raise_http(exc)

    @api_router.post("/conversations/{conversation_id}/stop")
    async def stop_turn(conversation_id: str, request: Request) -> dict[str, Any]:
        try:
            _check_mutating_security(request)
            principal = await _resolve_principal(request, principal_resolver)
            conv_store.get_conversation(principal.id, conversation_id)
            body = await _read_json(request, 2048)
            turn_id = body.get("turn_id", "")
            if not isinstance(turn_id, str) or not _TURN_ID_RE.match(turn_id):
                raise ValidationError("Invalid turn_id")
            signaled = guard.signal_stop(conversation_id, turn_id)
            await bridge.abort(conversation_id, turn_id)
            return {"stopping": signaled}
        except Exception as exc:
            _raise_http(exc)

    @api_router.post("/conversations/{conversation_id}/messages")
    async def post_message(conversation_id: str, request: Request) -> StreamingResponse:
        try:
            _check_mutating_security(request)
            principal = await _resolve_principal(request, principal_resolver)
            _, history = conv_store.get_conversation(principal.id, conversation_id)
            body = await _read_json(request, 64 * 1024)
            message = body.get("message", "")
            if not isinstance(message, str) or not message.strip() or len(message) > 12000:
                raise ValidationError("Message must be between 1 and 12000 characters")
            message = message.strip()
            try:
                page = validate_page_context(body.get("page"))
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            turn_id = body.get("turn_id") or uuid.uuid4().hex
            if not isinstance(turn_id, str) or not _TURN_ID_RE.match(turn_id):
                raise ValidationError("Invalid turn_id")

            # Early concurrency check before returning 200 SSE response
            guard_cm = guard.acquire(conversation_id, turn_id)
            stop_event = await guard_cm.__aenter__()
        except Exception as exc:
            _raise_http(exc)

        t0 = time.monotonic()
        decision = router.route(message=message, page=page, principal=principal)
        route_ms = (time.monotonic() - t0) * 1000.0
        system_prompt = build_system_prompt(decision, page)
        settings = conv_store.get_settings(principal.id)

        title_candidate = re.sub(r"\s+", " ", message)[:48]
        conv_store.update_metadata(principal.id, conversation_id, title=title_candidate)
        conv_store.append_message(
            principal.id,
            conversation_id,
            {"role": "user", "content": message, "timestamp": time.time()},
        )

        server_tuple = request.scope.get("server") or ("127.0.0.1", 8000)
        loopback_base = f"http://127.0.0.1:{server_tuple[1]}{clean_prefix}"

        trace = (
            build_redacted_trace(
                bridge_name=bridge.name,
                route_state=decision.state,
                matched_skills=[s.id for s in decision.matched_skills],
                exposed_tools=[t.name for t in decision.allowed_tools],
                pruned_tool_count=decision.pruned_tool_count,
                steps=[
                    {"stage": "route", "detail": decision.reason, "duration_ms": route_ms},
                ],
            )
            if enable_trace
            else None
        )

        async def event_stream():
            assistant_text = ""
            assistant_ui: list[dict[str, Any]] = []
            assistant_tools: list[dict[str, Any]] = []
            try:
                meta_payload: dict[str, Any] = {
                    "conversation_id": conversation_id,
                    "turn_id": turn_id,
                    "route_decision": decision.to_public_dict(),
                }
                if trace is not None:
                    meta_payload["trace"] = trace
                yield _sse("meta", meta_payload)

                req_obj = BridgeTurnRequest(
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    principal=principal,
                    message=message,
                    history=sanitize_history_for_model(history),
                    page=page,
                    decision=decision,
                    system_prompt=system_prompt,
                    settings=settings,
                    tool_bridge=tool_bridge,
                    stop_event=stop_event,
                    loopback_base_url=loopback_base,
                )
                async with aclosing(bridge.stream(req_obj)) as stream_iter:
                    async for ev in stream_iter:
                        if ev.event == "delta":
                            assistant_text += str(ev.data.get("text", ""))
                        elif ev.event == "ui":
                            assistant_ui.append(ev.data)
                        elif ev.event == "tool":
                            assistant_tools.append(ev.data)
                        elif ev.event == "done":
                            total_ms = (time.monotonic() - t0) * 1000.0
                            done_data = dict(ev.data)
                            if trace is not None:
                                final_trace = dict(trace)
                                final_trace["steps"] = [
                                    *trace["steps"],
                                    {
                                        "stage": "complete",
                                        "detail": f"stop_reason={done_data.get('stop_reason', 'stop')}",
                                        "duration_ms": round(total_ms, 2),
                                    },
                                ]
                                done_data["trace"] = final_trace
                            conv_store.update_metadata(
                                principal.id,
                                conversation_id,
                                provider=done_data.get("provider"),
                                model=done_data.get("model"),
                                thinking=done_data.get("thinking"),
                            )
                            conv_store.append_message(
                                principal.id,
                                conversation_id,
                                {
                                    "role": "assistant",
                                    "content": done_data.get("text") or assistant_text,
                                    "tools": assistant_tools,
                                    "ui": _sanitize_ui_for_storage(assistant_ui),
                                    "timestamp": time.time(),
                                },
                            )
                            yield _sse("done", done_data)
                            continue
                        yield _sse(ev.event, ev.data)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                code, safe_msg = redact_error(exc)
                yield _sse("error", {"code": code, "message": safe_msg})
            finally:
                await guard_cm.__aexit__(None, None, None)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @api_router.post("/conversations/{conversation_id}/confirm")
    async def confirm_action(conversation_id: str, request: Request) -> StreamingResponse:
        try:
            _check_mutating_security(request)
            principal = await _resolve_principal(request, principal_resolver)
            conv_store.get_conversation(principal.id, conversation_id)
            body = await _read_json(request, 8192)
            token = body.get("token")
            approve = body.get("approve")
            if not isinstance(token, str) or not isinstance(approve, bool):
                raise ValidationError("Confirmation requires token (string) and approve (boolean)")
            turn_id = uuid.uuid4().hex
            guard_cm = guard.acquire(conversation_id, turn_id)
            await guard_cm.__aenter__()
        except Exception as exc:
            _raise_http(exc)

        async def confirm_stream():
            try:
                if not approve:
                    # Consume token so it cannot be replayed after rejection
                    tool_bridge.confirmations.consume(
                        token, conversation_id=conversation_id, principal_id=principal.id
                    )
                    yield _sse("meta", {"conversation_id": conversation_id, "turn_id": turn_id})
                    msg = "Action cancelled. No changes were made."
                    yield _sse("delta", {"text": msg})
                    conv_store.append_message(
                        principal.id,
                        conversation_id,
                        {"role": "assistant", "content": msg, "timestamp": time.time()},
                    )
                    yield _sse("done", {"text": msg, "stop_reason": "cancelled"})
                    return

                yield _sse("meta", {"conversation_id": conversation_id, "turn_id": turn_id})
                spec, _result = await tool_bridge.execute_confirmed(
                    token, principal=principal, conversation_id=conversation_id
                )
                yield _sse(
                    "tool",
                    {"name": spec.name, "label": spec.display_label, "status": "done"},
                )
                # Persist and stream only a safe server-generated summary — NEVER serialize raw
                # tool JSON, sensitive parameters, tokens, or principal IDs into conversation history.
                safe_summary = f"Confirmed and completed: {spec.display_label}."
                yield _sse("delta", {"text": safe_summary})
                conv_store.append_message(
                    principal.id,
                    conversation_id,
                    {
                        "role": "assistant",
                        "content": safe_summary,
                        "tools": [{"name": spec.name, "label": spec.display_label, "status": "done"}],
                        "timestamp": time.time(),
                    },
                )
                yield _sse("done", {"text": safe_summary, "stop_reason": "confirmed"})
            except Exception as exc:
                code, safe_msg = redact_error(exc)
                yield _sse("error", {"code": code, "message": safe_msg})
            finally:
                await guard_cm.__aexit__(None, None, None)

        return StreamingResponse(
            confirm_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @api_router.post("/predict")
    async def predict(request: Request) -> dict[str, Any]:
        try:
            _check_mutating_security(request)
            principal = await _resolve_principal(request, principal_resolver)
            body = await _read_json(request, 24 * 1024)
            draft = body.get("draft", "")
            if not isinstance(draft, str) or len(draft) > 1000:
                raise ValidationError("Invalid draft")
            try:
                page = validate_page_context(body.get("page"))
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            conv_id = body.get("conversation_id") or ""
            history: list[dict[str, Any]] = []
            if conv_id:
                _, raw_history = conv_store.get_conversation(principal.id, conv_id)
                history = sanitize_history_for_model(raw_history, max_messages=6)
            suggestions = await bridge.predict(
                history=history,
                page=page,
                draft=draft.strip(),
                settings=conv_store.get_settings(principal.id),
            )
            return {"suggestions": suggestions[:3]}
        except Exception as exc:
            _raise_http(exc)

    @api_router.post("/_internal/tool-call")
    async def internal_loopback_tool_call(request: Request) -> dict[str, Any]:
        """Loopback-only endpoint invoked by PiRpcBridge's pi_extension.ts with a per-turn bridge token."""
        try:
            client_host = request.client.host if request.client else None
            token = request.headers.get("x-site-copilot-bridge-token")
            session = tool_bridge.resolve_loopback_session(token=token, client_host=client_host)
            body = await _read_json(request, 32 * 1024)
            tool_name = body.get("name")
            arguments = body.get("arguments") or {}
            if not isinstance(tool_name, str) or not isinstance(arguments, dict):
                raise ValidationError("Invalid internal tool call")
            skill_id, extra_scopes = session.tool_skill_scopes.get(tool_name, ("", ()))
            result = await tool_bridge.invoke(
                tool_name,
                arguments,
                principal=session.principal,
                conversation_id=session.conversation_id,
                allowed_tools=session.allowed_tools,
                allow_confirmation_challenge=True,
                skill_id=skill_id,
                required_scopes=extra_scopes,
            )
            return {
                "status": result.status,
                "output_text": result.output_text,
                "confirm_card": result.confirm_card,
            }
        except Exception as exc:
            _raise_http(exc)

    app.include_router(api_router)
    return api_router
