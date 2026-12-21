"""Isolated browser scope; never import the service or the parent conftest."""

import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import wave
from contextlib import ExitStack
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import BrowserContext, Page, Request, Route

from tests.browser.pwa_static import static_routes

from herdr_brain.themes import BUILT_INS


RUNTIME = Path(tempfile.gettempdir()) / "herdr-brain-browser"
STATIC = Path(__file__).resolve().parents[2] / "src/herdr_brain/static"
ORIGIN = "http://127.0.0.1:41731"


# The DOM, event listeners, application and module code remain real. Only
# device/service boundaries are doubled, before any application script runs.
INIT_SCRIPT = r"""
(() => {
    const harness = window.__karaokeHarness = {
        eventSources: [], recognitions: [], microphoneCalls: 0,
        ignoreTtsAbort: false, fetchCalls: []
    };
    class FixtureEvents extends EventTarget {
        emit(type, fields = {}) {
            const event = Object.assign(new Event(type), fields);
            const handler = this['on' + type];
            if (typeof handler === 'function') handler.call(this, event);
            this.dispatchEvent(event);
        }
    }
    class FixtureEventSource extends FixtureEvents {
        static CONNECTING = 0;
        static OPEN = 1;
        static CLOSED = 2;
        constructor(url) {
            super();
            this.url = new URL(url, location.href).href;
            this.readyState = 1;
            harness.eventSources.push(this);
        }
        close() { this.readyState = 2; }
    }
    class FixtureRecognition extends FixtureEvents {
        constructor() { super(); harness.recognitions.push(this); }
        start() { this.emit('start'); }
        stop() { this.emit('end'); }
        abort() { this.stop(); }
    }
    class BlockedWebSocket extends FixtureEvents {
        static CONNECTING = 0;
        static OPEN = 1;
        static CLOSING = 2;
        static CLOSED = 3;
        CONNECTING = 0;
        OPEN = 1;
        CLOSING = 2;
        CLOSED = 3;
        constructor(url, protocols = []) {
            super();
            this.url = new URL(url, location.href).href;
            this.protocols = Array.isArray(protocols) ? protocols : (protocols ? [protocols] : []);
            this.protocol = '';
            this.extensions = '';
            this.bufferedAmount = 0;
            this.binaryType = 'blob';
            this.readyState = 0;
            const fail = () => {
                if (this.readyState === 3) return;
                this.readyState = 3;
                this.emit('error');
                this.emit('close', { code: 1006, reason: 'blocked', wasClean: false });
            };
            // Wait for the Python binding to record the blocked URL before firing
            // error/close so teardown sees blocked_requests deterministically,
            // and never invoke route.close() from Playwright's sync route handler
            // (which deadlocks on dispatcher_fiber in Playwright < 1.65.3).
            if (typeof window.__karaokeBlockWebSocket === 'function') {
                Promise.resolve(window.__karaokeBlockWebSocket(this.url)).then(fail, fail);
            } else {
                setTimeout(fail, 0);
            }
        }
        send() {
            throw new DOMException('WebSocket is not open', 'InvalidStateError');
        }
        close(code = 1000, reason = '') {
            if (this.readyState === 3) return;
            this.readyState = 3;
            setTimeout(() => this.emit('close', { code, reason, wasClean: true }), 0);
        }
    }
    window.EventSource = FixtureEventSource;
    window.WebSocket = BlockedWebSocket;
    window.SpeechRecognition = window.webkitSpeechRecognition = FixtureRecognition;
    // Web Push boundary (S5): a real phone starts at "default" — the
    // blocked-SW harness context reports "denied", which the Avisos
    // card would render as a browser problem it does not have. The
    // push-card tests stub requestPermission per click.
    if (typeof Notification === "undefined" || !Notification.permission ||
        Notification.permission === "denied") {
        window.Notification = { permission: "default" };
    }
    if (navigator.serviceWorker) {
        Object.defineProperty(navigator.serviceWorker, 'register', {configurable: true, value: () =>
            Promise.reject(new DOMException('Service workers are blocked in this harness', 'SecurityError'))});
    }
    const devices = navigator.mediaDevices || {};
    if (window.__harnessRealMic !== true) {
        Object.defineProperty(devices, 'getUserMedia', {configurable: true, value: () => {
            harness.microphoneCalls++;
            return Promise.reject(new DOMException('No physical microphone in this harness', 'NotAllowedError'));
        }});
    }
    if (!navigator.mediaDevices) {
        Object.defineProperty(navigator, 'mediaDevices', {value: devices});
    }
    const nativeFetch = window.fetch.bind(window);
    window.fetch = (input, options) => {
        const path = new URL(typeof input === 'string' ? input : input.url, location.href).pathname;
        harness.fetchCalls.push(path);
        // Explicit race hook: deliver a held /tts result even if abort loses.
        if (path === '/tts' && harness.ignoreTtsAbort && options) {
            options = {...options};
            delete options.signal;
        }
        return nativeFetch(input, options);
    };

    const slots = new WeakMap();
    const pending = new Map();
    let nextGeneration = 0;
    let nextPlay = 0;
    function fresh(src) {
        return {src: src ? new URL(src, document.baseURI).href : '', rawSrc: src,
                generation: ++nextGeneration, duration: NaN, currentTime: 0,
                paused: true, ended: false, readyState: 0, error: null};
    }
    function slot(element) {
        if (!slots.has(element)) {
            const current = fresh('');
            slots.set(element, {current, sources: new Map([[current.generation, current]]),
                view: null, plays: [], pauseCalls: 0, loadCalls: 0,
                outcomes: {}, events: [], playQueue: []});
        }
        return slots.get(element);
    }
    function state(element) { const s = slot(element); return s.view || s.current; }
    function source(element, src) {
        const s = slot(element);
        s.current = fresh(String(src || ''));
        s.sources.set(s.current.generation, s.current);
    }
    function token(s) { return {src: s.src, generation: s.generation}; }
    function numeric(value) {
        if (value === 'unknown' || value === 'nan') return NaN;
        if (value === 'infinity') return Infinity;
        return Number(value);
    }
    function wireNumber(value) { return Number.isFinite(value) ? value : String(value); }
    function emit(element, type, options = {}) {
        const s = slot(element);
        const selected = options.source ? s.sources.get(options.source.generation) : s.current;
        if (!selected || (options.source && options.source.src !== selected.src)) {
            throw new Error('Unknown media source token');
        }
        if ('duration' in options) selected.duration = numeric(options.duration);
        if ('time' in options) selected.currentTime = numeric(options.time);
        if (type === 'loadedmetadata') selected.readyState = 1;
        if (type === 'ended') { selected.ended = true; selected.paused = true; }
        if (type === 'error') selected.error = {code: 4, message: 'Simulated media failure'};
        const previousView = s.view;
        s.view = selected;
        s.events.push({type, ...token(selected)});
        try {
            // A late source's event temporarily exposes that source's native
            // media properties; it never overwrites the replacement source.
            element.dispatchEvent(new Event(type));
        } finally { s.view = previousView; }
    }
    const proto = HTMLMediaElement.prototype;
    Object.defineProperty(proto, 'src', {configurable: true,
        get() { return state(this).src; }, set(value) { source(this, value); }});
    Object.defineProperty(proto, 'currentSrc', {configurable: true,
        get() { return state(this).src; }});
    Object.defineProperty(proto, 'currentTime', {configurable: true,
        get() { return state(this).currentTime; },
        set(value) { state(this).currentTime = numeric(value); }});
    for (const key of ['duration', 'paused', 'ended', 'readyState', 'error']) {
        Object.defineProperty(proto, key, {configurable: true, get() { return state(this)[key]; }});
    }
    const nativeGet = Element.prototype.getAttribute;
    const nativeSet = Element.prototype.setAttribute;
    const nativeRemove = Element.prototype.removeAttribute;
    proto.getAttribute = function(name) {
        return name.toLowerCase() === 'src' ? (state(this).rawSrc || null) : nativeGet.call(this, name);
    };
    proto.setAttribute = function(name, value) {
        if (name.toLowerCase() === 'src') source(this, value);
        else nativeSet.call(this, name, value);
    };
    proto.removeAttribute = function(name) {
        if (name.toLowerCase() === 'src') source(this, '');
        else nativeRemove.call(this, name);
    };
    proto.load = function() {
        slot(this).loadCalls++;
        source(this, state(this).rawSrc);
    };
    proto.pause = function() {
        const s = slot(this);
        s.pauseCalls++;
        if (!s.current.paused) { s.current.paused = true; emit(this, 'pause'); }
    };
    proto.play = function() {
        const element = this;
        const s = slot(element);
        const started = s.current;
        const id = ++nextPlay;
        const outcome = s.playQueue.shift() || {outcome: 'resolve'};
        s.plays.push({id, ...token(started)});
        started.paused = false;
        started.ended = false;
        emit(element, 'play');
        return new Promise((resolve, reject) => {
            function finish(error) {
                pending.delete(id);
                s.outcomes[id] = error ? 'rejected' : 'resolved';
                if (error) {
                    started.paused = true;
                    reject(new DOMException('Simulated play rejection', error));
                } else {
                    if (s.current === started) emit(element, 'playing');
                    resolve();
                }
            }
            if (outcome.outcome === 'defer') pending.set(id, {element, finish});
            else queueMicrotask(() => finish(outcome.outcome === 'reject' ? outcome.error || 'NotAllowedError' : null));
        });
    };
    // Audio() still returns a real HTMLAudioElement, without native source IO.
    window.Audio = function(src) {
        const audio = document.createElement('audio');
        if (src) audio.src = src;
        return audio;
    };
    window.Audio.prototype = HTMLAudioElement.prototype;
    const player = () => document.getElementById('player');
    harness.media = {
        source: ({src}) => { player().src = src; return token(state(player())); },
        capture: () => token(state(player())),
        metadata: (options) => { emit(player(), 'loadedmetadata', options); emit(player(), 'durationchange', options); },
        advance: (options) => emit(player(), 'timeupdate', options),
        emit: ({type, ...options}) => emit(player(), type, options),
        queuePlay: (options) => slot(player()).playQueue.push(options),
        settlePlay: ({id, error}) => {
            if (!pending.has(id)) throw new Error('Unknown pending play');
            pending.get(id).finish(error);
        },
        play: () => { player().play().catch(() => {}); return slot(player()).plays.at(-1).id; },
        pause: () => player().pause(),
        end: () => emit(player(), 'ended'),
        error: () => emit(player(), 'error'),
        snapshot: () => {
            const s = slot(player()), current = s.current;
            return {...token(current), duration: wireNumber(current.duration),
                currentTime: current.currentTime, paused: current.paused, ended: current.ended,
                playCalls: s.plays.length, plays: s.plays, pauseCalls: s.pauseCalls,
                loadCalls: s.loadCalls, events: s.events, outcomes: s.outcomes,
                pendingPlays: [...pending].filter(([, p]) => p.element === player()).map(([id]) => id)};
        }
    };
})();
"""


