"""The eval suite's answer key, labels, scoring and resume. Offline.

Each test here is a way the published numbers were, or could have been, wrong.
"""

import json
import subprocess
import threading
import time

import httpx
import pytest

from firstpr import cli
from firstpr.evals import (
    EvalCase,
    build_case,
    gold_named_in_issue,
    is_code_file,
    load_dataset,
    load_run_settings,
    normalize_path,
    recheck_dataset,
    run_eval,
    save_dataset,
    score_case,
    score_run,
)
from firstpr.github import GitHubClient

SHA = "c" * 40
ITEM = {
    "repository_url": "https://api.github.com/repos/acme/demo",
    "number": 7,
    "html_url": "https://github.com/acme/demo/issues/7",
    "title": "Crash on empty input",
    "body": "It crashes.",
}


def quiet(_):
    pass


def case(n=7, gold=("src/engine.py",), **kw):
    base = dict(
        id=f"acme/demo#{n}", repo="acme/demo", issue_number=n, issue_url="u", title="Crash",
        body="It crashes.", pr_number=20, pr_url="p", base_sha=SHA, gold_files=list(gold),
    )  # fmt: skip
    return EvalCase(**{**base, **kw})


def pr(number, merged=True, repo="acme/demo", files=(("src/engine.py", "MODIFIED"),), n_files=None):
    return {
        "number": number, "url": f"https://github.com/{repo}/pull/{number}", "merged": merged,
        "baseRefOid": SHA, "changedFiles": n_files or len(files),
        "repository": {"nameWithOwner": repo},
        "files": {"nodes": [{"path": p, "changeType": k} for p, k in files]},
    }  # fmt: skip


def graphql(closer=None, refs=(), rest_files=None):
    def handler(req):
        if req.url.path == "/graphql":
            issue = {
                "timelineItems": {"nodes": [{"closer": closer}]},
                "closedByPullRequestsReferences": {"nodes": list(refs)},
            }
            return httpx.Response(200, json={"data": {"repository": {"issue": issue}}})
        assert req.url.path.endswith("/files")
        return httpx.Response(200, json=rest_files)

    return GitHubClient(token="t", transport=httpx.MockTransport(handler))


# ---- which pull request fixed it (with a token: GitHub's own record) --------------------------


def test_closed_by_a_squash_commit_uses_the_linked_pr():
    # flint#3271: `closer` was a commit; the old code picked an unrelated PR that mentioned it
    found, _ = build_case(graphql(closer={}, refs=[pr(4100)]), ITEM)
    assert found.pr_number == 4100


@pytest.mark.parametrize(
    "closer, refs, why",
    [
        (None, [pr(538, merged=False)], "no merged PR"),  # lenis#215: closed by hand
        (pr(5), [pr(5), pr(6)], "fixed across 2 PRs"),
        (pr(5, repo="acme/upstream"), [], "no merged PR"),
        (pr(5, n_files=137), [], "137 files"),
        (pr(5, files=[("docs/a.md", "MODIFIED")]), [], "only tests/docs"),
    ],
)
def test_unclear_fixes_are_skipped(closer, refs, why):
    found, reason = build_case(graphql(closer, refs), ITEM)
    assert found is None and why in reason


def test_renamed_files_use_the_name_before_the_fix():
    files = [("src/new_name.py", "RENAMED"), ("src/made.py", "ADDED"), ("old.py", "DELETED")]
    rest = [
        {"filename": "src/new_name.py", "previous_filename": "src/old_name.py",
         "status": "renamed"},
        {"filename": "src/made.py", "status": "added"},
        {"filename": "old.py", "status": "removed"},
    ]  # fmt: skip
    found, _ = build_case(graphql(pr(5, files=files), rest_files=rest), ITEM)
    assert found.gold_files == ["src/old_name.py", "src/made.py"]
    assert found.added_files == ["src/made.py"]


# ---- without a token: only mentions to go by --------------------------------------------------


