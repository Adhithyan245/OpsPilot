"""Cost and latency (metrics.md §12.4) and the G1d spend (gate1_rules.md). Synthetic runs and cost-log
lines with round numbers; every expected value is worked out by hand in the comments."""
import json

import pytest

from .eval_helpers import agent, judge, ranker, verdict
from opspilot.eval import adapters as ad
from opspilot.eval.cost import (CostEntry, agent_spend, arm_costs, judge_spend, load_cost_log)
from opspilot.eval.errors import CostError, JoinError, RecordError
from opspilot.eval.table import RunTable

A = pytest.approx
CASES = ["c1", "c2", "c3", "c4", "c5"]
VALID = {c: frozenset("abc") for c in CASES}


def arms_scenario(missing=False):
    recs = [agent("c1", cost=.10, latency=10.0),
            agent("c2", cost=.20, latency=20.0),
            agent("c3", status="refusal", cost=.05, latency=5.0),
            agent("c4", status="turn_limit", cost=.15, latency=15.0)]
    if not missing:                                                        # a crashed run that cost and took nothing
        recs.append(agent("c5", status="api_error", cost=0.0, latency=0.0))   # missing=True: c5 has no record at all
    by = {r.data["case_id"]: r for r in recs}
    runs = ad.parse_agent_runs(recs)
    jrecs = [judge(by["c1"], verdict="accept", cost=.02, latency=2.0),
             judge(by["c2"], verdict="reject", cost=.03, latency=3.0)]
    verdicts = [verdict(by["c1"], v="accept"), verdict(by["c2"], v="reject", checks=("fail", "fail", "abstain"))]
    baro = [ranker(c, services="abc") for c in CASES]
    rows = (ad.agent_alone_rows(runs, CASES) + ad.judge_rows(jrecs, runs, CASES)
            + ad.verdict_rows(verdicts, runs, CASES, arms=["opspilot"]) + ad.ranker_rows(baro, CASES, VALID)
            + ad.chance_rows(CASES, VALID, seed=7))
    out = arm_costs(RunTable(rows), CASES, runs, ad.parse_judge_costs(jrecs))
    return {(a.arm, a.judge_model_key): a for a in out}


def test_agent_alone_cost_and_latency():
    a = arms_scenario()["agent_alone", None]
    # costs .10 + .20 + .05 + .15 + 0 = .50 over N = 5; latency 10+20+5+15+0 = 50
    assert (a.n, a.n_without_record, a.n_accepted) == (5, 0, 2)             # accepted = the 2 submitted runs
    assert a.total_cost == A(.50) and a.cost_per_case == A(.10) and a.cost_per_accepted == A(.25)
    assert a.total_latency_s == A(50) and a.latency_per_case == A(10) and a.latency_per_accepted == A(25)
    assert a.case_costs == A((.10, .20, .05, .15, 0.0)) and a.latency_note is None


def test_a_missing_case_makes_the_per_arm_cost_and_latency_not_computable_not_zero_and_not_dropped():
    # D9 (e) applied to the per-arm figures: c5 has no saved run. Not 0 (50 / 5) and not dropped (50 / 4).
    arms = arms_scenario(missing=True)
    for key in (("agent_alone", None), ("llm_judge", "j1"), ("opspilot", None)):
        a = arms[key]
        assert a.n_without_record == 1 and "not computable" in a.latency_note
        assert a.total_cost is None and a.cost_per_case is None and a.cost_per_accepted is None
        assert a.total_latency_s is None and a.latency_per_case is None and a.latency_per_accepted is None
        assert a.case_costs is None and a.case_latencies is None
    assert arms["baro", None].total_cost == 0.0                              # no model call: nothing can be missing


