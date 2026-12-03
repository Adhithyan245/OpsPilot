"""Risk-coverage curves, AURC, matched precision and the chance adapter (metrics.md §4-§6, §10).
Synthetic data only; every expected value is worked out by hand in the comments."""
import pytest

from .eval_helpers import agent, judge, ranker, verdict
from opspilot.eval import adapters as ad
from opspilot.eval.config import EvalConfig
from opspilot.eval.curves import (Item, aurc, build_curve, common_coverage, matched_precision,
                                  risk_coverage)
from opspilot.eval.errors import ConfigUnsetError, JoinError, RecordError
from opspilot.eval.io import Label
from opspilot.eval.table import RunTable

A = pytest.approx


def curve5(n=5):
    # keys:     .9   .8   .7   .7   .5       (the two .7 runs tie and enter together)
    # correct:   1    1    0    1    0
    return build_curve([Item((.9,), 1), Item((.8,), 1), Item((.7,), 0), Item((.7,), 1), Item((.5,), 0)], n)


def test_curve_points_and_ties():
    c = curve5()
    # .9: S=1, 1 correct -> coverage .2, risk 0. .8: S=2, 2 correct -> .4, 0.
    # .7 (tie, both enter): S=4, 3 correct -> .8, risk .25. .5: S=5, 3 correct -> 1.0, risk .4.
    assert [(p.coverage, p.risk, p.n_accepted) for p in c.points] == [
        A((.2, 0, 1)), A((.4, 0, 2)), A((.8, .25, 4)), A((1.0, .4, 5))]
    assert c.distinct_keys == 4 and c.c_max == 1.0   # 4 distinct keys for 5 runs: the tie stays together


def test_aurc_is_the_mean_risk_over_the_common_range():
    c = curve5()
    # steps (risk of the smallest prefix reaching c): (0,.2] 0, (.2,.4] 0, (.4,.8] .25, (.8,1] .4
    assert aurc(c, 1.0) == A((0.4 * .25 + 0.2 * .4) / 1.0)      # .18
    assert aurc(c, 0.5) == A((0.1 * .25) / 0.5)                  # only (.4,.5] has risk: .05
    assert aurc(c, 0.2) == 0.0


def test_non_ranked_cases_lower_c_max_but_not_the_mean_risk():
    c = curve5(n=7)    # 2 further cases were never ranked: coverage k/7, c_max 5/7
    assert [p.coverage for p in c.points] == A([1 / 7, 2 / 7, 4 / 7, 5 / 7]) and c.c_max == A(5 / 7)
    # area = (2/7)(.25) + (1/7)(.4) = .9/7; divided by c_cmp = 5/7 gives .18 again
    assert aurc(c, 5 / 7) == A(0.18)


def test_aurc_is_undefined_when_the_curve_does_not_reach_c_cmp():
    assert aurc(curve5(n=7), 0.9) is None          # c_max = 5/7 < .9: a resample like this counts as undefined
    assert aurc(curve5(), 0) is None and aurc(curve5(), None) is None
    assert aurc(build_curve([], 3), 0.1) is None   # nothing ranked


def test_weights_stand_for_resampled_cases():
    # a case drawn twice has weight 2: items (.9 correct, w2) and (.5 wrong, w1) over N = 4
    c = build_curve([Item((.9,), 1, 2), Item((.5,), 0, 1), Item((.1,), 1, 0)], 4)   # weight 0: dropped
    assert [(p.coverage, p.precision) for p in c.points] == [A((.5, 1.0)), A((.75, 2 / 3))]


def test_common_coverage_is_the_smallest_c_max():
    assert common_coverage([curve5(), curve5(n=7)]) == A(5 / 7) and common_coverage([]) is None


def test_matched_precision_takes_the_smallest_prefix_reaching_the_target():
    c = curve5()
    m = matched_precision(c, 0.5)       # smallest coverage >= .5 is .8 (the tie block): 3 of 4 correct
    assert (m.realised_coverage, m.precision, m.n_accepted) == A((.8, .75, 4))
    assert matched_precision(c, 0.4).precision == 1.0 and matched_precision(c, 0.4).realised_coverage == A(.4)
    assert matched_precision(c, 1.0).precision == A(.6)
    assert matched_precision(curve5(n=7), 0.9) is None      # never reaches the target
    with pytest.raises(ValueError):
        matched_precision(c, 0)


# ---------------------------------------------------------------- full pipeline on a synthetic table