def rest(*prs, pages=1):
    """prs: (number, title, body), all merged. They sit on the last of `pages` timeline pages."""

    def handler(req):
        if req.url.path.endswith("/timeline"):
            page = int(req.url.params.get("page", 1))
            if page < pages:
                return httpx.Response(200, json=[{"event": "labeled"}] * 100)
            events = [
                {
                    "event": "cross-referenced",
                    "source": {
                        "issue": {
                            "number": n, "title": title, "body": body,
                            "repository_url": "https://api.github.com/repos/acme/demo",
                            "pull_request": {"merged_at": "2026-01-01T00:00:00Z"},
                        }
                    },
                }
                for n, title, body in prs
            ]  # fmt: skip
            return httpx.Response(200, json=events if page == pages else [])
        if req.url.path.endswith("/files"):
            return httpx.Response(200, json=[{"filename": "src/engine.py", "status": "modified"}])
        return httpx.Response(200, json={"html_url": "u", "base": {"sha": SHA}, "changed_files": 1})

    return GitHubClient(token="", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "title, body",
    [
        ("Handle empty input", "Fixes https://github.com/acme/demo/issues/7"),
        ("Fix #7: empty input", ""),
        ("Handle empty input", "resolves acme/demo#7"),
    ],
)
@pytest.mark.parametrize("pages", [1, 2])
def test_the_closing_pr_wins_over_a_mention(title, body, pages):
    gh = rest((15, "Refactor", "related to #7"), (20, title, body), pages=pages)
    assert build_case(gh, ITEM)[0].pr_number == 20


def test_mentions_alone_are_ambiguous_and_other_repos_do_not_count():
    two = rest((15, "a", "see #7"), (20, "b", "Fixes upstream/lib#7"))
    assert "can't tell which of 2" in build_case(two, ITEM)[1]
    assert build_case(rest((15, "a", "see #7")), ITEM)[0].pr_number == 15


# ---- eval check ---------------------------------------------------------------------------------


def test_recheck_corrects_drops_and_keeps():
    log = []
    wrong = case(pr_number=4063, gold=("scripts/report.py",))
    result = recheck_dataset(graphql(closer={}, refs=[pr(4100)]), [wrong], log=log.append)
    assert result.cases[0].pr_number == 4100 and result.cases[0].gold_files == ["src/engine.py"]
    assert "fixed by PR 4100, not 4063" in result.corrected[0]
    result = recheck_dataset(graphql(None), [case()], log=quiet)
    assert result.cases == [] and "no merged PR" in result.dropped[0]
    result = recheck_dataset(graphql(pr(20)), [case()], log=quiet)
    assert result.kept == 1 and not result.corrected
    named = case(body="The bug is in src/engine.py")
    assert "names the file" in recheck_dataset(graphql(pr(20)), [named], log=quiet).dropped[0]


def test_recheck_leaves_a_case_alone_when_github_cannot_answer():
    down = GitHubClient(
        token="t",
        transport=httpx.MockTransport(lambda r: httpx.Response(500)),
        sleep=lambda s: None,
    )
    result = recheck_dataset(down, [case()], log=quiet)
    assert len(result.cases) == 1 and len(result.unchecked) == 1 and not result.dropped


# ---- "hard" means the issue doesn't give the file away ------------------------------------------


@pytest.mark.parametrize(
    "gold, text",
    [
        # the five published "hard" issues that did name the file
        ("tools/x/src/spec_validator/__init__.py", "`src/spec_validator/__init__.py`, line 470"),
        ("frontend/i18n/locales/hi.json", "`frontend/i18n/locales/{ar,hi,ta,te}.json` is stale"),
        ("pyrit/datasets/remote/__init__.py", "registration in `remote/__init__.py`"),
        ("lib/iris/plot.py", "Support iris.plot.fill_betweenx"),
        ("docling_core/transforms/serializer/markdown.py", "serializer.markdown.MarkdownText"),
        # a class or module named after the file gives it away too
        ("components/shell/UserMenu.tsx", "The UserMenu overlaps the logo"),
        ("examples/batch_convert.py", "batch_convert crashes"),
        ("src/widgets/search-bar.ts", "the search-bar loses focus"),
    ],
)
def test_issues_that_give_the_file_away_are_not_hard(gold, text):
    assert gold_named_in_issue(case(gold=(gold,), body=text))


@pytest.mark.parametrize(
    "gold, text",
    [
        ("src/plot.py", "The plot is empty"),
        ("src/ui/page.tsx", "Open the page and click"),
        ("pkg/__init__.py", "Export it from __init__.py"),
        ("src/Button.tsx", "The button is misaligned"),
        ("src/engine.py", "The search-engine is slow"),
    ],
)
def test_ordinary_words_do_not_count_as_naming_the_file(gold, text):
    assert not gold_named_in_issue(case(gold=(gold,), body=text))


# ---- scoring --------------------------------------------------------------------------------------


