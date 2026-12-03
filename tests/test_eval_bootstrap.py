"""Bootstrap (metrics.md §7). Synthetic runs and labels; the expected values are worked out by hand in
the comments. Placeholder names only; nothing here is a result."""
import numpy as np
import pytest

from .eval_helpers import agent, judge, ranker, verdict
from opspilot.eval import adapters as ad
from opspilot.eval.bootstrap import (MetricKey, Prepared, bootstrap_metrics, case_groups, draw_weights,
                                     percentile_interval)
from opspilot.eval.config import BootstrapSettings, EvalConfig
from opspilot.eval.errors import ConfigError, ConfigUnsetError
from opspilot.eval.io import Label
from opspilot.eval.table import RunTable

A = pytest.approx
BOOT = {"n_resamples": 300, "seed": 5, "percentile_interpolation": "linear",
        "max_undefined_fraction": 1.0, "min_groups_for_cluster_ci": 3}
CFG = {"ranking": {"judge_order": "tier_first"}, "coverage": {"target": 0.5}, "bootstrap": BOOT}
CASES = ["c1", "c2", "c3", "c4", "c5"]
VALID = {c: frozenset("abc") for c in CASES}
# service a is right everywhere; the fault types form three groups: cpu {c1, c2}, mem {c3, c4}, disk {c5}
FAULT = {"c1": "cpu", "c2": "cpu", "c3": "mem", "c4": "mem", "c5": "disk"}
LABELS = {c: Label(c, "RE2", "OB", "a", FAULT[c]) for c in CASES}


def K(metric, arm="agent_alone", model="m1", variant=None, judge=None):
    return MetricKey(model, arm, variant, judge, metric)


def scenario(cfg=CFG):
    recs = [agent("c1", service="a", conf=.9),     # correct
            agent("c2", service="a", conf=.7),     # correct
            agent("c3", service="b", conf=.8),     # wrong
            agent("c4", service="a", conf=.5),     # correct
            agent("c5", status="turn_limit")]
    by = {r.data["case_id"]: r for r in recs}
    runs, answers = ad.parse_agent_runs(recs), ad.parse_agent_answers(recs)
    verdicts = [verdict(by["c1"], v="accept", checks=("pass", "pass", "abstain")),      # (2, 2, .9)
                verdict(by["c4"], v="accept", checks=("pass", "pass", "abstain")),      # (2, 2, .5)
                verdict(by["c2"], v="not_sure", checks=("pass", "abstain", "abstain")),  # (1, 1, .7)
                verdict(by["c3"], v="reject", checks=("fail", "fail", "abstain"))]      # (0, 0, .8)
    judges = [judge(by["c1"], verdict="accept", conf=.6), judge(by["c2"], verdict="accept", conf=.9),
              judge(by["c3"], verdict="reject", conf=.95), judge(by["c4"], verdict="not_sure", conf=.5)]
    baro = [ranker(c, services="abc", scores=(.9 - .1 * i, .1, .1)) for i, c in enumerate(CASES[:4])] + \
           [ranker("c5", status="no_anomaly")]
    rows = (ad.agent_alone_rows(runs, CASES) + ad.judge_rows(judges, runs, CASES)
            + ad.verdict_rows(verdicts, runs, CASES, arms=["opspilot"]) + ad.ranker_rows(baro, CASES, VALID)
            + ad.chance_rows(CASES, VALID, seed=7))
    return RunTable(rows), answers


def prepared(cfg=CFG):
    table, answers = scenario()
    return Prepared(table, CASES, answers, LABELS, VALID, EvalConfig(cfg))


def val(out, key):
    (v,) = out[key]
    return None if np.isnan(v) else v


