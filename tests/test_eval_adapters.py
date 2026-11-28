"""Run table and the four adapters (src/opspilot/eval/table.py, adapters.py), against docs/eval/metrics.md
sections 3, 8, 9 and 10. Synthetic fixtures plus Rohit's joinable re2-tt-004 set; dev labels only;
no metric is computed."""
from pathlib import Path

import pytest

from opspilot.eval import adapters as ad
from opspilot.eval import io
from opspilot.eval.errors import (ChainError, DuplicateKeyError, IncompleteTableError, JoinError,
                                  MissingRecordError, MixedVersionError, RecordError)
from opspilot.eval.table import RunRow, RunTable

from .eval_helpers import DEL, HASH, agent, archive_config, clone, judge, load_joinable, ranker, verdict

CASES = ["c1", "c2"]


# ------------------------------------------------------------------ run table

def row(**kw):
    base = dict(case_id="c1", model_key="m1", repeat=1, arm="agent_alone", variant=None, judge_model_key=None,
                run_id="r1", attempt=1, status="submitted", decision="accept", score=0.5)
    base.update(kw)
    return RunRow(**base)


def test_key_has_all_eight_fields_and_duplicates_name_both_sources():
    r = row(source="a.json")
    assert r.key == ("c1", "m1", 1, "agent_alone", None, None, "r1", 1)
    t = RunTable([r])
    with pytest.raises(DuplicateKeyError, match=r"a\.json.*b\.json"):
        t.add(row(source="b.json", score=0.9))
    # each key field distinguishes rows
    t.extend([row(repeat=2), row(attempt=2), row(variant="v"), row(run_id="r2"), row(case_id="c2"),
              row(model_key="m2")])
    t.add(row(arm="llm_judge", judge_model_key="j1"))
    t.add(row(arm="llm_judge", judge_model_key="j2"))
    assert len(t) == 9


@pytest.mark.parametrize("kw", [
    dict(arm="nope"), dict(decision="maybe"), dict(repeat=0), dict(attempt=True), dict(variant=""),
    dict(judge_model_key="j"),                                  # only llm_judge rows carry one
    dict(arm="llm_judge"),                                      # llm_judge rows must carry one
    dict(model_key="none"), dict(arm="baro", model_key="m1", decision="none", status="ok"),
    dict(decision="none"), dict(decision="abstain", score=0.1), dict(score=float("nan")),
    dict(status="weird"), dict(run_id=None), dict(status="missing", run_id=None, decision="accept"),
])
def test_bad_rows_are_rejected(kw):
    with pytest.raises(RecordError):
        row(**kw)


def test_ranker_row_shapes():
    assert row(arm="baro", model_key="none", decision="none", status="ok", score=None).decision == "none"
    with pytest.raises(RecordError):
        row(arm="baro", model_key="none", decision="accept", status="ok")
    with pytest.raises(RecordError):
        row(arm="baro", model_key="none", decision="abstain", status="ok", score=None)
    with pytest.raises(RecordError):
        row(arm="baro", model_key="none", decision="abstain", status="missing", run_id=None, score=None)


def test_primary_selection_and_completeness():
    t = RunTable([row(case_id="c1"), row(case_id="c1", repeat=2, run_id="r2"), row(case_id="c1", attempt=2, run_id="r3"),
                  row(case_id="c2", run_id="r4")])
    assert {r.run_id for r in t.primary()} == {"r1", "r4"}
    t.check_primary_complete(CASES)
    with pytest.raises(IncompleteTableError, match="without a primary row"):
        t.check_primary_complete(["c1", "c2", "c3"])
    with pytest.raises(IncompleteTableError, match="outside the split"):
        t.check_primary_complete(["c1"])
    t.add(row(case_id="c2", run_id="r5"))
    with pytest.raises(IncompleteTableError, match="more than one"):
        t.check_primary_complete(CASES)


# ------------------------------------------------------------------ A. agent runs

def test_agent_alone_rows_and_missing_case():
    runs = ad.parse_agent_runs([agent("c1", conf=0.8), agent("c1", repeat=2, conf=0.6),
                                agent("c2", status="turn_limit")])
    rows = ad.agent_alone_rows(runs, CASES)
    by = {(r.case_id, r.repeat): r for r in rows}
    assert (by["c1", 1].decision, by["c1", 1].score, by["c1", 1].agent_confidence) == ("accept", 0.8, 0.8)
    assert by["c1", 2].score == 0.6                                  # repeats stay in the table
    assert (by["c2", 1].decision, by["c2", 1].status, by["c2", 1].score) == ("abstain", "turn_limit", None)
    # second model with no runs at all: every case is 'missing'
    rows = ad.agent_alone_rows(runs, CASES, model_keys=["m1", "m2"])
    miss = [r for r in rows if r.model_key == "m2"]
    assert [(r.case_id, r.status, r.decision, r.run_id) for r in miss] == [
        ("c1", "missing", "abstain", None), ("c2", "missing", "abstain", None)]
    t = RunTable(rows)
    t.check_primary_complete(CASES)


def test_missing_only_when_repeat1_attempt1_is_absent():
    runs = ad.parse_agent_runs([agent("c1", repeat=2)])
    rows = ad.agent_alone_rows(runs, ["c1"])
    assert [(r.repeat, r.status) for r in rows if r.attempt == 1] == [(2, "submitted"), (1, "missing")]


