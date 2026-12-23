"""Briefing one issue the developer already picked (docs/design/brief-one-issue.md). Offline."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from firstpr.agent import build_issue_task, canonical_issue_url, run_agent

URL = "https://github.com/acme/demo/issues/12"


@pytest.mark.parametrize(
    "raw",
    [
        URL,
        URL + "#issuecomment-99",
        URL + "?q=1",
        "http://github.com/acme/demo/issues/12",
        "https://www.github.com/acme/demo/issues/12",
        "github.com/acme/demo/issues/12",
        "  " + URL + "  ",
        "https://github.com/acme/demo/issues/012",
    ],
)
def test_issue_urls_are_rebuilt_canonically(raw):
    assert canonical_issue_url(raw) == URL


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "https://github.com/acme/demo/pull/12",
        "https://gitlab.com/acme/demo/issues/12",
        "https://evil.example/github.com/acme/demo/issues/12",
        "acme/demo#12",
        "https://github.com/acme/issues/12",
    ],
)
def test_non_issue_urls_are_rejected(raw):
    with pytest.raises(ValueError, match="not a GitHub issue URL"):
        canonical_issue_url(raw)


def test_issue_task_names_the_issue_and_allows_saying_no():
    task = build_issue_task(URL + "#x", "beginner, knows Python", "python")
    assert URL in task and "#x" not in task
    assert "Developer profile: beginner, knows Python" in task
    assert "Don't search for other issues" in task and "don't submit a brief" in task
    assert "No developer profile" in build_issue_task(URL)


def _fake_client(captured):
    final = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="done")],
        usage=SimpleNamespace(input_tokens=1, output_tokens=1),
    )

    def tool_runner(**kw):
        captured.update(kw)
        return iter([final])

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=tool_runner)))


def test_run_agent_briefs_the_given_issue(monkeypatch, tmp_path):
    monkeypatch.setenv("FIRSTPR_MEMORY", "off")
    captured = {}
    run_agent(
        "",
        workspace_dir=str(tmp_path),
        client=_fake_client(captured),
        use_sandbox=False,
        log=lambda _: None,
        issue_url=URL + "#top",
    )
    task = captured["messages"][0]["content"]
    assert URL in task and "Find and verify" not in task


def test_run_agent_rejects_a_bad_url_before_doing_anything(tmp_path):
    captured = {}
    with pytest.raises(ValueError):
        run_agent(
            "",
            workspace_dir=str(tmp_path),
            client=_fake_client(captured),
            use_sandbox=False,
            log=lambda _: None,
            issue_url="https://example.com/x",
        )
    assert captured == {}


def test_cli_brief(monkeypatch, tmp_path, capsys):
    from firstpr import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    calls = []

    def fake_run_agent(**kw):
        calls.append(kw)
        return [], "Already claimed by @someone; ask about part 2 instead.", SimpleNamespace()

    monkeypatch.setattr(cli, "run_agent", fake_run_agent)
    assert cli.main(["brief", "https://github.com/x/y/pull/3"]) == 2
    assert "not a GitHub issue URL" in capsys.readouterr().err
    assert calls == []
    cli.main(["brief", URL + "#c1", "--profile", "beginner", "--out", str(tmp_path / "o")])
    assert calls[0]["issue_url"] == URL and calls[0]["count"] == 1
    assert calls[0]["profile"] == "beginner"
    assert "Already claimed" in capsys.readouterr().out


@pytest.fixture
def server(tmp_path):
    from firstpr.mcp_server import build_server

    return build_server(str(tmp_path / "ws"), str(tmp_path / "out"))


def _prompt_text(server, request):
    result = asyncio.run(server.get_prompt("brief_issue", {"request": request}))
    return json.dumps(result.model_dump(), default=str)


def test_mcp_brief_issue_prompt_extracts_url_and_profile(server):
    body = _prompt_text(server, URL + "#issuecomment-5 beginner who knows Python")
    assert URL in body and "issuecomment-5" not in body
    assert "Developer profile: beginner who knows Python" in body
    body = _prompt_text(server, "I'm new to Go: " + URL)
    assert "Developer profile: I'm new to Go" in body
    assert "https://" not in body.split("Developer profile:")[1].split("\\n")[0]


def test_mcp_brief_issue_prompt_asks_for_a_missing_url(server):
    body = _prompt_text(server, "beginner who knows Python")
    assert "didn't include its URL" in body


def test_mcp_server_accepts_a_second_brief_for_the_same_issue(monkeypatch, tmp_path):
    # Claude Code keeps one server process across /clear, so the second request isn't a duplicate
    from firstpr import mcp_server

    github = SimpleNamespace(linked_prs=lambda repo, number: [])
    monkeypatch.setattr(mcp_server, "GitHubClient", lambda: github)
    server = mcp_server.build_server(str(tmp_path / "ws"), str(tmp_path / "out"))
    brief = {
        "repo": "acme/demo",
        "issue_url": URL,
        "title": "Fix greet",
        "difficulty": 2,
        "fit_reason": "f",
        "summary": "s",
        "files_to_change": [],
        "files_to_read": [],
        "setup_steps": [],
        "suggested_approach": [],
        "open_questions": [],
    }
    for _ in range(2):
        assert "Brief saved" in str(asyncio.run(server.call_tool("submit_brief", brief)))
    assert len(list((tmp_path / "out").rglob("*.md"))) == 2


def test_slash_command_exists():
    from pathlib import Path

    cmd = Path(__file__).resolve().parents[1] / ".claude" / "commands" / "brief-issue.md"
    assert "$ARGUMENTS" in cmd.read_text(encoding="utf-8")
