/* ComposerExpanded (P132-13) — the fullscreen composer layer.
 *
 * The composer's `<textarea rows="1">` grows inline up to ~6 lines
 * (app.js). For a longer prompt the ⤢ trigger opens this layer: fixed,
 * `inset-inline: 0`, `100dvh` tall with the safe-area padding, one 760px
 * column from 768px (index.html). Inside it the text is uncapped.
 *
 * ONE DRAFT NODE. The layer owns no box of its own: `open()` moves the
 * composer's own textarea under document.body (into `#composer-expanded-slot`)
 * and `close()` puts it back exactly where it stood. There is no second
 * value to sync, so every existing seam keeps working unchanged while the
 * layer is open — attachments.js inserts its markers at the caret of the
 * same element, the «/» palette listens on it, ComposerDraft.append writes
 * it and the destructive guard reads it at send time. Collapsing leaves the
 * identical text inline, by construction.
 *
 * Close paths (S3): Escape, the Collapse button, Send, or a pane change
 * (app.js calls `close("pane")`). NEVER a tap outside: the layer registers
 * no pointer/click dismiss at all. Sending is not this module's job — the
 * Send button collapses first and then runs the injected `send()`, which is
 * app.js's verified `sendComposerReply(false)` path (destructive guard
 * included). The keyboard lives in app.js too (Enter is a newline here,
 * Ctrl/Cmd+Enter sends), next to the palette's own handler.
 *
 * Nothing here parses HTML, fetches or writes the draft's value.
 */
(function (global) {
  "use strict";

  /* deps: doc, overlay, slot, input, home, homeBefore, expandBtn,
   * collapseBtn, sendBtn, send(), onToggle(open, reason). Elements are
   * looked up by the caller (app.js) — this module never queries the DOM,
   * so a missing layer degrades to "no expand" instead of a broken boot. */
  function create(deps) {
    var d = deps || {};
    var overlay = d.overlay;
    var slot = d.slot;
    var input = d.input;
    var home = d.home;
    var homeBefore = d.homeBefore || null;
    if (!overlay || !slot || !input || !home) return null;

    var open = false;

    function isOpen() {
      return open;
    }

    function focusInput() {
      try { input.focus({ preventScroll: true }); }
      catch (err) {
        try { input.focus(); } catch (err2) { /* detached */ }
      }
    }

    function openLayer() {
      if (open) return false;
      open = true;
      /* The node leaves the form: #pane-reply loses :focus-within, so the
       * floating strip (🕘 📷 ⤢) hides with it — nothing of the inline row
       * shows under the layer anyway. */
      if (input.parentNode !== slot) slot.appendChild(input);
      overlay.classList.remove("hidden");
      if (d.expandBtn) d.expandBtn.setAttribute("aria-expanded", "true");
      focusInput();
      if (typeof d.onToggle === "function") d.onToggle(true, "expand");
      return true;
    }

    function closeLayer(reason) {
      if (!open) return false;
      open = false;
      /* Hide first, then move: the node never flashes in two places. */
      overlay.classList.add("hidden");
      if (input.parentNode !== home) {
        if (homeBefore && homeBefore.parentNode === home) home.insertBefore(input, homeBefore);
        else home.appendChild(input);
      }
      if (d.expandBtn) d.expandBtn.setAttribute("aria-expanded", "false");
      if (typeof d.onToggle === "function") d.onToggle(false, reason || "collapse");
      /* A pane change may have hidden or retargeted the composer: it must
       * not steal the focus back. Every other close returns it to the
       * draft, exactly where the operator was typing. */
      if (reason !== "pane") focusInput();
      return true;
    }

    function send() {
      closeLayer("send");
      if (typeof d.send === "function") d.send();
    }

    overlay.addEventListener("keydown", function (event) {
      if (!open || event.key !== "Escape" || event.defaultPrevented) return;
      /* The «/» palette, when open, handles Escape on the textarea first
       * (defaultPrevented): that closes the palette alone; the next Escape
       * collapses the layer. Propagation stops here so the shared Escape
       * handlers (sheets, zen, fullscreen) do not also fire. app.js's own
       * document handler covers the focus-outside case (a desktop tap next
       * to the column) with the same close. */
      event.preventDefault();
      event.stopPropagation();
      closeLayer("escape");
    });

    /* A press on the layer's chrome (the bar, the actions row, a button)
     * must not pull the focus out of the draft: Escape rides the focused
     * textarea and the caret stays where the operator left it. Only the
     * focus side effect of mousedown is cancelled — the buttons' clicks
     * still fire — and the textarea itself is left alone (caret, select). */
    overlay.addEventListener("mousedown", function (event) {
      if (open && event.target !== input) event.preventDefault();
    });

    if (d.expandBtn) d.expandBtn.addEventListener("click", function () { openLayer(); });
    if (d.collapseBtn) d.collapseBtn.addEventListener("click", function () { closeLayer("collapse"); });
    if (d.sendBtn) d.sendBtn.addEventListener("click", function () { send(); });

    return {
      open: openLayer,
      close: closeLayer,
      isOpen: isOpen,
      send: send,
    };
  }

  var api = { create: create };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.ComposerExpanded = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
