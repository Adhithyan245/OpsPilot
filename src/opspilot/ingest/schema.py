"""Evidence-store schema: single source of truth for tables, evidence IDs and trust tags.

Trust tags
  trusted    system-written (timestamps, metric readings, status codes, span durations,
             k8s-assigned names). May be used as proof.
  untrusted  user-influenced free text (log message, request path, error text) or anything
             derived from it (template, parsed level). NEVER sufficient as sole proof.
  derived    computed by ingestion from trusted fields only (baselines, call-graph counts).
  reference  static knowledge not observed in the case (e.g. Sock Shop topology).
  meta       identifiers / bookkeeping.

Evidence IDs are '<case_id>/<KIND>/<seq>', e.g. 're2-tt-017/L/123456'. Each table stores an
integer `seq` (unique within a case) and the DuckDB views expose `evidence_id`.
"""
from __future__ import annotations

from . import config

T, U, D, R, M = "trusted", "untrusted", "derived", "reference", "meta"

TABLES: dict[str, dict] = {
    "cases": {
        "kind": None,
        "desc": "One row per case. Contains NO ground-truth labels and no raw folder name.",
        "columns": [
            ("case_id", "VARCHAR", M, "Opaque case ID, e.g. re2-tt-017"),
            ("dataset", "VARCHAR", M, "RE2 | RE3"),
            ("system", "VARCHAR", M, "OB | SS | TT"),
            ("data_start", "TIMESTAMPTZ", T, "First observation (UTC)"),
            ("data_end", "TIMESTAMPTZ", T, "Last observation (UTC)"),
            ("alert_ts", "TIMESTAMPTZ", T, "Incident alert time (UTC)"),
            ("symptom_service", "VARCHAR", T, "Service the alert fired on"),
            ("baseline_start", "TIMESTAMPTZ", D, "Baseline window start"),
            ("baseline_end", "TIMESTAMPTZ", D, "Baseline window end (alert_ts - guard)"),
            ("has_metrics", "BOOLEAN", M, ""),
            ("has_logs", "BOOLEAN", M, ""),
            ("has_traces", "BOOLEAN", M, "False for all Sock Shop cases"),
            ("services", "VARCHAR[]", T, "Services observed in any source"),
            ("schema_version", "VARCHAR", M, ""),
        ],
    },
    "alerts": {
        "kind": "A",
        "desc": "Incident alert handed to the agent (symptom service + time).",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, ""),
            ("alert_ts", "TIMESTAMPTZ", T, "Alert time = RCAEval inject_time (UTC)"),
            ("symptom_service", "VARCHAR", T, "Entry service of the system"),
            ("source", "VARCHAR", M, "How the alert was built ('inject_time+entry_service')"),
        ],
    },
    "metrics": {
        "kind": "M",
        "desc": "Per-entity metric readings from metrics.csv, long format, 1 s resolution.",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, "Unique within case"),
            ("ts", "TIMESTAMPTZ", T, "Reading time (UTC)"),
            ("entity", "VARCHAR", T, "Service name, or node name when entity_type='node'"),
            ("entity_type", "VARCHAR", T, "service | node"),
            ("metric", "VARCHAR", T, "e.g. container-cpu-usage-seconds-total, istio-latency-90"),
            ("value", "DOUBLE", T, "Reading as published by RCAEval"),
        ],
    },
    "simple_metrics": {
        "kind": "K",
        "desc": "RCAEval simple_metrics.csv (cpu, mem, diskio, socket, latency-50/90, error, workload). Used by BARO.",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, ""),
            ("ts", "TIMESTAMPTZ", T, ""), ("entity", "VARCHAR", T, ""),
            ("metric", "VARCHAR", T, "cpu | mem | diskio | socket | latency-50 | latency-90 | error | workload"),
            ("value", "DOUBLE", T, ""),
        ],
    },
    "logs": {
        "kind": "L",
        "desc": "Templated log events.",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, "Ordered by ts"),
            ("ts", "TIMESTAMPTZ", T, "Collector timestamp (UTC, us)"),
            ("service", "VARCHAR", T, "k8s container name"),
            ("pod", "VARCHAR", T, "Pod name (RE3 only)"),
            ("node", "VARCHAR", T, "Node name (RE3 only)"),
            ("level", "VARCHAR", U, "Trusted ONLY when level_source='structured'"),
            ("level_source", "VARCHAR", M, "structured | parsed | none"),
            ("template_id", "VARCHAR", U, "Hash of (service, template)"),
            ("template", "VARCHAR", U, "Masked message"),
            ("message", "VARCHAR", U, "Raw log text - may contain user input / injected instructions"),
            ("req_path", "VARCHAR", U, "Request path (user-controlled)"),
            ("error", "VARCHAR", U, "Error text"),
        ],
    },
    "spans": {
        "kind": "S",
        "desc": "Trace spans (OB, TT only; Sock Shop has none).",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, ""),
            ("ts", "TIMESTAMPTZ", T, "Span start (UTC, us)"),
            ("trace_id", "VARCHAR", T, ""), ("span_id", "VARCHAR", T, ""),
            ("parent_span_id", "VARCHAR", T, ""),
            ("service", "VARCHAR", T, ""), ("operation", "VARCHAR", T, ""),
            ("method", "VARCHAR", T, ""),
            ("duration_us", "BIGINT", T, "Span duration in microseconds"),
            ("status_code", "INTEGER", T, "gRPC/HTTP status, NULL when not recorded"),
            ("is_error", "BOOLEAN", D, "status_code in 1..16 (gRPC) or >= 400 (HTTP)"),
        ],
    },
    "call_graph": {
        "kind": "E",
        "desc": "Service dependency edges observed in the case: span calls and shared hosts.",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, ""),
            ("src", "VARCHAR", T, "Caller (or first service for shared_host)"),
            ("dst", "VARCHAR", T, "Callee (or second service for shared_host)"),
            ("edge_type", "VARCHAR", M, "call | entry_call | shared_host. entry_call = root spans attributed to the untraced entry service"),
            ("trust", "VARCHAR", M, "derived (all edge types are computed from observed spans or pod placement)"),
            ("host", "VARCHAR", T, "Node name for shared_host edges"),
            ("n_calls", "BIGINT", D, "Parent->child span pairs observed"),
            ("n_errors", "BIGINT", D, ""),
            ("p50_duration_us", "DOUBLE", D, "Median child-span duration"),
            ("first_seen", "TIMESTAMPTZ", D, ""), ("last_seen", "TIMESTAMPTZ", D, ""),
        ],
    },
    "hosts": {
        "kind": "H",
        "desc": "Pod -> node placement.",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, ""),
            ("service", "VARCHAR", T, ""), ("pod", "VARCHAR", T, ""), ("node", "VARCHAR", T, ""),
            ("source", "VARCHAR", M, "pod-node.csv | logs"),
        ],
    },
    "baselines": {
        "kind": "B",
        "desc": "Per-service pre-incident baseline statistics.",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, ""),
            ("entity", "VARCHAR", T, ""),
            ("signal_type", "VARCHAR", M, "metric | log_rate | log_error_rate | span_latency_us | span_error_rate"),
            ("signal", "VARCHAR", M, "Metric name, or 'all' for rates"),
            ("window_start", "TIMESTAMPTZ", D, ""), ("window_end", "TIMESTAMPTZ", D, ""),
            ("n", "BIGINT", D, ""), ("mean", "DOUBLE", D, ""), ("std", "DOUBLE", D, ""),
            ("median", "DOUBLE", D, ""), ("mad", "DOUBLE", D, "Median absolute deviation"),
            ("p05", "DOUBLE", D, ""), ("p95", "DOUBLE", D, ""),
            ("min", "DOUBLE", D, ""), ("max", "DOUBLE", D, ""),
        ],
    },
    "changes": {
        "kind": "C",
        "desc": "Deployment / config change events. EMPTY for RCAEval (testbed stretch goal).",
        "columns": [
            ("case_id", "VARCHAR", M, ""), ("seq", "BIGINT", M, ""),
            ("ts", "TIMESTAMPTZ", T, ""), ("service", "VARCHAR", T, ""),
            ("change_type", "VARCHAR", T, "deploy | config | scale"),
            ("description", "VARCHAR", U, ""),
        ],
    },
}

