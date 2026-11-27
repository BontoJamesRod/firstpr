"""Offline tests for memory (never touches the real ~/.firstpr/memory.json)."""

import json
from datetime import datetime, timedelta

import httpx
import pytest

from firstpr.agent import make_tools
from firstpr.github import GitHubClient
from firstpr.memory import Memory, describe, issue_id_from_url

BRIEF = {
    "repo": "acme/demo",
    "issue_url": "https://github.com/acme/demo/issues/7",
    "title": "t",
    "difficulty": 2,
    "fit_reason": "f",
    "summary": "s",
    "relevant_files": [],
    "setup_steps": [],
    "suggested_approach": [],
    "open_questions": [],
}


@pytest.fixture
def mem(tmp_path):
    return Memory(tmp_path / "memory.json")


def test_issue_id_from_url():
    assert issue_id_from_url("https://github.com/a/b/issues/7") == "a/b#7"
    assert issue_id_from_url("https://github.com/a/b/pull/7") is None


def test_record_get_forget(mem):
    mem.record("Acme/Demo#7", "briefed", "briefs/x.md")
    assert mem.get("acme/demo#7")["status"] == "briefed"  # ids are case-insensitive
    assert mem.forget("acme/demo#7") and mem.get("acme/demo#7") is None
    with pytest.raises(ValueError):
        mem.record("not an id", "briefed")
    with pytest.raises(ValueError):
        mem.record("a/b#1", "maybe")


def test_user_decision_survives_rebrief(mem):
    mem.record("a/b#1", "rejected")
    mem.record("a/b#1", "briefed", "briefs/y.md")
    assert mem.get("a/b#1")["status"] == "rejected"


def test_corrupt_file_never_crashes(mem):
    mem.path.write_text("{not json", encoding="utf-8")
    assert mem.all() == {}
    mem.record("a/b#1", "briefed")  # and it recovers
    assert json.loads(mem.path.read_text(encoding="utf-8"))["issues"]["a/b#1"]


def test_describe():
    now = datetime(2026, 11, 28, 12)
    two_days = (now - timedelta(days=2)).isoformat()
    assert describe({"status": "briefed", "at": two_days}, now) == "already briefed 2 days ago"
    assert "rejected" in describe({"status": "rejected", "at": now.isoformat()}, now)


def _gh():
    item = {
        "repository_url": "https://api.github.com/repos/acme/demo",
        "number": 7,
        "title": "Crash",
        "html_url": "https://github.com/acme/demo/issues/7",
        "labels": [],
        "comments": 0,
        "created_at": "2026-11-01T00:00:00Z",
        "body": "",
    }
    return GitHubClient(
        token="",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"items": [item]})),
    )


def test_search_marks_known_issues_and_brief_records(mem, tmp_path):
    tools = {t.name: t for t in make_tools(_gh(), None, [], lambda _: None, memory=mem)}
    out = tools["search_issues"].call({"min_stars": 0})
    assert "memory:" not in out
    tools["submit_brief"].call(BRIEF)
    assert mem.get("acme/demo#7")["status"] == "briefed"
    out = tools["search_issues"].call({"min_stars": 0})
    assert "memory: already briefed today" in out and "1 of these were handled before" in out


def test_no_memory_no_annotations(tmp_path):
    tools = {t.name: t for t in make_tools(_gh(), None, [], lambda _: None)}
    assert "memory:" not in tools["search_issues"].call({"min_stars": 0})


def test_cli_mark_and_list(monkeypatch, tmp_path, capsys):
    from firstpr.cli import main

    monkeypatch.setattr("firstpr.memory.default_path", lambda: tmp_path / "m.json")
    assert main(["memory", "mark", "https://github.com/a/b/issues/3", "taken"]) == 0
    assert main(["memory", "list"]) == 0
    assert "a/b#3" in capsys.readouterr().out
    assert main(["memory", "forget", "a/b#3"]) == 0
    assert main(["memory", "mark", "nonsense", "taken"]) == 2
