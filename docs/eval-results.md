# FirstPR eval results

FirstPR is given an issue that a merged pull request later fixed, plus the code **as it was
before the fix** (no issue thread, no web, no shell). It wins if its brief names a file the real
fix changed. Every clone was checked to sit exactly at the pre-fix commit. Method and limits:
[design/v3-evals.md](design/v3-evals.md).

## Headline: the hard set (2026-11-28)

25 issues (15 Python, 10 TypeScript) from repos with 50+ stars, including WordPress/gutenberg,
SciTools/iris, apache/magpie and microsoft/PyRIT, where **the issue text does not name the file
to change**, so the agent has to find it. Claude Code (Opus 5.5), sandbox off.

**Misses, read by hand:** `aec-model-bridge#176` (the fix created a new module *and*
registered it in an existing `tool_metadata.py` the brief missed) and `flint#3271` (the
brief pointed at the rule data the issue asks about; the merged PR instead changed the scripts
that file such issues, which is a different reasonable fix). `AlphaGBM/skills#24` counts
through folder credit: the fix only created new files, in the folder the brief named.

**Next experiment (pending):** `CODE_SEARCH_TIPS`, guidance aimed at the registration-file
miss, re-run on the same 25 cases. The A/B run stopped after 4 cases when the Claude
subscription's 5-hour usage limit was reached; it resumes with
`firstpr eval run --dataset evals/dataset-hard.jsonl --resume evals/runs/hard-tips/20261128-051548`.

**File hit rate: 92%** (23/25 issues; 95% CI 75%–98%): the brief named at least one file the real fix changed.

**Harder subset, where the issue text doesn't name the file: 92%** (23/25; 95% CI 75%–98%). On the other 0 issues the description already pointed at the file.

| Metric | Value |
|---|---|
| Cases scored | 25 |
| Hits on an existing file the fix changed (strict) | 22/25 |
| Hits by naming the folder of a file the fix created | 1 |
| Runs that crashed before the agent worked (not scored) | 0 |
| Briefs submitted | 25/25 |
| First-listed file was right (top-1) | 84% |
| Mean recall (share of fix files named) | 83% |
| Mean precision (share of named files in the fix) | 56% |
| Median time per issue | 55s |
| Total cost reported by Claude Code | $6.58 |