def test_agent_parse_errors():
    with pytest.raises(DuplicateKeyError, match="run_id"):
        ad.parse_agent_runs([agent("c1", run_id="x"), agent("c2", run_id="x")])
    with pytest.raises(DuplicateKeyError, match="case/model_key/repeat/attempt"):
        ad.parse_agent_runs([agent("c1", run_id="x"), agent("c1", run_id="y")])
    with pytest.raises(JoinError, match="no attempt-1"):
        ad.parse_agent_runs([agent("c1", attempt=2)])
    with pytest.raises(RecordError, match="unknown agent run status"):
        ad.parse_agent_runs([agent("c1", status="great")])
    for bad_conf in (None, 1.5, "0.5", True):
        with pytest.raises(RecordError, match="confidence"):
            ad.parse_agent_runs([agent("c1", conf=bad_conf)])
    with pytest.raises(RecordError, match="record_type"):
        r = agent("c1")
        r.data["record_type"] = "judge_run"
        ad.parse_agent_runs([r])
    with pytest.raises(JoinError, match="not in the split"):
        ad.agent_alone_rows(ad.parse_agent_runs([agent("zzz")]), CASES)
    with pytest.raises(JoinError, match="not in the evaluation"):
        ad.agent_alone_rows(ad.parse_agent_runs([agent("c1")]), CASES, model_keys=["other"])


def test_repeat_absent_is_an_error_unless_opted_in():
    r = agent("c1", with_repeat=False)
    with pytest.raises(RecordError, match="repeat"):
        ad.parse_agent_runs([r])
    assert ad.parse_agent_runs([r], assume_first_repeat=True)[0].repeat == 1


# ------------------------------------------------------------------ B. judge

def test_judge_rows_per_judge_model_and_abstains():
    a1, a2, a3 = agent("c1"), agent("c2", status="refusal"), agent("c1", repeat=2)
    runs = ad.parse_agent_runs([a1, a2, a3])
    recs = [judge(a1, "j1", conf=0.7), judge(a1, "j2", verdict="reject", conf=0.2), judge(a3, "j1", status="api_error"),
            judge(a3, "j2")]
    rows = ad.judge_rows(recs, runs, CASES)
    by = {(r.case_id, r.repeat, r.judge_model_key): r for r in rows}
    assert by["c1", 1, "j1"].decision == "accept" and by["c1", 1, "j1"].score == 0.7
    assert by["c1", 1, "j2"].decision == "reject"                       # one arm per judge, never pooled
    assert by["c1", 2, "j1"].decision == "abstain" and by["c1", 2, "j1"].status == "api_error"
    assert by["c1", 2, "j1"].score is None
    assert all(by["c1", 1, k].agent_confidence == 0.8 and by["c1", 1, k].model_key == "m1" for k in ("j1", "j2"))
    # non-submitted agent diagnosis: an abstain row per judge model with the agent's status
    assert [(by["c2", 1, k].decision, by["c2", 1, k].status) for k in ("j1", "j2")] == [("abstain", "refusal")] * 2
    RunTable(rows).check_primary_complete(CASES)


def test_judge_missing_case_is_an_abstain_row():
    a1 = agent("c1")
    rows = ad.judge_rows([judge(a1)], ad.parse_agent_runs([a1]), CASES)
    assert [(r.case_id, r.status, r.run_id) for r in rows if r.case_id == "c2"] == [("c2", "missing", None)]


def test_judge_errors():
    a1, a2 = agent("c1"), agent("c2")
    runs = ad.parse_agent_runs([a1, a2])
    with pytest.raises(MissingRecordError, match="no judge run"):
        ad.judge_rows([judge(a1)], runs, CASES)                                  # c2 submitted, never judged
    with pytest.raises(MissingRecordError):
        ad.judge_rows([judge(a1, "j1"), judge(a2, "j1"), judge(a1, "j2")], runs, CASES)   # j2 skipped c2
    with pytest.raises(DuplicateKeyError, match="judge run"):
        ad.judge_rows([judge(a1), judge(a1, source="dup.json"), judge(a2)], runs, CASES)
    orphan = clone(judge(a1), judged_run_id="nope")
    with pytest.raises(JoinError, match="matches no agent run"):
        ad.judge_rows([orphan], runs, CASES)
    with pytest.raises(JoinError, match="case_id"):
        ad.judge_rows([clone(judge(a1), case_id="c2")], runs, CASES)
    with pytest.raises(JoinError, match="judged_model_id"):
        ad.judge_rows([clone(judge(a1), judged_model_id="other")], runs, CASES)
    refused = agent("c1", status="refusal")
    with pytest.raises(JoinError, match="did not submit"):
        ad.judge_rows([judge(refused)], ad.parse_agent_runs([refused]), ["c1"])
    with pytest.raises(RecordError, match="judge_verdict"):
        ad.judge_rows([judge(a1, conf=1.4)], runs, CASES)
    with pytest.raises(JoinError, match="not in the evaluation"):
        ad.judge_rows([judge(a1, "j1"), judge(a2, "j1")], runs, CASES, judge_model_keys=["j9"])


# ------------------------------------------------------------------ C. verdict records

def setup_one(case="c1", **kw):
    a = agent(case, **kw)
    return a, ad.parse_agent_runs([a])


def test_verdict_rows_basic_and_abstains():
    a1, a2 = agent("c1", conf=0.8), agent("c2", status="max_tokens")
    runs = ad.parse_agent_runs([a1, a2])
    recs = [verdict(a1, "opspilot", "accept"), verdict(a1, "baro_filter", "reject", checks=("fail",))]
    rows = ad.verdict_rows(recs, runs, CASES)
    by = {(r.case_id, r.arm): r for r in rows}
    o = by["c1", "opspilot"]
    assert (o.decision, o.score, o.agent_confidence, o.status, o.router_action) == ("accept", 2.0, 0.8, "submitted", "final")
    assert (o.verifier_version, o.verifier_config_sha256) == ("0.1.0", HASH)
    assert by["c1", "baro_filter"].decision == "reject" and by["c1", "baro_filter"].score == 0.0
    assert [(by["c2", a].decision, by["c2", a].status) for a in ad.VERIFIER_ARMS] == [("abstain", "max_tokens")] * 2
    RunTable(rows).check_primary_complete(CASES)


