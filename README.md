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

## Data and evidence store

OpsPilot reads every incident from a local evidence store built from the public RCAEval RE2 and RE3 releases
(360 cases: 144 dev, 216 test). The store is about 6 GB, so it is not in git. Each machine builds it from the
six RCAEval zips. The build is deterministic, so every machine gets the same case IDs and evidence IDs, and
`verify-store` checks this against a committed fingerprint.

### Build it (about 10 minutes)

1. Copy the six zips into `data/`, without unzipping them: `RE2-OB.zip`, `RE2-SS.zip`, `RE2-TT.zip`,
   `RE3-OB.zip`, `RE3-SS.zip`, `RE3-TT.zip`. You need about 13 GB free (6.7 GB of zips and 6 GB of store).
2. Build and verify:

```bash
python -m opspilot.ingest ingest --dataset RE2 --workers 3
python -m opspilot.ingest ingest --dataset RE3 --workers 3
python -m opspilot.ingest verify-store      # must print "OK: store matches the reference fingerprint exactly."
pytest -q                                   # store-backed tests run once the store exists
```

To try a single case first, run `python -m opspilot.ingest ingest --case-id re2-tt-004` (about 10 s). On an 8 GB
machine use `--workers 2`. To resume a stopped build, add `--skip-existing`. Full instructions, upgrades and
troubleshooting are in [docs/data/DATA_SETUP.md](docs/data/DATA_SETUP.md).

### What the store holds

- **One UTC schema** for metrics, logs, spans, the call graph, alerts and per-service baselines, as Parquet
  partitioned by case and opened through DuckDB (`opspilot.ingest.store.connect()`). Store version: v1.3.0.
- **Evidence IDs** (`<case_id>/<KIND>/<seq>`) on every row, so every claim in a diagnosis can be checked
  against stored evidence, and **trust tags** (`trusted`, `untrusted`, `derived`, `reference`, `meta`) on
  every field, so user-influenced text is never the only proof of a claim.
- **No labels.** Ground-truth labels are never written to the store. Raw RCAEval folder names encode the
  answer, so case IDs are opaque (`re2-tt-017`).
- **Known data quirks:** for example, a quarter of all log lines have no level, and the filesystem read and
  write series are identical copies. They are listed in
  [docs/data/STORE_SCHEMA.md](docs/data/STORE_SCHEMA.md), "Known data quirks". Read them before building a
  check on logs or metrics.

Every table, evidence-ID kind and trust tag is described in [docs/data/STORE_SCHEMA.md](docs/data/STORE_SCHEMA.md).

### Splits and labels

| File | In git? | Contents |
|---|---|---|
| `splits/dev.csv`, `splits/test.csv`, `splits/dev_sweep60.csv` | yes | case IDs only. Groups (dataset × system × root-cause service × fault type) never cross dev and test |
| `splits/split_manifest.json` | yes | the split seed, the group key, case counts (360 = 144 dev + 216 test), zero group leakage, and the SHA-256 of the sealed test labels |
| `labels/dev_labels.csv` | yes | dev labels, for tuning on dev |
| `data/sealed/test_labels.csv` | **never** | held by Sonika only, opened once at Stage 3 (team rule 7.1) |

### Optional: poisoned-log variant

`python -m opspilot.ingest poison` (about 2 minutes) builds the poisoned-log variants under `data/poisoned/`
as an overlay on the real store; the store itself is unchanged. See
[docs/data/POISONED_LOGS.md](docs/data/POISONED_LOGS.md).

## Branch workflow

- **`dev`** is where everyone works. Push to `dev` directly or open PRs into it (feature branches welcome).
- **`main`** is locked. Nobody pushes to it directly. The only way in is a PR **from `dev`**, approved and
  merged by the repo owner (@Adhithyan245).
- Never commit raw data or sealed test labels.
