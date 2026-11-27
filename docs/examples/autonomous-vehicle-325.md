> **Example output from a real FirstPR run** (2026-11-28, Claude Code + `firstpr` MCP server
> with the Docker sandbox, profile: "beginner who knows Python, 1 issue"). The brief below is
> unedited.
>
> **What this run shows:** the agent skipped three issues that already had open PRs or several
> claimants, installed the project in the sandbox, ran the tests (11 passed), and then
> **found a side effect the issue doesn't mention**: `KdTree` sorts its input list in place,
> so building it inside the loop reorders the list being iterated and one of 31 points is never
> used as a cluster centre.
>
> **Human check afterwards:** every cited line is correct (detector lines 85-98, `kd_tree.py`
> line 59). Reproduced independently with a separate script in the sandbox on the project's own
> test data: `points: 31 | clusters: 30`, `caller list reordered: True`.
# Build the kd-tree once and drop the unused queue in the L-shape segmentation

**Repo:** [ShisatoYano/AutonomousVehicleControlBeginnersGuide](https://github.com/ShisatoYano/AutonomousVehicleControlBeginnersGuide) · **Issue:** https://github.com/ShisatoYano/AutonomousVehicleControlBeginnersGuide/issues/325 · **Difficulty:** ★☆☆☆☆ · **Verified:** ✅ bug reproduced in a sandbox

## Why it fits you
A small pure-Python refactor of one ~25-line function: loops, sets and a class constructor, with no maths needed. Existing tests tell you right away whether behaviour changed. The repo is built for beginners: you claim an issue with `/claim`, and the maintainer promises a first reply within 48h.

## What's going on
`LShapeFittingDetector._adaptive_range_segmentation()` (src/components/detection/l_shape_fitting/l_shape_fitting_detector.py, lines 62-106) groups lidar points into small clusters: for each point it finds all neighbours within an adaptive radius and makes that neighbourhood one cluster. `_merge_clusters()` then joins clusters that overlap. The function has two problems. (1) It calls `KdTree(point_cloud)` inside the loop (line 98), so it rebuilds the same tree for every point. (2) It puts each point into a `deque` and pops it right away (lines 85-92), so the queue and the `while` loop do nothing. A third thing the issue doesn't mention, confirmed in the sandbox: `KdTree._build_tree` (kd_tree.py line 59) sorts the list passed to it *in place*. Building the tree inside `for point in point_cloud` reorders the list while the loop is running over it. On the test's 31-point cloud, one point is never used as a cluster centre (30 builds, 30 clusters), and the caller's list comes back reordered. The final rectangle is still correct, because that point falls inside its neighbours' clusters.

## Files to look at
- `src/components/detection/l_shape_fitting/l_shape_fitting_detector.py`
- `src/components/search/kd_tree/kd_tree.py`
- `test/test_l_shape_fitting_detector.py`
- `HOWTOCONTRIBUTE.md`
- `run_test_suites.sh`

## Get it running
1. Comment `/claim` on the first line of a comment on issue #325 to be auto-assigned (HOWTOCONTRIBUTE.md: open a PR only after you are assigned)
2. git clone your fork; python -m venv .venv and activate it (Python 3.11-3.15 supported, 3.14 recommended)
3. pip install -r requirements.txt (for this change, numpy matplotlib scipy pytest is enough)
4. MPLBACKEND=Agg python -m pytest test/test_l_shape_fitting_detector.py test/test_point_cloud_rectangle_fitting.py test/test_kd_tree.py -q   (expect 11 passed)
5. Before the PR, run the full suite: `. run_test_suites.sh` (it just runs pytest)

## Suggested approach
1. Before the `for` loop, build the tree once: `tree = KdTree(list(point_cloud))`. Passing a copy (`list(...)`) stops the in-place sort from reordering the caller's list.
2. Delete `points_queue`, the `while` loop and `popleft`. For each point, compute `seg_rng_th` as now, call `tree.search_neighbor_points_within_r(point, r=seg_rng_th)` and append `set(neighbor_points)` to `clusters_list`. Each point is visited exactly once, so `points_checked` is no longer needed either.
3. Remove `from collections import deque` (line 16). It is only used in this function in this file.
4. Update the docstring to say there is one neighbourhood cluster per point, merged later by `_merge_clusters()`.
5. Run the two test files named in the issue without changing them. The cluster count goes from 30 to 31 on the test cloud, but the merged rectangle is identical.
6. PR description: write `Closes #325`, say how you checked it, and attach before/after last-frame images of a simulation that uses the detector. The PR_Evidence check requires them for `src/` changes. The point cloud rectangle fitting simulation under src/simulations/perception is a good one to use.

## Evidence
```text
Sandbox python:3.12-slim.
$ pip install numpy matplotlib scipy pytest
$ MPLBACKEND=Agg python -m pytest test/test_l_shape_fitting_detector.py test/test_point_cloud_rectangle_fitting.py test/test_kd_tree.py -q
11 passed in 12.81s

Instrumented the current code on the test's L-shape cloud (wrapped KdTree.__init__ to count builds, spied on search_neighbor_points_within_r):
points 31 KdTree builds 30 clusters 30
caller list reordered: True
points never used as a cluster centre: 1

Monkeypatched a build-once version (tree = KdTree(list(pc)); one neighbourhood set per point) and compared with the original:
new clusters 31
rectangles 1 1
same contour True
```

## Open questions
- The cluster count changes (30 → 31 on the test cloud) because the old loop skipped one point. Mention this in the PR so the reviewer isn't surprised. The final rectangles are unchanged.
- `robust_least_squares_detector.py` in the same folder also imports `deque` and `KdTree` and may have the same pattern. I didn't open it, and the issue says to keep the change inside one function. Ask the maintainer whether it should be a separate issue.
- Which simulation the maintainer prefers for the before/after images: I didn't confirm which simulation scripts use LShapeFittingDetector.
