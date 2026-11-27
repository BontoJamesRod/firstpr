"""The FirstPR agent: Claude + tools that search GitHub and explore real code."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Callable

import anthropic
import httpx
from anthropic import beta_tool
from anthropic.lib.tools import ToolError

from .github import GitHubClient, build_query
from .workspace import Workspace, WorkspaceError

MODEL = "claude-opus-5-5"
# USD per million tokens for MODEL (input, output, cache read). Used only for the cost estimate.
PRICE_PER_MTOK = (4.00, 20.00, 0.20)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    turns: int = 0

    def add(self, usage) -> None:
        self.turns += 1
        self.input_tokens += getattr(usage, "input_tokens", 0) or 0
        self.output_tokens += getattr(usage, "output_tokens", 0) or 0
        self.cache_read_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0

    @property
    def cost_usd(self) -> float:
        p_in, p_out, p_cache = PRICE_PER_MTOK
        return (
            self.input_tokens * p_in + self.output_tokens * p_out + self.cache_read_tokens * p_cache
        ) / 1_000_000

    def __str__(self) -> str:
        return (
            f"{self.turns} turns · {self.input_tokens:,} in / {self.output_tokens:,} out tokens"
            f" · ~${self.cost_usd:.2f} (estimate)"
        )

SYSTEM_PROMPT = """\
You are FirstPR, an agent that helps a developer land their first open-source contribution.

Your job: find open GitHub issues that fit the developer's profile, check each one by reading \
the actual repository code, and write a starter brief for the ones that hold up.

How to work:
1. Search for candidate issues with `search_issues`. Try several queries (different keywords, \
labels such as "good first issue" or "help wanted", languages) until you have a shortlist of \
promising, recent, unassigned issues from active-looking repos.
2. Before spending time on the code, call `read_issue` to read the full thread. Someone may \
already have claimed it ("I'd like to work on this"), a maintainer may have narrowed or rejected \
it, or an open pull request may already fix it. Drop issues whose work is taken. For umbrella \
issues that list several parts, pick a part nobody has claimed, and name the claimed parts in \
the brief so the developer doesn't step on anyone.
3. For each candidate still standing, `clone_repo`, then use `list_files`, `search_code` and \
`read_file` to locate the code the issue is about. Read the README / CONTRIBUTING docs to learn \
how the project is set up and tested.
4. Drop candidates that turn out to be vague, already fixed in the code, too large for a \
newcomer, or a poor fit for the profile. Say briefly why you dropped them.
5. For each issue that holds up, call `submit_brief` once. Only cite files and functions you \
actually opened. If you could not confirm something, say so in `open_questions` instead of \
guessing.

