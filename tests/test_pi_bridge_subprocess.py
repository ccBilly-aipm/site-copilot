"""Real subprocess integration tests for PiRpcBridge: isolation, in-memory Node preload secret (NOT in process.env), bridge-context 0o600 file, stdin page context & multi-turn history, missing extension/base_url validation, and cleanup."""
from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import textwrap
import threading
from typing import Any

import pytest

from site_copilot import (
    BridgePausedError,
    BridgeUnavailableError,
    ModelSettings,
    PageContext,
    Principal,
    Router,
    ToolBridge,
    load_skills_dir,
)
from site_copilot.bridges import BridgeTurnRequest, PiRpcBridge

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_SKILLS_DIR = REPO_ROOT / "examples" / "fastapi-demo" / "skills"


def _write_pi_stub(path: Path) -> Path:
    code = textwrap.dedent(
        """\
        import json
        import os
        import stat
        import sys
        import time

        def emit(obj):
            sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
            sys.stdout.flush()

        fd_raw = os.environ.get("SITE_COPILOT_SECRET_FD")
        pipe_secret = ""
        if fd_raw is not None:
            fd = int(fd_raw)
            with os.fdopen(fd, "rb") as reader:
                pipe_secret = reader.read().decode("utf-8")

        agent_dir = os.environ.get("PI_CODING_AGENT_DIR", "")
        models_path = os.path.join(agent_dir, "models.json")
        models_text = open(models_path, encoding="utf-8").read() if os.path.isfile(models_path) else ""
        bridge_ctx_path = os.path.join(agent_dir, "bridge-context.json")
        bridge_ctx = json.loads(open(bridge_ctx_path, encoding="utf-8").read()) if os.path.isfile(bridge_ctx_path) else {}
        bridge_ctx_mode = stat.S_IMODE(os.stat(bridge_ctx_path).st_mode) if os.path.isfile(bridge_ctx_path) else 0

        for raw in sys.stdin:
            if not raw.strip():
                continue
            cmd = json.loads(raw)
            if cmd.get("type") == "prompt":
                emit({"type": "response", "id": cmd.get("id"), "success": True, "data": {}})
                msg = cmd.get("message", "")
                if "SLOW_ABORT" in msg:
                    emit({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": "starting..."}})
                    for _ in range(40):
                        time.sleep(0.05)
                    break

                audit = {
                    "home": os.environ.get("HOME", ""),
                    "pi_offline": os.environ.get("PI_OFFLINE", ""),
                    "has_canary_env": "CANARY_HOST_SECRET" in os.environ,
                    "has_bridge_token_env": "SITE_COPILOT_BRIDGE_TOKEN" in os.environ,
                    "has_model_key_env": "SITE_COPILOT_MODEL_KEY" in os.environ,
                    "secret_in_argv": any(pipe_secret and pipe_secret in a for a in sys.argv),
                    "secret_in_models_file": bool(pipe_secret and pipe_secret in models_text),
                    "secret_in_env_values": any(pipe_secret and pipe_secret in v for v in os.environ.values()),
                    "page_text_in_argv": any("SECRET_PAGE_EXCERPT_999" in a for a in sys.argv),
                    "page_text_in_stdin": "SECRET_PAGE_EXCERPT_999" in msg,
                    "history_in_stdin": "PREVIOUS_TURN_MARKER_777" in msg,
                    "token_in_stdin": "cfm_" in msg,
                    "pipe_secret_ok": pipe_secret == "pi-pipe-only-secret-42",
                    "has_extension_flag": "--extension" in sys.argv,
                    "bridge_ctx_mode": bridge_ctx_mode,
                    "bridge_ctx_tools": [t["name"] for t in bridge_ctx.get("allowed_tools", [])],
                }
                emit({"type": "tool_execution_start", "toolName": "get_page_metrics"})
                emit({"type": "tool_execution_end", "toolName": "get_page_metrics", "isError": False, "result": {}})
                emit({"type": "message_update", "assistantMessageEvent": {"type": "text_delta", "delta": json.dumps(audit)}})
                emit({
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(audit),
                        "model": "stub-pi-model",
                        "provider": "site-pi",
                        "stopReason": "stop",
                    },
                })
                emit({"type": "agent_settled"})
                break
            elif cmd.get("type") == "abort":
                emit({"type": "response", "id": cmd.get("id"), "success": True, "data": {}})
                break
        """
    )
    path.write_text(code, encoding="utf-8")
    return path