def test_judge_arm_adds_the_judge_cost_and_latency():
    j = arms_scenario()["llm_judge", "j1"]
    # c1 .10 + .02, c2 .20 + .03, c3 .05, c4 .15 (no judge run for runs that did not submit) = .55
    assert j.total_cost == A(.55) and j.cost_per_case == A(.11)
    assert j.n_accepted == 1                                                 # only c1 is accepted
    assert j.cost_per_accepted == A(.55)                                     # everything spent / |A|
    assert j.total_latency_s == A(55) and j.latency_per_case == A(11) and j.latency_per_accepted == A(55)


def test_verifier_arms_cost_the_agent_cost_with_a_labelled_latency():
    o = arms_scenario()["opspilot", None]
    assert o.total_cost == A(.50) and o.cost_per_accepted == A(.50) and o.n_accepted == 1
    assert o.total_latency_s == A(50) and "agent part only" in o.latency_note


def test_rankers_and_chance_cost_nothing_and_have_no_latency():
    arms = arms_scenario()
    for name in ("baro", "chance"):
        a = arms[name, None]
        assert (a.model_key, a.total_cost, a.cost_per_case) == ("none", 0.0, 0.0)
        assert a.n_accepted is None and a.cost_per_accepted is None
        assert a.total_latency_s is None and a.latency_per_case is None and "not recorded" in a.latency_note


def test_no_accepted_diagnosis_leaves_the_per_accepted_figure_undefined():
    recs = [agent("c1", cost=.1, latency=1.0), agent("c2", cost=.1, latency=1.0)]
    runs = ad.parse_agent_runs(recs)
    jrecs = [judge(r, verdict="reject", cost=.01, latency=.5) for r in recs]
    rows = ad.agent_alone_rows(runs, ["c1", "c2"]) + ad.judge_rows(jrecs, runs, ["c1", "c2"])
    out = {a.arm: a for a in arm_costs(RunTable(rows), ["c1", "c2"], runs, ad.parse_judge_costs(jrecs))}
    assert out["llm_judge"].n_accepted == 0 and out["llm_judge"].cost_per_accepted is None
    assert out["llm_judge"].cost_per_case == A(.11)


def test_a_run_without_cost_stops_the_harness():
    rec = agent("c1")                                  # no cost_usd in the record
    runs = ad.parse_agent_runs([rec])
    with pytest.raises(CostError, match="no cost_usd or latency_s"):
        arm_costs(RunTable(ad.agent_alone_rows(runs, ["c1"])), ["c1"], runs, {})


# ---------------------------------------------------------------- G1d spend from the cost log

def line(run_id, cost, model="m1", case="c1", role="agent", missing=False):
    return CostEntry(f"log:{run_id}:{cost}", run_id, case, role, model, None if missing else cost, missing, 1.0)


def spend_scenario():
    recs = [agent("c1", cost=.10), agent("c2", cost=.20), agent("c3", cost=.05), agent("c4", cost=.15),
            agent("c1", repeat=2, cost=.07),                              # a repeat: reported separately
            agent("c1", model_key="m2", cost=.01), agent("c2", model_key="m2", cost=.01)]
    runs = ad.parse_agent_runs(recs)
    entries = [line("ar-c1-m1-r1-a1", .06), line("ar-c1-m1-r1-a1", .04),     # one run, two requests: .10
               line("ar-c2-m1-r1-a1", .20, case="c2"), line("ar-c3-m1-r1-a1", .05, case="c3"),
               line("ar-c4-m1-r1-a1", .15, case="c4"),
               line("ar-c1-m1-r2-a1", .07),
               line("lost-run", .30, case="c5"), line("lost-run", .10, case="c5"),   # cost_limit: not saved
               line("ar-c1-m2-r1-a1", .01, model="m2"), line("ar-c2-m2-r1-a1", .01, model="m2", case="c2"),
               line("jr-x", .50, role="judge")]                               # judge spend is not agent spend
    return entries, runs


