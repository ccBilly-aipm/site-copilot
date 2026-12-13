"""Zero-dependency deterministic MockAgentBridge demonstrating execute, ask, guide, general, and predict."""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncIterator

from ..models import AgentEvent, ModelSettings, PageContext
from .base import AgentBridge, BridgeTurnRequest


def _extract_feedback_args(message: str, page: PageContext | None) -> dict[str, Any]:
    cleaned = re.sub(
        r"^(submit\s+feedback|feedback|send\s+feedback|提交反馈|反馈)\s*[:：-]?\s*",
        "",
        message.strip(),
        flags=re.IGNORECASE,
    ).strip()
    summary = cleaned or message.strip() or "General site feedback"
    category = "bug" if any(w in message.lower() for w in ("bug", "error", "broken", "报错", "问题")) else "suggestion"
    return {
        "category": category,
        "message": summary[:500],
        "route": page.route if page else "/",
    }


class MockAgentBridge(AgentBridge):
    """Deterministic zero-dependency bridge for demos and automated tests."""

    name = "mock"

    def __init__(self, *, chunk_delay: float = 0.0) -> None:
        super().__init__()
        self._chunk_delay = max(0.0, float(chunk_delay))
        self._active_stops: dict[tuple[str, str], asyncio.Event] = {}

    async def catalog(self) -> dict[str, Any]:
        default_model = {
            "id": "mock-copilot-v1",
            "name": "Mock Copilot v1 (Deterministic)",
            "provider": "mock",
            "reasoning": False,
            "input": ["text"],
            "thinkingLevels": ["off"],
        }
        alt_model = {
            "id": "mock-copilot-pro",
            "name": "Mock Copilot Pro (Simulated)",
            "provider": "mock",
            "reasoning": True,
            "input": ["text"],
            "thinkingLevels": ["off", "low", "medium", "high"],
        }
        return {
            "models": [default_model, alt_model],
            "default_model": default_model,
            "default_thinking": "off",
            "levels": ["off"],
        }

    async def abort(self, conversation_id: str, turn_id: str) -> None:
        ev = self._active_stops.get((conversation_id, turn_id))
        if ev is not None:
            ev.set()

    async def _emit_text(self, text: str, stop_event: asyncio.Event) -> AsyncIterator[AgentEvent]:
        step = 32
        for idx in range(0, len(text), step):
            if stop_event.is_set():
                yield AgentEvent("stopped", {"reason": "user_aborted"})
                return
            yield AgentEvent("delta", {"text": text[idx : idx + step]})
            if self._chunk_delay:
                await asyncio.sleep(self._chunk_delay)

    async def stream(self, req: BridgeTurnRequest) -> AsyncIterator[AgentEvent]:
        self.ensure_active()
        key = (req.conversation_id, req.turn_id)
        self._active_stops[key] = req.stop_event
        model_id = req.settings.model or "mock-copilot-v1"
        provider = req.settings.provider or "mock"
        decision = req.decision
        allowed_names = {t.name for t in decision.allowed_tools}

        try:
            if req.stop_event.is_set():
                yield AgentEvent("stopped", {"reason": "user_aborted"})
                return

            # Branch 1: execute (read-only tool execution)
            if decision.state == "execute" and decision.allowed_tools:
                tool = decision.allowed_tools[0]
                yield AgentEvent("tool", {"name": tool.name, "label": tool.display_label, "status": "running"})
                args: dict[str, Any] = {}
                props = tool.parameters.get("properties") or {}
                if "route" in props:
                    args["route"] = req.page.route if req.page else "/"
                if "title" in props and req.page:
                    args["title"] = req.page.title
                result = await req.tool_bridge.invoke(
                    tool.name,
                    args,
                    principal=req.principal,
                    conversation_id=req.conversation_id,
                    allowed_tools=allowed_names,
                    matched_skills=decision.matched_skills,
                )
                yield AgentEvent("tool", {"name": tool.name, "label": tool.display_label, "status": "done"})
                page_title = req.page.title if req.page else "Current Page"
                page_route = req.page.route if req.page else "/"
                excerpt = (req.page.text[:220] + "…") if req.page and len(req.page.text) > 220 else (req.page.text if req.page else "")
                reply = (
                    f"### Page Summary · {page_title}\n\n"
                    f"- **Route**: `{page_route}`\n"
                    f"- **Metrics (`{tool.name}`)**:\n"
                    f"```json\n{result.output_text}\n```\n"
                )
                if excerpt:
                    reply += f"\n**Context Excerpt**: {excerpt}"
                async for ev in self._emit_text(reply, req.stop_event):
                    yield ev
                    if ev.event == "stopped":
                        return
                yield AgentEvent(
                    "done",
                    {"text": reply, "model": model_id, "provider": provider, "stop_reason": "stop"},
                )
                return

            # Branch 2: ask (write/sensitive tool -> hard confirmation card, never mutates directly)
            if decision.state == "ask" and decision.target_write_tool is not None:
                tool = decision.target_write_tool
                draft_args = _extract_feedback_args(req.message, req.page)
                # Keep only parameters accepted by the tool schema
                allowed_props = set((tool.parameters.get("properties") or {}).keys())
                if allowed_props:
                    draft_args = {k: v for k, v in draft_args.items() if k in allowed_props}
                yield AgentEvent(
                    "tool",
                    {"name": tool.name, "label": tool.display_label, "status": "awaiting_confirmation"},
                )
                result = await req.tool_bridge.invoke(
                    tool.name,
                    draft_args,
                    principal=req.principal,
                    conversation_id=req.conversation_id,
                    allowed_tools=allowed_names,
                    allow_confirmation_challenge=True,
                    matched_skills=decision.matched_skills,
                )
                if result.confirm_card:
                    yield AgentEvent("ui", result.confirm_card)
                reply = (
                    f"I prepared the write action **{tool.display_label}**. "
                    "Please review the parameters below and click **Confirm & Run** to execute, or **Cancel** to discard."
                )
                async for ev in self._emit_text(reply, req.stop_event):
                    yield ev
                    if ev.event == "stopped":
                        return
                yield AgentEvent(
                    "done",
                    {"text": reply, "model": model_id, "provider": provider, "stop_reason": "awaiting_confirmation"},
                )
                return

            # Branch 3: guide (site-relevant without executable tools)
            if decision.state == "guide":
                raw_card = decision.guide_card or {
                    "type": "guide",
                    "title": "Navigation Guide",
                    "summary": "This action is available through the site interface.",
                    "steps": ["Open the target section from the navigation bar."],
                    "links": [{"label": "Open Settings", "route": "#/settings"}],
                }
                # Deduplicate links by route inside the guide card (no duplicate standalone link cards).
                seen_routes: set[str] = set()
                unique_links: list[dict[str, str]] = []
                for link in raw_card.get("links") or []:
                    route = str(link.get("route") or "")
                    if route and route not in seen_routes:
                        seen_routes.add(route)
                        unique_links.append({"label": str(link.get("label") or route), "route": route})
                guide_card = {**raw_card, "links": unique_links}
                reply = f"Here is how to complete this in the app: **{guide_card['title']}**."
                async for ev in self._emit_text(reply, req.stop_event):
                    yield ev
                    if ev.event == "stopped":
                        return
                yield AgentEvent("ui", guide_card)
                yield AgentEvent(
                    "done",
                    {"text": reply, "model": model_id, "provider": provider, "stop_reason": "guide"},
                )
                return

            # Branch 4: general (unrelated to site -> all site tools masked)
            reply = (
                f"General assistant mode (all site tools masked): You asked \"{req.message}\". "
                "In production, this routes directly to the configured LLM or Pi agent without exposing site tools."
            )
            async for ev in self._emit_text(reply, req.stop_event):
                yield ev
                if ev.event == "stopped":
                    return
            yield AgentEvent(
                "done",
                {"text": reply, "model": model_id, "provider": provider, "stop_reason": "stop"},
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
        route = page.route if page else "/"
        if "order" in route.lower():
            return [
                "Summarize the orders on this page",
                "Submit feedback about order filtering",
                "How do I export invoices in settings?",
            ]
        if "setting" in route.lower():
            return [
                "Summarize the settings on this page",
                "Submit feedback about notification options",
                "Explain how OAuth2 PKCE works",
            ]
        return [
            "Summarize this page and show key metrics",
            "Submit feedback: dashboard layout looks great",
            "How do I configure notifications in settings?",
        ]
