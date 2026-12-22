"""`firstpr eval grow`: offline, against a fake GitHub with a pool of closed issues per language."""

import json
import re
from collections import Counter

import httpx

from firstpr.evals import (
    EvalCase,
    build_dataset,
    grow_dataset,
    load_dataset,
    load_rejected,
    save_dataset,
)
from firstpr.github import GitHubClient

SHA = "b" * 40


class FakeGitHub:
    """Per language: `n` closed issues, each in its own repo unless listed in `crowded`.
    Every `easy_every`-th issue names its file in the text (so it isn't "hard")."""

    def __init__(self, n=12, easy_every=3, crowded=None, limit_after=None, refuse=None):
        self.n, self.easy_every = n, easy_every
        self.crowded = crowded or {}  # language -> repo that gets all its issues
        self.limit_after = limit_after  # rate-limit after this many fix lookups
        self.refuse = refuse  # answer every fix lookup with this status
        self.lookups_made = 0
        self.lookups = Counter()  # issue -> how often its fix was looked up

    def item(self, lang, i):
        repo = self.crowded.get(lang) or f"{lang}-org{i}/proj"
        named = i % self.easy_every == 0
        return {
            "repository_url": f"https://api.github.com/repos/{repo}",
            "number": i,
            "html_url": f"https://github.com/{repo}/issues/{i}",
            "title": f"{lang} bug {i}",
            "body": "Fix it in engine_core.py please." if named else "It crashes sometimes.",
        }

    def handler(self, req: httpx.Request) -> httpx.Response:
        p, q = req.url.path, req.url.params
        if p == "/search/issues":
            lang = re.search(r"language:(\w+)", q["q"]).group(1)
            per, page = int(q["per_page"]), int(q.get("page", 1))
            idx = list(range(1, self.n + 1))[(page - 1) * per : page * per]
            return httpx.Response(200, json={"items": [self.item(lang, i) for i in idx]})
        if p == "/search/repositories":
            names = [t.removeprefix("repo:") for t in q["q"].split()]
            return httpx.Response(
                200, json={"items": [{"full_name": r, "stargazers_count": 500} for r in names]}
            )
        body = json.loads(req.content)
        if "variables" not in body:  # star counts: one alias per repository
            aliases = re.findall(r"(r\d+): repository", body["query"])
            return httpx.Response(200, json={"data": {a: {"stargazerCount": 500} for a in aliases}})
        self.lookups_made += 1
        if self.refuse:
            return httpx.Response(self.refuse, json={"message": "Resource not accessible"})
        if self.limit_after is not None and self.lookups_made > self.limit_after:
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={})
        v = body["variables"]
        repo, num = f"{v['owner']}/{v['name']}", v["number"]
        self.lookups[f"{repo}#{num}"] += 1
        fix = {
            "number": 1000 + num,
            "url": f"https://github.com/{repo}/pull/{1000 + num}",
            "merged": True,
            "baseRefOid": SHA,
            "changedFiles": 2,
            "repository": {"nameWithOwner": repo},
            "files": {
                "nodes": [
                    {"path": "src/pkg/engine_core.py", "changeType": "MODIFIED"},
                    {"path": "tests/test_engine.py", "changeType": "MODIFIED"},
                ]
            },
        }
        issue = {
            "timelineItems": {"nodes": [{"closer": fix}]},
            "closedByPullRequestsReferences": {"nodes": [fix]},
        }
        return httpx.Response(200, json={"data": {"repository": {"issue": issue}}})

    def client(self):
        return GitHubClient(
            token="t", transport=httpx.MockTransport(self.handler), sleep=lambda s: None
        )


def quiet(_):
    pass


def test_grows_to_target_balanced_and_hard_only(tmp_path):
    path = tmp_path / "hard.jsonl"
    fake = FakeGitHub()
    r = grow_dataset(fake.client(), path, target=12, languages=("python", "go", "rust"), log=quiet)
    cases = load_dataset(path)
    assert r.stopped == "target" and r.total == r.added == len(cases) == 12
    assert Counter(c.language for c in cases) == {"python": 4, "go": 4, "rust": 4}
    assert all("engine_core" not in c.body for c in cases)  # issues naming the file were skipped
    assert len({c.id for c in cases}) == 12


def test_fills_the_least_represented_language_first(tmp_path):
    path = tmp_path / "hard.jsonl"
    seed = FakeGitHub(n=20)
    grow_dataset(seed.client(), path, target=6, languages=("python",), log=quiet)
    r = grow_dataset(FakeGitHub().client(), path, target=11, languages=("python", "go"), log=quiet)
    assert r.stopped == "target" and r.by_language == {"python": 6, "go": 5}


