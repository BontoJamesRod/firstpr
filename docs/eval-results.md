# FirstPR eval results

**File hit rate: 100%** (3/3 issues; 95% CI 44%–100%): the brief named at least one file the real fix changed.

| Metric | Value |
|---|---|
| Cases scored | 3 |
| Runs that crashed before the agent worked (not scored) | 0 |
| Briefs submitted | 3/3 |
| First-listed file was right (top-1) | 100% |
| Mean recall (share of fix files named) | 100% |
| Mean precision (share of named files in the fix) | 78% |
| Median time per issue | 42s |
| Total cost reported by Claude Code | $0.53 |

| Issue | Hit | Named files | Files the fix changed |
|---|---|---|---|
| Kuldeeep18/LeadOrbit#749 | ✅ | `backend/leads/views.py` | `backend/leads/views.py` |
| RealOrangeOne/django-tasks-db#70 | ✅ | `django_tasks_db/management/commands/db_worker.py` | `django_tasks_db/management/commands/db_worker.py` |
| Kuldeeep18/LeadOrbit#695 | ✅ | `backend/leads/serializers.py`, `backend/leads/models.py`, `frontend/leads.html` | `backend/leads/serializers.py` |

Method and limits: [docs/design/v3-evals.md](https://github.com/BontoJamesRod/firstpr/blob/main/docs/design/v3-evals.md). Small samples have wide intervals; a brief can name a valid alternative file and still count as a miss.