| Issue | Hit | File named in issue? | Named files | Files the fix changed |
|---|---|---|---|---|
| azukds/tubular#661 | ✅ | no | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` |
| Lightning-AI/pytorch-lightning#8542 | ✅ | no | `src/lightning/pytorch/callbacks/pruning.py` | `src/lightning/pytorch/callbacks/pruning.py` |
| dentalpin/dentalpin#1217 | ✅ | no | `frontend/i18n/locales/ar.json`, `frontend/i18n/locales/hi.json`, `frontend/i18n/locales/ta.json`, `frontend/i18n/locales/te.json` | `frontend/i18n/locales/ar.json`, `frontend/i18n/locales/hi.json`, `frontend/i18n/locales/ta.json`, `frontend/i18n/locales/te.json` |
| azukds/tubular#600 | ✅ | no | `tubular/dates.py`, `tubular/functions/dates.py`, `tubular/imputers.py`, `tubular/base.py`, `tubular/__init__.py` | `tubular/dates.py` |
| docling-project/docling-core#844 | ✅ | no | `docling_core/transforms/serializer/markdown.py`, `docling_core/transforms/serializer/html.py`, `docling_core/transforms/serializer/common.py` | `docling_core/transforms/serializer/markdown.py` |
| Sam-AEC/aec-model-bridge#186 | ✅ | no | `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.py`, `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.json`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py` | `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.json`, `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.py`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py` |
| Sam-AEC/aec-model-bridge#176 | ❌ | no | `packages/mcp-server-revit/src/revit_mcp_server/providers/ifc.py`, `packages/mcp-server-revit/src/revit_mcp_server/providers/base.py` | `packages/mcp-server-revit/src/revit_mcp_server/modules/ifc_diff/__init__.py`, `packages/mcp-server-revit/src/revit_mcp_server/modules/ifc_diff/module.json`, `packages/mcp-server-revit/src/revit_mcp_server/modules/ifc_diff/module.py`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py` |
| PyCalendar/icalendar#2136 | ✅ | no | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` |
| autokey/autokey#663 | ✅ | no | `lib/autokey/configmanager/predefined_user_scripts/display_window_info.pyi`, `lib/autokey/configmanager/predefined_user_scripts/new_abbreviation_from_selection.pyi`, `lib/autokey/service.py`, `lib/autokey/configmanager/predefined_user_files.py` | `lib/autokey/configmanager/predefined_user_scripts/display_window_info.pyi`, `lib/autokey/configmanager/predefined_user_scripts/new_abbreviation_from_selection.pyi` |
| microsoft/PyRIT#4494 | ✅ | no | `pyrit/datasets/seed_datasets/remote/multijail_dataset.py`, `pyrit/datasets/seed_datasets/remote/__init__.py`, `pyrit/datasets/seed_datasets/remote/aya_redteaming_dataset.py`, `pyrit/datasets/seed_datasets/remote/hixstest_dataset.py`, `pyrit/datasets/seed_datasets/remote/remote_dataset_loader.py` | `pyrit/datasets/seed_datasets/remote/__init__.py`, `pyrit/datasets/seed_datasets/remote/multijail_dataset.py` |
| brekkylab/backlot#691 | ✅ | no | `backlot/routers/atlassian.py`, `backlot/errors/atlassian.py` | `backlot/errors/atlassian.py`, `backlot/routers/atlassian.py` |
| AlphaGBM/skills#24 | ✅ (folder of new file) | no | `demo/readme.md`, `demo/investment-review.json`, `scripts/test_catalog.py`, `scripts/build_catalog.py` | `demo/stock-split-basis.json` |
| apache/magpie#2370 | ✅ | no | `tools/spec-validator/src/spec_validator/__init__.py` | `tools/spec-validator/src/spec_validator/__init__.py` |
| SciTools/iris#5390 | ✅ | no | `lib/iris/plot.py`, `lib/iris/quickplot.py` | `lib/iris/plot.py`, `lib/iris/quickplot.py` |
| EvoScientist/EvoScientist#813 | ✅ | no | `evoscientist/cli/tui_interactive.py`, `evoscientist/cli/widgets/loading_widget.py`, `evoscientist/cli/channel.py` | `evoscientist/cli/tui_interactive.py` |
| flint-fyi/flint#3271 | ❌ | no | `packages/rule-data/src/data.json`, `packages/rule-data/src/schemas.ts`, `packages/rule-data/scripts/sort-data.ts`, `packages/rule-data/src/test-utils/coverage.ts` | `packages/rule-data/scripts/file-missing-rules-issues.ts`, `packages/rule-data/scripts/report-missing-rules.ts` |
| NVIDIA/NemoClaw#2370 | ✅ | no | `src/lib/onboard.ts`, `src/nemoclaw.ts`, `docs/get-started/quickstart.md`, `.agents/skills/nemoclaw-user-get-started/skill.md` | `src/lib/onboard.ts`, `src/nemoclaw.ts` |
| darkroomengineering/lenis#215 | ✅ | no | `packages/core/src/virtual-scroll.ts`, `packages/core/src/lenis.ts`, `packages/core/src/animate.ts`, `packages/core/src/types.ts` | `packages/core/src/animate.ts` |
| OpenRailAssociation/osrd#19364 | ✅ | no | `front/src/styles/scss/applications/operationalstudies/_scenario.scss`, `front/src/applications/operationalstudies/views/scenario/components/timetable/trainlist.tsx`, `front/src/common/loaders/loader.scss`, `front/src/common/loaders/loader.tsx` | `front/src/styles/scss/applications/operationalstudies/_scenario.scss` |
| melgarafael/DeskcommCRM#5097 | ✅ | no | `app/admin`, `lib/extensions/eventos-do-modulo.ts`, `supabase/baseline.sql`, `supabase/migrations/20261121053100_9446_modulo_conectado_atraso.sql` | `app/admin`, `lib/extensions/eventos-do-modulo.ts`, `supabase/baseline.sql`, `supabase/migrations/20261127121209_9507_extensoes_rotulo_estavel_no_atraso.sql` |
| melgarafael/DeskcommCRM#5096 | ✅ | no | `components/shell/topbar.tsx`, `components/shell/usermenu.tsx`, `components/shell/searchtrigger.tsx`, `components/shell/tenantswitcher.tsx`, `components/shell/seletordeidioma.tsx` | `components/shell/topbar.tsx`, `components/shell/usermenu.tsx` |
| WordPress/gutenberg#45396 | ✅ | no | `packages/block-library/src/post-excerpt/index.php`, `packages/block-library/src/read-more/index.php`, `packages/block-library/src/post-excerpt/edit.jsx` | `packages/block-library/src/post-excerpt/index.php`, `phpunit/blocks/renderblockcorepostexcerpt.php` |
| super-productivity/super-productivity#10793 | ✅ | no | `src/app/features/tasks/task-priority.const.ts`, `src/app/features/config/global-config.model.ts`, `src/app/features/config/priority-icon-preset-select/priority-icon-preset-select.component.ts`, `src/app/t.const.ts`, `src/assets/i18n/en.json` | `src/app/features/tasks/task-priority.const.ts` |
| open-constructs/cdk-terrain#458 | ✅ | no | `packages/cdktn/src/validations/target-versions.ts`, `packages/@cdktn/commons/src/config.ts`, `packages/@cdktn/provider-schema/src/emission-check.ts` | `packages/@cdktn/commons/src/config.ts`, `packages/cdktn/src/validations/target-versions.ts` |
| Nano-Collective/nanocoder#2366 | ✅ | no | `source/wizards/templates/provider-templates.ts` | `plugins/vscode/media/chat-panel.html`, `source/wizards/templates/provider-templates.ts` |

