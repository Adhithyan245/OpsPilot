"""Verdict-record schema v1 (task 0.4, owner Rohit): JSON Schema and Pydantic model agree, and the
semantic rules reject what they should. Examples in tests/fixtures/verifier/verdict_record.*.json
are hand-made and illustrative: their check results are not expected outputs of any check."""
import copy
import json
from pathlib import Path

import pytest

from opspilot.agent.diagnosis import SCHEMA_VERSION as DIAGNOSIS_SCHEMA_VERSION
from opspilot.ingest import config as ingest_config
from opspilot.verifier import VERIFIER_VERSION
from opspilot.verifier.record import (
    SCHEMA_PATH,
    VerdictRecord,
    config_hash,
    current_versions,
    schema_errors,
    semantic_errors,
    union_missing_evidence,
    utc_now,
    validate_verdict_record,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "verifier"


def _load(name: str) -> dict:
    with open(FIXTURES / f"verdict_record.{name}.json", encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture
def valid() -> dict:
    return _load("valid")


def test_schema_file_is_valid_json_schema():
    from jsonschema import Draft202012Validator
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        Draft202012Validator.check_schema(json.load(fh))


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
    rec = VerdictRecord.model_validate(valid)
    dumped = rec.model_dump(mode="json")
    assert dumped == valid
    assert validate_verdict_record(dumped) == []


@pytest.mark.parametrize("mutate, fragment", [
    (lambda r: r["checks"].append(copy.deepcopy(r["checks"][0])), "check_id values must be unique"),
    (lambda r: r["checks"][0]["evidence_ids_used"].append("re2-tt-999/M/1"), "is not from case"),
    (lambda r: r["missing_evidence"].reverse(), "missing_evidence must be the ordered union"),
    (lambda r: r["missing_evidence"].pop(), "missing_evidence must be the ordered union"),
    (lambda r: r["retries"][0].update(attempt=2), "retries must be earlier than diagnosis.attempt"),
    (lambda r: (r["diagnosis"].update(attempt=3),
                r["retries"].append(copy.deepcopy(r["retries"][0]))), "strictly increasing"),
    (lambda r: r.update(produced_at="2026-11-08T12:00:00"), "UTC offset"),
    (lambda r: r.update(produced_at="2026-11-08T12:00:00+01:00"), "UTC offset"),
    (lambda r: r.update(arm="baro_filter"), "'baro_filter' must hold exactly one check"),
    (lambda r: r["checks"].append({"check_id": "baro_agreement", "status": "pass", "reason": "x",
                                   "evidence_ids_used": [], "missing_evidence": []}),
     "'opspilot' must not hold"),
])
def test_semantic_rules(valid, mutate, fragment):
    mutate(valid)
    assert schema_errors(valid) == []  # shape is fine; only the semantic layer catches it
    errs = validate_verdict_record(valid)
    assert any(fragment in e for e in errs), errs


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(score="0.5"),
    lambda r: r.pop("score"),
    lambda r: r.update(variant=""),
    lambda r: r.update(extra_field=1),
    lambda r: r["retries"][0].update(verdict="accept"),
    lambda r: r["versions"].update(verifier_config_sha256="abc"),
    lambda r: r.update(checks=[]),
    lambda r: r["checks"][0].update(status="skipped"),
    lambda r: r["checks"][0]["evidence_ids_used"].append("not-an-id"),
])
def test_both_layers_reject_bad_shapes(valid, mutate):
    mutate(valid)
    assert schema_errors(valid), "JSON Schema should reject"
    assert semantic_errors(valid), "Pydantic should reject"


def test_score_number_and_variant_allowed(valid):
    valid.update(score=0.75, variant="baro_onset")
    assert validate_verdict_record(valid) == []
    valid.update(score=3)  # integers are numbers too
    assert validate_verdict_record(valid) == []


def test_baro_filter_record(valid):
    valid.update(arm="baro_filter", retries=[], missing_evidence=[],
                 checks=[{"check_id": "baro_agreement", "status": "fail",
                          "reason": "Illustrative only.", "evidence_ids_used": [],
                          "missing_evidence": []}])
    valid["diagnosis"]["attempt"] = 1
    assert validate_verdict_record(valid) == []


def test_union_missing_evidence_order():
    checks = [{"missing_evidence": ["b", "a"]}, {"missing_evidence": ["a", "c"]}, {}]
    assert union_missing_evidence(checks) == ["b", "a", "c"]


def test_config_hash_ignores_comments(tmp_path):
    a, b, c = tmp_path / "a.toml", tmp_path / "b.toml", tmp_path / "c.toml"
    a.write_text("# one\n[x]\nk = 1\n")
    b.write_text("# a different comment\n[x]\nk   =   1  # trailing\n")
    c.write_text("[x]\nk = 2\n")
    assert config_hash(a) == config_hash(b)
    assert config_hash(a) != config_hash(c)


def test_current_versions_and_example_hash(valid):
    v = current_versions(DIAGNOSIS_SCHEMA_VERSION)
    assert v.verifier_version == VERIFIER_VERSION
    assert v.store_schema_version == ingest_config.SCHEMA_VERSION
    assert v.diagnosis_schema_version == DIAGNOSIS_SCHEMA_VERSION
    valid["versions"] = v.model_dump()  # committed configs/verifier.toml parses and hashes
    assert validate_verdict_record(valid) == []


def test_utc_now_is_accepted(valid):
    valid["produced_at"] = utc_now()
    assert validate_verdict_record(valid) == []
