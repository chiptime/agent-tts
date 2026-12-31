/* node --test suite for P132-64: Cache watch UI in push.js. */

const test = require("node:test");
const assert = require("node:assert");
const { createPushUI } = require("../../src/herdr_brain/static/push.js");

function makeNode() {
  const node = {
    attributes: {},
    children: [],
    textContent: "",
    disabled: false,
    listeners: {},
    classList: {
      add(c) { node.attributes["class"] = (node.attributes["class"] || "") + " " + c; },
      remove(c) {
        node.attributes["class"] = (node.attributes["class"] || "")
          .split(/\s+/).filter((x) => x && x !== c).join(" ");
      },
      toggle(c, force) {
        const has = (node.attributes["class"] || "").split(/\s+/).includes(c);
        const want = force === undefined ? !has : !!force;
        if (want) node.classList.add(c);
        else node.classList.remove(c);
      },
      contains(c) {
        return (node.attributes["class"] || "").split(/\s+/).includes(c);
      },
    },
    appendChild(child) { node.children.push(child); return child; },
    get firstChild() { return node.children[0] || null; },
    removeChild(child) {
      const i = node.children.indexOf(child);
      if (i >= 0) node.children.splice(i, 1);
      return child;
    },
    setAttribute(name, value) { node.attributes[name] = String(value); },
    getAttribute(name) { return node.attributes[name]; },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    dispatch(type, event) { (node.listeners[type] || []).forEach((fn) => fn(event)); },
  };
  return node;
}

function makeDoc() {
  const ids = {};
  return {
    createElement: () => makeNode(),
    createTextNode: (text) => ({ textContent: text }),
    getElementById(id) {
      if (!ids[id]) ids[id] = makeNode();
      return ids[id];
    },
  };
}

function findByClass(root, className) {
  const found = [];
  const walk = (node) => {
    for (const child of node.children || []) {
      const classes = (child.attributes["class"] || "").split(/\s+/);
      if (classes.includes(className)) found.push(child);
      walk(child);
    }
  };
  walk(root);
  return found;
}

function makeUI(handler, extra) {
  const calls = [];
  const doc = makeDoc();
  const toasts = [];
  const ui = createPushUI(Object.assign({
    doc,
    getRegistration: () => Promise.resolve(null),
    notificationPermission: () => "granted",
    showToast: (text, ms) => toasts.push({ text, ms }),
    request: (url, opts) => {
      calls.push({ url, opts: opts || {} });
      return handler(url, opts || {});
    },
  }, extra));
  return { ui, doc, calls, toasts };
}

test("refresh fetches /push/cache-watch and renders empty state honestly", async () => {
  const { ui, doc, calls } = makeUI((url) => {
    if (url === "/push/key") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ enabled: true, public_key: "PUBKEY" }) });
    if (url === "/push/snooze") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ muted: false, muted_until_ms: null }) });
    if (url === "/push/cache-watch") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ panes: [], global_enabled: false }) });
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
  });
  await ui.refresh();
  // P132-62b: the same Settings-open seam also reads the subscriptions list.
  assert.deepEqual(calls.map((c) => c.url), ["/push/key", "/push/snooze", "/push/cache-watch", "/push/subscriptions"]);
  const root = doc.getElementById("push-box");
  assert.equal(findByClass(root, "push-watch").length, 1);
  assert.equal(findByClass(root, "push-watch-empty").length, 1);
  assert.equal(findByClass(root, "push-watch-row").length, 0);
});

