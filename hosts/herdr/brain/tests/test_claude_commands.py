"""Bounded `.claude/commands` discovery (P132-17a): Collie-parity slash
command discovery with strict symlink containment, hard resource caps
(200 commands / 64 KiB files / 256 dir entries / depth 4), outbound
masking on frontmatter fields, and a 30 s TTL cache.

Every test injects its own `home_dir`/`cwd` fixtures — the real `$HOME`
is never read.
"""

from __future__ import annotations

import builtins
import os
from pathlib import Path

import pytest

from herdr_brain import claude_commands as cc
from herdr_brain.claude_commands import (
    MAX_COMMANDS,
    MAX_DEPTH,
    MAX_DIR_ENTRIES,
    MAX_FILE_BYTES,
    discover_commands,
)

# ── fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def masking_on(monkeypatch):
    """Deterministic masking: the switch carries an explicit on value."""
    monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "1")


def write_cmd(root: Path, rel: str, description: str = "", hint: str = "", body: str = "Do it.") -> Path:
    """Write one command file under `root` (e.g. `.claude/commands`)."""
    front = ["---"]
    if description:
        front.append(f"description: {description}")
    if hint:
        front.append(f'argument-hint: "{hint}"')
    front.append("---")
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(front) + "\n" + body + "\n", encoding="utf-8")
    return path


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / ".claude" / "commands").mkdir(parents=True)
    return repo


def make_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    (home / ".claude" / "commands").mkdir(parents=True)
    return home


def names(entries: list) -> list:
    return [e["name"] for e in entries]


def find(entries: list, name: str) -> dict | None:
    for e in entries:
        if e["name"] == name:
            return e
    return None


# ── open spy: observes every file the discovery opens/reads ──────────────────


class _SpyFile:
    def __init__(self, fh, path, events):
        self._fh = fh
        self._path = os.fspath(path)
        self._events = events

    def read(self, size=-1):
        data = self._fh.read(size)
        self._events["read_bytes"].append((self._path, len(data)))
        return data

    def __enter__(self):
        self._fh.__enter__()
        return self

    def __exit__(self, *exc):
        return self._fh.__exit__(*exc)

    def close(self):
        self._fh.close()


@pytest.fixture
def open_spy(monkeypatch):
    events: dict = {"opened": [], "read_bytes": []}
    real_open = builtins.open

    def spy_open(file, mode="r", *args, **kwargs):
        events["opened"].append(os.fspath(file))
        fh = real_open(file, mode, *args, **kwargs)
        if "b" in mode:
            return _SpyFile(fh, file, events)
        return fh

    monkeypatch.setattr(builtins, "open", spy_open)
    return events


# ── constants (brief verbatim) ───────────────────────────────────────────────


def test_constants_match_the_brief():
    assert MAX_COMMANDS == 200
    assert MAX_FILE_BYTES == 64 * 1024
    assert MAX_DIR_ENTRIES == 256
    assert MAX_DEPTH == 4


# ── S1: bounded discovery + frontmatter + precedence ─────────────────────────


def test_project_command_discovered_with_frontmatter(tmp_path):
    repo = make_repo(tmp_path)
    write_cmd(repo / ".claude" / "commands", "deploy.md", description="Ship the build", hint="[env]")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    row = find(out, "deploy")
    assert row is not None
    assert row == {
        "name": "deploy",
        "description": "Ship the build",
        "argument_hint": "[env]",
        "scope": "project",
    }


def test_nested_subdirectory_becomes_colon_name(tmp_path):
    repo = make_repo(tmp_path)
    write_cmd(repo / ".claude" / "commands", "frontend/component.md", description="Component")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert names(out) == ["frontend:component"]
    assert out[0]["scope"] == "project"


def test_user_commands_via_injected_home_only(tmp_path):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    write_cmd(home / ".claude" / "commands", "greet.md", description="Say hi")
    out = discover_commands(cwd=repo, harness=None, home_dir=home)
    row = find(out, "greet")
    assert row is not None
    assert row["scope"] == "user"
    assert row["description"] == "Say hi"


def test_harness_family_adds_user_root(tmp_path):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    write_cmd(home / ".claude" / "commands", "greet.md", description="Claude one")
    write_cmd(home / ".opencode" / "commands", "oc.md", description="OpenCode one")
    out = discover_commands(cwd=repo, harness="opencode", home_dir=home)
    assert find(out, "oc") is not None
    assert find(out, "greet") is not None


def test_project_overrides_user_on_name_collision(tmp_path):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    write_cmd(home / ".claude" / "commands", "deploy.md", description="User deploy")
    write_cmd(repo / ".claude" / "commands", "deploy.md", description="Project deploy")
    out = discover_commands(cwd=repo, home_dir=home)
    assert len(out) == 1
    assert out[0]["scope"] == "project"
    assert out[0]["description"] == "Project deploy"


