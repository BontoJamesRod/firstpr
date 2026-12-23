"""Web app: what happens when runs fail, hang or get cut off, and the limits on one visitor.

Same rules as test_web.py: a fake run_agent, no network, no API key. The shutdown test runs a real
uvicorn on localhost.
"""

import asyncio
import json
import logging
import os
import socket
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import firstpr.web as web  # noqa: E402
from firstpr.agent import Brief, Usage  # noqa: E402
from firstpr.providers import ProviderError  # noqa: E402
from firstpr.web import Run, Settings, create_app  # noqa: E402

BRIEF = Brief(
    repo="acme/demo",
    issue_url="https://github.com/acme/demo/issues/1",
    title="Fix greet",
    difficulty=2,
    fit_reason="f",
    summary="s",
    files_to_change=["src/app.py"],
    setup_steps=["pip install -e ."],
    suggested_approach=["edit greet"],
)


class AuthenticationError(Exception):
    """Named like the Anthropic SDK's, which is what _public_error looks at."""


def nothing_found(**kw):
    return [], "Nothing.", Usage()


def broken(**kw):
    raise AuthenticationError("the server's key is bad")


def visitor(app, ip="10.0.0.1"):
    return TestClient(app, client=(ip, 50000))


def post(client, **kw):
    return client.post("/api/runs", json={"profile": "beginner"}, **kw)


def until(condition, timeout=5):
    end = time.time() + timeout
    while not condition():
        assert time.time() < end, "timed out"
        time.sleep(0.01)


def wait_done(app, response, timeout=5):
    assert response.status_code == 201, response.text
    run = app.state.manager.runs[response.json()["id"]]
    until(lambda: run.done, timeout)
    return run


def data(run, kind):
    return [ev["data"] for ev in run.events if ev["event"] == kind]


# ---- Time limit and one run at a time ---------------------------------------------------------


def test_a_run_over_the_time_limit_is_told_to_stop_and_says_so_once():
    run = Run(id="x", started_at=time.time() - 39 * 60)
    assert run.should_stop() is False
    run.started_at -= 2 * 60  # 41 minutes now; the default limit is 40
    assert run.should_stop() is True and run.should_stop() is True
    assert data(run, "log") == ["⏹ this run reached the 40-minute limit, so it was stopped"]


def test_time_limit_frees_the_slot_of_a_run_that_would_never_end():
    def stuck(**kw):
        end = time.time() + 2
        while not kw["should_stop"]() and time.time() < end:
            time.sleep(0.01)
        return [], "(stopped on request)", Usage()

    app = create_app(Settings(), run_fn=stuck)
    app.state.manager.settings.max_minutes = 0.05 / 60
    started = time.time()
    run = wait_done(app, post(visitor(app)))
    assert time.time() - started < 1.5
    assert data(run, "done")[0]["stopped"] == "time"
    assert app.state.manager.status()["active_runs"] == 0


@pytest.mark.parametrize(
    ("value", "minutes"), [("5", 5), ("0.5", 0.5), ("0", 40), ("-3", 40), ("nan", 40), ("x", 40)]
)
def test_time_limit_setting(monkeypatch, value, minutes):
    monkeypatch.setenv("FIRSTPR_WEB_MAX_MINUTES", value)
    assert Settings.from_env().max_minutes == minutes


def test_one_run_at_a_time_per_visitor_and_the_refusal_is_free():
    gate = threading.Event()

    def run_fn(**kw):
        gate.wait(5)
        return [], "", Usage()

    app = create_app(Settings(max_concurrent=2, runs_per_ip=2), run_fn=run_fn)
    first, other = visitor(app), visitor(app, "10.0.0.2")
    started = post(first)
    refused = post(first)
    assert refused.status_code == 429 and "already going" in refused.json()["detail"]
    # so one visitor can't take both slots
    others_run = post(other)
    assert others_run.status_code == 201
    gate.set()
    wait_done(app, started)
    wait_done(app, others_run)
    # two runs a day: the refused start wasn't one of them, a third run is
    wait_done(app, post(first))
    assert "Daily limit" in post(first).json()["detail"]


