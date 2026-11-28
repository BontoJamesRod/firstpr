"""Offline tests for the eval suite: fake GitHub, fake `claude`, no network, no subscription use."""

import asyncio
import json
import subprocess

import httpx
import pytest

from firstpr.evals import (
    EvalCase,
    build_case,
    is_code_file,
    load_dataset,
    normalize_path,
    run_case,
    save_dataset,
    score_case,
    score_run,
)
from firstpr.github import GitHubClient
from firstpr.workspace import Workspace, WorkspaceError

SHA = "a" * 40
ISSUE_ITEM = {
    "repository_url": "https://api.github.com/repos/acme/demo",
    "number": 7,
    "html_url": "https://github.com/acme/demo/issues/7",
    "title": "Crash on empty input",
    "body": "Calling parse('') raises IndexError.",
}


def fake_github(
    pr_body="Fixes #7", files=("src/demo/parse.py", "tests/test_parse.py", "CHANGELOG.md")
):
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p.endswith("/issues/7/timeline"):
            return httpx.Response(
                200,
                json=[
                    {
                        "event": "cross-referenced",
                        "source": {
                            "issue": {  # unmerged PR: ignored
                                "number": 8,
                                "repository_url": "https://api.github.com/repos/acme/demo",
                                "body": "Fixes #7",
                                "pull_request": {"merged_at": None},
                            }
                        },
                    },
                    {
                        "event": "cross-referenced",
                        "source": {
                            "issue": {
                                "number": 9,
                                "repository_url": "https://api.github.com/repos/acme/demo",
                                "body": pr_body,
                                "pull_request": {"merged_at": "2026-01-01T00:00:00Z"},
                            }
                        },
                    },
                ],
            )
        if p.endswith("/pulls/9"):
            return httpx.Response(
                200, json={"html_url": "https://github.com/acme/demo/pull/9", "base": {"sha": SHA}}
            )
        if p.endswith("/pulls/9/files"):
            return httpx.Response(200, json=[{"filename": f, "status": "modified"} for f in files])
        return httpx.Response(404, json={})

    return GitHubClient(token="", transport=httpx.MockTransport(handler))


def make_case(gold=("src/demo/parse.py",)):
    return EvalCase(
        id="acme/demo#7",
        repo="acme/demo",
        issue_number=7,
        issue_url="u",
        title="Crash",
        body="b",
        pr_number=9,
        pr_url="p",
        base_sha=SHA,
        gold_files=list(gold),
    )


# ---- dataset -----------------------------------------------------------------------------


def test_is_code_file():
    for path in ("src/a.py", "lib/x/y.js", "pkg/core.go"):
        assert is_code_file(path)
    for path in (
        "tests/test_a.py",
        "backend/leads/tests.py",
        "pkg/conftest.py",
        "src/a_test.go",
        "web/a.spec.ts",
        "docs/x.py",
        "README.md",
        "CHANGELOG.rst",
        "changes/123.bugfix",
        ".github/workflows/ci.yml",
    ):
        assert not is_code_file(path), path


def test_build_case_uses_merged_closing_pr_and_drops_tests_docs():
    case, why = build_case(fake_github(), ISSUE_ITEM, "python")
    assert why == "ok" and case.pr_number == 9 and case.base_sha == SHA
    assert case.gold_files == ["src/demo/parse.py"]
    assert "tests/test_parse.py" in case.all_changed_files


def test_build_case_skips_docs_only_and_huge_fixes():
    assert (
        build_case(fake_github(files=("README.md",)), ISSUE_ITEM)[1]
        == "fix changed only tests/docs"
    )
    big = tuple(f"src/m{i}.py" for i in range(6))
    assert "> 5" in build_case(fake_github(files=big), ISSUE_ITEM)[1]


def test_hard_mode_drops_issues_that_name_the_file():
    from firstpr.evals import build_dataset

    gh = fake_github()
    search = {"items": [{**ISSUE_ITEM, "body": "Fix it in src/demo/parse.py"}]}
    inner = gh._http._transport.handle_request

    def handler(req):
        if req.url.path == "/search/issues":
            return httpx.Response(200, json=search)
        return inner(req)

    gh._http._transport = httpx.MockTransport(handler)
    assert build_dataset(gh, limit=5, min_stars=0, max_pages=1, log=lambda _: None)
    assert not build_dataset(gh, limit=5, min_stars=0, max_pages=1, hard=True, log=lambda _: None)


def test_dataset_round_trip(tmp_path):
    path = tmp_path / "d.jsonl"
    save_dataset([make_case()], path)
    assert load_dataset(path)[0].gold_files == ["src/demo/parse.py"]


# ---- scoring -----------------------------------------------------------------------------


