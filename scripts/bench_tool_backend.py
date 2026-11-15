"""Benchmark the evidence-store tool backend (Stage 2: optimise the tool query backends).

    python scripts/bench_tool_backend.py run OUT.json [--cases N]
    python scripts/bench_tool_backend.py compare BEFORE.json AFTER.json

`run` calls every backend tool with typical agent arguments on the DEV cases (all of them by
default; rule 7.1: never the test split) and records each call's latency and the SHA-256 of its
full result. `compare` checks that two runs returned byte-identical results call by call (an
optimisation must change speed only) and prints the latency change per tool.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time

from opspilot.ingest import config
from opspilot.tools.backend import EvidenceTools, evidence_ids, result_digest


def _calls(t: EvidenceTools, c: str):
    """The fixed workload for one case: (tool, kwargs) pairs; later ones use earlier results."""
    a = t.get_alert(c)
    yield "get_alert", {"case_id": c}, a
    sym = a["alert"].get("symptom_service") or a["case"]["services"][0]
    others = [s for s in a["case"]["services"] if s != sym]
    other = others[len(others) // 2] if others else sym
    alert_ts, start, end = a["alert"]["alert_ts"], a["case"]["data_start"], a["case"]["data_end"]
    work = [("list_metrics", {"case_id": c}), ("list_metrics", {"case_id": c, "entity": sym}),
            ("query_metrics", {"case_id": c, "service": sym, "metric": "%cpu%"}),
            ("query_metrics", {"case_id": c, "service": sym, "metric": "%latency%"}),
            ("query_metrics", {"case_id": c, "service": other, "metric": "%mem%", "max_points": 200}),
            ("query_metrics", {"case_id": c, "service": sym, "metric": "%", "start": alert_ts, "end": end}),
            ("search_logs", {"case_id": c, "level": "error"}),
            ("search_logs", {"case_id": c, "group_by_template": True}),
            ("search_logs", {"case_id": c, "query": "error|exception|timeout", "service": sym, "limit": 100}),
            ("search_logs", {"case_id": c, "query": "fail", "start": start, "end": alert_ts}),
            ("get_trace_path", {"case_id": c, "source": sym}),
            ("get_trace_path", {"case_id": c, "source": sym, "target": other}),
            ("get_trace_path", {"case_id": c}),
            ("get_recent_changes", {"case_id": c})]
    q = None
    for tool, kw in work:
        res = getattr(t, tool)(**kw)
        q = res if q is None and tool == "query_metrics" else q
        yield tool, kw, res
    ids = evidence_ids(q)[:20] + [f"{c}/L/1", f"{c}/S/1", f"{c}/B/1", f"{c}/X/1", "not-an-id"]
    yield "get_evidence", {"evidence_ids": ids}, None


def run(out: str, n_cases: int | None) -> None:
    dev = [r["case_id"] for r in csv.DictReader(open(config.SPLITS_DIR / "dev.csv"))][:n_cases]
    t0 = time.perf_counter()
    t = EvidenceTools(run_id="bench-tool-backend", log_calls=False)
    open_ms = (time.perf_counter() - t0) * 1000
    calls = []
    for c in dev:
        gen = _calls(t, c)
        while True:
            s = time.perf_counter()
            try:
                tool, kw, res = next(gen)
            except StopIteration:
                break
            if tool == "get_evidence":
                s = time.perf_counter()
                res = dict(sorted(t.get_evidence(kw["evidence_ids"]).items()))
            ms = (time.perf_counter() - s) * 1000
            calls.append({"case": c, "tool": tool, "args": json.dumps(kw, sort_keys=True, default=str),
                          "ms": round(ms, 3), "sha256": result_digest(res)})
    json.dump({"n_cases": len(dev), "open_ms": round(open_ms, 1), "calls": calls}, open(out, "w"), indent=1)
    print(f"{len(dev)} dev cases, {len(calls)} calls, {sum(r['ms'] for r in calls) / 1000:.1f} s; wrote {out}")
    _summary(calls)


def _summary(calls: list[dict]) -> dict:
    by: dict[str, list[float]] = {}
    for r in calls:
        by.setdefault(r["tool"], []).append(r["ms"])
    out = {k: (statistics.median(v), sum(v) / 1000) for k, v in by.items()}
    for k, (med, tot) in out.items():
        print(f"  {k:20s} n={len(by[k]):5d} median={med:7.1f} ms total={tot:7.2f} s")
    return out


def compare(before: str, after: str) -> int:
    a, b = json.load(open(before))["calls"], json.load(open(after))["calls"]
    if [(r["case"], r["tool"], r["args"]) for r in a] != [(r["case"], r["tool"], r["args"]) for r in b]:
        print("the two runs used different workloads; nothing compared")
        return 2
    diff = [(x["case"], x["tool"], x["args"]) for x, y in zip(a, b) if x["sha256"] != y["sha256"]]
    sa, sb = _summary(a), _summary(b)
    for k in sa:
        print(f"  {k:20s} median {sa[k][0]:7.1f} -> {sb[k][0]:7.1f} ms")
    ta, tb = sum(r["ms"] for r in a) / 1000, sum(r["ms"] for r in b) / 1000
    print(f"total {ta:.1f} s -> {tb:.1f} s ({ta / tb:.2f}x); results different: {len(diff)} of {len(a)}")
    for d in diff[:10]:
        print("  DIFFERENT:", *d)
    return 1 if diff else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("out"); r.add_argument("--cases", type=int)
    c = sub.add_parser("compare"); c.add_argument("before"); c.add_argument("after")
    a = p.parse_args(argv)
    if a.cmd == "run":
        run(a.out, a.cases)
        return 0
    return compare(a.before, a.after)


if __name__ == "__main__":
    sys.exit(main())