def test_g1d_cost_per_case_is_saved_repeat1_spend_over_n():
    entries, runs = spend_scenario()
    reports = {r.model_key: r for r in agent_spend(entries, runs, CASES)}
    m1, m2 = reports["m1"], reports["m2"]
    # m1 main: .06 + .04 + .20 + .05 + .15 = .50 (5 lines) over N = 5 (not over the 4 runs)
    assert (m1.main_usd, m1.main_entries, m1.cost_per_case) == A((.50, 5, .10))
    assert (m1.repeats_usd, m1.repeats_entries) == A((.07, 1))
    assert (m1.unsaved_usd, m1.unsaved_entries) == A((.40, 2))               # the cut-off run: .30 + .10
    assert m1.total_usd == A(.97)
    assert (m2.main_usd, m2.cost_per_case, m2.unsaved_entries) == A((.02, .004, 0))
    assert m1.n_cases == 5 and m1.role == "agent"


def test_unpriced_call_stops_the_harness():
    entries, runs = spend_scenario()
    with pytest.raises(CostError, match="unpriced"):
        agent_spend(entries + [line("ar-c1-m1-r1-a1", 0.0, missing=True)], runs, CASES)


def test_run_cost_must_match_its_cost_log_lines():
    entries, runs = spend_scenario()
    bad = [e for e in entries if e.cost_usd != .04] + [line("ar-c1-m1-r1-a1", .05)]   # lines sum to .11
    with pytest.raises(CostError, match=r"ar-c1-m1-r1-a1.*sum to"):
        agent_spend(bad, runs, CASES)
    with pytest.raises(CostError, match="sum to 0"):                          # a saved run with no lines
        agent_spend([e for e in entries if e.run_id != "ar-c3-m1-r1-a1"], runs, CASES)


def test_log_lines_must_agree_with_the_saved_run_on_model_and_case():
    entries, runs = spend_scenario()
    wrong = [CostEntry("x", "ar-c2-m1-r1-a1", "c2", "agent", "m2", .20, False, 1.0) if e.run_id == "ar-c2-m1-r1-a1"
             else e for e in entries]
    with pytest.raises(JoinError, match="model_key"):
        agent_spend(wrong, runs, CASES)
    with pytest.raises(JoinError, match="not in the split"):
        agent_spend(entries, runs, ["c1", "c2", "c3"])


def test_judge_spend_is_separate_and_follows_the_judged_repeat():
    recs = [agent("c1", cost=.1), agent("c1", repeat=2, cost=.1)]
    runs = ad.parse_agent_runs(recs)
    jrecs = [judge(recs[0], cost=.03, latency=1.0), judge(recs[1], cost=.02, latency=1.0)]
    entries = [line("jr-ar-c1-m1-r1-a1-j1", .03, model="j1", role="judge"),
               line("jr-ar-c1-m1-r2-a1-j1", .02, model="j1", role="judge"),
               line("jr-lost", .04, model="j1", role="judge"),
               line("ar-c1-m1-r1-a1", .10), line("ar-c1-m1-r2-a1", .10)]
    (rep,) = judge_spend(entries, ad.parse_judge_costs(jrecs), runs, ["c1"])
    assert (rep.role, rep.model_key, rep.main_usd, rep.repeats_usd, rep.unsaved_usd) == (
        "judge", "j1", A(.03), A(.02), A(.04))
    assert rep.cost_per_case == A(.03)
    bad = [e for e in entries if e.run_id != "jr-ar-c1-m1-r1-a1-j1"] + [line("jr-ar-c1-m1-r1-a1-j1", .05, "j1", role="judge")]
    with pytest.raises(CostError, match="sum to"):
        judge_spend(bad, ad.parse_judge_costs(jrecs), runs, ["c1"])


def test_judge_cost_records_reject_duplicates():
    r = agent("c1", cost=.1)
    with pytest.raises(ad.DuplicateKeyError):
        ad.parse_judge_costs([judge(r, cost=.01), judge(r, cost=.02)])


