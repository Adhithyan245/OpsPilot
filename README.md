# OpsPilot

A deterministic, agent-agnostic verifier for LLM root-cause diagnoses in microservice incidents.

**Core question:** at matched coverage, does a deterministic verifier accept fewer wrong or unsupported
diagnoses than an LLM-judge verifier and a BARO-agreement filter, on held-out RCAEval cases?

- Full plan: [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)
- Who does what: [docs/TEAM_PLAN.md](docs/TEAM_PLAN.md)

## Layout

| Path | Owner | Contents |
|---|---|---|
| `src/opspilot/ingest/` | Pavani | RCAEval RE2/RE3 ingestion, UTC schema, evidence IDs, trust tags, Parquet + DuckDB store |
| `src/opspilot/tools/` | Adhi (interface), Pavani (backend) | `query_metrics`, `search_logs`, `get_trace_path`, `get_recent_changes` |
| `src/opspilot/agent/` | Adhi | Agent loop, model roster, cost log, LLM-judge arm |
| `src/opspilot/verifier/` | Rohit | Checks 1, 2, 3, 4 (directed path), 5, 7; BARO-agreement filter |
| `src/opspilot/router/` | Rohit | Accept / Reject / Not sure; retry loop (max 2) |
| `src/opspilot/audit/` | Rohit | Audit log and replay |
| `src/opspilot/eval/` | Sonika | Harness, metrics, risk–coverage curves, bootstrap CIs |
| `schemas/` | Adhi, Rohit | Diagnosis JSON schema, verdict-record schema (versioned) |
| `data/` | — | Local datasets only, not tracked by git |

## Setup

```bash
git config core.hooksPath .githooks   # strips AI co-author lines from commits
python -m venv .venv
.venv\Scripts\activate        # Windows; use source .venv/bin/activate elsewhere
pip install -e ".[dev]"
pytest -q
```

## Branch workflow

- **`dev`** is where everyone works. Push to `dev` directly or open PRs into it (feature branches welcome).
- **`main`** is locked. Nobody pushes to it directly. The only way in is a PR **from `dev`**, approved and
  merged by the repo owner (@Adhithyan245).
- Never commit raw data or sealed test labels.
