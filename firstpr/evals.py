"""Evaluation suite: does FirstPR point at the files the real fix changed?

    firstpr eval build  -> evals/dataset.jsonl   (closed issues + the merged PR that fixed them)
    firstpr eval run    -> evals/runs/<time>/    (agent briefs each issue on the pre-fix commit)
    firstpr eval score  -> results.json + results.md

See docs/design/v3-evals.md for the method and its limits.
"""

from __future__ import annotations

import json
import os
import random
import re
import statistics
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

from . import __version__
from .agent import CODE_SEARCH_TIPS
from .github import GitHubClient

# ---------------------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------------------

MAX_GOLD_FILES = 5
MAX_PR_FILES = 100  # one page of a PR's files; a bigger PR's answer key would be cut short
NON_CODE_PATTERNS = [
    r"(^|/)(tests?|testing|__tests__|spec|phpunit|cypress|e2e|testdata|__snapshots__|fixtures)/",
    r"(^|/)test_[^/]*$",
    r"(^|/)tests?\.[a-z]+$",
    r"(^|/)conftest\.py$",
    r"[._-](test|spec)s?\.[a-z]+$",
    r"\.snap$",
    r"(^|/)docs?/",
    r"\.(md|mdx|rst|adoc|txt)$",
    r"(^|/)changelog",
    r"(^|/)changes/",
    r"(^|/)news/",
    r"(^|/)\.github/",
    r"(^|/)(package-lock\.json|pnpm-lock\.yaml|go\.sum|[^/]+\.lock)$",
]
# FooTest.java, UserServiceTests.cs, CartSpec.scala: the capital marks a word, not "latest.java"
TEST_CLASS_RE = re.compile(r"[a-z0-9](Tests?|Spec|IT)\.(java|kt|kts|cs|scala|groovy|php|swift)$")


def is_code_file(path: str) -> bool:
    """False for tests, docs, changelogs and lockfiles: the brief should point at the code to
    change."""
    p = path.lower()
    return not (TEST_CLASS_RE.search(path) or any(re.search(pat, p) for pat in NON_CODE_PATTERNS))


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


