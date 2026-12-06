"""Data for the demo's incident workspace (demo-only extension, outside the study's scope).

Everything here reads the evidence store through the same read-only tools the agent uses (EvidenceTools), for dev cases
outside the reserved groups only (the same refusal as POST /v1/verify), and masks every `_untrusted` field. No model is
called and nothing is written.

- cases():       the dev cases that are ingested in this store (the queue);
- incident():    one case's alert, window, services, call graph and top log templates;
- service():     one service's fault-signature metrics (series + baseline band), its log templates and its edges;
- tool():        one call of a read-only agent tool, with capped output, for the tool console;
- build():       a diagnosis (schema 1.0.0) assembled by fixed rules from stored evidence for a chosen service and fault
                 type. A demo helper only: not an LLM agent, not part of the study, never evaluated.
"""
from __future__ import annotations

import time

from .service import REFUSED_CASE, Verifier, VerifyError, mask_untrusted, utc

# The demo's own choice of one stored metric per fault type, named after the fault-signature library's signals
# (configs/fault_signatures.toml: cpu, mem, diskio, socket, latency-90, error). Display and the builder only;
# check 5 uses the library itself, unchanged.
SIGNATURE_METRICS = {
    "cpu": "container-cpu-usage-seconds-total",
    "mem": "container-memory-working-set-bytes",
    "disk": "container-fs-writes-bytes-total",
    "socket": "container-sockets",
    "delay": "istio-latency-90",
    "loss": "istio-error-total",
}
TOOLS = ("get_alert", "list_metrics", "query_metrics", "search_logs", "get_trace_path", "get_recent_changes")
MAX_POINTS = 160          # per series in the workspace's small charts
MAX_ROWS = 40             # log rows, templates and edges returned to the page


def _guard(verifier: Verifier, case_id):
    """The verify endpoint's refusal for any case outside the dev split or in a reserved group, then the tools."""
    if not isinstance(case_id, str) or not case_id:
        raise VerifyError(422, "case_id must be a non-empty string")
    state = verifier._get_state()
    if case_id not in verifier._dev() or case_id in state.reserved:
        raise VerifyError(403, REFUSED_CASE)
    tools = state.ctx.tools
    try:
        doc = tools.get_alert(case_id)
    except KeyError as e:
        raise VerifyError(404, f"case {case_id!r} is not in the evidence store") from e
    return tools, doc


def _mask(obj):
    """Mask `_untrusted` fields in every record of a tool result (lists of dicts, nested one level)."""
    if isinstance(obj, list):
        return [_mask(x) for x in obj]
    if isinstance(obj, dict):
        if "_untrusted" in obj:
            out = mask_untrusted(obj)
            out.pop("table", None)
            return out
        return {k: _mask(v) for k, v in obj.items()}
    return obj


def cases(verifier: Verifier) -> dict:
    state = verifier._get_state()
    tools = state.ctx.tools
    dev = verifier._dev()
    allowed = sorted(c for c in dev if c not in state.reserved)
    df = tools._q("SELECT case_id, dataset, system, alert_ts, symptom_service, has_metrics, has_logs, has_traces, "
                  "len(services) AS n_services FROM cases ORDER BY case_id")
    rows = [r for r in df.to_dict(orient="records") if r["case_id"] in set(allowed)]
    for r in rows:
        r["alert_ts"] = utc(r["alert_ts"].isoformat())
        r["n_services"] = int(r["n_services"] or 0)
        for k in ("has_metrics", "has_logs", "has_traces"):
            r[k] = bool(r[k])
    return {"cases": rows, "dev_cases": len(allowed), "ingested_here": len(rows)}