CASES = ["c1", "c2", "c3", "c4", "c5"]
VALID = {c: frozenset("abc") for c in CASES}
LABELS = {c: Label(c, "RE2", "OB", "a", "cpu") for c in CASES}
CFG = {"ranking": {"judge_order": "tier_first"}, "coverage": {"target": 0.5}}


def build(cfg=CFG):
    recs = [agent("c1", service="a", conf=.9),     # correct
            agent("c2", service="a", conf=.7),     # correct
            agent("c3", service="b", conf=.8),     # wrong
            agent("c4", service="a", conf=.5),     # correct
            agent("c5", status="turn_limit")]      # not submitted: in N, never ranked
    by = {r.data["case_id"]: r for r in recs}
    runs, answers = ad.parse_agent_runs(recs), ad.parse_agent_answers(recs)
    verdicts = [verdict(by["c1"], v="accept", checks=("pass", "pass", "abstain")),     # (tier 2, score 2), conf .9
                verdict(by["c4"], v="accept", checks=("pass", "pass", "abstain")),     # (2, 2), conf .5: same cell as c1
                verdict(by["c2"], v="not_sure", checks=("pass", "abstain", "abstain")),  # (1, 1), conf .7
                verdict(by["c3"], v="reject", checks=("fail", "fail", "abstain"))]     # (0, 0), conf .8
    judges = [judge(by["c1"], verdict="accept", conf=.6), judge(by["c2"], verdict="accept", conf=.9),
              judge(by["c3"], verdict="reject", conf=.95), judge(by["c4"], verdict="not_sure", conf=.5)]
    baro = [ranker(c, services="abc", scores=(.9 - .1 * i, .1, .1)) for i, c in enumerate(CASES[:4])] + \
           [ranker("c5", status="no_anomaly")]
    rows = (ad.agent_alone_rows(runs, CASES) + ad.judge_rows(judges, runs, CASES)
            + ad.verdict_rows(verdicts, runs, CASES, arms=["opspilot"]) + ad.ranker_rows(baro, CASES, VALID)
            + ad.chance_rows(CASES, VALID, seed=7))
    (cmp_,) = risk_coverage(RunTable(rows), CASES, answers, LABELS, VALID, EvalConfig(cfg))
    return {(a.arm, a.judge_model_key): a for a in cmp_.arms if a.variant is None}, cmp_


def pts(curve):
    return [(p.coverage, p.risk) for p in curve.points]


def same(got, expected):
    """List of (coverage, risk) pairs equal to the expected ones, within float tolerance."""
    assert len(got) == len(expected), (got, expected)
    for g, e in zip(got, expected):
        assert g == A(e), (got, expected)


def test_pipeline_curves_per_arm():
    arms, cmp_ = build()
    # agent alone, ordered by confidence: .9 c1 ok (cov .2, risk 0); .8 c3 wrong (S2, 1 correct: .4, .5);
    # .7 c2 ok (S3, 2 correct: .6, 1/3); .5 c4 ok (S4, 3 correct: .8, .25)
    same(pts(arms["agent_alone", None].curve), [(.2, 0), (.4, .5), (.6, 1 / 3), (.8, .25)])
    # OpsPilot (tier, score, confidence): c1 (2,2,.9), c4 (2,2,.5), c2 (1,1,.7), c3 (0,0,.8)
    ops = arms["opspilot", None]
    same(pts(ops.curve), [(.2, 0), (.4, 0), (.6, 0), (.8, .25)])
    assert ops.distinct_keys == 4
    # (tier, score) only: c1 and c4 tie, so 3 points: S2 cov .4, S3 cov .6, S4 cov .8
    same(pts(ops.sensitivity), [(.4, 0), (.6, 0), (.8, .25)])
    # judge tier first: c2 (2,.9), c1 (2,.6), c4 (1,.5), c3 (0,.95)
    same(pts(arms["llm_judge", "j1"].curve), [(.2, 0), (.4, 0), (.6, 0), (.8, .25)])
    # BARO: top score .9 .8 .7 .6 and label a is rank 1 everywhere; c5 no_anomaly is not ranked
    same(pts(arms["baro", None].curve), [(.2, 0), (.4, 0), (.6, 0), (.8, 0)])
    # chance has 5 ok rankings: c_max 1; a curve exists but its values depend on the seed
    assert arms["chance", None].curve.c_max == 1.0 and arms["chance", None].curve.n == 5
    # perfect ranking of the agent's runs: 3 correct first (S3: .6, risk 0), then the wrong one (.8, .25)
    same(pts(cmp_.perfect), [(.6, 0), (.8, .25)])