def test_verdict_missing_record_and_missing_case():
    a1 = agent("c1")
    runs = ad.parse_agent_runs([a1])
    with pytest.raises(MissingRecordError, match="baro_filter"):
        ad.verdict_rows([verdict(a1, "opspilot")], runs, ["c1"])
    rows = ad.verdict_rows([verdict(a1, "opspilot")], runs, ["c1"], arms=["opspilot"])
    assert len(rows) == 1
    rows = ad.verdict_rows([verdict(a1, "opspilot"), verdict(a1, "baro_filter")], runs, CASES)
    assert {(r.case_id, r.arm, r.status) for r in rows if r.case_id == "c2"} == {
        ("c2", "opspilot", "missing"), ("c2", "baro_filter", "missing")}


def test_r1_score_rules():
    a, runs = setup_one()
    for bad in (None, 1.5, True, -1, 3):          # null, non-integer, bool, negative, != passed count (2)
        with pytest.raises(RecordError, match="R1"):
            ad.verdict_rows([clone(verdict(a), score=bad)], runs, ["c1"], arms=["opspilot"])
    gone = clone(verdict(a), score=DEL)
    assert "score" not in gone.data
    with pytest.raises(RecordError, match="R1"):
        ad.verdict_rows([gone], runs, ["c1"], arms=["opspilot"])


def _chk(*pairs):
    return [{"check_id": f"check{i}", "status": st, "reason": "r", "evidence_ids_used": [],
             "missing_evidence": list(me)} for i, (st, me) in enumerate(pairs, 1)]


def _d(version, score, checks):
    return {"schema_version": version, "score": score, "checks": checks}


@pytest.mark.parametrize("pairs, good", [
    ([("pass", ()), ("fail", ()), ("abstain", ())], 1 / 2),            # not-applicable abstain left out
    ([("pass", ()), ("abstain", ("e",)), ("fail", ())], 1 / 3),        # abstain naming evidence applies
    ([("pass", ()), ("pass", ()), ("pass", ())], 1.0),
    ([("fail", ()), ("fail", ())], 0.0),
    ([("abstain", ()), ("abstain", ())], 0.0),                          # nothing applies: 0.0 (D9 (c), D5)
])
def test_r1_v120_score_is_passes_over_applicable(pairs, good):
    ad._check_score("s", _d("1.2.0", good, _chk(*pairs)))             # exact, incl. 1/3
    for bad in (None, True, float("nan"), -0.1, 1.5, "0.5", good + 0.01 if good < 0.98 else good - 0.01):
        with pytest.raises(RecordError, match="R1"):
            ad._check_score("s", _d("1.2.0", bad, _chk(*pairs)))


def test_r1_v120_rejects_the_pass_count_and_zero_applicable_must_be_zero():
    with pytest.raises(RecordError, match="R1"):                       # 1.1.0-style count in a 1.2.0 record
        ad._check_score("s", _d("1.2.0", 2, _chk(("pass", ()), ("pass", ()), ("fail", ()))))
    with pytest.raises(RecordError, match="R1"):                       # no applicable check -> not 1.0
        ad._check_score("s", _d("1.2.0", 1.0, _chk(("abstain", ()))))


def test_r1_v110_keeps_the_pass_count_and_refuses_fractions():
    ad._check_score("s", _d("1.1.0", 2, _chk(("pass", ()), ("pass", ()), ("abstain", ()))))
    with pytest.raises(RecordError, match="R1"):
        ad._check_score("s", _d("1.1.0", 2 / 3, _chk(("pass", ()), ("pass", ()), ("abstain", ()))))


needs_120 = pytest.mark.skipif(
    '"1.2.0"' not in (Path(__file__).resolve().parents[1] / "schemas" / "verdict_record.v1.json").read_text(),
    reason="verdict_record schema 1.2.0 (PR #57) is not on this branch")


@needs_120
def test_v120_record_rows_carry_the_fractional_score_and_zero_applicable_ranks_last():
    a, runs = setup_one()
    one = ad.verdict_rows([verdict(a, rv="1.2.0", v="reject", checks=("pass", "fail", "fail"))], runs, ["c1"],
                          arms=["opspilot"])
    assert one[0].score == 1 / 3
    none = ad.verdict_rows([verdict(a, rv="1.2.0", v="not_sure", checks=("abstain", "abstain", "abstain"))],
                           runs, ["c1"], arms=["opspilot"])
    assert none[0].score == 0.0


def test_schema_violation_and_previous_run_id_rule():
    a, runs = setup_one()
    with pytest.raises(RecordError, match="verdict_record"):
        ad.verdict_rows([clone(verdict(a), arm="other")], runs, ["c1"], arms=["opspilot"])
    with pytest.raises(RecordError, match="previous_run_id"):
        ad.verdict_rows([clone(verdict(a), diagnosis__previous_run_id="x")], runs, ["c1"], arms=["opspilot"])


