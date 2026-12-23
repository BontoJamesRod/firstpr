# FirstPR eval results

FirstPR is given an issue that a merged pull request later fixed, plus the code **as it was
before the fix** (no issue thread, no web, no shell). It wins if its brief names a file the real
fix changed. Every clone was checked to sit exactly at the pre-fix commit. Method and limits:
[design/v3-evals.md](design/v3-evals.md).

## Headline: two file lists (2026-12-23)

The same 100 issues, model and scoring as the run below, with briefs that separate **files to
change** from **files to read first**. 40 of the issues were used for tuning; 60 were run once.

| Metric | One list | Two lists |
|---|---|---|
| Named a fix file under "files to change" | 91/100 | 87/100 (95% CI 79%–92%) |
| Named a fix file in either list | 91/100 | 90/100 (95% CI 83%–94%) |
| Briefs with no unneeded code file | 39/100 | **74/100** |
| Mean precision, code files | 63% | **79%** |
| Mean precision, all files | 55% | 74% |
| Mean recall | 85% | 79% |
| First-listed file was right | 81% | 82% |
| Median time per issue | 47s | 48s |
| Total cost reported by Claude Code | $28.52 | $30.01 |

**It failed one of its two conditions.** The plan, written before the runs, allowed at most 2 fewer
hits on the 60 held-out issues, and there were 3. It was kept anyway, because those hits hadn't been
lost: the file is in the brief, under "read first", and the old briefs had listed it without a step
that made the real change there. That reasoning came after the result, so weigh it accordingly.
Details: [design/files-to-change.md](design/files-to-change.md).

<details>
<summary><b>All 100 issues</b> (files to change, up to five each)</summary>

📖 = the fix file is only under "read first".