# GitHub's own record of what closed the issue. Mentions aren't enough: an unrelated or follow-up
# PR that names the issue would give a wrong answer key, or a base commit that has the fix in it.
FIX_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      timelineItems(last: 1, itemTypes: [CLOSED_EVENT]) {
        nodes { ... on ClosedEvent { closer { ...fix } } }
      }
      closedByPullRequestsReferences(first: 10, includeClosedPrs: true) { nodes { ...fix } }
    }
  }
}
fragment fix on PullRequest {
  number url merged baseRefOid changedFiles
  repository { nameWithOwner }
  files(first: 100) { nodes { path changeType } }
}
"""


@dataclass
class FixingPR:
    number: int
    url: str
    base_sha: str
    changed_files: int
    files: list[tuple[str, str]]  # (path before the fix, "added" / "modified" / "removed" / ...)


def _fix_from_graphql(gh: GitHubClient, repo: str, number: int) -> tuple[FixingPR | None, str]:
    owner, _, name = repo.partition("/")
    resp = gh._request(
        "POST",
        "/graphql",
        json={
            "query": FIX_QUERY,
            "variables": {"owner": owner, "name": name, "number": int(number)},
        },
    )
    gh._check(resp)
    body = resp.json()
    issue = ((body.get("data") or {}).get("repository") or {}).get("issue")
    if not issue:
        messages = "; ".join(e.get("message", "") for e in body.get("errors") or [])
        if "rate limit" in messages.lower():
            raise httpx.HTTPStatusError(messages, request=resp.request, response=resp)
        return None, messages or "issue not found"
    refs = list((issue.get("closedByPullRequestsReferences") or {}).get("nodes") or [])
    refs += [n.get("closer") for n in (issue.get("timelineItems") or {}).get("nodes") or [] if n]
    # `closer` is {} for a commit and None for "closed by hand". Another repository's PR has a
    # base commit that doesn't exist here.
    merged = {
        r["number"]: r
        for r in refs
        if r and r.get("merged") and r["repository"]["nameWithOwner"].lower() == repo.lower()
    }
    if not merged:
        return None, "no merged PR is recorded as closing it"
    if len(merged) > 1:
        return None, f"fixed across {len(merged)} PRs"
    pr = next(iter(merged.values()))
    nodes = (pr.get("files") or {}).get("nodes") or []
    files = [(f["path"], f["changeType"].lower()) for f in nodes]
    if any(kind == "renamed" for _, kind in files):
        files = _rest_files(gh, repo, pr["number"])  # only REST has the name before the rename
    return FixingPR(pr["number"], pr["url"], pr["baseRefOid"], pr["changedFiles"], files), "ok"


def _rest_files(gh: GitHubClient, repo: str, pr_number: int) -> list[tuple[str, str]]:
    files = gh.get_json(f"/repos/{repo}/pulls/{pr_number}/files", {"per_page": MAX_PR_FILES})
    return [(f.get("previous_filename") or f["filename"], f.get("status", "")) for f in files]


def _closes_issue(text: str, repo: str, number: int) -> bool:
    """Does a PR's title or body close this issue? `owner/repo#N` and full URLs only count for
    this repository."""
    ref = rf"(?:(?:{re.escape(repo)})?#{number}|https?://github\.com/{re.escape(repo)}/issues/{number})"
    return bool(
        re.search(rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+{ref}\b", text, re.I)
    )


def _fix_from_rest(gh: GitHubClient, repo: str, number: int) -> tuple[FixingPR | None, str]:
    """Without a token there's no GraphQL. The timeline only has mentions, so accept a PR that
    says it closes the issue, or the only merged PR that mentions it; otherwise skip."""
    closing, mentioning = set(), set()
    for page in range(1, 4):
        events = gh.get_json(
            f"/repos/{repo}/issues/{number}/timeline", {"per_page": 100, "page": page}
        )
        for ev in events:
            src = (ev.get("source") or {}).get("issue") or {}
            pr = src.get("pull_request") or {}
            if ev.get("event") != "cross-referenced" or not pr.get("merged_at"):
                continue
            # Only PRs in the same repo: a fork's PR has a different base commit.
            if f"/repos/{repo}/".lower() not in (src.get("repository_url", "") + "/").lower():
                continue
            mentioning.add(src["number"])
            if _closes_issue(f"{src.get('title') or ''}\n{src.get('body') or ''}", repo, number):
                closing.add(src["number"])
        if len(events) < 100:
            break
    candidates = closing or mentioning
    if not candidates:
        return None, "no merged PR in the same repo"
    if len(candidates) > 1:
        return None, f"can't tell which of {len(candidates)} merged PRs fixed it"
    pr_number = candidates.pop()
    pr = gh.get_json(f"/repos/{repo}/pulls/{pr_number}")
    files = _rest_files(gh, repo, pr_number)
    return FixingPR(
        pr_number,
        pr["html_url"],
        pr["base"]["sha"],
        pr.get("changed_files") or len(files),
        files,
    ), "ok"


def build_case(gh: GitHubClient, item: dict, language: str = "") -> tuple[EvalCase | None, str]:
    """Turn one closed issue (search result) into a case, or (None, reason skipped)."""
    repo = "/".join(item["repository_url"].rstrip("/").split("/")[-2:])
    number = item["number"]
    find = _fix_from_graphql if gh._graphql_ok else _fix_from_rest
    fix, why = find(gh, repo, number)
    if fix is None:
        return None, why
    if fix.changed_files > MAX_PR_FILES:
        return None, f"fix touched {fix.changed_files} files (> {MAX_PR_FILES})"
    changed = [path for path, kind in fix.files if kind not in ("removed", "deleted")]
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
        pr_number=fix.number,
        pr_url=fix.url,
        base_sha=fix.base_sha,
        gold_files=gold,
        all_changed_files=changed,
        added_files=[path for path, kind in fix.files if kind == "added" and path in gold],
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
    # results are sorted by last update, so an issue can slip onto the next page mid-build
    seen_ids = set(exclude_ids or ())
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
            if case_id in seen_ids:
                continue
            seen_ids.add(case_id)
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


# Bump when a rule for accepting cases changes, so old rejections are checked again.
REJECT_RULES = 2


def _rejected_path(dataset: Path) -> Path:
    return dataset.with_suffix(".rejected.json")


def load_rejected(dataset: Path, hard: bool) -> set[str]:
    """Issues an earlier `grow` checked and turned down, so running it again doesn't pay to
    reject them again (without a token, that used up the whole hourly quota every time)."""
    try:
        data = json.loads(_rejected_path(dataset).read_text(encoding="utf-8"))
        if data["rules"] == REJECT_RULES and data["hard"] == hard:
            return set(data["ids"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return set()


def save_rejected(dataset: Path, hard: bool, ids: set[str]) -> None:
    data = {"rules": REJECT_RULES, "hard": hard, "ids": sorted(ids)}
    path = _rejected_path(dataset)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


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
    skipped = load_rejected(path, hard)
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
        if len(skipped) > checked_before:
            save_rejected(path, hard, skipped)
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


@dataclass
class CheckResult:
    cases: list[EvalCase]  # the dataset after corrections
    kept: int = 0
    corrected: list[str] = field(default_factory=list)  # "id: what changed"
    dropped: list[str] = field(default_factory=list)  # "id: why it no longer qualifies"
    unchecked: list[str] = field(default_factory=list)  # GitHub couldn't answer; left as is


def recheck_dataset(
    gh: GitHubClient,
    cases: list[EvalCase],
    hard: bool = True,
    log: Callable[[str], None] = print,
) -> CheckResult:
    """Look every case's fix up again and apply today's rules to it.

    The answer key is the part nobody sees being wrong: two of the first hard set's three misses
    turned out to have the wrong pull request as the answer. The stored issue text is kept, so
    the agent's task doesn't change.
    """
    result = CheckResult([])
    for case in cases:
        item = {
            "repository_url": f"https://api.github.com/repos/{case.repo}",
            "number": case.issue_number,
            "html_url": case.issue_url,
            "title": case.title,
            "body": case.body,
        }
        try:
            fresh, why = build_case(gh, item, case.language)
        except httpx.HTTPError as e:
            result.unchecked.append(f"{case.id}: {e}")
            result.cases.append(case)
            log(f"? {case.id}: couldn't check ({e})")
            continue
        if fresh and hard and gold_named_in_issue(fresh):
            fresh, why = None, "issue names the file (not hard)"
        if fresh is None:
            result.dropped.append(f"{case.id}: {why}")
            log(f"- {case.id}: {why}")
            continue
        result.cases.append(fresh)
        changes = []
        if fresh.pr_number != case.pr_number:
            changes.append(f"fixed by PR {fresh.pr_number}, not {case.pr_number}")
        if fresh.base_sha != case.base_sha:
            changes.append(f"commit before the fix is {fresh.base_sha[:10]}")
        if set(fresh.gold_files) != set(case.gold_files):
            changes.append(f"answer is now {', '.join(fresh.gold_files)}")
        if changes:
            result.corrected.append(f"{case.id}: {'; '.join(changes)}")
            log(f"~ {result.corrected[-1]}")
        else:
            result.kept += 1
    return result


def save_dataset(cases: list[EvalCase], path: Path, append: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w", encoding="utf-8", newline="\n") as f:  # also on Windows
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
change to resolve the issue, and call `submit_brief` exactly once. In `files_to_change`, list the \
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
    meta: dict = {"case": case.id, "base_sha": case.base_sha}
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
            models=sorted(out.get("modelUsage") or {}),
            agent_summary=(out.get("result") or "")[:2000],
        )
    except subprocess.TimeoutExpired:
        meta.update(exit_code=None, is_error=True, timed_out=True)
    except OSError as e:  # claude missing, bad cwd, ...: one case's failure, not the run's
        meta.update(exit_code=None, is_error=True, launch_error=str(e))
    meta["duration_s"] = round(time.monotonic() - start, 1)
    (cdir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


RUN_SETTINGS = "run.json"


def load_run_settings(run_dir: Path) -> dict | None:
    try:
        return json.loads((run_dir / RUN_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def merge_cases(old: list[EvalCase], new: list[EvalCase]) -> list[EvalCase]:
    """`old` with `new` added; a case in both takes the new version (a corrected answer key)."""
    merged = {c.id: c for c in old}
    merged.update((c.id, c) for c in new)
    return list(merged.values())


def run_eval(
    cases: list[EvalCase],
    run_dir: Path,
    sandbox: bool = False,
    runner: Runner | None = None,
    model: str | None = None,
    log: Callable[[str], None] = print,
    tips: bool = True,
    only: set[str] | None = None,
    jobs: int = 1,
) -> Path:
    """Brief every case, `jobs` at a time. Cases already in the run folder are never removed
    from it, and `only` picks which ones to run now, so a partial re-run can't shrink the
    report. Model and prompt are recorded: one run folder is one setup."""
    run_dir.mkdir(parents=True, exist_ok=True)
    cases_path = run_dir / "cases.jsonl"
    everything = merge_cases(load_dataset(cases_path) if cases_path.exists() else [], cases)
    save_dataset(everything, cases_path)
    if load_run_settings(run_dir) is None:
        settings = {"model": model, "tips": tips, "sandbox": sandbox, "firstpr": __version__}
        (run_dir / RUN_SETTINGS).write_text(json.dumps(settings, indent=2), encoding="utf-8")

    todo = []
    for case in everything:
        if only is not None and case.id not in only:
            continue
        if case_is_done(run_dir, case):
            log(f"{case.id}: already done, skipping")
        else:
            todo.append(case)
    limit_hit = threading.Event()

    def work(numbered: tuple[int, EvalCase]) -> None:
        i, case = numbered
        if limit_hit.is_set():
            return
        log(f"[{i}/{len(todo)}] {case.id} ...")
        meta = run_case(case, run_dir, sandbox=sandbox, runner=runner, model=model, tips=tips)
        status = "error" if meta.get("is_error") else "ok"
        log(f"    {case.id}: {status} in {meta['duration_s']}s")
        if _hit_usage_limit(meta) and not limit_hit.is_set():
            # Every later case would fail the same way within seconds; stop and let the user
            # resume once the limit resets (resume re-runs this case, see case_is_done).
            limit_hit.set()
            log(f"    stopping: {meta['agent_summary'].strip()[:160]}")
            log(f"    resume later with: firstpr eval run --resume {run_dir}")

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        try:
            list(pool.map(work, enumerate(todo, 1)))  # list() re-raises anything unexpected
        except BaseException:  # Ctrl+C included: let running cases finish, start no more
            limit_hit.set()
            raise
    return run_dir


USAGE_LIMIT_RE = re.compile(
    r"hit your .{0,20}limit|usage limit|rate limit|limit reached|resets \d", re.IGNORECASE
)


def _hit_usage_limit(meta: dict) -> bool:
    return bool(meta.get("is_error")) and bool(
        USAGE_LIMIT_RE.search(meta.get("agent_summary") or "")
    )


def never_got_to_work(meta: dict) -> bool:
    """True when a failed run says nothing about the agent: claude didn't start, or stopped at
    the first turn (login, bad config, usage limit). A timeout or a failure after real work is
    the agent's own miss, and must count as one: leaving those out would inflate the scores."""
    if not meta.get("is_error") or meta.get("timed_out"):
        return False
    return (
        bool(meta.get("launch_error"))
        or _hit_usage_limit(meta)
        or (meta.get("num_turns") or 0) <= 1
    )


