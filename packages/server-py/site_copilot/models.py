"""Core data models for site-copilot Layer 2 & Layer 3."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Literal

RouteState = Literal["execute", "ask", "guide", "general"]
RiskLevel = Literal["read", "write", "sensitive"]
ConfirmationMode = Literal["none", "required"]

_ALLOWED_PAGE_KEYS = frozenset({"version", "route", "pageId", "title", "text", "hints"})
_PAGE_ID_RE = re.compile(r"\A[a-zA-Z0-9._:/-]*\Z")
SAFE_IN_SITE_ROUTE_RE = re.compile(
    r"\A(/|#/)(?:[^\s/\\\x00-\x1f\x7f-\x9f\ufeff](?:[^\\\x00-\x1f\x7f-\x9f\ufeff]*[^\s\\\x00-\x1f\x7f-\x9f\ufeff])?)?\Z"
)


def is_safe_in_site_route(route: Any) -> bool:
    return (
        isinstance(route, str)
        and 1 <= len(route) <= 512
        and bool(SAFE_IN_SITE_ROUTE_RE.fullmatch(route))
    )


@dataclass(frozen=True)
class Principal:
    """Server-side authenticated caller identity. Never constructed from client PageContext."""

    id: str
    roles: tuple[str, ...] = ()
    scopes: frozenset[str] = field(default_factory=frozenset)

    def has_scopes(self, required: tuple[str, ...] | list[str] | frozenset[str]) -> bool:
        if not required:
            return True
        return set(required).issubset(self.scopes)


@dataclass(frozen=True)
class PageContext:
    """Validated untrusted page snapshot matching PageContext v1."""

    version: str = "1"
    route: str = "/"
    pageId: str = ""
    title: str = ""
    text: str = ""
    hints: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "route": self.route,
            "pageId": self.pageId,
            "title": self.title,
            "text": self.text,
            "hints": dict(self.hints),
        }


def validate_page_context(raw: Any) -> PageContext | None:
    """Validate incoming client PageContext v1 payload and reject extra/privileged fields."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("Invalid page context type")
    extra_keys = set(raw.keys()) - _ALLOWED_PAGE_KEYS
    if extra_keys:
        raise ValueError(f"Unexpected page context fields: {sorted(extra_keys)}")

    if "version" not in raw:
        raise ValueError("Missing required field: version")
    version = raw.get("version")
    if version != "1":
        raise ValueError("Unsupported page context version")

    route = raw.get("route")
    if not isinstance(route, str) or not is_safe_in_site_route(route):
        raise ValueError("Route must be a safe in-site path")

    page_id = raw.get("pageId", "")
    if not isinstance(page_id, str) or len(page_id) > 128 or not _PAGE_ID_RE.match(page_id):
        raise ValueError("Invalid pageId")

    title = raw.get("title", "")
    if not isinstance(title, str) or len(title) > 200:
        raise ValueError("Invalid title")

    text = raw.get("text", "")
    if not isinstance(text, str) or len(text) > 8000:
        raise ValueError("Invalid text")

    hints = raw.get("hints", {})
    if not isinstance(hints, dict) or len(hints) > 24:
        raise ValueError("Invalid hints")
    clean_hints: dict[str, Any] = {}
    for k, v in hints.items():
        if not isinstance(k, str) or not (1 <= len(k) <= 64):
            raise ValueError("Invalid hint key")
        if isinstance(v, (str, int, float, bool)) or v is None:
            if isinstance(v, str) and len(v) > 256:
                raise ValueError("Hint string too long")
            clean_hints[k] = v
        elif isinstance(v, list) and len(v) <= 20 and all(isinstance(x, str) and len(x) <= 128 for x in v):
            clean_hints[k] = list(v)
        else:
            raise ValueError("Invalid hint value")

    return PageContext(
        version="1",
        route=route,
        pageId=page_id,
        title=title.strip(),
        text=text.strip(),
        hints=clean_hints,
    )


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk: RiskLevel = "read"
    confirmation: ConfirmationMode = "none"
    label: str = ""
    required_scopes: tuple[str, ...] = ()
    parameters: dict[str, Any] = field(
        default_factory=lambda: {"type": "object", "properties": {}, "additionalProperties": False}
    )

    @property
    def display_label(self) -> str:
        return self.label or self.name

    @property
    def needs_confirmation(self) -> bool:
        return self.confirmation == "required" or self.risk in ("write", "sensitive")

    def to_schema_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.display_label,
            "description": self.description,
            "risk": self.risk,
            "confirmation": "required" if self.needs_confirmation else "none",
            "required_scopes": list(self.required_scopes),
            "parameters": self.parameters,
        }


@dataclass(frozen=True)
class GuideSpec:
    title: str
    summary: str
    steps: tuple[str, ...] = ()
    links: tuple[dict[str, str], ...] = ()

    def to_ui_card(self) -> dict[str, Any]:
        return {
            "type": "guide",
            "title": self.title,
            "summary": self.summary,
            "steps": list(self.steps),
            "links": [dict(link) for link in self.links],
        }


@dataclass(frozen=True)
class SkillDescriptor:
    id: str
    name: str
    description: str
    routes: tuple[str, ...] = ()
    intents: tuple[str, ...] = ()
    tools: tuple[ToolSpec, ...] = ()
    required_scopes: tuple[str, ...] = ()
    guide: GuideSpec | None = None
    instructions: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "required_scopes": list(self.required_scopes),
            "match": {
                "routes": list(self.routes),
                "intents": list(self.intents),
            },
            "tools": [t.to_schema_dict() for t in self.tools],
            "instructions": self.instructions,
        }
        if self.guide:
            data["guide"] = {
                "title": self.guide.title,
                "summary": self.guide.summary,
                "steps": list(self.guide.steps),
                "links": [dict(link) for link in self.guide.links],
            }
        return data


@dataclass(frozen=True)
class RouteDecision:
    state: RouteState
    matched_skills: tuple[SkillDescriptor, ...] = ()
    allowed_tools: tuple[ToolSpec, ...] = ()
    pruned_tool_count: int = 0
    reason: str = ""
    guide_card: dict[str, Any] | None = None
    target_write_tool: ToolSpec | None = None

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "matched_skills": [s.id for s in self.matched_skills],
            "allowed_tools": [t.name for t in self.allowed_tools],
            "reason": self.reason,
        }


@dataclass(frozen=True)
class ModelSettings:
    provider: str = ""
    model: str = ""
    thinking: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "provider": self.provider,
            "model": self.model,
            "thinking": self.thinking,
        }


@dataclass(frozen=True)
class AgentEvent:
    event: str
    data: dict[str, Any]
