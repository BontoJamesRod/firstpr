# Portfolio notes: resume and interviews

Keep this updated as the project grows. **Only claim what's true right now**, and replace the
placeholders with real numbers as soon as you have them.

## Resume bullet (by stage)

**Now (v1 + v2 + v3)**
> Built **FirstPR**, an autonomous AI agent (Python, Claude API tool use, MCP, Docker, FastAPI)
> that finds beginner-friendly open-source issues, skips work others have already claimed, and
> **verifies each issue against the real code**, reading it and running it inside a locked-down
> Docker sandbox, before writing a contributor brief. Ships as a CLI, an MCP server, and a live web
> app with streaming progress and per-visitor cost caps. On **100 real issues** later fixed by merged
> PRs, none of which gave the file away, its briefs found a file the real fix changed **90% of the
> time** (95% CI 83–94%), at about $0.30 and under a minute each. Nearly 600 tests, CI on Ubuntu
> and Windows.

**Short version (one line)**
> FirstPR: AI agent (Claude, MCP, Docker) that finds, verifies and explains open-source issues
> for first-time contributors; finds the right file in 90% of 100 real, already-fixed issues.

**Eval line (true as of 2026-12-23)**
> Built an evaluation harness on 100 real fixed issues from 78 projects in six languages (pre-fix
> code, no access to the fix): the agent's brief found a file the real fix changed in 90%, and its
> first-listed file was right in 82%. Used it to redesign the output: precision went from 63% to 79%.

**Keep these honest:** 90% is "found the right place in the code", not "solved the issue". Quote the
interval (83–94%) if asked. In 87 of the 100 the file is under "files to change"; in 3 it's only
under "read first".
**Don't use** the older lines ("23 of 25", "100% on 23 issues"): some of those issues named the
file, and a few answers were wrong. See [eval-results.md](eval-results.md).

**The better interview story is the correction itself:** "I had my own evaluation audited and it
was wrong in both directions. A few issues were too easy, and two of the three misses were bad
answer keys, not bad answers. So I switched to GitHub's own record of what closed each issue, wrote
a checker that re-verifies every case, and rebuilt the set."

## 30-second pitch
"New developers want to contribute to open source but don't know where to start, and 'good
first issue' labels are often stale or vague. FirstPR is an agent that searches for those
issues, actually clones the repo and reads the code to check the issue still makes sense, and
writes a brief: what's broken, which files to change, how to run the project, and how to approach
it."

## Questions you'll get, and your answers

**What makes it an agent and not just a script?**
The model chooses the next step. I give it tools (search, clone, list, read, grep, submit) and a
goal; it decides which issues to look at, which files to read, and when an issue isn't worth it.
See [architecture.md](architecture.md#the-agent-loop).

**How do you stop it from doing something dangerous?**
File access is read-only and every path is resolved and checked to stay inside the clone; repo
names are validated and git is called without a shell; output sizes and turn counts are capped.
Running code happens only in Docker: the repo is copied in (no mounts), network only for
installs, all capabilities dropped, CPU/memory/process limits, per-command timeouts. The public
web app never runs code at all and caps spend per run, per visitor and per day.

**How do you stop it from making things up?**
Prompts aren't enough, so `submit_brief` enforces it: every file a brief cites must exist in the
clone (or be marked as a new file), the issue URL must be a real issue in that repo, and an
issue can't be briefed twice. A failed check comes back to the model as an error it fixes. The
brief also says how it was verified: reproduced, tests run, or read only, with evidence.

**What happens when a tool fails?**
Expected failures come back to the model as error results, so it can recover by trying another
repo or cloning first, instead of crashing the run.

**How do you know it's any good?**
An eval set of closed issues with the merged PR that fixed them. The agent briefs each issue on
the commit *before* the fix, with issue search and the thread hidden so it can't look up the
answer, and I score whether the brief found the files the fix changed: 90 of 100. Extra files were the
weak spot, so I split the list into files to change and files to read: precision rose from 63% to 79%. The answer key matters as much as the agent: see the
correction story above.

**Why not just use a bigger prompt / a hosted agent?**
See [decisions.md](decisions.md): owning the loop let me add cost caps, streaming, a
stop-on-abandon rule, and the grounding checks above; caching the prompt prefix keeps long runs
cheap.

**What would you do differently / next?**
Score more than the files: are the setup steps and
the explanation right? Let the eval drive prompt changes instead of intuition. See the
[roadmap](roadmap.md).

## Show, don't tell
- [x] Screenshots of the web app and a real brief card in the README
- [ ] A GIF of a real live run at the top of the README
- [x] Real briefs in `docs/examples/` (three, one sandbox-verified)
- [x] A live demo link (v2): https://firstpr.onrender.com, running at $0 on a free model
- [ ] Pin the repo on your GitHub profile; set the description and topics
