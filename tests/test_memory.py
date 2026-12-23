"""Offline tests for memory (never touches the real ~/.firstpr/memory.json)."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

import firstpr
from firstpr import memory as memory_module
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
    "files_to_change": [],
    "files_to_read": [],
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


@pytest.mark.parametrize(
    "encoding", ["utf-8-sig", "utf-16"], ids=["Notepad", "PowerShell 5.1 redirect"]
)
def test_file_saved_by_a_windows_editor_still_works(mem, encoding):
    mem.record("a/b#1", "rejected")
    mem.path.write_text(mem.path.read_text(encoding="utf-8"), encoding=encoding)
    assert mem.get("a/b#1")["status"] == "rejected"
    mem.record("a/b#2", "briefed")
    assert set(mem.all()) == {"a/b#1", "a/b#2"}


@pytest.mark.parametrize("damage", ['{"issues": {"a/b#1": {"status": "rejected",}}}', "[]", "{}"])
def test_damaged_file_is_kept_as_a_backup(mem, capsys, damage):
    """One stray comma used to cost every mark: the next brief overwrote the file."""
    mem.path.write_text(damage, encoding="utf-8")
    assert mem.all() == {} and mem.all() == {}
    assert mem.path.read_text(encoding="utf-8") == damage  # reading changes nothing
    assert capsys.readouterr().err.count("isn't valid JSON, so your marks are ignored") == 1
    mem.record("x/y#1", "briefed")
    assert set(mem.all()) == {"x/y#1"}
    (backup,) = mem.path.parent.glob("memory.json.bad-*")
    assert backup.read_text(encoding="utf-8") == damage
    assert backup.name in capsys.readouterr().err


def test_empty_file_needs_no_backup(mem):
    mem.path.write_text("\n")
    mem.record("a/b#1", "taken")
    assert [p.name for p in mem.path.parent.iterdir()] == ["memory.json"]


def test_file_that_cannot_be_read_is_not_overwritten(mem, monkeypatch):
    mem.record("a/b#1", "rejected")
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def denied(self, *args, **kw):
        raise PermissionError(13, "in use", str(self))

    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", denied)
        m.setattr(Path, "read_text", denied)
        assert mem.all() == {}  # a search goes on without its notes
        with pytest.raises(PermissionError):
            mem.record("x/y#1", "briefed")
    assert set(mem.all()) == {"a/b#1"}


def test_entries_edited_by_hand_do_not_break_a_run(mem):
    issues = {
        "acme/demo#7": "rejected",
        "acme/demo#8": {"status": ["rejected"]},
        "acme/demo#9": {"status": "taken", "at": 20261122},
        "acme/demo#10": {"status": "taken", "at": "2026-11-22T10:00:00+01:00"},
    }
    mem.path.write_text(json.dumps({"issues": issues}), encoding="utf-8")
    tools = {t.name: t for t in make_tools(_gh(), None, [], lambda _: None, memory=mem)}
    assert "you took 1 issue(s) here before" in tools["search_issues"].call({"min_stars": 0})
    assert "working on this" in describe(mem.get("acme/demo#10"))
    mem.record("acme/demo#7", "briefed")
    on_disk = json.loads(mem.path.read_text(encoding="utf-8"))["issues"]
    assert on_disk["acme/demo#7"]["status"] == "briefed"
    assert on_disk["acme/demo#8"] == {"status": ["rejected"]}  # not ours to delete


def test_parallel_writers_lose_nothing(mem):
    code = (
        "import sys; from firstpr.memory import Memory\n"
        "for i in range(60): Memory(sys.argv[1]).record(f'{sys.argv[2]}/r#{i}', 'briefed')"
    )
    env = {**os.environ, "PYTHONPATH": str(Path(firstpr.__file__).parents[1])}
    writers = [
        subprocess.Popen([sys.executable, "-c", code, str(mem.path), name], env=env)
        for name in ("one", "two", "three")
    ]
    assert [w.wait(50) for w in writers] == [0, 0, 0]
    assert len(mem.all()) == 180
    assert [p.name for p in mem.path.parent.iterdir()] == ["memory.json"]


def test_lock_left_by_a_killed_process_is_ignored(mem):
    lock = mem.path.with_name("memory.json.lock")
    for age in (3600, -3600):  # the clock may have been changed since
        lock.touch()
        os.utime(lock, (time.time() - age,) * 2)
        started = time.monotonic()
        mem.record("a/b#1", "taken")
        assert time.monotonic() - started < 5 and not lock.exists()


def test_a_held_lock_fails_the_write_but_never_the_brief(mem, monkeypatch):
    monkeypatch.setattr(memory_module, "LOCK_WAIT_S", 0.05, raising=False)
    mem.path.with_name("memory.json.lock").touch()
    with pytest.raises(OSError, match="in use by another FirstPR process"):
        mem.record("a/b#1", "taken")
    briefs = []
    tools = {t.name: t for t in make_tools(_gh(), None, briefs, lambda _: None, memory=mem)}
    assert "saved" in tools["submit_brief"].call(BRIEF)
    assert len(briefs) == 1 and mem.all() == {}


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


def test_repo_summary_counts_decisions():
    from firstpr.memory import repo_summary

    entries = {
        "acme/demo#1": {"status": "taken"},
        "acme/demo#2": {"status": "rejected"},
        "acme/demo#3": {"status": "rejected"},
        "acme/demo#4": {"status": "briefed"},  # a brief alone says nothing about preference
        "acme/demo-two#5": {"status": "rejected"},  # different repo with a shared prefix
    }
    assert repo_summary(entries, "Acme/Demo") == (
        "you took 1 issue(s) here before (familiar codebase); you rejected 2 issue(s) here before"
    )
    assert repo_summary(entries, "other/repo") is None
    assert repo_summary({"acme/demo#4": {"status": "briefed"}}, "acme/demo") is None


def test_search_shows_repo_memory_for_new_issues_in_known_repos(mem):
    mem.record("acme/demo#3", "rejected")
    mem.record("acme/demo#4", "taken")
    tools = {t.name: t for t in make_tools(_gh(), None, [], lambda _: None, memory=mem)}
    out = tools["search_issues"].call({"min_stars": 0})
    # issue #7 itself is new, so it gets the repo line, not an issue line
    assert "repo memory: you took 1 issue(s) here before" in out
    assert "you rejected 1 issue(s) here before" in out
    assert "handled before" not in out


def test_cli_says_when_a_mark_was_not_saved(monkeypatch, tmp_path, capsys):
    from firstpr.cli import main

    monkeypatch.setattr("firstpr.memory.default_path", lambda: tmp_path / "m.json")

    def locked(self, *args):
        raise OSError("another FirstPR run is writing")

    monkeypatch.setattr("firstpr.memory.Memory.record", locked)
    assert main(["memory", "mark", "a/b#3", "taken"]) == 1
    captured = capsys.readouterr()
    assert "couldn't update" in captured.err and "a/b#3: taken" not in captured.out
