// Frontend module unit & security regression tests (Node native test runner, zero dependencies).
import assert from "node:assert/strict";
import test from "node:test";

import { collectPageContext, extractSafeText, normalizeRoute } from "../packages/widget/collector.js";
import { copyText, isSafeInSiteRoute, parseSafeHttpUrl, renderMarkdown } from "../packages/widget/markdown.js";
import { createSSEParser } from "../packages/widget/sse.js";

// Minimal DOM stub for pure Node testing of DOM-building markdown renderer & collector.
function createFakeDocument() {
  class FakeNode {
    constructor(nodeType, tagName = "", nodeValue = "") {
      this.nodeType = nodeType;
      this.tagName = tagName;
      this.nodeValue = nodeValue;
      this.childNodes = [];
      this.attrs = new Map();
      this.dataset = {};
      this.className = "";
      this.hidden = false;
    }
    append(...nodes) {
      for (const n of nodes) {
        if (typeof n === "string") {
          this.childNodes.push(new FakeNode(3, "", n));
        } else if (n && n.nodeType === 11) {
          this.childNodes.push(...n.childNodes);
        } else if (n) {
          this.childNodes.push(n);
        }
      }
    }
    setAttribute(k, v) {
      this.attrs.set(k, String(v));
    }
    getAttribute(k) {
      return this.attrs.get(k) ?? "";
    }
    hasAttribute(k) {
      return this.attrs.has(k);
    }
    get textContent() {
      if (this.nodeType === 3) return this.nodeValue;
      return this.childNodes.map((c) => c.textContent).join("");
    }
    set textContent(v) {
      this.childNodes = [new FakeNode(3, "", String(v))];
    }
  }

  return {
    createElement(tag) {
      return new FakeNode(1, tag.toUpperCase());
    },
    createTextNode(text) {
      return new FakeNode(3, "", String(text));
    },
    createDocumentFragment() {
      return new FakeNode(11, "#fragment");
    },
    FakeNode,
  };
}

function walkNodes(node, visit) {
  visit(node);
  for (const child of node.childNodes || []) {
    walkNodes(child, visit);
  }
}

test("markdown.js blocks XSS raw HTML and javascript: links while rendering safe markdown", () => {
  const doc = createFakeDocument();
  const payload = [
    "# Heading",
    "",
    'Hello <script>alert("xss")</script> and <img src=x onerror=alert(1)>',
    "",
    "- **Bold item** with `inline_code`",
    "- Bad link: [click](javascript:alert(1))",
    "- Good link: [docs](https://example.com/docs)",
    "",
    "| Col A | Col B |",
    "| :--- | ---: |",
    "| val1 | 42 |",
    "",
    "```js",
    "const x = '<script>no</script>';",
    "```",
  ].join("\n");

  const frag = renderMarkdown(payload, doc);
  const tags = [];
  const anchors = [];
  walkNodes(frag, (node) => {
    if (node.nodeType === 1) {
      tags.push(node.tagName);
      if (node.tagName === "A") anchors.push(node);
    }
  });

  // Zero raw HTML script or img elements created
  assert.ok(!tags.includes("SCRIPT"));
  assert.ok(!tags.includes("IMG"));
  assert.ok(tags.includes("STRONG"));
  assert.ok(tags.includes("CODE"));
  assert.ok(tags.includes("PRE"));
  assert.ok(tags.includes("TABLE"));

  // Only the safe https:// link became an <a>; javascript: link remained inert text
  assert.equal(anchors.length, 1);
  assert.equal(anchors[0].href, "https://example.com/docs");
  assert.equal(anchors[0].rel, "noopener noreferrer");
  assert.ok(frag.textContent.includes("<script>alert(\"xss\")</script>"));
  assert.ok(frag.textContent.includes("[click](javascript:alert(1))"));
});

test("markdown.js URL & in-site route safety validators", () => {
  assert.equal(parseSafeHttpUrl("https://example.com/a"), "https://example.com/a");
  assert.equal(parseSafeHttpUrl("javascript:alert(1)"), null);
  assert.equal(parseSafeHttpUrl("data:text/html,hi"), null);

  assert.equal(isSafeInSiteRoute("/orders"), true);
  assert.equal(isSafeInSiteRoute("#/settings"), true);
  assert.equal(isSafeInSiteRoute("//evil.example/phish"), false);
  assert.equal(isSafeInSiteRoute("https://evil.example"), false);
  assert.equal(isSafeInSiteRoute("javascript:alert(1)"), false);
});

