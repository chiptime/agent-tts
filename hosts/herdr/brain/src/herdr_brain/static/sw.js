/* herdr-brain service worker: offline shell (S4) + Web Push (S5).
 *
 * OFFLINE SHELL (doc 09). This worker used to be a deliberate
 * pass-through; it now precaches the app shell and nothing else. The
 * build stamp the server renders into the index (?v=<git hash> and the
 * footer) IS the shell identity: at install the worker fetches "/",
 * reads the stamped asset refs out of that HTML, and precaches exactly
 * those URLs under brain-shell-<build>. Activation deletes every
 * other brain-shell cache (a stale build never serves a mixed shell).
 *
 * Routing:
 *  - navigations → network-first, falling back to the cached "/"
 *    (ignoreSearch, so deep links like /?pane_id=w1:p2 resolve offline);
 *  - the EXPLICIT shell asset list → cache-first (stamped URLs change
 *    with the build, so a hit is by construction the current shell);
 *  - EVERYTHING else → network only. The API denylist is written out
 *    below for the reader, but the rule is default-deny: anything not
 *    in the shell list is never cached (risk 2: an authenticated
 *    transcript or approval body must never live in a persistent
 *    cache). Only 200, non-redirected, same-origin (basic) responses
 *    are ever stored (risk 1: an error page cached as the shell would
 *    brick the installed PWA).
 *
 * PUSH DISCIPLINE (S5, unchanged). `push` events carry the brain's own
 * payload contract (v/kind/pane_id/title/body/tag + optional
 * question/actions). The worker shows them with the payload's tag (the
 * herd slot collapses, retracts and is replaced by the coordinator
 * server-side — the tag is what makes the phone's notification drawer
 * follow).
 *
 * GATE BUTTON DECISION (deliberate, safe option): the brain's push
 * payloads may carry approve/reject actions for a live approval gate,
 * but this worker NEVER answers them itself. A decision POST would need
 * a credential the worker must not hold: the device bearer lives in the
 * page's localStorage (unreadable from here), and shipping the server's
 * approval token inside a payload would put a write secret on the wire
 * the phone's lock screen guards far worse than the PWA does. So every
 * tap — action button or body — only FOCUSES (or opens) the PWA; the
 * decision then happens in the page, where the approval card already
 * runs with the device bearer behind the access gate. The buttons exist
 * to say what to do, and to get the operator one tap away from doing
 * it.
 *
 * A body tap carries one more thing: the chat it is about. The pane id
 * rides the click plan — a NEW window opens on /?pane_id=<id>, and an
 * already-open window gets a brain-open-pane message so it switches
 * chats without a reload (a reload would drop the live call state).
 */

/* ── pure helpers (exported for tests/js) ───────────────────────────── */

/* The explicit shell: every static asset this PWA loads. A file not in
 * this list is never cached, even same-origin. */
var SHELL_ASSETS = [
  "/app.js", "/endpointing.js", "/vad.js", "/approval.js", "/pairing.js",
  "/destructive.js", "/history.js", "/dialogs.js", "/receipts.js",
  "/send-track.js", "/files.js", "/diff-model.js",
  "/push.js", "/reader.js", "/toast.js", "/karaoke.js", "/announce.js",
  "/herd-group.js", "/mermaid.min.js", "/mermaid-viewer.js", "/speech.js",
  "/tts-engine.js", "/consult.js", "/calls.js",
  "/i18n.js", "/i18n/es.js", "/i18n/en.js",
  "/settings.js", "/updates.js", "/dock.js", "/palette.js",
  "/cockpit.js", "/herd-sheet.js", "/call-engine.js",
  "/stream-uplink.js", "/stream-worklet.js", "/confirm.js", "/walky.js",
  "/sent.js", "/attachments.js", "/pins.js", "/crew.js", "/pane-actions.js",
  "/pathlinks.js", "/sparkline.js", "/idle.js", "/toolcards.js", "/subagents.js",
  "/zoom.js", "/diff-comments.js",
  "/composer-expanded.js", "/at-complete.js", "/hold-queue.js", "/keys-queue.js",
  "/actions-palette.js", "/shortcuts.js",
  "/sw.js", "/manifest.webmanifest", "/icon.svg",
];
var SHELL_ASSET_SET = {};
for (var i = 0; i < SHELL_ASSETS.length; i++) SHELL_ASSET_SET[SHELL_ASSETS[i]] = true;

