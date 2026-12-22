"""Evaluation suite: does FirstPR point at the files the real fix changed?

    firstpr eval build  -> evals/dataset.jsonl   (closed issues + the merged PR that fixed them)
    firstpr eval run    -> evals/runs/<time>/    (agent briefs each issue on the pre-fix commit)
    firstpr eval score  -> results.json + results.md

See docs/design/v3-evals.md for the method and its limits.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

from .agent import CODE_SEARCH_TIPS
from .github import GitHubClient

# ---------------------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------------------

MAX_GOLD_FILES = 5
CLOSING_RE = r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+(?:[\w.-]+/[\w.-]+)?#{n}\b"
NON_CODE_PATTERNS = [
    r"(^|/)tests?/",
    r"(^|/)testing/",
    r"(^|/)__tests__/",
    r"(^|/)spec/",
    r"(^|/)test_[^/]*$",
    r"(^|/)tests?\.[a-z]+$",
    r"(^|/)conftest\.py$",
    r"_test\.[a-z]+$",
    r"\.test\.[a-z]+$",
    r"\.spec\.[a-z]+$",
    r"(^|/)docs?/",
    r"\.(md|rst|txt)$",
    r"(^|/)changelog",
    r"(^|/)changes/",
    r"(^|/)news/",
    r"(^|/)\.github/",
]


def is_code_file(path: str) -> bool:
    """False for tests, docs and changelog entries: the brief should point at the code to change."""
    p = path.lower()
    return not any(re.search(pat, p) for pat in NON_CODE_PATTERNS)


@dataclass
class EvalCase:
    id: str  # owner/name#123
    repo: str
    issue_number: int
    issue_url: str
    title: str
    body: str
    pr_number: int
    pr_url: str
    base_sha: str
    gold_files: list[str]
    all_changed_files: list[str] = field(default_factory=list)
    # gold files the fix *created*: no agent can name a path that doesn't exist yet, so naming a
    # file in the same folder counts (reported separately as "folder of a new file")
    added_files: list[str] = field(default_factory=list)
    language: str = ""


def _closing_prs(gh: GitHubClient, repo: str, number: int) -> list[dict]:
    """Merged PRs from the issue's timeline, best match first."""
    events = gh.get_json(f"/repos/{repo}/issues/{number}/timeline", {"per_page": 100})
    prs = []
    for ev in events:
        src = (ev.get("source") or {}).get("issue") or {}
        pr = src.get("pull_request") or {}
        if ev.get("event") != "cross-referenced" or not pr.get("merged_at"):
            continue
        # Only PRs in the same repo: a fork's PR has a different base commit.
        if f"/repos/{repo}/".lower() not in (src.get("repository_url", "") + "/").lower():
            continue
        closes = bool(re.search(CLOSING_RE.format(n=number), src.get("body") or "", re.I))
        prs.append((not closes, src["number"]))
    return [{"number": n} for _, n in sorted(set(prs))]


def build_case(gh: GitHubClient, item: dict, language: str = "") -> tuple[EvalCase | None, str]:
    """Turn one closed issue (search result) into a case, or (None, reason skipped)."""
    repo = "/".join(item["repository_url"].rstrip("/").split("/")[-2:])
    number = item["number"]
    prs = _closing_prs(gh, repo, number)
    if not prs:
        return None, "no merged PR in the same repo"
    pr_number = prs[0]["number"]
    pr = gh.get_json(f"/repos/{repo}/pulls/{pr_number}")
    files = gh.get_json(f"/repos/{repo}/pulls/{pr_number}/files", {"per_page": 100})
    changed = [f["filename"] for f in files if f.get("status") != "removed"]
    gold = [f for f in changed if is_code_file(f)]
    if not gold:
        return None, "fix changed only tests/docs"
    if len(gold) > MAX_GOLD_FILES:
        return None, f"fix touched {len(gold)} code files (> {MAX_GOLD_FILES})"
    case = EvalCase(
        id=f"{repo}#{number}",
        repo=repo,
        issue_number=number,
        issue_url=item["html_url"],
        title=item["title"],
        body=item.get("body") or "",
        pr_number=pr_number,
        pr_url=pr["html_url"],
        base_sha=pr["base"]["sha"],
        gold_files=gold,
        all_changed_files=changed,
        added_files=[
            f["filename"] for f in files if f.get("status") == "added" and f["filename"] in gold
        ],
        language=language,
    )
    return case, "ok"


