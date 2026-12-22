# Design: v2 web app (try FirstPR without installing anything)

**Status:** implemented (`firstpr/web.py`, `firstpr/static/index.html`) · **Milestone:** v2

## Problem

FirstPR only runs for people who can install Python, clone the repo and get an API key. The
people it's for (first-time contributors) are the least likely to get that far, and a recruiter
won't do it either.

## Goal

A page where a visitor types who they are, watches the agent work live, and gets brief cards,
with costs capped so a public link can't run up a bill.

## Non-goals

- Accounts, saved history, or memory across visits
- Running project code (the Docker sandbox stays off: hosting platforms don't offer Docker, and
  running strangers' requests against arbitrary repos on our server isn't worth the risk yet)
- Horizontal scaling: one process, in-memory state. Restarting it drops running jobs

## Design

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as FastAPI (firstpr web)
    participant A as run_agent (thread)
    B->>W: POST /api/runs {profile, language, count}
    W->>W: limits: runs per visitor (daily, one at a time), concurrency, daily budget
    W-->>B: 201 {id}
    W->>A: start in a worker thread (temp workspace, sandbox off, memory off)
    B->>W: GET /api/runs/{id}/events (Server-Sent Events)
    A-->>W: log lines, each brief as it's submitted
    W-->>B: event: log / brief / done / error
    A-->>W: finished (summary, usage)
    W->>W: add cost to today's spend, delete temp clones
