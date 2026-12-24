"""Setup steps must come from the project's docs, not from habit."""

import pytest
from anthropic.lib.tools import ToolError
from test_providers import FakeProvider, _NoLinks, client_for, reply, tool_call

from firstpr.agent import (
    SETUP_NOT_CHECKED,
    SETUP_WRITTEN_EARLY,
    _save_held_back,
    is_setup_doc,
    make_tools,
    run_agent,
)
from firstpr.workspace import Workspace


@pytest.fixture
def ws(tmp_path):
    clone = tmp_path / "acme__demo"
    (clone / ".git").mkdir(parents=True)
    (clone / "src").mkdir()
    for name in ("pyproject.toml", "README.md", "src/app.py", "LICENSE"):
        (clone / name).write_text("uv sync --group dev\n", encoding="utf-8")
    return Workspace(tmp_path)


def session(ws, **kw):
    briefs, held = [], {}
    made = make_tools(None, ws, briefs, lambda _: None, held_back=held)
    tools = {t.name: t for t in made}
    args = {
        "repo": "acme/demo",
        "issue_url": "https://github.com/acme/demo/issues/1",
        "title": "t",
        "difficulty": 1,
        "fit_reason": "f",
        "summary": "s",
        "files_to_change": ["src/app.py"],
        "files_to_read": [],
        "setup_steps": ["python -m pytest"],
        "suggested_approach": ["In app.py, handle the empty name"],
        "open_questions": [],
        **kw,
    }
    return (
        briefs,
        held,
        lambda path, repo="acme/demo": tools["read_file"].call({"repo": repo, "path": path}),
        lambda **more: tools["submit_brief"].call({**args, **more}),
    )


@pytest.mark.parametrize(
    ("path", "yes"),
    [
        ("README.md", True),
        ("readme", True),
        ("README.zh-CN.md", True),
        ("apps/api/package.json", True),
        ("requirements-dev.txt", True),
        ("docs/en/contributing.md", True),
        (".github/workflows/ci.yml", True),
        ("Makefile", True),
        ("src/app.py", False),
        ("src/installer.py", False),
        ("src/setup/index.ts", False),
        ("LICENSE", False),
    ],
)
def test_is_setup_doc(path, yes):
    assert is_setup_doc(path) is yes


def test_guessed_setup_steps_are_sent_back_and_fixed(ws):
    briefs, _, read, submit = session(ws)
    read("src/app.py")
    with pytest.raises(ToolError, match=r"read_file \(README\.md, pyproject\.toml\)"):
        submit()
    assert briefs == []
    read("README.md", repo="Acme/Demo" if (ws.root / "Acme__Demo").exists() else "acme/demo")
    submit(setup_steps=["uv sync --group dev"])
    assert briefs[0].setup_steps == ["uv sync --group dev"] and briefs[0].open_questions == []


def test_a_model_that_ignores_it_is_not_stuck_but_the_brief_says_so(ws):
    briefs, _, _, submit = session(ws)
    with pytest.raises(ToolError):
        submit()
    submit()
    assert briefs[0].open_questions == [SETUP_NOT_CHECKED]


def test_one_send_back_covers_both_problems(ws):
    briefs, _, _, submit = session(ws, suggested_approach=["Look into it"])
    with pytest.raises(ToolError, match=r"src/app\.py.* Also, setup_steps"):
        submit()
    submit()
    assert len(briefs) == 1


def test_a_failed_read_does_not_count(ws):
    _, _, read, submit = session(ws)
    with pytest.raises(ToolError):
        read("CONTRIBUTING.md")
    with pytest.raises(ToolError, match="setup docs"):
        submit()


def test_no_check_without_steps_docs_or_need(ws):
    briefs, _, read, submit = session(ws)
    submit(setup_steps=[])
    for name in ("README.md", "pyproject.toml"):
        (ws.root / "acme__demo" / name).unlink()
    submit(issue_url="https://github.com/acme/demo/issues/2")  # nothing to read
    assert [b.open_questions for b in briefs] == [[], []]


def test_a_brief_saved_when_the_run_ends_keeps_the_warning(ws):
    briefs, held, read, submit = session(ws)
    with pytest.raises(ToolError):
        submit()
    read("README.md")  # read, but the run ended before the steps were rewritten
    _save_held_back(held, lambda _: None)
    assert briefs[0].open_questions == [SETUP_WRITTEN_EARLY]


@pytest.mark.parametrize("obeys", [True, False])
def test_a_model_that_forgets_to_hand_it_in_again_is_reminded_once(ws, obeys):
    """A live run: sent back, read the README, then "Brief submitted." without submitting."""

    def send(steps):
        args = {
            "repo": "acme/demo",
            "issue_url": "https://github.com/acme/demo/issues/1",
            "title": "t",
            "difficulty": 1,
            "fit_reason": "f",
            "summary": "s",
            "files_to_change": ["src/app.py"],
            "files_to_read": [],
            "setup_steps": steps,
            "suggested_approach": ["In app.py, handle the empty name"],
            "open_questions": [],
        }
        return reply(None, [tool_call("submit_brief", args)])

    readme = reply(None, [tool_call("read_file", {"repo": "acme/demo", "path": "README.md"})])
    again = [send(["uv sync --group dev"])] if obeys else []
    fake = FakeProvider([send(["pytest"]), readme, reply("Submitted."), *again, reply("done")])
    briefs, summary, _ = run_agent(
        "beginner",
        workspace_dir=str(ws.root),
        log=lambda _: None,
        use_sandbox=False,
        use_memory=False,
        provider="groq",
        model="m",
        chat_client=client_for(fake, "groq"),
        github=_NoLinks(),
    )
    asked = [b for b in fake.bodies if "NOT saved yet" in str(b["messages"][-1]["content"])]
    assert len(asked) == 1 and "acme/demo#1" in asked[0]["messages"][-1]["content"]
    assert summary == "done" and len(briefs) == 1
    assert briefs[0].setup_steps == (["uv sync --group dev"] if obeys else ["pytest"])
    assert briefs[0].open_questions == ([] if obeys else [SETUP_WRITTEN_EARLY])
