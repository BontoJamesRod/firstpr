# Getting started

This guide takes you from a fresh clone to a working agent run.

## Two ways to run the agent

FirstPR's tools can be driven by two different "brains". The tools, guardrails and briefs are
identical either way.

| | **A. Claude Code + MCP** (recommended) | **B. An API key** |
|---|---|---|
| What runs the loop | Claude Code, connected to `firstpr mcp` | `firstpr find` / `firstpr web` (our own loop) |
| What it costs | Nothing extra; uses your Claude subscription | **Free** with a Gemini or Groq key (rate-limited), or pay per token with a Claude key |
| Good for | Your own use, demos, development | A hosted public app, automation |

Steps 1–2 below are the same for both. Then follow **4A** or **3–4 (B)**.

## What you need

| Tool | Version | Needed for |
|---|---|---|
| Python | 3.10+ | everything |
| Git | any recent | cloning repos (the agent shells out to `git`) |
| An API key (option B) | — | `firstpr find` and `firstpr web`. **Free:** Gemini (https://aistudio.google.com/apikey) or Groq (https://console.groq.com/keys). **Paid:** Claude (https://console.anthropic.com) |
| GitHub token | optional | raises the GitHub search limit from 10 to 30 requests/min |
| Docker Desktop | — | v1 only (the sandbox that runs project tests) |

## 1. Install

**Windows (PowerShell)**
```powershell
git clone https://github.com/BontoJamesRod/firstpr.git
cd firstpr
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

> If PowerShell refuses to run `Activate.ps1`, run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.

**macOS / Linux**
```bash
git clone https://github.com/BontoJamesRod/firstpr.git
cd firstpr
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## 2. Check that it works

```bash
firstpr doctor
```
One line per requirement, with the fix for anything missing: Python, git, the clone folder,
Docker (optional), an AI key, Claude Code (optional), your GitHub token and how many GitHub
requests you have left. It exits with an error only for things FirstPR can't run without.
`--offline` skips the GitHub check.

```bash
pytest -q
```
Expected: everything passes, with a skip or two: the symlink test needs Developer Mode on
Windows, and the real-Docker test needs Docker running. No network or API key is used.

```bash
firstpr search docs --language python --limit 5
```
This calls GitHub directly with no AI involved. Each result is one open issue labeled
"good first issue":
```
weecology/DeepForest#999  Fix 'Working with deepforest data' docs page
  https://github.com/weecology/DeepForest/issues/999
```

## 4A. Run with Claude Code (no API key)

**One-time setup**

1. Install the Claude Code command-line tool and log in with your normal Claude account:
   ```powershell
   irm https://claude.ai/install.ps1 | iex     # Windows (PowerShell)
   ```
   ```bash
   curl -fsSL https://claude.ai/install.sh | bash   # macOS / Linux
   ```
   Open a **new** terminal, run `claude` once, and choose to log in with your Claude account.
2. In the project folder, with the virtual environment active:
   ```bash
   firstpr setup-claude
   ```
   This writes `.mcp.json`, which tells Claude Code how to start the FirstPR MCP server with
   your Python. It's git-ignored because it holds paths specific to your machine.

**Each run**

```bash
claude
```

> **Windows tip:** to run Claude Code in its own window (easy to Alt+Tab to) instead of
> squeezed into VS Code's terminal panel, run
> `powershell -ExecutionPolicy Bypass -File scripts\claude-window.ps1`.
- The first time, Claude Code asks whether to trust the `firstpr` MCP server from
  `.mcp.json`. Choose **yes**.
- Type `/mcp` to check that `firstpr` shows as connected with 7 tools (8 if Docker Desktop is running: `run_command` is added).
- Start a run with the project's slash command (from `.claude/commands/find-issues.md`), and
  describe yourself in plain words after it, without quotes:
  ```
  /find-issues beginner comfortable with Python, 1 issue
  ```
  Approve the tool calls as they come, or allow `firstpr` tools for the session.

  > Don't use `/mcp__firstpr__find_issues` with several arguments in Claude Code: it splits
  > arguments on spaces and ignores quotes. `/find-issues` passes your whole text through.
  > Other MCP clients can use the `find_issues` prompt, which takes one `request` argument.
- Already picked an issue? `/brief-issue https://github.com/owner/repo/issues/123 beginner who
  knows Python` briefs that one issue (the `brief_issue` MCP prompt does the same).

Briefs land in `briefs/<timestamp>/` as they're submitted. The *Claude Desktop* app's
Claude Code sessions in this folder pick up `.mcp.json` too.

## 3. Add your keys (option B only)

Copy `.env.example` to `.env` and add **one** key line. `.env` is in `.gitignore`, so it's never
committed. FirstPR loads `.env` automatically from the folder you run it in, so that's all you
need.

```
GEMINI_API_KEY=AIza...        # free: https://aistudio.google.com/apikey
# or GROQ_API_KEY=gsk_...     # free: https://console.groq.com/keys
# or ANTHROPIC_API_KEY=sk-ant-...   # paid, best results
```

No quotes, no spaces around `=`. FirstPR uses whichever key it finds (Claude first if several
are set); `--provider gemini` or `FIRSTPR_PROVIDER=gemini` picks one explicitly. The model is
chosen automatically (Gemini: the newest stable "flash" model your key can use); `--model` or
`FIRSTPR_MODEL` overrides it.

**Free tiers are rate-limited** (a few requests per minute, a daily cap). FirstPR waits and
retries when it's told to slow down, so a free run is slower; if the daily cap is used up, try
again tomorrow. Google may use free-tier prompts to improve its models; FirstPR only sends public
GitHub issues and code. Expect free models to write somewhat weaker briefs than Claude.

Alternatively, set the keys in your terminal (these win over `.env`):

**Windows (PowerShell)**
```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
$env:GITHUB_TOKEN = "ghp_..."    # optional
```

**macOS / Linux**
```bash
export ANTHROPIC_API_KEY=sk-ant-...
export GITHUB_TOKEN=ghp_...      # optional
```


## 4B. Run the agent with the API

```bash
firstpr find --profile "beginner, comfortable with Python, some Flask" --count 2
```

You'll see the agent work live. Each line is one tool call it decided to make:

```
🔎 search: is:issue is:open is:public no:assignee label:"good first issue" language:python (repos with >= 50 stars)
💭 Two candidates look promising; checking the CLI one first.
📥 clone: someorg/somerepo
📂 ls: someorg/somerepo/src
🔍 grep: someorg/somerepo /def parse_config/
📄 read: someorg/somerepo/src/config.py
✅ brief: someorg/somerepo — Config loader ignores env var overrides
...
============================================================
Found two solid issues; dropped one that was already fixed on main.

💰 23 turns · 310,402 in / 18,950 out tokens · ~$1.62 (estimate)
2 brief(s) written to briefs/20261128-101500/
```

*(The numbers above are illustrative. Your run prints its real usage.)*

## 5. Read the output

```
briefs/20261128-101500/
├── 01-someorg-somerepo-config-loader-ignores-env-var-overrides.md   ← read this
├── 02-....md
└── briefs.json                                                     ← same data, for code
```

Each brief has these sections: **Why it fits you · What's going on · Files to change ·
Read first · Get it running · Suggested approach · Open questions**.

Cloned repos stay in `~/.firstpr/workspaces/` (on Windows `C:\Users\<you>\.firstpr\workspaces`), so a second run doesn't download them again. Delete the
folder whenever you like.

## Command reference

### `firstpr find`, which runs the agent
| Flag | Default | Meaning |
|---|---|---|
| `--profile` | required | Who you are, in plain words: skills, level, interests |
| `--language` | any | Preferred repo language (`python`, `typescript`, ...) |
| `--count` | 3 | How many briefs to produce |
| `--effort` | high | How hard Claude thinks: `low` / `medium` / `high` / `xhigh` / `max`. Lower is faster and cheaper |
| `--max-iterations` | 40 | Hard cap on agent turns, a safety limit on cost |
| `--provider` | from `.env` | `anthropic`, `gemini`, `groq` or `openrouter`. Default: whichever key is set |
| `--model` | automatic | Model id for the provider, e.g. `gemini-2.5-flash` |
| `--workspace` | `~/.firstpr/workspaces` | Where repos get cloned. Kept short on purpose: Windows paths over 260 characters break clones |
| `--out` | `briefs` | Where briefs get written |
| `--dry-run` | off | Show the task and preview matching issues, without calling Claude (no API key needed) |

### `firstpr brief <issue-url>`, for an issue you already picked
Skips the search: reads that issue's thread, clones its repo, checks it against the code and
writes one brief. If someone has claimed it, a merged pull request already fixed it, or it's
far too big for a first contribution, you get an explanation and a suggestion instead of a
brief. Takes `--profile` (optional: lets the brief say why the issue fits you) and the same
`--provider`, `--model`, `--effort`, `--max-iterations`, `--workspace`, `--out` and
`--no-sandbox` options as `find`. Any `github.com/.../issues/N` link works, including ones with
`#issuecomment-...` on the end.

```bash
firstpr brief https://github.com/pytorch/ignite/issues/3940 --profile "knows Python, new to PyTorch"
```

### `firstpr mcp` and `firstpr setup-claude`
| Command | Meaning |
|---|---|
| `firstpr setup-claude [--dir .]` | Write `.mcp.json` for Claude Code |
| `firstpr mcp [--workspace W] [--out O]` | Serve the tools over MCP (stdio); `--no-sandbox` hides `run_command`. Claude Code starts this for you, so you rarely run it by hand |

### `firstpr web`, the browser app
Install the extras once with `pip install -e ".[web]"`, then run `firstpr web` and open
http://127.0.0.1:8000. It uses the same key from `.env` as `firstpr find` (a free Gemini key
works).