def build_dataset(
    gh: GitHubClient,
    language: str = "python",
    limit: int = 20,
    label: str = "good first issue",
    log: Callable[[str], None] = print,
    exclude_ids: set[str] | None = None,
    min_stars: int = 50,
    hard: bool = False,
    max_pages: int = 5,
    start_page: int = 1,
    repo_counts: dict[str, int] | None = None,
    on_rate_limit: Callable[[str], None] | None = None,
    skipped_ids: set[str] | None = None,
    page_sizes: list[int] | None = None,
    api_errors: list[int] | None = None,
) -> list[EvalCase]:
    """With `hard`, keep only issues whose text doesn't name a file the fix changed, so the
    agent has to find the code itself (see gold_named_in_issue).

    `repo_counts` carries the per-repo cap (2 cases) across calls, so appending to a dataset
    can't pile cases onto one repo; it's updated in place. `start_page` lets later passes read
    deeper search results. `on_rate_limit` is called (with GitHub's message) when a rate limit
    stops the build early, so callers can tell "stopped" from "ran out of issues".
    `skipped_ids` collects issues checked and rejected, so a later pass doesn't pay the three
    API calls per issue to reject them again (pass the same set in `exclude_ids`).
    `page_sizes` collects how many results each search page held; a short page means the
    results end there. `api_errors` collects the HTTP status of each lookup GitHub refused.
    """
    q = f'is:issue is:closed reason:completed linked:pr label:"{label}"' + (
        f" language:{language}" if language else ""
    )
    cases: list[EvalCase] = []
    seen_repos = repo_counts if repo_counts is not None else {}

    def rate_limited(e: httpx.HTTPStatusError) -> bool:
        if "rate limit" not in str(e):
            return False
        log(f"stopping: {e}")
        if on_rate_limit:
            on_rate_limit(str(e))
        return True

    refused_in_a_row = 0
    page = start_page
    while len(cases) < limit and page < start_page + max_pages:
        try:
            items = gh.get_json(
                "/search/issues", {"q": q, "per_page": 50, "page": page, "sort": "updated"}
            ).get("items", [])
            if min_stars:
                # batched, not one call per repo; strict, so a failed lookup can't pass for an
                # unknown repo and silently drop its issues
                gh.fetch_stars(
                    ["/".join(i["repository_url"].split("/")[-2:]) for i in items], strict=True
                )
        except httpx.HTTPStatusError as e:
            if rate_limited(e):
                return cases
            if e.response.status_code == 422:  # past GitHub's 1,000-result search window
                break
            raise
        if page_sizes is not None:
            page_sizes.append(len(items))
        if not items:
            break
        for item in items:
            if len(cases) >= limit:
                break
            case_id = f"{'/'.join(item['repository_url'].split('/')[-2:])}#{item['number']}"
            repo = case_id.split("#")[0]
            if exclude_ids and case_id in exclude_ids:
                continue
            if seen_repos.get(repo, 0) >= 2:  # keep the set diverse
                continue
            stars = gh.repo_stars(repo) if min_stars else None
            if min_stars and (stars is None or stars < min_stars):
                continue  # toy repos would make the numbers meaningless
            try:
                case, why = build_case(gh, item, language)
                if case and hard and gold_named_in_issue(case):
                    case, why = None, "issue names the file (not hard)"
            except httpx.HTTPStatusError as e:
                if rate_limited(e):
                    return cases
                case, why = None, f"API error {e.response.status_code}"
                if api_errors is not None:
                    api_errors.append(e.response.status_code)
                refused_in_a_row += 1
            else:
                refused_in_a_row = 0
            log(f"{'+' if case else '-'} {case_id}: {why}")
            if refused_in_a_row >= MAX_REFUSED_IN_A_ROW:
                log(f"stopping: GitHub refused {refused_in_a_row} lookups in a row")
                return cases
            if not case and skipped_ids is not None and not why.startswith("API error"):
                skipped_ids.add(case_id)
            if case:
                cases.append(case)
                seen_repos[repo] = seen_repos.get(repo, 0) + 1
        page += 1
    return cases


