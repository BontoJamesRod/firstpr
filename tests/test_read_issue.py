"""Offline tests for read_issue (fake GitHub via httpx.MockTransport)."""

import httpx
import pytest
from anthropic.lib.tools import ToolError

from firstpr.agent import make_tools
from firstpr.github import GitHubClient

ISSUE = {
    "number": 3940,
    "title": "fp16 overflow in metrics",
    "state": "open",
    "comments": 2,
    "assignees": [],
    "labels": [{"name": "good first issue"}],
    "body": "Several metrics overflow.",
}
COMMENTS = [
    {
        "user": {"login": "alice"},
        "created_at": "2026-11-21T10:00:00Z",
        "body": "I'd like to take kl_divergence.py",
    },
    {
        "user": {"login": "bob"},
        "created_at": "2026-11-22T10:00:00Z",
        "body": "I'd like to work on entropy.py",
    },
]
TIMELINE = [
    {"event": "labeled"},
    {
        "event": "cross-referenced",
        "source": {
            "issue": {
                "html_url": "https://github.com/acme/demo/pull/3882",
                "title": "Upcast Perplexity",
                "user": {"login": "carol"},
                "state": "closed",
                "pull_request": {"merged_at": "2026-11-19T00:00:00Z"},
            }
        },
    },
    {
        "event": "cross-referenced",
        "source": {
            "issue": {  # a plain issue mention, not a PR
                "html_url": "https://github.com/acme/demo/issues/1",
                "title": "x",
                "state": "open",
            }
        },
    },
]


def fake(timeline_status=200, issue=ISSUE):
    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/repos/acme/demo/issues/3940":
            return httpx.Response(200, json=issue)
        if path.endswith("/comments"):
            return httpx.Response(200, json=COMMENTS)
        if path.endswith("/timeline"):
            return httpx.Response(timeline_status, json=TIMELINE if timeline_status == 200 else {})
        return httpx.Response(404, json={"message": "Not Found"})

    return GitHubClient(token="", transport=httpx.MockTransport(handler))


def test_thread_has_comments_and_linked_prs():
    thread = fake().get_issue_thread("acme/demo", 3940)
    assert [c.author for c in thread.comments] == ["alice", "bob"]
    assert len(thread.linked_prs) == 1 and thread.linked_prs[0].state == "merged"
    text = thread.render()
    assert "@alice: I'd like to take kl_divergence.py" in text
    assert "[merged] Upcast Perplexity by @carol" in text
    assert "assignees: none" in text


def test_timeline_failure_is_reported_not_fatal():
    text = fake(timeline_status=403).get_issue_thread("acme/demo", 3940).render()
    assert "(couldn't check)" in text and "@bob" in text


def test_tool_wraps_missing_issue_as_tool_error():
    tools = {t.name: t for t in make_tools(fake(), ws=None, briefs=[], log=lambda _: None)}
    assert "@alice" in tools["read_issue"].call({"repo": "acme/demo", "number": 3940})
    with pytest.raises(ToolError, match="not found"):
        tools["read_issue"].call({"repo": "acme/demo", "number": 999})


def test_pull_request_number_is_rejected():
    gh = fake(issue={**ISSUE, "pull_request": {"url": "x"}})
    with pytest.raises(httpx.HTTPStatusError, match="is a pull request"):
        gh.get_issue_thread("acme/demo", 3940)
