"""Data for the demo's incident console (demo-only extension): one verification plus what the console draws.

It runs the same verify call as POST /v1/verify (so the same refusals and the frozen verifier's own verdict), then
reads, through the same read-only store connection:
- the alert and the case's time window;
- for each claim that names a metric, that metric's series on the claimed service, its pre-incident baseline band
  (p05-p95) and the cited readings;
- every cited evidence record, with each `_untrusted` field masked to its length and SHA-256 (service.mask_untrusted).
No model is called; nothing is written.
"""
from __future__ import annotations

from .service import Verifier, mask_untrusted, utc

MAX_POINTS = 300          # the series is thinned by query_metrics' own stride, as the agent's tool would return it


def console(verifier: Verifier, case_id, diagnosis) -> dict:
    result = verifier.verify(case_id, diagnosis, run_context={"run_id": "console", "model_id": "demo",
                                                             "cited_but_unseen_evidence_ids": []})
    tools = verifier._get_state().ctx.tools
    alert_doc = tools.get_alert(case_id)
    alert, case = alert_doc["alert"], alert_doc["case"]
    cited = sorted({e for c in diagnosis.get("claims", []) for e in c.get("evidence_ids", [])})
    records = tools.get_evidence(cited) if cited else {}
    claims = []
    for c in diagnosis.get("claims", []):
        item = {k: c.get(k) for k in ("claim_id", "type", "service", "signal", "onset_ts", "statement")}
        item["onset_ts"] = utc(item["onset_ts"])
        item["evidence_ids"] = list(c.get("evidence_ids", []))
        item["path"] = c.get("path")
        metric = c.get("signal") or next((records[i].get("metric") for i in item["evidence_ids"]
                                          if records.get(i) and records[i].get("_table") == "metrics"), None)
        if metric and c.get("service"):
            q = tools.query_metrics(case_id, c["service"], metric=metric, max_points=MAX_POINTS)
            base = next((b for b in q["baseline"] if b.get("metric") == metric), None)
            pts = [{"ts": utc(p["ts"]), "v": p["value"]} for p in q["points"] if p.get("metric") == metric]
            have = {p["evidence_id"] for p in q["points"] if p.get("metric") == metric}
            readings = [{"id": i, "ts": utc(records[i]["ts"]), "v": records[i]["value"]} for i in item["evidence_ids"]
                        if records.get(i) and records[i].get("_table") == "metrics"
                        and records[i].get("metric") == metric and records[i].get("entity") == c["service"]]
            item["series"] = {"metric": metric, "points": pts,
                              "band": {"p05": base["p05"], "p95": base["p95"], "median": base.get("median")} if base else None,
                              "cited": readings, "cited_in_thinned_series": sorted(have & set(item["evidence_ids"]))}
        claims.append(item)
    return {
        "verdict": result["verdict"], "score": result["score"], "checks": result["checks"],
        "missing_evidence": result["missing_evidence"], "router": result["router"],
        "versions": result["versions"], "frozen": result["frozen"],
        "alert": {"service": alert.get("symptom_service"), "ts": utc(alert.get("alert_ts")), "evidence_id": alert.get("evidence_id")},
        "case": {"id": case_id, "dataset": case.get("dataset"), "system": case.get("system"),
                 "start": utc(case.get("data_start")), "end": utc(case.get("data_end")),
                 "baseline_start": utc(case.get("baseline_start")), "baseline_end": utc(case.get("baseline_end")),
                 "services": case.get("services")},
        "diagnosis": {"root_cause": diagnosis.get("root_cause"), "ranked_candidates": diagnosis.get("ranked_candidates"),
                      "summary": diagnosis.get("summary")},
        "claims": claims,
        "evidence": {k: mask_untrusted(v) for k, v in records.items()},
    }
