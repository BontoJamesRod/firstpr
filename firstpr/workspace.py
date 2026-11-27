"""Local workspace: clone public repos and let the agent read them safely.

Every path the agent passes in is resolved and checked so it can't escape
its clone directory (e.g. "../../etc/passwd" or a symlink pointing outside).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", ".venv", "__pycache__"}
MAX_READ_BYTES = 40_000
MAX_LIST_ENTRIES = 300


class WorkspaceError(Exception):
    pass


def default_workspace() -> Path:
    """Where repos get cloned by default: a short path under your home folder.

    Cloning inside the project folder breaks on Windows when the project lives deep in the
    file system: clone path + repo file paths exceed the 260-character limit.
    """
    return Path.home() / ".firstpr" / "workspaces"


SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")


class Workspace:
    def __init__(
        self,
        root: Path | str | None = None,
        pins: dict[str, str] | None = None,
        only_pinned: bool = False,
    ):
        """`pins` maps owner/name -> commit SHA to check out instead of the default branch
        (evals use the commit before the fix). With `only_pinned`, other repos can't be cloned.
        """
        root = root if root is not None else default_workspace()
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.pins = {k.lower(): v for k, v in (pins or {}).items()}
        self.only_pinned = only_pinned
        for sha in self.pins.values():
            if not SHA_RE.match(sha):
                raise WorkspaceError(f"invalid commit SHA: {sha!r}")

    # ---- repo management -------------------------------------------------
    def repo_dir(self, repo: str) -> Path:
        if not REPO_RE.match(repo) or ".." in repo:
            raise WorkspaceError(f"invalid repo name: {repo!r} (expected owner/name)")
        return self.root / repo.replace("/", "__")

    def clone(self, repo: str, timeout: int = 180) -> Path:
        dest = self.repo_dir(repo)
        sha = self.pins.get(repo.lower())
        if self.only_pinned and sha is None:
            raise WorkspaceError(f"only {', '.join(self.pins)} can be cloned in this session")
        if (dest / ".git").exists():
            return dest
        if dest.exists():
            shutil.rmtree(dest)
        url = f"https://github.com/{repo}.git"
        # core.longpaths: let git on Windows write paths over 260 characters
        git = ["git", "-c", "core.longpaths=true"]
        if sha is None:
            steps = [
                [
                    *git,
                    "clone",
                    "--depth",
                    "1",
                    "--single-branch",
                    "--filter=blob:limit=2m",
                    "--quiet",
                    url,
                    str(dest),
                ]
            ]
        else:
            # Exactly one commit, no later history: the fix must not be in the clone.
            dest.mkdir(parents=True)
            d = ["-C", str(dest)]
            steps = [
                [*git, *d, "init", "--quiet"],
                [*git, *d, "remote", "add", "origin", url],
                [
                    *git,
                    *d,
                    "fetch",
                    "--depth",
                    "1",
                    "--filter=blob:limit=2m",
                    "--quiet",
                    "origin",
                    sha,
                ],
                [*git, *d, "checkout", "--quiet", "FETCH_HEAD"],
            ]
        try:
            for cmd in steps:
                subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)
        except subprocess.CalledProcessError as e:
            shutil.rmtree(dest, ignore_errors=True)
            raise WorkspaceError(f"clone failed: {e.stderr.strip()[:500]}") from e
        except subprocess.TimeoutExpired as e:
            shutil.rmtree(dest, ignore_errors=True)
            raise WorkspaceError(f"clone timed out after {timeout}s") from e
        return dest

    def _safe_path(self, repo: str, rel: str) -> Path:
        base = self.repo_dir(repo).resolve()
        if not base.exists():
            raise WorkspaceError(f"{repo} is not cloned yet; call clone_repo first")
        target = (base / rel.lstrip("/")).resolve()
        if target != base and base not in target.parents:
            raise WorkspaceError(f"path escapes the repository: {rel!r}")
        return target

    # ---- read-only exploration -------------------------------------------
    def list_files(self, repo: str, path: str = "", max_depth: int = 2) -> str:
        start = self._safe_path(repo, path)
        if not start.is_dir():
            raise WorkspaceError(f"not a directory: {path!r}")
        base = self.repo_dir(repo).resolve()
        lines: list[str] = []

        def walk(d: Path, depth: int) -> None:
            for child in sorted(d.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
                if len(lines) >= MAX_LIST_ENTRIES:
                    return
                if child.name in SKIP_DIRS or child.is_symlink():
                    continue
                rel = child.relative_to(base).as_posix()
                lines.append(rel + ("/" if child.is_dir() else ""))
                if child.is_dir() and depth < max_depth:
                    walk(child, depth + 1)

        walk(start, 1)
        if len(lines) >= MAX_LIST_ENTRIES:
            lines.append(f"... (truncated at {MAX_LIST_ENTRIES} entries; list a subdirectory)")
        return "\n".join(lines) or "(empty)"

    def read_file(
        self, repo: str, path: str, start_line: int = 1, end_line: int | None = None
    ) -> str:
        target = self._safe_path(repo, path)
        if not target.is_file():
            raise WorkspaceError(f"not a file: {path!r}")
        data = target.read_bytes()
        if b"\x00" in data[:4096]:
            return "(binary file, not shown)"
        lines = data.decode("utf-8", errors="replace").splitlines()
        start = max(start_line, 1)
        end = min(end_line or len(lines), len(lines))
        out, size = [], 0
        for i in range(start - 1, end):
            line = f"{i + 1:>5}  {lines[i]}"
            size += len(line) + 1
            if size > MAX_READ_BYTES:
                out.append(f"... (truncated; read from line {i + 1} to continue)")
                break
            out.append(line)
        return f"{path} ({len(lines)} lines)\n" + "\n".join(out)

    def search_code(self, repo: str, pattern: str, max_results: int = 50) -> str:
        base = self._safe_path(repo, "")
        cmd = [
            "git",
            "-c",
            "core.longpaths=true",
            "-C",
            str(base),
            "grep",
            "-n",
            "-I",
            "-E",
            "--max-count=5",
            "-e",
            pattern,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if proc.returncode == 1:
            return "no matches"
        if proc.returncode != 0:
            raise WorkspaceError(f"search failed: {proc.stderr.strip()[:300]}")
        hits = proc.stdout.splitlines()
        more = f"\n... ({len(hits) - max_results} more matches)" if len(hits) > max_results else ""
        return "\n".join(h[:300] for h in hits[:max_results]) + more
