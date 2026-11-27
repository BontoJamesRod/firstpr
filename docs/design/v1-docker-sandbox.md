# Design: v1 Docker sandbox

**Status:** proposed · **Milestone:** v1

## Problem

In v0 the agent can only *read* code. It can't tell whether the bug in an issue still exists,
whether the tests pass, or whether the setup steps it writes actually work. Those are guesses.

## Goal

Give the agent a `run_command` tool that runs shell commands **inside a disposable Docker
container** holding the cloned repo, so a brief can say "verified: I ran the tests and
reproduced the bug."

## Non-goals
- Writing or submitting fixes (the brief stays at hint level)
- Supporting every ecosystem on day one. Start with Python and Node

## How it works

```mermaid
sequenceDiagram
    participant Claude
    participant Agent as agent.py
    participant SB as sandbox.py
    participant D as Docker
    Claude->>Agent: start_sandbox(repo)
    Agent->>SB: start(repo)
    SB->>D: docker run -d --network none --memory 2g --cpus 2<br/>-v workspaces/repo:/work:ro  image sleep infinity
    D-->>SB: container id
    Claude->>Agent: run_command(repo, "pip install -e .", allow_network=true)
    Agent->>SB: exec with network
    Claude->>Agent: run_command(repo, "pytest tests/test_config.py -x")
    Agent->>SB: exec (timeout 120s)
    SB->>D: docker exec ...
    D-->>SB: exit code + output
    SB-->>Agent: last ~8 KB of output
    Agent-->>Claude: "exit 1\n...AssertionError..."
    Note over Agent,D: on finish: docker rm -f (always, even on crash)
```

## Tool interface

```python
@beta_tool
def run_command(repo: str, command: str, timeout_s: int = 120, allow_network: bool = False) -> str:
    """Run a shell command inside the repo's sandbox container (working dir /work)."""
```

The result is `exit code`, `duration` and the **tail** of stdout/stderr (most errors are at the
end), capped at about 8 KB.

## Security rules (non-negotiable)

| Rule | Docker flag |
|---|---|
| No network unless explicitly allowed for installs | `--network none` (use a separate container to install) |
| Resource limits | `--memory 2g --cpus 2 --pids-limit 256` |
| Not root | `--user 1000:1000` |
| No privilege escalation | `--security-opt no-new-privileges --cap-drop ALL` |
| Repo is copied in, never your real folders | copy into the container, no host mounts other than the clone |
| Always cleaned up | `try/finally` → `docker rm -f`; container label `firstpr=1` for cleanup |
| Hard time limit | per-command timeout and a total sandbox lifetime cap |

**Network for installs:** dependency install needs the internet, and running tests shouldn't
have it. Approach: install in a container *with* network and save it as an image
(`docker commit`), then run tests in a fresh container from that image with `--network none`.

## Images

| Ecosystem | Detected by | Image |
|---|---|---|
| Python | `pyproject.toml`, `setup.py`, `requirements*.txt` | `python:3.12-slim` |
| Node | `package.json` | `node:22-slim` |
| Other | — | fall back to read-only (v0 behavior) |

## Changes to `Brief`

Add `verification: "reproduced" | "ran_tests" | "read_only"` and `evidence: str` (the command
plus a short output excerpt). Show it as a badge at the top of the Markdown brief.

## Testing

- Unit tests with a fake Docker runner: command building, output trimming, cleanup on error
- Integration tests marked `@pytest.mark.docker`, skipped automatically when Docker isn't
  available, which run `python -c "print(1)"` in a real container

## Open questions
- Use the `docker` Python SDK or the `docker` command through `subprocess`? (Leaning
  subprocess: no extra dependency, and easy to fake in tests.)
- Cache installed images per repo and commit, so re-runs are fast?
