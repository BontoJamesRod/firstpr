# Getting started

This guide takes you from a fresh clone to a working agent run.

## What you need

| Tool | Version | Needed for |
|---|---|---|
| Python | 3.10+ | everything |
| Git | any recent | cloning repos (the agent shells out to `git`) |
| Anthropic API key | — | `firstpr find` (the agent). Get one at https://console.anthropic.com |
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
pytest -q
```
Expected: `12 passed` (on Windows, `11 passed, 1 skipped`, because the symlink test needs
Developer Mode).

```bash
firstpr search docs --language python --limit 5
```
This calls GitHub directly with no AI involved. Each result is one open issue labeled
"good first issue":
```
weecology/DeepForest#999  Fix 'Working with deepforest data' docs page
  https://github.com/weecology/DeepForest/issues/999
```

## 3. Add your keys

Copy `.env.example` to `.env` and paste your key after `ANTHROPIC_API_KEY=`. `.env` is in
`.gitignore`, so it's never committed. FirstPR loads `.env` automatically from the folder you
run it in, so that's all you need.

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


## 4. Run the agent

```bash
firstpr find --profile "beginner, comfortable with Python, some Flask" --count 2
```

You'll see the agent work live. Each line is one tool call it decided to make:

```
🔎 search: is:issue is:open no:assignee label:"good first issue" language:python stars:>=50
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

Each brief has these sections: **Why it fits you · What's going on · Files to look at ·
Get it running · Suggested approach · Open questions**.

Cloned repos stay in `workspaces/`, so a second run doesn't download them again. Delete the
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
| `--workspace` | `workspaces` | Where repos get cloned |
| `--out` | `briefs` | Where briefs get written |

### `firstpr search`, a plain GitHub search with no AI
| Arg/flag | Default | Meaning |
|---|---|---|
| `keywords` | none | Words to match in the issue |
| `--language` | any | Repo language |
| `--label` | `good first issue` | Required label |
| `--limit` | 10 | Max results |

## Cost and time

One `find --count 3` run usually takes **2–6 minutes** and a few dozen tool calls. Its cost
depends on how much code the agent reads. Start with `--count 1 --effort medium` while you
experiment, and check the usage page at console.anthropic.com.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ANTHROPIC_API_KEY is not set` / `AuthenticationError` | Put the key in `.env` in the folder you're running from, or set it in this terminal (step 3) |
| `GitHub rejected GITHUB_TOKEN (401)` | The token in `.env` is wrong or expired. Fix it, or comment the line out |
| `403` or `rate limit` from GitHub | Wait a minute, or set `GITHUB_TOKEN` |
| `clone timed out` | The repo is huge or the network is slow. The agent skips it and moves on |
| `firstpr: command not found` | The virtual environment isn't active. Run the activate command from step 1 |
| `(stopped after hitting max_iterations=40)` | Raise `--max-iterations` or lower `--count` |