def _has_brief(cdir: Path) -> bool:
    return any((cdir / "briefs").glob("*/briefs.json"))


def case_is_done(run_dir: Path, case: EvalCase) -> bool:
    """A case is done once the agent actually worked on it, brief or not: re-running only the
    failures would give them a second try. Runs that never got to work are re-run on --resume,
    and so is a case whose pinned commit has been corrected since."""
    cdir = run_dir / case_dir_name(case)
    try:
        meta = json.loads((cdir / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if meta.get("base_sha", case.base_sha) != case.base_sha:
        return False
    return _has_brief(cdir) or not never_got_to_work(meta)


# ---------------------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------------------


def normalize_path(p: str) -> str:
    """`./src/a.py:12` or `src\\a.py (lines 3-9)` -> `src/a.py` (case-insensitive compare).

    Folders may contain parentheses and spaces: `app/(shop)/page.tsx` must stay whole, or every
    file under `app/(...)` would count as the same file.
    """
    p = p.strip().replace("`", "").strip("'\"").replace("\\", "/")
    p = re.sub(r"\s+\(.*$", "", p)  # "a.py (new)"
    p = re.sub(r"(\.\w+)\([^/]*$", r"\1", p)  # "a.py(new)"
    first = re.split(r"\s", p, maxsplit=1)[0]
    if re.search(r"\.\w+(:[\d-]+)*:?$", first):  # "a.py - the parser", not "My App/a.py"
        p = first
    p = re.sub(r"(:\d+(-\d+)?)+$", "", p.rstrip(":"))
    p = re.sub(r"^\./", "", p).strip("/")
    return p.lower()


GENERIC_STEMS = {
    "__init__", "index", "main", "utils", "util", "app", "lib", "mod", "types", "page", "layout",
    "route", "setup", "config", "constants", "helpers", "common", "base", "core", "settings",
}  # fmt: skip


def _expand_braces(text: str) -> str:
    """`locales/{ar,hi}.json` also reads as `locales/ar.json locales/hi.json`."""

    def expand(m: re.Match) -> str:
        return " ".join(m[1] + part.strip() + m[3] for part in m[2].split(","))

    return (
        text
        + "\n"
        + "\n".join(expand(m) for m in re.finditer(r"([\w./-]*)\{([\w.,\s/-]+)\}([\w./-]*)", text))
    )


def gold_named_in_issue(case: EvalCase) -> bool:
    """True if the issue text gives away a file the fix changed.

    That is its path or file name, the end of its path (`remote/__init__.py`), its module path
    (`iris.plot`, `serializer/markdown`), or a distinctive name shared with the file
    (`UserMenu`, `batch_convert`). On those issues a hit shows the agent read the issue; on the
    rest, it shows the agent found the code itself. When in doubt this says "named", because
    calling an easy issue hard would inflate the number that matters.
    """
    original = _expand_braces(f"{case.title}\n{case.body}".replace("\\", "/"))
    text = original.lower()

    def mentioned(name: str, where: str = text) -> bool:
        return bool(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", where))

    for f in case.gold_files:
        parts = f.split("/")
        name = parts[-1]
        stem = name.split(".", 1)[0] if not name.startswith(".") else name
        tail = "/".join(parts[-2:]).lower()
        if f.lower() in text or (len(parts) > 1 and tail in text):
            return True
        if stem.lower() in GENERIC_STEMS:  # "fix it in __init__.py" points at no one file
            continue
        if mentioned(name.lower()):
            return True
        if len(parts) > 1:
            module = f"{parts[-2]}/{stem}".lower()
            if mentioned(module) or mentioned(module.replace("/", ".")):
                return True
        if re.search(r"[a-z0-9][A-Z]", stem) and mentioned(stem, original):  # UserMenu
            return True
        if re.search(r"\w[_-]\w", stem) and mentioned(stem.lower()):  # batch_convert, search-bar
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
    # Briefs from before the two lists have `relevant_files`, which held both kinds.
    predicted = [
        normalize_path(f) for f in brief.get("files_to_change", brief.get("relevant_files", []))
    ]
    predicted = list(dict.fromkeys(p for p in predicted if p))
    to_read = {normalize_path(f) for f in brief.get("files_to_read", [])}
    only_read = gold & to_read - set(predicted)
    pred_set = set(predicted)
    matched = gold & pred_set
    code_pred = {p for p in pred_set if is_code_file(p)}
    # Folder credit, only for files the fix created: the brief named a file in that folder.
    # Not at the top of the repo, where README.md or package.json would earn it.
    new_dirs = {p.rsplit("/", 1)[0] for p in map(normalize_path, case.added_files) if "/" in p}
    folder_hit = not matched and any(
        "/" in p and p.rsplit("/", 1)[0] in new_dirs for p in predicted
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
        "gold_only_in_read": sorted(only_read),  # a miss: the brief says not to change them
        # Fair next to briefs with one list, which held the files to read as well
        "named_anywhere": bool(matched or only_read),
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


def _models_used(cdir: Path) -> list[str]:
    """Which models answered, from Claude Code's own report (older runs didn't store it)."""
    try:
        return list(json.loads((cdir / "claude.json").read_text(encoding="utf-8"))["modelUsage"])
    except (OSError, ValueError, KeyError, TypeError):
        return []


def score_run(run_dir: Path) -> dict:
    cases = merge_cases([], load_dataset(run_dir / "cases.jsonl"))  # one row per issue
    settings = load_run_settings(run_dir) or {}
    models: set[str] = set()
    rows = []
    not_run = 0
    for case in cases:
        cdir = run_dir / case_dir_name(case)
        if not (cdir / "meta.json").exists():
            not_run += 1
            continue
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
            # says nothing about the agent: reported, but kept out of the rates
            infra_error=never_got_to_work(meta) and not row["completed"],
        )
        models.update(meta.get("models") or _models_used(cdir))
        rows.append(row)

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
        "not_run": not_run,
        "timed_out_or_failed": sum(r["error"] and not r["completed"] for r in scored),
        "models": sorted(models),
        "tips": settings.get("tips"),
        "completed": sum(r["completed"] for r in scored),
        "file_hit": hits,
        "file_hit_rate": hits / n if n else 0.0,
        "file_hit_ci95": _wilson(hits, n),
        "strict_hit": sum(r.get("strict_hit", r["hit"]) for r in scored),
        "gold_only_in_read": sum(bool(r.get("gold_only_in_read")) for r in scored),
        "named_anywhere": sum(r.get("named_anywhere", False) for r in scored),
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


COMPARED = {
    "strict_hit": "Named a file the fix changed or created",
    "named_anywhere": 'Same, counting "read first" too',
    "top1": "First-listed file was right",
    "code_precision": "Precision, code files only",
    "precision": "Precision, all files",
    "recall": "Recall",
}


def compare_runs(before: dict, after: dict, ids: set[str] | None = None) -> dict:
    """Two scored runs on the cases both finished: means, and a 95% interval for the change.

    Paired: each case is compared with itself, because cases differ far more from each other than
    one run from the next. The interval is a bootstrap over cases with a fixed seed.
    """
    rows = [{r["case"]: r for r in x["cases"] if not r.get("infra_error")} for x in (before, after)]
    shared = [c for c in rows[0] if c in rows[1] and (ids is None or c in ids)]
    pairs = [(rows[0][c], rows[1][c]) for c in shared]
    out: dict = {"cases": len(pairs), "metrics": {}}
    if not pairs:
        return out
    rng = random.Random(0)
    picks = [rng.choices(range(len(pairs)), k=len(pairs)) for _ in range(5000)]
    for key in COMPARED:
        a, b = ([float(p[i].get(key, 0.0)) for p in pairs] for i in (0, 1))
        diff = [y - x for x, y in zip(a, b, strict=True)]
        means = sorted(statistics.fmean([diff[i] for i in pick]) for pick in picks)
        out["metrics"][key] = {
            "before": statistics.fmean(a),
            "after": statistics.fmean(b),
            "change": statistics.fmean(diff),
            "ci95": (means[int(0.025 * len(means))], means[int(0.975 * len(means)) - 1]),
        }
    out["gained"] = [b["case"] for a, b in pairs if b.get("strict_hit") and not a.get("strict_hit")]
    out["lost"] = [b["case"] for a, b in pairs if a.get("strict_hit") and not b.get("strict_hit")]
    out["only_in_read"] = [b["case"] for _, b in pairs if b.get("gold_only_in_read")]
    return out


def render_comparison(c: dict) -> str:
    if not c["cases"]:
        return "The two runs have no finished case in common.\n"
    lines = [
        f"{c['cases']} issues that both runs finished:",
        "",
        "| Metric | Before | After | Change (95% CI) |",
        "|---|---|---|---|",
    ]
    for key, label in COMPARED.items():
        m = c["metrics"][key]
        lo, hi = m["ci95"]
        lines.append(
            f"| {label} | {100 * m['before']:.1f}% | {100 * m['after']:.1f}% | "
            f"{100 * m['change']:+.1f} points ({100 * lo:+.1f} to {100 * hi:+.1f}) |"
        )
    for label, ids in (
        ("Now names a fix file", c["gained"]),
        ("No longer names one", c["lost"]),
        ('Fix files listed only under "read first"', c["only_in_read"]),
    ):
        lines += ["", f"{label}: {len(ids)}" + (f" ({', '.join(ids)})" if ids else "")]
    return "\n".join(lines) + "\n"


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
            "None of these issues give away the file to change (no path, file name, module path "
            "or class named after it), so every hit came from searching the code."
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
        f"| Hits naming a file the fix changed or created (strict) | "
        f"{s['strict_hit']}/{s['cases']} |",
        f"| Hits by naming the folder of a file the fix created | {s['new_file_folder_hits']} |",
        f"| Runs that never started: login, launch or usage limit (not scored) | {s['errored']} |",
        f"| Timed out or failed without a brief (scored as misses) | {s['timed_out_or_failed']} |",
        *([f"| Not run yet | {s['not_run']} |"] if s["not_run"] else []),
        f"| Briefs submitted | {s['completed']}/{s['cases']} |",
        f"| First-listed file was right (top-1) | {pct(s['top1_rate'])} |",
        *(
            [
                f'| Named a fix file, counting "read first" too | '
                f"{s['named_anywhere']}/{s['cases']} |",
                f'| Some fix files only under "read first" (missed) | {n} issue(s) |',
            ]
            if (n := s.get("gold_only_in_read"))
            else []
        ),
        f"| Mean recall (share of fix files named) | {pct(s['mean_recall'])} |",
        f"| Mean precision (share of named files in the fix) | {pct(s['mean_precision'])} |",
        f"| Mean precision, code files only (same rule as the fix files) | "
        f"{pct(s['mean_code_precision'])} |",
        f"| Median time per issue | {dur} |",
        f"| Total cost reported by Claude Code | {cost} |",
        *([f"| Model | {', '.join(s['models'])} |"] if s["models"] else []),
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
