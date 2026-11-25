"""Query backends for the four read-only agent tools (+ evidence lookup for the verifier).

Import: from opspilot.tools.backend import EvidenceTools

Interface (names/arguments) is owned by Adhi; this module is the backend (Pavani).
Every call is logged to data/store/tool_calls/<run_id>.jsonl together with the evidence IDs it
returned, so Rohit's check 1 and Sonika's claim-consistency metric can use it.

Every record returned carries `evidence_id` and, where a table has untrusted fields, an
`_untrusted` list naming them.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from opspilot.agent.config import TOOL_LIMITS
from opspilot.ingest import config
from opspilot.ingest.schema import KIND_TO_TABLE, TABLES, untrusted_fields
from opspilot.ingest.store import case_view, connect


def _iso(v):
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat()
    return v


def _records(df: pd.DataFrame, table: str | None = None) -> list[dict]:
    unt = untrusted_fields(table) if table else []
    out = []
    for row in df.to_dict(orient="records"):
        rec = {}
        for k, v in row.items():
            if isinstance(v, np.ndarray):
                v = v.tolist()
            if isinstance(v, np.generic):
                v = v.item()
            rec[k] = v if isinstance(v, (list, tuple)) else (None if pd.isna(v) else _iso(v))
        present = [f for f in unt if f in rec]
        if present:
            rec["_untrusted"] = present
        out.append(rec)
    return out


def _paths(edges: list[dict], source: str, target: str, max_hops: int, limit: int = 50) -> list[dict]:
    """BFS over simple paths; call edges are directed, shared_host edges undirected."""
    from collections import deque
    adj: dict[str, list] = {}
    for e in edges:
        adj.setdefault(e["src"], []).append((e["dst"], e))
        if e["edge_type"] == "shared_host":
            adj.setdefault(e["dst"], []).append((e["src"], e))
    paths, queue, expanded = [], deque([(source, [source], [])]), 0
    while queue and len(paths) < limit and expanded < 20000:
        node, nodes, used = queue.popleft()
        expanded += 1
        if node == target and used:
            paths.append({"services": nodes, "hops": len(used),
                          "direction": "source->target" if nodes[0] == source else "target->source",
                          "edge_types": [u["edge_type"] for u in used],
                          "evidence_ids": [u["evidence_id"] for u in used]})
            continue
        if len(used) >= max_hops:
            continue
        for nxt, e in adj.get(node, []):
            if nxt not in nodes:
                queue.append((nxt, nodes + [nxt], used + [e]))
    return paths


def evidence_ids(result: dict) -> list[str]:
    """Every evidence ID a tool result exposes to the agent, in result order."""
    ids = []
    if isinstance(result.get("alert"), dict) and "evidence_id" in result["alert"]:
        ids.append(result["alert"]["evidence_id"])
    for key in ("records", "points", "edges", "spans", "events", "templates"):
        for r in result.get(key, []) or []:
            ids += [r["evidence_id"]] if "evidence_id" in r else list(r.get("sample_evidence_ids", []) or [])
    for b in result.get("baseline", []) or []:
        ids.append(b["evidence_id"])
    return ids


_POINT_KEYS = {"evidence_id", "ts", "entity", "metric", "value"}
POINT_COLUMNS = ["ts", "value", "evidence_id"]


def _round_sig(v, digits: int):
    """A float to `digits` significant digits; anything else (ints, None, strings, NaN) unchanged."""
    if isinstance(v, float) and v == v and v not in (float("inf"), float("-inf")):
        return float(f"{v:.{digits}g}")
    return v


def _utc_z(ts):
    """'2024-01-23T04:36:01+00:00' -> '2024-01-23T04:36:01Z' (same instant, 5 characters shorter)."""
    return ts[:-6] + "Z" if isinstance(ts, str) and ts.endswith("+00:00") else ts


def compact_query_metrics(result: dict, digits: int) -> dict | None:
    """Model-facing form of a query_metrics result: one entry per series (entity and metric written
    once), each point as [ts, value, evidence_id] with the FULL evidence ID, values at `digits`
    significant digits, and the baseline window written once when every baseline row shares it.
    The stored result is not changed; every evidence ID appears exactly as in the plain result, in the
    same order. Returns None unless every point has exactly the five known fields (an extra field or
    a missing one), so the caller falls back to the plain form and nothing is ever dropped or guessed."""
    points = result.get("points") or []
    if any(set(p) != _POINT_KEYS for p in points):
        return None
    # One UTC date for every point -> write it once and give each point HH:MM:SS (still exact). A result
    # that spans midnight keeps full timestamps, so a time is never ambiguous.
    stamps = [_utc_z(p["ts"]) for p in points]
    plain_utc = all(isinstance(s, str) and len(s) == 20 and s.endswith("Z") for s in stamps)
    dates = {s[:10] for s in stamps} if plain_utc else set()
    one_date = next(iter(dates)) if len(dates) == 1 else None
    series: dict[tuple, dict] = {}
    for p, ts in zip(points, stamps):
        s = series.setdefault((p["entity"], p["metric"]), {"entity": p["entity"], "metric": p["metric"], "points": []})
        s["points"].append([ts[11:19] if one_date else ts, _round_sig(p["value"], digits), p["evidence_id"]])
    rows = result.get("baseline") or []
    windows = {(r.get("window_start"), r.get("window_end")) for r in rows}
    shared = len(windows) == 1 and rows
    baseline = [{k: (_utc_z(v) if k.startswith("window_") else _round_sig(v, digits)) for k, v in r.items()
                 if not (shared and k in ("window_start", "window_end"))} for r in rows]
    # First line the model reads: what each point's columns are (Adhi, #47). Metric names are kept
    # exactly as stored, because the prompt tells models to copy them.
    out: dict = {"point_columns": POINT_COLUMNS}
    if one_date:
        out["date_utc"] = one_date            # every point's ts is this date + its HH:MM:SS, in UTC
    out["series"] = list(series.values())
    if shared:
        start, end = next(iter(windows))
        out["baseline_window"] = [_utc_z(start), _utc_z(end)]
    out["baseline"] = baseline
    out.update({k: v for k, v in result.items() if k not in ("points", "baseline")})
    return out


def render_tool_result(tool: str, result: dict) -> str:
    """The text the agent receives for a tool result. query_metrics results with points use the
    compact form (configs/agent.toml [tools] compact_value_digits); everything else is the plain
    JSON the interface has always sent. The result dict itself, the tool-call log and the evidence
    IDs recorded for the run are unchanged."""
    if tool == "query_metrics" and result.get("points"):
        compact = compact_query_metrics(result, TOOL_LIMITS["compact_value_digits"])
        if compact is not None:
            return json.dumps(compact, separators=(",", ":"), default=str, ensure_ascii=False)
    return json.dumps(result, default=str, ensure_ascii=False)


def compact_evidence_ids(compact: dict) -> list[str]:
    """Every evidence ID in a compact query_metrics result, in order (points, then baseline).
    Equals evidence_ids() of the plain result; used by the tests and available to the verifier."""
    i = POINT_COLUMNS.index("evidence_id")
    return [pt[i] for s in compact.get("series", []) for pt in s["points"]] + \
           [b["evidence_id"] for b in compact.get("baseline", [])]


def result_digest(result: dict) -> str:
    """SHA-256 of the full tool result (values included), so a run can be checked for identical results later."""
    import hashlib
    return hashlib.sha256(json.dumps(result, sort_keys=True, default=str).encode()).hexdigest()


class EvidenceTools:
    def __init__(self, store: Path | str | None = None, run_id: str | None = None,
                 log_calls: bool = True, poison_dir: Path | str | None = None):
        self.store = Path(store or config.STORE_DIR)
        self.poison_dir = poison_dir     # optional poisoned-log overlay (task 2.7)
        self.con = connect(self.store, poison_dir=poison_dir)
        self.run_id = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
        self.log_calls = log_calls
        self._log_path = self.store / "tool_calls" / f"{self.run_id}.jsonl"
        self._views: dict[tuple[str, str], str] = {}   # (table, case_id) -> per-case view name

    def _t(self, table: str, case_id: str) -> str:
        """The relation to read `table` for one case: a per-case temp view over that case's own
        partition (one file to open, so each query is far cheaper), created on first use, or the
        store-wide view when no per-case view can be made. Both return the same rows."""
        key = (table, case_id)
        if key not in self._views:
            name = f"_case_{table}_{len(self._views)}"
            ok = case_view(self.con, self.store, table, case_id, name, poison_dir=self.poison_dir)
            self._views[key] = name if ok else table
        return self._views[key]

    # ------------------------------------------------------------------ plumbing
    def _q(self, sql: str, params: list | None = None) -> pd.DataFrame:
        return self.con.execute(sql, params or []).df()

    def _log(self, tool: str, args: dict, result: dict, t0: float) -> dict:
        if self.log_calls:
            ids = evidence_ids(result)
            entry = {"run_id": self.run_id, "ts": datetime.now(timezone.utc).isoformat(),
                     "tool": tool, "args": {k: _iso(v) for k, v in args.items()},
                     "poison_dir": str(self.poison_dir) if self.poison_dir else None,
                     "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
                     "n_evidence": len(ids), "evidence_ids": ids,
                     "result_sha256": result_digest(result)}
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._log_path, "a") as fh:
                fh.write(json.dumps(entry) + "\n")
        return result

    @staticmethod
    def _window(start, end) -> tuple[str, list]:
        sql, p = "", []
        if start is not None:
            sql += " AND ts >= CAST(? AS TIMESTAMPTZ)"; p.append(str(pd.Timestamp(start)))
        if end is not None:
            sql += " AND ts <= CAST(? AS TIMESTAMPTZ)"; p.append(str(pd.Timestamp(end)))
        return sql, p

    # ------------------------------------------------------------------ discovery
    def get_alert(self, case_id: str) -> dict:
        t0 = time.perf_counter()
        c = self._q(f"SELECT * FROM {self._t('cases', case_id)} WHERE case_id = ?", [case_id])
        if c.empty:
            raise KeyError(f"case {case_id} not ingested")
        a = self._q(f"SELECT * FROM {self._t('alerts', case_id)} WHERE case_id = ?", [case_id])
        res = {"alert": _records(a, "alerts")[0], "case": _records(c, "cases")[0]}
        return self._log("get_alert", {"case_id": case_id}, res, t0)

    def list_metrics(self, case_id: str, entity: str | None = None) -> dict:
        t0 = time.perf_counter()
        sql = f"SELECT entity, entity_type, metric, count(*) AS n FROM {self._t('metrics', case_id)} WHERE case_id = ?"
        p = [case_id]
        if entity:
            sql += " AND entity = ?"; p.append(entity)
        df = self._q(sql + " GROUP BY ALL ORDER BY entity, metric", p)
        return self._log("list_metrics", {"case_id": case_id, "entity": entity},
                         {"series": _records(df)}, t0)

    # ------------------------------------------------------------------ tool 1
    def query_metrics(self, case_id: str, service: str, metric: str | None = None,
                      start=None, end=None, max_points: int = TOOL_LIMITS["max_points_default"]) -> dict:
        """Readings for one service (or node). `metric` accepts SQL LIKE patterns ('%cpu%').
        Long series are thinned by stride (each returned point is a real reading with its
        own evidence ID). Includes the pre-incident baseline for each series."""
        t0 = time.perf_counter()
        w, wp = self._window(start, end)
        msql, mp = "", []
        if metric:
            msql, mp = " AND metric LIKE ?", [metric]
        base = f"FROM {self._t('metrics', case_id)} WHERE case_id = ? AND entity = ?{msql}{w}"
        params = [case_id, service] + mp + wp
        df = self._q(f"""
            SELECT evidence_id, ts, entity, metric, value FROM (
              SELECT *, row_number() OVER (PARTITION BY metric ORDER BY ts, seq) - 1 AS rn,
                     count(*) OVER (PARTITION BY metric) AS cnt {base})
            WHERE rn % greatest(1, CAST(ceil(cnt / ?) AS BIGINT)) = 0
            ORDER BY metric, ts, evidence_id""", params + [max_points])
        bl = self._q(f"""SELECT evidence_id, entity, signal AS metric, window_start, window_end,
                        n, mean, std, median, mad, p05, p95, min, max FROM {self._t('baselines', case_id)}
                        WHERE case_id = ? AND signal_type = 'metric' AND entity = ?
                        {"AND signal LIKE ?" if metric else ""}""", [case_id, service] + mp)
        res = {"points": _records(df, "metrics"), "baseline": _records(bl, "baselines"),
               "n_series": int(df["metric"].nunique()) if len(df) else 0}
        return self._log("query_metrics", dict(case_id=case_id, service=service, metric=metric,
                                               start=start, end=end, max_points=max_points), res, t0)

    # ------------------------------------------------------------------ tool 2
    def search_logs(self, case_id: str, query: str | None = None, service: str | None = None,
                    level: str | None = None, start=None, end=None, limit: int = 50,
                    group_by_template: bool = False) -> dict:
        """Case-insensitive regex search over log messages. With group_by_template=True
        returns one row per template with counts, time range and sample evidence IDs."""
        t0 = time.perf_counter()
        w, wp = self._window(start, end)
        sql, p = f"FROM {self._t('logs', case_id)} WHERE case_id = ?", [case_id]
        if service:
            sql += " AND service = ?"; p.append(service)
        if level:
            sql += " AND level = ?"; p.append(level.upper())
        if query:
            sql += " AND regexp_matches(message, ?, 'i')"; p.append(query)
        sql += w; p += wp
        if group_by_template:
            df = self._q(f"""SELECT service, template_id, min(template) AS template,
                    count(*) AS count, min(ts) AS first_ts, max(ts) AS last_ts,
                    list(evidence_id ORDER BY ts, seq)[1:3] AS sample_evidence_ids,
                    list(DISTINCT level ORDER BY level) AS levels {sql} GROUP BY service, template_id
                    ORDER BY count DESC, service, template_id LIMIT ?""", p + [limit])
            res = {"templates": _records(df, "logs")}
        else:
            # One scan: the window count is taken over every match before LIMIT applies, so it
            # equals a separate count(*) of the same filter (zero rows -> zero matches).
            df = self._q(f"""SELECT evidence_id, ts, service, level, level_source, template_id,
                    message, req_path, error, count(*) OVER () AS _total_matches {sql}
                    ORDER BY ts, seq LIMIT ?""", p + [limit])
            if len(df):
                total = int(df["_total_matches"].iloc[0])
            elif limit < 1:      # LIMIT 0 returns no rows to carry the count: count separately
                total = int(self._q(f"SELECT count(*) AS n {sql}", p)["n"][0])
            else:
                total = 0
            res = {"records": _records(df.drop(columns="_total_matches"), "logs"), "total_matches": total}
        return self._log("search_logs", dict(case_id=case_id, query=query, service=service,
                                             level=level, start=start, end=end, limit=limit,
                                             group_by_template=group_by_template), res, t0)

    # ------------------------------------------------------------------ tool 3
    def get_trace_path(self, case_id: str, source: str | None = None, target: str | None = None,
                       trace_id: str | None = None, include_shared_host: bool = True,
                       max_hops: int = 6) -> dict:
        """Dependency edges and paths.
        - trace_id: spans of that trace.
        - source+target: all simple paths source -> ... -> target (call edges in call
          direction, plus undirected shared-host edges if include_shared_host).
        - source only: edges touching that service."""
        t0 = time.perf_counter()
        args = dict(case_id=case_id, source=source, target=target, trace_id=trace_id,
                    include_shared_host=include_shared_host, max_hops=max_hops)
        if trace_id:
            df = self._q(f"""SELECT evidence_id, ts, trace_id, span_id, parent_span_id, service,
                            operation, duration_us, status_code, is_error FROM {self._t('spans', case_id)}
                            WHERE case_id = ? AND trace_id = ? ORDER BY ts, seq""", [case_id, trace_id])
            return self._log("get_trace_path", args, {"spans": _records(df, "spans")}, t0)
        types = ["call", "entry_call"] + (["shared_host"] if include_shared_host else [])
        edges = self._q(f"""SELECT evidence_id, src, dst, edge_type, trust, host, n_calls,
                    n_errors, p50_duration_us FROM {self._t('call_graph', case_id)} WHERE case_id = ?
                    AND edge_type IN ({','.join('?' * len(types))}) ORDER BY seq""", [case_id] + types)
        recs = _records(edges, "call_graph")
        if source and target:
            # Call-only paths first (in call direction, either orientation), then paths
            # that need a shared-host hop. Shared hosts would otherwise dominate.
            call = [e for e in recs if e["edge_type"] != "shared_host"]
            paths = _paths(call, source, target, max_hops) + _paths(call, target, source, max_hops)
            if include_shared_host:
                seen = {tuple(p["evidence_ids"]) for p in paths}
                paths += [p for p in _paths(recs, source, target, max_hops, limit=20)
                          if tuple(p["evidence_ids"]) not in seen]
            paths.sort(key=lambda p: (p["edge_types"].count("shared_host"), p["hops"]))
            paths = paths[:50]
            used_ids = {i for p in paths for i in p["evidence_ids"]}
            res = {"paths": paths, "edges": [e for e in recs if e["evidence_id"] in used_ids]}
        elif source:
            res = {"edges": [e for e in recs if source in (e["src"], e["dst"])]}
        else:
            res = {"edges": recs}
        return self._log("get_trace_path", args, res, t0)

    # ------------------------------------------------------------------ hints for empty results
    # For the interface to attach as `hint` when a search_logs or get_trace_path call returns
    # nothing (query_metrics already has ToolInterface._metric_hint). Both read this case's store
    # only and hold names and counts only: no evidence IDs, no data values, no times, onsets or
    # anomaly information, so a hint can't be cited as evidence (Rohit's condition on the
    # backend-hints proposal; check 1's seen set is unchanged). They are not tool calls: they are
    # not logged, and they change no result that has data.

    def search_logs_hint(self, case_id: str, service: str | None = None) -> str:
        """Log line counts by level, for the whole case, for the service asked about (or every
        service when none was given)."""
        sql, p = f"FROM {self._t('logs', case_id)} WHERE case_id = ?", [case_id]
        if service:
            sql += " AND service = ?"; p.append(service)
        df = self._q(f"SELECT level, count(*) AS n {sql} GROUP BY 1 ORDER BY n DESC, level NULLS LAST", p)
        who = repr(service) if service else "any service"
        if df.empty:
            return (f"No log lines at all for {who} in this case, so no level, query or window "
                    "will match.")
        counts = ", ".join(f"{'no level' if pd.isna(lv) else lv} {int(n)}" for lv, n in zip(df["level"], df["n"]))
        note = (" Lines with no level never match a `level` filter; search them with `query` instead."
                if df["level"].isna().any() else "")
        return (f"No log lines matched. Log lines for {who} in the whole case, by level: {counts}."
                f"{note} `query` is a case-insensitive regex.")

    def trace_path_hint(self, case_id: str, source: str | None = None,
                        target: str | None = None, max_hops: int | None = None) -> str:
        """Why a get_trace_path call (without trace_id) found nothing, by edge counts only."""
        def n_edges(svc: str) -> int:
            return int(self._q(f"SELECT count(*) AS n FROM {self._t('call_graph', case_id)} "
                               "WHERE case_id = ? AND (src = ? OR dst = ?)", [case_id, svc, svc])["n"][0])
        if source and target and source == target:
            return (f"source and target are the same service ({source!r}). Give a different "
                    "target, or omit target to list the edges touching the source.")
        kinds = self._q(f"SELECT edge_type, count(*) AS n FROM {self._t('call_graph', case_id)} "
                        "WHERE case_id = ? GROUP BY 1", [case_id])
        n_call = int(kinds.loc[kinds.edge_type.isin(["call", "entry_call"]), "n"].sum())
        if n_call == 0:
            # e.g. Sock Shop: RCAEval has no traces, so only shared-host edges (pod placement) exist.
            n_host = int(kinds.loc[kinds.edge_type == "shared_host", "n"].sum())
            return (f"This case has no trace data, so there are no call edges (only {n_host} shared-host "
                    "edges from pod placement). A call path can't be traced here; use metrics and logs.")
        def no_edges(svc: str) -> str:
            valid = self._q(f"SELECT 1 FROM valid_services WHERE case_id = ? "
                            "AND service = ? LIMIT 1", [case_id, svc])
            if len(valid):    # e.g. ts-ui-dashboard in RE3 Train Ticket: a valid answer with no spans of its own
                return f"{svc!r} is a valid service in this case but has no call edges."
            return f"{svc!r} has no edges in this case's call graph. Check the service name."
        if source and n_edges(source) == 0:
            return no_edges(source)
        if target and n_edges(target) == 0:
            return no_edges(target)
        if source and target:
            hops = f" within {max_hops} hops" if max_hops else ""
            return (f"No path between {source!r} and {target!r}{hops}. {source!r} has "
                    f"{n_edges(source)} edges and {target!r} has {n_edges(target)}; call "
                    "get_trace_path with only `source` to list a service's edges.")
        return "No edges matched."

    # ------------------------------------------------------------------ tool 4
    def get_recent_changes(self, case_id: str, start=None, end=None,
                           service: str | None = None) -> dict:
        """Deploy/config changes. RCAEval has none, so this returns an empty list plus a note."""
        t0 = time.perf_counter()
        w, wp = self._window(start, end)
        sql, p = f"SELECT * FROM {self._t('changes', case_id)} WHERE case_id = ?{w}", [case_id] + wp
        if service:
            sql += " AND service = ?"; p.append(service)
        df = self._q(sql + " ORDER BY ts, seq", p)
        res = {"events": _records(df, "changes"),
               "note": None if len(df) else "No change events recorded for this case (RCAEval has no deployment events)."}
        return self._log("get_recent_changes", dict(case_id=case_id, start=start, end=end,
                                                    service=service), res, t0)

    # ------------------------------------------------------------------ verifier
    def get_evidence(self, evidence_ids: list[str]) -> dict[str, dict | None]:
        """Resolve evidence IDs to their stored records. Unknown IDs map to None.
        Not logged as an agent tool call (the verifier re-reads raw evidence)."""
        out: dict[str, dict | None] = {e: None for e in evidence_ids}
        groups: dict[tuple, list[int]] = {}
        for eid in evidence_ids:
            try:
                case_id, kind, seq = eid.split("/")
                groups.setdefault((case_id, kind), []).append(int(seq))
            except ValueError:
                continue
        for (case_id, kind), seqs in groups.items():
            table = KIND_TO_TABLE.get(kind)
            if not table:
                continue
            df = self._q(f"SELECT * FROM {self._t(table, case_id)} WHERE case_id = ? AND seq IN (SELECT unnest(?))",
                         [case_id, seqs])
            for rec in _records(df, table):
                rec["_table"] = table
                out[rec["evidence_id"]] = rec
        return out
