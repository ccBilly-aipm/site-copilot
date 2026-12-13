"""Sandboxed Pi NDJSON-RPC bridge with isolated temp HOME, strict env whitelist, in-memory pipe secret, and controlled multi-turn history."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, AsyncIterator
from urllib.parse import quote, urlparse

from ..models import AgentEvent, ModelSettings, PageContext
from ..router import build_static_system_prompt, format_untrusted_page_context
from ..security import BridgeTimeoutError, BridgeUnavailableError, sanitize_history_for_model
from .base import AgentBridge, BridgeTurnRequest

_PLACEHOLDER_API_KEY = "sc-mem-placeholder-token"

# Node ESM preload reading the model secret from an inherited anonymous pipe fd into a private
# closure variable ONLY (NEVER into process.env, argv, or disk). Intercepts fetch/http/https
# requests targeting the configured upstream base URL to inject the real Bearer token in memory.
_NODE_SECRET_PRELOAD = """import fs from 'node:fs';
import http from 'node:http';
import https from 'node:https';
import path from 'node:path';

const PLACEHOLDER = 'sc-mem-placeholder-token';
let secret = '';
const fdRaw = process.env.SITE_COPILOT_SECRET_FD;
delete process.env.SITE_COPILOT_SECRET_FD;
if (fdRaw !== undefined) {
  const fd = Number(fdRaw);
  if (Number.isInteger(fd) && fd >= 0) {
    secret = fs.readFileSync(fd, 'utf8');
    fs.closeSync(fd);
  }
}

let baseUrlObj = null;
let basePath = '/';
try {
  const agentDir = process.env.PI_CODING_AGENT_DIR || '';
  const metaPath = path.join(agentDir, 'runtime-meta.json');
  const meta = JSON.parse(fs.readFileSync(metaPath, 'utf8'));
  const rawBase = String(meta.upstream_base_url || '').trim();
  if (rawBase) {
    baseUrlObj = new URL(rawBase);
    basePath = baseUrlObj.pathname.replace(/\\/+$/, '') || '/';
  }
} catch {}

function matchesUpstream(rawUrl) {
  if (!secret || !baseUrlObj || !rawUrl) return false;
  try {
    const target = new URL(String(rawUrl));
    if (target.origin !== baseUrlObj.origin) return false;
    if (basePath === '/') return true;
    return target.pathname === basePath || target.pathname.startsWith(basePath + '/');
  } catch {
    return false;
  }
}

if (typeof globalThis.fetch === 'function' && secret && baseUrlObj) {
  function wrapFetch(baseFetch) {
    if (typeof baseFetch !== 'function') return baseFetch;
    return function siteCopilotFetch(input, init) {
      const urlStr = typeof input === 'string' ? input : (input instanceof URL ? input.href : input?.url || '');
      if (matchesUpstream(urlStr)) {
        const headers = new Headers(
          init?.headers || (typeof input !== 'string' && !(input instanceof URL) ? input?.headers : undefined)
        );
        const auth = headers.get('authorization') || '';
        if (!auth || auth.includes(PLACEHOLDER)) {
          headers.set('authorization', 'Bearer ' + secret);
        }
        const xKey = headers.get('x-api-key') || '';
        if (xKey === PLACEHOLDER) {
          headers.set('x-api-key', secret);
        }
        if (typeof input === 'string' || input instanceof URL) {
          return baseFetch.call(this, input, { ...(init || {}), headers });
        }
        return baseFetch.call(this, new Request(input, { ...(init || {}), headers }));
      }
      return baseFetch.call(this, input, init);
    };
  }
  let currentFetch = wrapFetch(globalThis.fetch.bind(globalThis));
  Object.defineProperty(globalThis, 'fetch', {
    configurable: true,
    enumerable: true,
    get() {
      return currentFetch;
    },
    set(nextFetch) {
      currentFetch = wrapFetch(nextFetch);
    },
  });
}

