"""Local workspace: clone public repos and let the agent read them safely.

Every path the agent passes in is resolved and checked so it can't escape
its clone directory (e.g. "../../etc/passwd" or a symlink pointing outside).
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

WINDOWS = os.name == "nt"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", ".venv", "__pycache__"}
MAX_READ_BYTES = 40_000
MAX_LIST_ENTRIES = 300
MAX_FILE_BYTES = 5_000_000  # read_file refuses bigger files; search_code still covers them
MAX_LINE_CHARS = 4_000  # one minified line can be megabytes long

CLONE_MAX_AGE_S = 24 * 3600  # a clone of the default branch is replaced after this
CLONE_MARK = "firstpr-clone"  # in .git: "this clone is complete", plus its pin if it has one
TMP_PREFIX = ".tmp-"  # clones in progress; short, because of Windows' 260-character paths

MATCHES_PER_FILE = 5
MAX_MATCHES_COUNTED = 5_000
MAX_PATTERN_CHARS = 500
MAX_PATTERN_SIZE = 1_000  # see _expanded_size
SEARCH_TIMEOUT_S = 30
SEARCH_MEMORY_KB = 1024 * 1024  # 1 GB of address space for `git grep` (not on Windows)


class WorkspaceError(Exception):
    pass


def default_workspace() -> Path:
    """Where repos get cloned by default: a short path under your home folder.

    Cloning inside the project folder breaks on Windows when the project lives deep in the
    file system: clone path + repo file paths exceed the 260-character limit.
    """
    return Path.home() / ".firstpr" / "workspaces"


SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")


def is_repo_name(repo: str) -> bool:
    """True for a plain owner/name, which is safe to put into a path or a URL."""
    return bool(REPO_RE.fullmatch(repo)) and ".." not in repo and "." not in repo.split("/")


# ---- child processes ------------------------------------------------------


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill a process and, on Windows, what it started.

    `git` on a Windows PATH is a small launcher for the real git.exe. Killing only the launcher
    leaves git running, with its files locked and our pipe open.
    """
    if WINDOWS:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=10
            )
    with contextlib.suppress(OSError):
        proc.kill()


@contextlib.contextmanager
def running(
    cmd: list[str], timeout: float, **popen
) -> Iterator[tuple[subprocess.Popen, threading.Event]]:
    """Start a program that outlives neither `timeout` nor the block.

    Yields the process and an event that is set if the timeout killed it. Reading its output
    then simply ends, so callers can read it bit by bit instead of all at once.
    """
    expired = threading.Event()
    # stdin: never ours. In the MCP server that's the connection to the client.
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, **popen)

    def expire() -> None:
        expired.set()
        _kill_tree(proc)

    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    try:
        yield proc, expired
    finally:
        timer.cancel()
        if proc.poll() is None:
            _kill_tree(proc)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=10)
        if proc.stdout:
            proc.stdout.close()


def bounded_lines(stream: BinaryIO, limit: int) -> Iterator[tuple[bytes, bool]]:
    """Lines of a binary stream as (line, was it cut), each at most `limit` bytes.

    Plain iteration would load a whole line first, however long it is.
    """
    while line := stream.readline(limit):
        cut = False
        end = line
        while not end.endswith(b"\n") and (end := stream.readline(65_536)):
            cut = cut or bool(end.rstrip(b"\r\n"))
        yield line.rstrip(b"\r\n"), cut


# ---- git --------------------------------------------------------------------


def _git_args(windows: bool = WINDOWS) -> list[str]:
    """`git` plus the settings every call gets.

    The agent picks which repo is cloned, so git must not use the owner's logins: no saved
    passwords (credential.helper), no ~/.netrc and no login header.
    """
    args = [
        "git",
        "-c",
        "core.longpaths=true",  # let git on Windows write paths over 260 characters
        "-c",
        "credential.helper=",  # an empty value clears all helpers set before it
        "-c",
        "http.emptyAuth=true",  # log in as nobody, or curl takes the login from ~/.netrc (see
        # _git_env for Windows)
        "-c",
        "http.https://github.com/.extraHeader=",
    ]
    if windows:
        # A repo's symlink can point to \\server\share, and following it (even just to see where
        # it leads) sends the user's Windows login there. As plain files they lead nowhere.
        args += ["-c", "core.symlinks=false"]
    return args


