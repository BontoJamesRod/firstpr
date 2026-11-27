# Changelog

## [Unreleased]
- **MCP server:** `firstpr mcp` serves the six tools plus a `find_issues` prompt over MCP;
  `firstpr setup-claude` writes `.mcp.json`. Run the agent from Claude Code with no API key
- `.env` is loaded automatically; a clear message appears when `ANTHROPIC_API_KEY` is missing
- Each `find` run ends with token usage and an estimated cost
- Fix: an unfilled `GITHUB_TOKEN` placeholder no longer breaks GitHub search with a 401
- Fix: emoji log lines print correctly in Windows terminals
- Documentation set: getting started, architecture with diagrams, roadmap, v1 sandbox design,
  design decisions, portfolio notes, contributing guide
- Tests: the symlink test now skips on Windows when symlinks aren't permitted

## [0.1.0] - 2026-11-27
- First version: CLI agent with GitHub issue search, shallow cloning, sandboxed read-only code
  exploration, and structured briefs (Markdown + JSON)
