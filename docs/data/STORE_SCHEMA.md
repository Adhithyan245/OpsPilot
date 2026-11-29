# OpsPilot evidence store schema (v1.3.0)

Owner: Pavani. Consumers: Adhi (agent tools), Rohit (verifier). Do not change without telling everyone (team plan section 3).

## Layout

```
data/store/<table>/case_id=<case_id>/data.parquet   # zstd Parquet, Hive-partitioned by case
data/store/_manifest/ingest_log.jsonl               # per-case timing and row counts
data/store/tool_calls/<run_id>.jsonl                # every tool call, with returned evidence IDs
```

Open it with `opspilot.ingest.store.connect()`, which returns a DuckDB connection with one view per table.

## Conventions

- **Time:** every timestamp is `TIMESTAMPTZ` in UTC, at microsecond precision.
- **Evidence ID:** `<case_id>/<KIND>/<seq>`. The views expose it as the `evidence_id` column. Resolve IDs with `EvidenceTools.get_evidence([...])`.
- **Case IDs are opaque** (`re2-tt-017`). Raw RCAEval folder names encode the answer, so they are never stored.
- **Labels are never in the store.** Dev labels are in `labels/dev_labels.csv`. Test labels are in `data/sealed/` (git-ignored) and are for Sonika only.
- **Trust tags**, from the `field_trust` view:
  - `trusted`: system-written; can be used as proof.
  - `untrusted`: user-influenced text; never the sole proof of a claim.
  - `derived`: computed from trusted fields.
  - `reference`: static knowledge, not observed in the case.
  - `meta`: identifiers and bookkeeping.
- **Baseline window:** `[data_start, alert_ts - 30s]`. Rate series use 10s bins.

| Kind | Table |
|---|---|
| `A` | alerts |
| `M` | metrics |
| `K` | simple_metrics |
| `G` | log_template_counts |
| `O` | trace_op_series |
| `L` | logs |
| `S` | spans |
| `E` | call_graph |
| `H` | hosts |
| `B` | baselines |
| `C` | changes |

## `cases`

One row per case. Contains NO ground-truth labels and no raw folder name.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta | Opaque case ID, e.g. re2-tt-017 |
| `dataset` | VARCHAR | meta | RE2 | RE3 |
| `system` | VARCHAR | meta | OB | SS | TT |
| `data_start` | TIMESTAMPTZ | trusted | First observation (UTC) |
| `data_end` | TIMESTAMPTZ | trusted | Last observation (UTC) |
| `alert_ts` | TIMESTAMPTZ | trusted | Incident alert time (UTC) |
| `symptom_service` | VARCHAR | trusted | Service the alert fired on |
| `baseline_start` | TIMESTAMPTZ | derived | Baseline window start |
| `baseline_end` | TIMESTAMPTZ | derived | Baseline window end (alert_ts - guard) |
| `has_metrics` | BOOLEAN | meta |  |
| `has_logs` | BOOLEAN | meta |  |
| `has_traces` | BOOLEAN | meta | False for all Sock Shop cases |
| `has_log_series` | BOOLEAN | meta | RCAEval published logts.csv for this case (RE2 only) |
| `has_trace_series` | BOOLEAN | meta | RCAEval published tracets_err/lat.csv (RE2 OB and TT only) |
| `services` | VARCHAR[] | trusted | Entities observed in any source, excluding entity_type='network_group'. Still contains a few non-service entities; see "Known data quirks" |
| `schema_version` | VARCHAR | meta |  |

## `alerts`

Incident alert handed to the agent (symptom service + time).

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `alert_ts` | TIMESTAMPTZ | trusted | Alert time = RCAEval inject_time (UTC) |
| `symptom_service` | VARCHAR | trusted | Entry service of the system |
| `source` | VARCHAR | meta | How the alert was built ('inject_time+entry_service') |

## `metrics`

