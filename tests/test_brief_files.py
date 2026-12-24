"""A brief's two file lists: what to change, and what to read first."""

import json

import httpx
import pytest
from anthropic.lib.tools import ToolError
from test_providers import FakeProvider, _NoLinks, client_for, reply, tool_call

from firstpr.agent import Brief, files_without_step, make_tools, run_agent
from firstpr.evals import EvalCase, compare_runs, render_comparison, score_case
from firstpr.providers import ProviderError
from firstpr.workspace import Workspace


def submit(briefs, ws=None, **kw):
    tools = {t.name: t for t in make_tools(None, ws, briefs, lambda _: None)}
    args = {
        "repo": "acme/demo",
        "issue_url": "https://github.com/acme/demo/issues/1",
        "title": "t",
        "difficulty": 1,
        "fit_reason": "f",
        "summary": "s",
        "files_to_change": ["src/app.py"],
        "files_to_read": [],
        "setup_steps": [],
        "suggested_approach": ["In app.py, handle the empty name"],
        "open_questions": [],
        **kw,
    }
    return lambda **more: tools["submit_brief"].call({**args, **more})


@pytest.mark.parametrize(
    ("path", "step", "explained"),
    [
        ("src/app.py", "Change src/app.py", True),
        ("src/app.py:12", "Change `app.py`", True),
        ("src/TopBar.tsx", "Hide the menu in TopBar below 640 px", True),
        ("src/app.py", "Rename application.py", False),
        ("src/app.py", "", False),
        ("docs/new page.md (new)", "Write `docs/new page.md`", True),
        ("src/a.py (the parser)", "Fix a.py", True),
        # every folder has one of these, so the folder has to be named (or the file itself)
        ("src/read-more/index.ts", "Search the index for it", False),
        ("src/read-more/index.ts", "Do the same in read-more", True),
        ("pkg/__init__.py", "Export it from `__init__.py`", True),
        (".eslintrc.json", "Turn the rule on in .eslintrc.json", True),
        ("Makefile", "Add a makefile target", True),
    ],
)
def test_files_without_step(path, step, explained):
    assert files_without_step([path], ["First, look around", step]) == ([] if explained else [path])


def test_a_file_without_a_step_is_sent_back_once():
    briefs = []
    send = submit(briefs, files_to_change=["src/app.py", "src/base.py"])
    with pytest.raises(ToolError, match=r"what to change in: src/base\.py\. .*files_to_read"):
        send()
    assert briefs == []
    send(files_to_change=["src/app.py"], files_to_read=["src/base.py"])
    assert briefs[0].files_to_change == ["src/app.py"] and briefs[0].files_to_read == [
        "src/base.py"
    ]


def test_a_model_that_repeats_itself_is_not_stuck():
    briefs = []
    send = submit(briefs, suggested_approach=["Look into it"])
    with pytest.raises(ToolError):
        send()
    send()
    assert len(briefs) == 1
    with pytest.raises(ToolError, match="what to change in"):  # each issue is asked about
        send(issue_url="https://github.com/acme/demo/issues/2")


def test_files_to_read_must_exist_and_are_not_repeated(tmp_path):
    ws = Workspace(tmp_path)
    src = ws.repo_dir("acme/demo") / "src"
    src.mkdir(parents=True)
    (ws.repo_dir("acme/demo") / ".git").mkdir()
    (src / "app.py").write_text("")
    briefs = []
    send = submit(briefs, ws)
    with pytest.raises(ToolError, match="don't exist in the clone: src/made_up.py"):
        send(files_to_read=["src/made_up.py"])
    send(files_to_read=["src/app.py"])
    assert briefs[0].files_to_read == []


def test_the_reading_list_stays_short():
    briefs = []
    submit(briefs)(files_to_read=[f"src/{n}.py" for n in range(9)])
    assert briefs[0].files_to_read == [f"src/{n}.py" for n in range(5)]


