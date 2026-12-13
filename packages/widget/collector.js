// Default PageContext v1 collector with sensitive form, hidden CSS, contenteditable, and URL query redaction.
import { isSafeInSiteRoute, isValidHintKey, isValidPageId } from "./markdown.js";

const SENSITIVE_ATTR_PATTERN = /(pass(word|wd)?|secret|token|api[_-]?key|cvv|cvc|ssn|credit|card)/i;
const SENSITIVE_QUERY_KEY_PATTERN =
  /(pass(word|wd)?|secret|token|key|auth|code|session|sid|sig|signature|jwt|bearer|credential|ticket)/i;
const DEFAULT_MAX_TEXT = 6000;
const DEFAULT_MAX_TITLE = 180;

function sanitizeQueryString(search) {
  if (!search || !search.startsWith("?")) return "";
  try {
    const params = new URLSearchParams(search.slice(1));
    const kept = [];
    for (const [k, v] of params.entries()) {
      if (SENSITIVE_QUERY_KEY_PATTERN.test(k)) continue;
      kept.push(`${encodeURIComponent(k)}=${encodeURIComponent(v)}`);
    }
    return kept.length ? `?${kept.join("&")}` : "";
  } catch {
    return "";
  }
}

export function normalizeRoute(loc) {
  if (!loc) return "/";
  const hash = typeof loc.hash === "string" ? loc.hash.trim() : "";
  if (hash.startsWith("#/")) {
    const [hashPath, hashQuery] = hash.split("?", 2);
    const cleanPath = hashPath.startsWith("#//") || hashPath.startsWith("#/\\") ? "#/" : hashPath;
    const cleanQuery = hashQuery ? sanitizeQueryString(`?${hashQuery}`) : "";
    return `${cleanPath}${cleanQuery}`.slice(0, 512);
  }
  const rawPath = typeof loc.pathname === "string" && loc.pathname.startsWith("/") ? loc.pathname : "/";
  const cleanPath = rawPath.startsWith("//") || rawPath.startsWith("/\\") ? "/" : rawPath;
  const cleanSearch = typeof loc.search === "string" ? sanitizeQueryString(loc.search) : "";
  return `${cleanPath}${cleanSearch}`.slice(0, 512);
}

function isZeroOpacity(raw) {
  if (raw === null || raw === undefined) return false;
  const trimmed = String(raw).trim();
  if (!trimmed) return false;
  const num = Number.parseFloat(trimmed);
  return Number.isFinite(num) && num === 0;
}

function isCssHidden(node) {
  const inlineDisplay = String(node?.style?.display || "").trim().toLowerCase();
  const inlineVis = String(node?.style?.visibility || "").trim().toLowerCase();
  const inlineCv = String(node?.style?.contentVisibility || "").trim().toLowerCase();
  if (
    inlineDisplay === "none" ||
    inlineVis === "hidden" ||
    inlineVis === "collapse" ||
    inlineCv === "hidden" ||
    isZeroOpacity(node?.style?.opacity)
  ) {
    return true;
  }
  const styleAttr = typeof node?.getAttribute === "function" ? node.getAttribute("style") || "" : "";
  if (
    /(?:^|;)\s*display\s*:\s*none\b/i.test(styleAttr) ||
    /(?:^|;)\s*visibility\s*:\s*(?:hidden|collapse)\b/i.test(styleAttr) ||
    /(?:^|;)\s*content-visibility\s*:\s*hidden\b/i.test(styleAttr) ||
    /(?:^|;)\s*opacity\s*:\s*0+(?:\.0+)?(?:\s*!important)?\s*(?:;|$)/i.test(styleAttr)
  ) {
    return true;
  }
  if (typeof globalThis.getComputedStyle === "function" && node?.nodeType === 1) {
    try {
      const computed = globalThis.getComputedStyle(node);
      if (computed) {
        const cv = String(
          computed.contentVisibility || computed.getPropertyValue?.("content-visibility") || ""
        )
          .trim()
          .toLowerCase();
        if (
          computed.display === "none" ||
          computed.visibility === "hidden" ||
          computed.visibility === "collapse" ||
          cv === "hidden" ||
          isZeroOpacity(computed.opacity)
        ) {
          return true;
        }
      }
    } catch {
      // Ignore detached or stub nodes
    }
  }
  return false;
}

