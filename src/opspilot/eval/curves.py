"""Risk-coverage curves, normalized AURC and matched precision (docs/eval/metrics.md §4-§6).

For one arm and model, submitted (ranked) runs are ordered by the arm's rank key, best first. Runs
with an identical key enter together (ties are never split), so the curve has one point per distinct
key. Coverage is always over all N cases, so a curve ends at c_max = n_ranked / N, not at 1.

    risk(c) = risk of the smallest prefix whose coverage is >= c

This is a right-closed step function: risk at the first point is extended back to coverage 0, and
the same rule defines matched precision, so the two agree.

`Item.weight` lets the bootstrap (Stage D) reuse these functions: a resample is a weight per case.
Labels enter only through the `correct` values handed in by `risk_coverage`, which uses
`correctness.row_credit`. The perfect-ranking curve uses labels and is a plot reference only.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping

from .adapters import Answer
from .config import EvalConfig
from .correctness import check_scoring_inputs, row_credit
from .io import Label
from .table import NO_MODEL, RunRow, RunTable

# Numerical slack when comparing two coverages computed as k/N. Not a tunable.
_EPS = 1e-12

TIER = {"accept": 2, "not_sure": 1, "reject": 0}      # metrics.md §5: accept > not_sure > reject
VERDICT_ARMS = ("opspilot", "baro_filter")             # ordered by (tier, score, agent confidence)
RANKER_ARMS = ("baro", "baro_multisource")


@dataclass(frozen=True)
class Item:
    key: tuple                  # rank key, larger = ranked earlier
    correct: float              # correct_i: 0/1, or a fractional tie-aware credit for BARO
    weight: float = 1


@dataclass(frozen=True)
class Point:
    coverage: float             # weight of the prefix / N
    precision: float            # correct weight / weight of the prefix
    n_accepted: float           # weight of the prefix
    n_correct: float

    @property
    def risk(self) -> float:
        return 1.0 - self.precision


@dataclass(frozen=True)
class Curve:
    n: float                    # N: weight of all cases (ranked or not)
    points: tuple[Point, ...]   # one per distinct key, best first; the coverage-0 start has no risk of its own

    @property
    def c_max(self) -> float:
        return self.points[-1].coverage if self.points else 0.0

    @property
    def distinct_keys(self) -> int:
        return len(self.points)


def build_curve(items: Iterable[Item], n: float) -> Curve:
    """Curve of the ranked `items` over `n` cases in all (the cases that are not ranked only enter n)."""
    if n <= 0:
        raise ValueError("n must be positive")
    groups: dict[tuple, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for it in items:
        if it.weight <= 0:
            continue
        g = groups[it.key]
        g[0] += it.weight
        g[1] += it.correct * it.weight
    cum_w = cum_c = 0.0
    pts = []
    for key in sorted(groups, reverse=True):
        w, c = groups[key]
        cum_w += w
        cum_c += c
        pts.append(Point(cum_w / n, cum_c / cum_w, cum_w, cum_c))
    return Curve(n, tuple(pts))


def aurc(curve: Curve, c_cmp: float | None) -> float | None:
    """Mean risk over coverage [0, c_cmp]: the area under the step function divided by c_cmp.
    None (undefined) if c_cmp is missing or not positive, or if the curve does not reach c_cmp
    (its c_max is below it): the case of a bootstrap resample whose c_max falls below the fixed
    c_cmp, which counts as undefined."""
    if c_cmp is None or c_cmp <= 0 or not curve.points or curve.c_max < c_cmp - _EPS:
        return None
    area = prev = 0.0
    for p in curve.points:
        hi = min(p.coverage, c_cmp)
        if hi > prev:
            area += (hi - prev) * p.risk
            prev = hi
        if p.coverage >= c_cmp - _EPS:
            break
    return area / c_cmp


def common_coverage(curves: Iterable[Curve]) -> float | None:
    """c_cmp = min c_max over the curves compared; None if there are none."""
    ms = [c.c_max for c in curves]
    return min(ms) if ms else None


@dataclass(frozen=True)
class MatchedPoint:
    target: float
    realised_coverage: float    # can exceed the target because ties are never split
    precision: float
    n_accepted: float


def matched_precision(curve: Curve, target: float) -> MatchedPoint | None:
    """Precision of the smallest prefix with coverage >= target; None if the curve never reaches it."""
    if not 0 < target <= 1:
        raise ValueError("coverage target must be in (0, 1]")
    for p in curve.points:
        if p.coverage >= target - _EPS:
            return MatchedPoint(target, p.coverage, p.precision, p.n_accepted)
    return None


@dataclass(frozen=True)
class MatchCheck:
    """Whether arms were compared at matched coverage (metrics.md §6)."""
    matched: bool
    spread: float | None        # largest minus smallest realised coverage; None if an arm has none
    tolerance: float
    reason: str | None          # why it is not matched


def check_matched(realised: Mapping[str, float | None], tolerance: float) -> MatchCheck:
    """`realised` maps an arm name to its realised coverage at the target (None: the arm never reaches
    it). Realised coverages that differ by more than `tolerance` make the comparison 'not matched'."""
    missing = sorted(k for k, v in realised.items() if v is None)
    if missing:
        return MatchCheck(False, None, tolerance, f"{', '.join(missing)} never reach the target coverage")
    vals = list(realised.values())
    spread = max(vals) - min(vals) if vals else 0.0
    if spread > tolerance + _EPS:
        return MatchCheck(False, spread, tolerance,
                          f"realised coverages differ by {spread:.4g}, more than the tolerance {tolerance:.4g}")
    return MatchCheck(True, spread, tolerance, None)


def match_flags(comparison: "ModelComparison", config: EvalConfig
                ) -> dict[tuple[str, str | None, str | None, str], MatchCheck]:
    """For one model, whether each other arm was matched to OpsPilot's realised coverage, at c* and
    at c_ops. Keys are (arm, variant, judge_model_key, 'c_star' | 'c_ops'). Reads
    `coverage.match_tolerance` from the config and stops, naming it, if it is unset. Empty if the
    model has no OpsPilot arm to compare against. Computed on the original sample."""
    tol = config.match_tolerance()
    ops = next((a for a in comparison.arms if a.arm == "opspilot" and a.variant is None), None)
    if ops is None:
        return {}
    out = {}
    for a in comparison.arms:
        if a is ops or a.variant is not None or a.curve is None:
            continue
        for target, mine, ref in (("c_star", a.matched_c_star, ops.matched_c_star),
                                  ("c_ops", a.matched_c_ops, ops.matched_c_ops)):
            if target == "c_ops" and comparison.c_ops is None:
                continue
            out[(a.arm, a.variant, a.judge_model_key, target)] = check_matched(
                {a.arm: None if mine is None else mine.realised_coverage,
                 "opspilot": None if ref is None else ref.realised_coverage}, tol)
    return out


@dataclass(frozen=True)
class OperatingPoint:
    """The verdict arm's accept point (§4): accepted precision, coverage and |A|."""
    coverage: float
    precision: float | None     # None ("n/a", never 0) when nothing is accepted
    n_accepted: float