def _git_env() -> dict[str, str]:
    """No login prompts, and no Git LFS downloads: a repo's .lfsconfig names any host it likes.

    Also no ~/.netrc: git's network library (curl) reads logins from it, and the Windows build does
    so whatever http.emptyAuth says. So git gets a home folder that doesn't exist, and is told
    where the user's own settings (a proxy, say) are.
    """
    env = dict(os.environ)
    if "GIT_CONFIG_GLOBAL" not in env:
        home = Path(env.get("HOME") or Path.home())
        xdg = Path(env.get("XDG_CONFIG_HOME") or home / ".config") / "git" / "config"
        settings = next((p for p in (home / ".gitconfig", xdg) if p.is_file()), None)
        if settings:
            env["GIT_CONFIG_GLOBAL"] = str(settings)
    nowhere = str(Path.home() / ".firstpr" / "no-home")
    return {
        **env,
        "HOME": nowhere,
        "USERPROFILE": nowhere,  # where Windows looks next
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "GCM_INTERACTIVE": "never",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }


def _run_git(args: list[str], timeout: float, what: str = "git") -> tuple[int, str]:
    """(exit code, start of the output) of a git command."""
    # The output goes to a file: with a pipe, a leftover child process that still holds it
    # could keep us waiting long after the timeout.
    try:
        with tempfile.TemporaryFile() as out:
            with running(args, timeout, stdout=out, stderr=subprocess.STDOUT, env=_git_env()) as (
                proc,
                expired,
            ):
                proc.wait()
            if expired.is_set():
                raise WorkspaceError(f"{what} timed out after {timeout}s")
            out.seek(0)
            return proc.returncode, out.read(10_000).decode("utf-8", "replace").strip()
    except OSError as e:
        raise WorkspaceError(f"could not run git: {e}") from e


def _without_ssh(url: str) -> list[str]:
    """Settings that keep `url` off SSH, which always logs in as the owner.

    `git config url.git@github.com:.insteadOf https://github.com/` is common. Git applies the
    longest matching rule, so one for the full URL wins. Rules that lead to another http(s)
    address (a company mirror) are left alone.
    """
    code, out = _run_git([*_git_args(), "ls-remote", "--get-url", url], 30)
    actual = out.splitlines()[-1] if code == 0 and out else url
    if re.match(r"(https?|file|git)://", actual):
        return []
    return ["-c", f"url.{url}.insteadOf={url}"]


# ---- files --------------------------------------------------------------------


def _patiently(action, *args):
    """Call `action`, retrying for a few seconds when access is denied: on Windows a virus
    scanner or the search indexer often holds new files for a moment."""
    for wait in (0.1, 0.3, 0.6, 1.0):
        try:
            return action(*args)
        except PermissionError:
            time.sleep(wait)
    return action(*args)


def remove_tree(path: Path) -> None:
    """Delete a folder with everything in it, or raise WorkspaceError.

    Git makes its pack files read-only and Windows won't delete those, so a plain rmtree leaves
    a half-deleted clone behind.
    """
    target = str(path)
    if WINDOWS and not target.startswith("\\\\"):
        target = "\\\\?\\" + os.path.abspath(target)  # allows paths over 260 characters

    def make_writable(func, failed_path, exc) -> None:
        if func not in (os.unlink, os.rmdir) or not isinstance(exc, PermissionError):
            raise exc
        os.chmod(failed_path, stat.S_IRWXU)
        func(failed_path)

    def delete() -> None:
        if sys.version_info >= (3, 12):
            shutil.rmtree(target, onexc=make_writable)
        else:
            shutil.rmtree(target, onerror=lambda f, p, info: make_writable(f, p, info[1]))

    try:
        if os.path.lexists(target):
            _patiently(delete)
    except OSError as e:
        if os.path.lexists(target):  # else another process deleted it at the same time
            raise WorkspaceError(f"could not delete {path}: {e}") from e


