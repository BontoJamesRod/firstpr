"""`firstpr doctor`: check that everything FirstPR needs is in place, and say how to fix what isn't.

Required checks (Python, git, a writable clone folder, reaching GitHub) make the command exit 1.
Optional ones (Docker sandbox, an AI key, Claude Code, a GitHub token) are warnings with the fix.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

OK, WARN, FAIL = "ok", "warn", "fail"
ICONS = {OK: "✅", WARN: "⚠️ ", FAIL: "❌"}


@dataclass
class Check:
    status: str
    name: str
    detail: str


def check_python(version: tuple = sys.version_info) -> Check:
    v = ".".join(str(x) for x in version[:3])
    if tuple(version[:2]) >= (3, 10):
        return Check(OK, "Python", v)
    return Check(FAIL, "Python", f"{v}; FirstPR needs 3.10 or newer (python.org/downloads)")


def check_git(which: Callable = shutil.which) -> Check:
    path = which("git")
    if not path:
        return Check(FAIL, "git", "not found; install it from https://git-scm.com/downloads")
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10)
        if out.returncode != 0:  # e.g. macOS without the command line tools
            return Check(FAIL, "git", f"found at {path} but won't run: {out.stderr.strip()[:200]}")
        return Check(OK, "git", out.stdout.strip() or path)
    except (OSError, subprocess.TimeoutExpired) as e:
        return Check(FAIL, "git", f"found at {path} but won't run: {e}")


def check_workspace(root: Path | None = None) -> Check:
    from .workspace import default_workspace

    root = root or default_workspace()
    try:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root):
            pass
        return Check(OK, "Clone folder", str(root))
    except OSError as e:
        return Check(FAIL, "Clone folder", f"can't write to {root}: {e}")


def check_docker(available: Callable[[], bool] | None = None) -> Check:
    from .sandbox import Sandbox

    if (available or Sandbox.available)():
        return Check(OK, "Docker sandbox", "running; briefs can be verified by running tests")
    return Check(
        WARN,
        "Docker sandbox",
        "not running (optional): briefs are checked by reading code only. Start Docker Desktop "
        "to let the agent run tests and reproduce bugs",
    )


def check_ai_key() -> Check:
    from .providers import PROVIDERS, ProviderError, default_provider, missing_key_message

    try:
        provider = default_provider()
    except ProviderError as e:
        return Check(FAIL, "AI provider", str(e))
    if missing_key_message(provider):
        if provider == "anthropic":  # nothing chosen: point at the free options
            how = (
                "Free: put GEMINI_API_KEY (https://aistudio.google.com/apikey) or GROQ_API_KEY "
                "(https://console.groq.com/keys) in .env"
            )
        else:
            p = PROVIDERS[provider]
            how = f"Put {p.key_env}=your-key in .env (free key: {p.key_url})"
        return Check(
            WARN,
            "AI provider",
            "no API key, so `firstpr find` and `firstpr web` won't run (Claude Code mode still "
            f"works). {how}",
        )
    model = os.environ.get("FIRSTPR_MODEL", "").strip()
    return Check(OK, "AI provider", provider + (f" (model {model})" if model else ""))


def check_claude_code(which: Callable = shutil.which) -> Check:
    path = which("claude")
    if path:
        return Check(OK, "Claude Code", f"{path}; `firstpr setup-claude` connects it")
    return Check(
        WARN,
        "Claude Code",
        "not found (optional): needed only to run FirstPR on a Claude subscription and for "
        "`firstpr eval run`. See https://claude.com/claude-code",
    )


def check_github(gh=None) -> list[Check]:
    """Token presence, plus a live call to /rate_limit (free: it doesn't count against limits)."""
    import httpx

    from .github import GitHubClient

    gh = gh or GitHubClient()
    token = (
        Check(OK, "GitHub token", "set (5,000 requests/hour)")
        if gh.authenticated
        else Check(
            WARN,
            "GitHub token",
            "none: 60 requests/hour, enough for a run or two. Run `gh auth login` or set "
            "GITHUB_TOKEN in .env for 5,000/hour",
        )
    )
    try:
        data = gh.get_json("/rate_limit")
    except httpx.HTTPStatusError as e:
        return [token, Check(FAIL, "GitHub API", str(e))]
    except httpx.HTTPError as e:
        return [token, Check(FAIL, "GitHub API", f"can't reach api.github.com: {e}")]
    except ValueError:  # a login page or proxy answered instead
        return [
            token,
            Check(
                FAIL,
                "GitHub API",
                "something else answers for api.github.com (a Wi-Fi login page or a proxy?)",
            ),
        ]
    res = data.get("resources", {}) if isinstance(data, dict) else {}
    core, search = res.get("core", {}), res.get("search", {})
    detail = (
        f"reachable; {core.get('remaining', '?')}/{core.get('limit', '?')} core and "
        f"{search.get('remaining', '?')}/{search.get('limit', '?')} search requests left"
    )
    status = WARN if core.get("remaining") == 0 or search.get("remaining") == 0 else OK
    if status == WARN:
        detail += " (a limit is used up; it resets within the hour)"
    return [token, Check(status, "GitHub API", detail)]


def run_checks(offline: bool = False) -> list[Check]:
    checks = [
        check_python(),
        check_git(),
        check_workspace(),
        check_docker(),
        check_ai_key(),
        check_claude_code(),
    ]
    if not offline:
        checks += check_github()
    return checks


def report(checks: list[Check], out=print) -> int:
    width = max(len(c.name) for c in checks)
    for c in checks:
        out(f"{ICONS[c.status]} {c.name.ljust(width)}  {c.detail}")
    failed = [c for c in checks if c.status == FAIL]
    warned = [c for c in checks if c.status == WARN]
    out("")
    if failed:
        out(f"{len(failed)} problem(s) to fix before FirstPR can run.")
        return 1
    out("Ready." + (f" {len(warned)} optional item(s) above." if warned else ""))
    return 0
