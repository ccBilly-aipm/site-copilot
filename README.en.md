<p align="center">
  <a href="./README.md">简体中文</a> | <strong>English</strong>
</p>

# site-copilot

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Zero-Dependency Web Component](https://img.shields.io/badge/Widget-Zero--Dependency%20Web%20Component-6366f1.svg)](#5-line-frontend-integration)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab.svg)](./pyproject.toml)
[![Bridges: Mock · OpenAI · Pi RPC](https://img.shields.io/badge/Bridges-Mock%20%7C%20OpenAI--Compatible%20%7C%20Pi%20RPC-10b981.svg)](#quick-start-fastapi-demo)

**Lightweight floating Web Component UI + Page Context & Skill Router + Server-Side Write Confirmation Gate + Pluggable Agent Bridge for any website.**

`site-copilot` lets you embed a responsive, Shadow-DOM-isolated AI assistant into any web app in 5 lines of HTML, while keeping **authorization, skill routing, write confirmation gates, and model credentials strictly on the server**.

<p align="center">
  <img src="./docs/images/demo-overview.png" alt="site-copilot desktop demo showing page-aware query, tool status, trace bar, and follow-up suggestions" width="100%" />
</p>

## Deterministic 4-State Routing

| State | Trigger | Server Behavior | UI Presentation |
| :--- | :--- | :--- | :--- |
| **`execute`** | Matched site skill with authorized read-only tool(s) | Exposes only authorized read-only tools and runs directly | Tool status pill + structured answer + collapsible trace |
| **`ask`** | Matched skill targeting a `write` / `sensitive` tool | Blocks direct mutation and mints a single-use confirmation token | **Confirm & Run / Cancel** card with parameter preview |
| **`guide`** | Site/navigation intent with no executable tool for route/scopes | Masks all tools and falls back to safe documentation guidance | Step-by-step **Guide card** + safe in-site route links |
| **`general`** | Outside matched site skills | Masks all site tools and routes to general Q&A | Plain streaming response without site actions |

## Architecture (3-Layer Minimal Stack)

<p align="center">
  <img src="./docs/images/architecture.svg" alt="site-copilot three-layer security architecture" width="100%" />
</p>

- **Layer 1 · Zero-Dependency Frontend Web Component (`packages/widget/`)**: `<site-copilot>` with Shadow DOM isolation, drag & 8-direction resize, SSE streaming, confirm/guide/link cards, `PageContext v1` collector, follow-up prediction, queue (`<= 5`), and collapsible trace bar.
- **Layer 2 · Context & Skill Protocol + Tool Bridge (`packages/server-py/site_copilot/`)**: `SKILL.md` loader, deterministic 4-state router, server-side `Principal`/`Scope` pruning, `<untrusted_page_context>` XML fencing, hard write confirmation tokens, loopback per-turn tool bridge, fixed-message error redaction, and per-conversation serial lock + global concurrency limit.
- **Layer 3 · Pluggable Agent Bridges (`packages/server-py/site_copilot/bridges/`)**: `MockAgentBridge`, `OpenAICompatibleBridge` (Chat Completions SSE + Function Calling), and sandboxed `PiRpcBridge` (isolated temp `HOME`, env whitelist, anonymous pipe-fd secret injection, bundled `pi_extension.ts`).

## Hard Write Confirmation Guardrail

All `write` and `sensitive` tools are unconditionally intercepted by `ToolBridge` regardless of which bridge initiated the call. Confirmation tokens are single-use, HMAC-signed, TTL-bound, and tied to `conversation_id`, `principal_id`, `tool_name`, and the SHA-256 digest of server-stored arguments:

<p align="center">
  <img src="./docs/images/confirm-guardrail.png" alt="Server-side hard write confirmation gate: confirm card before execution and safe summary after approval" width="100%" />
</p>

## Themes & Mobile Responsive Drawer

Built-in `classic`, `light`, `dark`, and `auto` themes with Shadow DOM style isolation, automatically switching to a full-screen drawer on narrow viewports (`<= 760px`):

<p align="center">
  <img src="./docs/images/themes-and-mobile.png" alt="Classic, Light, Dark themes and 390x844 mobile full-screen drawer" width="100%" />
</p>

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
const el = document.querySelector("site-copilot");
el.host = {
  getContext: () => ({
    version: "1",
    route: location.hash || "/",
    title: document.title,
    text: "",
  }),
  navigate: (route) => {
    location.hash = route;
  },
  getHeaders: () => ({ "X-CSRF-Token": window.__CSRF__ || "" }),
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

All wire contracts are versioned JSON Schemas under [`protocol/`](./protocol/):

- [`protocol/page-context.schema.json`](./protocol/page-context.schema.json) — `PageContext v1` (`version`, `route`, `pageId`, `title`, `text`, `hints`; strictly rejects client-supplied roles/scopes).
- [`protocol/skill.schema.json`](./protocol/skill.schema.json) — `SkillDescriptor v1` (`id`, `name`, `description`, `match`, `tools` with `risk` & `confirmation`, `guide`).
- [`protocol/agent-event.schema.json`](./protocol/agent-event.schema.json) — `AgentEvent v1` (`meta`, `delta`, `tool`, `ui`, `status`, `stopped`, `done`, `error`).

## Running Tests

```bash
pytest -q
node --test tests/widget_test.mjs
```

## Security

See [`SECURITY.md`](./SECURITY.md) for the threat model, server-side authorization rules, prompt-injection fencing, write confirmation tokens, and error redaction guarantees.

## License

MIT — see [`LICENSE`](./LICENSE).
