"""Star lookups and rate-limit waits in GitHubClient. Offline (httpx.MockTransport)."""

import json
import re

import httpx
import pytest

from firstpr.evals import build_dataset
from firstpr.github import MAX_RATE_WAIT, GitHubClient, build_query

NOW = "Tue, 22 Dec 2026 11:00:00 GMT"
NOW_TS = 1797937200


def limited(reset_in, **headers):
    return httpx.Response(
        403,
        headers={
            "date": NOW,
            "x-ratelimit-remaining": "0",
            "x-ratelimit-limit": "30",
            "x-ratelimit-reset": str(NOW_TS + reset_in),
            **headers,
        },
        json={},
    )


def client(handler, token="", sleeps=None, **kw):
    sleep = sleeps.append if sleeps is not None else (lambda s: None)
    return GitHubClient(token=token, transport=httpx.MockTransport(handler), sleep=sleep, **kw)


def graphql_stars(stars):
    """Answers the aliased star query like GitHub: null + NOT_FOUND for unknown repos."""

    def answer(req):
        query = json.loads(req.content)["query"]
        data, errors = {}, []
        for alias, owner, name in re.findall(
            r'(r\d+): repository\(owner: "([^"]+)", name: "([^"]+)"\)', query
        ):
            n = stars.get(f"{owner}/{name}")
            data[alias] = None if n is None else {"stargazerCount": n}
            if n is None:
                errors.append({"type": "NOT_FOUND", "path": [alias]})
        return httpx.Response(200, json={"data": data, "errors": errors})

    return answer


def test_stars_for_many_repos_cost_one_graphql_request():
    calls = []
    repos = {f"o{i}/r": 100 + i for i in range(50)}
    answer = graphql_stars(repos)

    def handler(req):
        calls.append(req.url.path)
        return answer(req)

    gh = client(handler, token="t")
    gh.fetch_stars([*repos, "gone/repo"])
    assert calls == ["/graphql", "/graphql"]  # 51 repos: 50 + 1, no search quota
    assert gh.repo_stars("o7/r") == 107
    assert gh.repo_stars("gone/repo") is None and len(calls) == 2  # known missing: not re-asked


def test_refused_graphql_falls_back_to_search_once_and_for_all():
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if req.url.path == "/graphql":
            return httpx.Response(403, json={"message": "blocked"})
        names = [t.removeprefix("repo:") for t in req.url.params["q"].split()]
        return httpx.Response(
            200, json={"items": [{"full_name": n, "stargazers_count": 9} for n in names]}
        )

    gh = client(handler, token="t")
    assert gh.repo_stars("a/b") == 9 and gh.repo_stars("c/d") == 9
    assert calls == ["/graphql", "/search/repositories", "/search/repositories"]


def test_a_failed_star_lookup_is_not_remembered_as_unknown():
    down = {"on": True}

    def handler(req):
        if down["on"]:
            return limited(3000)
        return httpx.Response(200, json={"items": [{"full_name": "a/b", "stargazers_count": 70}]})

    gh = client(handler)
    assert gh.repo_stars("a/b") is None  # couldn't ask
    with pytest.raises(httpx.HTTPStatusError, match="rate limit"):
        gh.fetch_stars(["a/b"], strict=True)
    down["on"] = False
    assert gh.repo_stars("a/b") == 70  # used to stay None for the life of the client


def test_short_rate_limits_are_waited_out_by_githubs_clock():
    sleeps, calls = [], []

    def handler(req):
        calls.append(1)
        return limited(20) if len(calls) == 1 else httpx.Response(200, json={"items": []})

    assert client(handler, sleeps=sleeps).search_issues("q") == []
    assert sleeps == [21.0]


@pytest.mark.parametrize("reset_in", [MAX_RATE_WAIT + 30, 3000])
def test_long_rate_limits_fail_at_once(reset_in):
    sleeps = []
    with pytest.raises(httpx.HTTPStatusError, match="rate limit reached"):
        client(lambda r: limited(reset_in), sleeps=sleeps).search_issues("q")
    assert sleeps == []