def test_ipv6_visitors_are_limited_by_their_64_network():
    app = create_app(Settings(trust_proxy=True), run_fn=nothing_found)
    c = visitor(app)

    def start(ip):
        return post(c, headers={"x-forwarded-for": ip})

    for i in range(3):
        wait_done(app, start(f"2001:db8:1:1::{i + 1:x}"))
    assert start("2001:db8:1:1:ffff::9").status_code == 429
    assert start("2001:db8:1:2::1").status_code == 201  # the network next door


def test_visitor_key():
    key = web.visitor_key
    assert key("1.2.3.4") == "1.2.3.4"
    assert key("2001:db8:1:1::5") == key("2001:DB8:1:1:abcd::") == "2001:db8:1:1::/64"
    # an IPv4 visitor on a dual-stack socket; as an IPv6 /64 the whole IPv4 internet is one visitor
    assert key("::ffff:1.2.3.4") == "1.2.3.4"
    assert key("fe80::1%eth0") == "fe80::/64"
    assert key("testclient") == "testclient" and key("unknown") == "unknown"


# ---- Failures: no leaked slots, no lost daily runs, no leaked details ---------------------------


def test_a_full_disk_fails_the_run_and_gives_the_slot_back(monkeypatch):
    app = create_app(Settings(daily_budget_usd=1.0), run_fn=nothing_found)
    c = visitor(app)

    def full_disk(**kw):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(web.tempfile, "mkdtemp", full_disk)
        # the old code died here with an unhandled exception in the worker thread
        m.setattr(threading, "excepthook", lambda args: None)
        for _ in range(2):
            run = wait_done(app, post(c), timeout=1)
            assert "failed unexpectedly" in data(run, "error")[0]
    status = app.state.manager.status()
    assert status["active_runs"] == 0 and status["budget_left_usd"] == 1.0  # nothing was spent
    wait_done(app, post(c))


def test_a_thread_that_cannot_start_leaves_nothing_behind(monkeypatch):
    app = create_app(Settings(runs_per_ip=1), run_fn=nothing_found)
    c = TestClient(app, raise_server_exceptions=False)

    class NoThreads:
        def __init__(self, **kw):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    with monkeypatch.context() as m:
        # only web.py's `threading`: the test client needs real threads
        m.setattr(web, "threading", SimpleNamespace(Thread=NoThreads))
        for _ in range(2):
            r = post(c)
            assert r.status_code == 503 and "overloaded" in r.json()["detail"]
    assert app.state.manager.runs == {} and app.state.manager.status()["active_runs"] == 0
    wait_done(app, post(c))  # and it didn't use up the visitor's one run


def test_server_side_failures_are_refunded_at_most_three_times_a_day():
    app = create_app(Settings(runs_per_ip=1), run_fn=broken)
    c = visitor(app)
    for _ in range(3):
        run = wait_done(app, post(c))
        assert data(run, "error") == [
            "The server's AI API key is missing or invalid. "
            "This run doesn't count towards your daily limit."
        ]
    run = wait_done(app, post(c))  # the fourth failure counts
    assert "daily limit" not in data(run, "error")[0]
    assert post(c).status_code == 429
    assert post(visitor(app, "10.0.0.2")).status_code == 201


def test_no_refund_for_a_run_that_delivered_a_brief_or_was_stopped():
    def brief_then_crash(**kw):
        kw["on_brief"](BRIEF)
        raise RuntimeError("API went away")

    app = create_app(Settings(runs_per_ip=1), run_fn=brief_then_crash)
    run = wait_done(app, post(visitor(app)))
    assert len(data(run, "brief")) == 1 and "daily limit" not in data(run, "error")[0]
    assert post(visitor(app)).status_code == 429

    gate = threading.Event()

    def cut_short(**kw):
        gate.wait(5)
        raise ProviderError("wait cut short", "network")

    app = create_app(Settings(runs_per_ip=1), run_fn=cut_short)
    c = visitor(app)
    started = post(c)
    c.post(f"/api/runs/{started.json()['id']}/cancel")
    gate.set()
    run = wait_done(app, started)
    # what the visitor asked for, so it's reported as a stopped run and not as an error
    assert data(run, "error") == [] and data(run, "done")[0]["stopped"] == "visitor"
    assert post(c).status_code == 429


def test_a_refund_after_midnight_does_not_touch_the_new_day():
    app = create_app(Settings(runs_per_ip=1), run_fn=nothing_found)
    manager = app.state.manager
    yesterday = Run(id="x", visitor="10.0.0.1", day="2000-01-01")
    wait_done(app, post(visitor(app)))  # today's run
    assert manager._refund(yesterday) is False
    assert post(visitor(app)).status_code == 429


