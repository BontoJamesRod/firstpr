# Portfolio notes: resume and interviews

Keep this updated as the project grows. **Only claim what's true right now**, and replace the
placeholders with real numbers as soon as you have them.

## Resume bullet (by stage)

**Now (v1 + v2 + v3)**
> Built **FirstPR**, an autonomous AI agent (Python, Claude API tool use, MCP, Docker, FastAPI)
> that finds beginner-friendly open-source issues, skips work others have already claimed, and
> **verifies each issue against the real code**, reading it and running it inside a locked-down
> Docker sandbox, before writing a contributor brief. On a **23-issue evaluation** built from
> issues later fixed by merged PRs, its briefs named a file the real fix changed in **100% of
> cases** (95% CI 86–100%; first-listed file right 96% of the time), at about **$0.26 per issue**.
> Ships as a CLI, an MCP server, and a web app with live streaming and per-visitor cost caps;
> CI on Ubuntu and Windows.

**Short version (one line)**
> FirstPR: AI agent (Claude, MCP, Docker) that finds, verifies and explains open-source issues
> for first-time contributors; 100% file-hit rate on a 23-issue eval.

**Eval line (true as of 2026-11-28; the stronger claim, use this one)**
> Built an evaluation harness on real fixed issues (pre-fix code, no access to the fix): on 25
> issues whose text didn't name the file, FirstPR's brief named a file the real fix changed in
> 23 of 25 (92%), and its first-listed file was right 84% of the time, at about a minute per issue.

**Keep these honest:** the sets are small (say "25 issues", and quote the interval if asked).
On the easy set, 18 of the 23 issues already named the file, which is why the hard set exists.
Grow the sets before quoting bigger claims. Say "deployed" only once the public link exists.

**Numbers to have ready** (from [eval-results.md](eval-results.md)): hard set 23/25 strict
(24/25 with folder credit for newly created files), 84% top-1; easy set 23/23 file hits, 96%
top-1, 92% mean recall, 61% mean precision, median 51 s per issue, $6.07 total.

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
answer, and I score whether the brief named the files the fix changed. 23/23 so far; precision
(61%) is the weak spot: it names extra files. That's the next thing to improve.

**Why not just use a bigger prompt / a hosted agent?**
See [decisions.md](decisions.md): owning the loop let me add cost caps, streaming, a
stop-on-abandon rule, and the grounding checks above; caching the prompt prefix keeps long runs
cheap.

**What would you do differently / next?**
Raise precision (briefs name extra files) and measure it on a bigger, harder eval set; deploy
the web demo; then let the eval drive prompt changes instead of intuition. See the
[roadmap](roadmap.md).

## Show, don't tell
- [x] A screenshot of the web app in the README (replaying a real brief)
- [ ] A GIF of a real live run at the top of the README
- [x] Real briefs in `docs/examples/` (three, one sandbox-verified)
- [ ] A live demo link (v2): the app and deploy config are ready; needs a Render account + API key
- [ ] Pin the repo on your GitHub profile; set the description and topics
