# Design decisions

A short record of *why* things are the way they are. Add a new entry whenever you make a choice
someone might question later. These also make good interview answers.

## 001: Own the agent loop instead of using a hosted agent service
**Decision:** Use the Anthropic SDK's tool runner in our own Python process, not Claude Managed
Agents.
**Why:** The point of the project is to show we understand how agents work: tool design, the
loop, errors and guardrails. Owning the loop also keeps the tools local (git, disk, Docker).
**Trade-off:** We host and sandbox everything ourselves. Revisit for the hosted web demo (v2).

## 002: Read-only first, run code later
**Decision:** v0 can only read code; running code waits for a proper sandbox (v1).
**Why:** Cloned repos are untrusted code. Running them on the developer's machine without
isolation would be a real security hole.

## 003: Plain functions as tools, docstrings as prompts
**Decision:** Each tool is a typed Python function with `@beta_tool`.
**Why:** The schema is generated from type hints, so it never drifts from the code, and the
functions can be unit-tested without calling the model.

## 004: Expected failures become `ToolError`, not crashes
**Decision:** Clone failures, bad paths and HTTP errors are returned to the model as error
results.
**Why:** Agents recover well when they're told what went wrong ("not cloned yet, call
clone_repo first"). A crash throws away the whole run.

## 005: Structured output through a `submit_brief` tool
**Decision:** The model hands in each brief by calling a tool with typed fields, instead of
writing free text that we parse.
**Why:** Reliable structure, one brief per call, and the same data can be written as Markdown
and JSON.

## 006: GitHub REST API instead of the GitHub MCP server (for now)
**Decision:** Call `api.github.com/search/issues` directly with `httpx`.
**Why:** Only one endpoint is needed, it needs no token for public data, and there's one fewer
moving part. Switching to the GitHub MCP server later is an option if we need many more GitHub
operations.

## 020: Look setup commands up in the clone, and don't let the model say what it ran
**Decision:** `setup_check.py` compares install options, requirements files, scripts and make targets
with the clone. On the web, FirstPR writes the closing summary when there are briefs.
**Why:** After 019 a live run did open the README, which only covered installing the released package,
and still used `.[dev]`, which didn't exist. Its summary also said the tests had been run; nothing had.
**Checked:** on 89 setup lists Claude wrote in the evals, it flagged 6, each a command missing from
that version of the project. It catches the made-up commands in all three live briefs that had one.
**Then:** a live run kept a `requirements.txt` that doesn't exist although the README said `uv sync --extra
dev`. So the docs' own commands are now quoted, to the model and next to the warning in the brief. Lines
that pipe, download or use sudo are never quoted: a stranger's README shouldn't speak through us.
**Trade-off:** It only knows common tools, and stays silent when unsure. A brief can now be sent back up
to three times, once per reason.

## 019: Check that setup docs were opened, not that the commands are right
**Decision:** `submit_brief` sends a brief back once when it has setup steps but no README or setup
file of that project was read. The second time it is accepted, with a warning in the brief.
**Why:** Both live test searches on the free model invented setup commands, although the prompt says
to read the docs. Whether a file was opened is a fact we can check; whether a command works isn't,
without running it.
**Trade-off:** Opening a README doesn't guarantee good steps. Commands found with `search_code` don't
count as reading, so a careful brief can be sent back needlessly, once.

## 018: Under a small context limit, remember the steps, not only the newest results
**Decision:** When old results are trimmed, the task message lists the calls made so far, and the
start of the last issue read stays. Repeated calls are pointed out, not blocked.
**Why:** A live run on Groq forgot its work and restarted until its 30 steps were gone. Not blocked,
because a trimmed file sometimes has to be read again.
**Trade-off:** up to 1,200 characters of a tight budget. The list holds only the model's own calls;
issue text stays in a tool result, so strangers' words never join the instructions.

## 017: Two file lists in a brief, and a check that ties one to the steps
**Decision:** `submit_brief` takes `files_to_change` and `files_to_read`, and sends a brief back once
if a file to change isn't mentioned in any suggested step.
**Why:** One list, `relevant_files`, held both kinds, so beginners couldn't tell what to edit, and 110 of
the 266 code files in it weren't in the real fix. Asking for a shorter list had changed nothing: the
agent needs somewhere to put a file that's useful but doesn't change.
**Trade-off:** one more required field for small models. The check asks once, then accepts, and a
brief that was sent back is saved anyway if the run ends first.
See [design/files-to-change.md](design/files-to-change.md).

## 016: Evals take the answer from GitHub's closing record, and drop what's unclear
**Decision:** A case's answer key is the one merged pull request GitHub records as closing the
issue. No such PR, or several: no case. `firstpr eval check` re-verifies a dataset at any time.
**Why:** The first version took a merged PR that mentioned the issue. Two of the hard set's three
"misses" were wrong answers, not wrong briefs, and nothing in the results showed it. A smaller set
with certain answers beats a bigger one with some guessed.
**Trade-off:** about 1 in 10 candidates is dropped as unclear, and it needs a (free) GitHub token.
Issues that take several PRs are missing from the set, so it leans towards single-PR fixes, which
is what a first contribution is.

## 015: Flag risky setup commands instead of blocking them
**Decision:** `submit_brief` adds a ⚠️ open question for steps like `curl ... | sh`,
`base64 -d | sh`, PowerShell `iex` of a download, or `rm -rf ~`, rather than rejecting the
brief.
**Why:** a brief's setup steps are written by a model that read untrusted text (issues,
comments, READMEs), and its readers are beginners who will paste them. But some of these
patterns are how real projects install (rustup), so a hard block would reject correct briefs.
A visible warning makes the reader check the source, which is the habit we want them to learn.

## 014: Reject briefs that ignore a merged fix
**Decision:** Before accepting a brief, `submit_brief` asks GitHub for merged pull requests that
reference the issue. If there are any, the brief must name each one (and say what's left), or
it's rejected and the model has to drop the issue.
**Why:** Found on the live demo: a free model briefed `CurvineIO/curvine#2149`, whose fix (PR
#2179) had been merged two weeks earlier without anyone closing the issue. Sending a beginner to
finished work is the worst thing a brief can do, and a prompt rule depends on the model noticing.
A code check doesn't.
**Why not reject outright:** umbrella issues stay open after one part is merged (like
`pytorch/ignite#3940`). Naming the PR shows the model saw it and explains what remains.
**Trade-offs:** one GitHub request per brief. Skipped in eval mode, where every issue has a merged
fix by construction and the lookup would leak it, and never blocks when GitHub can't answer.