def test_pipeline_aurc_over_the_common_range():
    arms, cmp_ = build()
    assert cmp_.c_cmp == A(.8)       # every arm reaches .8 except none lower; chance reaches 1
    # agent: (0,.2] 0, (.2,.4] .5, (.4,.6] 1/3, (.6,.8] .25 -> (.2*.5 + .2/3 + .2*.25) / .8
    assert arms["agent_alone", None].aurc == A((0.1 + 0.2 / 3 + 0.05) / 0.8)
    assert arms["opspilot", None].aurc == A(0.05 / 0.8)            # only (.6,.8] has risk .25
    assert arms["opspilot", None].aurc_sensitivity == A(0.05 / 0.8)
    assert arms["baro", None].aurc == 0.0
    assert arms["agent_alone", None].aurc_sensitivity is None       # sensitivity curves: verifier arms only


def test_pipeline_matched_precision_at_c_star_and_c_ops():
    arms, cmp_ = build()
    assert cmp_.c_star == .5 and cmp_.c_ops == A(.4)     # OpsPilot accepts c1 and c4: 2 of 5
    # c* = .5: the smallest prefix with coverage >= .5 is S3 (coverage .6)
    m = arms["agent_alone", None].matched_c_star
    assert (m.realised_coverage, m.precision, m.n_accepted) == A((.6, 2 / 3, 3))
    assert arms["opspilot", None].matched_c_star.precision == 1.0
    # c_ops = .4: S2 for each. agent: c1 ok, c3 wrong -> .5. OpsPilot and BARO: both correct -> 1
    assert arms["agent_alone", None].matched_c_ops.precision == A(.5)
    assert arms["opspilot", None].matched_c_ops.precision == 1.0
    assert arms["baro", None].matched_c_ops.precision == 1.0


def test_pipeline_operating_points():
    arms, _ = build()
    op = arms["opspilot", None].operating_point          # accepts c1, c4: both correct
    assert (op.coverage, op.precision, op.n_accepted) == A((.4, 1.0, 2))
    jp = arms["llm_judge", "j1"].operating_point         # judge accepts c1 and c2: both correct
    assert (jp.coverage, jp.precision) == A((.4, 1.0))
    assert arms["agent_alone", None].operating_point is None and arms["baro", None].operating_point is None


def test_judge_order_comes_from_the_config():
    arms, _ = build({"ranking": {"judge_order": "confidence_only"}, "coverage": {"target": 0.5}})
    # by confidence alone: c3 .95 (wrong), c2 .9, c1 .6, c4 .5
    # -> S1 0 correct (.2, risk 1), S2 1 (.4, .5), S3 2 (.6, 1/3), S4 3 (.8, .25)
    same(pts(arms["llm_judge", "j1"].curve), [(.2, 1.0), (.4, .5), (.6, 1 / 3), (.8, .25)])
    # AURC: (.2*1 + .2*.5 + .2/3 + .2*.25) / .8
    assert arms["llm_judge", "j1"].aurc == A((0.2 + 0.1 + 0.2 / 3 + 0.05) / 0.8)


def test_unset_c_star_or_judge_order_fails_clearly():
    with pytest.raises(ConfigUnsetError, match=r"coverage\.target"):
        build({"ranking": {"judge_order": "tier_first"}})
    with pytest.raises(ConfigUnsetError, match=r"ranking\.judge_order"):
        build({"coverage": {"target": 0.5}})


def test_rank_only_multisource_has_no_curve():
    cases = ["c1", "c2"]
    recs = [agent(c, service="a") for c in cases]
    runs, answers = ad.parse_agent_runs(recs), ad.parse_agent_answers(recs)
    valid = {c: frozenset("abc") for c in cases}
    labels = {c: Label(c, "RE2", "OB", "a", "cpu") for c in cases}
    ms = [ranker(c, ranker_name="baro_multisource", scores=(None, None, None)) for c in cases]
    rows = ad.agent_alone_rows(runs, cases) + ad.ranker_rows(ms, cases, valid)
    (cmp_,) = risk_coverage(RunTable(rows), cases, answers, labels, valid, EvalConfig(CFG))
    (r,) = [a for a in cmp_.arms if a.arm == "baro_multisource"]
    assert r.curve is None and "rank-only" in r.no_curve_reason and r.aurc is None
    assert cmp_.c_cmp == 1.0          # the rank-only arm does not enter the common range