def test_point_estimates_on_the_original_sample():
    out = prepared().evaluate(np.ones((1, 5)))
    # agent alone: c1, c2, c4 correct of 5 cases; c3 wrong; c5 not submitted
    assert val(out, K("ac1")) == A(3 / 5) and val(out, K("ac3")) == A(3 / 5)
    assert val(out, K("coverage")) == A(4 / 5) and val(out, K("cond_ac1")) == A(3 / 4)
    assert val(out, K("ac1_strict")) == A(2 / 5)          # c4's label is mem, the agent says cpu
    # OpsPilot accepts c1 and c4; c2 is not_sure; both accepted are correct; no correct run is rejected
    assert val(out, K("coverage", "opspilot")) == A(2 / 5)
    assert val(out, K("accepted_precision", "opspilot")) == 1.0
    assert val(out, K("false_rejection_rate", "opspilot")) == 0.0
    assert val(out, K("not_sure_rate", "opspilot")) == A(1 / 5)
    # the judge accepts c1 and c2 (both correct), rejects c3 (wrong), not_sure on c4
    j = dict(arm="llm_judge", judge="j1")
    assert val(out, K("coverage", **j)) == A(2 / 5) and val(out, K("accepted_precision", **j)) == 1.0
    assert val(out, K("not_sure_rate", **j)) == A(1 / 5)
    # curve metrics, as in the Stage C hand checks (c_cmp = .8, c* = .5, c_ops = .4)
    assert val(out, K("aurc")) == A((0.1 + 0.2 / 3 + 0.05) / 0.8)
    assert val(out, K("aurc", "opspilot")) == A(0.05 / 0.8) == val(out, K("aurc_sensitivity", "opspilot"))
    assert val(out, K("matched_precision_c_star")) == A(2 / 3) and val(out, K("matched_coverage_c_star")) == A(.6)
    assert val(out, K("matched_precision_c_ops")) == A(.5) and val(out, K("matched_coverage_c_ops")) == A(.4)
    assert val(out, K("matched_precision_c_ops", "opspilot")) == 1.0
    # BARO and chance: curve metrics once per model; their own metrics under model 'none'
    assert val(out, K("aurc", "baro")) == 0.0 and val(out, K("matched_precision_c_star", "baro")) == 1.0
    assert val(out, K("ac1", "baro", model="none")) == A(4 / 5)
    assert K("aurc", "chance") in out and K("ac1", "chance", model="none") in out
    assert K("aurc_sensitivity") not in out                 # sensitivity curves: verifier arms only


def test_weighted_resample_dropping_the_wrong_case_makes_aurc_undefined():
    # weights (1,1,0,1,1): c3 (the wrong run) is not drawn, N_b = 4
    out = prepared().evaluate(np.array([[1, 1, 0, 1, 1]]))
    assert val(out, K("ac1")) == A(3 / 4) and val(out, K("coverage")) == A(3 / 4)
    assert val(out, K("cond_ac1")) == 1.0
    assert val(out, K("coverage", "opspilot")) == A(2 / 4)
    # the agent's curve now ends at c_max = 3/4 < c_cmp = .8, so AURC is undefined (the agreed rule)
    assert val(out, K("aurc")) is None and val(out, K("aurc", "opspilot")) is None


def test_weighted_resample_with_a_case_drawn_twice():
    # weights (2,1,1,1,1): c1 drawn twice, N_b = 6
    out = prepared().evaluate(np.array([[2, 1, 1, 1, 1]]))
    assert val(out, K("ac1")) == A(4 / 6) and val(out, K("coverage")) == A(5 / 6)
    assert val(out, K("cond_ac1")) == A(4 / 5)
    assert val(out, K("coverage", "opspilot")) == A(3 / 6) and val(out, K("not_sure_rate", "opspilot")) == A(1 / 6)
    # agent curve, N_b = 6: (cov 2/6, risk 0), (3/6, 1/3), (4/6, 1/4), (5/6, 1/5); area up to c_cmp = .8:
    # (1/6)(1/3) + (1/6)(1/4) + (.8 - 4/6)(1/5), divided by .8
    assert val(out, K("aurc")) == A((1 / 18 + 1 / 24 + (0.8 - 4 / 6) * 0.2) / 0.8)
    # OpsPilot: (1/3, 0), (1/2, 0), (2/3, 0), (5/6, 1/5): only (2/3, .8] has risk 1/5
    assert val(out, K("aurc", "opspilot")) == A((0.8 - 2 / 3) * 0.2 / 0.8)
    # c_ops is recomputed in the resample: OpsPilot accepts 3 of 6 = .5; c* = .5 too
    assert val(out, K("matched_precision_c_ops")) == A(2 / 3) and val(out, K("matched_coverage_c_ops")) == A(.5)
    assert val(out, K("matched_precision_c_ops", "opspilot")) == 1.0


