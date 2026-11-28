# Portfolio notes: resume and interviews

Keep this updated as the project grows. **Only claim what's true right now**, and replace the
placeholders with real numbers as soon as you have them.

## Resume bullet (by stage)

**Now (v1)**
> Built **FirstPR**, an autonomous AI agent (Python, Claude API tool use, MCP, Docker) that finds
> beginner-friendly open-source issues, skips work others have already claimed, and **verifies
> each issue by installing and running the project inside a locked-down Docker sandbox** (no
> network, no host mounts, all capabilities dropped, CPU/memory/time limits) before writing a
> contributor brief. In one run it reproduced the reported bug and uncovered an extra side
> effect the issue's author had missed. Served both through a custom agent loop and as an MCP
> server; CI on Ubuntu and Windows.

**Short version (one line)**
> FirstPR: AI agent (Claude, MCP, Docker) that finds, sandbox-verifies and explains open-source
> issues for first-time contributors.

**Eval line (true as of 2026-11-28)**
> Built an evaluation harness on real fixed issues (pre-fix code, no access to the fix): on 25
> issues whose text didn't name the file, FirstPR's brief named a file the real fix changed in
> 22 of 25 (88%), at about a minute per issue.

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
It's read-only in v0. Every path is resolved and checked to stay inside the clone, repo names
are validated, git is called without a shell, and output sizes and turn counts are capped. For
running code, v1 uses Docker with no network and resource limits.

**What happens when a tool fails?**
Expected failures come back to the model as error results, so it can recover by trying another
repo or cloning first, instead of crashing the run.

**How do you know it's any good?**
(Before v3) Manual review of briefs. (After v3) An eval set of issues that were later fixed by a
merged PR: I check whether the brief pointed at the files the real fix touched.

**What would you do differently / next?**
Point at the [roadmap](roadmap.md): the sandbox, the eval suite, memory.

## Show, don't tell
- [ ] A GIF of a real run at the top of the README
- [ ] One real brief in `docs/examples/`
- [ ] A live demo link (v2)
- [ ] Pin the repo on your GitHub profile; set the description and topics