@dataclass
class TtsReply:
    """One queued /tts response, optionally held until release() is called."""

    payload: dict
    status: int = 200
    deferred: bool = False
    request: Request | None = None
    route: Route | None = None

    def release(self):
        assert self.route is not None, "Wait for this /tts request before releasing it"
        route, self.route = self.route, None
        route.fulfill(status=self.status, json=self.payload)


class KaraokeHarness:
    """Route-only application with explicit response and media race controls.

    All data is synthetic. respond() adds an exact same-origin path, not a
    wildcard; queued /tts responses have no provider or audio decoder behind
    them. media() dispatches native-shaped events on the actual #player.
    """

    origin = ORIGIN
    answer_text = "A synthetic Brain answer for the isolated browser harness."

    def __init__(self, context: BrowserContext, artifact_dir: Path, history=None, external=None,
                 real_mic: bool = False):
        self.context = context
        self.artifact_dir = artifact_dir
        self.requests = []
        self.blocked_requests = []
        self.expected_blocks = []
        self.page_errors = []
        self.blocker_errors = []
        self.static_responses = {}
        # Extra response headers per served static path (e.g. {"/": {...}}),
        # so a suite can serve the shell under the real index policy (CSP).
        self.static_headers = {}
        self.tts_replies = []
        self.api = {}
        self.static = static_routes()
        if history is None:
            history = [
                {"role": "user", "text": "A synthetic question.", "ts": "2026-01-01T00:00:00Z"},
                {"role": "brain", "text": self.answer_text, "ts": "2026-01-01T00:00:01Z"},
            ]
        self.respond("/call-history", {"turns": history, "has_more": False}, query=("before", "limit"))
        # The call drawer's formatted reader (call-chat-formatted) fetches
        # the rendered page at boot; the default is the endpoint's fail-soft
        # shape (html/map null, raw text present) so legacy tests keep the
        # raw surface.
        self.respond("/call-history/rendered", {
            "turns": [dict(t, turn_id=f"t{i}", html=None, map=None) for i, t in enumerate(history)],
            "has_more": False,
        }, query=("before", "limit"))
        # Per-call history (S6/S7): the boot-mounted Llamadas section
        # fetches the list; the default keeps it empty for legacy tests.
        self.respond("/calls", {"calls": [], "has_more": False}, query=("before", "limit"))
        self.respond("/herd", [])
        self.respond("/view", {"status": {"active": False}, "screen": None,
                               "transcript": None, "pending": {"detected": False}}, query=("pane_id",))
        self.respond("/conversation", {"pane_id": None, "session_id": None, "agent": None,
                                       "turns": external or [], "window": 20}, query=("pane_id",))
        self.respond("/approval/current", {"approval": None}, query=("session_id",))
        self.respond("/reset", {"ok": True}, method="POST")
        self.respond(
            "/call/start",
            {"call_id": "call-synthetic-1", "started_at": "2026-01-01T00:00:00Z"},
            method="POST",
        )
        self.respond(
            "/call/end",
            {"call_id": "call-synthetic-1", "status": "ended"},
            method="POST",
        )
        # Device pairing (F1 security): the boot /devices poll the
        # pairing card runs. Default keeps every legacy test on the
        # unpaired (unenforced) stance — exactly the pre-F1 behavior.
        self.respond("/devices", {"enforced": False, "current": None, "devices": []})
        # Held Claude hook permissions (f7e S3): the 5s-beat poll the
        # global hold card runs. Default keeps it hidden (nothing held).
        self.respond("/hook/permissions", {"pending": []})
        # f7f S4: every open of the conversation sheet refetches
        # /session/roots for its "Espacios" section. The empty
        # herdr-backed default renders "Sin espacios"; suites that
        # exercise the spaces or the New/Resume sheet override it.
        self.respond("/session/roots", {
            "roots": [], "recents": [], "spaces": [], "harnesses": [],
            "mux": {"name": "herdr", "children": ["herdr"]},
        })
        # PN-09 S1: every open of the conversation sheet also refetches
        # /state for the mux explanation note (ON OPEN, never at boot).
        # The default keeps the older-server stance — no `mux` key, so
        # the note renders nothing and legacy suites keep their traffic
        # budget; suites exercising the mux override it.
        self.respond("/state", {"active": False})
        # Web Push (S5): the boot /push/key poll the Avisos card runs.
        # Default keeps every legacy test on the soft-off stance (no
        # VAPID keys) — the card renders its operator hint and nothing
        # subscribes.
        self.respond("/push/key", {"enabled": False, "public_key": None})
        # POST-08 status cards: the on-demand /quotas + /load fetches
        # the Cuotas/Carga cards run when the Ajustes sheet OPENS
        # (never at boot). Defaults keep the cards honest-but-empty —
        # the exact fail-soft payloads the server ships on a bare
        # install — so suites that open Ajustes never hit blocked
        # traffic.
        self.respond("/quotas", {
            "available": False, "reason": "ai-quotas-not-found",
            "stale": False, "fetched_at": None, "providers": [],
        })
        self.respond("/load", {
            "host": "harness", "available": False,
            "reason": "load metrics read Linux /proc (unavailable on darwin)",
            "alerts": {"configured": 0, "active": 0},
        })
        # POST-04B themes card: the on-demand GET /themes the Temas
        # card runs when the Ajustes sheet OPENS (never at boot).
        # Default ships the four built-in presets — the exact catalog
        # a bare install serves — so suites that open Ajustes never
        # hit blocked traffic.
        self.respond("/themes", {
            "themes": [{**doc, "built_in": True} for doc in BUILT_INS],
            "skipped": [],
        })
        # P132-07 sent-line chips: the on-demand GET /sent the composer
        # reads at its first focus and again after a confirmed send (never
        # at boot). Default: an empty log, so every suite that sends a
        # reply stays inside the fail-closed traffic guard.
        self.respond("/sent", {"pane_id": None, "entries": []}, query=("pane_id", "limit"))
        # S4 update notice: the boot /build poll the updater runs. The
        # 404 default stands the poller down (an older brain predates
        # the endpoint) — exactly the graceful fallback the page ships.
        self.respond("/build", {"detail": "no build endpoint"}, status=404)
        # S3 operator dock: the boot /operator/config fetch the dock
        # runs once the herd names an agent family. The 404 default
        # keeps the dock hidden (no operator TOML on this install).
        self.respond("/operator/config", {"detail": "no operator config"}, status=404,
                     query=("agent",))
        # P132-18 project slash commands: fetched ONLY when the «/»
        # palette opens (never on boot). The 404 default keeps the
        # TOML dock catalog intact for legacy palette tests.
        self.respond("/operator/claude-commands", {"detail": "no claude commands"},
                     status=404, query=("pane_id",))
        # FR-13 shared call context: default payload keeps every legacy
        # test on its locally-minted session (call_id null = no
        # adoption); the desktop/handover tests override these routes
        # with their shared service state.
        self.respond("/call/context", {"call_id": None, "pane_id": None, "revision": 0})
        self.respond(
            "/call/context", {"call_id": None, "pane_id": None, "revision": 0},
            method="POST",
        )
        context.route("**/*", self._route)
        context.route_web_socket("**/*", self._block_socket)
        context.expose_function("__karaokeBlockWebSocket", self._record_blocked_socket)
        if real_mic:
            # The fake-device launch flags from audio_capture_context are
            # real: keep the native getUserMedia instead of the harness
            # rejection. This flag runs BEFORE INIT_SCRIPT.
            context.add_init_script("window.__harnessRealMic = true;")
        context.add_init_script(INIT_SCRIPT)
        self.page = context.new_page()
        self.page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        self.page.on("response", self._response)

    def respond(self, path, payload, *, method="GET", status=200, query=()):
        assert path.startswith("/") and not path.startswith("//")
        assert urlsplit(path).path == path and "#" not in path
        self.api[(method, path)] = (payload, status, set(query))

    def queue_tts(self, *, audio_url=None, payload=None, status=200, defer=False):
        if payload is None:
            payload = {"audio_url": audio_url or f"/audio/fixture-{len(self.tts_replies)}.mp3"}
        reply = TtsReply(payload=payload, status=status, deferred=defer)
        self.tts_replies.append(reply)
        return reply

    def _block(self, route):
        self.blocked_requests.append({"method": route.request.method, "url": route.request.url})
        route.abort("blockedbyclient")

    def _record_blocked_socket(self, url):
        try:
            self.blocked_requests.append({"method": "WEBSOCKET", "url": url})
        except Exception as exc:
            self.blocker_errors.append(f"WebSocket blocker failed for {url}: {exc!r}")
            raise

    def _block_socket(self, route):
        self.blocked_requests.append({"method": "WEBSOCKET", "url": route.url})
        try:
            route.close(code=1008, reason="blocked")
        except Exception as exc:
            self.blocker_errors.append(f"WebSocket blocker failed for {route.url}: {exc!r}")
            raise

    def _route(self, route):
        request = route.request
        self.requests.append(request)
        parsed = urlsplit(request.url)
        if f"{parsed.scheme}://{parsed.netloc}" != self.origin:
            return self._block(route)
        path, method = parsed.path, request.method
        query = set(parse_qs(parsed.query, keep_blank_values=True))
        # PN-08 S1: the app consumes push deep links ON the bare index
        # (?gate=<id>; ?pane_id=<id> predates it). A navigation carrying
        # exactly those boot params is still the shell — anything else
        # stays blocked (fail-closed discipline unchanged). PN-09 S4:
        # relayed pushes also carry the machine name as ?h=<member>,
        # consumed together with pane_id by the same boot.
        deep_link = {"gate", "pane_id", "h"} if path == "/" else set()
        if method == "GET" and path in self.static and query <= {"v"} | deep_link:
            name = self.static[path]
            content_type = {".html": "text/html", ".js": "application/javascript",
                            ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json",
                            # PN-05 S6: the PNG icons are served statics too.
                            ".png": "image/png"}[Path(name).suffix]
            return route.fulfill(
                body=(STATIC / name).read_bytes(),
                content_type=content_type,
                headers=self.static_headers.get(path),
            )
        if (method, path) in self.api:
            payload, status, allowed_query = self.api[(method, path)]
            if query <= allowed_query:
                return route.fulfill(status=status, json=payload)
        if method == "POST" and path == "/tts" and not query:
            reply = next((r for r in self.tts_replies if r.request is None), None)
            if reply is not None:
                reply.request, reply.route = request, route
                if not reply.deferred:
                    reply.release()
                return
        self._block(route)

    def _response(self, response):
        parsed = urlsplit(response.url)
        if f"{parsed.scheme}://{parsed.netloc}" == self.origin and parsed.path in self.static:
            self.static_responses[parsed.path] = response

    def load(self):
        self.page.goto(self.origin + "/", wait_until="load")
        self.page.wait_for_function("() => __karaokeHarness.fetchCalls.includes('/call-history')")
        return self

    def media(self, method, **options):
        return self.page.evaluate(
            "([method, options]) => __karaokeHarness.media[method](options)", [method, options]
        )

    def ignore_fetch_abort(self, enabled=True):
        self.page.evaluate("enabled => { __karaokeHarness.ignoreTtsAbort = enabled; }", enabled)

    def event(self, payload, source=0):
        self.page.evaluate(
            "([payload, index]) => __karaokeHarness.eventSources[index].emit('message', {data: JSON.stringify(payload)})",
            [payload, source],
        )

    def expect_blocked(self, url, *, method="GET"):
        """Declare an intentional negative probe; all other blocked traffic fails."""
        self.expected_blocks.append({"method": method, "url": url})

    def close(self):
        try:
            if not self.page.is_closed():
                self.page.evaluate("() => __karaokeHarness.eventSources.forEach(source => source.close())")
        finally:
            # Closing cancels held routes and destroys in-memory storage/media.
            self.context.close()


