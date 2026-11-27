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