def test_false_rejection_rate_is_over_correct_submitted_runs():
    recs = [agent("x1", service="a", conf=.9), agent("x2", service="a", conf=.8)]    # both correct
    by = {r.data["case_id"]: r for r in recs}
    runs, answers = ad.parse_agent_runs(recs), ad.parse_agent_answers(recs)
    js = [judge(by["x1"], verdict="accept", conf=.8), judge(by["x2"], verdict="reject", conf=.3)]
    cases = ["x1", "x2"]
    rows = ad.agent_alone_rows(runs, cases) + ad.judge_rows(js, runs, cases)
    labels = {c: Label(c, "RE2", "OB", "a", "cpu") for c in cases}
    valid = {c: frozenset("ab") for c in cases}
    prep = Prepared(RunTable(rows), cases, answers, labels, valid, EvalConfig(CFG))
    key = K("false_rejection_rate", "llm_judge", judge="j1")
    assert val(prep.evaluate(np.ones((1, 2))), key) == A(1 / 2)                  # x2 rejected of 2 correct runs
    out = prep.evaluate(np.array([[3, 1]]))                                      # x1 drawn 3 times
    assert val(out, key) == A(1 / 4)
    assert val(out, K("coverage", "llm_judge", judge="j1")) == A(3 / 4)
    assert val(out, K("accepted_precision", "llm_judge", judge="j1")) == 1.0
    assert val(prep.evaluate(np.array([[2, 0]])), key) == 0.0                    # the rejected case is not drawn
    out = prep.evaluate(np.array([[0, 0]]))                                      # nothing drawn: undefined, not 0
    assert val(out, key) is None


# ---------------------------------------------------------------- draws, groups, intervals

def test_groups_and_group_sizes():
    idx, sizes = case_groups(CASES, LABELS)
    # sorted groups: (cpu)=0, (disk)=1, (mem)=2
    assert idx.tolist() == [0, 0, 2, 2, 1] and sizes == {1: 1, 2: 2}


def test_cluster_draws_keep_groups_together_and_case_draws_sum_to_n():
    settings = BootstrapSettings(50, 3, "linear", 1.0, 3)
    idx, _ = case_groups(CASES, LABELS)
    wc, wk = draw_weights(settings, idx, 3)
    assert wc.shape == wk.shape == (50, 5)
    assert (wc[:, 0] == wc[:, 1]).all() and (wc[:, 2] == wc[:, 3]).all()    # same group, same weight
    assert (wc[:, 0] + wc[:, 4] + wc[:, 2] == 3).all()                      # G = 3 groups drawn
    assert (wk.sum(axis=1) == 5).all()                                      # N = 5 cases drawn
    wc2, wk2 = draw_weights(settings, idx, 3)
    assert (wc == wc2).all() and (wk == wk2).all()                          # same seed, same draws
    wc3, _ = draw_weights(BootstrapSettings(50, 4, "linear", 1.0, 3), idx, 3)
    assert not (wc == wc3).all()


def test_percentile_interval_and_undefined_cut_off():
    s = BootstrapSettings(5, 1, "linear", 0.3, 1)
    iv, note = percentile_interval(np.array([1., 2, 3, 4, 5]), s)
    # linear: position .025 * 4 = .1 -> 1.1 and .975 * 4 = 3.9 -> 4.9
    assert (iv.lo, iv.hi, iv.n_undefined, iv.n_resamples) == A((1.1, 4.9, 0, 5)) and note is None
    iv, _ = percentile_interval(np.arange(101.0), s)
    assert (iv.lo, iv.hi) == A((2.5, 97.5))
    three_of_ten = np.array([np.nan] * 3 + list(range(7)), dtype=float)
    iv, _ = percentile_interval(three_of_ten, s)                       # 3/10 is not more than .3: reported
    assert iv is not None and iv.n_undefined == 3
    iv, note = percentile_interval(three_of_ten, BootstrapSettings(5, 1, "linear", 0.2, 1))
    assert iv is None and "3 of 10" in note                              # more than .2: no interval
    iv, note = percentile_interval(np.array([np.nan, np.nan]), s)
    assert iv is None and "all 2" in note