# ---------------------------------------------------------------- chance adapter

def test_chance_draws_three_distinct_valid_services_deterministically():
    valid = {"c1": frozenset("abcdef"), "c2": frozenset("ab"), "c3": frozenset("abc")}
    rows = ad.chance_rows(["c1", "c2", "c3"], valid, seed=7)
    again = ad.chance_rows(["c1", "c2", "c3"], valid, seed=7)
    assert rows == again                                              # same seed, same draw
    by = {r.case_id: r for r in rows}
    assert [len(r.ranked) for r in rows] == [3, 2, 3]                 # fewer if the case has fewer
    for r in rows:
        names = [s for s, _ in r.ranked]
        assert len(set(names)) == len(names) and set(names) <= valid[r.case_id]
        assert all(sc is None for _, sc in r.ranked)
        assert (r.arm, r.model_key, r.repeat, r.attempt, r.status, r.decision) == (
            "chance", "none", 1, 1, "ok", "none")
        assert 0 <= r.score < 1 and r.run_id == f"chance-{r.case_id}"
    # a case's draw does not depend on which other cases are drawn or in what order
    alone = ad.chance_rows(["c1"], valid, seed=7)[0]
    shuffled = {r.case_id: r for r in ad.chance_rows(["c3", "c1", "c2"], valid, seed=7)}
    assert alone == by["c1"] == shuffled["c1"] and shuffled["c3"] == by["c3"]
    assert [r.ranked for r in ad.chance_rows(["c1", "c2", "c3"], valid, seed=8)] != [r.ranked for r in rows]


def test_chance_follows_the_sha256_rule():
    """Re-implements the rule independently: rank services by SHA-256 of (seed, case_id, service),
    take the first 3; score = top 53 bits of SHA-256 of (seed, case_id) / 2**53."""
    import hashlib
    import json

    def h(*parts):
        return int.from_bytes(hashlib.sha256(json.dumps(list(parts)).encode()).digest(), "big")

    services = ["a", "b", "c", "d", "e", "f"]
    (row,) = ad.chance_rows(["c1"], {"c1": frozenset(services)}, seed=7)
    want = sorted(services, key=lambda svc: h(7, "c1", svc))[:3]
    assert [s for s, _ in row.ranked] == want
    assert row.score == (h(7, "c1") >> 203) / 2 ** 53 and 0 <= row.score < 1


def test_chance_golden_values_do_not_depend_on_the_python_version():
    # Pinned from one run of the rule above (SHA-256 and JSON are fixed by their specs, unlike
    # random.Random.sample). If this fails, the draw changed and every chance result changes with it.
    (row,) = ad.chance_rows(["c1"], {"c1": frozenset("abcdef")}, seed=7)
    assert [s for s, _ in row.ranked] == ["d", "a", "e"]
    assert row.score == 0.045162323937173565


def test_chance_errors():
    with pytest.raises(RecordError, match="no valid services"):
        ad.chance_rows(["c1"], {"c1": frozenset()}, seed=1)
    with pytest.raises(JoinError, match="no valid-service set"):
        ad.chance_rows(["c1"], {}, seed=1)
    with pytest.raises(RecordError, match="seed must be an integer"):
        ad.chance_rows(["c1"], {"c1": frozenset("a")}, seed=True)
    with pytest.raises(RecordError, match="seed must be an integer"):
        ad.chance_rows(["c1"], {"c1": frozenset("a")}, seed="7")


def test_chance_credit_is_a_hit_only_when_the_label_was_drawn():
    from opspilot.eval.correctness import accuracy
    valid = {"c1": frozenset("abcdef")}
    (row,) = ad.chance_rows(["c1"], valid, seed=7)
    drawn = [s for s, _ in row.ranked]
    undrawn = sorted(valid["c1"] - set(drawn))[0]
    for label_service, ac1, ac3 in ((drawn[0], 1.0, 1.0), (drawn[2], 0.0, 1.0), (undrawn, 0.0, 0.0)):
        labels = {"c1": Label("c1", "RE2", "OB", label_service, "cpu")}
        (acc,) = accuracy(RunTable([row]), ["c1"], {}, labels, valid)
        assert (acc.arm, acc.ac1, acc.ac3) == ("chance", ac1, ac3)


