"""Ingest one RCAEval case (read straight from its zip) into the Parquet evidence store."""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from . import config
from .catalog import CaseRef
from .schema import TABLES
from .templating import extract_level, template_id, template_messages

UTC = "UTC"


# ----------------------------------------------------------------------------- helpers
def _read_bytes(zf: zipfile.ZipFile, ref: CaseRef, name: str) -> bytes | None:
    if not ref.has(name):
        return None
    return zf.read(ref.prefix + name)


def _read_csv(data: bytes, string_cols: list[str] | None = None, newlines=False) -> pa.Table:
    conv = pacsv.ConvertOptions(
        column_types={c: pa.string() for c in (string_cols or [])},
        strings_can_be_null=True,
    )
    parse = pacsv.ParseOptions(newlines_in_values=newlines)
    return pacsv.read_csv(io.BytesIO(data), parse_options=parse, convert_options=conv,
                          read_options=pacsv.ReadOptions(block_size=1 << 26))


def _to_ts(values, unit: str) -> pd.Series:
    idx = values.index if isinstance(values, pd.Series) else None
    s = pd.Series(np.asarray(values, dtype="int64"), index=idx)
    return pd.to_datetime(s, unit=unit, utc=True).astype("datetime64[us, UTC]")


_POD_HASH = re.compile(r"^[a-f0-9]{6,10}$")
_POD_SUFFIX = re.compile(r"^[a-z0-9]{5}$")


def pod_to_service(pod: str) -> str:
    parts = pod.split("-")
    if len(parts) >= 3 and _POD_SUFFIX.match(parts[-1]) and _POD_HASH.match(parts[-2]):
        return "-".join(parts[:-2])
    if len(parts) >= 2 and parts[-1].isdigit():          # statefulset pod-0
        return "-".join(parts[:-1])
    if len(parts) >= 2 and _POD_SUFFIX.match(parts[-1]):  # daemonset pod-xxxxx
        return "-".join(parts[:-1])
    return pod


def _stats(df: pd.DataFrame, keys: list[str], col: str) -> pd.DataFrame:
    g = df.groupby(keys, sort=True)[col]
    out = g.agg(n="count", mean="mean", std="std", median="median", min="min", max="max")
    out["p05"] = g.quantile(0.05)
    out["p95"] = g.quantile(0.95)
    med = df[keys].join(out["median"], on=keys)["median"]
    dev = (df[col] - med.values).abs()
    out["mad"] = dev.groupby([df[k] for k in keys]).median()
    return out.reset_index()


def _write(store: Path, table: str, case_id: str, df: pd.DataFrame) -> int:
    cols = [c for c, *_ in TABLES[table]["columns"] if c != "case_id"]
    for c in cols:
        if c not in df.columns:
            df[c] = None
    df = df[cols]
    out_dir = store / table / f"case_id={case_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    tbl = pa.Table.from_pandas(df, preserve_index=False)
    # Write to a dot-file (ignored by the store glob) then atomically rename, so readers
    # never see a half-written Parquet file.
    tmp = out_dir / ".data.parquet.tmp"
    pq.write_table(tbl, tmp, compression="zstd", compression_level=6, row_group_size=250_000)
    tmp.replace(out_dir / "data.parquet")
    return (out_dir / "data.parquet").stat().st_size


# ----------------------------------------------------------------------------- sources
def _metrics_long(data: bytes) -> pd.DataFrame:
    tbl = _read_csv(data)
    df = tbl.to_pandas()
    df = df.loc[:, ~df.columns.duplicated()]
    ts = pd.to_numeric(df.pop("time"), errors="coerce")
    keep = ts.notna().values   # a few RCAEval files have rows with an empty time cell
    df, ts = df[keep], ts[keep]
    df.index = pd.DatetimeIndex(_to_ts(ts.astype("int64"), "s"))
    df.index.name = "ts"
    long = df.melt(ignore_index=False, var_name="col", value_name="value").reset_index()
    long = long[long["value"].notna()]
    split = long["col"].str.split("_", n=1, expand=True)
    long["entity"], long["metric"] = split[0], split[1]
    long = long.drop(columns="col")
    long["value"] = pd.to_numeric(long["value"], errors="coerce").astype("float64")
    long = long[long["value"].notna()]
    return long