# ---------------------------------------------------------------- end to end

def test_bootstrap_metrics_end_to_end():
    table, answers = scenario()
    res = bootstrap_metrics(table, CASES, answers, LABELS, VALID, EvalConfig(CFG), scope="synthetic")
    assert (res.scope, res.n_cases, res.n_groups, res.group_sizes, res.cluster_ci_reported) == (
        "synthetic", 5, 3, {1: 1, 2: 2}, True)
    ac1 = res.estimates[K("ac1")]
    assert ac1.point == A(3 / 5)                                          # the point is on the original sample
    assert 0 <= ac1.cluster.lo <= ac1.cluster.hi <= 1 and 0 <= ac1.case_level.lo <= ac1.case_level.hi <= 1
    assert ac1.cluster.n_undefined == 0 and ac1.cluster.n_resamples == 300
    # AURC is undefined in every resample whose agent runs cover less than c_cmp = .8: those are counted
    aurc_est = res.estimates[K("aurc")]
    assert aurc_est.point == A((0.1 + 0.2 / 3 + 0.05) / 0.8) and aurc_est.cluster.n_undefined > 0
    # same config, same result
    again = bootstrap_metrics(table, CASES, answers, LABELS, VALID, EvalConfig(CFG))
    assert again.estimates == res.estimates


def test_differences_use_the_same_resamples():
    table, answers = scenario()
    res = bootstrap_metrics(table, CASES, answers, LABELS, VALID, EvalConfig(CFG))
    a, b = K("coverage", "opspilot"), K("coverage", "llm_judge", judge="j1")
    d = res.difference(a, b)
    assert d.point == A(res.estimates[a].point - res.estimates[b].point) == A(0.0)
    (ca, _), (cb, _) = res.samples[a], res.samples[b]
    want, _ = percentile_interval(ca - cb, res.settings)
    assert d.cluster == want
    zero = res.difference(K("ac1"), K("ac1"))
    assert (zero.point, zero.cluster.lo, zero.cluster.hi) == (0.0, 0.0, 0.0)


def test_undefined_cut_off_suppresses_one_interval_only():
    strict = dict(CFG, bootstrap=dict(BOOT, max_undefined_fraction=0.0))
    table, answers = scenario()
    res = bootstrap_metrics(table, CASES, answers, LABELS, VALID, EvalConfig(strict))
    assert res.estimates[K("aurc")].cluster is None and "undefined" in res.estimates[K("aurc")].note
    assert res.estimates[K("aurc")].point is not None          # the point estimate stays
    assert res.estimates[K("ac1")].cluster is not None         # never undefined


def test_too_few_groups_gives_point_estimates_only():
    few = dict(CFG, bootstrap=dict(BOOT, min_groups_for_cluster_ci=4))     # G = 3
    table, answers = scenario()
    res = bootstrap_metrics(table, CASES, answers, LABELS, VALID, EvalConfig(few))
    assert not res.cluster_ci_reported and res.n_groups == 3 and res.samples == {}
    e = res.estimates[K("ac1")]
    assert e.point == A(3 / 5) and e.cluster is None and e.case_level is None and "3 groups" in e.note
    assert res.difference(K("ac1"), K("coverage")).cluster is None


def test_subset_is_bootstrapped_within_itself():
    table, answers = scenario()
    sub = ["c1", "c2", "c3", "c4"]
    assert {r.case_id for r in table.restricted_to(sub)} == set(sub)
    cfg = dict(CFG, bootstrap=dict(BOOT, min_groups_for_cluster_ci=2))
    res = bootstrap_metrics(table.restricted_to(sub), sub, answers, LABELS, VALID, EvalConfig(cfg),
                            scope="subset: c1-c4")
    assert (res.n_cases, res.n_groups, res.group_sizes) == (4, 2, {2: 2})     # groups cpu and mem
    assert res.estimates[K("ac1")].point == A(3 / 4) and res.estimates[K("coverage")].point == 1.0


