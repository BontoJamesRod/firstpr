# Design: v3 evaluation suite

**Status:** implemented (`firstpr/evals.py`, `firstpr eval ...`) · **Milestone:** v3

## Problem

Hand-checking briefs (as in `docs/examples/`) proves FirstPR *can* be right, not *how often*.
To improve the prompt or tools, and to make honest claims, we need a number we can re-measure.

## Idea: issues with a known answer

Use issues that were **already fixed by a merged pull request**. The PR's changed files are the
"answer key". Give FirstPR the issue as it was, on the code **as it was before the fix**, and
check whether its brief points at the files the real fix changed.

```mermaid
flowchart LR
    S[Search closed<br/>good-first-issues] --> T[Timeline: merged PR<br/>that closed it]
    T --> P[PR: base commit +<br/>changed files]
    P --> D[(evals/dataset.jsonl)]
    D --> R[Run: agent briefs each issue<br/>on the base commit]
    R --> B[(runs/.../briefs.json)]
    B --> SC[Score vs changed files]
    SC --> M[results.md]
```

## Dataset (`firstpr eval build`)

One JSON line per case: repo, issue number/title/body, merged PR, `base_sha`, `gold_files`.

- Source: `is:issue is:closed reason:completed label:"good first issue" linked:pr language:X`
- The fixing PR: a merged PR from the issue's timeline whose body says "fixes/closes/resolves #N";
  if none says so, the only merged PR that references the issue
- `gold_files`: the PR's changed files minus tests, docs and changelogs, because the brief should
  point at the code to change. Cases with 0 or more than 5 gold files are skipped (not a
  beginner-sized fix, or nothing to score)
- `base_sha`: the PR's base commit, the code the contributor started from
- Costs about 3 core GitHub API requests per accepted case. Uses `GITHUB_TOKEN`, or `gh auth token`
  if the GitHub CLI is logged in; without either, GitHub allows 60/hour

## Run (`firstpr eval run`)

Each case runs the agent through **Claude Code headless** (`claude -p`), so it uses a Claude
subscription instead of a paid API key. Per case:

- A dedicated MCP server in **eval mode**: `clone_repo` checks out the pinned `base_sha`, and
  `search_issues` / `read_issue` are not offered (the thread and linked PRs would give the answer
  away). The issue title and body are put into the prompt instead
- `--strict-mcp-config --tools ""`: the agent gets only FirstPR's tools, none of Claude Code's own
  (no web, no shell), so it can't look the fix up
- `--output-format json` gives duration, turns and the cost Claude Code reports
- Sandbox off by default (`--sandbox` to turn it on): runs stay fast, and file targeting is what's
  scored

## Metrics (`firstpr eval score`)

Per case, comparing brief `relevant_files` with `gold_files` (paths normalized):

| Metric | Meaning |
|---|---|
| completed | the agent submitted a brief |
| **file hit** | at least one gold file is among the brief's files (the headline number) |
| recall | share of gold files the brief named |
| precision | share of the brief's files that are gold files |
| code precision | the same, counting only the brief's code files (tests, docs and changelogs are excluded by the same `is_code_file` rule as the gold files) |
| duration, turns, cost | from Claude Code's JSON output |

Results go to `results.json` and a Markdown table, `results.md`, in the run folder.

### Lesson from the first full run: separate easy from hard

The first 23-case run scored 23/23, but **18 of the 23 issue texts already named a file the fix
changed** ("the bug is in `parse.py`"). A hit there shows the agent read the issue, not that it
found the code. So every case is now tagged `gold_in_issue` (the issue text names a gold file
by path, or by a non-generic file name), the report shows the hit rate on the *unnamed* subset
separately, and `firstpr eval build --hard` builds a dataset of only unnamed issues
(`evals/dataset-hard.jsonl`). The hard set is the one to improve against.

Crashed runs (the agent never started: bad config, auth, launch errors) are reported but not
scored, so infrastructure problems don't look like agent misses.

### Growing the set (`firstpr eval grow`)

`grow` appends hard cases until the file holds `--target` of them. Each pass takes the
least-represented language (capped at a fair share of the target), reads two search pages
deeper than the last pass for that language, and saves what it found before the next pass. The
2-cases-per-repo cap counts the cases already in the file; issues checked and rejected are
remembered for the rest of the run, so they cost their 3 API calls once. A short search page
ends a language; ten refused lookups in a row end the run with an explanation (a token or
network that can't read repositories), instead of trying all 1,000 results.

## Known limitations (stated in every report)

- **Small sample.** Start with 10–30 cases; widen the confidence interval accordingly
- **Issue bodies are their current text.** A body edited after the fix could hint at it
- **One right answer assumed.** A brief can name a valid alternative file and still "miss"
- **Gold files are a heuristic** (tests/docs excluded by path patterns)
- Measures *finding the right code*, not the quality of the explanation or setup steps

## Testing

Offline: dataset building against a fake GitHub (`httpx.MockTransport`), scoring on fixed briefs,
and the runner with a fake `claude` process. No network, no subscription usage in CI.
