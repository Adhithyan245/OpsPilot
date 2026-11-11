"""build_run_table: the main path runs the cross-source checks itself. Synthetic records."""
import pytest

from .eval_helpers import agent, clone, judge, ranker, verdict
from opspilot.eval import io
from opspilot.eval.build import build_run_table
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import JoinError, MixedVersionError, SealedAccessError

CASES = ["c1", "c2"]
VALID = {c: frozenset("abc") for c in CASES}
CFG = EvalConfig({"store": {"schema_version": "1.3.0"}}, "test-config")


@pytest.fixture(autouse=True)
def dev(monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset({"c1", "c2", "c3"}))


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
    out = build_run_table(CASES, runs, CFG, judge_records=js, verdict_records=vs, ranker_records=rk,
                          valid_services=VALID, chance_seed=7)
    arms = {r.arm for r in out.table}
    assert arms == {"agent_alone", "llm_judge", "opspilot", "baro_filter", "baro", "chance"}
    assert set(out.answers) == {"ar-c1-m1-r1-a1"} and len(out.runs) == 2 and len(out.judge_costs) == 1
    out.table.check_primary_complete(CASES)


def test_ranker_and_verdict_config_hashes_are_checked_without_the_caller_asking():
    runs, js, vs, rk = records(ranker_hash="f" * 64)            # one ranker record built from another config
    with pytest.raises(MixedVersionError, match=r"config_sha256.*verifier_config_sha256"):
        build_run_table(CASES, runs, CFG, judge_records=js, verdict_records=vs, ranker_records=rk,
                        valid_services=VALID)


def test_the_hash_check_needs_both_sources():
    runs, js, vs, rk = records(ranker_hash="f" * 64)
    # rankers alone: nothing to compare against, so no error
    out = build_run_table(CASES, runs, CFG, ranker_records=rk, valid_services=VALID)
    assert {r.arm for r in out.table} == {"agent_alone", "baro"}
    # verdict records alone likewise
    assert "opspilot" in {r.arm for r in build_run_table(CASES, runs, CFG, verdict_records=vs).table}


def test_rankers_and_chance_need_valid_services():
    runs, _, _, rk = records()
    with pytest.raises(JoinError, match="valid_services is required"):
        build_run_table(CASES, runs, CFG, ranker_records=rk)
    with pytest.raises(JoinError, match="valid_services is required"):
        build_run_table(CASES, runs, CFG, chance_seed=1)


# ---------------------------------------------------------------- store version of the records

def test_every_agent_and_judge_record_must_carry_the_configured_store_version():
    runs, js, _, _ = records()
    build_run_table(CASES, runs, CFG, judge_records=js)                       # all 1.3.0: fine
    old = [runs[0], agent("c2", status="turn_limit", cost=.1, latency=1.0, store="1.1.0")]
    with pytest.raises(MixedVersionError, match=r"\['1\.1\.0', '1\.3\.0'\].*'1\.3\.0'"):
        build_run_table(CASES, old, CFG, judge_records=js)                    # an agent record on another version
    with pytest.raises(MixedVersionError, match="1.1.0"):
        build_run_table(CASES, runs, CFG, judge_records=[judge(runs[0], cost=.01, latency=.5, store="1.1.0")])
    # a single value that is not the configured one is also refused (not "consistent but wrong")
    stale = [agent(c, store="1.1.0", cost=.1, latency=1.0) for c in CASES]
    with pytest.raises(MixedVersionError, match=r"\['1\.1\.0'\]"):
        build_run_table(CASES, stale, CFG)
    # a record with no store_schema_version counts as a different value
    bare = clone(runs[0], store_schema_version=None)
    with pytest.raises(MixedVersionError, match="<missing>"):
        build_run_table(CASES, [bare, runs[1]], CFG)


def test_the_expected_version_comes_from_the_config():
    runs, _, _, _ = records()
    other = EvalConfig({"store": {"schema_version": "1.4.0"}}, "other-config")
    with pytest.raises(MixedVersionError, match="1.4.0"):
        build_run_table(CASES, runs, other)


# ---------------------------------------------------------------- dev guard at the top

def test_cases_outside_the_dev_split_are_refused_before_anything_is_read():
    runs, _, _, _ = records()
    with pytest.raises(SealedAccessError, match="not in the dev split"):
        build_run_table(["c1", "zz"], runs, CFG)
    # nothing is parsed first: a record that would fail parsing is never reached
    with pytest.raises(SealedAccessError):
        build_run_table(["zz"], [clone(runs[0], status="bogus")], CFG)
    # the explicit final-test flag lifts only this guard (the rest of the checks still run)
    with pytest.raises(JoinError, match="not in the split"):
        build_run_table(["zz"], runs, CFG, final_test=True)


def test_verdict_checks_can_be_limited_to_some_models():
    a1, a2 = agent("c1", cost=.1, latency=1.0), agent("c1", model_key="m2", cost=.1, latency=1.0)
    runs = [a1, a2]
    vs = [verdict(a1, "opspilot", "accept"), verdict(a1, "baro_filter", "reject", checks=("fail",))]
    with pytest.raises(Exception, match="no 'opspilot' verdict record"):               # m2 has no records
        build_run_table(["c1"], runs, CFG, verdict_records=vs)
    out = build_run_table(["c1"], runs, CFG, verdict_records=vs, verdict_model_keys=["m1"])
    series = {(r.model_key, r.arm) for r in out.table}
    assert series == {("m1", "agent_alone"), ("m2", "agent_alone"), ("m1", "opspilot"), ("m1", "baro_filter")}