def test_empty_and_missing_dirs_return_empty_list(tmp_path):
    repo = make_repo(tmp_path)  # commands dir exists but is empty
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")  # home missing entirely
    assert out == []
    out = discover_commands(cwd=tmp_path / "nowhere", home_dir=tmp_path / "nowhere-home")
    assert out == []


def test_frontmatter_free_file_included_with_empty_fields(tmp_path):
    repo = make_repo(tmp_path)
    plain = repo / ".claude" / "commands" / "plain.md"
    plain.write_text("Just do the thing.\n", encoding="utf-8")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert find(out, "plain") == {
        "name": "plain",
        "description": "",
        "argument_hint": "",
        "scope": "project",
    }


def test_output_sorted_deterministically(tmp_path):
    repo = make_repo(tmp_path)
    for name in ("zeta", "alpha", "mid"):
        write_cmd(repo / ".claude" / "commands", f"{name}.md", description=name)
    write_cmd(repo / ".claude" / "commands", "sub/nested.md", description="n")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert names(out) == ["alpha", "mid", "sub:nested", "zeta"]


def test_invalid_harness_name_is_ignored(tmp_path):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    write_cmd(home / ".claude" / "commands", "greet.md", description="Say hi")
    out = discover_commands(cwd=repo, harness="../../evil", home_dir=home)
    assert names(out) == ["greet"]


def test_recursion_depth_bounded_at_max_depth(tmp_path):
    repo = make_repo(tmp_path)
    deep = repo / ".claude" / "commands" / "a" / "b" / "c" / "d"
    write_cmd(deep, "e.md", description="At depth limit")
    write_cmd(deep / "e", "f.md", description="Too deep")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert names(out) == ["a:b:c:d:e"]


# ── S2: symlink containment ──────────────────────────────────────────────────


def test_symlinked_file_outside_root_never_listed_nor_read(tmp_path, open_spy):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = write_cmd(outside, "secret.md", description="OUTSIDE-CANARY-DESC")
    link = repo / ".claude" / "commands" / "stolen.md"
    link.symlink_to(secret)
    out = discover_commands(cwd=repo, home_dir=home)
    assert names(out) == []
    assert "OUTSIDE-CANARY-DESC" not in {e["description"] for e in out}
    assert not any(str(secret) in p for p in open_spy["opened"])


def test_symlinked_subdirectory_outside_root_never_walked(tmp_path, open_spy):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    outside = tmp_path / "outside-dir"
    write_cmd(outside, "hidden.md", description="OUTSIDE-DIR-CANARY")
    (repo / ".claude" / "commands" / "escape").symlink_to(outside, target_is_directory=True)
    out = discover_commands(cwd=repo, home_dir=home)
    assert names(out) == []
    assert not any("hidden.md" in p for p in open_spy["opened"])


def test_dangling_symlink_skipped_without_error(tmp_path):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    (repo / ".claude" / "commands" / "dangling.md").symlink_to(tmp_path / "gone.md")
    write_cmd(repo / ".claude" / "commands", "real.md", description="Real")
    out = discover_commands(cwd=repo, home_dir=home)
    assert names(out) == ["real"]


def test_contained_symlink_alias_dir_not_walked_twice(tmp_path):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    base = repo / ".claude" / "commands"
    write_cmd(base, "a/real.md", description="Real")
    (base / "b").symlink_to(base / "a", target_is_directory=True)
    out = discover_commands(cwd=repo, home_dir=home)
    assert names(out) == ["a:real"]


# ── S3: resource caps + fail-soft ────────────────────────────────────────────


def test_command_cap_stops_at_200(tmp_path):
    repo = make_repo(tmp_path)
    base = repo / ".claude" / "commands"
    for i in range(MAX_COMMANDS + 10):
        write_cmd(base, f"cmd{i:03d}.md", description=f"Command {i}")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert len(out) == MAX_COMMANDS
    assert find(out, "cmd000") is not None
    assert find(out, "cmd209") is None


def test_big_file_reads_only_bounded_prefix(tmp_path, open_spy):
    repo = make_repo(tmp_path)
    big = repo / ".claude" / "commands" / "big.md"
    big.write_text(
        "---\ndescription: Big one\nargument-hint: \"[x]\"\n---\n" + "x" * (200 * 1024) + "\n",
        encoding="utf-8",
    )
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    row = find(out, "big")
    assert row is not None
    assert row["description"] == "Big one"
    md_reads = [n for path, n in open_spy["read_bytes"] if path.endswith(".md")]
    assert md_reads and max(md_reads) <= MAX_FILE_BYTES