| Issue | Hit | Files to change | Files the fix changed |
|---|---|---|---|
| azukds/tubular#661 | ✅ | `tubular/aggregations.py`, `tubular/functions/aggregations.py` | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` |
| Lightning-AI/pytorch-lightning#8542 | ✅ | `src/lightning/pytorch/callbacks/pruning.py` | `src/lightning/pytorch/callbacks/pruning.py` |
| azukds/tubular#600 | ✅ | `tubular/dates.py`, `tubular/functions/dates.py`, `tubular/__init__.py`, `changelog.rst` | `tubular/dates.py` |
| PyCalendar/icalendar#2136 | ✅ | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` |
| brekkylab/backlot#691 | ✅ | `backlot/routers/atlassian.py`, `backlot/errors/atlassian.py` | `backlot/errors/atlassian.py`, `backlot/routers/atlassian.py` |
| AlphaGBM/skills#24 | ✅ (folder of new file) | `demo/split-basis-comparison.json`, `demo/readme.md`, `scripts/test_split_basis_example.py` | `demo/stock-split-basis.json` |
| EvoScientist/EvoScientist#813 | ✅ | `evoscientist/cli/tui_interactive.py` | `evoscientist/cli/tui_interactive.py` |
| NVIDIA/NemoClaw#2370 | ✅ | `src/lib/onboard.ts`, `src/nemoclaw.ts` | `src/lib/onboard.ts`, `src/nemoclaw.ts` |
| OpenRailAssociation/osrd#19364 | ✅ | `front/src/styles/scss/applications/operationalstudies/_scenario.scss` | `front/src/styles/scss/applications/operationalstudies/_scenario.scss` |
| melgarafael/DeskcommCRM#5097 | ✅ | `supabase/migrations/20261222000000_9447_modulo_conectado_rotulo_estavel.sql`, `supabase/baseline.sql`, `lib/extensions/eventos-do-modulo.ts`, `app/admin/(protected)/extensoes/page.tsx`, `app/admin/(protected)/extensoes/_lido-em.tsx` | `app/admin/(protected)/extensoes/_components/leitura-dos-eventos.tsx`, `app/admin/(protected)/extensoes/page.tsx`, `lib/extensions/eventos-do-modulo.ts`, `supabase/baseline.sql`, `supabase/migrations/20261127121209_9507_extensoes_rotulo_estavel_no_atraso.sql` |
| melgarafael/DeskcommCRM#5096 | ✅ | `components/shell/topbar.tsx`, `components/shell/searchtrigger.tsx`, `components/shell/mobilesidebar.tsx` | `components/shell/topbar.tsx`, `components/shell/usermenu.tsx` |
| WordPress/gutenberg#45396 | ✅ | `packages/block-library/src/post-excerpt/index.php` | `packages/block-library/src/post-excerpt/index.php` |
| super-productivity/super-productivity#10793 | ✅ | `src/app/features/tasks/task-priority.const.ts`, `src/app/features/config/global-config.model.ts`, `src/app/features/config/priority-icon-preset-select/priority-icon-preset-select.component.ts`, `src/app/t.const.ts`, `src/assets/i18n/en.json` | `src/app/features/tasks/task-priority.const.ts` |
| open-constructs/cdk-terrain#458 | ✅ | `packages/cdktn/src/validations/target-versions.ts`, `packages/@cdktn/commons/src/config.ts` | `packages/@cdktn/commons/src/config.ts`, `packages/cdktn/src/validations/target-versions.ts` |
| Nano-Collective/nanocoder#2366 | ✅ | `source/wizards/templates/provider-templates.ts` | `plugins/vscode/media/chat-panel.html`, `source/wizards/templates/provider-templates.ts` |
| d-kavinraja/openbridge#109 | ✅ | `readme.md`, `docs/troubleshooting.md`, `bin/cli.js` | `bin/cli.js` |
| elreco/opendive#46 | ❌ | `docs/keyboard-smoke-test.md`, `contributing.md` | `scripts/bench-results.js`, `scripts/bench.js`, `scripts/smoke.js` |
| neomjs/neo#24377 | ❌ | `test/playwright/e2e/portal/examplescatalognl.spec.mjs` | `examples/component/wrapper/openstreetmaps/maincontainer.mjs`, `examples/component/wrapper/openstreetmaps/maincontainercontroller.mjs` |
| d-kavinraja/openbridge#104 | ✅ | `bin/cli.js` | `bin/cli.js` |
| uber-go/nilaway#256 | ✅ | `assertion/function/assertiontree/parse_expr_producer.go` | `assertion/function/assertiontree/parse_expr_producer.go` |
| skudra-go/ant#503 | ✅ | `query_raw.go` | `query_raw.go` |
| atharvamhaske/gofunc#35 | ✅ | `internal/labs/catalog.json`, `web/public/labs.json`, `internal/labs/labs_test.go` | `internal/labs/catalog.json`, `web/public/labs.json` |
| crossplane-contrib/provider-upjet-gcp#1137 | ✅ | `config/cluster/redis/config.go`, `config/namespaced/redis/config.go`, `apis/cluster/redis/v1beta2/zz_instance_terraformed.go`, `apis/namespaced/redis/v1beta1/zz_instance_terraformed.go` | `apis/cluster/redis/v1beta2/zz_instance_terraformed.go`, `apis/namespaced/redis/v1beta1/zz_instance_terraformed.go`, `config/cluster/redis/config.go`, `config/namespaced/redis/config.go` |
| isographlabs/isograph#823 | ✅ | `crates/isograph_compiler/src/watch.rs`, `crates/isograph_compiler/src/read_files.rs` | `crates/isograph_compiler/src/read_files.rs`, `crates/isograph_compiler/src/watch.rs` |
| dmoliveira/scikit-learn-in-rust#686 | ✅ (folder of new file) | `benchmarks/check_forest_lanes.py`, `benchmarks/test_forest_lanes.py` | `benchmarks/benchatlas_forest_lanes_replay.py` |
| dmoliveira/scikit-learn-in-rust#592 | ✅ (folder of new file) | `benchmarks/ecg_training_replay.py`, `benchmarks/test_ecg_training_replay.py`, `docs/research/benchatlas-746357ff/readme.md` | `benchmarks/benchatlas_ecg_replay.py` |
| maxgfr/brutifi#5 | 📖 read first | `src/main.rs`, `assets/fonts/notosanscjk.ttf`, `cargo.toml` | `src/app.rs`, `src/screens/crack.rs`, `src/screens/scan_capture.rs`, `src/theme.rs` |
| objectionary/eo#10302 | ✅ | `eo-lowering/src/main/resources/org/eolang/lowering/rendering.xsl`, `eo-lowering/src/main/resources/org/eolang/lowering/atoms.yaml`, `eo-runtime/src/main/java/org/eolang/slice.java` | `eo-lowering/src/main/resources/org/eolang/lowering/rendering.xsl` |
| opensearch-project/opensearch-prometheus-exporter#45 | ✅ | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscatalog.java`, `src/main/java/org/opensearch/plugin/prometheus/rest/restprometheusmetricsaction.java`, `src/main/java/org/opensearch/plugin/prometheus/filter/prometheusactionfilter.java`, `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java` | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscatalog.java`, `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java`, `src/main/java/org/opensearch/plugin/prometheus/filter/prometheusactionfilter.java`, `src/main/java/org/opensearch/plugin/prometheus/rest/restprometheusmetricsaction.java` |
| opensearch-project/opensearch-prometheus-exporter#276 | ✅ | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java` | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java` |
| datallmhub/agentflow4j#154 | ❌ | `docs/samples.md`, `docs/llm-providers.md` | `agentflow4j-samples/src/main/resources/application.yml` |
| jonas-grgt/ktea#22 | ✅ | `ui/pages/cgroups_page/cgroups_page.go`, `cmd/ktea/main.go` | `cmd/ktea/main.go`, `ui/pages/cgroups_page/cgroups_page.go` |
| stackshy/cloudemu#1833 | ❌ | `providers/aws/secretsmanager/secretsmanager.go` | `server/aws/secretsmanager/operations.go` |
| Paca-AI/paca#1091 | ✅ | `apps/acp-bridge/internal/acpclient/acpclient.go`, `apps/acp-bridge/internal/runner/runner.go` | `apps/acp-bridge/internal/acpclient/acpclient.go`, `apps/acp-bridge/internal/cli/cli.go`, `apps/acp-bridge/internal/runner/runner.go` |
| stackshy/cloudemu#1699 | ✅ | `server/aws/elasticache/operations.go`, `server/aws/elasticache/types.go` | `server/aws/elasticache/operations.go`, `server/aws/elasticache/types.go` |
| mindersec/minder#7426 | ✅ | `cmd/cli/app/exception/create.go` | `cmd/cli/app/exception/create.go` |
| anoopcodehack/DevBoard#131 | ❌ | `devboard/client/src/components/task/taskmodal.jsx` | `devboard/client/src/pages/dashboard.jsx` |
| spiceai/spiceai#4519 | ✅ | `bin/spice/src/github/release.rs` | `bin/spice/src/github/release.rs` |
| etiennebacher/jarl#759 | ✅ | `crates/jarl-core/src/lints/base/any_is_na/any_is_na.rs`, `crates/jarl-core/src/lints/base/any_is_na/mod.rs` | `crates/jarl-core/src/lints/base/any_is_na/any_is_na.rs`, `crates/jarl-core/src/lints/base/any_is_na/mod.rs`, `crates/jarl/src/output_format.rs` |
| dbeaver/dbeaver#23215 | ✅ | `plugins/org.jkiss.dbeaver.tasks.native.ui/src/org/jkiss/dbeaver/tasks/ui/nativetool/internal/tasknativeuimessages.properties` | `plugins/org.jkiss.dbeaver.tasks.native.ui/src/org/jkiss/dbeaver/tasks/ui/nativetool/internal/tasknativeuimessages.properties` |
| dbeaver/dbeaver#22812 | ✅ | `plugins/org.jkiss.dbeaver.model/src/org/jkiss/dbeaver/model/sql/sqlconstants.java` | `plugins/org.jkiss.dbeaver.model/src/org/jkiss/dbeaver/model/sql/sqlconstants.java` |
| JabRef/jabref#17686 | ✅ | `jabgui/src/main/java/org/jabref/gui/collab/entrychange/entrychangedetailsview.java`, `jabgui/src/main/java/org/jabref/gui/collab/databasechangedetailsviewfactory.java`, `jabgui/src/main/java/org/jabref/gui/collab/databasechangesresolverdialog.java`, `jabgui/src/main/java/org/jabref/gui/dialogs/backupuimanager.java`, `jablib/src/main/resources/l10n/jabref_en.properties` | `jabgui/src/main/java/org/jabref/gui/collab/databasechangesresolverdialog.java`, `jabgui/src/main/java/org/jabref/gui/desktop/os/nativedesktop.java`, `jabgui/src/main/java/org/jabref/gui/dialogs/backupuimanager.java` |
| apache/gravitino#7958 | ✅ | `api/src/main/java/org/apache/gravitino/namespace.java` | `api/src/main/java/org/apache/gravitino/namespace.java` |
| apache/druid#13125 | ✅ | `sql/src/main/java/org/apache/druid/sql/calcite/planner/calciterulesmanager.java` | `sql/src/main/java/org/apache/druid/sql/calcite/planner/calciterulesmanager.java` |
| beautifier/js-beautify#2141 | ✅ | `js/src/javascript/tokenizer.js`, `python/jsbeautifier/javascript/tokenizer.py`, `test/data/javascript/node.mustache`, `test/data/javascript/python.mustache` | `js/src/javascript/tokenizer.js`, `python/jsbeautifier/javascript/tokenizer.py` |
| beautifier/js-beautify#1584 | ✅ | `js/src/index.js`, `js/index.js` | `js/index.js`, `js/src/index.js` |
| MaxOhn/Bathbot#844 | ✅ | `bathbot-cards/src/skills/description.rs` | `bathbot-cards/src/skills/description.rs` |
| MaxOhn/Bathbot#739 | ✅ | `bathbot-util/src/tourney_badges.rs` | `bathbot-util/src/tourney_badges.rs` |
| posit-dev/orbital#69 | ✅ | `src/orbital/translate.py` | `src/orbital/translate.py` |
| unit8co/darts#621 | ✅ | `darts/utils/likelihood_models/torch.py` | `darts/utils/likelihood_models/torch.py` |
| unit8co/darts#1813 | ✅ | `darts/utils/likelihood_models/torch.py` | `darts/utils/likelihood_models/torch.py` |
| oppia/oppia#21166 | ✅ | `core/domain/email_manager.py`, `core/domain/topic_services.py`, `core/feconf.py`, `core/storage/email/gae_models.py` | `core/controllers/story_editor.py`, `core/domain/email_manager.py`, `core/feconf.py`, `core/storage/email/gae_models.py` |
| marcieltorres/safe-chat-slack-bot#97 | ✅ | `src/rules/constants.py`, `src/rules/pattern.py`, `src/locales/en/lc_messages/base.po`, `src/locales/pt_br/lc_messages/base.po`, `pyproject.toml` | `pyproject.toml`, `src/locales/en/lc_messages/base.po`, `src/locales/pt_br/lc_messages/base.po`, `src/rules/constants.py`, `src/rules/pattern.py` |
| Meteor-Community-Packages/meteor-publish-composite#188 | 📖 read first | `.github/workflows/test.yml`, `package.json` | `package.js` |
| agentrail-co/software-factory#181 | ❌ | `.github/discussion_template/show-and-tell.yml`, `.github/discussion_template/q-and-a.yml`, `examples/community/readme.md`, `.github/issue_template/config.yml`, `docs/readme.md` | `packages/cli/src/workspace.ts` |
| FlowFuse/node-red-dashboard#1593 | ✅ | `nodes/config/ui_base.html` | `nodes/config/ui_base.html` |
| lucid-softworks/browser#29 | ✅ | `crates/js/src/bootstrap/browser_env.js` | `crates/js/src/bootstrap/browser_env.js`, `crates/js/src/lib.rs` |
| lucid-softworks/browser#34 | ✅ | `crates/js/src/bootstrap/browser_env.js` | `crates/js/src/bootstrap/browser_env.js`, `crates/js/src/lib.rs` |
| precogly/precogly#310 | ✅ | `frontend/src/features/guest-editor/hooks/useguestmodel.ts`, `frontend/src/features/guest-editor/hooks/useguestdiagramstate.ts`, `frontend/src/features/guest-editor/guestlayout.tsx` | `frontend/src/features/guest-editor/components/guesteditorheader.tsx`, `frontend/src/features/guest-editor/guestlayout.tsx`, `frontend/src/features/guest-editor/hooks/useguestdiagramstate.ts`, `frontend/src/features/guest-editor/hooks/useguestmodel.ts` |
| BeyteFlow/errlens#49 | ✅ | `lib/database.json`, `locales/en.json`, `lib/matcher.ts` | `lib/database.json`, `lib/matcher.ts`, `locales/en.json` |
| manasseh-fikadu/bield#264 | ✅ | `internal/files/ops.go` | `internal/files/ops.go` |
| meshery/meshery#21042 | ✅ | `ui/components/meshery-mesh-interface/patternservice/rjsfcustomcomponents/customselectwidget.tsx` | `ui/components/meshery-mesh-interface/patternservice/rjsfcustomcomponents/customselectwidget.tsx` |
| l3montree-dev/devguard#3504 | ✅ | `controllers/org_controller.go`, `router/org_router.go` | `controllers/org_controller.go`, `dtos/invited_user_dto.go` |
| apache/hertzbeat#994 | ✅ | `hertzbeat-manager/src/main/resources/define/app-superset.yml`, `home/docs/help/superset.md`, `home/i18n/zh-cn/docusaurus-plugin-content-docs/current/help/superset.md`, `home/sidebars.json` | `hertzbeat-manager/src/main/resources/define/app-superset.yml`, `home/sidebars.json` |
| CategoricalData/CQL#202 | ✅ | `src/catdata/cql/exp/combinatorparser.java`, `src/catdata/cql/exp/cqlpreprocessor.java`, `src/catdata/program.java` | `src/catdata/cql/exp/combinatorparser.java`, `src/catdata/cql/exp/cqlimports.java`, `src/catdata/cql/exp/cqlmultidriver.java`, `src/catdata/program.java` |
| GoogleCloudPlatform/bank-of-anthos#517 | ✅ | `src/accounts/accounts-db/k8s/overlays/development/accounts-db.yaml`, `src/ledger/ledger-db/k8s/overlays/development/ledger-db.yaml`, `kubernetes-manifests/accounts-db.yaml`, `kubernetes-manifests/ledger-db.yaml`, `extras/cloudsql/kubernetes-manifests/config.yaml` | `kubernetes-manifests/accounts-db.yaml`, `kubernetes-manifests/ledger-db.yaml`, `src/accounts/accounts-db/k8s/overlays/development/accounts-db.yaml`, `src/ledger/ledger-db/k8s/overlays/development/ledger-db.yaml` |
| marcoroth/turbo_power#53 | ✅ | `src/actions/form.ts` | `src/actions/form.ts` |
| marcoroth/turbo_power#18 | ✅ | `src/actions/turbo.ts` | `src/actions/turbo.ts` |
| anoopcodehack/DevBoard#28 | ✅ | `devboard/client/src/components/board/kanbanboard.jsx` | `devboard/client/src/components/board/kanbanboard.jsx` |
| sfu-db/connector-x#820 | ✅ | `connectorx/src/source_router.rs` | `connectorx/src/source_router.rs`, `connectorx/src/sources/postgres/connection.rs` |
| nodeSolidServer/node-solid-server#1793 | ✅ | `lib/ldp.mjs`, `lib/handlers/get.mjs` | `lib/handlers/get.mjs`, `lib/ldp.mjs` |
| sourcefrog/cargo-mutants#407 | ✅ | `src/main.rs`, `src/options.rs`, `src/cargo.rs`, `src/config.rs` | `src/cargo.rs`, `src/main.rs`, `src/options.rs` |
| Arcadia-Solutions/Arcadia#551 | ✅ | `frontend/src/components/edition_group/createorediteditiongroup.vue` | `frontend/src/components/edition_group/createorediteditiongroup.vue`, `frontend/src/components/staff/arcadiasettings.vue`, `frontend/src/components/title_group/createoredittitlegroup.vue`, `frontend/src/services/helpers.ts` |
| open-telemetry/semantic-conventions-genai#873 | ✅ | `model/gen-ai/spans.yaml`, `docs/readme.md`, `changelog.d/873.clarification.md` | `model/gen-ai/spans.yaml` |
| brekkylab/backlot#1606 | ✅ | `backlot/routers/atlassian.py`, `backlot/errors/atlassian.py` | `backlot/errors/atlassian.py`, `backlot/routers/atlassian.py` |
| p2r3/convert#148 | ✅ | `src/handlers/goldsrcbmp.ts`, `src/formats.ts`, `src/handlers/index.ts` | `src/formats.ts`, `src/handlers/goldsrcbmp.ts`, `src/handlers/goldsrcbmp/bmp.ts`, `src/handlers/goldsrcbmp/palette.ts`, `src/handlers/index.ts` |
| ember-bootstrap/ember-bootstrap#1864 | ✅ | `ember-bootstrap/src/components/bs-form/element/control/radio.gjs`, `ember-bootstrap/src/components/bs-form/element.gjs` | `ember-bootstrap/src/components/bs-form/element.gjs` |
| mindersec/minder#7477 | ✅ | `cmd/cli/app/exception/create.go` | `cmd/cli/app/exception/create.go` |
| konflux-ci/konflux-ci#10337 | ✅ | `operator/internal/controller/ui/konfluxui_controller.go` | `operator/internal/controller/ui/konfluxui_controller.go` |
| warpstreamlabs/bento#338 | ✅ | `internal/impl/nats/input_os.go` | `internal/impl/nats/input_os.go` |
| skudra-go/ant#651 | ✅ | `secure/secure.go` | `secure/secure.go` |
| hiero-ledger/hiero-mirror-node#13130 | ✅ | `importer/src/main/java/org/hiero/mirror/importer/downloader/block/transformer/abstractblocktransactiontransformer.java`, `importer/src/main/java/org/hiero/mirror/importer/downloader/block/transformer/blocktransactiontransformation.java`, `importer/src/main/java/org/hiero/mirror/importer/downloader/block/transformer/blocktransactiontransformerfactory.java`, `importer/src/main/java/org/hiero/mirror/importer/downloader/block/blockfiletransformer.java`, `build.gradle.kts` | `importer/src/main/java/org/hiero/mirror/importer/downloader/block/blockfiletransformer.java` |
| VoidenHQ/voiden#681 | ✅ | `apps/ui/src/core/editors/voiden/extensions/cmdall.tsx`, `apps/ui/src/core/editors/voiden/extensions/seamlessnavigation.ts` | `apps/ui/src/core/editors/voiden/extensions/cmdall.tsx` |
| VoidenHQ/voiden#649 | ✅ | `apps/ui/src/core/request-engine/hooks/usesendrequest.ts`, `apps/ui/src/core/request-engine/stores/responsestore.ts`, `apps/ui/src/core/request-engine/components/responsepanelcontainer.tsx` | `apps/ui/src/core/request-engine/components/batchexecutionsummary.tsx`, `apps/ui/src/core/request-engine/components/responsepanelcontainer.tsx`, `apps/ui/src/core/request-engine/hooks/usesendrequest.ts`, `apps/ui/src/core/request-engine/stores/responsestore.ts`, `apps/ui/src/core/request-engine/utils/batchexecution.ts` |
| nushell/nushell#14278 | ✅ | `crates/nu-command/src/filters/uniq_by.rs`, `crates/nu-command/src/filters/uniq.rs` | `crates/nu-command/src/filters/uniq.rs`, `crates/nu-command/src/filters/uniq_by.rs` |
| DIGI-UW/OpenELIS-Global-2#5348 | ✅ | `frontend/src/components/notebook/notebookdashboard.jsx` | `frontend/src/components/notebook/notebookdashboard.jsx` |
| DIGI-UW/OpenELIS-Global-2#5350 | ✅ | `frontend/src/components/nonconform/common/ncecorrectiveaction.jsx` | `frontend/src/components/nonconform/common/ncecorrectiveaction.jsx` |
| kestra-io/kestra#23650 | ✅ | `ui/packages/design-system/src/components/form/kseditor.vue`, `ui/src/composables/usereadonlyyamlkeys.ts` | `ui/packages/design-system/src/components/form/kseditor.stories.ts`, `ui/packages/design-system/src/components/form/kseditor.vue`, `ui/src/composables/usereadonlyyamlkeys.ts` |
| kestra-io/kestra#23899 | ✅ | `ui/src/components/executions/composables/useselectedtaskrun.ts`, `ui/src/components/executions/taskrunactions.vue`, `ui/src/components/executions/gantt.vue` | `ui/src/components/executions/composables/useselectedtaskrun.ts`, `ui/src/components/executions/taskrunactions.vue` |
| dapr/java-sdk#542 | ✅ | `examples/src/main/java/io/dapr/examples/pubsub/publisherwithtracing.java`, `examples/src/main/java/io/dapr/examples/tracing/invokeclient.java`, `examples/src/main/java/io/dapr/examples/tracing/readme.md`, `examples/src/main/java/io/dapr/examples/pubsub/readme.md` | `examples/src/main/java/io/dapr/examples/pubsub/publisherwithtracing.java`, `examples/src/main/java/io/dapr/examples/tracing/invokeclient.java` |
| MartinPacker/md2pptx#250 | ✅ | `md2pptx`, `paragraph.py` | `md2pptx` |
| zim-desktop-wiki/zim-desktop-wiki#502 | ✅ | `zim/plugins/versioncontrol/git.py`, `zim/plugins/versioncontrol/__init__.py` | `zim/plugins/versioncontrol/git.py` |
| zim-desktop-wiki/zim-desktop-wiki#2241 | ✅ | `zim/plugins/bookmarksbar.py` | `zim/plugins/bookmarksbar.py` |
| agentrail-co/software-factory#96 | ✅ | `examples/gates/license_check.yaml`, `examples/readme.md` | `examples/gates/license_check.yaml` |
| open-telemetry/opentelemetry-go-compile-instrumentation#2033 | ✅ | `tool/internal/setup/match.go`, `tool/internal/setup/setup.go`, `tool/cmd/otelc/main.go`, `tool/util/shared.go` | `tool/cmd/otelc/main.go`, `tool/internal/setup/match.go`, `tool/internal/setup/setup.go`, `tool/util/shared.go` |
| l3montree-dev/devguard#1898 | 📖 read first | `services/webhook_service.go` | `controllers/webhook_controller.go`, `shared/thirdparty_integration_events.go` |
| warewulf/warewulf#1417 | ✅ | `internal/app/wwctl/overlay/imprt/main.go` | `internal/app/wwctl/overlay/imprt/main.go` |
| open-telemetry/opentelemetry-collector-contrib#54119 | ✅ | `exporter/awss3exporter/config.go`, `exporter/awss3exporter/factory.go` | `.chloggen/awss3exporter-validate-routing-keys.yaml`, `exporter/awss3exporter/config.go`, `exporter/awss3exporter/factory.go` |
| apache/dolphinscheduler-sdk-python#90 | ✅ | `src/pydolphinscheduler/tasks/hive_cli.py`, `src/pydolphinscheduler/constants.py`, `src/pydolphinscheduler/tasks/__init__.py`, `docs/source/tasks/hive_cli.rst`, `tests/tasks/test_hive_cli.py` | `examples/yaml_define/hivecli.yaml`, `src/pydolphinscheduler/constants.py`, `src/pydolphinscheduler/examples/task_hive_cli_example.py`, `src/pydolphinscheduler/tasks/__init__.py`, `src/pydolphinscheduler/tasks/hive_cli.py` |
| ktwu01/benchmark-radar#1723 | ❌ | `data/model_cards.yml` | `data/arxiv_backfill.yml`, `data/requested_github_repositories.yml` |

