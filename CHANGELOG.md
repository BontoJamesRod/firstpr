# Changelog

## [Unreleased]

**Setup steps come from the project's own docs**
- Setup commands are compared with the project: an install option, requirements file, `npm` script or
  `make` target that doesn't exist is sent back with the real ones, and marked in the brief if it stays
- Next to such a warning, the brief quotes the setup commands from the project's own docs
- The web page's closing summary is written by FirstPR, not the model, which had claimed to have run
  tests. The CLI says when nothing was run
- Two live searches on the free model found the right files but guessed the install commands. A brief
  is now sent back once if no README or setup file was opened, and carries a warning if that doesn't help
- Free models: a model that is sent back, reads the docs and then ends without handing the brief in again
  is reminded once. Before, the old version was saved

**Free models: no more going in circles**
- A live search on Groq read one issue five times and ended without a brief. Under a small token
  limit, the model now keeps a list of its steps and the start of the issue it's working on, is told
  when it repeats a call, and is asked to finish when 6 and 3 steps are left
- The room for results follows the provider's real token counts, not a cautious guess
- `/api/status` says which commit a site hosted on Render is running

**Briefs: files to change, and files to read first**
- One list used to hold both, so beginners couldn't tell what to edit. Now each brief says which
  files to change and, separately, which ones (up to 5) are worth reading first
- A file to change that no step mentions is sent back to the agent once. If the run ends before the
  agent answers, the brief is saved anyway
- On the 100-issue eval: 74 briefs name no unneeded code file (it was 39), and precision went from
  63% to 79%. 90 find a file the fix changed (it was 91), 87 of them under "files to change"
- **`firstpr eval compare <before> <after>`:** did a change help? Same issues, paired, with intervals
- `submit_brief` and `briefs.json`: `relevant_files` is now `files_to_change` and `files_to_read`
- Web: the page's script is checked for updates on every visit

A full review of the code by four independent reviewers found 32 reproduced bugs. All are fixed,
each with a test that fails on the old code.

**Evals: the published numbers were wrong, in both directions**
- Answer key: the fixing pull request now comes from GitHub's own record of what closed the issue.
  It used to be a merged PR that mentioned the issue, and two of the hard set's three misses had
  the wrong one. Fixes spread over several PRs, issues closed by hand and PRs over 100 files are
  skipped; renamed files use their name before the fix
- "Hard" now also rules out partial paths, module paths (`iris.plot`), `{a,b}.json` lists and
  classes named after the file. 5 of the 25 published hard issues gave the file away
- Timeouts and failures after real work count as misses. They used to be left out, which could
  only raise the score. `app/(group)/` folders no longer count as one file
- **`firstpr eval check [--fix]`:** looks every answer up again and corrects or drops cases
- **`firstpr eval run --jobs N`:** runs cases at the same time. A run folder remembers its dataset,
  model and prompt, resumes with them, refuses to mix setups, and never loses cases
- `eval build` can't overwrite a dataset by accident; `eval grow` remembers rejected issues between
  runs; with `--sandbox`, the agent has no network, because it could download the fix
