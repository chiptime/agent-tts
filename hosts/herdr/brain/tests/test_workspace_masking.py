"""Outbound secret masking on the /workspace/* surfaces (P132-22 S2).

AGENTS.md outbound rule: every file content, git diff and search snippet
that leaves the brain passes ``secrets_mask.mask_text`` BEFORE any
truncation, so a secret in the kept portion can never escape unmasked —
including a secret that straddles the byte cap, which a
truncate-first implementation would leak cut in half.
"""

from __future__ import annotations

import subprocess

import pytest

from herdr_brain.workspace import (
    DIFF_MAX_BYTES,
    MAX_FILE_BYTES,
    git_changes,
    read_file,
    search_workspace,
)

GITHUB_TOKEN = "ghp_A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def _write(path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _git_repo(path) -> None:
    def run(*args):
        subprocess.run(
            ["git", *args], cwd=path, capture_output=True, text=True, check=True
        )

    run("init", "-q")
    _write(path / "seed.txt", "seed\n")
    run("-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
    run("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "n")


PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    "MIIEpAIBAAKCAQEA7X9dGm1nPq2RsT4uVwXYz6a8Bc0D2f4Hh5iJ7k9Lm1No3Pq5\n"
    "-----END RSA PRIVATE KEY-----\n"
)


# ── read_file: content masked before the byte cap ────────────────────────────


def test_s2_read_file_masks_provider_key_early(tmp_path):
    _write(tmp_path / "a.txt", f"{GITHUB_TOKEN}\nrest of file\n")
    out = read_file(str(tmp_path), "a.txt")
    assert out["available"] is True
    assert GITHUB_TOKEN not in out["content"]
    assert "ghp_…[masked]" in out["content"]


def test_s2_read_file_masks_secret_assignment(tmp_path):
    _write(tmp_path / "a.txt", "config:\n  api_key = \"supersecretvalue123\"\n")
    out = read_file(str(tmp_path), "a.txt")
    assert "supersecretvalue123" not in out["content"]
    assert "…[masked]" in out["content"]


def test_s2_read_file_masks_multiline_pem(tmp_path):
    _write(tmp_path / "id_rsa", f"header\n{PEM}footer\n")
    out = read_file(str(tmp_path), "id_rsa")
    assert "MIIEpAIBAAKCAQEA" not in out["content"]
    assert "[masked:private-key]" in out["content"]


def test_s2_read_file_masks_secret_across_the_cap_boundary(tmp_path):
    # The token starts MAX_FILE_BYTES-16 bytes in, so a truncate-first
    # implementation would serve the first half of the token unmasked;
    # mask-first must serve only the placeholder. A newline separates
    # the padding from the token — secrets sit on their own line, and
    # the mask's conservative look-behind rightly leaves mid-word
    # matches alone.
    token_start = MAX_FILE_BYTES - 16
    pad = "x" * (token_start - 1) + "\n"
    _write(tmp_path / "big.txt", pad + GITHUB_TOKEN + "\ntail\n")
    out = read_file(str(tmp_path), "big.txt")
    assert out["available"] is True
    assert out["truncated"] is True
    assert len(out["content"]) <= MAX_FILE_BYTES
    assert GITHUB_TOKEN not in out["content"]
    assert "A1b2C3" not in out["content"]
    assert "ghp_…[masked]" in out["content"]


def test_s2_read_file_ordinary_content_is_untouched(tmp_path):
    text = "def main():\n    return 'src/main.py:12'\n"
    _write(tmp_path / "app.py", text)
    out = read_file(str(tmp_path), "app.py")
    assert out["content"] == text


# ── git_changes: diff masked before the 256 KB cap ──────────────────────────


def _dirty_repo_with_secret(path, secret_text: str) -> None:
    # The secret must be a MODIFICATION of a tracked file: untracked
    # files never appear in `git diff HEAD`.
    _git_repo(path)
    _write(path / "app.py", "clean\n")
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "add", "."],
        cwd=path, capture_output=True, text=True, check=True,
    )
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "c"],
        cwd=path, capture_output=True, text=True, check=True,
    )
    _write(path / "app.py", secret_text)


def test_s2_git_changes_masks_provider_key_in_diff(tmp_path):
    _dirty_repo_with_secret(tmp_path, f"{GITHUB_TOKEN}\n")
    out = git_changes(str(tmp_path))
    assert out["available"] is True
    assert GITHUB_TOKEN not in out["diff"]
    assert "ghp_…[masked]" in out["diff"]


def test_s2_git_changes_masks_multiline_pem_in_joined_diff(tmp_path):
    _dirty_repo_with_secret(tmp_path, f"line\n{PEM}")
    out = git_changes(str(tmp_path))
    assert "MIIEpAIBAAKCAQEA" not in out["diff"]
    assert "[masked:private-key]" in out["diff"]