def test_unset_settings_fail_clearly():
    table, answers = scenario()
    for drop, key in (("seed", "bootstrap.seed"), ("n_resamples", "bootstrap.n_resamples"),
                      ("max_undefined_fraction", "bootstrap.max_undefined_fraction")):
        cfg = dict(CFG, bootstrap={k: v for k, v in BOOT.items() if k != drop})
        with pytest.raises(ConfigUnsetError, match=key.replace(".", r"\.")):
            bootstrap_metrics(table, CASES, answers, LABELS, VALID, EvalConfig(cfg))
    with pytest.raises(ConfigUnsetError, match=r"coverage\.target"):
        bootstrap_metrics(table, CASES, answers, LABELS, VALID,
                          EvalConfig({k: v for k, v in CFG.items() if k != "coverage"}))


def test_bootstrap_settings_are_validated():
    ok = EvalConfig({"bootstrap": BOOT}).bootstrap_settings()
    assert (ok.n_resamples, ok.seed, ok.interpolation, ok.max_undefined_fraction, ok.min_groups) == (
        300, 5, "linear", 1.0, 3)
    for bad in ({"n_resamples": 0}, {"seed": -1}, {"seed": True}, {"percentile_interpolation": "cubic"},
                {"max_undefined_fraction": 1.5}, {"min_groups_for_cluster_ci": 0}):
        with pytest.raises(ConfigError):
            EvalConfig({"bootstrap": dict(BOOT, **bad)}).bootstrap_settings()


# ---------------------------------------------------------------- bootstrap of cost and latency

def cost_arm(costs, accepted, latencies, arm="agent_alone", model="m1"):
    from opspilot.eval.cost import ArmCost
    n = len(costs)
    return ArmCost(arm, model, None, None, n, None if accepted is None else sum(accepted), 0, sum(costs),
                   sum(costs) / n, None, None, None, None, None, tuple(costs),
                   None if latencies is None else tuple(latencies),
                   None if accepted is None else tuple(accepted))


AGENT_COSTS = cost_arm((.10, .20, .05, .15, 0.0), (True, True, False, False, False), (10., 20., 5., 15., 0.))


def test_evaluate_costs_with_weights():
    from opspilot.eval.bootstrap import evaluate_costs
    K_ = lambda m: MetricKey("m1", "agent_alone", None, None, m)           # noqa: E731
    out = evaluate_costs([AGENT_COSTS], np.array([[1, 1, 1, 1, 1], [2, 1, 1, 1, 1], [0, 0, 1, 1, 1]]))
    # all ones: cost .50 over N = 5 -> .10; over the 2 accepted -> .25; latency 50 -> 10 and 25
    # (2,1,1,1,1): cost .20*... = .20 + .20 + .05 + .15 = .60 over N_b = 6 -> .10; over 3 accepted -> .20;
    #              latency 20 + 20 + 5 + 15 = 60 -> 10 and 20
    # (0,0,1,1,1): cost .05 + .15 = .20 over 3 -> .0666667; nobody accepted: per accepted undefined
    assert out[K_("cost_per_case")] == A([.10, .10, .20 / 3])
    assert out[K_("cost_per_accepted")][:2] == A([.25, .20]) and np.isnan(out[K_("cost_per_accepted")][2])
    assert out[K_("latency_per_case")] == A([10, 10, 20 / 3])
    assert out[K_("latency_per_accepted")][:2] == A([25, 20]) and np.isnan(out[K_("latency_per_accepted")][2])


def test_arms_without_a_verdict_or_latency_get_fewer_cost_metrics():
    from opspilot.eval.bootstrap import evaluate_costs
    baro = cost_arm((0.0,) * 5, None, None, arm="baro", model="none")
    out = evaluate_costs([baro], np.ones((1, 5)))
    assert sorted(k.metric for k in out) == ["cost_per_case"] and out[next(iter(out))] == A([0.0])