KIND_TO_TABLE = {v["kind"]: k for k, v in TABLES.items() if v["kind"]}


def untrusted_fields(table: str) -> list[str]:
    return [c for c, _, t, _ in TABLES[table]["columns"] if t == U]


def field_trust_rows() -> list[dict]:
    return [
        {"table_name": tbl, "column_name": c, "type": ty, "trust": tr, "description": d}
        for tbl, spec in TABLES.items() for c, ty, tr, d in spec["columns"]
    ]


def render_markdown() -> str:
    lines = [
        f"# OpsPilot evidence store schema (v{config.SCHEMA_VERSION})",
        "",
        "Owner: Pavani. Consumers: Adhi (agent tools), Rohit (verifier). "
        "Do not change without telling everyone (team plan section 3).",
        "",
        "## Layout",
        "",
        "```",
        "data/store/<table>/case_id=<case_id>/data.parquet   # zstd Parquet, Hive-partitioned by case",
        "data/store/_manifest/ingest_log.jsonl               # per-case timing and row counts",
        "data/store/tool_calls/<run_id>.jsonl                # every tool call, with returned evidence IDs",
        "```",
        "",
        "Open it with `opspilot.ingest.store.connect()`, which returns a DuckDB connection with one view per table.",
        "",
        "## Conventions",
        "",
        "- **Time:** every timestamp is `TIMESTAMPTZ` in UTC, at microsecond precision.",
        "- **Evidence ID:** `<case_id>/<KIND>/<seq>`. The views expose it as the `evidence_id` column. "
        "Resolve IDs with `EvidenceTools.get_evidence([...])`.",
        "- **Case IDs are opaque** (`re2-tt-017`). Raw RCAEval folder names encode the answer, so they are never stored.",
        "- **Labels are never in the store.** Dev labels are in `labels/dev_labels.csv`. "
        "Test labels are in `data/sealed/` (git-ignored) and are for Sonika only.",
        "- **Trust tags**, from the `field_trust` view:",
        "  - `trusted`: system-written; can be used as proof.",
        "  - `untrusted`: user-influenced text; never the sole proof of a claim.",
        "  - `derived`: computed from trusted fields.",
        "  - `reference`: static knowledge, not observed in the case.",
        "  - `meta`: identifiers and bookkeeping.",
        "- **Baseline window:** `[data_start, alert_ts - "
        f"{config.BASELINE_GUARD_S}s]`. Rate series use {config.RATE_BIN_S}s bins.",
        "",
        "| Kind | Table |", "|---|---|",
    ]
    lines += [f"| `{v['kind']}` | {k} |" for k, v in TABLES.items() if v["kind"]]
    for tbl, spec in TABLES.items():
        lines += ["", f"## `{tbl}`", "", spec["desc"], "",
                  "| Column | Type | Trust | Notes |", "|---|---|---|---|"]
        lines += [f"| `{c}` | {ty} | {tr} | {d} |" for c, ty, tr, d in spec["columns"]]
    lines += ["", "## Source coverage", "",
              "| Dataset | System | Metrics | Logs | Traces | Hosts |",
              "|---|---|---|---|---|---|",
              "| RE2 | OB | yes | yes | yes | pod-node.csv |",
              "| RE2 | SS | yes | yes | **no** (no call edges; shared-host edges only) | pod-node.csv |",
              "| RE2 | TT | yes | yes | yes | pod-node.csv |",
              "| RE3 | OB | yes | yes | yes | from log pod/node fields |",
              "| RE3 | SS | yes | yes | **no** (files are header-only; shared-host edges only) | from logs |",
              "| RE3 | TT | yes | yes | yes | from logs |",
              "",
              "These raw files are not ingested: "
              + ", ".join(f"`{f}`" for f in sorted(config.EXCLUDED_FILES - {'.DS_Store'}))
              + ". `root_cause.txt` and `metrics_postprocess.log` reveal the answer. The others are "
              "precomputed aggregates, and the store already has their equivalents.", ""]
    return "\n".join(lines)
