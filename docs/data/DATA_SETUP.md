# Data setup: building the evidence store on your machine

**Owner:** Pavani. **For:** Adhi, Rohit, Sonika.

The store is about 6 GB, which is too big for git. Each teammate builds it locally from the RCAEval zips. The build is deterministic, so everyone gets the same case IDs and evidence IDs. `verify-store` proves that your store matches the reference.

## 1. Install (once)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## 2. Put the raw data in `data/`

Copy the six RCAEval zips into `data/`. **Don't unzip them**; ingestion reads straight from the zips.

```
data/RE2-OB.zip  data/RE2-SS.zip  data/RE2-TT.zip
data/RE3-OB.zip  data/RE3-SS.zip  data/RE3-TT.zip
```

They come from the public RCAEval release, or from Pavani. `data/` is git-ignored.

You need about 13 GB free: 6.7 GB for the zips and 6 GB for the store. The zips can be deleted after building.

## 3. Build and verify (about 10 minutes)

```bash
python -m opspilot.ingest ingest --dataset RE2 --workers 3
python -m opspilot.ingest ingest --dataset RE3 --workers 3
python -m opspilot.ingest verify-store      # must print "OK: store matches the reference fingerprint exactly."
pytest -q
```

- **On an 8 GB machine,** use `--workers 2` if it swaps.
- **If a run stops partway,** rerun it with `--skip-existing`.
- **Just want to try one case?** Run `python -m opspilot.ingest ingest --case-id re2-tt-004`, a dev Train Ticket case. It takes about 10 seconds.

Optional: run `python -m opspilot.ingest poison` (about 2 minutes) to build the poisoned-log variants under `data/poisoned/`. See `POISONED_LOGS.md`.

The store is written to `data/store/`. Set `OPSPILOT_RAW_DIR` or `OPSPILOT_STORE_DIR` to use other locations.

### Upgrading to store v1.3.0

v1.3.0 adds the `valid_services` view: the services of each case that appear as a pod, a log source or a
span service in at least one case of the same system (`STORE_SCHEMA.md`). No stored data changes, but
`cases.schema_version` moves to 1.3.0, so rebuild every case as below. `verify-store` now also checks
`docs/data/observed_services.json` against your store, on a full store.

### Upgrading to store v1.2.0

v1.2.0 adds baselines for `simple_metrics` (K) to the `baselines` table (`signal_type = 'simple_metric'`),
with the same window as the other baselines. They come after the existing rows, so every evidence ID from
v1.1.0, including `baselines` IDs, is unchanged. A K series with no data inside the baseline window gets no
row; for example, an `error` series that only starts after the fault. Rebuild every case as below.

### Upgrading from store v1.0.0 to v1.1.0

v1.1.0 adds three tables (`log_template_counts`, `trace_op_series`, `simple_metrics_columns`) and two case
flags, and takes network-only pseudo-entities such as `ts` out of `cases.services`
(`STORE_SCHEMA.md`, "Known data quirks"). Existing tables and evidence IDs don't change.

Rebuild every case. **Don't use `--skip-existing`**, because every case changes:

```bash
git pull
python -m opspilot.ingest ingest --dataset RE2 --workers 3
python -m opspilot.ingest ingest --dataset RE3 --workers 3
python -m opspilot.ingest verify-store      # must print "OK: ..."
pytest -q
```

## 4. Use it

**Work on dev cases only.** The case lists are in `splits/dev.csv`. Never run tools or experiments on `splits/test.csv` cases before M2 (CLAUDE.md rule 7.1).

**Agent tools (Adhi):**

```python
from opspilot.tools.backend import EvidenceTools
t = EvidenceTools(run_id="adhi-test")        # every call is logged to data/store/tool_calls/<run_id>.jsonl
t.get_alert("re2-tt-004")
t.query_metrics("re2-tt-004", "ts-route-service", metric="%cpu%")
t.search_logs("re2-tt-004", query="error", limit=5)
t.get_trace_path("re2-tt-004", source="ts-ui-dashboard", target="ts-route-service")
t.get_recent_changes("re2-tt-004")          # always empty: RCAEval has no deployment events
```

**Verifier and raw SQL (Rohit):**

```python
t.get_evidence(["re2-tt-004/M/5", "re2-tt-004/L/7"])   # unknown IDs map to None
from opspilot.ingest.store import connect
con = connect()
con.execute("SELECT * FROM baselines WHERE case_id = 're2-tt-004' LIMIT 5").df()
```

Every table, evidence-ID kind and trust tag is described in `docs/data/STORE_SCHEMA.md`.

## What lives where

| Path | Tracked in git? | Who uses it |
|---|---|---|
| `src/opspilot/ingest/` | yes | ingestion, schema, store, splits (Pavani) |
| `src/opspilot/tools/backend.py` | yes | tool backends (Pavani). Adhi owns the interface. |
| `splits/dev.csv`, `test.csv`, `dev_sweep60.csv`, `split_manifest.json` | yes | everyone. These contain case IDs only. |
| `labels/dev_labels.csv` | yes (the repo is private) | everyone, for tuning on dev |
| `docs/data/store_fingerprint.json` | yes | `verify-store` |
| `data/` (zips, `data/store/`) | **no** | built locally |
| `data/sealed/test_labels.csv` | **never** | **Sonika only** (team rule 1) |

## Troubleshooting

- **`verify-store` lists missing cases:** rerun `ingest --case-id <id>` for each case it lists.
- **DuckDB `OutOfMemoryException`:** add a `WHERE case_id = ...` filter. The store is partitioned by case, so per-case queries are fast.
