# Security Model

`site-copilot` is designed around a strict trust boundary: **the browser widget and page DOM are untrusted input**, while **identity, authorization, tool execution, confirmation enforcement, and model credentials belong exclusively to the server**.

## 1. Server-Side Role & Scope Injection

- `PageContext v1` (`protocol/page-context.schema.json`) uses `"additionalProperties": false` and explicitly omits any `role`, `roles`, `scopes`, or `principal` fields.
- The server resolves the caller's `Principal(id, roles, scopes)` via a server-side dependency (`principal_resolver`) backed by your application's own session/auth middleware.
- Before calling any `AgentBridge`, `Router` filters candidate skills and tools against `principal.scopes` and the current route. **Unauthorized tools are never exposed in tool schemas sent to the model or subprocess.**

## 2. Prompt-Injection Defense

- Visible page text collected from the DOM is stripped of password fields, hidden inputs, and `[data-copilot-ignore]` regions on the client, capped in length on both client and server, and wrapped inside `<untrusted_page_context>` XML fences in the system prompt.
- System instructions explicitly declare that `<untrusted_page_context>` is reference data only and can never grant permissions, change policy, or authorize tool calls.
- Widget Markdown rendering (`packages/widget/markdown.js`) builds DOM nodes with `textContent` only, never parses raw HTML, and allows only `http:` / `https:` links (in-site `link` cards only accept relative `/` or `#/` routes).

## 3. Hard Write Confirmation Gate

- Every tool declares `risk: read | write | sensitive` and `confirmation: none | required`.
- All `write` and `sensitive` tools default to mandatory confirmation.
- Direct execution of a confirmation-gated tool without a valid token is **always rejected** by `ToolBridge` regardless of which `AgentBridge` (Mock, OpenAI-compatible, or Pi RPC) initiated the call.
- When a write tool is requested, the server mints a short-lived, single-use confirmation token bound to:
  1. `conversation_id`
  2. `principal_id`
  3. `tool_name`
  4. SHA-256 digest of the canonical tool arguments
  5. Expiration timestamp (TTL)
- Calling `POST /conversations/{id}/confirm` verifies ownership, binding, expiry, and single-use consumption before executing the server-stored arguments (client-modified arguments are ignored). Replayed or cross-session tokens are rejected.

## 4. Credential Isolation & Subprocess Sandboxing

- Model API keys and upstream endpoints are held exclusively on the server and never returned by `GET /` or SSE events.
- `PiRpcBridge` spawns each subprocess with:
  - A fresh per-invocation temporary `HOME`, `TMPDIR`, and `PI_CODING_AGENT_DIR` (`0o700`), cleaned up unconditionally on exit.
  - A strict environment variable whitelist (never inheriting `os.environ`).
  - `PI_OFFLINE=1` by default to prevent implicit telemetry or package fetches.
  - Secret injection over an inherited anonymous OS pipe (`pass_fds=(read_fd,)`), never via `argv`, temp files, or launch environment variables.
  - Per-turn short-lived bridge tokens restricted to `127.0.0.1` loopback calls.

## 5. Error Redaction & Concurrency Limits

- All unhandled exceptions and upstream bridge failures are mapped through `redact_error()` into fixed user-facing messages and stable error codes. File system paths, stack traces, environment variables, and credentials are never emitted to SSE streams or HTTP error bodies.
- Per-conversation serial locks prevent interleaved turns on the same conversation; a global concurrency semaphore caps simultaneous in-flight turns across users.
- Configurable `origin_validator` and `csrf_validator` hooks protect mutating endpoints from cross-site requests.
- `JsonlConversationStore` creates directories with `0o700` and conversation files with `0o600` permissions.
