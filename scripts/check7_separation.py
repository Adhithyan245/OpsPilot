"""Check 7 separation on allowed dev cases (task 2.2 strengthening; docs/verifier/CHECK7_STRENGTHEN.md).

    python scripts/check7_separation.py [--json out.json]

For every allowed dev case (in the local store, not reserved, not a G1a pilot case) and every valid service of
the case (opspilot.verifier.check7.valid_services), it judges check 7's families with a claim-free diagnosis
(root_cause.service = that service; no claimed signals), and builds each service's specificity profile
(check7.profile). It then joins the dev labels and prints, counts only:
  1. separation: how often the correct root cause and a random wrong valid service (averaged exactly over all
     wrong services of a case, then over cases; no seed) reach min_families supporting families;
  2. specificity: for those would-be passes, the onset and magnitude ranks as a fraction of the case's valid
     services (correct ones listed, wrong ones as quartiles). Descriptive only: the [check7] specificity
     fractions are unset (specificity off) and are tuned at task 2.9 with the harness, not here;
  3. the #41 follow-up: outcomes that list a family with a source but no baselined series;
  4. the [onset] persistence shape of supporting runs (metrics: distinct values and seconds covered by the 5
     points; spans: seconds covered). The fix belongs to the shared detector (task 2.9, with check 2).

Guards, in this order, all fail closed (a loader error stops the run):
1. `load_reserved_case_ids()` and `load_pilot_case_ids()` (src/opspilot/eval/reserved.py) are read before any
   case data. Reserved and pilot cases are dropped from the case list and their data is never loaded. Pilot
   cases stay excluded until G1a is recorded; this script never includes them.
2. The final list goes through `opspilot.verifier.tuning.guard_cases` and is checked again to hold no reserved or
   pilot case.
3. Labels are read only through `load_dev_labels(cases=<the run list>)`, after all store reads, and are used only
   to mark which service is the correct root cause.
Only counts are printed, and one combined number of excluded cases: no reserved or pilot case IDs and no outcomes
for them. The JSON (`--json`) lists the cases that were run only. Dev split only; read-only; no model calls.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict


def run_case_ids(store_ids, dev_ids, reserved, pilot) -> list[str]:
    """Dev cases in the store minus reserved and pilot cases, sorted."""
    return sorted((set(store_ids) & set(dev_ids)) - set(reserved) - set(pilot))


def check_run_list(case_ids, reserved, pilot) -> None:
    """Second, independent check of the final list (raises; never names the cases)."""
    from opspilot.verifier.tuning import guard_cases

    if set(case_ids) & set(reserved) or set(case_ids) & set(pilot):
        raise SystemExit("refusing: the run list holds a reserved or pilot case")
    hits = guard_cases(case_ids, lambda: reserved, lambda: pilot)
    if hits:   # unreachable after the line above; kept so pilot cases can never slip through
        raise SystemExit("refusing: pilot cases in the run list")


def run_shape(series, window, ocfg) -> dict:
    """Persistence shape of each family's earliest real onset run: distinct values and seconds covered."""
    from opspilot.verifier.onset import detect_onset

    out = {}
    for fam in ("metrics", "spans"):
        best = None
        for s in series:
            if s.family != fam or s.baseline is None:
                continue
            o = detect_onset(s.points, s.baseline, window, ocfg)
            if o is None or o.cut_off:
                continue
            ids = set(o.evidence_ids[1:])
            pts = [p for p in s.points if p.evidence_id in ids]
            if pts and (best is None or (o.ts, o.signal) < best[0]):
                best = ((o.ts, o.signal), {"distinct_values": len({p.value for p in pts}),
                                           "seconds": (max(p.ts for p in pts) - min(p.ts for p in pts)).total_seconds()})
        if best:
            out[fam] = best[1]
    return out


def case_rows(con, case_id: str, cfg, ocfg, bin_s: int) -> list[dict]:
    """Label-free rows for every valid service of one case (read-only)."""
    from opspilot.verifier import check7 as C7
    from opspilot.verifier.onset import search_window

    alert, hm, ht, hl, dataset, system = con.execute(
        "SELECT alert_ts, has_metrics, has_traces, has_logs, dataset, system FROM cases WHERE case_id = ?",
        [case_id]).fetchone()
    window = search_window(alert, ocfg)
    sources = {"metrics": bool(hm), "spans": bool(ht), "logs": bool(hl)}
    valid = C7.valid_services(con, case_id)
    rows, profiles = [], {}
    for svc in valid:
        diag = {"root_cause": {"service": svc}, "claims": []}
        series = C7.load_series(con, case_id, diag, window, cfg, bin_s)
        j = C7.judge_families(svc, series, sources, window, ocfg)
        n_exist, n_support = sum(j.exists.values()), len(j.support)
        if n_exist >= cfg.min_families and n_support >= cfg.min_families:
            status = "would_pass"     # 2+ families; specificity decides once 2.9 turns it on
        else:
            status = C7.check7(diag, series, sources, window, ocfg, cfg).status
        profiles[svc] = C7.profile(svc, series, sources, window, alert, ocfg, cfg)
        rows.append({"case_id": case_id, "dataset": dataset, "system": system, "service": svc, "status": status,
                     "n_support": n_support, "no_data": j.no_data, "support": sorted(j.support),
                     "shape": run_shape(series, window, ocfg) if n_support else {}})
    for r in rows:
        onset, mag = C7.ranks(profiles[r["service"]], [p for s, p in profiles.items() if s != r["service"]])
        r.update(n_valid=len(valid), onset_rank=onset, magnitude_rank=mag)
    return rows