def pytest_configure(config):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    config._karaoke_output = Path(tempfile.mkdtemp(prefix="run-", dir=RUNTIME))
    # pytest-playwright may delete its output in a mixed browser/e2e run;
    # keep that cleanup confined to a child, never the harness artifact root.
    config.option.output = str(config._karaoke_output / "playwright-output")


@pytest.fixture(scope="session", autouse=True)
def delete_output_dir():
    """Override pytest-playwright's destructive autouse output cleanup."""


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args, pytestconfig):
    # In a mixed browser+e2e session this fixture instantiates FIRST and the
    # cached session browser outlives the e2e conftest's own launch-args
    # override, so the autoplay flag must ride here too — e2e drives
    # player.play() programmatically (no user gesture) and would otherwise
    # stall on every wait. Harness media tests stub HTMLMediaElement, so the
    # relaxed policy changes nothing for them.
    args = list(browser_type_launch_args.get("args") or [])
    if "--autoplay-policy=no-user-gesture-required" not in args:
        args.append("--autoplay-policy=no-user-gesture-required")
    return {
        **browser_type_launch_args,
        "args": args,
        "downloads_path": str(pytestconfig._karaoke_output / "downloads"),
        "traces_dir": str(pytestconfig._karaoke_output / "traces"),
    }


