> **Example output from a real FirstPR run** (2026-11-28, Claude Code + `firstpr` MCP server
> with the `read_issue` tool, profile: "beginner who knows Python, 1 issue"). The brief below is
> unedited.
>
> **What this run shows:** the agent read each candidate's thread before cloning. It dropped
> `deepinv#899` because two people had claimed it and two earlier PRs had been closed. It also
> found the repo's `AGENTS.md` AI policy and told the developer to write the test themselves.
>
> **Human check afterwards:** the cited docstring (line 22), baseline draw (line 45), burst line
> (line 73), existing test pattern (line 60) and AI policy (AGENTS.md line 21) are all correct.
# Add exact burst-offset coverage for generate_stream

**Repo:** [selimfirat/pysad](https://github.com/selimfirat/pysad) · **Issue:** https://github.com/selimfirat/pysad/issues/1176 · **Difficulty:** ★☆☆☆☆

## Why it fits you
You only need plain Python and a little NumPy: you add one pytest test to one file and change no library code. The function under test is 77 lines long, and the test file next to it already shows the exact pattern you need (rebuilding the baseline from a seeded RandomState).

## What's going on
`pysad.utils.generate_stream` (pysad/utils/synthetic.py) builds a labeled stream. It first draws every normal row with `rng.standard_normal((num_instances, num_features))` (line 45), then places anomalies. Per its docstring (line 22), a burst is `burst_length` consecutive rows that all share ONE offset of length `magnitude`. The code does this at line 73, `X[place(burst_length)] += magnitude * direction()`, where one direction vector is broadcast across the slice. The tests in tests/utils/test_synthetic.py only check shapes, label counts, seeding, and that anomalies sit far from the median. If the line were changed to draw a separate direction for each row, every existing test would still pass. The issue asks for one test that pins the documented behavior exactly. The issue is fresh (opened 2026-11-27), with no comments, assignees, or linked PRs.

## Files to look at
- `pysad/utils/synthetic.py`
- `tests/utils/test_synthetic.py`
- `AGENTS.md`

## Get it running
1. Fork and clone selimfirat/pysad, then create a branch named after the issue, e.g. `test/1176-burst-offset` (AGENTS.md asks for the issue number in the branch name).
2. Install for development: `pip install -e . --group dev` (needs pip 25.1+) or `uv sync --group dev`.
3. Run the existing tests for this module: `pytest tests/utils/test_synthetic.py`.
4. Before you push, run the linters, formatter and mypy: `pre-commit run --all-files`.

## Suggested approach
1. Add a new test, e.g. `test_generate_stream_burst_shares_one_offset`, to tests/utils/test_synthetic.py. Follow the file's style: import `generate_stream` inside the test function.
2. Call `generate_stream` with `num_points=0`, `num_drifts=0`, `num_bursts=1`, a small `num_instances`/`num_features`, a fixed `magnitude` and `random_state=0`.
3. Rebuild the normal baseline as `np.random.RandomState(0).standard_normal((num_instances, num_features))`. This works because line 45 draws X before anything else; `test_generate_stream_without_anomalies` uses the same trick. Then `offsets = X - baseline`.
4. Assert that the labeled rows (`np.flatnonzero(y)`) form one consecutive run of length `burst_length` (e.g. `np.diff(idx)` is all 1).
5. Assert that every offset row in that run equals the first one (`np.testing.assert_allclose`), that its norm equals `magnitude`, and that offsets on rows where `y == 0` are exactly zero.
6. Sanity check: temporarily change line 73 to add a different direction to each row, confirm your new test fails, then revert. Open the PR with a conventional-commit title such as `test: cover exact burst offset in generate_stream`.

## Open questions
- The issue says to recreate the baseline with 'an independent RandomState draw'. I read this as `np.random.RandomState(seed).standard_normal(...)`, matching the existing no-anomaly test. A quick comment on the issue could confirm this is what the maintainer means.
- I did not run the test suite, so I have not checked that floating-point addition leaves normal rows bit-identical. It should, because zero offset means nothing is added to those rows, but use assert_allclose for the burst rows.
- AGENTS.md has a strict AI policy: fully agent-generated contributions are closed, and AI text must be marked. Write and review the test yourself.
