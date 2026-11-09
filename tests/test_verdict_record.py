"""Verdict-record schema v1.1.0 (task 0.4, owner Rohit): JSON Schema and Pydantic model agree, the
semantic rules reject what they should, and the joinable fixture set is consistent.

All fixtures here are hand-made and illustrative: their check results and verdicts are not expected
outputs of any check (tests/fixtures/verifier/README.md)."""
import copy
import json
from pathlib import Path

import pytest

from opspilot.agent.diagnosis import SCHEMA_VERSION as DIAGNOSIS_SCHEMA_VERSION
from opspilot.agent.diagnosis import cited_evidence_ids, validate_diagnosis
from opspilot.agent.guards import assert_dev_cases
from opspilot.agent.judge import validate_verdict
from opspilot.ingest import config as ingest_config
from opspilot.verifier import VERIFIER_VERSION
from opspilot.verifier.record import (
    SCHEMA_PATH,
    SCHEMA_VERSION,
    VerdictRecord,
    config_hash,
    current_versions,
    pass_count,
    schema_errors,
    semantic_errors,
    union_missing_evidence,
    utc_now,
    validate_verdict_record,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "verifier"
JOIN = FIXTURES / "joinable" / "re2-tt-004"


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _load(name: str) -> dict:
    return _read(FIXTURES / f"verdict_record.{name}.json")


@pytest.fixture
def valid() -> dict:
    return _load("valid")


# ---------------------------------------------------------------- schema and examples


def test_schema_file_is_valid_json_schema():
    from jsonschema import Draft202012Validator
    Draft202012Validator.check_schema(_read(SCHEMA_PATH))
    assert _read(SCHEMA_PATH)["properties"]["schema_version"]["const"] == SCHEMA_VERSION == "1.1.0"


def test_valid_example_passes_both_layers(valid):
    assert schema_errors(valid) == []
    assert semantic_errors(valid) == []
    assert validate_verdict_record(valid) == []


def test_invalid_example_fails_both_layers():
    bad = _load("invalid")
    errs = schema_errors(bad)
    text = "\n".join(errs)
    assert "'arm' is a required property" in text
    assert "'accepted' is not one of" in text
    assert "'check6' is not one of" in text
    assert semantic_errors(bad)  # Pydantic rejects it too
    assert validate_verdict_record(bad) == errs


def test_pydantic_round_trip(valid):
    dumped = VerdictRecord.model_validate(valid).model_dump(mode="json")
    assert dumped == valid
    assert validate_verdict_record(dumped) == []


# ---------------------------------------------------------------- semantic rules


def _baro(r):
    r["checks"].append({"check_id": "baro_agreement", "status": "pass", "reason": "x",
                        "evidence_ids_used": [], "missing_evidence": []})
    r["score"] += 1


@pytest.mark.parametrize("mutate, fragment", [
    (lambda r: (r["checks"].append(copy.deepcopy(r["checks"][0])), r.update(score=2)),
     "check_id values must be unique"),
    (lambda r: r["checks"][0]["evidence_ids_used"].append("re2-tt-999/M/1"), "is not from case"),
    (lambda r: r["missing_evidence"].reverse(), "missing_evidence must be the ordered union"),
    (lambda r: r["missing_evidence"].pop(), "missing_evidence must be the ordered union"),
    (lambda r: r.update(score=0), "score must equal the number of checks with status 'pass'"),
    (lambda r: r.update(score=2), "score must equal the number of checks with status 'pass'"),
    (lambda r: r["diagnosis"].update(previous_run_id=None), "previous_run_id must be null exactly"),
    (lambda r: r["diagnosis"].update(attempt=1), "previous_run_id must be null exactly"),
    (lambda r: r["router"].update(action="sent_back"), "feedback must be set exactly"),
    (lambda r: r["router"].update(feedback="try again"), "feedback must be set exactly"),
    (lambda r: (r.update(verdict="accept"), r["router"].update(action="sent_back", feedback="x")),
     "never sent back"),
    (lambda r: r.update(arm="baro_filter"), "'baro_filter' must hold exactly one check"),
    (_baro, "'opspilot' must not hold"),
])
def test_semantic_rules(valid, mutate, fragment):
    mutate(valid)
    assert schema_errors(valid) == []  # shape is fine; only the semantic layer catches it
    errs = validate_verdict_record(valid)
    assert any(fragment in e for e in errs), errs


@pytest.mark.parametrize("ts", ["2026-11-08T12:00:00", "2026-11-08T12:00:00+01:00", "yesterday"])
def test_produced_at_must_be_utc(valid, ts):
    # Caught by the Pydantic layer today. Once rfc3339-validator is installed (after Adhi's fix),
    # the JSON Schema `date-time` format check may catch the first and last cases first.
    valid["produced_at"] = ts
    errs = validate_verdict_record(valid)
    assert any("UTC offset" in e or "ISO-8601" in e or "date-time" in e for e in errs), errs


def test_baro_filter_record_and_router(valid):
    valid.update(arm="baro_filter", verdict="reject", score=0, missing_evidence=[],
                 checks=[{"check_id": "baro_agreement", "status": "fail", "reason": "Illustrative only.",
                          "evidence_ids_used": [], "missing_evidence": []}])
    valid["diagnosis"].update(attempt=1, previous_run_id=None)
    assert validate_verdict_record(valid) == []
    valid["router"] = {"action": "sent_back", "feedback": "x"}
    assert any("no retry loop" in e for e in validate_verdict_record(valid))


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(score=None),
    lambda r: r.update(score=1.5),
    lambda r: r.update(score="1"),
    lambda r: r.update(score=-1),
    lambda r: r.pop("score"),
    lambda r: r.pop("router"),
    lambda r: r.update(retries=[]),  # v1.0.0 field, dropped in v1.1.0
    lambda r: r["router"].update(action="retry"),
    lambda r: r["router"].update(feedback=""),
    lambda r: r["diagnosis"].pop("previous_run_id"),
    lambda r: r["diagnosis"].update(previous_run_id=""),
    lambda r: r.update(schema_version="1.0.0"),
    lambda r: r.update(variant=""),
    lambda r: r.update(extra_field=1),
    lambda r: r["versions"].update(verifier_config_sha256="abc"),
    lambda r: r.update(checks=[]),
    lambda r: r["checks"][0].update(status="skipped"),
    lambda r: r["checks"][0]["evidence_ids_used"].append("not-an-id"),
])
def test_both_layers_reject_bad_shapes(valid, mutate):
    mutate(valid)
    assert schema_errors(valid), "JSON Schema should reject"
    assert semantic_errors(valid), "Pydantic should reject"