| Flag / variable | Default | Meaning |
|---|---|---|
| `--host` / `--port` | `127.0.0.1` / `8000` (or `$PORT`) | Use `--host 0.0.0.0` when hosting |
| `FIRSTPR_WEB_MAX_COST_USD` | 0.75 | A run stops after the turn that crosses this |
| `FIRSTPR_WEB_DAILY_BUDGET_USD` | 10 | Total spend per day (UTC) before new runs are refused |
| `FIRSTPR_WEB_RUNS_PER_IP` | 3 | Runs per visitor per day |
| `FIRSTPR_WEB_MAX_CONCURRENT` | 2 | Runs at the same time (one per visitor) |
| `FIRSTPR_WEB_MAX_MINUTES` | 40 | A run is stopped after this many minutes |
| `FIRSTPR_WEB_EFFORT` | medium | Effort for web runs |
| `FIRSTPR_WEB_TRUST_PROXY` | off | Set to `1` behind a hosting proxy, so limits apply per real visitor |
| `FIRSTPR_WEB_CLIENT_IP_HEADER` | none | A header your host overwrites with the visitor IP (e.g. `cf-connecting-ip`); the server log names the headers it sees on the first run |

### `firstpr search`, a plain GitHub search with no AI
| Arg/flag | Default | Meaning |
|---|---|---|
| `keywords` | none | Words to match in the issue |
| `--language` | any | Repo language |
| `--label` | `good first issue` | Required label |
| `--limit` | 10 | Max results |

