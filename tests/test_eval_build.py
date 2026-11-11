"""build_run_table: the main path runs the cross-source checks itself. Synthetic records."""
import pytest

from .eval_helpers import agent, clone, judge, ranker, verdict
from opspilot.eval.build import build_run_table
from opspilot.eval.errors import JoinError, MixedVersionError

CASES = ["c1", "c2"]
VALID = {c: frozenset("abc") for c in CASES}


def records(ranker_hash=None):
    runs = [agent("c1", cost=.1, latency=1.0), agent("c2", status="turn_limit", cost=.1, latency=1.0)]
    a = runs[0]
    vs = [verdict(a, "opspilot", "accept"), verdict(a, "baro_filter", "reject", checks=("fail",))]
    rk = [ranker(c) for c in CASES]
    if ranker_hash:
        rk[0] = clone(rk[0], versions__config_sha256=ranker_hash)
    return runs, [judge(a, cost=.01, latency=.5)], vs, rk


def test_build_run_table_assembles_every_source():
    runs, js, vs, rk = records()
    out = build_run_table(CASES, runs, judge_records=js, verdict_records=vs, ranker_records=rk,
                          valid_services=VALID, chance_seed=7)
    arms = {r.arm for r in out.table}
    assert arms == {"agent_alone", "llm_judge", "opspilot", "baro_filter", "baro", "chance"}
    assert set(out.answers) == {"ar-c1-m1-r1-a1"} and len(out.runs) == 2 and len(out.judge_costs) == 1
    out.table.check_primary_complete(CASES)


def test_ranker_and_verdict_config_hashes_are_checked_without_the_caller_asking():
    runs, js, vs, rk = records(ranker_hash="f" * 64)            # one ranker record built from another config
    with pytest.raises(MixedVersionError, match=r"config_sha256.*verifier_config_sha256"):
        build_run_table(CASES, runs, judge_records=js, verdict_records=vs, ranker_records=rk,
                        valid_services=VALID)


def test_the_hash_check_needs_both_sources():
    runs, js, vs, rk = records(ranker_hash="f" * 64)
    # rankers alone: nothing to compare against, so no error
    out = build_run_table(CASES, runs, ranker_records=rk, valid_services=VALID)
    assert {r.arm for r in out.table} == {"agent_alone", "baro"}
    # verdict records alone likewise
    assert "opspilot" in {r.arm for r in build_run_table(CASES, runs, verdict_records=vs).table}


def test_rankers_and_chance_need_valid_services():
    runs, _, _, rk = records()
    with pytest.raises(JoinError, match="valid_services is required"):
        build_run_table(CASES, runs, ranker_records=rk)
    with pytest.raises(JoinError, match="valid_services is required"):
        build_run_table(CASES, runs, chance_seed=1)