# ---------------------------------------------------------------------------------------------
# rank keys per arm (§5)
# ---------------------------------------------------------------------------------------------

def rank_key(row: RunRow, judge_order: str, *, tier_score_only: bool = False) -> tuple | None:
    """The row's rank key, or None if it is not ranked (abstain). Raises for a row that should have a
    score and has none."""
    if row.decision == "abstain":
        return None
    if row.score is None:
        raise ValueError(f"{row.arm} row for case {row.case_id!r} is ranked but has no score")
    if row.arm in ("agent_alone", "baro", "baro_multisource", "chance"):
        return (row.score,)
    if row.arm == "llm_judge":
        return (TIER[row.decision], row.score) if judge_order == "tier_first" else (row.score,)
    if row.arm in VERDICT_ARMS:
        if tier_score_only:
            return (TIER[row.decision], row.score)
        if row.agent_confidence is None:
            raise ValueError(f"{row.arm} row for case {row.case_id!r} has no agent confidence (R2)")
        return (TIER[row.decision], row.score, row.agent_confidence)
    raise ValueError(f"unknown arm {row.arm!r}")


@dataclass(frozen=True)
class _Series:
    arm: str
    model_key: str
    variant: str | None
    judge_model_key: str | None
    curve: Curve | None
    sensitivity: Curve | None
    operating_point: OperatingPoint | None
    no_curve_reason: str | None


@dataclass(frozen=True)
class ArmResult:
    arm: str
    model_key: str                              # NO_MODEL for BARO, multi-source BARO and chance
    variant: str | None
    judge_model_key: str | None
    curve: Curve | None
    sensitivity: Curve | None                   # (tier, score)-only ordering, verifier arms only
    operating_point: OperatingPoint | None      # arms with a verdict only
    no_curve_reason: str | None
    distinct_keys: int                          # distinct ranking values on the curve (§5)
    aurc: float | None
    aurc_sensitivity: float | None
    matched_c_star: MatchedPoint | None
    matched_c_ops: MatchedPoint | None


