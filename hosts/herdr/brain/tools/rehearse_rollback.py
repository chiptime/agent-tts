#!/usr/bin/env python3
"""Rehearses the cutover rollback in a throwaway sandbox (EXT-4).

    python tools/rehearse_rollback.py [--keep]

Real: ``ops_cli`` serve/unserve, an isolated brain server process and
``herdr-tts`` (``--web-url`` and the "Open Web" link it builds). Fake:
tailscale (a JSON state file that runs the commands the verbs print),
herdr, curl (records the push, sends nothing) and the reference panel (a
loopback HTTP server). One ``PASS|FAIL <step>: <evidence>`` line per
step. Exit 0 all passed, 1 a step failed, 2 refused to start.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import os
import pwd
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

BRAIN = Path(__file__).resolve().parents[1]
TTS_HOME = BRAIN.parent / "tts-plugin"
HOST = "rehearsal.tailnet-fake.ts.net"
PANE = "w1:p1"
LIVE_STATE = (".local/state/herdr-brain", ".local/share/herdr-tts", ".config/herdr-tts")
PREFIX = "rr-"
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

FAKE_TAILSCALE = '''\
import json, os, sys
path = os.environ["FAKE_TAILSCALE_STATE"]
with open(path, encoding="utf-8") as handle:
    state = json.load(handle)
args = sys.argv[1:]
if args == ["serve", "status", "--json"]:
    print(json.dumps(state))
    sys.exit(0)
port, off, target = "443", False, None
if args[:1] != ["serve"]:
    sys.exit("fake tailscale: unsupported " + repr(args))
for arg in args[1:]:
    if arg.startswith("--https="):
        port = arg.split("=", 1)[1]
    elif arg == "off":
        off = True
    elif arg.startswith("http://127.0.0.1:"):
        target = arg
    elif arg != "--bg":
        sys.exit("fake tailscale: unsupported " + repr(args))
key = os.environ["FAKE_TAILSCALE_HOST"] + ":" + port
if off:
    if os.environ.get("FAKE_TAILSCALE_INJECT") != "ignore-off":
        state["Web"].pop(key, None)
elif target:
    state["Web"][key] = {"Handlers": {"/": {"Proxy": target}}}
else:
    sys.exit("fake tailscale: no target in " + repr(args))
with open(path, "w", encoding="utf-8") as handle:
    json.dump(state, handle)
'''

FAKE_HERDR = '''\
import json
print(json.dumps({"result": {"agents": [], "panes": [], "workspaces": [],
                             "tabs": [], "snapshot": {}}}))
'''

FAKE_CURL = '''\
import json, os, sys
with open(os.environ["FAKE_CURL_LOG"], "a", encoding="utf-8") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\\n")
print("200", end="")
'''


class Refused(Exception):
    """A safety rule forbids starting."""


def _inside(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def check_temp_root(extra_home: str | None) -> Path:
    """The resolved temp root, refused before anything is created when it
    is not safely outside the real home's live state. ``--live-home`` only
    ADDS a protected home; it never lifts the real one."""
    root = Path(tempfile.gettempdir()).resolve()
    real_home = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    homes = [real_home] + ([Path(extra_home).resolve()] if extra_home else [])
    for home in homes:
        for relative in LIVE_STATE:
            live = (home / relative).resolve()
            if _inside(root, live):
                raise Refused(f"temp root {root} is inside live state {live}")
    if _inside(real_home, root):
        raise Refused(f"temp root {root} holds the real home {real_home}")
    return root


def remove_sandbox(sandbox: Path, root: Path) -> None:
    real_home = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    resolved = sandbox.resolve()
    if not (
        str(sandbox)
        and sandbox.is_absolute()
        and not sandbox.is_symlink()
        and resolved.parent == root
        and resolved.name.startswith(PREFIX)
        and not _inside(real_home, resolved)
    ):
        raise Refused(f"will not remove {sandbox!s}: not a sandbox under {root}")
    shutil.rmtree(resolved)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _ignore_signals() -> None:
    for signum in SIGNALS:
        signal.signal(signum, signal.SIG_IGN)


def _interrupt(_signum, _frame):
    """The first signal interrupts the run; later ones are ignored, so
    none can cut the teardown short."""
    _ignore_signals()
    raise KeyboardInterrupt


@contextlib.contextmanager
def deferred_signals():
    """Holds a signal until the block ends: a resource created inside is
    already owned when the interrupt arrives. Handlers, not a signal
    mask, so a child process inherits nothing."""
    arrived = []
    previous = {
        signum: signal.signal(signum, lambda signum, _frame: arrived.append(signum))
        for signum in SIGNALS
    }
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)
        if arrived:
            _interrupt(arrived[0], None)


class Reference:
    """The reference panel: a loopback server that says who it is."""

    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 — http.server's name
                body = f"reference-panel {self.path}".encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self._handler = Handler
        self._server = None
        self.port = 0

    def start(self) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), self._handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    @property
    def target(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class Rehearsal:
    def __init__(self, sandbox: Path, python: str, inject: str | None):
        self.sandbox = sandbox
        self.python = python
        self.inject = inject
        self.failed = 0
        self.brain = None
        self.reference = Reference()
        self.brain_port = free_port()
        self.brain_target = f"http://127.0.0.1:{self.brain_port}"
        dirs = {
            name: sandbox / name
            for name in ("home", "tmp", "config", "state", "data", "cache",
                         "run", "brain", "bin")
        }
        for path in dirs.values():
            path.mkdir(mode=0o700)
        self.state_dir = dirs["brain"]
        self.config_env = dirs["config"] / "herdr-tts" / "config.env"
        self.tailscale_state = sandbox / "tailscale.json"
        self.tailscale_state.write_text('{"Web": {}}', encoding="utf-8")
        self.curl_log = sandbox / "curl.jsonl"
        for name, source in (("tailscale", FAKE_TAILSCALE), ("herdr", FAKE_HERDR),
                             ("curl", FAKE_CURL)):
            self._fake(dirs["bin"], name, source)
        # herdr-tts bootstraps a venv when this interpreter is missing.
        venv_bin = dirs["data"] / "herdr-tts" / "venv" / "bin"
        venv_bin.mkdir(parents=True)
        self._executable(venv_bin / "python", "#!/bin/sh\nexit 0\n")
        dead = "127.0.0.1:9"
        self.env = {
            "PATH": f"{dirs['bin']}:/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "HOME": str(dirs["home"]),
            "TMPDIR": str(dirs["tmp"]),
            "XDG_CONFIG_HOME": str(dirs["config"]),
            "XDG_STATE_HOME": str(dirs["state"]),
            "XDG_DATA_HOME": str(dirs["data"]),
            "XDG_CACHE_HOME": str(dirs["cache"]),
            "XDG_RUNTIME_DIR": str(dirs["run"]),
            "PYTHONPATH": str(BRAIN / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "HERDR_BRAIN_STATE_DIR": str(self.state_dir),
            "HERDR_BRAIN_PORT": str(self.brain_port),
            "HERDR_BRAIN_HOST": "127.0.0.1",
            "HERDR_BRAIN_STT_BACKEND": "builtin",
            "HERDR_BRAIN_STT_WARMUP": "0",
            "HERDR_BRAIN_LOADMON": "off",
            "HERDR_BRAIN_OPENCODE_URL": f"http://{dead}",
            "HERDR_BRAIN_WHISPER_WS_URL": f"ws://{dead}/ws",
            "HERDR_BRAIN_WHISPER_HEALTH_URL": f"http://{dead}/health",
            "HERDR_BIN": str(dirs["bin"] / "herdr"),
            "HERDR_SOCKET_PATH": str(dirs["run"] / "herdr.sock"),
            "HERDR_TTS_HOME": str(TTS_HOME),
            "HERDR_ONBOARDING_NO_FIRST_RUN": "1",
            "HERDR_TTS_DAEMON_PID_FILE": str(dirs["run"] / "tts-daemon.pid"),
            "HERDR_TTS_LOCK_FILE": str(dirs["run"] / "playing.lock"),
            "HERDR_TTS_PID_FILE": str(dirs["run"] / "player.pid"),
            "HERDR_TTS_IPC_SOCKET": str(dirs["run"] / "player.sock"),
            "HERDR_TTS_SNOOZE_FILE": str(dirs["run"] / "snooze.json"),
            "HERDR_TTS_WATCHER_LOCK_DIR": str(dirs["run"]),
            "FAKE_TAILSCALE_STATE": str(self.tailscale_state),
            "FAKE_TAILSCALE_HOST": HOST,
            "FAKE_TAILSCALE_INJECT": inject or "",
            "FAKE_CURL_LOG": str(self.curl_log),
        }
        self._seed_brain_state()

    @staticmethod
    def _executable(path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8")
        path.chmod(0o700)

    def _fake(self, bin_dir: Path, name: str, source: str) -> None:
        script = bin_dir / f"{name}.py"
        script.write_text(source, encoding="utf-8")
        self._executable(
            bin_dir / name,
            f"#!/bin/sh\nexec {shlex.quote(self.python)} {shlex.quote(str(script))}"
            ' "$@"\n',
        )

    def _seed_brain_state(self) -> None:
        """Synthetic push subscription and device registry: state the
        rollback must not touch."""
        endpoint = "https://push.invalid/synthetic"
        seeds = {
            "push-subscriptions.json": {"version": 1, "subscriptions": {endpoint: {
                "endpoint": endpoint,
                "keys": {"p256dh": "synthetic-p256dh", "auth": "synthetic-auth"},
                "created_at": 1.0, "device": "rehearsal-phone",
                "user_agent": "rehearsal", "failures": 0, "last_success": None,
            }}},
            "paired-devices.json": {"devices": [{
                "label": "rehearsal-phone",
                "tokenHash": hashlib.sha256(b"synthetic").hexdigest(),
                "createdAt": 1.0, "lastSeenAt": 1.0,
            }]},
        }
        for name, payload in seeds.items():
            path = self.state_dir / name
            path.write_text(json.dumps(payload), encoding="utf-8")
            path.chmod(0o600)

    # ── processes ──────────────────────────────────────────────────────

    def run(self, argv, **kwargs) -> subprocess.CompletedProcess:
        return subprocess.run(
            argv, env=self.env, cwd=self.sandbox, capture_output=True,
            text=True, timeout=30, **kwargs,
        )

    def ops(self, *args) -> subprocess.CompletedProcess:
        return self.run([self.python, "-m", "herdr_brain.ops_cli", *args])

    def tailscale(self, command: str) -> None:
        argv = shlex.split(command)
        proc = self.run([str(self.sandbox / "bin" / argv[0]), *argv[1:]])
        if proc.returncode != 0:
            raise RuntimeError(f"{command}: {proc.stderr.strip()}")

    def status_file(self) -> str:
        """``tailscale serve status --json``, recorded like the operator does."""
        proc = self.run([str(self.sandbox / "bin" / "tailscale"),
                         "serve", "status", "--json"])
        path = self.sandbox / "serve-status.json"
        path.write_text(proc.stdout, encoding="utf-8")
        return str(path)

    def apply(self, *args) -> str:
        """Runs a serve/unserve verb, then EXACTLY the command it printed."""
        proc = self.ops(*args)
        lines = proc.stdout.splitlines()
        printed = [
            lines[i + 1].strip() for i, line in enumerate(lines[:-1])
            if line.endswith("run this yourself:")
        ]
        if proc.returncode != 0 or len(printed) != 1:
            raise RuntimeError(
                f"{' '.join(args)}: exit {proc.returncode}, printed {printed}, "
                f"{proc.stderr.strip()}"
            )
        self.tailscale(printed[0])
        return printed[0]

    def start_brain(self) -> None:
        log = (self.sandbox / "brain.log").open("wb")
        with log, deferred_signals():
            self.brain = subprocess.Popen(
                [self.python, "-m", "herdr_brain.server"], env=self.env,
                cwd=self.sandbox, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and self.brain.poll() is None:
            try:
                if self.get(self.brain_target + "/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.1)
        tail = (self.sandbox / "brain.log").read_text(errors="replace")[-2000:]
        raise RuntimeError(f"the brain did not answer /health: {tail}")

    def stop(self) -> None:
        """The brain first: it is the one that would outlive this process."""
        if self.brain is not None:
            try:
                os.killpg(self.brain.pid, signal.SIGTERM)
                self.brain.wait(timeout=10)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.brain.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.brain.wait(timeout=10)
        self.reference.stop()

    # ── observation ────────────────────────────────────────────────────

    @staticmethod
    def get(url: str):
        """One loopback GET, redirects not followed."""
        parts = urlsplit(url)
        if parts.hostname != "127.0.0.1":
            raise RuntimeError(f"refusing a non-loopback request: {url}")
        conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5)
        try:
            conn.request("GET", parts.path or "/")
            response = conn.getresponse()
            body = response.read().decode("utf-8", "replace")
            return response.status, response.headers.get("Location"), body
        finally:
            conn.close()

    def mapping(self, port: int):
        web = json.loads(self.tailscale_state.read_text(encoding="utf-8"))["Web"]
        entry = web.get(f"{HOST}:{port}")
        return entry["Handlers"]["/"]["Proxy"] if entry else None

    def tailnet_get(self, url: str):
        """What a tailnet client gets: the fake front door proxies the
        URL's port to the mapped loopback target."""
        parts = urlsplit(url)
        target = self.mapping(parts.port or 443) if parts.hostname == HOST else None
        if target is None:
            return None, None, f"nothing is served at {url}"
        return self.get(target + (parts.path or "/"))

    def who(self, port: int) -> str:
        """Who answers on a tailnet port, asked through the front door."""
        status, _location, body = self.tailnet_get(f"https://{HOST}:{port}/health")
        if status is None:
            return "nobody"
        if body.startswith("reference-panel"):
            return "reference"
        if status == 200 and '"status"' in body and self.mapping(port) == self.brain_target:
            return "brain"
        return f"unknown ({status})"

    def brain_files(self) -> dict:
        return {
            str(path.relative_to(self.state_dir)):
                hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(self.state_dir.rglob("*")) if path.is_file()
        }

    def open_web_url(self) -> str:
        """The "Open Web" link of a real ``send_ntfy_push``, built from the
        persisted WEB_URL. curl is the fake: the push goes nowhere."""
        self.curl_log.write_text("", encoding="utf-8")
        script = (
            'source "$1"; NTFY_TOPIC=rehearsal; NTFY_SERVER=http://127.0.0.1:9; '
            'send_ntfy_push "$2" agent done'
        )
        proc = self.run(["bash", "-c", script, "rehearsal",
                         str(TTS_HOME / "bin" / "herdr-tts"), PANE])
        for line in self.curl_log.read_text(encoding="utf-8").splitlines():
            for arg in json.loads(line):
                if arg.startswith("Actions: view, "):
                    return arg.split(";", 1)[0].rsplit(", ", 1)[1]
        raise RuntimeError(f"no Open Web action was pushed: {proc.stderr.strip()}")

    def set_web_url(self, url: str) -> None:
        proc = self.run([str(TTS_HOME / "bin" / "herdr-tts"), "--web-url", url])
        if proc.returncode != 0:
            raise RuntimeError(f"herdr-tts --web-url: {proc.stderr.strip()}")
        if f'WEB_URL="{url}"' not in self.config_env.read_text(encoding="utf-8"):
            raise RuntimeError(f"{self.config_env} does not persist {url}")

    # ── steps ──────────────────────────────────────────────────────────

    def step(self, name: str, check) -> None:
        """``check`` returns ``(ok, evidence)``; a crash is a FAIL."""
        try:
            ok, evidence = check()
        except Exception as exc:  # noqa: BLE001 — every step reports
            ok, evidence = False, f"{type(exc).__name__}: {exc}"
        self.failed += not ok
        print(f"{'PASS' if ok else 'FAIL'} {name}: {' '.join(str(evidence).split())}",
              flush=True)

    def ownership(self, want_443: str, want_8443: str):
        got = self.who(443), self.who(8443)
        return got == (want_443, want_8443), f"443={got[0]} 8443={got[1]}"

    def front_door(self, port: int, root: bool, command: str):
        path = self.state_dir / "front-door.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        mode = stat.S_IMODE(path.stat().st_mode)
        want = {"version": 1, "target": self.brain_target,
                "target_port": self.brain_port, "port": port, "root": root,
                "command": command}
        got = {key: record.get(key) for key in want}
        return (got == want and mode == 0o600,
                f"mode={mode:04o} {json.dumps(record, sort_keys=True)}")

    def refusal(self, status: str, reason: str):
        proc = self.ops("unserve", "--root", "--serve-status", status)
        output = proc.stdout + proc.stderr
        if self.inject == "damage-on-refusal":
            with (self.state_dir / "push-subscriptions.json").open("a") as store:
                store.write(" ")
        ok = (proc.returncode != 0 and reason in proc.stderr
              and "--https=443 off" not in output)
        return ok, f"exit={proc.returncode}, no off command, {proc.stderr.strip()}"

    def open_web_reaches(self, owner: str):
        url = self.open_web_url()
        status, location, body = self.tailnet_get(url)
        if owner == "reference":
            ok = status == 200 and body.startswith("reference-panel /pane/")
            seen = body[:60]
        else:
            ok = status == 302 and location == "/?pane_id=w1%3Ap1"
            seen = f"Location: {location}"
        return ok, f"{url} -> {status} {seen}"

    def brain_health(self, port: int):
        status, _location, body = self.tailnet_get(f"https://{HOST}:{port}/health")
        ok = status == 200 and json.loads(body).get("status") == "ok"
        return ok, f"https://{HOST}:{port}/health -> {status} {body}"

    def pane_redirect(self):
        url = f"https://{HOST}/pane/{PANE}"
        status, location, _body = self.tailnet_get(url)
        return (status == 302 and location == "/?pane_id=w1%3Ap1",
                f"{url} -> {status} Location: {location}")

    def play(self) -> None:
        self.reference.start()
        self.start_brain()
        commands = {}

        def applied(key, *args):
            try:
                commands[key] = self.apply(*args)
            except Exception as exc:  # noqa: BLE001 — surfaces in the next step
                print(f"FAIL {key}: {exc}", flush=True)
                self.failed += 1

        # Coexistence: the reference owns the root, the brain is on 8443.
        self.tailscale(f"tailscale serve --bg {self.reference.target}")
        applied("serve-8443", "serve", "--https=8443")
        self.step("coexistence-ownership",
                  lambda: self.ownership("reference", "brain"))
        self.step("coexistence-front-door",
                  lambda: self.front_door(8443, False, commands["serve-8443"]))
        # Baseline: taken before the refusals, which must damage nothing.
        before = self.brain_files()
        self.step("refuse-foreign-root",
                  lambda: self.refusal(self.status_file(), "refusing to retire"))
        garbage = self.sandbox / "unreadable-status"
        garbage.write_text("not json {", encoding="utf-8")
        self.step("refuse-unreadable-status",
                  lambda: self.refusal(str(garbage), "ownership cannot be proven"))
        refused = self.brain_files()

        # Cutover: the brain takes the root and the reference is retired.
        applied("serve-root", "serve", "--root", "--serve-status", self.status_file())
        self.reference.stop()
        self.step("cutover-ownership", lambda: self.ownership("brain", "brain"))
        self.step("cutover-front-door",
                  lambda: self.front_door(443, True, commands["serve-root"]))
        self.step("cutover-health", lambda: self.brain_health(443))
        self.step("cutover-pane-redirect", self.pane_redirect)

        def cutover_open_web():
            # The brain's 8443 URL, so the rollback has a value to replace.
            self.set_web_url(f"https://{HOST}:8443")
            return self.open_web_reaches("brain")

        self.step("cutover-open-web", cutover_open_web)

        # Rollback.
        cutover = self.brain_files()

        def unserve_root():
            command = self.apply("unserve", "--root", "--serve-status",
                                 self.status_file())
            ok, evidence = self.ownership("nobody", "brain")
            return ok, f"ran `{command}`: {evidence}"

        self.step("rollback-unserve-root", unserve_root)

        def reference_root():
            self.reference.start()
            self.tailscale(f"tailscale serve --bg {self.reference.target}")
            return self.ownership("reference", "brain")

        self.step("rollback-reference-root", reference_root)

        def rollback_open_web():
            self.set_web_url(f"https://{HOST}")
            return self.open_web_reaches("reference")

        self.step("rollback-open-web", rollback_open_web)
        untouched = self.brain_files()
        applied("serve-8443-again", "serve", "--https=8443")
        self.step("rollback-brain-answers", lambda: self.brain_health(8443))

        def state_unchanged():
            after = self.brain_files()

            def differs(old, new, rewritten=()):
                return {name for name in old
                        if name not in rewritten and new.get(name) != old[name]}

            # `serve` rewrites its record by design (cutover, final
            # re-serve); across those two it is the only exception.
            record = ("front-door.json",)
            changed = sorted(
                differs(before, refused)
                | differs(cutover, untouched)
                | differs(before, after, record)
            )
            seeded = {"push-subscriptions.json", "paired-devices.json",
                      "front-door.json"}
            return (not changed and seeded <= set(before),
                    f"{len(before)} files ({', '.join(before)}); changed: "
                    f"{', '.join(changed) or 'none'} (front-door.json compared "
                    "only where no `serve` ran)")

        self.step("rollback-state-unchanged", state_unchanged)
        self.step("rollback-ownership",
                  lambda: self.ownership("reference", "brain"))
        self.step("rollback-front-door",
                  lambda: self.front_door(8443, False, commands["serve-8443-again"]))


