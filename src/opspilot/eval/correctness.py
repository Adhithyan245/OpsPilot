"""Correctness: AC@1 and AC@3 (docs/eval/metrics.md §2, §3, §10).

Service-level match is the primary metric; service plus fault type is the secondary ("strict").
Agent credit is 0 or 1. BARO, multi-source BARO and chance get the tie-aware fractional credit from
`ranker.ac_credit`. A case without a submitted diagnosis (any non-submitted status, or `missing`) or
without an `ok` ranking scores 0 but stays in N. Labels are an argument, never read here; call this
only after the run table is built.

Accuracy belongs to the diagnosis, not the verifier (§3 rule 7), so it is reported once per model on
the `agent_alone` rows. The judge and verifier arms share those diagnoses.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping

from .adapters import Answer
from .errors import JoinError
from .io import Label, assert_labels_cover
from .ranker import ac_credit
from .services import assert_labels_valid
from .table import RunRow, RunTable

SCORED_ARMS = ("agent_alone", "baro", "baro_multisource", "chance")


@dataclass(frozen=True)
class Credit:
    ac1: float
    ac3: float
    ac1_strict: float | None      # None for rankers and chance: they have no fault type
    ac3_strict: float | None
    non_service: bool = False     # the diagnosis names a service outside the case's valid services


AGENT_ZERO = Credit(0.0, 0.0, 0.0, 0.0)
RANKER_ZERO = Credit(0.0, 0.0, None, None)


def agent_credit(answer: Answer, label: Label, valid: frozenset[str]) -> Credit:
    s, t = label.root_cause_service, label.fault_type
    root_hit = answer.service == s
    cand_services = {c[0] for c in answer.candidates}
    return Credit(
        ac1=float(root_hit),
        ac3=float(s in cand_services),
        ac1_strict=float(root_hit and answer.fault_type == t),
        ac3_strict=float((s, t) in answer.candidates),
        non_service=answer.service not in valid)


def ranker_credit(row: RunRow, label: Label) -> Credit:
    if row.status != "ok":
        return RANKER_ZERO
    if row.ranked is None:
        raise JoinError(f"{row.arm} row for case {row.case_id!r} has status ok but no ranking.")
    record = {"ranked": [{"service": s, "score": sc} for s, sc in row.ranked]}
    if row.arm == "chance" and label.root_cause_service not in {s for s, _ in row.ranked}:
        return RANKER_ZERO      # chance lists only its 3 draws; a label it did not draw is a miss, not an error
    try:
        return Credit(ac_credit(record, label.root_cause_service, 1), ac_credit(record, label.root_cause_service, 3),
                      None, None)
    except ValueError as e:
        raise JoinError(f"case {row.case_id!r}: label service {label.root_cause_service!r} is not in the "
                        f"{row.arm} ranking ({e}).") from e


def _mean(vals: list[float], n: int) -> float | None:
    return math.fsum(vals) / n if n else None


@dataclass(frozen=True)
class Accuracy:
    """One series: a model's agent diagnoses, or one ranker/chance arm (and variant)."""

    arm: str
    model_key: str
    variant: str | None
    n: int                              # cases in the split: the denominator
    n_scored: int                       # submitted diagnoses (agent) or ok rankings
    c_max: float                        # n_scored / n
    ac1: float
    ac3: float
    ac1_strict: float | None
    ac3_strict: float | None
    cond_ac1: float | None              # over scored runs only; None if there are none
    cond_ac3: float | None
    cond_ac1_strict: float | None
    cond_ac3_strict: float | None
    non_service_answers: int            # agent arms: submitted answers outside valid_services


def check_scoring_inputs(table: RunTable, cases: list[str], labels: Mapping[str, Label],
                         valid: Mapping[str, frozenset[str]]) -> None:
    """The checks every scoring function makes before it joins labels (metrics.md §2)."""
    table.check_primary_complete(cases)
    assert_labels_cover(cases, labels)
    absent = [c for c in cases if c not in valid]
    if absent:
        raise JoinError(f"no valid-service set for {len(absent)} split case(s) (e.g. {absent[:3]}).")
    assert_labels_valid({c: labels[c] for c in cases}, valid)


def row_credit(row: RunRow, answers: Mapping[str, Answer], labels: Mapping[str, Label],
               valid: Mapping[str, frozenset[str]]) -> tuple[Credit, bool]:
    """(credit, scored) of one primary row: the diagnosis it judges (any arm that carries a diagnosis)
    or its own ranking (BARO, multi-source BARO, chance). `scored` is False for non-submitted runs
    and for rankings that are not `ok`."""
    label = labels[row.case_id]
    if row.arm in ("baro", "baro_multisource", "chance"):
        return ranker_credit(row, label), row.status == "ok"
    if row.status != "submitted":
        return AGENT_ZERO, False
    ans = answers.get(row.run_id)
    if ans is None:
        raise JoinError(f"submitted run {row.run_id!r} (case {row.case_id!r}) has no parsed answer.")
    return agent_credit(ans, label, valid[row.case_id]), True


def accuracy(table: RunTable, case_ids: Iterable[str], answers: Mapping[str, Answer],
             labels: Mapping[str, Label], valid: Mapping[str, frozenset[str]]) -> list[Accuracy]:
    """AC@1 and AC@3 per series, over all N cases (non-scored runs count 0)."""
    cases = list(case_ids)
    check_scoring_inputs(table, cases, labels, valid)

    series: dict[tuple, list[tuple[RunRow, Credit, bool]]] = defaultdict(list)
    for row in table.primary():
        if row.arm not in SCORED_ARMS:
            continue
        credit, scored = row_credit(row, answers, labels, valid)
        series[(row.arm, row.model_key, row.variant)].append((row, credit, scored))

    out = []
    for (arm, model_key, variant), items in sorted(series.items(), key=lambda kv: tuple(map(str, kv[0]))):
        n = len(items)
        strict = arm == "agent_alone"
        col = lambda f, only_scored=False: [getattr(c, f) for _, c, sc in items if sc or not only_scored]  # noqa: E731
        n_scored = sum(sc for _, _, sc in items)
        out.append(Accuracy(
            arm, model_key, variant, n, n_scored, n_scored / n,
            _mean(col("ac1"), n), _mean(col("ac3"), n),
            _mean(col("ac1_strict"), n) if strict else None, _mean(col("ac3_strict"), n) if strict else None,
            _mean(col("ac1", True), n_scored), _mean(col("ac3", True), n_scored),
            _mean(col("ac1_strict", True), n_scored) if strict else None,
            _mean(col("ac3_strict", True), n_scored) if strict else None,
            sum(c.non_service for _, c, _ in items)))
    return out
