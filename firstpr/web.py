"""v2 web app: run the agent from a browser and stream its progress (Server-Sent Events).

Design and cost controls: docs/design/v2-web-app.md. Start with `firstpr web`.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import math
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from .agent import PRICE_PER_MTOK, Brief, Usage, canonical_issue_url, run_agent
from .github import GitHubClient
from .workspace import WorkspaceError, remove_tree

log = logging.getLogger("firstpr.web")
STATIC = Path(__file__).parent / "static"
KEEP_FINISHED_SECONDS = 3600
GITHUB_CACHE_SECONDS = 600
# A run nobody is watching is stopped after this long, so a closed tab doesn't keep spending.
ABANDON_SECONDS = 90
MAX_ITERATIONS = 30
MAX_BODY_BYTES = 16 * 1024  # a run request is a few hundred bytes
# Every open event stream polls its run, so on a small host a few hundred of them slow the whole
# site down. Refused pages retry (static/app.js).
MAX_STREAMS_PER_RUN = 10
MAX_STREAMS = 100
# Runs the server itself failed are given back to the visitor, up to this many a day, so a
# failing server can't be used for unlimited retries.
REFUNDS_PER_DAY = 3
# On shutdown: how long uvicorn waits for open connections, then how long we wait for runs to
# stop. Together they stay under the 10 s `docker stop` gives before it kills the process.
SHUTDOWN_GRACE_SECONDS = 5
SHUTDOWN_JOIN_SECONDS = 3


class BodySizeLimit:
    """Reject oversized request bodies before anything reads them (a public endpoint shouldn't
    buffer a 1 GB POST just to fail validation). Bodies must declare their size: chunked uploads
    without Content-Length get 411."""

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in ("POST", "PUT", "PATCH"):
            headers = dict(scope.get("headers") or [])
            length = headers.get(b"content-length")
            status = None
            if length is None and b"chunked" in headers.get(b"transfer-encoding", b""):
                status, detail = 411, "Send a Content-Length header."
            elif length is not None and (not length.isdigit() or int(length) > self.max_bytes):
                status, detail = 413, f"Request body is limited to {self.max_bytes} bytes."
            if status:
                body = json.dumps({"detail": detail}).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": status,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, default))
    except ValueError:
        return default
    return value if math.isfinite(value) else default


@dataclass
class Settings:
    max_cost_usd: float = 0.75
    daily_budget_usd: float = 10.0
    runs_per_ip: int = 3
    max_concurrent: int = 2
    # A stuck run gives its slot back after this long. Honest ones on Groq's free tier (8,000
    # tokens a minute) take 10-20 minutes, more when two share the quota.
    max_minutes: float = 40
    effort: str = "medium"
    trust_proxy: bool = False
    # "gemini"/"groq"/"openrouter" run on a free-tier key (providers.py). Their runs cost $0,
    # so the cost caps don't bind; the provider's own free-tier rate limits do, plus the
    # per-visitor and concurrency limits here.
    provider: str = "anthropic"
    model: str | None = None
    # A header your host sets to the visitor's IP and overwrites if a visitor sends it
    # (e.g. "cf-connecting-ip" behind Cloudflare). Takes precedence over X-Forwarded-For.
    client_ip_header: str = ""

    @classmethod
    def from_env(cls) -> Settings:
        from .providers import default_provider

        minutes = _env_float("FIRSTPR_WEB_MAX_MINUTES", cls.max_minutes)
        return cls(
            provider=default_provider(),
            model=os.environ.get("FIRSTPR_MODEL") or None,
            max_cost_usd=_env_float("FIRSTPR_WEB_MAX_COST_USD", cls.max_cost_usd),
            daily_budget_usd=_env_float("FIRSTPR_WEB_DAILY_BUDGET_USD", cls.daily_budget_usd),
            runs_per_ip=int(_env_float("FIRSTPR_WEB_RUNS_PER_IP", cls.runs_per_ip)),
            max_concurrent=int(_env_float("FIRSTPR_WEB_MAX_CONCURRENT", cls.max_concurrent)),
            # 0 would stop every run after its first step, so it isn't a way to say "no limit"
            max_minutes=minutes if minutes > 0 else cls.max_minutes,
            effort=os.environ.get("FIRSTPR_WEB_EFFORT", cls.effort),
            trust_proxy=os.environ.get("FIRSTPR_WEB_TRUST_PROXY", "") in {"1", "true", "yes"},
            client_ip_header=os.environ.get("FIRSTPR_WEB_CLIENT_IP_HEADER", "").strip().lower(),
        )


class RunRequest(BaseModel):
    profile: str = Field(default="", max_length=500)
    language: str = Field(default="", max_length=30, pattern=r"^[A-Za-z0-9+#.\- ]*$")
    count: int = Field(default=1, ge=1, le=3)
    # Brief this one issue instead of searching (docs/design/brief-one-issue.md)
    issue_url: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _profile_or_issue(self) -> RunRequest:
        if self.issue_url.strip():
            try:
                self.issue_url = canonical_issue_url(self.issue_url)
            except ValueError as e:
                raise ValueError(
                    "issue_url must look like https://github.com/owner/repo/issues/123"
                ) from e
            self.count = 1
        elif len(self.profile.strip()) < 3:
            raise ValueError("tell us a little about yourself, or paste an issue URL")
        return self


@dataclass
class Run:
    id: str
    # Who started it and on which day, for the per-visitor limits. In memory only: don't log it.
    visitor: str = ""
    day: str = ""
    max_minutes: float = Settings.max_minutes
    events: list[dict] = field(default_factory=list)
    done: bool = False
    finished_at: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_seen: float = field(default_factory=time.time)  # last time an event stream was open
    started_at: float = field(default_factory=time.time)
    stop_reason: str | None = None  # "visitor", "abandoned", "time" or "shutdown"
    workspace: str | None = None
    thread: threading.Thread | None = None
    streams: int = 0  # open event streams; only touched on the event loop

    def stop(self, reason: str, note: str = "") -> None:
        """Ask the agent to stop. The first reason wins; the page words its message by it."""
        with self.lock:
            if self.stop_reason is None:
                self.stop_reason = reason
                if note:
                    self.events.append({"event": "log", "data": note})
        self.cancel.set()

    def should_stop(self) -> bool:
        now = time.time()
        if now - self.started_at > self.max_minutes * 60:
            limit = f"{self.max_minutes:g}-minute"
            self.stop("time", f"⏹ this run reached the {limit} limit, so it was stopped")
        elif now - self.last_seen > ABANDON_SECONDS:
            self.stop("abandoned", "⏹ nobody is watching this run any more, so it was stopped")
        return self.cancel.is_set()

    def emit(self, kind: str, data) -> None:
        with self.lock:
            self.events.append({"event": kind, "data": data})


class RunManager:
    """In-memory runs plus the limits that keep a public demo affordable."""

    def __init__(self, settings: Settings, run_fn: Callable = run_agent):
        self.settings = settings
        self.run_fn = run_fn
        self.runs: dict[str, Run] = {}
        self._lock = threading.Lock()
        self._day = ""
        self._spent = 0.0
        self._per_ip: dict[str, int] = {}
        self._refunds: dict[str, int] = {}
        self._active = 0
        self.streams = 0  # open event streams over all runs; only touched on the event loop
        # serve() points this at uvicorn's exit flag, so open streams end when a shutdown starts
        self.closing: Callable[[], bool] = lambda: False
        self._github: GitHubClient | None = None

    @property
    def github(self) -> GitHubClient:
        """One client for all runs: visitors share its search cache and star lookups, which
        matters because GitHub's rate limit is per token (or per server IP without one)."""
        if self._github is None:
            self._github = GitHubClient(cache_ttl=GITHUB_CACHE_SECONDS)
        return self._github

    def _roll_day(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._day:
            self._day, self._spent, self._per_ip, self._refunds = today, 0.0, {}, {}

    def _prune(self) -> None:
        cutoff = time.time() - KEEP_FINISHED_SECONDS
        for rid in [r.id for r in self.runs.values() if r.finished_at and r.finished_at < cutoff]:
            del self.runs[rid]

    def get(self, run_id: str) -> Run | None:
        """The run, unless it's unknown or its hour is over (even if no new run has started)."""
        with self._lock:
            self._prune()
            return self.runs.get(run_id)

    def start(self, req: RunRequest, visitor: str) -> Run:
        s = self.settings
        with self._lock:
            self._roll_day()
            self._prune()
            if self._per_ip.get(visitor, 0) >= s.runs_per_ip:
                raise HTTPException(429, f"Daily limit reached ({s.runs_per_ip} runs per visitor).")
            # One at a time, so a single visitor can't take every slot.
            if any(r.visitor == visitor and not r.done for r in self.runs.values()):
                raise HTTPException(
                    429,
                    "A run from your connection is already going. Stop it or let it finish first. "
                    "(If its tab was closed, it ends by itself within a few minutes.)",
                )
            # Runs in progress count at their cap, so parallel runs can't overshoot the budget.
            committed = self._spent + self._active * s.max_cost_usd
            if committed + s.max_cost_usd > s.daily_budget_usd:
                raise HTTPException(503, "Today's demo budget is used up. Try again tomorrow.")
            if self._active >= s.max_concurrent:
                raise HTTPException(503, "The agent is busy with other visitors. Try in a minute.")
            self._per_ip[visitor] = self._per_ip.get(visitor, 0) + 1
            self._active += 1
            run = Run(
                id=secrets.token_urlsafe(16),
                visitor=visitor,
                day=self._day,
                max_minutes=s.max_minutes,
            )
            self.runs[run.id] = run
        thread = threading.Thread(target=self._work, args=(run, req), daemon=True)
        try:
            thread.start()
        except Exception as e:  # out of threads or memory: undo it all, or the slot leaks
            log.exception("could not start a run")
            with self._lock:
                self._active -= 1
                self._uncount(run)
                del self.runs[run.id]
            raise HTTPException(503, "The server is overloaded. Try again in a minute.") from e
        run.thread = thread
        return run

    def _uncount(self, run: Run) -> bool:
        """Take a run off its visitor's daily count (call with the lock held)."""
        if run.day != self._day or not self._per_ip.get(run.visitor):
            return False  # the counts were reset at midnight since it started
        self._per_ip[run.visitor] -= 1
        return True

    def _refund(self, run: Run) -> bool:
        with self._lock:
            self._roll_day()
            used = self._refunds.get(run.visitor, 0)
            if used >= REFUNDS_PER_DAY or not self._uncount(run):
                return False
            self._refunds[run.visitor] = used + 1
            return True

    def _work(self, run: Run, req: RunRequest) -> None:
        usage = Usage()
        try:
            # inside the try: a full disk must fail this run, not leak its slot
            run.workspace = tempfile.mkdtemp(prefix="firstpr-web-")
            briefs, summary, usage = self.run_fn(
                profile=req.profile,
                count=req.count,
                language=req.language,
                workspace_dir=run.workspace,
                max_iterations=MAX_ITERATIONS,
                effort=self.settings.effort,
                log=lambda line: run.emit("log", line),
                use_sandbox=False,
                use_memory=False,
                max_cost_usd=self.settings.max_cost_usd,
                should_stop=run.should_stop,
                on_brief=lambda b: run.emit("brief", brief_json(b)),
                github=self.github,
                provider=self.settings.provider,
                model=self.settings.model,
                issue_url=req.issue_url or None,
            )
            summary = _honest_summary(summary, len(briefs))
            run.emit("done", _done_event(run, req, len(briefs), summary, usage))
        except Exception as e:  # report, don't crash the server; details stay in the server log
            usage = self._failed(run, req, e)
        finally:
            if run.workspace:
                _delete_clones(run.workspace)
            with self._lock:
                self._spent += usage.cost_usd
                self._active -= 1
            run.finished_at = time.time()
            run.done = True

    def _failed(self, run: Run, req: RunRequest, e: Exception) -> Usage:
        """Tell the visitor what happened to a run that raised. Returns what it spent."""
        # run_agent attaches what it spent before failing. If that's missing, assume the worst so
        # failing runs can't overshoot the daily budget (unless the agent never got to start).
        usage = getattr(e, "firstpr_usage", None)
        if not isinstance(usage, Usage):
            usage = Usage()
            if run.workspace and self.settings.provider == "anthropic":  # free tiers cost nothing
                usage.input_tokens = int(self.settings.max_cost_usd / PRICE_PER_MTOK[0] * 1e6)
        with run.lock:
            briefs = sum(ev["event"] == "brief" for ev in run.events)
        if run.cancel.is_set():
            # Cutting a wait short can surface as an error; to the visitor it's a stopped run.
            log.warning("run ended with an error after it was stopped: %s", e)
            run.emit("done", _done_event(run, req, briefs, "Stopped before it finished.", usage))
            return usage
        log.error("run failed", exc_info=e)
        message = _public_error(e)
        if not briefs and self._refund(run):
            message += " This run doesn't count towards your daily limit."
        run.emit("error", message)
        return usage

    def shutdown(self) -> None:
        """Stop every run and delete its clones. The worker threads are daemons, so when the
        process exits their own cleanup never happens."""
        with self._lock:
            live = [r for r in self.runs.values() if not r.done]
        for run in live:
            run.stop("shutdown")
        deadline = time.monotonic() + SHUTDOWN_JOIN_SECONDS
        for run in live:
            if run.thread:
                run.thread.join(max(0, deadline - time.monotonic()))
            if run.workspace:
                _delete_clones(run.workspace)

    def status(self) -> dict:
        with self._lock:
            self._roll_day()
            self._prune()  # the host's health check calls this, so expired runs don't linger
            return {
                "active_runs": self._active,
                "max_concurrent": self.settings.max_concurrent,
                "budget_left_usd": round(max(self.settings.daily_budget_usd - self._spent, 0), 2),
                "max_cost_per_run_usd": self.settings.max_cost_usd,
                "provider": self.settings.provider,
            }


def _delete_clones(folder: str) -> None:
    try:
        remove_tree(Path(folder))  # copes with git's read-only files on Windows
    except WorkspaceError as e:
        log.warning("%s", e)


def brief_json(b: Brief) -> dict:
    return {**asdict(b), "markdown": b.to_markdown()}


def _honest_summary(text: str, briefs: int) -> str:
    """What the page says at the end. The web app never runs project code, yet a live run's own
    summary said it had "confirmed the test suite runs". With briefs to show, the model's text adds
    nothing, so ours replaces it. Without any, it's the only explanation, so it stays, corrected."""
    if not briefs:
        return f"{text}\n\nFirstPR only read the code. Nothing was run.".strip()
    note = re.search(r"\(stopped [^()\n]*\)$", text.strip())
    many = "1 brief" if briefs == 1 else f"{briefs} briefs"
    done = f"{many}, checked by reading the code. Nothing was run, so try the setup steps yourself."
    return f"{done}\n{note[0]}" if note else done


def _done_event(run: Run, req: RunRequest, briefs: int, summary: str, usage: Usage) -> dict:
    return {
        "summary": summary,
        "briefs": briefs,
        "cost_usd": round(usage.cost_usd, 4),
        "turns": usage.turns,
        "duration_s": round(time.time() - run.started_at, 1),
        # A reloaded or shared page only has these events to go by, so they say what kind of run
        # it was: "No issue held up" is wrong for a stopped run or a single issue.
        "stopped": run.stop_reason,
        "issue": bool(req.issue_url),
    }


def _public_error(e: Exception) -> str:
    """What the visitor sees. Never the provider's own text: it can name the server's account
    or organization. That goes to the server log."""
    name = type(e).__name__
    kind = getattr(e, "kind", None)  # ProviderError (free-tier providers)
    if kind is not None:
        if kind in ("auth", "config"):
            return "The server's AI API key is missing or invalid."
        if kind == "network":
            return "The AI service couldn't be reached. Please try again in a minute."
        if kind == "rate_limit":
            return (
                "The AI service's free tier is rate-limiting this demo. Please try again in a "
                "minute (or tomorrow, if today's free quota is used up)."
            )
        return "The AI service returned an error. Please try again in a minute."
    if "Authentication" in name:
        return "The server's AI API key is missing or invalid."
    if "RateLimit" in name:
        return "The AI service is rate-limiting this demo. Please try again shortly."
    return "The run failed unexpectedly. Please try again."


IP_HEADERS = ("x-forwarded-for", "cf-connecting-ip", "true-client-ip", "x-real-ip")
_ip_headers_reported = False


def report_ip_headers(request: Request) -> None:
    """Once per process, print which client-IP headers this host sends (names and the number of
    X-Forwarded-For entries; never the addresses), so the operator can pick the right one for
    the per-visitor limit. See docs/design/v2-web-app.md."""
    global _ip_headers_reported
    if _ip_headers_reported:
        return
    _ip_headers_reported = True
    seen = []
    for h in IP_HEADERS:
        if v := request.headers.get(h):
            seen.append(f"{h} ({len(v.split(','))} entries)" if h == "x-forwarded-for" else h)
    print(f"client IP headers on this host: {', '.join(seen) or 'none'}", file=sys.stderr)


def client_ip(request: Request, trust_proxy: bool, header: str = "") -> str:
    """The visitor's IP for per-visitor limits.

    `header`: a header the host overwrites (e.g. cf-connecting-ip), so visitors can't fake it.
    `trust_proxy`: use the first X-Forwarded-For entry, which Render sets to the client IP.
    Otherwise the direct peer. Never trust these headers on a server that isn't behind a proxy
    you know: there a visitor can send any value.
    """
    if header and (value := request.headers.get(header)):
        return value.split(",")[0].strip()
    if trust_proxy and (fwd := request.headers.get("x-forwarded-for")):
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def visitor_key(ip: str) -> str:
    """What per-visitor limits count by: the IPv4 address, or the /64 network of an IPv6 one. A
    home connection gets at least a /64, so counting single IPv6 addresses limits nobody."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.version == 4:
        return str(addr)
    if addr.ipv4_mapped:  # ::ffff:1.2.3.4, how an IPv4 visitor looks on a dual-stack socket
        return str(addr.ipv4_mapped)
    return str(ipaddress.ip_network((int(addr), 64), strict=False))


class CountedStream(StreamingResponse):
    """An event stream that calls `on_close` exactly once, however it ends. A `finally` in the
    generator isn't enough: it never runs if the visitor leaves before the first event."""

    def __init__(self, content, on_close: Callable[[], None], **kw):
        super().__init__(content, **kw)
        self.on_close = on_close

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.on_close()


def create_app(settings: Settings | None = None, run_fn: Callable = run_agent) -> FastAPI:
    settings = settings or Settings.from_env()
    manager = RunManager(settings, run_fn)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        manager.shutdown()  # blocks the event loop, which has nothing left to serve by now

    app = FastAPI(title="FirstPR", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.manager = manager
    app.add_middleware(BodySizeLimit)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, exc: RequestValidationError):
        # FastAPI's default echoes the rejected value, which fails (500) for a NaN: not valid JSON
        errors = [{k: err[k] for k in ("type", "loc", "msg")} for err in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/app.js")
    def app_js():
        # Checked on every visit: an old script can't draw the briefs of a newer server.
        return FileResponse(
            STATIC / "app.js",
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/status")
    def status():
        # Render sets RENDER_GIT_COMMIT: shows which version is live (the repository is public)
        return {**manager.status(), "commit": os.environ.get("RENDER_GIT_COMMIT", "")[:7]}

    @app.post("/api/runs", status_code=201)
    def create_run(req: RunRequest, request: Request):
        if settings.trust_proxy or settings.client_ip_header:
            report_ip_headers(request)
        ip = client_ip(request, settings.trust_proxy, settings.client_ip_header)
        run = manager.start(req, visitor_key(ip))
        return {"id": run.id}

    @app.get("/api/runs/{run_id}")
    def run_info(run_id: str):
        """Lets a reloaded or shared page (?run=<id>) reconnect. Runs are kept in memory for
        an hour after they finish; the id is the only key, so a link is as private as the id."""
        run = manager.get(run_id)
        if not run:
            raise HTTPException(404, "This run has expired or the server restarted.")
        end = run.finished_at or time.time()
        return {
            "id": run.id,
            "done": run.done,
            "elapsed_s": round(end - run.started_at, 1),
            "expires_in_s": (
                round(run.finished_at + KEEP_FINISHED_SECONDS - time.time())
                if run.finished_at
                else None
            ),
        }

    @app.post("/api/runs/{run_id}/cancel")
    def cancel_run(run_id: str):
        run = manager.get(run_id)
        if not run:
            raise HTTPException(404, "Run not found.")
        run.stop("visitor")
        return {"ok": True}

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request):
        run = manager.get(run_id)
        if not run:
            raise HTTPException(404, "Run not found.")
        # A visitor whose stream is refused is still there: don't stop the run as abandoned.
        run.last_seen = time.time()
        if run.streams >= MAX_STREAMS_PER_RUN:
            raise HTTPException(429, "Too many pages are watching this run.")
        if manager.streams >= MAX_STREAMS:
            raise HTTPException(503, "Too many pages are open right now. Try again in a minute.")
        last = request.headers.get("last-event-id", "")
        start = int(last) + 1 if last.isdecimal() and len(last) < 10 else 0

        async def stream():
            i = start
            while True:
                run.last_seen = time.time()
                with run.lock:
                    batch = run.events[i:]
                for ev in batch:
                    yield f"id: {i}\nevent: {ev['event']}\ndata: {json.dumps(ev['data'])}\n\n"
                    i += 1
                if run.done and i >= len(run.events):
                    yield "event: end\ndata: {}\n\n"
                    return
                if manager.closing() or await request.is_disconnected():
                    return
                await asyncio.sleep(0.3)

        def close():
            run.streams -= 1
            manager.streams -= 1

        run.streams += 1
        manager.streams += 1
        return CountedStream(
            stream(),
            close,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    import uvicorn

    app = create_app()
    if not app.state.manager.github.authenticated:
        print(
            "note: no GITHUB_TOKEN. GitHub then allows 60 requests/hour for the whole server, "
            "shared by every visitor; set one for 5,000/hour.",
            file=sys.stderr,
        )
    # What uvicorn.run() does, but keeping the Server object: its exit flag ends open event streams
    # right away. Left alone they'd hold up a redeploy or Ctrl+C for as long as a page is open.
    server = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, timeout_graceful_shutdown=SHUTDOWN_GRACE_SECONDS)
    )
    app.state.manager.closing = lambda: server.should_exit
    with contextlib.suppress(KeyboardInterrupt):
        server.run()
    if not server.started:
        sys.exit(3)  # uvicorn's own exit code for "could not start"
