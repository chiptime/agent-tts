/* Confirmation card (PN-06) — the product's own destructive-send guard.
 *
 * Replaces the three native `window.confirm` calls of the composer, the
 * free-text dialog answer and the new-task launch. The audit finding
 * that motivated it: a browser with suppressed dialogs answers every
 * confirm() false, so the destructive send died silently — no card, no
 * toast, nothing said. The own card cannot be eaten that way.
 *
 * Fail-closed contract (read this as a safety guard):
 * - Nothing is sent unless the operator taps the card's confirm action.
 *   The flow resolves EXACTLY ONCE: after the first tap the card is
 *   closed and every further call is a no-op, so a double tap sends
 *   once.
 * - Cancel tap, backdrop tap, Escape, a second request, or any error
 *   while painting leave the guard closed: nothing is sent, and the
 *   status line says that nothing was sent.
 * - There is NO confirm on Enter: the only key handled is Escape, and
 *   it cancels. No auto-confirm, no timer.
 * - Malformed requests (no onConfirm callback) are refused.
 *
 * The arm-then-tap idiom (dock.js header): the destructive action is
 * armed first, the confirm tap is the second, deliberate one. Here the
 * ARM is the original send tap that opened the card — the card's
 * confirm button renders in the dock's armed palette from the start,
 * and the tap on it is the deliberate second one.
 *
 * The text and the matched rule are painted with createElement plus
 * textContent only — a label or user text is never markup.
 *
 * Dual environment: browser global (window.ConfirmCard) and CommonJS
 * for node --test.
 */
(function (global) {
  "use strict";

  function createConfirmCard(options) {
    options = options || {};
    var doc = options.doc;
    var host = options.host;
    var t = options.t || function (key) { return key; };
    var notify = options.notify || function () {};

    /* No document or mount point: no card can ever be shown, so the
     * guard must stay closed — request() refuses below. */
    if (!doc || !host || typeof doc.createElement !== "function") return null;

    var pending = null;   // { id, onConfirm, onCancel, status }
    var overlay = null;   // the painted surface while a confirm is live

    function unbindKeys() {
      if (keyHandler && doc.removeEventListener) {
        doc.removeEventListener("keydown", keyHandler);
      }
      keyHandler = null;
    }

    var keyHandler = null;

    function close() {
      unbindKeys();
      if (overlay) overlay.remove();
      overlay = null;
    }

    /* The ONLY paths into the caller's callbacks. Both consume the
     * pending record first: a second tap (any tap) finds nothing. */
    function fire(kind) {
      if (!pending) return false;
      var current = pending;
      pending = null;
      close();
      if (kind === "confirm") {
        current.onConfirm();
      } else {
        if (typeof current.onCancel === "function") current.onCancel();
        (current.status || notify)(t("confirm.not_sent"));
      }
      return true;
    }

    function onKeydown(event) {
      if (event && event.key === "Escape") fire("cancel");
      /* Deliberately no other key: Enter NEVER confirms (S1). */
    }

    function paint(opts) {
      var match = typeof opts.match === "string" ? opts.match : "";
      var text = typeof opts.text === "string" ? opts.text : "";

      overlay = doc.createElement("div");
      overlay.className = "confirm-overlay";
      overlay.addEventListener("click", function (event) {
        if (event && event.target === overlay) fire("cancel");  // backdrop tap dismisses
      });

      var card = doc.createElement("div");
      card.id = "confirm-card";
      card.className = "confirm-card";
      card.setAttribute("role", "alertdialog");
      card.setAttribute("aria-modal", "true");

      var title = doc.createElement("div");
      title.className = "cf-title";
      title.textContent = t("confirm.title");
      card.appendChild(title);

      var reason = doc.createElement("div");
      reason.className = "cf-reason";
      reason.textContent = t("confirm.matched", { match: match });
      card.appendChild(reason);

      var body = doc.createElement("div");
      body.className = "cf-text";
      body.textContent = text;
      card.appendChild(body);

      var actions = doc.createElement("div");
      actions.className = "cf-actions";

      var send = doc.createElement("button");
      send.type = "button";
      send.className = "cf-btn cf-send";  // the dock's ARMED palette: deliberate second tap
      send.textContent = t("approval.send");
      send.addEventListener("click", function () { fire("confirm"); });
      actions.appendChild(send);

      var cancel = doc.createElement("button");
      cancel.type = "button";
      cancel.className = "cf-btn cf-cancel";
      cancel.textContent = t("approval.cancel");
      cancel.addEventListener("click", function () { fire("cancel"); });
      actions.appendChild(cancel);

      card.appendChild(actions);
      overlay.appendChild(card);
      host.appendChild(overlay);
    }

    return {
      /* Opens the card for one pending destructive action. Returns
       * false (and sends nothing) when the request is malformed or the
       * paint fails — the caller treats false as NOT confirmed. */
      request: function (opts) {
        if (!opts || typeof opts.onConfirm !== "function") return false;
        if (pending) fire("cancel");  // one pending confirmation at a time
        try {
          paint(opts);
        } catch (err) {
          close();
          if (typeof opts.onCancel === "function") opts.onCancel();
          (opts.status || notify)(t("confirm.not_sent"));
          return false;
        }
        pending = {
          id: typeof opts.id === "string" ? opts.id : "",
          onConfirm: opts.onConfirm,
          onCancel: opts.onCancel,
          status: opts.status,
        };
        keyHandler = onKeydown;
        if (doc.addEventListener) doc.addEventListener("keydown", keyHandler);
        return true;
      },

      /* The card's own action taps (exposed for tests and for callers
       * that drive the card programmatically — both fail closed). */
      confirmTap: function () { return fire("confirm"); },
      cancelTap: function () { return fire("cancel"); },

      /* Fail-closed hook for "a change underneath": the caller cancels
       * a stale pending confirmation (pane switched, dialog replaced,
       * sheet closed). Cancels only when the pending id starts with the
       * given prefix; without an argument it cancels whatever is
       * pending. Never fires a confirm. */
      closePendingWhere: function (prefix) {
        if (!pending) return false;
        if (prefix != null && String(pending.id).indexOf(prefix) !== 0) {
          return false;
        }
        return fire("cancel");
      },

      /* The pending card's id ("" when none or id-less). Callers use it
       * to scope their underneath-change hooks. */
      pendingId: function () { return pending ? pending.id : ""; },
      active: function () { return !!pending; },
    };
  }

  var api = { createConfirmCard: createConfirmCard };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.ConfirmCard = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
