// <site-copilot> zero-dependency Shadow DOM Web Component (Layer 1).
import { collectPageContext } from "./collector.js";
import { copyText, isSafeInSiteRoute, renderMarkdown } from "./markdown.js";
import { createSSEParser } from "./sse.js";
import { WIDGET_STYLES } from "./styles.js";

const LAYOUT_STORAGE_KEY = "site-copilot-layout-v1";
const MAX_QUEUE = 5;

const ICONS = {
  spark:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3 1.4 4.6L18 9l-4.6 1.4L12 15l-1.4-4.6L6 9l4.6-1.4L12 3Z"/><path d="m19 15 .7 2.3L22 18l-2.3.7L19 21l-.7-2.3L16 18l2.3-.7L19 15Z"/></svg>',
  dots:
    '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg>',
  close:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>',
  settings:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4V21a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-1.6v-.2h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z"/></svg>',
  plus:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
  history:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/></svg>',
  copy:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="8" y="8" width="11" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h2"/></svg>',
  back:
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>',
};

function clamp(val, min, max) {
  return Math.min(Math.max(val, min), Math.max(min, max));
}

function randomTurnId() {
  if (globalThis.crypto?.randomUUID) {
    return globalThis.crypto.randomUUID().replaceAll("-", "");
  }
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
}

export class SiteCopilotElement extends HTMLElement {
  static observedAttributes = ["endpoint", "context-root", "trigger", "theme", "title"];

  constructor() {
    super();
    this._hostAdapter = null;
    this._loaded = false;
    this._loading = false;
    this._busy = false;
    this._contextEnabled = true;
    this._models = [];
    this._config = null;
    this._conversations = [];
    this._activeId = "";
    this._messages = [];
    this._queue = [];
    this._queuePaused = false;
    this._queueNotice = "";
    this._editing = null;
    this._turn = null;
    this._suggestions = [];
    this._predicting = false;
    this._predictionController = null;
    this._statusText = "";
    this._renderQueued = false;
    this._toastTimer = null;
    this._layout = { x: 0, y: 48, w: 384, h: 640 };
    this._drag = null;
    this._resizing = null;
    this._contextObserver = null;
    this._contextRefreshTimer = null;
    this._mediaDark = globalThis.matchMedia?.("(prefers-color-scheme: dark)") || null;

    this._onThemeMediaChange = () => this._syncTheme();
    this._onRouteChange = () => {
      this._updateContextChip();
      this._scheduleContextRefresh();
    };
    this._onResize = () => {
      this._clampLayout();
      this._applyLayout();
    };
    this._onKeyDown = (event) => {
      if (event.key !== "Escape" || this._panel.hidden) return;
      if (!this._subview.hidden) {
        this._closeSubview();
      } else if (!this._menu.hidden) {
        this._closeMenu();
      } else {
        this.close();
      }
    };

    this.attachShadow({ mode: "open" });
    this._buildDom();
  }

  get host() {
    return this._hostAdapter;
  }

  set host(adapter) {
    this._hostAdapter = adapter && typeof adapter === "object" ? adapter : null;
    this._updateContextChip();
  }

  get endpoint() {
    return (this.getAttribute("endpoint") || "/api/copilot").replace(/\/$/, "");
  }

  get contextRoot() {
    return this.getAttribute("context-root") || "main";
  }

  get triggerMode() {
    return this.getAttribute("trigger") || "floating";
  }

  get themeMode() {
    return this.getAttribute("theme") || "auto";
  }

  connectedCallback() {
    this._syncTheme();
    this._syncTrigger();
    this._loadLayout();
    this._updateContextChip();
    this._observeContextRoot();
    this._mediaDark?.addEventListener?.("change", this._onThemeMediaChange);
    globalThis.addEventListener("hashchange", this._onRouteChange);
    globalThis.addEventListener("popstate", this._onRouteChange);
    globalThis.addEventListener("resize", this._onResize);
    document.addEventListener("keydown", this._onKeyDown);
  }

  disconnectedCallback() {
    this._turn?.controller?.abort();
    this._predictionController?.abort();
    this._contextObserver?.disconnect();
    this._contextObserver = null;
    clearTimeout(this._contextRefreshTimer);
    this._mediaDark?.removeEventListener?.("change", this._onThemeMediaChange);
    globalThis.removeEventListener("hashchange", this._onRouteChange);
    globalThis.removeEventListener("popstate", this._onRouteChange);
    globalThis.removeEventListener("resize", this._onResize);
    document.removeEventListener("keydown", this._onKeyDown);
  }

  attributeChangedCallback(name) {
    if (name === "theme") this._syncTheme();
    if (name === "trigger") this._syncTrigger();
    if (name === "context-root") {
      this._observeContextRoot();
      this._updateContextChip();
    }
    if (name === "title" && this._titleEl) {
      this._titleEl.textContent = this.getAttribute("title") || "Site Copilot";
    }
  }

  refreshContext() {
    this._updateContextChip();
  }

  _scheduleContextRefresh() {
    clearTimeout(this._contextRefreshTimer);
    this._contextRefreshTimer = setTimeout(() => {
      this._updateContextChip();
    }, 30);
  }

