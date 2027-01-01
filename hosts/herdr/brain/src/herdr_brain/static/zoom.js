/* OutputZoom (P132-45) — Collie's read-only terminal zoom overlay as a
 * vanilla PWA module. A >= 44px button in .terminal-toolbar opens a
 * full-screen dialog over the live mirror. Its viewport pans natively
 * (touch-action: pan-x pan-y, overscroll-behavior: contain) while a
 * two-finger pinch or a double-tap scales a white-space: pre box by
 * transform: scale(k) around the gesture point. A wrapper sized to
 * natural * scale gives the browser its scroll bounds, so the text never
 * reflows under the fingers.
 *
 * Two halves: ZoomMath (pure, pinned by tests/js/output-zoom.test.js) and
 * createOutputZoom(deps), the DOM controller. The controller owns no
 * transport: the caller injects `paint(target, runs)` — the mirror's own
 * safe run painter — and hands it the runs through open() / paint(). This
 * module never requests anything, never parses HTML and never sends a
 * key: the overlay is strictly read-only. Every dependency is injected;
 * it never reaches into app.js or cockpit.js locals. */

(function (global) {
  "use strict";

  var MIN_SCALE = 0.5;
  var MAX_SCALE = 4.0;
  var STEP = 0.25;
  var TOGGLE_SCALE = 2.5;
  var DOUBLE_TAP_MS = 300;
  var DOUBLE_TAP_PX = 30;
  /* A tap: one finger, held briefly, that did not travel. */
  var TAP_MOVE_PX = 10;
  var TAP_HOLD_MS = 400;
  /* Within this distance of the end the view counts as "on the tail". */
  var TAIL_PX = 50;

  /* ---------------- pure zoom math ------------------------------------- */

  function clampScale(scale) {
    if (typeof scale !== "number" || isNaN(scale)) return 1;
    if (scale === Infinity) return MAX_SCALE;
    if (scale === -Infinity) return MIN_SCALE;
    var k = Math.round(scale * 1000) / 1000;
    return Math.min(MAX_SCALE, Math.max(MIN_SCALE, k));
  }

  function pinchScale(startScale, startDistance, distance) {
    var base = clampScale(startScale);
    if (!(startDistance > 0) || typeof distance !== "number" || !isFinite(distance)) return base;
    return clampScale(base * (distance / startDistance));
  }

  function stepScale(scale, direction) {
    var sign = direction > 0 ? 1 : direction < 0 ? -1 : 0;
    return clampScale(clampScale(scale) + sign * STEP);
  }

  /* Double-tap: 1x goes to 2.5x, every other scale comes back to 1x. */
  function toggleScale(scale) {
    return Math.abs(clampScale(scale) - 1) < 0.001 ? TOGGLE_SCALE : 1;
  }

  function formatPercent(scale) {
    return Math.round(clampScale(scale) * 100) + "%";
  }

  /* A client point as an offset inside a viewport rect, kept inside it. */
  function anchorOffset(rect, clientX, clientY) {
    return {
      x: Math.min(rect.width, Math.max(0, clientX - rect.left)),
      y: Math.min(rect.height, Math.max(0, clientY - rect.top))
    };
  }

  /* The scroll position that keeps the content point sitting at `offset`
   * in the viewport under that same offset once the extent grew by
   * `ratio`, clamped to the new scroll range. */
  function anchoredScroll(scroll, offset, ratio, nextExtent, viewportExtent) {
    var grown = (scroll + offset) * ratio - offset;
    return Math.min(Math.max(0, nextExtent - viewportExtent), Math.max(0, grown));
  }

  /* The wrapper behind a scaled box: natural * scale, never smaller
   * than the viewport (so a zoomed-out box still covers it). */
  function sizerExtent(natural, scale, viewportExtent) {
    return Math.max((natural || 0) * clampScale(scale), viewportExtent || 0);
  }

  function isDoubleTap(previous, tap) {
    if (!previous || !tap) return false;
    var dt = tap.time - previous.time;
    if (!(dt >= 0) || dt > DOUBLE_TAP_MS) return false;
    var dx = tap.x - previous.x;
    var dy = tap.y - previous.y;
    return dx * dx + dy * dy <= DOUBLE_TAP_PX * DOUBLE_TAP_PX;
  }

  /* ---------------- DOM controller -------------------------------------- */

  function createOutputZoom(deps) {
    var doc = (deps && deps.doc) || document;
    var win = (deps && deps.win) || window;
    var paintRuns = deps && deps.paint;  /* the mirror's safe run painter */
    var root = doc.getElementById("output-zoom");
    if (!root) return null;
    var viewport = doc.getElementById("terminal-zoom-viewport");
    var sizer = doc.getElementById("terminal-zoom-sizer");
    var box = doc.getElementById("terminal-zoom-box");
    var emptyEl = doc.getElementById("terminal-zoom-empty");
    var scaleEl = doc.getElementById("terminal-zoom-scale");
    var hist = win.history;
    var now = deps.now || function () {
      return win.performance && win.performance.now ? win.performance.now() : Date.now();
    };

    var opened = false;
    var scale = 1;
    var firstPaint = true;
    var pendingRuns = [];
    var pinch = null;        /* { distance, scale } at the second finger down */
    var multiTouch = false;  /* this touch sequence had two fingers: no tap */
    var tapStart = null;     /* where and when the single finger went down */
    var lastTap = null;      /* the last completed tap, for the double-tap */
    var savedFocus = null;

    function naturalSize() {
      var rect = box.getBoundingClientRect();
      return { w: rect.width / scale, h: rect.height / scale };
    }

    function fit() {
      var natural = naturalSize();
      sizer.style.width = sizerExtent(natural.w, scale, viewport.clientWidth) + "px";
      sizer.style.height = sizerExtent(natural.h, scale, viewport.clientHeight) + "px";
    }

    function atBottom() {
      return viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < TAIL_PX;
    }

    function stickToTail() {
      viewport.scrollTop = viewport.scrollHeight;
    }

    function viewportRect() {
      return viewport.getBoundingClientRect();
    }

    function centerAnchor() {
      return { x: viewport.clientWidth / 2, y: viewport.clientHeight / 2 };
    }

    /* Scales around `anchor` (a viewport-relative offset, or null to keep
     * the top-left). A view that sat on the tail stays on the tail — the
     * same rule refreshMirror applies to #mirror-screen — so zooming in
     * with the newest lines in view never scrolls them away. */
    function apply(nextScale, anchor) {
      var wasAtBottom = atBottom();
      var natural = naturalSize();
      var ratio = clampScale(nextScale) / scale;
      scale = clampScale(nextScale);
      var extentW = sizerExtent(natural.w, scale, viewport.clientWidth);
      var extentH = sizerExtent(natural.h, scale, viewport.clientHeight);
      sizer.style.width = extentW + "px";
      sizer.style.height = extentH + "px";
      box.style.transform = "scale(" + scale + ")";
      if (scaleEl) scaleEl.textContent = formatPercent(scale);
      if (anchor && ratio !== 1) {
        viewport.scrollLeft = anchoredScroll(viewport.scrollLeft, anchor.x, ratio, extentW, viewport.clientWidth);
        viewport.scrollTop = anchoredScroll(viewport.scrollTop, anchor.y, ratio, extentH, viewport.clientHeight);
      }
      if (wasAtBottom) stickToTail();
    }

    /* The injected safe painter replaces the box content (spans built
     * with createElement + textContent — never markup). */
    function render() {
      var wasAtBottom = atBottom();
      if (typeof paintRuns === "function") paintRuns(box, pendingRuns);
      else box.textContent = "";
      if (emptyEl) emptyEl.classList.toggle("hidden", pendingRuns.length > 0);
      fit();
      if (wasAtBottom || firstPaint) stickToTail();
      firstPaint = false;
    }

    function paint(runs) {
      pendingRuns = Array.isArray(runs) ? runs : [];
      if (opened) render();  /* a hidden overlay paints on open, not per poll beat */
    }

    function focusables() {
      var nodes = root.querySelectorAll("button:not([disabled]), [tabindex]");
      return Array.prototype.filter.call(nodes, function (node) {
        return !node.classList.contains("hidden");
      });
    }

    function focusNode(node) {
      if (!node) return;
      try { node.focus({ preventScroll: true }); } catch (err) { node.focus(); }
    }

    function trapTab(event) {
      var list = focusables();
      if (!list.length) return;
      var active = doc.activeElement;
      var first = list[0];
      var last = list[list.length - 1];
      var outside = !root.contains(active) || active === root;
      if (outside || (event.shiftKey ? active === first : active === last)) {
        event.preventDefault();
        event.stopPropagation();
        focusNode(event.shiftKey && !outside ? last : first);
      }
    }

    function onKeydown(event) {
      if (!opened || event.isComposing) return;
      if (event.key === "Tab") { trapTab(event); return; }
      /* Ctrl / Meta / Alt chords are the browser's own zoom and shortcuts. */
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      var key = event.key;
      var next = null;
      if (key === "+" || key === "=") next = stepScale(scale, 1);
      else if (key === "-" || key === "_") next = stepScale(scale, -1);
      else if (key === "0") next = 1;
      else if (key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        close();
        return;
      }
      if (next === null) return;
      event.preventDefault();
      event.stopPropagation();
      apply(next, centerAnchor());
    }

    function midpoint(touches) {
      var a = touches[0];
      var b = touches[1];
      var dx = a.clientX - b.clientX;
      var dy = a.clientY - b.clientY;
      return {
        x: (a.clientX + b.clientX) / 2,
        y: (a.clientY + b.clientY) / 2,
        d: Math.sqrt(dx * dx + dy * dy)
      };
    }

    function onTouchStart(event) {
      if (event.touches.length >= 2) {
        multiTouch = true;
        lastTap = null;
        var m = midpoint(event.touches);
        pinch = { distance: m.d, scale: scale };
        event.preventDefault();
      } else if (event.touches.length === 1 && !multiTouch) {
        var touch = event.touches[0];
        tapStart = { x: touch.clientX, y: touch.clientY, time: now() };
      }
    }

    function onTouchMove(event) {
      if (!pinch || event.touches.length < 2) return;  /* one finger: native pan */
      event.preventDefault();
      var m = midpoint(event.touches);
      apply(pinchScale(pinch.scale, pinch.distance, m.d), anchorOffset(viewportRect(), m.x, m.y));
    }

    function registerTap(touch) {
      var moved = Math.abs(touch.clientX - tapStart.x) + Math.abs(touch.clientY - tapStart.y);
      var tap = { x: touch.clientX, y: touch.clientY, time: now() };
      var wasTap = moved <= TAP_MOVE_PX && tap.time - tapStart.time <= TAP_HOLD_MS;
      tapStart = null;
      if (!wasTap) { lastTap = null; return; }
      if (isDoubleTap(lastTap, tap)) {
        lastTap = null;
        apply(toggleScale(scale), anchorOffset(viewportRect(), tap.x, tap.y));
      } else {
        lastTap = tap;
      }
    }

    function onTouchEnd(event) {
      if (pinch && event.touches.length < 2) {
        pinch = null;
        event.preventDefault();
      }
      if (event.touches.length === 0) {
        if (!multiTouch && tapStart && event.changedTouches.length) registerTap(event.changedTouches[0]);
        multiTouch = false;
        tapStart = null;
      }
    }

    function onPopState() {
      /* Back already popped our entry: just hide, never call back() again. */
      if (opened && !(hist && hist.state && hist.state.outputZoom)) closeFromHistory();
    }

    function hide() {
      opened = false;
      root.classList.add("hidden");
      win.removeEventListener("popstate", onPopState);
      win.removeEventListener("resize", fit);
      doc.removeEventListener("keydown", onKeydown, true);
      pinch = null;
      multiTouch = false;
      tapStart = null;
      lastTap = null;
      focusNode(savedFocus);
      savedFocus = null;
    }

    function open(runs) {
      if (opened) return;
      if (arguments.length) pendingRuns = Array.isArray(runs) ? runs : [];
      opened = true;
      savedFocus = doc.activeElement;
      firstPaint = true;
      scale = 1;
      box.style.transform = "scale(1)";
      if (scaleEl) scaleEl.textContent = "100%";
      root.classList.remove("hidden");
      render();
      /* Our own history entry, so the phone's Back closes the overlay.
       * An entry left over by a reload is reused rather than stacked. */
      var state = hist && hist.state;
      try {
        if (state && state.outputZoom) hist.replaceState({ outputZoom: true }, "");
        else hist.pushState({ outputZoom: true }, "");
      } catch (err) { /* non-http origins */ }
      win.addEventListener("popstate", onPopState);
      win.addEventListener("resize", fit);
      doc.addEventListener("keydown", onKeydown, true);
      focusNode(viewport);
    }

    /* A deliberate close (button, Escape): pop exactly our own entry when
     * it is the one on top; the popstate that follows finds us closed. */
    function close() {
      if (!opened) return;
      hide();
      var state = hist && hist.state;
      if (state && state.outputZoom) {
        try { hist.back(); } catch (err) { /* non-http origins */ }
      }
    }

    function closeFromHistory() {
      if (opened) hide();
    }

    function isOpen() { return opened; }
    function scaleGet() { return scale; }

    var closeBtn = doc.getElementById("terminal-zoom-close");
    var outBtn = doc.getElementById("terminal-zoom-out");
    var resetBtn = doc.getElementById("terminal-zoom-reset");
    var inBtn = doc.getElementById("terminal-zoom-in");
    if (closeBtn) closeBtn.addEventListener("click", close);
    if (outBtn) outBtn.addEventListener("click", function () { apply(stepScale(scale, -1), centerAnchor()); });
    if (resetBtn) resetBtn.addEventListener("click", function () { apply(1, centerAnchor()); });
    if (inBtn) inBtn.addEventListener("click", function () { apply(stepScale(scale, 1), centerAnchor()); });
    /* Non-passive: the two-finger moves are cancelled so the browser
     * leaves the pinch to us; single-finger moves ride the native pan. */
    viewport.addEventListener("touchstart", onTouchStart, { passive: false });
    viewport.addEventListener("touchmove", onTouchMove, { passive: false });
    viewport.addEventListener("touchend", onTouchEnd, { passive: false });
    viewport.addEventListener("touchcancel", onTouchEnd, { passive: false });

    return { open: open, close: close, paint: paint, isOpen: isOpen, scaleGet: scaleGet };
  }

  var api = { createOutputZoom: createOutputZoom, ZoomMath: { MIN_SCALE: MIN_SCALE, MAX_SCALE: MAX_SCALE, STEP: STEP, TOGGLE_SCALE: TOGGLE_SCALE, DOUBLE_TAP_MS: DOUBLE_TAP_MS, DOUBLE_TAP_PX: DOUBLE_TAP_PX, clampScale: clampScale, pinchScale: pinchScale, stepScale: stepScale, toggleScale: toggleScale, formatPercent: formatPercent, anchorOffset: anchorOffset, anchoredScroll: anchoredScroll, sizerExtent: sizerExtent, isDoubleTap: isDoubleTap } };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.OutputZoom = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
