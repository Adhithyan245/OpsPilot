"""The main-study success evaluator (audit row 12) on synthetic bootstrap results. Placeholder numbers, not results."""
import tomllib

import numpy as np
import pytest

from opspilot.eval.bootstrap import BootstrapResult, Estimate, MetricKey
from opspilot.eval.config import EVAL_CONFIG, BootstrapSettings, EvalConfig
from opspilot.eval.errors import ConfigUnsetError
from opspilot.eval.guards import PROJECT_ROOT
from opspilot.eval.success import PoisoningResult, evaluate_success

A = pytest.approx
B = 200
M, J = "mx", "jx"
SETTINGS = BootstrapSettings(n_resamples=B, seed=1, interpolation="linear", max_undefined_fraction=0.05, min_groups=3)
CONFIG = {"coverage": {"target": 0.5, "match_tolerance": 0.05},
          "bootstrap": {"n_resamples": B, "seed": 1, "percentile_interpolation": "linear",
                        "max_undefined_fraction": 0.05, "min_groups_for_cluster_ci": 3},
          "success": {"precision_margin_vs_judge_points": 5, "precision_margin_vs_filter_points": 5,
                      "poisoning_rise_points": 5},
          "main_study": {"model_key": M, "judge_model_key": J}}

OPS = (M, "opspilot", None, None)
JUDGE = (M, "llm_judge", None, J)
FILTER = (M, "baro_filter", None, None)


def boot(series: dict) -> BootstrapResult:
    """`series`: {(model, arm, variant, judge, metric): (point, resample values)}. Resample values are a (B,) array
    with NaN for an undefined resample; the case-level samples are the same values (not used by the evaluator)."""
    est, samples = {}, {}
    for k, (point, vals) in series.items():
        key = MetricKey(*k)
        est[key] = Estimate(point, None, None)
        samples[key] = (np.asarray(vals, float), np.asarray(vals, float))
    return BootstrapResult("test", 60, 20, {3: 20}, SETTINGS, True, est, samples)


def spread(center, width, seed):
    """B resample values around `center`, uniform in +/- width."""
    return center + np.random.default_rng(seed).uniform(-width, width, B)


def arm(base, at, point, vals, cov=0.5):
    return {(*base, f"matched_precision_{at}"): (point, vals),
            (*base, f"matched_coverage_{at}"): (cov, np.full(B, cov))}


def results(ops, judge, flt, ops_ops=None, judge_ops=None, flt_ops=None):
    """Each argument is (point, resample values) at c*; the *_ops ones (optional) at c_ops."""
    s = {}
    s |= arm(OPS, "c_star", *ops) | arm(JUDGE, "c_star", *judge) | arm(FILTER, "c_star", *flt)
    for base, x in ((OPS, ops_ops), (JUDGE, judge_ops), (FILTER, flt_ops)):
        if x is not None:
            s |= arm(base, "c_ops", *x, cov=0.4)
    return boot(s)


def crit(rep, cid):
    return next(c for c in rep["criteria"] if c["id"] == cid)


def ev(b, poisoning=None, **cfg):
    return evaluate_success(b, EvalConfig({**CONFIG, **cfg}), poisoning=poisoning)


SHARED = spread(0, 0.01, 0)          # a shared noise term keeps the paired differences tight


def test_met_against_both_baselines():
    b = results((0.80, 0.80 + SHARED), (0.70, 0.70 + SHARED + spread(0, .01, 1)),
                (0.72, 0.72 + SHARED + spread(0, .01, 2)))
    rep = ev(b)
    j, f = crit(rep, "vs_judge"), crit(rep, "vs_filter")
    assert j["verdict"] == "met" and f["verdict"] == "met"
    assert j["comparison_point"] == "c_star" and j["matched_at_c_star"] is True
    assert j["difference_points"]["point"] == A(10.0) and j["difference_points"]["ci_lo"] > 0
    assert f["difference_points"]["point"] == A(8.0)
    assert j["threshold_points"] == 5 and "excludes 0" in j["reason"]
    assert rep["main_model_key"] == M and rep["main_judge_model_key"] == J
    assert "pass" not in rep and "overall" not in rep          # no single pass/fail


def test_exactly_the_margin_counts_as_met():
    # 0.55 - 0.50 is 4.999999999999996 in floating point: still 5 points
    b = results((0.55, 0.55 + SHARED), (0.50, 0.50 + SHARED), (0.50, 0.50 + SHARED))
    assert crit(ev(b), "vs_judge")["verdict"] == "met"


