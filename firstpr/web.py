"""v2 web app: run the agent from a browser and stream its progress (Server-Sent Events).

Design and cost controls: docs/design/v2-web-app.md. Start with `firstpr web`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from .agent import PRICE_PER_MTOK, Brief, Usage, canonical_issue_url, run_agent
from .github import GitHubClient

log = logging.getLogger("firstpr.web")
STATIC = Path(__file__).parent / "static"
KEEP_FINISHED_SECONDS = 3600
GITHUB_CACHE_SECONDS = 600
# A run nobody is watching is stopped after this long, so a closed tab doesn't keep spending.
ABANDON_SECONDS = 90
MAX_ITERATIONS = 30
MAX_BODY_BYTES = 16 * 1024  # a run request is a few hundred bytes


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
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    max_cost_usd: float = 0.75
    daily_budget_usd: float = 10.0
    runs_per_ip: int = 3
    max_concurrent: int = 2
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

        return cls(
            provider=default_provider(),
            model=os.environ.get("FIRSTPR_MODEL") or None,
            max_cost_usd=_env_float("FIRSTPR_WEB_MAX_COST_USD", cls.max_cost_usd),
            daily_budget_usd=_env_float("FIRSTPR_WEB_DAILY_BUDGET_USD", cls.daily_budget_usd),
            runs_per_ip=int(_env_float("FIRSTPR_WEB_RUNS_PER_IP", cls.runs_per_ip)),
            max_concurrent=int(_env_float("FIRSTPR_WEB_MAX_CONCURRENT", cls.max_concurrent)),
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
    events: list[dict] = field(default_factory=list)
    done: bool = False
    finished_at: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_seen: float = field(default_factory=time.time)  # last time an event stream was open
    started_at: float = field(default_factory=time.time)

    def should_stop(self) -> bool:
        if not self.cancel.is_set() and time.time() - self.last_seen > ABANDON_SECONDS:
            self.cancel.set()
            self.emit("log", "⏹ nobody is watching this run any more, so it was stopped")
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
        self._active = 0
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
            self._day, self._spent, self._per_ip = today, 0.0, {}

    def _prune(self) -> None:
        cutoff = time.time() - KEEP_FINISHED_SECONDS
        for rid in [r.id for r in self.runs.values() if r.finished_at and r.finished_at < cutoff]:
            del self.runs[rid]

    def start(self, req: RunRequest, ip: str) -> Run:
        s = self.settings
        with self._lock:
            self._roll_day()
            self._prune()
            if self._per_ip.get(ip, 0) >= s.runs_per_ip:
                raise HTTPException(429, f"Daily limit reached ({s.runs_per_ip} runs per visitor).")
            # Runs in progress count at their cap, so parallel runs can't overshoot the budget.
            committed = self._spent + self._active * s.max_cost_usd
            if committed + s.max_cost_usd > s.daily_budget_usd:
                raise HTTPException(503, "Today's demo budget is used up. Try again tomorrow.")
            if self._active >= s.max_concurrent:
                raise HTTPException(503, "The agent is busy with other visitors. Try in a minute.")
            self._per_ip[ip] = self._per_ip.get(ip, 0) + 1
            self._active += 1
            run = Run(id=secrets.token_urlsafe(16))
            self.runs[run.id] = run
        threading.Thread(target=self._work, args=(run, req), daemon=True).start()
        return run

    def _work(self, run: Run, req: RunRequest) -> None:
        workspace = tempfile.mkdtemp(prefix="firstpr-web-")
        usage = Usage()
        try:
            briefs, summary, usage = self.run_fn(
                profile=req.profile,
                count=req.count,
                language=req.language,
                workspace_dir=workspace,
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
            run.emit(
                "done",
                {
                    "summary": summary,
                    "briefs": len(briefs),
                    "cost_usd": round(usage.cost_usd, 4),
                    "turns": usage.turns,
                    "duration_s": round(time.time() - run.started_at, 1),
                },
            )
        except Exception as e:  # report, don't crash the server; details stay in the server log
            log.exception("run failed")
            run.emit("error", _public_error(e))
            # run_agent attaches what it spent before failing. If that's missing, assume the
            # worst so failing runs can't overshoot the daily budget.
            usage = getattr(e, "firstpr_usage", None)
            if not isinstance(usage, Usage):
                usage = Usage()
                if self.settings.provider == "anthropic":  # free-tier providers cost nothing
                    usage.input_tokens = int(self.settings.max_cost_usd / PRICE_PER_MTOK[0] * 1e6)
        finally:
            shutil.rmtree(workspace, ignore_errors=True)
            with self._lock:
                self._spent += usage.cost_usd
                self._active -= 1
            run.done, run.finished_at = True, time.time()

    def status(self) -> dict:
        with self._lock:
            self._roll_day()
            return {
                "active_runs": self._active,
                "max_concurrent": self.settings.max_concurrent,
                "budget_left_usd": round(max(self.settings.daily_budget_usd - self._spent, 0), 2),
                "max_cost_per_run_usd": self.settings.max_cost_usd,
                "provider": self.settings.provider,
            }


def brief_json(b: Brief) -> dict:
    return {**asdict(b), "markdown": b.to_markdown()}


def _public_error(e: Exception) -> str:
    name = type(e).__name__
    kind = getattr(e, "kind", None)  # ProviderError (free-tier providers)
    if kind is not None:
        detail = getattr(e, "detail", "")
        if kind in ("auth", "config"):
            return "The server's AI API key is missing or invalid."
        if kind == "network":
            return "The AI service couldn't be reached. Please try again in a minute."
        if kind == "rate_limit":
            return (
                "The AI service's free tier is rate-limiting this demo. Please try again in a "
                "minute (or tomorrow, if today's free quota is used up)."
            )
        return f"The AI service returned an error: {detail}" if detail else str(e)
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


def create_app(settings: Settings | None = None, run_fn: Callable = run_agent) -> FastAPI:
    settings = settings or Settings.from_env()
    manager = RunManager(settings, run_fn)
    app = FastAPI(title="FirstPR", docs_url=None, redoc_url=None)
    app.state.manager = manager
    app.add_middleware(BodySizeLimit)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/app.js")
    def app_js():
        return FileResponse(STATIC / "app.js", media_type="text/javascript")

    @app.get("/api/status")
    def status():
        return manager.status()

    @app.post("/api/runs", status_code=201)
    def create_run(req: RunRequest, request: Request):
        if settings.trust_proxy or settings.client_ip_header:
            report_ip_headers(request)
        run = manager.start(
            req, client_ip(request, settings.trust_proxy, settings.client_ip_header)
        )
        return {"id": run.id}

    @app.get("/api/runs/{run_id}")
    def run_info(run_id: str):
        """Lets a reloaded or shared page (?run=<id>) reconnect. Runs are kept in memory for
        an hour after they finish; the id is the only key, so a link is as private as the id."""
        run = manager.runs.get(run_id)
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
        run = manager.runs.get(run_id)
        if not run:
            raise HTTPException(404, "Run not found.")
        run.cancel.set()
        return {"ok": True}

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request):
        run = manager.runs.get(run_id)
        if not run:
            raise HTTPException(404, "Run not found.")
        last = request.headers.get("last-event-id", "")
        start = int(last) + 1 if last.isdigit() else 0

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
                if await request.is_disconnected():
                    return
                await asyncio.sleep(0.3)

        return StreamingResponse(
            stream(),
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
    uvicorn.run(app, host=host, port=port)
