"""Background watcher announcing agent state transitions over SSE.

Design (deliberate, fase 2b): transition-triggered announcements built from
templates plus the agent's digest (no LLM call: instant and free). When an
agent's status transitions INTO "done", "blocked" or "error" (a session that
stopped on an error, derived from its transcript), the event is spoken AND
shipped as text in the same SSE payload — the announcement audio is rendered
from the exact same digest string, so audio and visual always carry identical
content (product decision 2026-09-25). Transitions into "idle" are
intentionally skipped in v1 to keep the channel quiet.

Behavioral guarantees:
- Baseline snapshot on first poll: pre-existing states are never announced
  (booting with 8 running agents must stay silent).
- Debounce: the same pane+status is not re-announced within the debounce
  window (60 s by default) — EXCEPT when the pane went back to ``working``
  in between (S6a, parity-f7g): that is a NEW turn, and its done/error
  must be heard. Flapping that never works again (done → idle → done)
  stays debounced.
- The hub is a bounded fan-out: events with zero subscribers are dropped;
  a full subscriber queue drops its oldest event. The watcher never blocks
  on consumers and survives with zero clients.
- TTS is best-effort: a rendering failure still publishes the text event
  with ``audio_url: null``.
- Adaptive cadence (doc 05): one loop, one decision site. The baseline
  poll runs every ``POLL_INTERVAL_S``; while an SSE subscriber was seen
  inside ``ATTENTION_WINDOW_S`` AND a pane is blocked, the next wait
  shortens to ``FAST_POLL_INTERVAL_S``. No per-client timer exists —
  attention is deduced from the hub, and it decays by itself.
- Notifier hook (S5/S13): an OPTIONAL callback object riding the same
  poll — no second timer. It hears every announced transition (with the
  blocking question the digest already extracted), every pane that
  leaves blocked/done, and one ``tick`` per cycle with each live pane's
  last-activity estimate. The watcher owns the resilience rule: a
  notifier that raises never breaks polling.
- Cycle jobs (PN-11a): OPTIONAL one-shot callables riding the same
  serial loop after each poll — the mux capability snapshot and the
  crew herd sweep join this cycle instead of growing a second thread,
  a timer, or an inline probe on a request path. A job that raises
  never breaks polling (the same resilience rule as the notifier).
- Event relay (PN-11b S1/S3): OPTIONAL duck type (``offer``) attached
  after construction — on a crew PEER every announced transition is
  offered to the lead, non-blocking, so a hanging lead never delays
  this poll; the relay owns timeouts, backoff and its bounded queue.
"""

from __future__ import annotations

import queue
import threading
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .config import Settings
from .herdr import AgentInfo, HerdrClient, HerdrError
from .mux import create_mux
from .secrets_mask import mask_text
from .spoken_lexicon import DEFAULT_LOCALE, LOCALES, fallback_detail
from .transcripts import read_session_error, read_turns
from .tts import new_audio_path
from .view import SCREEN_TAIL_LINES, detect_pending

POLL_INTERVAL_S = 4.0
#: Cadence floor while somebody is watching a blocked pane (doc 05): the
#: changes worth catching within seconds happen when a pane waits at a
#: dialog, so only that state earns the fast poll.
FAST_POLL_INTERVAL_S = 1.5
#: How long a watch signal keeps the fast cadence armed. An SSE
#: subscriber present at poll time refreshes it; no subscriber lets it
#: decay back to the baseline cadence within one window.
ATTENTION_WINDOW_S = 10.0
DEBOUNCE_S = 60.0
ANNOUNCE_STATUSES = ("done", "blocked", "error")
#: Effective state of a pane whose session stopped on an error (usage
#: limit, provider failure, context overflow). herdr reports such a
#: pane as idle/done, so the watcher derives it from the transcript.
ERROR_STATUS = "error"
ANNOUNCEMENT_PREFIX = "ann-"
ANNOUNCEMENT_MAX_AGE_S = 3600
FALLBACK_DETAIL = "sin detalle disponible"
LABEL_MAX_CHARS = 48

Queue = queue.Queue


