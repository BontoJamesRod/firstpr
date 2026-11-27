"""Command-line entry point: `firstpr find --profile "..."`."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

from .agent import briefs_to_json, run_agent
from .github import GitHubClient, build_query


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def cmd_find(args: argparse.Namespace) -> int:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key or key.endswith("..."):
        print(
            "ANTHROPIC_API_KEY is not set. Put it in the .env file in the project folder\n"
            "(copy .env.example to .env) or set it in your terminal. "
            "Get a key at https://console.anthropic.com",
            file=sys.stderr,
        )
        return 2
    briefs, summary, usage = run_agent(
        profile=args.profile,
        count=args.count,
        language=args.language,
        workspace_dir=args.workspace,
        max_iterations=args.max_iterations,
        use_sandbox=not args.no_sandbox,
        effort=args.effort,
    )
    out = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    for i, b in enumerate(briefs, 1):
        (out / f"{i:02d}-{_slug(b.repo + '-' + b.title)}.md").write_text(b.to_markdown())
    (out / "briefs.json").write_text(briefs_to_json(briefs))

    print("\n" + "=" * 60)
    print(summary or "(no summary)")
    print(f"\n💰 {usage}")
    print(f"{len(briefs)} brief(s) written to {out}/")
    return 0 if briefs else 1


def cmd_search(args: argparse.Namespace) -> int:
    """Plain search, no LLM. Handy for checking your GitHub access."""
    q = build_query(args.keywords, args.language or None, args.label)
    try:
        issues = GitHubClient().search_issues(q, limit=args.limit)
    except httpx.HTTPError as e:
        print(f"GitHub search failed: {e}", file=sys.stderr)
        return 1
    for issue in issues:
        print(f"{issue.repo}#{issue.number}  {issue.title}\n  {issue.url}")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    """Serve the tools over MCP (stdio). Claude Code starts this for you."""
    from .mcp_server import serve

    serve(args.workspace, args.out, use_sandbox=not args.no_sandbox)
    return 0


def mcp_config(project_dir: Path) -> dict:
    """The .mcp.json entry that lets Claude Code launch FirstPR with this Python."""
    project_dir = project_dir.resolve()
    return {
        "mcpServers": {
            "firstpr": {
                "type": "stdio",
                "command": sys.executable,
                "args": [
                    "-m", "firstpr", "mcp",
                    # clones go to the short default (~/.firstpr/workspaces); briefs stay here
                    "--out", str(project_dir / "briefs"),
                ],
            }
        }
    }


def cmd_setup_claude(args: argparse.Namespace) -> int:
    path = Path(args.dir).resolve() / ".mcp.json"
    path.write_text(json.dumps(mcp_config(path.parent), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {path}")
    print("Claude Code in this folder can now use the FirstPR tools (check with `claude mcp list`).")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="firstpr", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)

    f = sub.add_parser("find", help="run the agent to find and brief issues for you")
    f.add_argument("--profile", required=True, help='e.g. "beginner, knows Python and some Flask"')
    f.add_argument("--language", default="", help="preferred repo language, e.g. python")
    f.add_argument("--count", type=int, default=3, help="number of briefs to produce")
    f.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    f.add_argument("--max-iterations", type=int, default=40)
    f.add_argument("--workspace", default=None, help="where repos get cloned (default ~/.firstpr/workspaces)")
    f.add_argument("--out", default="briefs", help="where briefs get written")
    f.add_argument("--no-sandbox", action="store_true", help="never run project code, even if Docker is up")
    f.set_defaults(func=cmd_find)

    s = sub.add_parser("search", help="search issues without the agent (no API key needed)")
    s.add_argument("keywords", nargs="?", default="")
    s.add_argument("--language", default="")
    s.add_argument("--label", default="good first issue")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(func=cmd_search)

    m = sub.add_parser("mcp", help="serve the FirstPR tools over MCP (used by Claude Code)")
    m.add_argument("--workspace", default=None, help="default ~/.firstpr/workspaces")
    m.add_argument("--out", default="briefs")
    m.add_argument("--no-sandbox", action="store_true", help="don't offer run_command")
    m.set_defaults(func=cmd_mcp)

    sc = sub.add_parser("setup-claude", help="write .mcp.json so Claude Code can use FirstPR")
    sc.add_argument("--dir", default=".", help="project folder (default: current folder)")
    sc.set_defaults(func=cmd_setup_claude)

    args = p.parse_args(argv)
    # Read ANTHROPIC_API_KEY / GITHUB_TOKEN from ./.env; real environment variables win.
    load_dotenv(Path.cwd() / ".env", override=False)
    # Also the project's own .env: Claude Code may start `firstpr mcp` from another folder.
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    if sys.platform == "win32":
        # Windows terminals default to a legacy encoding that can't print the emoji log lines.
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