def test_load_cost_log(tmp_path):
    good = {"run_id": "r1", "case_id": "c1", "role": "agent", "model_key": "m1", "cost_usd": 0.5,
            "price_missing": False, "latency_s": 1.5}
    p = tmp_path / "cost_log.jsonl"
    p.write_text(json.dumps(good) + "\n\n" + json.dumps(dict(good, cost_usd=None, price_missing=True)) + "\n")
    entries = load_cost_log(p)
    assert [(e.run_id, e.cost_usd, e.price_missing, e.latency_s) for e in entries] == [
        ("r1", 0.5, False, 1.5), ("r1", None, True, 1.5)]
    for bad in (dict(good, role="other"), dict(good, price_missing="no"), dict(good, cost_usd=-1),
                {k: v for k, v in good.items() if k != "run_id"}):
        p.write_text(json.dumps(bad) + "\n")
        with pytest.raises(RecordError):
            load_cost_log(p)
    p.write_text("{not json\n")
    with pytest.raises(RecordError, match="not valid JSON"):
        load_cost_log(p)


# ---------------------------------------------------------------- latency cross-check (warning only)

def lat_line(run_id, latency, role="agent", model="m1"):
    return CostEntry(f"log:{run_id}:{latency}", run_id, "c1", role, model, .01, False, latency)


def test_latency_cross_check_warns_but_never_stops():
    import warnings
    from opspilot.eval.cost import latency_cross_check
    recs = [agent("c1", cost=.1, latency=10.0), agent("c2", cost=.1, latency=10.0),
            agent("c3", cost=.1, latency=10.0), agent("c4", cost=.1, latency=10.0)]
    runs = ad.parse_agent_runs(recs)
    jrec = judge(recs[0], cost=.01, latency=2.0)
    jcosts = ad.parse_judge_costs([jrec])
    entries = [lat_line("ar-c1-m1-r1-a1", 4.0), lat_line("ar-c1-m1-r1-a1", 3.0),       # 7 <= 10: fine
               lat_line("ar-c2-m1-r1-a1", 6.0), lat_line("ar-c2-m1-r1-a1", 5.0),       # 11 > 10: warning
               lat_line("ar-c3-m1-r1-a1", 10.0005),                                      # within rounding: fine
               lat_line("lost-run", 99.0),                                               # no saved run: skipped
               CostEntry("x", "ar-c4-m1-r1-a1", "c4", "agent", "m1", .01, False, None),  # no latency: skipped
               lat_line(jrec.data["run_id"], 3.0, role="judge", model="j1")]            # 3 > 2: judge warning
    with pytest.warns(UserWarning, match="2 run"):
        found = latency_cross_check(entries, runs, jcosts)
    assert [(w.role, w.run_id, w.n_lines) for w in found] == [
        ("agent", "ar-c2-m1-r1-a1", 2), ("judge", jrec.data["run_id"], 1)]
    assert found[0].logged_s == A(11.0) and found[0].run_latency_s == 10.0 and found[0].excess_s == A(1.0)
    assert found[1].excess_s == A(1.0)
    with warnings.catch_warnings():
        warnings.simplefilter("error")                      # warn=False: nothing is emitted
        assert len(latency_cross_check(entries, runs, jcosts, warn=False)) == 2
        assert latency_cross_check([e for e in entries if e.run_id.startswith("ar-c1")], runs) == []


# ---------------------------------------------------------------- retry-loop attempts are a fourth part