## 013: A second agent loop for free-tier providers
**Decision:** Add an OpenAI-compatible loop (`providers.py`, plain httpx) next to the Claude
tool runner, so `find` and `web` run on Gemini, Groq or OpenRouter keys.
**Why:** A paid key shouldn't be the price of trying FirstPR or hosting its demo. One protocol
covers several free tiers, and it reuses the `@beta_tool` objects from `make_tools()` (their
schema maps directly onto OpenAI functions), so no tool is defined twice.
**Details that matter:** Gemini attaches thought signatures to tool calls, so assistant messages
are sent back nearly verbatim; free tiers return 429 often, so requests back off and honor
`Retry-After`; the Anthropic SDK's `Invalid arguments` error is expanded to name the bad
fields, because weaker models need that to fix a call. Models are picked from the provider's own
list rather than hard-coded, since free model names change every few months.
**Trade-offs:** Claude-only features (adaptive thinking, effort, caching, refusal fallback) don't
apply there, and briefs are likely weaker; the eval suite can measure by how much.

## 012: Check briefs against the clone before accepting them
**Decision:** `submit_brief` verifies that every path in a brief's file lists exists in the cloned repo,
that `issue_url` is a GitHub issue in the same repo, and that the issue wasn't already briefed.
Paths for files the fix would create are allowed when marked `(new)`.
**Why:** "Only cite files you actually opened" was a prompt rule; now it's enforced. A brief
that sends a beginner to a file that doesn't exist is worse than no brief. Rejections come back
as `ToolError`, so the model corrects itself instead of the run failing.
**Trade-off:** one extra turn when the model slips. The eval scorer already strips `(new)` and
line numbers, so scores are unaffected.

## 011: Server-Sent Events and in-memory state for the web app
**Decision:** The web app streams progress over SSE from one process that keeps runs in a dict.
**Why:** Progress only flows server to browser, SSE passes through every proxy, and
`EventSource` reconnects by itself (resuming via `Last-Event-ID`). A demo doesn't need a
database or a job queue yet.
**Trade-offs:** a restart drops running jobs; one process caps how many runs can happen at once
(also a cost control). Moving to Redis + a worker is the path if it ever needs to scale.

## 010: Cache the prefix, and let the cache follow the conversation
**Decision:** In `firstpr find`, put an explicit cache breakpoint on the system prompt (which
also covers the tools, since they render first) and turn on top-level automatic caching.
**Why:** An agent loop resends the whole conversation every turn. Without caching, a 30-turn
run pays full input price for the same early turns 30 times. Cache reads cost 5% of the input
price; writes cost 1.25x once.
**Keep it working:** the system prompt and tool list must stay byte-identical within a run.
Don't put timestamps or per-run values in `SYSTEM_PROMPT`; put them in the first user message.
Check `cache_read_tokens` in the cost line: if it stays 0, something in the prefix is changing.

## 009: Evaluate against real fixes, through Claude Code
**Decision:** Score briefs against issues that a merged PR already fixed: does the brief name a
file the fix changed? Run the agent through `claude -p` (headless Claude Code).
**Why:** The fix is an objective answer key that needs no human labelling, and file targeting is
the part of a brief a beginner most needs to be right. `claude -p` runs on a Claude
subscription, so evals need no paid API key.
**Leak controls:** the clone is pinned to the PR's base commit, issue search and the issue thread
(which links the fix) are hidden, and Claude Code's own tools (web, shell) are switched off.
**Trade-offs:** small samples (reported with 95% intervals); only one "right" answer per issue;
evals spend subscription usage, so they're run on demand, never in CI.

## 008: Ship the tools as an MCP server, too
**Decision:** Add `firstpr mcp`, which serves the same six tools and the system prompt over
the Model Context Protocol, so Claude Code (on a Claude subscription) can run the agent.
**Why:** The API is billed per token, separately from a Claude subscription. MCP gives a free
way to run and develop the agent, and it makes FirstPR usable from any MCP client.
**How we avoid duplication:** both backends register the *same* Python functions; only the
loop differs.
**Trade-off:** In backend A, Claude Code owns the loop, so `--effort`, `max_iterations` and
the cost line apply only to backend B. A subscription can't serve a public web app, so v2
still needs the API or another provider.

## 007: Model and settings
**Decision:** `claude-opus-5-5`, adaptive thinking, effort exposed as `--effort`, server-side
refusal fallback.
**Why:** Effort is the cleanest single dial between cost and quality. The fallback keeps a run
going if one step is declined.
