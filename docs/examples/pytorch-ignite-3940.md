> **Example output from a real FirstPR run** (2026-11-28, Claude Code + `firstpr` MCP server,
> profile: "beginner comfortable with Python, 1 issue"). The brief below is unedited.
>
> **Human check afterwards:** every file, line number, code pattern and setup step in it was
> checked against the repo and is correct. The issue's 3 comments, which the agent couldn't read,
> show contributors claiming KL/JS divergence, entropy/loss and MMD/HSIC. MeanSquaredError was
> still unclaimed, so the suggested first PR was valid.
# fp16 overflow and bf16 precision loss in metrics when receiving half-precision tensors.

**Repo:** [pytorch/ignite](https://github.com/pytorch/ignite) · **Issue:** https://github.com/pytorch/ignite/issues/3940 · **Difficulty:** ★★☆☆☆

## Why it fits you
A small, well-scoped Python change in a popular, active project (4.8k stars, labeled good first issue, opened 2026-11-20). The maintainers have already fixed the same bug in three other metrics, so you have a working pattern and test to copy, and you don't need deep ML knowledge.

## What's going on
If a model outputs float16 or bfloat16 tensors, some Ignite metrics do their math in that low precision: fp16 overflows to inf/nan and bf16 silently loses precision. Some metrics are already fixed: KLDivergence (ignite/metrics/kl_divergence.py lines 101-102), JSDivergence and Perplexity cast half-precision inputs to float32 first. MeanSquaredError is still affected. In ignite/metrics/mean_squared_error.py, update() (lines 76-80) computes torch.pow(y_pred - y, 2) and torch.sum(...) in the input dtype, then moves the result into the float32 accumulator with .to(self._device). A large fp16 batch therefore overflows before the result ever reaches float32. RootMeanSquaredError subclasses MeanSquaredError (ignite/metrics/root_mean_squared_error.py), so fixing MSE fixes RMSE too. A good first PR is to fix MSE and RMSE only, rather than the whole umbrella issue.

## Files to look at
- `ignite/metrics/mean_squared_error.py`
- `ignite/metrics/kl_divergence.py`
- `ignite/metrics/root_mean_squared_error.py`
- `tests/ignite/metrics/test_kl_divergence.py`
- `tests/ignite/metrics/test_mean_squared_error.py`

## Get it running
1. Fork and clone pytorch/ignite, then create a virtualenv (Python 3.10+)
2. pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
3. pip install -e . && pip install -r requirements-dev.txt
4. pre-commit install  (the repo's devcontainer runs exactly these steps)
5. pytest tests/ignite/metrics/test_mean_squared_error.py tests/ignite/metrics/test_root_mean_squared_error.py -q
6. Read CONTRIBUTING.md for the PR and code-style rules

## Suggested approach
1. Comment on issue #3940 that you'd like to take MeanSquaredError/RootMeanSquaredError, so you don't duplicate another contributor's work
2. Write a failing test first: copy test_low_precision_inputs from tests/ignite/metrics/test_kl_divergence.py (lines 86-95) into test_mean_squared_error.py. Parametrize over float16/bfloat16 and use a large batch with values whose sum of squares exceeds the fp16 max (~65504). Compare against the same computation in float64
3. In MeanSquaredError.update(), cast y_pred and y to float32 when y_pred.dtype is float16 or bfloat16, before computing the squared errors. Mirror kl_divergence.py lines 101-102
4. Add a '.. versionchanged::' note to the docstring, as kl_divergence.py does at lines 75-76
5. Check that RMSE inherits the fix (optionally add the same test for it), then run the metric tests and pre-commit

## Open questions
- The issue has 3 comments I couldn't read. Someone may already have claimed MSE, so check the thread and ask before starting
- Ask whether maintainers prefer one PR per metric or a shared helper (e.g. in ignite/metrics/metric.py) used by every metric
- I didn't check the other metrics (MAE, cosine similarity, entropy, etc.); they may have the same bug and could be follow-up PRs
- Check whether the version string for '.. versionchanged::' should be 0.5.6 or the next release
