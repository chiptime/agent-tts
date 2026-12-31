"""P132-59: the QR pairing deep link on the CLI (``herdr-brain pair``).

The pairing code is minted by ``pairing_cli.cmd_pair`` — ``herdr-brain qr``
(``ops_cli``) only encodes the plain PWA URL and stays untouched (its
stdout is pinned by ``test_cutover.py``). The deep link is ADDITIVE output
of ``pair``: ``pair_deep_link(url, code)`` shapes ``<url>?pair=<code>`` and
the verb prints it (plus a QR of it when it fits) ONLY when a remote URL
resolves from the environment or the persisted ``config.env``. Without a
URL the verb's output is exactly what it was before this change; the code
stays line 0 (``test_pairing.py`` pins that). The pair verb never runs
the tailscale binary — the same rule the front-door record follows.
"""

from __future__ import annotations

import json

import pytest

from herdr_brain import ops_cli
from herdr_brain import pairing_cli
from tests.test_ops_qr import decode_qr, parse_rendered

CODE = "AB23CD45"
URL = "https://node.tail.ts.net:8443/"


# ---- pair_deep_link: the pure shaper ----


def test_a_plain_url_gets_pair_appended():
    assert pairing_cli.pair_deep_link(URL, CODE) == URL + "?pair=" + CODE


def test_a_bare_origin_is_kept_as_given():
    assert pairing_cli.pair_deep_link("https://node.tail.ts.net", CODE) == (
        "https://node.tail.ts.net?pair=" + CODE
    )


def test_existing_query_parameters_are_kept():
    assert pairing_cli.pair_deep_link(URL + "?v=7", CODE) == URL + "?v=7&pair=" + CODE
    assert pairing_cli.pair_deep_link(URL + "?a=1&b=2", CODE) == URL + "?a=1&b=2&pair=" + CODE


def test_an_existing_pair_value_is_replaced_never_doubled():
    assert pairing_cli.pair_deep_link(URL + "?pair=OLDOLD&v=7", CODE) == (
        URL + "?v=7&pair=" + CODE
    )
    assert pairing_cli.pair_deep_link(URL + "?v=7&pair=OLDOLD", CODE) == (
        URL + "?v=7&pair=" + CODE
    )


def test_the_hash_fragment_stays_last():
    assert pairing_cli.pair_deep_link(URL + "#ajustes", CODE) == URL + "?pair=" + CODE + "#ajustes"
    assert pairing_cli.pair_deep_link(URL + "?v=7#a", CODE) == URL + "?v=7&pair=" + CODE + "#a"


def test_an_empty_url_or_code_yields_no_link():
    assert pairing_cli.pair_deep_link("", CODE) == ""
    assert pairing_cli.pair_deep_link(URL, "") == ""
    assert pairing_cli.pair_deep_link(None, CODE) == ""
    assert pairing_cli.pair_deep_link(URL, None) == ""


def test_the_code_is_encoded_as_one_query_value():
    # Real codes are alnum (pairing.CODE_ALPHABET); the shaper still never
    # lets a stray & or space split the value.
    assert pairing_cli.pair_deep_link(URL, "a b&c") == URL + "?pair=a+b%26c"


# ---- the verb: additive output, zero regression on the pinned lines ----


def _pair(capsys, monkeypatch, tmp_path, env):
    monkeypatch.setenv("HERDR_BRAIN_STATE_DIR", str(tmp_path / "state"))
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    rc = pairing_cli.main(["pair"])
    captured = capsys.readouterr()
    assert rc == 0
    return captured.out


def _no_tailscale(*_args, **_kwargs):
    raise AssertionError("the pair verb must never reach for the tailscale binary")


