"""Sandbox tests.

Unit tests use a fake `docker` runner (no Docker needed). The integration test at the bottom
runs a real container and is skipped automatically when Docker isn't running.
"""

import os
import subprocess

import pytest
from anthropic.lib.tools import ToolError

from firstpr.agent import make_tools
from firstpr.sandbox import Sandbox, SandboxError, detect_ecosystem, tail


class FakeDocker:
    """Records docker commands and answers them like a healthy Docker engine would."""

    def __init__(self, exec_result=(0, "ok\n", "")):
        self.calls: list[list[str]] = []
        self.exec_result = exec_result

    def __call__(self, cmd, **kwargs):
        args = cmd[1:]
        self.calls.append(args)
        rc, out, err = self.exec_result if args[0] == "exec" and "timeout" in args else (0, "", "")
        return subprocess.CompletedProcess(cmd, rc, out, err)

    def find(self, first: str) -> list[list[str]]:
        return [c for c in self.calls if c[0] == first]


@pytest.fixture
def py_repo(tmp_path):
    d = tmp_path / "acme__demo"
    d.mkdir()
    (d / "pyproject.toml").write_text("[project]\nname='demo'\n")
    return d


def test_detect_ecosystem(tmp_path):
    assert detect_ecosystem(tmp_path) is None
    (tmp_path / "package.json").write_text("{}")
    assert detect_ecosystem(tmp_path) == "node"
    (tmp_path / "requirements.txt").write_text("")
    assert detect_ecosystem(tmp_path) == "python"  # python wins when both exist


def test_tail_keeps_the_end():
    out = tail("x" * 100 + "ERROR at the end", limit=20)
    assert out.endswith("ERROR at the end") and "earlier characters cut" in out


def test_start_uses_locked_down_container(py_repo):
    fake = FakeDocker()
    msg = Sandbox(runner=fake).start("acme/demo", py_repo)
    run = fake.find("run")[0]
    for flag in ("--cap-drop", "--pids-limit", "--memory", "--cpus", "--rm"):
        assert flag in run
    assert "no-new-privileges" in run and "python:3.12-slim" in run
    assert ["network", "disconnect", "bridge", "firstpr-acme-demo"] in fake.calls
    assert fake.find("cp"), "repo must be copied in, not mounted"
    assert not any(a in ("-v", "--volume", "--mount") for a in run)
    assert "Network is OFF" in msg


def test_network_only_for_that_command(py_repo):
    fake = FakeDocker()
    sb = Sandbox(runner=fake)
    sb.start("acme/demo", py_repo)
    fake.calls.clear()
    sb.run("acme/demo", "pip install -e .", network=True)
    names = [c[0] + ("-" + c[1] if c[0] == "network" else "") for c in fake.calls]
    assert names == ["network-connect", "exec", "network-disconnect"]


def test_command_has_inner_timeout_and_reports_exit(py_repo):
    fake = FakeDocker(exec_result=(1, "", "AssertionError: boom"))
    sb = Sandbox(runner=fake)
    sb.start("acme/demo", py_repo)
    result = sb.run("acme/demo", "pytest -x", timeout_s=9999)
    exec_cmd = fake.find("exec")[-1]
    assert exec_cmd[exec_cmd.index("timeout") + 3] == "600"  # clamped to MAX_TIMEOUT_S
    assert result.exit_code == 1 and "AssertionError: boom" in result.render()


def test_unsupported_project_type(tmp_path):
    with pytest.raises(SandboxError, match="no supported project type"):
        Sandbox(runner=FakeDocker()).start("acme/demo", tmp_path)


def test_failed_copy_removes_container(py_repo):
    fake = FakeDocker()

    def runner(cmd, **kw):
        if cmd[1] == "cp":
            fake.calls.append(cmd[1:])
            return subprocess.CompletedProcess(cmd, 1, "", "no space left")
        return fake(cmd, **kw)

    sb = Sandbox(runner=runner)
    with pytest.raises(SandboxError, match="copying the repo in failed"):
        sb.start("acme/demo", py_repo)
    assert fake.calls[-1][:2] == ["rm", "-f"] and "acme/demo" not in sb._containers