Per-entity metric readings from metrics.csv, long format, 1 s resolution.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta | Unique within case |
| `ts` | TIMESTAMPTZ | trusted | Reading time (UTC) |
| `entity` | VARCHAR | trusted | Service name, or node name when entity_type='node' |
| `entity_type` | VARCHAR | trusted | service | node | network_group. network_group = network metrics labelled by a pod-name prefix (e.g. `ts`), not a service; see "Known data quirks" |
| `metric` | VARCHAR | trusted | e.g. container-cpu-usage-seconds-total, istio-latency-90 |
| `value` | DOUBLE | trusted | Reading as published by RCAEval |

## `simple_metrics`

RCAEval simple_metrics.csv (cpu, mem, diskio, socket, latency-50/90, error, workload). Used by BARO.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `ts` | TIMESTAMPTZ | trusted |  |
| `entity` | VARCHAR | trusted |  |
| `metric` | VARCHAR | trusted | cpu | mem | diskio | socket | latency-50 | latency-90 | error | workload |
| `value` | DOUBLE | trusted |  |

## `simple_metrics_columns`

Raw column order of simple_metrics.csv. Needed only to reproduce RCAEval's tie order (multi-source BARO sorts stably).

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `column_name` | VARCHAR | meta | Raw column name, `<entity>_<metric>` |
| `col_order` | INTEGER | meta | 0-based position in the raw header, `time` columns excluded |
| `entity` | VARCHAR | trusted |  |
| `metric` | VARCHAR | trusted |  |

## `log_template_counts`

RCAEval logts.csv as published: log lines per (container, Drain template) per 15 s bin. Dense (zeros kept). RE2 only.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta | Unique within case |
| `ts` | TIMESTAMPTZ | derived | Bin start (UTC) exactly as RCAEval labels it |
| `service` | VARCHAR | derived | Container: the column name before the last `_` |
| `template_key` | VARCHAR | untrusted | Drain cluster id: the column name after the last `_`. Set from message text |
| `column_name` | VARCHAR | meta | Raw column name; multi-source BARO ranks these strings |
| `col_order` | INTEGER | meta | 0-based position in the raw header, `time` excluded |
| `count` | BIGINT | untrusted | Lines of this template in this bin. Which template a line falls into depends on its text, so never sole proof |
| `source` | VARCHAR | meta | rcaeval_released |

## `trace_op_series`

