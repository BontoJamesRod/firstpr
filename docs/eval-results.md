# FirstPR eval results

**File hit rate: 100%** (23/23 issues; 95% CI 86%–100%): the brief named at least one file the real fix changed.

**Harder subset, where the issue text doesn't name the file: 100%** (5/5; 95% CI 57%–100%). On the other 18 issues the description already pointed at the file.

| Metric | Value |
|---|---|
| Cases scored | 23 |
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