/* Assets that must never be frozen at an older build. /stream-worklet.js
 * and PN-06's /confirm.js are loaded by app.js (not referenced by the
 * rendered index), so they have no ?v= stamp of their own: cache-first
 * could keep an old AudioWorklet processor — or an older
 * destructive-confirmation card next to a NEWER app.js — in the PWA
 * forever (the 2026-11-06 mixed-shell lesson). They stay in SHELL_ASSETS
 * for the offline fallback, but the network is always tried first. */
// The running server can also serve a new karaoke engine under the same stamp.
var NETWORK_FIRST_ASSETS = { "/stream-worklet.js": true, "/confirm.js": true, "/tts-engine.js": true };

/* The API denylist, spelled out for the reader — the routing rule is
 * default-deny, so this list is documentation plus a belt: even if a
 * path were ever added to the shell by mistake, these stay network. */
var API_DENYLIST = [
  "/events", "/ask", "/transcribe", "/audio/", "/history", "/view", "/herd",
  "/push/", "/msg/", "/operator/", "/pane/", "/tab/", "/approval/", "/call/",
  "/devices", "/pair", "/build", "/tts", "/reset", "/conversation",
  "/call-history", "/crew/status", "/session/folders", "/session/worktree",
  "/workspace/", "/load",
];

var CACHE_PREFIX = "brain-shell-";

/* PN-08 S3: the operator's per-kind mute preferences. A dedicated cache
 * (never a brain-shell-* one — activate's sweep only deletes shell
 * caches, so the prefs survive every build) holds one tiny JSON doc;
 * the in-memory copy answers once loaded. No credential ever rides the
 * prefs: they are display facts about this device's own notifications. */
var PREFS_CACHE = "brain-push-prefs";
var PREFS_URL = "/__push-prefs";
var pushPrefs = null;

function cacheName(build) {
  return CACHE_PREFIX + String(build || "dev");
}

/* The stamped refs of a rendered index → the precache list. The build
 * comes from the footer stamp (the same resolve_version() the operator
 * reads); every ref keeps its own ?v= (they are all the same build). */
function shellFromIndex(html) {
  var urls = ["/"];
  var build = "dev";
  if (typeof html !== "string" || !html) {
    return { build: build, urls: urls };
  }
  var refRe = /(?:src|href)="(\/[A-Za-z0-9._\-\/]+)(\?v=([A-Za-z0-9._\-]+))?"/g;
  var match;
  var seen = {};
  while ((match = refRe.exec(html)) !== null) {
    var path = match[1];
    /* Only shell assets: the index also refs nothing else today, but
     * the list is the authority, not the HTML. Bare refs (a dev build
     * without stamps) precache bare. */
    if (SHELL_ASSET_SET[path] !== true) continue;
    if (!seen[path]) {
      seen[path] = true;
      urls.push(match[2] ? path + match[2] : path);
    }
  }
  var footer = html.match(/id="app-version">v?([A-Za-z0-9._\-]+)</);
  if (footer && footer[1] && footer[1] !== "dev") {
    build = footer[1];
  } else if (urls.length > 1) {
    var stamped = urls[1].split("?v=")[1];
    if (stamped) build = stamped;
  }
  return { build: build, urls: urls };
}

/* One request URL → routing strategy.
 *  "navigation"           — network-first, cached-shell fallback
 *  "asset-network-first"  — shell asset that must refresh (worklet, karaoke)
 *  "asset"                — cache-first (explicit shell list only)
 *  "bypass"               — the worker never touches it (network only) */
function fetchPlan(url, method) {
  if (!url || method !== "GET") return "bypass";
  if (url.origin !== self.location.origin) return "bypass";
  var path = url.pathname;
  if (path === "/" || path === "/index.html") return "navigation";
  if (NETWORK_FIRST_ASSETS[path] === true) return "asset-network-first";
  if (SHELL_ASSET_SET[path] === true) return "asset";
  return "bypass";
}

/* Only a 200, non-redirected, same-origin response may enter the
 * cache: an error page or a redirect cached as the shell would brick
 * the installed PWA (doc 09, risk 1). */
function cacheableResponse(status, redirected, type) {
  return status === 200 && redirected === false && type === "basic";
}

/* Every brain cache that is not the current build — deleted on
 * activate. Unrelated caches (none today, but the origin is shared)
 * are left alone. */
function cachesToSweep(names, currentBuild) {
  var keep = cacheName(currentBuild);
  var out = [];
  if (!names || !names.length) return out;
  for (var i = 0; i < names.length; i++) {
    if (names[i].indexOf(CACHE_PREFIX) === 0 && names[i] !== keep) out.push(names[i]);
  }
  return out;
}