def test_r5_duplicate_key_names_both_files():
    a, runs = setup_one()
    v = verdict(a, source="one.json")
    dup = verdict(a, source="two.json", v="reject")
    with pytest.raises(DuplicateKeyError, match=r"one\.json.*two\.json"):
        ad.verdict_rows([v, dup], runs, ["c1"], arms=["opspilot"])
    # the same diagnosis in a variant is a different key
    rows = ad.verdict_rows([v, verdict(a, variant="baro_onset")], runs, ["c1"], arms=["opspilot"])
    assert sorted(str(r.variant) for r in rows) == ["None", "baro_onset"]


def test_r6_join_consistency():
    a, runs = setup_one()
    arms = ["opspilot"]
    with pytest.raises(JoinError, match="matches no agent run"):
        ad.verdict_rows([clone(verdict(a), diagnosis__run_id="ghost")], runs, ["c1"], arms=arms)
    with pytest.raises(JoinError, match="attempt"):
        ad.verdict_rows([clone(verdict(a), diagnosis__attempt=3, diagnosis__previous_run_id="p")], runs, ["c1"], arms=arms)
    with pytest.raises(JoinError, match="model_id"):
        ad.verdict_rows([verdict(a, model_id="other")], runs, ["c1"], arms=arms)
    with pytest.raises(JoinError, match="diagnosis_schema_version"):
        ad.verdict_rows([verdict(a, schema="9.9.9")], runs, ["c1"], arms=arms)
    with pytest.raises(JoinError, match="case_id"):
        ad.verdict_rows([clone(verdict(a), case_id="c2")], runs, CASES, arms=arms)
    bad = agent("c1", status="invalid_submission")
    with pytest.raises(JoinError, match="did not submit"):
        ad.verdict_rows([verdict(bad)], ad.parse_agent_runs([bad]), ["c1"], arms=arms)


def test_r2_joined_run_without_confidence():
    a, runs = setup_one()
    broken = [ad.AgentRun(**{**runs[0].__dict__, "agent_confidence": None})]
    with pytest.raises(JoinError, match="R2"):
        ad.verdict_rows([verdict(a)], broken, ["c1"], arms=["opspilot"])


def retry_chain():
    a1, a2 = agent("c1", attempt=1), agent("c1", attempt=2)
    v1 = verdict(a1, v="reject", action="sent_back", checks=("fail", "pass", "pass"), source="v1.json")
    v2 = verdict(a2, previous=a1.data["run_id"], source="v2.json")
    return a1, a2, v1, v2


def test_r3_valid_chain_and_final_row_selection():
    a1, a2, v1, v2 = retry_chain()
    runs = ad.parse_agent_runs([a1, a2])
    rows = ad.verdict_rows([v1, v2], runs, ["c1"], arms=["opspilot"])
    assert [(r.attempt, r.decision, r.router_action) for r in sorted(rows, key=lambda r: r.attempt)] == [
        (1, "reject", "sent_back"), (2, "accept", "final")]
    t = RunTable(rows)
    assert [r.attempt for r in t.primary()] == [1]                       # primary reads attempt 1
    assert [r.attempt for r in t.rows(router_action="final")] == [2]     # retry analysis reads the final one


def test_r3_chain_breaks():
    a1, a2, v1, v2 = retry_chain()
    runs = ad.parse_agent_runs([a1, a2])
    arms = ["opspilot"]
    run = lambda recs: ad.verdict_rows(recs, runs, ["c1"], arms=arms)   # noqa: E731
    with pytest.raises(ChainError, match="no successor"):                       # (c) sent_back, nothing after
        run([v1])
    with pytest.raises(ChainError, match="previous_run_id"):                    # (b) wrong pointer
        run([v1, clone(v2, diagnosis__previous_run_id="elsewhere")])
    with pytest.raises(ChainError, match="no successor"):      # (d) last record is sent_back
        run([v1, clone(v2, verdict="reject", router__action="sent_back", router__feedback="again",
                       diagnosis__previous_run_id=a1.data["run_id"], score=2)])
    with pytest.raises(ChainError, match="later attempt exists"):               # final followed by a retry
        run([clone(v1, router__action="final", router__feedback=None), v2])
    # gap: attempt 3 without 2
    a3 = agent("c1", attempt=3)
    runs3 = ad.parse_agent_runs([a1, a2, a3])
    v3 = verdict(a3, previous=a2.data["run_id"])
    with pytest.raises(ChainError, match="gap"):
        ad.verdict_rows([v1, v3], runs3, ["c1"], arms=arms)
    # fork: two attempt-2 records (different run IDs) pointing at the same previous run
    a2b = agent("c1", attempt=2, run_id="other-a2", model_key="m1")
    with pytest.raises(DuplicateKeyError):                                      # same (case, model, repeat, attempt)
        ad.parse_agent_runs([a1, a2, a2b])
    # no attempt-1 record in the chain
    with pytest.raises(ChainError, match="exactly one attempt-1"):
        run([v2])


def test_r3_chains_are_separate_per_arm_variant_model_and_repeat():
    a1, a2, v1, v2 = retry_chain()
    b1, b2 = agent("c1", model_key="m2"), agent("c1", repeat=2)
    runs = ad.parse_agent_runs([a1, a2, b1, b2])
    recs = [v1, v2, verdict(b1), verdict(b2), verdict(a1, "baro_filter"), verdict(b1, "baro_filter"),
            verdict(b2, "baro_filter"), verdict(a1, variant="baro_onset", v="reject", action="final"),
            verdict(b1, variant="baro_onset", v="reject", action="final")]   # the variant covers every diagnosis
    rows = ad.verdict_rows(recs, runs, ["c1"])
    assert len(rows) == 9


