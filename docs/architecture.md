# Architecture

## The big picture

FirstPR is an **agent**, not a script. The code doesn't decide which repo to open or which file
to read; Claude does. The code supplies **tools** and **guardrails**, and the model plans,
acts, looks at the result, and decides what to do next.

```mermaid
flowchart LR
    U([You]) -->|"--profile 'beginner, Python'"| CLI[cli.py]
    CLI --> A[agent.py<br/>run_agent]
    A <-->|messages + tool calls| C{{Claude<br/>claude-opus-5-5}}
    A --> T[Tools]
    T -->|search_issues · read_issue| GH[(GitHub<br/>REST API)]
    T -->|clone_repo| G[git clone<br/>--depth 1]
    G --> WS[(~/.firstpr/workspaces<br/>local clones)]
    T -->|list_files · read_file · search_code| WS
    T -->|submit_brief| B[(briefs/<br/>.md + .json)]
    B --> U
```

## Three brains, one toolbox

The tools (seven, plus `run_command` when Docker is running) are defined **once** (`make_tools()` in `agent.py`) and driven three ways:

```mermaid
flowchart TB
    subgraph tools["make_tools(): one definition"]
        T1[search_issues] & T7[read_issue] & T2[clone_repo] & T3[list_files] & T4[read_file] & T5[search_code] & T6[submit_brief]
    end
    subgraph A["Backend A: MCP (free with a Claude subscription)"]
        CC[Claude Code] <-->|MCP over stdio| M[mcp_server.py<br/>firstpr mcp]
    end
    subgraph B["Backend B: Claude API (pay per token)"]
        R[agent.py run_agent<br/>SDK tool runner] <-->|HTTPS| API[Claude API]
    end
    subgraph C["Backend C: free models (Gemini, Groq, OpenRouter)"]
        P[providers.py run_loop<br/>OpenAI-compatible] <-->|HTTPS| FREE[chat/completions]
    end
    M --> tools
    R --> tools
    P --> tools
```

- **Backend A:** `mcp_server.py` registers each tool's original Python function with
  `MCPServer.add_tool`, so the schema comes from the same type hints and docstring. A small
  wrapper converts our `ToolError` into MCP's `ToolError`; MCP forwards the message of its own
  error type only, and anything else reaches the model as a bare "Error executing tool". The
  system prompt is exposed as the MCP prompt `find_issues` and as the server's instructions;
  `brief_issue` starts a run for one given issue ([design](design/brief-one-issue.md)).
  Briefs are written to disk the moment they're submitted.
- **Backend B:** the SDK tool runner drives the loop described below.
- **Backend C:** `providers.py` runs the same loop over any OpenAI-compatible API, so free-tier
  keys work (`run_agent(provider="groq")`). Each `@beta_tool`'s name, docstring and JSON schema
  map directly onto an OpenAI function. Free tiers are small, so a `ContextBudget` keeps every
  request under the provider's token limit by replacing older tool results with a short note;
  429s are retried with `Retry-After`; the model is picked from the provider's live model list.
  See [decision 013](decisions.md).

## The agent loop (backend B)

This is what happens on every run. The loop is driven by the Anthropic SDK's **tool runner**
(`client.beta.messages.tool_runner`). Each turn, Claude either asks for one or more tool calls
or gives its final answer.

```mermaid
sequenceDiagram
    participant You
    participant Agent as agent.py
    participant Claude
    participant Tools
    You->>Agent: profile + count
    Agent->>Claude: system prompt + task + tool definitions
    loop until Claude stops calling tools (max 40 turns)
        Claude->>Agent: tool_use (e.g. search_issues)
        Agent->>Tools: run the Python function
        Tools-->>Agent: result text (or ToolError)
        Agent->>Claude: tool_result
    end
    Claude->>Agent: final summary (text)
    Agent->>You: briefs/*.md + summary
```

What a typical run looks like as decisions:

```mermaid
flowchart TD
    S[Search issues] --> P{Promising<br/>candidates?}
    P -- no --> R[Refine query:<br/>other keywords / labels] --> S
    P -- yes --> RI{read_issue:<br/>claimed or fixed?}
    RI -- yes --> D
    RI -- no --> CL[clone_repo]
    CL --> E[Explore: README, CONTRIBUTING,<br/>grep for the code the issue mentions]
    E --> V{Issue holds up?}
    V -- "vague / already fixed /<br/>too big / poor fit" --> D[Drop it, note why] --> N
    V -- yes --> SB[submit_brief]
    SB --> N{Enough briefs?}
    N -- no --> P
    N -- yes --> F[Final summary]
```

## Modules