def pytest_terminal_summary(terminalreporter, config):
    versions = getattr(config, "_karaoke_versions", None)
    if versions:
        terminalreporter.write_line("Harness runtime versions: " + json.dumps(versions))


@pytest.fixture
def karaoke_app(browser, pytestconfig):
    """Factory for T-03's inline synthetic history/response scenarios."""
    harnesses = []

    with ExitStack() as cleanup:
        def create(*, history=None, external=None):
            context = browser.new_context(
                service_workers="block", permissions=[], accept_downloads=False
            )
            # Register immediately so partial fixture setup cannot leak a context.
            cleanup.callback(context.close)
            artifact_dir = Path(tempfile.mkdtemp(prefix="case-", dir=pytestconfig._karaoke_output))
            # In a mixed run other test modules import the real server at
            # collection time; remember it so the isolation check can tell
            # "the harness imported it" from "it was already there".
            server_preloaded = "herdr_brain.server" in sys.modules
            harness = KaraokeHarness(context, artifact_dir, history, external)
            harness.server_preloaded = server_preloaded
            cleanup.callback(harness.close)
            harnesses.append(harness)
            return harness

        yield create
    for harness in harnesses:
        assert harness.blocked_requests == harness.expected_blocks, "Undeclared traffic was blocked"
        assert not harness.page_errors, harness.page_errors
        assert not harness.blocker_errors, harness.blocker_errors


@pytest.fixture
def karaoke_harness(karaoke_app):
    return karaoke_app().load()


@pytest.fixture
def audio_capture_context(browser_type, tmp_path):
    """Real fake-device capture, separate from the legacy mocked-media fixture.

    Generate the canonical speech.wav outside the checkout. The periodic signal
    is deterministic VAD input, not a claim that a speech recognizer heard words.
    MP3 decoding and media events remain native. No physical devices are used.
    """
    assert browser_type.name == "chromium", "Fake capture requires Chromium"
    capture = tmp_path / "speech.wav"
    rate = 48000
    frames = bytearray()
    for index in range(rate * 4):
        # Silence windows make both speech onset and endpointing observable.
        voiced = 0.3 <= index / rate % 2 < 1.1
        value = int(12000 * math.sin(2 * math.pi * 440 * index / rate)) if voiced else 0
        frames.extend(struct.pack("<h", value))
    with wave.open(str(capture), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(frames)
    with browser_type.launch(args=[
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        "--use-file-for-fake-audio-capture=" + str(capture),
    ]) as browser:
        context = browser.new_context(
            permissions=["microphone"], service_workers="block", accept_downloads=False,
        )
        try:
            yield context
        finally:
            context.close()