def test_markdown_shows_both_lists():
    brief = Brief("a/b", "u", "t", 1, "f", "s", ["a.py"], [], [], files_to_read=["b.py"])
    text = brief.to_markdown()
    assert "## Files to change\n- `a.py`\n\n## Read first\n- `b.py`\n\n## Get it running" in text
    brief.files_to_read = []
    assert "Read first" not in brief.to_markdown()


CASE = EvalCase("a/b#1", "a/b", 1, "", "", "", 2, "", "0" * 40, ["src/a.py", "src/b.py"])


def test_a_fix_file_under_read_first_is_a_miss():
    s = score_case(CASE, {"files_to_change": ["src/c.py"], "files_to_read": ["./src/a.py"]})
    assert not s["hit"] and s["code_precision"] == 0 and s["gold_only_in_read"] == ["src/a.py"]
    assert s["named_anywhere"] and not s["strict_hit"]
    s = score_case(CASE, {"files_to_change": ["src/a.py"], "files_to_read": ["src/a.py", "x.py"]})
    assert s["strict_hit"] and s["code_precision"] == 1 and s["gold_only_in_read"] == []
    old = score_case(CASE, {"relevant_files": ["src/a.py", "x.py"]})  # briefs from older runs
    assert old["strict_hit"] and old["code_precision"] == 0.5 and old["named_anywhere"]


def test_compare_runs_pairs_the_cases_both_finished():
    def run(rows):
        keys = ("strict_hit", "named_anywhere", "top1", "code_precision", "precision", "recall")
        cases = [{"case": c, **dict.fromkeys(keys, v)} for c, v in rows.items()]
        return {"cases": cases}

    before, after = (
        run({"a": 0.0, "b": 1.0, "c": 0.0, "x": 1.0}),
        run({"a": 1.0, "b": 1.0, "c": 1.0}),
    )
    after["cases"].append({"case": "x", "infra_error": True})
    c = compare_runs(before, after)
    assert c["cases"] == 3 and c["gained"] == ["a", "c"] and c["lost"] == []
    m = c["metrics"]["code_precision"]
    assert m["change"] == pytest.approx(2 / 3) and m["ci95"] == (0.0, 1.0)
    assert compare_runs(before, after) == c  # same numbers every time
    text = render_comparison(c)
    assert "| 33.3% | 100.0% | +66.7 points (+0.0 to +100.0) |" in text and "(a, c)" in text
    assert compare_runs(before, after, {"b"})["cases"] == 1
    assert "no finished case in common" in render_comparison(compare_runs(before, after, {"zzz"}))
    json.dumps(c)


ARGS = {
    "repo": "acme/demo",
    "issue_url": "https://github.com/acme/demo/issues/7",
    "title": "Unclear",
    "difficulty": 1,
    "fit_reason": "f",
    "summary": "s",
    "files_to_change": ["src/app.py"],
    "files_to_read": [],
    "setup_steps": [],
    "suggested_approach": ["Look into it"],
    "open_questions": [],
}


@pytest.mark.parametrize("ending", ["finished", "stopped", "too many turns", "crashed"])
def test_a_brief_that_was_sent_back_is_never_lost(tmp_path, ending):
    """It's a finished brief that could be clearer. However the run ends, it has to be there."""
    replies = [reply(None, [tool_call("submit_brief", ARGS)])]
    if ending == "finished":  # the model gives up on it, also when reminded
        replies += [reply("That's all."), reply("Really.")]
    if ending == "crashed":
        replies.append(httpx.Response(401, json={"error": {"message": "bad key"}}))
    fake, written = FakeProvider(replies), []

    def go():
        return run_agent(
            "x",
            workspace_dir=str(tmp_path),
            log=lambda _: None,
            use_sandbox=False,
            use_memory=False,
            provider="groq",
            model="m",
            chat_client=client_for(fake, "groq"),
            github=_NoLinks(),
            on_brief=lambda b: written.append(b.title),
            should_stop=(lambda: True) if ending == "stopped" else None,
            max_iterations=1 if ending == "too many turns" else 5,
        )

    if ending == "crashed":
        with pytest.raises(ProviderError):
            go()
    else:
        briefs, _, _ = go()
        assert [b.title for b in briefs] == ["Unclear"]
    assert written == ["Unclear"]
