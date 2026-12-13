<p align="center">
  <strong>简体中文</strong> | <a href="./README.en.md">English</a>
</p>

# site-copilot

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Zero-Dependency Web Component](https://img.shields.io/badge/Widget-Zero--Dependency%20Web%20Component-6366f1.svg)](#5-行-html-极速嵌入)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab.svg)](./pyproject.toml)
[![Bridges: Mock · OpenAI · Pi RPC](https://img.shields.io/badge/Bridges-Mock%20%7C%20OpenAI--Compatible%20%7C%20Pi%20RPC-10b981.svg)](#1-分钟跑通-fastapi-demo)

**轻量悬浮窗交互 + 页面感知 Skill 确定性路由 + 服务端写前硬确认护栏 + 可插拔 Agent 桥接。**

`site-copilot` 让你用 **5 行 HTML** 为任意网站嵌入一个零依赖、Shadow DOM 样式隔离的响应式 AI 悬浮窗助手，同时把**用户鉴权、权限剪枝、Skill 路由、写前确认令牌与模型凭据严格收口在服务端**。

<p align="center">
  <img src="./docs/images/demo-overview.png" alt="site-copilot 桌面端实拍：页面感知查询、工具执行状态、Trace 透视与追问推荐" width="100%" />
</p>

---

## 核心亮点

- **零依赖悬浮窗（`<site-copilot>`）**：原生 Web Component + Shadow DOM 样式隔离，不污染宿主样式；支持拖拽移动、8 方向自由缩放、SSE 流式输出、最多 5 条消息排队（支持 Stop / Interrupt）、可折叠 Trace 透视条与上下文感知追问预测。
- **确定性四态路由（`execute` / `ask` / `guide` / `general`）**：基于 `SKILL.md` 声明路由、意图、所需 Scope 与工具元数据，在服务端按用户真实权限先行剪枝，未授权工具绝不暴露给模型或子进程。
- **服务端写前硬确认护栏**：所有 `write` / `sensitive` 工具默认强制拦截并签发单次短时确认令牌（HMAC 签名 + TTL，绑定会话、用户、工具名与参数 SHA-256），确认时严格按服务端留存参数执行，防改参、防重放、防跨会话。
- **三模式可插拔后端**：内置零凭据 `MockAgentBridge`、`OpenAICompatibleBridge`（Chat Completions SSE + Function Calling）与沙箱化 `PiRpcBridge`（独立临时 `HOME` + 环境变量白名单 + 匿名管道 fd 注入密钥）。

### 四态确定性路由表

| 路由状态 | 触发条件 | 服务端行为 | 前端交互形态 |
| :--- | :--- | :--- | :--- |
| **`execute`** | 命中站内 Skill 且具备对应只读工具权限 | 仅暴露已授权只读工具，直接执行并返回结果 | 工具状态胶囊 + 结构化回答 + Trace 透视 |
| **`ask`** | 命中包含 `write` / `sensitive` 工具的 Skill 且具备权限 | 拦截直接写入，签发绑定参数的单次确认 Token | 渲染 **写前确认卡（Confirm & Run / Cancel）** |
| **`guide`** | 命中站内 Skill 或导航指引，但当前路由/权限无可执行工具 | 屏蔽全部工具，安全降级为只读操作指引 | 渲染 **步骤指引卡 + 安全站内跳转链接** |
| **`general`** | 与站内 Skill 无关的通用问答 | 屏蔽全部站内工具，直通通用助手模式 | 纯文本流式回答，不触发站内动作 |

---

## 三层极简架构

<p align="center">
  <img src="./docs/images/architecture.svg" alt="site-copilot 三层极简安全架构图" width="100%" />
</p>

- **Layer 1 · 前端悬浮窗（`packages/widget/`）**：纯原生 ESM，零第三方依赖；采集可见页面文本时自动排除密码框、隐藏节点、`contenteditable`、`[data-copilot-ignore]` 及敏感 URL 参数，且协议层拒绝客户端上报 `role`/`scope`。
- **Layer 2 · 路由与安全工具桥（`packages/server-py/site_copilot/`）**：加载 `SKILL.md`，执行服务端 `Principal` / `Scope` 过滤、`<untrusted_page_context>` XML 围栏防注入、写前硬确认门控、异常固定文案脱敏与并发限流。
- **Layer 3 · 可插拔 Agent 桥接（`packages/server-py/site_copilot/bridges/`）**：统一 `AgentBridge` 接口，凭据永不下发浏览器。

### 写操作安全闭环时序

```mermaid
sequenceDiagram
    autonumber
    actor User as 浏览器用户
    participant Widget as <site-copilot> (Layer 1)
    participant Server as Router & ToolBridge (Layer 2)
    participant Bridge as AgentBridge (Layer 3)

    User->>Widget: 发起写操作请求（如提交反馈）
    Widget->>Server: POST /conversations/{id}/messages (附 PageContext v1)
    Server->>Server: 服务端鉴权 + Scope 剪枝 → 路由判定 ask
    Server->>Bridge: 仅传入已授权工具 Schema + 围栏化页面上下文
    Bridge->>Server: 请求调用 write 工具
    Server-->>Widget: SSE: ui(confirm card + 单次确认 Token)
    User->>Widget: 核对参数并点击 Confirm & Run
    Widget->>Server: POST /conversations/{id}/confirm (token, approve=true)
    Server->>Server: 校验归属 / TTL / HMAC / 参数摘要并消费 Token
    Server-->>Widget: SSE: tool(done) + 服务端安全摘要
```

---

## 写前硬确认护栏实拍

当模型或子进程尝试触发写操作时，无论底层使用 `mock`、`openai` 还是 `pi`，服务端 `ToolBridge` 都会无条件拦截并下发确认卡；用户点击 **Confirm & Run** 后，服务端校验单次令牌并按服务端留存参数执行，仅返回安全摘要：

<p align="center">
  <img src="./docs/images/confirm-guardrail.png" alt="服务端写前硬确认护栏：拦截确认卡到安全执行闭环" width="100%" />
</p>

---

## 多主题与移动端自适应

内置 `classic`、`light`、`dark`、`auto` 四种主题模式，CSS 变量可继承宿主主题；视口宽度 `<= 760px` 时自动切换为全屏抽屉形态：

<p align="center">
  <img src="./docs/images/themes-and-mobile.png" alt="Classic、Light、Dark 三套主题与 390x844 移动端全屏形态" width="100%" />
</p>

---

## 5 行 HTML 极速嵌入

```html
<script type="module" src="/widget/site-copilot.js"></script>
<site-copilot
  endpoint="/api/copilot"
  context-root="main"
  trigger="floating"
  theme="auto"
></site-copilot>
```

可选：通过 `HostAdapter` 注入自定义上下文、站内跳转或 CSRF 请求头：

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

---

## 1 分钟跑通 FastAPI Demo

环境要求：**Python 3.11+**（运行前端单测需 Node.js 18+）。

```bash
pip install -e ".[dev]"
```

### 1. Mock 模式（默认，零凭据开箱体验）

无需配置任何 API Key，直接体验 `execute`、`ask`（写前硬确认）、`guide`、`general` 四态路由与追问推荐：

```bash
COPILOT_BRIDGE=mock \
uvicorn app:app --app-dir examples/fastapi-demo --host 127.0.0.1 --port 8000
```

浏览器打开 `http://127.0.0.1:8000/` 即可体验。

### 2. OpenAI 兼容模式

模型凭据仅保存在服务端环境变量中，绝不下发浏览器：

```bash
COPILOT_BRIDGE=openai \
OPENAI_API_KEY="your-api-key" \
OPENAI_BASE_URL="https://api.openai.com/v1" \
OPENAI_MODEL="gpt-4o-mini" \
uvicorn app:app --app-dir examples/fastapi-demo --host 127.0.0.1 --port 8000
```

### 3. Pi RPC 模式（沙箱子进程）

每次对话在独立临时 `HOME`（`0o700`）与严格环境变量白名单中运行，默认 `PI_OFFLINE=1`，通过匿名管道 fd 将密钥注入私有预加载闭包（不落盘、不进 `argv`、不进 `process.env`），并配合内置 `pi_extension.ts` 与回环短令牌安全调用站内工具：

```bash
COPILOT_BRIDGE=pi \
PI_COMMAND="pi" \
PI_PROVIDER="openai-compat" \
PI_BASE_URL="https://api.openai.com/v1" \
PI_MODEL="gpt-4o-mini" \
PI_API_KEY="your-api-key" \
uvicorn app:app --app-dir examples/fastapi-demo --host 127.0.0.1 --port 8000
```

> **生产鉴权提示**：`examples/fastapi-demo/app.py` 仅用于本机单用户评估（使用本地 Demo Cookie 与可选 `X-Demo-Role` 请求头）。在生产环境中接入 `mount_site_copilot()` 时，务必传入基于真实服务端登录态的 `principal_resolver`，为每位用户返回唯一的 `Principal.id` 与真实 `scopes`。

---

## 安全设计要点

完整威胁模型与防线细节见 [`SECURITY.md`](./SECURITY.md)：

1. **服务端身份与权限剪枝**：`PageContext v1` 协议禁止客户端传入 `role` / `scope`；未授权工具在进入模型前即被裁剪。
2. **提示词注入防线**：页面文本经前端脱敏 + 双端截断 + JSON 尖括号转义后包入 `<untrusted_page_context>` 围栏；Markdown 渲染仅用 `textContent` 构建 DOM，拒绝原始 HTML 与非 `http:`/`https:` 外链。
3. **硬性写前确认门控**：单次 Token 绑定 `conversation_id`、`principal_id`、`tool_name`、参数 SHA-256 与 TTL；确认时忽略客户端篡改的参数。
4. **错误脱敏与并发限流**：异常统一经 `redact_error()` 映射为固定错误码与文案，绝不泄漏本机路径、堆栈或密钥；内置会话串行锁与全局并发信号量，以及可选 `allowed_origins` / `csrf_validator` 钩子。

---

## 协议契约与项目目录

所有前后端通信契约均由 [`protocol/`](./protocol/) 下的版本化 JSON Schema 定义：

- [`protocol/page-context.schema.json`](./protocol/page-context.schema.json) — `PageContext v1`
- [`protocol/skill.schema.json`](./protocol/skill.schema.json) — `SkillDescriptor v1`
- [`protocol/agent-event.schema.json`](./protocol/agent-event.schema.json) — `AgentEvent v1`

```text
site-copilot/
├── packages/
│   ├── widget/                  # Layer 1：零依赖 Web Component 悬浮窗 (<site-copilot>)
│   │   ├── site-copilot.js      # 主组件、拖拽缩放、SSE 交互、队列与 Trace
│   │   ├── collector.js         # PageContext v1 安全采集器
│   │   ├── markdown.js          # 无 innerHTML 的安全 Markdown 渲染器
│   │   ├── sse.js               # 轻量 SSE 流解析器
│   │   └── styles.js            # Shadow DOM 样式与 4 套主题变量
│   └── server-py/site_copilot/  # Layer 2 + 3：Python 服务端核心与可插拔桥接
│       ├── fastapi_adapter.py   # 一行挂载 FastAPI 路由与 SSE 端点
│       ├── router.py            # 四态确定性路由器与防注入围栏
│       ├── tool_bridge.py       # 工具注册、Schema 校验、写前确认与回环短令牌
│       ├── security.py          # 确认令牌签发、错误脱敏、Origin/CSRF 与并发守卫
│       ├── skills.py            # SKILL.md 解析与加载器
│       ├── stores.py            # 内存 / JSONL 会话存储
│       └── bridges/             # Mock / OpenAI-Compatible / Pi RPC (+ pi_extension.ts)
├── examples/fastapi-demo/       # 开箱即用的多页 FastAPI 演示站点与示例 Skills
├── protocol/                    # PageContext / Skill / AgentEvent JSON Schemas
├── docs/images/                 # 实拍效果图与矢量架构图
└── tests/                       # Python (pytest) 与前端 (node --test) 自动化测试
```

---

## 本地测试

```bash
pytest -q
node --test tests/widget_test.mjs
```

## 开源协议

MIT — 详见 [`LICENSE`](./LICENSE)。
