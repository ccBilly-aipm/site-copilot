"""Real subprocess integration tests for PiRpcBridge: temp HOME, env whitelist, pipe-fd secret, NDJSON->SSE, abort & cleanup."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
import textwrap

import pytest

from site_copilot import (
    BridgePausedError,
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
        import sys
        import time

        def emit(obj):
            sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
            sys.stdout.flush()

        # Read secret from inherited anonymous pipe fd (not argv, not disk, not env value)
        fd_raw = os.environ.get("SITE_COPILOT_SECRET_FD")
        pipe_secret = ""
        if fd_raw is not None:
            fd = int(fd_raw)
            with os.fdopen(fd, "rb") as reader:
                pipe_secret = reader.read().decode("utf-8")

        models_path = os.path.join(os.environ.get("PI_CODING_AGENT_DIR", ""), "models.json")
        models_text = open(models_path, encoding="utf-8").read() if os.path.isfile(models_path) else ""

        audit = {
            "home": os.environ.get("HOME", ""),
            "pi_offline": os.environ.get("PI_OFFLINE", ""),
            "has_canary_env": "CANARY_HOST_SECRET" in os.environ,
            "secret_in_argv": any(pipe_secret and pipe_secret in a for a in sys.argv),
            "secret_in_models_file": bool(pipe_secret and pipe_secret in models_text),
            "secret_in_env_values": any(pipe_secret and pipe_secret in v for v in os.environ.values()),
            "pipe_secret_ok": pipe_secret == "pi-pipe-only-secret-42",
            "has_extension_flag": "--extension" in sys.argv,
            "allowed_tools_env": os.environ.get("SITE_COPILOT_ALLOWED_TOOLS", ""),
        }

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

                emit({"type": "tool_execution_start", "toolName": "get_page_metrics"})
                emit({"type": "tool_execution_end", "toolName": "get_page_metrics", "isError": False, "result": {}})
                emit({
                    "type": "tool_execution_end",
                    "toolName": "submit_feedback",
                    "isError": False,
                    "result": {
                        "details": {
                            "ui": {
                                "type": "confirm",
                                "token": "cfm_stub_0123456789abcdef",
                                "tool": "submit_feedback",
                                "title": "Confirm: Submit Feedback",
                                "summary": "Confirm feedback write",
                                "arguments": {"category": "bug", "message": "test"},
                                "risk": "write",
                            }
                        }
                    },
                })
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


def test_pi_rpc_bridge_isolation_pipe_secret_and_ndjson_mapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_path = _write_pi_stub(tmp_path / "pi_stub.py")
    monkeypatch.setenv("CANARY_HOST_SECRET", "must-never-leak-to-subprocess")

    skills = load_skills_dir(DEMO_SKILLS_DIR)
    router = Router(skills)
    principal = Principal(id="alice", roles=("member",), scopes=frozenset({"site:read", "feedback:write"}))
    page = PageContext(version="1", route="#/orders", title="Orders", text="42 orders")
    decision = router.route(message="Summarize this page metrics", page=page, principal=principal)

    bridge = PiRpcBridge(
        command=[sys.executable, str(stub_path)],
        provider="site-pi",
        model="stub-pi-model",
        api_key="pi-pipe-only-secret-42",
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
            history=[],
            page=page,
            decision=decision,
            system_prompt="You are a copilot.",
            settings=ModelSettings(),
            tool_bridge=ToolBridge(),
            stop_event=asyncio.Event(),
            loopback_base_url="http://127.0.0.1:8000/api/copilot",
        )
        async for ev in bridge.stream(req):
            events.append(ev)
        return events

    events = asyncio.run(run())
    names = [e.event for e in events]
    assert "tool" in names
    assert "ui" in names
    assert "delta" in names
    assert "done" in names

    done_ev = next(e for e in events if e.event == "done")
    audit = json.loads(done_ev.data["text"])

    # Verify strict isolation & pipe-fd secret delivery
    assert audit["home"] != os.environ.get("HOME", "")
    assert "site-copilot-pi-" in audit["home"]
    assert audit["pi_offline"] == "1"
    assert audit["has_canary_env"] is False
    assert audit["secret_in_argv"] is False
    assert audit["secret_in_models_file"] is False
    assert audit["secret_in_env_values"] is False
    assert audit["pipe_secret_ok"] is True
    assert audit["has_extension_flag"] is True
    assert "get_page_metrics" in audit["allowed_tools_env"]

    # Verify temporary HOME directory was cleaned up after process exit
    assert not Path(audit["home"]).exists()

    # Verify UI confirm event was mapped cleanly
    ui_ev = next(e for e in events if e.event == "ui")
    assert ui_ev.data["type"] == "confirm"
    assert ui_ev.data["tool"] == "submit_feedback"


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

    # 1. Pause switch blocks new turns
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

    # 2. Resume + abort stops subprocess cleanly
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