  _observeContextRoot() {
    this._contextObserver?.disconnect();
    this._contextObserver = null;
    if (typeof MutationObserver !== "function") return;
    const target =
      document.querySelector(this.contextRoot) || document.querySelector("main") || document.body;
    if (!target) return;
    this._contextObserver = new MutationObserver(() => {
      this._scheduleContextRefresh();
    });
    this._contextObserver.observe(target, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["data-page-id", "data-section"],
    });
  }

  open() {
    this._panel.hidden = false;
    this._fab.hidden = true;
    this._closeMenu();
    this._clampLayout();
    this._applyLayout();
    this._updateContextChip();
    this._updateComposer();
    if (!this._loaded) {
      void this._loadState();
    } else {
      this._renderMessages();
    }
    this._input.focus();
  }

  close() {
    this._closeMenu();
    this._closeSubview();
    this._panel.hidden = true;
    this._syncTrigger();
  }

  toggle() {
    if (this._panel.hidden) this.open();
    else this.close();
  }

  _buildDom() {
    const style = document.createElement("style");
    style.textContent = WIDGET_STYLES;

    const root = document.createElement("div");
    root.className = "sc-root";
    const titleText = this.getAttribute("title") || "Site Copilot";

    root.innerHTML = `
      <button type="button" class="sc-fab" id="sc-fab" aria-label="Open Assistant">
        ${ICONS.spark}<span>Copilot</span>
      </button>
      <aside id="sc-panel" class="sc-panel" role="dialog" aria-modal="false" aria-labelledby="sc-title" hidden>
        <header id="sc-head" class="sc-head">
          <div class="sc-brand">
            <span id="sc-title"></span>
            <span class="sc-badge" id="sc-engine-badge">AI</span>
          </div>
          <div class="sc-head-actions">
            <button type="button" id="sc-more" class="sc-icon" aria-label="Menu" aria-expanded="false" aria-controls="sc-menu">${ICONS.dots}</button>
            <button type="button" id="sc-close" class="sc-icon" aria-label="Close">${ICONS.close}</button>
          </div>
        </header>
        <div id="sc-menu" class="sc-menu" hidden>
          <button type="button" data-action="new">${ICONS.plus}New Conversation</button>
          <button type="button" data-action="history">${ICONS.history}History</button>
          <button type="button" data-action="settings">${ICONS.settings}Model Settings</button>
          <small id="sc-menu-model">Connecting…</small>
        </div>
        <div id="sc-main" class="sc-main">
          <div id="sc-thread" class="sc-thread" aria-live="polite"></div>
          <form id="sc-form" class="sc-composer">
            <section id="sc-queue" class="sc-queue" aria-label="Queued messages" hidden></section>
            <button id="sc-context" type="button" class="sc-context" aria-pressed="true" title="Attach current page context">
              <span id="sc-context-label">Page context</span><b>×</b>
            </button>
            <div class="sc-input-box">
              <label for="sc-input" class="sc-sr-only">Message</label>
              <textarea id="sc-input" rows="1" maxlength="12000" placeholder="Ask about this page or anything else…"></textarea>
              <div class="sc-composer-row">
                <span id="sc-status" class="sc-status-line"></span>
                <div class="sc-composer-actions">
                  <button id="sc-edit-cancel" class="sc-secondary" type="button" hidden>Cancel</button>
                  <button id="sc-interrupt" class="sc-secondary" type="button" hidden>Interrupt</button>
                  <button id="sc-stop" class="sc-stop" type="button" hidden>Stop</button>
                  <button id="sc-send" class="sc-send" type="submit" disabled>Send</button>
                </div>
              </div>
            </div>
          </form>
        </div>
        <section id="sc-subview" class="sc-subview" hidden>
          <div class="sc-subview-head">
            <button id="sc-back" type="button" class="sc-icon" aria-label="Back">${ICONS.back}</button>
            <h2 id="sc-subview-title"></h2>
          </div>
          <div id="sc-subview-body" class="sc-subview-body"></div>
        </section>
        <div id="sc-toast" class="sc-toast" role="status" hidden></div>
        ${["t", "b", "l", "r", "tl", "tr", "bl", "br"]
          .map((dir) => `<div class="sc-resizer" data-dir="${dir}" aria-hidden="true"></div>`)
          .join("")}
      </aside>
    `;

    this.shadowRoot.append(style, root);
    const q = (id) => this.shadowRoot.getElementById(id);
    this._fab = q("sc-fab");
    this._panel = q("sc-panel");
    this._head = q("sc-head");
    this._titleEl = q("sc-title");
    this._titleEl.textContent = titleText;
    this._engineBadge = q("sc-engine-badge");
    this._moreBtn = q("sc-more");
    this._closeBtn = q("sc-close");
    this._menu = q("sc-menu");
    this._menuModel = q("sc-menu-model");
    this._main = q("sc-main");
    this._thread = q("sc-thread");
    this._form = q("sc-form");
    this._queueBox = q("sc-queue");
    this._contextBtn = q("sc-context");
    this._contextLabel = q("sc-context-label");
    this._input = q("sc-input");
    this._statusEl = q("sc-status");
    this._editCancelBtn = q("sc-edit-cancel");
    this._interruptBtn = q("sc-interrupt");
    this._stopBtn = q("sc-stop");
    this._sendBtn = q("sc-send");
    this._subview = q("sc-subview");
    this._subviewTitle = q("sc-subview-title");
    this._subviewBody = q("sc-subview-body");
    this._backBtn = q("sc-back");
    this._toastEl = q("sc-toast");
    this._predictionsBox = document.createElement("div");
    this._predictionsBox.className = "sc-predictions";

    this._bindEvents();
  }

  _bindEvents() {
    this._fab.onclick = () => this.open();
    this._closeBtn.onclick = () => this.close();
    this._moreBtn.onclick = () => {
      const opening = this._menu.hidden;
      this._menu.hidden = !opening;
      this._moreBtn.setAttribute("aria-expanded", String(opening));
    };
    this._menu.onclick = (event) => {
      const btn = event.target.closest("[data-action]");
      if (!btn) return;
      const action = btn.dataset.action;
      if (action === "new") this._newConversation();
      else if (action === "history") this._showSubview("history");
      else if (action === "settings") this._showSubview("settings");
    };
    this._backBtn.onclick = () => this._closeSubview();
    this._contextBtn.onclick = () => {
      this._contextEnabled = !this._contextEnabled;
      this._updateContextChip();
    };
    this._form.onsubmit = (event) => {
      event.preventDefault();
      this._send();
    };
    this._stopBtn.onclick = () => this._requestStop(true);
    this._interruptBtn.onclick = () => this._send(undefined, true);
    this._editCancelBtn.onclick = () => {
      this._finishEditing(false);
      this._input.focus();
      this._drainQueue();
    };
    this._input.addEventListener("input", () => this._resizeInput());
    this._input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        this._send();
      }
    });

    this.shadowRoot.addEventListener("click", (event) => {
      if (!this._menu.hidden && !event.target.closest("#sc-menu") && !event.target.closest("#sc-more")) {
        this._closeMenu();
      }
    });

    // Drag header
    this._head.addEventListener("pointerdown", (event) => {
      if (this._isMobile() || event.target.closest("button") || event.button !== 0) return;
      event.preventDefault();
      this._drag = { px: event.clientX, py: event.clientY, x: this._layout.x, y: this._layout.y };
      this._head.classList.add("is-dragging");
      this._head.setPointerCapture(event.pointerId);
    });
    this._head.addEventListener("pointermove", (event) => {
      if (!this._drag) return;
      this._layout.x = clamp(this._drag.x + event.clientX - this._drag.px, 8, innerWidth - this._layout.w - 8);
      this._layout.y = clamp(this._drag.y + event.clientY - this._drag.py, 8, innerHeight - this._layout.h - 8);
      this._applyLayout();
    });
    const endDrag = () => {
      if (!this._drag) return;
      this._drag = null;
      this._snapLayout();
      this._applyLayout();
      this._saveLayout();
      this._head.classList.remove("is-dragging");
    };
    this._head.addEventListener("pointerup", endDrag);
    this._head.addEventListener("pointercancel", endDrag);

    // 8-direction resizers
    this.shadowRoot.querySelectorAll(".sc-resizer").forEach((handle) => {
      handle.addEventListener("pointerdown", (event) => {
        if (this._isMobile()) return;
        event.preventDefault();
        event.stopPropagation();
        this._resizing = { dir: handle.dataset.dir, px: event.clientX, py: event.clientY, ...this._layout };
        handle.setPointerCapture(event.pointerId);
      });
      handle.addEventListener("pointermove", (event) => {
        if (!this._resizing) return;
        const dx = event.clientX - this._resizing.px;
        const dy = event.clientY - this._resizing.py;
        const dir = this._resizing.dir;
        const minW = Math.min(300, innerWidth - 16);
        const minH = Math.min(360, innerHeight - 16);
        if (dir.includes("r")) this._layout.w = clamp(this._resizing.w + dx, minW, innerWidth - this._resizing.x - 8);
        if (dir.includes("b")) this._layout.h = clamp(this._resizing.h + dy, minH, innerHeight - this._resizing.y - 8);
        if (dir.includes("l")) {
          this._layout.w = clamp(this._resizing.w - dx, minW, this._resizing.x + this._resizing.w - 8);
          this._layout.x = this._resizing.x + this._resizing.w - this._layout.w;
        }
        if (dir.includes("t")) {
          this._layout.h = clamp(this._resizing.h - dy, minH, this._resizing.y + this._resizing.h - 8);
          this._layout.y = this._resizing.y + this._resizing.h - this._layout.h;
        }
        this._applyLayout();
      });
      const endResize = () => {
        if (!this._resizing) return;
        this._resizing = null;
        this._clampLayout();
        this._applyLayout();
        this._saveLayout();
      };
      handle.addEventListener("pointerup", endResize);
      handle.addEventListener("pointercancel", endResize);
    });
  }

  _syncTheme() {
    const mode = this.themeMode;
    let resolved = "dark";
    if (mode === "light" || mode === "dark" || mode === "classic") {
      resolved = mode;
    } else {
      resolved = this._mediaDark?.matches ? "dark" : "light";
    }
    this.dataset.resolvedTheme = resolved;
  }

  _syncTrigger() {
    const showFab = this.triggerMode !== "none" && this._panel.hidden;
    this._fab.hidden = !showFab;
  }

  _isMobile() {
    return Boolean(globalThis.matchMedia?.("(max-width: 760px)")?.matches);
  }

  _clampLayout() {
    if (this._isMobile()) return;
    const minW = Math.min(300, innerWidth - 16);
    const minH = Math.min(360, innerHeight - 16);
    this._layout.w = clamp(Number(this._layout.w) || 384, minW, innerWidth - 16);
    this._layout.h = clamp(Number(this._layout.h) || 640, minH, innerHeight - 16);
    this._layout.x = clamp(Number(this._layout.x) || innerWidth - this._layout.w - 16, 8, innerWidth - this._layout.w - 8);
    this._layout.y = clamp(Number(this._layout.y) || 48, 8, innerHeight - this._layout.h - 8);
  }

  _applyLayout() {
    if (this._isMobile()) {
      this._panel.style.cssText = "";
      return;
    }
    this._panel.style.left = `${this._layout.x}px`;
    this._panel.style.top = `${this._layout.y}px`;
    this._panel.style.width = `${this._layout.w}px`;
    this._panel.style.height = `${this._layout.h}px`;
  }

  _snapLayout() {
    if (this._layout.x < 28) this._layout.x = 14;
    else if (this._layout.x + this._layout.w > innerWidth - 28) this._layout.x = innerWidth - this._layout.w - 14;
    if (this._layout.y < 28) this._layout.y = 14;
    else if (this._layout.y + this._layout.h > innerHeight - 28) this._layout.y = innerHeight - this._layout.h - 14;
    this._clampLayout();
  }

  _loadLayout() {
    try {
      const saved = JSON.parse(localStorage.getItem(LAYOUT_STORAGE_KEY) || "null");
      if (saved && ["x", "y", "w", "h"].every((k) => Number.isFinite(saved[k]))) {
        this._layout = saved;
      }
    } catch {
      // Ignore storage access errors
    }
    this._layout.x = this._layout.x || Math.max(8, innerWidth - this._layout.w - 16);
    this._layout.y = this._layout.y || 48;
    this._clampLayout();
    this._applyLayout();
  }

  _saveLayout() {
    try {
      localStorage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify(this._layout));
    } catch {
      // Ignore storage quota errors
    }
  }

  _toast(message) {
    this._toastEl.textContent = String(message || "");
    this._toastEl.hidden = !message;
    clearTimeout(this._toastTimer);
    if (message) {
      this._toastTimer = setTimeout(() => {
        this._toastEl.hidden = true;
      }, 3200);
    }
  }

  _getPageContext() {
    if (typeof this._hostAdapter?.getContext === "function") {
      const custom = this._hostAdapter.getContext();
      if (custom && typeof custom === "object") {
        return {
          version: "1",
          route: typeof custom.route === "string" && custom.route ? custom.route : "/",
          pageId: typeof custom.pageId === "string" ? custom.pageId : "",
          title: typeof custom.title === "string" ? custom.title : "",
          text: typeof custom.text === "string" ? custom.text.slice(0, 8000) : "",
          hints: custom.hints && typeof custom.hints === "object" ? custom.hints : {},
        };
      }
    }
    return collectPageContext({ contextRoot: this.contextRoot });
  }

  _updateContextChip() {
    const ctx = this._getPageContext();
    this._contextBtn.setAttribute("aria-pressed", String(this._contextEnabled));
    this._contextLabel.textContent = this._contextEnabled
      ? `Context: ${ctx.title || ctx.route}`
      : "Page context off";
    this._contextBtn.querySelector("b").textContent = this._contextEnabled ? "×" : "+";
  }

  _requestHeaders() {
    const extra = typeof this._hostAdapter?.getHeaders === "function" ? this._hostAdapter.getHeaders() : {};
    return {
      "Content-Type": "application/json",
      ...(extra && typeof extra === "object" ? extra : {}),
    };
  }

  async _api(path, options = {}) {
    const response = await fetch(`${this.endpoint}${path}`, {
      credentials: "same-origin",
      ...options,
      headers: {
        ...this._requestHeaders(),
        ...(options.headers || {}),
      },
    });
    const text = await response.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { detail: text };
    }
    if (!response.ok) {
      throw new Error(data.detail || data.message || `Request failed (${response.status})`);
    }
    return data;
  }

  _modelLabel() {
    if (!this._config?.model) return "Default model";
    return this._config.thinking
      ? `${this._config.model} · ${this._config.thinking}`
      : this._config.model;
  }

  _updateComposer() {
    const hasText = Boolean(this._input.value.trim());
    this._sendBtn.disabled = !this._loaded || !hasText;
    this._sendBtn.textContent = this._editing
      ? "Save"
      : this._busy || this._queue.length
        ? "Queue"
        : "Send";
    this._interruptBtn.hidden = !this._busy || !hasText || Boolean(this._editing);
    this._interruptBtn.disabled = Boolean(this._turn?.stopRequested);
    this._stopBtn.hidden = !this._busy || Boolean(this._editing);
    this._stopBtn.disabled = Boolean(this._turn?.stopRequested);
    this._stopBtn.textContent = this._turn?.stopRequested ? "Stopping" : "Stop";
    this._editCancelBtn.hidden = !this._editing;
    this._statusEl.textContent = this._statusText || this._modelLabel();
    this._menuModel.textContent = this._modelLabel();
  }

  _resizeInput() {
    this._input.style.height = "24px";
    this._input.style.height = `${Math.min(this._input.scrollHeight, 120)}px`;
    this._updateComposer();
  }

  _closeMenu() {
    this._menu.hidden = true;
    this._moreBtn.setAttribute("aria-expanded", "false");
  }

  _closeSubview() {
    this._subview.hidden = true;
    this._main.inert = false;
    this._subviewBody.replaceChildren();
  }

  _navigate(route) {
    if (!isSafeInSiteRoute(route)) {
      this._toast("Blocked unsafe navigation target");
      return;
    }
    if (typeof this._hostAdapter?.navigate === "function") {
      this._hostAdapter.navigate(route);
      setTimeout(() => this._updateContextChip(), 40);
      return;
    }
    if (route.startsWith("#/")) {
      globalThis.location.hash = route;
    } else {
      globalThis.location.assign(route);
    }
    setTimeout(() => this._updateContextChip(), 40);
  }

  async _loadState(force = false) {
    if (this._loading || (this._loaded && !force)) return;
    this._loading = true;
    try {
      const data = await this._api("");
      this._models = data.models || [];
      this._conversations = data.conversations || [];
      this._config = data.settings || null;
      this._engineBadge.textContent = data.engine || "AI";
      this._loaded = true;
      this._renderMessages();
      this._updateComposer();
    } catch (error) {
      this._toast(error.message);
      if (!this._messages.length) {
        this._thread.replaceChildren();
        const box = document.createElement("div");
        box.className = "sc-welcome-card";
        const p = document.createElement("p");
        p.textContent = `Unable to connect: ${error.message}`;
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "sc-btn";
        retry.textContent = "Retry";
        retry.onclick = () => this._loadState(true);
        box.append(p, retry);
        this._thread.append(box);
      }
    } finally {
      this._loading = false;
    }
  }

  _newConversation() {
    if (this._busy || this._queue.length) {
      this._toast("Finish or clear queued messages first");
      return;
    }
    this._activeId = "";
    this._messages = [];
    this._clearPredictions();
    this._statusText = "";
    this._closeSubview();
    this._closeMenu();
    this._renderMessages();
    this._updateComposer();
    this._input.focus();
  }

  _showSubview(type) {
    this._closeMenu();
    this._subview.hidden = false;
    this._main.inert = true;
    this._subviewTitle.textContent = type === "history" ? "History" : "Model Settings";
    if (type === "history") this._renderHistory();
    else this._renderSettings();
    this._backBtn.focus();
  }

  _renderHistory() {
    this._subviewBody.replaceChildren();
    if (!this._conversations.length) {
      const empty = document.createElement("p");
      empty.textContent = "No previous conversations yet.";
      this._subviewBody.append(empty);
      return;
    }
    const list = document.createElement("div");
    list.className = "sc-history-list";
    for (const conv of this._conversations) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sc-history-item" + (conv.id === this._activeId ? " active" : "");
      const title = document.createElement("strong");
      title.textContent = conv.title || "Conversation";
      const meta = document.createElement("small");
      const ts = conv.updated ? new Date(conv.updated * 1000).toLocaleString() : "";
      meta.textContent = [ts, conv.model].filter(Boolean).join(" · ");
      btn.append(title, meta);
      btn.onclick = () => this._openConversation(conv.id, btn);
      list.append(btn);
    }
    this._subviewBody.append(list);
  }

  async _openConversation(id, button) {
    if (this._busy || this._queue.length) {
      this._toast("Finish active turn before switching conversations");
      return;
    }
    button.disabled = true;
    try {
      const data = await this._api(`/conversations/${encodeURIComponent(id)}`);
      this._activeId = id;
      this._messages = data.messages || [];
      this._clearPredictions();
      this._statusText = "";
      this._closeSubview();
      this._renderMessages();
      this._updateComposer();
    } catch (error) {
      this._toast(error.message);
    } finally {
      button.disabled = false;
    }
  }

  _renderSettings() {
    this._subviewBody.replaceChildren();
    if (!this._models.length) {
      const empty = document.createElement("p");
      empty.textContent = "No models advertised by server.";
      this._subviewBody.append(empty);
      return;
    }
    const form = document.createElement("form");
    form.className = "sc-settings-form";

    const label = document.createElement("label");
    label.textContent = "Model";
    const select = document.createElement("select");
    this._models.forEach((m, idx) => {
      const opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = `${m.provider} / ${m.name || m.id}`;
      if (this._config && m.provider === this._config.provider && m.id === this._config.model) {
        opt.selected = true;
      }
      select.append(opt);
    });

    const thinkLabel = document.createElement("label");
    thinkLabel.textContent = "Reasoning Effort";
    const thinkSelect = document.createElement("select");
    for (const level of ["", "off", "low", "medium", "high"]) {
      const opt = document.createElement("option");
      opt.value = level;
      opt.textContent = level || "Default";
      if ((this._config?.thinking || "") === level) opt.selected = true;
      thinkSelect.append(opt);
    }

    const actions = document.createElement("div");
    actions.className = "sc-card-actions";
    const saveBtn = document.createElement("button");
    saveBtn.type = "submit";
    saveBtn.className = "sc-btn primary";
    saveBtn.textContent = "Save";
    actions.append(saveBtn);

    form.append(label, select, thinkLabel, thinkSelect, actions);
    form.onsubmit = async (event) => {
      event.preventDefault();
      saveBtn.disabled = true;
      try {
        const chosen = this._models[Number(select.value)];
        const result = await this._api("/settings", {
          method: "PATCH",
          body: JSON.stringify({
            provider: chosen.provider,
            model: chosen.id,
            thinking: thinkSelect.value,
          }),
        });
        this._config = result.settings;
        this._closeSubview();
        this._updateComposer();
        this._toast("Settings saved");
      } catch (error) {
        this._toast(error.message);
      } finally {
        saveBtn.disabled = false;
      }
    };
    this._subviewBody.append(form);
  }

  _renderQueue() {
    this._queueBox.replaceChildren();
    this._queueBox.hidden = !this._queue.length;
    if (!this._queue.length) return;

    const head = document.createElement("div");
    head.className = "sc-queue-heading";
    const title = document.createElement("span");
    title.textContent = this._queueNotice || `Queued · ${this._queue.length}/${MAX_QUEUE}`;
    head.append(title);
    if (this._queuePaused) {
      const resume = document.createElement("button");
      resume.type = "button";
      resume.className = "sc-secondary";
      resume.textContent = "Resume";
      resume.onclick = () => {
        this._queuePaused = false;
        this._queueNotice = "";
        this._renderQueue();
        this._drainQueue();
      };
      head.append(resume);
    }
    this._queueBox.append(head);

    const list = document.createElement("div");
    list.className = "sc-queue-list";
    for (const item of this._queue) {
      const row = document.createElement("div");
      row.className = "sc-queue-row";
      const span = document.createElement("span");
      span.textContent = this._editing?.item === item ? "Editing…" : item.text;
      span.title = item.text;

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "sc-secondary";
      editBtn.textContent = "Edit";
      editBtn.onclick = () => this._editQueued(item);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "sc-secondary";
      removeBtn.textContent = "Remove";
      removeBtn.onclick = () => {
        if (this._editing?.item === item) this._finishEditing(false);
        const idx = this._queue.indexOf(item);
        if (idx >= 0) this._queue.splice(idx, 1);
        if (!this._queue.length) {
          this._queuePaused = false;
          this._queueNotice = "";
        }
        this._renderQueue();
        this._drainQueue();
      };
      row.append(span, editBtn, removeBtn);
      list.append(row);
    }
    this._queueBox.append(list);
  }

  _editQueued(item) {
    if (this._editing) this._finishEditing(false);
    this._editing = { item, draft: this._input.value };
    this._input.value = item.text;
    this._resizeInput();
    this._renderQueue();
    this._input.focus();
  }

  _finishEditing(save) {
    if (!this._editing) return;
    if (save && this._input.value.trim()) {
      this._editing.item.text = this._input.value.trim();
    }
    this._input.value = this._editing.draft;
    this._editing = null;
    this._resizeInput();
    this._renderQueue();
  }

  _drainQueue() {
    if (this._busy || this._queuePaused || !this._queue.length) return;
    if (this._editing?.item === this._queue[0]) return;
    const next = this._queue.shift();
    this._renderQueue();
    void this._runMessage(next);
  }

  _send(prefill, interrupt = false) {
    if (!this._loaded) {
      this._toast("Connecting to copilot…");
      return;
    }
    if (prefill == null && this._editing) {
      this._finishEditing(true);
      this._input.focus();
      this._drainQueue();
      return;
    }
    const text = String(prefill ?? this._input.value).trim();
    if (!text) return;
    if (this._queue.length >= MAX_QUEUE) {
      this._toast(`Queue limit reached (max ${MAX_QUEUE})`);
      return;
    }
    this._updateContextChip();
    const item = {
      text,
      page: this._contextEnabled ? this._getPageContext() : null,
    };
    if (prefill == null) {
      this._input.value = "";
      this._resizeInput();
    }
    if (interrupt) {
      this._queue.unshift(item);
      this._requestStop(false);
    } else {
      this._queue.push(item);
      if (!this._busy && !this._queuePaused) this._drainQueue();
    }
    this._renderQueue();
  }

  _requestStop(pauseQueue) {
    if (!this._turn || this._turn.stopRequested) return;
    this._queuePaused = pauseQueue;
    this._queueNotice = pauseQueue ? "Queue paused" : "";
    this._turn.stopRequested = true;
    this._statusText = "Stopping…";
    this._updateComposer();
    this._renderQueue();
    if (this._turn.conversationId) {
      void this._api(`/conversations/${encodeURIComponent(this._turn.conversationId)}/stop`, {
        method: "POST",
        body: JSON.stringify({ turn_id: this._turn.id }),
      }).catch(() => {});
    }
  }

  async _ensureConversation(signal) {
    if (this._activeId) return this._activeId;
    const data = await this._api("/conversations", {
      method: "POST",
      body: "{}",
      signal,
    });
    this._activeId = data.conversation.id;
    this._conversations.unshift(data.conversation);
    return this._activeId;
  }

  async _consumeSSE(response, onEvent, signal) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    const parser = createSSEParser((event, data) => {
      this._hostAdapter?.onEvent?.({ event, data });
      onEvent(event, data);
    });
    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done || signal.aborted) break;
        parser.feed(decoder.decode(value, { stream: true }));
      }
      parser.flush();
    } finally {
      await reader.cancel().catch(() => {});
    }
  }

  async _runMessage(item) {
    const current = {
      id: randomTurnId(),
      controller: new AbortController(),
      conversationId: "",
      stopRequested: false,
    };
    this._turn = current;
    this._clearPredictions();
    this._statusText = "Thinking…";
    this._setBusy(true);

    let assistant = null;
    let opened = false;
    let completed = false;
    let stopped = false;
    let streamError = "";

    try {
      const convId = await this._ensureConversation(current.controller.signal);
      current.conversationId = convId;
      if (current.stopRequested) {
        if (this._queuePaused) {
          this._queue.unshift(item);
          this._renderQueue();
        }
        return;
      }

      const response = await fetch(`${this.endpoint}/conversations/${encodeURIComponent(convId)}/messages`, {
        method: "POST",
        credentials: "same-origin",
        headers: this._requestHeaders(),
        body: JSON.stringify({
          message: item.text,
          page: item.page,
          turn_id: current.id,
        }),
        signal: current.controller.signal,
      });
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || err.message || `Request failed (${response.status})`);
      }

      const existing = this._conversations.find((c) => c.id === convId);
      await this._consumeSSE(
        response,
        (event, data) => {
          if (event === "meta") {
            opened = true;
            assistant = {
              role: "assistant",
              content: "",
              tools: [],
              ui: [],
              trace: data.trace || null,
              routeDecision: data.route_decision || null,
            };
            this._messages.push({ role: "user", content: item.text }, assistant);
            if (existing) {
              if (!existing.title || existing.title === "New Conversation") {
                existing.title = item.text.replace(/\s+/g, " ").slice(0, 48);
              }
              existing.updated = Date.now() / 1000;
            }
            this._renderMessages();
            if (current.stopRequested) {
              this._requestStop(this._queuePaused);
            }
          } else if (event === "error") {
            streamError = data.message || "Request failed";
          } else if (!assistant) {
            return;
          } else if (event === "delta") {
            assistant.content += data.text || "";
            this._scheduleRender();
          } else if (event === "tool") {
            const running = [...assistant.tools]
              .reverse()
              .find((entry) => entry.name === data.name && entry.status === "running");
            if (running && data.status !== "running") {
              running.status = data.status;
              if (data.label) running.label = data.label;
            } else {
              assistant.tools.push({ name: data.name, label: data.label || data.name, status: data.status });
            }
            this._statusText =
              data.status === "running"
                ? `Running ${data.label || data.name}…`
                : data.status === "awaiting_confirmation"
                  ? "Awaiting confirmation"
                  : "";
            this._updateComposer();
            this._scheduleRender();
          } else if (event === "ui") {
            assistant.ui.push(data);
            this._scheduleRender();
          } else if (event === "status") {
            this._statusText = data.text || "";
            this._updateComposer();
          } else if (event === "stopped") {
            stopped = true;
            assistant.stopped = true;
            for (const t of assistant.tools) {
              if (t.status === "running") t.status = "stopped";
            }
          } else if (event === "done") {
            completed = true;
            if (data.trace) assistant.trace = data.trace;
            if (data.model) assistant.model = data.model;
            if (existing && data.model) {
              existing.model = data.model;
              existing.provider = data.provider || existing.provider;
              existing.updated = Date.now() / 1000;
            }
          }
        },
        current.controller.signal
      );

      if (streamError) throw new Error(streamError);
      if (!completed && !stopped && !current.controller.signal.aborted) {
        throw new Error("Stream ended unexpectedly");
      }
    } catch (error) {
      if (current.controller.signal.aborted) return;
      if (!opened) {
        this._queue.unshift(item);
      } else if (assistant) {
        assistant.failed = true;
        assistant.content += (assistant.content ? "\n\n" : "") + error.message;
      }
      this._queuePaused = Boolean(this._queue.length);
      this._queueNotice = this._queuePaused ? "Paused after error" : "";
      this._toast(error.message);
    } finally {
      if (this._turn === current) {
        this._turn = null;
        this._statusText = "";
        this._setBusy(false);
        this._renderQueue();
        if (this._queue.length) {
          this._drainQueue();
        } else if (
          completed &&
          assistant &&
          !assistant.failed &&
          !assistant.ui.some((card) => card.type === "ask" || card.type === "confirm")
        ) {
          void this._loadPredictions();
        }
      }
    }
  }

  async _submitConfirmation(cardItem, approve, cardEl) {
    if (!this._activeId || this._busy || cardItem._state === "submitting" || cardItem._resolved) return;
    cardEl.disabled = true;
    cardItem._state = "submitting";
    cardItem._error = "";
    this._clearPredictions();
    this._setBusy(true);
    this._statusText = approve ? "Executing confirmed action…" : "Cancelling action…";

    const assistant = {
      role: "assistant",
      content: "",
      tools: [],
      ui: [],
      trace: null,
    };
    this._messages.push(assistant);
    this._renderMessages();

    const controller = new AbortController();
    let streamError = "";
    let completed = false;
    let doneStopReason = "";
    try {
      const response = await fetch(
        `${this.endpoint}/conversations/${encodeURIComponent(this._activeId)}/confirm`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: this._requestHeaders(),
          body: JSON.stringify({ token: cardItem.token, approve }),
          signal: controller.signal,
        }
      );
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || err.message || `Confirmation failed (${response.status})`);
      }
      await this._consumeSSE(
        response,
        (event, data) => {
          if (event === "meta" && data.trace) {
            assistant.trace = data.trace;
          } else if (event === "delta") {
            assistant.content += data.text || "";
            this._scheduleRender();
          } else if (event === "tool") {
            const running = [...assistant.tools]
              .reverse()
              .find((entry) => entry.name === data.name && entry.status === "running");
            if (running && data.status !== "running") running.status = data.status;
            else assistant.tools.push({ name: data.name, label: data.label || data.name, status: data.status });
            this._scheduleRender();
          } else if (event === "ui") {
            assistant.ui.push(data);
            this._scheduleRender();
          } else if (event === "error") {
            streamError = data.message || "Confirmation failed";
          } else if (event === "done") {
            completed = true;
            doneStopReason = String(data.stop_reason ?? data.stopReason ?? "");
            if (data.trace) assistant.trace = data.trace;
          }
        },
        controller.signal
      );
      if (streamError) throw new Error(streamError);
      if (!completed) {
        throw new Error("Confirmation stream interrupted before completion; status unknown.");
      }
      const expectedStopReason = approve ? "confirmed" : "cancelled";
      if (doneStopReason !== expectedStopReason) {
        throw new Error(
          `Confirmation status mismatch (expected ${expectedStopReason}, got ${doneStopReason || "unknown"}).`
        );
      }
      cardItem._state = "resolved";
      cardItem._resolved = approve ? "approved" : "rejected";
    } catch (error) {
      cardItem._state = "failed";
      cardItem._error = error.message || "Confirmation failed; result unknown.";
      assistant.failed = true;
      assistant.content += (assistant.content ? "\n\n" : "") + cardItem._error;
      this._toast(cardItem._error);
    } finally {
      this._statusText = "";
      this._setBusy(false);
      this._renderMessages();
      if (completed && cardItem._state === "resolved" && !assistant.failed) void this._loadPredictions();
    }
  }

  _setBusy(value) {
    this._busy = value;
    this._updateComposer();
    this._renderMessages();
  }

  _scheduleRender() {
    if (this._renderQueued) return;
    this._renderQueued = true;
    requestAnimationFrame(() => {
      this._renderQueued = false;
      this._renderMessages();
    });
  }

  _clearPredictions() {
    this._predictionController?.abort();
    this._predictionController = null;
    this._predicting = false;
    this._suggestions = [];
    this._renderPredictions();
  }

  async _loadPredictions() {
    if (this._busy || this._predicting || !this._loaded) return;
    const controller = new AbortController();
    this._predictionController = controller;
    this._predicting = true;
    this._renderPredictions();
    try {
      const data = await this._api("/predict", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: this._activeId,
          page: this._contextEnabled ? this._getPageContext() : null,
        }),
        signal: controller.signal,
      });
      if (this._predictionController === controller) {
        this._suggestions = Array.isArray(data.suggestions) ? data.suggestions : [];
      }
    } catch {
      // Suggestions are optional
    } finally {
      if (this._predictionController === controller) {
        this._predicting = false;
        this._predictionController = null;
        this._renderPredictions();
      }
    }
  }

  _fillSuggestion(text) {
    const draft = this._input.value.trimEnd();
    this._input.value = draft ? `${draft}\n${text}` : text;
    this._resizeInput();
    this._input.focus();
  }

  _renderPredictions() {
    const nearBottom =
      this._thread.scrollHeight - this._thread.scrollTop - this._thread.clientHeight < 120;
    this._predictionsBox.replaceChildren();
    if (!this._predicting && !this._suggestions.length) return;
    const label = document.createElement("div");
    label.className = "sc-prediction-label";
    label.textContent = this._predicting ? "Suggesting next steps…" : "Suggested follow-ups";
    this._predictionsBox.append(label);
    for (const suggestion of this._suggestions) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sc-prediction";
      btn.textContent = `${suggestion} ↗`;
      btn.onclick = () => this._fillSuggestion(suggestion);
      this._predictionsBox.append(btn);
    }
    if (nearBottom) {
      requestAnimationFrame(() => {
        this._thread.scrollTop = this._thread.scrollHeight;
      });
    }
  }

  _buildTraceBar(trace) {
    const details = document.createElement("details");
    details.className = "sc-trace";
    const summary = document.createElement("summary");
    const left = document.createElement("span");
    left.textContent = `Trace · ${trace.route_state || "unknown"} · ${trace.bridge || "bridge"}`;
    const right = document.createElement("span");
    right.textContent = `${(trace.exposed_tools || []).length} tools`;
    summary.append(left, right);
    details.append(summary);

    const body = document.createElement("div");
    body.className = "sc-trace-body";
    const rows = [
      `trace_id: ${trace.trace_id || "-"}`,
      `skills: ${(trace.matched_skills || []).join(", ") || "none"}`,
      `tools: ${(trace.exposed_tools || []).join(", ") || "none"}`,
      `pruned_tools: ${trace.pruned_tool_count ?? 0}`,
    ];
    for (const step of trace.steps || []) {
      rows.push(`[${step.stage}] ${step.detail}`);
    }
    for (const text of rows) {
      const line = document.createElement("div");
      line.textContent = text;
      body.append(line);
    }
    details.append(body);
    return details;
  }

  _buildUiCards(items, active) {
    const container = document.createElement("div");
    container.className = "sc-ui";

    for (const item of items) {
      if (item.type === "link" && isSafeInSiteRoute(item.route)) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sc-ui-link";
        btn.textContent = `${item.label || "Open page"} →`;
        btn.onclick = () => this._navigate(item.route);
        container.append(btn);
      } else if (item.type === "guide") {
        const card = document.createElement("fieldset");
        card.className = "sc-card";
        const legend = document.createElement("legend");
        legend.textContent = item.title || "Guide";
        const body = document.createElement("div");
        body.className = "sc-card-body";
        if (item.summary) {
          const p = document.createElement("p");
          p.style.margin = "0";
          p.textContent = item.summary;
          body.append(p);
        }
        if (Array.isArray(item.steps) && item.steps.length) {
          const ol = document.createElement("ol");
          ol.className = "sc-guide-steps";
          for (const step of item.steps) {
            const li = document.createElement("li");
            li.textContent = String(step);
            ol.append(li);
          }
          body.append(ol);
        }
        if (Array.isArray(item.links) && item.links.length) {
          const links = document.createElement("div");
          links.className = "sc-guide-links";
          for (const link of item.links) {
            if (!isSafeInSiteRoute(link.route)) continue;
            const b = document.createElement("button");
            b.type = "button";
            b.className = "sc-ui-link";
            b.textContent = `${link.label || link.route} →`;
            b.onclick = () => this._navigate(link.route);
            links.append(b);
          }
          if (links.childNodes.length) body.append(links);
        }
        card.append(legend, body);
        container.append(card);
      } else if (item.type === "confirm") {
        const card = document.createElement("fieldset");
        card.className = "sc-card";
        const resolved = Boolean(item._resolved);
        const submitting = item._state === "submitting";
        const failed = item._state === "failed";
        const expired = Boolean(item.expired) || !item.token;
        card.disabled = (!active && !failed) || resolved || submitting || expired;

        const legend = document.createElement("legend");
        const titleSpan = document.createElement("span");
        titleSpan.textContent = item.title || `Confirm: ${item.tool}`;
        const riskTag = document.createElement("span");
        riskTag.className = `sc-risk-tag ${item.risk === "sensitive" ? "sensitive" : ""}`;
        riskTag.textContent = item.risk === "sensitive" ? "Sensitive" : "Write Action";
        legend.append(titleSpan, riskTag);

        const body = document.createElement("div");
        body.className = "sc-card-body";
        if (item.summary) {
          const p = document.createElement("p");
          p.style.margin = "0";
          p.textContent = item.summary;
          body.append(p);
        }
        if (item.arguments && Object.keys(item.arguments).length) {
          const pre = document.createElement("pre");
          pre.className = "sc-args-pre";
          pre.textContent = JSON.stringify(item.arguments, null, 2);
          body.append(pre);
        }

        if (resolved) {
          const note = document.createElement("small");
          note.textContent = item._resolved === "approved" ? "Confirmed" : "Cancelled";
          body.append(note);
        } else if (submitting) {
          const note = document.createElement("small");
          note.textContent = "Submitting confirmation…";
          body.append(note);
        } else if (expired) {
          const note = document.createElement("small");
          note.textContent = "Confirmation expired";
          body.append(note);
        } else if (active || failed) {
          if (failed && item._error) {
            const errNote = document.createElement("small");
            errNote.style.color = "var(--sc-danger-text)";
            errNote.textContent = `Failed: ${item._error}`;
            body.append(errNote);
          }
          const actions = document.createElement("div");
          actions.className = "sc-card-actions";
          const rejectBtn = document.createElement("button");
          rejectBtn.type = "button";
          rejectBtn.className = "sc-btn";
          rejectBtn.textContent = "Cancel";
          rejectBtn.onclick = () => void this._submitConfirmation(item, false, card);

          const approveBtn = document.createElement("button");
          approveBtn.type = "button";
          approveBtn.className = "sc-btn primary";
          approveBtn.textContent = failed ? "Retry Confirm" : "Confirm & Run";
          approveBtn.onclick = () => void this._submitConfirmation(item, true, card);

          actions.append(rejectBtn, approveBtn);
          body.append(actions);
        }
        card.append(legend, body);
        container.append(card);
      } else if (item.type === "ask") {
        const card = document.createElement("fieldset");
        card.className = "sc-card";
        card.disabled = !active;
        const legend = document.createElement("legend");
        legend.textContent = item.question || "Please choose";
        const body = document.createElement("div");
        body.className = "sc-card-body";

        const multiple = Boolean(item.multiple);
        const chosen = new Set();
        const optionsBox = document.createElement("div");
        optionsBox.className = "sc-ask-options";
        optionsBox.setAttribute("role", multiple ? "group" : "radiogroup");

        const submitBtn = document.createElement("button");
        submitBtn.type = "button";
        submitBtn.className = "sc-btn primary";
        submitBtn.textContent = multiple ? "Submit selection" : "Confirm choice";

        let otherInput = null;
        const sync = () => {
          submitBtn.disabled = !chosen.size && !otherInput?.value.trim();
          optionsBox.querySelectorAll("button").forEach((b) => {
            const on = chosen.has(b.dataset.label);
            b.classList.toggle("selected", on);
            b.setAttribute(multiple ? "aria-pressed" : "aria-checked", String(on));
          });
        };

        for (const opt of Array.isArray(item.options) ? item.options : []) {
          const b = document.createElement("button");
          b.type = "button";
          b.dataset.label = String(opt.label || "");
          if (!multiple) b.setAttribute("role", "radio");
          const strong = document.createElement("strong");
          strong.textContent = opt.label || "";
          b.append(strong);
          if (opt.description) {
            const small = document.createElement("small");
            small.textContent = opt.description;
            b.append(small);
          }
          b.onclick = () => {
            const key = b.dataset.label;
            if (multiple) {
              if (chosen.has(key)) chosen.delete(key);
              else chosen.add(key);
            } else {
              chosen.clear();
              chosen.add(key);
            }
            sync();
          };
          optionsBox.append(b);
        }
        body.append(optionsBox);

        if (item.allow_other !== false) {
          otherInput = document.createElement("input");
          otherInput.type = "text";
          otherInput.className = "sc-ask-other";
          otherInput.placeholder = "Other (optional)";
          otherInput.maxLength = 300;
          otherInput.oninput = sync;
          body.append(otherInput);
        }

        if (active) {
          submitBtn.onclick = () => {
            const picks = [...chosen];
            const extra = otherInput?.value.trim() || "";
            if (!picks.length && !extra) return;
            const summary = [
              picks.length ? `Selected: ${picks.join(", ")}` : "",
              extra ? `Note: ${extra}` : "",
            ]
              .filter(Boolean)
              .join("; ");
            this._send(summary);
          };
          body.append(submitBtn);
          sync();
        }
        card.append(legend, body);
        container.append(card);
      }
    }
    return container;
  }

  _buildMessageNode(message, index) {
    const article = document.createElement("article");
    article.className = `sc-message ${message.role}${message.failed ? " failed" : ""}`;
    if (message.role === "user") {
      const bubble = document.createElement("div");
      bubble.className = "sc-user-bubble";
      bubble.textContent = message.content;
      article.append(bubble);
      return article;
    }

    const wrap = document.createElement("div");
    wrap.className = "sc-assistant-wrap";

    if (message.trace) {
      wrap.append(this._buildTraceBar(message.trace));
    }

    if (message.tools?.length) {
      const toolRecords = document.createElement("div");
      toolRecords.className = "sc-tool-records";
      const list = document.createElement("div");
      list.className = "sc-message-tools";
      for (const tool of message.tools) {
        const badge = document.createElement("span");
        badge.className = `sc-tool ${tool.status}`;
        const prefix =
          {
            running: "Running ",
            error: "Failed ",
            stopped: "Stopped ",
            awaiting_confirmation: "Needs confirm: ",
          }[tool.status] || "Used ";
        badge.textContent = `${prefix}${tool.label || tool.name}`;
        list.append(badge);
      }
      toolRecords.append(list);
      wrap.append(toolRecords);
    }

    const card = document.createElement("div");
    card.className = "sc-assistant-card";
    if (!message.content && this._busy && index === this._messages.length - 1) {
      const thinking = document.createElement("div");
      thinking.className = "sc-thinking";
      const dots = document.createElement("span");
      dots.className = "sc-dots";
      dots.append(document.createElement("i"), document.createElement("i"));
      const label = document.createElement("span");
      label.textContent = this._statusText || "Thinking…";
      thinking.append(dots, label);
      card.append(thinking);
    } else if (message.content || message.stopped) {
      card.append(
        renderMarkdown(`${message.content || ""}${message.stopped ? "\n\n[Stopped]" : ""}`, document)
      );
    }

    if (card.hasChildNodes()) {
      wrap.append(card);
    }

    if (message.ui?.length) {
      const isActive = index === this._messages.length - 1 && !this._busy;
      wrap.append(this._buildUiCards(message.ui, isActive));
    }

    if (message.content && !this._busy) {
      const actions = document.createElement("div");
      actions.className = "sc-message-actions";
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "sc-icon";
      copyBtn.title = "Copy response";
      copyBtn.setAttribute("aria-label", "Copy response");
      copyBtn.innerHTML = ICONS.copy;
      copyBtn.onclick = async () => {
        const ok = await copyText(message.content);
        this._toast(ok ? "Copied to clipboard" : "Copy unavailable");
      };
      actions.append(copyBtn);
      wrap.append(actions);
    }

    article.append(wrap);
    return article;
  }

  _renderMessages() {
    const nearBottom = this._thread.scrollHeight - this._thread.scrollTop - this._thread.clientHeight < 90;
    this._thread.replaceChildren();

    if (!this._messages.length) {
      const welcome = document.createElement("div");
      const card = document.createElement("div");
      card.className = "sc-welcome-card";
      card.textContent =
        "Ask about the current page, submit guided actions with confirmation, or ask general questions.";
      const starters = document.createElement("div");
      starters.className = "sc-starters";
      for (const prompt of [
        "Summarize this page and show key metrics",
        "Submit feedback: checkout flow is smooth",
        "How do I configure notifications in settings?",
      ]) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.textContent = `${prompt} ↗`;
        btn.onclick = () => this._fillSuggestion(prompt);
        starters.append(btn);
      }
      welcome.append(card, starters);
      this._thread.append(welcome);
    } else {
      this._messages.forEach((msg, idx) => this._thread.append(this._buildMessageNode(msg, idx)));
    }

    this._thread.append(this._predictionsBox);
    if (nearBottom || this._busy) {
      this._thread.scrollTop = this._thread.scrollHeight;
    }
  }
}

if (typeof customElements !== "undefined" && !customElements.get("site-copilot")) {
  customElements.define("site-copilot", SiteCopilotElement);
}