def test_provider_text_goes_to_the_server_log_not_to_the_visitor(caplog):
    detail = "Request too large for organization org_01secret on tokens per minute"

    def run_fn(**kw):
        raise ProviderError(f"groq error 413: {detail}", "api", detail)

    app = create_app(Settings(provider="groq"), run_fn=run_fn)
    with caplog.at_level(logging.ERROR, logger="firstpr.web"):
        run = wait_done(app, post(visitor(app)))
    assert data(run, "error")[0].startswith("The AI service returned an error. Please try again")
    assert "org_01secret" not in json.dumps(run.events)
    assert "org_01secret" in caplog.text


def test_done_event_says_why_a_run_stopped_and_whether_it_was_one_issue():
    app = create_app(Settings(), run_fn=nothing_found)
    c = visitor(app)
    done = data(wait_done(app, post(c)), "done")[0]
    assert done["stopped"] is None and done["issue"] is False
    issue = {"issue_url": "https://github.com/acme/demo/issues/7"}
    done = data(wait_done(app, c.post("/api/runs", json=issue)), "done")[0]
    assert done["issue"] is True


# ---- Requests ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        b'{"profile": "beginner", "count": NaN}',
        b'{"profile": "beginner", "count": Infinity}',
        b'{"profile": "beg\\ud800inner"}',
    ],
)
def test_values_json_cannot_echo_are_a_422_not_a_500(body):
    c = TestClient(create_app(Settings(), run_fn=nothing_found), raise_server_exceptions=False)
    r = c.post("/api/runs", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422
    assert r.json()["detail"][0]["msg"]  # what the page shows


def test_expired_runs_are_gone_on_reads_too():
    app = create_app(Settings(), run_fn=nothing_found)
    c, manager = visitor(app), app.state.manager
    run = wait_done(app, post(c))
    assert c.get(f"/api/runs/{run.id}").status_code == 200
    run.finished_at -= web.KEEP_FINISHED_SECONDS + 1
    assert c.get(f"/api/runs/{run.id}").status_code == 404
    assert manager.runs == {}
    manager.runs[run.id] = run
    assert c.get(f"/api/runs/{run.id}/events").status_code == 404
    manager.runs[run.id] = run
    c.get("/api/status")  # the health check frees the memory even if nobody comes back
    assert manager.runs == {}


def test_page_cannot_be_framed_or_rebased():
    csp = visitor(create_app(Settings(), run_fn=nothing_found)).get("/").headers
    csp = csp["content-security-policy"]
    for rule in ("default-src 'self'", "frame-ancestors 'none'", "base-uri 'none'"):
        assert rule in csp
    assert "form-action 'self'" in csp


def test_an_absurd_last_event_id_does_not_break_the_stream():
    app = create_app(Settings(), run_fn=nothing_found)
    c = TestClient(app, raise_server_exceptions=False)
    run = wait_done(app, post(c))
    # int() refuses strings of more than 4,300 digits
    r = c.get(f"/api/runs/{run.id}/events", headers={"last-event-id": "9" * 5000})
    assert r.status_code == 200 and "event: end" in r.text


# ---- Event streams ----------------------------------------------------------------------------


class Viewer:
    """An open page: one event-stream request, driven over ASGI because the test client only
    returns once a response is complete."""

    def __init__(self, app, run_id):
        self.status, self.body = None, b""
        self._answered, self._gone, self._asked = asyncio.Event(), asyncio.Event(), False
        path = f"/api/runs/{run_id}/events"
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": [],
            "client": ("10.0.0.1", 50000),
            "server": ("testserver", 80),
        }
        self.task = asyncio.create_task(app(scope, self._receive, self._send))

    async def _receive(self):
        if not self._asked:
            self._asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self._gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message):
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self._answered.set()
        else:
            self.body += message.get("body", b"")

    async def answer(self):
        await asyncio.wait_for(self._answered.wait(), 5)
        return self.status

    async def leave(self):
        self._gone.set()
        await asyncio.wait_for(self.task, 5)


