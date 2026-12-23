# Design: separate "files to change" from "files to read first"

**Status:** second version being tested; the first one failed its check · **Milestone:** after v3

## Problem

On the 100-issue eval, 63% of the code files a brief named were in the fix. Of 266 named code files,
110 weren't. Reading those briefs shows three kinds of extra file:

1. **Files to read, not change:** the example to copy from, a base class, the function being called.
   57 of the 110 are never mentioned in the brief's own suggested steps
2. **Optional or alternative work:** "you could also tighten X", "if that doesn't work, fix Y"
3. **Honest wrong guesses**

A brief had one list, `relevant_files`, with two meanings: the prompt said "files the change must
edit", the tool's own description said "files you opened that a contributor should start with". So
all three kinds went in. A beginner can't tell which files they're supposed to edit. An earlier
attempt only asked for a shorter list ("one to three files") and changed nothing.

## Change

- `submit_brief` takes two lists: `files_to_change` (the fix can't do without editing them) and
  `files_to_read` (worth opening first, with no change needed). Briefs and the web page show both
- **A check, not just a prompt:** a file to change that no suggested step mentions is sent back once.
  The agent adds the step or moves the file. Once only, so a weak model can't get stuck on it
- Optional extras and alternative fixes belong in the steps, not in `files_to_change`
- At most 5 files under "read first", so the list stays usable

## How it's judged (written before any run)

- Baseline: the published run on 100 issues. Same cases, same model
- **Tuning set, 40 issues:** the 16 whose extra files were read to find the causes, plus 24 picked by
  hash. Wording may be adjusted on these
- **Held-out set, the other 60:** run once, with the final wording. The change is kept only if, there:
  1. mean code precision goes up, with the paired 95% interval above zero, and
  2. at most 2 fewer briefs name a file the fix changed
- Only `files_to_change` is scored. A fix file listed under `files_to_read` counts as **missed**, and
  how often that happens is reported, so precision can't be bought by hiding files there

## Result of the first version: not kept (2026-12-23)

`files_to_change` was described as "only the files the fix can't do without".

| | Tuning, 40 issues | Held-out, 60 issues |
|---|---|---|
| Precision, code files | 58% → 73% | 67% → **82%** (+15 points, 95% CI +8 to +23) |
| Named a file the fix changed | 35 → 34 | 56 → **53** |
| Recall | 83% → 80% | 87% → 78% (-9 points, 95% CI -16 to -4) |
| Fix files put only under "read first" | 3 issues | 12 issues |

Precision passed. The second condition didn't: 3 fewer briefs named a fix file, and the limit was 2.

**Why:** the wording asked for the smallest possible fix. In the 12 issues, a second place with the
same bug, a type that needed a new field, or an "optional extra" that the real fix included was
marked as reading. A few were simply another valid design.

## Second version

- `files_to_change` is every file the agent **expects** the fix to edit: the problem, other places
  with the same problem, and the types, exports or lists that have to know about it
- `files_to_read` is only for files that **stay as they are**. When unsure: `files_to_change`
- The check asks for the missing step first, and offers moving the file only if it stays as it is

The 60 issues are no longer unseen, because their misses led to this wording. So they're now for
tuning too, and the same two conditions have to hold on **60 new issues**, with both versions run on
them, before this replaces the published one.

<details><summary>The 40 tuning issues</summary>

agentrail-co/software-factory#96, AlphaGBM/skills#24, anoopcodehack/DevBoard#131, apache/gravitino#7958, azukds/tubular#600, beautifier/js-beautify#1584, BeyteFlow/errlens#49, brekkylab/backlot#1606, d-kavinraja/openbridge#109, dapr/java-sdk#542, dbeaver/dbeaver#23215, DIGI-UW/OpenELIS-Global-2#5350, dmoliveira/scikit-learn-in-rust#592, dmoliveira/scikit-learn-in-rust#686, elreco/opendive#46, EvoScientist/EvoScientist#813, FlowFuse/node-red-dashboard#1593, GoogleCloudPlatform/bank-of-anthos#517, isographlabs/isograph#823, marcieltorres/safe-chat-slack-bot#97, maxgfr/brutifi#5, melgarafael/DeskcommCRM#5096, melgarafael/DeskcommCRM#5097, mindersec/minder#7477, Nano-Collective/nanocoder#2366, nushell/nushell#14278, objectionary/eo#10302, open-constructs/cdk-terrain#458, open-telemetry/semantic-conventions-genai#873, OpenRailAssociation/osrd#19364, oppia/oppia#21166, PyCalendar/icalendar#2136, super-productivity/super-productivity#10793, uber-go/nilaway#256, unit8co/darts#621, VoidenHQ/voiden#649, VoidenHQ/voiden#681, warewulf/warewulf#1417, WordPress/gutenberg#45396, zim-desktop-wiki/zim-desktop-wiki#502

</details>
