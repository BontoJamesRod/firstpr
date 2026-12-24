"""Web app tests: a fake run_agent, so no network and no API key."""

import threading
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from firstpr.agent import Brief, Usage  # noqa: E402
from firstpr.web import Settings, create_app  # noqa: E402


def fake_brief(**kw) -> Brief:
    base = dict(
        repo="acme/demo",
        issue_url="https://github.com/acme/demo/issues/1",
        title="<script>alert(1)</script> Fix greet",
        difficulty=2,
        fit_reason="f",
        summary="s",
        files_to_change=["src/app.py"],
        setup_steps=["pip install -e ."],
        suggested_approach=["edit greet"],
    )
    return Brief(**{**base, **kw})


def make_fake_run(cost=0.10, gate: threading.Event | None = None, calls=None):
    def run(**kw):
        if calls is not None:
            calls.append(kw)
        kw["log"]("🔎 search: something")
        if gate:
            gate.wait(5)
        kw["on_brief"](fake_brief())
        usage = Usage(turns=3)
        usage.input_tokens = int(cost / 4 * 1_000_000)  # cost_usd == cost
        return [fake_brief()], "All done.", usage

    return run


def wait_done(app, run_id, timeout=5):
    run = app.state.manager.runs[run_id]
    end = time.time() + timeout
    while not run.done and time.time() < end:
        time.sleep(0.02)
    assert run.done


def test_run_streams_log_brief_done_and_end():
    calls = []
    app = create_app(Settings(), run_fn=make_fake_run(calls=calls))
    c = TestClient(app)
    r = c.post("/api/runs", json={"profile": "beginner, python", "language": "python", "count": 2})
    assert r.status_code == 201
    run_id = r.json()["id"]
    wait_done(app, run_id)
    body = c.get(f"/api/runs/{run_id}/events").text
    order = [line.split(": ", 1)[1] for line in body.splitlines() if line.startswith("event: ")]
    assert order == ["log", "brief", "done", "end"]
    assert '"cost_usd": 0.1' in body and "Nothing was run" in body and "All done." not in body
    # the web app never runs code or touches the user's memory, and caps every run
    kw = calls[0]
    assert kw["use_sandbox"] is False and kw["use_memory"] is False
    assert kw["max_cost_usd"] == Settings().max_cost_usd and kw["count"] == 2
    assert kw["effort"] == "medium" and callable(kw["should_stop"])


def test_reconnect_resumes_after_last_event_id():
    app = create_app(Settings(), run_fn=make_fake_run())
    c = TestClient(app)
    run_id = c.post("/api/runs", json={"profile": "beginner"}).json()["id"]
    wait_done(app, run_id)
    body = c.get(f"/api/runs/{run_id}/events", headers={"Last-Event-ID": "0"}).text
    assert "event: log" not in body and body.count("event: brief") == 1


def test_temp_workspace_is_deleted():
    seen = []

    def run(**kw):
        import os

        seen.append(kw["workspace_dir"])
        assert os.path.isdir(kw["workspace_dir"])
        return [], "", Usage()

    app = create_app(Settings(), run_fn=run)
    c = TestClient(app)
    wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    import os

    assert seen and not os.path.exists(seen[0])


def test_per_ip_limit():
    app = create_app(Settings(runs_per_ip=2), run_fn=make_fake_run())
    c = TestClient(app)
    for _ in range(2):
        r = c.post("/api/runs", json={"profile": "beginner"})
        wait_done(app, r.json()["id"])
    r = c.post("/api/runs", json={"profile": "beginner"})
    assert r.status_code == 429 and "Daily limit" in r.json()["detail"]


def test_concurrency_limit_and_cancel():
    gate = threading.Event()
    app = create_app(Settings(max_concurrent=1), run_fn=make_fake_run(gate=gate))
    c = TestClient(app)
    run_id = c.post("/api/runs", json={"profile": "beginner"}).json()["id"]
    other = TestClient(app, client=("10.0.0.2", 50000))  # one visitor can only have one run
    busy = other.post("/api/runs", json={"profile": "beginner"})
    assert busy.status_code == 503 and "busy" in busy.json()["detail"]
    assert c.post(f"/api/runs/{run_id}/cancel").json() == {"ok": True}
    assert app.state.manager.runs[run_id].cancel.is_set()
    gate.set()
    wait_done(app, run_id)
    assert c.post("/api/runs", json={"profile": "beginner"}).status_code == 201


def test_daily_budget_counts_spend_and_running_caps():
    # $1 budget, $0.40 cap per run: two runs fit ($0.80 committed), a third doesn't.
    app = create_app(
        Settings(daily_budget_usd=1.0, max_cost_usd=0.4, runs_per_ip=10),
        run_fn=make_fake_run(cost=0.4),
    )
    c = TestClient(app)
    for _ in range(2):
        wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    r = c.post("/api/runs", json={"profile": "beginner"})
    assert r.status_code == 503 and "budget" in r.json()["detail"]
    assert c.get("/api/status").json()["budget_left_usd"] == 0.2


