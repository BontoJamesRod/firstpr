"""Docker sandbox: run a cloned repo's commands in a locked-down, disposable container.

Each repo gets its own container. The clone is *copied* in (never mounted), so nothing the
project does can touch your files. Limits, all enforced by Docker:

- no network, except for commands the agent explicitly runs with network=True (installs);
  the container is attached to the network only for that one command, and is thrown away if
  Docker can't take it off again
- 2 CPUs, 2 GB RAM, 512 processes; all Linux capabilities dropped; no privilege escalation
- every command is killed after its timeout; the whole container removes itself after
  MAX_LIFETIME_S even if FirstPR crashes, and all containers are removed when FirstPR exits

Everything goes through the `docker` command line, so tests can swap in a fake runner.
"""

from __future__ import annotations

import atexit
import contextlib
import re
import secrets
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .workspace import running

LABEL = "firstpr.sandbox=1"
MAX_LIFETIME_S = 30 * 60
MAX_OUTPUT_CHARS = 8_000
DEFAULT_TIMEOUT_S = 120
MAX_TIMEOUT_S = 600
# Tests run lots of short processes; installs (npm) can fork a lot. Still a hard cap.
PIDS_LIMIT = 512

IMAGES = {"python": "python:3.12-slim", "node": "node:22-slim"}

Runner = Callable[..., subprocess.CompletedProcess]


class SandboxError(Exception):
    pass


@dataclass
class CommandResult:
    command: str
    exit_code: int
    duration_s: float
    output: str  # combined stdout+stderr, tail-trimmed
    timed_out: bool = False
    network: bool = False

    def render(self) -> str:
        status = "TIMED OUT" if self.timed_out else f"exit {self.exit_code}"
        net = " (network on)" if self.network else ""
        return f"$ {self.command}{net}\n[{status} after {self.duration_s:.1f}s]\n{self.output}"


def detect_ecosystem(repo_dir: Path) -> str | None:
    """'python', 'node', or None if we don't support this project type yet."""
    python_markers = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "tox.ini")
    if any((repo_dir / m).exists() for m in python_markers):
        return "python"
    if (repo_dir / "package.json").exists():
        return "node"
    return None


def tail(text: str, limit: int = MAX_OUTPUT_CHARS, already_cut: int = 0) -> str:
    """Keep the end of the output: test failures and errors are almost always at the bottom."""
    cut = already_cut + max(len(text) - limit, 0)
    if not cut:
        return text
    return f"... ({cut:,} earlier characters cut)\n" + text[-limit:]


class TailedProcess(subprocess.CompletedProcess):
    cut = 0  # bytes of output dropped before what's in stdout