def test_waiting_gives_up_eventually_and_can_be_turned_off():
    sleeps = []
    with pytest.raises(httpx.HTTPStatusError, match="rate limit"):
        client(lambda r: limited(5), sleeps=sleeps).search_issues("q")
    assert sleeps == [6.0] * 3
    sleeps.clear()
    with pytest.raises(httpx.HTTPStatusError):
        client(lambda r: limited(5), sleeps=sleeps, max_rate_wait=0).search_issues("q")
    assert sleeps == []


def test_secondary_limits_are_waited_out_or_named():
    sleeps, calls = [], []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(403, headers={"retry-after": "30"}, json={})
        return httpx.Response(200, json={"items": []})

    assert client(handler, sleeps=sleeps).search_issues("q") == [] and sleeps == [30.0]
    # often no retry-after at all: wait the minute GitHub's docs ask for
    body = {"message": "You have exceeded a secondary rate limit."}
    sleeps.clear()
    with pytest.raises(httpx.HTTPStatusError, match="secondary rate limit"):
        client(lambda r: httpx.Response(403, json=body), sleeps=sleeps).search_issues("q")
    assert sleeps == [60.0] * 3


def test_token_hint_only_without_a_token():
    for token, hinted in (("", True), ("t", False)):
        with pytest.raises(httpx.HTTPStatusError) as info:
            client(lambda r: limited(3000), token=token).search_issues("q")
        assert ("set GITHUB_TOKEN" in str(info.value)) is hinted


def test_dataset_build_stops_when_stars_cannot_be_checked():
    """It used to skip every issue on the page as if the repos had no stars."""
    stopped = []

    def handler(req):
        if req.url.path == "/search/issues":
            item = {
                "repository_url": "https://api.github.com/repos/a/b",
                "number": 1,
                "html_url": "https://github.com/a/b/issues/1",
                "title": "t",
            }
            return httpx.Response(200, json={"items": [item]})
        return limited(3000)

    cases = build_dataset(
        client(handler), limit=1, log=lambda m: None, on_rate_limit=stopped.append
    )
    assert cases == [] and len(stopped) == 1


def test_redirects_are_followed_only_for_get_and_only_within_the_api():
    """Requests carry the owner's token, so they mustn't go where a redirect says."""
    calls = []
    location = {}

    def handler(req):
        calls.append((req.method, str(req.url)))
        if req.url.path in location:
            return httpx.Response(301, headers={"location": location[req.url.path]})
        return httpx.Response(200, json={"ok": True})

    gh = client(handler, token="t")
    api = "https://api.github.com"
    location["/repos/old/name"] = "/repositories/42"  # a relative one, and the query is missing
    assert gh.get_json("/repos/old/name", {"page": 2}) == {"ok": True}
    assert calls[1:] == [("GET", f"{api}/repositories/42?page=2")]
    location["/repos/old/name"] = f"{api}/repositories/42?page=3"
    gh.get_json("/repos/old/name", {"page": 2})
    assert calls[-1] == ("GET", f"{api}/repositories/42?page=3")

    for elsewhere in (
        "https://evil.example/x",
        "http://api.github.com/x",
        "https://api.github.com.evil.example/x",
        "https://api.github.com:8443/x",
        "//evil.example/x",
    ):
        calls.clear()
        location["/repos/old/name"] = elsewhere
        with pytest.raises(httpx.HTTPStatusError):
            gh.get_json("/repos/old/name")
        assert calls == [("GET", f"{api}/repos/old/name")]

    calls.clear()
    location["/graphql"] = f"{api}/other"
    assert gh._request("POST", "/graphql", json={}).status_code == 301 and len(calls) == 1

    calls.clear()
    location["/loop"] = "/loop"
    with pytest.raises(httpx.HTTPStatusError):
        gh.get_json("/loop")
    assert len(calls) == 4


def test_searches_leave_out_the_owners_private_repos():
    """With a token, GitHub's issue search covers them as well."""
    assert " is:public " in build_query("docs", "python")
