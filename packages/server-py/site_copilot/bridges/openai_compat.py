"""OpenAI-compatible Chat Completions SSE bridge with Function Calling -> ToolBridge & server-only credentials."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

import httpx

from ..models import AgentEvent, ModelSettings, PageContext, ToolSpec
from ..security import (
    BridgeTimeoutError,
    BridgeUnavailableError,
    ToolExecutionError,
    sanitize_history_for_model,
)
from .base import AgentBridge, BridgeTurnRequest

_VALID_FINISH_REASONS = frozenset({"stop", "tool_calls", "length", "function_call"})


def _tool_to_openai_function(spec: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.parameters,
        },
    }


def _parse_suggestions_json(text: str) -> list[str]:
    source = text.strip()
    if not source.startswith("["):
        start, end = source.find("["), source.rfind("]")
        if start < 0 or end <= start:
            return []
        source = source[start : end + 1]
    try:
        items = json.loads(source)
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    cleaned: list[str] = []
    for item in items:
        if isinstance(item, str):
            val = item.strip()
            if 2 <= len(val) <= 80 and val not in cleaned:
                cleaned.append(val)
            if len(cleaned) == 3:
                break
    return cleaned


async def _await_or_stop(awaitable: Any, stop_event: asyncio.Event) -> tuple[bool, Any]:
    """Await a coroutine while racing against stop_event so abort cancels immediately."""
    if stop_event.is_set():
        task = asyncio.ensure_future(awaitable)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True, None
    main_task = asyncio.ensure_future(awaitable)
    stop_task = asyncio.create_task(stop_event.wait())
    try:
        done, pending = await asyncio.wait(
            {main_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            main_task.cancel()
            await asyncio.gather(main_task, return_exceptions=True)
            return True, None
        stop_task.cancel()
        await asyncio.gather(stop_task, return_exceptions=True)
        return False, main_task.result()
    except BaseException:
        main_task.cancel()
        stop_task.cancel()
        await asyncio.gather(main_task, stop_task, return_exceptions=True)
        raise


class OpenAICompatibleBridge(AgentBridge):
    """Server-side OpenAI Chat Completions SSE bridge. Never exposes API keys to clients."""

    name = "openai-compat"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "gpt-4o-mini",
        provider: str = "openai-compat",
        timeout_seconds: float = 60.0,
        max_tool_rounds: int = 4,
    ) -> None:
        super().__init__()
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._provider = provider
        self._timeout = float(timeout_seconds)
        self._max_tool_rounds = max(1, int(max_tool_rounds))
        self._active_stops: dict[tuple[str, str], asyncio.Event] = {}

    async def catalog(self) -> dict[str, Any]:
        # Never expose api_key or internal base_url!
        default_model = {
            "id": self._model,
            "name": self._model,
            "provider": self._provider,
            "reasoning": False,
            "input": ["text"],
            "thinkingLevels": ["off"],
        }
        return {
            "models": [default_model],
            "default_model": default_model,
            "default_thinking": "off",
            "levels": ["off"],
        }

    async def abort(self, conversation_id: str, turn_id: str) -> None:
        ev = self._active_stops.get((conversation_id, turn_id))
        if ev is not None:
            ev.set()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _build_messages(self, req: BridgeTurnRequest) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": req.system_prompt}]
        messages.extend(sanitize_history_for_model(req.history, max_messages=10))
        messages.append({"role": "user", "content": req.message})
        return messages

    async def _stream_completion(
        self,
        client: httpx.AsyncClient,
        payload: dict[str, Any],
        stop_event: asyncio.Event,
    ) -> AsyncIterator[tuple[str, Any]]:
        """Yield ('delta', text) or ('tool_calls', list) or ('stopped', None) from OpenAI SSE."""
        url = f"{self._base_url}/chat/completions"
        tool_call_acc: dict[int, dict[str, Any]] = {}
        saw_done = False
        finish_reason: str | None = None
        current_event = "message"

        request = client.build_request("POST", url, headers=self._headers(), json=payload)
        response: httpx.Response | None = None
        try:
            stopped, resp_obj = await _await_or_stop(client.send(request, stream=True), stop_event)
            if stopped:
                yield ("stopped", None)
                return
            response = resp_obj
            if response.status_code >= 400:
                raise BridgeUnavailableError(f"Upstream HTTP {response.status_code}")

            line_iter = response.aiter_lines().__aiter__()
            while True:
                try:
                    stopped, line = await _await_or_stop(line_iter.__anext__(), stop_event)
                except StopAsyncIteration:
                    break
                if stopped:
                    yield ("stopped", None)
                    return
                if not line:
                    current_event = "message"
                    continue
                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    current_event = line[6:].strip().lower() or "message"
                    continue
                if not line.startswith("data:"):
                    # Some OpenAI-compatible gateways return raw JSON error body with HTTP 200
                    stripped = line.strip()
                    if stripped.startswith("{"):
                        try:
                            obj = json.loads(stripped)
                        except ValueError:
                            obj = None
                        if isinstance(obj, dict) and obj.get("error"):
                            raise BridgeUnavailableError("Upstream returned inline error payload")
                    continue

                if current_event == "error":
                    raise BridgeUnavailableError("Upstream emitted explicit SSE error event")

                raw = line[5:].strip()
                if raw == "[DONE]":
                    saw_done = True
                    break
                try:
                    chunk = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(chunk, dict) and chunk.get("error"):
                    raise BridgeUnavailableError("Upstream emitted in-stream error object")

                choices = chunk.get("choices") or []
                if not choices:
                    continue
                choice0 = choices[0]
                if choice0.get("finish_reason"):
                    finish_reason = str(choice0["finish_reason"])
                delta = choice0.get("delta") or {}
                text = delta.get("content")
                if isinstance(text, str) and text:
                    yield ("delta", text)
                for tc in delta.get("tool_calls") or []:
                    idx = int(tc.get("index", 0))
                    slot = tool_call_acc.setdefault(
                        idx,
                        {
                            "id": tc.get("id") or f"call_{idx}",
                            "name": "",
                            "arguments": "",
                            "has_arguments": False,
                        },
                    )
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += fn["name"]
                    arg_chunk = fn.get("arguments")
                    if isinstance(arg_chunk, str) and arg_chunk != "":
                        slot["has_arguments"] = True
                        slot["arguments"] += arg_chunk
        except httpx.TimeoutException as exc:
            raise BridgeTimeoutError("Upstream request timed out") from exc
        except httpx.HTTPError as exc:
            raise BridgeUnavailableError("Upstream network error") from exc
        finally:
            if response is not None:
                await response.aclose()

        if stop_event.is_set():
            yield ("stopped", None)
            return

        # Strict stream-termination check: reject truncated EOF without [DONE] or valid finish_reason
        if not saw_done and finish_reason not in _VALID_FINISH_REASONS:
            raise BridgeUnavailableError("Upstream stream ended prematurely without completion marker")

        if finish_reason:
            yield ("finish_reason", finish_reason)

        if tool_call_acc:
            ordered = [tool_call_acc[k] for k in sorted(tool_call_acc)]
            yield ("tool_calls", ordered)

    async def stream(self, req: BridgeTurnRequest) -> AsyncIterator[AgentEvent]:
        self.ensure_active()
        key = (req.conversation_id, req.turn_id)
        self._active_stops[key] = req.stop_event
        model_id = req.settings.model or self._model
        messages = self._build_messages(req)
        tools_payload = [_tool_to_openai_function(spec) for spec in req.decision.allowed_tools]
        allowed_names = {spec.name for spec in req.decision.allowed_tools}
        specs_by_name = {spec.name: spec for spec in req.decision.allowed_tools}

        accumulated_text = ""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(self._timeout)) as client:
                for _round in range(self._max_tool_rounds):
                    if req.stop_event.is_set():
                        yield AgentEvent("stopped", {"reason": "user_aborted"})
                        return

                    payload: dict[str, Any] = {
                        "model": model_id,
                        "messages": messages,
                        "stream": True,
                    }
                    if tools_payload:
                        payload["tools"] = tools_payload

                    pending_calls: list[dict[str, Any]] = []
                    round_text = ""
                    round_finish_reason: str | None = None
                    async for kind, value in self._stream_completion(client, payload, req.stop_event):
                        if kind == "stopped":
                            yield AgentEvent("stopped", {"reason": "user_aborted"})
                            return
                        if kind == "delta":
                            round_text += value
                            accumulated_text += value
                            yield AgentEvent("delta", {"text": value})
                        elif kind == "finish_reason":
                            round_finish_reason = value
                        elif kind == "tool_calls":
                            pending_calls = value

                    if not pending_calls:
                        if req.decision.state == "guide" and req.decision.guide_card:
                            yield AgentEvent("ui", req.decision.guide_card)
                        yield AgentEvent(
                            "done",
                            {
                                "text": accumulated_text,
                                "model": model_id,
                                "provider": self._provider,
                                "stop_reason": round_finish_reason or "stop",
                            },
                        )
                        return

                    messages.append(
                        {
                            "role": "assistant",
                            "content": round_text or None,
                            "tool_calls": [
                                {
                                    "id": tc["id"],
                                    "type": "function",
                                    "function": {"name": tc["name"], "arguments": tc["arguments"]},
                                }
                                for tc in pending_calls
                            ],
                        }
                    )

                    awaiting_confirm = False
                    for tc in pending_calls:
                        tool_name = tc["name"]
                        spec = specs_by_name.get(tool_name)
                        label = spec.display_label if spec else tool_name
                        raw_args = tc.get("arguments")
                        # Explicitly require a valid JSON object string (e.g. "{}" or '{"k":"v"}').
                        # Missing or empty "" arguments are treated as an incomplete tool call, never {}.
                        if not tc.get("has_arguments") or not isinstance(raw_args, str) or not raw_args.strip():
                            yield AgentEvent("tool", {"name": tool_name, "label": label, "status": "error"})
                            raise ToolExecutionError("Model omitted or sent empty tool arguments")
                        try:
                            parsed_args = json.loads(raw_args)
                        except ValueError as exc:
                            yield AgentEvent("tool", {"name": tool_name, "label": label, "status": "error"})
                            raise ToolExecutionError("Invalid JSON tool arguments from model") from exc
                        if not isinstance(parsed_args, dict):
                            yield AgentEvent("tool", {"name": tool_name, "label": label, "status": "error"})
                            raise ToolExecutionError("Non-object tool arguments from model")
                        args = parsed_args

                        yield AgentEvent("tool", {"name": tool_name, "label": label, "status": "running"})
                        result = await req.tool_bridge.invoke(
                            tool_name,
                            args,
                            principal=req.principal,
                            conversation_id=req.conversation_id,
                            allowed_tools=allowed_names,
                            allow_confirmation_challenge=True,
                            matched_skills=req.decision.matched_skills,
                        )
                        if result.status == "needs_confirmation" and result.confirm_card:
                            awaiting_confirm = True
                            yield AgentEvent(
                                "tool",
                                {"name": tool_name, "label": label, "status": "awaiting_confirmation"},
                            )
                            yield AgentEvent("ui", result.confirm_card)
                            note = f"Confirmation required before executing **{label}**."
                            accumulated_text += ("\n\n" if accumulated_text else "") + note
                            yield AgentEvent("delta", {"text": note})
                            break

                        yield AgentEvent("tool", {"name": tool_name, "label": label, "status": "done"})
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": result.output_text,
                            }
                        )

                    if awaiting_confirm:
                        yield AgentEvent(
                            "done",
                            {
                                "text": accumulated_text,
                                "model": model_id,
                                "provider": self._provider,
                                "stop_reason": "awaiting_confirmation",
                            },
                        )
                        return

                yield AgentEvent(
                    "done",
                    {
                        "text": accumulated_text,
                        "model": model_id,
                        "provider": self._provider,
                        "stop_reason": "max_rounds",
                    },
                )
        finally:
            self._active_stops.pop(key, None)

    async def predict(
        self,
        *,
        history: list[dict[str, Any]],
        page: PageContext | None,
        draft: str,
        settings: ModelSettings,
    ) -> list[str]:
        self.ensure_active()
        model_id = settings.model or self._model
        # Defense-in-depth: strictly strip UI cards, confirmation tokens, and tool payloads
        safe_history = sanitize_history_for_model(history, max_messages=4, max_chars_per_message=1200)
        prompt_payload = json.dumps(
            {
                "history": safe_history,
                "draft": draft[:500],
                "page": {"route": page.route, "title": page.title} if page else None,
            },
            ensure_ascii=False,
        )
        payload = {
            "model": model_id,
            "stream": False,
            "messages": [
                {
                    "role": "system",
                    "content": "Predict 3 concise follow-up user prompts as a raw JSON array of strings only.",
                },
                {"role": "user", "content": prompt_payload},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(min(self._timeout, 25.0))) as client:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
                if response.status_code >= 400:
                    return []
                body = response.json()
                text = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
                return _parse_suggestions_json(text)
        except Exception:
            return []