def test_retry_attempts_are_reported_as_retry_usd_and_never_in_main():
    entries, runs = spend_scenario()
    sweep_only = {r.model_key: r for r in agent_spend(entries, runs, CASES)}
    # retry-loop attempts: c2 attempt 2 (repeat 1) and c1 attempt 2 of repeat 2; each has its own log line
    retry_recs = [agent("c2", attempt=2, cost=.30), agent("c1", repeat=2, attempt=2, cost=.02)]
    # parse the retry attempts together with their attempt-1 runs (the parser requires them), keep the retries
    all_runs = runs + ad.parse_agent_runs(
        [agent("c1", cost=.10), agent("c2", cost=.20), agent("c1", repeat=2, cost=.07)] + retry_recs)[3:]
    assert [r.attempt for r in all_runs[len(runs):]] == [2, 2]
    mixed_entries = entries + [line("ar-c2-m1-r1-a2", .30, case="c2"), line("ar-c1-m1-r2-a2", .02)]
    mixed = {r.model_key: r for r in agent_spend(mixed_entries, all_runs, CASES)}
    a, b = sweep_only["m1"], mixed["m1"]
    # the same main spend (and G1d cost per case) as the sweep runs alone; the retries are separate
    assert (a.main_usd, a.main_entries, a.cost_per_case) == A((.50, 5, .10))
    assert (b.main_usd, b.main_entries, b.cost_per_case) == A((a.main_usd, a.main_entries, a.cost_per_case))
    assert (b.retry_usd, b.retry_entries) == A((.32, 2))                     # .30 + .02, whatever the repeat
    assert (b.repeats_usd, b.repeats_entries) == (a.repeats_usd, a.repeats_entries) == A((.07, 1))
    assert (b.unsaved_usd, b.unsaved_entries) == (a.unsaved_usd, a.unsaved_entries) == A((.40, 2))
    assert (a.retry_usd, a.retry_entries) == (0.0, 0)
    assert b.total_usd == A(a.total_usd + .32)                               # nothing is lost
    assert mixed["m2"] == sweep_only["m2"]                                   # a model with no retries is unchanged


def test_a_retry_attempt_is_not_main_even_when_it_is_the_only_saved_run_with_that_cost():
    sweep = agent("c1", cost=.10)
    retry = agent("c1", attempt=2, cost=.25)
    runs = ad.parse_agent_runs([sweep, retry])
    entries = [line("ar-c1-m1-r1-a1", .10), line("ar-c1-m1-r1-a2", .25)]
    (rep,) = agent_spend(entries, runs, ["c1"])
    assert (rep.main_usd, rep.retry_usd, rep.cost_per_case) == A((.10, .25, .10))


def test_judge_spend_on_a_retry_attempt_is_retry_usd():
    sweep, retry = agent("c1", cost=.1), agent("c1", attempt=2, cost=.1)
    runs = ad.parse_agent_runs([sweep, retry])
    jrecs = [judge(sweep, cost=.03, latency=1.0), judge(retry, cost=.05, latency=1.0)]
    entries = [line(jrecs[0].data["run_id"], .03, "j1", role="judge"), line(jrecs[1].data["run_id"], .05, "j1", role="judge")]
    (rep,) = judge_spend(entries, ad.parse_judge_costs(jrecs), runs, ["c1"])
    assert (rep.main_usd, rep.retry_usd, rep.retry_entries) == A((.03, .05, 1))


# ---------------------------------------------------------------- D9 (e): time per case, G1d's tie-break

def logs_for(runs):
    return [line(r.run_id, .01, model=r.model_key, case=r.case_id) for r in runs]


def test_time_per_case_is_saved_repeat1_seconds_over_n_whatever_the_status():
    # N = 5 (CASES). m1 has a saved repeat-1 run for every case; a crashed run counts its real time.
    recs = [agent("c1", cost=.01, latency=10.0), agent("c2", cost=.01, latency=20.0), agent("c3", cost=.01, latency=30.0),
            agent("c4", cost=.01, latency=40.0, status="api_error"),          # not submitted: its real time still counts
            agent("c5", cost=.01, latency=0.0),
            agent("c1", repeat=2, cost=.01, latency=100.0),                   # a repeat: not in the main figure
            agent("c2", attempt=2, cost=.01, latency=200.0)]                  # a retry attempt: not in it either
    runs = ad.parse_agent_runs(recs)
    (rep,) = agent_spend(logs_for(runs), runs, CASES)
    assert rep.main_latency_s == A(100.0) and rep.time_per_case == A(20.0)