@pytest.fixture
def two_live_runs():
    """An app with two runs that go on until the test is over."""
    gate = threading.Event()

    def run_fn(**kw):
        kw["log"]("🔎 search: something")
        gate.wait(10)
        return [], "", Usage()

    app = create_app(Settings(), run_fn=run_fn)
    runs = [post(visitor(app, ip)).json()["id"] for ip in ("10.0.0.1", "10.0.0.2")]
    yield app, runs
    gate.set()


def test_event_streams_are_capped_per_run_and_in_total(two_live_runs, monkeypatch):
    app, (one, two) = two_live_runs
    monkeypatch.setattr(web, "MAX_STREAMS_PER_RUN", 2, raising=False)
    monkeypatch.setattr(web, "MAX_STREAMS", 3, raising=False)

    async def scenario():
        open_pages = [Viewer(app, one), Viewer(app, one)]
        assert [await v.answer() for v in open_pages] == [200, 200]
        # the third page on this run is refused, but it still counts as somebody watching
        app.state.manager.runs[one].last_seen = 0
        refused = Viewer(app, one)
        assert await refused.answer() == 429
        await refused.task
        assert b"Too many pages are watching this run" in refused.body
        assert app.state.manager.runs[one].last_seen > 0
        open_pages.append(Viewer(app, two))
        assert await open_pages[-1].answer() == 200
        assert await Viewer(app, two).answer() == 503  # three open in total
        # every place comes back, however the stream ended
        for v in open_pages:
            await v.leave()
        again = Viewer(app, two)
        assert await again.answer() == 200
        assert (app.state.manager.streams, app.state.manager.runs[one].streams) == (1, 0)
        again.task.cancel()
        await asyncio.gather(again.task, return_exceptions=True)
        assert app.state.manager.streams == 0

    asyncio.run(scenario())


def test_default_stream_caps():
    assert (web.MAX_STREAMS_PER_RUN, web.MAX_STREAMS) == (10, 100)


# ---- Shutdown -----------------------------------------------------------------------------------


@pytest.mark.parametrize("listens", [True, False], ids=["run stops in time", "run is stuck"])
def test_shutdown_stops_runs_and_deletes_their_clones(monkeypatch, listens):
    monkeypatch.setattr(web, "SHUTDOWN_JOIN_SECONDS", 2 if listens else 0.05, raising=False)
    folders, gate = [], threading.Event()

    def run_fn(**kw):
        folders.append(kw["workspace_dir"])
        (web.Path(kw["workspace_dir"]) / "clone.txt").write_text("x")
        while not (gate.is_set() or (listens and kw["should_stop"]())):
            time.sleep(0.01)
        return [], "", Usage()

    app = create_app(Settings(), run_fn=run_fn)
    try:
        with TestClient(app) as c:  # as a context manager, it also runs startup and shutdown
            run = app.state.manager.runs[post(c).json()["id"]]
            until(lambda: folders)
        assert run.cancel.is_set() and run.done is listens
        assert not os.path.exists(folders[0])
    finally:
        gate.set()


def test_an_open_page_does_not_hold_up_shutdown(two_live_runs, monkeypatch):
    import httpx
    import uvicorn

    app, (run_id, _) = two_live_runs
    monkeypatch.setattr(web, "create_app", lambda: app)
    app.state.manager._github = SimpleNamespace(authenticated=True)
    monkeypatch.setattr(web, "SHUTDOWN_JOIN_SECONDS", 0, raising=False)
    servers, init = [], uvicorn.Server.__init__

    def remember(self, config):
        init(self, config)
        servers.append(self)

    monkeypatch.setattr(uvicorn.Server, "__init__", remember)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    thread = threading.Thread(target=web.serve, kwargs={"port": port}, daemon=True)
    thread.start()
    until(lambda: servers and servers[0].started)
    url = f"http://127.0.0.1:{port}/api/runs/{run_id}/events"
    with httpx.Client(trust_env=False) as c, c.stream("GET", url) as r:
        lines = r.iter_lines()
        assert next(lines) == "id: 0"
        servers[0].should_exit = True  # what uvicorn's SIGTERM and Ctrl+C handler does
        thread.join(3)
        assert not thread.is_alive(), "still waiting for the open page"
        assert "event: end" not in list(lines)  # the run isn't over, so the page reconnects
    assert servers[0].config.timeout_graceful_shutdown  # for connections that ignore the hint
