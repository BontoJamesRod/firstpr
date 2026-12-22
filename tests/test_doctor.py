"""Offline tests for `firstpr doctor` (no network: GitHub is faked)."""

import httpx

from firstpr.doctor import (
    FAIL,
    OK,
    WARN,
    Check,
    check_ai_key,
    check_claude_code,
    check_docker,
    check_git,
    check_github,
    check_python,
    check_workspace,
    report,
)
from firstpr.github import GitHubClient


def test_python_version():
    assert check_python((3, 12, 1)).status == OK
    bad = check_python((3, 9, 7))
    assert bad.status == FAIL and "3.10" in bad.detail


def test_git_missing_is_a_failure_with_a_link():
    c = check_git(which=lambda name: None)
    assert c.status == FAIL and "git-scm.com" in c.detail


def test_workspace_must_be_writable(tmp_path):
    assert check_workspace(tmp_path / "ws").status == OK
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert check_workspace(blocker / "ws").status == FAIL  # parent is a file


def test_optional_tools_only_warn():
    assert check_docker(available=lambda: False).status == WARN
    assert check_docker(available=lambda: True).status == OK
    assert check_claude_code(which=lambda name: None).status == WARN


def test_ai_key_points_at_free_options(monkeypatch):
    for k in (
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "FIRSTPR_PROVIDER",
    ):
        monkeypatch.delenv(k, raising=False)
    c = check_ai_key()
    assert c.status == WARN and "GEMINI_API_KEY" in c.detail and "aistudio" in c.detail
    monkeypatch.setenv("FIRSTPR_PROVIDER", "groq")
    c = check_ai_key()
    assert c.status == WARN and "GROQ_API_KEY=your-key" in c.detail
    monkeypatch.setenv("GROQ_API_KEY", "gsk_real")
    assert check_ai_key().status == OK
    monkeypatch.setenv("FIRSTPR_PROVIDER", "nonsense")
    assert check_ai_key().status == FAIL


def _gh(handler, token=""):
    return GitHubClient(token=token, transport=httpx.MockTransport(handler), sleep=lambda s: None)


def test_github_reachable_with_rate_limits_shown():
    def handler(req):
        assert req.url.path == "/rate_limit"
        return httpx.Response(
            200,
            json={
                "resources": {
                    "core": {"remaining": 57, "limit": 60},
                    "search": {"remaining": 10, "limit": 10},
                }
            },
        )

    token, api = check_github(_gh(handler))
    assert token.status == WARN and "gh auth login" in token.detail
    assert api.status == OK and "57/60 core" in api.detail


def test_github_used_up_limit_warns_and_outage_fails():
    def used_up(req):
        return httpx.Response(
            200,
            json={
                "resources": {
                    "core": {"remaining": 0, "limit": 60},
                    "search": {"remaining": 10, "limit": 10},
                }
            },
        )

    assert check_github(_gh(used_up, token="t"))[1].status == WARN

    def down(req):
        raise httpx.ConnectError("no route", request=req)

    api = check_github(_gh(down))[1]
    assert api.status == FAIL and "can't reach api.github.com" in api.detail


def test_report_exit_code_and_summary():
    lines = []
    assert report([Check(OK, "a", "fine"), Check(WARN, "b", "meh")], out=lines.append) == 0
    assert lines[-1] == "Ready. 1 optional item(s) above."
    lines.clear()
    assert report([Check(FAIL, "git", "missing")], out=lines.append) == 1
    assert "1 problem(s)" in lines[-1]


def test_cli_doctor_offline(monkeypatch, capsys):
    from firstpr.cli import main

    monkeypatch.setattr("firstpr.sandbox.Sandbox.available", staticmethod(lambda: False))
    code = main(["doctor", "--offline"])
    out = capsys.readouterr().out
    assert code == 0 and "Python" in out and "GitHub API" not in out


def test_a_git_that_does_not_run_is_a_failure(monkeypatch):
    # macOS ships a `git` that only says "install the command line tools"
    import subprocess

    def shim(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "xcrun: error: invalid developer path")

    monkeypatch.setattr("firstpr.doctor.subprocess.run", shim)
    c = check_git(which=lambda name: "/usr/bin/git")
    assert c.status == FAIL and "xcrun" in c.detail


def test_a_login_page_instead_of_github_is_explained():
    api = check_github(_gh(lambda req: httpx.Response(200, text="<html>Log in</html>")))[1]
    assert api.status == FAIL and "login page" in api.detail
