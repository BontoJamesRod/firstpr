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


def _long_thread_github(total: int, calls: list):
    """Fake GitHub with `total` comments numbered 1..total (oldest first), paginated like the API."""

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        calls.append((path, dict(req.url.params)))
        if path.endswith("/comments"):
            per, page = int(req.url.params["per_page"]), int(req.url.params.get("page", 1))
            nums = list(range(1, total + 1))[(page - 1) * per : page * per]
            return httpx.Response(
                200,
                json=[
                    {"user": {"login": f"u{n}"}, "created_at": "2026-11-01", "body": f"c{n}"}
                    for n in nums
                ],
            )
        if path.endswith("/timeline"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={**ISSUE, "comments": total})

    return GitHubClient(token="", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("total", [31, 45, 57, 200])
def test_long_threads_keep_the_newest_comments(total):
    calls = []
    thread = _long_thread_github(total, calls).get_issue_thread("acme/demo", 3940)
    bodies = [c.body for c in thread.comments]
    assert bodies[:10] == [f"c{n}" for n in range(1, 11)]  # the start of the discussion
    assert bodies[-1] == f"c{total}"  # the newest comment, where claims usually are
    assert len(bodies) == len(set(bodies)) <= 30  # no duplicates, within the budget
    assert thread.skipped == total - len(bodies)
    text = thread.render()
    assert f"{thread.skipped} comment(s) in between not shown" in text
    assert text.index("c10") < text.index("in between") < text.index(f"c{total}")


def test_short_threads_fetch_one_page():
    calls = []
    thread = _long_thread_github(12, calls).get_issue_thread("acme/demo", 3940)
    assert len(thread.comments) == 12 and thread.skipped == 0
    assert sum(p.endswith("/comments") for p, _ in calls) == 1
    assert "not shown" not in thread.render()


def test_timeline_follows_next_pages_to_find_a_late_merged_fix():
    def ref(n, merged):
        return {
            "event": "cross-referenced",
            "source": {
                "issue": {
                    "html_url": f"https://github.com/acme/demo/pull/{n}",
                    "title": f"PR {n}",
                    "user": {"login": "dev"},
                    "state": "closed",
                    "pull_request": {"merged_at": "2026-11-20T00:00:00Z" if merged else None},
                }
            },
        }

    pages = {
        1: [{"event": "labeled"}] * 99 + [ref(5, False)],
        2: [{"event": "commented"}] * 99 + [ref(9, True)],  # the fix is on page 2
    }

    def handler(req):
        page = int(req.url.params.get("page", 1))
        headers = {}
        if page < 2:
            headers["link"] = f'<{req.url.copy_set_param("page", page + 1)}>; rel="next"'
        return httpx.Response(200, json=pages[page], headers=headers)

    gh = GitHubClient(token="", transport=httpx.MockTransport(handler))
    prs = gh.linked_prs("acme/demo", 1)
    assert [(p.url.rsplit("/", 1)[-1], p.state) for p in prs] == [("5", "closed"), ("9", "merged")]


def test_timeline_page_failure_keeps_what_was_read():
    def handler(req):
        if req.url.params.get("page") == "2":
            return httpx.Response(502)
        ev = {
            "event": "cross-referenced",
            "source": {
                "issue": {
                    "html_url": "https://github.com/acme/demo/pull/5",
                    "title": "t",
                    "user": {},
                    "state": "open",
                    "pull_request": {},
                }
            },
        }
        return httpx.Response(
            200, json=[ev], headers={"link": f'<{req.url.copy_set_param("page", 2)}>; rel="next"'}
        )

    gh = GitHubClient(token="", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert [p.state for p in gh.linked_prs("acme/demo", 1)] == ["open"]


def test_transient_github_errors_are_retried():
    sleeps, calls = [], []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("reset", request=req)
        if len(calls) == 2:
            return httpx.Response(502)
        return httpx.Response(200, json={"items": []})

    gh = GitHubClient(token="", transport=httpx.MockTransport(handler), sleep=sleeps.append)
    assert gh.search_issues("q") == []
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_persistent_outage_and_rate_limits_are_not_retried_forever():
    calls = []

    def down(req):
        calls.append(1)
        return httpx.Response(503)

    gh = GitHubClient(token="", transport=httpx.MockTransport(down), sleep=lambda s: None)
    with pytest.raises(httpx.HTTPStatusError):
        gh.search_issues("q")
    assert len(calls) == 3  # first try + 2 retries

    calls.clear()

    def limited(req):
        calls.append(1)
        return httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={})

    gh = GitHubClient(token="", transport=httpx.MockTransport(limited), sleep=lambda s: None)
    with pytest.raises(httpx.HTTPStatusError, match="rate limit"):
        gh.search_issues("q")
    assert len(calls) == 1  # waiting won't help within seconds; say so instead


def test_linked_prs_are_cached_briefly_but_failures_are_not(monkeypatch):
    from firstpr import github

    calls = []
    status = {"code": 200}

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(status["code"], json=[])

    clock = [100.0]
    monkeypatch.setattr(github.time, "monotonic", lambda: clock[0])
    gh = GitHubClient(token="", transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert gh.linked_prs("Acme/Demo", 7) == [] and gh.linked_prs("acme/demo", 7) == []
    assert len(calls) == 1  # second lookup (read_issue -> submit_brief) served from cache
    clock[0] += github.LINKED_PRS_TTL + 1
    status["code"] = 500
    assert gh.linked_prs("acme/demo", 7) is None  # expired, and GitHub failed: unknown
    status["code"] = 200
    assert gh.linked_prs("acme/demo", 7) == []  # the failure wasn't cached
