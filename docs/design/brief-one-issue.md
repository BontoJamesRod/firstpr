# Design: brief one issue you already picked

**Status:** implemented · **Milestone:** after v3

## Problem

FirstPR only searches. But a common situation is the other way round: a developer has already
found an issue (a friend linked it, it's in a project they use, a "good first issue" they
bookmarked) and wants to know whether it's still open for them and how to start. Today they
have to hope the search finds that exact issue.

## Goal

Given one issue URL (and optionally who you are), run the same agent and get one brief for that
issue, or a clear explanation of why not (claimed, already fixed, too big).

## Design

- **One agent, a different task message.** `build_issue_task(issue_url, profile, language)`
  replaces `build_task` when `run_agent(issue_url=...)` is set. The system prompt and tools are
  unchanged, so every check still applies: `read_issue` for claims and linked PRs, the clone
  for real code, `submit_brief`'s grounding and merged-fix checks, the risky-command warnings.
- **The URL is validated and rebuilt.** Only `https://github.com/<owner>/<repo>/issues/<n>` is
  accepted, and the task embeds a canonical URL rebuilt from the parsed parts, never the raw
  text, so nothing else rides along into the prompt.
- **Saying no is a valid outcome.** If the issue is claimed, fixed by a merged PR, or too big for
  a newcomer, the agent submits no brief and explains why in its summary, with what to do instead
  (an unclaimed part, a question for the maintainers). A brief for taken work would send a
  beginner to duplicate someone else's PR.
- **Entry points:**
  - CLI: `firstpr brief <issue-url> [--profile "..."]`, with the same provider, model, effort,
    sandbox and output options as `find`
  - Web: an optional "Issue" field. When it's filled, the profile becomes optional and the
    brief count is fixed at one
  - Claude Code: the `brief_issue` MCP prompt and the `/brief-issue` slash command. One
    free-text argument, as with `find_issues` (Claude Code splits prompt arguments on spaces);
    the server pulls the URL out of it

## Non-goals

- Pull request URLs or issues outside github.com
- Briefing several given issues in one run

## Testing

Offline: URL validation and canonicalization, the task text, `run_agent` dispatch with a fake
client, the CLI command, the web request validation and the MCP prompt's URL extraction.
