# Portfolio notes: resume and interviews

Keep this updated as the project grows. **Only claim what's true right now**, and replace the
placeholders with real numbers as soon as you have them.

## Resume bullet (by stage)

**Now (v1 + v2 + v3)**
> Built **FirstPR**, an autonomous AI agent (Python, Claude API tool use, MCP, Docker, FastAPI)
> that finds beginner-friendly open-source issues, skips work others have already claimed, and
> **verifies each issue against the real code**, reading it and running it inside a locked-down
> Docker sandbox, before writing a contributor brief. Ships as a CLI, an MCP server, and a live web
> app with streaming progress and per-visitor cost caps; nearly 600 tests, CI on Ubuntu and Windows.

**Short version (one line)**
> FirstPR: AI agent (Claude, MCP, Docker) that finds, verifies and explains open-source issues
> for first-time contributors, with an evaluation suite built on real merged fixes.

**Eval line: wait for the 100-case run.** Until then, the only number that holds up is 14 of 15
issues (95% CI 70–99%), which is too small a sample to lead with. **Don't use** the older lines
("23 of 25", "100% on 23 issues"): some of those issues named the file, and a few answers were
wrong. See the correction in [eval-results.md](eval-results.md).

**The better interview story is the correction itself:** "I had my own evaluation audited and it
was wrong in both directions. A few issues were too easy, and two of the three misses were bad
answer keys, not bad answers. So I switched to GitHub's own record of what closed each issue, wrote
a checker that re-verifies every case, and rebuilt the set."

## 30-second pitch
"New developers want to contribute to open source but don't know where to start, and 'good
first issue' labels are often stale or vague. FirstPR is an agent that searches for those
issues, actually clones the repo and reads the code to check the issue still makes sense, and
writes a brief: what's broken, which files to open, how to run the project, and how to approach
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
answer, and I score whether the brief named the files the fix changed. Precision on code files
(64%) is the weak spot: it names extra files. The answer key matters as much as the agent: see the
correction story above.

**Why not just use a bigger prompt / a hosted agent?**
See [decisions.md](decisions.md): owning the loop let me add cost caps, streaming, a
stop-on-abandon rule, and the grounding checks above; caching the prompt prefix keeps long runs
cheap.

**What would you do differently / next?**
Raise precision (briefs name extra files), and score more than the files: are the setup steps and
the explanation right? Let the eval drive prompt changes instead of intuition. See the
[roadmap](roadmap.md).

## Show, don't tell
- [x] Screenshots of the web app and a real brief card in the README
- [ ] A GIF of a real live run at the top of the README
- [x] Real briefs in `docs/examples/` (three, one sandbox-verified)
- [x] A live demo link (v2): https://firstpr.onrender.com, running at $0 on a free model
- [ ] Pin the repo on your GitHub profile; set the description and topics
