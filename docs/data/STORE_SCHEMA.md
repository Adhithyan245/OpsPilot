# OpsPilot evidence store schema (v1.0.0)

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
| `services` | VARCHAR[] | trusted | Services observed in any source. In v1.0.0 this also lists a few network-only entities that aren't services; see "Known data quirks" |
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
| `entity_type` | VARCHAR | trusted | service | node |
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

Per-service pre-incident baseline statistics.

| Column | Type | Trust | Notes |
|---|---|---|---|
| `case_id` | VARCHAR | meta |  |
| `seq` | BIGINT | meta |  |
| `entity` | VARCHAR | trusted |  |
| `signal_type` | VARCHAR | meta | metric | log_rate | log_error_rate | span_latency_us | span_error_rate |
| `signal` | VARCHAR | meta | Metric name, or 'all' for rates |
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

## Source coverage

| Dataset | System | Metrics | Logs | Traces | Hosts |
|---|---|---|---|---|---|
| RE2 | OB | yes | yes | yes | pod-node.csv |
| RE2 | SS | yes | yes | **no** (no call edges; shared-host edges only) | pod-node.csv |
| RE2 | TT | yes | yes | yes | pod-node.csv |
| RE3 | OB | yes | yes | yes | from log pod/node fields |
| RE3 | SS | yes | yes | **no** (files are header-only; shared-host edges only) | from logs |
| RE3 | TT | yes | yes | yes | from logs |

These raw files are not ingested: `cluster_info.json`, `logts.csv`, `metrics.png`, `metrics_postprocess.log`, `root_cause.txt`, `tracets_err.csv`, `tracets_lat.csv`. `root_cause.txt` and `metrics_postprocess.log` reveal the answer. The others are precomputed aggregates, and the store already has their equivalents.

## Known data quirks

### Network-only entities in `cases.services` (answers Rohit's I10)

This affects `cases.services` and `metrics` rows with `entity_type = 'service'`.

**What they are.** Some entities have only the 8 `container-network-*` metrics, and no logs or spans:

| System | Entity | Cases |
|---|---|---|
| TT | `ts` | all 120 |
| SS | `front`, `session`, `queue` | all 120 |
| OB, SS | `loadgenerator` | all 120 per system |

**Why.** The raw RCAEval `metrics.csv` files label network metrics by the pod name cut at the first
hyphen. I checked the column names (`<entity>_container-network-...`) in the RE2 zips:
- In TT every pod name starts with `ts-`, so all TT network traffic collapses into a single `ts`
  series. No `ts-<service>_container-network-*` columns exist.
- In SS, `front-end` has no network columns of its own; they sit under `front`. `session` and
  `queue` look like the same truncation of `session-db` and `queue-master`.
- `loadgenerator` is the real traffic-generator pod, not an application service.

**Effect.**
- `ts`, `front`, `session` and `queue` are **not services**. Don't treat them as valid root-cause
  answers.
- None of them is a root cause in `labels/dev_labels.csv`.
- TT network metrics can't be attributed to individual services.

**Planned fix (store v1.1.0, team heads-up first).** It changes the store, so everyone will need to
re-run ingestion:
- Give these entities their own `entity_type`, keeping the metrics queryable.
- Exclude them from `cases.services`.

**Until then,** the verifier should drop entities whose only metrics are `container-network-*` from
the valid-service list.