def test_variant_allowed(valid):
    valid["variant"] = "baro_onset"
    assert validate_verdict_record(valid) == []


# ---------------------------------------------------------------- helpers


def test_pass_count_and_union():
    checks = [{"status": "pass", "missing_evidence": ["b", "a"]},
              {"status": "abstain", "missing_evidence": ["a", "c"]}, {"status": "pass"}]
    assert pass_count(checks) == 2
    assert union_missing_evidence(checks) == ["b", "a", "c"]


def test_config_hash_ignores_comments(tmp_path):
    a, b, c = tmp_path / "a.toml", tmp_path / "b.toml", tmp_path / "c.toml"
    a.write_text("# one\n[x]\nk = 1\n")
    b.write_text("# a different comment\n[x]\nk   =   1  # trailing\n")
    c.write_text("[x]\nk = 2\n")
    assert config_hash(a) == config_hash(b)
    assert config_hash(a) != config_hash(c)


def test_current_versions(valid):
    v = current_versions(DIAGNOSIS_SCHEMA_VERSION)
    assert v.verifier_version == VERIFIER_VERSION
    assert v.store_schema_version == ingest_config.SCHEMA_VERSION
    assert v.diagnosis_schema_version == DIAGNOSIS_SCHEMA_VERSION
    valid["versions"] = v.model_dump()  # committed configs/verifier.toml parses and hashes
    assert validate_verdict_record(valid) == []


def test_utc_now_is_accepted(valid):
    valid["produced_at"] = utc_now()
    assert validate_verdict_record(valid) == []


# ---------------------------------------------------------------- joinable fixture set

# Keys of the records written by run_agent (src/opspilot/agent/loop.py) and run_judge
# (src/opspilot/agent/judge.py). If Adhi changes them, update the fixtures and these sets.
AGENT_RUN_KEYS = {
    "record_type", "run_id", "case_id", "attempt", "model_key", "model_id", "provider", "served_models",
    "effort", "agent_version", "interface_version", "diagnosis_schema_version", "roster_frozen", "status",
    "diagnosis", "rejected_submission", "validation_errors", "refusal_category", "error", "turns",
    "tool_calls_used", "submit_attempts", "caps", "usage", "cost_usd", "latency_s", "tool_calls",
    "cited_but_unseen_evidence_ids", "finished_at"}
