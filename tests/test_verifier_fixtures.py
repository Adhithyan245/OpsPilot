"""Checks on the hand-made verifier fixtures in tests/fixtures/verifier/ (owner: Rohit).

The fixtures are hand-written diagnoses for dev case re2-tt-004, not agent output. They will be
replaced by real agent runs once the agent has run on a real case (see
docs/verifier/HANDOFF_verifier.md). Tests that resolve evidence IDs need that case in the local
store and are skipped otherwise (e.g. in CI).
"""
import csv
import json
from pathlib import Path

import pytest

from opspilot.agent.diagnosis import cited_evidence_ids, validate_diagnosis
from opspilot.agent.guards import assert_dev_cases
from opspilot.ingest import config as ingest_config

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "verifier"
CASE = "re2-tt-004"
NAMES = ["correct", "wrong_service", "nonexistent_evidence"]
MISSING_ID = f"{CASE}/M/9999999"

HAVE_CASE = (ingest_config.STORE_DIR / "cases" / f"case_id={CASE}").exists()
needs_case = pytest.mark.skipif(not HAVE_CASE, reason=f"{CASE} not ingested in the local store")


def _load(name: str) -> dict:
    with open(FIXTURES / f"{CASE}.{name}.json", encoding="utf-8") as fh:
        return json.load(fh)


def _dev_label() -> dict:
    with open(ROOT / "labels" / "dev_labels.csv", newline="", encoding="utf-8") as fh:
        return next(r for r in csv.DictReader(fh) if r["case_id"] == CASE)


def test_fixture_case_is_dev():
    assert_dev_cases([CASE])  # raises if the case is not in splits/dev.csv


@pytest.mark.parametrize("name", NAMES)
def test_fixture_validates_against_schema_v1(name):
    assert validate_diagnosis(_load(name), case_id=CASE) == []


def test_correct_matches_dev_label_and_wrong_does_not():
    label = _dev_label()
    truth = (label["root_cause_service"], label["fault_type"])
    rc = _load("correct")["root_cause"]
    assert (rc["service"], rc["fault_type"]) == truth
    assert _load("wrong_service")["root_cause"]["service"] != label["root_cause_service"]


@needs_case
@pytest.mark.parametrize("name", NAMES)
def test_fixture_services_are_observed(name):
    from opspilot.tools.backend import EvidenceTools
    services = EvidenceTools(run_id="test-verifier-fixtures", log_calls=False).get_alert(CASE)["case"]["services"]
    assert validate_diagnosis(_load(name), case_id=CASE, known_services=services) == []


@needs_case
def test_evidence_ids_resolve_except_the_planted_one():
    from opspilot.tools.backend import EvidenceTools
    t = EvidenceTools(run_id="test-verifier-fixtures", log_calls=False)
    for name in ("correct", "wrong_service"):
        ev = t.get_evidence(cited_evidence_ids(_load(name)))
        assert all(v is not None for v in ev.values()), f"{name}: unresolved {[k for k, v in ev.items() if v is None]}"
    ev = t.get_evidence(cited_evidence_ids(_load("nonexistent_evidence")))
    assert [k for k, v in ev.items() if v is None] == [MISSING_ID]