def test_failed_run_reports_a_safe_error():
    class AuthenticationError(Exception):
        pass

    def run(**kw):
        raise AuthenticationError("secret details sk-ant-xyz")

    app = create_app(Settings(), run_fn=run)
    c = TestClient(app)
    run_id = c.post("/api/runs", json={"profile": "beginner"}).json()["id"]
    wait_done(app, run_id)
    body = c.get(f"/api/runs/{run_id}/events").text
    assert "API key is missing or invalid" in body and "sk-ant-xyz" not in body
    assert app.state.manager.status()["active_runs"] == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"profile": ""},
        {"profile": "x" * 501},
        {"profile": "ok ok", "count": 9},
        {"profile": "ok ok", "language": "py<script>"},
    ],
)
def test_input_validation(payload):
    c = TestClient(create_app(Settings(), run_fn=make_fake_run()))
    assert c.post("/api/runs", json=payload).status_code == 422


def test_unknown_run_is_404_and_ids_are_unguessable():
    app = create_app(Settings(), run_fn=make_fake_run())
    c = TestClient(app)
    assert c.get("/api/runs/nope/events").status_code == 404
    run_id = c.post("/api/runs", json={"profile": "beginner"}).json()["id"]
    assert len(run_id) >= 20


def test_page_served_with_security_headers():
    c = TestClient(create_app(Settings(), run_fn=make_fake_run()))
    r = c.get("/")
    assert r.status_code == 200 and "Find my first PR" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert c.get("/app.js").headers["content-type"].startswith("text/javascript")
    # the client must never use innerHTML for server data
    assert "innerHTML" not in c.get("/app.js").text.replace("never innerHTML", "")


def test_proxy_header_only_trusted_when_enabled():
    from types import SimpleNamespace

    from firstpr.web import client_ip

    req = SimpleNamespace(
        headers={"x-forwarded-for": "1.2.3.4, 10.0.0.1"}, client=SimpleNamespace(host="10.0.0.1")
    )
    assert client_ip(req, trust_proxy=False) == "10.0.0.1"
    assert client_ip(req, trust_proxy=True) == "1.2.3.4"


def test_crashed_run_counts_what_it_spent():
    usage = Usage()
    usage.input_tokens = 50_000  # $0.20

    def run(**kw):
        e = RuntimeError("API went away")
        e.firstpr_usage = usage
        raise e

    app = create_app(Settings(daily_budget_usd=1.0), run_fn=run)
    c = TestClient(app)
    wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    assert c.get("/api/status").json()["budget_left_usd"] == 0.8


def test_crash_without_usage_assumes_the_cap():
    def run(**kw):
        raise RuntimeError("boom")

    app = create_app(Settings(daily_budget_usd=1.0, max_cost_usd=0.4), run_fn=run)
    c = TestClient(app)
    wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    assert c.get("/api/status").json()["budget_left_usd"] == 0.6


def test_abandoned_run_is_stopped(monkeypatch):
    import firstpr.web as web

    stopped = []

    def run(**kw):
        # nobody opened the event stream; pretend the abandon window passed
        monkeypatch.setattr(web, "ABANDON_SECONDS", -1)
        stopped.append(kw["should_stop"]())
        return [], "", Usage()

    app = create_app(Settings(), run_fn=run)
    c = TestClient(app)
    run_id = c.post("/api/runs", json={"profile": "beginner"}).json()["id"]
    wait_done(app, run_id)
    assert stopped == [True]
    assert "nobody is watching" in c.get(f"/api/runs/{run_id}/events").text


def test_watched_run_is_not_stopped():
    seen = []

    def run(**kw):
        seen.append(kw["should_stop"]())
        return [], "", Usage()

    app = create_app(Settings(), run_fn=run)
    c = TestClient(app)
    wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    assert seen == [False]


def test_brief_event_includes_markdown():
    app = create_app(Settings(), run_fn=make_fake_run())
    c = TestClient(app)
    run_id = c.post("/api/runs", json={"profile": "beginner"}).json()["id"]
    wait_done(app, run_id)
    assert '"markdown": "# ' in c.get(f"/api/runs/{run_id}/events").text


def test_runs_share_one_cached_github_client(monkeypatch):
    import firstpr.web as web

    monkeypatch.setattr(web, "GitHubClient", lambda **kw: ("shared-client", kw))
    seen = []

    def run(**kw):
        seen.append(kw["github"])
        return [], "", Usage()

    app = create_app(Settings(runs_per_ip=5), run_fn=run)
    c = TestClient(app)
    for _ in range(2):
        wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    assert seen[0] is seen[1] and seen[0][1] == {"cache_ttl": web.GITHUB_CACHE_SECONDS}