RCAEval tracets_err.csv and tracets_lat.csv as published: per-operation series in 15 s bins. Dense; NULL where the raw cell is empty. RE2 OB and TT only.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta | Unique within case |
| `ts` | TIMESTAMPTZ | derived | Bin start (UTC) exactly as RCAEval labels it |
| `series` | VARCHAR | meta | err (tracets_err.csv) | lat (tracets_lat.csv) |
| `service` | VARCHAR | derived | Column name before the first `_`, with configs/ingest.toml service aliases applied |
| `operation` | VARCHAR | derived | Column name after the first `_` |
| `column_name` | VARCHAR | meta | Raw column name; multi-source BARO ranks these strings |
| `col_order` | INTEGER | meta | 0-based position in the raw header, `time` excluded |
| `value` | DOUBLE | derived | As published. lat = slow-span count. err: unit not confirmed (RCAEval's converter says the released files may sum status codes) |
| `source` | VARCHAR | meta | rcaeval_released |

## `logs`

Templated log events.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta | Ordered by ts |
| `ts` | TIMESTAMPTZ | trusted | Collector timestamp (UTC, us) |
| `service` | VARCHAR | trusted | k8s container name |
| `pod` | VARCHAR | trusted | Pod name (RE3 only) |
| `node` | VARCHAR | trusted | Node name (RE3 only) |
| `level` | VARCHAR | untrusted | Trusted ONLY when level_source='structured' |
| `level_source` | VARCHAR | meta | structured | parsed | none |
| `template_id` | VARCHAR | untrusted | Hash of (service, template) |
| `template` | VARCHAR | untrusted | Masked message |
| `message` | VARCHAR | untrusted | Raw log text - may contain user input / injected instructions |
| `req_path` | VARCHAR | untrusted | Request path (user-controlled) |
| `error` | VARCHAR | untrusted | Error text |

## `spans`

Trace spans (OB, TT only; Sock Shop has none).

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `ts` | TIMESTAMPTZ | trusted | Span start (UTC, us) |
| `trace_id` | VARCHAR | trusted |  |
| `span_id` | VARCHAR | trusted |  |
| `parent_span_id` | VARCHAR | trusted |  |
| `service` | VARCHAR | trusted |  |
| `operation` | VARCHAR | trusted |  |
| `method` | VARCHAR | trusted |  |
| `duration_us` | BIGINT | trusted | Span duration in microseconds |
| `status_code` | INTEGER | trusted | gRPC/HTTP status, NULL when not recorded |
| `is_error` | BOOLEAN | derived | status_code in 1..16 (gRPC) or >= 400 (HTTP) |

## `call_graph`

Service dependency edges observed in the case: span calls and shared hosts.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `src` | VARCHAR | trusted | Caller (or first service for shared_host) |
| `dst` | VARCHAR | trusted | Callee (or second service for shared_host) |
| `edge_type` | VARCHAR | meta | call | entry_call | shared_host. entry_call = root spans attributed to the untraced entry service |
| `trust` | VARCHAR | meta | derived (all edge types are computed from observed spans or pod placement) |
| `host` | VARCHAR | trusted | Node name for shared_host edges |
| `n_calls` | BIGINT | derived | Parent->child span pairs observed |
| `n_errors` | BIGINT | derived |  |
| `p50_duration_us` | DOUBLE | derived | Median child-span duration |
| `first_seen` | TIMESTAMPTZ | derived |  |
| `last_seen` | TIMESTAMPTZ | derived |  |

## `hosts`

Pod -> node placement.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `service` | VARCHAR | trusted |  |
| `pod` | VARCHAR | trusted |  |
| `node` | VARCHAR | trusted |  |
| `source` | VARCHAR | meta | pod-node.csv | logs |

## `baselines`

Per-service pre-incident baseline statistics. Since v1.2.0 also simple_metrics (K) signals (signal_type='simple_metric'), appended after the other rows so earlier evidence IDs are unchanged.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `entity` | VARCHAR | trusted |  |
| `signal_type` | VARCHAR | meta | metric | log_rate | log_error_rate | span_latency_us | span_error_rate | simple_metric |
| `signal` | VARCHAR | meta | Metric name (metrics or simple_metrics), or 'all' for rates |
| `window_start` | TIMESTAMPTZ | derived |  |
| `window_end` | TIMESTAMPTZ | derived |  |
| `n` | BIGINT | derived |  |
| `mean` | DOUBLE | derived |  |
| `std` | DOUBLE | derived |  |
| `median` | DOUBLE | derived |  |
| `mad` | DOUBLE | derived | Median absolute deviation |
| `p05` | DOUBLE | derived |  |
| `p95` | DOUBLE | derived |  |
| `min` | DOUBLE | derived |  |
| `max` | DOUBLE | derived |  |

## `changes`

Deployment / config change events. EMPTY for RCAEval (testbed stretch goal).

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `ts` | TIMESTAMPTZ | trusted |  |
| `service` | VARCHAR | trusted |  |
| `change_type` | VARCHAR | trusted | deploy | config | scale |
| `description` | VARCHAR | untrusted |  |

## `valid_services` (view, since v1.3.0)

One row per case and valid service: `cases.services` restricted to entities that appear as a pod (`hosts`), a log source (`logs.service`) or a span service (`spans.service`) in at least one case of the same system. The per-system observed set is computed once from the full store (`python -m opspilot.ingest valid-services`) and committed as `docs/data/observed_services.json`, so a partial store gives the same answer. **The file is computed from all 360 cases (dev and test) using telemetry presence only: pod placement, log sources and span services. It never reads labels, root-cause files or raw folder names, so it carries no test-set information.** `verify-store` checks that the file matches the data. Judgment exclusions (D-7, e.g. `loadgenerator` in RE2) are not applied here; they live in `configs/eval.toml`.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `dataset` | VARCHAR | meta | RE2 \| RE3 |
| `system` | VARCHAR | meta | OB \| SS \| TT |
| `service` | VARCHAR | derived | A service of this case that passes the rule above |

## Source coverage

| Dataset | System | Metrics | Logs | Traces | Hosts | Log series | Trace series |
|---|---|---|---|---|---|---|---|
| RE2 | OB | yes | yes | yes | pod-node.csv | yes | yes |
| RE2 | SS | yes | yes | **no** (no call edges; shared-host edges only) | pod-node.csv | yes | **no** |
| RE2 | TT | yes | yes | yes | pod-node.csv | yes | yes |
| RE3 | OB | yes | yes | yes | from log pod/node fields | **no** | **no** |
| RE3 | SS | yes | yes | **no** (files are header-only; shared-host edges only) | from logs | **no** | **no** |
| RE3 | TT | yes | yes | yes | from logs | **no** | **no** |

Log and trace series are RCAEval's own precomputed `logts.csv` and `tracets_*.csv`, stored as published. RCAEval publishes none for RE3, and no trace series for Sock Shop. The `has_log_series` and `has_trace_series` flags tell the two apart from an ingestion gap.

These raw files are not ingested: `cluster_info.json`, `metrics.png`, `metrics_postprocess.log`, `root_cause.txt`. `root_cause.txt` and `metrics_postprocess.log` reveal the answer. `metrics.png` is a plot, and `cluster_info.json` holds template text that nothing reads.

## Known data quirks

### Network-only pseudo-entities (`entity_type = 'network_group'`, since v1.1.0)

The raw RCAEval `metrics.csv` files label network metrics by the pod name cut at the first hyphen (columns `<entity>_container-network-*`, checked in the RE2 zips). In Train Ticket every pod name starts with `ts-`, so all TT network traffic collapses into one `ts` series, and no per-service TT network metrics exist. Sock Shop has the same effect: `front`, `session` and `queue`. These are not services (verifier issue I10).

**Rule** (`configs/ingest.toml [entities]`): an entity whose metrics all start with `container-network-`, and that never appears as a pod, a log source or a span service in the case, gets `entity_type = 'network_group'` and is left out of `cases.services`. Its metrics stay in `metrics` and keep their evidence IDs.

Result over all 360 cases: `ts` in every TT case; `front`, `session` and `queue` in every SS case; `loadgenerator` in RE3 OB and SS only. In RE2, `loadgenerator` appears in the pod-node file as a real pod, so it stays in `services` there. None of these is a root cause in `labels/dev_labels.csv`.

### Other non-service entities still in `cases.services`

These are also observed only in `metrics.csv`. They stay in `cases.services` (a per-case rule would also drop real RE3 services, which have no pod-node file and don't all log), but since v1.3.0 the `valid_services` view leaves them out: none of them appears as a pod, log source or span service in any case of its system. **Use `valid_services`, not `cases.services`, as the list of valid answers.**

| System | Entity | Cases |
|---|---|---|
| OB | `frontend-external`, `PassthroughCluster`, `InboundPassthroughClusterIpv4` (istio metric targets) | 118, 1, 1 |
| OB, SS, TT | `istio-init` (sidecar init container) | 1, 2, 12 |
| OB | Sock Shop container names (e.g. `carts`, `front-end`, `user-db`) | 2 |
| SS | Online Boutique container names (e.g. `adservice`, `frontend`) | 1 |

The last two rows look like containers left over from the other system in the same cluster; they have only `container-memory-*` style metrics.

### Filesystem reads and writes are the same series

In `metrics`, `container-fs-reads-bytes-total` equals `container-fs-writes-bytes-total`, and `container-fs-reads-total`
equals `container-fs-writes-total`, at every point. That holds for all 360 cases and all 8,427 case–entity series, and
their baseline rows are identical too. The raw RCAEval `metrics.csv` already has it: in `re2-tt-060` the two columns are equal
on all 1,441 rows for all 67 entities. So it comes from the source data, not from ingestion. Treat each pair as **one**
disk signal: a rise in both is not evidence of reads and writes separately, and doesn't count as two signals (found by Sonika
during failure-mode calibration).

### A quarter of log lines have no level

25.7% of all log lines (12,812,230 of 49,932,401, `level_source = 'none'`) have no level, and the share depends on the
system. A `level` filter can never match these lines. Search them with a text query (`message`) instead.

| System | log lines | no level |
|---|---:|---:|
| RE2 OB | 15,053,223 | 11.6% |
| RE2 SS | 7,566,220 | 83.5% |
| RE2 TT | 21,291,651 | 3.2% |
| RE3 OB | 2,095,206 | 99.8% |
| RE3 SS | 2,298,238 | 81.4% |
| RE3 TT | 1,627,863 | 6.1% |

The rest are `structured` (13.3 M, from the source's own level column) or `parsed` (23.8 M, read from the message
text). Anything that counts error lines by level (for example a log error rate) sees almost nothing on RE3 OB and
little on SS, from missing levels, not from a quiet service. This explains most of the empty `search_logs` calls in
sweep a09b6f (backend round 2, #75).

### Most services have no K `error` series

In `simple_metrics` (K, BARO's input), `cpu`, `mem` and `socket` exist for almost every service, but `error` exists
only for a minority. It comes from the source data: every `error` column of RCAEval's `simple_metrics.csv` is stored
(665 of 665 case–entity columns on the dev cases), so ingestion drops nothing. Some series also start after the
baseline window, so they have no K baseline. Coverage over the valid services of the 144 dev cases:

| System | case–service pairs | with a K `error` series | with a K `error` baseline |
|---|---:|---:|---:|
| RE2 OB | 432 | 70 (16%) | 63 |
| RE2 SS | 576 | 81 (14%) | 77 |
| RE2 TT | 2,448 | 302 (12%) | 270 |
| RE3 OB | 132 | 24 (18%) | 24 |
| RE3 SS | 150 | 51 (34%) | 51 |
| RE3 TT | 952 | 91 (10%) | 46 |

So a check that needs K `error` on a service usually has nothing to read and abstains with missing evidence, not
a fail. For check 5 this hit the RE3 code-level faults: their library entries (`f1`–`f5`) were all `error` up, and on
15 of the 22 non-reserved RE3 `f1`–`f5` dev cases (`labels/dev_labels.csv`) the root-cause service has no K `error`
series at all, so check 5 could only abstain there with missing evidence ("not sure") (#37). This is one of the
reasons the `f1`–`f5` entries were dropped (D5 amendment, #37/#111; see CHECK5.md): check 5 is now not applicable
to those faults.

### Metric series repeat values in steps

`metrics` is on a 1 s grid with no gaps, but many series hold the same value for several seconds. That comes from the raw
RCAEval `metrics.csv` (the store matches it exactly; ingest does no forward-filling or resampling). How RCAEval produced
it isn't known from the data. Runs of identical consecutive values on the `istio-latency-*` series, over the 112
non-reserved dev cases (seconds):

| System | cases | median | 90th pct | 99th pct | runs of 5 s or longer |
|---|---:|---:|---:|---:|---:|
| RE2 OB | 30 | 5 | 13 | 15 | 58% |
| RE2 SS | 30 | 6 | 14 | 15 | 61% |
| RE2 TT | 30 | 3 | 11 | 26 | 38% |
| RE3 OB | 9 | 5 | 13 | 22 | 56% |
| RE3 SS | 6 | 3 | 14 | 43 | 43% |
| RE3 TT | 7 | 1 | 8 | 16 | 18% |

Container metrics (for example `container-cpu-usage-seconds-total`) change almost every second (median run 1). So
"N consecutive points" is not N independent samples on istio series. Count distinct values, or require a minimum span,
when a rule needs persistence (raised by Rohit for check 2; the failure-mode coding's sustained-shift criterion met the
same issue).