def _ingest_metrics(raw: bytes) -> pd.DataFrame:
    m = _metrics_long(raw)
    node_entities = set(m.loc[m["metric"].str.startswith("node-"), "entity"].unique())
    m["entity_type"] = np.where(m["entity"].isin(node_entities), "node", "service")
    m = m.sort_values(["entity", "metric", "ts"], kind="stable").reset_index(drop=True)
    m["seq"] = np.arange(len(m), dtype="int64")
    return m


def _ingest_logs(raw: bytes) -> pd.DataFrame:
    tbl = _read_csv(raw, string_cols=["time", "container_name", "message", "level", "req_path",
                                      "error", "pod_name", "node_name", "log_template"],
                    newlines=True)
    n = tbl.num_rows
    col = lambda name: tbl[name] if name in tbl.column_names else pa.nulls(n, pa.string())
    msg = pc.cast(col("message"), pa.string())
    structured = col("level")
    structured = pc.if_else(pc.equal(pc.fill_null(pc.utf8_trim_whitespace(structured), ""), ""),
                            pa.scalar(None, pa.string()), pc.utf8_upper(structured))
    parsed = extract_level(msg)
    level = pc.coalesce(structured, parsed)
    level_source = pc.if_else(pc.is_valid(structured), "structured",
                              pc.if_else(pc.is_valid(parsed), "parsed", "none"))
    templ = template_messages(msg)
    df = pd.DataFrame({
        "ts_ns": tbl["timestamp"].to_pandas(),
        "service": col("container_name").to_pandas(),
        "pod": col("pod_name").to_pandas(),
        "node": col("node_name").to_pandas(),
        "level": level.to_pandas(),
        "level_source": level_source.to_pandas(),
        "template": templ.to_pandas(),
        "message": msg.to_pandas(),
        "req_path": col("req_path").to_pandas(),
        "error": col("error").to_pandas(),
    })
    df["ts_ns"] = pd.to_numeric(df["ts_ns"], errors="coerce")
    df = df[df["ts_ns"].notna()]
    df["ts"] = _to_ts(df["ts_ns"].astype("int64") // 1000, "us")
    df = df.drop(columns="ts_ns")
    uniq = df[["service", "template"]].drop_duplicates()
    uniq["template_id"] = [template_id(s or "", t or "") for s, t in zip(uniq["service"], uniq["template"])]
    df = df.merge(uniq, on=["service", "template"], how="left")
    df = df.sort_values("ts", kind="stable").reset_index(drop=True)
    df["seq"] = np.arange(len(df), dtype="int64")
    return df


def _ingest_spans(raw: bytes, system: str) -> pd.DataFrame | None:
    tbl = _read_csv(raw, string_cols=["traceID", "spanID", "parentSpanID", "serviceName",
                                      "methodName", "operationName", "statusCode", "time"])
    if tbl.num_rows == 0:
        return None
    df = tbl.select(["traceID", "spanID", "parentSpanID", "serviceName", "methodName",
                     "operationName", "startTime", "duration", "statusCode"]).to_pandas()
    df.columns = ["trace_id", "span_id", "parent_span_id", "service", "method", "operation",
                  "start_us", "duration_us", "status_code"]
    df = df[df["start_us"].notna()]
    aliases = config.SERVICE_ALIASES.get(system, {})
    if aliases:
        df["service"] = df["service"].replace(aliases)
    df["ts"] = _to_ts(df.pop("start_us").astype("int64"), "us")
    df["duration_us"] = pd.to_numeric(df["duration_us"], errors="coerce").round().astype("Int64")
    sc = pd.to_numeric(df["status_code"], errors="coerce").round().astype("Int64")
    df["status_code"] = sc.astype("Int32")
    df["is_error"] = (((sc >= 1) & (sc <= 16)) | (sc >= 400)).fillna(False).astype(bool)
    df = df.sort_values("ts", kind="stable").reset_index(drop=True)
    df["seq"] = np.arange(len(df), dtype="int64")
    return df


def _wide_csv(data: bytes) -> tuple[pd.DataFrame, list[str]]:
    """Read an RCAEval wide CSV (`time` + one column per series). Returns the frame indexed by
    UTC time and the series columns in raw header order (every `time` column excluded)."""
    tbl = _read_csv(data)
    names = tbl.column_names
    cols, seen = [], set()
    for n in names:
        if n != "time" and n not in seen:
            cols.append(n)
            seen.add(n)
    df = tbl.to_pandas()
    df = df.loc[:, ~df.columns.duplicated()]
    t = pd.to_numeric(df.pop("time"), errors="coerce")
    keep = t.notna().values
    df = df[keep]
    df.index = pd.DatetimeIndex(_to_ts(t[keep].astype("int64"), "s"), name="ts")
    return df[cols], cols


def _dense_long(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Every (bin, column) cell as a row, empty cells kept as NaN, ordered by (col_order, ts)."""
    order = {c: i for i, c in enumerate(cols)}
    long = df.melt(ignore_index=False, var_name="column_name", value_name="value").reset_index()
    long["col_order"] = long["column_name"].map(order).astype("int32")
    long["value"] = pd.to_numeric(long["value"], errors="coerce").astype("float64")
    return long.sort_values(["col_order", "ts"], kind="stable").reset_index(drop=True)


def _log_series(data: bytes) -> pd.DataFrame:
    df, cols = _wide_csv(data)
    long = _dense_long(df, cols)
    split = long["column_name"].str.rsplit("_", n=1, expand=True)
    long["service"], long["template_key"] = split[0], split[1]
    v = long.pop("value")
    if ((v.dropna() % 1) != 0).any():
        raise ValueError("logts.csv has non-integer counts")
    long["count"] = v.round().astype("Int64")
    long["source"] = config.SERIES_SOURCE
    long["seq"] = np.arange(len(long), dtype="int64")
    return long


def _trace_series(files: dict[str, bytes], system: str) -> pd.DataFrame:
    parts = []
    for series in sorted(files):
        df, cols = _wide_csv(files[series])
        parts.append(_dense_long(df, cols).assign(series=series))
    long = pd.concat(parts, ignore_index=True)
    split = long["column_name"].str.split("_", n=1, expand=True)
    long["service"], long["operation"] = split[0], split[1]
    aliases = config.SERVICE_ALIASES.get(system, {})
    if aliases:
        long["service"] = long["service"].replace(aliases)
    long["source"] = config.SERIES_SOURCE
    long = long.sort_values(["series", "col_order", "ts"], kind="stable").reset_index(drop=True)
    long["seq"] = np.arange(len(long), dtype="int64")
    return long


def _simple_columns(data: bytes) -> pd.DataFrame:
    header = next(csv.reader([data.split(b"\n", 1)[0].decode().rstrip("\r")]))
    cols, seen = [], set()
    for n in header:
        if n != "time" and n not in seen:
            cols.append(n)
            seen.add(n)
    split = [c.split("_", 1) for c in cols]
    return pd.DataFrame({"column_name": cols, "col_order": np.arange(len(cols), dtype="int32"),
                         "entity": [x[0] for x in split],
                         "metric": [x[1] if len(x) > 1 else None for x in split]})


def _mark_network_groups(metrics: pd.DataFrame | None, observed: set[str]) -> set[str]:
    """Set entity_type='network_group' for entities with only network metrics that never appear
    as a pod, a log source or a span service (configs/ingest.toml [entities]). seq is unchanged."""
    if metrics is None or not len(metrics):
        return set()
    svc = metrics[metrics["entity_type"] == "service"]
    net = svc["metric"].str.startswith(config.NETWORK_ONLY_PREFIX)
    only_net = net.groupby(svc["entity"]).all()
    groups = {e for e, ok in only_net.items() if ok and e not in observed}
    if groups:
        metrics.loc[metrics["entity"].isin(groups) & (metrics["entity_type"] == "service"),
                    "entity_type"] = "network_group"
    return groups


def _hosts(zf, ref: CaseRef, logs: pd.DataFrame | None) -> pd.DataFrame:
    frames = []
    for name in ("pod-node-1.csv", "pod-node-2.csv"):
        b = _read_bytes(zf, ref, name)
        if b:
            t = pd.read_csv(io.BytesIO(b))
            frames.append(pd.DataFrame({"pod": t["POD"], "node": t["NODE_NAME"], "source": "pod-node.csv"}))
    if not frames and logs is not None and logs["pod"].notna().any():
        t = logs.loc[logs["pod"].notna(), ["pod", "node"]].drop_duplicates()
        frames.append(t.assign(source="logs"))
    if not frames:
        return pd.DataFrame(columns=["service", "pod", "node", "source", "seq"])
    h = pd.concat(frames).dropna(subset=["pod"]).drop_duplicates(["pod", "node"])
    h["service"] = h["pod"].map(pod_to_service)
    h = h.sort_values(["service", "pod"]).reset_index(drop=True)
    h["seq"] = np.arange(len(h), dtype="int64")
    return h


def _call_graph(system: str, spans: pd.DataFrame | None, hosts: pd.DataFrame) -> pd.DataFrame:
    frames = []
    if spans is not None and len(spans):
        child = spans[["trace_id", "parent_span_id", "service", "duration_us", "is_error", "ts"]]
        parent = spans[["trace_id", "span_id", "service"]].rename(
            columns={"span_id": "parent_span_id", "service": "src"})
        j = child.merge(parent, on=["trace_id", "parent_span_id"], how="inner")
        j = j[j["src"] != j["service"]].rename(columns={"service": "dst"})
        if len(j):
            j["duration_us"] = j["duration_us"].astype("float64")
            e = j.groupby(["src", "dst"]).agg(
                n_calls=("ts", "size"), n_errors=("is_error", "sum"),
                p50_duration_us=("duration_us", "median"),
                first_seen=("ts", "min"), last_seen=("ts", "max")).reset_index()
            e["edge_type"], e["trust"] = "call", "derived"
            frames.append(e)
        # The entry service (e.g. TT ts-ui-dashboard) is often not traced. Attribute root
        # spans (no parent inside the trace) to it as 'entry_call' edges.
        entry = config.ENTRY_SERVICE[system]
        if entry not in set(spans["service"].unique()):
            known = spans[["trace_id", "span_id"]].rename(columns={"span_id": "parent_span_id"})
            known["_hit"] = True
            r = spans.merge(known, on=["trace_id", "parent_span_id"], how="left")
            roots = r[r["_hit"].isna()].copy()
            if len(roots):
                roots["duration_us"] = roots["duration_us"].astype("float64")
                e = roots.groupby("service").agg(
                    n_calls=("ts", "size"), n_errors=("is_error", "sum"),
                    p50_duration_us=("duration_us", "median"),
                    first_seen=("ts", "min"), last_seen=("ts", "max")).reset_index()
                e = e.rename(columns={"service": "dst"}).assign(src=entry, edge_type="entry_call",
                                                                 trust="derived")
                frames.append(e)
    if len(hosts):
        svc_nodes = hosts[["service", "node"]].drop_duplicates()
        pairs = svc_nodes.merge(svc_nodes, on="node")
        pairs = pairs[pairs["service_x"] < pairs["service_y"]]
        frames.append(pd.DataFrame({"src": pairs["service_x"], "dst": pairs["service_y"],
                                    "host": pairs["node"], "edge_type": "shared_host",
                                    "trust": "derived"}))
    if not frames:
        return pd.DataFrame(columns=["src", "dst", "edge_type", "seq"])
    g = pd.concat(frames, ignore_index=True)
    for c in ("n_calls", "n_errors"):
        if c in g:
            g[c] = g[c].astype("Int64")
    g = g.sort_values(["edge_type", "src", "dst"], kind="stable").reset_index(drop=True)
    g["seq"] = np.arange(len(g), dtype="int64")
    return g


def _rate_series(df: pd.DataFrame, key: str, mask: pd.Series | None, start, end) -> pd.DataFrame:
    """Counts per RATE_BIN_S bin per key, zero-filled over [start, end)."""
    bins = pd.date_range(start.floor(f"{config.RATE_BIN_S}s"), end, freq=f"{config.RATE_BIN_S}s")
    sub = df if mask is None else df[mask]
    keys = df[key].dropna().unique()
    if len(keys) == 0 or len(bins) == 0:
        return pd.DataFrame(columns=[key, "bin", "count"])
    b = sub["ts"].dt.floor(f"{config.RATE_BIN_S}s")
    counts = sub.groupby([sub[key], b]).size()
    idx = pd.MultiIndex.from_product([keys, bins], names=[key, "bin"])
    counts.index.names = [key, "bin"]
    return counts.reindex(idx, fill_value=0).rename("count").reset_index()


def _baselines(metrics, logs, spans, b_start, b_end, simple=None) -> pd.DataFrame:
    out = []
    if metrics is not None and len(metrics):
        w = metrics[(metrics["ts"] >= b_start) & (metrics["ts"] <= b_end)]
        s = _stats(w, ["entity", "metric"], "value").rename(columns={"metric": "signal"})
        out.append(s.assign(signal_type="metric"))
    if logs is not None and len(logs):
        w = logs[(logs["ts"] >= b_start) & (logs["ts"] <= b_end)]
        r = _rate_series(w, "service", None, b_start, b_end)
        if len(r):
            out.append(_stats(r, ["service"], "count").rename(columns={"service": "entity"})
                       .assign(signal_type="log_rate", signal="all"))
        r = _rate_series(w, "service", w["level"].isin(["ERROR", "FATAL", "CRITICAL", "SEVERE"]),
                         b_start, b_end)
        if len(r):
            out.append(_stats(r, ["service"], "count").rename(columns={"service": "entity"})
                       .assign(signal_type="log_error_rate", signal="all"))
    if spans is not None and len(spans):
        w = spans[(spans["ts"] >= b_start) & (spans["ts"] <= b_end)].copy()
        w["duration_us"] = w["duration_us"].astype("float64")
        out.append(_stats(w, ["service"], "duration_us").rename(columns={"service": "entity"})
                   .assign(signal_type="span_latency_us", signal="all"))
        r = _rate_series(w, "service", w["is_error"], b_start, b_end)
        if len(r):
            out.append(_stats(r, ["service"], "count").rename(columns={"service": "entity"})
                       .assign(signal_type="span_error_rate", signal="all"))
    parts = []
    if out:
        b = pd.concat(out, ignore_index=True)
        parts.append(b.sort_values(["signal_type", "entity", "signal"], kind="stable"))
    # Store v1.2.0: simple_metrics (K) baselines, same window. Appended AFTER the v1.1.0 rows so
    # every existing baselines evidence ID keeps its seq.
    if simple is not None and len(simple):
        w = simple[(simple["ts"] >= b_start) & (simple["ts"] <= b_end)]
        if len(w):
            k = _stats(w, ["entity", "metric"], "value").rename(columns={"metric": "signal"})
            parts.append(k.assign(signal_type="simple_metric").sort_values(["entity", "signal"], kind="stable"))
    if not parts:
        return pd.DataFrame()
    b = pd.concat(parts, ignore_index=True)
    b["window_start"], b["window_end"] = b_start, b_end
    b["n"] = b["n"].astype("int64")
    b["seq"] = np.arange(len(b), dtype="int64")
    return b


# ----------------------------------------------------------------------------- main
def ingest_case(ref: CaseRef, store: Path | None = None) -> dict:
    store = Path(store or config.STORE_DIR)
    t0 = time.perf_counter()
    timings: dict[str, float] = {}

    def lap(name, t):
        timings[name] = round(time.perf_counter() - t, 3)
        return time.perf_counter()

    t = time.perf_counter()
    with zipfile.ZipFile(ref.zip_path) as zf:
        inject = int(_read_bytes(zf, ref, "inject_time.txt").decode().strip())
        alert_ts = pd.Timestamp(inject, unit="s", tz=UTC)

        metrics = _ingest_metrics(_read_bytes(zf, ref, "metrics.csv")) if ref.has("metrics.csv") else None
        t = lap("metrics", t)
        simple = simple_cols = None
        if ref.has("simple_metrics.csv"):
            raw_simple = _read_bytes(zf, ref, "simple_metrics.csv")
            simple_cols = _simple_columns(raw_simple)
            simple = _metrics_long(raw_simple)
            simple = simple.sort_values(["entity", "metric", "ts"], kind="stable").reset_index(drop=True)
            simple["seq"] = np.arange(len(simple), dtype="int64")
        t = lap("simple_metrics", t)
        logs = _ingest_logs(_read_bytes(zf, ref, "logs.csv")) if ref.has("logs.csv") else None
        t = lap("logs", t)
        spans = _ingest_spans(_read_bytes(zf, ref, "traces.csv"), ref.system) if ref.has("traces.csv") else None
        t = lap("spans", t)
        hosts = _hosts(zf, ref, logs)
        log_series = (_log_series(_read_bytes(zf, ref, config.LOG_SERIES_FILE))
                      if ref.has(config.LOG_SERIES_FILE) else None)
        tfiles = {k: _read_bytes(zf, ref, f) for k, f in config.TRACE_SERIES_FILES.items() if ref.has(f)}
        if tfiles and len(tfiles) != len(config.TRACE_SERIES_FILES):
            raise ValueError(f"{ref.case_id}: only some trace-series files present: {sorted(tfiles)}")
        trace_series = _trace_series(tfiles, ref.system) if tfiles else None
        t = lap("series", t)

    graph = _call_graph(ref.system, spans, hosts)
    t = lap("hosts+call_graph", t)

    starts = [x["ts"].min() for x in (metrics, logs, spans) if x is not None and len(x)]
    ends = [x["ts"].max() for x in (metrics, logs, spans) if x is not None and len(x)]
    data_start, data_end = min(starts), max(ends)
    b_start, b_end = data_start, alert_ts - pd.Timedelta(seconds=config.BASELINE_GUARD_S)
    baselines = _baselines(metrics, logs, spans, b_start, b_end, simple)
    t = lap("baselines", t)

    observed = set(hosts["service"].dropna()) if len(hosts) else set()
    if logs is not None:
        observed |= set(logs["service"].dropna().unique())
    if spans is not None:
        observed |= set(spans["service"].dropna().unique())
    _mark_network_groups(metrics, observed)

    services = set()
    if metrics is not None:
        services |= set(metrics.loc[metrics["entity_type"] == "service", "entity"].unique())
    if logs is not None:
        services |= set(logs["service"].dropna().unique())
    if spans is not None:
        services |= set(spans["service"].dropna().unique())
    symptom = config.ENTRY_SERVICE[ref.system]

    cases = pd.DataFrame([{
        "dataset": ref.dataset, "system": ref.system,
        "data_start": data_start, "data_end": data_end, "alert_ts": alert_ts,
        "symptom_service": symptom, "baseline_start": b_start, "baseline_end": b_end,
        "has_metrics": metrics is not None, "has_logs": logs is not None,
        "has_traces": spans is not None,
        "has_log_series": log_series is not None, "has_trace_series": trace_series is not None,
        "services": sorted(services),
        "schema_version": config.SCHEMA_VERSION,
    }])
    alerts = pd.DataFrame([{"seq": 0, "alert_ts": alert_ts, "symptom_service": symptom,
                            "source": "inject_time+entry_service"}])

    sizes, rows = {}, {}
    # `cases` is written LAST: a case counts as ingested only once every table is in place.
    for name, df in [("alerts", alerts), ("metrics", metrics),
                     ("simple_metrics", simple), ("simple_metrics_columns", simple_cols),
                     ("log_template_counts", log_series), ("trace_op_series", trace_series),
                     ("logs", logs), ("spans", spans),
                     ("hosts", hosts), ("call_graph", graph), ("baselines", baselines),
                     ("cases", cases)]:
        if df is None or (len(df) == 0 and name not in ("cases",)):
            rows[name] = 0
            stale = store / name / f"case_id={ref.case_id}"
            if stale.exists():
                shutil.rmtree(stale)
            continue
        rows[name] = len(df)
        sizes[name] = _write(store, name, ref.case_id, df.copy())
    lap("write", t)

    manifest = {
        "case_id": ref.case_id, "dataset": ref.dataset, "system": ref.system,
        "seconds_total": round(time.perf_counter() - t0, 3), "seconds_by_step": timings,
        "rows": rows, "bytes": sizes, "raw_bytes": None,
        "schema_version": config.SCHEMA_VERSION,
        "ingested_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with zipfile.ZipFile(ref.zip_path) as zf:
        manifest["raw_bytes"] = sum(zf.getinfo(ref.prefix + f).file_size for f in ref.files)
    log = store / "_manifest" / "ingest_log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as fh:
        fh.write(json.dumps(manifest) + "\n")
    return manifest