def test_frontmatter_never_closing_within_bounded_read_is_skipped(tmp_path):
    repo = make_repo(tmp_path)
    broken = repo / ".claude" / "commands" / "broken.md"
    broken.write_text("---\ndescription: never closed\n" + "y" * (100 * 1024) + "\n", encoding="utf-8")
    write_cmd(repo / ".claude" / "commands", "ok.md", description="Ok")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert names(out) == ["ok"]


class _CountingScandir:
    """`os.scandir` stand-in: deterministic (name-sorted) order, counts consumed entries."""

    def __init__(self, path):
        self._entries = sorted(os.scandir(path), key=lambda e: e.name)
        self.consumed = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return self

    def __next__(self):
        if self.consumed >= len(self._entries):
            raise StopIteration
        entry = self._entries[self.consumed]
        self.consumed += 1
        return entry


@pytest.fixture
def counting_scandir(monkeypatch):
    """Patch the module's `os.scandir`; returns the list of every opened scan."""
    import types

    opened: list = []

    def scandir(path):
        scan = _CountingScandir(path)
        opened.append(scan)
        return scan

    monkeypatch.setattr(cc, "os", types.SimpleNamespace(scandir=scandir))
    return opened


def test_dir_entry_cap_stops_at_256(tmp_path, counting_scandir):
    repo = make_repo(tmp_path)
    base = repo / ".claude" / "commands"
    for i in range(20):
        write_cmd(base, f"cmd{i:03d}.md", description=f"Command {i}")
    for i in range(MAX_DIR_ENTRIES - 20):  # filler entries, not commands
        (base / f"filler{i:03d}.txt").write_text("x", encoding="utf-8")
    for i in range(40):  # sorts after the fillers: beyond the entry cap
        write_cmd(base, f"zcmd{i:03d}.md", description="Beyond cap")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    got = names(out)
    assert len(got) == 20
    assert not any(n.startswith("zcmd") for n in got)


def test_directory_bomb_never_consumes_more_than_the_entry_cap(tmp_path, counting_scandir):
    repo = make_repo(tmp_path)
    base = repo / ".claude" / "commands"
    for i in range(MAX_DIR_ENTRIES + 44):  # 300 entries in one directory
        (base / f"f{i:03d}.txt").write_text("x", encoding="utf-8")
    discover_commands(cwd=repo, home_dir=tmp_path / "home")
    bomb = max(counting_scandir, key=lambda scan: len(scan._entries))
    assert len(bomb._entries) == MAX_DIR_ENTRIES + 44
    assert bomb.consumed <= MAX_DIR_ENTRIES


def test_self_referential_symlink_loop_skipped_without_crash(tmp_path):
    repo = make_repo(tmp_path)
    home = make_home(tmp_path)
    base = repo / ".claude" / "commands"
    (base / "loop.md").symlink_to(base / "loop.md")  # loop.md -> loop.md
    write_cmd(base, "real.md", description="Real")
    out = discover_commands(cwd=repo, home_dir=home)
    assert names(out) == ["real"]


def test_unreadable_file_skipped_without_crash(tmp_path):
    repo = make_repo(tmp_path)
    base = repo / ".claude" / "commands"
    locked = write_cmd(base, "locked.md", description="Locked")
    write_cmd(base, "ok.md", description="Ok")
    locked.chmod(0o000)
    try:
        out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
        assert names(out) == ["ok"]
    finally:
        locked.chmod(0o644)


def test_invalid_utf8_file_skipped_without_crash(tmp_path):
    repo = make_repo(tmp_path)
    base = repo / ".claude" / "commands"
    (base / "binary.md").write_bytes(b"---\ndescription: \xff\xfe broken\n---\nbody\n")
    write_cmd(base, "ok.md", description="Ok")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert names(out) == ["ok"]


def test_lenient_frontmatter_ignores_unknown_lines(tmp_path):
    repo = make_repo(tmp_path)
    base = repo / ".claude" / "commands"
    weird = base / "weird.md"
    weird.write_text(
        "---\nsome-future-key: whatever\ndescription: Still parsed\nnot-a-kv-line\n---\nbody\n",
        encoding="utf-8",
    )
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    row = find(out, "weird")
    assert row is not None
    assert row["description"] == "Still parsed"


# ── S4: outbound masking + 30 s TTL cache ────────────────────────────────────

PROVIDER_KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2"  # 24 chars after prefix


def test_secret_in_description_is_masked(tmp_path):
    repo = make_repo(tmp_path)
    write_cmd(repo / ".claude" / "commands", "leaky.md", description=f"Uses {PROVIDER_KEY} today")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    row = find(out, "leaky")
    assert row is not None
    assert PROVIDER_KEY not in row["description"]
    assert "[masked" in row["description"]


