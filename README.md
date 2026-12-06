# OpsPilot

A deterministic, agent-agnostic verifier for LLM root-cause diagnoses in microservice incidents.

**Core question:** at matched coverage, does a deterministic verifier accept fewer wrong or unsupported
diagnoses than an LLM-judge verifier and a BARO-agreement filter, on held-out RCAEval cases?

- Full plan: [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)
- Who does what: [docs/TEAM_PLAN.md](docs/TEAM_PLAN.md)

## Results

Tested once on the 216 held-out RCAEval cases (gpt-oss-20b agent, Dec 2026). The full report and CSVs are in
[docs/eval/results/heldout-20261204/](docs/eval/results/heldout-20261204/main_study_report.md).

| Arm (first diagnosis) | Coverage | Accepted precision [95% CI] |
|---|---|---|
| Agent alone | 46.8% submitted | 31.7% [23.2, 40.4] |
| LLM judge (gpt-oss-20b) | 34.7% | 37.3% [27.5, 47.3] |
| BARO-agreement filter | 1.9% (4 accepts) | 100% [100, 100] |
| OpsPilot, main arm (checks 1, 2, 3, 5) | 12.0% | 26.9% [10.0, 45.8] |
| OpsPilot, full system (checks 1–5 and 7, D15) | 4.2% | 33.3% [0.0, 66.7] |

- **Success criteria (D16):** both not met. No verifier arm (OpsPilot, judge, BARO filter) reached c\* = 50%,
  so precision was compared at OpsPilot's 12.0% coverage: OpsPilot minus the judge is −15.9 points [−36.4, +5.2], minus the BARO filter −17.5 [−39.1, +5.0].
  Both intervals include 0.
- **Retry loop** (separate analysis): with verifier feedback, OpsPilot accepts 25.5% at 43.6% precision,
  +16.7 points [+4.1, +30.2] over the first attempt, for 35% more time per case.
- **Path check (task 3.4, separate finding):** check 4, which is in the full system but not the main arm, passes
  58.3% [45.6, 70.7] of wrong services that have a directed path.
- **Hidden fault types (task 4.2, separate finding):** hiding a fault type's signature barely changes accepts
  (delay 18 → 18, cpu 5 → 6); of the 18 delay accepts with the type hidden, 15 are wrong.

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
| `configs/` | all | Agent, verifier, eval and ingest settings (frozen at M2, `docs/eval/m2_freeze.json`) |
| `scripts/` | all | Command-line drivers: `main_study.py` (evaluation), `replay.py` (audit replay) and helpers |
| `tests/` | all | `pytest` unit and integration tests (about 2,200; store-backed ones need the local store) |
| `docs/` | all | Plans, decisions, data and verifier docs, runbooks and the report sections |
| `data/` | — | Local datasets only, not tracked by git |

## Setup

```bash
git config core.hooksPath .githooks   # strips AI co-author lines from commits
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"       # add ,baro (".[dev,baro]") for the BARO filter and BARO arms
pytest -q
```

For the exact package versions of a tested Python 3.11 environment (not the held-out run's, which used
Python 3.15 and the baro extra), install from the lock file instead:
`pip install -r requirements-lock.txt && pip install -e . --no-deps`.

