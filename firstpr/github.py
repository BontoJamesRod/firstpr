"""Thin client for the public GitHub REST API (issue search only)."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

from .workspace import is_repo_name

API = "https://api.github.com"
HEAD_COMMENTS = 10  # in long threads: the first comments kept, before the newest ones
TIMELINE_PAGES = 3  # 100 events each; enough for nearly every issue
TRANSIENT_RETRIES = 2  # quick retries for dropped connections and 502/503/504
MAX_RATE_WAIT = 65.0  # seconds; GitHub's search quota (30/minute) resets within this
RATE_WAITS = 3  # how often one request may wait for a quota before giving up
STARS_PER_QUERY = 50  # repositories per GraphQL star lookup (costs 1 point, whatever the size)
LINKED_PRS_TTL = 300  # read_issue and submit_brief's merged-fix check ask about the same issue
VISIBILITY_TTL = 3600  # how long "this repo is public" is believed
MAX_REDIRECTS = 3


class RepoError(httpx.HTTPError):
    """A repository FirstPR won't read. An httpx error, so callers already handle it."""


def _fresh(cache: dict, ttl: float) -> dict:
    """The entries of a {key: (time, value)} cache that are still valid. Used on every write,
    so a server that runs for weeks doesn't collect dead ones."""
    now = time.monotonic()
    return {k: v for k, v in cache.items() if now - v[0] < ttl}


@dataclass
class Issue:
    repo: str  # "owner/name"
    number: int
    title: str
    url: str
    labels: list[str]
    comments: int
    created_at: str
    body: str
    stars: int | None = None  # filled in by GitHubClient.search_issues when looked up
    updated_at: str = ""  # last activity (comment, label, edit): old + quiet often means abandoned

    def short(self, body_chars: int = 600) -> str:
        body = (self.body or "").strip().replace("\r", "")
        if len(body) > body_chars:
            body = body[:body_chars] + "…"
        stars = f"{self.stars:,}" if self.stars is not None else "unknown"
        return (
            f"### {self.repo}#{self.number}: {self.title}\n"
            f"url: {self.url}\nrepo stars: {stars}\nlabels: {', '.join(self.labels)}\n"
            f"comments: {self.comments} | opened: {self.created_at[:10]}"
            + (
                f" | last activity: {self.updated_at[:10]}"
                if self.updated_at[:10] and self.updated_at[:10] != self.created_at[:10]
                else ""
            )
            + f"\n\n{body}\n"
        )


def build_query(
    keywords: str = "",
    language: str | None = None,
    label: str = "good first issue",
) -> str:
    # No `stars:` here: it's a repository-search qualifier. In issue search it matches nothing
    # once keywords are present, so star filtering happens after the search (see below).
    parts = [keywords.strip()] if keywords.strip() else []
    # is:public: with a token, GitHub would also search the owner's private repositories.
    parts += ["is:issue", "is:open", "is:public", "no:assignee", f'label:"{label}"']
    if language:
        parts.append(f"language:{language}")
    return " ".join(parts)


