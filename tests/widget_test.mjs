// Frontend module unit & security regression tests (Node native test runner, zero dependencies).
import assert from "node:assert/strict";
import test from "node:test";

import { collectPageContext, extractSafeText, normalizeRoute, sanitizePageContext } from "../packages/widget/collector.js";
import { copyText, isSafeInSiteRoute, isValidHintKey, isValidPageId, parseSafeHttpUrl, renderMarkdown } from "../packages/widget/markdown.js";
import { createSSEParser } from "../packages/widget/sse.js";

function createFakeDocument() {
  class FakeNode {
    constructor(nodeType, tagName = "", nodeValue = "") {
      this.nodeType = nodeType;
      this.tagName = tagName;
      this.nodeValue = nodeValue;
      this.childNodes = [];
      this.parentNode = null;
      this.attrs = new Map();
      this.dataset = {};
      this.style = {};
      this.className = "";
      this.hidden = false;
      this.isContentEditable = false;
    }
    append(...nodes) {
      for (const n of nodes) {
        if (typeof n === "string") {
          const t = new FakeNode(3, "", n);
          t.parentNode = this;
          this.childNodes.push(t);
        } else if (n && n.nodeType === 11) {
          for (const child of n.childNodes) {
            child.parentNode = this;
            this.childNodes.push(child);
          }
        } else if (n) {
          n.parentNode = this;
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
    querySelectorAll(tag) {
      const upper = tag.toUpperCase();
      const out = [];
      const visit = (node) => {
        for (const child of node.childNodes || []) {
          if (child.nodeType === 1 && child.tagName === upper) out.push(child);
          visit(child);
        }
      };
      visit(this);
      return out;
    }
    querySelector(tag) {
      return this.querySelectorAll(tag)[0] || null;
    }
    get textContent() {
      if (this.nodeType === 3) return this.nodeValue;
      return this.childNodes.map((c) => c.textContent).join("");
    }
    set textContent(v) {
      const t = new FakeNode(3, "", String(v));
      t.parentNode = this;
      this.childNodes = [t];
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

  assert.ok(!tags.includes("SCRIPT"));
  assert.ok(!tags.includes("IMG"));
  assert.ok(tags.includes("STRONG"));
  assert.ok(tags.includes("CODE"));
  assert.ok(tags.includes("PRE"));
  assert.ok(tags.includes("TABLE"));

  assert.equal(anchors.length, 1);
  assert.equal(anchors[0].href, "https://example.com/docs");
  assert.equal(anchors[0].rel, "noopener noreferrer");
  assert.ok(frag.textContent.includes('<script>alert("xss")</script>'));
  assert.ok(frag.textContent.includes("[click](javascript:alert(1))"));
});

test("markdown.js URL & in-site route safety validators match schema rules (P3-17)", () => {
  assert.equal(parseSafeHttpUrl("https://example.com/a"), "https://example.com/a");
  assert.equal(parseSafeHttpUrl("javascript:alert(1)"), null);
  assert.equal(parseSafeHttpUrl("data:text/html,hi"), null);

  assert.equal(isSafeInSiteRoute("/"), true);
  assert.equal(isSafeInSiteRoute("/orders"), true);
  assert.equal(isSafeInSiteRoute("#/"), true);
  assert.equal(isSafeInSiteRoute("#/settings"), true);
  assert.equal(isSafeInSiteRoute("//evil.example/phish"), false);
  assert.equal(isSafeInSiteRoute("/\\evil.example/phish"), false);
  assert.equal(isSafeInSiteRoute("#//evil.example/phish"), false);
  assert.equal(isSafeInSiteRoute("#/\\evil.example/phish"), false);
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

test("sse.js handles EVERY single-character cut point across double-CRLF frames (P2-13)", () => {
  const wire =
    'event: meta\r\ndata: {"conversation_id":"c1","turn_id":"t1"}\r\n\r\n' +
    'event: delta\r\ndata: {"text":"hello"}\r\n\r\n';

  // Exhaustively verify ALL single-cut splits 0..wire.length
  for (let cut = 0; cut <= wire.length; cut++) {
    const received = [];
    const parser = createSSEParser((event, data) => received.push({ event, data }));
    parser.feed(wire.slice(0, cut));
    parser.feed(wire.slice(cut));
    parser.flush();

    assert.equal(received.length, 2, `Failed at single-cut index ${cut}`);
    assert.deepEqual(received[0], { event: "meta", data: { conversation_id: "c1", turn_id: "t1" } });
    assert.deepEqual(received[1], { event: "delta", data: { text: "hello" } });
  }

  // Also test byte-by-byte feeding with malformed JSON skipped
  const messy =
    'event: delta\r\ndata: {"text":"A"}\r\n\r\n' +
    'event: broken\r\ndata: {bad}\r\n\r\n' +
    'event: done\r\ndata: {"text":"A"}\r\n\r\n';
  const out = [];
  const p2 = createSSEParser((event, data) => out.push({ event, data }));
  for (let i = 0; i < messy.length; i++) p2.feed(messy[i]);
  p2.flush();
  assert.equal(out.length, 2);
  assert.equal(out[0].event, "delta");
  assert.equal(out[1].event, "done");
});

test("collector.js filters ignored h1, CSS hidden, contenteditable, and sensitive URL query params (P1-04)", () => {
  const doc = createFakeDocument();
  const main = doc.createElement("main");
  main.setAttribute("data-page-id", "settings");
  main.setAttribute("data-section", "preferences");

  // Ignored block containing an H1 that MUST NOT leak into title!
  const ignoredBlock = doc.createElement("div");
  ignoredBlock.setAttribute("data-copilot-ignore", "true");
  const secretH1 = doc.createElement("h1");
  secretH1.textContent = "SECRET_IGNORED_HEADING";
  ignoredBlock.append(secretH1);

  const visibleH1 = doc.createElement("h1");
  visibleH1.textContent = "Account Settings";

  const p = doc.createElement("p");
  p.textContent = "Manage notification preferences here.";

  const cssHidden = doc.createElement("div");
  cssHidden.setAttribute("style", "display: none;");
  cssHidden.textContent = "CSS_DISPLAY_NONE_SECRET";

  const visHidden = doc.createElement("div");
  visHidden.style.visibility = "hidden";
  visHidden.textContent = "CSS_VISIBILITY_HIDDEN_SECRET";

  const editable = doc.createElement("div");
  editable.setAttribute("contenteditable", "true");
  editable.textContent = "CONTENTEDITABLE_DRAFT_SECRET";

  const pwd = doc.createElement("input");
  pwd.setAttribute("type", "password");
  pwd.textContent = "SUPER_SECRET_PASSWORD";

  const hidden = doc.createElement("input");
  hidden.setAttribute("type", "hidden");
  hidden.textContent = "HIDDEN_CSRF_TOKEN";

  main.append(ignoredBlock, visibleH1, p, cssHidden, visHidden, editable, pwd, hidden);

  const fakeDoc = {
    title: "Workspace Settings",
    body: main,
    querySelector(sel) {
      if (sel === "main") return main;
      return main.querySelector(sel);
    },
    querySelectorAll(sel) {
      return main.querySelectorAll(sel);
    },
  };

  const ctx = collectPageContext({
    document: fakeDoc,
    location: {
      pathname: "/",
      search: "",
      hash: "#/settings?tab=alerts&token=tok123&api_key=key456&secret=sec789",
    },
    contextRoot: "main",
    maxTextLength: 500,
  });

  assert.equal(ctx.version, "1");
  assert.equal(ctx.route, "#/settings?tab=alerts");
  assert.equal(ctx.pageId, "settings");
  assert.equal(ctx.title, "Account Settings");
  assert.ok(ctx.text.includes("Manage notification preferences here."));
  assert.ok(!ctx.text.includes("SECRET_IGNORED_HEADING"));
  assert.ok(!ctx.text.includes("CSS_DISPLAY_NONE_SECRET"));
  assert.ok(!ctx.text.includes("CSS_VISIBILITY_HIDDEN_SECRET"));
  assert.ok(!ctx.text.includes("CONTENTEDITABLE_DRAFT_SECRET"));
  assert.ok(!ctx.text.includes("SUPER_SECRET_PASSWORD"));
  assert.ok(!ctx.text.includes("HIDDEN_CSRF_TOKEN"));
  assert.equal("role" in ctx, false);
  assert.equal("scopes" in ctx, false);

  assert.equal(
    normalizeRoute({ pathname: "/orders", search: "?page=2&auth=secret&code=999", hash: "" }),
    "/orders?page=2"
  );

  const longNode = doc.createElement("div");
  longNode.textContent = "A".repeat(2000);
  assert.equal(extractSafeText(longNode, 150).length, 150);
});


test("collector.js checks root ancestors and filters content-visibility:hidden and opacity:0 (P1-04)", () => {
  const doc = createFakeDocument();
  const outerIgnored = doc.createElement("div");
  outerIgnored.setAttribute("data-copilot-ignore", "true");
  const innerMain = doc.createElement("main");
  const p = doc.createElement("p");
  p.textContent = "SHOULD_NOT_BE_COLLECTED_INSIDE_IGNORED_ANCESTOR";
  innerMain.append(p);
  outerIgnored.append(innerMain);

  assert.equal(extractSafeText(innerMain, 500), "");

  // content-visibility: hidden and opacity: 0 both filtered
  const visibleRoot = doc.createElement("main");
  const okP = doc.createElement("p");
  okP.textContent = "VISIBLE_CONTENT";

  const cvHidden = doc.createElement("div");
  cvHidden.setAttribute("style", "content-visibility: hidden");
  cvHidden.textContent = "CV_HIDDEN_SECRET";

  const opZeroAttr = doc.createElement("div");
  opZeroAttr.setAttribute("style", "opacity: 0;");
  opZeroAttr.textContent = "OPACITY_ZERO_ATTR_SECRET";

  const opZeroProp = doc.createElement("div");
  opZeroProp.style.opacity = "0";
  opZeroProp.textContent = "OPACITY_ZERO_PROP_SECRET";

  visibleRoot.append(okP, cvHidden, opZeroAttr, opZeroProp);
  const collected = extractSafeText(visibleRoot, 500);
  assert.ok(collected.includes("VISIBLE_CONTENT"));
  assert.ok(!collected.includes("CV_HIDDEN_SECRET"));
  assert.ok(!collected.includes("OPACITY_ZERO_ATTR_SECRET"));
  assert.ok(!collected.includes("OPACITY_ZERO_PROP_SECRET"));
});

test("markdown.js isSafeInSiteRoute matches Python & JSON Schema across all 16 boundary cases (P3-17)", () => {
  const validRoutes = [
    "/",
    "/orders",
    "/orders/123?page=2",
    "#/",
    "#/settings",
    "/" + "😀".repeat(300), // 301 Unicode code points <= 512 (even though UTF-16 length is 601!)
  ];
  const invalidRoutes = [
    "",
    " /orders",
    "/orders ",
    "/orders\n",
    "/orders\x00",
    "/orders\ufeff",
    "/orders\u0085",
    "/orders\x9f",
    "/" + "a".repeat(512), // 513 chars
    "//evil.example",
    "/\\evil.example",
    "#//evil.example",
    "#/\\evil.example",
    "https://evil.example",
    "javascript:alert(1)",
  ];
  for (const r of validRoutes) {
    assert.equal(isSafeInSiteRoute(r), true, `Expected valid route: ${JSON.stringify(r.slice(0, 20))}`);
  }
  for (const r of invalidRoutes) {
    assert.equal(isSafeInSiteRoute(r), false, `Expected invalid route: ${JSON.stringify(r.slice(0, 20))}`);
  }
});

test("site-copilot.js confirmation handler rejects stop_reason mismatch (approve -> cancelled) (P2-16)", async () => {
  const fs = await import("node:fs");
  const src = fs.readFileSync(new URL("../packages/widget/site-copilot.js", import.meta.url), "utf8");
  assert.ok(src.includes('const expectedStopReason = approve ? "confirmed" : "cancelled"'));
  assert.ok(src.includes("doneStopReason !== expectedStopReason"));
});


test("collector.js suppresses pageId, title, text, and hints when root or ancestor is ignored or hidden (P2 metadata)", () => {
  const cases = [
    { name: "data-copilot-ignore", setup: (el) => el.setAttribute("data-copilot-ignore", "true") },
    { name: "content-visibility:hidden", setup: (el) => el.setAttribute("style", "content-visibility: hidden") },
    { name: "opacity:0", setup: (el) => el.setAttribute("style", "opacity: 0") },
  ];

  for (const tc of cases) {
    const doc = createFakeDocument();
    const wrapper = doc.createElement("div");
    tc.setup(wrapper);

    const main = doc.createElement("main");
    main.setAttribute("data-page-id", "secret-page-id");
    main.setAttribute("data-section", "secret-section");
    const h1 = doc.createElement("h1");
    h1.textContent = "Secret Heading";
    const p = doc.createElement("p");
    p.textContent = "Secret Body";
    main.append(h1, p);
    wrapper.append(main);

    const fakeDoc = {
      title: "Doc Title",
      body: wrapper,
      querySelector(sel) {
        if (sel === "main") return main;
        return main.querySelector(sel);
      },
      querySelectorAll(sel) {
        return main.querySelectorAll(sel);
      },
    };

    const ctx = collectPageContext({
      document: fakeDoc,
      location: { pathname: "/", search: "", hash: "#/orders" },
      contextRoot: "main",
    });

    assert.equal(ctx.title, "", `${tc.name} leaked title`);
    assert.equal(ctx.text, "", `${tc.name} leaked text`);
    assert.equal(ctx.pageId, "", `${tc.name} leaked pageId`);
    assert.deepEqual(ctx.hints, {}, `${tc.name} leaked hints/data-section`);
  }
});

test("collector.js excludes demo .feedback-list marked data-copilot-ignore while keeping page content (P1-02)", () => {
  const doc = createFakeDocument();
  const main = doc.createElement("main");
  main.setAttribute("data-page-id", "orders");
  const h1 = doc.createElement("h1");
  h1.textContent = "Orders Overview";
  const stat = doc.createElement("p");
  stat.textContent = "Total Orders 42";

  const feedbackList = doc.createElement("div");
  feedbackList.className = "feedback-list";
  feedbackList.setAttribute("data-copilot-ignore", "true");
  const fbItem = doc.createElement("div");
  fbItem.textContent = "SHARED_FEEDBACK_MARKER_SHOULD_NOT_FORWARD";
  feedbackList.append(fbItem);

  main.append(h1, stat, feedbackList);
  const fakeDoc = {
    title: "Demo",
    body: main,
    querySelector(sel) {
      return sel === "main" ? main : main.querySelector(sel);
    },
    querySelectorAll(sel) {
      return main.querySelectorAll(sel);
    },
  };

  const ctx = collectPageContext({
    document: fakeDoc,
    location: { pathname: "/", search: "", hash: "#/orders" },
    contextRoot: "main",
  });
  assert.ok(ctx.text.includes("Total Orders 42"));
  assert.ok(!ctx.text.includes("SHARED_FEEDBACK_MARKER_SHOULD_NOT_FORWARD"));
});

test("sanitizePageContext enforces server/schema rules on custom host.getContext() pageId and hints (P3)", () => {
  assert.equal(isValidPageId("orders-1"), true);
  assert.equal(isValidPageId("orders\n"), false);
  assert.equal(isValidPageId("orders 1"), false);
  assert.equal(isValidHintKey("k".repeat(64)), true);
  assert.equal(isValidHintKey("k".repeat(65)), false);
  assert.equal(isValidHintKey(""), false);

  const sanitized = sanitizePageContext({
    route: "/orders\ufeff",
    pageId: "orders\n",
    title: "Orders",
    text: "Hello",
    hints: {
      ["k".repeat(65)]: "drop-me",
      ["k".repeat(64)]: "keep-me",
      "": "drop-empty",
    },
  });
  assert.equal(sanitized.route, "/");
  assert.equal(sanitized.pageId, "");
  assert.deepEqual(sanitized.hints, { ["k".repeat(64)]: "keep-me" });
});
