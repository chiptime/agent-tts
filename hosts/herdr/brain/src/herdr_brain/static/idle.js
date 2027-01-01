/* Idle Lock — a polling PAUSE cover, never a security gate (ADR 0007).
 *
 * What it is: after 30 visible minutes without a real interaction the
 * PWA stops its 5 s state beat and lays a translucent glass cover over
 * the cockpit («En pausa — toca para continuar»). Any pointerdown or
 * keydown, the Resume button, or simply coming back to the foreground
 * resumes and refreshes at once.
 *
 * What it is NOT: access control. The cover deliberately does NOT hide
 * the content — it blurs and tints it (backdrop-filter plus a
 * translucent backdrop) and this module never touches display or
 * visibility of anything but its own cover element. Whoever picks up an
 * unlocked phone sees the herd without tapping; the real boundary is the
 * tailnet plus the device's own lock screen. Neither the copy nor the
 * docs may call this a lock screen.
 *
 * Contract (clock-injectable, DOM-injectable, one state machine):
 * - ONE setTimeout armed from the last real interaction — no interval,
 *   no accumulating drift: the due instant is armedAt + timeoutMs.
 * - S3: a hidden document NEVER arms and NEVER fires. The timer is
 *   cleared the moment the tab hides, and the fire handler re-checks
 *   isHidden() because document.hidden flips before visibilitychange
 *   is dispatched.
 * - S4: visibilitychange to visible auto-resumes (no tap) and re-arms
 *   from now — time spent hidden is not idle-visible time, so a long
 *   absence never fires the cover on return.
 * - S5 (Q25): while isCallActive() the lock NEVER arms and NEVER
 *   pauses: live audio is the activity, and pausing the beat during
 *   /call/stream could starve the audio gate. When the fire handler
 *   finds a live call it drops the timer instead of re-arming; the next
 *   real interaction after the call arms again (fail-open: no cover).
 * - onPause / onResume fire exactly once per transition; onResume runs
 *   AFTER paused=false so the caller's immediate refresh passes its
 *   own isPaused() gate.
 *
 * Dual environment: browser global (window.IdleLock) and CommonJS
 * (tests/js/idle-lock.test.js). */

(function (global) {
  "use strict";

  var DEFAULT_TIMEOUT_MS = 30 * 60 * 1000;  /* 30 visible minutes (S1) */
  var CAPTURE = { capture: true, passive: true };

  function createIdleLock(options) {
    options = options || {};
    var timeoutMs = typeof options.timeoutMs === "number" ? options.timeoutMs : DEFAULT_TIMEOUT_MS;
    var now = options.now || function () { return Date.now(); };
    var setTimeoutFn = options.setTimeoutFn || function (fn, ms) { return setTimeout(fn, ms); };
    var clearTimeoutFn = options.clearTimeoutFn || function (handle) { clearTimeout(handle); };
    var isHidden = options.isHidden || function () { return !!document.hidden; };
    var isCallActive = options.isCallActive || function () { return false; };
    var onPause = typeof options.onPause === "function" ? options.onPause : function () {};
    var onResume = typeof options.onResume === "function" ? options.onResume : function () {};
    var doc = options.doc || (typeof document !== "undefined" ? document : null);
    var cover = options.cover || null;
    var resumeBtn = options.resumeBtn || null;

    var paused = false;
    var timer = null;    /* the single armed timeout, or null */
    var dueAt = null;    /* clock reading at which it fires, or null */
    var listening = false;

    function clearTimer() {
      if (timer !== null) clearTimeoutFn(timer);
      timer = null;
      dueAt = null;
    }

    /* Only the cover's own class is ever touched here. */
    function paint() {
      if (!cover) return;
      if (paused) cover.classList.remove("hidden");
      else cover.classList.add("hidden");
    }

    /* The ONE place a timer is armed: from now, for the full window.
     * Refuses to arm while hidden (S3) or in a call (S5) — "never arms"
     * is literal: no timer exists. */
    function arm() {
      clearTimer();
      if (isHidden() || isCallActive()) return false;
      dueAt = now() + timeoutMs;
      timer = setTimeoutFn(onTimer, timeoutMs);
      return true;
    }

    function onTimer() {
      timer = null;
      if (isHidden() || isCallActive()) {
        dueAt = null;
        return;
      }
      var remaining = dueAt - now();
      if (remaining > 0) {
        /* Fired early (a coarse clock): keep the due instant, never
         * restart the window — that would be the drift this avoids. */
        timer = setTimeoutFn(onTimer, remaining);
        return;
      }
      dueAt = null;
      pause();
    }

    function pause() {
      if (paused) return false;
      paused = true;
      paint();
      onPause();
      return true;
    }

    function resume() {
      if (!paused) return false;
      paused = false;
      paint();
      onResume();  /* after paused=false: the immediate refresh passes the gate */
      return true;
    }

    /* Any real interaction: resume if paused, then re-arm from now. */
    function interact() {
      if (paused) resume();
      arm();
    }

    function onVisibilityChange() {
      if (isHidden()) {
        clearTimer();       /* S3: never fires while hidden */
        return;
      }
      if (paused) resume(); /* S4: auto-resume, no tap */
      arm();                /* re-armed from now */
    }

    function start() {
      if (listening) return;
      if (!doc) throw new Error("IdleLock: a document is required to start");
      doc.addEventListener("pointerdown", interact, CAPTURE);
      doc.addEventListener("keydown", interact, CAPTURE);
      doc.addEventListener("visibilitychange", onVisibilityChange);
      if (resumeBtn) resumeBtn.addEventListener("click", interact);
      listening = true;
      paint();
      arm();
    }

    function stop() {
      if (!listening) return;
      doc.removeEventListener("pointerdown", interact, CAPTURE);
      doc.removeEventListener("keydown", interact, CAPTURE);
      doc.removeEventListener("visibilitychange", onVisibilityChange);
      if (resumeBtn) resumeBtn.removeEventListener("click", interact);
      listening = false;
      clearTimer();
    }

    return {
      start: start,
      stop: stop,
      isPaused: function () { return paused; },
      /* Explicit resume (returns whether it changed anything). */
      resume: resume,
      /* Milliseconds until the armed timer fires; 0 when none is armed. */
      remainingMs: function () { return dueAt === null ? 0 : Math.max(0, dueAt - now()); },
    };
  }

  var api = { createIdleLock: createIdleLock, DEFAULT_TIMEOUT_MS: DEFAULT_TIMEOUT_MS };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.IdleLock = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
