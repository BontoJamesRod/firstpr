"""Local memory of issues FirstPR has already handled (see docs/design/memory.md).

One small JSON file, ~/.firstpr/memory.json:

    {"issues": {"pytorch/ignite#3940": {"status": "briefed", "at": "...", "brief": "..."}}}

Set FIRSTPR_MEMORY=off to disable it.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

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


class Memory:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else default_path()

    # ---- storage ----------------------------------------------------------
    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data.get("issues"), dict) else {"issues": {}}
        except (OSError, ValueError, AttributeError):
            return {"issues": {}}  # missing or unreadable: start fresh, never crash a run

    def _save(self, data: dict) -> None:
        """Atomic: write a temp file next to it, then rename over it."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".memory-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    # ---- API ----------------------------------------------------------------
    def all(self) -> dict[str, dict]:
        return self._load()["issues"]

    def get(self, issue_id: str) -> dict | None:
        return self.all().get(issue_id.lower())

    def record(self, issue_id: str, status: str, brief: str | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        if not ISSUE_ID_RE.match(issue_id):
            raise ValueError(f"issue id must look like owner/name#123, got {issue_id!r}")
        data = self._load()
        entry = data["issues"].get(issue_id.lower(), {})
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
        data = self._load()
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
    except (KeyError, ValueError):
        pass
    return {
        "briefed": f"already briefed{when}",
        "taken": f"the user is working on this (marked{when})",
        "rejected": f"the user rejected this (marked{when})",
    }.get(entry.get("status", ""), "seen before")