test("cache watch renders label or pane_id strictly via textContent and removes via POST", async () => {
  const xssLabel = "<img src=x onerror=alert(1)>";
  let panes = [
    { pane_id: "pane-1", label: xssLabel, last_seen_ms: 1000, last_sent_ms: null },
    { pane_id: "pane-2", label: "", last_seen_ms: 2000, last_sent_ms: null },
  ];
  const notified = [];
  const { ui, doc, calls } = makeUI((url, opts) => {
    if (url === "/push/key") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ enabled: true, public_key: "PUBKEY" }) });
    if (url === "/push/snooze") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ muted: false, muted_until_ms: null }) });
    if (url === "/push/cache-watch" && opts.method === "POST") {
      const body = JSON.parse(opts.body);
      panes = panes.filter((p) => p.pane_id !== body.pane_id);
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ pane_id: body.pane_id, watched: body.watched, panes, global_enabled: false }) });
    }
    if (url === "/push/cache-watch") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ panes, global_enabled: false }) });
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
  }, { onCacheWatchChange: (cw) => notified.push(cw.panes.map((p) => p.pane_id)) });

  await ui.refresh();
  const root = doc.getElementById("push-box");
  const labels = findByClass(root, "push-watch-label");
  assert.equal(labels.length, 2);
  assert.equal(labels[0].textContent, xssLabel);
  assert.equal(labels[0].children.length, 0);
  assert.equal(labels[1].textContent, "pane-2");
  assert.equal(ui.isPaneWatched("pane-1"), true);
  assert.equal(ui.isPaneWatched("pane-9"), false);

  const removeBtns = findByClass(root, "push-watch-remove");
  assert.equal(removeBtns.length, 2);
  removeBtns[0].dispatch("click", {});
  await new Promise((resolve) => setImmediate(resolve));

  const post = calls.find((c) => c.url === "/push/cache-watch" && c.opts.method === "POST");
  assert.ok(post);
  assert.equal(JSON.parse(post.opts.body).pane_id, "pane-1");
  assert.equal(JSON.parse(post.opts.body).watched, false);
  assert.equal(ui.isPaneWatched("pane-1"), false);
  assert.equal(findByClass(root, "push-watch-row").length, 1);
  assert.deepEqual(notified[notified.length - 1], ["pane-2"]);
});

test("cache watch HTTP error preserves previous list and shows inline role=alert error", async () => {
  const initialPanes = [{ pane_id: "pane-1", label: "alpha", last_seen_ms: 1000, last_sent_ms: null }];
  const { ui, doc } = makeUI((url, opts) => {
    if (url === "/push/key") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ enabled: true, public_key: "PUBKEY" }) });
    if (url === "/push/snooze") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ muted: false, muted_until_ms: null }) });
    if (url === "/push/cache-watch" && opts.method === "POST") {
      return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ detail: "disk full" }) });
    }
    if (url === "/push/cache-watch") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ panes: initialPanes, global_enabled: false }) });
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
  });

  await ui.refresh();
  const root = doc.getElementById("push-box");
  const outcome = await ui.setCacheWatch("pane-1", false, "alpha");
  assert.equal(outcome, null);
  assert.equal(ui.isPaneWatched("pane-1"), true);
  assert.equal(findByClass(root, "push-watch-row").length, 1);
  const errs = findByClass(root, "push-watch-error");
  assert.equal(errs.length, 1);
  assert.equal(errs[0].attributes.role, "alert");
  assert.match(errs[0].textContent, /disk full/);
});

test("stale GET /push/cache-watch cannot overwrite a newer POST /push/cache-watch", async () => {
  let resolveStaleGet;
  const { ui } = makeUI((url, opts) => {
    if (url === "/push/key") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ enabled: true, public_key: "PUBKEY" }) });
    if (url === "/push/snooze") return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ muted: false, muted_until_ms: null }) });
    if (url === "/push/cache-watch" && opts.method === "POST") {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: () => Promise.resolve({
          pane_id: "pane-1",
          watched: true,
          panes: [{ pane_id: "pane-1", label: "alpha", last_seen_ms: 1000, last_sent_ms: null }],
          global_enabled: false,
        }),
      });
    }
    if (url === "/push/cache-watch") {
      return new Promise((resolve) => { resolveStaleGet = resolve; });
    }
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
  });

  const refreshing = ui.refresh();
  let ticks = 0;
  while (!resolveStaleGet && ticks++ < 20) await new Promise((resolve) => setImmediate(resolve));
  assert.ok(resolveStaleGet, "expected GET /push/cache-watch to be issued");
  await ui.setCacheWatch("pane-1", true, "alpha");
  resolveStaleGet({
    ok: true,
    status: 200,
    json: () => Promise.resolve({ panes: [], global_enabled: false }),
  });
  await refreshing;
  assert.equal(ui.isPaneWatched("pane-1"), true);
});
