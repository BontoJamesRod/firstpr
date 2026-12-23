"""Sandbox tests.

Unit tests use a fake `docker` runner (no Docker needed). The integration test at the bottom
runs a real container and is skipped automatically when Docker isn't running.
"""

import os
import re
import subprocess
import sys
import threading
import time
import tracemalloc
from pathlib import Path

import pytest
from anthropic.lib.tools import ToolError

from firstpr.agent import make_tools
from firstpr.sandbox import (
    MAX_OUTPUT_CHARS,
    Sandbox,
    SandboxError,
    detect_ecosystem,
    run_tailed,
    tail,
)


class FakeDocker:
    """Records docker commands and answers them like a healthy Docker engine would."""

    def __init__(self, exec_result=(0, "ok\n", "")):
        self.calls: list[list[str]] = []
        self.exec_result = exec_result

    def __call__(self, cmd, **kwargs):
        args = cmd[1:]
        self.calls.append(args)
        rc, out, err = self.exec_result if args[0] == "exec" and "timeout" in args else (0, "", "")
        if args[0] == "inspect":
            out = "true\n"  # the container is still running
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
    name = run[run.index("--name") + 1]
    assert name.startswith("firstpr-acme-demo-")
    assert ["network", "disconnect", "bridge", name] in fake.calls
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


class Engine:
    """A fake docker that keeps state: which containers exist, their files and their network."""

    def __init__(self):
        self.containers: dict[str, dict] = {}
        self.broken: dict[str, str] = {}  # "disconnect" -> error text
        self.on_exec = lambda command: None

    def __call__(self, cmd, **kwargs):
        def done(rc=0, out="", err=""):
            return subprocess.CompletedProcess(cmd, rc, out, err)

        verb, *args = cmd[1:]
        if verb == "run":
            self.containers[args[args.index("--name") + 1]] = {"online": True}
            return done()
        if verb == "rm":
            self.containers.pop(args[-1], None)
            return done()
        if verb == "cp":
            self.containers[args[1].split(":")[0]]["files"] = Path(args[0]).name
            return done()
        name = {"network": args[-1], "inspect": args[-1]}.get(verb) or (
            args[2] if args[0] == "--workdir" else args[0]
        )
        if name not in self.containers:
            return done(1, "", f"Error response from daemon: No such container: {name}")
        box = self.containers[name]
        if verb == "inspect":
            return done(0, "true\n")
        if verb == "network":
            if args[0] in self.broken:
                return done(1, "", self.broken[args[0]])
            box["online"] = args[0] == "connect"
            return done()
        if "timeout" in args:
            self.on_exec(args[-1])
            if name not in self.containers:
                return done(137)
        return done(0, f"files={box.get('files')} online={box['online']}")


def _project(tmp_path, name):
    d = tmp_path / name
    d.mkdir()
    (d / "pyproject.toml").write_text("")
    return d


def test_network_that_stays_on_removes_the_sandbox(py_repo):
    """It used to go unnoticed, and the project's code then ran online."""
    engine = Engine()
    sb = Sandbox(runner=engine)
    sb.start("acme/demo", py_repo)
    engine.broken["disconnect"] = "endpoint busy"
    with pytest.raises(SandboxError, match="disconnecting the network failed: endpoint busy.*new"):
        sb.run("acme/demo", "pip install -e .", network=True)
    assert engine.containers == {}
    engine.broken.clear()
    assert sb.start("acme/demo", py_repo).startswith("Started")
    assert "online=False" in sb.run("acme/demo", "pytest").output


def test_failed_connect_removes_the_sandbox_too(py_repo):
    engine = Engine()
    sb = Sandbox(runner=engine)
    sb.start("acme/demo", py_repo)
    engine.broken["connect"] = "no such network"
    with pytest.raises(SandboxError, match="connecting the network failed: no such network"):
        sb.run("acme/demo", "pip install -e .", network=True)
    assert engine.containers == {}


def test_expired_sandbox_is_replaced_and_the_agent_told(py_repo):
    """Containers remove themselves after 30 minutes; an MCP server lives for days."""
    engine = Engine()
    sb = Sandbox(runner=engine)
    sb.start("acme/demo", py_repo)
    assert sb.start("acme/demo", py_repo).endswith("already running.")
    engine.containers.clear()
    message = sb.start("acme/demo", py_repo)
    assert "is gone" in message and "repeat the install steps" in message
    assert not message.endswith("already running.")  # run_command would hide it
    assert sb.run("acme/demo", "pytest").exit_code == 0