def test_normalize_path():
    assert normalize_path("`./src/Demo/parse.py:12`") == "src/demo/parse.py"
    assert normalize_path("src\\demo\\parse.py (lines 3-9)") == "src/demo/parse.py"
    assert normalize_path("/src/a.py:3-9") == "src/a.py"


def test_gold_named_in_issue():
    from firstpr.evals import gold_named_in_issue

    c = make_case(gold=("src/demo/parse.py",))
    c.body = "The bug is in parse.py, around the split."
    assert gold_named_in_issue(c)
    c.body = "Calling parse('') raises IndexError."  # function name, not the file
    assert not gold_named_in_issue(c)
    c.body = "see src/demo/parse.py"
    assert gold_named_in_issue(c)
    generic = make_case(gold=("pkg/__init__.py",))
    generic.body = "Export the class from __init__.py"
    assert not gold_named_in_issue(generic)  # too generic to count as pointing at the file


def test_folder_credit_only_for_files_the_fix_created():
    c = make_case(gold=("demo/new-example.json", "src/core.py"))
    c.added_files = ["demo/new-example.json"]
    s = score_case(c, {"relevant_files": ["demo/README.md"]})
    assert s["hit"] and s["new_file_folder_hit"] and not s["strict_hit"]
    # same folder as an *existing* gold file earns nothing
    s = score_case(c, {"relevant_files": ["src/other.py"]})
    assert not s["hit"]


def test_usage_limit_stops_the_run_and_resume_retries(tmp_path):
    # Regression: after Claude's 5-hour limit, 21 cases each "failed" in 6s, and --resume would
    # have skipped them forever because they had a meta.json.
    from firstpr.evals import run_eval

    calls = []

    def limited(cmd, **kw):
        calls.append(1)
        out = {"is_error": True, "result": "You've hit your 5-hour limit · resets 9am"}
        return subprocess.CompletedProcess(cmd, 1, json.dumps(out), "")

    cases = [make_case(), make_case()]
    cases[1].id = "acme/demo#8"
    run = tmp_path / "run"
    run_eval(cases, run, runner=limited, log=lambda _: None)
    assert len(calls) == 1  # stopped after the first limit message

    def works(cmd, **kw):
        calls.append(2)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": "ok"}), "")

    run_eval(cases, run, runner=works, log=lambda _: None)
    assert calls.count(2) == 2  # both re-run: the limited one and the never-started one


def test_prompt_tips_switch(tmp_path):
    from firstpr.agent import CODE_SEARCH_TIPS, SYSTEM_PROMPT

    assert CODE_SEARCH_TIPS in SYSTEM_PROMPT  # the product gets the same guidance
    prompts = []

    def fake(cmd, **kw):
        prompts.append(cmd[cmd.index("-p") + 1])
        return subprocess.CompletedProcess(cmd, 0, "{}", "")

    run_case(make_case(), tmp_path / "a", runner=fake)
    run_case(make_case(), tmp_path / "b", runner=fake, tips=False)
    assert CODE_SEARCH_TIPS in prompts[0] and CODE_SEARCH_TIPS not in prompts[1]


def test_score_case():
    case = make_case(gold=("src/a.py", "src/b.py"))
    s = score_case(case, {"relevant_files": ["src/a.py:10", "src/c.py"]})
    assert s["hit"] and s["top1"] and s["recall"] == 0.5 and s["precision"] == 0.5
    docs = score_case(case, {"relevant_files": ["src/a.py", "CHANGELOG.md", "tests/test_a.py"]})
    assert docs["precision"] == 1 / 3 and docs["code_precision"] == 1.0
    miss = score_case(case, {"relevant_files": ["src/c.py"]})
    assert not miss["hit"] and miss["recall"] == 0
    none = score_case(case, None)
    assert not none["completed"] and not none["hit"]


def test_score_run_end_to_end(tmp_path):
    run = tmp_path / "run"
    c1, c2 = make_case(), make_case()
    c2.id, c2.issue_number = "acme/demo#8", 8
    save_dataset([c1, c2], run / "cases.jsonl")
    for case, files in ((c1, ["src/demo/parse.py"]), (c2, ["src/other.py"])):
        d = run / case.id.replace("/", "_").replace("#", "_")
        (d / "briefs" / "20260101").mkdir(parents=True)
        (d / "briefs" / "20260101" / "briefs.json").write_text(
            json.dumps([{"relevant_files": files}])
        )
        (d / "meta.json").write_text(json.dumps({"duration_s": 60, "cost_usd": 0.5}))
    result = score_run(run)
    s = result["summary"]
    assert s["cases"] == 2 and s["file_hit"] == 1 and s["file_hit_rate"] == 0.5
    assert s["total_cost_usd"] == 1.0
    md = (run / "results.md").read_text(encoding="utf-8")
    assert "File hit rate: 50%" in md and "95% CI" in md


