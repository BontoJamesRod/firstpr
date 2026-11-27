"""Docker sandbox: run a cloned repo's commands in a locked-down, disposable container.

Each repo gets its own container. The clone is *copied* in (never mounted), so nothing the
project does can touch your files. Limits, all enforced by Docker:

- no network, except for commands the agent explicitly runs with network=True (installs);
  the container is attached to the network only for that one command
- 2 CPUs, 2 GB RAM, 512 processes; all Linux capabilities dropped; no privilege escalation
- every command is killed after its timeout; the whole container removes itself after
  MAX_LIFETIME_S even if FirstPR crashes, and all containers are removed when FirstPR exits

Everything goes through the `docker` command line, so tests can swap in a fake runner.
"""

from __future__ import annotations

import atexit
import contextlib
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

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


def tail(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    """Keep the end of the output: test failures and errors are almost always at the bottom."""
    if len(text) <= limit:
        return text
    return f"... ({len(text) - limit:,} earlier characters cut)\n" + text[-limit:]


def _container_name(repo: str) -> str:
    return "firstpr-" + re.sub(r"[^a-z0-9_.-]+", "-", repo.lower()).strip("-")


class Sandbox:
    def __init__(self, runner: Runner | None = None, docker: str = "docker"):
        self._run = runner or subprocess.run
        self._docker = docker
        self._containers: dict[str, str] = {}  # repo -> container name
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
    def _docker_cmd(self, args: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
        try:
            return self._run(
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

    # ---- lifecycle --------------------------------------------------------
    def start(self, repo: str, repo_dir: Path) -> str:
        """Create the repo's container (once) and copy the clone into /work. Returns a summary."""
        if repo in self._containers:
            return f"Sandbox for {repo} is already running."
        ecosystem = detect_ecosystem(repo_dir)
        if ecosystem is None:
            raise SandboxError(
                f"{repo}: no supported project type found (looked for pyproject.toml, setup.py, "
                "requirements.txt, package.json). Verify by reading the code instead."
            )
        image = IMAGES[ecosystem]
        name = _container_name(repo)
        self._docker_cmd(["rm", "-f", name], timeout=60)  # leftover from a crashed run

        proc = self._docker_cmd(
            [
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
            ],
            timeout=600,
        )  # first run may pull the image
        self._check(proc, f"starting a {image} container")
        self._containers[repo] = name
        try:
            # Off the network straight away; only network=True commands reconnect briefly.
            self._check(
                self._docker_cmd(["network", "disconnect", "bridge", name]),
                "disconnecting the network",
            )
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
        name = self._containers.get(repo)
        if name is None:
            raise SandboxError(f"no sandbox for {repo}; it starts automatically on first use")
        timeout_s = max(5, min(int(timeout_s), MAX_TIMEOUT_S))
        if network:
            self._check(
                self._docker_cmd(["network", "connect", "bridge", name]), "connecting the network"
            )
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
            )
        finally:
            if network:
                self._docker_cmd(["network", "disconnect", "bridge", name])
        duration = time.monotonic() - start
        timed_out = proc.returncode in (124, 137) and duration >= timeout_s - 1
        output = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        return CommandResult(
            command,
            proc.returncode,
            duration,
            tail(output.strip()),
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
