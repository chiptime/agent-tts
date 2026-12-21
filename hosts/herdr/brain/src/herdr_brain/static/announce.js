/* Announcement playback policy — PURE logic, no DOM (PRD
 * announcements-without-call, delivery 1).
 *
 * The announcer owns the PRD §C decision table for transition
 * announcements arriving over SSE while the page is open, and the
 * ok ⇄ blocked audio state machine:
 *
 *   ok      --(play() rejected)-->                  blocked
 *   blocked --(successful silent prime in a gesture: unlock(),
 *              exposed as requestUnlock(prime))----> ok
 *
 * A refused or throwing prime leaves the blocked state untouched.
 *
 * Decision order in handle(announcement):
 *   1. falsy announcement        → no-op.
 *   2. muted (FR-06)             → timed 🔇 toast only; the mute always
 *                                  dominates, even in blocked state.
 *   3. blocked + audio (FR-05)   → PERSISTENT 🔊 toast (no auto-hide);
 *                                  the announcement is dropped, never
 *                                  queued — unlock() must not replay it.
 *   4. in call (FR-08)           → delegates to the existing playback
 *                                  pipeline (deps.play); blocked state
 *                                  does not apply to calls.
 *   5. audio_url present (FR-03) → deps.play(announcement) at arrival;
 *                                  a rejected/throwing play enters
 *                                  blocked and re-shows the text (FR-04).
 *   6. text-only                  → timed 🔊 toast, nothing to play.
 *
 * Async-safety contract: deps.play may return a promise; its rejection
 * is handled HERE (catch attached synchronously, never unhandled) and
 * a synchronous throw is treated exactly like a rejection. The
 * announcement text is never lost on either path — FR-04.
 *
 * Dual environment: browser global (window.Announce) and CommonJS for
 * node --test. Injected deps: play, showToast(text, durationMs, kind,
 * html), isMuted, isInCall, onBlockedChange(blocked).
 */

(function (global) {
  "use strict";

  var MUTED_TOAST_MS = 6000;   // matches the historical muted toast
  var TEXT_TOAST_MS = 6000;    // matches the historical text-only toast

  function createAnnouncer(deps) {
    deps = deps || {};
    var play = deps.play || function () {};
    var showToast = deps.showToast || function () {};
    var isMuted = deps.isMuted || function () { return false; };
    var isInCall = deps.isInCall || function () { return false; };
    var onBlockedChange = deps.onBlockedChange || null;

    var blocked = false;

    function isBlocked() {
      return blocked;
    }

    /* Timed toasts forward announcement.html through the safe toast mount
     * when the server rendered it; without html they keep the exact plain
     * 2-arg call (text, durationMs) so unrendered avisos stay unchanged. */
    function showTimed(announcement, prefix, durationMs) {
      var plain = prefix + announcement.label + ": " + announcement.text;
      if (announcement.html) {
        showToast(plain, durationMs, null, announcement.html);
        return;
      }
      showToast(plain, durationMs);
    }

    /* The persistent blocked toast matches pumpAudio's announcement
     * toast shape (kind null + html through the safe toast mount):
     * FR-04 keeps the text visible with the same formatted rendering
     * the playback toast would have used. */
    function showPersistent(announcement) {
      showToast(
        "🔊 " + announcement.label + ": " + announcement.text,
        undefined, null, announcement.html
      );
    }

    /* Notifies the affordance owner ("🔊 Activar voz", T4) only on real
     * state transitions — repeated rejections while already blocked
     * must not re-fire the callback. */
    function enterBlocked(announcement) {
      var changed = !blocked;
      blocked = true;
      if (changed && onBlockedChange) onBlockedChange(true);
      if (announcement) showPersistent(announcement);
    }

    function unlock() {
      if (!blocked) return;
      blocked = false;
      if (onBlockedChange) onBlockedChange(false);
    }

    /* Unlock-on-proof (FR-05 correction): the host asks for an unlock
     * with a `prime` that must SUCCEED inside a real user gesture (an
     * isolated silent Audio play). The state flips to ok ONLY when the
     * prime's promise fulfills; a rejection or a synchronous throw
     * leaves everything untouched — still blocked, persistent text and
     * affordance exactly as they were (FR-04/FR-05). One prime may be
     * in flight at a time; whatever the prime returns is handled HERE,
     * never unhandled. A prime returning no promise (legacy browsers)
     * unlocks optimistically — there is nothing to verify. */
    var priming = false;

    function requestUnlock(prime) {
      if (!blocked || priming) return;
      var pending;
      try {
        pending = prime();
      } catch (err) {
        return;                       // sync throw: stay blocked
      }
      if (pending && typeof pending.then === "function") {
        priming = true;
        pending.then(
          function () { priming = false; unlock(); },
          function () { priming = false; }   // refused: stay blocked, retry later
        );
      } else {
        unlock();
      }
    }

    /* FR-04 host path: the audio pipeline (pumpAudio) reports the
     * browser's play() rejection for an announcement it was asked to
     * play. Without an announcement payload it only flips the state —
     * there is no text to keep visible. */
    function onPlayRejected(announcement) {
      enterBlocked(announcement || null);
    }

    /* FR-03 with the async-safety contract: the returned promise (if
     * any) gets its rejection handled here, and a synchronous throw is
     * treated as a rejection so nothing escapes handle(). */
    function attemptPlay(announcement) {
      var pending;
      try {
        pending = play(announcement);
      } catch (err) {
        enterBlocked(announcement);
        return;
      }
      if (pending && typeof pending.catch === "function") {
        pending.catch(function () { enterBlocked(announcement); });
      }
    }

    function handle(announcement) {
      if (!announcement) return;
      if (isMuted()) {
        showTimed(announcement, "🔇 ", MUTED_TOAST_MS);
        return;
      }
      if (!isInCall() && blocked && announcement.audio_url) {
        /* Persistent toast: the text survives (FR-04) but the audio is
         * dropped for good (FR-05) — unlock applies to the NEXT one. */
        showPersistent(announcement);
        return;
      }
      if (announcement.audio_url) {
        attemptPlay(announcement);
        return;
      }
      showTimed(announcement, "🔊 ", TEXT_TOAST_MS);
    }

    return {
      handle: handle,
      onPlayRejected: onPlayRejected,
      unlock: unlock,
      requestUnlock: requestUnlock,
      isBlocked: isBlocked
    };
  }

  function canPlayAnnouncement(inCall, state, userBusy) {
    return !inCall || (state === "listening" && !userBusy);
  }

  var api = { createAnnouncer: createAnnouncer, canPlayAnnouncement: canPlayAnnouncement };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.Announce = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