def teardown(rehearsal, sandbox: Path, root: Path, keep: bool) -> None:
    """Stops the processes, then removes the sandbox — never while the
    brain is still alive."""
    try:
        if rehearsal is not None:
            rehearsal.stop()
    finally:
        brain = rehearsal.brain if rehearsal is not None else None
        if keep or (brain is not None and brain.poll() is None):
            print(f"sandbox kept: {sandbox}")
        else:
            remove_sandbox(sandbox, root)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true",
                        help="keep the sandbox and print its path")
    parser.add_argument("--python", help="interpreter that imports herdr_brain "
                        "(default: .venv/bin/python, else this one)")
    parser.add_argument("--inject", choices=["ignore-off", "damage-on-refusal"],
                        help="break a fake on purpose: the run must FAIL")
    parser.add_argument("--live-home", help="an extra home whose live state is "
                        "refused (the real home always is)")
    args = parser.parse_args(argv)
    try:
        root = check_temp_root(args.live_home)
    except Refused as exc:
        print(f"refusing to start: {exc}", file=sys.stderr)
        return 2
    venv = BRAIN / ".venv" / "bin" / "python"
    python = args.python or (str(venv) if venv.is_file() else sys.executable)
    for signum in SIGNALS:
        signal.signal(signum, _interrupt)
    sandbox = rehearsal = None
    try:
        try:
            with deferred_signals():
                sandbox = Path(tempfile.mkdtemp(prefix=PREFIX, dir=root))
            rehearsal = Rehearsal(sandbox, python, args.inject)
            rehearsal.play()
        finally:
            # A signal landing before this takes effect raises once, and
            # the `finally` below still tears everything down.
            try:
                _ignore_signals()
            finally:
                if sandbox is not None:
                    teardown(rehearsal, sandbox, root, args.keep)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 — a broken run is a FAIL
        print(f"FAIL rehearsal: {type(exc).__name__}: {exc}", flush=True)
        return 1
    print(f"{'FAILED' if rehearsal.failed else 'PASSED'}: "
          f"{rehearsal.failed} step(s) failed")
    return 1 if rehearsal.failed else 0


if __name__ == "__main__":
    sys.exit(main())
