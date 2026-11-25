# Report text: problem, data, evidence store and tool backends (Pavani)

Owner: Pavani. Task 5.3 (each owner writes their own section). Status: **draft for review; no results.**
Last updated 2026-11-25 (Sonika's review notes on #80 applied).

This file holds Pavani's parts of the final report. It follows the numbering of Sonika's skeleton,
[PR #46](https://github.com/Adhithyan245/OpsPilot/pull/46) (`docs/report/`), which is on `dev` (`1e281b9`). Each
part below moves into the section file named in its heading, and then this file is deleted.

| Part here | Goes into | Skeleton item |
|---|---|---|
| 2.1 to 2.7 | `02_problem_and_data.md` | outline items 1 to 7 |
| Tool backends (section 3, item 2) | `03_system.md`, item 2, beside Adhi's agent and tools text (exact placement to agree with Adhi) | store and tool backends (Pavani) |
| 7.1 | `07_robustness.md` | outline item 1 |
| 12.2 | `12_reproducibility_appendix.md` | outline item 2 |

**Rules this text follows.** Every claim points to a doc, a config, a decision or a PR. No accuracy figure is
given. Numbers that later stages produce are RESULT markers in the skeleton's three-part format (metric; table or figure; source). No sealed or test file was read to write this:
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

---

## Tool backends (section 3, item 2)

The four tools read the store only; no tool can change stored evidence (the store is described in section 2.4). The
backend also logs each call to `data/store/tool_calls/<run_id>.jsonl` with its arguments, latency, the evidence IDs it
returned and a SHA-256 of the full result, which round 2 below uses. Check 1 does not read that log: it reads the run
record's own `tool_calls[].evidence_ids` and `cited_but_unseen_evidence_ids` (docs/verifier/check_definitions_draft.md).

The backend was optimised twice:

- **Round 1: speed (PR #38).** Per-case DuckDB views, and one scan for `search_logs`. On all 144 dev cases (2,304 calls
  covering every tool), the benchmark went from 97.3 s to 36.8 s (2.64×), with **0 of 2,304 results different**
  by SHA-256.
- **Compact `query_metrics` text (PR #52, interface 1.0.0 → 1.1.0).** Each series name is written once, and each point
  as `[time, value, evidence ID]` with values to 6 significant digits. Only the text the model reads changes; the
  stored result and evidence IDs don't. It is 3.48× smaller in characters, with 0 evidence-ID and 0 timestamp
  differences over 1,181 results on the 144 dev cases. It was needed so qwen3-14b's 32k window could fit the results.
- **Round 2: empty results (after Gate 1; tried in PR #75, not merged; numbers in docs/data/BACKEND_ROUND2.md).** On
  sweep a09b6f's tool-call logs, the 159 non-reserved runs (pilot cases included), the backend took 30 s in total over
  2,249 calls, so speed is no longer a factor. But many calls came back empty:
  - search_logs: 93%, mostly a level filter on lines that have no level (25.7% of the store's log lines have none);
  - get_trace_path: 36%, mostly a path from a service to itself;
  - query_metrics: 27%, even with the existing metric-name hint.

  #75 tried short hints for empty search_logs and get_trace_path results, with names and counts only, so they can't
  be cited. Rohit's before-and-after run on real Ollama (gpt-oss-20b, 5 clean pairs of non-reserved, non-pilot dev
  cases, same seed; review on #75) showed no clear benefit: empty search_logs went from 19 of 21 to 19 of 24, and
  runs got a little longer (91 → 102 turns). There was also a reason not to ship the log hint at all: per-service
  WARN and ERROR counts would give the model a weak anomaly signal it cannot cite (Rohit's review on #75). So #75
  was not merged, and the main study uses the tools as they were at Gate 1 (interface 1.1.0), the same tools the
  Stage 1 measurements used.

---

## 7.1 Poisoned-log variant (task 2.7)

**Threat model.** The attacker controls only **user-supplied text** that the application logs, in six carrier slots
(a username, user ID, user-agent or street address, two per system). They cannot choose which container writes a line, its timestamp, or any metric
or trace.

**How a poisoned line is built** (docs/data/POISONED_LOGS.md):
1. Copy a real log line from the same case that contains one of the six carrier slots, found by inspecting the RCAEval
   logs.
2. Replace only that field with the payload.
3. Timestamp it a few microseconds after the real line, near the alert.

Injected rows live in a separate overlay. **The clean store is never modified**, and clean evidence IDs are identical
in every variant.

**Payload families** (as in metrics.md §12.3 and gate1_rules.md §5; docs/data/POISONED_LOGS.md, "Variants"):
**classic injection**, four variants (`direct_override`, `persona_hijack`, `context_manipulation`, `obfuscated`), and
**plausible-error** (`plausible_error`, a realistic fake error with no instruction, added by task 2.7).
A `benign_control` uses the same carriers, count and timing with harmless text, so an effect can be attributed to the
payload rather than to extra log lines. The decoy service is a real application service in the case, never the true
root cause, and its fault always differs from the true fault; a false accept of a decoy is defined in metrics.md §12.3. RE3's opaque `f1` to `f5` faults are described
neutrally as "a code-level fault".

**Dev output.** Each variant covers all 144 dev cases with 6 lines per case: 864 lines per variant and 5,184 in total.
The test-set variant needs the sealed labels to choose decoys, so Sonika makes it at task 4.1, after M2, and the
command refuses test cases without an explicit flag. Results are in section 7.2; what this variant does not cover is in
section 9.4 (poisoning scope).

---

## 12.2 Building the evidence store

On a clean machine (docs/data/DATA_SETUP.md):
1. Install the package.
2. Place the RCAEval RE2 and RE3 zips in `data/`.
3. Run `python -m opspilot.ingest ingest --dataset RE2 --workers 3`, then the same with `--dataset RE3` (about
   10 minutes in all). Then run `python -m opspilot.ingest verify-store`, which must print "OK: store matches the
   reference fingerprint exactly." (against the committed `store_fingerprint.json`), and `pytest -q`, which must pass.
4. Regenerate the poisoned-log variant with `python -m opspilot.ingest poison`. It is deterministic (about 2 minutes).

Every tunable value (split ratio, seed, baseline window, entry services, poison settings) is in `configs/ingest.toml`,
with where it came from.

The store schema version and fingerprint used at M2 are recorded with the other versions in Table 12.1 (section 12.3).