def test_route_group_folders_are_not_one_big_file():
    c = case(gold=("app/(shop)/cart/page.tsx",))
    assert not score_case(c, {"relevant_files": ["app/(auth)/login/page.tsx"]})["hit"]
    for named in ("app/(shop)/cart/page.tsx (new)", "`app/(shop)/cart/page.tsx:12`"):
        assert score_case(c, {"relevant_files": [named]})["strict_hit"]


@pytest.mark.parametrize(
    "raw, path",
    [
        ("`src/a.py` (parser)", "src/a.py"),
        ("src/a.py - the parser", "src/a.py"),
        ("src/a.py: parse()", "src/a.py"),
        ("src/a.py(new)", "src/a.py"),
        ("docs/Getting Started.md", "docs/getting started.md"),
        ("My App/main.cs (new)", "my app/main.cs"),
    ],
)
def test_normalize_keeps_folders_whole(raw, path):
    assert normalize_path(raw) == path


def test_no_folder_credit_at_the_top_of_the_repo():
    c = case(gold=("Dockerfile.dev",), added_files=["Dockerfile.dev"])
    assert not score_case(c, {"relevant_files": ["README.md", "package.json"]})["hit"]


@pytest.mark.parametrize(
    "path",
    ["phpunit/blocks/render.php", "cypress/a.ts", "src/FooTest.java", "a/ServiceTests.cs",
     "x/__snapshots__/a.snap", "package-lock.json", "uv.lock", "go.sum", "app/user_spec.rb"],
)  # fmt: skip
def test_tests_and_lockfiles_are_not_answers(path):
    assert not is_code_file(path)


@pytest.mark.parametrize("path", ["src/latest.java", "src/contest.cs", "lib/inspector.rb"])
def test_words_ending_in_test_are_still_code(path):
    assert is_code_file(path)


def finished(run, c, files=None, **meta):
    d = run / c.id.replace("/", "_").replace("#", "_")
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps({"base_sha": c.base_sha, "duration_s": 9, **meta}))
    if files is not None:
        (d / "briefs" / "x").mkdir(parents=True, exist_ok=True)
        (d / "briefs" / "x" / "briefs.json").write_text(json.dumps([{"relevant_files": files}]))


def test_timeouts_and_late_failures_count_as_misses(tmp_path):
    cases = [case(n) for n in range(1, 7)]
    save_dataset(cases, tmp_path / "cases.jsonl")
    finished(tmp_path, cases[0], ["src/engine.py"], num_turns=9)
    finished(tmp_path, cases[1], is_error=True, timed_out=True)
    finished(tmp_path, cases[2], is_error=True, num_turns=38, agent_summary="Prompt is too long")
    limit = "You've hit your 5-hour limit"
    finished(tmp_path, cases[3], is_error=True, num_turns=20, agent_summary=limit)
    finished(tmp_path, cases[4], is_error=True, launch_error="claude not found")
    s = score_run(tmp_path)["summary"]
    assert (s["cases"], s["file_hit"], s["errored"], s["not_run"]) == (3, 1, 2, 1)
    report = (tmp_path / "results.md").read_text(encoding="utf-8")
    assert "Timed out or failed without a brief (scored as misses) | 2" in report
    assert "Not run yet | 1" in report


def test_a_duplicate_case_is_scored_once(tmp_path):
    save_dataset([case(1), case(1), case(2)], tmp_path / "cases.jsonl")
    finished(tmp_path, case(1), ["src/engine.py"])
    finished(tmp_path, case(2), ["src/other.py"])
    s = score_run(tmp_path)["summary"]
    assert (s["cases"], s["file_hit"]) == (2, 1)


# ---- running and resuming ---------------------------------------------------------------------


def claude(calls, result="ok", **out):
    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": result, **out}), "")

    return run


def test_partial_rerun_never_shrinks_the_run(tmp_path):
    calls = []
    cases = [case(n) for n in (1, 2, 3)]
    run_eval(cases, tmp_path, runner=claude(calls), log=quiet)
    run_eval([case(4)], tmp_path, runner=claude(calls), log=quiet, only={"acme/demo#4"})
    assert len(load_dataset(tmp_path / "cases.jsonl")) == 4 and len(calls) == 4


def test_a_corrected_commit_is_run_again(tmp_path):
    calls = []
    run_eval([case(1), case(2)], tmp_path, runner=claude(calls), log=quiet)
    run_eval([case(1, base_sha="d" * 40), case(2)], tmp_path, runner=claude(calls), log=quiet)
    assert len(calls) == 3