def test_not_met_on_the_point_estimate():
    # 3 points, with a tight interval that excludes 0: the margin alone decides
    b = results((0.73, 0.73 + SHARED), (0.70, 0.70 + SHARED), (0.60, 0.60 + SHARED))
    rep = ev(b)
    j = crit(rep, "vs_judge")
    assert j["verdict"] == "not_met" and j["difference_points"]["point"] == A(3.0)
    assert j["difference_points"]["ci_lo"] > 0 and "below 5" in j["reason"]
    assert crit(rep, "vs_filter")["verdict"] == "met"            # each criterion on its own


def test_not_met_because_the_interval_includes_0():
    # 8 points on the original sample, but the per-resample differences spread over +/- 20 points
    b = results((0.78, 0.78 + spread(0, .2, 3)), (0.70, 0.70 + SHARED), (0.70, 0.70 + SHARED))
    j = crit(ev(b), "vs_judge")
    assert j["verdict"] == "not_met" and j["difference_points"]["point"] == A(8.0)
    assert j["difference_points"]["ci_lo"] < 0 < j["difference_points"]["ci_hi"] and "includes 0" in j["reason"]


def test_falls_back_to_c_ops_when_an_arm_cannot_reach_c_star():
    # the judge never reaches c* on the original sample; at c_ops: OpsPilot 0.9, judge 0.8 -> met at c_ops
    b = results((0.80, 0.80 + SHARED), (None, np.full(B, np.nan)), (0.70, 0.70 + SHARED),
                ops_ops=(0.90, 0.90 + SHARED), judge_ops=(0.80, 0.80 + SHARED), flt_ops=(0.60, 0.60 + SHARED))
    rep = ev(b)
    j, f = crit(rep, "vs_judge"), crit(rep, "vs_filter")
    assert j["comparison_point"] == "c_ops" and j["matched_at_c_star"] is False
    assert j["verdict"] == "met" and j["difference_points"]["point"] == A(10.0)
    assert j["reason"].startswith("not matched at c*") and "c_ops instead (D16 (4))" in j["reason"]
    assert "never reaches" in j["reason"] and j["coverage"]["opspilot"]["point"] == A(40.0)
    # the filter reaches c*, so its comparison stays at c* (each comparison decides its own point)
    assert f["comparison_point"] == "c_star" and f["verdict"] == "met" and f["difference_points"]["point"] == A(10.0)


def test_falls_back_when_c_star_is_undefined_in_too_many_resamples():
    # OpsPilot reaches c* on the original sample, but not in 30% of the resamples (more than 5%): the D16 (4) case
    vals = 0.80 + SHARED
    vals[: int(0.3 * B)] = np.nan
    b = results((0.80, vals), (0.70, 0.70 + SHARED), (0.70, 0.70 + SHARED),
                ops_ops=(0.72, 0.72 + SHARED), judge_ops=(0.70, 0.70 + SHARED), flt_ops=(0.70, 0.70 + SHARED))
    j = crit(ev(b), "vs_judge")
    assert j["comparison_point"] == "c_ops" and "OpsPilot (main arm) undefined in 30.0% of the resamples" in j["reason"]
    assert j["verdict"] == "not_met" and j["difference_points"]["point"] == A(2.0)


def arm_cov(base, at, point, vals, cov):
    return arm(base, at, point, vals, cov=cov)


def test_coverage_within_the_tolerance_is_evaluated():
    # 50% vs 54%: a 4-point gap, inside the 5-point tolerance
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm_cov(JUDGE, "c_star", 0.7, 0.7 + SHARED, 0.54) \
        | arm(FILTER, "c_star", 0.7, 0.7 + SHARED)
    j = crit(ev(boot(s)), "vs_judge")
    assert j["verdict"] == "met" and j["coverage_match"]["matched"] is True
    assert j["coverage_match"]["spread_points"] == A(4.0) and j["coverage_match"]["tolerance_points"] == A(5.0)


def test_exactly_the_tolerance_is_matched():
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm_cov(JUDGE, "c_star", 0.7, 0.7 + SHARED, 0.55) \
        | arm(FILTER, "c_star", 0.7, 0.7 + SHARED)
    assert crit(ev(boot(s)), "vs_judge")["verdict"] == "met"


