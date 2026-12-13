"""Real HTTP integration tests for OpenAICompatibleBridge including P1-02 (/predict leak) and P1-07 (stream errors, EOF, fast abort, invalid tool JSON)."""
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

                if parent.mode == "in_stream_error":
                    send_chunk({"error": {"message": "internal error /srv/secret/key sk-test-openai-server-only-key"}})
                    return

                if parent.mode == "sse_event_error":
                    # Explicit SSE `event: error` with plain {message} payload AND trailing [DONE]
                    self.wfile.write(
                        b'event: error\ndata: {"message":"rate limit /var/secret sk-test-openai-server-only-key"}\n\n'
                    )
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                if parent.mode == "finish_length":
                    send_chunk({"choices": [{"delta": {"content": "Long reply truncated"}, "finish_reason": "length"}]})
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                if parent.mode == "empty_tool_args":
                    send_chunk(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_empty_args",
                                                "function": {"name": "ping_optional", "arguments": ""},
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

                if parent.mode == "missing_tool_args":
                    send_chunk(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_missing_args",
                                                "function": {"name": "ping_optional"},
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

                if parent.mode == "explicit_empty_obj_args" and not has_tool_result:
                    send_chunk(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_explicit_obj",
                                                "function": {"name": "ping_optional", "arguments": "{}"},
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

                if parent.mode == "explicit_empty_obj_args" and has_tool_result:
                    send_chunk({"choices": [{"delta": {"content": "ping ok"}, "finish_reason": "stop"}]})
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                if parent.mode == "truncated_eof":
                    send_chunk({"choices": [{"delta": {"content": "partial"}}]})
                    # Close connection abruptly WITHOUT [DONE] and WITHOUT finish_reason!
                    return

                if parent.mode == "hang_zero_bytes":
                    # Stall without sending ANY bytes for 3 seconds (abort must cancel immediately!)
                    for _ in range(60):
                        time.sleep(0.05)
                    return

                if parent.mode == "invalid_tool_json":
                    send_chunk(
                        {
                            "choices": [
                                {
                                    "delta": {
                                        "tool_calls": [
                                            {
                                                "index": 0,
                                                "id": "call_bad_json",
                                                "function": {"name": "get_page_metrics", "arguments": "{broken-json"},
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

                if parent.mode == "slow_abort":
                    for i in range(20):
                        try:
                            send_chunk({"choices": [{"delta": {"content": f"part-{i} "}}]})
                        except OSError:
                            return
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
                                                    "arguments": '{"category":"suggestion","message":"FEEDBACK_PARAM_MARKER_XYZ","route":"#/orders"}',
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


def test_openai_bridge_real_http_tools_confirm_predict_no_token_leak_and_stream_errors() -> None:
    with _MockOpenAIServer() as mock_srv:
        skills = load_skills_dir(DEMO_SKILLS_DIR)
        specs = {t.name: t for s in skills for t in s.tools}
        skills_by_tool = {t.name: s for s in skills for t in s.tools}
        saved_feedback: list[dict[str, Any]] = []
        metrics_calls = 0

        def handle_metrics(args: dict[str, Any], _ctx: Any) -> dict[str, Any]:
            nonlocal metrics_calls
            metrics_calls += 1
            return {"route": args["route"], "total_orders": 42}

        tool_bridge = ToolBridge()
        tool_bridge.register(specs["get_page_metrics"], handle_metrics, skill=skills_by_tool["get_page_metrics"])
        tool_bridge.register(
            specs["submit_feedback"],
            lambda args, ctx: saved_feedback.append(args) or {"saved": True, "secret_sid": ctx.principal.id, "msg": args["message"]},
            skill=skills_by_tool["submit_feedback"],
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
        done_payload = next(d for e, d in events if e == "done")
        assert "42 (ok)" in done_payload["text"]
        assert metrics_calls == 1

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
        assert saved_feedback == []
        token = confirm_cards[0]["token"]

        # P1-02: /predict while confirmation is pending MUST NOT send confirmation token or UI payload upstream!
        pred_before = client.post("/api/copilot/predict", json={"conversation_id": conv_id}).json()
        assert len(pred_before["suggestions"]) == 3
        last_req_before = json.dumps(mock_srv.requests[-1]["body"])
        assert token not in last_req_before
        assert "cfm_" not in last_req_before
        assert '"ui"' not in last_req_before

        # 4. Submitting confirmation token executes tool once
        resp_confirm = client.post(
            f"/api/copilot/conversations/{conv_id}/confirm",
            json={"token": token, "approve": True},
        )
        assert resp_confirm.status_code == 200
        assert len(saved_feedback) == 1
        assert saved_feedback[0]["message"] == "FEEDBACK_PARAM_MARKER_XYZ"

        # P1-02: /predict AFTER confirmation MUST NOT leak confirmation token, tool JSON, param marker, or principal ID!
        pred_after = client.post("/api/copilot/predict", json={"conversation_id": conv_id}).json()
        assert len(pred_after["suggestions"]) == 3
        last_req_after = json.dumps(mock_srv.requests[-1]["body"])
        assert token not in last_req_after
        assert "cfm_" not in last_req_after
        assert "FEEDBACK_PARAM_MARKER_XYZ" not in last_req_after
        assert "secret_sid" not in last_req_after
        assert '"ui"' not in last_req_after

        # P1-02: Subsequent normal OpenAI turn ALSO MUST NOT leak tool JSON / param marker / principal ID!
        mock_srv.mode = "stream_text"
        client.post(
            f"/api/copilot/conversations/{conv_id}/messages",
            json={"message": "Explain photosynthesis", "page": {"version": "1", "route": "/"}},
        )
        next_turn_body = json.dumps(mock_srv.requests[-1]["body"])
        assert "FEEDBACK_PARAM_MARKER_XYZ" not in next_turn_body
        assert "secret_sid" not in next_turn_body

        # P1-07: Explicit SSE `event: error` with plain {message} + [DONE] MUST emit error, NEVER done!
        mock_srv.mode = "sse_event_error"
        ev_sse_err = _parse_sse(
            client.post(
                f"/api/copilot/conversations/{conv_id}/messages",
                json={"message": "Explain tides", "page": {"version": "1", "route": "/"}},
            ).text
        )
        assert any(e == "error" for e, _ in ev_sse_err)
        assert not any(e == "done" for e, _ in ev_sse_err)
        sse_err_msg = next(d["message"] for e, d in ev_sse_err if e == "error")
        assert mock_srv.expected_api_key not in sse_err_msg
        assert "/var/secret" not in sse_err_msg

        # P1-07: Real finish_reason="length" MUST be preserved (not rewritten to "stop")!
        mock_srv.mode = "finish_length"
        ev_len = _parse_sse(
            client.post(
                f"/api/copilot/conversations/{conv_id}/messages",
                json={"message": "Explain cosmos", "page": {"version": "1", "route": "/"}},
            ).text
        )
        done_len = next(d for e, d in ev_len if e == "done")
        assert done_len["stop_reason"] == "length"

        # 5. P1-07: HTTP 200 in-stream error emits error (redacted), NEVER done!
        mock_srv.mode = "in_stream_error"
        ev_in_err = _parse_sse(
            client.post(
                f"/api/copilot/conversations/{conv_id}/messages",
                json={"message": "Explain gravity", "page": {"version": "1", "route": "/"}},
            ).text
        )
        assert any(e == "error" for e, _ in ev_in_err)
        assert not any(e == "done" for e, _ in ev_in_err)
        err_msg = next(d["message"] for e, d in ev_in_err if e == "error")
        assert mock_srv.expected_api_key not in err_msg
        assert "/srv/secret" not in err_msg

        # 6. P1-07: Truncated EOF after partial delta emits error, NEVER done!
        mock_srv.mode = "truncated_eof"
        ev_trunc = _parse_sse(
            client.post(
                f"/api/copilot/conversations/{conv_id}/messages",
                json={"message": "Explain optics", "page": {"version": "1", "route": "/"}},
            ).text
        )
        assert any(e == "error" for e, _ in ev_trunc)
        assert not any(e == "done" for e, _ in ev_trunc)

        # 7. P1-07: Invalid JSON tool arguments MUST NOT fall back to {} or invoke handler!
        mock_srv.mode = "invalid_tool_json"
        before_calls = metrics_calls
        ev_bad_json = _parse_sse(
            client.post(
                f"/api/copilot/conversations/{conv_id}/messages",
                json={
                    "message": "Summarize orders metrics",
                    "page": {"version": "1", "route": "#/orders", "title": "Orders", "text": "42"},
                },
            ).text
        )
        assert metrics_calls == before_calls  # handler NEVER called!
        assert any(e == "tool" and d["status"] == "error" for e, d in ev_bad_json)
        assert any(e == "error" for e, _ in ev_bad_json)
        assert not any(e == "done" for e, _ in ev_bad_json)

        # 8. Upstream HTTP 500 error redacted
        mock_srv.mode = "error_leak"
        ev_500 = _parse_sse(
            client.post(
                f"/api/copilot/conversations/{conv_id}/messages",
                json={"message": "Explain wind", "page": {"version": "1", "route": "/"}},
            ).text
        )
        err_500 = next(d for e, d in ev_500 if e == "error")
        assert err_500["code"] == "bridge_unavailable"
        assert mock_srv.expected_api_key not in err_500["message"]
        assert "/var/private" not in err_500["message"]


def test_openai_bridge_abort_cancels_immediately_even_with_zero_bytes() -> None:
    # P1-07: Abort while upstream is stalling with 0 bytes MUST cancel quickly and emit stopped, NOT done!
    with _MockOpenAIServer() as mock_srv:
        mock_srv.mode = "hang_zero_bytes"
        bridge = OpenAICompatibleBridge(
            api_key=mock_srv.expected_api_key,
            base_url=mock_srv.base_url,
            model="test-gpt-4o-mini",
        )
        router = Router([])
        decision = router.route(message="stall test", page=None, principal=Principal(id="u1"))
        stop_event = asyncio.Event()

        async def run() -> tuple[list[str], float]:
            seen: list[str] = []
            req = BridgeTurnRequest(
                conversation_id="conv-hang",
                turn_id="turn-hang-1",
                principal=Principal(id="u1"),
                message="stall test",
                history=[],
                page=None,
                decision=decision,
                system_prompt="be helpful",
                settings=ModelSettings(),
                tool_bridge=ToolBridge(),
                stop_event=stop_event,
            )

            async def trigger_abort() -> None:
                await asyncio.sleep(0.1)
                await bridge.abort("conv-hang", "turn-hang-1")

            t0 = time.monotonic()
            abort_task = asyncio.create_task(trigger_abort())
            async for ev in bridge.stream(req):
                seen.append(ev.event)
            await abort_task
            return seen, time.monotonic() - t0

        seen_events, elapsed = asyncio.run(run())
        assert seen_events == ["stopped"]
        assert elapsed < 1.0, f"Abort took too long ({elapsed:.2f}s); expected immediate cancellation"


def test_openai_bridge_rejects_empty_and_missing_tool_args_but_accepts_explicit_empty_object() -> None:
    # P1-07: Optional-parameter tool MUST reject missing or "" arguments, and accept explicit "{}".
    from site_copilot import SkillDescriptor, ToolSpec

    ping_calls = 0
    ping_spec = ToolSpec(
        name="ping_optional",
        description="Optional param read tool",
        risk="read",
        confirmation="none",
        parameters={"type": "object", "properties": {"note": {"type": "string"}}, "additionalProperties": False},
    )
    ping_skill = SkillDescriptor(
        id="ping",
        name="Ping",
        description="Ping skill",
        routes=("*",),
        intents=("ping",),
        tools=(ping_spec,),
    )

    def handle_ping(_args: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        nonlocal ping_calls
        ping_calls += 1
        return {"pong": True}

    with _MockOpenAIServer() as mock_srv:
        tb = ToolBridge()
        tb.register(ping_spec, handle_ping, skill=ping_skill)
        bridge = OpenAICompatibleBridge(
            api_key=mock_srv.expected_api_key,
            base_url=mock_srv.base_url,
            model="test-gpt-4o-mini",
        )
        app = FastAPI()
        mount_site_copilot(
            app,
            bridge=bridge,
            router=Router([ping_skill]),
            tool_bridge=tb,
            principal_resolver=lambda _req: Principal(id="alice", scopes=frozenset({"site:read"})),
        )
        client = TestClient(app)
        conv_id = client.post("/api/copilot/conversations", json={}).json()["conversation"]["id"]

        for bad_mode in ("empty_tool_args", "missing_tool_args"):
            mock_srv.mode = bad_mode
            events = _parse_sse(
                client.post(
                    f"/api/copilot/conversations/{conv_id}/messages",
                    json={"message": "ping now", "page": {"version": "1", "route": "/"}},
                ).text
            )
            assert ping_calls == 0, f"{bad_mode} should not execute handler"
            assert any(e == "tool" and d["status"] == "error" for e, d in events)
            assert any(e == "error" for e, _ in events)
            assert not any(e == "done" for e, _ in events)

        # Explicit "{}" succeeds and executes once
        mock_srv.mode = "explicit_empty_obj_args"
        events_ok = _parse_sse(
            client.post(
                f"/api/copilot/conversations/{conv_id}/messages",
                json={"message": "ping now", "page": {"version": "1", "route": "/"}},
            ).text
        )
        assert ping_calls == 1
        assert any(e == "done" for e, _ in events_ok)