def test_jobs_run_at_the_same_time_and_stop_together_at_the_limit(tmp_path):
    together, started = threading.Barrier(3, timeout=5), []

    def three_at_once(cmd, **kw):
        started.append(1)
        together.wait()  # breaks (and fails the test) unless three really run at once
        out = {"is_error": True, "result": "You've hit your 5-hour limit"}
        return subprocess.CompletedProcess(cmd, 1, json.dumps(out), "")

    log = []
    run_eval([case(n) for n in range(1, 10)], tmp_path, runner=three_at_once, log=log.append,
             jobs=3)  # fmt: skip
    time.sleep(0)
    assert len(started) == 3 and sum("stopping:" in line for line in log) == 1


@pytest.fixture
def eval_cli(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    save_dataset([case(n) for n in (1, 2)], tmp_path / "hard.jsonl")
    save_dataset([case(9)], tmp_path / "evals" / "dataset.jsonl")
    calls = []
    monkeypatch.setattr("firstpr.evals.subprocess.run", claude(calls, modelUsage={"opus": {}}))

    def run(*args):
        return cli.main(["eval", "run", *args])

    run.calls, run.folder = calls, lambda: next((tmp_path / "evals" / "runs").iterdir())
    return run


def test_resume_keeps_the_runs_own_dataset_model_and_prompt(eval_cli, capsys):
    eval_cli("--dataset", "hard.jsonl", "--model", "sonnet", "--no-tips", "--limit", "1")
    folder = eval_cli.folder()
    assert load_run_settings(folder)["model"] == "sonnet"
    assert eval_cli("--resume", str(folder)) == 0
    assert len(load_dataset(folder / "cases.jsonl")) == 2  # not the default dataset's case 9
    assert len(eval_cli.calls) == 2
    first, second = eval_cli.calls
    assert first[first.index("--model") + 1] == second[second.index("--model") + 1] == "sonnet"
    assert first[2].count("Finding the code") == second[2].count("Finding the code") == 0
    assert eval_cli("--resume", str(folder), "--model", "opus") == 2
    assert "was started with model=sonnet" in capsys.readouterr().err
    assert "| Model | opus |" in (folder / "results.md").read_text(encoding="utf-8")


def test_unknown_case_and_folder_are_refused(eval_cli, tmp_path):
    assert eval_cli("--dataset", "hard.jsonl", "--case", "acme/demo#99") == 2
    assert eval_cli("--resume", str(tmp_path / "nope")) == 2
    assert eval_cli.calls == []


def test_build_never_wipes_a_dataset(monkeypatch, tmp_path):
    path = tmp_path / "d.jsonl"
    save_dataset([case(1)], path)
    limited = httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={})
    monkeypatch.setattr(
        cli,
        "GitHubClient",
        lambda: GitHubClient(token="t", transport=httpx.MockTransport(lambda r: limited)),
    )
    before = path.read_bytes()
    assert cli.main(["eval", "build", "--out", str(path)]) == 2  # exists: say what you mean
    assert cli.main(["eval", "build", "--out", str(path), "--force"]) == 1  # found nothing
    assert path.read_bytes() == before


def test_eval_check_writes_only_with_fix(monkeypatch, tmp_path, capsys):
    path = tmp_path / "d.jsonl"
    save_dataset([case(1, pr_number=99)], path)
    monkeypatch.setattr(cli, "GitHubClient", lambda: graphql(pr(20)))
    assert cli.main(["eval", "check", "--dataset", str(path)]) == 1
    assert load_dataset(path)[0].pr_number == 99
    assert cli.main(["eval", "check", "--dataset", str(path), "--fix"]) == 0
    assert load_dataset(path)[0].pr_number == 20


def test_eval_mode_sandbox_has_no_network(tmp_path):
    from firstpr.mcp_server import OfflineSandbox
    from firstpr.sandbox import SandboxError

    ran = []

    class Fake:
        name = "inner"

        def run(self, *args):
            ran.append(args)

    sandbox = OfflineSandbox(Fake())
    with pytest.raises(SandboxError, match="network access is off"):
        sandbox.run("a/b", "git fetch origin main", 60, True)
    sandbox.run("a/b", "pytest", 60, False)
    assert ran == [("a/b", "pytest", 60, False)] and sandbox.name == "inner"


def test_datasets_have_the_same_line_endings_on_every_system(tmp_path):
    """Built on Windows, committed from Linux: every line would show up as changed."""
    out = tmp_path / "set.jsonl"
    save_dataset([case(1)], out)
    save_dataset([case(2)], out, append=True)
    assert out.read_bytes().count(b"\n") == 2 and b"\r" not in out.read_bytes()
