// Default PageContext v1 collector with sensitive form redaction and length limits.

const SENSITIVE_ATTR_PATTERN = /(pass(word|wd)?|secret|token|api[_-]?key|cvv|cvc|ssn|credit|card)/i;
const DEFAULT_MAX_TEXT = 6000;
const DEFAULT_MAX_TITLE = 180;

export function normalizeRoute(loc) {
  if (!loc) return "/";
  const hash = typeof loc.hash === "string" ? loc.hash.trim() : "";
  if (hash.startsWith("#/")) {
    return hash.slice(0, 512);
  }
  const pathname = typeof loc.pathname === "string" && loc.pathname.startsWith("/") ? loc.pathname : "/";
  const search = typeof loc.search === "string" ? loc.search : "";
  return (pathname + search).slice(0, 512);
}

export function isSensitiveElement(node) {
  if (!node || typeof node !== "object") return false;
  const tag = String(node.tagName || "").toUpperCase();
  if (tag === "SCRIPT" || tag === "STYLE" || tag === "NOSCRIPT" || tag === "TEMPLATE") {
    return true;
  }
  if (node.hidden === true) return true;
  const getAttr = (name) => (typeof node.getAttribute === "function" ? node.getAttribute(name) || "" : "");
  if (getAttr("data-copilot-ignore") !== "" || node.hasAttribute?.("data-copilot-ignore")) {
    return true;
  }
  if (getAttr("aria-hidden") === "true") {
    return true;
  }
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
    const type = getAttr("type").toLowerCase();
    if (type === "password" || type === "hidden") return true;
    const autocomplete = getAttr("autocomplete").toLowerCase();
    if (autocomplete.includes("password") || autocomplete.includes("cc-")) return true;
    const identity = `${getAttr("name")} ${getAttr("id")} ${getAttr("placeholder")}`;
    if (SENSITIVE_ATTR_PATTERN.test(identity)) return true;
  }
  return false;
}

export function extractSafeText(root, maxLength = DEFAULT_MAX_TEXT) {
  if (!root) return "";
  const chunks = [];
  let length = 0;

  function walk(node) {
    if (!node || length >= maxLength) return;
    // Text node (nodeType === 3)
    if (node.nodeType === 3) {
      const value = String(node.nodeValue || "").replace(/\s+/g, " ").trim();
      if (!value) return;
      const remaining = maxLength - length;
      const slice = value.slice(0, remaining);
      chunks.push(slice);
      length += slice.length + 1;
      return;
    }
    // Element node (nodeType === 1)
    if (node.nodeType === 1) {
      if (isSensitiveElement(node)) return;
      const tag = String(node.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA") {
        // Never leak raw form input values by default; only labels/headings are collected.
        return;
      }
      const children = node.childNodes || [];
      for (const child of children) {
        walk(child);
        if (length >= maxLength) break;
      }
    }
  }

  walk(root);
  return chunks.join(" ").replace(/\s+/g, " ").trim().slice(0, maxLength);
}

export function collectPageContext(options = {}) {
  const doc = options.document || globalThis.document;
  const loc = options.location || globalThis.location;
  const maxLength = Math.min(Math.max(Number(options.maxTextLength) || DEFAULT_MAX_TEXT, 100), 8000);
  const selector = options.contextRoot || "main";

  const route = normalizeRoute(loc);
  const root =
    (selector && doc?.querySelector?.(selector)) ||
    doc?.querySelector?.("main") ||
    doc?.body ||
    null;

  const heading = root?.querySelector?.("h1")?.textContent || doc?.querySelector?.("h1")?.textContent || "";
  const title = (heading.trim() || String(doc?.title || "").trim() || route).slice(0, DEFAULT_MAX_TITLE);
  const pageId =
    root?.getAttribute?.("data-page-id") ||
    doc?.body?.getAttribute?.("data-page-id") ||
    route.replace(/^#/, "").replace(/[^a-zA-Z0-9._:/-]/g, "").slice(0, 128) ||
    "home";
  const text = extractSafeText(root, maxLength);

  const hints = {};
  const section = root?.getAttribute?.("data-section");
  if (section) hints.section = section.slice(0, 128);

  return {
    version: "1",
    route,
    pageId,
    title,
    text,
    hints,
  };
}