</details>

## Before that: one list (2026-12-23)

100 issues from 78 repos with 50+ stars (20 Go, 19 Python, 18 Java, 16 TypeScript, 14 Rust, 13
JavaScript; at most 2 per repo), where **the issue text doesn't give away the file to change**: no
path, file name, module path or class named after it. Run through Claude Code with FirstPR's default
model and prompt, sandbox off.

**The brief named a file the fix changed or created in 91 of 100 issues** (95% CI 84%–95%). In 3
more it named the right folder for a file the fix created: 94 of 100 (95% CI 88%–97%).

| Metric | Value |
|---|---|
| Named a file the fix changed or created | 91/100 |
| Named only the folder of a file the fix created | 3 |
| Briefs submitted | 100/100 |
| First-listed file was right (top-1) | 81% |
| Mean recall (share of fix files named) | 85% |
| Mean precision (share of named files in the fix) | 55% |
| Mean precision, code files only (same rule as the fix files) | 63% |
| Median time per issue | 47s |
| Total cost reported by Claude Code | $28.52 |

| Language | Named a fix file | First-listed file right |
|---|---|---|
| Go | 19/20 | 18/20 |
| Python | 18/19 | 17/19 |
| Java | 17/18 | 13/18 |
| TypeScript | 15/16 | 15/16 |
| Rust | 12/14 | 11/14 |
| JavaScript | 10/13 | 7/13 |

