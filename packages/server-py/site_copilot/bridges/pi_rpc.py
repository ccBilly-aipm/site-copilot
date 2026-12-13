"""Sandboxed Pi NDJSON-RPC bridge with isolated temp HOME, strict env whitelist, and anonymous pipe secret passing."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import tempfile
from typing import Any, AsyncIterator
from urllib.parse import quote

from ..models import AgentEvent, ModelSettings, PageContext
from ..security import BridgeTimeoutError, BridgeUnavailableError
from .base import AgentBridge, BridgeTurnRequest

# Node ESM preload reading the model secret from an inherited anonymous pipe fd,
# never touching argv, disk files, or the launch environment.
_NODE_SECRET_PRELOAD = (
    "import fs from 'node:fs';"
    "const fd = Number(process.env.SITE_COPILOT_SECRET_FD);"
    "if (Number.isInteger(fd) && fd >= 0) {"
    "  process.env.SITE_COPILOT_MODEL_KEY = fs.readFileSync(fd, 'utf8');"
    "  fs.closeSync(fd);"
    "}"
    "delete process.env.SITE_COPILOT_SECRET_FD;"
)

_ALLOWED_UI_TYPES = frozenset({"confirm", "ask", "link", "guide"})


def _extract_text(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            str(block.get("text", ""))
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
        ]
        return "\n".join(parts)
    return ""


def _extract_tool_ui(record: dict[str, Any]) -> dict[str, Any] | None:
    result = record.get("result")
    if not isinstance(result, dict):
        return None
    details = result.get("details")
    if not isinstance(details, dict):
        return None
    ui = details.get("ui")
    if isinstance(ui, dict) and ui.get("type") in _ALLOWED_UI_TYPES:
        return ui
    return None


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        proc.terminate()
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(proc.wait(), timeout=3.0)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            return
        await proc.wait()


class PiRpcBridge(AgentBridge):
    """Sandboxed Pi RPC subprocess bridge implementing strict runtime & credential isolation."""

    name = "pi-rpc"

    def __init__(
        self,
        *,
        command: list[str] | str,
        provider: str = "site-pi",
        model: str = "default",
        api_key: str = "",
        base_url: str = "",
        extension_path: str | Path | None = None,
        offline: bool = True,
        timeout_seconds: float = 120.0,
        use_node_preload: bool | None = None,
        safe_path: str = "/usr/local/bin:/usr/bin:/bin",
    ) -> None:
        super().__init__()
        self._command = [command] if isinstance(command, str) else list(command)
        if not self._command:
            raise ValueError("PiRpcBridge requires a non-empty command")
        self._provider = provider
        self._model = model
        self._api_key = api_key
        self._base_url = base_url
        self._extension_path = (
            Path(extension_path)
            if extension_path is not None
            else Path(__file__).resolve().parent / "pi_extension.ts"
        )
        self._offline = bool(offline)
        self._timeout = float(timeout_seconds)
        exe_name = Path(self._command[0]).name.lower()
        self._use_node_preload = (
            use_node_preload if use_node_preload is not None else exe_name.startswith("node")
        )
        self._safe_path = safe_path
        self._active_stops: dict[tuple[str, str], asyncio.Event] = {}

    async def catalog(self) -> dict[str, Any]:
        default_model = {
            "id": self._model,
            "name": self._model,
            "provider": self._provider,
            "reasoning": True,
            "input": ["text"],
            "thinkingLevels": ["off", "low", "medium", "high"],
        }
        return {
            "models": [default_model],
            "default_model": default_model,
            "default_thinking": "low",
            "levels": ["off", "low", "medium", "high"],
        }

    async def abort(self, conversation_id: str, turn_id: str) -> None:
        ev = self._active_stops.get((conversation_id, turn_id))
        if ev is not None:
            ev.set()

    def _models_config(self) -> dict[str, Any]:
        return {
            "providers": {
                self._provider: {
                    "baseUrl": self._base_url or "http://127.0.0.1:0/v1",
                    "api": "openai-completions",
                    "apiKey": "$SITE_COPILOT_MODEL_KEY",
                    "models": [
                        {
                            "id": self._model,
                            "name": self._model,
                            "reasoning": True,
                            "input": ["text"],
                        }
                    ],
                }
            }
        }

    def _build_env(
        self,
        *,
        home_dir: Path,
        profile_dir: Path,
        bridge_env: dict[str, str],
        secret_fd: int | None,
    ) -> dict[str, str]:
        """Construct a strictly whitelisted environment — NEVER inherit os.environ."""
        env: dict[str, str] = {
            "HOME": str(home_dir),
            "TMPDIR": str(home_dir),
            "PI_CODING_AGENT_DIR": str(profile_dir),
            "LANG": "en_US.UTF-8",
            "PATH": self._safe_path,
        }
        if self._offline:
            env["PI_OFFLINE"] = "1"
        allowed_bridge_keys = {
            "SITE_COPILOT_BRIDGE_URL",
            "SITE_COPILOT_BRIDGE_TOKEN",
            "SITE_COPILOT_ALLOWED_TOOLS",
            "SITE_COPILOT_SKILLS",
        }
        for k, v in bridge_env.items():
            if k in allowed_bridge_keys and isinstance(v, str):
                env[k] = v
        if secret_fd is not None:
            env["SITE_COPILOT_SECRET_FD"] = str(secret_fd)
        return env

    async def _spawn(
        self,
        *,
        extra_args: list[str],
        bridge_env: dict[str, str],
    ) -> tuple[asyncio.subprocess.Process, tempfile.TemporaryDirectory[str]]:
        scratch = tempfile.TemporaryDirectory(prefix="site-copilot-pi-")
        try:
            home_dir = Path(scratch.name)
            os.chmod(home_dir, 0o700)
            profile_dir = home_dir / "agent"
            profile_dir.mkdir(mode=0o700)
            workspace_dir = home_dir / "workspace"
            workspace_dir.mkdir(mode=0o700)

            # Write models.json referencing $SITE_COPILOT_MODEL_KEY (no literal secret on disk)
            models_path = profile_dir / "models.json"
            models_path.write_text(json.dumps(self._models_config()), encoding="utf-8")
            os.chmod(models_path, 0o600)

            cmd = list(self._command)
            if self._use_node_preload and self._api_key:
                preload_uri = "data:text/javascript," + quote(_NODE_SECRET_PRELOAD)
                cmd = [cmd[0], "--import", preload_uri, *cmd[1:]]
            cmd.extend(extra_args)

            pass_fds: tuple[int, ...] = ()
            secret_fd: int | None = None

            if self._api_key:
                secret_bytes = self._api_key.encode("utf-8")
                if not 0 < len(secret_bytes) <= 4096:
                    raise BridgeUnavailableError("Configured secret size out of bounds")
                read_fd, write_fd = os.pipe()
                try:
                    with os.fdopen(write_fd, "wb", buffering=0) as writer:
                        writer.write(secret_bytes)
                    secret_fd = read_fd
                    pass_fds = (read_fd,)
                    env = self._build_env(
                        home_dir=home_dir,
                        profile_dir=profile_dir,
                        bridge_env=bridge_env,
                        secret_fd=secret_fd,
                    )
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        env=env,
                        cwd=str(workspace_dir),
                        pass_fds=pass_fds,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        limit=16 * 1024 * 1024,
                    )
                finally:
                    os.close(read_fd)
            else:
                env = self._build_env(
                    home_dir=home_dir,
                    profile_dir=profile_dir,
                    bridge_env=bridge_env,
                    secret_fd=None,
                )
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    env=env,
                    cwd=str(workspace_dir),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    limit=16 * 1024 * 1024,
                )
            return proc, scratch
        except BaseException:
            scratch.cleanup()
            raise

    async def stream(self, req: BridgeTurnRequest) -> AsyncIterator[AgentEvent]:
        self.ensure_active()
        key = (req.conversation_id, req.turn_id)
        self._active_stops[key] = req.stop_event

        provider = req.settings.provider or self._provider
        model_id = req.settings.model or self._model
        allowed_specs = list(req.decision.allowed_tools)
        allowed_names = {t.name for t in allowed_specs}
        labels = {t.name: t.display_label for t in allowed_specs}

        bridge_token = ""
        bridge_env: dict[str, str] = {}
        extra_args = [
            "--mode",
            "rpc",
            "--no-session",
            "--no-themes",
            "--no-builtin-tools",
            "--no-extensions",
            "--no-mcp",
            "--no-skills",
            "--no-prompt-templates",
            "--no-context-files",
            "--model",
            f"{provider}/{model_id}",
            "--append-system-prompt",
            req.system_prompt,
        ]
        if req.settings.thinking:
            extra_args.extend(["--thinking", req.settings.thinking])

        if allowed_specs:
            bridge_token = req.tool_bridge.mint_turn_token(
                conversation_id=req.conversation_id,
                principal=req.principal,
                allowed_tools=allowed_names,
            )
            bridge_env = {
                "SITE_COPILOT_BRIDGE_URL": req.loopback_base_url,
                "SITE_COPILOT_BRIDGE_TOKEN": bridge_token,
                "SITE_COPILOT_ALLOWED_TOOLS": json.dumps(
                    [t.to_schema_dict() for t in allowed_specs], ensure_ascii=False
                ),
                "SITE_COPILOT_SKILLS": json.dumps(
                    [s.id for s in req.decision.matched_skills], ensure_ascii=False
                ),
            }
            if self._extension_path.is_file():
                extra_args.extend(["--extension", str(self._extension_path)])
            extra_args.extend(["--tools", ",".join(t.name for t in allowed_specs)])
        else:
            extra_args.append("--no-tools")

        proc: asyncio.subprocess.Process | None = None
        scratch: tempfile.TemporaryDirectory[str] | None = None
        stop_task: asyncio.Task[None] | None = None
        stderr_task: asyncio.Task[bytes] | None = None

        try:
            try:
                proc, scratch = await self._spawn(extra_args=extra_args, bridge_env=bridge_env)
            except OSError as exc:
                raise BridgeUnavailableError("Failed to start Pi subprocess") from exc

            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            stderr_task = asyncio.create_task(proc.stderr.read())
            accepted = asyncio.Event()

            async def _send_cmd(kind: str, **fields: Any) -> None:
                if proc is None or proc.stdin is None or proc.stdin.is_closing():
                    return
                proc.stdin.write(
                    (json.dumps({"type": kind, "id": kind, **fields}, ensure_ascii=False) + "\n").encode("utf-8")
                )
                await proc.stdin.drain()

            async def _watch_stop() -> None:
                await req.stop_event.wait()
                try:
                    await asyncio.wait_for(accepted.wait(), timeout=2.0)
                    await _send_cmd("abort")
                    await asyncio.sleep(1.5)
                except (asyncio.TimeoutError, BrokenPipeError, ConnectionResetError):
                    pass
                if proc is not None:
                    await _terminate_process(proc)

            stop_task = asyncio.create_task(_watch_stop())

            if req.stop_event.is_set():
                yield AgentEvent("stopped", {"reason": "user_aborted"})
                return

            await _send_cmd("prompt", message=req.message)

            last_assistant: dict[str, Any] | None = None
            accumulated_text = ""

            while True:
                try:
                    raw_line = await asyncio.wait_for(proc.stdout.readline(), timeout=self._timeout)
                except asyncio.TimeoutError as exc:
                    raise BridgeTimeoutError("Pi RPC response timed out") from exc

                if not raw_line:
                    if req.stop_event.is_set():
                        yield AgentEvent("stopped", {"reason": "user_aborted"})
                        return
                    raise BridgeUnavailableError("Pi RPC exited unexpectedly")

                try:
                    record = json.loads(raw_line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue

                kind = record.get("type")
                if kind == "response" and record.get("id") == "prompt":
                    if not record.get("success"):
                        raise BridgeUnavailableError("Pi rejected prompt")
                    accepted.set()
                elif kind == "message_update":
                    update = record.get("assistantMessageEvent") or {}
                    if update.get("type") == "text_delta" and update.get("delta"):
                        delta = str(update["delta"])
                        accumulated_text += delta
                        yield AgentEvent("delta", {"text": delta})
                elif kind == "message_end" and isinstance(record.get("message"), dict):
                    if record["message"].get("role") == "assistant":
                        last_assistant = record["message"]
                elif kind == "tool_execution_start" and not record.get("parentToolCallId"):
                    tool_name = str(record.get("toolName") or "tool")
                    yield AgentEvent(
                        "tool",
                        {"name": tool_name, "label": labels.get(tool_name, tool_name), "status": "running"},
                    )
                elif kind == "tool_execution_end" and not record.get("parentToolCallId"):
                    tool_name = str(record.get("toolName") or "tool")
                    ui = None if record.get("isError") else _extract_tool_ui(record)
                    status = (
                        "error"
                        if record.get("isError")
                        else ("awaiting_confirmation" if ui and ui.get("type") == "confirm" else "done")
                    )
                    yield AgentEvent(
                        "tool",
                        {"name": tool_name, "label": labels.get(tool_name, tool_name), "status": status},
                    )
                    if ui:
                        yield AgentEvent("ui", ui)
                elif kind == "auto_retry_start":
                    yield AgentEvent("status", {"text": "Model busy, retrying…"})
                elif kind == "agent_settled":
                    break

            if req.stop_event.is_set():
                yield AgentEvent("stopped", {"reason": "user_aborted"})
                return

            if last_assistant and last_assistant.get("stopReason") in ("error", "aborted"):
                if last_assistant.get("stopReason") == "aborted":
                    yield AgentEvent("stopped", {"reason": "aborted"})
                    return
                raise BridgeUnavailableError("Pi assistant ended in error state")

            if req.decision.state == "guide" and req.decision.guide_card:
                yield AgentEvent("ui", req.decision.guide_card)

            final_text = _extract_text(last_assistant) or accumulated_text
            yield AgentEvent(
                "done",
                {
                    "text": final_text,
                    "model": (last_assistant or {}).get("model") or model_id,
                    "provider": (last_assistant or {}).get("provider") or provider,
                    "thinking": (last_assistant or {}).get("thinkingLevel") or req.settings.thinking,
                    "stop_reason": (last_assistant or {}).get("stopReason") or "stop",
                },
            )
        finally:
            self._active_stops.pop(key, None)
            if bridge_token:
                req.tool_bridge.revoke_turn_token(bridge_token)
            if stop_task is not None:
                stop_task.cancel()
                await asyncio.gather(stop_task, return_exceptions=True)
            if proc is not None:
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
                await _terminate_process(proc)
            if stderr_task is not None:
                await asyncio.gather(stderr_task, return_exceptions=True)
            if scratch is not None:
                scratch.cleanup()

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
        return [
            f"Summarize {route}",
            "What actions are available on this page?",
            "Submit feedback about this view",
        ]
