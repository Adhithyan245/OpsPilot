"""Label-free path judgements for check 4 (owner Rohit): the shortest directed call path from a claimed root
to the symptom service, the minimal diagnosis that claims it, and the 3.4 sanity run's per-service judgement.

`shortest_path` and `path_diagnosis` moved here unchanged from scripts/check4_vacuous.py (which imports them
back), so the held-out 3.4 run (opspilot.verifier.held_out_runs) judges exactly what the dev measurement did.
`judge_services` judges EVERY valid service of a case and reads no label: on held-out data the true root
cause is dropped later, in Sonika's single sealed read, so "wrong services" are known only there.
"""
from __future__ import annotations

from collections import deque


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


def judge_service(case_id: str, claimed: str, symptom: str, edges: list[dict], hop, cfg) -> dict:
    """Check 4's pure core on one claimed root, as scripts/check4_vacuous.py judges it."""
    from opspilot.verifier.check4 import check4

    if claimed == symptom:
        return {"status": "same_service"}
    path = shortest_path(edges, cfg.edge_types, claimed, symptom)
    if path is None:
        return {"status": "no_path"}       # any path claim would fail the edge rule
    r = check4(path_diagnosis(case_id, claimed, path), {"has_traces": True, "symptom_service": symptom},
               edges, hop, cfg)
    return {"status": r.status, "hops": len(path) - 1}


def judge_services(case_id: str, symptom: str, valid, edges: list[dict], hop, cfg) -> dict[str, dict]:
    """Every valid service of the case, in name order. No label is read."""
    return {s: judge_service(case_id, s, symptom, edges, hop, cfg) for s in sorted(valid)}