| File | Responsibility | Talks to |
|---|---|---|
| `firstpr/cli.py` | Parses arguments, calls `run_agent`, writes the brief files | `agent`, `github` |
| `firstpr/doctor.py` | `firstpr doctor`: checks Python, git, clone folder, Docker, AI key, Claude Code, GitHub | the rest, read-only |
| `firstpr/web.py` | v2 web app: starts runs in threads, streams events over SSE, enforces cost and rate limits | `agent`, browsers |
| `firstpr/static/` | The web page (`index.html`) and its script (`app.js`) | `web` |
| `firstpr/agent.py` | System prompt, the tools, the `Brief` data model, `run_agent()` | Claude API, `github`, `workspace`, `sandbox` |
| `firstpr/providers.py` | The OpenAI-compatible loop for free models: provider and model choice, retries, context budget | Gemini / Groq / OpenRouter APIs |
| `firstpr/evals.py` | Builds the eval dataset from fixed issues, runs it through `claude -p`, scores briefs | GitHub, Claude Code CLI |
| `firstpr/mcp_server.py` | Serves the same tools and prompt over MCP; writes briefs as they arrive | `agent`, MCP clients |
| `firstpr/memory.py` | Remembers briefed / taken / rejected issues; marks them in search results | `~/.firstpr/memory.json` |
| `firstpr/sandbox.py` | Per-repo Docker containers: start, run with timeout, network on/off, cleanup | `docker` CLI |
| `firstpr/github.py` | Builds search queries and calls GitHub's issue search | GitHub REST API |
| `firstpr/workspace.py` | Clones repos; read-only `list` / `read` / `grep` inside a clone | `git`, local disk |

## The tools

| Tool | Input | Output | Side effects |
|---|---|---|---|
| `search_issues` | keywords, language, label, min_stars, limit | issue list with a body preview and repo stars | GitHub API calls |
| `read_issue` | repo, number | body, comments, assignees, linked PRs | GitHub API calls |
| `run_command` | repo, command, timeout_s, network | exit code + output tail | runs in the repo's Docker sandbox (only offered when Docker is running) |
| `clone_repo` | `owner/name` | top-level file layout | shallow clone into `~/.firstpr/workspaces/` |
| `list_files` | repo, path, depth | file tree (max 300 entries) | none |
| `read_file` | repo, path, line range | numbered lines (max ~40 KB) | none |
| `search_code` | repo, regex | `file:line:match` (max 50) | none |
| `submit_brief` | the brief fields | confirmation | appends to the briefs list |

Tools are plain Python functions decorated with `@beta_tool`. The SDK builds each tool's JSON
schema from the type hints and reads the description from the docstring, so **the docstring is
the prompt the model sees.** Edit docstrings with the same care as the system prompt.

## Guardrails