def test_mixed_versions_stop_the_harness_listing_values(tmp_path):
    a, runs = setup_one()
    b = agent("c2")
    runs = ad.parse_agent_runs([a, b])
    with pytest.raises(MixedVersionError, match=r"verifier_version.*0\.1\.0.*0\.2\.0"):
        ad.verdict_rows([verdict(a), verdict(b, ver="0.2.0")], runs, CASES, arms=["opspilot"])
    # a second, different config (same [checks], so rule 9 holds), archived under its own hash
    from opspilot.verifier.record import CONFIG_PATH
    other = archive_config(tmp_path / "configs", CONFIG_PATH.read_text() + "\n[extra]\nk = 1\n")
    assert other != HASH
    with pytest.raises(MixedVersionError, match="verifier_config_sha256"):
        ad.verdict_rows([verdict(a), verdict(b, sha=other)], runs, CASES, arms=["opspilot"],
                        config_archive_dir=tmp_path / "configs")


# ------------------------------------------------------------------ D. rankers

VS = {"c1": frozenset({"a", "b", "c"}), "c2": frozenset({"a", "b", "c"})}


def test_ranker_rows_ok_tie_unscored_and_abstains():
    recs = [ranker("c1", scores=(0.9, 0.5, None)), ranker("c2", status="no_anomaly"),
            ranker("c1", ranker_name="baro_multisource", scores=(None, None, None)),
            ranker("c2", ranker_name="baro_multisource", status="error")]
    rows = ad.ranker_rows(recs, CASES, VS)
    by = {(r.case_id, r.arm): r for r in rows}
    ok = by["c1", "baro"]
    assert (ok.model_key, ok.repeat, ok.attempt, ok.decision, ok.status, ok.score, ok.n_unscored) == (
        "none", 1, 1, "none", "ok", 0.9, 1)
    assert ok.run_id == "rk-c1-baro-None" and ok.ranked[0] == ("a", 0.9)
    assert (by["c2", "baro"].decision, by["c2", "baro"].status, by["c2", "baro"].score) == ("abstain", "no_anomaly", None)
    rank_only = by["c1", "baro_multisource"]
    assert rank_only.score is None and rank_only.decision == "none" and rank_only.n_unscored == 3
    assert by["c2", "baro_multisource"].status == "error"
    RunTable(rows).check_primary_complete(CASES)


def test_ranker_variant_is_its_own_series():
    rows = ad.ranker_rows([ranker("c1"), ranker("c1", variant="baro_onset")], ["c1"], VS)
    assert sorted(str(r.variant) for r in rows) == ["None", "baro_onset"]
    with pytest.raises(MissingRecordError, match="baro_onset"):
        ad.ranker_rows([ranker("c1"), ranker("c2"), ranker("c1", variant="baro_onset")], CASES, VS)


@pytest.mark.parametrize("entity", ["ts", "front", "session", "queue", "loadgenerator"])
def test_entities_outside_valid_services_are_refused_by_the_harness(entity):
    # the schema accepts the name (tests/test_ranker_output.py); the exact-set rule refuses it
    with pytest.raises(RecordError, match=rf"extra \['{entity}'\]"):
        ad.ranker_rows([ranker("c1", services=(entity, "b", "c"), scores=(1, .5, .4)), ranker("c2")], CASES, VS)


def test_ranker_run_id_is_unique_within_one_input_set():
    a, b = ranker("c1", run_id="same", source="a.json"), ranker("c2", run_id="same", source="b.json")
    with pytest.raises(DuplicateKeyError, match=r"duplicate ranker run_id 'same'.*a\.json.*b\.json"):
        ad.ranker_rows([a, b], CASES, VS)
    # the same run_id on a different ranker or variant is also a repeat: it must be unique in the whole set
    c = ranker("c1", ranker_name="baro_multisource", run_id="same", source="c.json")
    with pytest.raises(DuplicateKeyError, match="duplicate ranker run_id"):
        ad.ranker_rows([a, c], CASES, VS, expected=[("baro", None)])


def test_ranker_errors():
    good = [ranker("c1"), ranker("c2")]
    with pytest.raises(MissingRecordError, match="no 'baro'"):
        ad.ranker_rows([ranker("c1")], CASES, VS)
    with pytest.raises(MissingRecordError):
        ad.ranker_rows([], CASES, VS, expected=[("baro", None)])
    with pytest.raises(DuplicateKeyError, match="dup"):
        ad.ranker_rows(good + [ranker("c1", run_id="other", source="dup.json")], CASES, VS)
    with pytest.raises(JoinError, match="not in the split"):
        ad.ranker_rows(good + [ranker("c9")], CASES, VS)
    with pytest.raises(RecordError, match="fails ranker_output"):
        ad.ranker_rows([clone(good[0], status="bogus"), good[1]], CASES, VS)
    with pytest.raises(RecordError, match="missing"):                            # service absent from ranked
        ad.ranker_rows([ranker("c1", services=("a", "b"), scores=(0.9, 0.5)), good[1]], CASES, VS)
    with pytest.raises(RecordError, match="extra"):                              # service the case does not have
        ad.ranker_rows([good[0], ranker("c2", services=("a", "b", "c", "d"), scores=(1, .5, .4, .3))], CASES, VS)
    with pytest.raises(RecordError, match="order"):                              # not score-descending
        ad.ranker_rows([ranker("c1", scores=(0.5, 0.9, 0.5)), good[1]], CASES, VS)
    with pytest.raises(RecordError, match="order"):                              # tie not in name order
        ad.ranker_rows([ranker("c1", services=("a", "c", "b"), scores=(0.9, 0.5, 0.5)), good[1]], CASES, VS)
    with pytest.raises(RecordError, match="order"):                              # unscored before scored
        ad.ranker_rows([ranker("c1", scores=(None, 0.9, 0.5)), good[1]], CASES, VS)
    with pytest.raises(JoinError, match="no valid-service list"):
        ad.ranker_rows(good, CASES, {"c1": VS["c1"]})
    with pytest.raises(RecordError, match="exactly the case's valid services"):  # entity outside valid_services
        ad.ranker_rows([ranker("c1", services=("ts", "b", "c"), scores=(1, .5, .4)), good[1]], CASES, VS)


