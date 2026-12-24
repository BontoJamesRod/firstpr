# FirstPR — notes for Claude

FirstPR is an agentic AI portfolio project: an agent that finds beginner-friendly GitHub issues,
clones the repos, reads the real code to verify each issue, and writes a starter brief.

## Layout
- `firstpr/agent.py`: system prompt, the seven `@beta_tool` tools, `run_agent()` (Claude tool runner loop)
- `firstpr/providers.py`: second agent loop over OpenAI-compatible APIs (Gemini/Groq/OpenRouter, free
  tiers) driving the same `make_tools()` objects; `run_agent(provider=...)` dispatches to it
- `firstpr/github.py`: GitHub REST issue search (`build_query`, `GitHubClient`, `Issue`)
- `firstpr/workspace.py`: shallow clone and read-only file access, sandboxed to the clone dir
- `firstpr/mcp_server.py`: the same tools + `find_issues` prompt over MCP (`mcp` 2.x `MCPServer`)
- `firstpr/memory.py`: ~/.firstpr/memory.json of briefed/taken/rejected issues; annotates search
  results, recorded by submit_brief; off in eval mode and when FIRSTPR_MEMORY=off
- `firstpr/evals.py`: `firstpr eval build|grow|check|run|score|compare` (dataset of fixed issues, `claude -p`
  runner, scoring); `grow_dataset` tops a dataset up, `recheck_dataset` verifies stored answers
- `firstpr/sandbox.py`: Docker sandbox behind `run_command` (only offered when Docker is up; tests fake the docker CLI)
- `firstpr/setup_check.py`: compares a brief's setup commands with the clone (never runs them). When it
  can't tell, it stays silent
- `firstpr/web.py` + `firstpr/static/`: v2 web app (`firstpr web`): FastAPI, SSE events, cost and rate
  limits; calls `run_agent` with sandbox and memory off. Frontend uses `textContent` only (never innerHTML)
- `firstpr/doctor.py`: `firstpr doctor` setup checks (required ones fail, optional ones warn)
- `firstpr/cli.py`: `find` (API agent, `--dry-run`), `brief <issue-url>` (one given issue), `search` (no LLM), `mcp` (MCP server), `web`, `setup-claude` (.mcp.json)
- Both backends share `make_tools()`; never define a tool twice. MCP tools must raise MCP's
  `ToolError` (the `_mcp_errors` wrapper handles this) or the error text is hidden from the model
- `.claude/commands/find-issues.md`, `brief-issue.md`: `/find-issues <free text>` and
  `/brief-issue <url> [who you are]` slash commands for Claude Code
- One-issue mode: `run_agent(issue_url=...)` swaps `build_task` for `build_issue_task`; URLs go
  through `canonical_issue_url` (github.com issues only, rebuilt from parts) before any prompt
- `tests/`: offline tests (no network, no API key; fake GitHub with `httpx.MockTransport`)

## Gotchas found in real runs
- GitHub issue search ignores/breaks on `stars:`; filter stars after the search (`fetch_stars`)
- Unauthenticated core API = 60 requests/hour, shared by read_issue. Never spend it per-repo:
  star lookups use one GraphQL request per 50 repos with a token, else batched
  `/search/repositories?q=repo:a repo:b...` (search quota: 30/minute). Never cache a failed lookup
- The MCP server process outlives `/clear`, so don't keep per-run counters in it
- Evals: never let the agent see the fix. Eval mode pins the pre-fix commit, hides
  `search_issues`/`read_issue`, and `claude -p` runs with `--strict-mcp-config --tools ""`
- Evals: a wrong answer key looks like an agent miss. The fixing PR comes from GitHub's closing record,
  never from mentions; after changing a dataset rule, run `firstpr eval check`
- Evals: `eval run` starts `python -m firstpr mcp` per case, so don't edit `firstpr/` during a run.
  Install a frozen copy in its own venv and run from there
- Evals: before a prompt change, write down the rule for keeping it, and hold out cases. One-off wording
  changes have failed twice; giving the agent somewhere to put things worked
- `submit_brief` may send a brief back once per reason (`files_without_step`, docs, commands); `_save_held_back` saves it if the run
  ends first. A new "improve this" check should use the same path
- The live site (firstpr.onrender.com) doesn't follow `main` by itself: on 2026-12-23 it still ran 0.2.0
  from 2026-11-28. Check `commit` in its `/api/status` against `main` after a push, and never report a
  push as live before they match. If they don't, someone has to deploy it in Render
- Coding agents' worktrees sit in `.claude/worktrees/` (ignored): check `git status` before `add -A`
- Child `claude` processes must not inherit CLAUDE* env vars, and need absolute paths
- Windows MAX_PATH: clone to `~/.firstpr/workspaces` and pass `-c core.longpaths=true` to git
- Claude Code splits MCP prompt args on spaces (quotes ignored): keep prompts to one free-text arg

## Docs (keep them in sync with the code)
- `docs/architecture.md`: diagrams, tools table, guardrails. Update it when adding or changing a tool
- `docs/roadmap.md`: tick checkboxes when a feature lands
- `docs/design/`: write a design doc before each big feature (v1 sandbox design already exists)
- `docs/decisions.md`: add an entry for any non-obvious choice
- `CHANGELOG.md`: add a line under [Unreleased] for every user-visible change

## Conventions
- Python 3.10+. Run tests with `pytest -q`; keep them offline (use local `git init` repos, not real clones).
- Model: `claude-opus-5-5`, adaptive thinking, `output_config.effort`, server-side refusal fallback
  (`betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`). Don't add `budget_tokens`,
  `temperature`, or forced `tool_choice`; this model rejects them.
- Tools raise `ToolError` for expected failures so the model sees a clean error and can recover.
- Every agent-supplied path must go through `Workspace._safe_path` (blocks `../` and symlink escapes).
- Secrets come from env vars (`ANTHROPIC_API_KEY`, optional `GITHUB_TOKEN`); never commit `.env`.

## Roadmap (README has the public version)
1. **v1:** Docker sandbox tool (`run_command`) so the agent can install deps, run tests, and reproduce
   the bug. No network inside the container by default, with CPU/memory/time limits. Record whether
   each brief was "verified by running".
2. GitHub Actions CI running pytest, plus a README badge.
3. **v2:** web UI done (`firstpr web`), hosted on Render's free plan with a Groq key.
4. **v3:** done: on the hard set 90/100 find a fix file (87 under `files_to_change`), code precision 79%,
   about $0.30 a case. Next: scoring setup steps and explanations. Published numbers live in README, `docs/eval-results.md`
   and `docs/portfolio.md`: change all three together.
5. Memory: done (per-issue skip + per-repo feedback from taken/rejected marks).