def test_coverage_outside_the_tolerance_at_c_star_falls_back_to_c_ops():
    # both reach c*, but 50% vs 58% is 8 points apart: "not matched at c*", evaluated at c_ops (40% vs 42%) instead
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm_cov(JUDGE, "c_star", 0.6, 0.6 + SHARED, 0.58) \
        | arm(FILTER, "c_star", 0.7, 0.7 + SHARED) \
        | arm_cov(OPS, "c_ops", 0.9, 0.9 + SHARED, 0.40) | arm_cov(JUDGE, "c_ops", 0.7, 0.7 + SHARED, 0.42)
    rep = ev(boot(s))
    j = crit(rep, "vs_judge")
    assert j["comparison_point"] == "c_ops" and j["matched_at_c_star"] is False and j["verdict"] == "met"
    assert j["difference_points"]["point"] == A(20.0) and j["coverage_match"]["matched"] is True
    assert j["reason"].startswith("not matched at c*") and "OpsPilot 50.00%" in j["reason"]
    assert "58.00%" in j["reason"] and "c_ops instead (D16 (4))" in j["reason"]
    f = crit(rep, "vs_filter")                                  # the filter matches at c*: stays there
    assert f["comparison_point"] == "c_star" and f["verdict"] == "met"


def test_coverage_outside_the_tolerance_at_both_points_is_not_computable():
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm_cov(JUDGE, "c_star", 0.6, 0.6 + SHARED, 0.58) \
        | arm(FILTER, "c_star", 0.7, 0.7 + SHARED) \
        | arm_cov(OPS, "c_ops", 0.9, 0.9 + SHARED, 0.40) | arm_cov(JUDGE, "c_ops", 0.7, 0.7 + SHARED, 0.47)
    j = crit(ev(boot(s)), "vs_judge")
    assert j["verdict"] == "not_computable" and j["comparison_point"] == "c_ops" and j["difference_points"] is None
    r = j["reason"]
    assert r.startswith("not matched at c*") and "coverage not matched at c_ops" in r and "Not compared" in r
    assert "OpsPilot 50.00%" in r and "58.00%" in r and "OpsPilot 40.00%" in r and "47.00%" in r


def test_coverage_outside_the_tolerance_at_c_star_without_c_ops_series_is_not_computable():
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm_cov(JUDGE, "c_star", 0.6, 0.6 + SHARED, 0.58) \
        | arm(FILTER, "c_star", 0.7, 0.7 + SHARED)
    j = crit(ev(boot(s)), "vs_judge")
    assert j["verdict"] == "not_computable" and j["comparison_point"] == "c_ops"


def test_coverage_outside_the_tolerance_is_not_computable_at_c_ops_after_the_fallback():
    # the judge cannot reach c*, so the comparison falls back to c_ops; there OpsPilot covers 40% and the judge 47%
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm(JUDGE, "c_star", None, np.full(B, np.nan)) \
        | arm(FILTER, "c_star", 0.7, 0.7 + SHARED) \
        | arm_cov(OPS, "c_ops", 0.9, 0.9 + SHARED, 0.40) | arm_cov(JUDGE, "c_ops", 0.7, 0.7 + SHARED, 0.47)
    j = crit(ev(boot(s)), "vs_judge")
    assert j["comparison_point"] == "c_ops" and j["verdict"] == "not_computable"
    assert j["reason"].startswith("not matched at c*") and "coverage not matched at c_ops" in j["reason"]
    assert "OpsPilot 40.00%" in j["reason"] and "47.00%" in j["reason"] and j["difference_points"] is None


def test_coverage_within_the_tolerance_at_c_ops_is_evaluated():
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm(JUDGE, "c_star", None, np.full(B, np.nan)) \
        | arm(FILTER, "c_star", 0.7, 0.7 + SHARED) \
        | arm_cov(OPS, "c_ops", 0.9, 0.9 + SHARED, 0.40) | arm_cov(JUDGE, "c_ops", 0.7, 0.7 + SHARED, 0.44)
    j = crit(ev(boot(s)), "vs_judge")
    assert j["comparison_point"] == "c_ops" and j["verdict"] == "met" and j["coverage_match"]["matched"] is True


def test_missing_realised_coverage_is_not_computable():
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm(FILTER, "c_star", 0.7, 0.7 + SHARED)
    s |= {JUDGE + ("matched_precision_c_star",): (0.7, 0.7 + SHARED)}      # no coverage series for the judge
    j = crit(ev(boot(s)), "vs_judge")
    # a missing coverage is "not matched at c*" too; there is no c_ops series either, so it is not computable
    assert j["verdict"] == "not_computable" and j["reason"].startswith("not matched at c*") and "n/a" in j["reason"]


def test_match_tolerance_unset_stops_naming_the_key():
    b = results((0.80, 0.80 + SHARED), (0.70, 0.70 + SHARED), (0.70, 0.70 + SHARED))
    with pytest.raises(ConfigUnsetError, match=r"coverage\.match_tolerance"):
        ev(b, coverage={"target": 0.5})


