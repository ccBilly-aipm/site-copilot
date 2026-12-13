// Shadow DOM styles with CSS custom property theme inheritance (auto / light / dark / classic).

export const WIDGET_STYLES = `
:host {
  --sc-font: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  --sc-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  --sc-panel: var(--site-copilot-panel, #191c28);
  --sc-card: var(--site-copilot-card, #232736);
  --sc-input: var(--site-copilot-input, #121620);
  --sc-outer: var(--site-copilot-outer, #212534);
  --sc-user: var(--site-copilot-user, #7c6fe6);
  --sc-text: var(--site-copilot-text, #e6e9f2);
  --sc-text-2: var(--site-copilot-text-2, #a0a8bc);
  --sc-text-3: var(--site-copilot-text-3, #6d7589);
  --sc-placeholder: var(--site-copilot-placeholder, #6d7589);
  --sc-border: var(--site-copilot-border, #343949);
  --sc-link: var(--site-copilot-link, #a7b9f6);
  --sc-accent: var(--site-copilot-accent, #b6abe8);
  --sc-cursor: var(--site-copilot-cursor, #b6abe8);
  --sc-primary: var(--site-copilot-primary, #7c6fe6);
  --sc-disabled: var(--site-copilot-disabled, #282c3a);
  --sc-hover: var(--site-copilot-hover, rgba(182, 171, 232, 0.1));
  --sc-on-accent: var(--site-copilot-on-accent, #ffffff);
  --sc-danger-text: var(--site-copilot-danger-text, #ff9ca5);
  --sc-danger-border: var(--site-copilot-danger-border, #73464d);
  --sc-danger-bg: var(--site-copilot-danger-bg, rgba(183, 73, 101, 0.14));
  --sc-warn-text: var(--site-copilot-warn-text, #e6c18d);
  --sc-warn-bg: var(--site-copilot-warn-bg, rgba(216, 179, 128, 0.12));
  --sc-warn-border: var(--site-copilot-warn-border, rgba(216, 179, 128, 0.35));
  --sc-ok: var(--site-copilot-ok, #72d39c);
  --sc-shadow: var(--site-copilot-shadow, 0 14px 44px rgba(0, 0, 0, 0.48));
  font-family: var(--sc-font);
  color-scheme: dark;
}

:host([data-resolved-theme="light"]) {
  --sc-panel: var(--site-copilot-panel, #ffffff);
  --sc-card: var(--site-copilot-card, #f4f6f9);
  --sc-input: var(--site-copilot-input, #f8fafc);
  --sc-outer: var(--site-copilot-outer, #eef1f5);
  --sc-user: var(--site-copilot-user, #6c5c98);
  --sc-text: var(--site-copilot-text, #293044);
  --sc-text-2: var(--site-copilot-text-2, #59667b);
  --sc-text-3: var(--site-copilot-text-3, #828ea3);
  --sc-placeholder: var(--site-copilot-placeholder, #828ea3);
  --sc-border: var(--site-copilot-border, #cbd3de);
  --sc-link: var(--site-copilot-link, #4262a5);
  --sc-accent: var(--site-copilot-accent, #6c5c98);
  --sc-cursor: var(--site-copilot-cursor, #6c5c98);
  --sc-primary: var(--site-copilot-primary, #6c5c98);
  --sc-disabled: var(--site-copilot-disabled, #e5e9f0);
  --sc-hover: var(--site-copilot-hover, rgba(108, 92, 152, 0.08));
  --sc-on-accent: var(--site-copilot-on-accent, #ffffff);
  --sc-danger-text: var(--site-copilot-danger-text, #a03b55);
  --sc-danger-border: var(--site-copilot-danger-border, #d89aa8);
  --sc-danger-bg: var(--site-copilot-danger-bg, #fdf1f4);
  --sc-warn-text: var(--site-copilot-warn-text, #805417);
  --sc-warn-bg: var(--site-copilot-warn-bg, #fbf1df);
  --sc-warn-border: var(--site-copilot-warn-border, #decaa6);
  --sc-ok: var(--site-copilot-ok, #276a4a);
  --sc-shadow: var(--site-copilot-shadow, 0 14px 40px rgba(41, 48, 68, 0.16));
  color-scheme: light;
}

:host([data-resolved-theme="classic"]) {
  --sc-panel: var(--site-copilot-panel, #1e1e1f);
  --sc-card: var(--site-copilot-card, #2b2b2e);
  --sc-input: var(--site-copilot-input, #18181a);
  --sc-outer: var(--site-copilot-outer, #242426);
  --sc-user: var(--site-copilot-user, #2a8f63);
  --sc-text: var(--site-copilot-text, #e8e8ec);
  --sc-text-2: var(--site-copilot-text-2, #9b9ba3);
  --sc-text-3: var(--site-copilot-text-3, #6f6f76);
  --sc-placeholder: var(--site-copilot-placeholder, #6f6f76);
  --sc-border: var(--site-copilot-border, #3a3a40);
  --sc-link: var(--site-copilot-link, #7facff);
  --sc-accent: var(--site-copilot-accent, #2fca83);
  --sc-cursor: var(--site-copilot-cursor, #2fca83);
  --sc-primary: var(--site-copilot-primary, #00a361);
  --sc-disabled: var(--site-copilot-disabled, #262628);
  --sc-hover: var(--site-copilot-hover, rgba(255, 255, 255, 0.06));
  --sc-on-accent: var(--site-copilot-on-accent, #ffffff);
  --sc-danger-text: var(--site-copilot-danger-text, #ff9ca5);
  --sc-danger-border: var(--site-copilot-danger-border, #73464d);
  --sc-danger-bg: var(--site-copilot-danger-bg, rgba(115, 70, 77, 0.25));
  --sc-warn-text: var(--site-copilot-warn-text, #e6c18d);
  --sc-warn-bg: var(--site-copilot-warn-bg, rgba(255, 176, 75, 0.1));
  --sc-warn-border: var(--site-copilot-warn-border, rgba(196, 155, 84, 0.4));
  --sc-ok: var(--site-copilot-ok, #2fca83);
  --sc-shadow: var(--site-copilot-shadow, 0 14px 44px rgba(0, 0, 0, 0.55));
  color-scheme: dark;
}

*, *::before, *::after {
  box-sizing: border-box;
}

.sc-root {
  position: fixed;
  inset: 0;
  pointer-events: none;
  z-index: 2147483000;
  font-size: 13px;
  color: var(--sc-text);
  font-family: var(--sc-font);
}

.sc-root button,
.sc-root textarea,
.sc-root input,
.sc-root select {
  pointer-events: auto;
  font-family: inherit;
}

.sc-root button:focus-visible,
.sc-root input:focus-visible,
.sc-root select:focus-visible {
  outline: 2px solid var(--sc-accent);
  outline-offset: 1px;
}

.sc-sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.sc-fab {
  position: fixed;
  right: max(12px, env(safe-area-inset-right, 12px));
  bottom: max(12px, env(safe-area-inset-bottom, 12px));
  max-width: calc(100vw - 24px);
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 44px;
  padding: 0 16px;
  border: 1px solid var(--sc-border);
  border-radius: 999px;
  background: var(--sc-primary);
  color: var(--sc-on-accent);
  font-size: 13px;
  font-weight: 600;
  box-shadow: var(--sc-shadow);
  cursor: pointer;
  transition: transform 150ms ease, filter 150ms ease;
}

.sc-fab:hover {
  transform: translateY(-1px);
  filter: brightness(1.06);
}

.sc-fab[hidden] {
  display: none;
}

.sc-fab svg {
  width: 16px;
  height: 16px;
}

.sc-panel {
  position: fixed;
  display: flex;
  flex-direction: column;
  min-width: 300px;
  min-height: 360px;
  overflow: hidden;
  pointer-events: auto;
  background: var(--sc-panel);
  border: 1px solid var(--sc-border);
  border-radius: 10px;
  box-shadow: var(--sc-shadow);
  color: var(--sc-text);
  isolation: isolate;
}

.sc-panel[hidden] {
  display: none;
}

.sc-head {
  position: relative;
  min-height: 54px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 11px 12px;
  background: var(--sc-panel);
  border-bottom: 1px solid var(--sc-border);
  flex: none;
  cursor: grab;
  user-select: none;
  touch-action: none;
}

.sc-head.is-dragging {
  cursor: grabbing;
}

.sc-brand {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
}

.sc-badge {
  font-size: 10px;
  font-weight: 600;
  line-height: 1.5;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--sc-card);
  border: 1px solid var(--sc-border);
  color: var(--sc-text-2);
}

.sc-head-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.sc-icon {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--sc-text-2);
  cursor: pointer;
}

.sc-icon:hover,
.sc-icon[aria-expanded="true"] {
  background: var(--sc-hover);
  color: var(--sc-text);
}

.sc-icon svg {
  width: 17px;
  height: 17px;
}

.sc-menu {
  position: absolute;
  right: 12px;
  top: 48px;
  width: 196px;
  padding: 6px;
  border: 1px solid var(--sc-border);
  border-radius: 8px;
  background: var(--sc-card);
  box-shadow: var(--sc-shadow);
  z-index: 12;
}

.sc-menu[hidden] {
  display: none;
}

.sc-menu button {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--sc-text);
  text-align: left;
  font-size: 12px;
  cursor: pointer;
}

.sc-menu button:hover {
  background: var(--sc-hover);
}

.sc-menu svg {
  width: 15px;
  height: 15px;
  color: var(--sc-text-2);
}

.sc-menu small {
  display: block;
  border-top: 1px solid var(--sc-border);
  margin-top: 5px;
  padding: 8px 8px 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sc-text-3);
  font-size: 10px;
}

.sc-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  width: 100%;
  min-width: 0;
  min-height: 0;
  background: var(--sc-panel);
}

.sc-thread {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 14px 12px 6px;
  scrollbar-width: thin;
  scrollbar-color: var(--sc-border) transparent;
}

.sc-welcome-card {
  padding: 13px 15px;
  border-radius: 8px;
  background: var(--sc-card);
  color: var(--sc-text);
  font-size: 13.5px;
  line-height: 1.7;
}

.sc-starters {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  width: 100%;
  margin-top: 10px;
}

.sc-starters button,
.sc-prediction {
  display: flex;
  align-items: center;
  gap: 6px;
  width: fit-content;
  max-width: 100%;
  padding: 6px 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--sc-text-2);
  text-align: left;
  font-size: 12.5px;
  cursor: pointer;
}

.sc-starters button:hover,
.sc-prediction:hover {
  background: var(--sc-hover);
  color: var(--sc-text);
}

.sc-message {
  display: flex;
  margin: 0 0 16px;
}

.sc-message.user {
  justify-content: flex-end;
}

.sc-user-bubble {
  max-width: 84%;
  padding: 9px 13px;
  border-radius: 8px;
  background: var(--sc-user);
  color: var(--sc-on-accent);
  font-size: 13.5px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.sc-assistant-wrap {
  width: 100%;
  min-width: 0;
}

.sc-assistant-card {
  padding: 13px 15px;
  border-radius: 8px;
  background: var(--sc-card);
  color: var(--sc-text);
  font-size: 13.5px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.sc-message.failed .sc-assistant-card {
  box-shadow: inset 0 0 0 1px var(--sc-danger-border);
}

.sc-assistant-card p {
  margin: 0 0 9px;
}

.sc-assistant-card p:last-child {
  margin-bottom: 0;
}

.sc-assistant-card strong {
  font-weight: 600;
}

.sc-assistant-card a {
  color: var(--sc-link);
  text-decoration: none;
  word-break: break-all;
}

.sc-assistant-card a:hover {
  text-decoration: underline;
}

.sc-assistant-card code {
  font: 12px/1.5 var(--sc-mono);
  background: var(--sc-hover);
  border-radius: 4px;
  padding: 1px 4px;
}

.sc-assistant-card pre {
  padding: 10px;
  margin: 9px 0;
  overflow: auto;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: var(--sc-input);
  white-space: pre;
}

.sc-assistant-card pre code {
  padding: 0;
  background: none;
}

.sc-assistant-card ul,
.sc-assistant-card ol {
  padding-left: 20px;
  margin: 6px 0 9px;
}

.sc-assistant-card li {
  margin: 0 0 6px;
}

.sc-table-scroll {
  max-width: 100%;
  overflow-x: auto;
  margin: 0 0 9px;
}

.sc-table-scroll table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.sc-table-scroll th,
.sc-table-scroll td {
  padding: 6px 8px;
  border: 1px solid var(--sc-border);
  text-align: left;
  vertical-align: top;
}

.sc-table-scroll th {
  background: var(--sc-input);
  font-weight: 600;
}

.sc-table-scroll [data-align="center"] { text-align: center; }
.sc-table-scroll [data-align="right"] { text-align: right; }

.sc-trace {
  margin-bottom: 7px;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: var(--sc-input);
  font-size: 11px;
  color: var(--sc-text-2);
}

.sc-trace summary {
  padding: 5px 9px;
  cursor: pointer;
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.sc-trace summary::-webkit-details-marker {
  display: none;
}

.sc-trace-body {
  padding: 6px 9px 8px;
  border-top: 1px solid var(--sc-border);
  display: grid;
  gap: 4px;
  font-family: var(--sc-mono);
  font-size: 10.5px;
}

.sc-tool-records {
  margin-bottom: 7px;
}

.sc-message-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.sc-tool {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  padding: 3px 8px;
  border-radius: 5px;
  background: var(--sc-hover);
  color: var(--sc-text-2);
  font-size: 11px;
}

.sc-tool::before {
  content: "";
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--sc-accent);
}

.sc-tool.done::before { background: var(--sc-ok); }
.sc-tool.error::before { background: var(--sc-danger-text); }
.sc-tool.awaiting_confirmation::before { background: var(--sc-warn-text); }

.sc-message-actions {
  display: flex;
  gap: 4px;
  margin-top: 4px;
}

.sc-message-actions .sc-icon {
  width: 28px;
  height: 28px;
}

.sc-message-actions .sc-icon svg {
  width: 14px;
  height: 14px;
}

.sc-thinking {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--sc-text-2);
  font-size: 13px;
}

.sc-dots {
  display: inline-flex;
  gap: 4px;
}

.sc-dots i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--sc-accent);
  animation: sc-pulse 1.2s infinite;
}

.sc-dots i:nth-child(2) {
  animation-delay: 0.2s;
}

@keyframes sc-pulse {
  0%, 100% { opacity: 0.35; }
  50% { opacity: 1; }
}

.sc-ui {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  margin-top: 8px;
}

.sc-card {
  width: 100%;
  margin: 0;
  padding: 12px;
  border: 1px solid var(--sc-border);
  border-radius: 8px;
  background: var(--sc-card);
  min-width: 0;
}

.sc-card legend {
  float: left;
  width: 100%;
  padding: 0;
  margin: 0 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--sc-text);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.sc-card-body {
  clear: both;
  display: grid;
  gap: 8px;
}

.sc-risk-tag {
  font-size: 10px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--sc-warn-bg);
  color: var(--sc-warn-text);
  border: 1px solid var(--sc-warn-border);
}

.sc-risk-tag.sensitive {
  background: var(--sc-danger-bg);
  color: var(--sc-danger-text);
  border-color: var(--sc-danger-border);
}

.sc-args-pre {
  margin: 0;
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px solid var(--sc-border);
  background: var(--sc-input);
  font: 11px/1.5 var(--sc-mono);
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-word;
}

.sc-card-actions {
  display: flex;
  gap: 8px;
  margin-top: 4px;
}

.sc-btn {
  padding: 6px 12px;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: var(--sc-input);
  color: var(--sc-text);
  font-size: 12px;
  cursor: pointer;
}

.sc-btn:hover:not(:disabled) {
  border-color: var(--sc-accent);
  background: var(--sc-hover);
}

.sc-btn.primary {
  border-color: var(--sc-primary);
  background: var(--sc-primary);
  color: var(--sc-on-accent);
}

.sc-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.sc-ui-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid var(--sc-border);
  border-radius: 8px;
  background: var(--sc-card);
  color: var(--sc-link);
  font-size: 12px;
  cursor: pointer;
}

.sc-ui-link:hover {
  border-color: var(--sc-accent);
}

.sc-ask-options {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.sc-ask-options button {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: var(--sc-input);
  color: var(--sc-text);
  text-align: left;
  cursor: pointer;
}

.sc-ask-options button.selected {
  border-color: var(--sc-accent);
  box-shadow: inset 3px 0 var(--sc-accent);
}

.sc-ask-options button small {
  font-size: 11px;
  color: var(--sc-text-2);
}

.sc-ask-other {
  display: block;
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: var(--sc-input);
  color: var(--sc-text);
  font-size: 12px;
}

.sc-guide-steps {
  margin: 0;
  padding-left: 18px;
  color: var(--sc-text-2);
  font-size: 12.5px;
  line-height: 1.6;
}

.sc-guide-links {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.sc-predictions {
  margin: -6px 0 14px;
}

.sc-predictions:empty {
  display: none;
}

.sc-prediction-label {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--sc-text-2);
  font-size: 11.5px;
  margin-bottom: 4px;
}

.sc-composer {
  flex: none;
  width: 100%;
  margin: 0;
  padding: 8px 12px 12px;
  background: var(--sc-panel);
  box-sizing: border-box;
}

.sc-context {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  margin: 0 0 7px;
  padding: 2px 8px;
  border: 1px solid var(--sc-border);
  border-radius: 4px;
  background: transparent;
  color: var(--sc-text-2);
  font-size: 11px;
  cursor: pointer;
}

.sc-context[aria-pressed="true"] {
  color: var(--sc-accent);
}

.sc-context span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-queue {
  margin-bottom: 7px;
  padding: 6px 8px;
  border: 1px solid var(--sc-border);
  border-radius: 8px;
  background: var(--sc-card);
  font-size: 12px;
}

.sc-queue[hidden] {
  display: none;
}

.sc-queue-heading,
.sc-queue-row {
  display: flex;
  align-items: center;
  gap: 5px;
}

.sc-queue-heading {
  justify-content: space-between;
  color: var(--sc-text-2);
}

.sc-queue-list {
  display: grid;
  gap: 4px;
  max-height: 84px;
  margin-top: 5px;
  overflow: auto;
}

.sc-queue-row span {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-input-box {
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px 9px;
  border: 1px solid var(--sc-border);
  border-radius: 10px;
  background: var(--sc-input);
  transition: border-color 140ms ease, box-shadow 140ms ease;
}

.sc-input-box:focus-within {
  border-color: var(--sc-accent);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--sc-accent) 22%, transparent);
}

.sc-input-box textarea {
  display: block;
  width: 100%;
  box-sizing: border-box;
  min-height: 24px;
  max-height: 120px;
  margin: 0;
  padding: 0;
  border: none;
  outline: none;
  box-shadow: none;
  background: transparent;
  resize: none;
  color: var(--sc-text);
  caret-color: var(--sc-cursor);
  font-size: 13.5px;
  line-height: 1.55;
}

.sc-input-box textarea:focus,
.sc-input-box textarea:focus-visible {
  border: none;
  outline: none;
  box-shadow: none;
}

.sc-input-box textarea::placeholder {
  color: var(--sc-placeholder);
}

.sc-composer-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-width: 0;
  margin-top: 8px;
  gap: 8px;
}

.sc-status-line {
  flex: 1;
  min-width: 0;
  font-size: 11px;
  color: var(--sc-text-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sc-composer-actions {
  display: flex;
  flex: none;
  align-items: center;
  gap: 5px;
}

.sc-send {
  min-width: 56px;
  height: 30px;
  padding: 0 13px;
  border: 0;
  border-radius: 6px;
  background: var(--sc-primary);
  color: var(--sc-on-accent);
  font-size: 12.5px;
  cursor: pointer;
}

.sc-send:disabled {
  background: var(--sc-disabled);
  color: var(--sc-text-3);
  cursor: not-allowed;
}

.sc-stop {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--sc-danger-border);
  border-radius: 6px;
  background: transparent;
  color: var(--sc-danger-text);
  font-size: 12px;
  cursor: pointer;
}

.sc-secondary {
  height: 26px;
  padding: 0 8px;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: transparent;
  color: var(--sc-text);
  font-size: 11.5px;
  cursor: pointer;
  white-space: nowrap;
}

.sc-composer-actions .sc-secondary {
  height: 30px;
}

.sc-subview {
  position: absolute;
  inset: 54px 0 0;
  display: flex;
  flex-direction: column;
  background: var(--sc-panel);
  z-index: 9;
  min-height: 0;
}

.sc-subview[hidden] {
  display: none;
}

.sc-subview-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--sc-border);
  flex: none;
}

.sc-subview-head h2 {
  margin: 0;
  font-size: 13.5px;
  color: var(--sc-text);
}

.sc-subview-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 12px 14px;
}

.sc-history-list {
  display: grid;
  gap: 7px;
}

.sc-history-item {
  width: 100%;
  padding: 10px 12px;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: transparent;
  color: var(--sc-text);
  text-align: left;
  cursor: pointer;
}

.sc-history-item:hover,
.sc-history-item.active {
  background: var(--sc-card);
}

.sc-history-item strong {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
}

.sc-history-item small {
  display: block;
  margin-top: 4px;
  color: var(--sc-text-2);
  font-size: 10.5px;
}

.sc-settings-form {
  display: grid;
  gap: 10px;
}

.sc-settings-form label {
  font-size: 12px;
  color: var(--sc-text-2);
}

.sc-settings-form select {
  width: 100%;
  padding: 7px 9px;
  border: 1px solid var(--sc-border);
  border-radius: 6px;
  background: var(--sc-input);
  color: var(--sc-text);
  font-size: 12px;
}

.sc-toast {
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 84px;
  padding: 8px 12px;
  border-radius: 6px;
  background: var(--sc-card);
  border: 1px solid var(--sc-border);
  color: var(--sc-text);
  font-size: 12px;
  box-shadow: var(--sc-shadow);
  z-index: 15;
  pointer-events: none;
}

.sc-toast[hidden] {
  display: none;
}

.sc-resizer {
  position: absolute;
  z-index: 10;
  opacity: 0;
  touch-action: none;
}

.sc-resizer[data-dir="t"] { left: 10px; right: 10px; top: 0; height: 8px; cursor: ns-resize; }
.sc-resizer[data-dir="b"] { left: 10px; right: 10px; bottom: 0; height: 8px; cursor: ns-resize; }
.sc-resizer[data-dir="l"] { top: 10px; bottom: 10px; left: 0; width: 8px; cursor: ew-resize; }
.sc-resizer[data-dir="r"] { top: 10px; bottom: 10px; right: 0; width: 8px; cursor: ew-resize; }
.sc-resizer[data-dir="tl"],
.sc-resizer[data-dir="tr"],
.sc-resizer[data-dir="bl"],
.sc-resizer[data-dir="br"] { width: 16px; height: 16px; z-index: 11; }
.sc-resizer[data-dir="tl"] { left: 0; top: 0; cursor: nwse-resize; }
.sc-resizer[data-dir="tr"] { right: 0; top: 0; cursor: nesw-resize; }
.sc-resizer[data-dir="bl"] { left: 0; bottom: 0; cursor: nesw-resize; }
.sc-resizer[data-dir="br"] { right: 0; bottom: 0; cursor: nwse-resize; }

@media (max-width: 760px) {
  .sc-panel {
    inset: 0 !important;
    width: 100% !important;
    max-width: 100vw !important;
    height: 100dvh !important;
    max-height: 100dvh !important;
    min-width: 0;
    min-height: 0;
    border: 0;
    border-radius: 0;
  }
  .sc-head {
    cursor: default;
    min-height: 48px;
    padding: 8px 12px;
  }
  .sc-composer {
    padding-top: 8px;
    padding-left: max(12px, env(safe-area-inset-left, 12px));
    padding-right: max(12px, env(safe-area-inset-right, 12px));
    padding-bottom: max(12px, env(safe-area-inset-bottom, 12px));
  }
  .sc-resizer {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sc-fab,
  .sc-dots i {
    transition: none !important;
    animation: none !important;
  }
}
`;
