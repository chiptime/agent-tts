"""Operational doctor checks (S8, doc 11 fase 2): the brain-side rows.

Distinct from the onboarding doctor (``tools/herdr_onboarding/doctor.py``,
which probes the install): these rows are the RUNNING brain's own
surfaces — port conflicts, the HTTPS root's ownership (from a RECORDED
``tailscale serve status --json`` the operator supplies; the brain
never runs tailscale), VAPID keys, the push subscription store, the
crew roster and the operator config. Every check is read-only, secret
values never reach a detail string, and each failure names its repair.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from herdr_brain import doctor


FIXTURES = Path(__file__).parent / "fixtures" / "ops"


# ── port conflicts ──────────────────────────────────────────────────────────


class TestPortConflicts:
    def test_free_ports_pass(self):
        rows = doctor.check_ports(
            probe=lambda port: False, brain_port=8741, crew_port=8747
        )
        assert [r.name for r in rows] == ["port-brain", "port-crew"]
        assert all(r.ok for r in rows)

    def test_busy_brain_port_fails_naming_the_port(self):
        rows = doctor.check_ports(
            probe=lambda port: port == 8741, brain_port=8741, crew_port=8747
        )
        assert rows[0].ok is False
        assert "8741" in rows[0].detail and "8741" in rows[0].hint

    def test_this_brain_listening_on_its_port_passes(self):
        rows = doctor.check_ports(
            probe=lambda port: port == 8741, brain_port=8741, crew_port=8747,
            is_self=lambda port: port == 8741,
        )
        assert rows[0].ok is True
        assert "this brain is listening on 127.0.0.1:8741" in rows[0].detail

    def test_foreign_listener_still_fails_with_self_probe(self):
        rows = doctor.check_ports(
            probe=lambda port: port == 8741, brain_port=8741, crew_port=8747,
            is_self=lambda port: False,
        )
        assert rows[0].ok is False
        assert "something is already listening on 127.0.0.1:8741" in rows[0].detail

    def test_run_all_recognises_the_running_brain(self, tmp_path, monkeypatch):
        monkeypatch.setattr(doctor, "_default_self_probe", lambda port: port == 8741)
        rows = doctor.run_all(tmp_path, 8741, 8747, port_probe=lambda port: port == 8741)
        assert rows[0].name == "port-brain" and rows[0].ok is True

    def test_self_probe_reads_the_brain_health_shape(self, monkeypatch):
        bodies = {
            8741: b'{"status":"ok","version":"0.1.0","stt":"unavailable","tts":"ok"}',
            8787: b'{"status":"ok"}',
        }

        class _Resp:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n=-1):
                return self.body

        def fake_urlopen(url, timeout):
            port = int(url.split(":")[2].split("/")[0])
            if port not in bodies:
                raise OSError("refused")
            return _Resp(bodies[port])

        monkeypatch.setattr(doctor.urllib.request, "urlopen", fake_urlopen)
        assert doctor._default_self_probe(8741) is True
        assert doctor._default_self_probe(8787) is False
        assert doctor._default_self_probe(9999) is False

    def test_busy_crew_port_fails(self):
        rows = doctor.check_ports(
            probe=lambda port: port == 8747, brain_port=8741, crew_port=8747
        )
        assert rows[1].ok is False
        assert "8747" in rows[1].hint


# ── root 443 ownership (recorded status JSON, never executed) ───────────────


class TestRoot443Ownership:
    def test_another_service_owning_443_is_the_hint(self):
        text = (FIXTURES / "serve-status-other-owns-443.json").read_text()
        row = doctor.check_root_443(text, brain_port=8741)
        assert row.ok is True  # informational: it warns, it does not fail
        assert "another service owns the HTTPS root port" in row.detail
        assert "8787" in row.detail  # names the recorded target generically

    def test_brain_owning_443_is_reported_as_ours(self):
        text = (FIXTURES / "serve-status-brain-owns-443.json").read_text()
        row = doctor.check_root_443(text, brain_port=8741)
        assert row.ok is True
        assert "already points at this brain" in row.detail

    def test_free_root_reports_no_mapping(self):
        text = (FIXTURES / "serve-status-free.json").read_text()
        row = doctor.check_root_443(text, brain_port=8741)
        assert row.ok is True
        assert "no mapping on 443" in row.detail

    def test_real_tailscale_shape_names_the_other_owner(self):
        text = (FIXTURES / "serve-status-real-other-owns-443.json").read_text()
        row = doctor.check_root_443(text, brain_port=8741)
        assert row.ok is True
        assert "another service owns the HTTPS root port" in row.detail
        assert "http://127.0.0.1:8787" in row.detail
        assert "8741" not in row.detail  # the 8443 mapping is not the root

    def test_real_tailscale_shape_recognises_this_brain_on_443(self):
        text = (FIXTURES / "serve-status-real-brain-owns-443.json").read_text()
        row = doctor.check_root_443(text, brain_port=8741)
        assert row.ok is True
        assert "already points at this brain (http://127.0.0.1:8741)" in row.detail

    def test_unparseable_status_is_an_honest_not_a_crash(self):
        row = doctor.check_root_443("not json", brain_port=8741)
        assert row.ok is True
        assert "could not read" in row.detail


# ── VAPID + push store ──────────────────────────────────────────────────────


class TestPushRows:
    def test_missing_vapid_points_at_starting_the_service(self, tmp_path):
        rows = doctor.check_push(tmp_path)
        vapid = next(r for r in rows if r.name == "vapid")
        assert vapid.ok is False
        assert "first start" in vapid.detail
        assert "herdr-brain restart" in vapid.hint

    def test_present_vapid_passes_without_leaking_the_private_key(self, tmp_path):
        from herdr_brain.webpush.vapid import generate_keys, save_keys

        keys = generate_keys()
        save_keys(tmp_path, keys)
        vapid = next(r for r in doctor.check_push(tmp_path) if r.name == "vapid")
        assert vapid.ok is True
        # No key material of either half reaches the report.
        assert keys.public_b64url[:8] not in vapid.detail

    def test_healthy_store_counts_subscriptions(self, tmp_path):
        from herdr_brain.webpush.store import SubscriptionStore

        store = SubscriptionStore(tmp_path)
        store.add("https://push.example/e1", "A" * 100, "B" * 20)
        row = next(r for r in doctor.check_push(tmp_path) if r.name == "push-store")
        assert row.ok is True
        assert "1" in row.detail

    def test_corrupt_store_fails_loudly(self, tmp_path):
        (tmp_path / "push-subscriptions.json").write_text("{corrupt")
        row = next(r for r in doctor.check_push(tmp_path) if r.name == "push-store")
        assert row.ok is False
        assert "dañado" in row.detail or "corrupt" in row.detail.lower()


# ── crew roster ─────────────────────────────────────────────────────────────


class TestCrewRow:
    def test_solo_is_ok_and_says_solo(self, tmp_path):
        row = doctor.check_crew(tmp_path)
        assert row.ok is True
        assert "solo" in row.detail

    def test_lead_roster_lists_the_role(self, tmp_path):
        from herdr_brain.crew.roster import CrewRoster

        roster = CrewRoster.load(tmp_path, now=lambda: 1_000.0)
        roster.init_lead("host-a", "crew-secret-1", now=1.0)
        roster.persist()
        row = doctor.check_crew(tmp_path)
        assert row.ok is True
        assert "lead" in row.detail and "host-a" in row.detail

    def test_corrupt_roster_fails_closed(self, tmp_path):
        (tmp_path / "crew.json").write_text("{corrupt")
        row = doctor.check_crew(tmp_path)
        assert row.ok is False
        assert "crew.json" in row.hint

    # ── PN-11b S4: the rotation grace window, surfaced where the
    # ── operator looks ──────────────────────────────────────────────

    def test_solo_row_is_byte_identical_to_base(self, tmp_path):
        # the granted narrow surface: solo keeps its EXACT output
        row = doctor.check_crew(tmp_path)
        assert row.detail == "solo (no crew declared)"

    def test_lead_without_rotation_states_no_window_open(self, tmp_path):
        from herdr_brain.crew.roster import CrewRoster

        roster = CrewRoster.load(tmp_path, now=lambda: 1_000.0)
        roster.init_lead("host-a", "crew-secret-1", now=1.0)
        roster.persist()
        row = doctor.check_crew(tmp_path)
        assert row.ok is True
        assert "secret rotation grace window: none open" in row.detail
        # the base role/peers facts stay verbatim in the detail
        assert "role lead" in row.detail and "host-a" in row.detail

    def test_open_grace_window_names_until_when(self, tmp_path):
        import time as time_module

        from herdr_brain.crew.roster import CrewRoster

        moment = time_module.time()
        roster = CrewRoster.load(tmp_path, now=lambda: moment)
        roster.init_lead("host-a", "old-secret-0", now=moment)
        roster.rotate_secret("new-secret-0", now=moment)  # default 600 s
        roster.persist()
        row = doctor.check_crew(tmp_path)
        assert row.ok is True
        assert "secret rotation grace window: open" in row.detail
        assert f"until {int(moment + 600)}" in row.detail
        assert " s left" in row.detail

    def test_expired_grace_window_states_none_open(self, tmp_path):
        import time as time_module

        from herdr_brain.crew.roster import CrewRoster

        moment = time_module.time()
        roster = CrewRoster.load(tmp_path, now=lambda: moment)
        roster.init_lead("host-a", "old-secret-0", now=moment)
        roster.rotate_secret("new-secret-0", now=moment - 700.0, grace_s=600.0)
        roster.persist()
        row = doctor.check_crew(tmp_path)
        assert "secret rotation grace window: none open" in row.detail
        assert "open," not in row.detail


# ── operator config ────────────────────────────────────────────────────────


class TestOperatorConfigRow:
    def test_empty_config_dir_is_ok(self, tmp_path):
        row = doctor.check_operator_config(config_dir=tmp_path)
        assert row.ok is True

    def test_healthy_rows_are_counted(self, tmp_path):
        (tmp_path / "quick-replies.toml").write_text(
            '[[replies]]\nlabel = "Sigue"\ntext = "sigue"\n'
        )
        row = doctor.check_operator_config(config_dir=tmp_path)
        assert row.ok is True
        assert "1" in row.detail

    def test_a_skipped_row_fails_with_its_reason(self, tmp_path):
        (tmp_path / "keys.toml").write_text(
            '[[keys]]\nlabel = "Bad"\nkeys = ["PageUp"]\n'
        )
        row = doctor.check_operator_config(config_dir=tmp_path)
        assert row.ok is False
        assert "keys.toml" in row.detail and "PageUp" in row.detail
        assert "config check" in row.hint


# ── cutover rows: the two public URLs (PN-16 S4) ───────────────────────────


class TestPluginConfigLoad:
    def test_reads_only_the_two_cutover_keys(self, tmp_path):
        cfg = tmp_path / "config.env"
        cfg.write_text(
            "# managed by herdr-tts\n"
            'NTFY_APPROVAL_URL="https://brain.tail.ts.net"\n'
            "WEB_URL=https://other.example/panes/{pane_id}\n"
            "TTS_PROVIDER=edge\n",
            encoding="utf-8",
        )
        values = doctor.read_plugin_config(cfg)
        assert values == {
            "NTFY_APPROVAL_URL": "https://brain.tail.ts.net",
            "WEB_URL": "https://other.example/panes/{pane_id}",
        }

    def test_a_missing_file_is_an_empty_value_set(self, tmp_path):
        assert doctor.read_plugin_config(tmp_path / "nope.env") == {}


class TestApprovalUrlRow:
    def test_a_configured_url_that_answers_is_ok(self):
        row = doctor.check_approval_url(
            "https://brain.tail.ts.net",
            probe=lambda url: (True, "answers (HTTP 200)"),
        )
        assert row.name == "approval-url"
        assert row.ok is True

    def test_the_injected_probe_receives_the_configured_url_verbatim(self):
        seen = {}

        def probe(url):
            seen["url"] = url
            return True, "answers (HTTP 200)"

        doctor.check_approval_url("https://brain.tail.ts.net/", probe=probe)
        assert seen["url"] == "https://brain.tail.ts.net/"

    def test_the_default_probe_hits_the_health_endpoint(self, monkeypatch):
        seen = {}

        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(url, timeout):
            seen["url"] = url
            seen["timeout"] = timeout
            return _Resp()

        monkeypatch.setattr(doctor.urllib.request, "urlopen", fake_urlopen)
        doctor._default_url_probe("https://brain.tail.ts.net/")
        assert seen["url"] == "https://brain.tail.ts.net/health"
        assert seen["timeout"] <= 1.5  # a bounded probe

    def test_a_failing_probe_fails_with_the_reason(self):
        row = doctor.check_approval_url(
            "https://brain.tail.ts.net", probe=lambda url: (False, "timed out")
        )
        assert row.ok is False
        assert "timed out" in row.detail
        assert row.hint  # the row names its repair

    def test_nothing_configured_is_not_a_failure(self):
        row = doctor.check_approval_url("")
        assert row.ok is True
        assert "no ntfy approval URL" in row.detail

    def test_the_default_probe_accepts_any_http_answer(self, monkeypatch):
        class _Resp:
            def __init__(self, status):
                self.status = status

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        monkeypatch.setattr(
            doctor.urllib.request, "urlopen",
            lambda url, timeout: _Resp(200),
        )
        ok, reason = doctor._default_url_probe("https://brain.tail.ts.net")
        assert ok is True and "HTTP 200" in reason

    def test_the_default_probe_fails_with_the_transport_reason(self, monkeypatch):
        def refuse(url, timeout):
            raise OSError("connection refused")

        monkeypatch.setattr(doctor.urllib.request, "urlopen", refuse)
        ok, reason = doctor._default_url_probe("https://brain.tail.ts.net")
        assert ok is False and "refused" in reason


class TestWebUrlRow:
    def test_a_matching_host_is_ok(self):
        row = doctor.check_web_url(
            "https://dash.example/panes/{pane_id}", "https://dash.example:8443"
        )
        assert row.name == "web-url"
        assert row.ok is True

    def test_a_drifted_host_fails_naming_both(self):
        row = doctor.check_web_url(
            "https://other.example", "https://brain.tail.ts.net"
        )
        assert row.ok is False
        assert "other.example" in row.detail
        assert "brain.tail.ts.net" in row.detail

    def test_no_web_url_is_not_a_failure(self):
        row = doctor.check_web_url("", "https://brain.tail.ts.net")
        assert row.ok is True
        assert "no WEB_URL" in row.detail

    def test_web_url_with_no_brain_url_fails(self):
        row = doctor.check_web_url("https://other.example", "")
        assert row.ok is False
        assert "other.example" in row.detail


class TestRunAllCutoverRows:
    def test_the_rows_appear_when_the_caller_supplies_plugin_values(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(
            doctor, "_default_url_probe", lambda url: (True, "answers (HTTP 200)")
        )
        rows = doctor.run_all(
            tmp_path, 8741, 8747,
            port_probe=lambda _: False,
            plugin_values={
                "NTFY_APPROVAL_URL": "https://brain.tail.ts.net",
                "WEB_URL": "https://brain.tail.ts.net/panes/{pane_id}",
            },
            brain_url="https://brain.tail.ts.net",
        )
        by_name = {r.name: r for r in rows}
        assert by_name["approval-url"].ok is True
        assert by_name["web-url"].ok is True

    def test_unconfigured_rows_are_ok_and_report_it(self, tmp_path):
        rows = doctor.run_all(
            tmp_path, 8741, 8747,
            port_probe=lambda _: False,
            plugin_values={},
            brain_url="",
        )
        by_name = {r.name: r for r in rows}
        assert by_name["approval-url"].ok is True
        assert by_name["web-url"].ok is True

    def test_the_rows_sit_between_the_root_and_push_rows(self, tmp_path):
        rows = doctor.run_all(
            tmp_path, 8741, 8747,
            port_probe=lambda _: False,
            plugin_values={},
            brain_url="",
        )
        names = [r.name for r in rows]
        assert names.index("approval-url") < names.index("vapid")
        assert names.index("web-url") < names.index("vapid")

    def test_legacy_run_all_keeps_the_exact_legacy_rows(self, tmp_path):
        # PN-16 S5: callers that do not know the cutover rows keep
        # today's exact row set.
        rows = doctor.run_all(tmp_path, 8741, 8747, port_probe=lambda _: False)
        assert [r.name for r in rows] == [
            "port-brain", "port-crew", "vapid", "push-store", "crew",
            "operator-config",
        ]


# ── the report ──────────────────────────────────────────────────────────────


class TestReport:
    def test_report_exits_nonzero_only_on_failed_rows(self, tmp_path, capsys):
        rows = doctor.check_ports(
            probe=lambda port: True, brain_port=8741, crew_port=8747
        )
        assert doctor.report(rows) == 1
        out = capsys.readouterr().out
        assert "FAIL port-brain" in out

    def test_all_ok_report_exits_zero(self, capsys):
        rows = doctor.check_ports(
            probe=lambda port: False, brain_port=8741, crew_port=8747
        )
        assert doctor.report(rows) == 0
