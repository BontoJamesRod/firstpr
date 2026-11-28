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
    W->>W: limits: per-IP daily runs, concurrency, daily budget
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
  through every proxy, and the browser's `EventSource` reconnects on its own. Events carry an
  `id`, so a reconnect resumes where it stopped (`Last-Event-ID`) instead of replaying.
- **GitHub quota:** without a token GitHub allows 60 core requests/hour for the whole server.
  All runs share one `GitHubClient` with a 10-minute issue-search cache and a shared star-count
  cache, and `firstpr web` warns at startup when no token is set.
- **State:** a dict of runs in memory. Each run keeps its event list, so a page refresh can
  replay it. Finished runs are kept for an hour, then dropped.

## Cost and abuse controls

All configurable by environment variable; defaults are for a small public demo.

| Control | Default | Variable |
|---|---|---|
| Cost cap per run (the loop stops after the turn that crosses it) | $0.75 | `FIRSTPR_WEB_MAX_COST_USD` |
| Total spend per day (UTC); new runs get 503 once reached | $10 | `FIRSTPR_WEB_DAILY_BUDGET_USD` |
| Runs per visitor IP per day | 3 | `FIRSTPR_WEB_RUNS_PER_IP` |
| Runs at the same time; more get 503 "busy" | 2 | `FIRSTPR_WEB_MAX_CONCURRENT` |
| Briefs per run | 1–3 | fixed |
| Effort | `medium` | `FIRSTPR_WEB_EFFORT` |
| Turn cap | 30 | fixed |
| A run with no open event stream for 90 s (tab closed) is stopped | 90 s | fixed |
| Trust `X-Forwarded-For` for the visitor IP (only behind a proxy you control) | off | `FIRSTPR_WEB_TRUST_PROXY=1` |

The daily budget counts runs still in progress at their cost cap, so a burst of parallel runs
can't overshoot it. A run that crashes counts what it spent before failing (`run_agent` attaches
its usage to the exception), or its full cap when that's unknown.

The visitor IP and run IDs are never logged to disk. Profiles are capped at 500 characters.

## Security

- The frontend renders everything with `textContent` (never `innerHTML`): issue titles, repo
  text and model output come from strangers and could contain HTML
- Responses send `Content-Security-Policy: default-src 'self'` plus `X-Content-Type-Options`
- Run IDs are random (`secrets.token_urlsafe`), so one visitor can't read another's run
- Each run clones into its own temp folder, deleted when the run ends

## Deploying

The repo ships a `Dockerfile` (Python 3.12 slim + git, non-root user, `.[web]` only) and a
`render.yaml` blueprint.

**Render (free tier):** New + → Blueprint → pick the repo. Render reads `render.yaml`, builds the
Dockerfile, and asks for `ANTHROPIC_API_KEY` (and optionally `GITHUB_TOKEN`), which stay in its
dashboard, never in git. The blueprint turns on `FIRSTPR_WEB_TRUST_PROXY` (Render's proxy sets
`X-Forwarded-For`) and sets a $5 daily budget. Health check: `/api/status`.

**Anywhere with Docker:** `docker build -t firstpr .` then
`docker run -p 8000:8000 -e ANTHROPIC_API_KEY=... firstpr`.

**Without Docker:** `pip install ".[web]"` and run `firstpr web --host 0.0.0.0 --port $PORT`.

Free tiers sleep when idle, so the first visit after a while takes ~30 s to wake up. In-memory
state is lost on each sleep or redeploy, which is fine for a demo.

## Later

- "Bring your own API key" mode, so heavy users don't share the demo's budget
- Persist briefs so a run has a shareable link
