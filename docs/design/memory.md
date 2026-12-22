# Design: memory (don't brief the same issue twice)

**Status:** implemented (`firstpr/memory.py`) · **Milestone:** after v3

## Problem

Every run starts from zero. In real runs the agent re-found issues it had already briefed (for
example `pytorch/ignite#3940` came back in a later run, and the agent spent turns on it before
noticing). Users also can't say "not this one" and have it stick.

## Goal

A small local record of issues FirstPR has already handled, so that:

1. `search_issues` marks issues that already have a brief (and how long ago), and the agent
   skips them unless the user asks again
2. The user can mark a brief as **taken** (they're working on it) or **rejected** (not for
   them), and those issues stop showing up as candidates

## Non-goals

- Learning preferences or ranking from feedback (a later step, once there's enough data)
- Syncing between machines

## Design

- Storage: one JSON file, `~/.firstpr/memory.json`. Small, readable, easy to delete.
  ```json
  {"issues": {"pytorch/ignite#3940": {"status": "briefed", "at": "2026-11-28T01:46:00",
                                      "brief": "briefs/20261128-014624/01-....md"}}}
  ```
  Status is one of `briefed`, `taken`, `rejected`.
- Written by `submit_brief` (status `briefed`) in both backends; never written in eval mode, so
  evals stay independent.
- Read by `search_issues`: each result gets a line like
  `memory: already briefed 2 days ago` or `memory: rejected by the user`, and the summary at the
  top says how many results were already known. Results aren't hidden, so the agent can still
  explain what it skipped.
- **Repo feedback (the learning step):** a new issue from a repo where the user marked issues
  before gets a line like `repo memory: you took 1 issue(s) here before (familiar codebase); you
  rejected 2 issue(s) here before`. The system prompt tells the agent to favor repos the user
  took work in and to prefer other repos over ones they rejected. Plain `briefed` entries don't
  count: a brief alone says nothing about what the user wanted.
- CLI: `firstpr memory list`, `firstpr memory mark <owner/name#N> taken|rejected|forget`.
- Writes are atomic (write to a temp file, then rename), so a crash can't corrupt the file, and
  take a lock file, so a CLI run and the MCP server can't undo each other's entries.
- A file that can't be read (a stray comma from hand-editing) is renamed to `memory.json.bad-<time>`
  before a new one is started; it used to be overwritten.
- `FIRSTPR_MEMORY=off` disables it.

## Testing

Offline: record/read round-trip, atomic write, search output annotations with a fake GitHub,
eval mode leaves memory untouched, CLI mark/list/forget.
