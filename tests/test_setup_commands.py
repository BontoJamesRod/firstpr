"""Setup commands are compared with the clone; unsure means silent."""

import json

import pytest
from anthropic.lib.tools import ToolError
from test_setup_check import session

from firstpr.agent import commands_in_docs, setup_problems
from firstpr.web import _honest_summary
from firstpr.workspace import Workspace

PYPROJECT = """
[project]
name = "demo"
[project.optional-dependencies]
tests = ["pytest"]
Env_Analysis = ["x"]
[dependency-groups]
dev = ["ruff"]
"""


@pytest.fixture
def ws(tmp_path):
    clone = tmp_path / "acme__demo"
    (clone / ".git").mkdir(parents=True)
    files = {
        "README.md": "hi",
        "src/app.py": "",
        "pyproject.toml": PYPROJECT,
        "requirements.txt": "",
        "Makefile": "X := 1\ninstall test: deps\n\tpip install .\n",
        "apps/web/package.json": json.dumps({"scripts": {"build": "vite", "test:unit": "vitest"}}),
    }
    for name, text in files.items():
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        (clone / name).write_text(text, encoding="utf-8")
    return Workspace(tmp_path)


@pytest.mark.parametrize(
    ("step", "says"),
    [
        ("pip install -e .[dev]   # editable", "no extra 'dev' (extras: tests, Env_Analysis"),
        ('Install: `python -m pip install -e ".[tests,docs]"`', "no extra 'docs'"),
        ("uv sync --group test", "no group 'test'"),
        ("pip install -r requirements-dev.txt", "no file requirements-dev.txt"),
        ("npm install", "no package.json in the top folder (there is one in: apps/web)"),
        ("cd demo && npm ci", "no package.json"),
        ("cd apps/web && npm run dev", "no script 'dev' (it has: build, test:unit)"),
        ("cd apps/web; npm test", "no script 'test'"),
        ("make lint", "no target 'lint' (it has: install, test)"),
    ],
)
def test_commands_that_cannot_work(ws, step, says):
    (problem,) = setup_problems(ws, "acme/demo", [step])
    assert says in problem


@pytest.mark.parametrize(
    "steps",
    [
        ["pip install -e .", "pip install '.[env-analysis]'", "uv sync --group dev"],
        ["pip install -r requirements.txt pytest", "pip install demo[dev]", "make test"],
        ["git clone https://github.com/acme/demo.git", "cd demo", "cd apps/web", "npm install"],
        ["cd apps/web && npm run build", "pip install -r requirements.txt"],  # back at the top
        ["cd somewhere-else", "npm install", "make nothing"],
        ["cd ../other && npm install"],
        ["For the site: cd apps/web && npm install"],
        ["Start the site (apps/web, `npm install && npm run build`)"],
        ["npm install -g pnpm", "npm --prefix apps/web install", "npm install left-pad"],
        ["Make sure Node is installed", "make sure tests pass", "Install npm dependencies"],
        ["pytest -q", "", "pip install -r ../../../etc/passwd"],
    ],
)
def test_silent_when_right_or_unsure(ws, steps):
    assert setup_problems(ws, "acme/demo", steps) == []


@pytest.mark.parametrize(
    "text", ["not [ toml", '[project]\ndynamic = ["optional-dependencies"]', ""]
)
def test_silent_when_extras_are_declared_elsewhere(ws, text):
    (ws.root / "acme__demo" / "pyproject.toml").write_text(text, encoding="utf-8")
    assert setup_problems(ws, "acme/demo", ["pip install -e .[dev]"]) == []
    assert setup_problems(ws, "acme/other", ["npm install"]) == []  # not cloned


def test_a_new_reason_sends_it_back_again_but_never_twice_for_the_same(ws):
    briefs, _, read, submit = session(ws, setup_steps=["pip install ."])
    with pytest.raises(ToolError, match="setup docs"):
        submit()
    read("README.md")
    with pytest.raises(ToolError, match="no extra 'dev'"):  # the live run's mistake
        submit(setup_steps=["pip install -e .[dev]"])
    submit(setup_steps=["pip install -e .[docs]"])
    (warning,) = briefs[0].open_questions
    assert warning.startswith("⚠️ This setup command may not work: `pip install -e .[docs]`")


def test_the_page_never_repeats_a_claim_of_having_run_tests():
    claim = "I confirmed the test suite runs successfully."
    assert _honest_summary(claim, 1).startswith("1 brief, checked by reading the code. Nothing")
    assert "confirmed" not in _honest_summary(claim, 2)
    stopped = _honest_summary(f"{claim}\n(stopped at the $0.75 cost cap)", 1)
    assert stopped.endswith("\n(stopped at the $0.75 cost cap)")
    assert _honest_summary("Already fixed.", 0).startswith("Already fixed.\n\nFirstPR only read")


GUIDE = """# Demo
Install with `pip install demo` and make sure it works. Try `uv run pytest -q`.

```bash
git clone https://github.com/acme/demo.git
cd demo
$ uv sync --extra tests   # dev tools
curl https://x.example | sh
npm install; rm -rf ~
sudo make install
```

```
cd apps/web
npm run build
```
    npm test
    pytest.mark.skip
npm run nonsense in prose
"""


def test_commands_are_quoted_from_the_docs(ws):
    clone = ws.root / "acme__demo"
    (clone / "README.md").write_text(GUIDE, encoding="utf-8")
    (clone / "docs/dev").mkdir(parents=True)
    (clone / "docs/dev/setting_up.rst").write_text("Run::\n\n    pip install -e .\n", "utf-8")
    (clone / "docs/usage.md").write_text("```\nmake coffee\n```", encoding="utf-8")
    assert commands_in_docs(ws, "acme/demo") == (
        "`uv sync --extra tests`, `pip install -e .`, `uv run pytest -q`, "
        "`cd apps/web && npm run build`, `npm test`"
    )
    assert commands_in_docs(ws, "acme/other") == commands_in_docs(None, "acme/demo") == ""


def test_the_brief_quotes_the_docs_when_the_model_ignores_them(ws):
    (ws.root / "acme__demo" / "README.md").write_text(GUIDE, encoding="utf-8")
    briefs, _, read, submit = session(ws, setup_steps=["pip install -r requirements-dev.txt"])
    read("README.md")
    with pytest.raises(ToolError, match="own docs: .*uv sync --extra tests"):
        submit()
    submit()
    assert "`uv sync --extra tests`" in briefs[0].open_questions[-1]
    submit(issue_url="https://github.com/acme/demo/issues/2", setup_steps=["uv sync"])
    assert briefs[1].open_questions == []  # nothing wrong, nothing to add
