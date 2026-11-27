# Design: v1 Docker sandbox

**Status:** implemented (`firstpr/sandbox.py`, `run_command` tool) · **Milestone:** v1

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
| No network unless explicitly allowed for installs | disconnected from `bridge` right after start; `network=true` connects for that one command only |
| Resource limits | `--memory 2g --cpus 2 --pids-limit 512` |
| No privilege escalation | `--security-opt no-new-privileges --cap-drop ALL` |
| Repo is copied in, never your real folders | `docker cp`; no mounts at all |
| Always cleaned up | `--rm`, `try/finally` and `atexit` → `docker rm -f`; label `firstpr.sandbox=1` |
| Hard time limit | `timeout -s KILL` *inside* the container per command (killing the docker CLI alone leaves the process running); the container's main process is `sleep 1800`, so it removes itself after 30 minutes |

**Network for installs (as built):** the container starts on the default bridge and is
disconnected immediately. A `network=true` command runs `docker network connect`, the command,
then `docker network disconnect` (in a `finally`). Simpler than the commit-an-image approach
first proposed, with the same effect: tests never have network unless the agent asks for it.
A container started with `--network none` can't be connected later, which is why it starts on
`bridge`.

**Root inside the container (deviation from the proposal):** the proposal said
`--user 1000:1000`. `docker cp` makes the copied files root-owned, and with `--cap-drop ALL` a
non-root user couldn't make them writable, so installs and tests that write files would fail.
The container runs as root but with **every capability dropped**, `no-new-privileges`, no
mounts and no network, which keeps it far from the host. Revisit with a pre-built image that
copies files with `--chown`.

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
- ~~Use the `docker` Python SDK or the `docker` command through `subprocess`?~~ Decided:
  subprocess. No extra dependency, and tests inject a fake runner.
- Cache installed images per repo and commit, so re-runs are fast?
- Non-root user via a pre-built image (see "Root inside the container" above).
