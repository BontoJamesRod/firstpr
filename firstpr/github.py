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

    def short(self, body_chars: int = 600) -> str:
        body = (self.body or "").strip().replace("\r", "")
        if len(body) > body_chars:
            body = body[:body_chars] + "…"
        return (
            f"### {self.repo}#{self.number}: {self.title}\n"
            f"url: {self.url}\nlabels: {', '.join(self.labels)}\n"
            f"comments: {self.comments} | opened: {self.created_at[:10]}\n\n{body}\n"
        )


def build_query(
    keywords: str = "",
    language: str | None = None,
    label: str = "good first issue",
    min_stars: int | None = None,
) -> str:
    parts = [keywords.strip()] if keywords.strip() else []
    parts += ["is:issue", "is:open", "no:assignee", f'label:"{label}"']
    if language:
        parts.append(f"language:{language}")
    if min_stars:
        parts.append(f"stars:>={min_stars}")
    return " ".join(parts)


class GitHubClient:
    def __init__(self, token: str | None = None, timeout: float = 20.0):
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
        self._http = httpx.Client(base_url=API, headers=headers, timeout=timeout)

    def search_issues(self, query: str, limit: int = 10) -> list[Issue]:
        resp = self._http.get(
            "/search/issues",
            params={"q": query, "per_page": min(limit, 50), "sort": "updated"},
        )
        if resp.status_code == 401:
            raise httpx.HTTPStatusError(
                "GitHub rejected GITHUB_TOKEN (401). Fix or remove it in .env; "
                "public search works without a token.",
                request=resp.request, response=resp,
            )
        resp.raise_for_status()
        return [parse_issue(item) for item in resp.json().get("items", [])[:limit]]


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