/* One push payload → showNotification options. The payload is masked
 * server-side before it is encrypted to the subscription; the worker
 * renders it verbatim, never rewrites copy. Unknown kinds still show:
 * a newer brain's notification beats a silent one. */
function pushNotificationOptions(payload) {
  var data = payload || {};
  var options = {
    tag: data.tag || "brain-herd",
    data: {
      paneId: data.pane_id || null,
      gate: null,
      /* PN-09 S4: a relayed crew event carries the originating peer
       * name (additive, PN-11b — local events never do). Opaque
       * display data for the click plan: no credential ever rides the
       * payload or this worker. */
      host: data.host ? String(data.host) : null,
    },
    /* blocked and error both mean an agent stopped and needs the human. */
    requireInteraction: data.kind === "blocked" || data.kind === "error"
  };
  if (data.body) options.body = data.body;
  if (data.actions && data.actions.length) {
    options.actions = data.actions.map(function (action) {
      return { action: String(action.action || ""), title: String(action.title || "") };
    });
    var withGate = data.actions[0];
    if (withGate && withGate.gate) options.data.gate = String(withGate.gate);
  }
  return options;
}

/* ── PN-08 S2: visible-tab suppression ────────────────────────────────
 * A PWA window that is BOTH visible and focused already shows the push
 * event in-app; the system toast would only duplicate it one screen
 * away from where the operator is looking. Chrome's userVisibleOnly
 * fallback never fires while a visible page exists, so suppressing
 * here is safe; every other window state (hidden, unfocused, none)
 * shows the notification exactly as before. */
function visibleClientIn(clients) {
  if (!clients || !clients.length) return false;
  for (var i = 0; i < clients.length; i++) {
    var client = clients[i];
    if (client && client.visibilityState === "visible" && client.focused === true) return true;
  }
  return false;
}

/* ── PN-08 S3: per-kind mute preferences (credential-free) ──────────── */

/* Keep only real boolean entries; junk degrades to "no mutes". */
function normalizePushPrefs(raw) {
  var out = { kinds: {} };
  var kinds = raw && raw.kinds;
  if (!kinds || typeof kinds !== "object") return out;
  for (var kind in kinds) {
    if (Object.prototype.hasOwnProperty.call(kinds, kind) && typeof kinds[kind] === "boolean") {
      out.kinds[kind] = kinds[kind];
    }
  }
  return out;
}

/* A payload may show unless the operator muted ITS kind. No prefs, no
 * entry for the kind, an unknown kind, malformed input — all default
 * VISIBLE: the default is every kind on, so existing devices behave
 * exactly as before PN-08. */
function pushAllowedByPrefs(payload, prefs) {
  var kind = payload && payload.kind;
  if (!kind) return true;
  var kinds = prefs && prefs.kinds;
  if (!kinds) return true;
  return kinds[kind] !== false;
}

/* Memory first; a cold worker reads the persisted doc once. Any
 * failure (no Cache API, quota) degrades to "no mutes" — never to a
 * lost notification. */
function loadPushPrefs() {
  if (pushPrefs) return Promise.resolve(pushPrefs);
  var opening = (typeof caches !== "undefined" && caches && caches.open)
    ? caches.open(PREFS_CACHE)
    : Promise.reject(new Error("no Cache API"));
  return opening
    .then(function (cache) { return cache.match(PREFS_URL); })
    .then(function (hit) { return hit ? hit.json() : null; })
    .then(function (raw) {
      pushPrefs = normalizePushPrefs(raw);
      return pushPrefs;
    })
    .catch(function () { return { kinds: {} }; });
}

function storePushPrefs(raw) {
  pushPrefs = normalizePushPrefs(raw);
  if (typeof caches === "undefined" || !caches || !caches.open) {
    return Promise.resolve(pushPrefs);
  }
  return caches.open(PREFS_CACHE).then(function (cache) {
    return cache.put(PREFS_URL, new Response(JSON.stringify(pushPrefs)));
  }).then(function () {
    return pushPrefs;
  }).catch(function () {
    return pushPrefs;  /* the memory copy still rules this worker */
  });
}

/* One notificationclick → what the worker should do about it.
 * ALWAYS { focus: true, url } — never an approving POST (see the
 * decision note above). A gate action lands on the gate's deep link so
 * the PWA can surface the live approval card; a plain click lands on
 * the app root. PN-08 S1: a gate tap also carries the gate id on the
 * plan — a NEW window navigates to the deep link, but an ALREADY-OPEN
 * window keeps its URL (no reload, the live call state stays), so the
 * worker hands it the gate as a brain-open-gate message instead. */