def test_s2_git_changes_masks_secret_across_diff_cap(tmp_path, monkeypatch):
    # A diff well past the 256 KB cap whose secret sits INSIDE the
    # served window: truncate-first would serve the raw token unmasked;
    # mask-first serves the placeholder. The token rides its own line
    # (its diff line is "+ghp_…", a shape the mask's look-behind
    # accepts).
    _dirty_repo_with_secret(tmp_path, "")
    line_len = DIFF_MAX_BYTES - 16384  # 240 KB of minified-style padding
    _write(
        tmp_path / "app.py",
        "y" * line_len + "\n" + GITHUB_TOKEN + "\n" + "y" * line_len + "\n",
    )
    out = git_changes(str(tmp_path))
    assert out["truncated"] is True
    assert len(out["diff"]) <= DIFF_MAX_BYTES
    assert GITHUB_TOKEN not in out["diff"]
    assert "A1b2C3" not in out["diff"]
    assert "ghp_…[masked]" in out["diff"]


def test_s2_git_changes_clean_diff_untouched(tmp_path):
    _git_repo(tmp_path)
    out = git_changes(str(tmp_path))
    assert out["available"] is True
    assert out["diff"] == ""


# ── search: snippets masked before the 140-char cut ─────────────────────────


def test_s2_search_snippet_masks_secret_assignment_git_grep(tmp_path):
    _write(tmp_path / "cfg.py", "api_key = \"supersecretvalue123\"\n")
    _git_repo(tmp_path)
    out = search_workspace(str(tmp_path), "api_key", mode="content")
    assert out["available"] is True
    assert out["results"], "git grep must find the line"
    snippet = out["results"][0]["snippet"]
    assert "supersecretvalue123" not in snippet
    assert "…[masked]" in snippet


def test_s2_search_snippet_masks_provider_key_fallback(tmp_path):
    _write(tmp_path / "cfg.py", f"note: {GITHUB_TOKEN}\n")
    out = search_workspace(str(tmp_path), "note", mode="content")
    assert out["results"], "fallback content search must find the line"
    snippet = out["results"][0]["snippet"]
    assert GITHUB_TOKEN not in snippet
    # The `note:` assignment mask and the provider-key mask both hit;
    # either way the token value is gone and a placeholder remains.
    assert "…[masked]" in snippet


def test_s2_search_snippet_cut_still_masked(tmp_path):
    # The mask runs BEFORE the 140-char cut: a long line whose secret
    # sits past char 140 would be invisible to a cut-first mask.
    line = "note " + "z" * 150 + " api_key = \"supersecretvalue123\"\n"
    _write(tmp_path / "long.txt", line)
    _git_repo(tmp_path)
    out = search_workspace(str(tmp_path), "supersecret", mode="content")
    assert out["results"], "the secret line must be found"
    snippet = out["results"][0]["snippet"]
    assert len(snippet) <= 140
    assert "supersecretvalue123" not in snippet


# ── route level: the HTTP payloads carry masked text ────────────────────────


class StubTools:
    def __init__(self, agent=None, error=None):
        self._agent = agent
        self._error = error

    def resolve_target(self, pane_id=None):
        if self._error is not None:
            raise self._error
        return self._agent


def make_client(tmp_path, monkeypatch, tools):
    from fastapi.testclient import TestClient

    from herdr_brain import server as server_module
    from herdr_brain.config import Settings
    from herdr_brain.herdr import AgentInfo
    from herdr_brain.server import create_app
    from tests.conftest import SETTINGS_KWARGS

    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / "state"),
        "audio_dir": str(tmp_path / "audio"),
    })
    return TestClient(create_app(settings=settings))


def make_agent(cwd, pane_id="w1:p9"):
    from herdr_brain.herdr import AgentInfo

    return AgentInfo(
        pane_id=pane_id,
        agent="opencode",
        status="idle",
        session_kind="id",
        session_value="ses_x",
        cwd=cwd,
        title="OpenCode",
        focused=True,
    )


@pytest.fixture
def secret_workspace(tmp_path):
    _dirty_repo_with_secret(tmp_path, f"{GITHUB_TOKEN}\n")
    _write(tmp_path / "cfg.py", "api_key = \"supersecretvalue123\"\n")
    return tmp_path


def test_s2_route_file_content_masked(tmp_path, monkeypatch, secret_workspace):
    client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(secret_workspace))))
    resp = client.get("/workspace/file", params={"pane_id": "w1:p9", "path": "app.py"})
    assert resp.status_code == 200
    content = resp.json()["content"]
    assert GITHUB_TOKEN not in content
    assert "ghp_…[masked]" in content


def test_s2_route_changes_diff_masked(tmp_path, monkeypatch, secret_workspace):
    client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(secret_workspace))))
    resp = client.get("/workspace/changes", params={"pane_id": "w1:p9"})
    assert resp.status_code == 200
    diff = resp.json()["diff"]
    assert GITHUB_TOKEN not in diff
    assert "supersecretvalue123" not in diff
    assert "ghp_…[masked]" in diff


def test_s2_route_search_snippets_masked(tmp_path, monkeypatch, secret_workspace):
    client = make_client(tmp_path, monkeypatch, StubTools(make_agent(str(secret_workspace))))
    resp = client.get(
        "/workspace/search",
        params={"pane_id": "w1:p9", "q": "api_key", "mode": "content"},
    )
    assert resp.status_code == 200
    snippets = [r["snippet"] for r in resp.json()["results"]]
    assert snippets
    assert all("supersecretvalue123" not in s for s in snippets)
    assert any("…[masked]" in s for s in snippets)