test("markdown.js copyText works reliably via clipboard API without shadowing", async () => {
  let written = "";
  const ok = await copyText("Copied reply text", {
    navigator: {
      clipboard: {
        async writeText(val) {
          written = val;
        },
      },
    },
  });
  assert.equal(ok, true);
  assert.equal(written, "Copied reply text");
});

test("sse.js parses chunked, CRLF, multi-event, and ignores malformed JSON safely", () => {
  const received = [];
  const parser = createSSEParser((event, data) => received.push({ event, data }));

  const wire =
    'event: meta\r\ndata: {"conversation_id":"c1","turn_id":"t1"}\r\n\r\n' +
    'event: delta\ndata: {"text":"Hel"}\n\n' +
    'event: broken\ndata: {not-json}\n\n' +
    'event: delta\ndata: {"text":"lo"}\n\n' +
    'event: done\ndata: {"text":"Hello"}\n\n';

  // Feed in tiny 7-char chunks to stress boundary handling
  for (let i = 0; i < wire.length; i += 7) {
    parser.feed(wire.slice(i, i + 7));
  }
  parser.flush();

  assert.equal(received.length, 4);
  assert.deepEqual(received[0], { event: "meta", data: { conversation_id: "c1", turn_id: "t1" } });
  assert.deepEqual(received[1], { event: "delta", data: { text: "Hel" } });
  assert.deepEqual(received[2], { event: "delta", data: { text: "lo" } });
  assert.deepEqual(received[3], { event: "done", data: { text: "Hello" } });
});

test("collector.js captures PageContext v1 and strips passwords, hidden, ignored, and sensitive fields", () => {
  const doc = createFakeDocument();
  const main = doc.createElement("main");
  main.setAttribute("data-page-id", "settings");
  main.setAttribute("data-section", "preferences");

  const h1 = doc.createElement("h1");
  h1.textContent = "Account Settings";
  const p = doc.createElement("p");
  p.textContent = "Manage notification preferences here.";

  const pwd = doc.createElement("input");
  pwd.setAttribute("type", "password");
  pwd.textContent = "SUPER_SECRET_PASSWORD";

  const hidden = doc.createElement("input");
  hidden.setAttribute("type", "hidden");
  hidden.textContent = "HIDDEN_CSRF_TOKEN";

  const ignored = doc.createElement("div");
  ignored.setAttribute("data-copilot-ignore", "true");
  ignored.textContent = "PRIVATE_AUDIT_BLOCK";

  const script = doc.createElement("script");
  script.textContent = "window.__secret = 'abc'";

  main.append(h1, p, pwd, hidden, ignored, script);

  const fakeDoc = {
    title: "Workspace Settings",
    body: main,
    querySelector(sel) {
      if (sel === "main") return main;
      if (sel === "h1") return h1;
      return null;
    },
  };
  main.querySelector = (sel) => (sel === "h1" ? h1 : null);

  const ctx = collectPageContext({
    document: fakeDoc,
    location: { pathname: "/", search: "", hash: "#/settings" },
    contextRoot: "main",
    maxTextLength: 500,
  });

  assert.equal(ctx.version, "1");
  assert.equal(ctx.route, "#/settings");
  assert.equal(ctx.pageId, "settings");
  assert.equal(ctx.title, "Account Settings");
  assert.ok(ctx.text.includes("Manage notification preferences here."));
  assert.ok(!ctx.text.includes("SUPER_SECRET_PASSWORD"));
  assert.ok(!ctx.text.includes("HIDDEN_CSRF_TOKEN"));
  assert.ok(!ctx.text.includes("PRIVATE_AUDIT_BLOCK"));
  assert.ok(!ctx.text.includes("__secret"));
  assert.equal("role" in ctx, false);
  assert.equal("scopes" in ctx, false);
  assert.equal(normalizeRoute({ pathname: "/orders", search: "?page=2", hash: "" }), "/orders?page=2");

  // Length cap enforced
  const longNode = doc.createElement("div");
  longNode.textContent = "A".repeat(2000);
  assert.equal(extractSafeText(longNode, 150).length, 150);
});