function patchHttpModule(mod, defaultProto) {
  if (!secret || !baseUrlObj) return;
  const origRequest = mod.request.bind(mod);
  mod.request = function (...args) {
    let urlStr = '';
    let opts = null;
    if (typeof args[0] === 'string' || args[0] instanceof URL) {
      urlStr = String(args[0]);
      if (typeof args[1] === 'object' && args[1] !== null) opts = args[1];
    } else if (typeof args[0] === 'object' && args[0] !== null) {
      opts = args[0];
      const proto = opts.protocol || defaultProto;
      const host = opts.hostname || opts.host || '';
      const port = opts.port ? ':' + opts.port : '';
      const reqPath = opts.path || '/';
      urlStr = `${proto}//${host}${port}${reqPath}`;
    }
    if (opts && matchesUpstream(urlStr)) {
      const headers = { ...(opts.headers || {}) };
      for (const k of Object.keys(headers)) {
        if (String(headers[k]).includes(PLACEHOLDER)) {
          headers[k] = String(headers[k]).replaceAll(PLACEHOLDER, secret);
        }
      }
      opts.headers = headers;
    }
    return origRequest(...args);
  };
}
patchHttpModule(http, 'http:');
patchHttpModule(https, 'https:');
"""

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


def _is_valid_http_base_url(url: str) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port is not None and port <= 0:
        return False
    return True


def _is_node_script(path: Path) -> bool:
    if path.suffix.lower() in (".js", ".mjs", ".cjs"):
        return True
    try:
        with path.open("rb") as fh:
            first_line = fh.readline(256)
        return first_line.startswith(b"#!") and b"node" in first_line.lower()
    except OSError:
        return False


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


def _compose_stdin_prompt(
    *,
    message: str,
    page: PageContext | None,
    history: list[dict[str, Any]],
) -> str:
    """Compose the RPC stdin prompt carrying fenced page context & sanitized multi-turn history."""
    sections: list[str] = []
    fenced_page = format_untrusted_page_context(page)
    if fenced_page:
        sections.append(fenced_page)

    safe_history = sanitize_history_for_model(history, max_messages=8, max_chars_per_message=1500)
    if safe_history:
        history_lines = [f"{item['role']}: {item['content']}" for item in safe_history]
        sections.append(
            "Recent conversation history (reference only):\n"
            "<conversation_history>\n"
            + "\n".join(history_lines)
            + "\n</conversation_history>"
        )

    if sections:
        sections.append(f"Current user message:\n{message}")
        return "\n\n".join(sections)
    return message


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
        node_binary: str | None = None,
        safe_path: str = "/usr/local/bin:/usr/bin:/bin",
    ) -> None:
        super().__init__()
        self._command = [command] if isinstance(command, str) else list(command)
        if not self._command:
            raise ValueError("PiRpcBridge requires a non-empty command")
        self._provider = provider
        self._model = model
        self._api_key = api_key
        self._base_url = base_url.strip().rstrip("/")
        self._extension_path = (
            Path(extension_path)
            if extension_path is not None
            else Path(__file__).resolve().parent / "pi_extension.ts"
        )
        self._offline = bool(offline)
        self._timeout = float(timeout_seconds)
        self._use_node_preload_override = use_node_preload
        self._node_binary = node_binary
        self._safe_path = safe_path
        self._active_stops: dict[tuple[str, str], asyncio.Event] = {}

    def _resolve_launch_command(self) -> tuple[list[str], bool]:
        """Resolve CLI executable and determine whether Node ESM preload should wrap execution."""
        raw_cmd = list(self._command)
        first = raw_cmd[0]
        resolved_first = first if os.path.isabs(first) else (shutil.which(first) or first)
        first_path = Path(resolved_first)
        exe_name = first_path.name.lower()

        # Case 1: Caller explicitly passed [node, cli.js, ...]
        if exe_name == "node" or exe_name.startswith("node-"):
            use_preload = (
                self._use_node_preload_override if self._use_node_preload_override is not None else True
            )
            return [resolved_first, *raw_cmd[1:]], use_preload

        # Case 2: Caller passed a Node-shebang CLI entrypoint (e.g. `pi` or `/path/to/cli.js`)
        if first_path.is_file() and _is_node_script(first_path):
            use_preload = (
                self._use_node_preload_override if self._use_node_preload_override is not None else True
            )
            if use_preload:
                node_bin = self._node_binary or shutil.which("node")
                if not node_bin:
                    raise BridgeUnavailableError("Node runtime is required to launch Pi CLI")
                real_script = str(first_path.resolve())
                return [node_bin, real_script, *raw_cmd[1:]], True
            return [str(first_path.resolve()), *raw_cmd[1:]], False

        # Case 3: Non-Node executable (e.g. Python test stub or compiled binary)
        use_preload = bool(self._use_node_preload_override)
        return [resolved_first, *raw_cmd[1:]], use_preload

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
                    "baseUrl": self._base_url,
                    "api": "openai-completions",
                    "apiKey": _PLACEHOLDER_API_KEY,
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
        secret_fd: int | None,
    ) -> dict[str, str]:
        """Construct a strictly whitelisted environment — NEVER inherit os.environ, secrets, or bridge tokens."""
        env: dict[str, str] = {
            "HOME": str(home_dir),
            "TMPDIR": str(home_dir),
            "PI_CODING_AGENT_DIR": str(profile_dir),
            "LANG": "en_US.UTF-8",
            "PATH": self._safe_path,
        }
        if self._offline:
            env["PI_OFFLINE"] = "1"
        if secret_fd is not None:
            env["SITE_COPILOT_SECRET_FD"] = str(secret_fd)
        return env

    async def _spawn(
        self,
        *,
        extra_args: list[str],
        bridge_context: dict[str, Any] | None,
    ) -> tuple[asyncio.subprocess.Process, tempfile.TemporaryDirectory[str]]:
        cmd, use_preload = self._resolve_launch_command()
        if use_preload and not _is_valid_http_base_url(self._base_url):
            raise BridgeUnavailableError("PI_BASE_URL must be configured as a valid http(s) URL")

        scratch = tempfile.TemporaryDirectory(prefix="site-copilot-pi-")
        try:
            home_dir = Path(scratch.name)
            os.chmod(home_dir, 0o700)
            profile_dir = home_dir / "agent"
            profile_dir.mkdir(mode=0o700)
            workspace_dir = home_dir / "workspace"
            workspace_dir.mkdir(mode=0o700)

            # Write models.json with harmless placeholder key (NEVER real secret on disk)
            if self._base_url:
                models_path = profile_dir / "models.json"
                models_path.write_text(json.dumps(self._models_config()), encoding="utf-8")
                os.chmod(models_path, 0o600)

            # Write runtime metadata (upstream prefix) as 0o600 file inside 0o700 temp dir
            meta_path = profile_dir / "runtime-meta.json"
            meta_path.write_text(
                json.dumps({"upstream_base_url": self._base_url}),
                encoding="utf-8",
            )
            os.chmod(meta_path, 0o600)

            # Write per-turn bridge context (token + allowed tools) as 0o600 file, NEVER in env or argv!
            if bridge_context is not None:
                bridge_ctx_path = profile_dir / "bridge-context.json"
                bridge_ctx_path.write_text(
                    json.dumps(bridge_context, ensure_ascii=False),
                    encoding="utf-8",
                )
                os.chmod(bridge_ctx_path, 0o600)

            if use_preload and self._api_key:
                preload_uri = "data:text/javascript," + quote(_NODE_SECRET_PRELOAD)
                cmd = [cmd[0], "--import", preload_uri, *cmd[1:]]
            cmd.extend(extra_args)

            if self._api_key:
                secret_bytes = self._api_key.encode("utf-8")
                if not 0 < len(secret_bytes) <= 4096:
                    raise BridgeUnavailableError("Configured secret size out of bounds")
                read_fd, write_fd = os.pipe()
                try:
                    with os.fdopen(write_fd, "wb", buffering=0) as writer:
                        writer.write(secret_bytes)
                    env = self._build_env(
                        home_dir=home_dir,
                        profile_dir=profile_dir,
                        secret_fd=read_fd,
                    )
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        env=env,
                        cwd=str(workspace_dir),
                        pass_fds=(read_fd,),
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

        provider = req.settings.provider or self._provider
        model_id = req.settings.model or self._model
        allowed_specs = list(req.decision.allowed_tools)
        allowed_names = {t.name for t in allowed_specs}
        labels = {t.name: t.display_label for t in allowed_specs}

        # Static system prompt ONLY in argv (no page DOM text, no conversation history, no tokens)
        static_prompt = build_static_system_prompt(req.decision)

        bridge_token = ""
        bridge_context: dict[str, Any] | None = None
        proc: asyncio.subprocess.Process | None = None
        scratch: tempfile.TemporaryDirectory[str] | None = None
        stop_task: asyncio.Task[None] | None = None
        stderr_task: asyncio.Task[bytes] | None = None

        try:
            self._active_stops[key] = req.stop_event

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
                static_prompt,
            ]
            if req.settings.thinking:
                extra_args.extend(["--thinking", req.settings.thinking])

            if allowed_specs:
                if not self._extension_path.is_file():
                    raise BridgeUnavailableError("Bundled Pi tool extension file is missing")
                bridge_token = req.tool_bridge.mint_turn_token(
                    conversation_id=req.conversation_id,
                    principal=req.principal,
                    allowed_tools=allowed_names,
                    matched_skills=req.decision.matched_skills,
                )
                bridge_context = {
                    "bridge_url": req.loopback_base_url,
                    "bridge_token": bridge_token,
                    "allowed_tools": [t.to_schema_dict() for t in allowed_specs],
                    "skills": [s.id for s in req.decision.matched_skills],
                }
                extra_args.extend(["--extension", str(self._extension_path)])
                extra_args.extend(["--tools", ",".join(t.name for t in allowed_specs)])
            else:
                extra_args.append("--no-tools")

            stdin_prompt = _compose_stdin_prompt(
                message=req.message,
                page=req.page,
                history=req.history,
            )

            try:
                proc, scratch = await self._spawn(extra_args=extra_args, bridge_context=bridge_context)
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
                    await asyncio.sleep(1.0)
                except (asyncio.TimeoutError, BrokenPipeError, ConnectionResetError):
                    pass
                if proc is not None:
                    await _terminate_process(proc)

            stop_task = asyncio.create_task(_watch_stop())

            if req.stop_event.is_set():
                yield AgentEvent("stopped", {"reason": "user_aborted"})
                return

            await _send_cmd("prompt", message=stdin_prompt)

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