def test_sandbox_that_dies_during_a_command_is_not_a_test_result(py_repo):
    engine = Engine()
    sb = Sandbox(runner=engine)
    sb.start("acme/demo", py_repo)
    engine.on_exec = lambda command: engine.containers.clear()
    with pytest.raises(SandboxError, match="stopped during `pytest`.*says nothing about the pro"):
        sb.run("acme/demo", "pytest")
    engine.on_exec = lambda command: None
    assert sb.start("acme/demo", py_repo).startswith("Started")


def test_container_names_never_clash(tmp_path):
    engine = Engine()
    one, two = Sandbox(runner=engine), Sandbox(runner=engine)  # e.g. MCP server and CLI
    one.start("a-b/c", _project(tmp_path, "a-b__c"))
    one.start("a/b-c", _project(tmp_path, "a__b-c"))  # the same name once "/" is replaced
    two.start("a-b/c", tmp_path / "a-b__c")
    assert len(engine.containers) == 3
    two.close_all()
    assert "files=a-b__c" in one.run("a-b/c", "ls").output
    assert "files=a__b-c" in one.run("a/b-c", "ls").output


def test_install_and_tests_of_one_repo_do_not_overlap(py_repo):
    """The MCP server runs tool calls in threads: the tests would run while the network is on."""
    engine = Engine()
    sb = Sandbox(runner=engine)
    sb.start("acme/demo", py_repo)
    installing, results = threading.Event(), []

    def on_exec(command):
        if command == "install":
            installing.set()
            time.sleep(0.2)

    engine.on_exec = on_exec
    install = threading.Thread(target=lambda: sb.run("acme/demo", "install", network=True))
    install.start()
    assert installing.wait(10)
    results.append(sb.run("acme/demo", "pytest").output)
    install.join(10)
    assert "online=False" in results[0]


def test_endless_output_does_not_fill_memory():
    code = (
        "import sys\n"
        "for n in range(20_000): print('x' * 200)\n"
        "print('in between', file=sys.stderr, flush=True)\n"
        "print('50%\\r100%\\r\\n1 failed é')\n"  # progress bars redraw their line
        "sys.exit(3)"
    )
    tracemalloc.start()
    try:
        proc = run_tailed([sys.executable, "-u", "-X", "utf8", "-c", code], timeout=50)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1_000_000  # of 4 MB printed
    assert proc.returncode == 3 and proc.cut > 3_900_000
    assert proc.stdout.split()[-7:] == ["in", "between", "50%", "100%", "1", "failed", "é"]
    assert "\r" not in proc.stdout
    shown = tail(proc.stdout.strip(), already_cut=proc.cut)
    assert re.match(r"\.\.\. \(4,0\d\d,\d{3} earlier characters cut\)\n", shown)
    assert len(shown) < MAX_OUTPUT_CHARS + 60


def test_run_tailed_stops_a_command_that_never_ends():
    code = "while True: print('y' * 1000)"
    with pytest.raises(subprocess.TimeoutExpired):
        run_tailed([sys.executable, "-c", code], timeout=0.5)


@pytest.mark.skipif(os.name == "nt", reason="the stand-in for docker is a shell script")
def test_sandbox_commands_use_the_bounded_reader(tmp_path, py_repo):
    docker = tmp_path / "docker"
    docker.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = inspect ]; then echo true; fi\n'
        'if [ "$2" = --workdir ]; then shift 4; exec "$@"; fi\n'
    )
    docker.chmod(0o755)
    sb = Sandbox(docker=str(docker))
    sb.start("acme/demo", py_repo)
    tracemalloc.start()
    try:
        result = sb.run("acme/demo", "yes 0123456789 | head -c 5000000; echo end; exit 4")
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert result.exit_code == 4 and result.output.endswith("end")
    assert len(result.output) < MAX_OUTPUT_CHARS + 60 and peak < 1_000_000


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
        "files_to_change": [],
        "files_to_read": [],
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