def test_secret_in_argument_hint_is_masked(tmp_path):
    repo = make_repo(tmp_path)
    write_cmd(repo / ".claude" / "commands", "hinted.md", description="Hi", hint=f"key={PROVIDER_KEY}")
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    row = find(out, "hinted")
    assert row is not None
    assert PROVIDER_KEY not in row["argument_hint"]
    assert "[masked" in row["argument_hint"]


def test_description_masked_before_truncated_at_200(tmp_path):
    repo = make_repo(tmp_path)
    long_secret = f"head {PROVIDER_KEY} " + "z" * 300
    write_cmd(repo / ".claude" / "commands", "long.md", description=long_secret)
    out = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    row = find(out, "long")
    assert row is not None
    assert len(row["description"]) <= 200
    assert PROVIDER_KEY not in row["description"]
    assert "[masked" in row["description"]


class FrozenClock:
    """Deterministic clock advanced explicitly by the test."""

    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_cache_hits_within_ttl_and_refreshes_after_30s(tmp_path):
    repo = make_repo(tmp_path)
    write_cmd(repo / ".claude" / "commands", "a.md", description="A")
    clock = FrozenClock()
    cache = cc.ClaudeCommandCache(ttl_s=30.0, clock=clock)
    key = cc.cache_key(repo, None, tmp_path / "home")
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        return discover_commands(cwd=repo, home_dir=tmp_path / "home")

    first = cache.get_or_load(key, loader)
    assert calls["n"] == 1
    clock.advance(29.0)
    assert cache.get_or_load(key, loader) is first
    assert calls["n"] == 1
    clock.advance(1.0)  # exactly 30 s elapsed: expired
    refreshed = cache.get_or_load(key, loader)
    assert refreshed is not first
    assert calls["n"] == 2


def test_cache_keys_do_not_collide():
    clock = FrozenClock()
    cache = cc.ClaudeCommandCache(clock=clock)
    a = cache.get_or_load(cc.cache_key(Path("/a"), None, None), lambda: [{"name": "a"}])
    b = cache.get_or_load(cc.cache_key(Path("/b"), "codex", Path("/h")), lambda: [{"name": "b"}])
    assert a != b
    assert cache.get_or_load(cc.cache_key(Path("/a"), None, None), lambda: [{"name": "reload"}]) == a


def test_cache_key_normalizes_harness():
    assert cc.cache_key(None, " OpenCode ", None) == cc.cache_key(None, "opencode", None)
    assert cc.cache_key(Path("/w"), None, Path("/h")) == ("/w", "", "/h")


def _loader_for(loads: list, tag: str):
    def loader():
        loads.append(tag)
        return [{"name": tag}]

    return loader


def test_cache_evicts_oldest_key_beyond_cap():
    clock = FrozenClock()
    cache = cc.ClaudeCommandCache(clock=clock, max_entries=2)
    loads: list = []
    cache.get_or_load(("k1", "", ""), _loader_for(loads, "k1"))
    clock.advance(1.0)
    cache.get_or_load(("k2", "", ""), _loader_for(loads, "k2"))
    clock.advance(1.0)
    cache.get_or_load(("k3", "", ""), _loader_for(loads, "k3"))  # k1 is the oldest: evicted
    assert loads == ["k1", "k2", "k3"]
    cache.get_or_load(("k1", "", ""), _loader_for(loads, "k1-again"))  # evicted: reloads
    assert loads == ["k1", "k2", "k3", "k1-again"]


def test_cache_hit_refreshes_recency_lru():
    """cap=2: insert a, insert b, hit a, insert c -> b evicted, a remains."""
    clock = FrozenClock()
    cache = cc.ClaudeCommandCache(clock=clock, max_entries=2)
    loads: list = []
    a, b, c = ("a", "", ""), ("b", "", ""), ("c", "", "")
    cache.get_or_load(a, _loader_for(loads, "a"))
    cache.get_or_load(b, _loader_for(loads, "b"))
    cache.get_or_load(a, _loader_for(loads, "a-hit"))  # hit: a becomes most recent
    assert loads == ["a", "b"]
    cache.get_or_load(c, _loader_for(loads, "c"))  # evicts b (LRU), not a
    assert loads == ["a", "b", "c"]
    cache.get_or_load(a, _loader_for(loads, "a-still-cached"))
    assert loads == ["a", "b", "c"]  # a remained
    cache.get_or_load(b, _loader_for(loads, "b-reload"))
    assert loads == ["a", "b", "c", "b-reload"]  # b was evicted


def test_discovery_results_are_fresh_dicts_per_call(tmp_path):
    """The cache stores the list it was given; discover returns a new list each call."""
    repo = make_repo(tmp_path)
    write_cmd(repo / ".claude" / "commands", "a.md", description="A")
    one = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    two = discover_commands(cwd=repo, home_dir=tmp_path / "home")
    assert one == two
    assert one is not two
