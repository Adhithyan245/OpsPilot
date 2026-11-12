# Data and ingestion workstream (Pavani)

This folder covers Pavani's tasks in `docs/TEAM_PLAN.md`.

| Stage | Task (team plan) | Status | Where |
|---|---|---|---|
| 0 | Ingest one Train Ticket RE2 case end-to-end and time it (task 0.3) | Done: `re2-tt-001`, 8.2 s, 252 MB of raw CSV became 35 MB of Parquet. This ran before the split existed; that case later fell in the **test** split, so don't use it for development. | `INGESTION_REPORT.md` |
| 0 | Publish the store schema (task 0.2) | Done | `STORE_SCHEMA.md` |
| 1 | Ingest all of RE2, then RE3, with per-service baselines (task 1.1) | Done: 360/360 cases, all validation checks pass | `INGESTION_REPORT.md` |
| 1 | Generate the dev/test split files (≈40/60, grouped; PROJECT_PLAN task 1.2) | Done: 144 dev / 216 test | `../../splits/` |
| 1 | Seal the test labels for Sonika only (task 1.2) | Sent privately; never in this repo | — |
| 2 | Poisoned-log variant: classic and plausible-error payloads, plus a benign control (task 2.7) | Done for dev: 144 cases, 6 variants, 5,184 injected lines | `POISONED_LOGS.md` |
| 2 | Store v1.3.0: `valid_services` view (sync agenda item 50, D-7) | Done | `STORE_SCHEMA.md`, `observed_services.json` |
| 2 | Store v1.2.0: baselines for simple_metrics (K), for check 5 (PR #17) | Done | `STORE_SCHEMA.md`, `DATA_SETUP.md` |
| 2 | Store v1.1.0: network-only entities out of `services` (verifier I10); RCAEval log and trace series for multi-source BARO (PR #7) | Done | `STORE_SCHEMA.md`, `DATA_SETUP.md` |
| 2 | OpenRCA 2.0 adapter (Should): RCABench checked as a replacement (decision D1) | **Cut** on 2026-11-06. RCABench has no propagation-path labels | `RCABENCH_CHECK.md` |

Section 3 interfaces owned here:
- **Evidence store schema** (tables, evidence IDs, trust tags): `STORE_SCHEMA.md`.
- **Tool backend:** `src/opspilot/tools/backend.py`. Adhi owns the tool interface.

To get started, see `DATA_SETUP.md`. Every tunable value (split ratio, seed, sweep size, baseline window, entry services) is in `configs/ingest.toml`, with its source.

## Split

- **Groups:** cases are grouped by (dataset, system, root-cause service, fault type), so all repetitions of one injected fault fall on the same side.
- **Strata:** cases are stratified by (dataset, system, fault type).
- **Ratio and seed:** 40% dev / 60% test, seed 20261104. Every RE2 stratum is split exactly 6 / 9. RE3 groups are small, so a few RE3 strata fall on one side; for example, RE3-OB f2 and RE3-SS f2 have a single service each, and both are in test.
- **Sweep subset:** `splits/dev_sweep60.csv` is a stratified 60-case dev subset for Adhi's Stage 1 frontier sweep.
- **Integrity check:** `splits/split_manifest.json` records the per-stratum counts and the SHA-256 of the sealed test-label file, so Sonika can check it wasn't altered.

## Decisions for the team to confirm

1. **The 40/60 split, per task 1.2.** If Sonika's group-split spec (task 0.7) differs, run `python -m opspilot.ingest split --dev-frac X`. Only the split files change; the store stays the same.
2. **Alert = the system's entry service at the RCAEval injection time.** This hands the agent the onset time.
3. **Baseline window = data start to `alert_ts` − 30 s.**
4. **Sock Shop has no traces in RCAEval.** So Sock Shop cases have no call edges, only `shared_host` edges from observed pod placement. No topology is filled in from outside the data (CLAUDE.md rule 0.4). How check 4 handles Sock Shop is for Rohit and the team to decide.
5. **Train Ticket's gateway isn't traced.** Root spans are attributed to it as `entry_call` edges.
