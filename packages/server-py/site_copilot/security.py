"""Security controls: fixed-message error redaction, confirmation tokens, concurrency guards, Origin/CSRF hooks, and trace builder."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import copy
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any, Callable, Iterable
import uuid


class CopilotError(Exception):
    """Base error with safe fixed user-facing code and message."""

    code = "internal_error"
    http_status = 500
    public_message = "The assistant could not complete this request. Please try again."

    def __init__(self, internal_detail: str = "") -> None:
        super().__init__(internal_detail or self.public_message)


class ValidationError(CopilotError):
    code = "invalid_request"
    http_status = 400
    public_message = "The request format or parameters are invalid."


class PermissionDeniedError(CopilotError):
    code = "permission_denied"
    http_status = 403
    public_message = "You do not have permission to perform this action."


class ConfirmationError(CopilotError):
    code = "confirmation_invalid"
    http_status = 409
    public_message = "This confirmation token is invalid, expired, or has already been used."


class RateLimitError(CopilotError):
    code = "rate_limited"
    http_status = 429
    public_message = "Another request is already running. Please wait or stop the active turn."


class BridgePausedError(CopilotError):
    code = "bridge_paused"
    http_status = 503
    public_message = "The assistant runtime is currently paused by the administrator."


class BridgeUnavailableError(CopilotError):
    code = "bridge_unavailable"
    http_status = 503
    public_message = "The assistant backend is temporarily unavailable. Please try again later."


class BridgeTimeoutError(CopilotError):
    code = "bridge_timeout"
    http_status = 504
    public_message = "The assistant timed out while waiting for a response. Please retry."


class ToolExecutionError(CopilotError):
    code = "tool_failed"
    http_status = 500
    public_message = "The requested site tool could not be completed."


def redact_error(exc: BaseException) -> tuple[str, str]:
    """Map any exception to a fixed safe (code, message) pair with zero secret or path leakage."""
    if isinstance(exc, CopilotError):
        return exc.code, exc.public_message
    if isinstance(exc, asyncio.TimeoutError):
        return BridgeTimeoutError.code, BridgeTimeoutError.public_message
    return CopilotError.code, CopilotError.public_message


_TOKEN_REDACT_RE = re.compile(r"\b(?:cfm_[a-fA-F0-9]+_[a-fA-F0-9]+|brg_[A-Za-z0-9_-]{16,})\b")


def sanitize_history_for_model(
    history: Iterable[dict[str, Any]],
    *,
    max_messages: int = 10,
    max_chars_per_message: int = 2000,
) -> list[dict[str, str]]:
    """Keep only plain user/assistant {role, content} text; strip UI cards, tokens, tool payloads."""
    cleaned: list[dict[str, str]] = []
    items = list(history)[-max_messages:]
    for entry in items:
        if not isinstance(entry, dict):
            continue
        role = entry.get("role")
        content = entry.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        text = _TOKEN_REDACT_RE.sub("[redacted]", content).strip()
        if not text:
            continue
        cleaned.append({"role": role, "content": text[:max_chars_per_message]})
    return cleaned


def _const_eq(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def canonical_args_hash(arguments: dict[str, Any]) -> str:
    payload = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class PendingConfirmation:
    token: str
    conversation_id: str
    principal_id: str
    tool_name: str
    tool_label: str
    risk: str
    summary: str
    arguments: dict[str, Any]
    args_hash: str
    expires_at: float
    skill_id: str = ""
    required_scopes: tuple[str, ...] = ()
    used: bool = False


class ConfirmationTokenManager:
    """Issues and verifies short-lived, single-use, session-, scope-, and argument-bound confirmation tokens."""

    def __init__(self, *, ttl_seconds: int = 300, secret: bytes | None = None) -> None:
        self._ttl = ttl_seconds
        self._secret = secret or secrets.token_bytes(32)
        self._pending: dict[str, PendingConfirmation] = {}

    def _sign(
        self,
        nonce: str,
        conversation_id: str,
        principal_id: str,
        tool_name: str,
        args_hash: str,
        skill_id: str,
        required_scopes: tuple[str, ...],
    ) -> str:
        scopes_key = ",".join(sorted(set(required_scopes)))
        msg = f"{nonce}:{conversation_id}:{principal_id}:{skill_id}:{tool_name}:{scopes_key}:{args_hash}".encode(
            "utf-8"
        )
        sig = hmac.new(self._secret, msg, hashlib.sha256).hexdigest()[:24]
        return f"cfm_{nonce}_{sig}"

    def _prune_expired(self, now: float) -> None:
        expired = [tok for tok, item in self._pending.items() if item.expires_at < now]
        for tok in expired:
            self._pending.pop(tok, None)

    def issue(
        self,
        *,
        conversation_id: str,
        principal_id: str,
        tool_name: str,
        tool_label: str,
        risk: str,
        summary: str,
        arguments: dict[str, Any],
        skill_id: str = "",
        required_scopes: Iterable[str] = (),
    ) -> PendingConfirmation:
        now = time.time()
        self._prune_expired(now)
        nonce = secrets.token_hex(12)
        args_copy = copy.deepcopy(json.loads(json.dumps(arguments, ensure_ascii=False)))
        args_digest = canonical_args_hash(args_copy)
        scopes_tuple = tuple(sorted(set(str(s) for s in required_scopes if s)))
        token = self._sign(
            nonce,
            conversation_id,
            principal_id,
            tool_name,
            args_digest,
            skill_id,
            scopes_tuple,
        )
        record = PendingConfirmation(
            token=token,
            conversation_id=conversation_id,
            principal_id=principal_id,
            tool_name=tool_name,
            tool_label=tool_label,
            risk=risk,
            summary=summary,
            arguments=args_copy,
            args_hash=args_digest,
            expires_at=now + self._ttl,
            skill_id=skill_id,
            required_scopes=scopes_tuple,
        )
        self._pending[token] = record
        return record

    def consume(
        self,
        token: str,
        *,
        conversation_id: str,
        principal_id: str,
        expected_tool: str | None = None,
        expected_args: dict[str, Any] | None = None,
    ) -> PendingConfirmation:
        if not isinstance(token, str) or not token.startswith("cfm_"):
            raise ConfirmationError("Malformed token")
        now = time.time()
        record = self._pending.get(token)
        if record is None:
            raise ConfirmationError("Unknown token")
        if record.used:
            raise ConfirmationError("Token already consumed")
        if record.expires_at < now:
            self._pending.pop(token, None)
            raise ConfirmationError("Token expired")
        if not _const_eq(record.conversation_id, conversation_id):
            raise ConfirmationError("Conversation mismatch")
        if not _const_eq(record.principal_id, principal_id):
            raise ConfirmationError("Principal mismatch")
        if expected_tool is not None and not _const_eq(record.tool_name, expected_tool):
            raise ConfirmationError("Tool mismatch")

        # Recompute SHA-256 of stored arguments to detect any in-process tampering (P2-08)
        live_args_hash = canonical_args_hash(record.arguments)
        if not _const_eq(live_args_hash, record.args_hash):
            raise ConfirmationError("Stored confirmation arguments were tampered")
        if expected_args is not None:
            if not _const_eq(live_args_hash, canonical_args_hash(expected_args)):
                raise ConfirmationError("Arguments mismatch")

        # Re-verify HMAC signature over recomputed digest and bound scopes
        parts = token.split("_")
        if len(parts) != 3:
            raise ConfirmationError("Malformed token parts")
        expected_token = self._sign(
            parts[1],
            record.conversation_id,
            record.principal_id,
            record.tool_name,
            live_args_hash,
            record.skill_id,
            record.required_scopes,
        )
        if not _const_eq(token, expected_token):
            raise ConfirmationError("Signature mismatch")

        record.used = True
        return record


class ConcurrencyGuard:
    """Enforces per-conversation serial execution and a global concurrency cap."""

    def __init__(self, max_concurrent_turns: int = 4) -> None:
        self._max_concurrent = max(1, int(max_concurrent_turns))
        self._active_conversations: set[str] = set()
        self._semaphore = asyncio.Semaphore(self._max_concurrent)
        self._in_flight = 0
        self._stop_events: dict[str, tuple[str, asyncio.Event]] = {}

    @property
    def in_flight(self) -> int:
        return self._in_flight

    def signal_stop(self, conversation_id: str, turn_id: str) -> bool:
        entry = self._stop_events.get(conversation_id)
        if entry and entry[0] == turn_id:
            entry[1].set()
            return True
        return False

    @asynccontextmanager
    async def acquire(self, conversation_id: str, turn_id: str):
        if conversation_id in self._active_conversations:
            raise RateLimitError("Conversation already has an active turn")
        if self._in_flight >= self._max_concurrent:
            raise RateLimitError("Global concurrency limit reached")

        # Non-blocking check before semaphore wait so callers receive immediate 429
        if self._semaphore.locked():
            raise RateLimitError("Global concurrency semaphore saturated")

        await self._semaphore.acquire()
        if conversation_id in self._active_conversations or self._in_flight >= self._max_concurrent:
            self._semaphore.release()
            raise RateLimitError("Concurrency race rejected")

        stop_event = asyncio.Event()
        self._active_conversations.add(conversation_id)
        self._stop_events[conversation_id] = (turn_id, stop_event)
        self._in_flight += 1
        try:
            yield stop_event
        finally:
            self._in_flight = max(0, self._in_flight - 1)
            self._active_conversations.discard(conversation_id)
            self._stop_events.pop(conversation_id, None)
            self._semaphore.release()


def build_redacted_trace(
    *,
    bridge_name: str,
    route_state: str,
    matched_skills: Iterable[str],
    exposed_tools: Iterable[str],
    pruned_tool_count: int = 0,
    steps: list[dict[str, Any]] | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Build a sanitized lightweight trace payload safe for UI inspection."""
    clean_steps = []
    for step in (steps or [])[:12]:
        item: dict[str, Any] = {
            "stage": str(step.get("stage", "step"))[:40],
            "detail": str(step.get("detail", ""))[:200],
        }
        if isinstance(step.get("duration_ms"), (int, float)) and step["duration_ms"] >= 0:
            item["duration_ms"] = round(float(step["duration_ms"]), 2)
        clean_steps.append(item)

    return {
        "trace_id": trace_id or f"trc_{uuid.uuid4().hex[:12]}",
        "bridge": str(bridge_name)[:40],
        "route_state": str(route_state),
        "matched_skills": [str(s)[:80] for s in matched_skills],
        "exposed_tools": [str(t)[:80] for t in exposed_tools],
        "pruned_tool_count": max(0, int(pruned_tool_count)),
        "steps": clean_steps,
    }


def validate_origin_and_csrf(
    *,
    origin: str | None,
    allowed_origins: set[str] | None = None,
    csrf_token: str | None = None,
    csrf_validator: Callable[[str | None], bool] | None = None,
) -> None:
    """Validate Origin allowlist and optional CSRF token hook on mutating requests."""
    if allowed_origins is not None and origin:
        if origin not in allowed_origins:
            raise PermissionDeniedError("Origin not allowed")
    if csrf_validator is not None and not csrf_validator(csrf_token):
        raise PermissionDeniedError("CSRF validation failed")
