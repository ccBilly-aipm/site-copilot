// Safe Markdown subset renderer (DOM-only, zero raw HTML parsing) and clipboard helper.

export function parseSafeHttpUrl(raw) {
  if (typeof raw !== "string") return null;
  try {
    const url = new URL(raw.trim());
    if (url.protocol === "http:" || url.protocol === "https:") {
      return url.href;
    }
  } catch {
    return null;
  }
  return null;
}

const SAFE_IN_SITE_ROUTE_RE =
  /^(\/|#\/)(?:[^\s/\\\x00-\x1f\x7f-\x9f\ufeff](?:[^\\\x00-\x1f\x7f-\x9f\ufeff]*[^\s\\\x00-\x1f\x7f-\x9f\ufeff])?)?$/;
const SAFE_PAGE_ID_RE = /^[a-zA-Z0-9._:/-]*$/;

export function isSafeInSiteRoute(route) {
  if (typeof route !== "string") return false;
  // Count Unicode code points (matching JSON Schema maxLength & Python len()) instead of UTF-16 units.
  const codePointLength = Array.from(route).length;
  if (codePointLength < 1 || codePointLength > 512) return false;
  return SAFE_IN_SITE_ROUTE_RE.test(route);
}

export function isValidPageId(pageId) {
  if (typeof pageId !== "string") return false;
  if (Array.from(pageId).length > 128) return false;
  return SAFE_PAGE_ID_RE.test(pageId);
}

export function isValidHintKey(key) {
  if (typeof key !== "string") return false;
  const len = Array.from(key).length;
  return len >= 1 && len <= 64;
}

function renderInline(text, target, doc) {
  const pattern = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]]+\]\(([^)\s]+)\))/g;
  let last = 0;
  let match;
  while ((match = pattern.exec(text))) {
    if (match.index > last) {
      target.append(doc.createTextNode(text.slice(last, match.index)));
    }
    const token = match[0];
    if (token.startsWith("**")) {
      const strong = doc.createElement("strong");
      strong.textContent = token.slice(2, -2);
      target.append(strong);
    } else if (token.startsWith("`")) {
      const code = doc.createElement("code");
      code.textContent = token.slice(1, -1);
      target.append(code);
    } else {
      const linkMatch = token.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
      const safeHref = linkMatch ? parseSafeHttpUrl(linkMatch[2]) : null;
      if (linkMatch && safeHref) {
        const anchor = doc.createElement("a");
        anchor.textContent = linkMatch[1];
        anchor.href = safeHref;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        target.append(anchor);
      } else {
        target.append(doc.createTextNode(token));
      }
    }
    last = match.index + token.length;
  }
  if (last < text.length) {
    target.append(doc.createTextNode(text.slice(last)));
  }
}

function splitTableCells(line) {
  if (!line.includes("|")) return null;
  const cells = line.trim().split(/(?<!\\)\|/);
  if (cells.length < 2) return null;
  if (!cells[0]) cells.shift();
  if (!cells[cells.length - 1]) cells.pop();
  if (!cells.length) return null;
  return cells.map((cell) => cell.trim().replace(/\\\|/g, "|"));
}

function buildTable(headers, alignment, rows, doc) {
  const table = doc.createElement("table");
  const thead = doc.createElement("thead");
  const headRow = doc.createElement("tr");
  headers.forEach((header, idx) => {
    const th = doc.createElement("th");
    th.scope = "col";
    th.dataset.align = alignment[idx] || "left";
    renderInline(header, th, doc);
    headRow.append(th);
  });
  thead.append(headRow);
  table.append(thead);

  const tbody = doc.createElement("tbody");
  for (const row of rows) {
    const tr = doc.createElement("tr");
    headers.forEach((_, idx) => {
      const td = doc.createElement("td");
      td.dataset.align = alignment[idx] || "left";
      renderInline(row[idx] || "", td, doc);
      tr.append(td);
    });
    tbody.append(tr);
  }
  table.append(tbody);

  const wrapper = doc.createElement("div");
  wrapper.className = "sc-table-scroll";
  wrapper.append(table);
  return wrapper;
}

export function renderMarkdown(text, doc = document) {
  const fragment = doc.createDocumentFragment();
  const sections = String(text || "").split("```");

  sections.forEach((section, index) => {
    if (index % 2 === 1) {
      const pre = doc.createElement("pre");
      const code = doc.createElement("code");
      const firstBreak = section.indexOf("\n");
      const body =
        firstBreak >= 0 && /^[a-zA-Z0-9_+-]{1,20}\r?\n/.test(section)
          ? section.slice(firstBreak + 1)
          : section;
      code.textContent = body.replace(/^\r?\n|\r?\n$/g, "");
      pre.append(code);
      fragment.append(pre);
      return;
    }

    const lines = section.split(/\r?\n/);
    let list = null;
    let listType = "";
    const closeList = () => {
      list = null;
      listType = "";
    };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const headers = splitTableCells(line);
      const delimiters =
        headers && i + 1 < lines.length ? splitTableCells(lines[i + 1]) : null;
      if (
        headers &&
        delimiters &&
        delimiters.length === headers.length &&
        delimiters.every((cell) => /^:?-+:?$/.test(cell))
      ) {
        const alignment = delimiters.map((cell) =>
          cell.endsWith(":") ? (cell.startsWith(":") ? "center" : "right") : "left"
        );
        const rows = [];
        i++;
        while (i + 1 < lines.length) {
          const cells = splitTableCells(lines[i + 1]);
          if (!cells) break;
          rows.push(cells);
          i++;
        }
        closeList();
        fragment.append(buildTable(headers, alignment, rows, doc));
        continue;
      }

      const bullet = line.match(/^\s*[-*]\s+(.*)$/);
      const ordered = line.match(/^\s*\d+[.)]\s+(.*)$/);
      const heading = line.match(/^\s*#{1,4}\s+(.*)$/);

      if (bullet || ordered) {
        const type = bullet ? "ul" : "ol";
        if (!list || listType !== type) {
          list = doc.createElement(type);
          listType = type;
          fragment.append(list);
        }
        const li = doc.createElement("li");
        renderInline((bullet || ordered)[1], li, doc);
        list.append(li);
        continue;
      }

      closeList();
      if (!line.trim()) continue;
      const p = doc.createElement("p");
      if (heading) {
        const strong = doc.createElement("strong");
        renderInline(heading[1], strong, doc);
        p.append(strong);
      } else {
        renderInline(line, p, doc);
      }
      fragment.append(p);
    }
  });

  return fragment;
}

export async function copyText(text, env = globalThis) {
  const value = String(text ?? "");
  const clip = env?.navigator?.clipboard;
  if (clip && typeof clip.writeText === "function") {
    await clip.writeText(value);
    return true;
  }
  const doc = env?.document;
  if (doc && typeof doc.createElement === "function" && typeof doc.execCommand === "function") {
    const area = doc.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    doc.body.append(area);
    area.select();
    try {
      return Boolean(doc.execCommand("copy"));
    } finally {
      area.remove();
    }
  }
  return false;
}