JUDGE_RUN_KEYS = {
    "record_type", "run_id", "case_id", "judged_run_id", "judged_model_id", "judge_model_key",
    "judge_model_id", "provider", "served_models", "effort", "judge_version", "interface_version", "status",
    "verdict", "validation_errors", "refusal_category", "error", "turns", "tool_calls_used",
    "prompt_effort_budget", "usage", "cost_usd", "latency_s", "tool_calls", "finished_at"}
TOOL_CALL_KEYS = {"tool", "args", "ok", "evidence_ids", "error"}  # ToolCallRecord


@pytest.fixture(scope="module")
def joinable() -> dict:
    files = {p.stem: _read(p) for p in sorted(JOIN.glob("*.json"))}
    return {
        "agent": {r["attempt"]: r for k, r in files.items() if k.startswith("agent_run.")},
        "judge": [r for k, r in files.items() if k.startswith("judge_run")],
        "verdicts": [r for k, r in files.items() if k.startswith("verdict_record.")],
    }


def test_joinable_case_is_dev(joinable):
    cases = {r["case_id"] for r in joinable["agent"].values()} | {r["case_id"] for r in joinable["judge"]} \
        | {r["case_id"] for r in joinable["verdicts"]}
    assert cases == {"re2-tt-004"}
    assert_dev_cases(sorted(cases))  # raises if not in splits/dev.csv


def test_joinable_agent_runs(joinable):
    runs = joinable["agent"]
    assert sorted(runs) == [1, 2]
    for attempt, r in runs.items():
        assert set(r) == AGENT_RUN_KEYS and r["record_type"] == "agent_run" and r["status"] == "submitted"
        assert all(set(c) == TOOL_CALL_KEYS for c in r["tool_calls"])
        d = r["diagnosis"]
        assert validate_diagnosis(d, case_id=r["case_id"]) == []
        assert d["schema_version"] == r["diagnosis_schema_version"]
        assert d["produced_by"] == {"model_id": r["model_id"], "provider": r["provider"],
                                    "agent_version": r["agent_version"], "run_id": r["run_id"],
                                    "attempt": attempt}
        seen = {e for c in r["tool_calls"] for e in c["evidence_ids"]}
        assert r["cited_but_unseen_evidence_ids"] == [e for e in cited_evidence_ids(d) if e not in seen]
    assert runs[1]["cited_but_unseen_evidence_ids"] == ["re2-tt-004/M/9999999"]
    assert runs[2]["cited_but_unseen_evidence_ids"] == []


def test_joinable_judge_run(joinable):
    [j] = joinable["judge"]
    assert set(j) == JUDGE_RUN_KEYS and j["record_type"] == "judge_run"
    assert validate_verdict(j["verdict"]) == []
    first = joinable["agent"][1]  # first-pass sharing: the judge sees attempt 1 only
    assert (j["judged_run_id"], j["judged_model_id"]) == (first["run_id"], first["model_id"])
    assert all(set(c) == TOOL_CALL_KEYS for c in j["tool_calls"])


def test_joinable_verdict_records(joinable):
    runs = joinable["agent"]
    by_run = {r["run_id"]: r for r in runs.values()}
    keys = []
    for v in joinable["verdicts"]:
        assert validate_verdict_record(v) == [], v["arm"]
        d = v["diagnosis"]
        run = by_run[d["run_id"]]
        assert (d["attempt"], d["model_id"], v["case_id"]) == (run["attempt"], run["model_id"], run["case_id"])
        assert v["versions"]["diagnosis_schema_version"] == run["diagnosis_schema_version"]
        if d["attempt"] > 1:
            assert d["previous_run_id"] == runs[d["attempt"] - 1]["run_id"]
        keys.append((v["case_id"], v["arm"], v["variant"], d["run_id"], d["attempt"]))
    assert len(keys) == len(set(keys)) == 3  # Sonika's de-duplication key
    ops = sorted((v for v in joinable["verdicts"] if v["arm"] == "opspilot"),
                 key=lambda v: v["diagnosis"]["attempt"])
    assert [v["router"]["action"] for v in ops] == ["sent_back", "final"]
    assert [v["diagnosis"]["attempt"] for v in ops] == [1, 2]
