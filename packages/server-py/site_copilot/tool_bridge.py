"""Tool registry, schema validation, hard write-confirmation gate, and loopback per-turn bridge tokens."""
from __future__ import annotations

import copy
from dataclasses import dataclass
import inspect
import json
import secrets
import time
from typing import Any, Awaitable, Callable, Iterable

from .models import Principal, SkillDescriptor, ToolSpec
from .security import (
    ConfirmationError,
    ConfirmationTokenManager,
    PermissionDeniedError,
    ToolExecutionError,
    ValidationError,
)

ToolHandler = Callable[[dict[str, Any], "ToolCallContext"], Awaitable[Any] | Any]


@dataclass(frozen=True)
class ToolCallContext:
    principal: Principal
    conversation_id: str
    tool_name: str
    confirmed: bool = False


@dataclass(frozen=True)
class ToolCallResult:
    status: str  # "ok" | "needs_confirmation"
    output: Any = None
    output_text: str = ""
    confirm_card: dict[str, Any] | None = None


@dataclass
class _TurnBridgeSession:
    token: str
    conversation_id: str
    principal: Principal
    allowed_tools: frozenset[str]
    tool_skill_scopes: dict[str, tuple[str, tuple[str, ...]]]
    expires_at: float


def validate_tool_arguments(schema: dict[str, Any], arguments: Any) -> dict[str, Any]:
    """Validate tool call arguments against a JSON Schema object subset."""
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ValidationError("Tool arguments must be a JSON object")

    properties = schema.get("properties") or {}
    required = schema.get("required") or []
    additional = schema.get("additionalProperties", True)

    for key in required:
        if key not in arguments or arguments[key] is None:
            raise ValidationError(f"Missing required argument: {key}")

    if additional is False:
        unknown = set(arguments.keys()) - set(properties.keys())
        if unknown:
            raise ValidationError(f"Unexpected tool arguments: {sorted(unknown)}")

    validated: dict[str, Any] = {}
    for key, value in arguments.items():
        prop_schema = properties.get(key)
        if isinstance(prop_schema, dict):
            expected_type = prop_schema.get("type")
            if expected_type == "string":
                if not isinstance(value, str):
                    raise ValidationError(f"Argument {key} must be a string")
                max_len = prop_schema.get("maxLength", 4000)
                min_len = prop_schema.get("minLength", 0)
                if len(value) < min_len or len(value) > max_len:
                    raise ValidationError(f"Argument {key} length out of bounds")
                enum = prop_schema.get("enum")
                if enum and value not in enum:
                    raise ValidationError(f"Argument {key} not in allowed enum")
            elif expected_type == "integer":
                if not isinstance(value, int) or isinstance(value, bool):
                    raise ValidationError(f"Argument {key} must be an integer")
            elif expected_type == "number":
                if not isinstance(value, (int, float)) or isinstance(value, bool):
                    raise ValidationError(f"Argument {key} must be a number")
            elif expected_type == "boolean":
                if not isinstance(value, bool):
                    raise ValidationError(f"Argument {key} must be a boolean")
            elif expected_type == "array":
                if not isinstance(value, list) or len(value) > 100:
                    raise ValidationError(f"Argument {key} must be a list")
            elif expected_type == "object":
                if not isinstance(value, dict):
                    raise ValidationError(f"Argument {key} must be an object")
        validated[key] = value
    return validated