def _printable(name: str) -> str:
    """A file name as valid text. Names that aren't UTF-8 come back from Python with stand-ins
    (lone surrogates) that can't be sent as JSON: they used to kill the MCP server."""
    return os.fsencode(name).decode("utf-8", "replace")


# ---- search patterns ------------------------------------------------------------


REPEAT_RE = re.compile(r"\{(\d*),?(\d*)\}|\+")


def _bracket_end(pattern: str, i: int) -> int:
    """Where the [...] that starts at `i` ends (the length of the pattern if it doesn't)."""
    i += 1
    i += pattern.startswith("^", i)
    i += pattern.startswith("]", i)  # a "]" in first place is an ordinary character
    while i < len(pattern) and pattern[i] != "]":
        if pattern.startswith(("[:", "[.", "[="), i):  # e.g. [:alpha:]
            end = pattern.find(pattern[i + 1] + "]", i + 2)
            i = end + 1 if end > 0 else len(pattern)
        i += 1
    return i


def _expanded_size(pattern: str) -> int:
    """Length of a regex with its repeats written out: "(ab{3}){2}" is 8.

    Git's regex engine really writes them out before it searches, so a short pattern with
    nested repeats, like ((a{1,200}){1,200}){1,200}, takes gigabytes.
    """
    outer: list[int] = []  # sizes of the unfinished groups around the current one
    size = last = i = 0  # last: size of the item that a repeat would apply to
    while i < len(pattern):
        char = pattern[i]
        if char == "(":
            outer.append(size)
            size = last = 0
        elif char == ")" and outer:
            last = size
            size += outer.pop()
        elif repeat := REPEAT_RE.match(pattern, i):
            bounds = [int(n) for n in repeat.groups() if n]
            times = 2 if char == "+" else max(bounds, default=1)  # x+ becomes xx*
            size += last * (times - 1)
            last *= times
            i = repeat.end() - 1
        elif char not in "*?|^$":
            size += 1
            last = 1
            if char == "[":
                i = _bracket_end(pattern, i)
            elif char == "\\":
                i += 1
        i += 1
    return size + sum(outer)


