"""Thin client for the public GitHub REST API (issue search only)."""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

API = "https://api.github.com"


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

    def short(self, body_chars: int = 600) -> str:
        body = (self.body or "").strip().replace("\r", "")
        if len(body) > body_chars:
            body = body[:body_chars] + "…"
        stars = f"{self.stars:,}" if self.stars is not None else "unknown"
        return (
            f"### {self.repo}#{self.number}: {self.title}\n"
            f"url: {self.url}\nrepo stars: {stars}\nlabels: {', '.join(self.labels)}\n"
            f"comments: {self.comments} | opened: {self.created_at[:10]}\n\n{body}\n"
        )


def build_query(
    keywords: str = "",
    language: str | None = None,
    label: str = "good first issue",
) -> str:
    # No `stars:` here: it's a repository-search qualifier. In issue search it matches nothing
    # once keywords are present, so star filtering happens after the search (see below).
    parts = [keywords.strip()] if keywords.strip() else []
    parts += ["is:issue", "is:open", "no:assignee", f'label:"{label}"']
    if language:
        parts.append(f"language:{language}")
    return " ".join(parts)


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,  # tests pass httpx.MockTransport
    ):
        token = (token or os.environ.get("GITHUB_TOKEN") or "").strip()
        if token.endswith("..."):  # unfilled placeholder copied from .env.example
            token = ""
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

    def repo_stars(self, repo: str) -> int | None:
        """Star count for owner/name, cached. None if it couldn't be looked up (e.g. rate limit)."""
        if repo not in self._stars:
            try:
                resp = self._http.get(f"/repos/{repo}")
                self._stars[repo] = resp.json().get("stargazers_count") if resp.is_success else None
            except httpx.HTTPError:
                self._stars[repo] = None
        return self._stars[repo]

    def search_issues(self, query: str, limit: int = 10, min_stars: int = 0) -> list[Issue]:
        """Search issues; with min_stars, drop issues from repos with fewer stars.

        Repos whose stars can't be looked up are kept (marked unknown) rather than silently
        dropped, so a rate limit degrades the filter instead of emptying the results.
        """
        # Over-fetch when filtering, since some results will be dropped.
        per_page = min(limit * 3 if min_stars else limit, 50)
        resp = self._http.get(
            "/search/issues",
            params={"q": query, "per_page": per_page, "sort": "updated"},
        )
        if resp.status_code == 401:
            raise httpx.HTTPStatusError(
                "GitHub rejected GITHUB_TOKEN (401). Fix or remove it in .env; "
                "public search works without a token.",
                request=resp.request, response=resp,
            )
        resp.raise_for_status()
        issues = [parse_issue(item) for item in resp.json().get("items", [])]
        if not min_stars:
            return issues[:limit]
        kept = []
        for issue in issues:
            issue.stars = self.repo_stars(issue.repo)
            if issue.stars is None or issue.stars >= min_stars:
                kept.append(issue)
            if len(kept) >= limit:
                break
        return kept

    def get_issue_thread(self, repo: str, number: int, max_comments: int = 30) -> IssueThread:
        """Fetch an issue with its comments and the pull requests that reference it."""
        resp = self._http.get(f"/repos/{repo}/issues/{number}")
        if resp.status_code == 404:
            raise httpx.HTTPStatusError(
                f"{repo}#{number} not found", request=resp.request, response=resp
            )
        resp.raise_for_status()
        data = resp.json()
        if "pull_request" in data:
            raise httpx.HTTPStatusError(
                f"{repo}#{number} is a pull request, not an issue",
                request=resp.request, response=resp,
            )
        issue = data
        comments = []
        if issue.get("comments"):
            c = self._http.get(
                f"/repos/{repo}/issues/{number}/comments", params={"per_page": max_comments}
            )
            c.raise_for_status()
            comments = [
                Comment(
                    author=(x.get("user") or {}).get("login", "?"),
                    created_at=x.get("created_at", ""),
                    body=x.get("body") or "",
                )
                for x in c.json()
            ]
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
            linked_prs=self._linked_prs(repo, number),
        )

    def _linked_prs(self, repo: str, number: int) -> list[LinkedPR] | None:
        """PRs that mention the issue (timeline cross-references). None if unavailable."""
        try:
            resp = self._http.get(
                f"/repos/{repo}/issues/{number}/timeline", params={"per_page": 100}
            )
            if not resp.is_success:
                return None
            prs: dict[str, LinkedPR] = {}
            for ev in resp.json():
                src = (ev.get("source") or {}).get("issue") or {}
                if ev.get("event") != "cross-referenced" or "pull_request" not in src:
                    continue
                merged = bool((src.get("pull_request") or {}).get("merged_at"))
                prs[src["html_url"]] = LinkedPR(
                    url=src["html_url"],
                    title=src.get("title", ""),
                    author=(src.get("user") or {}).get("login", "?"),
                    state="merged" if merged else src.get("state", "?"),
                )
            return list(prs.values())
        except httpx.HTTPError:
            return None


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

    def render(self, body_chars: int = 3000, comment_chars: int = 800) -> str:
        def clip(text: str, n: int) -> str:
            text = text.strip().replace("\r", "")
            return text if len(text) <= n else text[:n] + "…"

        lines = [
            f"# {self.repo}#{self.number}: {self.title}",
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
        if shown < self.total_comments:
            lines.append(f"(showing the first {shown})")
        for c in self.comments:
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
    )
