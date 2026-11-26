"""Check 4 vacuous-path measurement: do a correct root cause and wrong services both pass? (task 2.1 after G1a)

    python scripts/check4_vacuous.py [--config configs/verifier.toml] [--seed N] [--json out.json]

For every dev case in the local evidence store that has traces and is neither reserved (D6) nor a G1a pilot
case, it builds diagnoses from the dev labels, with no model calls: one for the labelled root cause and one
for every other valid service (the store's `valid_services` view minus configs/eval.toml's exclusions, as the
harness reads it). Each diagnosis has one full `propagation_path` claim along the **shortest directed call path**
from the claimed root to the symptom service (call/entry_call edges, the path most favourable to the diagnosis;
ties broken by name), and is judged with check 4's pure core and `hop_onset`, exactly as `run_check4` does,
under the `[check4]` and `[onset]` of `--config`, with `[check4] persistence_unit` (shared setting from
PR #78; absent = unset = the detector default "points") applied as `run_check4` applies it. Run it with a config that switches rules A, B1 or C on to see
their effect; the committed config has them off. Results: docs/verifier/CHECK4_STRENGTHEN.md.

This is a description of check 4 on dev, not a tuning run: values are tuned at task 2.9 with the #26 harness.

Guards, in this order, all fail closed (a loader error stops the run):
1. `load_reserved_case_ids()` and `load_pilot_case_ids()` (src/opspilot/eval/reserved.py) are read before any
   case data. Reserved and pilot cases are dropped from the case list; their data and labels are never loaded.
   Pilot cases stay excluded until the G1a result is recorded; the script never includes them.
2. The final list goes through `opspilot.verifier.tuning.guard_cases` (dev cases only; refuses reserved cases;
   refuses pilot cases unless G1a is recorded), and is checked again to hold no reserved or pilot case.
3. Labels come only from `load_dev_labels(cases=<the final list>)`, and are used only to tell the correct
   root cause from the wrong ones.
Only counts are printed, plus one combined number of excluded cases; the JSON (`--json`) lists the cases run
only. Dev split only; reads the store only; free.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, deque
from pathlib import Path


def run_case_ids(traced_store_ids, dev_ids, reserved, pilot) -> list[str]:
    """Dev cases in the store with traces, minus reserved and pilot cases, sorted."""
    return sorted((set(traced_store_ids) & set(dev_ids)) - set(reserved) - set(pilot))


def check_run_list(case_ids, reserved, pilot) -> None:
    """Second, independent check of the final list (raises; never names the cases)."""
    from opspilot.verifier.tuning import guard_cases

    if set(case_ids) & set(reserved) or set(case_ids) & set(pilot):
        raise SystemExit("refusing: the run list holds a reserved or pilot case")
    hits = guard_cases(case_ids, lambda: reserved, lambda: pilot)
    if hits:   # unreachable after the line above; kept so pilot cases can never slip through
        raise SystemExit("refusing: pilot cases in the run list")


def shortest_path(edges: list[dict], edge_types, root: str, symptom: str) -> list[str] | None:
    """Root first, symptom last; each hop (a, b) has an edge src = b, dst = a (verifier_interfaces.md I1).
    Breadth-first from the symptom over callees, in name order, so the result is deterministic."""
    callees: dict[str, set[str]] = {}
    for e in edges:
        if e["edge_type"] in edge_types:
            callees.setdefault(e["src"], set()).add(e["dst"])
    prev, queue = {symptom: None}, deque([symptom])
    while queue:
        u = queue.popleft()
        for v in sorted(callees.get(u, ())):
            if v not in prev:
                prev[v] = u
                queue.append(v)
    if root not in prev:
        return None
    path, x = [], root
    while x is not None:
        path.append(x)
        x = prev[x]
    return path


def path_diagnosis(case_id: str, claimed: str, path: list[str]) -> dict:
    """The minimal diagnosis the pure core reads: the claimed root and one full path claim."""
    return {"case_id": case_id, "root_cause": {"service": claimed},
            "claims": [{"claim_id": "p1", "type": "propagation_path", "path": path}]}


def judge_case(case_id: str, root: str, symptom: str, valid: list[str], edges: list[dict], hop, cfg, rng) -> dict:
    """Check 4 on the labelled root and on every other valid service. `hop(service)` is cached by the caller."""
    from opspilot.verifier.check4 import check4

    def judge(claimed: str) -> dict:
        if claimed == symptom:
            return {"status": "same_service"}
        path = shortest_path(edges, cfg.edge_types, claimed, symptom)
        if path is None:
            return {"status": "no_path"}       # any path claim would fail the edge rule
        r = check4(path_diagnosis(case_id, claimed, path), {"has_traces": True, "symptom_service": symptom},
                   edges, hop, cfg)
        return {"status": r.status, "hops": len(path) - 1}

    wrong = {s: judge(s) for s in sorted(valid) if s not in (root, symptom)}
    pick = rng.choice(sorted(wrong)) if wrong else None
    return {"case_id": case_id, "correct": judge(root), "wrong": wrong, "random_wrong": pick}


def summary(rows: list[dict]) -> list[str]:
    out = ["| case | correct | wrong pass / with a path | wrong pass / all | random wrong |", "|---|---|---:|---:|---|"]
    tot = Counter()
    for r in rows:
        w = Counter(v["status"] for v in r["wrong"].values())
        reach = sum(n for s, n in w.items() if s != "no_path")
        rw = r["wrong"][r["random_wrong"]]["status"] if r["random_wrong"] else "-"
        out.append(f"| {r['case_id']} | {r['correct']['status']} | {w['pass']} / {reach} | {w['pass']} / "
                   f"{sum(w.values())} | {rw} |")
        tot["correct_" + r["correct"]["status"]] += 1
        if r["correct"]["status"] == "pass":
            tot["cases"] += 1
            tot["wpass"] += w["pass"]
            tot["wreach"] += reach
            tot["both"] += w["pass"] > 0
    out.append(f"correct: {dict(sorted((k[8:], v) for k, v in tot.items() if k.startswith('correct_')))}; "
               f"in the {tot['cases']} case(s) where the correct root passes: wrong services with a path that pass "
               f"{tot['wpass']} / {tot['wreach']}; cases where at least one wrong service also passes: {tot['both']}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", type=Path, default=None, help="verifier config to read [check4]/[onset] from")
    ap.add_argument("--seed", type=int, default=20261123, help="seed of the one random wrong service per case "
                    "(arbitrary; fixed so reruns match)")
    ap.add_argument("--json", help="write the per-case rows (cases run only) to this file")
    a = ap.parse_args(argv)

    from opspilot.agent.guards import dev_case_ids
    from opspilot.eval.config import EvalConfig
    from opspilot.eval.reserved import load_pilot_case_ids, load_reserved_case_ids

    ecfg = EvalConfig.load()
    reserved = load_reserved_case_ids(ecfg)   # guard 1: before any case data (fail closed)
    pilot = load_pilot_case_ids(ecfg)

    from opspilot.eval.io import load_dev_labels
    from opspilot.eval.services import valid_services_by_case
    from opspilot.ingest.store import connect
    from opspilot.verifier.check4 import hop_onset, load_check4_config
    from opspilot.verifier.onset import load_onset_config, unit_name, with_unit

    cfg = load_check4_config(a.config) if a.config else load_check4_config()
    # check 4's own persistence_unit (#78), applied exactly as run_check4 applies it
    ocfg = with_unit(load_onset_config(a.config) if a.config else load_onset_config(), cfg.persistence_unit)
    rng = random.Random(a.seed)
    con = connect()
    try:
        traced = [r[0] for r in con.execute("SELECT case_id FROM cases WHERE has_traces").fetchall()]
        n_store_dev = len({r[0] for r in con.execute("SELECT case_id FROM cases").fetchall()} & set(dev_case_ids()))
        cases = run_case_ids(traced, dev_case_ids(), reserved, pilot)
        if not cases:
            print("no traced dev cases left in the store after excluding reserved and pilot cases", file=sys.stderr)
            return 2
        check_run_list(cases, reserved, pilot)     # guard 2
        labels = load_dev_labels(cases=cases)       # guard 3: these cases only
        valid = valid_services_by_case(cases, config=ecfg, con=con)
        rows = []
        for cid in cases:
            symptom, alert_ts = con.execute("SELECT symptom_service, alert_ts FROM cases WHERE case_id = ?",
                                            [cid]).fetchone()
            edges = [dict(zip(("src", "dst", "edge_type", "evidence_id"), r)) for r in con.execute(
                "SELECT src, dst, edge_type, evidence_id FROM call_graph WHERE case_id = ?", [cid]).fetchall()]
            cache: dict[str, dict] = {}
            sig = list(cfg.hop_signals)   # no anomaly claims in these diagnoses (hop_signals_for adds none)

            def hop(s, cid=cid, alert_ts=alert_ts, cache=cache, sig=sig):
                if s not in cache:
                    cache[s] = hop_onset(con, cid, s, sig, alert_ts, ocfg)
                return cache[s]

            lab = labels[cid]
            rows.append({**judge_case(cid, lab.root_cause_service, symptom, valid[cid], edges, hop, cfg, rng),
                         "dataset": lab.dataset, "system": lab.system})
    finally:
        con.close()

    print(f"dev cases in the store: {n_store_dev}; with traces: {len(set(traced) & set(dev_case_ids()))}; excluded "
          f"(reserved or pilot, data not loaded): {len(set(traced) & set(dev_case_ids())) - len(cases)}; run: {len(cases)}")
    print(f"config: {cfg.config_sha256}; persistence unit: {unit_name(ocfg)}; rules on: "
          f"{[k for k in ('onset_order', 'root_before_neighbours', 'specificity_guard') if getattr(cfg, k)] or 'none'}")
    print("\n".join(summary(rows)))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"n_run": len(cases), "config_sha256": cfg.config_sha256, "persistence_unit": ocfg.persistence_unit,
                       "seed": a.seed, "rows": rows},
                      fh, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
