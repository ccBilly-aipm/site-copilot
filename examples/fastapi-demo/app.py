"""Out-of-the-box FastAPI demo for site-copilot supporting COPILOT_BRIDGE=mock|openai|pi.

NOTE: This demo uses a local browser session cookie + optional X-Demo-Role header for single-user
local evaluation ONLY. Production deployments MUST replace `resolve_demo_principal` with a
server-side authentication dependency backed by real user sessions and unique per-user principal IDs.
"""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import sys
import time
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVER_PKG_DIR = REPO_ROOT / "packages" / "server-py"
WIDGET_DIR = REPO_ROOT / "packages" / "widget"
DEMO_DIR = Path(__file__).resolve().parent
SKILLS_DIR = DEMO_DIR / "skills"
STATIC_DIR = DEMO_DIR / "static"

if str(SERVER_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_PKG_DIR))

from site_copilot import (  # noqa: E402
    MemoryConversationStore,
    Principal,
    Router,
    ToolBridge,
    ToolCallContext,
    load_skills_dir,
    mount_site_copilot,
)
from site_copilot.bridges import (  # noqa: E402
    AgentBridge,
    MockAgentBridge,
    OpenAICompatibleBridge,
    PiRpcBridge,
)
from site_copilot.models import is_safe_in_site_route  # noqa: E402

_DEMO_COOKIE_NAME = "site_copilot_demo_sid"
_FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="8" fill="#6c5c98"/>'
    '<path d="M16 6l2.4 7.6L26 16l-7.6 2.4L16 26l-2.4-7.6L6 16l7.6-2.4z" fill="#ffffff"/>'
    "</svg>"
)


def create_bridge_from_env() -> AgentBridge:
    mode = os.environ.get("COPILOT_BRIDGE", "mock").strip().lower()
    if mode == "openai":
        return OpenAICompatibleBridge(
            api_key=os.environ.get("OPENAI_API_KEY", ""),
            base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
        )
    if mode == "pi":
        pi_cmd = os.environ.get("PI_COMMAND", "pi").strip()
        return PiRpcBridge(
            command=pi_cmd.split(),
            provider=os.environ.get("PI_PROVIDER", "site-pi"),
            model=os.environ.get("PI_MODEL", "default"),
            api_key=os.environ.get("PI_API_KEY", ""),
            base_url=os.environ.get("PI_BASE_URL", ""),
            offline=os.environ.get("PI_OFFLINE", "1") != "0",
        )
    return MockAgentBridge()


def create_demo_app(*, bridge: AgentBridge | None = None) -> FastAPI:
    app = FastAPI(title="site-copilot Demo")

    feedback_items: list[dict[str, Any]] = [
        {
            "id": "fb-1001",
            "category": "suggestion",
            "message": "Add CSV export button on the Orders page.",
            "route": "#/orders",
            "author": "demo-seed",
            "created_at": time.time() - 3600,
        }
    ]

    route_metrics: dict[str, dict[str, Any]] = {
        "/": {"route": "/", "active_users": 128, "open_tasks": 7, "health": "healthy"},
        "/orders": {"route": "/orders", "total_orders": 42, "pending_shipment": 5, "avg_value_usd": 84.5},
        "/settings": {"route": "/settings", "notifications_enabled": True, "digest": "daily", "theme": "auto"},
    }

    skills = load_skills_dir(SKILLS_DIR)
    router = Router(skills)
    tool_bridge = ToolBridge()

    specs_by_name = {tool.name: tool for skill in skills for tool in skill.tools}
    skills_by_tool = {tool.name: skill for skill in skills for tool in skill.tools}

    def handle_get_page_metrics(args: dict[str, Any], _ctx: ToolCallContext) -> dict[str, Any]:
        raw_route = str(args.get("route") or "/").strip()
        norm = raw_route[1:] if raw_route.startswith("#/") else raw_route
        norm = norm.split("?", 1)[0] or "/"
        metrics = route_metrics.get(norm, {"route": norm, "status": "ok", "items_visible": 3})
        return {**metrics, "feedback_count": len(feedback_items)}

    def handle_submit_feedback(args: dict[str, Any], ctx: ToolCallContext) -> dict[str, Any]:
        raw_route = str(args.get("route") or "/").strip()
        safe_route = raw_route if is_safe_in_site_route(raw_route) else "/"
        # Decouple public display name from session credentials / principal_id (P2-09).
        display_author = "Demo Viewer" if "viewer" in ctx.principal.roles else "Demo Member"
        entry = {
            "id": f"fb-{1001 + len(feedback_items)}",
            "category": str(args["category"]),
            "message": str(args["message"]),
            "route": safe_route,
            "author": display_author,
            "created_at": time.time(),
        }
        feedback_items.append(entry)
        return {"saved": True, "id": entry["id"], "total_feedback": len(feedback_items)}

    tool_bridge.register(
        specs_by_name["get_page_metrics"],
        handle_get_page_metrics,
        skill=skills_by_tool["get_page_metrics"],
    )
    tool_bridge.register(
        specs_by_name["submit_feedback"],
        handle_submit_feedback,
        skill=skills_by_tool["submit_feedback"],
    )

    def resolve_demo_principal(request: Request) -> Principal:
        # Local single-user demo ONLY: separates anonymous browser contexts via HttpOnly cookie.
        # Requests without a valid cookie get an ephemeral one-shot principal ID so two cookie-less
        # clients can never share or read each other's conversations.
        raw_sid = request.cookies.get(_DEMO_COOKIE_NAME, "").strip()
        has_valid_cookie = bool(raw_sid and 12 <= len(raw_sid) <= 48 and raw_sid.isalnum())
        sid = raw_sid if has_valid_cookie else f"ephemeral-{secrets.token_hex(8)}"
        role = request.headers.get("x-demo-role", "member").strip().lower()
        if role == "viewer":
            return Principal(
                id=f"demo-viewer:{sid}",
                roles=("viewer",),
                scopes=frozenset({"site:read"}),
            )
        return Principal(
            id=f"demo-user:{sid}",
            roles=("member",),
            scopes=frozenset({"site:read", "feedback:write"}),
        )

    active_bridge = bridge or create_bridge_from_env()
    mount_site_copilot(
        app,
        prefix="/api/copilot",
        bridge=active_bridge,
        router=router,
        tool_bridge=tool_bridge,
        store=MemoryConversationStore(),
        principal_resolver=resolve_demo_principal,
        enable_trace=True,
        title="Demo Copilot",
    )

    @app.get("/api/demo/feedback")
    async def list_feedback() -> dict[str, Any]:
        return {"items": list(reversed(feedback_items))}

    @app.get("/favicon.ico")
    async def favicon() -> Response:
        return Response(content=_FAVICON_SVG, media_type="image/svg+xml")

    app.mount("/widget", StaticFiles(directory=str(WIDGET_DIR)), name="widget")

    @app.get("/")
    async def index(request: Request) -> Response:
        response = FileResponse(STATIC_DIR / "index.html")
        if not request.cookies.get(_DEMO_COOKIE_NAME):
            response.set_cookie(
                key=_DEMO_COOKIE_NAME,
                value=secrets.token_hex(12),
                httponly=True,
                samesite="lax",
            )
        return response

    app.state.feedback_items = feedback_items
    app.state.bridge = active_bridge
    app.state.tool_bridge = tool_bridge
    return app


app = create_demo_app()
