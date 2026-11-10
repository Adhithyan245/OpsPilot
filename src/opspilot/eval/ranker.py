"""Ranker-output rules (docs/eval/metrics.md §10): stored order and tie-aware AC@k credit.

Moved unchanged from tests/test_ranker_output.py. Label-free except `ac_credit`, which takes the
true service as an argument and is only called after the run table is built.
"""
from __future__ import annotations

# Not services (STORE_SCHEMA.md "Known data quirks"); metrics.md §2 "Valid services".
NON_SERVICE_ENTITIES = frozenset({"ts", "front", "session", "queue", "loadgenerator"})


def valid_services(case_services) -> frozenset[str]:
    """`valid_services = cases.services - {ts, front, session, queue, loadgenerator}` (§2)."""
    return frozenset(case_services) - NON_SERVICE_ENTITIES


def ranked_order_problems(record):
    """The order rules the harness enforces (JSON Schema cannot).

    Scored entries first, score descending then service name ascending; then unscored entries
    (score null) in service-name order. If no entry is scored (rank-only, baro_multisource), the list
    is the ranker's own order and only uniqueness is checked.
    """
    ranked = record["ranked"]
    names = [e["service"] for e in ranked]
    problems = []
    if len(set(names)) != len(names):
        problems.append("duplicate service")
    scored = [e for e in ranked if e["score"] is not None]
    if not scored:
        return problems
    n = len(scored)
    if any(e["score"] is not None for e in ranked[n:]) or any(e["score"] is None for e in ranked[:n]):
        problems.append("unscored entry before a scored one")
    keys = [(-e["score"], e["service"]) for e in scored]
    if keys != sorted(keys):
        problems.append("not sorted by score descending, then service name")
    unscored = [e["service"] for e in ranked if e["score"] is None]
    if unscored != sorted(unscored):
        problems.append("unscored entries not in service-name order")
    return problems


def n_unscored(record):
    return sum(e["score"] is None for e in record["ranked"])


def ac_credit(record, true_service, k):
    """Tie-aware AC@k credit for one status-ok record (reference for metrics.md section 10).

    credit = (positions of the tied block inside the top k) / (size of the tied block).
    A null-score entry is never a hit, except in a rank-only ranking (all null), where position
    is the rank and there are no ties.
    """
    ranked = record["ranked"]
    names = [e["service"] for e in ranked]
    if true_service not in names:
        raise ValueError("true service not ranked")
    i = names.index(true_service)
    score = ranked[i]["score"]
    if all(e["score"] is None for e in ranked):
        return 1.0 if i < k else 0.0
    if score is None:
        return 0.0
    lo = min(j for j, e in enumerate(ranked) if e["score"] == score)
    hi = max(j for j, e in enumerate(ranked) if e["score"] == score)
    inside = max(0, min(hi, k - 1) - lo + 1)
    return inside / (hi - lo + 1)