def incident(verifier: Verifier, case_id) -> dict:
    with verifier._lock:
        tools, doc = _guard(verifier, case_id)
        alert, case = doc["alert"], doc["case"]
        edges = [e for e in tools.get_trace_path(case_id, include_shared_host=False)["edges"]]
        tpl = tools.search_logs(case_id, group_by_template=True, limit=MAX_ROWS)["templates"]
        n_logs = int(tools._q(f"SELECT count(*) AS n FROM {tools._t('logs', case_id)} WHERE case_id = ?",
                              [case_id])["n"][0]) if case.get("has_logs") else 0
    return {
        "case": {"id": case_id, "dataset": case.get("dataset"), "system": case.get("system"),
                 "start": utc(case.get("data_start")), "end": utc(case.get("data_end")),
                 "baseline_start": utc(case.get("baseline_start")), "baseline_end": utc(case.get("baseline_end")),
                 "services": case.get("services") or [], "has_metrics": case.get("has_metrics"),
                 "has_logs": case.get("has_logs"), "has_traces": case.get("has_traces")},
        "alert": {"service": alert.get("symptom_service"), "ts": utc(alert.get("alert_ts")),
                  "evidence_id": alert.get("evidence_id")},
        "edges": [{k: e.get(k) for k in ("evidence_id", "src", "dst", "edge_type", "n_calls", "n_errors",
                                         "p50_duration_us")} for e in edges],
        "log_templates": _mask(tpl), "n_logs": n_logs,
        "fault_types": list(SIGNATURE_METRICS),
    }


def service(verifier: Verifier, case_id, name) -> dict:
    with verifier._lock:
        tools, doc = _guard(verifier, case_id)
        if name not in (doc["case"].get("services") or []):
            raise VerifyError(404, f"service {name!r} is not in case {case_id!r}")
        series = {}
        for fault, metric in SIGNATURE_METRICS.items():
            q = tools.query_metrics(case_id, name, metric=metric, max_points=MAX_POINTS)
            pts = [{"ts": utc(p["ts"]), "v": p["value"], "id": p["evidence_id"]} for p in q["points"]]
            base = q["baseline"][0] if q["baseline"] else None
            if pts:
                series[fault] = {"metric": metric, "points": pts,
                                 "band": {"p05": base["p05"], "p95": base["p95"], "median": base.get("median"),
                                          "id": base["evidence_id"]} if base else None}
        tpl = tools.search_logs(case_id, service=name, group_by_template=True, limit=MAX_ROWS)["templates"]
        edges = tools.get_trace_path(case_id, source=name, include_shared_host=False)["edges"]
        n_metrics = len(tools.list_metrics(case_id, entity=name)["series"])
    return {"service": name, "series": series, "log_templates": _mask(tpl), "n_metrics": n_metrics,
            "edges": [{k: e.get(k) for k in ("evidence_id", "src", "dst", "edge_type", "n_calls", "n_errors")}
                      for e in edges[:MAX_ROWS]]}


def _cap(result: dict) -> dict:
    """Shorten long lists for the page, saying how many rows were left out."""
    out = {}
    for k, v in result.items():
        if isinstance(v, list) and len(v) > MAX_ROWS:
            out[k] = v[:MAX_ROWS]
            out[f"{k}_omitted"] = len(v) - MAX_ROWS
        else:
            out[k] = v
    return out


def tool(verifier: Verifier, req: dict) -> dict:
    name, args = req.get("tool"), dict(req.get("args") or {})
    if name not in TOOLS:
        raise VerifyError(422, f"tool must be one of {', '.join(TOOLS)}")
    case_id = args.get("case_id")
    allowed = {"get_alert": {"case_id"}, "list_metrics": {"case_id", "entity"},
               "query_metrics": {"case_id", "service", "metric", "start", "end", "max_points"},
               "search_logs": {"case_id", "query", "service", "level", "start", "end", "limit", "group_by_template"},
               "get_trace_path": {"case_id", "source", "target", "max_hops"},
               "get_recent_changes": {"case_id", "start", "end", "service"}}[name]
    extra = sorted(set(args) - allowed)
    if extra:
        raise VerifyError(422, f"unknown argument(s) for {name}: {', '.join(extra)}")
    if name == "query_metrics":
        args["max_points"] = min(int(args.get("max_points") or 60), MAX_POINTS)
    if name == "search_logs":
        args["limit"] = min(int(args.get("limit") or 20), MAX_ROWS)
    with verifier._lock:
        tools, _ = _guard(verifier, case_id)
        t0 = time.perf_counter()
        try:
            res = getattr(tools, name)(**args)
        except (TypeError, ValueError) as e:
            raise VerifyError(422, f"{name}: {e}") from e
        ms = (time.perf_counter() - t0) * 1000
    from opspilot.tools.backend import evidence_ids, result_digest
    ids = evidence_ids(res)
    return {"tool": name, "args": args, "latency_ms": round(ms, 1), "n_evidence": len(ids),
            "result_sha256": result_digest(res), "result": _cap(_mask(res))}


