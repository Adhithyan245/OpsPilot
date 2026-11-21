"""Onset-step counts for the baro_onset BARO variant (task 3.3 prep; PR #60). BARO itself is not run.

    python scripts/onset_counts.py [--json out.json]

Runs only `opspilot.verifier.baro_onset.load_case_onset` (the case-onset rule listed in D5) on every dev case in
the local evidence store that is neither reserved (D6) nor a G1a pilot case, and prints counts per (dataset,
system): onset found (ok), cut off, no onset, no data. For cut-off cases it also counts how many had at least one
other symptom signal with a clean onset that the rule does not use.

Guards, in this order, all fail closed (a loader error stops the run):
1. `load_reserved_case_ids()` and `load_pilot_case_ids()` (Sonika's, src/opspilot/eval/reserved.py) are read
   before any case data. Reserved and pilot cases are dropped from the case list; their data is never loaded.
   Pilot cases stay excluded until the G1a result is recorded (Sonika's condition on PR #26/#60): this count
   informs a rule choice. The script never includes them, even after Gate 1.
2. The final list goes through `opspilot.verifier.tuning.guard_cases` (dev cases only; refuses reserved cases;
   refuses pilot cases unless G1a is recorded), and is checked again to hold no reserved or pilot case.
Only counts are printed, and one combined number of excluded cases: no reserved or pilot case IDs and no
outcomes for them. The JSON (`--json`) lists the cases that were run only. Dev split only; read-only; free.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

STATUSES = ("ok", "cut_off", "no_onset", "no_data")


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


def onset_row(con, case_id: str, c3) -> dict:
    """The rule's outcome for one case, plus the clean onsets it leaves unused when a signal is cut off."""
    from opspilot.verifier import baro_onset as BO
    from opspilot.verifier.onset import load_case_times, load_signal, scan_signals, search_window

    o = BO.load_case_onset(con, case_id, c3)
    clean: list[str] = []
    if o["status"] == "cut_off":   # the same scan as load_case_onset, to see the onsets the rule doesn't use
        t = load_case_times(con, case_id)
        w = search_window(t["alert_ts"], c3.check2.onset)
        data = {s: load_signal(con, case_id, t["symptom_service"], s, w, c3.check2.signal_type)
                for s in c3.symptom_signals}
        scan = scan_signals(t["symptom_service"], data, w, c3.check2.onset)
        if BO.case_onset_from_scan(scan, list(c3.symptom_signals), w)["status"] != "cut_off":
            raise RuntimeError(f"{case_id}: rescan disagrees with load_case_onset")
        clean = sorted(x.signal for x in scan.onsets)
    return {"case_id": case_id, "status": o["status"], "cut_off": o["cut_off_signals"],
            "clean_onsets_unused": clean}


def table(rows: list[dict]) -> list[str]:
    by, clean = Counter(), Counter()
    for r in rows:
        k = (r["dataset"], r["system"])
        by[(k, r["status"])] += 1
        clean[k] += r["status"] == "cut_off" and bool(r["clean_onsets_unused"])
    out = ["| dataset | system | n | onset found (ok) | cut off → error | of those: another symptom signal had a "
           "clean onset | no onset → no_anomaly | no data → error |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    tot = Counter()
    for k in sorted({(r["dataset"], r["system"]) for r in rows}):
        n = sum(by[(k, s)] for s in STATUSES)
        out.append(f"| {k[0]} | {k[1]} | {n} | {by[(k, 'ok')]} | {by[(k, 'cut_off')]} | {clean[k]} | "
                   f"{by[(k, 'no_onset')]} | {by[(k, 'no_data')]} |")
        for s in STATUSES:
            tot[s] += by[(k, s)]
        tot["clean"] += clean[k]
    out.append(f"| **all** | | **{len(rows)}** | **{tot['ok']}** | **{tot['cut_off']}** | **{tot['clean']}** | "
               f"**{tot['no_onset']}** | **{tot['no_data']}** |")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="write the per-case rows (cases run only) to this file")
    a = ap.parse_args(argv)

    from opspilot.agent.guards import dev_case_ids
    from opspilot.eval.config import EvalConfig
    from opspilot.eval.reserved import load_pilot_case_ids, load_reserved_case_ids

    ecfg = EvalConfig.load()
    reserved = load_reserved_case_ids(ecfg)   # guard 1: before any case data (fail closed)
    pilot = load_pilot_case_ids(ecfg)

    from opspilot.ingest.store import connect
    from opspilot.verifier.check3 import load_check3_config

    con = connect()
    try:
        meta = {r[0]: (r[1], r[2]) for r in con.execute("SELECT case_id, dataset, system FROM cases").fetchall()}
        dev = set(dev_case_ids())
        cases = run_case_ids(meta, dev, reserved, pilot)
        if not cases:
            print("no dev cases left in the store after excluding reserved and pilot cases", file=sys.stderr)
            return 2
        check_run_list(cases, reserved, pilot)     # guard 2
        c3 = load_check3_config()
        rows = [{**onset_row(con, cid, c3), "dataset": meta[cid][0], "system": meta[cid][1]} for cid in cases]
    finally:
        con.close()

    n_dev = len(set(meta) & dev)
    print(f"dev cases in the store: {n_dev}; excluded (reserved or pilot, data not loaded): {n_dev - len(cases)}; "
          f"run: {len(cases)}")
    print("\n".join(table(rows)))
    print("cut-off signals (a case can have several):", dict(Counter(s for r in rows for s in r["cut_off"])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"n_run": len(cases), "rows": rows}, fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
