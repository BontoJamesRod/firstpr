---
description: Brief one GitHub issue you already picked, with the FirstPR tools
argument-hint: <issue URL> [who you are]  e.g. https://github.com/owner/repo/issues/12 beginner who knows Python
---

Use only the `firstpr` MCP tools (read_issue, clone_repo, list_files, read_file, search_code,
submit_brief) to brief one issue the developer already picked. Follow the FirstPR workflow in the
firstpr server's instructions, but don't search for other issues.

The developer's request, in their own words:

> $ARGUMENTS

Take the issue URL from that request (ask for it if it's missing) and treat the rest as their
profile. Read the issue thread first: if the work is already claimed, fixed by a merged pull
request, or far too big for a newcomer, don't submit a brief; explain why and what they could do
instead. Otherwise check it against the code and call `submit_brief` once. Finish with a short
summary and the path of the brief file.