def test_repo_cap_counts_cases_already_in_the_file(tmp_path):
    path = tmp_path / "hard.jsonl"
    existing = [
        EvalCase(
            id=f"busy/repo#{n}",
            repo="busy/repo",
            issue_number=n,
            issue_url="u",
            title="t",
            body="b",
            pr_number=1,
            pr_url="p",
            base_sha=SHA,
            gold_files=["a.py"],
            language="go",
        )
        for n in (101, 102)
    ]
    save_dataset(existing, path)
    fake = FakeGitHub(crowded={"go": "busy/repo"})
    r = grow_dataset(fake.client(), path, target=5, languages=("go",), log=quiet)
    assert r.added == 0 and r.stopped == "exhausted"  # every new go issue is in busy/repo
    assert sum(fake.lookups.values()) == 0  # and none of them cost an API call


def test_rate_limit_stops_keeps_progress_and_resumes(tmp_path):
    path = tmp_path / "hard.jsonl"
    limited = FakeGitHub(limit_after=4)
    r = grow_dataset(limited.client(), path, target=10, languages=("python", "go"), log=quiet)
    assert r.stopped == "rate_limit" and "rate limit" in r.detail
    kept = len(load_dataset(path))
    assert kept == r.total and 0 < kept < 10
    r2 = grow_dataset(FakeGitHub().client(), path, target=10, languages=("python", "go"), log=quiet)
    cases = load_dataset(path)
    assert r2.stopped == "target" and len(cases) == 10 and len({c.id for c in cases}) == 10


def test_rejected_issues_are_not_checked_twice(tmp_path):
    fake = FakeGitHub(n=30, easy_every=2)  # half the issues aren't hard
    grow_dataset(fake.client(), tmp_path / "d.jsonl", target=12, languages=("python",), log=quiet)
    assert fake.lookups and max(fake.lookups.values()) == 1


def test_stops_when_search_results_run_out(tmp_path):
    fake = FakeGitHub(n=4)
    r = grow_dataset(fake.client(), tmp_path / "d.jsonl", target=50, languages=("rust",), log=quiet)
    assert r.stopped == "exhausted" and r.total == 3  # 1, 2 and 4 are hard; 3 names the file


def test_a_finished_language_costs_no_extra_searches(tmp_path):
    searches = Counter()
    fake = FakeGitHub(n=4)
    base = fake.handler

    def counting(req):
        if req.url.path == "/search/issues":
            searches[int(req.url.params.get("page", 1))] += 1
        return base(req)

    fake.handler = counting
    r = grow_dataset(fake.client(), tmp_path / "d.jsonl", target=50, languages=("rust",), log=quiet)
    assert r.stopped == "exhausted"
    assert sum(searches.values()) <= 2  # page 1 was short: no walk through empty pages


def test_refused_lookups_stop_early_with_an_explanation(tmp_path):
    fake = FakeGitHub(n=200, refuse=403)
    r = grow_dataset(
        fake.client(), tmp_path / "d.jsonl", target=20, languages=("go", "rust"), log=quiet
    )
    assert r.stopped == "github_error" and "HTTP 403" in r.detail and "gh auth login" in r.detail
    assert fake.lookups_made <= 10  # stops after 10 refusals, not all 1,000 search results


def test_rejections_are_remembered_between_runs(tmp_path):
    # Without a token every new run spent its whole hourly quota rejecting the same issues.
    path = tmp_path / "hard.jsonl"
    first = FakeGitHub(n=9, easy_every=2)
    grow_dataset(first.client(), path, target=3, languages=("go",), log=quiet)
    again = FakeGitHub(n=9, easy_every=2)
    grow_dataset(again.client(), path, target=5, languages=("go",), log=quiet)
    assert set(first.lookups).isdisjoint(again.lookups)
    assert len(load_rejected(path, hard=True)) == 4  # 2, 4, 6 and 8 name the file
    assert load_rejected(path, hard=False) == set()  # an easy build may still want them


def test_an_issue_seen_on_two_search_pages_is_added_once(tmp_path):
    fake = FakeGitHub(n=60, easy_every=1000)
    base = fake.handler

    def shifting(req):
        """Someone comments mid-build: the last issue of page 1 moves onto page 2."""
        if req.url.path == "/search/issues" and req.url.params.get("page") == "2":
            return httpx.Response(200, json={"items": [fake.item("go", i) for i in (50, 51)]})
        return base(req)

    fake.handler = shifting
    cases = build_dataset(fake.client(), language="go", limit=60, hard=True, log=quiet)
    assert len(cases) == 51 == len({c.id for c in cases})