@dataclass(frozen=True)
class ModelComparison:
    """The arms of one model, with BARO and chance overlaid, compared over one common range."""
    model_key: str
    c_cmp: float | None                         # min c_max over the arms with a curve (variant None)
    c_star: float
    c_ops: float | None                         # OpsPilot's accept coverage, None if it has no series
    arms: tuple[ArmResult, ...]
    perfect: Curve                              # the agent's diagnoses, all correct ones first (reference)


def _series(rows: list[RunRow], n: int, judge_order: str, answers, labels, valid) -> _Series:
    arm, model_key, variant, jkey = rows[0].arm, rows[0].model_key, rows[0].variant, rows[0].judge_model_key
    credits = {r.case_id: row_credit(r, answers, labels, valid)[0] for r in rows}
    ranked = [r for r in rows if r.decision != "abstain"]

    op = None
    if arm in ("llm_judge",) + VERDICT_ARMS:
        accepted = [r for r in rows if r.decision == "accept"]
        correct = sum(credits[r.case_id].ac1 for r in accepted)
        op = OperatingPoint(len(accepted) / n, correct / len(accepted) if accepted else None, len(accepted))

    if arm in RANKER_ARMS and any(r.score is None for r in ranked):
        return _Series(arm, model_key, variant, jkey, None, None, op,
                       "rank-only ranking: no score, so no score ordering and no curve (metrics.md §5)")

    items = [Item(rank_key(r, judge_order), credits[r.case_id].ac1) for r in ranked]
    sens = None
    if arm in VERDICT_ARMS:
        sens = build_curve([Item(rank_key(r, judge_order, tier_score_only=True), credits[r.case_id].ac1)
                            for r in ranked], n)
    return _Series(arm, model_key, variant, jkey, build_curve(items, n), sens, op, None)


def risk_coverage(table: RunTable, case_ids: Iterable[str], answers: Mapping[str, Answer],
                  labels: Mapping[str, Label], valid: Mapping[str, frozenset[str]],
                  config: EvalConfig) -> list[ModelComparison]:
    """Curves, AURC and matched precision for every model in the table (attempt 1, repeat 1).

    Reads `ranking.judge_order` and `coverage.target` (c*) from the config; an unset c* stops here,
    before anything is computed, because every comparison needs it.
    """
    c_star = config.coverage_target()
    judge_order = config.judge_order()
    cases = list(case_ids)
    check_scoring_inputs(table, cases, labels, valid)
    n = len(cases)

    groups: dict[tuple, list[RunRow]] = defaultdict(list)
    for r in table.primary():
        groups[(r.model_key, r.arm, r.variant, r.judge_model_key)].append(r)
    all_series = [_series(rows, n, judge_order, answers, labels, valid)
                  for _, rows in sorted(groups.items(), key=lambda kv: tuple(map(str, kv[0])))]

    out = []
    for model_key in sorted({s.model_key for s in all_series if s.model_key != NO_MODEL}):
        mine = [s for s in all_series if s.model_key in (model_key, NO_MODEL)]
        c_cmp = common_coverage(s.curve for s in mine if s.variant is None and s.curve is not None)
        ops = [s for s in mine if s.arm == "opspilot" and s.variant is None and s.model_key == model_key]
        c_ops = ops[0].operating_point.coverage if ops else None
        arms = tuple(ArmResult(
            s.arm, s.model_key, s.variant, s.judge_model_key, s.curve, s.sensitivity, s.operating_point,
            s.no_curve_reason, s.curve.distinct_keys if s.curve else 0,
            aurc(s.curve, c_cmp) if s.curve else None,
            aurc(s.sensitivity, c_cmp) if s.sensitivity else None,
            matched_precision(s.curve, c_star) if s.curve else None,
            matched_precision(s.curve, c_ops) if s.curve and c_ops else None) for s in mine)
        perfect_items = []
        for r in table.primary():
            if r.arm == "agent_alone" and r.model_key == model_key and r.status == "submitted":
                c = row_credit(r, answers, labels, valid)[0].ac1
                perfect_items.append(Item((c,), c))
        out.append(ModelComparison(model_key, c_cmp, c_star, c_ops, arms, build_curve(perfect_items, n)))
    return out
