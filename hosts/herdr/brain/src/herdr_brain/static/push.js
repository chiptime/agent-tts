/* herdr-brain PWA Web Push card (S5): "Avisos push" inside Ajustes.
 *
 * The phone's half of the push channel: ask the brain for its VAPID
 * public key, subscribe through the service worker's PushManager, and
 * hand the subscription to POST /push/subscribe (the device bearer
 * rides the request wrapper app.js injects — the server attributes the
 * subscription to this paired device). Disable unsubscribes both ends.
 * "Probar" drives POST /push/test and reports how many devices the
 * round trip reached.
 *
 * Pure DOM module in the pairing.js/toast.js shape: no dependencies,
 * every seam (request, getRegistration, notificationPermission, doc,
 * showToast, storage) injected so the node --test suite drives it with
 * a fake DOM. UI copy matches the PWA's Spanish; text nodes only. PN-08
 * adds the per-kind mute switches (localStorage + a push-prefs message
 * to the credential-free worker). P132-62b adds the read-only list of
 * the server's active subscriptions (GET /push/subscriptions, read on
 * the refresh seam only and after a subscribe/unsubscribe). */(function (global) {
  "use strict";

  function createPushUI(options) {
    var request = options.request;
    var getRegistration = options.getRegistration;
    var notificationPermission = options.notificationPermission || function () {
      return (typeof Notification !== "undefined" && Notification.permission) || "denied";
    };
    var requestPermission = options.requestPermission || function () {
      return (typeof Notification !== "undefined" && Notification.requestPermission)
        ? Notification.requestPermission()
        : Promise.resolve("denied");
    };
    var doc = options.doc || document;
    var showToast = options.showToast || function () {};
    /* PN-08 S3: the per-kind mute prefs live in localStorage (page
     * side) and ride a push-prefs message to the service worker, which
     * applies them without any credential. The storage seam is injected
     * so the node suite drives the persistence with a fake. */
    var storage = options.storage || (function () {
      try { return (typeof localStorage !== "undefined") ? localStorage : null; }
      catch (err) { return null; }  /* private mode: mutes stay session-local */
    })();
    /* i18n (S4): the page injects the dictionary runtime's t(); the
     * built-in Spanish lines stay the fallback (and the node suite's
     * single source). */
    var translate = options.t || null;

    /* Every kind the coordinator can emit today (herd transitions,
     * cache warning, tracked sends and PN-10's gate pushes). Unknown
     * kinds default ON in the worker — the switch list is the curated
     * surface, not the authority. */
    var PUSH_KINDS = [
      "blocked", "error", "done", "cleared", "gate",
      "cache-warn", "send-error", "send-no_start", "send-stalled",
    ];
    var PREFS_KEY = "herdr-push-prefs";
    /* PN-08 S4: the delivery-health record. The ONLY existing contract
     * that measures a real round trip is POST /push/test → {sent}, so
     * the card persists that result and shows it as a line — no new
     * server field. */
    var HEALTH_KEY = "herdr-push-health";
    var SNOOZE_PRESETS = [
      { key: "30m", ms: 30 * 60 * 1000, labelKey: "push.snooze_30m", fallback: "30 min" },
      { key: "1h", ms: 60 * 60 * 1000, labelKey: "push.snooze_1h", fallback: "1 h" },
      { key: "4h", ms: 4 * 60 * 60 * 1000, labelKey: "push.snooze_4h", fallback: "4 h" },
    ];
    var now = options.now || function () { return Date.now(); };

    function loadPrefs() {
      if (!storage) return { kinds: {} };
      try {
        var raw = storage.getItem(PREFS_KEY);
        var parsed = raw ? JSON.parse(raw) : null;
        var kinds = parsed && parsed.kinds && typeof parsed.kinds === "object" ? parsed.kinds : {};
        var out = { kinds: {} };
        for (var kind in kinds) {
          if (Object.prototype.hasOwnProperty.call(kinds, kind) && typeof kinds[kind] === "boolean") {
            out.kinds[kind] = kinds[kind];
          }
        }
        return out;
      } catch (err) {
        return { kinds: {} };  /* corrupt storage: every kind back on */
      }
    }

    function savePrefs(prefs) {
      if (!storage) return;
      try { storage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch (err) { /* private mode */ }
    }

    function loadHealth() {
      if (!storage) return null;
      try {
        var raw = storage.getItem(HEALTH_KEY);
        var parsed = raw ? JSON.parse(raw) : null;
        return parsed && typeof parsed.sent === "number" && typeof parsed.at === "number"
          ? parsed : null;
      } catch (err) {
        return null;  /* corrupt record: honest absence beats a wrong line */
      }
    }

    function saveHealth(sent) {
      if (!storage) return;
      try { storage.setItem(HEALTH_KEY, JSON.stringify({ sent: sent, at: now() })); } catch (err) { /* private mode */ }
    }

    /* "hace 45s" / "hace 3min" — the age as the operator reads it. */
    function healthAge(at) {
      var s = Math.max(0, Math.round((now() - at) / 1000));
      if (s < 120) return s + "s";
      return Math.floor(s / 60) + "min";
    }

    function renderHealth(root) {
      var health = loadHealth();
      if (!health) return;
      var when = healthAge(health.at);
      var text = health.sent === 1
        ? tr("push.health_one", "Última prueba: llegó a 1 dispositivo · hace {when}").replace("{when}", when)
        : tr("push.health_many", "Última prueba: llegó a {sent} dispositivos · hace {when}")
            .replace("{sent}", health.sent).replace("{when}", when);
      root.appendChild(el("div", "push-health", text));
    }

    function pushPrefsToWorker(prefs) {
      if (!getRegistration) return;
      Promise.resolve(getRegistration()).then(function (registration) {
        var target = registration && (registration.active || registration.installing || registration.waiting);
        if (target && target.postMessage) {
          try { target.postMessage({ type: "push-prefs", prefs: prefs }); } catch (err) { /* best effort */ }
        }
      }).catch(function () { /* no worker: nothing to tell */ });
    }

    var state = {
      serverKeys: null,
      enabled: false,
      endpoint: null,
      busy: false,
      snooze: { muted: false, mutedUntilMs: null, busy: false, error: null, loaded: false },
      cacheWatch: { panes: [], globalEnabled: false, busy: false, error: null, loaded: false },
      /* P132-62b: the server's active subscriptions (GET /push/subscriptions),
       * a read-only projection — never the endpoint path/token or keys.
       * `loaded` gates the empty state: nothing claims "nothing subscribed"
       * until a read actually came back. */
      subscriptions: { rows: [], loaded: false, error: null },
    };
    var subscriptionRevision = 0;
    var snoozeRevision = 0;
    var watchRevision = 0;
    var subsRevision = 0;
    var onCacheWatchChange = typeof options.onCacheWatchChange === "function"
      ? options.onCacheWatchChange
      : null;
    var prefs = loadPrefs();

    function tr(key, fallback) {
      if (!translate) return fallback;
      var value = translate(key);
      return value && value !== key ? value : fallback;
    }

    /* The browser owns the subscription across page reloads. */

    function el(tag, className, text) {
      var node = doc.createElement(tag);
      if (className) node.setAttribute("class", className);
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function clear(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    /* VAPID keys arrive base64url; PushManager wants the raw bytes as a
     * BufferSource. Standard conversion, char-exact. */
    function applicationServerKey(b64url) {
      var padding = "=".repeat((4 - (b64url.length % 4)) % 4);
      var base64 = (b64url + padding).replace(/-/g, "+").replace(/_/g, "/");
      var raw = atob(base64);
      var bytes = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
      return bytes;
    }

    /* True only when the subscription exposes exactly the key we would
     * subscribe with; an unknown key is never trusted. */
    function sameKey(subscription, wanted) {
      var issued = subscription && subscription.options && subscription.options.applicationServerKey;
      if (!issued) return false;
      var bytes = new Uint8Array(issued);
      if (bytes.length !== wanted.length) return false;
      for (var i = 0; i < bytes.length; i++) {
        if (bytes[i] !== wanted[i]) return false;
      }
      return true;
    }

    /* ---- rendering (the whole card lives in #push-box) ---- */

    function render() {
      var root = options.root || doc.getElementById("push-box");
      if (!root) return;
      clear(root);

      root.appendChild(el("div", "push-title", tr("push.title", "Avisos push")));

      var status;
      if (state.serverKeys === false) {
        status = tr("push.no_keys",
          "El servidor no pudo crear sus claves de push — revisa " +
          "`herdr-brain doctor`.");
      } else if (notificationPermission() === "denied") {
        status = tr("push.blocked",
          "El navegador bloquea las notificaciones; actívalas en los " +
          "ajustes del sitio y vuelve a intentarlo.");
      } else if (state.endpoint) {
        status = tr("push.active", "🔔 Avisos activos en este dispositivo");
      } else {
        status = tr("push.off", "Sin avisos push en este dispositivo");
      }
      root.appendChild(el("div", "push-status", status));

      renderHealth(root);

      if (state.serverKeys === false) return;

      var row = el("div", "push-actions");
      var enable = el("button", "push-enable",
          state.endpoint ? tr("push.reenable", "Reactivar") : tr("push.enable", "Activar"));
      enable.setAttribute("type", "button");
      enable.disabled = state.busy || notificationPermission() === "denied";
      enable.addEventListener("click", function () { enablePush(enable); });
      row.appendChild(enable);

      if (state.endpoint) {
        var test = el("button", "push-test", tr("push.test", "Probar"));
        test.setAttribute("type", "button");
        test.disabled = state.busy;
        test.addEventListener("click", function () { sendTest(test); });
        row.appendChild(test);

        var disable = el("button", "push-disable", tr("push.disable", "Desactivar"));
        disable.setAttribute("type", "button");
        disable.disabled = state.busy;
        disable.addEventListener("click", function () { disablePush(disable); });
        row.appendChild(disable);
      }
      root.appendChild(row);

      renderPrefs(root);
      renderSubscriptions(root);
      renderSnooze(root);
      renderCacheWatch(root);
    }

    /* ---- P132-62b: the active push subscriptions (read-only) ----
     *
     * GET /push/subscriptions is device-gated and returns the server's
     * ALLOWLIST projection per row (project_subscription in server.py):
     * id, endpoint_host, device, created_at, last_status, last_at,
     * failures. The client re-allowlists the four it paints — a row
     * carrying anything else (an endpoint path, a key, a bearer) is
     * never rendered, whatever the server sent. */

    var SUBSCRIPTION_STATUSES = ["ok", "failing", "unconfirmed"];

    function parseSubscriptionsBody(body) {
      if (!body || typeof body !== "object" || !Array.isArray(body.subscriptions)) return null;
      var rows = [];
      for (var i = 0; i < body.subscriptions.length; i++) {
        var row = body.subscriptions[i];
        if (!row || typeof row !== "object") continue;
        var status = typeof row.last_status === "string" && row.last_status
          ? row.last_status
          : "unknown";
        if (SUBSCRIPTION_STATUSES.indexOf(status) < 0) status = "unknown";
        rows.push({
          device: typeof row.device === "string" ? row.device : "",
          endpoint_host: typeof row.endpoint_host === "string" ? row.endpoint_host : "",
          last_status: status
        });
      }
      return { rows: rows };
    }

    function renderSubscriptions(root) {
      var section = el("div", "push-subs");
      section.appendChild(el("div", "push-subs-title", tr("push.subs_title", "Suscripciones push activas")));

      if (state.subscriptions.error) {
        var errNode = el("div", "push-subs-error", state.subscriptions.error);
        errNode.setAttribute("role", "alert");
        section.appendChild(errNode);
      } else if (!state.subscriptions.loaded) {
        /* Not read yet: say nothing — never the empty state before a load. */
      } else if (state.subscriptions.rows.length === 0) {
        section.appendChild(el("div", "push-subs-empty", tr("push.subs_empty", "Ningún dispositivo suscrito")));
      } else {
        var list = el("ul", "push-subs-list");
        state.subscriptions.rows.forEach(function (row) {
          var item = el("li", "push-subs-row");
          var device = row.device
            ? row.device
            : tr("push.subs_unknown_device", "Dispositivo sin nombre");
          item.appendChild(el("span", "push-subs-device", device));
          item.appendChild(el(
            "span",
            "push-subs-host",
            row.endpoint_host || tr("push.subs_unknown_host", "host desconocido")
          ));
          var status = el(
            "span",
            "push-subs-status push-subs-status-" + row.last_status,
            tr("push.subs_status_" + row.last_status, row.last_status)
          );
          status.setAttribute("data-status", row.last_status);
          item.appendChild(status);
          list.appendChild(item);
        });
        section.appendChild(list);
      }

      root.appendChild(section);
    }

    function parseCacheWatchBody(body) {
      if (!body || typeof body !== "object" || !Array.isArray(body.panes)) return null;
      var panes = [];
      for (var i = 0; i < body.panes.length; i++) {
        var row = body.panes[i];
        if (!row || typeof row !== "object" || typeof row.pane_id !== "string" || !row.pane_id) {
          continue;
        }
        panes.push({
          pane_id: row.pane_id,
          label: typeof row.label === "string" ? row.label : "",
          last_seen_ms: typeof row.last_seen_ms === "number" ? row.last_seen_ms : 0,
          last_sent_ms: typeof row.last_sent_ms === "number" ? row.last_sent_ms : null,
        });
      }
      return { panes: panes, globalEnabled: Boolean(body.global_enabled) };
    }

    function isPaneWatched(paneId) {
      if (!paneId) return false;
      for (var i = 0; i < state.cacheWatch.panes.length; i++) {
        if (state.cacheWatch.panes[i].pane_id === paneId) return true;
      }
      return false;
    }

    function notifyCacheWatch() {
      if (onCacheWatchChange) onCacheWatchChange(state.cacheWatch);
    }

    /* P132-64: server-backed per-pane cache watch list inside #push-box.
     * No localStorage source of truth — state comes exclusively from
     * GET/POST /push/cache-watch. All row text uses textContent only. */
    function renderCacheWatch(root) {
      var section = el("div", "push-watch");
      section.appendChild(el("div", "push-watch-title", tr("push.watch_title", "Vigilancia de caché")));

      if (state.cacheWatch.panes.length === 0) {
        section.appendChild(el("div", "push-watch-empty", tr("push.watch_empty", "Ningún pane vigilado")));
      } else {
        var list = el("ul", "push-watch-list");
        state.cacheWatch.panes.forEach(function (row) {
          var item = el("li", "push-watch-row");
          var display = row.label || row.pane_id;
          item.appendChild(el("span", "push-watch-label", display));
          var removeBtn = el("button", "push-watch-remove", tr("push.watch_remove", "Quitar"));
          removeBtn.setAttribute("type", "button");
          removeBtn.setAttribute("data-pane-id", row.pane_id);
          removeBtn.setAttribute(
            "aria-label",
            tr("push.watch_remove_aria", "Dejar de vigilar {name}").replace("{name}", display)
          );
          removeBtn.disabled = state.cacheWatch.busy;
          removeBtn.addEventListener("click", function () {
            setCacheWatch(row.pane_id, false, row.label);
          });
          item.appendChild(removeBtn);
          list.appendChild(item);
        });
        section.appendChild(list);
      }

      if (state.cacheWatch.error) {
        var errNode = el("div", "push-watch-error", state.cacheWatch.error);
        errNode.setAttribute("role", "alert");
        section.appendChild(errNode);
      }

      root.appendChild(section);
    }

    function isSnoozeActive() {
      return Boolean(
        state.snooze.muted &&
        typeof state.snooze.mutedUntilMs === "number" &&
        isFinite(state.snooze.mutedUntilMs) &&
        state.snooze.mutedUntilMs > now()
      );
    }

    function formatDeadline(ms) {
      var d = new Date(ms);
      var hh = String(d.getHours()).padStart(2, "0");
      var mm = String(d.getMinutes()).padStart(2, "0");
      return hh + ":" + mm;
    }

    function parseSnoozeBody(body) {
      if (!body || typeof body !== "object") return null;
      var rawUntil = body.muted_until_ms;
      var untilMs = (typeof rawUntil === "number" && isFinite(rawUntil)) ? rawUntil : null;
      var muted = Boolean(body.muted && untilMs !== null && untilMs > now());
      return { muted: muted, mutedUntilMs: muted ? untilMs : null };
    }

    /* P132-61: server-backed "No molestar" (DND/Snooze) card. No
     * localStorage source of truth — state comes exclusively from
     * GET/POST /push/snooze. All dynamic text uses textContent only. */
    function renderSnooze(root) {
      var section = el("div", "push-snooze");
      section.appendChild(el("div", "push-snooze-title", tr("push.snooze_title", "No molestar")));

      if (isSnoozeActive()) {
        var deadline = formatDeadline(state.snooze.mutedUntilMs);
        var status = el(
          "div",
          "push-snooze-status",
          tr("push.snooze_until", "Silenciado hasta las {time}").replace("{time}", deadline)
        );
        status.setAttribute("role", "status");
        section.appendChild(status);

        var resumeActions = el("div", "push-snooze-actions");
        var resumeBtn = el("button", "push-snooze-resume", tr("push.snooze_resume", "Reanudar"));
        resumeBtn.setAttribute("type", "button");
        resumeBtn.disabled = state.snooze.busy;
        resumeBtn.addEventListener("click", function () { setSnooze(null); });
        resumeActions.appendChild(resumeBtn);
        section.appendChild(resumeActions);
      } else {
        var actions = el("div", "push-snooze-actions");
        SNOOZE_PRESETS.forEach(function (preset) {
          var btn = el("button", "push-snooze-preset", tr(preset.labelKey, preset.fallback));
          btn.setAttribute("type", "button");
          btn.setAttribute("data-preset", preset.key);
          btn.disabled = state.snooze.busy;
          btn.addEventListener("click", function () { setSnooze(now() + preset.ms); });
          actions.appendChild(btn);
        });
        section.appendChild(actions);
      }

      if (state.snooze.error) {
        var errNode = el("div", "push-snooze-error", state.snooze.error);
        errNode.setAttribute("role", "alert");
        section.appendChild(errNode);
      }

      root.appendChild(section);
    }

    /* PN-08 S3: one switch per notification kind. The default is every
     * kind ON — a device that never touched these renders exactly as
     * before, and the worker treats an absent kind as visible too. */
    function renderPrefs(root) {
      var section = el("div", "push-prefs");
      var title = el("div", "push-prefs-title", tr("push.prefs_title", "Qué notificar"));
      section.appendChild(title);
      var grid = el("div", "push-prefs-grid");
      PUSH_KINDS.forEach(function (kind) {
        var row = el("label", "push-kind");
        var label = el("span", "push-kind-label", tr("push.kind_" + kind, kind));
        var toggle = doc.createElement("input");
        toggle.setAttribute("type", "checkbox");
        toggle.setAttribute("class", "push-kind-toggle");
        toggle.setAttribute("data-kind", kind);
        toggle.checked = prefs.kinds[kind] !== false;
        toggle.addEventListener("change", function () {
          if (toggle.checked) delete prefs.kinds[kind];
          else prefs.kinds[kind] = false;
          savePrefs(prefs);
          pushPrefsToWorker(prefs);
        });
        row.appendChild(label);
        row.appendChild(toggle);
        grid.appendChild(row);
      });
      section.appendChild(grid);
      var hint = el("div", "push-prefs-hint", tr("push.prefs_hint",
        "Los cambios se aplican en este dispositivo."));
      section.appendChild(hint);
      root.appendChild(section);
    }

    /* ---- the wire ---- */

    function refreshSnooze() {
      var revision = ++snoozeRevision;
      return request("/push/snooze", { cache: "no-store" })
        .then(function (resp) {
          if (!resp.ok) return null;
          return resp.json().then(parseSnoozeBody, function () { return null; });
        })
        .then(function (parsed) {
          if (revision !== snoozeRevision || state.snooze.busy) return state.snooze;
          if (parsed) {
            state.snooze.muted = parsed.muted;
            state.snooze.mutedUntilMs = parsed.mutedUntilMs;
            state.snooze.error = null;
            state.snooze.loaded = true;
            render();
          }
          return state.snooze;
        })
        .catch(function () { return null; });
    }

    function setSnooze(untilMs) {
      if (state.snooze.busy) return Promise.resolve(null);
      var revision = ++snoozeRevision;
      state.snooze.busy = true;
      state.snooze.error = null;
      render();
      var payloadUntil = (typeof untilMs === "number" && isFinite(untilMs)) ? Math.round(untilMs) : null;
      return request("/push/snooze", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ until: payloadUntil })
      })
        .then(function (resp) {
          if (!resp.ok) {
            return resp.json().then(
              function (body) {
                var detail = body && typeof body.detail === "string"
                  ? body.detail
                  : ("error " + resp.status);
                throw new Error(detail);
              },
              function () { throw new Error("error " + resp.status); }
            );
          }
          return resp.json().then(function (body) {
            var parsed = parseSnoozeBody(body);
            if (!parsed) throw new Error("invalid response");
            return parsed;
          });
        })
        .then(function (parsed) {
          if (revision !== snoozeRevision) return null;
          state.snooze.muted = parsed.muted;
          state.snooze.mutedUntilMs = parsed.mutedUntilMs;
          state.snooze.error = null;
          state.snooze.loaded = true;
          return "ok";
        })
        .catch(function (err) {
          if (revision !== snoozeRevision) return null;
          var detail = err && err.message
            ? err.message
            : tr("push.snooze_network_error", "sin conexión");
          state.snooze.error = payloadUntil === null
            ? tr("push.snooze_resume_failed", "No se pudo reanudar los avisos: {error}")
                .replace("{error}", detail)
            : tr("push.snooze_set_failed", "No se pudo activar «No molestar»: {error}")
                .replace("{error}", detail);
          return null;
        })
        .then(function (outcome) {
          state.snooze.busy = false;
          render();
          return outcome;
        });
    }

    function refreshCacheWatch() {
      var revision = ++watchRevision;
      return request("/push/cache-watch", { cache: "no-store" })
        .then(function (resp) {
          if (!resp.ok) {
            return resp.json().then(
              function (body) {
                var detail = body && typeof body.detail === "string"
                  ? body.detail
                  : ("error " + resp.status);
                throw new Error(detail);
              },
              function () { throw new Error("error " + resp.status); }
            );
          }
          return resp.json().then(parseCacheWatchBody, function () { return null; });
        })
        .then(function (parsed) {
          if (revision !== watchRevision || state.cacheWatch.busy) return state.cacheWatch;
          if (parsed) {
            state.cacheWatch.panes = parsed.panes;
            state.cacheWatch.globalEnabled = parsed.globalEnabled;
            state.cacheWatch.error = null;
            state.cacheWatch.loaded = true;
            render();
            notifyCacheWatch();
          }
          return state.cacheWatch;
        })
        .catch(function (err) {
          if (revision !== watchRevision || state.cacheWatch.busy) return null;
          var detail = err && err.message
            ? err.message
            : tr("push.watch_network_error", "sin conexión");
          state.cacheWatch.error = tr("push.watch_load_failed", "No se pudo cargar la vigilancia de caché: {error}")
            .replace("{error}", detail);
          render();
          notifyCacheWatch();
          return null;
        });
    }

    function setCacheWatch(paneId, watched, label) {
      if (state.cacheWatch.busy || !paneId) return Promise.resolve(null);
      var revision = ++watchRevision;
      state.cacheWatch.busy = true;
      state.cacheWatch.error = null;
      render();
      notifyCacheWatch();
      var payload = { pane_id: paneId, watched: Boolean(watched) };
      if (typeof label === "string" && label) payload.label = label;
      return request("/push/cache-watch", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload)
      })
        .then(function (resp) {
          if (!resp.ok) {
            return resp.json().then(
              function (body) {
                var detail = body && typeof body.detail === "string"
                  ? body.detail
                  : ("error " + resp.status);
                throw new Error(detail);
              },
              function () { throw new Error("error " + resp.status); }
            );
          }
          return resp.json().then(function (body) {
            var parsed = parseCacheWatchBody(body);
            if (!parsed) throw new Error("invalid response");
            return parsed;
          });
        })
        .then(function (parsed) {
          if (revision !== watchRevision) return null;
          state.cacheWatch.panes = parsed.panes;
          state.cacheWatch.globalEnabled = parsed.globalEnabled;
          state.cacheWatch.error = null;
          state.cacheWatch.loaded = true;
          return "ok";
        })
        .catch(function (err) {
          if (revision !== watchRevision) return null;
          var detail = err && err.message
            ? err.message
            : tr("push.watch_network_error", "sin conexión");
          state.cacheWatch.error = tr("push.watch_update_failed", "No se pudo actualizar la vigilancia de caché: {error}")
            .replace("{error}", detail);
          showToast(state.cacheWatch.error, 5000);
          return null;
        })
        .then(function (outcome) {
          state.cacheWatch.busy = false;
          render();
          notifyCacheWatch();
          return outcome;
        });
    }

    /* P132-62b: read the server's active subscriptions. Called from
     * refresh() (the Ajustes-open seam — never at boot) and after every
     * subscribe/unsubscribe attempt, so the list always shows the
     * server's truth after a mutation. A failed read is an inline
     * error, never an empty list that would read as "nothing
     * subscribed"; a payload without a `subscriptions` array is
     * treated the same way. */
    function refreshSubscriptions() {
      var revision = ++subsRevision;
      return request("/push/subscriptions", { cache: "no-store" })
        .then(function (resp) {
          if (!resp.ok) {
            return resp.json().then(
              function (body) {
                var detail = body && typeof body.detail === "string"
                  ? body.detail
                  : ("error " + resp.status);
                throw new Error(detail);
              },
              function () { throw new Error("error " + resp.status); }
            );
          }
          return resp.json().then(parseSubscriptionsBody, function () { return null; });
        })
        .then(function (parsed) {
          if (revision !== subsRevision) return state.subscriptions;
          if (!parsed) throw new Error(tr("push.subs_invalid", "respuesta no válida"));
          state.subscriptions.rows = parsed.rows;
          state.subscriptions.loaded = true;
          state.subscriptions.error = null;
          render();
          return state.subscriptions;
        })
        .catch(function (err) {
          if (revision !== subsRevision) return state.subscriptions;
          var detail = err && err.message
            ? err.message
            : tr("push.subs_network_error", "sin conexión");
          state.subscriptions.error = tr("push.subs_load_failed", "No se pudo cargar las suscripciones push: {error}")
            .replace("{error}", detail);
          render();
          return state.subscriptions;
        });
    }

    function refresh() {
      var revision = ++subscriptionRevision;
      return request("/push/key", { cache: "no-store" })
        .then(function (resp) {
          if (!resp.ok) return null;
          return resp.json().then(function (body) {
            return { enabled: !!body.enabled, publicKey: body.public_key || null };
          });
        })
        .then(function (info) {
          if (info === null) return null;  /* an older brain predates push */
          state.serverKeys = info.enabled;
          state.publicKey = info.publicKey;
          render();
          if (!info.enabled) return state;
          var snoozePromise = refreshSnooze();
          var watchPromise = refreshCacheWatch();
          var subsPromise = refreshSubscriptions();
          var subPromise;
          if (!info.publicKey || !getRegistration || state.busy ||
              notificationPermission() !== "granted") {
            subPromise = Promise.resolve(state);
          } else {
            subPromise = Promise.resolve(getRegistration()).then(function (registration) {
              if (!registration || !registration.pushManager) return null;
              return registration.pushManager.getSubscription();
            }).then(function (subscription) {
              if (revision === subscriptionRevision && !state.busy && subscription && sameKey(subscription, applicationServerKey(info.publicKey))) {
                state.endpoint = subscription.endpoint;
                state.enabled = true;
                render();
              }
              return state;
            });
          }
          return Promise.all([snoozePromise, watchPromise, subsPromise, subPromise]).then(function () { return state; });
        })
        .catch(function () { return null; });
    }

    function subscribeOnServer(subscription, replaces) {
      var raw = subscription.toJSON ? subscription.toJSON() : subscription;
      var userAgent = (typeof navigator !== "undefined" && navigator.userAgent) || "";
      return request("/push/subscribe", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          endpoint: raw.endpoint,
          keys: raw.keys,
          user_agent: userAgent,
          replaces: replaces || null
        })
      }).then(function (resp) {
        if (!resp.ok) {
          return resp.json().then(
            function (body) { return (body && body.detail) || ("error " + resp.status); },
            function () { return "error " + resp.status; }
          );
        }
        return resp.json().then(function () { return "ok"; });
      });
    }

    function enablePush(button) {
      if (state.busy || !state.publicKey) return Promise.resolve(null);
      subscriptionRevision++;
      state.busy = true;
      button.disabled = true;
      var replaces = state.endpoint || null;
      /* P132-62b: the subscriptions list re-reads only after a mutation
       * was actually attempted — a denied permission never reaches the
       * server, so it costs no extra read. */
      var mutationAttempted = false;
      return Promise.resolve(requestPermission())
        .then(function (permission) {
          if (permission !== "granted") {
            throw new Error("permiso de notificaciones denegado");
          }
          return getRegistration();
        })
        .then(function (registration) {
          if (!registration || !registration.pushManager) {
            throw new Error("este navegador no soporta Web Push");
          }
          var wanted = applicationServerKey(state.publicKey);
          function subscribeFresh() {
            return registration.pushManager.subscribe({
              userVisibleOnly: true,
              applicationServerKey: wanted
            });
          }
          return registration.pushManager.getSubscription().then(function (existing) {
            if (!existing) return subscribeFresh();
            /* A subscription is bound to the key that issued it: one made
             * for another server key (an earlier panel on this origin, or a
             * pair replaced by `push import`) would accept nothing we send.
             * Reuse it only when its key is provably ours. */
            if (sameKey(existing, wanted)) return existing;
            return Promise.resolve(existing.unsubscribe()).then(subscribeFresh);
          });
        })
        .then(function (subscription) {
          mutationAttempted = true;
          return subscribeOnServer(subscription, replaces).then(function (outcome) {
            if (outcome !== "ok") throw new Error(String(outcome));
            state.endpoint = subscription.endpoint;
            state.enabled = true;
            showToast(tr("push.enabled_toast", "Avisos push activados"), 4000);
            return "ok";
          });
        })
        .catch(function (err) {
          showToast(tr("push.enable_failed", "No se pudieron activar los avisos: {error}")
              .replace("{error}", err && err.message ? err.message : err), 6000);
          return null;
        })
        .then(function (outcome) {
          state.busy = false;
          render();
          /* P132-62b: the subscribe mutation changed the server's list. */
          if (!mutationAttempted) return outcome;
          return refreshSubscriptions().then(function () { return outcome; });
        });
    }

    function disablePush(button) {
      if (state.busy || !state.endpoint) return Promise.resolve(null);
      subscriptionRevision++;
      state.busy = true;
      button.disabled = true;
      var endpoint = state.endpoint;
      var mutationAttempted = false;
      return getRegistration()
        .then(function (registration) {
          return registration && registration.pushManager
            ? registration.pushManager.getSubscription()
            : null;
        })
        .then(function (subscription) {
          /* Server first: if the browser half fails, the server stops
           * sending and the next Activar re-subscribes cleanly. */
          mutationAttempted = true;
          return request("/push/unsubscribe", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({ endpoint: endpoint })
          }).then(function () {
            return subscription ? subscription.unsubscribe() : true;
          });
        })
        .then(function () {
          state.endpoint = null;
          state.enabled = false;
          showToast(tr("push.disabled_toast", "Avisos push desactivados"), 4000);
          return "ok";
        })
        .catch(function () {
          showToast(tr("push.disable_failed", "No se pudieron desactivar los avisos — prueba otra vez"), 6000);
          return null;
        })
        .then(function (outcome) {
          state.busy = false;
          render();
          /* P132-62b: the unsubscribe may have landed server-side even
           * when the browser half failed — re-read the server's list. */
          if (!mutationAttempted) return outcome;
          return refreshSubscriptions().then(function () { return outcome; });
        });
    }

    function sendTest(button) {
      if (state.busy) return Promise.resolve(null);
      state.busy = true;
      button.disabled = true;
      return request("/push/test", { method: "POST" })
        .then(function (resp) {
          if (!resp.ok) {
            return resp.json().then(
              function (body) { return (body && body.detail) || ("error " + resp.status); },
              function () { return "error " + resp.status; }
            );
          }
          return resp.json().then(function (body) {
            var sent = body && typeof body.sent === "number" ? body.sent : 0;
            saveHealth(sent);  /* PN-08 S4: the round trip IS the record */
            showToast(
              sent > 0
                ? tr("push.test_sent", "Notificación de prueba enviada ({sent})").replace("{sent}", sent)
                : tr("push.test_none", "No se envió nada — ¿hay otro dispositivo suscrito?"),
              5000
            );
            return "ok";
          });
        })
        .catch(function () {
          showToast(tr("push.test_failed", "La prueba no llegó al brain — sin conexión"), 6000);
          return null;
        })
        .then(function (outcome) {
          state.busy = false;
          render();
          return outcome;
        });
    }

    return {
      refresh: refresh,
      refreshSnooze: refreshSnooze,
      setSnooze: setSnooze,
      refreshCacheWatch: refreshCacheWatch,
      setCacheWatch: setCacheWatch,
      isPaneWatched: isPaneWatched,
      refreshSubscriptions: refreshSubscriptions,
      enable: enablePush,
      disable: disablePush,
      sendTest: sendTest,
      render: render,
      state: function () { return state; },
      applicationServerKey: applicationServerKey
    };
  }

  var api = { createPushUI: createPushUI };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.Push = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