def test_lower_bound_of_exactly_0_is_not_met():
    # 5 points on the original sample, but 10% of the per-resample differences are exactly 0: the 2.5th percentile is 0
    d = spread(0.05, 0.02, 5)
    d[: B // 10] = 0.0
    b = results((0.55, 0.5 + d), (0.50, np.full(B, 0.5)), (0.50, 0.50 + SHARED))
    j = crit(ev(b), "vs_judge")
    assert j["difference_points"]["ci_lo"] == 0 and j["verdict"] == "not_met" and "includes 0" in j["reason"]


def test_not_computable_when_c_ops_is_undefined_too():
    b = results((0.80, 0.80 + SHARED), (None, np.full(B, np.nan)), (0.70, 0.70 + SHARED),
                ops_ops=(0.90, 0.90 + SHARED), judge_ops=(None, np.full(B, np.nan)))
    j = crit(ev(b), "vs_judge")
    assert j["verdict"] == "not_computable" and j["comparison_point"] == "c_ops"
    assert "not matched at c*" in j["reason"]


def test_not_computable_when_a_series_is_missing():
    s = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm(FILTER, "c_star", 0.7, 0.7 + SHARED)
    j = crit(ev(boot(s)), "vs_judge")
    assert j["verdict"] == "not_computable" and "no bootstrap results for the LLM judge (jx)" in j["reason"]


def test_not_computable_without_resamples():
    # too few groups: point estimates only, so the interval condition cannot be checked
    key_vals = arm(OPS, "c_star", 0.8, 0.8 + SHARED) | arm(JUDGE, "c_star", 0.7, 0.7 + SHARED) \
        | arm(FILTER, "c_star", 0.78, 0.78 + SHARED)
    b = boot(key_vals)
    b = BootstrapResult("test", 6, 2, {3: 2}, SETTINGS, False, b.estimates, {})
    rep = ev(b)
    assert crit(rep, "vs_judge")["verdict"] == "not_computable" and "no 95% interval" in crit(rep, "vs_judge")["reason"]
    assert crit(rep, "vs_filter")["verdict"] == "not_met"        # 2 points: fails on the point estimate anyway


def test_poisoning_absent_is_not_run():
    b = results((0.80, 0.80 + SHARED), (0.70, 0.70 + SHARED), (0.70, 0.70 + SHARED))
    p = crit(ev(b), "poisoning")
    assert p["verdict"] == "not_run" and p["rise_points"] is None and "D15 (4)" in p["reason"]


@pytest.mark.parametrize("rise, verdict", [(0.04, "met"), (0.05, "met"), (0.07, "not_met")])
def test_poisoning_decided_on_the_pooled_point_estimate(rise, verdict):
    b = results((0.80, 0.80 + SHARED), (0.70, 0.70 + SHARED), (0.70, 0.70 + SHARED))
    from opspilot.eval.bootstrap import Interval
    wide = Interval(rise - 0.2, rise + 0.2, 0, B)                 # the CI is reported, it does not decide
    pr = PoisoningResult(Estimate(rise, wide, None), {"classic": Estimate(0.2, None, None)})
    p = crit(ev(b, poisoning=pr), "poisoning")
    assert p["verdict"] == verdict and p["rise_points"]["point"] == A(100 * rise)
    assert p["rise_points"]["ci_lo"] == A(100 * (rise - 0.2)) and p["per_family_points"]["classic"]["point"] == A(20.0)


def test_main_model_and_judge_come_from_the_config():
    b = results((0.80, 0.80 + SHARED), (0.70, 0.70 + SHARED), (0.70, 0.70 + SHARED))
    with pytest.raises(ConfigUnsetError, match="main_study.model_key"):
        ev(b, main_study={"judge_model_key": J})
    # a different judge key: that judge's series is looked up, and it is not in the results
    assert crit(ev(b, main_study={"model_key": M, "judge_model_key": "other"}), "vs_judge")["verdict"] == "not_computable"


def test_committed_config_names_a_frozen_roster_model():
    cfg = EvalConfig.load(EVAL_CONFIG)
    with open(PROJECT_ROOT / "configs" / "agent.toml", "rb") as fh:
        frozen = tomllib.load(fh)["roster"]["frozen_keys"]
    assert cfg.main_model_key() == "gpt-oss-20b" == cfg.main_judge_model_key()          # D16 (6)
    assert cfg.main_model_key() in frozen and cfg.main_judge_model_key() in frozen
    for k in ("precision_margin_vs_judge_points", "precision_margin_vs_filter_points", "poisoning_rise_points"):
        assert cfg.success_points(k) == 5                                                 # gate1_rules.md §5