MAX_REFUSED_IN_A_ROW = 10  # a token or network that can't read repos: stop, don't try 1,000
GROW_LANGUAGES = ("python", "typescript", "javascript", "go", "rust", "java")
GROW_BATCH = 5  # cases per pass, then the least-represented language goes next
GROW_PAGES_PER_PASS = 2  # 50 results a page
SEARCH_PAGE_LIMIT = 20  # GitHub search returns at most 1,000 results (20 pages of 50)


@dataclass
class GrowResult:
    added: int
    total: int
    stopped: str  # "target", "rate_limit", "exhausted" or "github_error"
    by_language: dict[str, int]
    detail: str = ""


def grow_dataset(
    gh: GitHubClient,
    path: Path,
    target: int = 100,
    languages: tuple[str, ...] = GROW_LANGUAGES,
    label: str = "good first issue",
    min_stars: int = 50,
    hard: bool = True,
    log: Callable[[str], None] = print,
) -> GrowResult:
    """Append cases to `path` until it holds `target` of them.

    Each pass takes the least-represented language, so the set stays balanced across
    languages, and reads deeper search pages when a language's first results are used up. The
    two-cases-per-repo cap covers the cases already in the file. Every pass is written to disk
    straight away, so stopping (Ctrl+C, a rate limit) keeps what was found; run it again to
    continue.
    """
    existing = load_dataset(path) if path.exists() else []
    ids = {c.id for c in existing}
    skipped: set[str] = set()
    repo_counts: dict[str, int] = {}
    by_language: dict[str, int] = {}
    for c in existing:
        repo_counts[c.repo] = repo_counts.get(c.repo, 0) + 1
        by_language[c.language or "?"] = by_language.get(c.language or "?", 0) + 1
    next_page = dict.fromkeys(languages, 1)
    exhausted: set[str] = set()
    limited: list[str] = []
    total, added = len(existing), 0
    while total < target:
        open_langs = [lang for lang in languages if lang not in exhausted]
        if not open_langs:
            return GrowResult(added, total, "exhausted", by_language)
        lang = min(open_langs, key=lambda x: (by_language.get(x, 0), languages.index(x)))
        start = next_page[lang]
        if start > SEARCH_PAGE_LIMIT:
            exhausted.add(lang)
            log(f"== {lang}: no more search results to check")
            continue
        # at most a fair share per language (over the languages still open), so the set stays
        # balanced; a language that runs out leaves its share to the others
        fair = -(-target // len(open_langs))  # ceil
        need = min(GROW_BATCH, target - total, max(1, fair - by_language.get(lang, 0)))
        sizes: list[int] = []
        errors: list[int] = []
        checked_before = len(skipped)
        log(
            f"== {lang}: looking for {need} more (search pages {start}-"
            f"{start + GROW_PAGES_PER_PASS - 1}; dataset {total}/{target})"
        )
        try:
            cases = build_dataset(
                gh,
                language=lang,
                limit=need,
                label=label,
                log=log,
                exclude_ids=ids | skipped,
                min_stars=min_stars,
                hard=hard,
                max_pages=GROW_PAGES_PER_PASS,
                start_page=start,
                repo_counts=repo_counts,
                on_rate_limit=limited.append,
                skipped_ids=skipped,
                page_sizes=sizes,
                api_errors=errors,
            )
        except httpx.HTTPError as e:  # e.g. GitHub's secondary (abuse) limit, an outage
            return GrowResult(added, total, "github_error", by_language, str(e))
        if cases:
            save_dataset(cases, path, append=True)
            ids.update(c.id for c in cases)
            by_language[lang] = by_language.get(lang, 0) + len(cases)
            total += len(cases)
            added += len(cases)
        if limited:
            return GrowResult(added, total, "rate_limit", by_language, limited[0])
        checked = len(cases) + (len(skipped) - checked_before) + len(errors)
        if len(errors) >= 5 and len(errors) * 2 > checked:
            # Most lookups refused: more passes would only repeat that for every candidate.
            codes = ", ".join(str(c) for c in sorted(set(errors)))
            return GrowResult(
                added,
                total,
                "github_error",
                by_language,
                f"GitHub refused {len(errors)} of {checked} issue lookups (HTTP {codes}). The "
                "token in use can't read those repositories' issues and pull requests, or this "
                "network blocks them. A token from `gh auth login` can read public repos.",
            )
        if len(cases) < need:  # these pages are used up for this language: go deeper
            next_page[lang] = start + GROW_PAGES_PER_PASS
            if not sizes or sizes[-1] < 50:  # a short or empty page: the results end here
                exhausted.add(lang)
                log(f"== {lang}: no more search results to check")
    return GrowResult(added, total, "target", by_language)


def save_dataset(cases: list[EvalCase], path: Path, append: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(asdict(c), ensure_ascii=False) + "\n")


def load_dataset(path: Path) -> list[EvalCase]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [EvalCase(**json.loads(line)) for line in lines if line.strip()]


# ---------------------------------------------------------------------------------------
# Running the agent (Claude Code headless, on the user's subscription)
# ---------------------------------------------------------------------------------------

EVAL_TASK = """\
You are being evaluated on one GitHub issue. Write a starter brief for it with the FirstPR tools.

Repository: {repo}
Issue #{number}: {title}

Issue text:
<issue>
{body}
</issue>

The repository is pinned to the commit the issue was reported against: call `clone_repo` with \
"{repo}". Then use `list_files`, `search_code` and `read_file` to find the code that would have to \
change to resolve the issue, and call `submit_brief` exactly once. In `relevant_files`, list the \
source files a contributor would most likely edit, most likely first (at most 5, repo-relative \
paths, no line numbers). Don't list test or doc files unless the fix is only in them. Searching \
for other issues and reading the issue thread are not available in this evaluation.
"""

Runner = Callable[..., subprocess.CompletedProcess]


def _claude_exe() -> str:
    local = Path.home() / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude")
    return str(local) if local.exists() else "claude"


def _clean_env() -> dict[str, str]:
    """Environment for a child `claude`: drop CLAUDE* so it doesn't attach to a parent session,
    and placeholder keys (`sk-ant-...`) so it uses the subscription login instead of a fake key."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith("CLAUDE")
        and not (k.upper().startswith("ANTHROPIC_") and v.strip().endswith("..."))
    }


def case_dir_name(case: EvalCase) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", case.id)


def run_case(
    case: EvalCase,
    run_dir: Path,
    sandbox: bool = False,
    timeout_s: int = 900,
    runner: Runner | None = None,
    model: str | None = None,
    tips: bool = True,
) -> dict:
    """Run the agent on one case. Writes mcp.json, claude.json and briefs/ in the case folder.

    `tips=False` leaves out CODE_SEARCH_TIPS, reproducing the prompt of the first hard-set
    baseline, for A/B comparisons."""
    runner = runner or subprocess.run
    # Absolute: claude runs with cwd=cdir, so a relative --mcp-config path would be doubled.
    cdir = run_dir.resolve() / case_dir_name(case)
    cdir.mkdir(parents=True, exist_ok=True)
    mcp_cfg = {
        "mcpServers": {
            "firstpr": {
                "type": "stdio",
                "command": sys.executable,
                "args": [
                    "-m",
                    "firstpr",
                    "mcp",
                    "--eval-pin",
                    f"{case.repo}@{case.base_sha}",
                    "--workspace",
                    str(Path.home() / ".firstpr" / "eval" / case.base_sha[:12]),
                    "--out",
                    str(cdir / "briefs"),
                ]
                + ([] if sandbox else ["--no-sandbox"]),
            }
        }
    }
    (cdir / "mcp.json").write_text(json.dumps(mcp_cfg, indent=2), encoding="utf-8")
    prompt = EVAL_TASK.format(
        repo=case.repo,
        number=case.issue_number,
        title=case.title,
        body=case.body.strip()[:6000] or "(no description)",
    )
    if tips:
        prompt += "\n" + CODE_SEARCH_TIPS + "\n"
    cmd = [
        _claude_exe(),
        "-p",
        prompt,
        "--output-format",
        "json",
        "--mcp-config",
        str(cdir / "mcp.json"),
        "--strict-mcp-config",
        "--tools",
        "",  # no built-in tools: no web, no shell, only FirstPR's
        "--allowedTools",
        "mcp__firstpr",
        "--no-session-persistence",
    ] + (["--model", model] if model else [])
    start = time.monotonic()
    meta: dict = {"case": case.id}
    # A short, empty working folder: Windows refuses a cwd near the 260-character limit
    # (WinError 267), and deep project folders + long case names get there. Every path
    # claude needs is passed as an absolute path, so the cwd itself doesn't matter.
    work = Path.home() / ".firstpr" / "eval-cwd"
    work.mkdir(parents=True, exist_ok=True)
    try:
        proc = runner(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            env=_clean_env(),
            cwd=str(work),
        )
        (cdir / "claude.json").write_text(proc.stdout or "", encoding="utf-8")
        if proc.stderr:
            (cdir / "stderr.txt").write_text(proc.stderr, encoding="utf-8")
        try:
            out = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            out = {}
        meta.update(
            exit_code=proc.returncode,
            is_error=bool(out.get("is_error")) or proc.returncode != 0,
            num_turns=out.get("num_turns"),
            cost_usd=out.get("total_cost_usd"),
            agent_summary=(out.get("result") or "")[:2000],
        )
    except subprocess.TimeoutExpired:
        meta.update(exit_code=None, is_error=True, timed_out=True)
    except OSError as e:  # claude missing, bad cwd, ...: one case's failure, not the run's
        meta.update(exit_code=None, is_error=True, launch_error=str(e))
    meta["duration_s"] = round(time.monotonic() - start, 1)
    (cdir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def run_eval(
    cases: list[EvalCase],
    run_dir: Path,
    sandbox: bool = False,
    runner: Runner | None = None,
    model: str | None = None,
    log: Callable[[str], None] = print,
    tips: bool = True,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    save_dataset(cases, run_dir / "cases.jsonl")
    for i, case in enumerate(cases, 1):
        if case_is_done(run_dir, case):
            log(f"[{i}/{len(cases)}] {case.id}: already done, skipping")
            continue
        log(f"[{i}/{len(cases)}] {case.id} ...")
        meta = run_case(case, run_dir, sandbox=sandbox, runner=runner, model=model, tips=tips)
        status = "error" if meta.get("is_error") else "ok"
        log(f"    {status} in {meta['duration_s']}s")
        if meta.get("is_error") and USAGE_LIMIT_RE.search(meta.get("agent_summary") or ""):
            # Every later case would fail the same way within seconds; stop and let the user
            # resume once the limit resets (resume re-runs this case, see case_is_done).
            log(f"    stopping: {meta['agent_summary'].strip()[:160]}")
            log(f"    resume later with: firstpr eval run --resume {run_dir}")
            break
    return run_dir


USAGE_LIMIT_RE = re.compile(
    r"hit your .{0,20}limit|usage limit|rate limit|limit reached|resets \d", re.IGNORECASE
)


def case_is_done(run_dir: Path, case: EvalCase) -> bool:
    """A case is done once the agent actually worked on it. Runs that crashed before that
    (usage limit, auth, launch errors: error and no brief) are re-run on --resume."""
    cdir = run_dir / case_dir_name(case)
    meta_path = cdir / "meta.json"
    if not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except ValueError:
        return False
    has_brief = any((cdir / "briefs").glob("*/briefs.json"))
    return has_brief or not meta.get("is_error")


# ---------------------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------------------


def normalize_path(p: str) -> str:
    """`./src/a.py:12` or `src\\a.py (lines 3-9)` -> `src/a.py` (case-insensitive compare)."""
    p = p.strip().strip("`'\"").replace("\\", "/")
    p = re.split(r"[\s(]", p, maxsplit=1)[0]
    p = re.sub(r"(:\d+(-\d+)?)+$", "", p)
    p = re.sub(r"^\./", "", p).strip("/")
    return p.lower()


def gold_named_in_issue(case: EvalCase) -> bool:
    """True if the issue text already names a file the fix changed (by path or file name).

    Many good-first-issues say exactly which file to edit. On those, a hit shows the agent read
    the issue; on the rest, it shows the agent found the code itself. Both are reported.
    """
    text = f"{case.title}\n{case.body}".lower().replace("\\", "/")
    for f in case.gold_files:
        path = f.lower()
        name = path.rsplit("/", 1)[-1]
        stem = name.rsplit(".", 1)[0]
        generic = stem in {
            "__init__",
            "index",
            "main",
            "utils",
            "util",
            "app",
            "lib",
            "mod",
            "types",
        }
        if path in text or (not generic and re.search(rf"(?<![\w.-]){re.escape(name)}\b", text)):
            return True
    return False


def score_case(case: EvalCase, brief: dict | None) -> dict:
    gold = {normalize_path(f) for f in case.gold_files}
    named = gold_named_in_issue(case)
    if brief is None:
        return {
            "case": case.id,
            "completed": False,
            "hit": False,
            "recall": 0.0,
            "precision": 0.0,
            "code_precision": 0.0,
            "predicted": [],
            "gold": sorted(gold),
            "gold_in_issue": named,
        }
    predicted = [normalize_path(f) for f in brief.get("relevant_files", [])]
    predicted = list(dict.fromkeys(p for p in predicted if p))
    pred_set = set(predicted)
    matched = gold & pred_set
    code_pred = {p for p in pred_set if is_code_file(p)}
    # Folder credit, only for files the fix created: the brief named a file in that folder.
    new_dirs = {
        p.rsplit("/", 1)[0] if "/" in p else "" for p in map(normalize_path, case.added_files)
    }
    folder_hit = not matched and any(
        (p.rsplit("/", 1)[0] if "/" in p else "") in new_dirs for p in predicted
    )
    return {
        "case": case.id,
        "completed": True,
        "hit": bool(matched) or folder_hit,
        "strict_hit": bool(matched),
        "new_file_folder_hit": folder_hit,
        "top1": bool(predicted) and predicted[0] in gold,
        "recall": len(matched) / len(gold) if gold else 0.0,
        "precision": len(matched) / len(pred_set) if pred_set else 0.0,
        # Gold files exclude tests, docs and changelogs, so only score named code files the
        # same way (naming the changelog to update isn't a wrong answer).
        "code_precision": len(matched) / len(code_pred) if code_pred else 0.0,
        "predicted": predicted,
        "gold": sorted(gold),
        "gold_in_issue": named,
        "verification": brief.get("verification", "read_only"),
    }


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion; honest error bars for small samples."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def score_run(run_dir: Path) -> dict:
    cases = load_dataset(run_dir / "cases.jsonl")
    rows = []
    for case in cases:
        cdir = run_dir / case_dir_name(case)
        if not (cdir / "meta.json").exists():
            continue  # not run yet
        meta = json.loads((cdir / "meta.json").read_text(encoding="utf-8"))
        briefs_files = sorted((cdir / "briefs").glob("*/briefs.json"))
        brief = None
        if briefs_files:
            data = json.loads(briefs_files[-1].read_text(encoding="utf-8"))
            brief = data[0] if data else None
        row = score_case(case, brief)
        row.update(
            duration_s=meta.get("duration_s"),
            cost_usd=meta.get("cost_usd"),
            num_turns=meta.get("num_turns"),
            error=meta.get("is_error", False),
        )
        rows.append(row)

    # A run that crashed before the agent could work (bad config, auth, timeout with no brief)
    # says nothing about the agent: report it, but keep it out of the rates.
    for r in rows:
        r["infra_error"] = bool(r["error"]) and not r["completed"]
    errored = [r for r in rows if r["infra_error"]]
    scored = [r for r in rows if not r["infra_error"]]
    n = len(scored)
    hits = sum(r["hit"] for r in scored)
    durations = [r["duration_s"] for r in scored if r.get("duration_s") is not None]
    costs = [r["cost_usd"] for r in rows if r.get("cost_usd") is not None]
    rows_for_means = scored
    unnamed = [r for r in scored if not r.get("gold_in_issue")]
    unnamed_hits = sum(r["hit"] for r in unnamed)
    summary = {
        "cases": n,
        "errored": len(errored),
        "completed": sum(r["completed"] for r in scored),
        "file_hit": hits,
        "file_hit_rate": hits / n if n else 0.0,
        "file_hit_ci95": _wilson(hits, n),
        "strict_hit": sum(r.get("strict_hit", r["hit"]) for r in scored),
        "new_file_folder_hits": sum(r.get("new_file_folder_hit", False) for r in scored),
        "top1_rate": sum(r.get("top1", False) for r in rows_for_means) / n if n else 0.0,
        "mean_recall": statistics.mean(r["recall"] for r in rows_for_means) if n else 0.0,
        "mean_precision": statistics.mean(r["precision"] for r in rows_for_means) if n else 0.0,
        "mean_code_precision": (
            statistics.mean(r.get("code_precision", 0.0) for r in rows_for_means) if n else 0.0
        ),
        # The harder subset: the issue text did not name the file, so the agent had to find it.
        "unnamed_cases": len(unnamed),
        "unnamed_hit": unnamed_hits,
        "unnamed_hit_rate": unnamed_hits / len(unnamed) if unnamed else 0.0,
        "unnamed_hit_ci95": _wilson(unnamed_hits, len(unnamed)),
        "median_duration_s": statistics.median(durations) if durations else None,
        "total_cost_usd": round(sum(costs), 4) if costs else None,
    }
    result = {"summary": summary, "cases": rows, "scored_at": datetime.now().isoformat()}
    (run_dir / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (run_dir / "results.md").write_text(render_markdown(result), encoding="utf-8")
    return result


def render_markdown(result: dict) -> str:
    s = result["summary"]
    lo, hi = s["file_hit_ci95"]
    pct = lambda x: f"{100 * x:.0f}%"  # noqa: E731
    cost = "n/a" if s["total_cost_usd"] is None else f"${s['total_cost_usd']:.2f}"
    dur = "n/a" if s["median_duration_s"] is None else f"{s['median_duration_s']:.0f}s"
    named = s["cases"] - s["unnamed_cases"]
    if s["unnamed_cases"] == 0:
        subset = "Every issue here already named a file to change in its text."
    elif named == 0:
        subset = (
            "None of these issues name the file to change, "
            "so every hit came from searching the code."
        )
    else:
        subset = (
            f"**Harder subset, where the issue text doesn't name the file: "
            f"{pct(s['unnamed_hit_rate'])}** ({s['unnamed_hit']}/{s['unnamed_cases']}; 95% CI "
            f"{pct(s['unnamed_hit_ci95'][0])}–{pct(s['unnamed_hit_ci95'][1])}). On the other "
            f"{named} issues the description already pointed at the file."
        )
    lines = [
        "# FirstPR eval results",
        "",
        f"**File hit rate: {pct(s['file_hit_rate'])}** ({s['file_hit']}/{s['cases']} issues; "
        f"95% CI {pct(lo)}–{pct(hi)}): the brief named at least one file the real fix changed.",
        "",
        subset,
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Cases scored | {s['cases']} |",
        f"| Hits on an existing file the fix changed (strict) | {s['strict_hit']}/{s['cases']} |",
        f"| Hits by naming the folder of a file the fix created | {s['new_file_folder_hits']} |",
        f"| Runs that crashed before the agent worked (not scored) | {s['errored']} |",
        f"| Briefs submitted | {s['completed']}/{s['cases']} |",
        f"| First-listed file was right (top-1) | {pct(s['top1_rate'])} |",
        f"| Mean recall (share of fix files named) | {pct(s['mean_recall'])} |",
        f"| Mean precision (share of named files in the fix) | {pct(s['mean_precision'])} |",
        f"| Mean precision, code files only (same rule as the fix files) | "
        f"{pct(s['mean_code_precision'])} |",
        f"| Median time per issue | {dur} |",
        f"| Total cost reported by Claude Code | {cost} |",
        "",
        "| Issue | Hit | File named in issue? | Named files | Files the fix changed |",
        "|---|---|---|---|---|",
    ]
    for r in result["cases"]:
        if r.get("infra_error"):
            mark = "⚠️ run error"
        elif r.get("new_file_folder_hit"):
            mark = "✅ (folder of new file)"
        else:
            mark = "✅" if r["hit"] else ("❌" if r["completed"] else "❌ no brief")
        named = ", ".join(f"`{p}`" for p in r["predicted"][:5]) or "—"
        gold = ", ".join(f"`{p}`" for p in r["gold"])
        in_issue = "yes" if r.get("gold_in_issue") else "no"
        lines.append(f"| {r['case']} | {mark} | {in_issue} | {named} | {gold} |")
    lines += [
        "",
        "Method and limits: [docs/design/v3-evals.md]"
        "(https://github.com/BontoJamesRod/firstpr/blob/main/docs/design/v3-evals.md). "
        "Small samples have wide intervals; a brief can name a valid alternative file and "
        "still count as a miss.",
    ]
    return "\n".join(lines) + "\n"