function clickPlan(event) {
  var notification = (event && event.notification) || {};
  var data = notification.data || {};
  var action = (event && event.action) || "";
  if (action === "approve" || action === "reject") {
    var gate = data.gate ? String(data.gate) : null;
    return {
      focus: true,
      url: gate ? "/?gate=" + encodeURIComponent(gate) : "/",
      gateId: gate,
    };
  }
  /* A body tap opens the chat the notification is about: the pane id
   * rides the notification data, so the deep link lands the PWA on
   * that conversation — and the focus path carries it as a message.
   * PN-09 S4: a relayed event also names its machine — /?pane_id=<id>
   * &h=<member> so the boot can VERIFY the host before switching (a
   * payload without host produces exactly the pre-PN-09 URL). The tap
   * still only focuses or opens the PWA; nothing is ever sent. */
  if (data.paneId) {
    var plan = {
      focus: true,
      url: "/?pane_id=" + encodeURIComponent(String(data.paneId)),
      paneId: String(data.paneId),
    };
    if (data.host) {
      plan.url += "&h=" + encodeURIComponent(String(data.host));
      plan.hostId = String(data.host);
    }
    return plan;
  }
  return { focus: true, url: "/" };
}

/* ── registration and handlers (the service worker context) ─────────── */

self.addEventListener("install", function (event) {
  /* The shell is read from the LIVE rendered index, so the precache
   * and the build stamp can never disagree. A failed fetch fails the
   * install — the browser keeps the previous worker and its shell. */
  event.waitUntil(
    fetch("/", { cache: "reload" }).then(function (resp) {
      if (!resp.ok) throw new Error("index fetch " + resp.status);
      return resp.text();
    }).then(function (html) {
      var shell = shellFromIndex(html);
      return caches.open(cacheName(shell.build)).then(function (cache) {
        return cache.addAll(shell.urls);
      });
    }).then(function () {
      self.skipWaiting();
    })
  );
});

self.addEventListener("activate", function (event) {
  /* Sweep every brain cache the current build does not name, then
   * claim the clients so the new shell serves this navigation. */
  event.waitUntil(
    caches.keys().then(function (names) {
      var current = null;
      for (var i = 0; i < names.length; i++) {
        if (names[i].indexOf(CACHE_PREFIX) === 0) {
          var build = names[i].slice(CACHE_PREFIX.length);
          if (current === null || build > current) current = build;
        }
      }
      var doomed = cachesToSweep(names, current);
      return Promise.all(doomed.map(function (name) {
        return caches.delete(name);
      }));
    }).then(function () {
      return self.clients.claim();
    })
  );
});

self.addEventListener("fetch", function (event) {
  var plan = fetchPlan(new URL(event.request.url), event.request.method);

  if (plan === "navigation") {
    /* Network-first: the index carries the CURRENT stamps; offline it
     * degrades to the cached shell (ignoreSearch covers deep links). */
    event.respondWith(
      fetch(event.request).catch(function () {
        return caches.open(currentShellCache()).then(function (cache) {
          return cache.match("/", { ignoreSearch: true });
        }).then(function (cached) {
          return cached || Response.error();
        });
      })
    );
    return;
  }

  if (plan === "asset-network-first") {
    /* Freshness wins for audio scripts; the cached copy (current build,
     * 200/basic only) is the offline fallback. */
    event.respondWith(
      fetch(event.request).then(function (resp) {
        if (cacheableResponse(resp.status, resp.redirected, resp.type)) {
          var copy = resp.clone();
          caches.open(currentShellCache()).then(function (cache) {
            cache.put(event.request, copy);
          });
        }
        return resp;
      }).catch(function () {
        return caches.match(event.request).then(function (hit) {
          return hit || Response.error();
        });
      })
    );
    return;
  }

  if (plan === "asset") {
    event.respondWith(
      caches.match(event.request).then(function (hit) {
        if (hit) return hit;
        return fetch(event.request).then(function (resp) {
          if (cacheableResponse(resp.status, resp.redirected, resp.type)) {
            var copy = resp.clone();
            caches.open(currentShellCache()).then(function (cache) {
              cache.put(event.request, copy);
            });
          }
          return resp;
        });
      })
    );
    return;
  }

  /* bypass: no respondWith — the browser does the request natively. */
});

/* The freshest brain-shell cache this worker knows about (the one it
 * installed with; older ones are gone after activate). */