With 13 to 20 issues each, the differences between languages can be chance.

### Is it a fair test?

- **Issues the prompt was never tuned on:** 15 of the 100 were in the earlier sets below, which were
  used to try out prompt changes. On the other 85: 77 (91%), and 79 (93%) with folders
- **Recent fixes:** at least 87 of the 100 were made in November or December 2026, so the model is
  unlikely to have seen them in training. On those: 79 of 87 (91%)
- **Clones:** all 100 were checked to sit at the pre-fix commit, with no later history, and with
  every file the fix created still missing
- **Interruptions:** the run hit the Claude usage limit twice. 5 issues cut off before a brief were
  run again from scratch; 4 cut off just after submitting were scored on that brief
- **Fallback model:** Claude Code answered 1 of the 100 (`maxgfr/brutifi#5`, a hit) with its fallback
  model instead

### The nine that didn't name a fix file

| Issue | The brief named | The fix changed |
|---|---|---|
| AlphaGBM/skills#24 | The right folder, another file name | A new `demo/stock-split-basis.json` |
| scikit-learn-in-rust#686 | The right folder: the existing benchmark scripts | A new script in `benchmarks/` |
| scikit-learn-in-rust#592 | The right folder: the existing benchmark scripts | A new script in `benchmarks/` |
| stackshy/cloudemu#1833 | The secrets manager's provider code | Its server code, `server/aws/secretsmanager/operations.go` |
| anoopcodehack/DevBoard#131 | The task pop-up, `TaskModal.jsx` | The dashboard page, `Dashboard.jsx` |
| neomjs/neo#24377 | The failing test | The example it opens |
| elreco/opendive#46 | Docs, as the issue asked, and the command bar's page | Also the smoke-test scripts |
| datallmhub/agentflow4j#154 | Docs, as the issue asked | Also a sample's `application.yml` |
| agentrail-co/software-factory#181 | Docs and templates, as the issue asked | Also `packages/cli/src/workspace.ts` |

The first three count as hits in the 94. In the last three the issue asks for documentation, and
documentation files are never part of the answer key, so only the code half was scored.

<details>
<summary><b>All 100 issues</b> (up to five named files each)</summary>

