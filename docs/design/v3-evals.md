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
    S[Search closed<br/>good-first-issues] --> T[GitHub's record:<br/>the PR that closed it]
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
- The fixing PR: what GitHub records as closing the issue (GraphQL `ClosedEvent.closer` and
  `closedByPullRequestsReferences`). Skipped when that's no merged PR (closed by hand), or several.
  Without a token there's no GraphQL; then a merged PR has to say it closes the issue (title or
  body), or be the only merged PR that mentions it
- `gold_files`: the PR's changed files minus tests, docs, changelogs and lockfiles, because the
  brief should point at the code to change. Cases with 0 or more than 5 gold files are skipped (not
  a beginner-sized fix, or nothing to score), and so are PRs with more than 100 files. A renamed
  file is listed by its name before the fix
- `base_sha`: the PR's base commit, the code the contributor started from
- Costs one GraphQL request per candidate with a token (`GITHUB_TOKEN`, or a logged-in GitHub CLI);
  about 3 REST requests without, out of 60 an hour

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
  scored. When on, it has no network, because the agent could download the fix
- `--jobs N` runs N cases at once
- `run.json` in the run folder records the model, prompt variant and sandbox. `--resume` uses those
  and refuses different ones, so one folder is one setup. Cases are only ever added to a run

## Metrics (`firstpr eval score`)

Per case, comparing the brief's `files_to_change` with `gold_files` (paths normalized). A fix file
listed only under `files_to_read` is a miss, and is counted. Briefs from before the two lists have
`relevant_files`, which is scored the same way:

| Metric | Meaning |
|---|---|
| completed | the agent submitted a brief |
| **file hit** | at least one gold file is among the brief's files (the headline number) |
| recall | share of gold files the brief named |
| precision | share of the brief's files that are gold files |
| code precision | the same, counting only the brief's code files (tests, docs and changelogs are excluded by the same `is_code_file` rule as the gold files) |
| duration, turns, cost | from Claude Code's JSON output |

Results go to `results.json` and a Markdown table, `results.md`, in the run folder.

### Lesson from the review: check the answer key

The first hard set had three misses, and it looked like the agent's weak spot. Two of them were
ours. For `flint#3271` the stored answer was PR 4063, which only mentioned the issue; GitHub
records PR 4100 as closing it. `lenis#215` was closed by hand, with no fixing PR at all. And five
other issues gave the file away in a form the label didn't catch (`iris.plot.fill_betweenx`,
`locales/{ar,hi,ta,te}.json`). So the numbers were too low and too high at the same time.

`firstpr eval check` now looks every answer up again, applies today's rules, and lists what
changed; `--fix` rewrites the dataset. Run it after changing a rule. On the first 50 hard cases it
dropped 13 and corrected 2.

### Lesson from the first full run: separate easy from hard

The first 23-case run scored 23/23, but **18 of the 23 issue texts already named a file the fix
changed** ("the bug is in `parse.py`"). A hit there shows the agent read the issue, not that it
found the code. So every case is now tagged `gold_in_issue`: the issue gives a gold file away by
path or part of it, by a non-generic file name, by module path (`iris.plot`), or by a distinctive
name it shares with the file (`UserMenu`, `batch_convert`). When in doubt it counts as given away,
because calling an easy issue hard would inflate the number that matters. The report shows the hit rate on the *unnamed* subset
separately, and `firstpr eval build --hard` builds a dataset of only unnamed issues
(`evals/dataset-hard.jsonl`). The hard set is the one to improve against.

Runs that never got to work (login, launch errors, the usage limit) are reported but not scored,
so infrastructure problems don't look like agent misses. A timeout, or a failure after the agent
had started working, **is** a miss: leaving those out could only make the score look better. They
aren't re-run on `--resume` either, because a second try only for failures isn't a fair one.

### Growing the set (`firstpr eval grow`)

`grow` appends hard cases until the file holds `--target` of them. Each pass takes the
least-represented language (capped at a fair share of the target), reads two search pages
deeper than the last pass for that language, and saves what it found before the next pass. The
2-cases-per-repo cap counts the cases already in the file; issues checked and rejected are kept in
`<dataset>.rejected.json` (not committed), so a later run doesn't pay to reject them again. A short search page
ends a language; ten refused lookups in a row end the run with an explanation (a token or
network that can't read repositories), instead of trying all 1,000 results.

## Known limitations (stated in every report)

- **Samples are samples.** Even 100 cases leave an interval of several points either way
- **Issue bodies are their current text.** A body edited after the fix could hint at it
- **One right answer assumed.** A brief can name a valid alternative file and still "miss"
- **Gold files are a heuristic** (tests/docs excluded by path patterns)
- Measures *finding the right code*, not the quality of the explanation or setup steps

## Testing

Offline: dataset building against a fake GitHub (`httpx.MockTransport`), scoring on fixed briefs,
and the runner with a fake `claude` process. No network, no subscription usage in CI.