function currentShellCache() {
  return CACHE_PREFIX + (shellMemory.build || "dev");
}

var shellMemory = { build: null };
self.addEventListener("message", function (event) {
  /* The page tells the worker which shell build it booted with (the
   * footer stamp) so runtime fills land in the right cache when the
   * page is newer than the installed worker. */
  var data = event && event.data;
  if (data && data.type === "brain-shell-build" && data.build) {
    shellMemory.build = data.build;
  }
  /* PN-08 S3: the push card posts its per-kind mutes; the worker keeps
   * them across worker restarts in its own prefs cache. */
  if (data && data.type === "push-prefs" && data.prefs && event.waitUntil) {
    event.waitUntil(storePushPrefs(data.prefs));
  }
});

/* Web Push (S5): show the payload — unless a visible+focused window
 * already shows the event in-app (PN-08 S2) or the operator muted this
 * kind (PN-08 S3). A push event with no parsable data still shows a
 * fallback line when it shows at all — the browser REQUIRES a visible
 * notification per push on an invisible page (silent pushes are
 * reported and can revoke the subscription), and an unparseable
 * payload is information too. */
self.addEventListener("push", function (event) {
  var payload = null;
  try {
    payload = event.data ? event.data.json() : null;
  } catch (err) {
    payload = null;
  }
  event.waitUntil(
    Promise.all([
      self.clients.matchAll({ type: "window", includeUncontrolled: true }),
      loadPushPrefs(),
    ]).then(function (results) {
      if (visibleClientIn(results[0])) return;      /* the page owns it */
      if (!pushAllowedByPrefs(payload, results[1])) return;  /* muted */
      var options = pushNotificationOptions(payload);
      var title = (payload && payload.title) || "herdr-brain";
      return self.registration.showNotification(title, options);
    })
  );
});

/* notificationclick: focus an existing window or open the PWA — the
 * only action this worker ever takes on a decision (see the gate
 * button decision note above). */
self.addEventListener("notificationclick", function (event) {
  var plan = clickPlan(event);
  event.notification.close();
  event.waitUntil(
    focusOrOpen(plan.url, plan.paneId || null, plan.gateId || null,
      plan.hostId || null));
});

/* Focus wins; a focused window keeps its URL — the pane switch rides a
 * brain-open-pane message and, PN-08 S1, a gate tap rides a
 * brain-open-gate message (both are page-side CARD opens; neither ever
 * approves anything — a reload would drop the live call state for a
 * mere switch). Only a NEW window navigates to the deep link the plan
 * carries. PN-43 S1: a relayed tap also names its machine — the message
 * carries hostId additively so the page can verify the host exactly
 * like the boot deep link does; a payload without host posts exactly
 * the pre-PN-43 message. */
function focusOrOpen(url, paneId, gateId, hostId) {
  return self.clients.matchAll({ type: "window", includeUncontrolled: true })
    .then(function (windows) {
      for (var i = 0; i < windows.length; i++) {
        var client = windows[i];
        if ("focus" in client) {
          if (client.url && client.url.indexOf("/?gate=") !== -1) continue;
          if (paneId && client.postMessage) {
            try {
              var msg = { type: "brain-open-pane", paneId: paneId };
              if (hostId) msg.hostId = hostId;
              client.postMessage(msg);
            } catch (err) { /* best effort: the focus still happens */ }
          }
          if (gateId && client.postMessage) {
            try {
              client.postMessage({ type: "brain-open-gate", gateId: gateId });
            } catch (err) { /* best effort: the focus still happens */ }
          }
          return client.focus();
        }
      }
      return self.clients.openWindow(url);
    });
}

/* Node (tests/js) gets the pure helpers; the worker context keeps the
 * listeners above. */
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    pushNotificationOptions: pushNotificationOptions,
    clickPlan: clickPlan,
    focusOrOpen: focusOrOpen,
    shellFromIndex: shellFromIndex,
    cacheName: cacheName,
    fetchPlan: fetchPlan,
    cacheableResponse: cacheableResponse,
    cachesToSweep: cachesToSweep,
    visibleClientIn: visibleClientIn,
    normalizePushPrefs: normalizePushPrefs,
    pushAllowedByPrefs: pushAllowedByPrefs,
    SHELL_ASSETS: SHELL_ASSETS,
    NETWORK_FIRST_ASSETS: NETWORK_FIRST_ASSETS,
    API_DENYLIST: API_DENYLIST,
    PREFS_CACHE: PREFS_CACHE,
    PREFS_URL: PREFS_URL,
  };
}