def test_ranker_ignores_ranked_for_no_anomaly():
    r = ranker("c1", status="no_anomaly")
    r.data["ranked"] = [{"service": "zzz", "score": 1.0}]        # schema leaves no_anomaly unconstrained
    rows = ad.ranker_rows([r], ["c1"], VS)
    assert rows[0].decision == "abstain" and rows[0].ranked is None


# ------------------------------------------------------------------ Rohit's joinable re2-tt-004 set

@pytest.fixture(scope="module")
def joinable():
    j = load_joinable()
    runs = ad.parse_agent_runs([j["agent_run.a1.json"], j["agent_run.a2.json"]], assume_first_repeat=True)
    return j, runs


def test_joinable_case_is_a_dev_case_with_a_dev_label():
    assert "re2-tt-004" in io.dev_case_ids()
    assert io.load_dev_labels()["re2-tt-004"].root_cause_service == "ts-order-service"


def test_joinable_agent_judge_verdict_rows(joinable):
    j, runs = joinable
    case = ["re2-tt-004"]
    table = RunTable()
    table.extend(ad.agent_alone_rows(runs, case))
    table.extend(ad.judge_rows([j["judge_run.json"]], runs, case))
    table.extend(ad.verdict_rows([j["verdict_record.opspilot.a1.json"], j["verdict_record.opspilot.a2.json"],
                                  j["verdict_record.baro_filter.a1.json"]], runs, case))
    table.check_primary_complete(case)
    prim = {(r.arm, r.attempt): r for r in table.primary()}
    assert set(prim) == {("agent_alone", 1), ("llm_judge", 1), ("opspilot", 1), ("baro_filter", 1)}
    assert prim["llm_judge", 1].judge_model_key == "example-judge" and prim["llm_judge", 1].decision == "accept"
    assert prim["opspilot", 1].decision == "reject" and prim["opspilot", 1].router_action == "sent_back"
    assert prim["baro_filter", 1].decision == "accept" and prim["baro_filter", 1].score == 1
    assert {r.model_key for r in table} == {"example"} | set()
    final = table.rows(arm="opspilot", router_action="final")
    assert [(r.attempt, r.decision, r.run_id) for r in final] == [(2, "accept", "example-agent-run-a2")]
    assert all(r.agent_confidence == 0.8 for r in table if r.arm != "baro")


def test_joinable_fixture_without_assume_first_repeat_is_refused(joinable):
    j, _ = joinable
    with pytest.raises(RecordError, match="repeat"):
        ad.parse_agent_runs([j["agent_run.a1.json"]])


def test_joinable_breakages_are_caught(joinable):
    j, runs = joinable
    case = ["re2-tt-004"]
    v1, v2, vb = (j["verdict_record.opspilot.a1.json"], j["verdict_record.opspilot.a2.json"],
                  j["verdict_record.baro_filter.a1.json"])
    with pytest.raises(ChainError):                              # drop the retry record: sent_back has no successor
        ad.verdict_rows([v1, vb], runs, case)
    with pytest.raises(MissingRecordError):                      # drop the baro record
        ad.verdict_rows([v1, v2], runs, case)
    with pytest.raises(DuplicateKeyError):
        ad.verdict_rows([v1, v1, v2, vb], runs, case)
    with pytest.raises(MixedVersionError):
        ad.verdict_rows([v1, clone(v2, versions__verifier_version="9.9"), vb], runs, case)
    with pytest.raises(JoinError):                               # judge points at a run that is not there
        ad.judge_rows([clone(j["judge_run.json"], judged_run_id="gone")], runs, case)


# ---------------------------------------------------------------- completeness is checked for attempt 1 only

def test_r5_and_judge_completeness_apply_to_attempt_1_only():
    a1, a2 = agent("c1", attempt=1), agent("c1", attempt=2)
    runs = ad.parse_agent_runs([a1, a2])
    # records and judge runs for attempt 1 only: attempt 2 is not required to have any
    rows = ad.verdict_rows([verdict(a1)], runs, ["c1"], arms=["opspilot"])
    assert [r.attempt for r in rows] == [1]
    assert [r.attempt for r in ad.judge_rows([judge(a1)], runs, ["c1"])] == [1]
    # but a missing attempt-1 record or judge run is an error
    with pytest.raises(MissingRecordError, match="no 'opspilot' verdict record"):
        ad.verdict_rows([], runs, ["c1"], arms=["opspilot"])
    with pytest.raises(MissingRecordError, match="no judge run"):
        ad.judge_rows([], runs, ["c1"], judge_model_keys=["j1"])