```

- **Same agent:** the web app calls `run_agent()`. Nothing about the tools or prompt is
  duplicated. Four `run_agent` options exist for this: `max_cost_usd`, `should_stop`,
  `on_brief` and `use_memory`.
- **Streaming:** Server-Sent Events, not WebSockets. Progress only flows one way, SSE works
  through every proxy, and the browser's `EventSource` reconnects on its own after a dropped
  connection. Events carry an `id`, so a reconnect resumes where it stopped (`Last-Event-ID`)
  instead of replaying.
- **When the stream can't be reopened:** `EventSource` gives up for good on any answer but 200: a
  restarted server's 404, a proxy's 502, a refused stream. The page then asks
  `GET /api/runs/<id>`. On a 404 it says the run was lost and frees the form (what it already
  showed stays). If the run is still there it opens a new stream, which replays from the start,
  and skips the event ids it has already shown. Anything else is retried, 1 to 15 s apart, with
  *Reconnecting* as the title and a line in the log after the third failure.
- **GitHub quota:** without a token GitHub allows 60 core requests/hour for the whole server.
  All runs share one `GitHubClient` with a 10-minute issue-search cache and a shared star-count
  cache, and `firstpr web` warns at startup when no token is set.
- **Run links:** the page puts `?run=<id>` in its address when a run starts. On load it asks
  `GET /api/runs/<id>` whether the run exists and is finished, then replays its events, so a
  reload reconnects (within the 90-second abandon window for a run still going) and a copied
  link shows the results to anyone who has it. The random id is the only key, and the page
  sends `Referrer-Policy: no-referrer`, so the id doesn't leak to the GitHub links in a brief.
- **State:** a dict of runs in memory. Each run keeps its event list, so a page refresh can
  replay it. Finished runs are kept for an hour, then dropped (checked on every read and by the
  health check, not only when a new run starts).
- **How a run ended:** the `done` event says why a run was stopped (`stopped`: `visitor`,
  `abandoned`, `time`, `shutdown` or null) and whether it was for one issue (`issue`). A reloaded
  or shared page only has the events to go by, and "No issue held up" is wrong for those runs.
- **Shutdown:** on SIGTERM or Ctrl+C, `serve()` ends the open event streams at once (they would
  otherwise hold the process up for as long as a page is open), stops every run and deletes its
  clones. A run busy in a long call gets 3 s, other open connections 5 s, so the process is gone
  within the 10 s `docker stop` allows.

## Cost and abuse controls

All configurable by environment variable; defaults are for a small public demo.

| Control | Default | Variable |
|---|---|---|
| Cost cap per run (the loop stops after the turn that crosses it) | $0.75 | `FIRSTPR_WEB_MAX_COST_USD` |
| Total spend per day (UTC); new runs get 503 once reached | $10 | `FIRSTPR_WEB_DAILY_BUDGET_USD` |
| Runs per visitor per day | 3 | `FIRSTPR_WEB_RUNS_PER_IP` |
| Runs at the same time per visitor; more get 429 and don't count as one of the day's runs | 1 | fixed |
| Runs at the same time; more get 503 "busy" | 2 | `FIRSTPR_WEB_MAX_CONCURRENT` |
| Minutes a run may take before it's stopped (Groq's free tier needs 10-20) | 40 | `FIRSTPR_WEB_MAX_MINUTES` (above 0) |
| Failed runs given back to a visitor per day | 3 | fixed |
| Open event streams per run / in total; more get 429 / 503 | 10 / 100 | fixed |
| Briefs per run | 1–3 | fixed |
| Effort | `medium` | `FIRSTPR_WEB_EFFORT` |
| Turn cap | 30 | fixed |
| A run with no open event stream for 90 s (tab closed) is stopped | 90 s | fixed |
| Trust `X-Forwarded-For` for the visitor IP (only behind a proxy you control) | off | `FIRSTPR_WEB_TRUST_PROXY=1` |
| A header the host overwrites with the visitor IP (e.g. `cf-connecting-ip`); wins over `X-Forwarded-For` | none | `FIRSTPR_WEB_CLIENT_IP_HEADER` |

A **visitor** is an IPv4 address or an IPv6 /64 network: a home connection gets at least a /64, so
counting single IPv6 addresses would limit nobody. People behind one shared address (a school,
an office) count as one visitor.

**Time limit.** Rate-limited free tiers can stretch a run to hours while it holds one of two
slots. The limit is part of `should_stop`, which the agent asks after every step and while it
waits for a provider, so a run ends within a step of the limit, not exactly on it.

**Refunds.** A run that failed on the server's side (bad API key, provider down, disk full) before
it wrote a brief isn't counted against the visitor. Runs that were stopped, reached a limit or
simply found nothing are. The cap of 3 a day keeps a failing server from being used for
unlimited retries.

**Event streams.** Each one polls its run three times a second. In a test on about a tenth of a
CPU core, 200 open streams made `/api/status` (the health check) take half a second and 800 took
4 s. A refused page still counts as watching its run and keeps retrying.

**Checking the visitor IP on a new host.** Per-visitor limits are only as good as the IP they key
on. A proxy that *appends* to a visitor-supplied `X-Forwarded-For` leaves the first entry
spoofable; a proxy that *sets* it makes the first entry trustworthy (Render's staff have said
Render sets it). On the first run after a start, the server prints which IP headers arrived,
e.g. `client IP headers on this host: x-forwarded-for (2 entries), cf-connecting-ip`; names and
counts only, never addresses. If a header like `cf-connecting-ip` is there, prefer it with
`FIRSTPR_WEB_CLIENT_IP_HEADER`.

The daily budget counts runs still in progress at their cost cap, so a burst of parallel runs
can't overshoot it. A run that crashes counts what it spent before failing (`run_agent` attaches
its usage to the exception), or its full cap when that's unknown.

FirstPR keeps the visitor IP in memory only and never logs it. Uvicorn's access log does print
the connecting address (your proxy's, behind one) and request paths, which contain run IDs.
Profiles are capped at 500 characters.

## Security

- The frontend renders everything with `textContent` (never `innerHTML`): issue titles, repo
  text and model output come from strangers and could contain HTML
- Responses send `Content-Security-Policy: default-src 'self'` plus `X-Content-Type-Options`. The
  policy also forbids framing the page (`frame-ancestors 'none'`), changing its base URL and
  sending its form elsewhere
- When a run fails, the visitor sees a plain message. The provider's own text can name the
  server's account or organization, so it only goes to the server log
- A rejected request's 422 names the field and the problem but doesn't echo the value back
- Run IDs are random (`secrets.token_urlsafe`), so one visitor can't read another's run
- Each run clones into its own temp folder, deleted when the run ends or the server shuts down

## Deploying

The repo ships a `Dockerfile` (Python 3.12 slim + git, non-root user, `.[web]` only) and a
`render.yaml` blueprint.

**Render (free tier, with a free Gemini key):**
1. Render dashboard → **New +** → **Blueprint** → pick this repo. Render reads `render.yaml` and
   builds the Dockerfile.
2. It asks for the secret values. Fill in `GEMINI_API_KEY` (free, from
   https://aistudio.google.com/apikey) and leave `ANTHROPIC_API_KEY` empty; or the reverse to run
   on Claude. `GITHUB_TOKEN` is optional but strongly recommended, because without it every
   visitor shares GitHub's 60 requests/hour. Secrets stay in Render's dashboard, never in git.
3. **Apply**. The first build takes a few minutes; the URL is shown at the top of the service.

The blueprint turns on `FIRSTPR_WEB_TRUST_PROXY` (Render's proxy sets `X-Forwarded-For`) and sets
a $5 daily budget (Claude only; Gemini free-tier runs cost $0, so there the per-visitor and
concurrency limits plus Google's own free-tier limits are what cap usage). Health check:
`/api/status`, which also reports the provider.

**Anywhere with Docker:** `docker build -t firstpr .` then
`docker run -p 8000:8000 -e GEMINI_API_KEY=... firstpr`.

**Without Docker:** `pip install ".[web]"` and run `firstpr web --host 0.0.0.0 --port $PORT`.

Free tiers sleep when idle, so the first visit after a while takes ~30 s to wake up. In-memory
state is lost on each sleep or redeploy, which is fine for a demo.

## Later

- "Bring your own API key" mode, so heavy users don't share the demo's budget
- Persist briefs so a run has a shareable link
