"""FirstPR as an MCP server.

Exposes the same seven tools the API agent uses, so any MCP client (Claude Code, Claude
Desktop, ...) can be the "brain". With Claude Code this runs on your Claude subscription,
with no API key needed.

Run with `firstpr mcp`. It speaks MCP over stdio, so all logging goes to stderr.
"""

from __future__ import annotations

import functools
import sys
from collections.abc import Callable

from anthropic.lib.tools import ToolError as AnthropicToolError
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError as McpToolError

from .agent import (
    SYSTEM_PROMPT,
    BriefWriter,
    build_issue_task,
    canonical_issue_url,
    make_tools,
)
from .github import GitHubClient
from .memory import ISSUE_URL_RE, Memory, enabled_by_env
from .sandbox import Sandbox, SandboxError
from .workspace import Workspace

SERVER_INSTRUCTIONS = (
    "FirstPR tools find beginner-friendly GitHub issues and let you verify them against the "
    "real code. Use them via the `find_issues` prompt, or follow this workflow:\n\n" + SYSTEM_PROMPT
)


def _mcp_errors(fn: Callable) -> Callable:
    """Re-raise our expected failures as MCP's ToolError.

    MCP only forwards the message of its own ToolError to the client; anything else becomes
    a bare "Error executing tool", and the model loses the hint it needs to recover.
    `functools.wraps` keeps the signature and docstring, so the schema is unchanged.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except AnthropicToolError as e:
            raise McpToolError(str(e)) from e

    return wrapper


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


EVAL_HIDDEN_TOOLS = {"search_issues", "read_issue"}
EVAL_INSTRUCTIONS = (
    "FirstPR evaluation mode: one repository is pinned to the commit an issue was reported "
    "against. Clone it, find the code that would change to resolve the issue, and call "
    "submit_brief once. Issue search and issue threads are not available."
)


class OfflineSandbox:
    """The sandbox in eval mode: no network, ever. `run_command(network=true)` could otherwise
    download the very fix the agent is being tested on."""

    def __init__(self, sandbox: Sandbox):
        self._sandbox = sandbox

    def __getattr__(self, name: str):
        return getattr(self._sandbox, name)

    def run(self, repo: str, command: str, timeout_s: int = 120, network: bool = False):
        if network:
            raise SandboxError("network access is off in evaluations; work without it")
        return self._sandbox.run(repo, command, timeout_s, False)


def build_server(
    workspace_dir: str | None = None,
    out_dir: str = "briefs",
    sandbox: Sandbox | None = None,
    eval_pin: tuple[str, str] | None = None,
    memory: Memory | None = None,
) -> MCPServer:
    """`eval_pin=(repo, sha)` turns on eval mode: only that repo, at that commit, can be cloned,
    and the tools that would reveal the fix (issue search, the issue thread) are left out."""
    writer = BriefWriter(out_dir)
    if eval_pin:
        workspace = Workspace(workspace_dir, pins={eval_pin[0]: eval_pin[1]}, only_pinned=True)
    else:
        workspace = Workspace(workspace_dir)
    tools = make_tools(
        GitHubClient(),
        workspace,
        [],
        _log,
        on_brief=writer,
        sandbox=OfflineSandbox(sandbox) if sandbox and eval_pin else sandbox,
        memory=None if eval_pin else memory,  # evals must stay independent of past runs
        # every eval issue has a merged fix by construction; looking it up would leak it
        check_fixed=not eval_pin,
        reject_duplicates=False,  # this process outlives /clear; a second brief is a new request
    )
    if eval_pin:
        tools = [t for t in tools if t.name not in EVAL_HIDDEN_TOOLS]

    server = MCPServer(
        "firstpr", instructions=EVAL_INSTRUCTIONS if eval_pin else SERVER_INSTRUCTIONS
    )
    for tool in tools:
        # tool.func is the original typed function: MCP builds the schema from its signature
        # and docstring, exactly as the Anthropic SDK does. One definition, two backends.
        server.add_tool(_mcp_errors(tool.func), name=tool.name)

    @server.prompt(
        name="find_issues", description="Find and verify good first issues for a developer"
    )
    def find_issues(request: str) -> str:
        """Start a FirstPR run.

        One free-text argument on purpose: some clients (Claude Code) split prompt arguments on
        spaces and ignore quotes, which chopped a multi-word profile across several fields.

        Args:
            request: Who you are and what you want, e.g. "beginner who knows Python, 1 issue".
        """
        return (
            SYSTEM_PROMPT
            + "\n\nThe developer's request, in their own words:\n\n"
            + request
            + "\n\nWork out their profile, how many issues (default 1) and preferred language"
            " (if any) from it, then find and verify that many issues and submit a brief for each."
        )

    @server.prompt(
        name="brief_issue",
        description="Brief one GitHub issue you already picked: still open? where to start?",
    )
    def brief_issue(request: str) -> str:
        """Brief one issue the developer already found.

        Args:
            request: The issue URL, optionally followed by who you are, e.g.
                "https://github.com/owner/repo/issues/12 beginner who knows Python".
        """
        match = ISSUE_URL_RE.search(request or "")
        if not match:
            return (
                "The developer wants a FirstPR brief for one GitHub issue but didn't include its "
                "URL. Ask them for it (https://github.com/owner/repo/issues/123), then follow "
                "the workflow below.\n\n" + SYSTEM_PROMPT
            )
        url = canonical_issue_url("https://" + match.group(0))
        # The word holding the URL (with any scheme, #anchor or ?query) is the issue; the
        # other words are the profile.
        words = request.split()
        profile = " ".join(w for w in words if not ISSUE_URL_RE.search(w)).strip(" ,;:-")
        return SYSTEM_PROMPT + "\n\n" + build_issue_task(url, profile)

    return server


def serve(
    workspace_dir: str | None = None,
    out_dir: str = "briefs",
    use_sandbox: bool = True,
    eval_pin: tuple[str, str] | None = None,
) -> None:
    # Checked once at startup: if Docker starts later, restart the MCP client to get run_command.
    sandbox = Sandbox() if use_sandbox and Sandbox.available() else None
    _log("firstpr: Docker sandbox " + ("on (run_command available)" if sandbox else "off"))
    try:
        memory = Memory() if enabled_by_env() and not eval_pin else None
        build_server(workspace_dir, out_dir, sandbox, eval_pin, memory).run("stdio")
    finally:
        if sandbox:
            sandbox.close_all()
