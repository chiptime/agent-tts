"""P132-09a: the pure crew census projection behind ``GET /crew/status``.

Every ``S#`` of the brief maps to observable assertions here: the strict
five-key peer allowlist (with hostile input carrying url/pin/secret
material), the fail-closed corrupt roster, the solo host, and the
server-side ``sweep_age_s`` with unreachable peers staying explicit.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from herdr_brain.crew import census
from herdr_brain.crew.census import build_crew_census
from herdr_brain.crew.roster import CrewRoster

PEER_KEYS = {"name", "state", "sweep_age_s", "added_at", "pane_count"}
ZERO_COUNTS = {"total": 0, "fresh": 0, "unreachable": 0, "pending": 0}

PIN_A = "a" * 64
PIN_B = "b" * 64
SECRET_HASH = "c" * 64
PREV_HASH = "d" * 64
SECRET_URL_HOST = "internal-endpoint.tailnet.example"

#: Substrings that must NEVER reach the serialized census.
FORBIDDEN = (
    "url",
    "cert_sha256_pin",
    "pin",
    "secret",
    "secret_hash",
    "token",
    "bearer",
    "password",
    "https://",
    SECRET_URL_HOST,
    PIN_A,
    PIN_B,
    SECRET_HASH,
    PREV_HASH,
)


def _peer_entry(host: str, pin: str, added_at: float) -> dict:
    return {
        "url": f"https://{host}:8742",
        "cert_sha256_pin": pin,
        "added_at": added_at,
    }


def _write_roster(state_dir: Path, role: str = "lead", peers: dict | None = None,
                  self_name: str = "lead-box") -> Path:
    state_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "role": role,
        "self": self_name,
        "lead": self_name if role == "lead" else "lead-box",
        "peers": peers or {},
        "secret_hash": SECRET_HASH,
        "previous_secret_hash": PREV_HASH,
        "previous_secret_deadline": 0.0,
    }
    path = state_dir / "crew.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _three_peers() -> dict:
    return {
        "zeta": _peer_entry(SECRET_URL_HOST, PIN_A, 1_700_000_000.0),
        "Alpha".lower(): _peer_entry("alpha.example", PIN_B, 1_700_086_400.0),
        "mid": _peer_entry("mid.example", PIN_A, 1_700_172_800.0),
    }


def _herd(*, panes=(), peers=()) -> dict:
    return {"panes": list(panes), "peers": list(peers)}


def _dump(census_payload: dict) -> str:
    return json.dumps(census_payload, sort_keys=True)


# -- S3: solo host --------------------------------------------------------


def test_absent_roster_is_solo(tmp_path):
    result = build_crew_census(tmp_path, host_name="laptop")
    assert result == {
        "self_name": "laptop",
        "role": "solo",
        "reason": None,
        "peers": [],
        "counts": ZERO_COUNTS,
    }


def test_no_state_dir_is_solo(tmp_path):
    result = build_crew_census(None, host_name="laptop")
    assert result["role"] == "solo"
    assert result["peers"] == []
    assert result["counts"] == ZERO_COUNTS


def test_solo_roster_file_is_solo(tmp_path):
    _write_roster(tmp_path, role="solo", peers={}, self_name="laptop")
    # solo state must not carry a secret hash: rewrite it honestly
    path = tmp_path / "crew.json"
    raw = json.loads(path.read_text())
    raw["secret_hash"] = None
    raw["previous_secret_hash"] = None
    path.write_text(json.dumps(raw))
    result = build_crew_census(tmp_path, host_name="other")
    assert result["role"] == "solo"
    assert result["reason"] is None
    assert result["peers"] == []
    assert result["counts"] == ZERO_COUNTS
    assert result["self_name"] == "laptop"


# -- S2: corrupt / unreadable roster fails closed -----------------------------


@pytest.mark.parametrize(
    "content",
    [
        "{ not json at all sk-ant-api03-" + "A" * 40,
        "[]",
        json.dumps({"role": "emperor", "peers": {}}),
        json.dumps({"role": "lead", "peers": {"x": {"url": "http://plain"}}}),
    ],
)
def test_corrupt_roster_is_unknown_and_untouched(tmp_path, content):
    path = tmp_path / "crew.json"
    path.write_text(content, encoding="utf-8")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    mtime = path.stat().st_mtime_ns

    result = build_crew_census(tmp_path, host_name="laptop")

    assert result["role"] == "unknown"
    assert result["peers"] == []
    assert result["counts"] == ZERO_COUNTS
    assert result["self_name"] == "laptop"
    assert isinstance(result["reason"], str) and result["reason"]
    # honest but sanitized: no file path, no echoed file content
    assert str(tmp_path) not in result["reason"]
    assert "crew.json" not in result["reason"]
    assert "sk-ant" not in result["reason"]
    # fail closed WITHOUT resetting or rewriting the roster on disk
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert path.stat().st_mtime_ns == mtime
    assert sorted(p.name for p in tmp_path.iterdir()) == ["crew.json"]


def test_unreadable_roster_is_unknown(tmp_path):
    (tmp_path / "crew.json").mkdir()  # exists, but cannot be read as a file
    result = build_crew_census(tmp_path, host_name="laptop")
    assert result["role"] == "unknown"
    assert result["peers"] == []
    assert result["counts"] == ZERO_COUNTS
    assert result["reason"]


def test_unexpected_loader_failure_still_fails_closed(tmp_path):
    class Exploding:
        def __getattr__(self, name):
            raise RuntimeError(f"boom with secret ghp_{'a' * 36} at {tmp_path}")

    result = build_crew_census(tmp_path, roster=Exploding(), host_name="laptop")
    assert result["role"] == "unknown"
    assert result["peers"] == []
    assert "ghp_" not in _dump(result)
    assert str(tmp_path) not in _dump(result)


# -- S1: strict allowlist, zero leakage -----------------------------------------


def test_peer_rows_carry_only_the_five_allowed_keys(tmp_path):
    _write_roster(tmp_path, peers=_three_peers())
    herd = _herd(
        panes=[{"pane_id": "p1", "host": "mid", "url": "https://leak", "token": "t"}],
        peers=[
            {
                "name": "mid",
                "state": "fresh",
                "sweep_age_s": 3.0,
                "url": "https://leak.example",
                "cert_sha256_pin": PIN_A,
                "secret_hash": SECRET_HASH,
                "token": "bearer-xyz",
            },
        ],
    )
    result = build_crew_census(tmp_path, herd=herd, clock=lambda: 100.0,
                               host_name="laptop")
    assert result["peers"]
    for row in result["peers"]:
        assert set(row) == PEER_KEYS
    blob = _dump(result).lower()
    for needle in FORBIDDEN:
        assert needle.lower() not in blob, needle


def test_top_level_shape_is_exact(tmp_path):
    _write_roster(tmp_path, peers=_three_peers())
    result = build_crew_census(tmp_path, host_name="laptop")
    assert set(result) == {"self_name", "role", "reason", "peers", "counts"}
    assert set(result["counts"]) == {"total", "fresh", "unreachable", "pending"}
    assert json.loads(json.dumps(result)) == result  # JSON-serializable


def test_names_and_self_name_are_secret_masked(tmp_path):
    token = "ghp_" + "a" * 36
    result = build_crew_census(tmp_path, host_name=f"box-{token}")
    assert token not in _dump(result)


def test_added_at_is_an_iso_date_never_endpoint_material(tmp_path):
    _write_roster(tmp_path, peers=_three_peers())
    result = build_crew_census(tmp_path, host_name="laptop")
    by_name = {row["name"]: row for row in result["peers"]}
    assert by_name["zeta"]["added_at"] == "2023-11-14T22:13:20Z"
    assert by_name["alpha"]["added_at"] == "2023-11-15T22:13:20Z"


def test_missing_or_invalid_added_at_is_none(tmp_path):
    roster = CrewRoster(tmp_path)
    roster.role = "lead"
    roster.self_name = "lead-box"
    roster.peers = {
        "a": {"url": "https://a", "cert_sha256_pin": PIN_A, "added_at": float("nan")},
        "b": {"url": "https://b", "cert_sha256_pin": PIN_A},
        "c": {"url": "https://c", "cert_sha256_pin": PIN_A, "added_at": True},
    }
    result = build_crew_census(tmp_path, roster=roster, host_name="x")
    assert [row["added_at"] for row in result["peers"]] == [None, None, None]


# -- S4: fresh / unreachable / pending, server-side sweep age -----------------


def test_fresh_unreachable_pending_all_explicit_and_sorted(tmp_path):
    _write_roster(tmp_path, peers=_three_peers())
    herd = _herd(
        panes=[
            {"pane_id": "1", "host": "alpha"},
            {"pane_id": "2", "host": "alpha"},
            {"pane_id": "3"},  # local pane: belongs to nobody
            {"pane_id": "4", "host": "zeta"},  # stale tag on a dead peer
            "not-a-pane",
        ],
        peers=[
            {"name": "alpha", "state": "fresh", "sweep_age_s": 4.5},
            {"name": "zeta", "state": "unreachable", "sweep_age_s": 4.5},
            # "mid" never swept: absent from the herd verdicts entirely
        ],
    )
    result = build_crew_census(tmp_path, herd=herd, clock=lambda: 1000.0,
                               host_name="laptop")

    assert result["role"] == "lead"
    assert result["self_name"] == "lead-box"
    assert result["reason"] is None
    rows = {row["name"]: row for row in result["peers"]}
    assert [row["name"] for row in result["peers"]] == ["alpha", "mid", "zeta"]
    assert rows["alpha"]["state"] == "fresh"
    assert rows["alpha"]["pane_count"] == 2
    assert rows["alpha"]["sweep_age_s"] == 4.5
    assert rows["zeta"]["state"] == "unreachable"  # never vanishes
    assert rows["zeta"]["pane_count"] == 0
    assert rows["zeta"]["sweep_age_s"] == 4.5
    assert rows["mid"]["state"] == "pending"
    assert rows["mid"]["pane_count"] == 0
    assert rows["mid"]["sweep_age_s"] is None
    assert result["counts"] == {"total": 3, "fresh": 1, "unreachable": 1, "pending": 1}
    assert result["counts"]["total"] == len(result["peers"])


def test_sweep_age_is_computed_server_side_from_the_clock(tmp_path):
    _write_roster(tmp_path, peers=_three_peers())
    herd = _herd(peers=[
        {"name": "alpha", "state": "fresh", "swept_at": 990.0},
        {"name": "zeta", "state": "unreachable", "swept_at": 940.5},
        {"name": "mid", "state": "fresh", "swept_at": 2000.0},  # future ts
    ])
    result = build_crew_census(tmp_path, herd=herd, clock=lambda: 1000.0,
                               host_name="laptop")
    rows = {row["name"]: row for row in result["peers"]}
    assert rows["alpha"]["sweep_age_s"] == pytest.approx(10.0)
    assert rows["zeta"]["sweep_age_s"] == pytest.approx(59.5)
    assert rows["mid"]["sweep_age_s"] == 0.0  # clamped, never negative


@pytest.mark.parametrize("bad", [-5.0, float("nan"), float("inf"), True, "7", None])
def test_invalid_sweep_age_is_clamped_or_none(tmp_path, bad):
    _write_roster(tmp_path, peers={"alpha": _peer_entry("a.example", PIN_A, 1.0)})
    herd = _herd(peers=[{"name": "alpha", "state": "fresh", "sweep_age_s": bad}])
    result = build_crew_census(tmp_path, herd=herd, clock=lambda: 1.0,
                               host_name="laptop")
    age = result["peers"][0]["sweep_age_s"]
    if isinstance(bad, float) and bad < 0:
        assert age == 0.0
    else:
        assert age is None
    assert age is None or (age >= 0.0 and math.isfinite(age))


def test_pending_peer_never_reports_an_age(tmp_path):
    _write_roster(tmp_path, peers={"alpha": _peer_entry("a.example", PIN_A, 1.0)})
    herd = _herd(peers=[{"name": "alpha", "state": "pending", "sweep_age_s": 9.0}])
    result = build_crew_census(tmp_path, herd=herd, clock=lambda: 50.0,
                               host_name="laptop")
    assert result["peers"][0]["state"] == "pending"
    assert result["peers"][0]["sweep_age_s"] is None


def test_unknown_herd_state_degrades_to_pending(tmp_path):
    _write_roster(tmp_path, peers={"alpha": _peer_entry("a.example", PIN_A, 1.0)})
    herd = _herd(peers=[{"name": "alpha", "state": "healthy!", "sweep_age_s": 1.0}])
    result = build_crew_census(tmp_path, herd=herd, host_name="laptop")
    assert result["peers"][0]["state"] == "pending"
    assert result["counts"]["pending"] == 1


def test_no_herd_at_all_lists_every_enrolled_peer_pending(tmp_path):
    _write_roster(tmp_path, peers=_three_peers())
    result = build_crew_census(tmp_path, host_name="laptop")
    assert [row["state"] for row in result["peers"]] == ["pending"] * 3
    assert all(row["pane_count"] == 0 for row in result["peers"])
    assert result["counts"] == {"total": 3, "fresh": 0, "unreachable": 0, "pending": 3}


def test_herd_peers_outside_the_roster_are_ignored(tmp_path):
    _write_roster(tmp_path, peers={"alpha": _peer_entry("a.example", PIN_A, 1.0)})
    herd = _herd(peers=[
        {"name": "alpha", "state": "fresh", "sweep_age_s": 1.0},
        {"name": "ghost", "state": "fresh", "sweep_age_s": 1.0},
    ])
    result = build_crew_census(tmp_path, herd=herd, host_name="laptop")
    assert [row["name"] for row in result["peers"]] == ["alpha"]


def test_peer_role_reports_its_roster_members(tmp_path):
    _write_roster(tmp_path, role="peer", self_name="edge-1",
                  peers={"lead-box": _peer_entry("lead.example", PIN_A, 1_700_000_000.0)})
    herd = _herd(peers=[{"name": "lead-box", "state": "fresh", "sweep_age_s": 2.0}])
    result = build_crew_census(tmp_path, herd=herd, host_name="x")
    assert result["role"] == "peer"
    assert result["self_name"] == "edge-1"
    assert result["peers"][0]["name"] == "lead-box"
    assert result["counts"]["fresh"] == 1


def test_census_never_writes_to_the_state_dir(tmp_path):
    path = _write_roster(tmp_path, peers=_three_peers())
    before = (hashlib.sha256(path.read_bytes()).hexdigest(),
              sorted(p.name for p in tmp_path.iterdir()))
    build_crew_census(tmp_path, herd=_herd(), host_name="laptop")
    after = (hashlib.sha256(path.read_bytes()).hexdigest(),
             sorted(p.name for p in tmp_path.iterdir()))
    assert before == after


def test_module_exposes_its_public_contract():
    assert census.__all__ == ["build_crew_census"]