class CycleCache:
    """The latest result of one watcher-cycle side job, safe for readers.

    The writer is the watcher cycle (one thread); readers are HTTP
    request threads. The pair ``(value, updated_at)`` is swapped under
    one lock and never mutated in place, so a reader always sees one
    consistent snapshot and no lock is ever held across the build call
    itself (which may run subprocesses or network calls). ``updated_at``
    is wall-clock epoch seconds — a display stamp, never a monotonic
    value leaking across clock domains.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value: Optional[dict] = None
        self._updated_at: Optional[float] = None

    def refresh(self, build: Callable[[], Optional[dict]]) -> bool:
        """One build attempt on the caller's thread; stores the result
        only when the builder answers a dict. Never raises."""
        try:
            value = build()
        except Exception:  # noqa: BLE001 — a broken side job skips its turn
            return False
        if not isinstance(value, dict):
            return False
        with self._lock:
            self._value = value
            self._updated_at = time.time()
        return True

    def snapshot(self) -> Tuple[Optional[dict], Optional[float]]:
        """``(latest value or None, epoch seconds of that refresh)``."""
        with self._lock:
            return self._value, self._updated_at


class AnnouncementHub:
    """Thread-safe fan-out of announcements to SSE subscribers."""

    def __init__(self, max_queue: int = 8):
        self._max_queue = max_queue
        self._lock = threading.Lock()
        self._subscribers: Dict[int, Queue] = {}
        self._next_id = 0

    def subscribe(self) -> Tuple[int, Queue]:
        with self._lock:
            sub_id = self._next_id
            self._next_id += 1
            sub: Queue = Queue(maxsize=self._max_queue)
            self._subscribers[sub_id] = sub
            return sub_id, sub

    def unsubscribe(self, sub_id: int) -> None:
        with self._lock:
            self._subscribers.pop(sub_id, None)

    def subscriber_count(self) -> int:
        """Live subscribers right now — the "somebody is watching" signal."""
        with self._lock:
            return len(self._subscribers)

    def publish(self, announcement: dict) -> None:
        """Delivers to every subscriber, dropping their oldest on overflow."""
        with self._lock:
            subscribers = list(self._subscribers.values())
        for sub in subscribers:
            try:
                sub.put_nowait(announcement)
            except queue.Full:
                try:
                    sub.get_nowait()
                    sub.put_nowait(announcement)
                except (queue.Empty, queue.Full):
                    pass


def clip_detail(text: Optional[str], cap: int) -> Optional[str]:
    """Longest speakable prefix of ``text`` within ``cap`` chars.

    Prefers cutting at the last sentence end that fits inside the cap;
    hard-cuts (with an ellipsis) only when a single sentence exceeds it.
    """
    if not text:
        return None
    flat = " ".join(text.split())
    if not flat:
        return None
    if len(flat) <= cap:
        return flat
    head = flat[:cap]
    cut = head.rfind(". ")
    if cut == -1 and head.endswith("."):
        cut = len(head) - 1
    if cut != -1:
        return head[: cut + 1]
    return head[: cap - 3].rstrip() + "..."


def agent_label(agent: AgentInfo) -> str:
    """Speakable label: agent kind plus short title or cwd basename.

    Masked BEFORE the length cut (S14): a secret inside the cwd or
    title must not survive the truncation as a partial prefix.
    """
    base = Path(agent.cwd).name if agent.cwd else ""
    tail = base or (agent.title or "")
    label = mask_text(f"{agent.agent} {tail}".strip())
    if len(label) > LABEL_MAX_CHARS:
        label = label[: LABEL_MAX_CHARS - 3].rstrip() + "..."
    return label or agent.agent


class AgentWatcher:
    """Polls the agent list and announces transitions into done/blocked/error."""

    def __init__(
        self,
        settings: Settings,
        herdr: Optional[HerdrClient] = None,
        tts_renderer: Optional[Callable] = None,
        hub: Optional[AnnouncementHub] = None,
        clock: Callable[[], float] = time.monotonic,
        poll_interval_s: float = POLL_INTERVAL_S,
        debounce_s: float = DEBOUNCE_S,
        notifier=None,
        locale_provider: Optional[Callable[[], str]] = None,
        send_tracker=None,
        html_renderer: Optional[Callable[[str], Optional[str]]] = None,
    ):
        self._settings = settings
        self._herdr = herdr or create_mux(settings)
        self._tts = tts_renderer
        self._html_renderer = html_renderer
        self.hub = hub or AnnouncementHub()
        self._clock = clock
        self._poll_interval = poll_interval_s
        self._debounce = debounce_s
        self._baseline: Optional[Dict[str, str]] = None
        self._last_announced: Dict[Tuple[str, str], float] = {}
        # Spoken locale (S4): the call context publishes it; an absent
        # or silent provider speaks the Spanish default (byte-identical
        # to the pre-i18n announcements).
        self._locale_provider = locale_provider
        # Notifier hook (S5/S13): structural duck type — transition /
        # handled / tick. Optional on purpose: the watcher's own tests
        # (and any embedding) construct it bare.
        self._notifier = notifier
        # Send tracker (parity-f7g): rides THIS poll — the brain never
        # grows a second herdr timer. Optional duck type (start/observe/
        # has_active/active_panes); attached after construction through
        # :meth:`attach_send_tracker` so injected test watchers and hub
        # fakes keep working unchanged.
        self._send_tracker = send_tracker
        # Last-activity estimate per pane, in the watcher's own clock
        # domain: refreshed while a pane works or changes state, frozen
        # while it idles. The notifier tick converts it to idle DELTAS
        # before it leaves this module — the S5 cache-warning feed must
        # never leak an absolute stamp across a clock-domain boundary.
        # An honest proxy: the multiplexer exposes no activity stamps.
        self._last_activity: Dict[str, float] = {}
        # Attention (doc 05 cadence): timestamp of the last poll that saw
        # a live SSE subscriber. ``-inf`` means nobody has watched since
        # the watcher was created.
        self._last_attention: float = float("-inf")
        # Cycle jobs (PN-11a): the mux state refresh and the crew herd
        # sweep ride THIS loop; attached after construction through
        # :meth:`attach_cycle_job` so bare test watchers keep working.
        self._cycle_jobs: List[Callable[[], None]] = []
        # Event relay (PN-11b S1/S3): on a crew PEER, every announced
        # transition is offered to the lead's relay. Optional duck type
        # with the same attach-after-construction convention; offer()
        # is non-blocking, so the poll never waits on the lead.
        self._relay = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # -- lifecycle -----------------------------------------------------------

    def attach_send_tracker(self, tracker) -> None:
        """Wires the send tracker onto this poll cycle (f7g seam)."""
        self._send_tracker = tracker

    def attach_html_renderer(
        self, renderer: Optional[Callable[[str], Optional[str]]]
    ) -> None:
        """Wires an optional fail-soft Markdown->HTML renderer for avisos."""
        self._html_renderer = renderer

    def attach_cycle_job(self, job: Callable[[], None]) -> None:
        """Adds one side job to the watcher's serial cycle (PN-11a):
        it runs once per loop iteration, AFTER the poll, never on a
        request thread — the one serial path, no second timer."""
        self._cycle_jobs.append(job)

    def attach_relay(self, relay) -> None:
        """Wires the crew event relay onto this watcher (PN-11b S1):
        every announced transition is offered to the relay with the
        blocking question, so a crew peer surfaces its states on the
        lead. ``offer`` must be non-blocking and never raising; the
        same resilience rule as the notifier applies here."""
        self._relay = relay

    def run_cycle_jobs(self) -> None:
        """One pass over the attached cycle jobs. A job that raises is
        skipped (the notifier resilience rule); the others still run."""
        for job in list(self._cycle_jobs):
            try:
                job()
            except Exception:  # noqa: BLE001 — a broken job skips its turn
                continue

    def last_known_status(self, pane_id: str) -> Optional[str]:
        """The pane's status as of the LAST poll (f7g S1 evidence rule).

        The status a send starts from, best-effort: ``None`` before the
        first poll has seen the pane (the tracker then pins the status
        at its own first observation instead).
        """
        if self._baseline is None:
            return None
        return self._baseline.get(pane_id)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="herdr-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        # Adaptive (doc 05): the wait for the NEXT cycle is re-asked every
        # loop, so the cadence re-arms in this one place and a poll that
        # failed costs nothing — the next tick simply re-asks again. The
        # cycle jobs (mux snapshot, crew sweep) ride this same loop after
        # the poll: one serial path, and a poll that raised never stops
        # them from running.
        while not self._stop.wait(self.next_interval_s()):
            try:
                self.poll_once()
            except Exception:  # noqa: BLE001 — the watcher must never die
                pass
            self.run_cycle_jobs()

    # -- core logic ------------------------------------------------------------

    def next_interval_s(self) -> float:
        """Interval to wait before the NEXT cycle.

        Fast while ANY holds:

        - a non-terminal send tracker exists (parity-f7g S4): tracked
          states must land within ~1.5 s, subscribers or not — the
          phone's card and the pushes ride this cadence;
        - attention is fresh (an SSE subscriber was seen inside the
          attention window) AND a pane is blocked (doc 05).

        Any other state — nobody watching, or nothing to watch closely
        — rides the baseline cadence.
        """
        if self._send_tracker is not None:
            try:
                if self._send_tracker.has_active():
                    return FAST_POLL_INTERVAL_S
            except Exception:  # noqa: BLE001 — a broken tracker idles
                pass
        fresh = self._clock() - self._last_attention <= ATTENTION_WINDOW_S
        blocked = any(
            status == "blocked" for status in (self._baseline or {}).values()
        )
        if fresh and blocked:
            return FAST_POLL_INTERVAL_S
        return self._poll_interval

    def poll_once(self) -> List[dict]:
        """One diff cycle; returns the announcements produced (empty at baseline)."""
        try:
            agents = self._herdr.list_agents()
        except Exception:  # noqa: BLE001 — a broken CLI must stay silent
            return []
        # A live SSE subscriber is somebody watching the herd right now:
        # refresh the attention window this cycle (doc 05 cadence).
        if self.hub.subscriber_count() > 0:
            self._last_attention = self._clock()
        now_ts = self._clock()
        # Effective state: a pane that stopped on an error is announced
        # (and retracted) as "error" instead of herdr's idle/done.
        errors: Dict[str, dict] = {}
        current: Dict[str, AgentInfo] = {}
        for agent in agents:
            error = read_session_error(agent.agent, agent.status, agent.session_value)
            if error is not None:
                errors[agent.pane_id] = error
                agent = replace(agent, status=ERROR_STATUS)
            current[agent.pane_id] = agent

        # Activity estimate (S5): a working pane is active by definition,
        # and ANY state change is activity — both refresh the stamp an
        # idle pane leaves frozen.
        for pane_id, agent in current.items():
            if (
                agent.status == "working"
                or self._baseline is None
                or self._baseline.get(pane_id) != agent.status
            ):
                self._last_activity[pane_id] = now_ts
            if agent.status == "working":
                # S6(a) (parity-f7g): the pane went back to WORK, so the
                # next done/blocked/error is a NEW turn's outcome — its
                # announcement must not be swallowed by the 60 s window.
                # The debounce still guards flapping that never worked
                # again (done → idle → done inside the window).
                for announce_status in ANNOUNCE_STATUSES:
                    self._last_announced.pop((pane_id, announce_status), None)
        for gone in self._last_activity.keys() - current.keys():
            self._last_activity.pop(gone, None)

        # Send trackers ride this same poll (f7g): S6(b) needs the panes
        # that STILL had a non-terminal tracker before this cycle —
        # observe() below may end them as pane_gone — and the handled
        # retract must stay silent for exactly those.
        tracked_before = self._active_tracked_panes()
        self._observe_send_trackers(current, errors)

        if self._baseline is None:
            self._baseline = {pid: agent.status for pid, agent in current.items()}
            self._notify_tick(current)
            return []

        produced: List[dict] = []
        for pane_id, agent in current.items():
            if agent.status not in ANNOUNCE_STATUSES:
                continue
            if self._baseline.get(pane_id) == agent.status:
                continue
            key = (pane_id, agent.status)
            now_ts = self._clock()
            if now_ts - self._last_announced.get(key, float("-inf")) < self._debounce:
                continue
            self._last_announced[key] = now_ts
            label, text, question = self._digest(agent, errors.get(pane_id))
            announcement = self._build_announcement(agent, label, text)
            self.hub.publish(announcement)
            produced.append(announcement)
            # Same decision site as the SSE publish above: a debounced
            # repeat stays silent on BOTH channels. No gate id here —
            # approval gates belong to the /ask flow, not the watcher.
            self._notify(
                "transition",
                pane_id,
                label,
                agent.status,
                text=text,
                question=question,
            )
            # Same transition, offered to the crew relay (PN-11b S1) —
            # a debounced repeat stays silent here too, exactly as it
            # does for SSE and push.
            self._relay_announcement(announcement, question)

        # State-driven handled (S5 retraction): a pane that no longer
        # needs the operator closes its push slot — also when its
        # blocked transition was debounced, and also when the pane
        # vanished entirely. EXCEPT (S6b, parity-f7g) a pane that
        # vanished while a send tracker was still in flight: the
        # tracker's own pane_gone event covers it, and a "Resuelto"
        # retract would lie about a send that died with the pane.
        for pane_id, status in self._baseline.items():
            if status not in ANNOUNCE_STATUSES:
                continue
            vanished = current.get(pane_id, None) is None
            if vanished and pane_id in tracked_before:
                continue
            if vanished or current[pane_id].status != status:
                self._notify("handled", pane_id)

        self._baseline = {pid: agent.status for pid, agent in current.items()}
        self._cleanup_old_audio()
        self._notify_tick(current)
        return produced

    # -- notifier fan-out ---------------------------------------------------

    def _active_tracked_panes(self) -> frozenset:
        """Panes with a non-terminal send tracker right now, empty when
        the seam is absent or broken (the poll never depends on it)."""
        if self._send_tracker is None:
            return frozenset()
        try:
            return self._send_tracker.active_panes()
        except Exception:  # noqa: BLE001 — a broken tracker starves nothing
            return frozenset()

    def _observe_send_trackers(
        self, current: Dict[str, AgentInfo], errors: Dict[str, dict]
    ) -> None:
        """One tracker feed from THIS poll's agent list (f7g): the
        watcher stays the only herdr poller, and a tracker failure is
        as survivable as a notifier failure."""
        if self._send_tracker is None:
            return
        try:
            self._send_tracker.observe(current, errors)
        except Exception:  # noqa: BLE001 — the poll must never die
            return

    def _notify(self, method: str, *args, **kwargs) -> None:
        """One notifier call that can never break the poll cycle."""
        if self._notifier is None:
            return
        try:
            getattr(self._notifier, method)(*args, **kwargs)
        except Exception:  # noqa: BLE001 — resilience rule of this hook
            return

    def _relay_announcement(self, announcement: dict, question) -> None:
        """One relay offer that can never break the poll cycle (S3)."""
        if self._relay is None:
            return
        try:
            self._relay.offer(announcement, question=question)
        except Exception:  # noqa: BLE001 — resilience rule of this hook
            return

    def _notify_tick(self, current: Dict[str, AgentInfo]) -> None:
        """One per-poll beat: the live panes with their idle DELTAS —
        domain-free by construction, so the push service's wall clock
        can never be subtracted from this watcher's monotonic one."""
        if self._notifier is None:
            return
        now_ts = self._clock()
        panes = [
            (
                pane_id,
                agent_label(agent),
                max(0.0, now_ts - self._last_activity.get(pane_id, now_ts)),
            )
            for pane_id, agent in current.items()
        ]
        self._notify("tick", panes=panes)

    # -- digest building ---------------------------------------------------

    def _locale(self) -> str:
        """The locale this announcement speaks (S4). Failures — no
        provider, a raising one, a value the lexicon does not know —
        all land on the Spanish default; a spoken string never crashes
        on its locale lookup."""
        if self._locale_provider is None:
            return DEFAULT_LOCALE
        try:
            value = self._locale_provider()
        except Exception:  # noqa: BLE001 — announcements never break here
            return DEFAULT_LOCALE
        return value if value in LOCALES else DEFAULT_LOCALE

    def _digest(
        self, agent: AgentInfo, error: Optional[dict] = None
    ) -> Tuple[str, str, Optional[str]]:
        """The announcement's three facts: speakable label, the spoken
        digest text, and the raw blocking question (blocked only — the
        pending excerpt or first screen line, WITHOUT the label prefix;
        push notifications carry it as their body).

        Templates come from the spoken lexicon in the call's locale;
        the Spanish templates are the historical strings verbatim."""
        from . import spoken_lexicon

        label = agent_label(agent)
        locale = self._locale()
        if agent.status == ERROR_STATUS:
            # The error message rides as the "question" slot: it is the
            # push body, exactly like a blocked pane's question.
            raw = (error or {}).get("message") or (error or {}).get("name") or ""
            detail = clip_detail(mask_text(raw), self._settings.announce_max_chars)
            detail = detail or fallback_detail(locale)
            text = spoken_lexicon.error_announcement(locale, label, detail)
            return label, text, detail
        if agent.status == "blocked":
            question = self._blocked_detail(agent)
            text = spoken_lexicon.blocked_announcement(locale, label, question)
            return label, text, question
        text = spoken_lexicon.done_announcement(locale, label, self._done_detail(agent))
        return label, text, None

    def _build_announcement(
        self,
        agent: AgentInfo,
        label: Optional[str] = None,
        text: Optional[str] = None,
    ) -> dict:
        # Audio/visual parity (product decision 2026-09-25): the SAME digest
        # string is the SSE text payload and the spoken announcement, so
        # what you hear is exactly what you read. The replay button (🔊
        # Escuchar) re-synthesizes this same string through POST /tts.
        # ``label``/``text`` arrive pre-computed from _digest so a poll
        # reads the screen ONCE per transition (the push hook reuses them).
        if label is None or text is None:
            label, text, _ = self._digest(agent)

        audio_url: Optional[str] = None
        try:
            out_path = new_audio_path(self._settings, prefix=ANNOUNCEMENT_PREFIX)
            self._tts(self._settings, text, out_path)
            audio_url = f"/audio/{out_path.name}"
        except Exception:  # noqa: BLE001 — text must never block on TTS
            audio_url = None

        rendered_html: Optional[str] = None
        if self._html_renderer is not None:
            try:
                candidate = self._html_renderer(text)
                if isinstance(candidate, str) and candidate:
                    rendered_html = candidate
            except Exception:  # noqa: BLE001 — fail-soft: plain text survives
                rendered_html = None

        payload = {
            "type": "transition",
            "pane_id": agent.pane_id,
            "agent": agent.agent,
            "status": agent.status,
            "label": label,
            "text": text,
            "audio_url": audio_url,
            # VS1.4 (additive): brain-minted speech_request_id — the public
            # handle for this announcement's speech. Deliberately NOT wired
            # to the speech registry here: announcements stay best-effort
            # and fire-and-forget in v1; the cancel-vs-announce interplay
            # lands in VS1.8.
            "speech_request_id": f"ann-{uuid.uuid4()}",
        }
        if rendered_html is not None:
            payload["html"] = rendered_html
        return payload

    def _done_detail(self, agent: AgentInfo) -> str:
        cap = self._settings.announce_max_chars
        if agent.session_value:
            try:
                turns = read_turns(agent.agent, agent.session_value, 1)
            except Exception:  # noqa: BLE001
                turns = None
            if turns:
                # Mask BEFORE clipping (S14): the cap could otherwise cut
                # a credential into a half the detectors no longer match.
                sentence = clip_detail(mask_text(turns[-1].text), cap)
                if sentence:
                    return sentence
        screen = self._screen(agent)
        first_line = screen.splitlines()[0].strip() if screen else None
        return clip_detail(mask_text(first_line), cap) if first_line else fallback_detail(
            self._locale()
        )

    def _blocked_detail(self, agent: AgentInfo) -> str:
        cap = self._settings.announce_max_chars
        screen = self._screen(agent)
        if screen:
            pending = detect_pending(screen, agent.status)
            if pending.detected and pending.excerpt:
                return clip_detail(mask_text(pending.excerpt), cap)
            first_line = next(
                (ln.strip() for ln in screen.splitlines() if ln.strip()), None
            )
            if first_line:
                return clip_detail(mask_text(first_line), cap)
        return fallback_detail(self._locale())

    def _screen(self, agent: AgentInfo) -> Optional[str]:
        try:
            return self._herdr.read_screen(agent.pane_id, SCREEN_TAIL_LINES)
        except Exception:  # noqa: BLE001
            return None

    # -- housekeeping ---------------------------------------------------------

    def _cleanup_old_audio(self) -> None:
        """Deletes announcement mp3s older than ~1h (chat audio untouched)."""
        try:
            audio_dir = self._settings.audio_dir
            if not audio_dir.is_dir():
                return
            now_ts = time.time()
            for path in audio_dir.glob(f"{ANNOUNCEMENT_PREFIX}*.mp3"):
                try:
                    if now_ts - path.stat().st_mtime > ANNOUNCEMENT_MAX_AGE_S:
                        path.unlink()
                except OSError:
                    continue
        except Exception:  # noqa: BLE001 — housekeeping must never kill the loop
            return