- The hard set is now 100 verified issues from 78 projects in six languages. **Result: 91 of 100**
  briefs named a file the fix changed (95% CI 84–95%; 94 counting a new file's folder)
- Datasets are saved with the same line endings on Windows as everywhere else

**Agent and free models**
- A malformed tool call no longer ends the run: the model is told what was wrong and tries again
- Long runs under small token limits (Groq) keep room for new results. They used to go blind
  after about ten steps and then fail
- Stop works during rate-limit waits, and a limit longer than 90 seconds is reported at once with
  the time to wait. Provider errors sent as a normal reply are retried
- A brief submitted in the turn that reaches the cost cap, or as you press Stop, is saved
- Briefs accept paths with spaces or brackets, reject made-up ones more reliably, and always link
  the plain issue URL. Risky-command warnings catch more forms (`bash -c "$(curl ...)"`,
  `sudo -E bash`, `rm -r -f /`) and ignore harmless ones (`curl ... | python -m json.tool`)
- MCP: the same issue can be briefed again without restarting the server

**Web app**
- The page recovers when the server restarts or a proxy fails mid-run: it reconnects without losing
  or repeating anything, or says the run was lost, instead of showing "Working" forever
- Runs stop after 40 minutes (`FIRSTPR_WEB_MAX_MINUTES`), and each visitor has one run at a time
- Runs that fail on the server's side before writing a brief don't count against the daily limit
  (up to 3 a day), and a full disk no longer leaves the site "busy" until a restart
- A refused start keeps the last run's briefs on the page; opening an old link while starting a new
  run no longer mixes the two
- Shuts down within seconds with pages open; event streams are capped (10 per run, 100 in total);
  IPv6 visitors are limited by /64; provider error text stays in the server log; the page can't be
  framed

**Cloning, files, sandbox, memory**
- Security: clones never use your saved GitHub logins, private repositories are refused, and Git
  LFS files (whose host the repo picks) aren't downloaded. On Windows, paths and symlinks to
  network shares are never followed
- Interrupted, parallel or outdated clones are no longer reused; clones refresh after 24 hours
- Huge files, endless test output and costly regexes can't use up memory; file names that aren't
  UTF-8 no longer crash the MCP server
- Expired sandboxes are replaced instead of looking like failing tests, and one that can't be taken
  offline is removed
- A damaged memory file is backed up instead of wiped, and two processes can write at once
- Renamed repositories, moved issues and threads of 31-39 comments are read in full;
  `search_code` says when a file has more matches than it shows

**Earlier in this release**
- Fix: a star lookup that failed (usually GitHub's 30-a-minute search quota) was remembered as
  "unknown repo" for as long as the program ran, so `eval build`/`grow` silently skipped those
  repos. Failures are no longer remembered, and the dataset builder stops with the reason
- With a token, star counts for 50 repos now cost one GraphQL request (its own quota) instead of
  about six searches; without one, or if GraphQL is refused, the search fallback is unchanged
- GitHub quotas that reset within about a minute are waited out instead of failing the call;
  GitHub's "too many requests at once" limit is named and waited out too
- **`firstpr eval grow --target 100`:** tops the hard eval set up to a target in one command,
  balanced across Python, TypeScript, JavaScript, Go, Rust and Java, with at most 2 cases per
  repo (counting cases already in the file). Saves each batch as it goes, so it resumes after a
  rate limit or Ctrl+C, and prints the next `eval run` command with a cost estimate
- `eval build` no longer crashes when the search itself hits GitHub's rate limit, stops after 10
  refused lookups in a row (instead of trying every result) and doesn't re-check issues it
  already rejected
- Web page accessibility: an axe-core audit (WCAG 2.1 AA, light and dark, empty form through a
  finished brief) found the faint gray text at 3.4:1 contrast in light mode and 4.3:1 on dark
  panels; both now pass 4.5:1, and the audit reports no issues. The Issue, Language and Briefs
  fields show a focus ring for keyboard users. A new test checks every text color against
  every background so the contrast can't quietly regress
- Web app: the page address now carries the run (`?run=<id>`), so reloading the page (or a
  phone reloading the tab) reconnects to the run instead of losing it, and **Copy link** shares
  the results, which stay available for about an hour. Expired links say so. New
  `GET /api/runs/<id>`; the `done` event carries the run's duration
- **Brief an issue you already picked:** `firstpr brief <issue-url>`, the web page's new *Issue*
  field, and `/brief-issue` (MCP prompt `brief_issue`) in Claude Code. Same agent and checks,
  no search; if the issue is claimed, already fixed or too big, the agent says so and suggests
  what to do instead of writing a brief. Only github.com issue URLs are accepted, and they're
  rebuilt from their parts before reaching the prompt
- **Safer briefs for beginners:** the agent is told to treat issue, comment and repository text
  as data, never as instructions, and to take setup commands only from the project's own docs.
  A setup or approach step that pipes a download into a shell, runs decoded text, or deletes a
  root or home folder gets a ⚠️ note in the brief's open questions (flagged, not blocked:
  official installers like rustup's do this)
- Linked-PR lookups are cached for 5 minutes, so `submit_brief`'s merged-fix check reuses what
  `read_issue` just fetched (saves up to 3 GitHub requests per brief; failures aren't cached)
- Search results show an issue's last activity next to its opening date, so the agent can tell
  an old but active issue from an abandoned one
- Web page: starting a new run frees the previous run's download links
- **`firstpr doctor`:** checks Python, git, the clone folder, Docker, the AI key, Claude Code,
  the GitHub token and live GitHub rate limits, and says how to fix each gap
- GitHub calls retry dropped connections and 502/503/504 twice before failing (rate limits are
  still reported right away, with when they reset)
- Web app: request bodies over 16 KB are rejected with 413 before they're read, and chunked
  bodies without a size with 411, so one request can't tie up the public server
- Free providers: dropped connections and timeouts are retried with backoff (they used to end
  the run), a negative, NaN or date-style `Retry-After` no longer crashes the retry, and a
  non-JSON reply becomes a clear error. The web app shows a "couldn't be reached" message
- Web app: a run on a free provider that crashes early no longer books $0.75 against the daily
  budget (a few rate-limit crashes could show "budget used up" with $0 spent);
  `FIRSTPR_WEB_CLIENT_IP_HEADER` picks the header used for per-visitor limits, and the server
  logs which IP headers its host sends (names only) so the choice can be checked
- Fix: `read_issue` on long threads (over 30 comments) showed only the oldest 30, hiding the
  newest ones where "I'm working on this" claims usually are. It now shows the first 10 and the
  newest 20, and says how many in between were left out
- Fix: the linked-PR lookup (used by `read_issue` and the merged-fix check in `submit_brief`)
  read only the first 100 timeline events; it now follows up to 3 pages, so a fix merged late in
  a long-running issue is still found. A malformed timeline entry no longer raises

## [0.2.0] - 2026-11-28
- **MIT license**; package metadata (license, URLs, classifiers) and `firstpr --version`
- Docs polish: a full docs index, the architecture doc covers free-model providers, the
  merged-fix check and `evals.py` (and its decision flowchart draws correctly again), getting
  started covers free keys and their errors, decision 014 records the merged-fix check
- Web app: tab icon and link-preview text
- **Web app redesign:** a calm, white, type-led page: serif headline, one composer box with
  language and brief-count controls, example profiles, a labelled activity timeline with a timer,
  and brief cards with difficulty dots, a verification tag, inline code and an Open-the-issue
  button. Model text gets safe bold and inline-code rendering (DOM nodes, never HTML);
  dark mode follows the system
- **Already-fixed issues are caught in code:** `submit_brief` looks up merged pull requests that
  reference the issue and rejects a brief that doesn't name them (the model must drop the issue,
  or name the PR and say what's left, as for umbrella issues). Found on the live demo: a free
  model briefed `CurvineIO/curvine#2149`, whose fix (PR #2179) had been merged without closing
  the issue. Off in eval mode (it would leak the fix); never blocks when GitHub can't answer
- Fix: an unexpected GitHub timeline response no longer crashes the linked-PR lookup
- **Live demo:** https://firstpr.onrender.com (Render free plan, Groq free tier)
- Free providers with tiny limits (Groq's free tier: 8,000 tokens per minute) now work: each
  request is kept under the limit by replacing older tool results with a short note (newest
  kept), capping big results, and reserving a small reply; a "request too large" error trims
  harder and retries; a reply cut off mid-sentence gets a nudge instead of ending the run.
  `FIRSTPR_CONTEXT_TOKENS` overrides the limit. Groq's model now comes from its live list
  (`llama-3.3-70b` was retired); the web page shows the provider's real error message
- **Free API keys:** `firstpr find` and `firstpr web` also run on Gemini, Groq or OpenRouter
  through a second, OpenAI-compatible agent loop (`firstpr/providers.py`) that drives the same
  tools. The provider follows whichever key is in `.env` (`--provider` / `FIRSTPR_PROVIDER`
  override); the model is picked from the provider's list (`--model` / `FIRSTPR_MODEL`);
  free-tier rate limits are retried with backoff; a model's bad tool arguments come back naming
  the wrong fields. `render.yaml` takes `GEMINI_API_KEY`, so the demo can be hosted for free
- Evals: a run stops at the first Claude usage-limit message instead of failing every remaining
  case, and `--resume` re-runs cases that crashed before the agent worked
- Evals: hard set (25 issues that don't name the file): 23/25 strict, 24/25 with folder credit.
  An A/B run showed `CODE_SEARCH_TIPS` fixed the targeted miss (a feature's registration file)
  with no case getting worse, so the tips stay on; `eval run --no-tips` gives the baseline
- Eval reports no longer print an empty "harder subset" line when every issue is in it
- Evals: new "code precision" metric, scoring only the brief's code files by the same rule as
  the fix files (65% on the hard set, vs 58% plain precision)
- Web app: all runs share one GitHub client with a 10-minute issue-search cache (and its star
  lookups), so visitors don't each spend GitHub's rate limit; `firstpr web` warns at startup
  when there's no `GITHUB_TOKEN`
- **Memory learns from feedback:** a new issue from a repo where you marked issues before shows
  `repo memory: you took 1 issue(s) here before (familiar codebase); you rejected 2 ...`, and the
  agent favors repos you worked in and steers away from ones you rejected
- Fix: `firstpr find` saves each brief the moment it's submitted (shared `BriefWriter`, as in
  the MCP server), so a crash or Ctrl+C no longer loses briefs already paid for; it also reports
  what a failed run spent. Brief files are always written as UTF-8 (Windows' default encoding
  couldn't save ★ and ✅)
- **Grounded briefs:** `submit_brief` rejects `relevant_files` that don't exist in the clone
  (unless marked `(new)` for files the fix creates), issue URLs that aren't GitHub issues in the
  brief's repo, and a second brief for the same issue in one run. The model gets the reason
  and resubmits
- **Deploy-ready:** `Dockerfile` (non-root, web extras only) and a `render.yaml` blueprint, so
  the web app goes live with one click plus an API key. Steps in docs/design/v2-web-app.md
- Web app: a run whose page was closed stops after 90 seconds instead of spending up to its cap;
  a run that crashes still counts what it spent toward the daily budget (`run_agent` attaches
  usage to the exception); each brief card has **Copy as Markdown** and **Download .md**
- **v2: web app.** `firstpr web` serves a page where you type who you are, watch the agent's
  steps stream live (Server-Sent Events), and get brief cards. Built for a public demo: a cost cap
  per run, a daily budget, runs per visitor IP, a concurrency limit, a Stop button, sandbox and
  memory off, a temp clone folder per run. Install with `pip install -e ".[web]"`
- `run_agent` gains `max_cost_usd`, `should_stop`, `on_brief` and `use_memory`
- **Prompt caching** in `firstpr find`: one cache breakpoint after the tools and system prompt,
  plus automatic caching of the growing conversation, so each turn re-reads earlier turns at
  the cache price. The cost line now counts cache reads and writes
- `firstpr find --dry-run` shows the task, sandbox and memory status, and a preview of matching
  issues, without calling Claude or needing an API key
- **Memory:** FirstPR remembers issues it briefed (and ones you mark taken or rejected with
  `firstpr memory mark`), flags them in search results so the agent skips them, and lists them
  with `firstpr memory list`. Off in eval mode; `FIRSTPR_MEMORY=off` disables it
- Code formatted with ruff; CI now runs `ruff check` and `ruff format --check`
- **v3: evaluation suite.** `firstpr eval build` collects closed issues and the merged PRs
  that fixed them; `firstpr eval run` has the agent brief each one on the pre-fix commit through
  Claude Code (no API key), with the issue thread and search hidden; `firstpr eval score`
  reports file-hit rate (with a 95% interval), top-1, recall, precision, time and cost.
  `firstpr mcp --eval-pin` adds the leak-proof eval mode; the GitHub client also uses a
  logged-in `gh` CLI token
- **v1: Docker sandbox.** New `run_command` tool runs installs and tests for a cloned repo in a
  disposable container: repo copied in (no mounts), network only for commands that ask for it,
  all capabilities dropped, CPU/RAM/process limits, per-command kill timeout, self-removal after
  30 minutes. Offered only when Docker is running (`--no-sandbox` turns it off). Briefs gain
  `verification` (`reproduced` / `ran_tests` / `read_only`) and `evidence`; claiming
  `reproduced` without evidence, or without a sandbox, is rejected
- Fix: the star filter spent ~30 of the 60 unauthenticated GitHub requests per hour, so
  `read_issue` got rate-limited. Stars now come from one batched repository search (0 core
  requests). Rate-limit errors say when the limit resets and suggest `GITHUB_TOKEN`
- Fix: briefs saved through MCP no longer show a running "Brief #N" that carried over
  between runs; `.env` is also read from the project folder when Claude Code starts the server
- **CI:** GitHub Actions runs the test suite on Ubuntu and Windows (Python 3.10 and 3.13) on every push and pull request; status badge in the README
- **New tool `read_issue`:** reads an issue's body, comments, assignees and linked pull
  requests. The agent now checks the thread before cloning and skips work someone has claimed;
  for umbrella issues it picks an unclaimed part
- Fix: `min_stars` emptied every keyword search. `stars:` is a repo-search qualifier, so it's
  no longer put in the issue query; repo stars are looked up (cached) and filtered after the
  search, and each result shows its star count
- Fix: clones failed on Windows in deep folders (260-character path limit). Repos now clone to
  `~/.firstpr/workspaces` with `core.longpaths=true`
- Fix: Claude Code split MCP prompt arguments on spaces. New `/find-issues` project command
  passes the whole request; the `find_issues` MCP prompt now takes one `request` argument
- **MCP server:** `firstpr mcp` serves the six tools plus a `find_issues` prompt over MCP;
  `firstpr setup-claude` writes `.mcp.json`. Run the agent from Claude Code with no API key
- `.env` is loaded automatically; a clear message appears when `ANTHROPIC_API_KEY` is missing
- Each `find` run ends with token usage and an estimated cost
- Fix: an unfilled `GITHUB_TOKEN` placeholder no longer breaks GitHub search with a 401
- Fix: emoji log lines print correctly in Windows terminals
- Documentation set: getting started, architecture with diagrams, roadmap, v1 sandbox design,
  design decisions, portfolio notes, contributing guide
- Tests: the symlink test now skips on Windows when symlinks aren't permitted

## [0.1.0] - 2026-11-27
- First version: CLI agent with GitHub issue search, shallow cloning, sandboxed read-only code
  exploration, and structured briefs (Markdown + JSON)
