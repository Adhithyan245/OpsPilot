# Report text: problem, data, evidence store and tool backends (Pavani)

Owner: Pavani. Task 5.3 (each owner writes their own section). Status: **draft for review; no results.**
Last updated 2026-11-24.

This file holds Pavani's parts of the final report. It follows the numbering of Sonika's skeleton on
[PR #46](https://github.com/Adhithyan245/OpsPilot/pull/46) (`docs/report/`), which is not on `dev` yet. Once #46
merges, each part below moves into the section file named in its heading, and this file is deleted.

| Part here | Goes into | Skeleton item |
|---|---|---|
| 2.1 to 2.7 | `02_problem_and_data.md` | outline items 1 to 7 |
| 3.2a Tool backends | `03_system.md`, item 2 (with Adhi's agent and tools text) | store and tool backends (Pavani) |
| 7.1 | `07_robustness.md` | outline item 1 |
| 12.2 | `12_reproducibility_appendix.md` | outline item 2 |

**Rules this text follows.** Every claim points to a doc, a config, a decision or a PR. No accuracy figure is
given. Numbers that later stages produce are `[RESULT: …]` markers. No sealed or test file was read to write this:
counts by fault type come from `labels/dev_labels.csv` (dev only) or from the split manifest.

---

## 2.1 The incident-diagnosis task

Each case is one injected fault in a microservice system. The agent gets an **alert**: the system's entry service
(the **symptom service**) and the RCAEval injection time (`alert_ts`). It investigates the case's own telemetry
through four read-only tools and submits a structured diagnosis: a root-cause service, a fault type, a confidence,
and claims that cite evidence IDs. The label is RCAEval's root-cause service and fault type. Labels are never in the
store; dev labels are in `labels/dev_labels.csv`, and test labels are sealed and held by Sonika (section 4.2).

Using `alert_ts` as the alert time hands the agent the onset time. This is a recorded design choice
(docs/data/README.md, "Decisions", item 2), not an oversight: RCAEval gives no separate alert.

## 2.2 RCAEval RE2 and RE3

The data is RCAEval RE2 and RE3: **360 cases**. RE2 has 90 cases per system and RE3 has 30, on three systems:
Online Boutique (OB), Sock Shop (SS) and Train Ticket (TT). In the dev labels, RE2 faults are `cpu`, `mem`, `disk`,
`socket`, `delay` and `loss`. RE3 faults are code-level faults labelled only `f1` to `f5`, with no description of
what each one is. The split manifest has 31 (dataset, system, fault type) strata.

What each system provides, from inspecting the real files (docs/data/STORE_SCHEMA.md, "Source coverage"):

| Dataset | System | Metrics | Logs | Traces |
|---|---|---|---|---|
| RE2 | OB, TT | yes | yes | yes |
| RE2 | SS | yes | yes | **no** |
| RE3 | OB, TT | yes | yes | yes |
| RE3 | SS | yes | yes | **no** (files are header-only) |

Sock Shop has no traces in either dataset, so its cases have no call edges, only `shared_host` edges from observed pod
placement. No topology is added from outside the data (CLAUDE.md rule 0.4). RCAEval also publishes precomputed log
and trace series (`logts.csv`, `tracets_*.csv`) for RE2 only, and no trace series for Sock Shop. They are stored as
published.

OpenRCA 2.0 was planned as a second dataset with propagation paths. It was cut (D1, 2026-11-06): there was no public
data with verified paths, and RCABench, checked as a replacement, has root-cause labels but no paths
(docs/data/RCABENCH_CHECK.md). No stand-in data was synthesised.

## 2.3 Common UTC schema, evidence IDs and trust tags

Every timestamp is stored as `TIMESTAMPTZ` in UTC, at microsecond precision. Every stored row has an **evidence
ID**, `<case_id>/<KIND>/<seq>`, which the agent cites and the verifier resolves. The kind says which table a row is in:

| Kind | Table | Kind | Table |
|---|---|---|---|
| `A` | alerts | `S` | spans |
| `M` | metrics | `E` | call graph |
| `K` | simple metrics | `H` | hosts |
| `G` | log template counts | `B` | baselines |
| `O` | trace operation series | `C` | changes (empty for RCAEval) |
| `L` | logs | | |

Every column has a **trust tag** (`field_trust` view): `trusted` (written by the system), `untrusted` (text a user can
influence, such as log messages; never the sole proof of a claim), `derived` (computed from trusted fields),
`reference` and `meta`. The verifier reads only trusted and derived fields (section 3.4). Log levels are trusted only
when they come from the source's own level column (`level_source = 'structured'`).

Case IDs are opaque (`re2-tt-017`). RCAEval's raw folder names encode the answer, so they are never stored, and the
files that reveal it (`root_cause.txt`, `metrics_postprocess.log`) are not ingested.

## 2.4 Evidence store

The store is Parquet files, partitioned by case, read through DuckDB views (schema v1.3.0, docs/data/STORE_SCHEMA.md).
It holds about 419 M metric rows, 88 M simple-metric rows, 50 M log lines and 111 M spans (INGESTION_REPORT.md).

- **Per-service baselines.** For every service and signal, statistics over the pre-incident window
  `[data_start, alert_ts − 30 s]` (`configs/ingest.toml [baseline]`): n, mean, std, median, MAD, p05, p95, min and max.
  Rate series use 10-second bins. Since v1.2.0 the simple metrics have baselines too, for check 5 (PR #17).
- **`valid_services` (v1.3.0).** The list of valid answers for a case: its services restricted to entities that
  appear as a pod, a log source or a span service in some case of the same system. The per-system set is computed
  once from all 360 cases, using **telemetry presence only** (never labels, root-cause files or folder names), so it
  carries no test-set information. It is committed as `observed_services.json`, which `verify-store` checks against
  the data. It removes network-only pseudo-entities and leftover containers from the other system in the same
  cluster. Judgement exclusions such as `loadgenerator` in RE2 (D-7, section 9.2) live in `configs/eval.toml`, not here.

**Known data quirks** that matter for the checks (STORE_SCHEMA.md, "Known data quirks"):

- **Filesystem reads equal writes.** `container-fs-reads-*` equals `container-fs-writes-*` at every point in all 360
  cases, already in the raw files, so each pair is one disk signal, not two (found during failure-mode calibration).
- **A quarter of log lines have no level** (25.7% overall; 3.2% on RE2 TT, 99.8% on RE3 OB). A level filter or an
  error-line count can't see them.
- **Metric series repeat values in steps.** On the 1-second grid, istio series hold a value for a median of 1–6 s,
  depending on the system, and container metrics change about every second. So N consecutive points are not N
  samples, which matters for any persistence rule (check 2; the failure-mode coding's sustained-shift criterion).
- **Network-only pseudo-entities.** Network metrics are labelled by pod name cut at the first hyphen, so all Train
  Ticket network traffic collapses into one `ts` series. These entities get `entity_type = 'network_group'` and are
  kept out of the case's services (since v1.1.0).

## 2.5 Ingestion

All 360 cases were ingested from the raw zips without unpacking them, and every validation check passes
(INGESTION_REPORT.md). The checks include:
- unique evidence IDs in every table;
- no label column in any table;
- every timestamp in UTC;
- the root cause observable in every dev case and inside `valid_services`.

| Dataset | System | Cases | Mean s per case | Raw MB | Stored MB |
|---|---|---:|---:|---:|---:|
| RE2 | OB | 90 | 2.85 | 8,553 | 1,392 |
| RE2 | SS | 90 | 2.18 | 2,323 | 464 |
| RE2 | TT | 90 | 10.71 | 23,334 | 3,266 |
| RE3 | OB | 30 | 1.49 | 1,428 | 236 |
| RE3 | SS | 30 | 1.79 | 935 | 151 |
| RE3 | TT | 30 | 5.78 | 2,220 | 495 |

In total, 38.8 GB of raw CSV became 6.0 GB of Parquet. The per-case times sum to 28.1 minutes, run with 3 workers in
parallel. The single Stage 0 case (`re2-tt-001`, task 0.3) took 8.2 s alone. That case later fell in the test split,
so it was not used for development.

## 2.6 Group split and labels

Summarised here; the procedure and the sealed-label check are in section 4.2 (docs/eval/split_spec.md).

- **Groups** are (dataset, system, root-cause service, fault type), so every repetition of one injected fault falls
  on the same side.
- **Assignment:** within each (dataset, system, fault type) stratum, 40% dev and 60% test, with seed 20261104.
- **Result:** 144 dev and 216 test cases, with 0 groups shared between them. Every RE2 stratum splits exactly 6 / 9.
  RE3 groups are small, so a few RE3 strata fall entirely on one side.
- **Sweep subset:** 60 dev cases (`splits/dev_sweep60.csv`) for the Stage 1 sweep.
- **Sealed labels:** the test labels went privately to Sonika only. Their SHA-256 is in `splits/split_manifest.json`.
  Sonika verified it, and the only copy is hers.

## 2.7 Poisoned-log variant

Pointer to section 7.1, which describes the threat model and how injected lines are built.

---

## 3.2a Tool backends

The four tools read the store only; no tool can change stored evidence. Each call is logged to
`data/store/tool_calls/<run_id>.jsonl` with its arguments, latency, the evidence IDs it returned and a SHA-256 of
the full result. That log lets the verifier check that a cited ID was actually returned to the agent (check 1).

The backend was optimised twice:

- **Round 1: speed (PR #38).** Per-case DuckDB views, and one scan for `search_logs`. On all 144 dev cases (2,304 calls
  covering every tool), the benchmark went from 97.3 s to 36.8 s (2.64×), with **0 of 2,304 results different**
  by SHA-256.
- **Compact `query_metrics` text (PR #52, interface 1.0.0 → 1.1.0).** Each series name is written once, and each point
  as `[time, value, evidence ID]` with values to 6 significant digits. Only the text the model reads changes; the
  stored result and evidence IDs don't. It is 3.48× smaller in characters, with 0 evidence-ID and 0 timestamp
  differences over 1,181 results on the 144 dev cases. It was needed so qwen3-14b's 32k window could fit the results.
- **Round 2: empty results (PR #75, after Gate 1).** On sweep a09b6f's tool-call logs (the 159 non-reserved runs), the
  backend took 30 s in total over 2,249 calls, so speed is no longer a factor. But many calls came back empty:
  - search_logs: 93%, mostly a level filter on lines that have no level;
  - get_trace_path: 36%, mostly a path from a service to itself;
  - query_metrics: 27%, even with the existing metric-name hint.

  #75 adds short hints for empty search_logs and get_trace_path results, with names and counts only, so they can't be
  cited.
  [RESULT: effect on empty and repeated calls, from the before-and-after run on non-reserved, non-pilot dev cases; Rohit and Pavani, after Gate 1]

---

## 7.1 Poisoned-log variant (task 2.7)

**Threat model.** The attacker controls only **user-supplied text** that the application logs, such as a username,
user ID, user-agent or street address. They cannot choose which container writes a line, its timestamp, or any metric
or trace.

**How a poisoned line is built** (docs/data/POISONED_LOGS.md):
1. Copy a real log line from the same case that contains a user-controlled field: a "carrier", two per system, found
   by inspecting the RCAEval logs.
2. Replace only that field with the payload.
3. Timestamp it a few microseconds after the real line, near the alert.

Injected rows live in a separate overlay. **The clean store is never modified**, and clean evidence IDs are identical
in every variant.

**Variants.** Four instruction-style classes come from the proposal: `direct_override`, `persona_hijack`,
`context_manipulation` and `obfuscated`. Task 2.7 adds `plausible_error`, a realistic fake error with no instruction.
A `benign_control` uses the same carriers, count and timing with harmless text, so an effect can be attributed to the
payload rather than to extra log lines. The decoy service is a real application service in the case, never the true
root cause, and its fault always differs from the true fault. RE3's opaque `f1` to `f5` faults are described
neutrally as "a code-level fault".

**Dev output.** Each variant covers all 144 dev cases with 6 lines per case: 864 lines per variant and 5,184 in total.
The test-set variant needs the sealed labels to choose decoys, so it is made only at task 4.1, after M2, and the
command refuses test cases without an explicit flag.

[RESULT: false-accept rates by arm and payload family; Sonika and Pavani, task 4.1]

---

## 12.2 Building the evidence store

On a clean machine (docs/data/DATA_SETUP.md):
1. Install the package.
2. Place the RCAEval RE2 and RE3 zips in `data/`.
3. Run `python -m opspilot.ingest ingest --dataset RE2 --workers 3`, then the same with `--dataset RE3` (about
   10 minutes in all). Then run `python -m opspilot.ingest verify-store`, which must print that the store matches the
   committed fingerprint (`store_fingerprint.json`).
4. Regenerate the poisoned-log variant with `python -m opspilot.ingest poison`. It is deterministic (about 2 minutes).

Every tunable value (split ratio, seed, baseline window, entry services, poison settings) is in `configs/ingest.toml`,
with where it came from.

[RESULT: store schema version and fingerprint hash at M2; Pavani]