## Memory

FirstPR remembers issues it has briefed, so later searches skip them. Mark your own decisions:

```bash
firstpr memory list
firstpr memory mark pytorch/ignite#3940 taken      # you're working on it
firstpr memory mark someone/repo#12 rejected        # not for you
firstpr memory forget someone/repo#12
```

Stored in `~/.firstpr/memory.json`; `FIRSTPR_MEMORY=off` turns it off.

## Measuring quality (evals)

FirstPR can score itself on issues that a merged pull request already fixed: did the brief name
a file the real fix changed? Method and limits: [design/v3-evals.md](design/v3-evals.md).

```bash
firstpr eval run --dataset evals/dataset-hard.jsonl --limit 5   # agents brief 5 issues via Claude Code
firstpr eval run --resume evals/runs/<run> --jobs 4             # the rest, four at a time
firstpr eval score evals/runs/<run>                             # re-score a run; writes results.md
firstpr eval compare evals/runs/<before> evals/runs/<after>     # did a change help? same issues, paired
firstpr eval check                                              # are the stored answers still right?
firstpr eval build --limit 20 --out my-set.jsonl                # collect a new set of fixed issues
```

- `eval run` needs the Claude Code CLI logged in (step 4A). A case takes about a minute and uses
  subscription usage (about $0.29), so start with `--limit 5`. `--resume <run folder>` continues a
  stopped run with the same dataset, model and prompt.
