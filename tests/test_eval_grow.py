"""`firstpr eval grow`: offline, against a fake GitHub with a pool of closed issues per language."""

import re
from collections import Counter

import httpx

from firstpr.evals import EvalCase, grow_dataset, load_dataset, save_dataset
from firstpr.github import GitHubClient

SHA = "b" * 40


class FakeGitHub:
    """Per language: `n` closed issues, each in its own repo unless listed in `crowded`.
    Every `easy_every`-th issue names its file in the text (so it isn't "hard")."""

    def __init__(self, n=12, easy_every=3, crowded=None, limit_after=None):
        self.n, self.easy_every = n, easy_every
        self.crowded = crowded or {}  # language -> repo that gets all its issues
        self.limit_after = limit_after  # rate-limit core calls after this many
        self.core_calls = 0
        self.timeline_calls = Counter()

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
        if p == "/graphql":
            return httpx.Response(404, json={})  # not offered here: falls back to search
        self.core_calls += 1
        if self.limit_after is not None and self.core_calls > self.limit_after:
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0"}, json={})
        m = re.match(r"/repos/(.+?/.+?)/issues/(\d+)/timeline", p)
        if m:
            repo, num = m.group(1), int(m.group(2))
            self.timeline_calls[f"{repo}#{num}"] += 1
            return httpx.Response(
                200,
                json=[
                    {
                        "event": "cross-referenced",
                        "source": {
                            "issue": {
                                "number": 1000 + num,
                                "repository_url": f"https://api.github.com/repos/{repo}",
                                "body": f"Fixes #{num}",
                                "pull_request": {"merged_at": "2026-01-01T00:00:00Z"},
                            }
                        },
                    }
                ],
            )
        m = re.match(r"/repos/(.+?/.+?)/pulls/(\d+)(/files)?$", p)
        if m and m.group(3):
            return httpx.Response(
                200,
                json=[
                    {"filename": "src/pkg/engine_core.py", "status": "modified"},
                    {"filename": "tests/test_engine.py", "status": "modified"},
                ],
            )
        if m:
            return httpx.Response(
                200,
                json={
                    "html_url": f"https://github.com/{m.group(1)}/pull/{m.group(2)}",
                    "base": {"sha": SHA},
                },
            )
        return httpx.Response(404, json={})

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
    assert sum(fake.timeline_calls.values()) == 0  # and none of them cost an API call


def test_rate_limit_stops_keeps_progress_and_resumes(tmp_path):
    path = tmp_path / "hard.jsonl"
    limited = FakeGitHub(limit_after=12)  # 3 core calls per candidate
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
    assert fake.timeline_calls and max(fake.timeline_calls.values()) == 1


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
    fake = FakeGitHub(n=200)
    base = fake.handler

    def blocked(req):
        if req.url.path.startswith("/repos/"):
            fake.core_calls += 1
            return httpx.Response(403, json={"message": "Resource not accessible"})
        return base(req)

    fake.handler = blocked
    r = grow_dataset(
        fake.client(), tmp_path / "d.jsonl", target=20, languages=("go", "rust"), log=quiet
    )
    assert r.stopped == "github_error" and "HTTP 403" in r.detail and "gh auth login" in r.detail
    assert fake.core_calls <= 10  # stops after 10 refusals, not all 1,000 search results
