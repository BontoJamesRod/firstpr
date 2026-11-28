# FirstPR 🚀

[![tests](https://github.com/BontoJamesRod/firstpr/actions/workflows/test.yml/badge.svg)](https://github.com/BontoJamesRod/firstpr/actions/workflows/test.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![MCP server](https://img.shields.io/badge/MCP-server-purple)

**An AI agent that finds your first open-source contribution, then reads the real code to check that the issue is worth your time.**

Most "good first issue" finders just list issues. FirstPR goes further. It clones each candidate repo, reads the code the issue is about, drops issues that are vague, already fixed or too big, and writes a **starter brief** for the ones that hold up: what's broken, which files to open, how to run the project, and a hint at the approach.

```
$ firstpr find --profile "beginner, comfortable with Python, some Flask" --count 2

🔎 search: docs is:issue is:open no:assignee label:"good first issue" language:python (repos with >= 50 stars)
📥 clone: someorg/somerepo
🔍 grep: someorg/somerepo /def parse_config/
📄 read: someorg/somerepo/src/config.py
✅ brief: someorg/somerepo — Config loader ignores env var overrides
...
2 brief(s) written to briefs/20261127-101500/
```

📄 **Real examples** (unedited, every file and line number checked by hand):
- [AutonomousVehicleControlBeginnersGuide#325](docs/examples/autonomous-vehicle-325.md): ✅ **bug reproduced in the Docker sandbox**, plus a side effect the issue missed (one of 31 points silently skipped)
- [pytorch/ignite#3940](docs/examples/pytorch-ignite-3940.md): picks the one unclaimed part of an umbrella bug
- [selimfirat/pysad#1176](docs/examples/pysad-1176.md): skips already-claimed issues and follows the repo's AI policy

🌐 **Web app** (`firstpr web`), shown replaying the real pytorch/ignite brief above:

<p align="center"><img src="docs/images/web-ui.png" alt="FirstPR web app: a profile form, the agent's live log, and a brief card for pytorch/ignite#3940" width="640"></p>

📊 **Evaluation:** on 25 real issues that a merged PR later fixed, where the issue did **not** say which file to change, FirstPR saw only the issue and the pre-fix code and still named a file the real fix changed in **23/25** (92%; 96% counting the folder of newly created files). Its first-listed file was right 84% of the time. [Results and misses](docs/eval-results.md) · [method](docs/design/v3-evals.md)

📚 **Docs:** [Getting started](docs/getting-started.md) · [Architecture](docs/architecture.md) · [Roadmap](docs/roadmap.md) · [All docs](docs/README.md)

## How it works

```mermaid
flowchart LR
    U([You]) -->|profile| A[FirstPR agent]
    A <-->|plans & decides| C{{Claude}}
    A -->|search| GH[(GitHub issues)]
    A -->|clone · read · grep| R[(Repo code)]
    A -->|submit| B[Starter briefs]
```

FirstPR runs an agent loop on Claude with tool use. The model decides which tool to call next, sees the result, and keeps going until it has verified enough issues.

| Tool | What it does |
|---|---|
| `search_issues` | GitHub issue search (open, unassigned, labeled, filtered by language and stars) |
| `read_issue` | Reads the issue thread and linked PRs, so it skips work someone already claimed |
| `clone_repo` | Shallow-clones a public repo into a local workspace |
| `list_files` / `read_file` / `search_code` | Read-only code exploration, limited to the clone |
| `run_command` | Runs installs and tests inside a locked-down Docker sandbox (when Docker is running) |
| `submit_brief` | Saves a structured brief with how it was verified (Markdown and JSON) |

**Safety:** every path the agent passes in is checked so it can't leave its clone, including through `../` paths or symlinks. When Docker is running, the agent can also run the project's tests to reproduce the bug, but only inside a throwaway container with no network, no access to your files, and CPU, memory and time limits.

🌍 **Live demo: [firstpr.onrender.com](https://firstpr.onrender.com)**. It runs on a free model (Groq's free tier), so a run takes several minutes and briefs are weaker than with Claude; the first visit after a quiet spell takes about a minute to wake the server.

## Three ways to run it

- **With Claude Code (no API key):** `firstpr setup-claude`, then run `claude` in the project
  folder and type `/find-issues beginner who knows Python, 1 issue`. FirstPR is an **MCP server**, so it runs on your
  Claude subscription.
- **With a free API key:** put a free Gemini or Groq key in `.env`, then
  `firstpr find --profile "..."` runs our own agent loop on it. A Claude API key (paid) works the same way and gives the best briefs. `--dry-run` previews a run with no key.
- **In the browser:** `firstpr web`, then open http://127.0.0.1:8000. Type who you are, watch the
  agent work live, and get brief cards. Per-run and daily cost caps make it safe to host publicly;
  a `Dockerfile` and `render.yaml` make deploying it one click ([design](docs/design/v2-web-app.md#deploying)).

Full steps: [docs/getting-started.md](docs/getting-started.md).

## Quick start

```bash
git clone <this repo> && cd firstpr
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"                  # ".[web]" is enough for just the web app
export GEMINI_API_KEY=AIza...            # free key for `find`/`web` (or ANTHROPIC_API_KEY)
export GITHUB_TOKEN=ghp_...              # optional, raises the search rate limit
firstpr search docs --language python    # no LLM, checks GitHub access
firstpr find --profile "beginner, knows JavaScript and React" --language typescript
firstpr web                              # browser UI on http://127.0.0.1:8000
pytest
```

## Roadmap

- [x] **v0:** search, clone, read code, write structured briefs (CLI)
- [x] **v1:** a Docker sandbox so the agent can install the project, run its tests and reproduce the bug
- [x] **v2:** a web app with live progress and cost caps ([design](docs/design/v2-web-app.md))
- [x] **v2:** deployed with a public demo link ([firstpr.onrender.com](https://firstpr.onrender.com), free tier)
- [x] **v3:** an evaluation suite ([results](docs/eval-results.md)); growing it to 100+ issues next
- [x] Memory: skip issues you've already seen, taken or rejected
- [x] Learn from the briefs you accept or reject (per-repo feedback in search results)

Full roadmap: [docs/roadmap.md](docs/roadmap.md).

## Tech
Python · Claude API (tool runner, adaptive thinking) · OpenAI-compatible tool calling (Gemini, Groq) · MCP (Model Context Protocol) server · FastAPI + Server-Sent Events · GitHub REST API · git · pytest
