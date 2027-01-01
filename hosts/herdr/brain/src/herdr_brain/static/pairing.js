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
 * P132-58 adds the second way in for a device without terminal access
 * (the P132-57 pair-request backend, Collie ADR 0139): the ASKER posts
 * `/pair/request` and shows a 6-char code; an already-paired device
 * that opens `?r=<public_id>` becomes the APPROVER and must tap that
 * code among three choices — there is no plain Yes, because picking
 * the right code proves the person can see the other screen. A wrong
 * tap or «No es mi dispositivo» kills the request server-side.
 *
 * Pure DOM module in the toast.js/approval.js shape: no dependencies,
 * every seam (request, storage, doc, openSettings, onPaired, clock,
 * location, history, window) injected so the node --test suite drives
 * it with a fake DOM on test time. Server-supplied text (asker family,
 * network class, codes, labels) only ever lands through textContent.
 * UI copy matches the PWA's Spanish. */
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
  /* P132-58: the poll secret travels ONLY in this header (the server
   * rejects it as a query parameter with a 400), never in a URL. */
  var PAIR_POLL_HEADER = "x-brain-pair-poll";
  /* The server's request TTL (pair_request.REQUEST_TTL_S); the poll
   * cadence and the 1 s countdown tick. */
  var REQUEST_TTL_S = 120;
  var REQUEST_POLL_MS = 2000;
  var TICK_MS = 1000;
  /* The server's collection window after an approval
   * (pair_request.COLLECT_GRACE_S). The asker keeps asking for exactly
   * this long past its own countdown: the server, not the local clock,
   * decides when a request is over — and the bound keeps the loop
   * finite. */
  var COLLECT_GRACE_MS = 30 * 1000;
  /* The device label bound the server enforces (normalize_label). */
  var LABEL_MAX = 48;
  /* The safe shape of the server's "Browser on OS" asker family. Only
   * a string in that shape may pre-fill the device label. */
  var ASKER_FAMILY = /^[A-Za-z]+ on [A-Za-z]+$/;
  /* The approver link's id: the store's token_urlsafe(16). */
  var PUBLIC_ID_SHAPE = /^[A-Za-z0-9_-]{1,128}$/;
  /* Approver states after which the `?r=` link is consumed. */
  var APPROVE_TERMINAL = { approved: true, "wrong-code": true, declined: true, gone: true, answered: true };
  /* P132-59: the QR pairing deep link's code, as `herdr-brain pair`
   * mints it (pairing.CODE_LENGTH 8 from CODE_ALPHABET); the claim
   * input's own maxlength bounds the upper end. Only a value in this
   * shape may pre-fill the form — anything else is junk to forget. */
  var PAIR_CODE_SHAPE = /^[A-Za-z0-9]{1,12}$/;
  /* The network line states only what the socket says (the server's
   * class); the front door's word is shown as a claim. Built-in Spanish
   * mirrors the i18n/es.js dictionary. */
  var ROUTE_WORDS = {
    loopback: "esta máquina (o una puerta de entrada en ella)",
    tailnet: "una dirección de tailnet",
    lan: "una dirección de red local",
    internet: "una dirección de internet",
    unknown: "una dirección que Brain no reconoce"
  };
  var CLAIM_WORDS = {
    loopback: "esta máquina",
    tailnet: "una dirección de tailnet",
    remote: "fuera de esta máquina"
  };

  function createPairingUI(options) {
    var request = options.request;
    var storage = options.storage;
    var doc = options.doc || document;
    var openSettings = options.openSettings || function () {};
    var onPaired = options.onPaired || function () {};
    /* i18n (S4): the page may inject the dictionary runtime's t(); the
     * built-in Spanish lines stay the fallback (and the node suite's
     * single source). The device label and the code are DATA — they
     * never translate. (P132-58: the lookup itself lives in tr().) */
    /* POST-11 purge seams: the Cache Storage and service-worker
     * registration handles the browser owns (app.js injects them like
     * push.js's getRegistration). All purge work is browser-local —
     * nothing here fetches, so the purge completes offline (S4, C3). */
    var caches_ = options.caches || null;
    var getRegistration = options.getRegistration || null;
    var sessionStore = options.sessionStorage || null;
    /* P132-25 S5: the diff-comment baskets quote session text, so they
     * die with the credential. The page resolves window.DiffComments at
     * call time (this module loads before diff-comments.js); the node
     * suite injects a spy. The injected sessionStorage is the store to
     * clear when there is one. */
    var clearDiffComments = options.clearDiffComments || function (sessionStorage_) {
      var diffComments = global.DiffComments;
      if (diffComments && typeof diffComments.clearAll === "function") {
        diffComments.clearAll(sessionStorage_ || undefined);
      }
    };
    /* P132-19 S6: the held composer queue quotes what the operator
     * typed, so it dies with the credential too — same seam shape as the
     * diff-comment baskets (resolved at call time; this module loads
     * before hold-queue.js). */
    var clearHoldQueue = options.clearHoldQueue || function (sessionStorage_) {
      var holdQueue = global.HoldQueue;
      if (holdQueue && typeof holdQueue.clearAll === "function") {
        holdQueue.clearAll(sessionStorage_ || undefined);
      }
    };
    /* P132-58 seams. The browser owns the clock, the address bar and
     * the page lifecycle; the node suite injects fakes so the 2 s poll
     * and the countdown run on test time. Every default is
     * feature-checked — a bare global (the suite) needs none of them. */
    var loc = options.location || (global.location || null);
    var history_ = options.history || (global.history || null);
    var win = options.win || (typeof global.addEventListener === "function" ? global : null);
    var setInterval_ = options.setInterval || function (fn, ms) { return global.setInterval(fn, ms); };
    var clearInterval_ = options.clearInterval || function (id) { global.clearInterval(id); };
    var now = options.now || function () { return Date.now(); };
    var clipboard = options.clipboard || null;

    function tr(key, fallback) {
      /* P132-58: resolved per call, not once at creation. app.js wires
       * this card without a `t` (unlike callsUI/themesUI), so the
       * dictionary runtime the page already loaded (i18n.js) is the
       * next source; a key the dictionary lacks still renders the
       * built-in Spanish — never the key itself. */
      var translate = options.t || dictionary();
      if (!translate) return fallback;
      var value = translate(key);
      return value && value !== key ? value : fallback;
    }

    function dictionary() {
      var i18n = global.I18N;
      return i18n && typeof i18n.t === "function" ? i18n.t : null;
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
    /* P132-58 — the ASKER: this device's open pair request. The poll
     * secret lives here and in the x-brain-pair-poll header only: never
     * in a URL, never rendered. One timer slot drives both the asker
     * poll and the approver countdown (the two flows cannot be live on
     * one device at once: the asker is unpaired, the approver paired). */
    var ask = null;
    /* P132-58 — the APPROVER: the `?r=<public_id>` link, read ONCE at
     * creation (app.js consumes the other boot params later in the same
     * script) and resolved after the first /devices answer settles
     * whether this device may approve at all. With no link nothing below
     * ever runs: zero boot traffic on a normal load. */
    var approveLinkId = readApproveLink();
    var approveLinkHandled = false;
    var approve = null;
    /* P132-59: the QR pairing deep link (`<url>?pair=<code>`, what
     * `herdr-brain pair` prints). Read ONCE, synchronously, here — the
     * boot script consumes its own params (?pane_id=, ?h=) later with a
     * replaceState that drops the whole query, so a lazy read could
     * miss the code. `pairLinkParam` is true for ANY `pair` parameter:
     * the address bar must forget it even when the value is junk.
     * `pairLinkCode` holds only a code-shaped value (the pre-fill). */
    var pairLinkParam = /[?&]pair(=|&|$)/.test((loc && typeof loc.search === "string") ? loc.search : "");
    var pairLinkCode = pairLinkParam ? readPairCode() : null;
    var pairLinkRevealed = false;
    /* Stripped at once — before /devices settles — so the one-time
     * code never lingers in history or a screenshot (S3). Only `pair`
     * goes: every other parameter and the hash stay. */
    if (pairLinkParam) stripQueryKey("pair");
    var timerId = null;
    var timerNode = null;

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
        /* P132-25 S5: every diff-comment basket goes with the token. */
        try { clearDiffComments(sessionStore); } catch (err) { failures++; }
        /* P132-19 S6: every held composer row goes with it too. */
        try { clearHoldQueue(sessionStore); } catch (err) { failures++; }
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
      /* P132-58 S1: an approver link on a device that is not paired.
       * Honest words and nothing else — the server would refuse the
       * read anyway, so no view is ever fetched and no control that
       * could answer a challenge is built. */
      if (approve && approve.status === "not-paired") {
        root.appendChild(el("div", "pair-hint pair-hint-approve",
          tr("pair.approve_not_paired",
            "No emparejado: este dispositivo no está emparejado, así que no " +
            "puede aprobar la solicitud. Solo un dispositivo emparejado puede " +
            "dejar entrar a otro.")));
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
        /* P132-58 S9: an open (or just-finished) pair request owns the
         * card — the claim form would be a second, confusing way in. */
        if (ask) {
          root.appendChild(renderAsk());
          return;
        }
        var form = el("form", "pair-form");
        var code = el("input", "pair-code");
        code.setAttribute("type", "text");
        code.setAttribute("inputmode", "latin");
        code.setAttribute("placeholder", tr("pair.code_placeholder", "Código (8 caracteres)"));
        code.setAttribute("maxlength", "12");
        code.setAttribute("autocomplete", "off");
        /* P132-59 S1: the deep link's code rides every render until the
         * claim is submitted — a later rebuild (the boot /devices
         * answer, a refresh) must not wipe the pre-filled input. */
        if (pairLinkCode) code.value = pairLinkCode;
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
          /* The link's one-time pre-fill was spent on this submit; what
           * the operator types next is theirs, not the link's. */
          pairLinkCode = null;
          pair(code.value || "", label.value || "").then(function (outcome) {
            if (outcome !== "ok") {
              var line = el("div", "pair-error", pairErrorText(outcome));
              root.insertBefore(line, form.nextSibling);
            }
          });
        });
        root.appendChild(form);
        /* P132-58 S9: the second way in for a device with no terminal.
         * Offered only while unpaired — a paired device is an approver,
         * never an asker (the server has no live approver to show it). */
        var askStart = el("button", "pair-ask-start",
          tr("pair.ask_start", "Pedir aprobación desde otro dispositivo"));
        askStart.setAttribute("type", "button");
        askStart.addEventListener("click", function () { startRequest(); });
        root.appendChild(askStart);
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
      /* P132-58 S2-S6: the approver card sits above the device list. */
      if (approve) root.appendChild(renderApprove());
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
          if (!next) {
            /* P132-58: the pairing state never settled, so an approver
             * link cannot be judged — say so instead of guessing. */
            approveLinkUnavailable();
            return null;
          }
          state = next;
          render();
          consumeApproveLink();
          consumePairCode();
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
        return resp.json().then(adoptToken);
      });
    }

    /* The ONE place a freshly issued device token is kept (P132-58):
     * POST /pair's claim and an approved pair-request's poll answer
     * both land here. The token exists exactly once, on the wire — store
     * it BEFORE any further call and never log it. */
    function adoptToken(body) {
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
            /* P132-25 S5: the token died here too — the baskets go with it. */
            try { clearDiffComments(sessionStore); } catch (err) { /* noop */ }
            /* P132-19 S6: the held rows go with it as well. */
            try { clearHoldQueue(sessionStore); } catch (err) { /* noop */ }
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

    /* ---- P132-58: shared clock, link and text helpers ---- */

    function startTimer(tick) {
      stopTimer();
      timerId = setInterval_(tick, TICK_MS);
    }

    function stopTimer() {
      if (timerId === null) return;
      var id = timerId;
      timerId = null;
      clearInterval_(id);
    }

    function clockText(seconds) {
      var total = Math.max(0, Math.ceil(seconds));
      var minutes = Math.floor(total / 60);
      var rest = total - minutes * 60;
      return minutes + ":" + (rest < 10 ? "0" : "") + rest;
    }

    function timerText(seconds) {
      return tr("pair.ends_in", "Termina en {time}").replace("{time}", clockText(seconds));
    }

    function makeTimerNode(seconds) {
      timerNode = el("div", "pair-timer");
      timerNode.setAttribute("role", "timer");
      /* The card is an aria-live region: a per-second countdown must
       * not become a per-second announcement. */
      timerNode.setAttribute("aria-live", "off");
      timerNode.textContent = timerText(seconds);
      return timerNode;
    }

    function paintTimer(seconds) {
      if (timerNode) timerNode.textContent = timerText(seconds);
    }

    /* The approval link carries ONLY the public id — the QR's 128-bit
     * handle. The poll secret never enters a URL. */
    function approvalUrl(publicId) {
      var origin = loc && loc.origin && loc.origin !== "null" ? loc.origin : "";
      return origin + "/?r=" + encodeURIComponent(publicId);
    }

    function pollHeaders(secret) {
      var headers = {};
      headers[PAIR_POLL_HEADER] = secret;
      return headers;
    }

    function readJson(resp) {
      return resp.json().then(function (body) { return { resp: resp, body: body }; },
        function () { return { resp: resp, body: {} }; });
    }

    function retryAfterSeconds(resp) {
      var raw = null;
      try {
        raw = resp && resp.headers && typeof resp.headers.get === "function"
          ? resp.headers.get("Retry-After") : null;
      } catch (err) { raw = null; }
      var seconds = parseInt(raw, 10);
      return isNaN(seconds) || seconds < 0 ? null : seconds;
    }

    function revealCard() {
      var root = options.root || doc.getElementById("pairing-box");
      if (root && typeof root.scrollIntoView === "function") {
        try { root.scrollIntoView({ block: "start" }); } catch (err) { /* exotic options */ }
      }
    }

    /* ---- P132-58 S9: the asker (this device asks a paired device) ---- */

    function startRequest() {
      if (state.current) return Promise.resolve("paired");
      if (ask && (ask.status === "open" || ask.status === "busy")) {
        return Promise.resolve(ask.status);
      }
      ask = { status: "busy", message: "", copied: false };
      render();
      return request("/pair/request", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: "{}",
        cache: "no-store"
      }).then(readJson).then(function (outcome) {
        var resp = outcome.resp;
        var body = outcome.body;
        if (resp.ok && body.public_id && body.poll_secret && body.code) {
          var deadlineAt = now() + (Number(body.expires_in_s) || REQUEST_TTL_S) * 1000;
          ask = {
            publicId: String(body.public_id),
            pollSecret: String(body.poll_secret),
            code: String(body.code),
            status: "open",
            message: "",
            copied: false,
            polling: false,
            deadlineAt: deadlineAt,
            graceEndsAt: deadlineAt + COLLECT_GRACE_MS,
            nextPollAt: now() + REQUEST_POLL_MS
          };
          render();
          startTimer(askTick);
          return "open";
        }
        stopTimer();
        ask = { status: "error", message: askErrorText(resp, body) };
        render();
        if (resp.status === 409 && body.error === "no-approver") return "no-approver";
        if (resp.status === 429) return "rate-limited";
        return "error";
      }, function () {
        stopTimer();
        ask = { status: "error",
          message: tr("pair.ask_error", "No se pudo conectar con Brain. Inténtalo de nuevo.") };
        render();
        return "error";
      });
    }

    /* Honest refusal texts. The server's 409/429 are answers, not
     * failures to hide: the wait is shown when Retry-After carries one. */
    function askErrorText(resp, body) {
      if (resp.status === 409 && body.error === "no-approver") {
        return tr("pair.ask_no_approver",
          "Todavía no hay ningún dispositivo emparejado. Empareja primero uno " +
          "con `herdr-brain pair` en la máquina.");
      }
      if (resp.status === 429) {
        var wait = retryAfterSeconds(resp);
        if (wait !== null) {
          return tr("pair.ask_rate_limited", "Demasiadas solicitudes. Inténtalo de nuevo en {time}.")
            .replace("{time}", clockText(wait));
        }
        return tr("pair.ask_rate_limited_unknown",
          "Demasiadas solicitudes. Inténtalo de nuevo más tarde.");
      }
      return tr("pair.ask_error", "No se pudo conectar con Brain. Inténtalo de nuevo.");
    }

    /* One 1 s tick paints the countdown; every second tick polls. Past
     * the local countdown the asker keeps asking for one bounded grace:
     * the server is the authority on liveness. A request it already
     * expired answers "expired" on that very poll, and one approved (or
     * mid-enrolment) at the buzzer still holds a token to collect. Only
     * a server that never answers terminally runs the grace out — and
     * then the loop ends locally, finite by construction. */
    function askTick() {
      if (!ask || ask.status !== "open") { stopTimer(); return; }
      var remaining = (ask.deadlineAt - now()) / 1000;
      if (remaining <= 0 && now() >= ask.graceEndsAt) { endAsk("expired"); return; }
      paintTimer(Math.max(0, remaining));
      if (now() >= ask.nextPollAt) {
        ask.nextPollAt = now() + REQUEST_POLL_MS;
        pollRequest();
      }
    }

    function pollRequest() {
      var current = ask;
      if (!current || current.status !== "open" || current.polling) return;
      current.polling = true;
      request("/pair/request/" + encodeURIComponent(current.publicId), {
        headers: pollHeaders(current.pollSecret),
        cache: "no-store"
      }).then(readJson).then(function (outcome) {
        if (current !== ask) return;
        current.polling = false;
        if (current.status !== "open") return;
        var resp = outcome.resp;
        var body = outcome.body;
        /* 404 is the server's one answer for an unknown id AND a wrong
         * secret (constant time); 400 means the secret left the header. */
        if (resp.status === 404 || resp.status === 400) { endAsk("gone"); return; }
        if (!resp.ok) return;  /* transient: the TTL + grace bound the retries */
        if (body.status === "pending") {
          current.deadlineAt = now() + (Number(body.expires_in_s) || 0) * 1000;
          current.graceEndsAt = current.deadlineAt + COLLECT_GRACE_MS;
          return;
        }
        if (body.status === "answering") {
          /* The approver tapped the right code and the server is
           * enrolling the device (enrol_approved runs off the loop):
           * in progress, nothing to anchor — the token comes next. */
          return;
        }
        if (body.status === "approved" && body.token) { collectApproval(body); return; }
        if (body.status === "refused") { endAsk("refused"); return; }
        if (body.status === "expired") { endAsk("expired"); return; }
        endAsk("gone");  /* cancelled, collected, anything else */
      }, function () {
        if (current === ask) current.polling = false;  /* network: bounded by the TTL + grace */
      });
    }

    function endAsk(status) {
      stopTimer();
      if (!ask) return;
      ask.status = status;
      ask.polling = false;
      render();
    }

    /* The approved poll hands the token over exactly once: same
     * persistence path as POST /pair (adoptToken), then the paired
     * state. The asker card leaves NOW — the device is paired already. */
    function collectApproval(body) {
      stopTimer();
      ask = null;
      var done = adoptToken(body);
      render();
      return done;
    }

    function cancelRequest() {
      var current = ask;
      if (!current) return Promise.resolve("none");
      stopTimer();
      ask = null;
      render();
      if (current.status !== "open") return Promise.resolve("closed");
      return request("/pair/request/" + encodeURIComponent(current.publicId), {
        method: "DELETE",
        headers: pollHeaders(current.pollSecret),
        cache: "no-store"
      }).then(function (resp) {
        return resp.ok ? "cancelled" : "cancel-failed";
      }, function () { return "cancel-failed"; });
    }

    /* Leaving the page while a request is open cancels it. keepalive
     * lets the DELETE outlive the page — a beacon could not carry the
     * header secret. Best effort: an offline close loses the request to
     * the server's own TTL. */
    function onPageHide() {
      var current = ask;
      if (!current || current.status !== "open") return;
      stopTimer();
      ask = null;
      render();
      request("/pair/request/" + encodeURIComponent(current.publicId), {
        method: "DELETE",
        headers: pollHeaders(current.pollSecret),
        keepalive: true,
        cache: "no-store"
      }).then(function () {}, function () {});
    }

    function copyApprovalLink() {
      var current = ask;
      if (!current || current.status !== "open") return Promise.resolve(false);
      var url = approvalUrl(current.publicId);
      var clip = clipboard || (global.navigator && global.navigator.clipboard) || null;
      var failText = function () {
        return tr("pair.ask_copy_fail",
          "No se pudo copiar: selecciona el enlace y cópialo a mano.");
      };
      if (!clip || typeof clip.writeText !== "function") {
        current.message = failText();
        render();
        return Promise.resolve(false);
      }
      return clip.writeText(url).then(function () {
        if (ask !== current) return true;
        current.copied = true;
        current.message = "";
        render();
        return true;
      }, function () {
        if (ask !== current) return false;
        current.copied = false;
        current.message = failText();
        render();
        return false;
      });
    }

    function closeAsk() {
      stopTimer();
      ask = null;
      render();
    }

    function askButton(className, key, fallback, fn) {
      var button = el("button", className, tr(key, fallback));
      button.setAttribute("type", "button");
      button.addEventListener("click", fn);
      return button;
    }

    function renderAsk() {
      var card_ = el("div", "pair-ask");
      card_.setAttribute("data-state", ask.status);
      if (ask.status === "busy") {
        card_.appendChild(el("div", "pair-status", tr("pair.ask_busy", "Solicitando…")));
        return card_;
      }
      if (ask.status === "error") {
        card_.appendChild(el("div", "pair-error", ask.message));
        card_.appendChild(askButton("pair-ask-close", "pair.ask_close", "Cerrar", closeAsk));
        return card_;
      }
      if (ask.status !== "open") {
        var texts = {
          refused: tr("pair.ask_refused", "El otro dispositivo no dejó entrar a este."),
          expired: tr("pair.ask_expired",
            "El código caducó. Pide otro si sigues necesitando emparejar."),
          gone: tr("pair.ask_gone", "Esta solicitud ya no existe.")
        };
        card_.appendChild(el("div", "pair-error", texts[ask.status] || texts.gone));
        card_.appendChild(askButton("pair-ask-close", "pair.ask_close", "Cerrar", closeAsk));
        return card_;
      }
      card_.appendChild(el("div", "pair-hint", tr("pair.ask_hint",
        "Abre esta dirección en un dispositivo que ya esté emparejado. En él " +
        "verás tres códigos: toca el que coincide con el de aquí.")));
      var url = el("input", "pair-ask-url");
      url.setAttribute("type", "text");
      url.setAttribute("readonly", "");
      url.setAttribute("aria-label", tr("pair.ask_link_label", "Enlace de aprobación"));
      url.value = approvalUrl(ask.publicId);
      card_.appendChild(url);
      var actions = el("div", "pair-ask-actions");
      actions.appendChild(askButton("pair-ask-copy", "pair.ask_copy", "Copiar enlace", copyApprovalLink));
      if (ask.message) {
        actions.appendChild(el("span", "pair-ask-note", ask.message));
      } else if (ask.copied) {
        actions.appendChild(el("span", "pair-ask-note", tr("pair.ask_copied", "Enlace copiado")));
      }
      card_.appendChild(actions);
      card_.appendChild(el("div", "pair-ask-code-label", tr("pair.ask_code_label",
        "Código que verás en el otro dispositivo")));
      card_.appendChild(el("div", "pair-ask-code", ask.code));
      card_.appendChild(makeTimerNode((ask.deadlineAt - now()) / 1000));
      card_.appendChild(askButton("pair-ask-cancel", "pair.ask_cancel", "Cancelar", cancelRequest));
      return card_;
    }

    /* ---- P132-58 S1-S7: the approver (this paired device judges ?r=<id>) ---- */

    function readApproveLink() {
      if (!loc || typeof loc.search !== "string") return null;
      var match = loc.search.match(/[?&]r=([^&]+)/);
      if (!match) return null;
      var id;
      try { id = decodeURIComponent(match[1]); } catch (err) { return null; }
      return PUBLIC_ID_SHAPE.test(id) ? id : null;
    }

    /* ---- P132-59: the QR pairing deep link (?pair=<code>) ---- */

    function readPairCode() {
      if (!loc || typeof loc.search !== "string") return null;
      var match = loc.search.match(/[?&]pair=([^&]*)/);
      if (!match) return null;
      var code;
      try { code = decodeURIComponent(match[1]); } catch (err) { return null; }
      return PAIR_CODE_SHAPE.test(code) ? code : null;
    }

    /* Runs after every settled /devices answer. Nothing to do without a
     * code in hand; a paired device has no claim form to pre-fill (the
     * link is silently dropped — nothing it could do); an unpaired one
     * gets Ajustes opened on the pairing card with the caret in the
     * pre-filled code input. The URL was already cleaned at boot. */
    function consumePairCode() {
      if (pairLinkRevealed || !pairLinkCode) return;
      pairLinkRevealed = true;
      if (state.current) {
        pairLinkCode = null;
        return;
      }
      openSettings();
      revealPairingForm();
    }

    /* Runs after every settled /devices answer. Without a link it is a
     * no-op — the whole approver flow costs a normal load nothing. */
    function consumeApproveLink() {
      if (!approveLinkId) return;
      /* Paired meanwhile (the claim form on this very card): the link
       * the device could not answer before is live again. */
      if (approve && approve.status === "not-paired" && state.current) {
        approve = null;
        approveLinkHandled = false;
      }
      if (approveLinkHandled) return;
      approveLinkHandled = true;
      if (!state.current) {
        approve = { id: approveLinkId, status: "not-paired", label: "" };
        openSettings();
        render();
        revealCard();
        return;
      }
      loadApproveView();
    }

    function approveLinkUnavailable() {
      if (!approveLinkId || approveLinkHandled) return;
      approveLinkHandled = true;
      approve = { id: approveLinkId, status: "error", label: "" };
      openSettings();
      render();
    }

    function loadApproveView() {
      approve = { id: approveLinkId, status: "loading", label: (approve && approve.label) || "" };
      openSettings();
      render();
      return request("/pair/approve/" + encodeURIComponent(approveLinkId), {
        headers: authHeaders(),
        cache: "no-store"
      }).then(readJson).then(function (outcome) {
        applyApproveView(outcome.resp, outcome.body);
      }, function () {
        finishApprove("error");
      });
    }

    function applyApproveView(resp, body) {
      if (resp.status === 404) return finishApprove("gone");
      if (resp.status === 403) return finishApprove("forbidden");
      if (!resp.ok) return finishApprove("error");
      var isOpen = body.status === "pending" && Array.isArray(body.choices) &&
        body.choices.length === 3;
      if (!isOpen) {
        return finishApprove(
          body.status === "approved" || body.status === "collected" || body.status === "answering"
            ? "answered" : "gone");
      }
      var askerText = typeof body.asker === "string" ? body.asker : "";
      approve = {
        id: approveLinkId,
        status: "open",
        asker: askerText,
        networkClass: typeof body.network_class === "string" ? body.network_class : "unknown",
        caution: body.caution === true,
        claim: typeof body.claim === "string" ? body.claim : "unknown",
        choices: body.choices.map(String),
        deadlineAt: now() + (Number(body.expires_in_s) || 0) * 1000,
        label: approve && approve.label ? approve.label : defaultLabel(askerText),
        nameError: "",
        busy: false,
        controls: []
      };
      if (approve.deadlineAt <= now()) return finishApprove("gone");
      render();
      revealCard();
      startTimer(approveTick);
    }

    /* A sensible default name: the asker's family — but only in the
     * server's own fixed "Browser on OS" shape, never arbitrary text. */
    function defaultLabel(askerText) {
      return ASKER_FAMILY.test(askerText) ? askerText
        : tr("pair.approve_name_default", "Dispositivo nuevo");
    }

    function routeWord(networkClass) {
      var known = /^(loopback|tailnet|lan|internet|unknown)$/.test(networkClass)
        ? networkClass : "unknown";
      return tr("pair.approve_route." + known, ROUTE_WORDS[known]);
    }

    function claimWord(claim) {
      return tr("pair.approve_claim." + claim, CLAIM_WORDS[claim] || claim);
    }

    function approveTick() {
      if (!approve || approve.status !== "open") { stopTimer(); return; }
      var remaining = (approve.deadlineAt - now()) / 1000;
      if (remaining <= 0) { finishApprove("gone"); return; }
      paintTimer(remaining);
    }

    function answerApprove(code) {
      if (!approve || approve.status !== "open" || approve.busy) return Promise.resolve(false);
      var label = String(approve.label || "").trim();
      if (!label || label.length > LABEL_MAX) {
        approve.nameError = tr("pair.approve_name_bad", "Usa de 1 a 48 caracteres.");
        render();
        return Promise.resolve(false);
      }
      return submitAnswer({ decision: "approve", code: String(code), label: label });
    }

    function denyApprove() {
      if (!approve || approve.status !== "open" || approve.busy) return Promise.resolve(false);
      return submitAnswer({ decision: "deny" });
    }

    function setApproveControlsDisabled(flag) {
      (approve && approve.controls || []).forEach(function (button) {
        button.disabled = flag;
      });
    }

    /* The single answer slot: one POST, then the server's verdict is
     * final (wrong-code and deny kill the request for good). */
    function submitAnswer(payload) {
      var current = approve;
      current.busy = true;
      current.nameError = "";
      setApproveControlsDisabled(true);
      return request("/pair/approve/" + encodeURIComponent(current.id), {
        method: "POST",
        headers: authHeaders({ "content-type": "application/json" }),
        body: JSON.stringify(payload),
        cache: "no-store"
      }).then(readJson).then(function (outcome) {
        if (approve !== current) return false;
        var resp = outcome.resp;
        var body = outcome.body;
        current.busy = false;
        if (resp.ok && body.status === "approved") {
          current.label = typeof body.label === "string" ? body.label : current.label;
          finishApprove("approved");
          return true;
        }
        if (resp.ok && body.status === "refused") { finishApprove("declined"); return true; }
        if (resp.status === 404) { finishApprove("gone"); return false; }
        if (resp.status === 409) {
          if (body.error === "wrong-code") { finishApprove("wrong-code"); return false; }
          if (body.error === "expired") { finishApprove("gone"); return false; }
          if (body.error === "answered") { finishApprove("answered"); return false; }
          if (body.error === "approver-expired") { finishApprove("forbidden"); return false; }
          if (body.error === "duplicate-label") {
            /* The server put the request back to pending: the challenge
             * stays open, only the name has to change. */
            current.nameError = tr("pair.approve_duplicate_label",
              "Ese nombre ya está en uso — elige otro.");
            render();
            return false;
          }
        }
        if (resp.status === 403) { finishApprove("forbidden"); return false; }
        /* Network, 5xx or an unknown shape: nothing was claimed here,
         * but the truth lives on the server — say the send failed and
         * let Retry re-read the view instead of guessing. */
        finishApprove("error");
        return false;
      }, function () {
        if (approve !== current) return false;
        current.busy = false;
        finishApprove("error");
        return false;
      });
    }

    function finishApprove(status) {
      stopTimer();
      if (!approve) return;
      approve.status = status;
      approve.busy = false;
      approve.controls = [];
      if (APPROVE_TERMINAL[status]) stripApproveLink();
      render();
    }

    /* Drops ?r= and keeps every other parameter: a reload must not
     * re-open a request that is already answered. */
    /* Removes ONE query key from the address bar via replaceState —
     * every other parameter (in order) and the hash fragment stay. The
     * `r` approver link (P132-58) and the `pair` deep link (P132-59)
     * share this; each names the key it owns. Best effort by
     * construction: no history, no write. */
    function stripQueryKey(key) {
      if (!history_ || typeof history_.replaceState !== "function" || !loc) return;
      var kept = [];
      if (typeof loc.search === "string" && loc.search.length > 1) {
        kept = loc.search.substring(1).split("&").filter(function (part) {
          return part !== "" && part.split("=")[0] !== key;
        });
      }
      var search = kept.length ? "?" + kept.join("&") : "";
      var url = (loc.pathname || "/") + search + (loc.hash || "");
      try { history_.replaceState(history_.state, "", url); } catch (err) { /* offline origin */ }
    }

    function stripApproveLink() {
      stripQueryKey("r");
    }

    function retryApprove() {
      if (!approveLinkId) return Promise.resolve();
      approveLinkHandled = false;
      approve = null;
      return refresh();
    }

    function dismissApprove() {
      stopTimer();
      approve = null;
      render();
    }

    function renderApprove() {
      var card_ = el("div", "pair-approve");
      card_.setAttribute("data-state", approve.status);
      var controls = [];
      approve.controls = controls;
      function action(className, text, fn) {
        var button = el("button", className, text);
        button.setAttribute("type", "button");
        button.addEventListener("click", fn);
        controls.push(button);
        return button;
      }
      function done() {
        return action("pair-approve-done", tr("pair.approve_done", "Listo"), dismissApprove);
      }
      function resultLine(key, fallback, tone) {
        var line = el("div", "pair-approve-result" + (tone ? " " + tone : ""),
          tr(key, fallback).replace("{label}", approve.label || ""));
        line.setAttribute("role", "status");
        return line;
      }
      switch (approve.status) {
        case "loading":
          card_.appendChild(el("div", "pair-status",
            tr("pair.approve_loading", "Cargando la solicitud…")));
          break;
        case "open":
          card_.appendChild(renderChallenge(action));
          break;
        case "approved":
          card_.appendChild(resultLine("pair.approve_approved",
            "«{label}» ya puede usar Brain.", "pair-approve-result-ok"));
          card_.appendChild(done());
          break;
        case "wrong-code":
          card_.appendChild(resultLine("pair.approve_wrong_code",
            "Código incorrecto: ese código no coincide. La solicitud quedó " +
            "anulada; empieza de nuevo en el otro dispositivo.", "pair-approve-result-bad"));
          card_.appendChild(done());
          break;
        case "declined":
          card_.appendChild(resultLine("pair.approve_declined",
            "Listo. Ese dispositivo no entró.", "pair-approve-result-ok"));
          card_.appendChild(done());
          break;
        case "gone":
          card_.appendChild(resultLine("pair.approve_gone",
            "Esta solicitud terminó (caducó o ya no existe). Empieza de " +
            "nuevo en el otro dispositivo.", ""));
          card_.appendChild(done());
          break;
        case "answered":
          card_.appendChild(resultLine("pair.approve_answered",
            "Esta solicitud ya fue respondida.", ""));
          card_.appendChild(done());
          break;
        case "forbidden":
          card_.appendChild(resultLine("pair.approve_forbidden",
            "Este dispositivo no puede dejar entrar a otros (no está " +
            "emparejado o su acceso caducó).", "pair-approve-result-bad"));
          break;
        case "error":
          card_.appendChild(resultLine("pair.approve_error",
            "No se pudo conectar con Brain. Inténtalo de nuevo.", ""));
          card_.appendChild(action("pair-approve-retry",
            tr("pair.approve_retry", "Inténtalo de nuevo"), retryApprove));
          break;
        default:  /* not-paired renders as a hint above; nothing else */
          break;
      }
      return card_;
    }

    function renderChallenge(action) {
      var open = el("div", "pair-approve-open");
      open.appendChild(el("div", "pair-approve-title",
        tr("pair.approve_title", "¿Dar acceso a este dispositivo?")));
      open.appendChild(el("div", "pair-approve-asker",
        approve.asker || tr("pair.approve_asker_unknown", "Un navegador que Brain no reconoce")));
      open.appendChild(el("div", "pair-approve-route",
        tr("pair.approve_route", "Pide desde {where}.")
          .replace("{where}", routeWord(approve.networkClass))));
      if (approve.claim && approve.claim !== "unknown") {
        open.appendChild(el("div", "pair-approve-claim",
          tr("pair.approve_claim",
            "La puerta de entrada dice que vino de {where}. Brain no puede comprobarlo.")
            .replace("{where}", claimWord(approve.claim))));
      }
      if (approve.caution) {
        var banner = el("div", "pair-approve-caution",
          tr("pair.approve_caution", "⚠ Esta solicitud puede venir de fuera de tu propia red."));
        banner.setAttribute("role", "alert");
        open.appendChild(banner);
      }
      open.appendChild(makeTimerNode((approve.deadlineAt - now()) / 1000));
      var nameLabel = el("label", "pair-approve-name-label",
        tr("pair.approve_name_label", "Nombre del dispositivo nuevo"));
      var input = el("input", "pair-approve-label");
      input.setAttribute("type", "text");
      input.setAttribute("maxlength", String(LABEL_MAX));
      input.setAttribute("autocomplete", "off");
      input.value = approve.label;
      var errorNode = null;
      input.addEventListener("input", function () {
        if (!approve) return;
        approve.label = input.value;
        if (approve.nameError) {
          approve.nameError = "";
          if (errorNode) errorNode.textContent = "";
        }
      });
      nameLabel.appendChild(input);
      open.appendChild(nameLabel);
      if (approve.nameError) {
        errorNode = el("div", "pair-approve-name-error pair-error", approve.nameError);
        open.appendChild(errorNode);
      }
      open.appendChild(el("div", "pair-approve-pick",
        tr("pair.approve_pick", "Toca el código que aparece en la otra pantalla.")));
      open.appendChild(el("div", "pair-approve-note",
        tr("pair.approve_only_yours", "Solo si empezaste esto en una pantalla que tienes delante.")));
      var group = el("div", "pair-approve-choices");
      group.setAttribute("role", "group");
      group.setAttribute("aria-label", tr("pair.approve_codes_aria", "Códigos"));
      approve.choices.forEach(function (code) {
        group.appendChild(action("pair-approve-choice", code, function () {
          answerApprove(code);
        }));
      });
      open.appendChild(group);
      open.appendChild(action("pair-approve-deny",
        tr("pair.approve_deny", "No es mi dispositivo"), denyApprove));
      if (approve.busy) {
        approve.controls.forEach(function (button) { button.disabled = true; });
      }
      return open;
    }

    /* Leaving the page cancels an open request (S9 "cancel/close"). */
    if (win && typeof win.addEventListener === "function") {
      try { win.addEventListener("pagehide", onPageHide); } catch (err) { /* no lifecycle events */ }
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
      render: render,
      /* P132-58: the 1-of-3 pair-request / pair-approve flow. */
      startRequest: startRequest,
      cancelRequest: cancelRequest,
      copyApprovalLink: copyApprovalLink,
      answerApprove: answerApprove,
      denyApprove: denyApprove,
      retryApprove: retryApprove
    };
  }

  var api = {
    createPairingUI: createPairingUI,
    TOKEN_KEY: TOKEN_KEY,
    NOT_PAIRED_DETAIL: NOT_PAIRED_DETAIL,
    EXPIRED_DETAIL: EXPIRED_DETAIL,
    REVOKED_DETAIL: REVOKED_DETAIL,
    PURGE_KEY: PURGE_KEY,
    CACHE_PREFIX: CACHE_PREFIX,
    PAIR_POLL_HEADER: PAIR_POLL_HEADER
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.Pairing = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
