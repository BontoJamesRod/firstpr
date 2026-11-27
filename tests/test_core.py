import subprocess

import pytest
from anthropic.lib.tools import ToolError

from firstpr.agent import Brief, make_tools
from firstpr.github import build_query, parse_issue
from firstpr.workspace import Workspace, WorkspaceError


@pytest.fixture
def ws(tmp_path):
    ws = Workspace(tmp_path / "ws")
    repo = ws.repo_dir("acme/demo")
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "app.py").write_text("def greet(name):\n    return 'hi ' + name\n")
    (repo / "README.md").write_text("# Demo\nRun `pytest`.\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    (tmp_path / "secret.txt").write_text("top secret")
    return ws


def test_build_query():
    q = build_query("docs", "python", "good first issue", 100)
    assert 'label:"good first issue"' in q and "language:python" in q and "stars:>=100" in q
    assert q.startswith("docs ") and "is:open" in q


def test_parse_issue():
    issue = parse_issue({
        "repository_url": "https://api.github.com/repos/acme/demo",
        "number": 7, "title": "Fix typo", "html_url": "https://github.com/acme/demo/issues/7",
        "labels": [{"name": "good first issue"}], "comments": 2,
        "created_at": "2026-01-02T00:00:00Z", "body": None,
    })
    assert issue.repo == "acme/demo" and issue.number == 7 and issue.body == ""
    assert "acme/demo#7" in issue.short()


def test_placeholder_github_token_ignored(monkeypatch):
    from firstpr.github import GitHubClient

    monkeypatch.setenv("GITHUB_TOKEN", "ghp_...")
    assert "Authorization" not in GitHubClient()._http.headers


def test_usage_cost_estimate():
    from types import SimpleNamespace

    from firstpr.agent import Usage

    u = Usage()
    u.add(SimpleNamespace(input_tokens=1_000_000, output_tokens=100_000, cache_read_input_tokens=None))
    assert u.turns == 1 and abs(u.cost_usd - 6.0) < 1e-9  # $4 in + $2 out
    assert "~$6.00" in str(u)


def test_find_without_key_exits_cleanly(monkeypatch, tmp_path, capsys):
    from firstpr.cli import main

    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert main(["find", "--profile", "x"]) == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


def test_list_read_search(ws):
    assert "src/app.py" in ws.list_files("acme/demo")
    assert "    2      return 'hi ' + name" in ws.read_file("acme/demo", "src/app.py")
    assert "src/app.py:1:def greet" in ws.search_code("acme/demo", "def greet")
    assert ws.search_code("acme/demo", "nope_nothing") == "no matches"


@pytest.mark.parametrize("bad", ["../../secret.txt", "/../../secret.txt", "src/../../../secret.txt"])
def test_path_escape_blocked(ws, bad):
    with pytest.raises(WorkspaceError):
        ws.read_file("acme/demo", bad)


def test_symlink_escape_blocked(ws, tmp_path):
    try:
        (ws.repo_dir("acme/demo") / "link").symlink_to(tmp_path / "secret.txt")
    except OSError:
        pytest.skip("symlinks need admin rights or Developer Mode on Windows")
    with pytest.raises(WorkspaceError):
        ws.read_file("acme/demo", "link")


@pytest.mark.parametrize("bad", ["../etc", "a/b/c", "owner", "a b/c"])
def test_invalid_repo_names(ws, bad):
    with pytest.raises(WorkspaceError):
        ws.repo_dir(bad)


def test_tools_wrap_errors_and_collect_briefs(ws):
    briefs: list[Brief] = []
    tools = {t.name: t for t in make_tools(gh=None, ws=ws, briefs=briefs, log=lambda _: None)}
    with pytest.raises(ToolError):
        tools["read_file"].call({"repo": "acme/demo", "path": "../../secret.txt"})
    msg = tools["submit_brief"].call({
        "repo": "acme/demo", "issue_url": "u", "title": "Fix greet", "difficulty": 9,
        "fit_reason": "f", "summary": "s", "relevant_files": ["src/app.py"],
        "setup_steps": ["pip install -e ."], "suggested_approach": ["edit greet"],
        "open_questions": [],
    })
    assert "Brief #1" in msg and briefs[0].difficulty == 5
    assert "`src/app.py`" in briefs[0].to_markdown()