def test_completeness_is_for_repeat_1_only_for_verdict_records_and_judges():
    # metrics.md R5: both checks are for attempt 1 and repeat 1 (the main analysis)
    r1, r2 = agent("c1", repeat=1), agent("c1", repeat=2)
    runs = ad.parse_agent_runs([r1, r2])
    assert len(ad.judge_rows([judge(r1)], runs, ["c1"])) == 1                  # repeat 2 needs no judge run
    rows = ad.verdict_rows([verdict(r1)], runs, ["c1"], arms=["opspilot"])     # nor a verdict record
    assert [(r.repeat, r.attempt) for r in rows] == [(1, 1)]
    # a record for the repeat, if there is one, is read and kept in the table (the main analysis skips it)
    both = ad.verdict_rows([verdict(r1), verdict(r2)], runs, ["c1"], arms=["opspilot"])
    assert sorted(r.repeat for r in both) == [1, 2]
    # but a missing repeat-1 record is still an error
    with pytest.raises(MissingRecordError, match="no 'opspilot' verdict record"):
        ad.verdict_rows([verdict(r2)], runs, ["c1"], arms=["opspilot"])


# ---------------------------------------------------------------- R3 (c): a retry that did not submit

def test_r3_sent_back_then_a_non_submitted_run_ends_as_abstain():
    a1 = agent("c1", attempt=1)
    a2 = agent("c1", attempt=2, status="turn_limit")                  # the retry ran out of turns: no diagnosis
    v1 = verdict(a1, v="reject", action="sent_back", checks=("fail", "pass", "pass"), source="v1.json")
    runs = ad.parse_agent_runs([a1, a2])
    rows = ad.verdict_rows([v1], runs, ["c1"], arms=["opspilot"])      # no error
    by_attempt = {r.attempt: r for r in rows}
    assert sorted(by_attempt) == [1, 2]
    first, last = by_attempt[1], by_attempt[2]
    assert (first.decision, first.router_action, first.status) == ("reject", "sent_back", "submitted")
    # the chain ends as an abstain that carries the agent's status, and is the row of record
    assert (last.decision, last.status, last.router_action, last.score) == ("abstain", "turn_limit", "final", None)
    assert (last.run_id, last.model_key, last.repeat, last.arm, last.variant) == (
        a2.data["run_id"], "m1", 1, "opspilot", None)
    t = RunTable(rows)
    assert [r.attempt for r in t.primary()] == [1]                     # the primary analysis reads attempt 1
    assert [(r.attempt, r.decision) for r in t.rows(router_action="final")] == [(2, "abstain")]


def test_r3_sent_back_then_nothing_is_an_error():
    a1 = agent("c1", attempt=1)
    v1 = verdict(a1, v="reject", action="sent_back", checks=("fail", "pass", "pass"), source="v1.json")
    runs = ad.parse_agent_runs([a1])
    with pytest.raises(ChainError, match="neither a verdict record nor an agent run record at attempt 2"):
        ad.verdict_rows([v1], runs, ["c1"], arms=["opspilot"])


def test_r3_the_next_run_must_be_the_same_chain_and_must_not_have_submitted():
    a1 = agent("c1", attempt=1)
    v1 = verdict(a1, v="reject", action="sent_back", checks=("fail", "pass", "pass"), source="v1.json")
    # a non-submitted attempt-2 run of a different repeat is not this chain's successor
    other = [agent("c1", repeat=2, attempt=1), agent("c1", repeat=2, attempt=2, status="turn_limit")]
    runs = ad.parse_agent_runs([a1] + other)
    with pytest.raises(ChainError, match="no successor"):
        ad.verdict_rows([v1, verdict(other[0])], runs, ["c1"], arms=["opspilot"])
    # a submitted attempt-2 run with no verdict record is still an error
    runs = ad.parse_agent_runs([a1, agent("c1", attempt=2)])
    with pytest.raises(ChainError, match="was submitted and has no verdict record"):
        ad.verdict_rows([v1], runs, ["c1"], arms=["opspilot"])


# ---------------------------------------------------------------- ranker and verdict config hashes agree

def test_ranker_and_verdict_records_must_carry_the_same_config_hash():
    a, runs = setup_one()
    vrows = ad.verdict_rows([verdict(a)], runs, CASES, arms=["opspilot"])
    good = [ranker("c1"), ranker("c2")]                                     # both use the committed config's hash
    ad.check_ranker_config_hashes(good, vrows)                              # same value: fine
    other = clone(good[0], versions__config_sha256="f" * 64)
    with pytest.raises(MixedVersionError, match=r"config_sha256.*f{64}.*verifier_config_sha256"):
        ad.check_ranker_config_hashes([other, good[1]], vrows)             # one ranker record differs
    with pytest.raises(MixedVersionError):
        ad.check_ranker_config_hashes([other], vrows)                      # all differ from the verdict records
    ad.check_ranker_config_hashes([other], [])                             # no verdict records: nothing to compare
    ad.check_ranker_config_hashes([], vrows)
    with pytest.raises(RecordError, match="no versions.config_sha256"):
        ad.check_ranker_config_hashes([clone(good[0], versions__config_sha256=DEL)], vrows)


# ---------------------------------------------------------------- record_type is required

def test_record_type_is_required_not_optional():
    for field_fn, build in ((ad.parse_agent_runs, lambda: agent("c1")),
                            (ad.parse_agent_answers, lambda: agent("c1"))):
        with pytest.raises(RecordError, match="record_type is None, expected 'agent_run'"):
            field_fn([clone(build(), record_type=DEL)])
        with pytest.raises(RecordError, match="record_type is 'judge_run'"):
            field_fn([clone(build(), record_type="judge_run")])
    r1 = agent("c1")
    runs = ad.parse_agent_runs([r1])
    with pytest.raises(RecordError, match="record_type is None, expected 'judge_run'"):
        ad.judge_rows([clone(judge(r1), record_type=DEL)], runs, ["c1"])
    with pytest.raises(RecordError, match="record_type is None, expected 'judge_run'"):
        ad.parse_judge_costs([clone(judge(r1), record_type=DEL)])