class ToolBridge:
    """Server-side tool registry and execution boundary with hard write confirmation."""

    def __init__(
        self,
        *,
        confirmation_manager: ConfirmationTokenManager | None = None,
        max_result_chars: int = 8000,
        bridge_token_ttl: int = 300,
    ) -> None:
        self._specs: dict[str, ToolSpec] = {}
        self._handlers: dict[str, ToolHandler] = {}
        self._tool_skill_bindings: dict[str, tuple[str, tuple[str, ...]]] = {}
        self.confirmations = confirmation_manager or ConfirmationTokenManager()
        self._max_result_chars = max(200, int(max_result_chars))
        self._bridge_ttl = max(30, int(bridge_token_ttl))
        self._turn_sessions: dict[str, _TurnBridgeSession] = {}

    def register(
        self,
        spec: ToolSpec,
        handler: ToolHandler,
        *,
        skill: SkillDescriptor | None = None,
        skill_id: str = "",
        skill_required_scopes: Iterable[str] = (),
    ) -> None:
        self._specs[spec.name] = spec
        self._handlers[spec.name] = handler
        bound_skill_id = skill.id if skill is not None else skill_id
        bound_scopes = tuple(
            sorted(
                set(spec.required_scopes)
                | set(skill.required_scopes if skill is not None else ())
                | set(skill_required_scopes)
            )
        )
        self._tool_skill_bindings[spec.name] = (bound_skill_id, bound_scopes)

    def bind_skills(self, skills: Iterable[SkillDescriptor]) -> None:
        """Bind skill-level required_scopes onto registered tools for full confirmation re-checks."""
        for skill in skills:
            for tool in skill.tools:
                prev_id, prev_scopes = self._tool_skill_bindings.get(tool.name, ("", tool.required_scopes))
                merged = tuple(sorted(set(prev_scopes) | set(tool.required_scopes) | set(skill.required_scopes)))
                self._tool_skill_bindings[tool.name] = (skill.id or prev_id, merged)

    def get_spec(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def mint_turn_token(
        self,
        *,
        conversation_id: str,
        principal: Principal,
        allowed_tools: set[str] | frozenset[str],
        matched_skills: Iterable[SkillDescriptor] = (),
    ) -> str:
        now = time.time()
        expired = [k for k, v in self._turn_sessions.items() if v.expires_at < now]
        for k in expired:
            self._turn_sessions.pop(k, None)
        skill_map: dict[str, tuple[str, tuple[str, ...]]] = {}
        for skill in matched_skills:
            for tool in skill.tools:
                merged = tuple(sorted(set(tool.required_scopes) | set(skill.required_scopes)))
                skill_map[tool.name] = (skill.id, merged)
        token = f"brg_{secrets.token_urlsafe(32)}"
        self._turn_sessions[token] = _TurnBridgeSession(
            token=token,
            conversation_id=conversation_id,
            principal=principal,
            allowed_tools=frozenset(allowed_tools),
            tool_skill_scopes=skill_map,
            expires_at=now + self._bridge_ttl,
        )
        return token

    def revoke_turn_token(self, token: str) -> None:
        self._turn_sessions.pop(token, None)

    def resolve_loopback_session(self, *, token: str | None, client_host: str | None) -> _TurnBridgeSession:
        if client_host not in ("127.0.0.1", "::1", "localhost"):
            raise PermissionDeniedError("Bridge endpoint only accepts loopback requests")
        if not token or token not in self._turn_sessions:
            raise PermissionDeniedError("Invalid or expired bridge token")
        session = self._turn_sessions[token]
        if session.expires_at < time.time():
            self._turn_sessions.pop(token, None)
            raise PermissionDeniedError("Bridge token expired")
        return session

    def _serialize_and_clip(self, value: Any) -> str:
        if isinstance(value, str):
            text = value
        else:
            text = json.dumps(value, ensure_ascii=False, indent=2)
        if len(text) > self._max_result_chars:
            return text[: self._max_result_chars] + "\n...[truncated]"
        return text

    async def invoke(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        principal: Principal,
        conversation_id: str,
        allowed_tools: set[str] | frozenset[str] | None = None,
        allow_confirmation_challenge: bool = True,
        matched_skills: Iterable[SkillDescriptor] = (),
        skill_id: str = "",
        required_scopes: Iterable[str] = (),
    ) -> ToolCallResult:
        """Invoke a tool during a normal agent turn. Write/sensitive tools NEVER execute directly."""
        spec = self._specs.get(tool_name)
        handler = self._handlers.get(tool_name)
        if spec is None or handler is None:
            raise PermissionDeniedError(f"Unknown tool: {tool_name}")
        if allowed_tools is not None and tool_name not in allowed_tools:
            raise PermissionDeniedError(f"Tool {tool_name} not allowed for this turn")

        bound_skill_id, bound_scopes = self._tool_skill_bindings.get(tool_name, ("", spec.required_scopes))
        effective_skill_id = skill_id or bound_skill_id
        effective_scopes = set(spec.required_scopes) | set(bound_scopes) | set(required_scopes)
        for skill in matched_skills:
            if any(t.name == tool_name for t in skill.tools):
                effective_skill_id = effective_skill_id or skill.id
                effective_scopes.update(skill.required_scopes)
        combined_scopes = tuple(sorted(effective_scopes))

        if not principal.has_scopes(combined_scopes):
            raise PermissionDeniedError(f"Insufficient scopes for tool {tool_name}")

        validated_args = validate_tool_arguments(spec.parameters, arguments)

        if spec.needs_confirmation:
            if not allow_confirmation_challenge:
                raise ConfirmationError("Direct execution of write/sensitive tool is forbidden")
            summary = f"Run '{spec.display_label}' with the shown parameters."
            pending = self.confirmations.issue(
                conversation_id=conversation_id,
                principal_id=principal.id,
                tool_name=spec.name,
                tool_label=spec.display_label,
                risk=spec.risk,
                summary=summary,
                arguments=validated_args,
                skill_id=effective_skill_id,
                required_scopes=combined_scopes,
            )
            card = {
                "type": "confirm",
                "token": pending.token,
                "tool": spec.name,
                "title": f"Confirm: {spec.display_label}",
                "summary": pending.summary,
                "arguments": copy.deepcopy(pending.arguments),
                "risk": "sensitive" if spec.risk == "sensitive" else "write",
                "expires_at": pending.expires_at,
            }
            return ToolCallResult(
                status="needs_confirmation",
                output={"status": "awaiting_confirmation", "tool": spec.name},
                output_text=json.dumps({"status": "awaiting_confirmation", "tool": spec.name}),
                confirm_card=card,
            )

        return await self._run_handler(spec, handler, validated_args, principal, conversation_id, confirmed=False)

    async def execute_confirmed(
        self,
        token: str,
        *,
        principal: Principal,
        conversation_id: str,
    ) -> tuple[ToolSpec, ToolCallResult]:
        """Verify and consume a confirmation token, re-check full Skill+Tool scopes, then execute."""
        record = self.confirmations.consume(
            token,
            conversation_id=conversation_id,
            principal_id=principal.id,
        )
        spec = self._specs.get(record.tool_name)
        handler = self._handlers.get(record.tool_name)
        if spec is None or handler is None:
            raise PermissionDeniedError("Tool is no longer registered")
        _, bound_scopes = self._tool_skill_bindings.get(record.tool_name, ("", spec.required_scopes))
        full_scopes = tuple(sorted(set(spec.required_scopes) | set(bound_scopes) | set(record.required_scopes)))
        if not principal.has_scopes(full_scopes):
            raise PermissionDeniedError("Caller lacks required skill or tool scopes")
        validated_args = validate_tool_arguments(spec.parameters, copy.deepcopy(record.arguments))
        result = await self._run_handler(spec, handler, validated_args, principal, conversation_id, confirmed=True)
        return spec, result

    async def _run_handler(
        self,
        spec: ToolSpec,
        handler: ToolHandler,
        arguments: dict[str, Any],
        principal: Principal,
        conversation_id: str,
        *,
        confirmed: bool,
    ) -> ToolCallResult:
        ctx = ToolCallContext(
            principal=principal,
            conversation_id=conversation_id,
            tool_name=spec.name,
            confirmed=confirmed,
        )
        try:
            raw = handler(arguments, ctx)
            if inspect.isawaitable(raw):
                raw = await raw
        except (ValidationError, PermissionDeniedError, ConfirmationError):
            raise
        except Exception as exc:
            raise ToolExecutionError(f"Tool {spec.name} raised {type(exc).__name__}") from exc
        return ToolCallResult(
            status="ok",
            output=raw,
            output_text=self._serialize_and_clip(raw),
        )