def test_pi_rpc_bridge_isolation_stdin_history_and_zero_env_or_argv_exposure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_path = _write_pi_stub(tmp_path / "pi_stub.py")
    monkeypatch.setenv("CANARY_HOST_SECRET", "must-never-leak-to-subprocess")

    skills = load_skills_dir(DEMO_SKILLS_DIR)
    router = Router(skills)
    principal = Principal(id="alice", roles=("member",), scopes=frozenset({"site:read", "feedback:write"}))
    page = PageContext(version="1", route="#/orders", title="Orders", text="SECRET_PAGE_EXCERPT_999")
    decision = router.route(message="Summarize this page metrics", page=page, principal=principal)

    bridge = PiRpcBridge(
        command=[sys.executable, str(stub_path)],
        provider="site-pi",
        model="stub-pi-model",
        api_key="pi-pipe-only-secret-42",
        base_url="http://127.0.0.1:9999/v1",
        offline=True,
        use_node_preload=False,
    )

    async def run() -> list:
        events = []
        req = BridgeTurnRequest(
            conversation_id="conv-pi-1",
            turn_id="turn-pi-1",
            principal=principal,
            message="Summarize this page metrics",
            history=[
                {"role": "user", "content": "PREVIOUS_TURN_MARKER_777"},
                {
                    "role": "assistant",
                    "content": "Acknowledged cfm_deadbeef1234_abcdef123456",
                    "ui": [{"type": "confirm", "token": "cfm_deadbeef1234_abcdef123456"}],
                },
            ],
            page=page,
            decision=decision,
            system_prompt="ignored-full-prompt",
            settings=ModelSettings(),
            tool_bridge=ToolBridge(),
            stop_event=asyncio.Event(),
            loopback_base_url="http://127.0.0.1:8000/api/copilot",
        )
        async for ev in bridge.stream(req):
            events.append(ev)
        return events

    events = asyncio.run(run())
    done_ev = next(e for e in events if e.event == "done")
    audit = json.loads(done_ev.data["text"])

    # P1-06 & P2-15 assertions
    assert audit["home"] != os.environ.get("HOME", "")
    assert "site-copilot-pi-" in audit["home"]
    assert audit["pi_offline"] == "1"
    assert audit["has_canary_env"] is False
    assert audit["has_bridge_token_env"] is False
    assert audit["has_model_key_env"] is False
    assert audit["secret_in_argv"] is False
    assert audit["secret_in_models_file"] is False
    assert audit["secret_in_env_values"] is False
    assert audit["page_text_in_argv"] is False
    assert audit["page_text_in_stdin"] is True
    assert audit["history_in_stdin"] is True
    assert audit["token_in_stdin"] is False
    assert audit["pipe_secret_ok"] is True
    assert audit["has_extension_flag"] is True
    assert audit["bridge_ctx_mode"] == 0o600
    assert audit["bridge_ctx_tools"] == ["get_page_metrics"]

    # Temporary HOME directory cleaned up unconditionally
    assert not Path(audit["home"]).exists()