# ---------------------------------------------------------------- the sweep owns attempt 1 (R5)

def test_a_second_attempt_1_run_is_a_harness_error():
    # the retry loop saves attempts 2 and up; a run record that claims attempt 1 again, for a case and
    # model and repeat the sweep already has, is a duplicate (metrics.md R5)
    sweep = agent("c1", attempt=1)
    again = agent("c1", attempt=1, run_id="retry-loop-a1")
    with pytest.raises(DuplicateKeyError, match="two agent runs for case/model_key/repeat/attempt"):
        ad.parse_agent_runs([sweep, again])
    ad.parse_agent_runs([sweep, agent("c1", attempt=2)])             # attempts 2 and up are the retry loop's


# ------------------------------------------- row 5: one verifier config hash per (arm, variant)

def _second_config(tmp_path, extra=""):
    """A config whose [checks].opspilot is the live main list plus check4, archived under its own hash: the shape
    of the full-system variant's config. Built from configs/verifier.toml as committed, so it does not depend on
    which checks the main arm runs. Returns (hash, check ids). `extra` is appended to give a third distinct hash
    with the same [checks]."""
    import re
    from opspilot.verifier.record import CONFIG_PATH, configured_checks
    main = configured_checks()["opspilot"]
    ids = main + ["check4"]
    assert "check4" not in main            # the second list must differ from the main one
    text = CONFIG_PATH.read_text()
    new, n = re.subn(r'(?m)^opspilot = \[.*\]$', "opspilot = [" + ", ".join(f'"{c}"' for c in ids) + "]", text, count=1)
    assert n == 1
    return archive_config(tmp_path / "configs", new + extra), ids


def _variant_verdict(run, ids, last="fail", **kw):
    """A verdict record listing exactly `ids` (the second config's checks), all passing except the last, which
    gets the status `last`. The shared verdict() helper lists the main config's checks, so its check list is
    replaced here."""
    rec = verdict(run, **kw)
    rec.data["checks"] = [{"check_id": cid, "status": "pass" if i < len(ids) - 1 else last, "reason": "r",
                           "evidence_ids_used": [], "missing_evidence": []} for i, cid in enumerate(ids)]
    rec.data["score"] = sum(c["status"] == "pass" for c in rec.data["checks"])
    return rec


def test_two_arm_variant_groups_with_different_hashes_pass(tmp_path):
    a, runs = setup_one()
    h2, ids2 = _second_config(tmp_path)
    assert h2 != HASH
    recs = [verdict(a), _variant_verdict(a, ids2, variant="full_system", sha=h2)]
    rows = ad.verdict_rows(recs, runs, ["c1"], arms=["opspilot"], config_archive_dir=tmp_path / "configs")
    prov = RunTable(rows).verifier_provenance()
    assert prov == {("opspilot", None): {"verifier_version": "0.1.0", "verifier_config_sha256": HASH},
                    ("opspilot", "full_system"): {"verifier_version": "0.1.0", "verifier_config_sha256": h2}}
    # both groups are over the same diagnosis
    assert {r.run_id for r in rows} == {a.data["run_id"]}


def test_mixed_hash_within_one_group_raises_even_if_another_group_differs(tmp_path):
    a, b = agent("c1"), agent("c2")
    runs = ad.parse_agent_runs([a, b])
    h2, ids2 = _second_config(tmp_path)
    ok = [verdict(a), _variant_verdict(a, ids2, variant="full_system", sha=h2)]
    # the full-system group now holds two hashes (c1 with h2, c2 with the main hash... which fails rule 9 first),
    # so use a third config with the same [checks] as h2
    h3, _ = _second_config(tmp_path, extra="\n[extra]\nk = 1\n")
    assert len({HASH, h2, h3}) == 3
    with pytest.raises(MixedVersionError, match=r"verifier_config_sha256.*arm 'opspilot', variant 'full_system'"):
        ad.verdict_rows(ok + [_variant_verdict(b, ids2, variant="full_system", sha=h3)], runs, CASES, arms=["opspilot"],
                        config_archive_dir=tmp_path / "configs")
    with pytest.raises(MixedVersionError, match=r"verifier_version.*variant 'full_system'"):
        ad.verdict_rows(ok + [_variant_verdict(b, ids2, variant="full_system", sha=h2, ver="0.2.0")], runs, CASES,
                        arms=["opspilot"], config_archive_dir=tmp_path / "configs")


def test_ranker_check_is_per_variant_and_skips_a_group_with_no_ranker(tmp_path):
    a, runs = setup_one()
    h2, ids2 = _second_config(tmp_path)
    vrows = ad.verdict_rows([verdict(a), _variant_verdict(a, ids2, last="pass", variant="full_system", sha=h2)],
                            runs, CASES[:1], arms=["opspilot"], config_archive_dir=tmp_path / "configs")
    good = [ranker("c1")]                                    # hash = committed config = the main group's
    ad.check_ranker_config_hashes(good, vrows)               # the full-system group has no ranker: not compared
    with pytest.raises(MixedVersionError, match=r"variant None"):
        ad.check_ranker_config_hashes([clone(good[0], versions__config_sha256=h2)], vrows)
    # a ranker variant is compared with the verdict group of the same variant
    ad.check_ranker_config_hashes([clone(ranker("c1", variant="full_system"), versions__config_sha256=h2)], vrows)
    with pytest.raises(MixedVersionError, match="full_system"):
        ad.check_ranker_config_hashes([ranker("c1", variant="full_system")], vrows)