Method and limits: [docs/design/v3-evals.md](https://github.com/BontoJamesRod/firstpr/blob/main/docs/design/v3-evals.md). Small samples have wide intervals; a brief can name a valid alternative file and still count as a miss.


## The first set: mostly easy (2026-11-28)

23 issues, but in 18 of them the issue text already named a file to change, so a hit there
mostly shows the agent read the issue carefully. Kept for reference.

**File hit rate: 100%** (23/23 issues; 95% CI 86%–100%): the brief named at least one file the real fix changed.

**Harder subset, where the issue text doesn't name the file: 100%** (5/5; 95% CI 57%–100%). On the other 18 issues the description already pointed at the file.

| Metric | Value |
|---|---|
| Cases scored | 23 |
| Hits on an existing file the fix changed (strict) | 23/23 |
| Hits by naming the folder of a file the fix created | 0 |
| Runs that crashed before the agent worked (not scored) | 0 |
| Briefs submitted | 23/23 |
| First-listed file was right (top-1) | 96% |
| Mean recall (share of fix files named) | 92% |
| Mean precision (share of named files in the fix) | 61% |
| Median time per issue | 51s |
| Total cost reported by Claude Code | $6.07 |

| Issue | Hit | File named in issue? | Named files | Files the fix changed |
|---|---|---|---|---|
| Kuldeeep18/LeadOrbit#749 | ✅ | yes | `backend/leads/views.py` | `backend/leads/views.py` |
| RealOrangeOne/django-tasks-db#70 | ✅ | yes | `django_tasks_db/management/commands/db_worker.py` | `django_tasks_db/management/commands/db_worker.py` |
| Kuldeeep18/LeadOrbit#695 | ✅ | yes | `backend/leads/serializers.py`, `backend/leads/models.py`, `frontend/leads.html` | `backend/leads/serializers.py` |
| EvoScientist/EvoScientist#793 | ✅ | yes | `evoscientist/cli/commands.py`, `evoscientist/langgraph_dev/manager.py`, `evoscientist/cli/server_cmd.py` | `evoscientist/cli/commands.py`, `evoscientist/langgraph_dev/manager.py` |
| azukds/tubular#661 | ✅ | no | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` |
| mosaico-labs/mosaico#1218 | ✅ | yes | `mosaicod/crates/mosaicod-build/build.rs`, `mosaicod/crates/mosaicod-build/src/lib.rs` | `mosaicod/crates/mosaicod-build/build.rs`, `mosaicod/crates/mosaicod-build/src/lib.rs` |
| repowise-dev/repowise#6334 | ✅ | yes | `packages/core/src/repowise/core/test_runners/stacks.py`, `packages/core/src/repowise/core/evidence/setup.py`, `packages/core/src/repowise/core/evidence/ci_snippet.py` | `packages/core/src/repowise/core/evidence/profile_formats/junit.py`, `packages/core/src/repowise/core/test_runners/stacks.py` |
| future-agi/future-agi#2166 | ✅ | yes | `frontend/src/sections/dashboards/widgetchart.jsx`, `frontend/src/sections/dashboards/widgeteditorview.jsx`, `frontend/src/sections/dashboards/widgetutils.js`, `frontend/src/theme/data-colors.js`, `frontend/src/sections/dashboards/chartlegend.jsx` | `frontend/src/sections/dashboards/chartcolors.js`, `frontend/src/sections/dashboards/widgetchart.jsx`, `frontend/src/sections/dashboards/widgeteditorview.jsx` |
| iamahsanmehmood/openskp#566 | ✅ | yes | `examples/python/batch_convert.py`, `examples/python/export_glb.py`, `examples/python/bill_of_materials.py`, `packages/python/src/openskp/export/glb.py`, `packages/python/src/openskp/errors.py` | `examples/python/batch_convert.py` |
| Valen-Team/Roller#171 | ✅ | yes | `src/roller/cli/commands.py`, `src/roller/cli/parser.py`, `src/roller/docker_runtime.py`, `src/roller/cli/preflight.py`, `src/roller/sandbox.py` | `src/roller/cli/commands.py`, `src/roller/cli/doctor.py`, `src/roller/cli/parser.py` |
| Valen-Team/Roller#172 | ✅ | yes | `src/roller/cli/bench.py`, `src/roller/cli/parser.py` | `src/roller/cli/bench.py`, `src/roller/cli/parser.py` |
| exmergo/dex#1614 | ✅ | yes | `packages/dex-core/src/exmergo_dex_core/transform/global_edits.py`, `packages/dex-core/src/exmergo_dex_core/transform/refactor_compare.py`, `packages/dex-core/src/exmergo_dex_core/transform/commands.py` | `packages/dex-core/src/exmergo_dex_core/transform/global_edits.py` |
| FROWNINGdev/orm-lens#351 | ✅ | yes | `cli/orm_lens/parser.py` | `cli/orm_lens/parser.py` |
| Lightning-AI/pytorch-lightning#8542 | ✅ | no | `src/lightning/pytorch/callbacks/pruning.py` | `src/lightning/pytorch/callbacks/pruning.py` |
| dentalpin/dentalpin#1217 | ✅ | no | `frontend/i18n/locales/ar.json`, `frontend/i18n/locales/hi.json`, `frontend/i18n/locales/ta.json`, `frontend/i18n/locales/te.json` | `frontend/i18n/locales/ar.json`, `frontend/i18n/locales/hi.json`, `frontend/i18n/locales/ta.json`, `frontend/i18n/locales/te.json` |
| azukds/tubular#600 | ✅ | no | `tubular/dates.py`, `tubular/functions/dates.py`, `tubular/mapping.py`, `tubular/__init__.py`, `tubular/base.py` | `tubular/dates.py` |
| generative-computing/mellea-skills-compiler#110 | ✅ | yes | `tests/mellea_skills_compiler/test_pin_consistency.py`, `src/mellea_skills_compiler/export/targets/pi.py`, `src/mellea_skills_compiler/constants.py` | `src/mellea_skills_compiler/constants.py` |
| docling-project/docling-core#844 | ✅ | no | `docling_core/transforms/serializer/markdown.py`, `docling_core/transforms/serializer/html.py`, `docling_core/transforms/serializer/common.py` | `docling_core/transforms/serializer/markdown.py` |
| shakewingo/Tadpole#6 | ✅ | yes | `agent_from_scratch/evals/bench/dataset.py`, `agent_from_scratch/evals/bench/run.py`, `agent_from_scratch/evals/readme.md` | `agent_from_scratch/evals/bench/dataset.py` |
| MINT-SJTU/RoboScope-Kit#198 | ✅ | yes | `examples/rt1/run_native.py`, `examples/rt1/compare_native.py`, `packages/roboscope-kit/pyproject.toml`, `packages/roboscope-kit/uv.lock`, `packages/roboscope-kit/changelog.md` | `examples/rt1/compare_native.py`, `examples/rt1/run_native.py`, `packages/roboscope-kit/pyproject.toml`, `packages/roboscope-kit/uv.lock` |
| MINT-SJTU/RoboScope-Kit#199 | ✅ | yes | `examples/robomimic/compare_native.py`, `examples/robomimic/download_model_zoo.py`, `packages/roboscope-kit/pyproject.toml`, `packages/roboscope-kit/changelog.md`, `packages/roboscope-kit/uv.lock` | `examples/robomimic/compare_native.py`, `examples/robomimic/download_model_zoo.py` |
| Sam-AEC/aec-model-bridge#205 | ✅ | yes | `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py`, `packages/mcp-server-revit/src/revit_mcp_server/config.py`, `packages/mcp-server-revit/src/revit_mcp_server/mcp_apps.py`, `packages/mcp-server-revit/src/revit_mcp_server/providers/tool_search.py`, `packages/mcp-server-revit/scripts/generate_tool_docs.py` | `packages/mcp-server-revit/pyproject.toml`, `packages/mcp-server-revit/src/revit_mcp_server/config.py`, `packages/mcp-server-revit/src/revit_mcp_server/locale_descriptions.py`, `packages/mcp-server-revit/src/revit_mcp_server/locales/nl.json`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py` |
| Sam-AEC/aec-model-bridge#193 | ✅ | yes | `packages/mcp-server-revit/src/revit_mcp_server/elicitation.py`, `packages/mcp-server-revit/src/revit_mcp_server/mcp_server.py`, `packages/mcp-server-revit/src/revit_mcp_server/panel_server.py`, `packages/mcp-server-revit/src/revit_mcp_server/providers/approval_provider.py`, `panel/app.js` | `packages/mcp-server-revit/src/revit_mcp_server/elicitation.py`, `packages/mcp-server-revit/src/revit_mcp_server/mcp_server.py`, `packages/mcp-server-revit/src/revit_mcp_server/panel_server.py` |

Method and limits: [docs/design/v3-evals.md](https://github.com/BontoJamesRod/firstpr/blob/main/docs/design/v3-evals.md). Small samples have wide intervals; a brief can name a valid alternative file and still count as a miss.