- `eval check` lists stored answers that are wrong or no longer qualify; `--fix` rewrites the file.
- `eval build`, `grow` and `check` need a GitHub token: run `gh auth login` once, or set
  `GITHUB_TOKEN`. (`build` works without one, slowly: GitHub then allows 60 requests an hour.)

### Growing the hard set to 100 issues

The published numbers come from `evals/dataset-hard.jsonl` (issues whose text doesn't name the
file to change). One command tops it up:

```bash
gh auth login                                   # once: 5,000 GitHub requests/hour instead of 60
firstpr eval grow --target 100                  # adds hard cases until there are 100
```

- It rotates through Python, TypeScript, JavaScript, Go, Rust and Java, always filling the
  least-represented language next, and keeps at most 2 cases per repository, counting the
  cases already in the file. `--languages python,go` picks your own list.
- Each batch is written straight away. If it stops (rate limit, Ctrl+C, a GitHub error), run the
  same command again and it continues. It stops at once, with an explanation, if GitHub refuses
  the lookups (a token that can't read repositories).
- Expect about 15 minutes from scratch: only about one closed issue in eight qualifies as "hard".
  No AI usage is spent building the set.
- When it finishes, it prints the `eval run` command for the next step: `--resume` with your last
  run folder runs only the new cases (about $0.29 each on a Claude subscription); a fresh run
  re-scores all of them.

## Cost and time

**Free keys (Gemini, Groq):** $0, but rate-limited. On Groq's free tier a run takes roughly
10–20 minutes, because each request must fit in 8,000 tokens per minute; FirstPR trims older
tool results and waits out the limit by itself.

**Claude API key:** one `find --count 3` run usually takes **2–6 minutes** and a few dozen tool
calls. Its cost depends on how much code the agent reads. Prompt caching is on, so later turns
re-read the conversation at a fraction of the input price. Try `--dry-run` first (free), then
start with `--count 1 --effort medium`, and check the usage page at console.anthropic.com.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Not sure what's wrong | Run `firstpr doctor`: it checks every requirement and says how to fix each one |
| `No API key found` / `AuthenticationError` | Put one key line in `.env` in the folder you're running from (step 3), with no quotes or spaces around `=` |
| `The Gemini API free tier is not available for this project` | Google decides free-tier eligibility per project and doesn't say why. A new key in the same project won't help; use a Groq key instead (free) |
| `rate limit` from Groq or Gemini | Free tiers cap requests per minute and per day. FirstPR retries by itself; if the daily cap is used up, try again tomorrow |
| `model ... does not exist` | The provider retired the model. FirstPR picks from the live model list by default, so remove `FIRSTPR_MODEL` / `--model` if you set one |
| `GitHub rejected GITHUB_TOKEN (401)` | The token in `.env` is wrong or expired. Fix it, or comment the line out |
| `GitHub rate limit reached` | Without a token GitHub allows 60 requests/hour, and `read_issue` uses about 3 per issue. Wait for the reset time in the message, or set `GITHUB_TOKEN` in `.env` (5,000/hour). A fine-grained token with **public repositories, read-only** access and no other permissions is enough |
| `clone timed out` | The repo is huge or the network is slow. The agent skips it and moves on |
| `/mcp` shows `firstpr` as failed | Run `firstpr setup-claude` again from the project folder with the virtual environment active, then restart `claude` |
| `claude` not recognized after installing | Open a new terminal so it picks up the updated PATH |
| `firstpr: command not found` | The virtual environment isn't active. Run the activate command from step 1 |
| `(stopped after hitting max_iterations=40)` | Raise `--max-iterations` or lower `--count` |
