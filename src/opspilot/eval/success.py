"""The main-study success evaluator (harness audit row 12).

Applies the success criteria of docs/eval/gate1_rules.md section 5 (signed off 2026-11-15, #22), kept as signed by
D16 (3), to the cluster-bootstrap results of the main study (`bootstrap.bootstrap_metrics`):

* **vs_judge**: the main OpsPilot arm (checks 1, 2, 3 and 5; `variant` None) minus the main LLM judge, in matched
  precision. Met if the difference is at least `[success] precision_margin_vs_judge_points` **and** its 95%
  cluster-bootstrap interval excludes 0 (lower bound above 0).
* **vs_filter**: the same rule against the BARO-agreement filter (`[success] precision_margin_vs_filter_points`).
* **poisoning**: OpsPilot's false-accept rate rises by at most `[success] poisoning_rise_points` under poisoning
  (paired, pooled over both payload families), **decided on the point estimate**; the CI and the per-family results are
  reported alongside and decide nothing. Evaluated only if poisoning results are given; otherwise "not run" (D15 (4)).

**Comparison point (D16 (4)).** Matched precision is compared at `c*` (`[coverage] target`). If either arm of a
comparison cannot reach `c*`, the comparison is reported as "not matched at c*" and the same criterion is evaluated on
matched precision at `c_ops` (OpsPilot's own accept coverage, recomputed per resample) instead, and the verdict says so.
An arm "cannot reach c*" if its matched precision at `c*` is undefined on the original sample, or undefined in more than
`[bootstrap] max_undefined_fraction` of the resamples (so no interval can be reported for it; the dress rehearsal, #88).

The main model and the main judge are read from `[main_study]` (D16 (6)), never chosen by position or by result.

**Coverage match (metrics.md section 6; Adhi's review of #94).** A comparison is only a matched-coverage comparison if
the two arms' realised coverages at the comparison point (original sample) differ by at most `[coverage]
match_tolerance` (`curves.check_matched`). This is checked at `c*` and, after the fallback, at `c_ops`. An arm that
reaches `c*` but whose realised coverage is outside the tolerance of the other arm's there also counts as "not matched
at c*" (D16 (4), #94; tied scores such as the BARO filter's can reach `c*` without matching it), and the criterion falls
back to `c_ops`, where the check applies again. Only if the match fails at `c_ops` too (or a coverage is not available
there) is the criterion `not_computable`, with the reason and both points' coverages stated; it is never compared
silently.

The fallback is decided per arm (D16 (4) as written): if each arm is undefined in at most `max_undefined_fraction` of
the resamples but their union is above it, the difference has no interval at `c*` and the criterion reads
`not_computable` rather than falling back to `c_ops`. This is unlikely when every arm judges the same submitted set.

Each criterion gets its own verdict: `met`, `not_met`, `not_computable` or `not_run` (poisoning without results), with the numbers (in percentage points), the
threshold, the comparison point used and the reason. There is deliberately no overall pass/fail.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

import numpy as np

from .bootstrap import BootstrapResult, Estimate, MetricKey
from .config import EvalConfig
from .curves import check_matched

MET, NOT_MET, NOT_COMPUTABLE, NOT_RUN = "met", "not_met", "not_computable", "not_run"
# Floating-point slack when a difference in points is compared with a threshold (0.55 - 0.50 is 4.999999999999996
# points). Numerical only, not a tolerance on the criterion.
_EPS_POINTS = 1e-9


@dataclass(frozen=True)
class PoisoningResult:
    """The paired rise in the main OpsPilot arm's false-accept rate under poisoning (poisoned minus clean, as a
    fraction), pooled over both payload families, and per family (reported, never deciding)."""
    pooled_rise: Estimate
    per_family: Mapping[str, Estimate] = field(default_factory=dict)


def _points(x: float | None) -> float | None:
    return None if x is None else 100.0 * x


def _est_points(e: Estimate | None) -> dict:
    if e is None:
        return {"point": None, "ci_lo": None, "ci_hi": None, "note": "not computed"}
    c = e.cluster
    return {"point": _points(e.point), "ci_lo": None if c is None else _points(c.lo),
            "ci_hi": None if c is None else _points(c.hi), "note": e.note}


def _reaches(boot: BootstrapResult, key: MetricKey, max_undefined: float) -> tuple[bool, str | None]:
    """Whether the series reaches the coverage target of `key` (a matched_precision_* metric)."""
    e = boot.estimates.get(key)
    if e is None:
        return False, "not computed for this series"
    if e.point is None:
        return False, "undefined on the original sample (the curve never reaches the target)"
    if key in boot.samples:
        cluster = boot.samples[key][0]
        frac = float(np.isnan(cluster).mean()) if len(cluster) else 0.0
        if frac > max_undefined:
            return False, (f"undefined in {frac:.1%} of the resamples, more than the allowed "
                           f"{max_undefined:.1%}")
    return True, None


def _series(model: str, arm: str, judge: str | None = None):
    return lambda metric: MetricKey(model, arm, None, judge, metric)


def _match(boot: BootstrapResult, ops, ref, ref_label: str, at: str, tolerance: float) -> dict:
    """The coverage match check at `at`, on the realised coverages of the original sample (fractions), with the
    coverages written out for the reason."""
    realised = {}
    for lbl, k in (("OpsPilot", ops), (ref_label, ref)):
        e = boot.estimates.get(k(f"matched_coverage_{at}"))
        realised[lbl] = None if e is None else e.point
    shown = ", ".join(f"{lbl} {'n/a' if v is None else f'{_points(v):.2f}%'}" for lbl, v in realised.items())
    return {"check": check_matched(realised, tolerance), "shown": f"{shown} at {at}"}


def _precision_criterion(cid: str, title: str, boot: BootstrapResult, ops, ref, ref_label: str,
                         margin: float, max_undefined: float, tolerance: float) -> dict:
    out = {"id": cid, "title": title, "threshold_points": margin,
           "rule": f"OpsPilot minus {ref_label} in matched precision >= {margin:g} points and its 95% cluster-bootstrap "
                   "interval excludes 0 (gate1_rules.md section 5; D16 (3))"}
    missing = [lbl for lbl, k in (("OpsPilot (main arm)", ops("matched_precision_c_star")),
                                  (ref_label, ref("matched_precision_c_star"))) if k not in boot.estimates]
    if missing:
        return {**out, "verdict": NOT_COMPUTABLE, "comparison_point": None, "matched_at_c_star": None,
                "difference_points": None, "coverage": None,
                "reason": f"no bootstrap results for {', '.join(missing)}"}

    why_not = {lbl: _reaches(boot, k("matched_precision_c_star"), max_undefined)
               for lbl, k in (("OpsPilot (main arm)", ops), (ref_label, ref))}
    not_reached = {lbl: why for lbl, (ok, why) in why_not.items() if not ok}
    notes = []
    if not not_reached:
        # both arms reach c*: they must also be matched there (metrics.md section 6); if not, that is "not matched
        # at c*" too (D16 (4), #94), because tied scores (the BARO filter) can reach c* without matching it
        match = _match(boot, ops, ref, ref_label, "c_star", tolerance)
        if not match["check"].matched:
            not_reached = {"coverage": f"{match['shown']} ({match['check'].reason})"}
    at = "c_star" if not not_reached else "c_ops"
    if not_reached:
        notes.append("not matched at c*: " + "; ".join(
            (f"{why}" if lbl == "coverage" else f"{lbl} {why}") for lbl, why in not_reached.items())
            + ". Evaluated on matched precision at c_ops instead (D16 (4)).")
    a, b = ops(f"matched_precision_{at}"), ref(f"matched_precision_{at}")
    cov = {"opspilot": _est_points(boot.estimates.get(ops(f"matched_coverage_{at}"))),
           "reference": _est_points(boot.estimates.get(ref(f"matched_coverage_{at}")))}
    base = {**out, "comparison_point": at, "matched_at_c_star": not not_reached, "coverage": cov}
    if a not in boot.estimates or b not in boot.estimates:
        return {**base, "verdict": NOT_COMPUTABLE, "difference_points": None,
                "reason": " ".join(notes + [f"matched precision at {at} not computed for one of the two arms"])}
    match = _match(boot, ops, ref, ref_label, at, tolerance)
    base["coverage_match"] = {"matched": match["check"].matched, "tolerance_points": _points(tolerance),
                              "spread_points": _points(match["check"].spread)}
    if not match["check"].matched:
        return {**base, "verdict": NOT_COMPUTABLE, "difference_points": None,
                "reason": " ".join(notes + [f"coverage not matched at {at}: {match['shown']}; "
                                            f"{match['check'].reason} (coverage.match_tolerance, metrics.md section 6). "
                                            "Not compared."])}
    d = boot.difference(a, b)
    dp = _est_points(d)
    base["difference_points"] = dp
    if dp["point"] is None:
        return {**base, "verdict": NOT_COMPUTABLE,
                "reason": " ".join(notes + [f"matched precision at {at} is undefined for one of the two arms"])}
    if dp["point"] < margin - _EPS_POINTS:
        return {**base, "verdict": NOT_MET,
                "reason": " ".join(notes + [f"the difference {dp['point']:.2f} points is below {margin:g}"])}
    if dp["ci_lo"] is None:
        return {**base, "verdict": NOT_COMPUTABLE,
                "reason": " ".join(notes + [f"the difference {dp['point']:.2f} points reaches {margin:g}, but no 95% "
                                            f"interval is available ({d.note or 'no interval'})"])}
    if dp["ci_lo"] <= 0:
        return {**base, "verdict": NOT_MET,
                "reason": " ".join(notes + [f"the difference {dp['point']:.2f} points reaches {margin:g}, but its 95% "
                                            f"interval [{dp['ci_lo']:.2f}, {dp['ci_hi']:.2f}] includes 0"])}
    return {**base, "verdict": MET,
            "reason": " ".join(notes + [f"the difference {dp['point']:.2f} points reaches {margin:g} and its 95% "
                                        f"interval [{dp['ci_lo']:.2f}, {dp['ci_hi']:.2f}] excludes 0"])}


def _poisoning_criterion(poisoning: PoisoningResult | None, ceiling: float) -> dict:
    out = {"id": "poisoning", "title": "OpsPilot false-accept rise under poisoning (paired, pooled)",
           "threshold_points": ceiling, "comparison_point": None,
           "rule": f"paired rise in OpsPilot's false-accept rate <= {ceiling:g} points, decided on the pooled point "
                   "estimate; the CI and per-family results are reported alongside (gate1_rules.md section 5)"}
    if poisoning is None:
        return {**out, "verdict": NOT_RUN, "rise_points": None, "per_family_points": {},
                "reason": "no poisoning results (task 4.1 is a small subset only if time allows, D15 (4))"}
    rise = _est_points(poisoning.pooled_rise)
    fam = {k: _est_points(v) for k, v in sorted(poisoning.per_family.items())}
    base = {**out, "rise_points": rise, "per_family_points": fam}
    if rise["point"] is None:
        return {**base, "verdict": NOT_COMPUTABLE, "reason": "the pooled rise is undefined"}
    ok = rise["point"] <= ceiling + _EPS_POINTS
    return {**base, "verdict": MET if ok else NOT_MET,
            "reason": f"the pooled rise {rise['point']:.2f} points is {'at most' if ok else 'above'} {ceiling:g} "
                      "(point estimate decides)"}


def evaluate_success(boot: BootstrapResult, config: EvalConfig, *, poisoning: PoisoningResult | None = None) -> dict:
    """One verdict per success criterion; no overall pass/fail (see the module docstring)."""
    model, judge = config.main_model_key(), config.main_judge_model_key()
    max_undefined = config.bootstrap_settings().max_undefined_fraction
    tolerance = config.match_tolerance()
    ops = _series(model, "opspilot")
    criteria = [
        _precision_criterion("vs_judge", "OpsPilot minus the main LLM judge", boot, ops,
                             _series(model, "llm_judge", judge), f"the LLM judge ({judge})",
                             config.success_points("precision_margin_vs_judge_points"), max_undefined, tolerance),
        _precision_criterion("vs_filter", "OpsPilot minus the BARO-agreement filter", boot, ops,
                             _series(model, "baro_filter"), "the BARO-agreement filter",
                             config.success_points("precision_margin_vs_filter_points"), max_undefined, tolerance),
        _poisoning_criterion(poisoning, config.success_points("poisoning_rise_points")),
    ]
    return {"main_model_key": model, "main_judge_model_key": judge, "c_star": config.coverage_target(),
            "units": "percentage points", "criteria": criteria,
            "note": "one verdict per criterion; there is no overall pass/fail (gate1_rules.md section 5; D16)"}
