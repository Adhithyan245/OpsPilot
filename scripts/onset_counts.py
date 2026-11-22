"""Onset-step counts for the baro_onset BARO variant (task 3.3 prep; PR #60). BARO itself is not run.

    python scripts/onset_counts.py [--json out.json]

Runs only `opspilot.verifier.baro_onset.load_case_onset` (the case-onset rule listed in D5) on every dev case in
the local evidence store that is neither reserved (D6) nor a G1a pilot case, and prints counts per (dataset,
system): onset found (ok), of those how many skipped a cut-off signal (the earliest-clean-onset rule, PR #60;
the earlier any-cut-off rule turned these into errors), no clean onset because of a cut-off (error), no onset
(no_anomaly), no data (error).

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
    """The rule's outcome for one case (load_case_onset), with the cut-off signals it skipped or hit."""
    from opspilot.verifier import baro_onset as BO

    o = BO.load_case_onset(con, case_id, c3)
    return {"case_id": case_id, "status": o["status"], "cut_off": o["cut_off_signals"], "onset_signal": o["signal"]}


def table(rows: list[dict]) -> list[str]:
    by, skipped = Counter(), Counter()
    for r in rows:
        k = (r["dataset"], r["system"])
        by[(k, r["status"])] += 1
        skipped[k] += r["status"] == "ok" and bool(r["cut_off"])
    out = ["| dataset | system | n | onset found (ok) | of those: a cut-off signal skipped | no clean onset, cut off "
           "→ error | no onset → no_anomaly | no data → error |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    tot = Counter()
    for k in sorted({(r["dataset"], r["system"]) for r in rows}):
        n = sum(by[(k, s)] for s in STATUSES)
        out.append(f"| {k[0]} | {k[1]} | {n} | {by[(k, 'ok')]} | {skipped[k]} | {by[(k, 'cut_off')]} | "
                   f"{by[(k, 'no_onset')]} | {by[(k, 'no_data')]} |")
        for s in STATUSES:
            tot[s] += by[(k, s)]
        tot["skipped"] += skipped[k]
    out.append(f"| **all** | | **{len(rows)}** | **{tot['ok']}** | **{tot['skipped']}** | **{tot['cut_off']}** | "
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
