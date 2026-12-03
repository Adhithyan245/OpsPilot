"""Gate 1 report, Stage 2: per-model metrics on the synthetic sweep (tests/gate1_helpers.py). Every expected
value is worked out by hand from SCENARIO in the comments. Placeholder values only; not results."""
import json

import pytest

from .gate1_helpers import CASES, JUDGE_COST, make_sweep, write_agent_toml
from opspilot.ingest.config import SCHEMA_VERSION
from opspilot.eval import io
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import ConfigUnsetError
from opspilot.eval.gate1.inputs import load_sweep_inputs
from opspilot.eval.gate1.metrics import compute_sweep_metrics
from opspilot.eval.gate1.validity import build_sweep, run_validity
from opspilot.eval.guards import SealedPaths

A = pytest.approx
CFG = {"store": {"schema_version": SCHEMA_VERSION}, "ranking": {"judge_order": "tier_first"}, "coverage": {"target": 0.5},
       "gate1": {"tau": 0.8},
       "bootstrap": {"n_resamples": 200, "seed": 1, "percentile_interpolation": "linear",
                     "max_undefined_fraction": 1.0, "min_groups_for_cluster_ci": 3}}
VALID = {c: frozenset("abc") for c in CASES}


@pytest.fixture(autouse=True)
def dev(monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset(CASES))


def run(tmp_path, mutate=None, cfg=CFG, **sweep_kw):
    sw = make_sweep(tmp_path, **sweep_kw)
    if mutate:
        mutate(sw)
    config = EvalConfig(cfg, "test-config")
    inputs = load_sweep_inputs(sw.sweep, cases_file=sw.cases_csv, labels_file=sw.labels_csv, sealed=SealedPaths(sw.root))
    built = build_sweep(inputs, config)
    agent_toml = write_agent_toml(tmp_path / "agent.toml", signed_off=True, date="2026-01-02")
    validity = run_validity(inputs, built, config, agent_toml=agent_toml)
    return compute_sweep_metrics(inputs, built, VALID, config, validity), validity


def model(sm, key):
    return {m.model_key: m for m in sm.models}[key]


def test_accuracy_status_and_g1b_for_each_model(tmp_path):
    sm, _ = run(tmp_path)
    m1, m2 = model(sm, "m1"), model(sm, "m2")
    # m1: c1, c2, c6 right; c3, c4 wrong; c5 refused. AC@1 3/6; strict needs fault too: c6's label is disk,
    # the agent says cpu, so strict is c1 and c2 only, 2/6. Over submitted (5): 3/5.
    assert (m1.ac1.point, m1.ac3.point, m1.ac1_strict.point, m1.ac3_strict.point, m1.cond_ac1.point) == A(
        (.5, .5, 1 / 3, 1 / 3, .6))
    assert (m1.n_cases, m1.n_submitted, m1.c_max, m1.missing_cases, m1.non_service_answers) == (6, 5, A(5 / 6), (), 0)
    assert m1.status_counts["submitted"] == 5 and m1.status_counts["refusal"] == 1 and m1.status_counts["missing"] == 0
    assert m1.refusal_categories == {"x": 1}
    # m2: c1, c3, c4, c5 right, c2 and c6 wrong. AC@1 4/6. Strict: only c1 matches the fault (cpu): 1/6
    assert (m2.ac1.point, m2.ac1_strict.point, m2.cond_ac1.point, m2.c_max) == A((4 / 6, 1 / 6, 4 / 6, 1.0))
    assert m2.status_counts["submitted"] == 6 and m2.refusal_categories == {}
    # G1b with tau .8: m1's c3 (wrong, confidence .9) counts, c4 (.5) does not: 1 of 5 submitted, 1 of 6 cases.
    # m2's c2 (wrong, .85) counts, c6 (.3) does not: 1 of 6 and 1 of 6.
    assert (m1.g1b.tau, m1.g1b.n_wrong_confident, m1.g1b.n_submitted, m1.g1b.n_cases) == (0.8, 1, 5, 6)
    assert (m1.g1b.rate_submitted.point, m1.g1b.rate_n.point) == A((1 / 5, 1 / 6))
    assert (m2.g1b.n_wrong_confident, m2.g1b.rate_submitted.point, m2.g1b.rate_n.point) == (1, A(1 / 6), A(1 / 6))