def _rate(rows, pred) -> tuple[int, int, float, int]:
    """(correct hits, correct n, mean per-case wrong rate, cases with any wrong hit)."""
    by = defaultdict(list)
    for r in rows:
        by[r["case_id"]].append(r)
    corr = [r for r in rows if r["is_root"]]
    per, anyw = [], 0
    for v in by.values():
        w = [r for r in v if not r["is_root"]]
        k = sum(pred(r) for r in w)
        per.append(k / len(w) if w else 0.0)
        anyw += k > 0
    return sum(pred(r) for r in corr), len(corr), statistics.mean(per) if per else 0.0, anyw


def summary(rows: list[dict]) -> list[str]:
    def would(r):
        return r["status"] == "would_pass"
    out = ["## 1. Separation (2+ supporting families, claim-free)", "",
           ("| dataset | system | cases | correct root cause | random wrong valid service (mean per case) | "
            "cases with any wrong |"), "|---|---|---:|---:|---:|---:|"]
    for k in sorted({(r["dataset"], r["system"]) for r in rows}):
        sub = [r for r in rows if (r["dataset"], r["system"]) == k]
        c, n, w, a = _rate(sub, would)
        out.append(f"| {k[0]} | {k[1]} | {n} | {c}/{n} | {w:.1%} | {a} |")
    c, n, w, a = _rate(rows, would)
    out += [f"| **all** | | **{n}** | **{c}/{n}** | **{w:.1%}** | **{a}** |", ""]

    def frac(r, key):
        return None if r[key] is None else r[key] / r["n_valid"]
    out += ["## 2. Specificity of would-be passes (rank / valid services; lower = more specific)", ""]
    for key in ("onset_rank", "magnitude_rank"):
        cor = sorted(f for r in rows if r["is_root"] and would(r) if (f := frac(r, key)) is not None)
        wr = sorted(f for r in rows if not r["is_root"] and would(r) if (f := frac(r, key)) is not None)
        unr_c = sum(1 for r in rows if r["is_root"] and would(r) and r[key] is None)
        unr_w = sum(1 for r in rows if not r["is_root"] and would(r) and r[key] is None)
        q = statistics.quantiles(wr, n=4) if len(wr) >= 2 else wr
        out.append(f"- {key}: correct {[round(f, 3) for f in cor]} (unranked {unr_c}); wrong n={len(wr)}, "
                   f"quartiles {[round(f, 3) for f in q]} (unranked {unr_w})")
    out += ["", "## 3. #41 follow-up: outcomes listing a family with a source but no baselined series", ""]
    for st in ("would_pass", "abstain", "fail"):
        sub = [r for r in rows if r["status"] == st]
        out.append(f"- {st}: {sum(bool(r['no_data']) for r in sub)} of {len(sub)} "
                   f"(correct root causes: {sum(bool(r['no_data']) for r in sub if r['is_root'])})")
    out += ["", "## 4. [onset] persistence shape of supporting runs (persistence_points consecutive points)", ""]
    for fam in ("metrics", "spans"):
        shapes = [r["shape"][fam] for r in rows if fam in r["shape"]]
        if not shapes:
            continue
        out.append(f"- {fam}: {len(shapes)} runs; distinct values {dict(sorted(Counter(s['distinct_values'] for s in shapes).items()))}; "
                   f"seconds covered, rounded {dict(Counter(round(s['seconds']) for s in shapes).most_common(6))}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="write the per-(case, service) rows (cases run only) to this file")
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
    from opspilot.verifier.check7 import load_check7_config
    from opspilot.verifier.onset import load_onset_config, with_unit

    cfg = load_check7_config()
    # [check7] persistence_unit (#78; unset resolves to the detector default "points"), as check7() uses it
    ocfg = with_unit(load_onset_config(), cfg.persistence_unit, cfg.persistence_duration_s)
    con = connect()
    try:
        store_ids = [r[0] for r in con.execute("SELECT case_id FROM cases").fetchall()]
        dev = set(dev_case_ids())
        cases = run_case_ids(store_ids, dev, reserved, pilot)
        if not cases:
            print("no dev cases left in the store after excluding reserved and pilot cases", file=sys.stderr)
            return 2
        check_run_list(cases, reserved, pilot)     # guard 2
        rows = [r for cid in cases for r in case_rows(con, cid, cfg, ocfg, int(ingest_config.RATE_BIN_S))]
    finally:
        con.close()
    labels = load_dev_labels(cases=cases)           # guard 3: the run list only, after the store reads
    for r in rows:
        r["is_root"] = r["service"] == labels[r["case_id"]].root_cause_service
    missing_root = sorted(set(cases) - {r["case_id"] for r in rows if r["is_root"]})

    n_dev = len(set(store_ids) & dev)
    print(f"dev cases in the store: {n_dev}; excluded (reserved or pilot, data not loaded): {n_dev - len(cases)}; "
          f"run: {len(cases)}; (case, service) pairs: {len(rows)}; cases whose labelled root cause is not a valid "
          f"service: {len(missing_root)}")
    print("\n".join(summary(rows)))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"n_run": len(cases), "rows": rows}, fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