function isContentEditableElement(node) {
  if (node?.isContentEditable === true) return true;
  const hasAttr =
    typeof node?.hasAttribute === "function"
      ? node.hasAttribute("contenteditable")
      : typeof node?.getAttribute === "function" && node.getAttribute("contenteditable") !== null;
  if (!hasAttr) return false;
  const attr = typeof node?.getAttribute === "function" ? node.getAttribute("contenteditable") : "";
  const val = String(attr ?? "").trim().toLowerCase();
  return val === "" || val === "true" || val === "plaintext-only";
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
  if (isCssHidden(node)) {
    return true;
  }
  if (isContentEditableElement(node)) {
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

function isInsideIgnoredOrHidden(node, stopRoot) {
  let current = node;
  while (current) {
    if (isSensitiveElement(current)) return true;
    if (current === stopRoot) break;
    current = current.parentNode || current.parentElement || null;
  }
  return false;
}

function findSafeHeadingText(root, doc) {
  const candidates = [];
  if (typeof root?.querySelectorAll === "function") {
    candidates.push(...root.querySelectorAll("h1"));
  } else if (typeof root?.querySelector === "function") {
    const h = root.querySelector("h1");
    if (h) candidates.push(h);
  }
  if (!candidates.length && typeof doc?.querySelectorAll === "function") {
    candidates.push(...doc.querySelectorAll("h1"));
  } else if (!candidates.length && typeof doc?.querySelector === "function") {
    const h = doc.querySelector("h1");
    if (h) candidates.push(h);
  }
  for (const heading of candidates) {
    if (isInsideIgnoredOrHidden(heading, null)) continue;
    const text = extractSafeText(heading, DEFAULT_MAX_TITLE);
    if (text) return text;
  }
  return "";
}

export function extractSafeText(root, maxLength = DEFAULT_MAX_TEXT) {
  if (!root) return "";
  // Check the root and its entire ancestor chain before collecting anything (P1-04).
  if (isInsideIgnoredOrHidden(root, null)) return "";
  const chunks = [];
  let length = 0;

  function walk(node) {
    if (!node || length >= maxLength) return;
    if (node.nodeType === 3) {
      const value = String(node.nodeValue || "").replace(/\s+/g, " ").trim();
      if (!value) return;
      const remaining = maxLength - length;
      const slice = value.slice(0, remaining);
      chunks.push(slice);
      length += slice.length + 1;
      return;
    }
    if (node.nodeType === 1) {
      if (isSensitiveElement(node)) return;
      const tag = String(node.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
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

export function sanitizeHints(rawHints) {
  if (!rawHints || typeof rawHints !== "object" || Array.isArray(rawHints)) return {};
  const clean = {};
  let count = 0;
  for (const [k, v] of Object.entries(rawHints)) {
    if (count >= 24) break;
    if (!isValidHintKey(k)) continue;
    if (typeof v === "string") {
      if (Array.from(v).length > 256) continue;
      clean[k] = v;
      count++;
    } else if (typeof v === "boolean" || v === null || (typeof v === "number" && Number.isFinite(v))) {
      clean[k] = v;
      count++;
    } else if (
      Array.isArray(v) &&
      v.length <= 20 &&
      v.every((item) => typeof item === "string" && Array.from(item).length <= 128)
    ) {
      clean[k] = [...v];
      count++;
    }
  }
  return clean;
}

export function sanitizePageContext(custom) {
  if (!custom || typeof custom !== "object") {
    return { version: "1", route: "/", pageId: "", title: "", text: "", hints: {} };
  }
  const route = isSafeInSiteRoute(custom.route) ? custom.route : "/";
  const pageId = isValidPageId(custom.pageId) ? custom.pageId : "";
  const title = typeof custom.title === "string" ? Array.from(custom.title).slice(0, 200).join("") : "";
  const text = typeof custom.text === "string" ? Array.from(custom.text).slice(0, 8000).join("") : "";
  const hints = sanitizeHints(custom.hints);
  return { version: "1", route, pageId, title, text, hints };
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

  // Check root and all ancestors BEFORE reading title, text, or metadata attributes (data-page-id, data-section).
  if (root && isInsideIgnoredOrHidden(root, null)) {
    return {
      version: "1",
      route,
      pageId: "",
      title: "",
      text: "",
      hints: {},
    };
  }

  const heading = findSafeHeadingText(root, doc);
  const title = (heading || String(doc?.title || "").trim() || route).slice(0, DEFAULT_MAX_TITLE);
  const bodyAllowed = doc?.body && !isInsideIgnoredOrHidden(doc.body, null);
  const rawPageId =
    root?.getAttribute?.("data-page-id") ||
    (bodyAllowed ? doc.body.getAttribute?.("data-page-id") : "") ||
    route.replace(/^#/, "").split("?", 1)[0].replace(/[^a-zA-Z0-9._:/-]/g, "").slice(0, 128) ||
    "home";
  const pageId = isValidPageId(rawPageId) ? rawPageId : "";
  const text = extractSafeText(root, maxLength);

  const rawHints = {};
  const section = root?.getAttribute?.("data-section");
  if (section) rawHints.section = section.slice(0, 128);

  return {
    version: "1",
    route,
    pageId,
    title,
    text,
    hints: sanitizeHints(rawHints),
  };
}