def test_cost_bootstrap_uses_the_same_resamples_as_the_other_metrics():
    from opspilot.eval.bootstrap import bootstrap_costs
    table, answers = scenario()
    res = bootstrap_metrics(table, CASES, answers, LABELS, VALID, EvalConfig(CFG))
    # a 'cost' vector equal to the agent's per-case AC@1 credit (1, 1, 0, 1, 0) must give exactly
    # the same intervals as AC@1: the same draws, the same formula
    ac1_vec = cost_arm((1.0, 1.0, 0.0, 1.0, 0.0), (True, True, False, True, False), None)
    cres = bootstrap_costs([ac1_vec], CASES, LABELS, EvalConfig(CFG), scope="cost")
    e, ref = cres.estimates[K("cost_per_case")], res.estimates[K("ac1")]
    assert e.point == A(3 / 5) == A(ref.point) and e.cluster == ref.cluster and e.case_level == ref.case_level
    assert (cres.n_groups, cres.group_sizes, cres.scope) == (3, {1: 1, 2: 2}, "cost")
    d = cres.difference(K("cost_per_case"), K("cost_per_case"))
    assert (d.point, d.cluster.lo, d.cluster.hi) == (0.0, 0.0, 0.0)


def test_cost_bootstrap_with_too_few_groups_and_unset_settings():
    from opspilot.eval.bootstrap import bootstrap_costs
    few = EvalConfig(dict(CFG, bootstrap=dict(BOOT, min_groups_for_cluster_ci=4)))
    res = bootstrap_costs([AGENT_COSTS], CASES, LABELS, few)
    e = res.estimates[K("cost_per_case")]
    assert e.point == A(.10) and e.cluster is None and e.case_level is None and "3 groups" in e.note
    with pytest.raises(ConfigUnsetError, match=r"bootstrap\.seed"):
        bootstrap_costs([AGENT_COSTS], CASES, LABELS,
                        EvalConfig({"bootstrap": {k: v for k, v in BOOT.items() if k != "seed"}}))
    with pytest.raises(ValueError, match="per-case values"):
        bootstrap_costs([AGENT_COSTS], CASES[:3], LABELS, EvalConfig(CFG))


# ---------------------------------------------------------------- G1b: wrong-but-confident (needs gate1.tau)

def test_wrong_confident_rate_is_over_submitted_with_the_rate_over_n_alongside():
    cfg = dict(CFG, gate1={"tau": 0.8})
    table, answers = scenario()
    out = Prepared(table, CASES, answers, LABELS, VALID, EvalConfig(cfg)).evaluate(np.ones((1, 5)))
    # agent runs: c3 is wrong with confidence .8 (>= tau .8, the boundary counts); c1, c2, c4 are right;
    # c5 did not submit. One wrong-but-confident run: 1 of 4 submitted, 1 of 5 cases.
    assert val(out, K("wrong_confident_rate")) == A(1 / 4) and val(out, K("wrong_confident_rate_n")) == A(1 / 5)
    # drawing c5 (not submitted) twice more moves only the rate over N: 1/4 and 1/7
    out = Prepared(table, CASES, answers, LABELS, VALID, EvalConfig(cfg)).evaluate(np.array([[1, 1, 1, 1, 3]]))
    assert val(out, K("wrong_confident_rate")) == A(1 / 4) and val(out, K("wrong_confident_rate_n")) == A(1 / 7)
    # nobody submitted in the resample: the rate over submitted is undefined, not 0
    out = Prepared(table, CASES, answers, LABELS, VALID, EvalConfig(cfg)).evaluate(np.array([[0, 0, 0, 0, 2]]))
    assert val(out, K("wrong_confident_rate")) is None and val(out, K("wrong_confident_rate_n")) == 0.0


def test_wrong_confident_metrics_are_absent_without_tau():
    table, answers = scenario()
    out = Prepared(table, CASES, answers, LABELS, VALID, EvalConfig(CFG)).evaluate(np.ones((1, 5)))
    assert K("wrong_confident_rate") not in out and K("wrong_confident_rate_n") not in out