def test_a_missing_repeat1_run_makes_time_per_case_not_computable_not_zero_and_not_dropped():
    # m1 has saved runs for c1, c2, c3 only (c4, c5 missing): neither 60 / 5 (as 0) nor 60 / 3 (dropped).
    recs = [agent("c1", cost=.01, latency=10.0), agent("c2", cost=.01, latency=20.0), agent("c3", cost=.01, latency=30.0)]
    runs = ad.parse_agent_runs(recs)
    (rep,) = agent_spend(logs_for(runs), runs, CASES)
    assert rep.main_latency_s is None and rep.time_per_case is None
    (none_saved,) = agent_spend([line("lost-run", .30, case="c5")], [], CASES)   # cost-log line, no saved run
    assert none_saved.main_latency_s is None and none_saved.time_per_case is None


def test_time_per_case_is_none_if_a_saved_latency_is_absent():
    runs = ad.parse_agent_runs([agent(c, cost=.01, latency=10.0) for c in CASES[:-1]] + [agent("c5", cost=.01)])
    (rep,) = agent_spend(logs_for(runs), runs, CASES)                            # c5 has no latency_s
    assert rep.main_latency_s is None and rep.time_per_case is None


def test_time_is_reported_beside_cost_and_cost_is_unchanged():
    entries, runs = spend_scenario()
    m1 = {r.model_key: r for r in agent_spend(entries, runs, CASES)}["m1"]
    assert (m1.main_usd, m1.cost_per_case) == A((.50, .10))


# ------------------------------------------- row 9: time per case summed over a retry chain (D9 (e)/(f))

def _chain_runs(latencies, case="c1"):
    return ad.parse_agent_runs([agent(case, attempt=i + 1, latency=t) for i, t in enumerate(latencies)])


def test_chain_time_sums_every_attempt_of_a_three_attempt_chain():
    from opspilot.eval.cost import chain_latency_s, chain_time_per_case
    runs = _chain_runs([10.0, 20.0, 5.0], "c1") + _chain_runs([4.0, 6.0, 8.0], "c2")
    assert chain_latency_s(runs, "c1", "m1", attempts=3) == A(35.0)
    # N = 2: (35 + 18) / 2
    assert chain_time_per_case(runs, ["c1", "c2"], "m1", attempts=3) == A(26.5)
    # per-case chain lengths: c1 stopped at attempt 2, c2 ran all 3
    assert chain_time_per_case(runs, ["c1", "c2"], "m1", attempts={"c1": 2, "c2": 3}) == A((30.0 + 18.0) / 2)
    # the primary analysis is attempt 1 only, unchanged
    assert chain_time_per_case(runs, ["c1", "c2"], "m1") == A((10.0 + 4.0) / 2)


def test_a_missing_attempt_makes_chain_time_not_computable_never_zero():
    from opspilot.eval.cost import chain_latency_s, chain_time_per_case
    gap = [agent("c1", attempt=1, latency=10.0), agent("c1", attempt=3, latency=5.0)]      # attempt 2 not saved
    runs = ad.parse_agent_runs(gap)
    assert chain_latency_s(runs, "c1", "m1", attempts=3) is None
    assert chain_time_per_case(runs, ["c1"], "m1", attempts=3) is None
    assert chain_time_per_case(runs, ["c1"], "m1", attempts=1) == A(10.0)                  # attempt 1 is there
    full = _chain_runs([10.0, 20.0, 5.0], "c1")
    assert chain_time_per_case(full, ["c1", "c2"], "m1", attempts=3) is None               # c2 has no run at all
    assert chain_time_per_case(full, ["c1"], "m1", attempts={}) is None                    # no chain length given
    assert chain_time_per_case(full, ["c1"], "m1", attempts=4) is None                     # attempt 4 missing
    nolat = ad.parse_agent_runs([agent("c1", attempt=1, latency=1.0), agent("c1", attempt=2)])
    assert chain_time_per_case(nolat, ["c1"], "m1", attempts=2) is None                    # no latency_s