def _ws_with_clone(tmp_path):
    from firstpr.workspace import Workspace

    ws = Workspace(tmp_path / "ws")
    repo = ws.repo_dir("acme/demo")
    (repo / ".git").mkdir(parents=True)
    (repo / "pyproject.toml").write_text("")
    return ws


def test_run_command_tool_only_with_sandbox(tmp_path):
    ws = _ws_with_clone(tmp_path)
    without = {t.name for t in make_tools(None, ws, [], lambda _: None)}
    with_sb = {
        t.name
        for t in make_tools(None, ws, [], lambda _: None, sandbox=Sandbox(runner=FakeDocker()))
    }
    assert "run_command" not in without and with_sb - without == {"run_command"}


def test_run_command_tool_starts_sandbox_and_needs_clone(tmp_path):
    ws = _ws_with_clone(tmp_path)
    tools = {
        t.name: t
        for t in make_tools(None, ws, [], lambda _: None, sandbox=Sandbox(runner=FakeDocker()))
    }
    out = tools["run_command"].call({"repo": "acme/demo", "command": "echo hi"})
    assert "Started a python sandbox" in out and "[exit 0" in out
    with pytest.raises(ToolError, match="not cloned"):
        tools["run_command"].call({"repo": "acme/other", "command": "ls"})


def test_verification_rules(tmp_path):
    ws = _ws_with_clone(tmp_path)
    base = {
        "repo": "acme/demo",
        "issue_url": "https://github.com/acme/demo/issues/1",
        "title": "t",
        "difficulty": 2,
        "fit_reason": "f",
        "summary": "s",
        "relevant_files": [],
        "setup_steps": [],
        "suggested_approach": [],
        "open_questions": [],
    }
    no_sb = {t.name: t for t in make_tools(None, ws, [], lambda _: None)}
    with pytest.raises(ToolError, match="must be read_only"):
        no_sb["submit_brief"].call({**base, "verification": "reproduced", "evidence": "x"})

    briefs = []
    sb = {
        t.name: t
        for t in make_tools(None, ws, briefs, lambda _: None, sandbox=Sandbox(runner=FakeDocker()))
    }
    with pytest.raises(ToolError, match="needs evidence"):
        sb["submit_brief"].call({**base, "verification": "reproduced"})
    with pytest.raises(ToolError, match="must be one of"):
        sb["submit_brief"].call({**base, "verification": "trust me"})
    sb["submit_brief"].call(
        {**base, "verification": "reproduced", "evidence": "$ pytest\n1 failed"}
    )
    md = briefs[0].to_markdown()
    assert "✅ bug reproduced in a sandbox" in md and "## Evidence" in md and "1 failed" in md


# ---- real Docker ------------------------------------------------------------------------

# CI sets FIRSTPR_REQUIRE_DOCKER=1 on Linux runners, so there this test can't silently skip.
docker_up = pytest.mark.skipif(
    not Sandbox.available() and os.environ.get("FIRSTPR_REQUIRE_DOCKER") != "1",
    reason="Docker engine not running",
)


@docker_up
def test_real_container_is_isolated(tmp_path):
    repo = tmp_path / "demo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("")
    (repo / "hello.py").write_text("print('hello from the sandbox')\n")
    sb = Sandbox()
    try:
        sb.start("acme/demo", repo)
        assert "hello from the sandbox" in sb.run("acme/demo", "python hello.py").output
        # No network by default...
        offline = sb.run(
            "acme/demo",
            "python -c \"import socket; socket.create_connection(('pypi.org', 443), 5)\"",
        )
        assert offline.exit_code != 0
        # ...and commands are killed at their timeout.
        slow = sb.run("acme/demo", "sleep 30", timeout_s=5)
        assert slow.timed_out
    finally:
        sb.close_all()