def test_pair_prints_the_deep_link_and_a_qr_of_it_when_a_remote_url_is_configured(
    capsys, monkeypatch, tmp_path
):
    monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
    out = _pair(capsys, monkeypatch, tmp_path, {
        "HERDR_BRAIN_REMOTE_URL": URL,
        "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
    })
    lines = out.splitlines()
    minted = lines[0]
    assert len(minted) == 8 and minted != CODE  # the code is still line 0
    link = URL + "?pair=" + minted
    assert f"  Pairing link: {link}" in lines
    # Every pre-existing line is still there, byte for byte.
    assert any(line.startswith("  single-use · expires ") for line in lines)
    assert "  Open herdr-brain on the phone, go to Ajustes, and enter this code there." in lines
    assert "  Shown once — only its hash is stored, and the server picks it up without a restart." in lines
    # The QR carries exactly the deep link and nothing else.
    after_link = out.split("  Pairing link: ", 1)[1].split("\n", 1)[1]
    qr = after_link.split("  Scan it on the phone", 1)[0].rstrip("\n")
    assert qr and set(qr) <= {"\u2580", "\u2584", "\u2588", " ", "\n"}
    matrix = parse_rendered(qr, 2 * len(qr.split("\n")) - 9)
    assert decode_qr(matrix) == link


def test_without_a_remote_url_the_pair_output_is_exactly_what_it_was(
    capsys, monkeypatch, tmp_path
):
    monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
    out = _pair(capsys, monkeypatch, tmp_path, {
        "HERDR_BRAIN_REMOTE_URL": None,
        "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
    })
    assert "Pairing link" not in out
    assert "\u2588" not in out  # no QR when there is nothing to scan
    lines = out.splitlines()
    assert len(lines) == 5
    assert lines[1] == ""
    assert lines[2].startswith("  single-use · expires ")
    assert lines[3] == "  Open herdr-brain on the phone, go to Ajustes, and enter this code there."
    assert lines[4] == "  Shown once — only its hash is stored, and the server picks it up without a restart."


def test_the_persisted_config_env_remote_url_is_honoured(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
    cfg = tmp_path / "cfg" / "herdr-brain"
    cfg.mkdir(parents=True)
    (cfg / "config.env").write_text(
        f'# managed\nHERDR_BRAIN_REMOTE_URL="{URL}"\n', encoding="utf-8"
    )
    out = _pair(capsys, monkeypatch, tmp_path, {
        "HERDR_BRAIN_REMOTE_URL": None,
        "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
    })
    minted = out.splitlines()[0]
    assert f"  Pairing link: {URL}?pair={minted}" in out.splitlines()


def test_an_url_too_long_for_a_qr_still_prints_a_copyable_link(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
    long_url = URL + "x" * 2400
    out = _pair(capsys, monkeypatch, tmp_path, {
        "HERDR_BRAIN_REMOTE_URL": long_url,
        "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
    })
    minted = out.splitlines()[0]
    assert f"  Pairing link: {long_url}?pair={minted}" in out.splitlines()
    assert "\u2588" not in out
    assert "copy the link" in out


def test_the_deep_link_never_leaks_into_the_pending_file_or_the_audit_line(
    capsys, monkeypatch, tmp_path
):
    from herdr_brain import pairing

    monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
    state = tmp_path / "state"
    out = _pair(capsys, monkeypatch, tmp_path, {
        "HERDR_BRAIN_REMOTE_URL": URL,
        "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
    })
    minted = out.splitlines()[0]
    pending = (state / pairing.PENDING_FILENAME).read_text(encoding="utf-8")
    assert minted not in pending
    audit = (state / "audit.log").read_text(encoding="utf-8")
    assert minted not in audit
    assert URL not in audit
    actions = [json.loads(line)["action"] for line in audit.splitlines() if line.strip()]
    assert actions == ["pair.mint"]


def test_cmd_pair_accepts_an_explicit_environ(capsys, monkeypatch, tmp_path):
    rc = pairing_cli.cmd_pair(
        _Args(label=None, expires=None), tmp_path / "state",
        environ={"HERDR_BRAIN_REMOTE_URL": URL, "XDG_CONFIG_HOME": str(tmp_path / "cfg")},
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert f"  Pairing link: {URL}?pair=" in out


class _Args:
    def __init__(self, label, expires):
        self.label = label
        self.expires = expires


@pytest.mark.parametrize("argv", [["pair"], ["pair", "--label", "móvil"]])
def test_main_passes_positional_state_dir_through_as_before(capsys, monkeypatch, tmp_path, argv):
    monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
    monkeypatch.delenv("HERDR_BRAIN_REMOTE_URL", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert pairing_cli.main(argv, tmp_path / "state") == 0
    assert "Pairing link" not in capsys.readouterr().out