def run_tailed(cmd: list[str], timeout: float, **_) -> TailedProcess:
    """subprocess.run for commands from the agent: keeps only the end of stdout+stderr.

    The container's memory limit doesn't cover our side of the pipe, so collecting everything
    would let a test suite that prints forever fill the user's memory.
    """
    keep = 4 * MAX_OUTPUT_CHARS  # a UTF-8 character has up to 4 bytes
    end, cut = bytearray(), 0
    with running(cmd, timeout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as (
        proc,
        expired,
    ):
        while chunk := proc.stdout.read1(65_536):
            end += chunk
            if len(end) > keep:
                cut += len(end) - keep
                del end[:-keep]
        proc.wait()
    if expired.is_set():
        raise subprocess.TimeoutExpired(cmd, timeout)
    text = end.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    done = TailedProcess(cmd, proc.returncode, text, "")
    done.cut = cut
    return done


def _container_name(repo: str) -> str:
    """Readable, but unique: other FirstPR processes may be working on the same repo, and
    "a-b/c" and "a/b-c" look the same here."""
    slug = re.sub(r"[^a-z0-9_.-]+", "-", repo.lower()).strip("-")
    return f"firstpr-{slug}-{secrets.token_hex(4)}"


class Sandbox:
    def __init__(self, runner: Runner | None = None, docker: str = "docker"):
        self._run = runner or subprocess.run
        self._run_tailed = runner or run_tailed
        self._docker = docker
        self._containers: dict[str, str] = {}  # repo -> container name
        # One command at a time per repo. The MCP server runs tool calls in parallel threads,
        # and an install would put the network on for a test running next to it.
        self._locks: dict[str, threading.RLock] = {}
        atexit.register(self.close_all)

    # ---- availability -----------------------------------------------------
    @staticmethod
    def available(docker: str = "docker") -> bool:
        """True if a Linux-container Docker engine is reachable (not just installed).

        Windows-container engines (e.g. GitHub's Windows runners) can't run the Linux images.
        """
        try:
            proc = subprocess.run(
                [docker, "info", "--format", "{{.OSType}}"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            return proc.returncode == 0 and proc.stdout.strip() == "linux"
        except (OSError, subprocess.TimeoutExpired):
            return False

    # ---- low level --------------------------------------------------------
    def _docker_cmd(
        self, args: list[str], timeout: float = 120, run: Runner | None = None
    ) -> subprocess.CompletedProcess:
        try:
            return (run or self._run)(
                [self._docker, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise SandboxError(f"docker {args[0]} timed out after {timeout}s") from e
        except OSError as e:
            raise SandboxError(f"could not run docker: {e}") from e

    def _check(self, proc: subprocess.CompletedProcess, what: str) -> None:
        if proc.returncode != 0:
            raise SandboxError(f"{what} failed: {(proc.stderr or proc.stdout).strip()[:500]}")

    def _lock(self, repo: str) -> threading.RLock:
        return self._locks.setdefault(repo, threading.RLock())

    def _is_running(self, name: str) -> bool:
        proc = self._docker_cmd(["inspect", "-f", "{{.State.Running}}", name], timeout=30)
        return proc.returncode == 0 and proc.stdout.strip() == "true"

    def _network(self, repo: str, name: str, action: str) -> None:
        """`connect` or `disconnect` a container. If that fails, nobody knows whether it's
        online, so it goes: the next command must not run with the network on by accident."""
        try:
            self._check(
                self._docker_cmd(["network", action, "bridge", name]), f"{action}ing the network"
            )
        except SandboxError as e:
            self.stop(repo)
            raise SandboxError(
                f"{e}. The sandbox was removed to be safe; the next command starts a new one, "
                "without anything installed so far"
            ) from e

    # ---- lifecycle --------------------------------------------------------
    def start(self, repo: str, repo_dir: Path) -> str:
        """Create the repo's container (once) and copy the clone into /work. Returns a summary."""
        with self._lock(repo):
            name = self._containers.get(repo)
            if name is None:
                return self._start(repo, repo_dir)
            if self._is_running(name):
                return f"Sandbox for {repo} is already running."
            self.stop(repo)
            return (
                f"The earlier sandbox for {repo} is gone (they last {MAX_LIFETIME_S // 60} "
                "minutes), and so is everything installed in it: repeat the install steps.\n"
                + self._start(repo, repo_dir)
            )

    def _start(self, repo: str, repo_dir: Path) -> str:
        ecosystem = detect_ecosystem(repo_dir)
        if ecosystem is None:
            raise SandboxError(
                f"{repo}: no supported project type found (looked for pyproject.toml, setup.py, "
                "requirements.txt, package.json). Verify by reading the code instead."
            )
        image = IMAGES[ecosystem]
        name = _container_name(repo)
        create = [
            "run",
            "-d",
            "--rm",
            "--name",
            name,
            "--label",
            LABEL,
            "--cpus",
            "2",
            "--memory",
            "2g",
            "--pids-limit",
            str(PIDS_LIMIT),
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--workdir",
            "/work",
            "--env",
            "HOME=/tmp/home",
            "--env",
            "PIP_DISABLE_PIP_VERSION_CHECK=1",
            "--env",
            "CI=1",
            # root is intended here (see design doc); the warning would be noise in every result
            "--env",
            "PIP_ROOT_USER_ACTION=ignore",
            image,
            "sleep",
            str(MAX_LIFETIME_S),
        ]
        self._containers[repo] = name  # already here, so that any failure below removes it
        try:
            # first run may pull the image
            self._check(self._docker_cmd(create, timeout=600), f"starting a {image} container")
            # Off the network straight away; only network=True commands reconnect briefly.
            self._network(repo, name, "disconnect")
            self._check(
                self._docker_cmd(["exec", name, "mkdir", "-p", "/work", "/tmp/home"]),
                "preparing /work",
            )
            self._check(
                self._docker_cmd(["cp", f"{repo_dir}{Path('/')}.", f"{name}:/work"], timeout=300),
                "copying the repo in",
            )
        except SandboxError:
            self.stop(repo)
            raise
        return (
            f"Started a {ecosystem} sandbox ({image}) for {repo}. The repo is at /work. "
            "Network is OFF; pass network=true only for dependency installs."
        )

    def run(
        self, repo: str, command: str, timeout_s: int = DEFAULT_TIMEOUT_S, network: bool = False
    ) -> CommandResult:
        with self._lock(repo):
            return self._run_command(repo, command, timeout_s, network)

    def _run_command(self, repo: str, command: str, timeout_s: int, network: bool) -> CommandResult:
        name = self._containers.get(repo)
        if name is None:
            raise SandboxError(f"no sandbox for {repo}; it starts automatically on first use")
        timeout_s = max(5, min(int(timeout_s), MAX_TIMEOUT_S))
        if network:
            self._network(repo, name, "connect")
        start = time.monotonic()
        try:
            # `timeout` inside the container kills the command itself; killing the docker CLI
            # alone would leave it running in the container.
            proc = self._docker_cmd(
                [
                    "exec",
                    "--workdir",
                    "/work",
                    name,
                    "timeout",
                    "-s",
                    "KILL",
                    str(timeout_s),
                    "sh",
                    "-c",
                    command,
                ],
                timeout=timeout_s + 30,
                run=self._run_tailed,
            )
        finally:
            if network:
                self._network(repo, name, "disconnect")
        duration = time.monotonic() - start
        if proc.returncode != 0 and not self._is_running(name):
            self.stop(repo)
            raise SandboxError(
                f"the sandbox stopped during `{command}` (they last {MAX_LIFETIME_S // 60} "
                "minutes), so this says nothing about the project. Run it again: a new sandbox "
                "starts, but has to be set up from scratch"
            )
        timed_out = proc.returncode in (124, 137) and duration >= timeout_s - 1
        output = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        return CommandResult(
            command,
            proc.returncode,
            duration,
            tail(output.strip(), already_cut=getattr(proc, "cut", 0)),
            timed_out=timed_out,
            network=network,
        )

    def stop(self, repo: str) -> None:
        name = self._containers.pop(repo, None)
        if name:
            with contextlib.suppress(SandboxError):
                self._docker_cmd(["rm", "-f", name], timeout=60)

    def close_all(self) -> None:
        for repo in list(self._containers):
            self.stop(repo)


def cleanup_all(docker: str = "docker") -> int:
    """Remove every FirstPR sandbox container on this machine (e.g. after a crash)."""
    proc = subprocess.run(
        [docker, "ps", "-aq", "--filter", f"label={LABEL}"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    ids = proc.stdout.split()
    if ids:
        subprocess.run([docker, "rm", "-f", *ids], capture_output=True, timeout=120)
    return len(ids)
