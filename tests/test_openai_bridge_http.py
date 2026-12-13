"""Real HTTP integration tests for OpenAICompatibleBridge against a local mock OpenAI SSE server."""
from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from site_copilot import (
    ModelSettings,
    PageContext,
    Principal,
    Router,
    ToolBridge,
    load_skills_dir,
    mount_site_copilot,
)
from site_copilot.bridges import BridgeTurnRequest, OpenAICompatibleBridge

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_SKILLS_DIR = REPO_ROOT / "examples" / "fastapi-demo" / "skills"


class _MockOpenAIServer:
    """Local HTTP server speaking real OpenAI Chat Completions SSE & JSON responses."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.mode = "stream_text"
        self.expected_api_key = "sk-test-openai-server-only-key"

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                body = json.loads(raw.decode("utf-8"))
                parent.requests.append(
                    {"path": self.path, "auth": self.headers.get("Authorization"), "body": body}
                )

                if self.headers.get("Authorization") != f"Bearer {parent.expected_api_key}":
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(b'{"error":{"message":"invalid key sk-test-openai-server-only-key"}}')
                    return

                if body.get("stream") is False:
                    # Predict endpoint
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    resp = {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": '["Show order metrics", "Submit bug feedback", "Explain SSE"]',
                                }
                            }
                        ]
                    }
                    self.wfile.write(json.dumps(resp).encode("utf-8"))
                    return

                if parent.mode == "error_leak":
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(
                        b'{"error":{"message":"boom at /var/private/openai.py key=sk-test-openai-server-only-key"}}'
                    )
                    return

                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def send_chunk(obj: dict[str, Any]) -> None:
                    self.wfile.write(f"data: {json.dumps(obj)}\n\n".encode("utf-8"))
                    self.wfile.flush()

                messages = body.get("messages") or []
                has_tool_result = any(m.get("role") == "tool" for m in messages)

                if parent.mode == "slow_abort":
                    for i in range(20):
                        send_chunk({"choices": [{"delta": {"content": f"part-{i} "}}]})
                        time.sleep(0.05)
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                if parent.mode == "read_tool" and not has_tool_result:
                    send_chunk(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_metrics_1",
                                                "function": {"name": "get_page_metrics", "arguments": '{"rou'},
                                            }
                                        ]
                                    }
                                }
                            ]
                        }
                    )
                    send_chunk(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "function": {"arguments": 'te":"/orders"}'},
                                            }
                                        ]
                                    }
                                }
                            ]
                        }
                    )
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                if parent.mode == "read_tool" and has_tool_result:
                    tool_msg = next(m["content"] for m in messages if m.get("role") == "tool")
                    send_chunk({"choices": [{"delta": {"content": "Orders count from tool: "}}]})
                    send_chunk({"choices": [{"delta": {"content": "42 (" + ("ok" if "42" in tool_msg else "bad") + ")"}}]})
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                if parent.mode == "write_tool":
                    send_chunk(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_fb_1",
                                                "function": {
                                                    "name": "submit_feedback",
                                                    "arguments": '{"category":"suggestion","message":"Love it","route":"#/orders"}',
                                                },
                                            }
                                        ]
                                    }
                                }
                            ]
                        }
                    )
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                # Default text stream
                send_chunk({"choices": [{"delta": {"content": "Hello "}}]})
                send_chunk({"choices": [{"delta": {"content": "from OpenAI SSE!"}}]})
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        self.base_url = f"http://127.0.0.1:{self.port}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> _MockOpenAIServer:
        self._thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self._server.shutdown()
        self._server.server_close()


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        ev_name = "message"
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_name, json.loads("\n".join(data_lines))))
    return events


def test_openai_bridge_real_http_streaming_tools_confirm_and_redaction() -> None:
    with _MockOpenAIServer() as mock_srv:
        skills = load_skills_dir(DEMO_SKILLS_DIR)
        specs = {t.name: t for s in skills for t in s.tools}
        saved_feedback: list[dict[str, Any]] = []

        tool_bridge = ToolBridge()
        tool_bridge.register(
            specs["get_page_metrics"],
            lambda args, ctx: {"route": args["route"], "total_orders": 42},
        )
        tool_bridge.register(
            specs["submit_feedback"],
            lambda args, ctx: saved_feedback.append(args) or {"saved": True},
        )

        bridge = OpenAICompatibleBridge(
            api_key=mock_srv.expected_api_key,
            base_url=mock_srv.base_url,
            model="test-gpt-4o-mini",
        )

        app = FastAPI()
        mount_site_copilot(
            app,
            bridge=bridge,
            router=Router(skills),
            tool_bridge=tool_bridge,
            principal_resolver=lambda _req: Principal(
                id="alice", roles=("member",), scopes=frozenset({"site:read", "feedback:write"})
            ),
        )
        client = TestClient(app)

        # 1. Catalog never exposes API key or internal URL
        state = client.get("/api/copilot").json()
        assert mock_srv.expected_api_key not in json.dumps(state)
        assert str(mock_srv.port) not in json.dumps(state)

        conv_id = client.post("/api/copilot/conversations", json={}).json()["conversation"]["id"]

        # 2. Read-only tool calling over real HTTP SSE
        mock_srv.mode = "read_tool"
        resp = client.post(
            f"/api/copilot/conversations/{conv_id}/messages",
            json={
                "message": "Summarize orders metrics on this page",
                "page": {"version": "1", "route": "#/orders", "title": "Orders", "text": "42 orders"},
            },
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        event_names = [e[0] for e in events]
        assert "meta" in event_names and "tool" in event_names and "done" in event_names
        done_payload = next(d for e, d in events if e == "done")
        assert "42 (ok)" in done_payload["text"]

        # 3. Write tool calling hits hard confirmation gate without executing handler
        mock_srv.mode = "write_tool"
        resp_write = client.post(
            f"/api/copilot/conversations/{conv_id}/messages",
            json={
                "message": "Submit feedback: Love it",
                "page": {"version": "1", "route": "#/orders", "title": "Orders", "text": "42 orders"},
            },
        )
        events_write = _parse_sse(resp_write.text)
        confirm_cards = [d for e, d in events_write if e == "ui" and d.get("type") == "confirm"]
        assert len(confirm_cards) == 1
        assert saved_feedback == []  # MUST NOT execute before user confirms!

        # 4. Submitting confirmation token executes tool once
        token = confirm_cards[0]["token"]
        resp_confirm = client.post(
            f"/api/copilot/conversations/{conv_id}/confirm",
            json={"token": token, "approve": True},
        )
        assert resp_confirm.status_code == 200
        assert len(saved_feedback) == 1
        assert saved_feedback[0]["message"] == "Love it"

        # 5. Upstream 500 error with sensitive key/path is strictly redacted
        mock_srv.mode = "error_leak"
        resp_err = client.post(
            f"/api/copilot/conversations/{conv_id}/messages",
            json={"message": "Explain gravity", "page": {"version": "1", "route": "/"}},
        )
        events_err = _parse_sse(resp_err.text)
        err_payload = next(d for e, d in events_err if e == "error")
        assert err_payload["code"] == "bridge_unavailable"
        assert mock_srv.expected_api_key not in err_payload["message"]
        assert "/var/private" not in err_payload["message"]

        # 6. Predict returns parsed suggestions over real HTTP
        pred = client.post("/api/copilot/predict", json={"conversation_id": conv_id}).json()
        assert len(pred["suggestions"]) == 3


def test_openai_bridge_abort_stops_stream_cleanly() -> None:
    with _MockOpenAIServer() as mock_srv:
        mock_srv.mode = "slow_abort"
        bridge = OpenAICompatibleBridge(
            api_key=mock_srv.expected_api_key,
            base_url=mock_srv.base_url,
            model="test-gpt-4o-mini",
        )
        router = Router([])
        decision = router.route(message="tell a long story", page=None, principal=Principal(id="u1"))
        stop_event = asyncio.Event()

        async def run() -> list[str]:
            seen: list[str] = []
            req = BridgeTurnRequest(
                conversation_id="conv-abort",
                turn_id="turn-abort-1",
                principal=Principal(id="u1"),
                message="tell a long story",
                history=[],
                page=None,
                decision=decision,
                system_prompt="be helpful",
                settings=ModelSettings(),
                tool_bridge=ToolBridge(),
                stop_event=stop_event,
            )
            async for ev in bridge.stream(req):
                seen.append(ev.event)
                if ev.event == "delta":
                    await bridge.abort("conv-abort", "turn-abort-1")
            return seen

        seen_events = asyncio.run(run())
        assert "delta" in seen_events
        assert "stopped" in seen_events
        assert "done" not in seen_events