| Issue | Hit | Named files | Files the fix changed |
|---|---|---|---|
| azukds/tubular#661 | ✅ | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` |
| Lightning-AI/pytorch-lightning#8542 | ✅ | `src/lightning/pytorch/callbacks/pruning.py` | `src/lightning/pytorch/callbacks/pruning.py` |
| azukds/tubular#600 | ✅ | `tubular/dates.py`, `tubular/functions/dates.py`, `tubular/__init__.py`, `tubular/base.py`, `changelog.rst` | `tubular/dates.py` |
| PyCalendar/icalendar#2136 | ✅ | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` |
| brekkylab/backlot#691 | ✅ | `backlot/routers/atlassian.py`, `backlot/errors/atlassian.py` | `backlot/errors/atlassian.py`, `backlot/routers/atlassian.py` |
| AlphaGBM/skills#24 | ✅ (folder of new file) | `demo/stock-split-comparison.json`, `demo/stock_split_comparison.md`, `scripts/test_split_comparison.py`, `demo/readme.md` | `demo/stock-split-basis.json` |
| EvoScientist/EvoScientist#813 | ✅ | `evoscientist/cli/tui_interactive.py`, `evoscientist/cli/widgets/loading_widget.py` | `evoscientist/cli/tui_interactive.py` |
| NVIDIA/NemoClaw#2370 | ✅ | `src/lib/onboard.ts`, `src/nemoclaw.ts`, `docs/get-started/quickstart.md`, `.agents/skills/nemoclaw-user-get-started/skill.md` | `src/lib/onboard.ts`, `src/nemoclaw.ts` |
| OpenRailAssociation/osrd#19364 | ✅ | `front/src/styles/scss/applications/operationalstudies/_scenario.scss`, `front/src/applications/operationalstudies/views/scenario/components/timetable/trainlist.tsx`, `front/src/common/loaders/loader.scss` | `front/src/styles/scss/applications/operationalstudies/_scenario.scss` |
| melgarafael/DeskcommCRM#5097 | ✅ | `app/admin/(protected)/extensoes/page.tsx`, `lib/extensions/eventos-do-modulo.ts`, `supabase/migrations/20261121053100_9446_modulo_conectado_atraso.sql`, `supabase/baseline.sql` | `app/admin/(protected)/extensoes/_components/leitura-dos-eventos.tsx`, `app/admin/(protected)/extensoes/page.tsx`, `lib/extensions/eventos-do-modulo.ts`, `supabase/baseline.sql`, `supabase/migrations/20261127121209_9507_extensoes_rotulo_estavel_no_atraso.sql` |
| melgarafael/DeskcommCRM#5096 | ✅ | `components/shell/topbar.tsx`, `components/shell/usermenu.tsx`, `components/shell/searchtrigger.tsx`, `components/shell/tenantswitcher.tsx`, `components/shell/mobilesidebar.tsx` | `components/shell/topbar.tsx`, `components/shell/usermenu.tsx` |
| WordPress/gutenberg#45396 | ✅ | `packages/block-library/src/post-excerpt/index.php`, `packages/block-library/src/read-more/index.php`, `phpunit/blocks/renderblockcorepostexcerpt.php` | `packages/block-library/src/post-excerpt/index.php` |
| super-productivity/super-productivity#10793 | ✅ | `src/app/features/tasks/task-priority.const.ts`, `src/app/features/config/global-config.model.ts`, `src/app/features/config/priority-icon-preset-select/priority-icon-preset-select.component.ts`, `src/app/t.const.ts`, `src/assets/i18n/en.json` | `src/app/features/tasks/task-priority.const.ts` |
| open-constructs/cdk-terrain#458 | ✅ | `packages/cdktn/src/validations/target-versions.ts`, `packages/@cdktn/commons/src/config.ts`, `packages/@cdktn/provider-schema/src/emission-check.ts` | `packages/@cdktn/commons/src/config.ts`, `packages/cdktn/src/validations/target-versions.ts` |
| Nano-Collective/nanocoder#2366 | ✅ | `source/wizards/templates/provider-templates.ts`, `docs/configuration/providers/rapid-mlx.md`, `docs/configuration/providers/index.md`, `plugins/vscode/media/chat-panel.html` | `plugins/vscode/media/chat-panel.html`, `source/wizards/templates/provider-templates.ts` |
| d-kavinraja/openbridge#109 | ✅ | `readme.md`, `bin/cli.js`, `docs/troubleshooting.md` | `bin/cli.js` |
| elreco/opendive#46 | ❌ | `docs/keyboard-smoke-test.md`, `contributing.md`, `app/bar.html` | `scripts/bench-results.js`, `scripts/bench.js`, `scripts/smoke.js` |
| neomjs/neo#24377 | ❌ | `test/playwright/e2e/portal/examplescatalognl.spec.mjs` | `examples/component/wrapper/openstreetmaps/maincontainer.mjs`, `examples/component/wrapper/openstreetmaps/maincontainercontroller.mjs` |
| d-kavinraja/openbridge#104 | ✅ | `bin/cli.js` | `bin/cli.js` |
| uber-go/nilaway#256 | ✅ | `assertion/function/assertiontree/parse_expr_producer.go`, `assertion/function/assertiontree/root_assertion_node.go`, `testdata/src/go.uber.org/maps/maps.go` | `assertion/function/assertiontree/parse_expr_producer.go` |
| skudra-go/ant#503 | ✅ | `query_raw.go` | `query_raw.go` |
| atharvamhaske/gofunc#35 | ✅ | `internal/labs/catalog.json`, `web/public/labs.json`, `internal/labs/labs_test.go`, `internal/labs/integration_test.go` | `internal/labs/catalog.json`, `web/public/labs.json` |
| crossplane-contrib/provider-upjet-gcp#1137 | ✅ | `config/cluster/redis/config.go`, `config/namespaced/redis/config.go`, `apis/cluster/redis/v1beta2/zz_instance_terraformed.go`, `apis/namespaced/redis/v1beta1/zz_instance_terraformed.go` | `apis/cluster/redis/v1beta2/zz_instance_terraformed.go`, `apis/namespaced/redis/v1beta1/zz_instance_terraformed.go`, `config/cluster/redis/config.go`, `config/namespaced/redis/config.go` |
| isographlabs/isograph#823 | ✅ | `crates/isograph_compiler/src/watch.rs`, `crates/isograph_compiler/src/read_files.rs`, `crates/isograph_compiler/src/source_files.rs` | `crates/isograph_compiler/src/read_files.rs`, `crates/isograph_compiler/src/watch.rs` |
| dmoliveira/scikit-learn-in-rust#686 | ✅ (folder of new file) | `benchmarks/check_forest_lanes.py`, `benchmarks/test_check_forest_lanes.py`, `benchmarks/benchatlas_report.py`, `docs/research/forest-lanes.md`, `.github/workflows/ci.yml` | `benchmarks/benchatlas_forest_lanes_replay.py` |
| dmoliveira/scikit-learn-in-rust#592 | ✅ (folder of new file) | `benchmarks/benchatlas_ecg_training.py`, `benchmarks/test_benchatlas_ecg_training.py`, `.github/workflows/ci.yml`, `docs/research/benchatlas-746357ff/readme.md`, `benchmarks/benchatlas_report.py` | `benchmarks/benchatlas_ecg_replay.py` |
| maxgfr/brutifi#5 | ✅ | `src/main.rs`, `cargo.toml`, `src/theme.rs` | `src/app.rs`, `src/screens/crack.rs`, `src/screens/scan_capture.rs`, `src/theme.rs` |
| objectionary/eo#10302 | ✅ | `eo-lowering/src/main/resources/org/eolang/lowering/atoms.yaml`, `eo-lowering/src/main/resources/org/eolang/lowering/rendering.xsl`, `eo-runtime/src/main/java/org/eolang/slice.java`, `eo-lowering/src/main/resources/org/eolang/lowering/pruning.xsl` | `eo-lowering/src/main/resources/org/eolang/lowering/rendering.xsl` |
| opensearch-project/opensearch-prometheus-exporter#45 | ✅ | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscatalog.java`, `src/main/java/org/opensearch/plugin/prometheus/rest/restprometheusmetricsaction.java`, `src/main/java/org/opensearch/plugin/prometheus/filter/prometheusactionfilter.java`, `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java` | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscatalog.java`, `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java`, `src/main/java/org/opensearch/plugin/prometheus/filter/prometheusactionfilter.java`, `src/main/java/org/opensearch/plugin/prometheus/rest/restprometheusmetricsaction.java` |
| opensearch-project/opensearch-prometheus-exporter#276 | ✅ | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java`, `readme.md` | `src/main/java/org/opensearch/plugin/prometheus/collector/prometheusmetricscollector.java` |
| datallmhub/agentflow4j#154 | ❌ | `docs/samples.md`, `docs/llm-providers.md` | `agentflow4j-samples/src/main/resources/application.yml` |
| jonas-grgt/ktea#22 | ✅ | `ui/pages/cgroups_page/cgroups_page.go`, `cmd/ktea/main.go`, `kadmin/cgroup_lister.go` | `cmd/ktea/main.go`, `ui/pages/cgroups_page/cgroups_page.go` |
| stackshy/cloudemu#1833 | ❌ | `providers/aws/secretsmanager/secretsmanager.go` | `server/aws/secretsmanager/operations.go` |
| Paca-AI/paca#1091 | ✅ | `apps/acp-bridge/internal/acpclient/acpclient.go`, `apps/acp-bridge/internal/runner/runner.go`, `apps/acp-bridge/internal/provider/provider.go`, `apps/acp-bridge/internal/cli/cli.go`, `apps/acp-bridge/internal/cli/config.go` | `apps/acp-bridge/internal/acpclient/acpclient.go`, `apps/acp-bridge/internal/cli/cli.go`, `apps/acp-bridge/internal/runner/runner.go` |
| stackshy/cloudemu#1699 | ✅ | `server/aws/elasticache/operations.go`, `server/aws/elasticache/types.go`, `contrib/server/main_test.go`, `contrib/realengine/redis/elasticache_test.go`, `server/aws/elasticache/sdk_roundtrip_test.go` | `server/aws/elasticache/operations.go`, `server/aws/elasticache/types.go` |
| mindersec/minder#7426 | ✅ | `cmd/cli/app/exception/create.go`, `cmd/cli/app/exception/create_test.go`, `docs/docs/ref/cli/minder_exception_create.md` | `cmd/cli/app/exception/create.go` |
| anoopcodehack/DevBoard#131 | ❌ | `devboard/client/src/components/task/taskmodal.jsx` | `devboard/client/src/pages/dashboard.jsx` |
| spiceai/spiceai#4519 | ✅ | `bin/spice/src/github/release.rs` | `bin/spice/src/github/release.rs` |
| etiennebacher/jarl#759 | ✅ | `crates/jarl-core/src/lints/base/any_is_na/any_is_na.rs`, `crates/jarl-core/src/utils.rs`, `crates/jarl-core/src/lints/base/any_is_na/mod.rs` | `crates/jarl-core/src/lints/base/any_is_na/any_is_na.rs`, `crates/jarl-core/src/lints/base/any_is_na/mod.rs`, `crates/jarl/src/output_format.rs` |
| dbeaver/dbeaver#23215 | ✅ | `plugins/org.jkiss.dbeaver.tasks.native.ui/src/org/jkiss/dbeaver/tasks/ui/nativetool/internal/tasknativeuimessages.properties` | `plugins/org.jkiss.dbeaver.tasks.native.ui/src/org/jkiss/dbeaver/tasks/ui/nativetool/internal/tasknativeuimessages.properties` |
| dbeaver/dbeaver#22812 | ✅ | `plugins/org.jkiss.dbeaver.model/src/org/jkiss/dbeaver/model/sql/sqlconstants.java`, `plugins/org.jkiss.dbeaver.ext.bigquery/src/org/jkiss/dbeaver/ext/bigquery/model/bigquerysqldialect.java`, `plugins/org.jkiss.dbeaver.ext.databricks/src/org/jkiss/dbeaver/ext/databricks/databrickssqldialect.java`, `plugins/org.jkiss.dbeaver.ext.teradata/src/org/jkiss/dbeaver/ext/teradata/model/teradatasqldialect.java`, `plugins/org.jkiss.dbeaver.model/src/org/jkiss/dbeaver/model/impl/sql/basicsqldialect.java` | `plugins/org.jkiss.dbeaver.model/src/org/jkiss/dbeaver/model/sql/sqlconstants.java` |
| JabRef/jabref#17686 | ✅ | `jabgui/src/main/java/org/jabref/gui/collab/entrychange/entrychangedetailsview.java`, `jabgui/src/main/java/org/jabref/gui/collab/databasechangedetailsviewfactory.java`, `jabgui/src/main/java/org/jabref/gui/collab/databasechangesresolverdialog.java`, `jabgui/src/main/java/org/jabref/gui/dialogs/backupuimanager.java`, `jabgui/src/main/java/org/jabref/gui/backup/backupresolverdialog.java` | `jabgui/src/main/java/org/jabref/gui/collab/databasechangesresolverdialog.java`, `jabgui/src/main/java/org/jabref/gui/desktop/os/nativedesktop.java`, `jabgui/src/main/java/org/jabref/gui/dialogs/backupuimanager.java` |
| apache/gravitino#7958 | ✅ | `api/src/main/java/org/apache/gravitino/namespace.java` | `api/src/main/java/org/apache/gravitino/namespace.java` |
| apache/druid#13125 | ✅ | `sql/src/main/java/org/apache/druid/sql/calcite/planner/calciterulesmanager.java`, `sql/src/main/java/org/apache/druid/sql/calcite/rel/druidquery.java`, `sql/src/main/java/org/apache/druid/sql/calcite/rule/aggregatemergerule.java`, `sql/src/main/java/org/apache/druid/sql/calcite/rule/logical/druidaggregateremoveredundancyrule.java`, `sql/src/main/java/org/apache/druid/sql/calcite/rel/subtotals.java` | `sql/src/main/java/org/apache/druid/sql/calcite/planner/calciterulesmanager.java` |
| beautifier/js-beautify#2141 | ✅ | `js/src/javascript/tokenizer.js`, `python/jsbeautifier/javascript/tokenizer.py`, `test/data/javascript/node.mustache`, `test/data/javascript/python.mustache` | `js/src/javascript/tokenizer.js`, `python/jsbeautifier/javascript/tokenizer.py` |
| beautifier/js-beautify#1584 | ✅ | `js/src/index.js`, `js/index.js`, `js/src/core/options.js`, `js/src/cli.js`, `js/config/defaults.json` | `js/index.js`, `js/src/index.js` |
| MaxOhn/Bathbot#844 | ✅ | `bathbot-cards/src/skills/description.rs`, `bathbot/src/commands/osu/cards.rs` | `bathbot-cards/src/skills/description.rs` |
| MaxOhn/Bathbot#739 | ✅ | `bathbot-util/src/tourney_badges.rs` | `bathbot-util/src/tourney_badges.rs` |
| posit-dev/orbital#69 | ✅ | `src/orbital/translate.py`, `src/orbital/sql.py` | `src/orbital/translate.py` |
| unit8co/darts#621 | ✅ | `darts/utils/likelihood_models/torch.py` | `darts/utils/likelihood_models/torch.py` |
| unit8co/darts#1813 | ✅ | `darts/utils/likelihood_models/torch.py`, `darts/models/forecasting/torch_forecasting_model.py`, `darts/utils/likelihood_models/base.py` | `darts/utils/likelihood_models/torch.py` |
| oppia/oppia#21166 | ✅ | `core/domain/email_manager.py`, `core/domain/topic_services.py`, `core/feconf.py`, `core/storage/email/gae_models.py`, `core/controllers/cron.py` | `core/controllers/story_editor.py`, `core/domain/email_manager.py`, `core/feconf.py`, `core/storage/email/gae_models.py` |
| marcieltorres/safe-chat-slack-bot#97 | ✅ | `src/rules/constants.py`, `src/rules/pattern.py`, `src/rules/validators.py`, `src/locales/pt_br/lc_messages/base.po`, `src/locales/en/lc_messages/base.po` | `pyproject.toml`, `src/locales/en/lc_messages/base.po`, `src/locales/pt_br/lc_messages/base.po`, `src/rules/constants.py`, `src/rules/pattern.py` |
| Meteor-Community-Packages/meteor-publish-composite#188 | ✅ | `.github/workflows/test.yml`, `package.json`, `package.js`, `.github/workflows/lint.yml`, `makefile` | `package.js` |
| agentrail-co/software-factory#181 | ❌ | `.github/discussion_template/show-and-tell.yml`, `.github/discussion_template/q-and-a.yml`, `examples/community/readme.md`, `.github/issue_template/config.yml`, `docs/readme.md` | `packages/cli/src/workspace.ts` |
| FlowFuse/node-red-dashboard#1593 | ✅ | `nodes/config/ui_base.html` | `nodes/config/ui_base.html` |
| lucid-softworks/browser#29 | ✅ | `crates/js/src/bootstrap/browser_env.js`, `crates/js/src/bootstrap/document.js`, `crates/js/src/primitives.rs` | `crates/js/src/bootstrap/browser_env.js`, `crates/js/src/lib.rs` |
| lucid-softworks/browser#34 | ✅ | `crates/js/src/bootstrap/browser_env.js` | `crates/js/src/bootstrap/browser_env.js`, `crates/js/src/lib.rs` |
| precogly/precogly#310 | ✅ | `frontend/src/features/guest-editor/hooks/useguestmodel.ts`, `frontend/src/features/guest-editor/guestlayout.tsx`, `frontend/src/features/guest-editor/hooks/useguestdiagramstate.ts`, `frontend/src/features/guest-editor/hooks/useguestsystemcontext.ts`, `frontend/src/features/guest-editor/components/guesteditorheader.tsx` | `frontend/src/features/guest-editor/components/guesteditorheader.tsx`, `frontend/src/features/guest-editor/guestlayout.tsx`, `frontend/src/features/guest-editor/hooks/useguestdiagramstate.ts`, `frontend/src/features/guest-editor/hooks/useguestmodel.ts` |
| BeyteFlow/errlens#49 | ✅ | `lib/database.json`, `lib/matcher.ts`, `locales/en.json`, `scripts/extractlocals.ts` | `lib/database.json`, `lib/matcher.ts`, `locales/en.json` |
| manasseh-fikadu/bield#264 | ✅ | `internal/files/ops.go` | `internal/files/ops.go` |
| meshery/meshery#21042 | ✅ | `ui/components/meshery-mesh-interface/patternservice/rjsfcustomcomponents/customselectwidget.tsx`, `ui/components/meshery-mesh-interface/patternservice/rjsf.tsx` | `ui/components/meshery-mesh-interface/patternservice/rjsfcustomcomponents/customselectwidget.tsx` |
| l3montree-dev/devguard#3504 | ✅ | `controllers/org_controller.go`, `router/org_router.go`, `dtos/invited_user_dto.go`, `database/repositories/invitation_repository.go`, `shared/common_interfaces.go` | `controllers/org_controller.go`, `dtos/invited_user_dto.go` |
| apache/hertzbeat#994 | ✅ | `hertzbeat-manager/src/main/resources/define/app-superset.yml`, `home/docs/help/superset.md`, `home/i18n/zh-cn/docusaurus-plugin-content-docs/current/help/superset.md`, `home/sidebars.json`, `home/docs/introduce.md` | `hertzbeat-manager/src/main/resources/define/app-superset.yml`, `home/sidebars.json` |
| CategoricalData/CQL#202 | ✅ | `src/catdata/cql/exp/combinatorparser.java`, `src/catdata/cql/exp/cqlpreprocessor.java`, `src/catdata/cql/exp/cqlmultidriver.java`, `src/catdata/cql/gui/cqlcodeeditor.java`, `src/catdata/cql/exp/icqlparser.java` | `src/catdata/cql/exp/combinatorparser.java`, `src/catdata/cql/exp/cqlimports.java`, `src/catdata/cql/exp/cqlmultidriver.java`, `src/catdata/program.java` |
| GoogleCloudPlatform/bank-of-anthos#517 | ✅ | `src/accounts/accounts-db/k8s/overlays/development/accounts-db.yaml`, `src/ledger/ledger-db/k8s/overlays/development/ledger-db.yaml`, `kubernetes-manifests/accounts-db.yaml`, `kubernetes-manifests/ledger-db.yaml`, `extras/cloudsql/kubernetes-manifests/config.yaml` | `kubernetes-manifests/accounts-db.yaml`, `kubernetes-manifests/ledger-db.yaml`, `src/accounts/accounts-db/k8s/overlays/development/accounts-db.yaml`, `src/ledger/ledger-db/k8s/overlays/development/ledger-db.yaml` |
| marcoroth/turbo_power#53 | ✅ | `src/actions/form.ts`, `readme.md` | `src/actions/form.ts` |
| marcoroth/turbo_power#18 | ✅ | `src/actions/turbo.ts`, `readme.md`, `test/turbo/turbo_visit.test.js` | `src/actions/turbo.ts` |
| anoopcodehack/DevBoard#28 | ✅ | `devboard/client/src/components/board/kanbanboard.jsx`, `devboard/client/src/pages/dashboard.jsx` | `devboard/client/src/components/board/kanbanboard.jsx` |
| sfu-db/connector-x#820 | ✅ | `connectorx/src/source_router.rs`, `connectorx/src/sources/postgres/connection.rs`, `connectorx/src/sources/postgres/raw.rs` | `connectorx/src/source_router.rs`, `connectorx/src/sources/postgres/connection.rs` |
| nodeSolidServer/node-solid-server#1793 | ✅ | `lib/handlers/get.mjs`, `lib/ldp.mjs` | `lib/handlers/get.mjs`, `lib/ldp.mjs` |
| sourcefrog/cargo-mutants#407 | ✅ | `src/main.rs`, `src/options.rs`, `src/cargo.rs`, `src/config.rs`, `src/copy_tree.rs` | `src/cargo.rs`, `src/main.rs`, `src/options.rs` |
| Arcadia-Solutions/Arcadia#551 | ✅ | `frontend/src/components/edition_group/createorediteditiongroup.vue`, `frontend/src/components/edition_group/createorselecteditiongroup.vue`, `frontend/src/services/helpers.ts`, `frontend/src/views/uploadtorrentview.vue`, `frontend/src/components/title_group/createoredittitlegroup.vue` | `frontend/src/components/edition_group/createorediteditiongroup.vue`, `frontend/src/components/staff/arcadiasettings.vue`, `frontend/src/components/title_group/createoredittitlegroup.vue`, `frontend/src/services/helpers.ts` |
| open-telemetry/semantic-conventions-genai#873 | ✅ | `model/gen-ai/spans.yaml`, `model/gen-ai/metrics.yaml`, `changelog.d/+agent-usage-own-calls.clarification.md` | `model/gen-ai/spans.yaml` |
| brekkylab/backlot#1606 | ✅ | `backlot/routers/atlassian.py`, `backlot/errors/atlassian.py` | `backlot/errors/atlassian.py`, `backlot/routers/atlassian.py` |
| p2r3/convert#148 | ✅ | `src/handlers/goldsrcbmp.ts`, `src/formats.ts`, `src/handlers/index.ts`, `src/handlers/aperturepicture.ts` | `src/formats.ts`, `src/handlers/goldsrcbmp.ts`, `src/handlers/goldsrcbmp/bmp.ts`, `src/handlers/goldsrcbmp/palette.ts`, `src/handlers/index.ts` |
| ember-bootstrap/ember-bootstrap#1864 | ✅ | `ember-bootstrap/src/components/bs-form/element/control/radio.gjs`, `ember-bootstrap/src/components/bs-form/element.gjs`, `ember-bootstrap/src/components/bs-form.gjs` | `ember-bootstrap/src/components/bs-form/element.gjs` |
| mindersec/minder#7477 | ✅ | `cmd/cli/app/exception/create.go` | `cmd/cli/app/exception/create.go` |
| konflux-ci/konflux-ci#10337 | ✅ | `operator/internal/controller/ui/konfluxui_controller.go` | `operator/internal/controller/ui/konfluxui_controller.go` |
| warpstreamlabs/bento#338 | ✅ | `internal/impl/nats/input_os.go`, `internal/impl/nats/input_kv.go`, `internal/impl/nats/integration_os_test.go` | `internal/impl/nats/input_os.go` |
| skudra-go/ant#651 | ✅ | `secure/secure.go` | `secure/secure.go` |
| hiero-ledger/hiero-mirror-node#13130 | ✅ | `importer/src/main/java/org/hiero/mirror/importer/downloader/block/transformer/abstractblocktransactiontransformer.java`, `importer/src/main/java/org/hiero/mirror/importer/downloader/block/transformer/blocktransactiontransformation.java`, `importer/src/main/java/org/hiero/mirror/importer/downloader/block/transformer/blocktransactiontransformerfactory.java`, `importer/src/main/java/org/hiero/mirror/importer/downloader/block/blockfiletransformer.java`, `build.gradle.kts` | `importer/src/main/java/org/hiero/mirror/importer/downloader/block/blockfiletransformer.java` |
| VoidenHQ/voiden#681 | ✅ | `apps/ui/src/core/editors/voiden/extensions/cmdall.tsx` | `apps/ui/src/core/editors/voiden/extensions/cmdall.tsx` |
| VoidenHQ/voiden#649 | ✅ | `apps/ui/src/core/request-engine/hooks/usesendrequest.ts`, `apps/ui/src/core/request-engine/components/responsepanelcontainer.tsx`, `apps/ui/src/core/request-engine/stores/responsestore.ts`, `apps/ui/src/core/request-engine/requestorchestrator.ts`, `apps/ui/src/core/layout/components/panelcontent.tsx` | `apps/ui/src/core/request-engine/components/batchexecutionsummary.tsx`, `apps/ui/src/core/request-engine/components/responsepanelcontainer.tsx`, `apps/ui/src/core/request-engine/hooks/usesendrequest.ts`, `apps/ui/src/core/request-engine/stores/responsestore.ts`, `apps/ui/src/core/request-engine/utils/batchexecution.ts` |
| nushell/nushell#14278 | ✅ | `crates/nu-command/src/filters/uniq_by.rs`, `crates/nu-command/src/filters/uniq.rs`, `crates/nu-command/src/filters/sort_by.rs` | `crates/nu-command/src/filters/uniq.rs`, `crates/nu-command/src/filters/uniq_by.rs` |
| DIGI-UW/OpenELIS-Global-2#5348 | ✅ | `frontend/src/components/notebook/notebookdashboard.jsx`, `frontend/src/components/common/customdatepicker.jsx` | `frontend/src/components/notebook/notebookdashboard.jsx` |
| DIGI-UW/OpenELIS-Global-2#5350 | ✅ | `frontend/src/components/nonconform/common/ncecorrectiveaction.jsx`, `frontend/src/components/nonconform/common/ncecorrectiveaction.test.jsx` | `frontend/src/components/nonconform/common/ncecorrectiveaction.jsx` |
| kestra-io/kestra#23650 | ✅ | `ui/packages/design-system/src/components/form/kseditor.vue`, `ui/src/composables/usereadonlyyamlkeys.ts`, `ui/packages/design-system/src/composables/usekseditor.ts`, `ui/packages/design-system/src/utils/monacosetup.ts`, `ui/src/components/inputs/flowfileeditortab.vue` | `ui/packages/design-system/src/components/form/kseditor.stories.ts`, `ui/packages/design-system/src/components/form/kseditor.vue`, `ui/src/composables/usereadonlyyamlkeys.ts` |
| kestra-io/kestra#23899 | ✅ | `ui/src/components/executions/gantt.vue`, `ui/src/components/executions/taskrunactions.vue`, `ui/src/components/executions/composables/useselectedtaskrun.ts` | `ui/src/components/executions/composables/useselectedtaskrun.ts`, `ui/src/components/executions/taskrunactions.vue` |
| dapr/java-sdk#542 | ✅ | `examples/src/main/java/io/dapr/examples/pubsub/publisherwithtracing.java`, `examples/src/main/java/io/dapr/examples/tracing/invokeclient.java`, `examples/src/main/java/io/dapr/examples/tracing/readme.md`, `examples/src/main/java/io/dapr/examples/pubsub/readme.md`, `examples/src/main/java/io/dapr/examples/opentelemetryconfig.java` | `examples/src/main/java/io/dapr/examples/pubsub/publisherwithtracing.java`, `examples/src/main/java/io/dapr/examples/tracing/invokeclient.java` |
| MartinPacker/md2pptx#250 | ✅ | `md2pptx`, `paragraph.py`, `globals.py` | `md2pptx` |
| zim-desktop-wiki/zim-desktop-wiki#502 | ✅ | `zim/plugins/versioncontrol/git.py`, `zim/plugins/versioncontrol/__init__.py`, `zim/plugins/versioncontrol/hg.py`, `zim/plugins/versioncontrol/bzr.py`, `zim/plugins/versioncontrol/fossil.py` | `zim/plugins/versioncontrol/git.py` |
| zim-desktop-wiki/zim-desktop-wiki#2241 | ✅ | `zim/plugins/bookmarksbar.py`, `zim/notebook/page.py`, `zim/plugins/pathbar.py` | `zim/plugins/bookmarksbar.py` |
| agentrail-co/software-factory#96 | ✅ | `examples/gates/license_check.yaml`, `examples/readme.md`, `examples/gates/trivy.yaml`, `examples/gates/semgrep.yaml` | `examples/gates/license_check.yaml` |
| open-telemetry/opentelemetry-go-compile-instrumentation#2033 | ✅ | `tool/internal/setup/match.go`, `tool/internal/setup/setup.go`, `tool/cmd/otelc/main.go`, `tool/util/shared.go` | `tool/cmd/otelc/main.go`, `tool/internal/setup/match.go`, `tool/internal/setup/setup.go`, `tool/util/shared.go` |
| l3montree-dev/devguard#1898 | ✅ | `services/webhook_service.go`, `shared/thirdparty_integration_events.go`, `controllers/webhook_controller.go` | `controllers/webhook_controller.go`, `shared/thirdparty_integration_events.go` |
| warewulf/warewulf#1417 | ✅ | `internal/app/wwctl/overlay/imprt/main.go`, `internal/pkg/util/copyfile.go` | `internal/app/wwctl/overlay/imprt/main.go` |
| open-telemetry/opentelemetry-collector-contrib#54119 | ✅ | `exporter/awss3exporter/config.go`, `exporter/awss3exporter/factory.go` | `.chloggen/awss3exporter-validate-routing-keys.yaml`, `exporter/awss3exporter/config.go`, `exporter/awss3exporter/factory.go` |
| apache/dolphinscheduler-sdk-python#90 | ✅ | `src/pydolphinscheduler/tasks/hive_cli.py`, `src/pydolphinscheduler/tasks/__init__.py`, `src/pydolphinscheduler/constants.py`, `src/pydolphinscheduler/tasks/openmldb.py`, `src/pydolphinscheduler/core/yaml_workflow.py` | `examples/yaml_define/hivecli.yaml`, `src/pydolphinscheduler/constants.py`, `src/pydolphinscheduler/examples/task_hive_cli_example.py`, `src/pydolphinscheduler/tasks/__init__.py`, `src/pydolphinscheduler/tasks/hive_cli.py` |
| ktwu01/benchmark-radar#1723 | ✅ | `data/model_cards.yml`, `data/requested_github_repositories.yml`, `data/arxiv_backfill.yml`, `data/benchmark_scores.yml` | `data/arxiv_backfill.yml`, `data/requested_github_repositories.yml` |