def test_crashed_runs_are_reported_not_scored(tmp_path):
    run = tmp_path / "run"
    ok, crashed = make_case(), make_case()
    crashed.id, crashed.issue_number = "acme/demo#8", 8
    save_dataset([ok, crashed], run / "cases.jsonl")
    d = run / "acme_demo_7"
    (d / "briefs" / "x").mkdir(parents=True)
    (d / "briefs" / "x" / "briefs.json").write_text(
        json.dumps([{"relevant_files": ["src/demo/parse.py"]}])
    )
    (d / "meta.json").write_text(json.dumps({"duration_s": 60}))
    (run / "acme_demo_8").mkdir()
    (run / "acme_demo_8" / "meta.json").write_text(
        json.dumps({"is_error": True, "duration_s": 0.6})
    )
    s = score_run(run)["summary"]
    assert s["cases"] == 1 and s["errored"] == 1 and s["file_hit_rate"] == 1.0


# ---- running -----------------------------------------------------------------------------


def test_run_case_uses_absolute_paths(tmp_path, monkeypatch):
    # Regression: claude runs with cwd=<case dir>; a relative --mcp-config path got doubled.
    monkeypatch.chdir(tmp_path)
    seen = {}

    def fake_claude(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, "{}", "")

    run_case(make_case(), __import__("pathlib").Path("evals/runs/r1"), runner=fake_claude)
    cfg = seen["cmd"][seen["cmd"].index("--mcp-config") + 1]
    assert __import__("os").path.isabs(cfg) and __import__("pathlib").Path(cfg).exists()


def test_placeholder_api_key_never_reaches_claude(monkeypatch):
    # Regression: `ANTHROPIC_API_KEY=sk-ant-...` from .env made the child claude fail with 401
    # instead of using the subscription login.
    from firstpr.cli import drop_placeholder_secrets
    from firstpr.evals import _clean_env

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-...")
    assert "ANTHROPIC_API_KEY" not in _clean_env()
    drop_placeholder_secrets()
    assert "ANTHROPIC_API_KEY" not in __import__("os").environ
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-real-key")
    assert _clean_env()["ANTHROPIC_API_KEY"] == "sk-ant-real-key"  # real keys are kept


def test_launch_failure_is_recorded_not_raised(tmp_path):
    # Regression: WinError 267 (cwd too long) killed the whole run at case 9 of 23.
    def broken(cmd, **kw):
        assert len(kw["cwd"]) < 200  # short working folder, not the deep case folder
        raise NotADirectoryError(267, "The directory name is invalid")

    meta = run_case(make_case(), tmp_path, runner=broken)
    assert meta["is_error"] and "directory name is invalid" in meta["launch_error"]


def test_run_case_command_is_locked_down(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "parent-session")
    seen = {}

    def fake_claude(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return subprocess.CompletedProcess(
            cmd,
            0,
            json.dumps(
                {"result": "done", "total_cost_usd": 0.42, "num_turns": 9, "is_error": False}
            ),
            "",
        )

    meta = run_case(make_case(), tmp_path, runner=fake_claude)
    cmd = seen["cmd"]
    assert cmd[1] == "-p" and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--tools") + 1] == ""  # no built-in tools: no web, no shell
    assert cmd[cmd.index("--allowedTools") + 1] == "mcp__firstpr"
    assert not any(k.upper().startswith("CLAUDE") for k in seen["env"])
    cfg = json.loads((tmp_path / "acme_demo_7" / "mcp.json").read_text())
    args = cfg["mcpServers"]["firstpr"]["args"]
    assert f"acme/demo@{SHA}" in args and "--no-sandbox" in args
    assert meta["cost_usd"] == 0.42 and not meta["is_error"]


# ---- eval mode: no leaks -----------------------------------------------------------------


def test_eval_server_hides_issue_tools(tmp_path):
    from firstpr.mcp_server import build_server

    srv = build_server(str(tmp_path / "ws"), str(tmp_path / "out"), eval_pin=("acme/demo", SHA))
    names = {t.name for t in asyncio.run(srv.list_tools())}
    assert "search_issues" not in names and "read_issue" not in names
    assert {"clone_repo", "read_file", "submit_brief"} <= names


def test_pinned_workspace_refuses_other_repos(tmp_path):
    ws = Workspace(tmp_path, pins={"acme/demo": SHA}, only_pinned=True)
    with pytest.raises(WorkspaceError, match="only acme/demo"):
        ws.clone("someone/else")
    with pytest.raises(WorkspaceError, match="invalid commit SHA"):
        Workspace(tmp_path, pins={"acme/demo": "main; rm -rf /"})
