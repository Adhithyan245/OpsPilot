"""Check 5 design measurements (task 2.2, check 5 strengthening). Produces the numbers in
docs/verifier/CHECK5_STRENGTHEN.md. Read-only, free, no model calls.

    python scripts/check5_measure.py [--runs data/runs] [--json out.json]

Guards, in this order, all fail closed (a loader error stops the run):
1. `load_reserved_case_ids()` and `load_pilot_case_ids()` (Sonika's, src/opspilot/eval/reserved.py) are read
   before any case data. Reserved and pilot cases are dropped from the case list; their store data, labels and
   agent runs are never loaded. Pilot cases stay excluded even after Gate 1 (this informs check design).
2. The final list goes through `opspilot.verifier.tuning.guard_cases` (dev cases only; refuses reserved cases;
   refuses pilot cases unless G1a is recorded) and is checked again to hold neither.
3. Labels come only from `load_dev_labels(cases=<the final list>)`, and are used only to say which (service,
   fault type) is correct, to see whether check 5 separates correct from wrong root causes.

What it measures, on the cases left (dev cases in the local store):
- K = M: for each K (simple_metrics) series, the M (metrics) series equal to it at every K point.
- Per (case, valid service, signal): the shared detector's status in the "up" direction (onset / quiet /
  no baseline / no points / cut off), with persistence_unit "points" and "distinct_samples", and with a
  missing baseline taken as zero ("zero" variant, for the D5 open choice).
- Library variants scored on three diagnosis kinds: correct (true service, true fault type), wrong fault type
  (true service, another fault type of the same dataset; same-signature pairs counted apart), wrong service
  (each other valid service, true fault type). K is today's library; M_ALT is a set of M series that K does
  not copy, written from metric names before the first run (2026-11-23), not chosen from results.
- How many 5-point onset runs hold one distinct value.
- With --runs: the agent's fault_signature claims in agent_run records of these cases, judged with the claim
  rule (named M signal on the named service, no direction).
Nothing is tuned and no threshold is chosen here. Only cases that were run are named in the output.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

K_LIB = {"cpu": ["K:cpu"], "mem": ["K:mem"], "disk": ["K:diskio"], "socket": ["K:socket"],
         "delay": ["K:latency-90"], "loss": ["K:error"], **{f"f{i}": ["K:error"] for i in range(1, 6)}}
# Hypotheses written from metric names before the first run; none of these is a series K copies.
M_ALT = {"cpu": ["M:container-cpu-user-seconds-total", "M:container-cpu-system-seconds-total"],
         "mem": ["M:container-memory-working-set-bytes", "M:container-memory-rss"],
         "disk": ["M:container-fs-writes-bytes-total", "M:container-fs-writes-total"],
         "socket": [],  # no M series other than container-sockets (= K socket) names sockets
         "delay": ["M:istio-latency-95", "M:istio-latency-99"],
         "loss": ["M:container-network-transmit-packets-dropped-total", "M:istio-latency-99"],
         **{f"f{i}": ["S:span_error_rate", "L:log_rate"] for i in range(1, 6)}}
# The M series each K signature metric copies (measured by k_equals_m), for the claim report only.
K_AS_M = {"cpu": ["container-cpu-usage-seconds-total"], "mem": ["container-memory-usage-bytes"],
          "disk": ["container-blkio-device-usage-total"], "socket": ["container-sockets"],
          "delay": ["istio-latency-90"], "loss": ["istio-error-total"], **{f"f{i}": ["istio-error-total"] for i in range(1, 6)}}
FT = {"RE2": ["cpu", "mem", "disk", "socket", "delay", "loss"], "RE3": [f"f{i}" for i in range(1, 6)]}
VARIANTS = ("points", "distinct_samples", "zero")
MISSING = ("nobase", "nopts", "cutoff")


def run_case_ids(store_ids, dev_ids, reserved, pilot) -> list[str]:
    """Dev cases in the store minus reserved and pilot cases, sorted."""
    return sorted((set(store_ids) & set(dev_ids)) - set(reserved) - set(pilot))


def check_run_list(case_ids, reserved, pilot) -> None:
    """Second, independent check of the final list (raises; never names the cases)."""
    from opspilot.verifier.tuning import guard_cases

    if set(case_ids) & set(reserved) or set(case_ids) & set(pilot):
        raise SystemExit("refusing: the run list holds a reserved or pilot case")
    if guard_cases(case_ids, lambda: reserved, lambda: pilot):   # unreachable after the line above
        raise SystemExit("refusing: pilot cases in the run list")


def verdict(statuses: list[str]) -> str:
    """Check 5's rule over a signature's signal statuses."""
    if not statuses:
        return "abstain"
    if "onset" in statuses:
        return "pass"
    return "abstain" if any(s in MISSING for s in statuses) else "fail"


# ---------------------------------------------------------------- store reads


def k_equals_m(con, case_id: str) -> Counter:
    """(K metric, M metric) -> number of K series of this case equal to that M series at every K point;
    (K metric, "<all K series>") -> number of K series of this case."""
    rows = con.execute("""
        WITH k AS (SELECT entity, metric km, ts, value v FROM simple_metrics WHERE case_id = ?),
             m AS (SELECT entity, metric mm, ts, value v FROM metrics WHERE case_id = ?),
             nk AS (SELECT entity, km, count(*) n FROM k GROUP BY 1, 2)
        SELECT k.entity, k.km, mm, count(*) n,
               sum(CASE WHEN abs(k.v - m.v) <= 1e-9 * greatest(1, abs(k.v)) THEN 1 ELSE 0 END) eq, any_value(nk.n)
        FROM k JOIN m ON k.entity = m.entity AND k.ts = m.ts JOIN nk ON nk.entity = k.entity AND nk.km = k.km
        GROUP BY 1, 2, 3""", [case_id, case_id]).fetchall()
    out = Counter()
    for (km, n) in con.execute("SELECT metric, count(DISTINCT entity) FROM simple_metrics WHERE case_id = ? "
                               "GROUP BY 1", [case_id]).fetchall():
        out[(km, "<all K series>")] += n
    for _ent, km, mm, n, eq, nk in rows:
        if n == eq == nk:
            out[(km, mm)] += 1
    return out


def load(con, case_id, ent, sig, window, bin_s):
    from opspilot.verifier.check7 import _baseline, rate_points
    from opspilot.verifier.onset import SignalData, load_signal

    kind, name = sig.split(":", 1)
    if kind == "K":
        return load_signal(con, case_id, ent, name, window, "simple_metric", table="simple_metrics")
    if kind == "M":
        return load_signal(con, case_id, ent, name, window, "metric", table="metrics")
    b, prob = _baseline(con, case_id, ent, name, "all")
    if kind == "S":
        sql = ("SELECT ts, evidence_id FROM spans WHERE case_id=? AND service=? AND is_error "
               "AND ts BETWEEN ? AND ? ORDER BY ts, seq")
    else:   # L: log_rate from the trusted ts/service fields only (as check 7)
        sql = "SELECT ts, evidence_id FROM logs WHERE case_id=? AND service=? AND ts BETWEEN ? AND ? ORDER BY ts, seq"
    rows = con.execute(sql, [case_id, ent, window.start, window.end]).fetchall()
    return SignalData(b, rate_points(rows, window, bin_s), prob)


def status(d, window, ocfg, variant):
    """(status, distinct values in the onset run) for one signal, direction up."""
    from opspilot.verifier.onset import Baseline, detect_onset, with_unit

    base = d.baseline
    if base is None:
        if variant != "zero" or d.baseline_problem:
            return "nobase", 0
        base = Baseline("zero", "", "", 0.0, 0.0, 0.0, 0.0)
    pts = [p for p in d.points if window.start <= p.ts <= window.end]
    if not pts:
        return "nopts", 0
    cfg = with_unit(ocfg, "distinct_samples" if variant == "distinct_samples" else "points")
    o = detect_onset(pts, base, window, cfg, "up")
    if o is None:
        return "quiet", 0
    if o.cut_off:
        return "cutoff", 0
    ids = set(o.evidence_ids[1:])
    return "onset", len({p.value for p in pts if p.evidence_id in ids})


# ---------------------------------------------------------------- scoring


def score(st, meta, svcs, lib, variant):
    out = defaultdict(Counter)

    def v(c, s, sigs):
        return verdict([st[(c, s, g, variant)][0] for g in sigs])

    def add(kind, ft, sysn, r):
        for g in (("ft", ft), ("sys", sysn), ("all", "all")):
            out[(kind, *g)][r] += 1

    for c, (sysn, ds, rc, ft) in meta.items():
        add("correct", ft, sysn, v(c, rc, lib[ft]))
        for ft2 in FT[ds]:
            if ft2 != ft:
                kind = "wrong_ft_same_sig" if sorted(lib[ft2]) == sorted(lib[ft]) else "wrong_ft"
                add(kind, ft, sysn, v(c, rc, lib[ft2]))
        for s in sorted(svcs[c] - {rc}):
            add("wrong_svc", ft, sysn, v(c, s, lib[ft]))
    return out


def claims_report(con, cases, labels, runs_dir: Path, ocfg) -> Counter:
    """The claim rule on the agent's fault_signature claims (cases in the run list only)."""
    from opspilot.verifier.onset import (
        load_case_times,
        load_signal,
        scan_signals,
        search_window,
    )

    allowed, out = set(cases), Counter()
    for f in sorted(runs_dir.rglob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or d.get("record_type") != "agent_run" or d.get("case_id") not in allowed:
            continue    # never opens a reserved or pilot case's diagnosis
        diag = d.get("diagnosis")
        if not isinstance(diag, dict):
            continue
        c, lab = d["case_id"], labels[d["case_id"]]
        rc, ft = diag["root_cause"]["service"], diag["root_cause"]["fault_type"]
        right = ("rc+ft right" if (rc, ft) == (lab.root_cause_service, lab.fault_type)
                 else "rc right, ft wrong" if rc == lab.root_cause_service else "rc wrong")
        out[("runs with a diagnosis",)] += 1
        w = search_window(load_case_times(con, c)["alert_ts"], ocfg)
        for x in diag.get("claims") or []:
            if x.get("type") != "fault_signature":
                continue
            out[("fault_signature claims",)] += 1
            if not x.get("signal"):
                continue
            s = scan_signals(x["service"], {x["signal"]: load_signal(con, c, x["service"], x["signal"], w)}, w, ocfg)
            res = "supported" if s.onsets else "refuted" if s.quiet else "unjudged"
            sig_names = K_AS_M.get(ft, []) + [g.split(":", 1)[1] for g in M_ALT.get(ft, [])]
            in_sig = x["signal"] in sig_names
            out[(right, res, "signal in the claimed type's K (as M) or M_ALT signature" if in_sig
                 else "signal in neither signature of the claimed type")] += 1
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", type=Path, help="folder of agent_run records (e.g. data/runs) for the claim report")
    ap.add_argument("--json", help="write every measured row (cases run only) to this file")
    a = ap.parse_args(argv)

    from opspilot.agent.guards import dev_case_ids
    from opspilot.eval.config import EvalConfig
    from opspilot.eval.reserved import load_pilot_case_ids, load_reserved_case_ids

    ecfg = EvalConfig.load()
    reserved = load_reserved_case_ids(ecfg)   # guard 1: before any case data (fail closed)
    pilot = load_pilot_case_ids(ecfg)

    from opspilot.eval.io import load_dev_labels
    from opspilot.ingest import config as ingest_config
    from opspilot.ingest.store import connect
    from opspilot.verifier.onset import (
        load_case_times,
        load_onset_config,
        search_window,
    )

    ocfg = load_onset_config()
    signals = sorted({g for lib in (K_LIB, M_ALT) for v in lib.values() for g in v})
    con = connect()
    try:
        store_ids = [r[0] for r in con.execute("SELECT case_id FROM cases").fetchall()]
        dev = set(dev_case_ids())
        cases = run_case_ids(store_ids, dev, reserved, pilot)
        if not cases:
            print("no dev cases left in the store after excluding reserved and pilot cases", file=sys.stderr)
            return 2
        check_run_list(cases, reserved, pilot)      # guard 2
        labels = load_dev_labels(cases=cases)       # guard 3
        equal, st, meta, svcs = Counter(), {}, {}, defaultdict(set)
        for c in cases:
            lab = labels[c]
            ds = lab.dataset
            meta[c] = (lab.system, ds, lab.root_cause_service, lab.fault_type)
            for (km, mm), n in k_equals_m(con, c).items():
                equal[(lab.system, km, mm)] += n
            w = search_window(load_case_times(con, c)["alert_ts"], ocfg)
            exclude = set(ecfg.require("valid_services.exclude").get(ds, []))
            for (s,) in con.execute("SELECT service FROM valid_services WHERE case_id=? ORDER BY 1", [c]).fetchall():
                if s in exclude:
                    continue
                svcs[c].add(s)
                for g in signals:
                    d = load(con, c, s, g, w, int(ingest_config.RATE_BIN_S))
                    for var in VARIANTS:
                        st[(c, s, g, var)] = status(d, w, ocfg, var)
        claims = claims_report(con, cases, labels, a.runs, ocfg) if a.runs else Counter()
    finally:
        con.close()

    n_dev = len(set(store_ids) & dev)
    print(f"dev cases in the store: {n_dev}; excluded (reserved or pilot, data not loaded): {n_dev - len(cases)}; "
          f"run: {len(cases)}")
    print("cases by (dataset, system, fault type):",
          dict(sorted(Counter((m[1], m[0], m[3]) for m in meta.values()).items())))
    print("\n== K series equal to an M series at every point: (system, K, M) -> series")
    for k in sorted(equal):
        print(f"  {k}: {equal[k]}")
    print("\n== library variants: kind / group -> pass, fail, abstain")
    libs = {"K": K_LIB, "M_ALT": M_ALT}
    for name, lib in libs.items():
        for var in VARIANTS:
            print(f"-- {name} / {var}")
            out = score(st, meta, svcs, lib, var)
            for key in sorted(out):
                cn = out[key]
                print(f"  {key[0]:18s} {key[1]:3s} {key[2]:6s} n={sum(cn.values()):4d} "
                      f"pass {cn['pass']:4d} fail {cn['fail']:4d} abstain {cn['abstain']:4d}")
    print("\n== K, true fault type x claimed fault type on the true root cause (points)")
    for c, (sysn, ds, rc, ft) in sorted(meta.items()):
        row = {ft2: verdict([st[(c, rc, g, 'points')][0] for g in K_LIB[ft2]]) for ft2 in FT[ds] if ft2 != ft}
        print(f"  {c} {ft}: {row}")
    print("\n== 5-point onset runs holding one distinct value (all services, points)")
    dist = defaultdict(Counter)
    for (c, s, g, var), (stt, nd) in st.items():
        if var == "points" and stt == "onset":
            dist[g][nd] += 1
    for g in sorted(dist):
        print(f"  {g:52s} onsets {sum(dist[g].values()):4d}  one value {dist[g][1]:4d}")
    print("\n== root-cause signals per case (points / distinct_samples / zero)")
    for c, (sysn, ds, rc, ft) in sorted(meta.items()):
        print(f"  {c} {rc} {ft}: " + "; ".join(
            f"{g}=" + "/".join(st[(c, rc, g, v)][0] for v in VARIANTS) for g in K_LIB[ft] + M_ALT[ft]))
    if claims:
        print("\n== agent fault_signature claims (claim rule)")
        for k in sorted(claims, key=str):
            print(f"  {claims[k]:4d} {k}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"cases": cases, "rows": [[*k, *v] for k, v in st.items()]}, fh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
