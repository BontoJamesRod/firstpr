# Contributing

## Setup
See [docs/getting-started.md](docs/getting-started.md). In short: create a virtual environment,
`pip install -e ".[dev]"`, then `pytest -q`.

## Workflow
1. Create a branch: `git checkout -b feat/short-name`
2. Make the change, with tests
3. `pytest -q`, `ruff check firstpr tests` and `ruff format --check firstpr tests` must pass
4. Update the docs this touches (architecture, roadmap checkbox, changelog)
5. Commit with a clear message (`Add run_command sandbox tool`), push, open a pull request

## Adding a tool
1. Write a typed function inside `make_tools()` in `firstpr/agent.py` and decorate it with
   `@beta_tool`.
2. Write a clear docstring with an `Args:` section. **The model reads it**, so say when to use
   the tool and what it returns.
3. Wrap expected failures with `guard(...)` or raise `ToolError(...)`.
4. Add the function to the list `make_tools()` returns.
5. Add an offline test in `tests/` (call `tool.call({...})` directly; no API key needed).
6. Add a row to the tools table in [docs/architecture.md](docs/architecture.md).

## Changing the system prompt
`SYSTEM_PROMPT` in `firstpr/agent.py`. Change one thing at a time and compare briefs from the
same profile before and after. (v3 will make this measurable.)

## Rules
- Tests stay **offline**: no network, no API key. Build fake repos with `git init` in `tmp_path`.
- Every path that comes from the model goes through `Workspace._safe_path`.
- Never commit `.env`, API keys, `workspaces/` or `briefs/`.
- Don't add `temperature`, `budget_tokens`, or a forced `tool_choice`; the model rejects them.