def test_configured_ip_header_wins_over_forwarded_for():
    from types import SimpleNamespace

    from firstpr.web import client_ip

    req = SimpleNamespace(
        headers={"x-forwarded-for": "6.6.6.6, 10.0.0.1", "cf-connecting-ip": "5.5.5.5"},
        client=SimpleNamespace(host="10.0.0.1"),
    )
    assert client_ip(req, trust_proxy=True, header="cf-connecting-ip") == "5.5.5.5"
    # configured header missing on a request: fall back to the forwarded-for rule
    req.headers.pop("cf-connecting-ip")
    assert client_ip(req, trust_proxy=True, header="cf-connecting-ip") == "6.6.6.6"
    assert client_ip(req, trust_proxy=False, header="") == "10.0.0.1"


def test_ip_header_report_names_headers_not_addresses(capsys, monkeypatch):
    import firstpr.web as web

    monkeypatch.setattr(web, "_ip_headers_reported", False)
    app = create_app(Settings(trust_proxy=True), run_fn=make_fake_run())
    c = TestClient(app)
    for _ in range(2):  # reported once per process
        r = c.post(
            "/api/runs",
            json={"profile": "beginner"},
            headers={"x-forwarded-for": "9.9.9.9, 10.1.1.1"},
        )
        wait_done(app, r.json()["id"])
    err = capsys.readouterr().err
    assert err.count("client IP headers on this host") == 1
    assert "x-forwarded-for (2 entries)" in err and "9.9.9.9" not in err


def test_free_provider_crash_does_not_eat_the_budget():
    def run(**kw):
        raise RuntimeError("crashed before any usage was recorded")

    app = create_app(Settings(provider="groq", daily_budget_usd=1.0), run_fn=run)
    c = TestClient(app)
    wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    assert c.get("/api/status").json()["budget_left_usd"] == 1.0


def test_network_errors_get_a_friendly_message():
    from firstpr.providers import ProviderError
    from firstpr.web import _public_error

    msg = _public_error(ProviderError("x", "network", "ConnectError"))
    assert "couldn't be reached" in msg


def test_oversized_and_unsized_bodies_are_rejected_before_reading():
    calls = []
    app = create_app(Settings(), run_fn=make_fake_run(calls=calls))
    c = TestClient(app)
    big = '{"profile": "' + "x" * 20_000 + '"}'
    r = c.post("/api/runs", content=big, headers={"content-type": "application/json"})
    assert r.status_code == 413 and "limited to" in r.json()["detail"]

    def chunks():
        yield b'{"profile": "beginner"}'

    r = c.post("/api/runs", content=chunks(), headers={"content-type": "application/json"})
    assert r.status_code == 411
    r = c.post("/api/runs", content=b"{}", headers={"content-length": "abc"})
    assert r.status_code == 413
    assert calls == []  # nothing reached the agent
    # normal requests and body-less POSTs still work
    assert c.post("/api/runs", json={"profile": "beginner"}).status_code == 201
    assert c.post("/api/runs/nope/cancel").status_code == 404


def test_issue_url_mode_needs_no_profile_and_briefs_one():
    calls = []
    app = create_app(Settings(runs_per_ip=10), run_fn=make_fake_run(calls=calls))
    c = TestClient(app)
    r = c.post(
        "/api/runs", json={"issue_url": "https://github.com/acme/demo/issues/7#top", "count": 3}
    )
    assert r.status_code == 201
    wait_done(app, r.json()["id"])
    assert calls[0]["issue_url"] == "https://github.com/acme/demo/issues/7"
    assert calls[0]["count"] == 1
    # normal search runs pass no issue
    wait_done(app, c.post("/api/runs", json={"profile": "beginner"}).json()["id"])
    assert calls[1]["issue_url"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {"issue_url": "https://github.com/acme/demo/pull/7"},
        {"issue_url": "https://evil.example/github.com/a/b/issues/1"},
        {"profile": "", "issue_url": ""},
        {"profile": "ab"},
    ],
)
def test_bad_issue_urls_and_empty_requests_are_rejected(payload):
    c = TestClient(create_app(Settings(), run_fn=make_fake_run()))
    assert c.post("/api/runs", json=payload).status_code == 422


def test_run_info_lets_a_reloaded_page_reconnect():
    gate = threading.Event()
    app = create_app(Settings(), run_fn=make_fake_run(gate=gate))
    c = TestClient(app)
    run_id = c.post("/api/runs", json={"profile": "beginner"}).json()["id"]
    info = c.get(f"/api/runs/{run_id}").json()
    assert info["done"] is False and info["expires_in_s"] is None and info["elapsed_s"] >= 0
    gate.set()
    wait_done(app, run_id)
    info = c.get(f"/api/runs/{run_id}").json()
    assert info["done"] is True and 0 < info["expires_in_s"] <= 3600
    assert '"duration_s"' in c.get(f"/api/runs/{run_id}/events").text
    r = c.get("/api/runs/not-a-real-run-id")
    assert r.status_code == 404 and "expired" in r.json()["detail"]


def test_status_names_the_live_commit(monkeypatch):
    c = TestClient(create_app(Settings()))
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    assert c.get("/api/status").json()["commit"] == ""
    monkeypatch.setenv("RENDER_GIT_COMMIT", "ffe5c5a" + "0" * 33)
    assert c.get("/api/status").json()["commit"] == "ffe5c5a"