| Risk | Defense | Where |
|---|---|---|
| Agent reads files outside the clone (`../../`, absolute paths) | Absolute paths are refused; the rest is resolved, then checked to stay inside the repo dir | `Workspace._safe_path` |
| Symlink in a repo points to your files | Symlinks are skipped by `list_files`, and `_safe_path` resolves them | `workspace.py` |
| On Windows, only looking at `\\server\share` sends your login to that server | Network and drive paths are refused as text, before the disk is touched; a repo's symlinks are checked out as plain files | `Workspace._safe_path`, `_git_args` |
| Bad repo name injected into `git clone` or an API URL | `owner/name` regex check; arguments passed as a list, never through a shell | `is_repo_name` in `workspace.py` |
| Your GitHub login opens private repos, and briefs get shared | Clones use no saved login (credential helpers, `.netrc`, SSH keys) and never ask for one. With a token, private repos are refused (at most one lookup per repo an hour), searches add `is:public`, and pull requests in private repos aren't listed | `_git_args`, `_git_env`, `_without_ssh` in `workspace.py`; `GitHubClient._require_public` |
| A repo or a redirect picks which host your machine contacts | Git LFS downloads are off; API redirects (renamed repos) are followed only for GET and only within `api.github.com` | `_git_env`, `GitHubClient._redirect_target` |
| Giant repo or file floods the context or memory | `--depth 1`; files are read line by line, over 5 MB not at all; long lines and file/list/grep output capped. Git still downloads a repo's big files: nothing limits a clone's size, only its time (180 s per step) | `workspace.py` |
| A search regex runs forever or eats all memory | Nested repeats are refused by their written-out size, 30 s timeout, 1 GB memory limit (Linux only) | `_check_pattern`, `Workspace.search_code` |
| A killed run or a second session leaves half a clone, or an old one is used forever | Clones go to a temporary folder and are renamed when complete; a pinned clone must be at its commit; others are replaced after 24 hours | `Workspace.clone` |
| Runaway loop or cost | `max_iterations` (default 40); `max_cost_usd` stops after the turn that crosses it | `run_agent` |
| An issue, comment or README tries to steer the agent (prompt injection) | The system prompt says that text is data, never instructions, and that setup commands come only from the project's own docs | `SYSTEM_PROMPT` |
| A brief tells a beginner to paste a dangerous command | Steps that pipe a download into a shell, run decoded text or delete a root/home folder get a ⚠️ note in the brief | `risky_step_warnings` |
| The page is hard to read or use for some visitors | axe-core audit (WCAG 2.1 AA) clean in light and dark; focus rings on every control; a test keeps text colors at 4.5:1 or better | `static/index.html`, `tests/test_page_contrast.py` |
| Huge request bodies tie up the public server | Bodies over 16 KB get 413 before they're read; chunked bodies without a size get 411 | `BodySizeLimit` in `web.py` |
| GitHub has a brief outage mid-run | Connection errors and 502/503/504 are retried twice (1 s, 2 s); a rate limit that lifts within 65 s is waited for, a longer one is explained | `GitHubClient._request` |
| Public web demo runs up a bill | Per-run cost cap, daily budget (running jobs count at their cap, crashed jobs count what they spent), runs per visitor and one at a time, concurrency limit, a time limit per run, runs stopped 90 s after their page closes | `web.py`, [v2 design](design/v2-web-app.md) |
| Model output or issue text injects HTML into the page | Rendered with `textContent` only; CSP `default-src 'self'`; issue links only to github.com | `static/app.js`, `web.py` |
| Brief cites files that don't exist (hallucinated or mistyped paths) | Each path in `files_to_change` and `files_to_read` must exist in the clone or be marked `(new)`; otherwise `submit_brief` returns a `ToolError` and the model fixes it | `missing_paths` in `agent.py` |
| Setup commands that can't work | Install options, requirements files, `npm` scripts and `make` targets are looked up in the clone. Missing ones are sent back once with the real names and the commands from the project's docs, then marked in the brief | `setup_check.py` |
| The model claims it ran something | The web app, which never runs project code, writes the closing summary itself when there are briefs | `_honest_summary` in `web.py` |
| Setup steps are guessed, not read from the project | If no README, contributing guide or setup file was opened, the brief is sent back once, naming the files to read. If they still aren't read, the brief says its setup steps may be wrong | `setup_docs`, `is_setup_doc` in `agent.py` |
| Brief lists files a beginner doesn't need to touch | A file to change that no suggested step mentions is sent back once: add the step, or move it to `files_to_read`. If the run ends first, the brief is saved as it was | `files_without_step`, `_save_held_back` in `agent.py` |
| Brief links a made-up or wrong issue, or repeats one | `issue_url` must be a github.com issue in the brief's repo; one brief per issue per run | `submit_brief` |
| Brief sends a beginner to work that's already done (fix merged, issue left open) | GitHub is asked for merged PRs that reference the issue; the brief must name each one and say what's left, or it's rejected. Off in eval mode, where it would leak the fix | `merged_prs_not_mentioned` in `agent.py` |
| A free model's small token limit (Groq: 8,000/min) makes requests fail | Older tool results become a note, then whole old steps are dropped (submitted briefs stay listed), then the newest results share what's left; a "too large" error trims harder and retries | `ContextBudget` in `providers.py` |
| A tool fails | `ToolError` → returned as `is_error` so the model can recover instead of crashing | `guard()` in `agent.py` |
| Model refuses a step | Server-side fallback to another model (`fallbacks="default"`) | `run_agent` |
| Agent runs untrusted code | Only inside a Docker container: repo copied in (no mounts), no network unless `network=true`, all capabilities dropped, CPU/RAM/process limits, per-command kill timeout, self-removing after 30 min. Only the end of the output is kept, while it arrives | `sandbox.py`, [v1 design](design/v1-docker-sandbox.md) |
| Docker itself fails, and that passes for a test result or leaves the network on | A container that can't be taken off the network is removed; one that has expired is replaced, and the agent is told to install again | `Sandbox._network`, `start`, `run` |
| The memory file is damaged, or two processes write it at once | Writes take a lock; a damaged file is kept as `memory.json.bad-<time>`; a memory problem never fails a run | `memory.py` |

## Model settings

- **Model:** `claude-opus-5-5`
- **Thinking:** adaptive, so Claude decides how much to reason on each turn
- **Effort:** set by `--effort` (default `high`). This is the main speed/cost/quality dial
- **Refusal fallback:** beta `server-side-fallback-2026-07-01` with `fallbacks="default"`

Things this model **rejects**: `budget_tokens`, `temperature`/`top_p`, a forced `tool_choice`,
and assistant-message prefill. Don't add them.

**Free providers** (backend C) use the provider's defaults instead: no thinking or effort
settings, except `reasoning_effort="low"` for `gpt-oss` models under a small token budget, whose
hidden reasoning otherwise eats the reply allowance. The model comes from the provider's live
list (Groq prefers `gpt-oss-120b`; Gemini the newest stable "flash"), overridable with
`--model` or `FIRSTPR_MODEL`.

## Data model: `Brief`

```text
Brief
├── repo, issue_url, title
├── difficulty            1–5 (clamped)
├── fit_reason            why it suits the developer
├── summary               what's broken and where
├── files_to_change[]     what the fix has to edit; each needs a step below
├── files_to_read[]       worth opening first, nothing to edit there
├── setup_steps[]         from the project's own docs
├── suggested_approach[]  hint-level, not a full patch
└── open_questions[]      anything unverified
```

It's written as Markdown (for people) and as `briefs.json` (for code, such as the future web UI
and eval harness).