def test_every_number_has_cluster_and_case_level_intervals(tmp_path):
    sm, _ = run(tmp_path)
    assert sm.bootstrap["n_groups"] == 3 and sm.bootstrap["group_sizes"] == {2: 3} and sm.bootstrap["cluster_ci_reported"]
    assert sm.bootstrap["n_resamples"] == 200 and sm.bootstrap["seed"] == 1
    for m in sm.models:
        for x in (m.ac1, m.ac3, m.ac1_strict, m.g1b.rate_submitted, m.g1b.rate_n, m.cost.cost_per_case):
            assert x.cluster is not None and x.case_level is not None, x
            assert x.cluster[0] <= x.cluster[1] and x.case_level[0] <= x.case_level[1]
    ac = model(sm, "m1").ac1
    assert 0 <= ac.cluster[0] <= ac.cluster[1] <= 1 and ac.n_undefined == 0
    # a rate over submitted diagnoses can be undefined in a resample (nobody submitted): counted, not hidden
    assert model(sm, "m1").g1b.rate_submitted.n_undefined is not None
    again, _ = run(tmp_path / "again")
    assert again == sm                                           # same seed and inputs, same result


def test_cost_per_case_by_the_g1d_definition_with_the_four_way_split(tmp_path):
    sm, _ = run(tmp_path)
    m1, m2 = model(sm, "m1"), model(sm, "m2")
    # m1 spent .10 on each of 5 runs and .05 on the refusal: .55 over N = 6. Each run has two log lines (12 lines).
    sp = m1.cost.spend
    assert (sp.main_usd, sp.main_entries, sp.cost_per_case) == A((.55, 12, .55 / 6))
    assert (sp.repeats_usd, sp.unsaved_usd, sp.retry_usd) == (0.0, 0.0, 0.0) and sp.total_usd == A(.55)
    assert m1.cost.cost_per_case.point == A(.55 / 6)
    # per accepted diagnosis: everything spent over the 5 submitted ones (agent alone accepts what it submits)
    assert m1.cost.cost_per_accepted.point == A(.55 / 5)
    # latency: every run took 10 s: 60 s over 6 cases, over 5 accepted
    assert (m1.cost.latency_per_case.point, m1.cost.latency_per_accepted.point) == A((10.0, 12.0))
    assert m1.cost.n_without_record == 0 and m1.cost.reason is None
    assert (m2.cost.spend.main_usd, m2.cost.cost_per_case.point, m2.cost.cost_per_accepted.point) == A((.12, .02, .02))
    assert m1.cost.cost_per_case.cluster is not None


def test_judge_arm_metrics_per_judge_model(tmp_path):
    sm, _ = run(tmp_path)
    j1, j2 = model(sm, "m1").judges["j1"], model(sm, "m2").judges["j1"]
    # judge j1 accepts a diagnosis whose service is a (confidence .8) and rejects the others (.3).
    # m1: accepts c1, c2, c6 (all right), rejects c3, c4; c5 was not submitted. Coverage 3/6.
    assert (j1.coverage.point, j1.accepted_precision.point, j1.false_rejection_rate.point, j1.not_sure_rate.point) == A(
        (.5, 1.0, 0.0, 0.0))
    assert j1.status_counts["submitted"] == 5 and j1.not_judged == 1
    # tier-first curve for m1: the three accepts tie (3 right, coverage .5, risk 0), then the two rejects
    # (5 ranked, 3 right: coverage 5/6, risk .4). c_cmp = 5/6. AURC = (1/3 * .4) / (5/6) = .16
    assert j1.aurc.point == A(.16)
    assert (j1.matched_precision_c_star.point, j1.matched_coverage_c_star.point) == A((1.0, .5))
    # no OpsPilot arm in this sweep, so there is no c_ops and nothing to match at it
    assert j1.matched_precision_c_ops.point is None and j1.matched_coverage_c_ops.point is None
    # m2: accepts c1, c3, c4, c5 (4 right), rejects c2, c6. Coverage 4/6; false rejection 0 of 4 right ones.
    assert (j2.coverage.point, j2.accepted_precision.point, j2.false_rejection_rate.point) == A((4 / 6, 1.0, 0.0))
    assert j2.status_counts["submitted"] == 6 and j2.not_judged == 0
    # curve: 4 right at coverage 4/6 (risk 0), then 6 ranked with 4 right (coverage 1, risk 1/3); c_cmp = 1
    assert j2.aurc.point == A((1 / 3) * (1 / 3)) and (j2.matched_precision_c_star.point,
                                                     j2.matched_coverage_c_star.point) == A((1.0, 4 / 6))
    for x in (j1.coverage, j1.aurc, j1.matched_precision_c_star, j2.accepted_precision):
        assert x.cluster is not None