</details>

---

# Earlier results

> **Correction (2026-12-22).** A review of this evaluation found problems with the hard set below.
> 5 of its 25 issues do give the file away (for example `iris.plot.fill_betweenx`), and 5 others had
> an unreliable answer key: two of them, `flint#3271` and `lenis#215`, had looked like the agent's
> misses. On the 15 cases that hold up, the same run named a file the fix changed in **14 of 15**
> (95% CI 70%–99%), or 15 of 15 counting the folder of a new file, with the first-listed file right
> in 13. How it was found and fixed: [design/v3-evals.md](design/v3-evals.md). The tables below are
> kept as they were published.

## The first hard set (2026-11-28, corrected)

25 issues (15 Python, 10 TypeScript) from repos with 50+ stars, including WordPress/gutenberg,
SciTools/iris, apache/magpie and microsoft/PyRIT, where **the issue text does not name the file
to change**, so the agent has to find it. Claude Code (Opus 5.5), sandbox off, with
`CODE_SEARCH_TIPS` in the prompt.

### A/B: does `CODE_SEARCH_TIPS` help?

The first hard-set run missed `aec-model-bridge#176` because the fix also *registered* the new
module in an existing `tool_metadata.py`. `CODE_SEARCH_TIPS` tells the agent to start from
concrete strings in the issue, look for where sibling features are wired up (registries,
metadata, exports, CLI parsers), and list only files the change must edit. Same 25 cases, same
pinned commits:

| Metric | Without tips | With tips |
|---|---|---|
| File hit (strict + folder credit) | 23/25 | **24/25** |
| Strict hits | 22/25 | **23/25** |
| Top-1 | 84% | 84% |
| Mean recall | 83% | 85% |
| Mean precision | 56% | 58% |
| Mean precision, code files only | 58% | 65% |
| Median time per issue | 55 s | 53 s |
| Total cost (Claude Code) | $6.58 | $6.74 |

The one change is exactly the targeted miss: with the tips, the `#176` brief named
`tool_metadata.py`. No case got worse. One case is well within noise for n=25, so the honest
reading is "it fixed the failure it was aimed at and cost nothing elsewhere", not "it raises
accuracy by 4 points". The tips stay on (`--no-tips` reproduces the baseline).

**Remaining miss, read by hand:** `flint#3271` (the brief pointed at the rule data the issue
asks about; the merged PR instead changed the scripts that file such issues, which is a
different reasonable fix). `AlphaGBM/skills#24` counts through folder credit: the fix only
created new files, in the folder the brief named. Precision (58%) is still the weak spot: briefs
name extra related files. Part of that is the scorer, not the agent: the fix files exclude
tests, docs and changelogs, but plain precision still counts a brief naming `CHANGELOG.md`
against it. Scored by the same code-files-only rule, precision is 65% (easy set: 64%).

### Tried and not kept: "list one to three files"