The agent runs local models through [Ollama](https://ollama.com) (`gpt-oss:20b` in the main study), so every
model call costs $0. See [docs/agent/RUNBOOK.md](docs/agent/RUNBOOK.md) for pulling and pinning the models.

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

## Usage examples

**Run everything end to end with one command** (dev cases only; local Ollama, $0). It checks the store, runs
the agent, OpsPilot's checks and retry loop, the LLM judge, and replays every verdict from its audit log,
stopping at the first step that fails or produces no result, so a clean exit means every case got a verdict.
Outputs go to a new `data/e2e/<stamp>/` folder; the tool backend's per-run logs still go to
`<store>/tool_calls/`, as in every sweep (they don't change the store's fingerprint). It needs `gpt-oss:20b`
served by Ollama (about 16 GB of memory; one case takes about 11 minutes); `--model` picks another roster key
and `--dry-run` only prints the steps.

```bash
python scripts/run_end_to_end.py                         # dev case re2-tt-004
python scripts/run_end_to_end.py --case re2-ob-068 --case re2-tt-004
```

All examples use the dev case `re2-tt-004` and need the store built above. Nothing here touches the test split.
The steps the script chains can also be run one at a time:

**1. Look at a case's evidence (Python).** These are the same four tools the agent calls. Every result row
carries an evidence ID that a diagnosis can cite.

```python
from opspilot.tools.backend import EvidenceTools

tools = EvidenceTools(log_calls=False)
alert = tools.get_alert("re2-tt-004")["alert"]
print(alert["symptom_service"], alert["alert_ts"])        # ts-ui-dashboard 2024-01-23T04:48:01+00:00

metrics = tools.query_metrics("re2-tt-004", alert["symptom_service"])   # points, baseline, n_series
logs = tools.search_logs("re2-tt-004", query="error", limit=3)
for row in logs["records"]:
    print(row["evidence_id"], row["service"], row["level"])            # e.g. re2-tt-004/L/630 ts-travel-service ERROR
path = tools.get_trace_path("re2-tt-004")                                # call-graph edges
```

**2. Run the agent on one case** (local Ollama model, $0). It writes a run record with the diagnosis JSON
(`schemas/`, [docs/agent/DIAGNOSIS_SCHEMA.md](docs/agent/DIAGNOSIS_SCHEMA.md)).

```bash
python -m opspilot.agent sweep --models gpt-oss-20b --case re2-tt-004 --max-cost-usd 0
```

**3. Verify the agent's diagnoses** (no model call). OpsPilot's checks run on each submitted diagnosis and
write a verdict record (Accept, Reject or Not sure) plus an audit log. Details:
[docs/verifier/SWEEP_VERDICTS.md](docs/verifier/SWEEP_VERDICTS.md).

```bash
python -m opspilot.verifier.sweep_verdicts --sweep-dir data/runs/<sweep_id> --model-key gpt-oss-20b
python -m opspilot.verifier baro --case re2-tt-004      # BARO ranking and the BARO-agreement verdict (needs .[baro])
```

**4. Replay a verdict from its audit log** (no model call; checks that the record rebuilds exactly).

```bash
python scripts/replay.py --audit <verifier root>/audit/<model_key>/<case>/<loop_id>.jsonl
```

**5. Evaluate a sweep on dev:** accepted precision at matched coverage for every arm, risk–coverage curves
and bootstrap CIs. The held-out form (`--final-test`) is run once, after M2, by its owner only
([docs/eval/MAIN_STUDY_RUNBOOK.md](docs/eval/MAIN_STUDY_RUNBOOK.md)).

```bash
python scripts/main_study.py --sweep data/runs/<sweep_id> --sweep-verdicts <verdicts dir> --out reports/<name>
```

## Engineering

- **Separation of concerns:** one package, one module per stage (ingest, tools, agent, verifier, router,
  audit, eval), each with a named owner (tools has two: Adhi for the interface, Pavani for the backend). Modules talk only through frozen, versioned interfaces: the store schema,
  the tool API, and the diagnosis and verdict JSON schemas in `schemas/`.
- **Environment isolation:** everything installs into a virtual environment from `pyproject.toml`
  (`pip install -e ".[dev]"`); models run locally through Ollama with pinned digests, so no API key is needed.
  Data, sealed labels and run outputs stay outside git (`.gitignore`).
- **Automation and reproducibility:** each stage is one command (see Usage examples), configs are frozen at
  M2 with their hashes in `docs/eval/m2_freeze.json`, the store build is deterministic and checked against a
  fingerprint (`verify-store`), the bootstrap uses a fixed seed, and every verdict can be rebuilt from its audit
  log with no model call (`scripts/replay.py`).
- **Error handling:** diagnoses and tool calls are validated against their schemas; a model call that fails is recorded as an
  error (or, for the judge, an abstain) instead of stopping a sweep; outputs are write-once, so a rerun cannot
  overwrite a result; guards refuse the sealed test labels except through the run-once loader, where every read (including a
  re-read) is recorded in a ledger with its reason; and the
  evaluation driver refuses to run (exit 2, `REFUSED:`) when a hash, count or layout check fails.
- **Tests:** about 2,200 `pytest` tests, run by GitHub Actions on every pull request.

## Branch workflow

- **`dev`** is where everyone works and is the default branch. Every change reaches `dev` through a pull
  request from a feature branch, with one approval from another team member and passing checks (D10).
- **`main`** is locked. Nobody pushes to it directly. The only way in is a PR **from `dev`**, approved and
  merged by the repo owner (@Adhithyan245).
- Never commit raw data or sealed test labels.