Stop once you have submitted the requested number of briefs, or when you've run out of good \
candidates. Finish with a two- or three-sentence summary of what you found.
"""


@dataclass
class Brief:
    repo: str
    issue_url: str
    title: str
    difficulty: int
    fit_reason: str
    summary: str
    relevant_files: list[str]
    setup_steps: list[str]
    suggested_approach: list[str]
    open_questions: list[str] = field(default_factory=list)

    def to_markdown(self) -> str:
        def bullets(items: list[str], numbered: bool = False) -> str:
            if not items:
                return "_none_"
            return "\n".join(
                f"{i}. {x}" if numbered else f"- {x}" for i, x in enumerate(items, 1)
            )

        return (
            f"# {self.title}\n\n"
            f"**Repo:** [{self.repo}](https://github.com/{self.repo}) · "
            f"**Issue:** {self.issue_url} · **Difficulty:** {'★' * self.difficulty}"
            f"{'☆' * (5 - self.difficulty)}\n\n"
            f"## Why it fits you\n{self.fit_reason}\n\n"
            f"## What's going on\n{self.summary}\n\n"
            f"## Files to look at\n{bullets([f'`{p}`' for p in self.relevant_files])}\n\n"
            f"## Get it running\n{bullets(self.setup_steps, numbered=True)}\n\n"
            f"## Suggested approach\n{bullets(self.suggested_approach, numbered=True)}\n\n"
            f"## Open questions\n{bullets(self.open_questions)}\n"
        )


def build_task(profile: str, count: int = 3, language: str = "") -> str:
    """The user message that starts a run (shared by the API agent and the MCP prompt)."""
    return (
        f"Developer profile: {profile}\n"
        + (f"Preferred language: {language}\n" if language else "")
        + f"Find and verify {count} issue(s) for this developer, then submit a brief for each."
    )


def make_tools(
    gh: GitHubClient,
    ws: Workspace,
    briefs: list[Brief],
    log: Callable[[str], None],
    on_brief: Callable[[Brief], str | None] | None = None,
):
    """Build the agent's tools. They share the GitHub client, workspace and brief list.

    `on_brief` runs after each submitted brief (e.g. to write it to disk); a string it
    returns is appended to the tool result so the model knows where the brief went.
    """

    def guard(fn):
        # Turn expected failures into ToolError so Claude sees a clean message and can recover.
        try:
            return fn()
        except (WorkspaceError, httpx.HTTPError) as e:
            raise ToolError(str(e)) from e

    @beta_tool
    def search_issues(
        keywords: str = "",
        language: str = "",
        label: str = "good first issue",
        min_stars: int = 50,
        limit: int = 10,
    ) -> str:
        """Search open, unassigned GitHub issues.

        Args:
            keywords: Free-text words to match in the issue title/body, e.g. "docs typo" or "cli".
            language: Repository language filter, e.g. "python" or "typescript". Empty for any.
            label: Issue label to require, e.g. "good first issue" or "help wanted".
            min_stars: Only include repos with at least this many stars (filters out toy and
                star-farming repos). Each result shows the repo's star count. 0 disables it.
            limit: Maximum number of issues to return (1-20).
        """
        q = build_query(keywords, language or None, label)
        stars_note = f" (repos with >= {min_stars} stars)" if min_stars else ""
        log(f"🔎 search: {q}{stars_note}")
        issues = guard(
            lambda: gh.search_issues(q, limit=max(1, min(limit, 20)), min_stars=max(0, min_stars))
        )
        if not issues:
            return f"No issues found for query: {q}{stars_note}"
        return f"query: {q}{stars_note}\n\n" + "\n---\n".join(i.short() for i in issues)

    @beta_tool
    def read_issue(repo: str, number: int) -> str:
        """Read an issue's full thread: body, comments, assignees, and linked pull requests.

        Use it before cloning, to see whether the work is already claimed or in progress.

        Args:
            repo: Repository in "owner/name" form.
            number: The issue number.
        """
        log(f"💬 issue: {repo}#{number}")
        return guard(lambda: gh.get_issue_thread(repo, int(number))).render()

    @beta_tool
    def clone_repo(repo: str) -> str:
        """Shallow-clone a public GitHub repository so its code can be explored.

        Args:
            repo: Repository in "owner/name" form.
        """
        log(f"📥 clone: {repo}")
        guard(lambda: ws.clone(repo))
        return f"Cloned {repo}. Top-level layout:\n" + guard(lambda: ws.list_files(repo, "", 1))

    @beta_tool
    def list_files(repo: str, path: str = "", max_depth: int = 2) -> str:
        """List files and folders in a cloned repository.

        Args:
            repo: Repository in "owner/name" form (must be cloned first).
            path: Directory inside the repo to list; empty for the root.
            max_depth: How many directory levels to descend (1-4).
        """
        log(f"📂 ls: {repo}/{path}")
        return guard(lambda: ws.list_files(repo, path, max(1, min(max_depth, 4))))

    @beta_tool
    def read_file(repo: str, path: str, start_line: int = 1, end_line: int = 0) -> str:
        """Read a text file from a cloned repository, with line numbers.

        Args:
            repo: Repository in "owner/name" form (must be cloned first).
            path: File path relative to the repo root.
            start_line: First line to read (1-based).
            end_line: Last line to read; 0 means end of file.
        """
        log(f"📄 read: {repo}/{path}")
        return guard(lambda: ws.read_file(repo, path, start_line, end_line or None))

    @beta_tool
    def search_code(repo: str, pattern: str) -> str:
        """Search a cloned repository's tracked files with an extended regex (git grep).

        Args:
            repo: Repository in "owner/name" form (must be cloned first).
            pattern: Extended regular expression, e.g. "def parse_args" or "TODO|FIXME".
        """
        log(f"🔍 grep: {repo} /{pattern}/")
        return guard(lambda: ws.search_code(repo, pattern))

    @beta_tool
    def submit_brief(
        repo: str,
        issue_url: str,
        title: str,
        difficulty: int,
        fit_reason: str,
        summary: str,
        relevant_files: list[str],
        setup_steps: list[str],
        suggested_approach: list[str],
        open_questions: list[str],
    ) -> str:
        """Submit a finished starter brief for one checked issue. Call once per issue.

        Args:
            repo: Repository in "owner/name" form.
            issue_url: The issue's html URL.
            title: Issue title.
            difficulty: 1 (trivial) to 5 (hard for a newcomer).
            fit_reason: One or two sentences on why this suits the developer's profile.
            summary: Plain-language explanation of the problem and where it lives in the code.
            relevant_files: Paths you actually opened that a contributor should start with.
            setup_steps: Commands/steps to install, run, and test the project, from its docs.
            suggested_approach: Ordered steps for a fix. Stay at the level of a hint, not a full patch.
            open_questions: Anything you couldn't confirm, or should ask maintainers first.
        """
        brief = Brief(
            repo=repo,
            issue_url=issue_url,
            title=title,
            difficulty=max(1, min(int(difficulty), 5)),
            fit_reason=fit_reason,
            summary=summary,
            relevant_files=relevant_files,
            setup_steps=setup_steps,
            suggested_approach=suggested_approach,
            open_questions=open_questions,
        )
        briefs.append(brief)
        log(f"✅ brief: {repo} — {title}")
        where = on_brief(brief) if on_brief else None
        if where:
            # MCP server: one process serves many requests, so a running count would carry
            # over between runs and mislead. Just say where it went.
            return f"Brief saved. Written to {where}"
        return f"Brief #{len(briefs)} saved."

    return [search_issues, read_issue, clone_repo, list_files, read_file, search_code, submit_brief]


def run_agent(
    profile: str,
    count: int = 3,
    language: str = "",
    workspace_dir: str | None = None,
    max_iterations: int = 40,
    effort: str = "high",
    log: Callable[[str], None] = print,
    client: anthropic.Anthropic | None = None,
) -> tuple[list[Brief], str, Usage]:
    """Run the agent. Returns (briefs, final summary text, token usage)."""
    client = client or anthropic.Anthropic()
    briefs: list[Brief] = []
    tools = make_tools(GitHubClient(), Workspace(workspace_dir), briefs, log)

    task = build_task(profile, count, language)

    runner = client.beta.messages.tool_runner(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        tools=tools,
        messages=[{"role": "user", "content": task}],
        thinking={"type": "adaptive"},
        output_config={"effort": effort},
        # If a safety classifier declines a turn, the API retries it on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        max_iterations=max_iterations,
    )

    final = None
    usage = Usage()
    for message in runner:
        final = message
        usage.add(message.usage)
        for block in message.content:
            if block.type == "text" and block.text.strip() and message.stop_reason == "tool_use":
                log(f"💭 {block.text.strip()}")

    summary = ""
    if final is not None:
        if final.stop_reason == "refusal":
            summary = "The model declined to continue this run."
        else:
            summary = "\n".join(b.text for b in final.content if b.type == "text").strip()
        if final.stop_reason == "tool_use":
            summary += f"\n(stopped after hitting max_iterations={max_iterations})"
    return briefs, summary, usage


def briefs_to_json(briefs: list[Brief]) -> str:
    return json.dumps([asdict(b) for b in briefs], indent=2)