def _gh_cli_token() -> str:
    """Token from a logged-in GitHub CLI (`gh auth login`), or "" if gh is missing/logged out."""
    try:
        proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
        return proc.stdout.strip() if proc.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,  # tests pass httpx.MockTransport
        cache_ttl: float = 0,
        sleep=time.sleep,  # tests pass a no-op
        max_rate_wait: float = MAX_RATE_WAIT,
    ):
        """`cache_ttl` > 0 caches issue-search results for that many seconds. The web app
        shares one client across visitors with a cache, so repeated searches don't each spend
        GitHub's rate limit.

        `max_rate_wait`: when a quota is used up but resets within this many seconds (the
        search quota is per minute), wait for it instead of failing. 0 never waits."""
        # token=None means "find one": GITHUB_TOKEN, else a logged-in GitHub CLI. "" means none.
        if token is None:
            token = os.environ.get("GITHUB_TOKEN") or ""
            if not token.strip() or token.strip().endswith("..."):
                token = _gh_cli_token()
        token = token.strip()
        if token.endswith("..."):  # unfilled placeholder copied from .env.example
            token = ""
        self.authenticated = bool(token)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "firstpr-agent",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._http = httpx.Client(
            base_url=API, headers=headers, timeout=timeout, transport=transport
        )
        self._stars: dict[str, int | None] = {}
        self._sleep = sleep
        self.max_rate_wait = max_rate_wait
        self._graphql_ok = self.authenticated  # GraphQL needs a token; off once it's refused
        self._linked_cache: dict[tuple[str, int], tuple[float, list[LinkedPR]]] = {}
        self._private: dict[str, tuple[float, bool]] = {}  # repo (lowercase) -> is it private?
        self.cache_ttl = cache_ttl
        self._search_cache: dict[tuple, tuple[float, list[dict]]] = {}
        self._cache_lock = threading.Lock()

    def _get(self, url: str, params: dict | None = None) -> httpx.Response:
        return self._request("GET", url, params=params)

    def _request(self, method: str, url: str, **kw) -> httpx.Response:
        """One API call, with a couple of quick retries for GitHub's brief outages (dropped
        connections, timeouts, 502/503/504). A used-up quota is waited for only when it resets
        within `max_rate_wait`; otherwise the response comes back and `_check` explains it."""
        attempt = waits = redirects = 0
        while True:
            try:
                resp = self._http.request(method, url, **kw)
            except httpx.TransportError:
                if attempt == TRANSIENT_RETRIES:
                    raise
            else:
                wait = self._rate_wait(resp)
                if wait is not None and waits < RATE_WAITS:
                    waits += 1
                    self._sleep(wait)
                    continue
                target = self._redirect_target(resp)
                if target and redirects < MAX_REDIRECTS:
                    redirects += 1
                    url, kw["params"] = target, None  # the new URL carries the query
                    continue
                if resp.status_code not in (502, 503, 504) or attempt == TRANSIENT_RETRIES:
                    return resp
            self._sleep(1.0 * 2**attempt)
            attempt += 1

    @staticmethod
    def _redirect_target(resp: httpx.Response) -> str | None:
        """Where GitHub moved this to (renamed repository, transferred issue), if anywhere.

        Only for GET and only within the API itself: our requests carry a token.
        """
        location = resp.headers.get("location")
        if resp.request.method != "GET" or not location or not resp.is_redirect:
            return None
        try:
            target = resp.request.url.join(location)
        except httpx.InvalidURL:
            return None
        api = httpx.URL(API)
        if (target.scheme, target.host, target.port) != (api.scheme, api.host, api.port):
            return None
        if not target.query and resp.request.url.query:
            target = target.copy_with(query=resp.request.url.query)
        return str(target)

    def _rate_wait(self, resp: httpx.Response) -> float | None:
        """Seconds until a rate limit lifts, if this is one and it's worth waiting for."""
        if resp.status_code not in (403, 429):
            return None
        retry_after = resp.headers.get("retry-after", "")
        reset = resp.headers.get("x-ratelimit-reset", "")
        if retry_after.isdigit():  # the secondary limit (too many requests at once)
            wait = float(retry_after)
        elif resp.headers.get("x-ratelimit-remaining") == "0" and reset.isdigit():
            try:  # GitHub's own clock, so a wrong local clock doesn't matter
                now = parsedate_to_datetime(resp.headers["date"]).timestamp()
            except (KeyError, TypeError, ValueError):
                now = time.time()
            wait = max(int(reset) - now, 0) + 1
        elif "secondary rate limit" in resp.text.lower():
            wait = 60.0  # no time given: GitHub's docs say to wait at least a minute
        else:
            return None
        return wait if wait <= self.max_rate_wait else None

    def _check(self, resp: httpx.Response) -> None:
        """raise_for_status, with messages the agent (and a human) can act on."""
        if resp.status_code == 401:
            raise httpx.HTTPStatusError(
                "GitHub rejected GITHUB_TOKEN (401). Fix or remove it in .env; "
                "public data works without a token.",
                request=resp.request,
                response=resp,
            )
        if resp.status_code in (403, 429) and resp.headers.get("x-ratelimit-remaining") == "0":
            reset = resp.headers.get("x-ratelimit-reset", "")
            when = (
                datetime.fromtimestamp(int(reset)).strftime("%H:%M") if reset.isdigit() else "soon"
            )
            limit = resp.headers.get("x-ratelimit-limit", "?")
            hint = (
                ""
                if self.authenticated
                else " Without a token the limit is 60/hour; set GITHUB_TOKEN in .env for "
                "5,000/hour."
            )
            raise httpx.HTTPStatusError(
                f"GitHub rate limit reached ({limit} requests per window); it resets at {when}."
                + hint,
                request=resp.request,
                response=resp,
            )
        if resp.status_code in (403, 429) and (
            "retry-after" in resp.headers or "secondary rate limit" in resp.text.lower()
        ):
            raise httpx.HTTPStatusError(
                "GitHub secondary rate limit: too many requests at once. Wait a minute or two, "
                "then try again.",
                request=resp.request,
                response=resp,
            )
        resp.raise_for_status()

    def get_json(self, path: str, params: dict | None = None):
        """GET an API path and return the decoded JSON (raises with actionable messages)."""
        resp = self._get(path, params=params)
        self._check(resp)
        return resp.json()

    def fetch_stars(self, repos: list[str], strict: bool = False) -> None:
        """Look up star counts for many repos in as few requests as possible (cached).

        With a token: one GraphQL request per 50 repos, on its own quota. Without one (or if
        GraphQL is refused): repository search with several `repo:` qualifiers per query, so 20
        repos cost a few search requests instead of 20 calls against the 60/hour core limit that
        read_issue needs.

        A repo GitHub doesn't know is remembered as None. A *failed* lookup isn't remembered, so
        the next call tries again; with `strict` it raises, for callers that would otherwise
        mistake "couldn't ask" for "unknown repo" (the dataset builder skips those).
        """
        todo = [r for r in dict.fromkeys(repos) if r not in self._stars]
        if self._graphql_ok:
            todo = self._stars_by_graphql(todo)
        batch: list[str] = []

        def flush() -> None:
            if not batch:
                return
            q = " ".join(f"repo:{r}" for r in batch)
            try:
                resp = self._get("/search/repositories", params={"q": q, "per_page": 100})
                self._check(resp)
                items = resp.json().get("items", [])
            except (httpx.HTTPError, ValueError):
                batch.clear()
                if strict:
                    raise
                return
            found = {i["full_name"].lower(): i.get("stargazers_count") for i in items}
            for r in batch:
                self._stars[r] = found.get(r.lower())
            for i in items:
                self._note_visibility(i["full_name"], i.get("private"))
            batch.clear()

        for repo in todo:
            # GitHub caps search queries at 256 characters
            if batch and len(" ".join(f"repo:{r}" for r in [*batch, repo])) > 250:
                flush()
            batch.append(repo)
        flush()

    def _stars_by_graphql(self, repos: list[str]) -> list[str]:
        """Cache stars for `repos` through GraphQL; returns the ones it couldn't answer for."""
        left: list[str] = []
        for i in range(0, len(repos), STARS_PER_QUERY):
            chunk = repos[i : i + STARS_PER_QUERY]
            fields = []
            for n, repo in enumerate(chunk):
                owner, _, name = repo.partition("/")
                fields.append(
                    f"r{n}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) "
                    "{ stargazerCount isPrivate }"
                )
            try:
                resp = self._request(
                    "POST", "/graphql", json={"query": "query { " + " ".join(fields) + " }"}
                )
                body = resp.json() if resp.is_success else {}
                data = body.get("data") if isinstance(body, dict) else None
            except (httpx.HTTPError, ValueError):
                return left + repos[i:]
            if not isinstance(data, dict):
                limited = resp.headers.get("x-ratelimit-remaining") == "0"
                if resp.status_code in (401, 403, 404) and not limited:
                    self._graphql_ok = False  # refused (token, proxy): use search from now on
                return left + repos[i:]
            missing = {
                (e.get("path") or [None])[0]
                for e in body.get("errors") or []
                if e.get("type") == "NOT_FOUND"
            }
            for n, repo in enumerate(chunk):
                node = data.get(f"r{n}")
                if node:
                    self._stars[repo] = node.get("stargazerCount")
                    self._note_visibility(repo, node.get("isPrivate"))
                elif f"r{n}" in missing:
                    self._stars[repo] = None
                else:
                    left.append(repo)
        return left

    def repo_stars(self, repo: str) -> int | None:
        """Star count for owner/name, cached. None if it couldn't be looked up."""
        self.fetch_stars([repo])
        return self._stars.get(repo)

    def search_issues(self, query: str, limit: int = 10, min_stars: int = 0) -> list[Issue]:
        """Search issues; with min_stars, drop issues from repos with fewer stars.

        Repos whose stars can't be looked up are kept (marked unknown) rather than silently
        dropped, so a rate limit degrades the filter instead of emptying the results.
        """
        # Over-fetch when filtering, since some results will be dropped.
        per_page = min(limit * 3 if min_stars else limit, 50)
        issues = [parse_issue(item) for item in self._search_items(query, per_page)]
        if not min_stars:
            return issues[:limit]
        self.fetch_stars([i.repo for i in issues])
        kept = []
        for issue in issues:
            issue.stars = self._stars.get(issue.repo)
            if issue.stars is None or issue.stars >= min_stars:
                kept.append(issue)
            if len(kept) >= limit:
                break
        return kept

    def _search_items(self, query: str, per_page: int) -> list[dict]:
        key = (query, per_page)
        if self.cache_ttl > 0:
            with self._cache_lock:
                hit = self._search_cache.get(key)
                if hit and time.monotonic() - hit[0] < self.cache_ttl:
                    return hit[1]
        resp = self._get(
            "/search/issues",
            params={"q": query, "per_page": per_page, "sort": "updated"},
        )
        self._check(resp)
        items = resp.json().get("items", [])
        if self.cache_ttl > 0:
            with self._cache_lock:
                self._search_cache = _fresh(self._search_cache, self.cache_ttl)
                self._search_cache[key] = (time.monotonic(), items)
        return items

    def _note_visibility(self, repo: str, private: bool | None) -> None:
        if private is None:
            return
        with self._cache_lock:
            self._private = _fresh(self._private, VISIBILITY_TTL)
            self._private[repo.lower()] = (time.monotonic(), private)

    def _require_public(self, repo: str) -> None:
        """Raise RepoError unless `repo` is a public repository.

        The owner's token (or `gh` login) may open private ones, but briefs get shared and the
        web app answers strangers. An issue doesn't say whether its repo is private, so this
        costs one request per repo, or none after a star lookup, which tells us as well. Without
        a token GitHub only shows public repositories, so there's nothing to ask.
        """
        if not is_repo_name(repo):
            raise RepoError(f"invalid repo name: {repo!r} (expected owner/name)")
        if not self.authenticated:
            return
        with self._cache_lock:
            known = _fresh(self._private, VISIBILITY_TTL).get(repo.lower())
        if known is None:
            resp = self._get(f"/repos/{repo}")
            if resp.status_code == 404:
                raise httpx.HTTPStatusError(
                    f"repository {repo} not found", request=resp.request, response=resp
                )
            self._check(resp)
            data = resp.json()
            private = data.get("private") is not False  # no answer counts as private
            for name in {repo, data.get("full_name") or repo}:  # they differ after a rename
                self._note_visibility(name, private)
        else:
            private = known[1]
        if private:
            raise RepoError(f"{repo} is a private repository; FirstPR only works with public ones")

    def get_issue_thread(self, repo: str, number: int, max_comments: int = 30) -> IssueThread:
        """Fetch an issue with its comments and the pull requests that reference it.

        Long threads keep both ends: the first comments (often maintainer guidance) and the
        newest ones, which is where "I'm working on this" claims and status updates are.
        """
        self._require_public(repo)
        resp = self._get(f"/repos/{repo}/issues/{number}")
        if resp.status_code == 404:
            raise httpx.HTTPStatusError(
                f"{repo}#{number} not found", request=resp.request, response=resp
            )
        self._check(resp)
        data = resp.json()
        if "pull_request" in data:
            raise httpx.HTTPStatusError(
                f"{repo}#{number} is a pull request, not an issue",
                request=resp.request,
                response=resp,
            )
        issue = data
        moved_from = ""
        actual = "/".join(str(issue.get("repository_url") or "").split("/")[-2:])
        if is_repo_name(actual) and actual.lower() != repo.lower():
            # Renamed repository or transferred issue. The new home needs its own check.
            self._require_public(actual)
            moved_from = f"{repo}#{number}"
            repo, number = actual, int(issue.get("number") or number)
        comments: list[Comment] = []
        skipped = head_len = 0
        total = int(issue.get("comments") or 0)
        if total:
            comments, skipped, head_len = self._comments(repo, number, total, max_comments)
        return IssueThread(
            repo=repo,
            number=number,
            title=issue.get("title", ""),
            state=issue.get("state", ""),
            assignees=[a["login"] for a in issue.get("assignees") or []],
            labels=[lbl["name"] for lbl in issue.get("labels", [])],
            body=issue.get("body") or "",
            total_comments=issue.get("comments", 0),
            comments=comments,
            linked_prs=self.linked_prs(repo, number),
            skipped_after=head_len if skipped else -1,
            skipped=skipped,
            moved_from=moved_from,
        )

    def _comment_page(self, repo: str, number: int, per_page: int, page: int) -> list[Comment]:
        c = self._get(
            f"/repos/{repo}/issues/{number}/comments",
            params={"per_page": per_page, "page": page},
        )
        self._check(c)
        items = c.json()
        return [
            Comment(
                author=(x.get("user") or {}).get("login", "?"),
                created_at=x.get("created_at", ""),
                body=x.get("body") or "",
            )
            for x in (items if isinstance(items, list) else [])
            if isinstance(x, dict)
        ]

    def _comments(
        self, repo: str, number: int, total: int, max_comments: int
    ) -> tuple[list[Comment], int, int]:
        """(comments, number skipped in the middle, how many come before the gap). The API
        lists oldest first, so for a long thread fetch the first page and the last page(s)."""
        if total <= max_comments:
            return self._comment_page(repo, number, max_comments, 1), 0, 0
        head = self._comment_page(repo, number, HEAD_COMMENTS, 1)
        want = max_comments - HEAD_COMMENTS
        last_page = -(-total // want)  # ceil
        tail = self._comment_page(repo, number, want, last_page)
        if len(tail) < want and last_page > 1:
            # The last page can be nearly empty; the one before it fills the window. That may be
            # page 1, but the cut below never reaches back into `head`: total > max_comments.
            tail = self._comment_page(repo, number, want, last_page - 1) + tail
        tail = tail[-want:]
        return head + tail, max(total - len(head) - len(tail), 0), len(head)

    def linked_prs(self, repo: str, number: int) -> list[LinkedPR] | None:
        """Pull requests that reference an issue (None if GitHub couldn't say).

        Cached for a few minutes: `read_issue` and then `submit_brief`'s merged-fix check ask
        about the same issue moments apart, and each lookup costs up to 3 core requests.
        Failures aren't cached, so the next call tries again.
        """
        key = (repo.lower(), int(number))
        with self._cache_lock:
            hit = _fresh(self._linked_cache, LINKED_PRS_TTL).get(key)
        if hit:
            return list(hit[1])
        prs = self._linked_prs(repo, number)
        if prs is not None:
            with self._cache_lock:
                self._linked_cache = _fresh(self._linked_cache, LINKED_PRS_TTL)
                self._linked_cache[key] = (time.monotonic(), list(prs))
        return prs

    def _linked_prs(self, repo: str, number: int) -> list[LinkedPR] | None:
        """PRs that mention the issue (timeline cross-references). None if unavailable.

        Follows up to TIMELINE_PAGES pages: on long-running issues the PR that fixed it is
        often past the first 100 events.
        """
        try:
            self._require_public(repo)
            events: list = []
            url: str | None = f"/repos/{repo}/issues/{number}/timeline"
            params: dict | None = {"per_page": 100}
            for _ in range(TIMELINE_PAGES):
                resp = self._get(url, params=params)
                if not resp.is_success:
                    return None if not events else self._prs_from(events)
                page = resp.json()
                if not isinstance(page, list):
                    return None  # not a timeline (proxy page, API change): "unknown", not a crash
                events += page
                url = (resp.links.get("next") or {}).get("url")
                if not url:
                    break
                params = None  # the next-page URL carries its own query
            return self._prs_from(events)
        except (httpx.HTTPError, ValueError):
            return None

    @staticmethod
    def _prs_from(events: list) -> list[LinkedPR]:
        prs: dict[str, LinkedPR] = {}
        for ev in events:
            if not isinstance(ev, dict):
                continue
            src = (ev.get("source") or {}).get("issue") or {}
            url = src.get("html_url")
            if ev.get("event") != "cross-referenced" or "pull_request" not in src or not url:
                continue
            if (src.get("repository") or {}).get("private"):
                continue  # a private repo the token can see mentions this public issue
            merged = bool((src.get("pull_request") or {}).get("merged_at"))
            prs[url] = LinkedPR(
                url=url,
                title=src.get("title", ""),
                author=(src.get("user") or {}).get("login", "?"),
                state="merged" if merged else src.get("state", "?"),
            )
        return list(prs.values())


@dataclass
class Comment:
    author: str
    created_at: str
    body: str


@dataclass
class LinkedPR:
    url: str
    title: str
    author: str
    state: str  # "open", "closed" or "merged"


@dataclass
class IssueThread:
    repo: str
    number: int
    title: str
    state: str
    assignees: list[str]
    labels: list[str]
    body: str
    total_comments: int
    comments: list[Comment]
    linked_prs: list[LinkedPR] | None  # None = couldn't check
    skipped_after: int = -1  # index in `comments` after which `skipped` comments were left out
    skipped: int = 0
    moved_from: str = ""  # "owner/name#5" as asked for, if GitHub redirected us elsewhere

    def render(self, body_chars: int = 3000, comment_chars: int = 800) -> str:
        def clip(text: str, n: int) -> str:
            text = text.strip().replace("\r", "")
            return text if len(text) <= n else text[:n] + "…"

        moved = (
            [f"(moved here from {self.moved_from}; use the new repository name and number)"]
            if self.moved_from
            else []
        )
        lines = [
            f"# {self.repo}#{self.number}: {self.title}",
            *moved,
            f"state: {self.state} | assignees: {', '.join(self.assignees) or 'none'}"
            f" | labels: {', '.join(self.labels) or 'none'}",
            "",
            "## Body",
            clip(self.body, body_chars) or "(empty)",
            "",
        ]
        if self.linked_prs is None:
            lines.append("## Linked pull requests\n(couldn't check)")
        elif not self.linked_prs:
            lines.append("## Linked pull requests\nnone")
        else:
            lines.append("## Linked pull requests")
            lines += [f"- [{p.state}] {p.title} by @{p.author}: {p.url}" for p in self.linked_prs]
        shown = len(self.comments)
        lines += ["", f"## Comments ({self.total_comments})"]
        if self.skipped:
            lines.append(
                f"(showing the first {self.skipped_after} and the newest "
                f"{shown - self.skipped_after})"
            )
        elif shown < self.total_comments:
            lines.append(f"(showing the first {shown})")
        for i, c in enumerate(self.comments):
            if self.skipped and i == self.skipped_after:
                lines.append(f"- … {self.skipped} comment(s) in between not shown …")
            lines.append(f"- {c.created_at[:10]} @{c.author}: {clip(c.body, comment_chars)}")
        if not self.comments:
            lines.append("none")
        return "\n".join(lines)


def parse_issue(item: dict) -> Issue:
    # repository_url looks like https://api.github.com/repos/owner/name
    repo = "/".join(item["repository_url"].rstrip("/").split("/")[-2:])
    return Issue(
        repo=repo,
        number=item["number"],
        title=item["title"],
        url=item["html_url"],
        labels=[lbl["name"] for lbl in item.get("labels", [])],
        comments=item.get("comments", 0),
        created_at=item.get("created_at", ""),
        body=item.get("body") or "",
        updated_at=item.get("updated_at") or "",
    )
