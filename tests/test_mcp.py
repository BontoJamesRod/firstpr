"""Offline tests for the MCP server (no network, no API key)."""

import asyncio
import json
import subprocess

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from firstpr.cli import mcp_config
from firstpr.mcp_server import build_server

EXPECTED_TOOLS = {
    "search_issues",
    "read_issue",
    "clone_repo",
    "list_files",
    "read_file",
    "search_code",
    "submit_brief",
}

BRIEF = {
    "repo": "acme/demo",
    "issue_url": "https://github.com/acme/demo/issues/1",
    "title": "Fix greet",
    "difficulty": 2,
    "fit_reason": "f",
    "summary": "s",
    "files_to_change": ["app.py"],
    "files_to_read": [],
    "setup_steps": ["python -m pytest"],
    "suggested_approach": ["edit greet in app.py"],
    "open_questions": [],
}


@pytest.fixture
def server(tmp_path):
    srv = build_server(str(tmp_path / "ws"), str(tmp_path / "out"))
    repo = tmp_path / "ws" / "acme__demo"
    repo.mkdir(parents=True)
    (repo / "app.py").write_text("print('hi')\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    return srv


def run(coro):
    return asyncio.run(coro)


def text_of(result) -> str:
    return "".join(getattr(c, "text", "") for c in result.content)


def test_exposes_all_seven_tools(server):
    tools = run(server.list_tools())
    assert {t.name for t in tools} == EXPECTED_TOOLS
    read = next(t for t in tools if t.name == "read_file")
    assert set(read.input_schema["required"]) == {"repo", "path"}


def test_tool_call_works(server):
    result = run(server.call_tool("read_file", {"repo": "acme/demo", "path": "app.py"}))
    assert "print('hi')" in text_of(result)


def test_expected_errors_reach_the_model(server):
    # The hint must survive: a generic "Error executing tool" would leave the model stuck.
    with pytest.raises(ToolError, match="path escapes the repository"):
        run(server.call_tool("read_file", {"repo": "acme/demo", "path": "../../etc/passwd"}))


def test_submit_brief_writes_files(server, tmp_path):
    result = run(server.call_tool("submit_brief", BRIEF))
    assert "Written to" in text_of(result)
    md = list((tmp_path / "out").glob("*/01-*.md"))
    assert len(md) == 1 and "# Fix greet" in md[0].read_text(encoding="utf-8")
    data = json.loads(next((tmp_path / "out").glob("*/briefs.json")).read_text(encoding="utf-8"))
    assert data[0]["repo"] == "acme/demo"


def test_find_issues_prompt(server):
    prompts = run(server.list_prompts())
    assert [p.name for p in prompts] == ["find_issues", "brief_issue"]
    request = "beginner, comfortable with Python, 2 issues"
    result = run(server.get_prompt("find_issues", {"request": request}))
    body = json.dumps(result.model_dump(), default=str)
    assert request in body  # the whole multi-word request survives as one argument


def test_claude_code_slash_command_passes_full_text():
    from pathlib import Path

    cmd = Path(__file__).resolve().parents[1] / ".claude" / "commands" / "find-issues.md"
    assert "$ARGUMENTS" in cmd.read_text(encoding="utf-8")


def test_mcp_config_points_at_this_python(tmp_path):
    cfg = mcp_config(tmp_path)["mcpServers"]["firstpr"]
    assert cfg["type"] == "stdio" and cfg["args"][:3] == ["-m", "firstpr", "mcp"]
    assert str(tmp_path.resolve() / "briefs") in cfg["args"]
    assert "--workspace" not in cfg["args"]  # clones use the short default path
