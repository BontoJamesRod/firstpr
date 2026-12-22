"""Local memory of issues FirstPR has already handled (see docs/design/memory.md).

One small JSON file, ~/.firstpr/memory.json:

    {"issues": {"pytorch/ignite#3940": {"status": "briefed", "at": "...", "brief": "..."}}}

Set FIRSTPR_MEMORY=off to disable it.

Reading never fails: a file that can't be read counts as empty. Writing takes a lock, because a
CLI run and the MCP server may do it at the same time, and raises OSError when it can't be done
safely (`submit_brief` ignores that; `firstpr memory mark` shouldn't claim it worked).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

LOCK_STALE_S = 10.0  # a write takes milliseconds: an older lock was left by a killed process
LOCK_WAIT_S = 15.0
STATUSES = ("briefed", "taken", "rejected")
ISSUE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#\d+$")
ISSUE_URL_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(\d+)")


def default_path() -> Path:
    return Path.home() / ".firstpr" / "memory.json"


def issue_id_from_url(url: str) -> str | None:
    """'https://github.com/a/b/issues/7' -> 'a/b#7' (None if it isn't an issue URL)."""
    m = ISSUE_URL_RE.search(url or "")
    return f"{m.group(1)}#{m.group(2)}" if m else None


def enabled_by_env() -> bool:
    return os.environ.get("FIRSTPR_MEMORY", "").strip().lower() not in {"off", "0", "false", "no"}


def _patiently(action, *args):
    """Call `action`, retrying when access is denied: Windows refuses to open or replace a file
    during the moment another process is using it."""
    for _ in range(20):
        try:
            return action(*args)
        except PermissionError:
            time.sleep(0.02)
    return action(*args)


class Memory:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else default_path()
        self._warned: set[str] = set()

    def _warn(self, message: str) -> None:
        if message not in self._warned:  # searches read the file again and again
            self._warned.add(message)
            print(f"firstpr: {message}", file=sys.stderr, flush=True)

    # ---- storage ----------------------------------------------------------
    def _load(self) -> dict | None:
        """The file's content, or None if it makes no sense (damaged, or edited by hand with a
        typo). Raises OSError if it exists but can't be read."""
        try:
            raw = _patiently(self.path.read_bytes)
        except FileNotFoundError:
            return {"issues": {}}
        if not raw.strip():
            return {"issues": {}}
        try:
            # Bytes, not text: json then also accepts the byte order mark that Notepad and
            # PowerShell add, and PowerShell's UTF-16
            data = json.loads(raw)
        except (ValueError, RecursionError):
            return None
        ok = isinstance(data, dict) and isinstance(data.get("issues"), dict)
        return data if ok else None

    def _load_for_change(self) -> dict:
        """Like _load, but moves a damaged file aside, so that saving can't wipe it."""
        data = self._load()
        if data is not None:
            return data
        backup = self.path.with_name(f"{self.path.name}.bad-{datetime.now():%Y%m%d-%H%M%S-%f}")
        _patiently(os.rename, self.path, backup)
        self._warn(f"{self.path} isn't valid JSON; starting a new one, the old one is {backup}")
        return {"issues": {}}

    def _save(self, data: dict) -> None:
        """Atomic: write a temp file next to it, then rename over it."""
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".memory-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, sort_keys=True)
            _patiently(os.replace, tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        """Hold memory.json.lock around load, change and save, so no update gets lost."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.name + ".lock")
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except FileExistsError:
                pass
            except PermissionError:
                # Windows says this about a lock that is just being deleted. Elsewhere it means
                # the folder is read-only, and waiting won't help.
                if os.name != "nt":
                    raise
            with contextlib.suppress(OSError):  # gone already, or in use on Windows
                if abs(time.time() - lock.stat().st_mtime) > LOCK_STALE_S:
                    lock.unlink()
                    continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"{lock} is in use by another FirstPR process")
            time.sleep(0.01)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):  # worst case, it goes stale
                _patiently(lock.unlink)

    # ---- API ----------------------------------------------------------------
    def all(self) -> dict[str, dict]:
        try:
            data = self._load()
        except OSError:
            return {}
        if data is None:
            self._warn(f"{self.path} isn't valid JSON, so your marks are ignored")
            return {}
        # Entries edited by hand may have any shape; the rest of the code relies on this one
        return {
            k: v
            for k, v in data["issues"].items()
            if isinstance(v, dict)
            and isinstance(v.get("status"), str)
            and isinstance(v.get("at", ""), str)
        }

    def get(self, issue_id: str) -> dict | None:
        return self.all().get(issue_id.lower())

    def record(self, issue_id: str, status: str, brief: str | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        if not ISSUE_ID_RE.fullmatch(issue_id):
            raise ValueError(f"issue id must look like owner/name#123, got {issue_id!r}")
        with self._locked():
            data = self._load_for_change()
            entry = data["issues"].get(issue_id.lower())
            if not isinstance(entry, dict):
                entry = {}
            # A user's own decision (taken/rejected) isn't overwritten by a later re-brief.
            if status == "briefed" and entry.get("status") in ("taken", "rejected"):
                entry["brief"] = brief or entry.get("brief")
            else:
                entry.update(status=status, at=datetime.now().isoformat(timespec="seconds"))
                if brief:
                    entry["brief"] = brief
            data["issues"][issue_id.lower()] = entry
            self._save(data)

    def forget(self, issue_id: str) -> bool:
        with self._locked():
            data = self._load_for_change()
            found = data["issues"].pop(issue_id.lower(), None) is not None
            if found:
                self._save(data)
        return found


def repo_summary(entries: dict[str, dict], repo: str) -> str | None:
    """The user's past decisions in one repo, e.g. 'you took 1 issue here before (familiar
    codebase); you rejected 2 here'. None when there's nothing to say.

    This is the feedback loop: taken issues mean the user already knows the codebase and its
    maintainers; rejections mean the repo (or its kind of work) didn't suit them.
    """
    prefix = repo.lower() + "#"
    counts = {"taken": 0, "rejected": 0}
    for issue_id, entry in entries.items():
        if issue_id.startswith(prefix) and entry.get("status") in counts:
            counts[entry["status"]] += 1
    parts = []
    if counts["taken"]:
        parts.append(f"you took {counts['taken']} issue(s) here before (familiar codebase)")
    if counts["rejected"]:
        parts.append(f"you rejected {counts['rejected']} issue(s) here before")
    return "; ".join(parts) or None


def describe(entry: dict, now: datetime | None = None) -> str:
    """Human/agent-readable note, e.g. 'already briefed 2 days ago'."""
    when = ""
    try:
        days = ((now or datetime.now()) - datetime.fromisoformat(entry["at"])).days
        when = " today" if days == 0 else (" yesterday" if days == 1 else f" {days} days ago")
    except (KeyError, TypeError, ValueError):  # missing or edited by hand
        pass
    return {
        "briefed": f"already briefed{when}",
        "taken": f"the user is working on this (marked{when})",
        "rejected": f"the user rejected this (marked{when})",
    }.get(entry.get("status", ""), "seen before")