To raise precision, a variant prompt asked for only the files the fix must edit ("usually one to
three; related background goes in the summary"). A second with-tips run served as its baseline.
That run hit the account's usage limit after 17 cases, so the comparison is on the 17 cases both
arms finished:

| Metric (17 paired cases) | With tips | With tips + "1-3 files" |
|---|---|---|
| File hit | 16/17 | 16/17 |
| Top-1 | 82% | 82% |
| Mean recall | 84% | 82% |
| Mean precision | 71% | 73% |

No case changed its hit, and precision moved 2 points, which is noise. The prompt stays as it is
(the variant is on the `experiment/precision-prompt` branch). **Run-to-run noise:** the
full with-tips baseline run scored 23/25 (precision 61%) against the 24/25 (58%) above, with the
same prompt and commits. So one case either way is within the noise of a single run.

**File hit rate: 96%** (24/25 issues; 95% CI 80%–99%): the brief named at least one file the real fix changed.

None of these issues name the file to change, so every hit came from searching the code.

| Metric | Value |
|---|---|
| Cases scored | 25 |
| Hits on an existing file the fix changed (strict) | 23/25 |
| Hits by naming the folder of a file the fix created | 1 |
| Runs that crashed before the agent worked (not scored) | 0 |
| Briefs submitted | 25/25 |
| First-listed file was right (top-1) | 84% |
| Mean recall (share of fix files named) | 85% |
| Mean precision (share of named files in the fix) | 58% |
| Mean precision, code files only (same rule as the fix files) | 65% |
| Median time per issue | 53s |
| Total cost reported by Claude Code | $6.74 |

| Issue | Hit | File named in issue? | Named files | Files the fix changed |
|---|---|---|---|---|
| azukds/tubular#661 | ✅ | no | `tubular/aggregations.py`, `tubular/functions/aggregations.py` | `tubular/aggregations.py`, `tubular/functions/aggregations.py`, `tubular/types.py` |
| Lightning-AI/pytorch-lightning#8542 | ✅ | no | `src/lightning/pytorch/callbacks/pruning.py` | `src/lightning/pytorch/callbacks/pruning.py` |
| dentalpin/dentalpin#1217 | ✅ | no | `frontend/i18n/locales/ar.json`, `frontend/i18n/locales/hi.json`, `frontend/i18n/locales/ta.json`, `frontend/i18n/locales/te.json` | `frontend/i18n/locales/ar.json`, `frontend/i18n/locales/hi.json`, `frontend/i18n/locales/ta.json`, `frontend/i18n/locales/te.json` |
| azukds/tubular#600 | ✅ | no | `tubular/dates.py`, `tubular/functions/dates.py`, `tubular/imputers.py`, `tubular/base.py`, `tubular/__init__.py` | `tubular/dates.py` |
| docling-project/docling-core#844 | ✅ | no | `docling_core/transforms/serializer/markdown.py`, `docling_core/transforms/serializer/html.py`, `docling_core/transforms/serializer/common.py` | `docling_core/transforms/serializer/markdown.py` |
| Sam-AEC/aec-model-bridge#186 | ✅ | no | `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.py`, `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.json`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py` | `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.json`, `packages/mcp-server-revit/src/revit_mcp_server/modules/parameter_manager/module.py`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py` |
| Sam-AEC/aec-model-bridge#176 | ✅ | no | `packages/mcp-server-revit/src/revit_mcp_server/providers/ifc.py`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py`, `changelog.md`, `docs/tools-generated.md` | `packages/mcp-server-revit/src/revit_mcp_server/modules/ifc_diff/__init__.py`, `packages/mcp-server-revit/src/revit_mcp_server/modules/ifc_diff/module.json`, `packages/mcp-server-revit/src/revit_mcp_server/modules/ifc_diff/module.py`, `packages/mcp-server-revit/src/revit_mcp_server/tool_metadata.py` |
| PyCalendar/icalendar#2136 | ✅ | no | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` | `src/icalendar/prop/float.py`, `src/icalendar/prop/geo.py` |
| autokey/autokey#663 | ✅ | no | `lib/autokey/configmanager/predefined_user_scripts/display_window_info.pyi`, `lib/autokey/configmanager/predefined_user_scripts/new_abbreviation_from_selection.pyi` | `lib/autokey/configmanager/predefined_user_scripts/display_window_info.pyi`, `lib/autokey/configmanager/predefined_user_scripts/new_abbreviation_from_selection.pyi` |
| microsoft/PyRIT#4494 | ✅ | no | `pyrit/datasets/seed_datasets/remote/multijail_dataset.py`, `pyrit/datasets/seed_datasets/remote/__init__.py`, `pyrit/datasets/seed_datasets/remote/air_bench_dataset.py`, `pyrit/datasets/seed_datasets/remote/hixstest_dataset.py`, `pyrit/datasets/seed_datasets/remote/aya_redteaming_dataset.py` | `pyrit/datasets/seed_datasets/remote/__init__.py`, `pyrit/datasets/seed_datasets/remote/multijail_dataset.py` |
| brekkylab/backlot#691 | ✅ | no | `backlot/routers/atlassian.py`, `backlot/errors/atlassian.py` | `backlot/errors/atlassian.py`, `backlot/routers/atlassian.py` |
| AlphaGBM/skills#24 | ✅ (folder of new file) | no | `demo/split-basis-comparison.json`, `demo/readme.md`, `scripts/test_split_basis_demo.py`, `demo/split-basis-comparison.md` | `demo/stock-split-basis.json` |
| apache/magpie#2370 | ✅ | no | `tools/spec-validator/src/spec_validator/__init__.py` | `tools/spec-validator/src/spec_validator/__init__.py` |
| SciTools/iris#5390 | ✅ | no | `lib/iris/plot.py`, `lib/iris/quickplot.py`, `lib/iris/tests/test_plot.py`, `lib/iris/tests/results/imagerepo.json` | `lib/iris/plot.py`, `lib/iris/quickplot.py` |
| EvoScientist/EvoScientist#813 | ✅ | no | `evoscientist/cli/tui_interactive.py`, `evoscientist/cli/widgets/loading_widget.py` | `evoscientist/cli/tui_interactive.py` |
| flint-fyi/flint#3271 | ❌ | no | `packages/rule-data/src/data.json` | `packages/rule-data/scripts/file-missing-rules-issues.ts`, `packages/rule-data/scripts/report-missing-rules.ts` |
| NVIDIA/NemoClaw#2370 | ✅ | no | `src/lib/onboard.ts`, `src/nemoclaw.ts`, `docs/get-started/quickstart.md`, `.agents/skills/nemoclaw-user-get-started/skill.md` | `src/lib/onboard.ts`, `src/nemoclaw.ts` |
| darkroomengineering/lenis#215 | ✅ | no | `packages/core/src/virtual-scroll.ts`, `packages/core/src/lenis.ts`, `packages/core/src/types.ts`, `packages/core/src/animate.ts` | `packages/core/src/animate.ts` |
| OpenRailAssociation/osrd#19364 | ✅ | no | `front/src/styles/scss/applications/operationalstudies/_scenario.scss`, `front/src/applications/operationalstudies/views/scenario/components/timetable/trainlist.tsx`, `front/src/common/loaders/loader.tsx`, `front/src/common/loaders/loader.scss` | `front/src/styles/scss/applications/operationalstudies/_scenario.scss` |
| melgarafael/DeskcommCRM#5097 | ✅ | no | `app/admin`, `lib/extensions/eventos-do-modulo.ts`, `supabase/migrations/20261121053100_9446_modulo_conectado_atraso.sql`, `supabase/baseline.sql` | `app/admin`, `lib/extensions/eventos-do-modulo.ts`, `supabase/baseline.sql`, `supabase/migrations/20261127121209_9507_extensoes_rotulo_estavel_no_atraso.sql` |
| melgarafael/DeskcommCRM#5096 | ✅ | no | `components/shell/topbar.tsx`, `components/shell/usermenu.tsx`, `components/shell/searchtrigger.tsx`, `components/shell/tenantswitcher.tsx`, `components/shell/alertsbell.tsx` | `components/shell/topbar.tsx`, `components/shell/usermenu.tsx` |
| WordPress/gutenberg#45396 | ✅ | no | `packages/block-library/src/post-excerpt/index.php`, `packages/block-library/src/read-more/index.php` | `packages/block-library/src/post-excerpt/index.php`, `phpunit/blocks/renderblockcorepostexcerpt.php` |
| super-productivity/super-productivity#10793 | ✅ | no | `src/app/features/tasks/task-priority.const.ts`, `src/app/features/config/global-config.model.ts`, `src/app/features/config/priority-icon-preset-select/priority-icon-preset-select.component.ts`, `src/app/t.const.ts`, `src/assets/i18n/en.json` | `src/app/features/tasks/task-priority.const.ts` |
| open-constructs/cdk-terrain#458 | ✅ | no | `packages/cdktn/src/validations/target-versions.ts`, `packages/@cdktn/commons/src/config.ts` | `packages/@cdktn/commons/src/config.ts`, `packages/cdktn/src/validations/target-versions.ts` |
| Nano-Collective/nanocoder#2366 | ✅ | no | `source/wizards/templates/provider-templates.ts`, `plugins/vscode/media/chat-panel.html`, `docs/configuration/providers/rapid-mlx.md`, `docs/configuration/providers/index.md` | `plugins/vscode/media/chat-panel.html`, `source/wizards/templates/provider-templates.ts` |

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
| Mean precision, code files only (same rule as the fix files) | 64% |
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