def _fmt(v: float) -> str:
    return f"{v:.3g}"


def build(verifier: Verifier, req: dict) -> dict:
    """A schema-1.0.0 diagnosis blaming `service` for `fault_type`, with evidence chosen by fixed rules:
    c1 anomaly and c2 fault_signature on the fault type's metric (the baseline row, the first reading after the alert
    above the baseline p95 or else the peak reading after the alert), c3 the shortest call path to the alerting
    service. The verifier then decides; the builder does not."""
    case_id, svc, fault = req.get("case_id"), req.get("service"), req.get("fault_type")
    if fault not in SIGNATURE_METRICS:
        raise VerifyError(422, f"fault_type must be one of {', '.join(SIGNATURE_METRICS)}")
    conf = float(req.get("confidence", 0.7))
    if not 0 <= conf <= 1:
        raise VerifyError(422, "confidence must be between 0 and 1")
    with verifier._lock:
        tools, doc = _guard(verifier, case_id)
        if svc not in (doc["case"].get("services") or []):
            raise VerifyError(404, f"service {svc!r} is not in case {case_id!r}")
        alert_ts, symptom = doc["alert"]["alert_ts"], doc["alert"]["symptom_service"]
        metric = SIGNATURE_METRICS[fault]
        q = tools.query_metrics(case_id, svc, metric=metric, start=alert_ts, max_points=100000)
        base = q["baseline"][0] if q["baseline"] else None
        pts = q["points"]
        path = None
        if svc != symptom:
            tp = tools.get_trace_path(case_id, source=svc, target=symptom, include_shared_host=False)
            path = tp["paths"][0] if tp.get("paths") else None
    notes = []
    claims = []
    if pts:
        peak = max(pts, key=lambda p: p["value"])
        first = next((p for p in pts if base and p["value"] > base["p95"]), None)
        onset = first or peak
        cite = [onset["evidence_id"]] + ([base["evidence_id"]] if base else [])
        stmt = (f"{metric} reached {_fmt(onset['value'])} at {onset['ts'][11:19]}"
                + (f", above the baseline p95 of {_fmt(base['p95'])}." if base and first else
                   (f"; the baseline p95 is {_fmt(base['p95'])}." if base else ".")))
        claims.append({"claim_id": "c1", "type": "anomaly", "service": svc, "signal": metric,
                       "onset_ts": onset["ts"].replace("+00:00", "Z"), "statement": stmt, "evidence_ids": cite})
        sig_ids = list(dict.fromkeys([peak["evidence_id"], onset["evidence_id"]])) + (
            [base["evidence_id"]] if base else [])
        claims.append({"claim_id": "c2", "type": "fault_signature", "service": svc, "signal": metric,
                       "statement": f"{metric} peaked at {_fmt(peak['value'])} after the alert, consistent with a "
                                    f"{fault} fault.", "evidence_ids": sig_ids})
        if not first:
            notes.append("no reading after the alert is above the baseline p95: the builder cites the peak instead")
    else:
        notes.append(f"{svc} has no {metric} readings after the alert: no metric claims could be built")
    if path:
        hops = list(path["services"])
        if hops and hops[0] != svc:      # a path found in the other call direction: list it from the cause
            hops.reverse()
        claims.append({"claim_id": f"c{len(claims) + 1}", "type": "propagation_path", "service": svc,
                       "path": hops, "statement": f"{' -> '.join(hops)}: the fault reaches the alerting service.",
                       "evidence_ids": path["evidence_ids"]})
    elif svc != symptom:
        notes.append(f"no call path from {svc} to {symptom} in the call graph")
    rc = {"service": svc, "fault_type": fault, "confidence": round(conf, 2)}
    diagnosis = {"schema_version": "1.0.0", "case_id": case_id, "root_cause": rc, "ranked_candidates": [rc],
                 "claims": claims,
                 "summary": f"A {fault} fault in {svc} reached {symptom} (assembled by the demo's rule-based builder)."}
    return {"diagnosis": diagnosis, "notes": notes}