# ---------------------------------------------------------------- the not-matched flag

def test_check_matched_uses_the_tolerance_and_missing_arms():
    from opspilot.eval.curves import check_matched
    ok = check_matched({"a": .60, "b": .64}, .05)
    assert ok.matched and ok.spread == A(.04) and ok.reason is None
    assert check_matched({"a": .60, "b": .65}, .05).matched                 # exactly the tolerance: matched
    bad = check_matched({"a": .60, "b": .70}, .05)
    assert not bad.matched and bad.spread == A(.10) and "more than the tolerance" in bad.reason
    gone = check_matched({"a": .60, "b": None}, .05)
    assert not gone.matched and gone.spread is None and "b never reach" in gone.reason


def test_match_flags_compare_each_arm_with_opspilot():
    from opspilot.eval.curves import match_flags
    cases = ["c1", "c2", "c3", "c4"]
    # the agent's confidences tie for c1 and c2, so its first curve point has coverage .5; OpsPilot's
    # keys are all different, so its points are at .25, .5, .75, 1
    recs = [agent("c1", service="a", conf=.9), agent("c2", service="a", conf=.9),
            agent("c3", service="a", conf=.5), agent("c4", service="a", conf=.5)]
    by = {r.data["case_id"]: r for r in recs}
    runs, answers = ad.parse_agent_runs(recs), ad.parse_agent_answers(recs)
    verdicts = [verdict(by["c1"], v="accept", checks=("pass", "pass", "abstain")),
                verdict(by["c2"], v="accept", checks=("pass", "abstain", "abstain")),
                verdict(by["c3"], v="not_sure", checks=("pass", "abstain", "abstain")),
                verdict(by["c4"], v="reject", checks=("fail", "fail", "abstain"))]
    rows = ad.agent_alone_rows(runs, cases) + ad.verdict_rows(verdicts, runs, cases, arms=["opspilot"])
    valid = {c: frozenset("abc") for c in cases}
    labels = {c: Label(c, "RE2", "OB", "a", "cpu") for c in cases}
    cfg = {"ranking": {"judge_order": "tier_first"}, "coverage": {"target": 0.25, "match_tolerance": 0.05}}
    (cmp_,) = risk_coverage(RunTable(rows), cases, answers, labels, valid, EvalConfig(cfg))
    flags = match_flags(cmp_, EvalConfig(cfg))
    # c* = .25: OpsPilot reaches it at .25 but the agent only at .5 (spread .25 > .05): not matched
    star = flags["agent_alone", None, None, "c_star"]
    assert not star.matched and star.spread == A(.25) and star.tolerance == .05
    # c_ops = OpsPilot's accept coverage = .5 (c1 and c2): both curves have a point exactly there
    assert flags["agent_alone", None, None, "c_ops"].matched
    assert ("opspilot", None, None, "c_star") not in flags               # OpsPilot is the reference
    wide = dict(cfg, coverage={"target": 0.25, "match_tolerance": 0.25})
    assert match_flags(cmp_, EvalConfig(wide))["agent_alone", None, None, "c_star"].matched
    with pytest.raises(ConfigUnsetError, match=r"coverage\.match_tolerance"):
        match_flags(cmp_, EvalConfig({"coverage": {"target": 0.25}}))


def test_fractional_verdict_scores_order_and_tie_exactly():
    """D9 (c): scores are fractions. Order is tier, then score, then confidence; equal fractions
    (1/3 and 2/6) tie exactly, a zero-applicable record (0.0) ranks last in its tier."""
    from opspilot.eval.curves import rank_key
    from opspilot.eval.table import RunRow

    def r(decision, score, conf):
        return RunRow("c", "m", 1, "opspilot", None, None, "r", 1, "submitted", decision, score, conf)

    ns = [r("not_sure", 0.0, 0.9), r("not_sure", 1 / 3, 0.1), r("not_sure", 2 / 6, 0.5), r("not_sure", 0.5, 0.2)]
    keys = [rank_key(x, "tier_first") for x in ns]
    assert keys[1][:2] == keys[2][:2]                                   # tie on (tier, score)
    assert sorted(keys, reverse=True)[-1] == keys[0]                    # 0.0 last despite top confidence
    assert rank_key(ns[3], "tier_first") > keys[1]
    assert rank_key(r("reject", 1.0, 0.9), "tier_first") < keys[0]      # tier dominates the score
