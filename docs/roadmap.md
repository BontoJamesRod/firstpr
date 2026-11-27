# Roadmap

Each milestone ends in something that works and can go on a resume. Tick the boxes as you go.

```mermaid
flowchart LR
    v0["v0 ✅<br/>CLI agent<br/>reads code"] --> v1["v1<br/>Docker sandbox<br/>runs tests"]
    v1 --> ci["CI<br/>tests on every push"]
    ci --> v2["v2<br/>Web app<br/>public demo"]
    v2 --> v3["v3<br/>Eval suite<br/>real numbers"]
    v3 --> mem["Memory<br/>learns from you"]
```

## v0: CLI agent that reads code ✅
- [x] GitHub issue search tool
- [x] Shallow clone and read-only exploration tools, sandboxed to the clone
- [x] Structured briefs (Markdown + JSON)
- [x] Offline test suite
- [x] MCP server (`firstpr mcp`), so Claude Code can run the agent with no API key
- [x] **First real run.** Example brief saved in `docs/examples/` and checked by hand
- [ ] Terminal GIF of a run in the README
- [ ] `read_issue` tool: read an issue's comments, so the agent can tell whether someone has
      already claimed the work (the first real run couldn't)

## v1: verify by running
Design: [design/v1-docker-sandbox.md](design/v1-docker-sandbox.md)
- [ ] `run_command` tool that runs inside a Docker container
- [ ] No network by default; CPU, memory and time limits
- [ ] Dependency install step (network allowed only for that step)
- [ ] `verified` field on `Brief`: `ran_tests`, `reproduced`, or `read_only`
- [ ] Tests for the sandbox (skipped when Docker isn't installed)

**Done when:** a run produces at least one brief marked `reproduced`.

## CI: GitHub Actions
- [ ] `.github/workflows/test.yml` runs `pytest` on Ubuntu and Windows, Python 3.10 and 3.12
- [ ] Badge in the README
- [ ] `ruff` linting

## Quality-of-life
- [x] Load `.env` automatically (`python-dotenv`)
- [ ] `--dry-run` that shows the search queries without spending API tokens
- [x] Print token usage and estimated cost at the end of each run
- [ ] Prompt caching on the system prompt and tools, for cheaper long runs

## v2: web app
- [ ] FastAPI backend that runs the agent and streams progress lines (Server-Sent Events)
- [ ] Simple frontend: a profile form, a live log, brief cards
- [ ] Deployed with a public link (Render, Fly.io or Railway)
- [ ] Rate limit and a cost cap per visitor

**Done when:** a stranger can open the link and get a brief without installing anything.

## v3: evaluation suite
- [ ] Dataset of 100+ real issues, including some already closed by a merged PR (known answers)
- [ ] Metrics: verification rate, **file-hit rate** (did the brief name the files the real PR
      changed?), cost per brief, time per brief
- [ ] `firstpr eval` command and a results table in the README

**Done when:** the README shows real numbers, e.g. "names the right file in 72% of issues".

## Memory
- [ ] Remember repos and issues already briefed, and skip them
- [ ] `firstpr feedback <brief> --good/--bad`, so future runs rank by your feedback
