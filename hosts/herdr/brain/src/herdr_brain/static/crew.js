/* CrewUI (P132-11) — read-only crew census with inline SVG health rings.
 *
 * Consumes GET /crew/status (crew/census.py) inside Ajustes (#crew-box).
 *
 * Invariants:
 *  - ZERO fetches on boot or when #settings-sheet opens: the section starts
 *    collapsed (aria-expanded="false") and fetches GET /crew/status ONLY
 *    when the operator opens the Crew section (or clicks refresh). This
 *    also preserves test_settings_ia.py's exact on-open seam invariant and
 *    keeps conftest.py::blocked_requests clean.
 *  - Every untrusted string (name, self_name, reason, added_at) is painted
 *    strictly via textContent — zero HTML-parsing sinks.
 *  - Server-stamped sweep_age_s only (never client clock).
 *  - Unreachable peers NEVER disappear; solo/unknown/network-error states
 *    render honestly (never an eternal spinner).
 *  - Every async response is guarded by an incrementing request epoch so a
 *    stale response can never clobber a newer one.
 */
(function (global) {
  "use strict";

  var SVG_NS = "http://www.w3.org/2000/svg";
  var TOKEN_KEY = "herdr_brain_device_token";

  var RING_DASH = {
    fresh: "",
    unreachable: "4 3",
    pending: "1.5 2.5",
  };

  function normalizeState(state) {
    if (state === "fresh" || state === "unreachable" || state === "pending") {
      return state;
    }
    return "pending";
  }

  function formatSweepAge(seconds) {
    if (typeof seconds !== "number" || !isFinite(seconds)) return null;
    return String(Math.max(0, Math.round(seconds)));
  }

  function formatMemberSince(iso) {
    if (typeof iso !== "string" || !iso.trim()) return null;
    var trimmed = iso.trim();
    var m = trimmed.match(/^(\d{4}-\d{2}-\d{2})/);
    return m ? m[1] : trimmed;
  }

  function validateCensus(body) {
    if (!body || typeof body !== "object" || Array.isArray(body)) return null;
    if (typeof body.role !== "string" || !body.role) return null;
    var rawPeers = Array.isArray(body.peers) ? body.peers : [];
    var peers = [];
    for (var i = 0; i < rawPeers.length; i++) {
      var entry = rawPeers[i];
      if (!entry || typeof entry !== "object") continue;
      if (typeof entry.name !== "string" || !entry.name) continue;
      var age = entry.sweep_age_s;
      var safeAge = typeof age === "number" && isFinite(age) ? Math.max(0, age) : null;
      var count = entry.pane_count;
      var safeCount = typeof count === "number" && isFinite(count) && count >= 0
        ? Math.floor(count)
        : 0;
      /* Explicit allowlist copy — never spread an untrusted object. */
      peers.push({
        name: entry.name,
        state: normalizeState(entry.state),
        sweep_age_s: safeAge,
        added_at: typeof entry.added_at === "string" && entry.added_at ? entry.added_at : null,
        pane_count: safeCount,
      });
    }
    return {
      self_name: typeof body.self_name === "string" ? body.self_name : "",
      role: body.role,
      reason: typeof body.reason === "string" && body.reason ? body.reason : null,
      peers: peers,
    };
  }

  function defaultRequest(storage) {
    return function (url, options) {
      var opts = options ? Object.assign({}, options) : {};
      var headers = opts.headers ? Object.assign({}, opts.headers) : {};
      var token = null;
      try {
        if (storage && typeof storage.getItem === "function") {
          token = storage.getItem(TOKEN_KEY);
        }
      } catch (err) {
        token = null;
      }
      if (token && !headers.Authorization) {
        headers.Authorization = "Bearer " + token;
      }
      opts.headers = headers;
      return fetch(url, opts);
    };
  }

  function createCrewUI(deps) {
    deps = deps || {};
    var doc = deps.doc || (typeof document !== "undefined" ? document : null);
    var storage = deps.storage || (typeof localStorage !== "undefined" ? localStorage : null);
    var request = deps.request || defaultRequest(storage);
    var translate = deps.t || null;
    var root = deps.root || (doc && doc.getElementById ? doc.getElementById("crew-box") : null);

    function tr(key, fallback) {
      if (!translate) return fallback;
      var value = translate(key);
      return value && value !== key ? value : fallback;
    }

    function el(tag, className, text) {
      var node = doc.createElement(tag);
      if (className) node.setAttribute("class", className);
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function svgRing(state) {
      var safeState = normalizeState(state);
      var createNs = doc.createElementNS
        ? function (tag) { return doc.createElementNS(SVG_NS, tag); }
        : function (tag) { return doc.createElement(tag); };
      var svg = createNs("svg");
      svg.setAttribute("class", "crew-ring crew-ring-" + safeState);
      svg.setAttribute("width", "20");
      svg.setAttribute("height", "20");
      svg.setAttribute("viewBox", "0 0 24 24");
      svg.setAttribute("aria-hidden", "true");
      var circle = createNs("circle");
      circle.setAttribute("cx", "12");
      circle.setAttribute("cy", "12");
      circle.setAttribute("r", "9");
      circle.setAttribute("fill", "none");
      circle.setAttribute("stroke", "currentColor");
      circle.setAttribute("stroke-width", "3");
      circle.setAttribute("stroke-dasharray", RING_DASH[safeState]);
      svg.appendChild(circle);
      return svg;
    }

    function clear(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    var isOpen = false;
    var loading = false;
    var failed = false;
    var locked = false;
    var payload = null;
    var epoch = 0;

    function roleLabel(role) {
      if (role === "lead") return tr("crew.role_lead", "lead");
      if (role === "peer") return tr("crew.role_peer", "peer");
      if (role === "solo") return tr("crew.role_solo", "solo");
      return tr("crew.role_unknown", "desconocido");
    }

    function stateWord(state) {
      if (state === "fresh") return tr("crew.state_fresh", "activo");
      if (state === "unreachable") return tr("crew.state_unreachable", "sin conexión");
      return tr("crew.state_pending", "pendiente");
    }

    function renderPeer(peer) {
      var row = el("div", "crew-peer crew-peer-" + peer.state);
      var main = el("div", "crew-peer-main");
      main.appendChild(svgRing(peer.state));
      main.appendChild(el("span", "crew-peer-name", peer.name));
      main.appendChild(el("span", "crew-state crew-state-" + peer.state, stateWord(peer.state)));
      row.appendChild(main);

      var parts = [];
      var age = formatSweepAge(peer.sweep_age_s);
      if (peer.state === "unreachable" && age !== null) {
        parts.push(tr("crew.no_response", "sin respuesta desde {n}s").replace("{n}", age));
      } else if (peer.state === "fresh" && age !== null) {
        parts.push(tr("crew.last_sweep", "último barrido hace {n}s").replace("{n}", age));
      } else if (peer.state === "pending") {
        parts.push(tr("crew.never_swept", "sin barrido todavía"));
      }
      var panesKey = peer.pane_count === 1 ? "crew.panes_one" : "crew.panes_many";
      var panesFallback = peer.pane_count === 1 ? "1 panel" : "{n} paneles";
      parts.push(tr(panesKey, panesFallback).replace("{n}", String(peer.pane_count)));
      var since = formatMemberSince(peer.added_at);
      if (since) {
        parts.push(tr("crew.member_since", "miembro desde {date}").replace("{date}", since));
      }
      row.appendChild(el("div", "crew-peer-meta", parts.join(" · ")));
      return row;
    }

    function render() {
      if (!root || !doc) return;
      clear(root);

      var head = el("div", "crew-head");
      var toggle = el("button", "crew-toggle", tr("crew.title", "Crew"));
      toggle.setAttribute("type", "button");
      toggle.setAttribute("aria-expanded", isOpen ? "true" : "false");
      toggle.setAttribute("aria-controls", "crew-body");
      toggle.addEventListener("click", function () {
        if (isOpen) {
          close();
        } else {
          open();
        }
      });
      head.appendChild(toggle);

      var refreshBtn = el("button", "crew-refresh", "↻");
      refreshBtn.setAttribute("type", "button");
      var refreshLabel = tr("crew.refresh_title", "Actualizar crew");
      refreshBtn.setAttribute("title", refreshLabel);
      refreshBtn.setAttribute("aria-label", refreshLabel);
      refreshBtn.disabled = loading;
      refreshBtn.addEventListener("click", function () {
        isOpen = true;
        refresh();
      });
      head.appendChild(refreshBtn);
      root.appendChild(head);

      var body = el("div", "crew-body");
      body.setAttribute("id", "crew-body");
      body.hidden = !isOpen;
      root.appendChild(body);

      if (!isOpen) return;

      if (loading && !payload) {
        body.appendChild(el("div", "crew-status", tr("crew.loading", "Cargando crew…")));
        return;
      }

      if (failed && payload) {
        body.appendChild(el(
          "div",
          "crew-refetch-fail",
          locked
            ? tr("crew.refetch_locked", "Sin actualizar — dispositivo bloqueado (mostrando últimos datos)")
            : tr("crew.refetch_fail", "Sin actualizar — sin conexión (mostrando últimos datos)")
        ));
      } else if (failed && !payload) {
        body.appendChild(el(
          "div",
          "crew-error",
          locked
            ? tr("crew.locked", "Crew bloqueado: empareja este dispositivo")
            : tr("crew.fail", "No se pudo cargar el crew — sin conexión")
        ));
        return;
      }

      if (!payload) {
        body.appendChild(el("div", "crew-status", tr("crew.idle", "Pulsa actualizar para leer el estado del crew")));
        return;
      }

      var summaryParts = [];
      if (payload.self_name) summaryParts.push(payload.self_name);
      summaryParts.push(roleLabel(payload.role));
      body.appendChild(el("div", "crew-summary", summaryParts.join(" · ")));

      if (payload.role === "unknown") {
        var box = el("div", "crew-unknown");
        box.appendChild(el("div", "crew-unknown-title", tr("crew.unknown_title", "No se puede leer el roster del crew")));
        if (payload.reason) {
          box.appendChild(el("div", "crew-unknown-reason", payload.reason));
        }
        body.appendChild(box);
        return;
      }

      if (payload.role === "solo" && payload.peers.length === 0) {
        body.appendChild(el("div", "crew-solo", tr("crew.solo", "Solo: este equipo no pertenece a ningún crew")));
        return;
      }

      if (payload.peers.length === 0) {
        body.appendChild(el("div", "crew-empty", tr("crew.empty", "Sin peers en el roster")));
        return;
      }

      var list = el("div", "crew-peers");
      for (var i = 0; i < payload.peers.length; i++) {
        list.appendChild(renderPeer(payload.peers[i]));
      }
      body.appendChild(list);
    }

    function refresh() {
      var seq = ++epoch;
      loading = true;
      failed = false;
      locked = false;
      render();

      var reqPromise;
      try {
        reqPromise = Promise.resolve(request("/crew/status", { cache: "no-store" }));
      } catch (err) {
        reqPromise = Promise.reject(err);
      }
      return reqPromise.then(function (resp) {
        if (seq !== epoch) return null;
        if (!resp) {
          failed = true;
          locked = false;
          return null;
        }
        if (!resp.ok) {
          failed = true;
          locked = resp.status === 403;
          return null;
        }
        return resp.json().then(function (body) {
          if (seq !== epoch) return null;
          var clean = validateCensus(body);
          if (!clean) {
            failed = true;
            locked = false;
            return null;
          }
          payload = clean;
          failed = false;
          locked = false;
          return clean;
        }, function () {
          if (seq !== epoch) return null;
          failed = true;
          locked = false;
          return null;
        });
      }, function () {
        if (seq !== epoch) return null;
        failed = true;
        locked = false;
        return null;
      }).then(function () {
        if (seq !== epoch) return state();
        loading = false;
        render();
        return state();
      });
    }

    function open() {
      isOpen = true;
      return refresh();
    }

    function close() {
      isOpen = false;
      render();
    }

    function state() {
      return {
        open: isOpen,
        loading: loading,
        failed: failed,
        locked: locked,
        payload: payload,
      };
    }

    render();

    return {
      open: open,
      close: close,
      refresh: refresh,
      render: render,
      state: state,
    };
  }

  var api = {
    createCrewUI: createCrewUI,
    RING_DASH: RING_DASH,
    normalizeState: normalizeState,
    formatSweepAge: formatSweepAge,
    formatMemberSince: formatMemberSince,
    validateCensus: validateCensus,
  };

  if (typeof document !== "undefined" && typeof document.getElementById === "function") {
    var mount = document.getElementById("crew-box");
    if (mount) {
      var i18n = global.I18N || null;
      var instance = createCrewUI({
        doc: document,
        root: mount,
        t: i18n && typeof i18n.t === "function" ? function (k) { return i18n.t(k); } : null,
      });
      if (i18n && typeof i18n.subscribe === "function") {
        i18n.subscribe(function () { instance.render(); });
      }
      api.open = instance.open;
      api.close = instance.close;
      api.refresh = instance.refresh;
      api.render = instance.render;
      api.state = instance.state;
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.CrewUI = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
