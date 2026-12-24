"""Command-line entry point: `firstpr find --profile "..."`."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

from .agent import BriefWriter, run_agent
from .github import GitHubClient, build_query


def cmd_find_dry_run(args: argparse.Namespace) -> int:
    """Show what a run would start with, and preview candidates, without calling Claude."""
    from .agent import build_task
    from .memory import Memory, enabled_by_env
    from .sandbox import Sandbox

    sandbox_on = not args.no_sandbox and Sandbox.available()
    print("Dry run: no Claude API calls, no tokens spent.\n")
    print(f"🐳 Docker sandbox: {'on' if sandbox_on else 'off (read-only verification)'}")
    if enabled_by_env():
        print(f"🧠 Memory: on ({len(Memory().all())} remembered issue(s))")
    else:
        print("🧠 Memory: off")
    print(f"\nTask the agent would receive:\n{build_task(args.profile, args.count, args.language)}")

    q = build_query("", args.language or None)
    print(f"\nStarting search (the agent writes its own follow-up queries):\n  {q}\n")
    try:
        issues = GitHubClient().search_issues(q, limit=5)
    except httpx.HTTPError as e:
        print(f"GitHub search failed: {e}", file=sys.stderr)
        return 1
    for issue in issues:
        print(f"  {issue.repo}#{issue.number}  {issue.title}\n    {issue.url}")
    if not issues:
        print("  (no matches)")
    return 0


def cmd_find(args: argparse.Namespace) -> int:
    if args.dry_run:
        return cmd_find_dry_run(args)
    return _run_cli_agent(args)


def cmd_brief(args: argparse.Namespace) -> int:
    """Brief one issue the developer already picked (docs/design/brief-one-issue.md)."""
    from .agent import canonical_issue_url

    try:
        url = canonical_issue_url(args.issue)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    print(f"Briefing {url}")
    args.count = 1
    return _run_cli_agent(args, issue_url=url)


def _run_cli_agent(args: argparse.Namespace, issue_url: str | None = None) -> int:
    from .providers import ProviderError, default_provider, missing_key_message

    try:
        provider = args.provider or default_provider()
    except ProviderError as e:
        print(e, file=sys.stderr)
        return 2
    problem = missing_key_message(provider)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if provider != "anthropic":
        print(f"Provider: {provider} (OpenAI-compatible API; --effort doesn't apply)")
    writer = BriefWriter(args.out)  # saves each brief the moment it's submitted
    try:
        briefs, summary, usage = run_agent(
            profile=args.profile,
            count=args.count,
            language=args.language,
            workspace_dir=args.workspace,
            max_iterations=args.max_iterations,
            use_sandbox=not args.no_sandbox,
            effort=args.effort,
            on_brief=writer,
            provider=provider,
            model=args.model,
            issue_url=issue_url,
        )
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        _report_saved(writer)
        return 130
    except Exception as e:
        print(f"\nThe run failed: {type(e).__name__}: {e}", file=sys.stderr)
        spent = getattr(e, "firstpr_usage", None)
        if spent is not None:
            print(f"💰 spent before failing: {spent}", file=sys.stderr)
        _report_saved(writer)
        return 1

    print("\n" + "=" * 60)
    print(summary or "(no summary)")
    if briefs and all(b.verification == "read_only" for b in briefs):
        print("Checked by reading the code: no project code was run for these briefs.")
    print(f"\n💰 {usage}")
    _report_saved(writer)
    return 0 if briefs else 1


def _report_saved(writer: BriefWriter) -> None:
    if writer.run_dir is None:
        print("No briefs were written.")
    else:
        print(f"{len(writer.briefs)} brief(s) written to {writer.run_dir}{os.sep}")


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

    eval_pin = None
    if args.eval_pin:
        repo, sep, sha = args.eval_pin.partition("@")
        if not sep or not sha:
            print("--eval-pin must look like owner/name@<commit sha>", file=sys.stderr)
            return 2
        eval_pin = (repo, sha)
    serve(args.workspace, args.out, use_sandbox=not args.no_sandbox, eval_pin=eval_pin)
    return 0


def cmd_eval_build(args: argparse.Namespace) -> int:
    from .evals import build_dataset, load_dataset, save_dataset

    gh = GitHubClient()
    if not gh.authenticated:
        print(
            "note: no GitHub token found (GITHUB_TOKEN or `gh auth login`); GitHub allows only "
            "60 requests/hour without one, about 15-20 cases. The build stops cleanly at the "
            "limit, and --append adds more later.",
            file=sys.stderr,
        )
    path = Path(args.out)
    if path.exists() and not (args.append or args.force):
        print(
            f"{path} already exists. Use --append to add to it, --force to replace it, or --out "
            "for another file.",
            file=sys.stderr,
        )
        return 2
    existing = {c.id for c in load_dataset(path)} if args.append and path.exists() else set()
    cases = build_dataset(
        gh,
        language=args.language,
        limit=args.limit,
        label=args.label,
        exclude_ids=existing,
        min_stars=args.min_stars,
        hard=args.hard,
        max_pages=args.max_pages,
    )
    if not cases:
        print(f"No new cases found; {path} is unchanged")
        return 1
    save_dataset(cases, path, append=args.append)
    print(f"{len(cases)} new case(s) written to {path} ({len(existing) + len(cases)} total)")
    return 0


COST_PER_CASE_USD = 0.29  # Claude Code's reported cost per case in the published runs


def cmd_eval_grow(args: argparse.Namespace) -> int:
    from .evals import GROW_LANGUAGES, grow_dataset

    gh = GitHubClient()
    if not gh.authenticated:
        print(
            "note: no GitHub token found. Without one, 60 requests/hour adds only a few cases an "
            "hour, and the fixing pull request has to be guessed from mentions. Run `gh auth "
            "login` (or set GITHUB_TOKEN) first: 5,000/hour, and GitHub says which PR it was.",
            file=sys.stderr,
        )
    path = Path(args.dataset)
    langs = tuple(x.strip().lower() for x in args.languages.split(",") if x.strip())
    result = grow_dataset(
        gh,
        path,
        target=args.target,
        languages=langs or GROW_LANGUAGES,
        label=args.label,
        min_stars=args.min_stars,
        hard=not args.easy,
    )
    mix = ", ".join(
        f"{k} {v}" for k, v in sorted(result.by_language.items(), key=lambda kv: -kv[1])
    )
    print(f"\n{result.added} case(s) added; {path} now has {result.total} ({mix})")
    why = {
        "target": f"Reached the target of {args.target}.",
        "rate_limit": f"Stopped at GitHub's rate limit: {result.detail}\nRun the same command "
        "again after it resets to continue; nothing found so far is lost.",
        "exhausted": "Stopped: every language's search results have been checked. Add languages "
        'with --languages, or try --label "help wanted".',
        "github_error": f"Stopped on a GitHub error: {result.detail}\nOnce that's fixed, run the "
        "same command again: it continues where it stopped.",
    }[result.stopped]
    print(why)
    if result.added:
        print(
            "\nNext, run the agent on the dataset (uses your Claude Code subscription, about "
            f"${COST_PER_CASE_USD:.2f} and a minute per case):\n"
            f"  only the new cases: firstpr eval run --dataset {path} --resume <your last run "
            f"folder in evals/runs>   (about ${result.added * COST_PER_CASE_USD:.0f})\n"
            f"  all {result.total} cases:     firstpr eval run --dataset {path}   "
            f"(about ${result.total * COST_PER_CASE_USD:.0f})\n"
            "--jobs 4 runs four at once. It stops cleanly at your usage limit; --resume <run "
            "folder> continues later."
        )
    return 0 if result.stopped == "target" or result.added else 1


def cmd_eval_check(args: argparse.Namespace) -> int:
    from .evals import load_dataset, recheck_dataset, save_dataset

    path = Path(args.dataset)
    gh = GitHubClient()
    if not gh.authenticated:
        print(
            "eval check needs a GitHub token to see which pull request closed an issue: run "
            "`gh auth login`, or set GITHUB_TOKEN.",
            file=sys.stderr,
        )
        return 2
    result = recheck_dataset(gh, load_dataset(path), hard=not args.easy)
    print(
        f"\n{result.kept} unchanged, {len(result.corrected)} corrected, {len(result.dropped)} no "
        f"longer qualify, {len(result.unchecked)} couldn't be checked"
    )
    if not (result.corrected or result.dropped):
        return 0
    if args.fix:
        save_dataset(result.cases, path)
        print(f"{path} rewritten: {len(result.cases)} case(s)")
        return 0
    print(f"Nothing written. Add --fix to apply this to {path}.")
    return 1


def cmd_eval_run(args: argparse.Namespace) -> int:
    from .evals import (
        case_is_done,
        load_dataset,
        load_run_settings,
        merge_cases,
        run_eval,
        score_run,
    )

    model, tips, sandbox = args.model, not args.no_tips, args.sandbox
    if args.resume:
        run_dir = Path(args.resume)
        if not (run_dir / "cases.jsonl").exists():
            print(f"{run_dir} isn't an eval run folder (no cases.jsonl)", file=sys.stderr)
            return 2
        # The run's own cases and setup, so one folder never mixes datasets, models or prompts.
        cases = load_dataset(Path(args.dataset)) if args.dataset else []
        saved = load_run_settings(run_dir)
        if saved:
            asked = {"model": model, "tips": tips, "sandbox": sandbox}
            defaults = {"model": None, "tips": True, "sandbox": False}
            clash = [k for k in asked if asked[k] != defaults[k] and asked[k] != saved.get(k)]
            if clash:
                was = ", ".join(f"{k}={saved.get(k)}" for k in clash)
                print(
                    f"{run_dir} was started with {was}. Resume without those options, or start "
                    "a new run.",
                    file=sys.stderr,
                )
                return 2
            model, tips, sandbox = saved.get("model"), saved.get("tips"), saved.get("sandbox")
        everything = merge_cases(load_dataset(run_dir / "cases.jsonl"), cases)
    else:
        run_dir = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
        cases = load_dataset(Path(args.dataset or "evals/dataset.jsonl"))
        everything = merge_cases([], cases)
    ids = {c.id for c in everything}
    unknown = [c for c in args.case or [] if c not in ids]
    if unknown:
        print(f"no such case: {', '.join(unknown)}", file=sys.stderr)
        return 2
    todo = [
        c.id
        for c in everything
        if (not args.case or c.id in args.case) and not case_is_done(run_dir, c)
    ]
    only = set(todo[: args.limit] if args.limit else todo)
    at_once = f", {args.jobs} at a time" if args.jobs > 1 else ""
    print(f"Running {len(only)} case(s) through Claude Code{at_once} -> {run_dir}")
    run_eval(cases, run_dir, sandbox=sandbox, model=model, tips=tips, only=only, jobs=args.jobs)
    result = score_run(run_dir)
    print("\n" + (run_dir / "results.md").read_text(encoding="utf-8").split("\n\n| Issue")[0])
    print(f"\nFull table: {run_dir / 'results.md'}")
    return 0 if result["summary"]["cases"] else 1


def cmd_eval_score(args: argparse.Namespace) -> int:
    from .evals import score_run

    run_dir = Path(args.run)
    score_run(run_dir)
    print((run_dir / "results.md").read_text(encoding="utf-8"))
    return 0


def cmd_eval_compare(args: argparse.Namespace) -> int:
    from .evals import compare_runs, load_dataset, render_comparison, score_run

    for run in (args.before, args.after):
        if not (Path(run) / "cases.jsonl").exists():
            print(f"{run} isn't an eval run folder (no cases.jsonl)", file=sys.stderr)
            return 2
    ids = {c.id for c in load_dataset(Path(args.dataset))} if args.dataset else None
    result = compare_runs(score_run(Path(args.before)), score_run(Path(args.after)), ids)
    print(render_comparison(result))
    return 0 if result["cases"] else 1


def cmd_web(args: argparse.Namespace) -> int:
    try:
        from .web import serve
    except ImportError:
        print('The web app needs extra packages: pip install -e ".[web]"', file=sys.stderr)
        return 2
    from .providers import ProviderError, default_provider, missing_key_message

    try:
        provider = default_provider()
    except ProviderError as e:
        print(e, file=sys.stderr)
        return 2
    problem = missing_key_message(provider)
    print(f"Provider: {provider}" + (" (no key, so runs will fail)" if problem else ""))
    if problem:
        print(problem, file=sys.stderr)
    print(f"FirstPR web app on http://{args.host}:{args.port}  (Ctrl+C to stop)")
    serve(args.host, args.port)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from .doctor import report, run_checks

    return report(run_checks(offline=args.offline))


def mcp_config(project_dir: Path) -> dict:
    """The .mcp.json entry that lets Claude Code launch FirstPR with this Python."""
    project_dir = project_dir.resolve()
    return {
        "mcpServers": {
            "firstpr": {
                "type": "stdio",
                "command": sys.executable,
                "args": [
                    "-m",
                    "firstpr",
                    "mcp",
                    # clones go to the short default (~/.firstpr/workspaces); briefs stay here
                    "--out",
                    str(project_dir / "briefs"),
                ],
            }
        }
    }


def cmd_setup_claude(args: argparse.Namespace) -> int:
    path = Path(args.dir).resolve() / ".mcp.json"
    path.write_text(json.dumps(mcp_config(path.parent), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {path}")
    print(
        "Claude Code in this folder can now use the FirstPR tools (check with `claude mcp list`)."
    )
    return 0


def cmd_memory(args: argparse.Namespace) -> int:
    from .memory import Memory, describe, issue_id_from_url

    mem = Memory()
    if args.memory_command == "list":
        items = sorted(mem.all().items(), key=lambda kv: kv[1].get("at", ""), reverse=True)
        if not items:
            print(f"Memory is empty ({mem.path})")
        for issue_id, entry in items:
            print(f"{issue_id:45} {describe(entry)}")
        return 0
    issue_id = issue_id_from_url(args.issue) or args.issue
    try:
        if args.memory_command == "forget":
            found = mem.forget(issue_id)
            print(f"Forgot {issue_id}" if found else f"{issue_id} wasn't in memory")
            return 0 if found else 1
        mem.record(issue_id, args.status)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    except OSError as e:  # locked by another run, or unreadable: say it wasn't saved
        print(f"couldn't update {mem.path}: {e}", file=sys.stderr)
        return 1
    print(f"{issue_id}: {args.status}")
    return 0


SECRET_VARS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "GITHUB_TOKEN",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
)


def drop_placeholder_secrets() -> None:
    """Remove unfilled `.env.example` placeholders (e.g. `sk-ant-...`) from the environment.

    Left in place they look like real credentials: a child `claude` would try the fake API key
    instead of the user's subscription login and fail with 401.
    """
    for name in SECRET_VARS:
        value = os.environ.get(name, "").strip()
        if value.endswith("...") or (name in os.environ and not value):
            os.environ.pop(name, None)


def main(argv: list[str] | None = None) -> int:
    from . import __version__

    p = argparse.ArgumentParser(prog="firstpr", description=__doc__)
    p.add_argument("--version", action="version", version=f"firstpr {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def add_run_options(cmd: argparse.ArgumentParser) -> None:
        """Options shared by every command that runs the agent (find, brief)."""
        cmd.add_argument(
            "--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"]
        )
        cmd.add_argument("--max-iterations", type=int, default=40)
        cmd.add_argument(
            "--provider",
            default=None,
            choices=["anthropic", "gemini", "groq", "openrouter"],
            help="model provider (default: whichever API key is in .env; gemini and groq are free)",
        )
        cmd.add_argument(
            "--model", default=None, help="model id for --provider (default: picked automatically)"
        )
        cmd.add_argument(
            "--workspace",
            default=None,
            help="where repos get cloned (default ~/.firstpr/workspaces)",
        )
        cmd.add_argument("--out", default="briefs", help="where briefs get written")
        cmd.add_argument(
            "--no-sandbox", action="store_true", help="never run project code, even if Docker is up"
        )

    f = sub.add_parser("find", help="run the agent to find and brief issues for you")
    f.add_argument("--profile", required=True, help='e.g. "beginner, knows Python and some Flask"')
    f.add_argument("--language", default="", help="preferred repo language, e.g. python")
    f.add_argument("--count", type=int, default=3, help="number of briefs to produce")
    add_run_options(f)
    f.add_argument(
        "--dry-run",
        action="store_true",
        help="show the task and preview matching issues without calling Claude (no API key needed)",
    )
    f.set_defaults(func=cmd_find)

    b = sub.add_parser(
        "brief", help="brief one issue you already picked: still open? which files? how to start?"
    )
    b.add_argument("issue", help="the issue's URL, e.g. https://github.com/owner/repo/issues/123")
    b.add_argument("--profile", default="", help="who you are (optional), for the 'fits you' part")
    b.add_argument("--language", default="", help=argparse.SUPPRESS)
    add_run_options(b)
    b.set_defaults(func=cmd_brief)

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
    m.add_argument(
        "--eval-pin",
        default=None,
        metavar="OWNER/NAME@SHA",
        help="eval mode: only this repo at this commit; no issue search or threads",
    )
    m.set_defaults(func=cmd_mcp)

    ev = sub.add_parser("eval", help="measure FirstPR on issues with a known fix")
    evs = ev.add_subparsers(dest="eval_command", required=True)
    eb = evs.add_parser("build", help="collect closed issues + the merged PRs that fixed them")
    eb.add_argument("--language", default="python")
    eb.add_argument("--label", default="good first issue")
    eb.add_argument("--limit", type=int, default=20)
    eb.add_argument("--min-stars", type=int, default=50, help="skip repos with fewer stars")
    eb.add_argument("--hard", action="store_true", help="only issues that don't name the file")
    eb.add_argument("--max-pages", type=int, default=5, help="search result pages (50 each)")
    eb.add_argument("--out", default="evals/dataset.jsonl")
    eb.add_argument("--append", action="store_true", help="add to an existing dataset")
    eb.add_argument("--force", action="store_true", help="replace an existing dataset")
    eb.set_defaults(func=cmd_eval_build)
    eg = evs.add_parser(
        "grow", help="add hard cases until the dataset reaches --target, balanced by language"
    )
    eg.add_argument("--target", type=int, default=100, help="total cases wanted (default 100)")
    eg.add_argument("--dataset", default="evals/dataset-hard.jsonl")
    eg.add_argument(
        "--languages",
        default="",
        help="comma-separated, least-represented first (default: python, typescript, "
        "javascript, go, rust, java)",
    )
    eg.add_argument("--label", default="good first issue")
    eg.add_argument("--min-stars", type=int, default=50, help="skip repos with fewer stars")
    eg.add_argument(
        "--easy", action="store_true", help="also keep issues that name the file to change"
    )
    eg.set_defaults(func=cmd_eval_grow)
    ec = evs.add_parser(
        "check", help="look up again which pull request fixed each issue; report wrong answers"
    )
    ec.add_argument("--dataset", default="evals/dataset-hard.jsonl")
    ec.add_argument("--fix", action="store_true", help="rewrite the dataset with the corrections")
    ec.add_argument("--easy", action="store_true", help="keep issues that name the file to change")
    ec.set_defaults(func=cmd_eval_check)
    er = evs.add_parser("run", help="run the agent on the dataset via Claude Code (`claude -p`)")
    er.add_argument(
        "--dataset",
        default=None,
        help="default evals/dataset.jsonl; with --resume, adds this dataset's cases to the run",
    )
    er.add_argument("--limit", type=int, default=0, help="only the first N cases still to run")
    er.add_argument("--jobs", type=int, default=1, help="how many cases to run at once (default 1)")
    er.add_argument("--case", action="append", help="only this case id (repeatable)")
    er.add_argument("--out", default="evals/runs")
    er.add_argument("--resume", default=None, help="continue an earlier run folder")
    er.add_argument("--sandbox", action="store_true", help="offer run_command (slower)")
    er.add_argument("--model", default=None, help="model for Claude Code, e.g. sonnet")
    er.add_argument("--no-tips", action="store_true", help="baseline prompt (no CODE_SEARCH_TIPS)")
    er.set_defaults(func=cmd_eval_run)
    es = evs.add_parser("score", help="(re)score a run folder")
    es.add_argument("run")
    es.set_defaults(func=cmd_eval_score)
    ec = evs.add_parser("compare", help="did a change help? two runs, on the issues they share")
    ec.add_argument("before", help="run folder")
    ec.add_argument("after", help="run folder")
    ec.add_argument("--dataset", help="compare only the issues in this file")
    ec.set_defaults(func=cmd_eval_compare)

    me = sub.add_parser("memory", help="issues FirstPR has handled (skipped in future searches)")
    mes = me.add_subparsers(dest="memory_command", required=True)
    mes.add_parser("list", help="show remembered issues").set_defaults(func=cmd_memory)
    mm = mes.add_parser("mark", help="mark an issue as taken (you're on it) or rejected")
    mm.add_argument("issue", help="owner/name#123 or the issue URL")
    mm.add_argument("status", choices=["taken", "rejected", "briefed"])
    mm.set_defaults(func=cmd_memory)
    mf = mes.add_parser("forget", help="remove an issue from memory")
    mf.add_argument("issue", help="owner/name#123 or the issue URL")
    mf.set_defaults(func=cmd_memory)

    w = sub.add_parser("web", help="serve the web app (v2): profile form, live log, brief cards")
    w.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to accept outside connections")
    w.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    w.set_defaults(func=cmd_web)

    dr = sub.add_parser("doctor", help="check your setup and say how to fix what's missing")
    dr.add_argument("--offline", action="store_true", help="skip the GitHub connection check")
    dr.set_defaults(func=cmd_doctor)

    sc = sub.add_parser("setup-claude", help="write .mcp.json so Claude Code can use FirstPR")
    sc.add_argument("--dir", default=".", help="project folder (default: current folder)")
    sc.set_defaults(func=cmd_setup_claude)

    args = p.parse_args(argv)
    # Read ANTHROPIC_API_KEY / GITHUB_TOKEN from ./.env; real environment variables win.
    load_dotenv(Path.cwd() / ".env", override=False)
    # Also the project's own .env: Claude Code may start `firstpr mcp` from another folder.
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    drop_placeholder_secrets()
    if sys.platform == "win32":
        # Windows terminals default to a legacy encoding that can't print the emoji log lines.
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(AttributeError, ValueError):
                stream.reconfigure(encoding="utf-8")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
