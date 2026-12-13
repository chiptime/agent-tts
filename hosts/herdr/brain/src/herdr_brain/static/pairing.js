/* herdr-brain PWA device pairing.
 *
 * The phone's half of the credential the brain's write routes require:
 * spend the one-time code the operator reads off `herdr-brain pair`,
 * keep the returned bearer token in localStorage and attach it as
 * `Authorization: Bearer` on every write fetch (app.js wires
 * authHeaders into its wrappers). The code is minted on the TERMINAL,
 * never in this UI — a "pair this device" button would be authorised
 * by nothing, because the phone asking to be paired is the one party
 * that cannot yet prove anything.
 *
 * Pure DOM module in the toast.js/approval.js shape: no dependencies,
 * every seam (request, storage, doc, openSettings, onPaired) injected
 * so the node --test suite drives it with a fake DOM. UI copy matches
 * the PWA's Spanish. */
(function (global) {
  "use strict";

  var TOKEN_KEY = "herdr_brain_device_token";
  /* POST-11: the pending-purge write-ahead mark (S4). It lands BEFORE
   * any destructive purge step, so a tab dying mid-purge — or a device
   * booting offline with the purge unfinished — retries on the next
   * revoked 403 or boot until every step settles. */
  var PURGE_KEY = "herdr_brain_purge_pending";
  /* The exact 403 details the server's pairing gate answers with
   * (access.py). Byte-compared so a "not paired" refusal can be told
   * apart from "host not allowed" — only the pairing ones should open
   * the pairing flow — and an expired token (its own text, S11) can be
   * told apart from a missing one: the fix is the same flow, the words
   * to the operator are not. The revoked detail (POST-11) arrives with
   * the purge directive {"purge": true} the auth flow itself adds —
   * never page content — and demands the local wipe. */
  var NOT_PAIRED_DETAIL = "dispositivo no emparejado";
  var EXPIRED_DETAIL = "dispositivo caducado";
  var REVOKED_DETAIL = "dispositivo revocado";
  /* The purge's Cache Storage scope: only the brain's own shell
   * caches (the sw.js CACHE_PREFIX), never the whole shared origin. */
  var CACHE_PREFIX = "brain-shell-";
  /* EventSource and <audio> cannot send headers; these two GET
   * transports carry the credential as a query parameter instead
   * (access.py confines it there — the list here mirrors the server's
   * allowlist for appending, not for accepting). */
  var QUERY_TOKEN_PATHS = [/^\/events$/, /^\/audio\/[^/]+$/];

  function createPairingUI(options) {
    var request = options.request;
    var storage = options.storage;
    var doc = options.doc || document;
    var openSettings = options.openSettings || function () {};
    var onPaired = options.onPaired || function () {};
    /* i18n (S4): the page injects the dictionary runtime's t(); the
     * built-in Spanish lines stay the fallback (and the node suite's
     * single source). The device label and the code are DATA — they
     * never translate. */
    var translate = options.t || null;
    /* POST-11 purge seams: the Cache Storage and service-worker
     * registration handles the browser owns (app.js injects them like
     * push.js's getRegistration). All purge work is browser-local —
     * nothing here fetches, so the purge completes offline (S4, C3). */
    var caches_ = options.caches || null;
    var getRegistration = options.getRegistration || null;
    var sessionStore = options.sessionStorage || null;

    function tr(key, fallback) {
      if (!translate) return fallback;
      var value = translate(key);
      return value && value !== key ? value : fallback;
    }
    /* B1: fired when THIS device's local credential dies (self-revoke,
     * or a revoke response that leaves no current device while a token
     * was held) — app.js reopens the SSE transport on it. Revoking
     * ANOTHER device keeps ours, so the callback must stay silent. */
    var onRevoked = options.onRevoked || function () {};

    var state = { enforced: false, current: null, devices: [] };
    var offerPending = false;
    var expiredPending = false;
    /* POST-11: this device's credential was revoked — the purge ran
     * (or is pending) and the pairing card explains why. */
    var revokedPending = false;
    /* Parity wave 2 S2 (O2): when OUR claim rewrote a corrupt registry,
     * the /pair answer names the backup file. The note stays rendered
     * for the session — the operator needs the name to run
     * `herdr-brain devices restore` later, and a poll refreshing it
     * away would hide the loss again. */
    var recoverNote = null;

    function token() {
      try { return storage.getItem(TOKEN_KEY) || null; } catch (err) { return null; }
    }

    function isPaired() {
      return !!state.current;
    }

    function authHeaders(extra) {
      var headers = Object.assign({}, extra || {});
      var bearer = token();
      if (bearer && !headers.Authorization) headers.Authorization = "Bearer " + bearer;
      return headers;
    }

    /* The query-parameter credential for the two headerless transports
     * (S11). Appends only on the allowed paths, only with a token in
     * hand — and NEVER to a write: the server ignores the parameter
     * elsewhere, and the URL must not leak a token where the server
     * would not read it. */
    function withQueryToken(url) {
      var bearer = token();
      if (!bearer) return url;
      var path = url.split("?")[0];
      var allowed = QUERY_TOKEN_PATHS.some(function (pattern) {
        return pattern.test(path);
      });
      if (!allowed) return url;
      return url + (url.indexOf("?") === -1 ? "?" : "&") + "device_token=" + encodeURIComponent(bearer);
    }

    /* Callers hand over the PARSED 403 BODY ({detail}) — app.js's
     * maybeOfferPairing has already gated on the HTTP status itself —
     * or a {status, detail} pair. The detail is the byte-compared
     * part; a status, when the object carries one at all, must be the
     * 403 (T4 B3: requiring .status on a parsed body meant the hint
     * could never appear on any write route). */
    function isNotPairedResponse(resp) {
      if (!resp || resp.detail !== NOT_PAIRED_DETAIL) return false;
      return resp.status === undefined || resp.status === 403;
    }

    function isExpiredResponse(resp) {
      if (!resp || resp.detail !== EXPIRED_DETAIL) return false;
      return resp.status === undefined || resp.status === 403;
    }

    /* POST-11: the purge directive. Both halves must be present — the
     * revoked detail byte-compared AND the "purge" flag the auth flow
     * adds — so only the server-born directive ever wipes this device.
     * The same 403-status gate as its siblings. */
    function isRevokedResponse(resp) {
      if (!resp || resp.detail !== REVOKED_DETAIL || resp.purge !== true) {
        return false;
      }
      return resp.status === undefined || resp.status === 403;
    }

    /* ---- the local purge (POST-11) ---- */

    function purgePending() {
      try { return storage.getItem(PURGE_KEY) === "1"; } catch (err) { return false; }
    }

    /* The write-ahead mark: it MUST land before any destructive step
     * so an interrupted purge (tab closed, battery, crash) is retried
     * by the next boot or revoked 403 instead of left half-done. */
    function markPurgePending() {
      try { storage.setItem(PURGE_KEY, "1"); } catch (err) { /* private mode */ }
    }

    function runPurge() {
      markPurgePending();
      var failures = 0;

      /* 1. The push wake channel dies with the credential. Fully
       * browser-local: works offline, and the server-side row (any CLI
       * revocation left behind) converges later via the push service's
       * 410 prune. */
      var pushStep = Promise.resolve(
        getRegistration ? getRegistration() : null
      ).then(function (registration) {
        return registration && registration.pushManager
          ? registration.pushManager.getSubscription()
          : null;
      }).then(function (subscription) {
        return subscription ? subscription.unsubscribe() : true;
      }).then(function () {}, function () { failures++; });

      /* 2. The brain's own shell caches. Only the brain-shell-*
       * namespace: the origin may carry caches this PWA does not own. */
      var cacheStep = Promise.resolve().then(function () {
        if (!caches_ || !caches_.keys || !caches_.delete) return null;
        return caches_.keys().then(function (names) {
          var doomed = (names || []).filter(function (name) {
            return String(name).indexOf(CACHE_PREFIX) === 0;
          });
          var done = doomed.map(function (name) { return caches_.delete(name); });
          return Promise.all(done).then(function () {});
        });
      }).catch(function () { failures++; });

      return Promise.all([pushStep, cacheStep]).then(function () {
        /* 3. The credential and every device-local trace, LAST — the
         * clear also takes the pending mark with it, so it only runs
         * once the best-effort steps settled, and the mark is
         * re-written when anything failed (S4: retry until complete).
         * Never a network call: server data and other devices are out
         * of reach by construction. */
        try { storage.removeItem(TOKEN_KEY); } catch (err) { /* noop */ }
        if (sessionStore) {
          try { sessionStore.clear(); } catch (err) { failures++; }
        }
        var complete = failures === 0;
        try { storage.clear(); } catch (err) { complete = false; }
        if (!complete) markPurgePending();
        return complete;
      });
    }

    /* The revoked path of the pairing offer: purge FIRST (the operator
     * must see a clean device, not a half-wiped one), then open
     * Ajustes with the revoked hint. Idempotent — every poll re-offers
     * the same settled state. */
    function offerRevoked() {
      if (revokedPending) {
        openSettings();
        render();
        return;
      }
      revokedPending = true;
      runPurge().then(function () {
        openSettings();
        render();
      });
    }

    /* ---- rendering (the whole card lives in #pairing-box) ---- */

    function el(tag, className, text) {
      var node = doc.createElement(tag);
      if (className) node.setAttribute("class", className);
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function clear(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    function render() {
      var root = options.root || doc.getElementById("pairing-box");
      if (!root) return;
      /* PN-01 D2: where the caret was BEFORE the rebuild. A pending offer
       * re-reveals the same field (the code input by default) — never
       * yanking it off the label the operator had moved to. */
      var refocus = focusedField();
      clear(root);

      if (revokedPending) {
        root.appendChild(el("div", "pair-hint pair-hint-revoked",
          tr("pair.revoked_hint",
            "El operador revocó este dispositivo: se purgaron los datos " +
            "locales (caché, almacenamiento y avisos push). Pide un código " +
            "nuevo con `herdr-brain pair` y vuelve a emparejar.")));
      }
      if (offerPending) {
        root.appendChild(el("div", "pair-hint",
          tr("pair.write_required",
            "Este brain exige un dispositivo emparejado para escribir. " +
            "Pide un código con `herdr-brain pair` en la máquina y empareja aquí.")));
      }
      if (expiredPending) {
        root.appendChild(el("div", "pair-hint pair-hint-expired",
          tr("pair.token_expired",
            "El token de este dispositivo caducó. Pide un código nuevo con " +
            "`herdr-brain pair` y vuelve a emparejar (o pide al operador ampliar " +
            "el plazo con `devices set-expiry`).")));
      }
      if (recoverNote) {
        root.appendChild(el("div", "pair-hint pair-hint-corrupt",
          tr("pair.recovered",
              "El registro de dispositivos estaba corrupto: los emparejados " +
              "anteriores pueden haberse perdido. Copia de seguridad guardada " +
              "como «{backup}» — recupérala con `herdr-brain devices restore`.")
            .replace("{backup}", recoverNote)));
      }

      var status = el("div", "pair-status");
      if (state.current) {
        status.textContent = tr("pair.paired_status", "📱 Emparejado como «{name}»")
          .replace("{name}", state.current);
      } else if (revokedPending) {
        status.textContent = tr("pair.revoked_status", "🧹 Dispositivo revocado: datos locales purgados");
      } else if (expiredPending) {
        status.textContent = tr("pair.expired_status", "🔒 Token caducado: vuelve a emparejar");
      } else if (state.enforced) {
        status.textContent = tr("pair.blocked_status", "🔒 Bloqueado: dispositivo no emparejado");
      } else {
        status.textContent = tr("pair.open_status", "Sin emparejar (escritura y lectura siguen abiertas)");
      }
      root.appendChild(status);

      if (!state.current) {
        var form = el("form", "pair-form");
        var code = el("input", "pair-code");
        code.setAttribute("type", "text");
        code.setAttribute("inputmode", "latin");
        code.setAttribute("placeholder", tr("pair.code_placeholder", "Código (8 caracteres)"));
        code.setAttribute("maxlength", "12");
        code.setAttribute("autocomplete", "off");
        var label = el("input", "pair-label");
        label.setAttribute("type", "text");
        label.setAttribute("placeholder", tr("pair.label_placeholder", "Nombre del dispositivo"));
        label.setAttribute("maxlength", "48");
        var submit = el("button", "pair-submit", tr("pair.submit", "Emparejar"));
        submit.setAttribute("type", "submit");
        form.appendChild(code);
        form.appendChild(label);
        form.appendChild(submit);
        form.addEventListener("submit", function (event) {
          event.preventDefault();
          pair(code.value || "", label.value || "").then(function (outcome) {
            if (outcome !== "ok") {
              var line = el("div", "pair-error", pairErrorText(outcome));
              root.insertBefore(line, form.nextSibling);
            }
          });
        });
        root.appendChild(form);
        /* PN-01 D2: while an offer is pending, EVERY render re-reveals the
         * form. The boot /devices answer can land after the offer's own
         * render and rebuild the card — detaching the input that had the
         * focus. Idempotent when nothing moved. */
        if (offerPending) revealPairingForm(refocus);
        return;
      }

      /* Paired: the device list with revoke buttons. Revoking yourself
       * (the "Desvincular" row) is how a device un-pairs. A device with
       * an expiresAt shows when its token runs out (S11). */
      var list = el("div", "pair-devices");
      (state.devices || []).forEach(function (device) {
        var row = el("div", "pair-device");
        var label = device.label + (device.current ? tr("pair.this_device", " (este dispositivo)") : "");
        if (typeof device.expiresAt === "number" && device.expiresAt > 0) {
          label += tr("pair.expires", " · caduca {when}").replace("{when}",
            new Date(device.expiresAt * 1000).toISOString().slice(0, 16).replace("T", " "));
        }
        row.appendChild(el("span", "pair-device-label", label));
        var revoke = el("button", "pair-revoke",
          device.current ? tr("pair.unlink", "Desvincular") : tr("pair.revoke", "Revocar"));
        revoke.setAttribute("type", "button");
        revoke.addEventListener("click", function () {
          revoke.disabled = true;
          revokeDevice(device.label);
        });
        row.appendChild(revoke);
        list.appendChild(row);
      });
      root.appendChild(list);
    }

    function pairErrorText(reason) {
      var texts = {
        "no-pending": tr("pair.no_pending", "No hay ningún emparejamiento pendiente — pide un código nuevo."),
        "expired": tr("pair.code_expired", "El código caducó (dura 10 minutos) — pide otro."),
        "exhausted": tr("pair.exhausted", "Demasiados intentos fallidos — pide otro código."),
        "bad-code": tr("pair.bad_code", "Código incorrecto — revisa los caracteres."),
        "duplicate-label": tr("pair.duplicate_label", "Ese nombre ya está en uso — elige otro.")
      };
      return texts[reason] || tr("pair.generic_fail", "No se pudo emparejar ({reason}).")
        .replace("{reason}", reason);
    }

    /* ---- the wire ---- */

    function refresh() {
      return request("/devices", { headers: authHeaders(), cache: "no-store" })
        .then(function (resp) {
          if (resp.ok) {
            return resp.json().then(function (body) {
              expiredPending = false;
              return {
                enforced: !!body.enforced,
                current: body.current || null,
                devices: body.devices || []
              };
            });
          }
          if (resp.status === 403) {
            /* S11: /devices itself is gated once enforcement is on, so
             * the 403 IS the status payload — "unpaired" (or "your
             * token ran out") rendered locally, no device list needed.
             * The card shows the pairing form; no settings popup from
             * here: the boot poll must not yank Ajustes open. POST-11:
             * the revoked directive purges BEFORE the payload renders
             * — the pairing screen the operator sees is a clean one. */
            return resp.json().then(function (body) {
              if (body && body.detail === REVOKED_DETAIL && body.purge === true) {
                revokedPending = true;
                return runPurge().then(function () {
                  return { enforced: true, current: null, devices: [] };
                });
              }
              if (!body || (body.detail !== NOT_PAIRED_DETAIL &&
                            body.detail !== EXPIRED_DETAIL)) {
                return null;  /* a host/origin 403 is not ours to parse */
              }
              expiredPending = body.detail === EXPIRED_DETAIL;
              return { enforced: true, current: null, devices: [] };
            }, function () { return null; });
          }
          return null;  /* an older brain predates pairing */
        })
        .then(function (next) {
          if (!next) return null;
          state = next;
          render();
          return state;
        })
        .catch(function () { return null; });
    }

    function pair(code, label) {
      return request("/pair", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ code: code, label: label })
      }).then(function (resp) {
        if (!resp.ok) {
          return resp.json().then(
            function (body) { return (body && body.detail) || "error " + resp.status; },
            function () { return "error " + resp.status; }
          );
        }
        return resp.json().then(function (body) {
          /* The token exists exactly once, here: store it BEFORE any
           * further call and never log it. */
          try { storage.setItem(TOKEN_KEY, body.token); } catch (err) { /* private mode */ }
          state.current = body.label;
          state.enforced = true;
          offerPending = false;
          /* The server sets `recovered`/`backup` only when the claim
           * replaced a corrupt registry (parity wave 2 S2); the
           * valid-registry answer carries neither. */
          recoverNote = body.recovered ? (body.backup || "") : null;
          onPaired(body.label);
          return refresh().then(function () { return "ok"; });
        });
      });
    }

    function revokeDevice(label) {
      return request("/devices/revoke", {
        method: "POST",
        headers: authHeaders({ "content-type": "application/json" }),
        body: JSON.stringify({ label: label })
      }).then(function (resp) {
        if (!resp.ok) return false;
        /* The revoke response IS the devices payload; when current is
         * null but we still hold a token, our own credential is dead
         * (self-revoke, or someone revoked us) — drop it locally. */
        return resp.json().then(function (body) {
          state = {
            enforced: !!(body && body.enforced),
            current: (body && body.current) || null,
            devices: (body && body.devices) || []
          };
          if (!state.current && token()) {
            try { storage.removeItem(TOKEN_KEY); } catch (err) { /* noop */ }
            onRevoked();
          }
          render();
          return true;
        });
      }).catch(function () { return false; });
    }

    /* Offer the pairing flow when a route came back "not paired" (S11:
     * reads too): open Ajustes once and say what to do next (doc 01
     * §6). Idempotent on purpose — the 5s read polls each carry the
     * same 403, and reopening the sheet the user just closed on every
     * beat would be the offer making itself spam. PN-01 S4/D2: the
     * offer lands with the form IN VIEW and STAYS that way — every
     * render while it is pending re-reveals it (see render). */
    function offer(expired) {
      if (offerPending) return;
      offerPending = true;
      if (expired) expiredPending = true;
      openSettings();
      render();
    }

    /* PN-01 S4: bring #pairing-box into view and put the caret in the
     * given field (the code input by default). Best effort by
     * construction — every seam is feature-checked before use, so the
     * node suite's fake DOM needs none of them. */
    function revealPairingForm(selector) {
      var root = options.root || doc.getElementById("pairing-box");
      if (!root) return;
      if (typeof root.scrollIntoView === "function") {
        try { root.scrollIntoView({ block: "center" }); } catch (err) { /* exotic options */ }
      }
      var field = typeof root.querySelector === "function"
        ? root.querySelector(selector || ".pair-code") : null;
      if (field && typeof field.focus === "function") {
        try { field.focus(); } catch (err) { /* no focus API */ }
      }
    }

    /* PN-01 D2: which form field holds the caret right now, as a
     * selector — or null when the focus is outside the form. */
    function focusedField() {
      var active = doc.activeElement;
      if (!active || !active.classList || typeof active.classList.contains !== "function") {
        return null;
      }
      if (active.classList.contains("pair-label")) return ".pair-label";
      if (active.classList.contains("pair-code")) return ".pair-code";
      return null;
    }

    return {
      token: token,
      isPaired: isPaired,
      authHeaders: authHeaders,
      withQueryToken: withQueryToken,
      isNotPairedResponse: isNotPairedResponse,
      isExpiredResponse: isExpiredResponse,
      isRevokedResponse: isRevokedResponse,
      purgePending: purgePending,
      runPurge: runPurge,
      offerRevoked: offerRevoked,
      refresh: refresh,
      pair: pair,
      revoke: revokeDevice,
      offer: offer,
      render: render
    };
  }

  var api = {
    createPairingUI: createPairingUI,
    TOKEN_KEY: TOKEN_KEY,
    NOT_PAIRED_DETAIL: NOT_PAIRED_DETAIL,
    EXPIRED_DETAIL: EXPIRED_DETAIL,
    REVOKED_DETAIL: REVOKED_DETAIL,
    PURGE_KEY: PURGE_KEY,
    CACHE_PREFIX: CACHE_PREFIX
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.Pairing = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