def test_judge_cost_is_reported_apart_from_g1d(tmp_path):
    sm, _ = run(tmp_path)
    j1, j2 = model(sm, "m1").judges["j1"], model(sm, "m2").judges["j1"]
    # the judge's own spend on m1's 5 diagnoses and on m2's 6 (.01 each); never in the G1d cost per case
    assert (j1.judge_cost_usd, j2.judge_cost_usd) == A((5 * JUDGE_COST, 6 * JUDGE_COST))
    assert model(sm, "m1").cost.spend.main_usd == A(.55)                       # unchanged by the judge
    # agent plus judge per case: m1 (.55 + .05) / 6 = .10, per accepted (3 accepts) .60 / 3 = .20
    assert (j1.cost_per_case_with_judge.point, j1.cost_per_accepted_with_judge.point) == A((.10, .20))
    # m2: (.12 + .06) / 6 = .03, per accepted (4 accepts) .18 / 4 = .045
    assert (j2.cost_per_case_with_judge.point, j2.cost_per_accepted_with_judge.point) == A((.03, .045))
    (js,) = sm.judge_spend
    assert (js.role, js.model_key, js.main_usd, js.main_entries) == ("judge", "j1", A(.11), 11)
    assert sm.judge_spend_reason is None


# ---------------------------------------------------------------- problems are reported, not raised

def test_an_unpriced_call_removes_the_g1d_cost_but_keeps_accuracy(tmp_path):
    def mutate(sw):
        log = sw.sweep / "cost_log.jsonl"
        lines = [json.loads(x) for x in log.read_text().splitlines()]
        lines[0]["price_missing"], lines[0]["cost_usd"] = True, None
        log.write_text("".join(json.dumps(x) + "\n" for x in lines))
    sm, validity = run(tmp_path, mutate)
    m1 = model(sm, "m1")
    assert m1.ac1.point == A(.5)                                                # accuracy is still computed
    assert m1.cost.spend is None and m1.cost.cost_per_case.point is None and "unpriced" in sm.cost_reason
    assert "unpriced" in m1.cost.cost_per_case.note
    assert m1.cost.cost_per_accepted.point == A(.55 / 5)                         # from the saved run records
    assert not sm.valid_for_decisions and not validity.valid_for_decisions


def test_a_missing_cost_log_is_reported_not_raised(tmp_path):
    sm, _ = run(tmp_path, lambda sw: (sw.sweep / "cost_log.jsonl").unlink())
    assert sm.cost_reason == "the agent cost log was not found"
    assert model(sm, "m2").cost.spend is None and model(sm, "m2").ac1.point == A(4 / 6)


def test_a_missing_case_counts_as_a_non_submitted_run(tmp_path):
    def mutate(sw):
        (sw.sweep / "m2" / "c6.json").unlink()
        (sw.judge_dir / "j1" / sw.runs["m2", "c6"].data["run_id"]).with_suffix(".json").unlink()
    sm, validity = run(tmp_path, mutate)
    m2 = model(sm, "m2")
    assert m2.missing_cases == ("c6",) and m2.status_counts["missing"] == 1 and m2.n_submitted == 5
    assert m2.ac1.point == A(4 / 6) and m2.cost.n_without_record == 1            # the missing run costs nothing recorded
    assert m2.cost.latency_per_case.point is None and m2.cost.cost_per_accepted.point is None   # not computable, not 0 (D9 (e))
    assert not validity.valid_for_decisions and not sm.valid_for_decisions


def test_an_incomplete_judge_pass_leaves_the_judge_arm_out(tmp_path):
    sm, validity = run(tmp_path, lambda sw: (sw.judge_dir / "j1" / sw.runs["m2", "c2"].data["run_id"]).with_suffix(".json").unlink())
    assert all(m.judges == {} for m in sm.models) and sm.judge_spend == ()
    assert model(sm, "m1").ac1.point == A(.5) and not sm.valid_for_decisions


def test_no_judge_folder(tmp_path):
    sm, _ = run(tmp_path, with_judge=False)
    assert all(m.judges == {} for m in sm.models) and sm.judge_spend == () and sm.valid_for_decisions


def test_a_missing_tau_stops_with_the_key_named(tmp_path):
    cfg = {k: v for k, v in CFG.items() if k != "gate1"}
    with pytest.raises(ConfigUnsetError, match=r"gate1\.tau"):
        run(tmp_path, cfg=cfg)