def _check_pattern(pattern: str) -> None:
    if len(pattern) > MAX_PATTERN_CHARS:
        raise WorkspaceError(
            f"pattern too long ({len(pattern)} characters, max {MAX_PATTERN_CHARS})"
        )
    try:
        pattern.encode("utf-8")
    except UnicodeEncodeError as e:
        raise WorkspaceError("pattern contains invalid characters") from e
    if "\0" in pattern:
        raise WorkspaceError("pattern contains invalid characters")
    if _expanded_size(pattern) > MAX_PATTERN_SIZE:
        raise WorkspaceError(
            "pattern repeats too much ({m,n} or + inside each other); use a simpler pattern"
        )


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
            if not SHA_RE.fullmatch(sha):
                raise WorkspaceError(f"invalid commit SHA: {sha!r}")

    # ---- repo management -------------------------------------------------
    def repo_dir(self, repo: str) -> Path:
        if not is_repo_name(repo):
            raise WorkspaceError(f"invalid repo name: {repo!r} (expected owner/name)")
        return self.root / repo.replace("/", "__")

    def clone(self, repo: str, timeout: int = 180) -> Path:
        """Clone a public repo (one commit deep) and return its folder.

        A clone of the default branch is reused for a day; a pinned one as long as it's at its
        commit. The download goes to a folder of its own and is renamed when it's complete, so
        a killed run or a second session never leaves a half clone that looks finished.
        """
        dest = self.repo_dir(repo)
        sha = self.pins.get(repo.lower())
        if self.only_pinned and sha is None:
            raise WorkspaceError(f"only {', '.join(self.pins)} can be cloned in this session")
        if self._reusable(dest, sha):
            return dest
        self._sweep()
        tmp = self._tmp_dir()
        try:
            self._download(repo, sha, tmp, timeout)
            self._put_in_place(tmp, dest, sha)
        finally:
            self._discard(tmp)  # already gone, unless the clone failed or wasn't needed
        return dest

    def _tmp_dir(self) -> Path:
        return self.root / (TMP_PREFIX + secrets.token_hex(4))

    def _reusable(self, dest: Path, sha: str | None) -> bool:
        if not (dest / ".git").is_dir():
            return False
        if sha is not None:
            return self._is_at(dest, sha)
        mark = dest / ".git" / CLONE_MARK
        try:
            pin, age = mark.read_text(encoding="utf-8"), time.time() - mark.stat().st_mtime
        except (OSError, ValueError):
            return False  # incomplete, or cloned by a version that couldn't tell
        return not pin and 0 <= age < CLONE_MAX_AGE_S

    @staticmethod
    def _is_at(folder: Path, sha: str) -> bool:
        """True if a clone is at this commit and has files."""
        code, head = _run_git([*_git_args(), "-C", str(folder), "rev-parse", "HEAD"], 30)
        has_files = any(p.name != ".git" for p in folder.iterdir())
        return code == 0 and head.startswith(sha) and has_files

    def _download(self, repo: str, sha: str | None, dest: Path, timeout: int) -> None:
        url = f"https://github.com/{repo}.git"
        git = [*_git_args(), *_without_ssh(url)]
        if sha is None:
            steps = [["clone", "--depth", "1", "--single-branch", "--quiet", url, str(dest)]]
        else:
            # Exactly one commit, no later history: the fix must not be in the clone.
            dest.mkdir(parents=True)
            git += ["-C", str(dest)]
            steps = [
                ["init", "--quiet"],
                ["remote", "add", "origin", url],
                ["fetch", "--depth", "1", "--quiet", "origin", sha],
                ["checkout", "--quiet", "FETCH_HEAD"],
            ]
        for step in steps:
            code, out = _run_git([*git, *step], timeout, what="clone")
            if code != 0 and re.search("could not read Username|Authentication failed", out):
                # What GitHub's "log in first" looks like without a login
                raise WorkspaceError(f"clone failed: {repo} doesn't exist or isn't public")
            if code != 0:
                raise WorkspaceError(f"clone failed: {out[:500]}")
        if sha is not None and not self._is_at(dest, sha):
            raise WorkspaceError(f"clone failed: {repo} is empty or not at commit {sha[:12]}")
        (dest / ".git" / CLONE_MARK).write_text(sha or "", encoding="utf-8")

    def _put_in_place(self, tmp: Path, dest: Path, sha: str | None) -> None:
        old = None
        try:
            if dest.exists():
                if self._reusable(dest, sha):
                    return  # another session was faster; its clone is as good as ours
                old = self._tmp_dir()  # renaming can't replace a folder that has files in it
                _patiently(os.rename, dest, old)
            _patiently(os.rename, tmp, dest)
        except OSError as e:
            if not self._reusable(dest, sha):
                raise WorkspaceError(
                    f"could not move the new clone to {dest}: {e}. Close programs that use that "
                    "folder, or delete it"
                ) from e
        finally:
            if old:
                self._discard(old)

    def _discard(self, folder: Path) -> None:
        """Delete a temporary folder. If that fails, say so but carry on: nothing ever reads
        these folders, and _sweep tries again another day."""
        try:
            remove_tree(folder)
        except WorkspaceError as e:
            print(f"firstpr: {e}", file=sys.stderr, flush=True)

    def _sweep(self) -> None:
        """Delete what killed runs left behind."""
        for folder in self.root.glob(TMP_PREFIX + "*"):
            with contextlib.suppress(OSError):  # e.g. another session is deleting it too
                if time.time() - folder.stat().st_mtime > CLONE_MAX_AGE_S:
                    self._discard(folder)

    def _safe_path(self, repo: str, rel: str) -> Path:
        base = self.repo_dir(repo).resolve()
        if not base.exists():
            raise WorkspaceError(f"{repo} is not cloned yet; call clone_repo first")
        # Checked as text, before anything touches the disk: on Windows, only looking at
        # \\server\share already sends the user's login to that server.
        win = PureWindowsPath(rel)
        if win.drive or win.root:
            raise WorkspaceError(
                f"path must be relative to the repository root, like src/app.py: {rel!r}"
            )
        try:
            if "\0" in rel:
                raise ValueError("null character")
            rel.encode("utf-8")
            # Models write src\app.py for Windows projects
            target = (base / rel.replace("\\", "/")).resolve()
        except (OSError, RuntimeError, ValueError) as e:  # RuntimeError: symlink loop
            raise WorkspaceError(f"invalid path: {rel!r}") from e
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
                rel = _printable(child.relative_to(base).as_posix())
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
        size = target.stat().st_size
        if size > MAX_FILE_BYTES:
            raise WorkspaceError(
                f"{path} is too big to read ({size / 1e6:.0f} MB, max {MAX_FILE_BYTES / 1e6:.0f} "
                "MB); use search_code to find the lines you need"
            )
        out: list[str] = []
        used = total = 0
        full = False
        with target.open("rb") as f:
            if b"\x00" in f.read(4096):
                return "(binary file, not shown)"
            f.seek(0)
            # Keeps going after the last line it shows: the header says how many there are
            for total, (raw, cut) in enumerate(bounded_lines(f, 4 * MAX_LINE_CHARS), 1):
                if full or total < start_line or (end_line and total > end_line):
                    continue
                text = raw.decode("utf-8", errors="replace")
                if cut or len(text) > MAX_LINE_CHARS:
                    text = text[:MAX_LINE_CHARS] + f" … (line cut at {MAX_LINE_CHARS:,} characters)"
                line = f"{total:>5}  {text}"
                used += len(line) + 1
                full = used > MAX_READ_BYTES
                out.append(f"... (truncated; read from line {total} to continue)" if full else line)
        return f"{path} ({total} lines)\n" + "\n".join(out)

    def search_code(self, repo: str, pattern: str, max_results: int = 50) -> str:
        base = self._safe_path(repo, "")
        _check_pattern(pattern)
        cmd = [
            *_git_args(),
            "-C",
            str(base),
            "grep",
            "--threads=2",  # each thread has its own copy of the regex
            "-n",
            "-z",  # file name, line number and text separated by NUL: names can contain ":"
            "-I",
            "-E",
            # One more than we show, to know when a file has further matches
            f"--max-count={MATCHES_PER_FILE + 1}",
            "-e",
            pattern,
        ]
        if not WINDOWS:
            # A hostile or careless regex may still need lots of memory. (macOS has no such
            # limit; the shell then goes on without it.)
            limit = 'ulimit -v "$0" 2>/dev/null; exec "$@"'
            cmd = ["sh", "-c", limit, str(SEARCH_MEMORY_KB), *cmd]

        lines: list[str] = []
        shown = found = in_file = 0
        current = last_shown = None
        with (
            tempfile.TemporaryFile() as err,
            running(cmd, SEARCH_TIMEOUT_S, stdout=subprocess.PIPE, stderr=err, env=_git_env()) as (
                proc,
                expired,
            ),
        ):
            for raw, _ in bounded_lines(proc.stdout, 4096):
                m = re.match(rb"([^\0]+)\0(\d+)[\0:](.*)", raw, re.S)
                if not m:
                    continue
                name, number, text = (part.decode("utf-8", "replace") for part in m.groups())
                in_file = in_file + 1 if name == current else 1
                current = name
                if in_file > MATCHES_PER_FILE:
                    if last_shown == name:
                        lines.append(
                            f"... (more matches in {name}; read it or use a narrower pattern)"
                        )
                    continue
                found += 1
                if shown < max_results:
                    lines.append(f"{name}:{number}:{text}"[:300])
                    shown += 1
                    last_shown = name
                if found == MAX_MATCHES_COUNTED:
                    break
            else:
                proc.wait()
                if expired.is_set():
                    raise WorkspaceError(
                        f"search stopped after {SEARCH_TIMEOUT_S}s; use a simpler pattern"
                    )
                if proc.returncode == 1:
                    return "no matches"
                if proc.returncode != 0:
                    err.seek(0)
                    why = err.read(300).decode("utf-8", "replace").strip()
                    raise WorkspaceError(f"search failed: {why or f'exit {proc.returncode}'}")
        if found > shown:
            over = "over " if found == MAX_MATCHES_COUNTED else ""
            lines.append(f"... ({over}{found - shown} more matches)")
        return "\n".join(lines)
