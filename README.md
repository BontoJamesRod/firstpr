<div align="center">

# FirstPR

**An AI agent that finds your first open-source contribution, then reads the real code to check the issue is worth your time.**

[**Live demo**](https://firstpr.onrender.com) · [Getting started](docs/getting-started.md) · [Eval results](docs/eval-results.md) · [Architecture](docs/architecture.md)

[![tests](https://github.com/BontoJamesRod/firstpr/actions/workflows/test.yml/badge.svg)](https://github.com/BontoJamesRod/firstpr/actions/workflows/test.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![MCP server](https://img.shields.io/badge/MCP-server-6f42c1)
![Runs free](https://img.shields.io/badge/runs%20on-free%20models-3b6a51)
[![MIT license](https://img.shields.io/badge/license-MIT-57554f)](LICENSE)

<img src="docs/images/web-ui.jpg" alt="FirstPR web app: a serif headline, a short intro, a profile box with language and brief-count options, and example profiles" width="820">

</div>

## Why

"Good first issue" labels go stale. Often the issue is vague, already claimed, or quietly fixed by a pull request nobody linked. Most finders just list issues; FirstPR **checks them**. It reads the thread, clones the repo, opens the code the issue is about, and only then writes a **starter brief**: what's broken, which files to change and which to read first, how to run the project, and where to start.

<div align="center">
<img src="docs/images/web-brief.jpg" alt="A FirstPR brief card for AutonomousVehicleControlBeginnersGuide#325: title, difficulty 'Trivial', a 'Bug reproduced in a sandbox' tag, then why it fits you and what's going on, with code references" width="820">
<br><sub>A real brief (<a href="docs/examples/autonomous-vehicle-325.md">full text</a>): the agent reproduced the bug in a Docker sandbox and found a side effect the issue missed.</sub>
</div>

## What makes it different

| | |
|---|---|
| **Verified, not listed** | The agent reads the code before writing a brief, and `submit_brief` rejects any cited file that doesn't exist in the clone. |
| **Catches stale issues in code** | Skips claimed work, and refuses a brief for an issue whose fix was already merged, unless the brief names that PR and says what's left. |
| **Can run the code** | With Docker running, it installs the project and reproduces the bug in a locked-down container: no network, no access to your files, CPU, memory and time limits. |
| **Measured** | An eval suite on real fixed issues, scored against the merged fix. See below. |
| **Runs for free** | Use it inside Claude Code on a subscription (no API key), or on a free Gemini or Groq key. |

## Results

On **100 real issues** from 78 projects in six languages, each later fixed by a merged PR and none **giving away which file to change**, FirstPR saw only the issue and the pre-fix code:

| Metric | Result |
|---|---|
| Found a file the real fix changed | **90%** (95% CI 83–94%) |
| Told you to change it (the rest: under "read first") | **87%** |
| First-listed file was right | **82%** |
| Files to change that the fix did change (code files) | **79%**, up from 63% |
| Median time per issue | 48 s |

Briefs used to mix files to change with files worth reading; splitting them took the briefs with no unneeded code file from 39 to 74 of 100 ([how it was tested](docs/design/files-to-change.md)). An earlier 25-issue result was withdrawn after a review found flaws in that set; every answer in this one comes from GitHub's own record of the fix.

These results are with Claude. The live demo runs a smaller free model, which hasn't been scored.

The fix is hidden from the agent (no issue thread, no search, clone pinned to the pre-fix commit). [Full results and every miss](docs/eval-results.md) · [method](docs/design/v3-evals.md)

## How it works

```mermaid
flowchart LR
    U([You]) -->|"who you are"| A[FirstPR agent]
    A <-->|"plans each step"| M{{"LLM: Claude, Gemini or Groq"}}
    A -->|search · read thread| GH[(GitHub)]
    A -->|clone · read · grep| R[(Repo code)]
    A -.->|install · test| S[[Docker sandbox]]
    A -->|checked brief| B[Starter brief]
```

The model decides which tool to call next, sees the result, and keeps going until it has verified enough issues. Both agent loops (Claude's tool runner and an OpenAI-compatible loop for free models) drive the **same** tools.

<details>
<summary><b>The tools</b></summary>

| Tool | What it does |
|---|---|
| `search_issues` | GitHub issue search: open, unassigned, labeled, filtered by language and stars |
| `read_issue` | The full thread and linked PRs, so it skips claimed or already-fixed work |
| `clone_repo` | Shallow clone into a local workspace |
| `list_files` · `read_file` · `search_code` | Read-only exploration, confined to the clone (`../` and symlink escapes blocked) |
| `run_command` | Installs and tests inside the Docker sandbox (only offered when Docker is running) |
| `submit_brief` | Saves a structured brief, after checking paths, the issue URL, and merged fixes |

</details>

## Run it

| Way | Cost | Start |
|---|---|---|
| **In your browser** | free | Open [firstpr.onrender.com](https://firstpr.onrender.com) |
| **Inside Claude Code** (MCP server) | your Claude subscription | `firstpr setup-claude`, run `claude`, type `/find-issues beginner who knows Python` |
| **CLI** | free with a Gemini or Groq key | `firstpr find --profile "beginner, knows Python"` |
| **Your own web app** | same as CLI | `firstpr web`, then open http://127.0.0.1:8000 |

**Already found an issue?** Get a brief for that one instead of a search: paste its URL into the
web page's *Issue* field, run `firstpr brief https://github.com/owner/repo/issues/123`, or type
`/brief-issue <url> <who you are>` in Claude Code. It reads the thread first, and if the work is
taken or already fixed it says so (and what to do instead) rather than writing a brief.

```bash
git clone https://github.com/BontoJamesRod/firstpr.git && cd firstpr
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
echo "GROQ_API_KEY=your-free-key" >> .env             # or GEMINI_API_KEY / ANTHROPIC_API_KEY
firstpr doctor                                        # checks the setup, says how to fix gaps
firstpr find --profile "student, comfortable with Python" --count 1
```

The live demo runs on Groq's free tier: a run takes several minutes, and the first visit after a quiet spell takes about a minute to wake the server. Full setup, including Windows and Docker: [docs/getting-started.md](docs/getting-started.md).

## Project

```
firstpr/
├── agent.py        tools, system prompt, Claude agent loop, brief checks
├── providers.py    OpenAI-compatible loop for free models (Gemini, Groq, OpenRouter)
├── mcp_server.py   the same tools over MCP, for Claude Code
├── sandbox.py      Docker sandbox behind run_command
├── evals.py        eval dataset builder, runner and scorer
├── memory.py       remembers briefed, taken and rejected issues
├── web.py          FastAPI web app with live progress (SSE)
└── static/         the web page (no framework, no innerHTML)
```

Nearly 600 offline tests run on Ubuntu and Windows in CI. Design decisions are written down in [docs/decisions.md](docs/decisions.md); the [roadmap](docs/roadmap.md) tracks what's next.

**Built with** Python · Claude API (tool runner, adaptive thinking) · OpenAI-compatible tool calling · Model Context Protocol · FastAPI + Server-Sent Events · Docker · GitHub REST API

## License

[MIT](LICENSE) © BontoJamesRod. Contributions welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