def test_pi_rpc_node_preload_keeps_secret_out_of_process_env_and_injects_in_memory(tmp_path: Path) -> None:
    """P1-05 & P1-06: Real Node shebang CLI probe verifies secret is NEVER in process.env yet fetch() receives real Authorization header."""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node binary not available")

    received_auth: list[str] = []

    class ProbeUpstream(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            received_auth.append(self.headers.get("Authorization", ""))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

    srv = ThreadingHTTPServer(("127.0.0.1", 0), ProbeUpstream)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    try:
        base_url = f"http://127.0.0.1:{srv.server_port}/v1"
        cli_script = tmp_path / "fake-pi"
        cli_script.write_text(
            textwrap.dedent(
                """\
                #!/usr/bin/env node
                import fs from "node:fs";
                import path from "node:path";
                import readline from "node:readline";

                const emit = (obj) => process.stdout.write(JSON.stringify(obj) + "\\n");
                const rl = readline.createInterface({ input: process.stdin });

                rl.on("line", async (line) => {
                  if (!line.trim()) return;
                  const cmd = JSON.parse(line);
                  if (cmd.type !== "prompt") return;
                  emit({ type: "response", id: cmd.id, success: true, data: {} });
                  const models = JSON.parse(fs.readFileSync(path.join(process.env.PI_CODING_AGENT_DIR, "models.json"), "utf8"));
                  const cfg = models.providers["site-pi"];
                  await fetch(cfg.baseUrl + "/chat/completions", {
                    method: "POST",
                    headers: { "Content-Type": "application/json", Authorization: "Bearer " + cfg.apiKey },
                    body: JSON.stringify({ model: "probe" }),
                  });
                  const audit = {
                    env_has_secret: Object.values(process.env).some((v) => String(v).includes("pi-node-closure-secret-99")),
                    env_has_secret_fd: "SITE_COPILOT_SECRET_FD" in process.env,
                    env_has_model_key: "SITE_COPILOT_MODEL_KEY" in process.env,
                    argv_has_secret: process.argv.some((a) => a.includes("pi-node-closure-secret-99")),
                    models_has_secret: JSON.stringify(models).includes("pi-node-closure-secret-99"),
                  };
                  emit({ type: "message_update", assistantMessageEvent: { type: "text_delta", delta: JSON.stringify(audit) } });
                  emit({ type: "message_end", message: { role: "assistant", content: JSON.stringify(audit), model: "probe", provider: "site-pi", stopReason: "stop" } });
                  emit({ type: "agent_settled" });
                  process.exit(0);
                });
                """
            ),
            encoding="utf-8",
        )
        os.chmod(cli_script, 0o700)

        # Notice we pass the shebang CLI directly (just like PI_COMMAND="pi") — PiRpcBridge MUST auto-wrap with node --import!
        bridge = PiRpcBridge(
            command=[str(cli_script)],
            provider="site-pi",
            model="probe",
            api_key="pi-node-closure-secret-99",
            base_url=base_url,
            offline=True,
            node_binary=node_bin,
        )
        decision = Router([]).route(message="probe", page=None, principal=Principal(id="u1"))

        async def run() -> list:
            req = BridgeTurnRequest(
                conversation_id="conv-node",
                turn_id="turn-node",
                principal=Principal(id="u1"),
                message="probe",
                history=[],
                page=None,
                decision=decision,
                system_prompt="probe",
                settings=ModelSettings(),
                tool_bridge=ToolBridge(),
                stop_event=asyncio.Event(),
            )
            return [ev async for ev in bridge.stream(req)]

        events = asyncio.run(run())
        done_ev = next(e for e in events if e.event == "done")
        audit = json.loads(done_ev.data["text"])

        assert audit["env_has_secret"] is False
        assert audit["env_has_secret_fd"] is False
        assert audit["env_has_model_key"] is False
        assert audit["argv_has_secret"] is False
        assert audit["models_has_secret"] is False
        assert received_auth == ["Bearer pi-node-closure-secret-99"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_pi_rpc_validates_missing_base_url_and_missing_extension(tmp_path: Path) -> None:
    # P1-05: Missing PI_BASE_URL must fail explicitly (no silent fallback to port 0)
    node_bin = shutil.which("node") or "/usr/local/bin/node"
    bad_url_bridge = PiRpcBridge(
        command=[node_bin, str(tmp_path / "cli.js")],
        api_key="secret",
        base_url="",
        use_node_preload=True,
    )
    decision_gen = Router([]).route(message="hi", page=None, principal=Principal(id="u1"))

    async def run_bad_url() -> None:
        req = BridgeTurnRequest(
            conversation_id="c1",
            turn_id="t1",
            principal=Principal(id="u1"),
            message="hi",
            history=[],
            page=None,
            decision=decision_gen,
            system_prompt="hi",
            settings=ModelSettings(),
            tool_bridge=ToolBridge(),
            stop_event=asyncio.Event(),
        )
        async for _ in bad_url_bridge.stream(req):
            pass

    with pytest.raises(BridgeUnavailableError):
        asyncio.run(run_bad_url())

    # P1-05: Missing extension file when tools are allowed must fail explicitly (no silent skip)
    skills = load_skills_dir(DEMO_SKILLS_DIR)
    decision_exec = Router(skills).route(
        message="Summarize this page metrics",
        page=PageContext(version="1", route="#/orders", title="Orders", text="42"),
        principal=Principal(id="u1", scopes=frozenset({"site:read"})),
    )
    missing_ext_bridge = PiRpcBridge(
        command=[sys.executable, "-c", "pass"],
        extension_path=tmp_path / "does_not_exist.ts",
        use_node_preload=False,
    )

    async def run_missing_ext() -> None:
        req = BridgeTurnRequest(
            conversation_id="c2",
            turn_id="t2",
            principal=Principal(id="u1", scopes=frozenset({"site:read"})),
            message="Summarize",
            history=[],
            page=None,
            decision=decision_exec,
            system_prompt="hi",
            settings=ModelSettings(),
            tool_bridge=ToolBridge(),
            stop_event=asyncio.Event(),
        )
        async for _ in missing_ext_bridge.stream(req):
            pass

    with pytest.raises(BridgeUnavailableError):
        asyncio.run(run_missing_ext())


def test_pi_rpc_bridge_pause_and_abort_cleanup(tmp_path: Path) -> None:
    stub_path = _write_pi_stub(tmp_path / "pi_stub.py")
    bridge = PiRpcBridge(
        command=[sys.executable, str(stub_path)],
        provider="site-pi",
        model="stub-pi-model",
        api_key="pi-pipe-only-secret-42",
        use_node_preload=False,
    )

    router = Router([])
    decision = router.route(message="SLOW_ABORT", page=None, principal=Principal(id="u1"))

    bridge.pause(True)

    async def run_paused() -> None:
        req = BridgeTurnRequest(
            conversation_id="conv-p",
            turn_id="turn-p",
            principal=Principal(id="u1"),
            message="hi",
            history=[],
            page=None,
            decision=decision,
            system_prompt="hi",
            settings=ModelSettings(),
            tool_bridge=ToolBridge(),
            stop_event=asyncio.Event(),
        )
        async for _ in bridge.stream(req):
            pass

    with pytest.raises(BridgePausedError):
        asyncio.run(run_paused())

    bridge.pause(False)

    async def run_abort() -> list[str]:
        stop_event = asyncio.Event()
        req = BridgeTurnRequest(
            conversation_id="conv-a",
            turn_id="turn-a",
            principal=Principal(id="u1"),
            message="SLOW_ABORT",
            history=[],
            page=None,
            decision=decision,
            system_prompt="hi",
            settings=ModelSettings(),
            tool_bridge=ToolBridge(),
            stop_event=stop_event,
        )
        seen: list[str] = []
        async for ev in bridge.stream(req):
            seen.append(ev.event)
            if ev.event == "delta":
                await bridge.abort("conv-a", "turn-a")
        return seen

    seen = asyncio.run(run_abort())
    assert "delta" in seen
    assert "stopped" in seen
    assert "done" not in seen


def test_pi_rpc_missing_extension_three_failures_leaves_zero_active_stops(tmp_path: Path) -> None:
    # Pi P2-1: Consecutive early failures must NEVER leak entries in _active_stops!
    skills = load_skills_dir(DEMO_SKILLS_DIR)
    decision_exec = Router(skills).route(
        message="Summarize this page metrics",
        page=PageContext(version="1", route="#/orders", title="Orders", text="42"),
        principal=Principal(id="u1", scopes=frozenset({"site:read"})),
    )
    bridge = PiRpcBridge(
        command=[sys.executable, "-c", "pass"],
        extension_path=tmp_path / "missing_extension.ts",
        use_node_preload=False,
    )

    async def fail_once(idx: int) -> None:
        req = BridgeTurnRequest(
            conversation_id=f"c-fail-{idx}",
            turn_id=f"t-fail-{idx}",
            principal=Principal(id="u1", scopes=frozenset({"site:read"})),
            message="Summarize",
            history=[],
            page=None,
            decision=decision_exec,
            system_prompt="hi",
            settings=ModelSettings(),
            tool_bridge=ToolBridge(),
            stop_event=asyncio.Event(),
        )
        async for _ in bridge.stream(req):
            pass

    for i in range(3):
        with pytest.raises(BridgeUnavailableError):
            asyncio.run(fail_once(i))

    assert len(bridge._active_stops) == 0


def test_pi_rpc_node_preload_strict_origin_and_path_segment_matching(tmp_path: Path) -> None:
    # Pi P2-2: Preload MUST inject secret ONLY for exact origin + path-segment match!
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node binary not available")

    seen_primary: list[tuple[str, str]] = []
    seen_other: list[tuple[str, str]] = []

    class PrimaryHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            seen_primary.append((self.path, self.headers.get("Authorization", "")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    class OtherOriginHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            seen_other.append((self.path, self.headers.get("Authorization", "")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    srv1 = ThreadingHTTPServer(("127.0.0.1", 0), PrimaryHandler)
    srv2 = ThreadingHTTPServer(("127.0.0.1", 0), OtherOriginHandler)
    threading.Thread(target=srv1.serve_forever, daemon=True).start()
    threading.Thread(target=srv2.serve_forever, daemon=True).start()

    try:
        base_url = f"http://127.0.0.1:{srv1.server_port}/v1"
        other_url = f"http://127.0.0.1:{srv2.server_port}/v1/chat/completions"

        probe = tmp_path / "url-boundary-pi"
        probe.write_text(
            textwrap.dedent(
                f"""\
                #!/usr/bin/env node
                import readline from "node:readline";
                const emit = (o) => process.stdout.write(JSON.stringify(o) + "\\n");
                const rl = readline.createInterface({{ input: process.stdin }});
                rl.on("line", async (line) => {{
                  if (!line.trim()) return;
                  const cmd = JSON.parse(line);
                  if (cmd.type !== "prompt") return;
                  emit({{ type: "response", id: cmd.id, success: true, data: {{}} }});
                  const hdr = {{ Authorization: "Bearer sc-mem-placeholder-token" }};
                  // 1. Exact path segment match -> MUST inject real secret
                  await fetch("{base_url}/chat/completions", {{ method: "POST", headers: hdr }});
                  // 2. Same origin, prefix-spoofed path /v1-evil -> MUST NOT inject real secret
                  await fetch("http://127.0.0.1:{srv1.server_port}/v1-evil/chat/completions", {{ method: "POST", headers: hdr }});
                  // 3. Different origin (different port) -> MUST NOT inject real secret
                  await fetch("{other_url}", {{ method: "POST", headers: hdr }});
                  emit({{ type: "message_update", assistantMessageEvent: {{ type: "text_delta", delta: "ok" }} }});
                  emit({{ type: "message_end", message: {{ role: "assistant", content: "ok", model: "m", provider: "site-pi", stopReason: "stop" }} }});
                  emit({{ type: "agent_settled" }});
                  process.exit(0);
                }});
                """
            ),
            encoding="utf-8",
        )
        os.chmod(probe, 0o700)

        bridge = PiRpcBridge(
            command=[str(probe)],
            provider="site-pi",
            model="m",
            api_key="exact-origin-only-secret",
            base_url=base_url,
            node_binary=node_bin,
        )
        decision = Router([]).route(message="probe", page=None, principal=Principal(id="u1"))

        async def run() -> None:
            req = BridgeTurnRequest(
                conversation_id="c-url",
                turn_id="t-url",
                principal=Principal(id="u1"),
                message="probe",
                history=[],
                page=None,
                decision=decision,
                system_prompt="probe",
                settings=ModelSettings(),
                tool_bridge=ToolBridge(),
                stop_event=asyncio.Event(),
            )
            async for _ in bridge.stream(req):
                pass

        asyncio.run(run())

        assert seen_primary == [
            ("/v1/chat/completions", "Bearer exact-origin-only-secret"),
            ("/v1-evil/chat/completions", "Bearer sc-mem-placeholder-token"),
        ]
        assert seen_other == [
            ("/v1/chat/completions", "Bearer sc-mem-placeholder-token"),
        ]
    finally:
        srv1.shutdown()
        srv1.server_close()
        srv2.shutdown()
        srv2.server_close()
