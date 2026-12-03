# 2. Problem and data

Owner: Pavani. Status: **written; no held-out results.** Table 2.1 reports ingestion, a data-side measurement.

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
  appear as a pod, a log source or a span service in some case of the same system (`observed_services.json`, checked
  by `verify-store`). It removes network-only pseudo-entities and leftover containers from the other system in the
  same cluster. Why it carries no test-set information: section 4.2, "Not test-set leakage". Judgement exclusions such as `loadgenerator` in RE2 (D-7, section 9.2) live in `configs/eval.toml`, not here.

**Known data quirks** that matter for the checks (STORE_SCHEMA.md, "Known data quirks"):

- **Filesystem reads equal writes.** `container-fs-reads-*` equals `container-fs-writes-*` at every point in all 360
  cases, already in the raw files, so each pair is one disk signal, not two (found during failure-mode calibration;
  docs/eval/failure_modes.md, codebook v1).
- **A quarter of log lines have no level** (25.7% overall; 3.2% on RE2 TT, 99.8% on RE3 OB). A level filter or an
  error-line count can't see them.
- **Metric series repeat values in steps.** On the 1-second grid, istio series hold a value for a median of 1–6 s,
  depending on the system, and container metrics change about every second. So N consecutive points are not N
  samples, which matters for any persistence rule (check 2; rule 9, "What an onset is", in docs/eval/failure_modes.md,
  codebook v1, made operational as consistency correction 2 in docs/eval/gate1_decision_record.md).
- **Network-only pseudo-entities.** Network metrics are labelled by pod name cut at the first hyphen, so all Train
  Ticket network traffic collapses into one `ts` series. These entities get `entity_type = 'network_group'` and are
  kept out of the case's services (since v1.1.0).

## 2.5 Ingestion

All 360 cases were ingested from the raw zips without unpacking them, and every validation check passes
(INGESTION_REPORT.md, Table 2.1). The checks include:
- unique evidence IDs in every table;
- no label column in any table;
- every timestamp in UTC;
- the root cause observable in every dev case and inside `valid_services`.

**Table 2.1. Ingestion time and size by system.**

| Dataset | System | Cases | Mean s per case | Raw MB | Stored MB |
|---|---|---:|---:|---:|---:|
| RE2 | OB | 90 | 2.85 | 8,553 | 1,392 |
| RE2 | SS | 90 | 2.18 | 2,323 | 464 |
| RE2 | TT | 90 | 10.71 | 23,334 | 3,266 |
| RE3 | OB | 30 | 1.49 | 1,428 | 236 |
| RE3 | SS | 30 | 1.79 | 935 | 151 |
| RE3 | TT | 30 | 5.78 | 2,220 | 495 |

In total, 38.8 GB of raw CSV became 6.0 GB of Parquet. The per-case times sum to 28.1 minutes, run with 3 workers in
parallel. The single Stage 0 case (`re2-tt-001`, task 0.3) took 8.2 s when run alone (INGESTION_REPORT.md also gives 12.4 s for
the same case inside the 3-worker build). That case later fell in the test split,
so it was not used for development.

## 2.6 Group split and labels

The split, its numbers and the sealed-label procedure are in section 4.2 (docs/eval/split_spec.md); they are not
repeated here. One data-side detail: every RE2 stratum splits exactly 6 dev / 9 test cases, while RE3 groups are small,
so a few RE3 strata fall entirely on one side.

## 2.7 Poisoned-log variant

Pointer to section 7.1, which describes the threat model and how injected lines are built.

## Draws from

[docs/data/README.md](../data/README.md) · [STORE_SCHEMA.md](../data/STORE_SCHEMA.md) ·
[INGESTION_REPORT.md](../data/INGESTION_REPORT.md) · [DATA_SETUP.md](../data/DATA_SETUP.md) ·
[POISONED_LOGS.md](../data/POISONED_LOGS.md) · [deviations.md](../eval/deviations.md) (D-6, D-7) ·
[CLAUDE.md](../../CLAUDE.md) §4.
