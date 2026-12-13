# site-copilot

**Lightweight floating Web Component UI + Page Context & Skill Router + Pluggable Agent Bridge for any website.**

`site-copilot` lets you embed a responsive, Shadow-DOM-isolated AI assistant into any web app in 5 lines of HTML, while keeping **authorization, skill routing, write confirmation gates, and model credentials strictly on the server**.

## Architecture (3-Layer Minimal Stack)

```text
┌────────────────────────────────────────────────────────────────────────────┐
│ Layer 1 · Zero-Dependency Frontend Web Component (packages/widget/)        │
│   <site-copilot endpoint="/api/copilot" context-root="main" theme="auto">  │
│   Shadow DOM · Drag & 8-Dir Resize · SSE Stream · Confirm/Ask/Link/Guide   │
│   PageContext v1 Collector · Follow-up Predict · Queue (<=5) · Trace Bar   │
└──────────────────────────────────┬─────────────────────────────────────────┘
                                   │ HTTPS + SSE (AgentEvent v1)
┌──────────────────────────────────▼─────────────────────────────────────────┐
│ Layer 2 · Context & Skill Protocol + Tool Bridge (packages/server-py/)     │
│   SKILL.md Loader · Deterministic 4-State Router (execute/ask/guide/gen)   │
│   Server-Side Principal/Scope Pruning · Untrusted Page Text Fencing        │
│   Hard Write Confirmation Tokens · Loopback Per-Turn Tool Bridge           │
│   Fixed-Message Error Redaction · Serial Lock + Global Concurrency Limit   │
└──────────────────────────────────┬─────────────────────────────────────────┘
                                   │ AgentBridge Interface
┌──────────────────────────────────▼─────────────────────────────────────────┐
│ Layer 3 · Pluggable Agent Bridges (packages/server-py/site_copilot/bridges)│
│   • MockAgentBridge        (zero-dependency deterministic 4-state demo)    │
│   • OpenAICompatibleBridge (Chat Completions SSE + Function Calling)       │
│   • PiRpcBridge            (isolated HOME, env whitelist, pipe-fd secret)  │
└────────────────────────────────────────────────────────────────────────────┘
```

## 5-Line Frontend Integration

```html
<script type="module" src="/widget/site-copilot.js"></script>
<site-copilot
  endpoint="/api/copilot"
  context-root="main"
  trigger="floating"
  theme="auto"
></site-copilot>
```

Optional programmatic `HostAdapter` injection:

```js
const el = document.querySelector('site-copilot');
el.host = {
  getContext: () => ({ version: '1', route: location.hash || '/', title: document.title, text: '' }),
  navigate: (route) => { location.hash = route; },
  getHeaders: () => ({ 'X-CSRF-Token': window.__CSRF__ || '' }),
};
```

## Quick Start (FastAPI Demo)

Install dependencies (Python 3.11+):

```bash
pip install -e ".[dev]"
```

### 1. Mock Mode (Zero Credentials, Default)

Runs out of the box and demonstrates all 4 routing states (`execute`, `ask` with hard write confirmation, `guide`, and `general`) plus follow-up suggestions:

```bash
COPILOT_BRIDGE=mock uvicorn app:app --app-dir examples/fastapi-demo --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000/`.

### 2. OpenAI-Compatible Mode

Credentials stay strictly on the server and are never sent to the browser:

```bash
COPILOT_BRIDGE=openai \
OPENAI_API_KEY="your-api-key" \
OPENAI_BASE_URL="https://api.openai.com/v1" \
OPENAI_MODEL="gpt-4o-mini" \
uvicorn app:app --app-dir examples/fastapi-demo --host 127.0.0.1 --port 8000
```

### 3. Pi RPC Mode (Sandboxed Subprocess)

Runs each turn in an isolated temporary `HOME` with an environment variable whitelist, optional `PI_OFFLINE=1`, anonymous pipe secret passing into a private Node preload closure (never in argv, files, or `process.env`), a `0o600` per-turn bridge context file, and bundled `pi_extension.ts`:

```bash
COPILOT_BRIDGE=pi \
PI_COMMAND="pi" \
PI_PROVIDER="openai-compat" \
PI_BASE_URL="https://api.openai.com/v1" \
PI_MODEL="gpt-4o-mini" \
PI_API_KEY="your-api-key" \
uvicorn app:app --app-dir examples/fastapi-demo --host 127.0.0.1 --port 8000
```

> **Production Auth Notice**: `examples/fastapi-demo/app.py` uses an anonymous demo cookie plus an optional `X-Demo-Role` header strictly for single-user local evaluation. When embedding `mount_site_copilot()` into a production application, always pass a `principal_resolver` backed by your real server-side authentication session with a unique `Principal.id` per user.

## Protocol Contracts

All wire contracts are versioned JSON Schemas under [`protocol/`](protocol/):

- [`protocol/page-context.schema.json`](protocol/page-context.schema.json) — `PageContext v1` (`version`, `route`, `pageId`, `title`, `text`, `hints`; strictly rejects client-supplied roles/scopes).
- [`protocol/skill.schema.json`](protocol/skill.schema.json) — `SkillDescriptor v1` (`id`, `name`, `description`, `match`, `tools` with `risk` & `confirmation`, `guide`).
- [`protocol/agent-event.schema.json`](protocol/agent-event.schema.json) — `AgentEvent v1` (`meta`, `delta`, `tool`, `ui`, `status`, `stopped`, `done`, `error`).

## Running Tests

```bash
pytest -q
node --test tests/widget_test.mjs
```

## Security

See [`SECURITY.md`](SECURITY.md) for the threat model, server-side authorization rules, prompt-injection fencing, write confirmation tokens, and error redaction guarantees.

## License

MIT — see [`LICENSE`](LICENSE).
