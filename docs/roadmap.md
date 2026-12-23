# Roadmap

Each milestone ends in something that works and can go on a resume. Tick the boxes as you go.

```mermaid
flowchart LR
    v0["v0 ✅<br/>CLI agent<br/>reads code"] --> v1["v1<br/>Docker sandbox<br/>runs tests"]
    v1 --> ci["CI ✅<br/>tests on every push"]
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
- [x] `read_issue` tool: reads comments and linked PRs, so the agent skips claimed work

## v1: verify by running
Design: [design/v1-docker-sandbox.md](design/v1-docker-sandbox.md)
- [x] `run_command` tool that runs inside a Docker container
- [x] No network by default; CPU, memory and time limits
- [x] Dependency install step (network allowed only for that step)
- [x] `verification` + `evidence` fields on `Brief`: `ran_tests`, `reproduced`, or `read_only`
- [x] Tests for the sandbox (skipped when Docker isn't installed)

**Done when:** a run produces at least one brief marked `reproduced`.

## CI: GitHub Actions
- [x] `.github/workflows/test.yml` runs `pytest` on Ubuntu and Windows, Python 3.10 and 3.13
- [x] Badge in the README
- [x] `ruff` lint + format check (CI job)

## Quality-of-life
- [x] Load `.env` automatically (`python-dotenv`)
- [x] `--dry-run` that shows the task and previews matching issues without spending API tokens
- [x] Print token usage and estimated cost at the end of each run
- [x] Prompt caching on the system prompt, tools and conversation, for cheaper long runs
- [x] `firstpr doctor`: checks the setup and says how to fix gaps
- [x] Brief an issue you already picked (`firstpr brief <url>`, web *Issue* field, `/brief-issue`)

## v2: web app
Design: [design/v2-web-app.md](design/v2-web-app.md)
- [x] FastAPI backend that runs the agent and streams progress lines (Server-Sent Events)
- [x] Simple frontend: a profile form, a live log, brief cards (light and dark, works on phones)
- [x] Deploy config: `Dockerfile` + Render blueprint (`render.yaml`)
- [x] Deployed with a public link: https://firstpr.onrender.com (Render free plan, Groq free-tier model)
- [x] Rate limit and a cost cap per visitor, plus a daily budget and a concurrency limit

**Done when:** a stranger can open the link and get a brief without installing anything.

## v3: evaluation suite
- [x] `firstpr eval build`: closed issues + the merged PR that fixed them ([design](design/v3-evals.md))
- [x] `firstpr eval run`: agent briefs each issue on the pre-fix commit via Claude Code, with
      issue search and threads hidden so it can't look the answer up
- [x] Metrics: **file-hit rate** with a 95% interval, top-1, recall, precision, time, cost
- [x] Hard set of issues that don't name the file (`--hard`); folder credit for created files
- [x] A/B: `CODE_SEARCH_TIPS` vs baseline on the hard set ([results](eval-results.md)); a "1-3 files" precision variant was also tried and not kept
- [x] Grow the dataset to 100 issues (`firstpr eval grow`), every answer verified (`firstpr eval check`)
- [x] Results on all 100 in the README ([docs/eval-results.md](eval-results.md)): 90%, 95% CI 83–94%
- [x] Raise precision, 63% → 79%: separate files to change from files to read ([design](design/files-to-change.md))
- [ ] Score briefs on more than the files: are the setup steps and the explanation right?

**Done when:** the README shows real numbers, e.g. "names the right file in 72% of issues".

## Memory
- [x] Remember issues already briefed, taken or rejected, and skip them ([design](design/memory.md))
- [x] `firstpr memory mark <issue> taken|rejected`
- [x] Learn from feedback: search results note your past taken/rejected issues per repo, and the
      agent favors familiar repos and avoids rejected ones
