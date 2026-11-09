"""Validate the ranker-output example against schemas/ranker_output.v1.json.

The example uses placeholder names and values only (service-a, an all-zero hash); it is not
data from any RCAEval case and not a result.
"""

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas" / "ranker_output.v1.json").read_text())
EXAMPLE = json.loads((ROOT / "tests" / "fixtures" / "eval" / "ranker_output.example.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def errors(record):
    return list(VALIDATOR.iter_errors(record))


def ranked_order_problems(record):
    """The sort and uniqueness rules the harness enforces (JSON Schema cannot)."""
    ranked = record["ranked"]
    names = [e["service"] for e in ranked]
    problems = []
    if len(set(names)) != len(names):
        problems.append("duplicate service")
    keys = [(-e["score"], e["service"]) for e in ranked]
    if keys != sorted(keys):
        problems.append("not sorted by score descending, then service name")
    return problems


def test_schema_is_valid():
    Draft202012Validator.check_schema(SCHEMA)


def test_example_validates():
    assert errors(EXAMPLE) == []


def test_example_order_rules():
    assert ranked_order_problems(EXAMPLE) == []


def test_unsorted_ranking_is_caught():
    bad = copy.deepcopy(EXAMPLE)
    bad["ranked"][1], bad["ranked"][2] = bad["ranked"][2], bad["ranked"][1]  # tie not in name order
    assert errors(bad) == []  # schema alone cannot see it
    assert ranked_order_problems(bad)


@pytest.mark.parametrize("entity", ["ts", "front", "session", "queue", "loadgenerator"])
def test_non_service_entities_rejected(entity):
    bad = copy.deepcopy(EXAMPLE)
    bad["ranked"][0]["service"] = entity
    assert errors(bad)


@pytest.mark.parametrize("ranker", ["baro", "baro_multisource"])
def test_ranker_values(ranker):
    rec = copy.deepcopy(EXAMPLE)
    rec["ranker"] = ranker
    assert errors(rec) == []


def test_unknown_ranker_rejected():
    bad = copy.deepcopy(EXAMPLE)
    bad["ranker"] = "baro_multi_source"
    assert errors(bad)


def test_variant_and_onset_optional():
    rec = copy.deepcopy(EXAMPLE)
    del rec["variant"], rec["onset_ts"]
    assert errors(rec) == []
    rec["variant"] = "baro_onset"
    assert errors(rec) == []


@pytest.mark.parametrize("field", ["produced_at", "onset_ts"])
def test_timestamps_must_be_utc(field):
    bad = copy.deepcopy(EXAMPLE)
    bad[field] = "2026-01-01T12:00:00+01:00"
    assert errors(bad)
    bad[field] = "2026-01-01T12:00:00"
    assert errors(bad)
    ok = copy.deepcopy(EXAMPLE)
    ok[field] = "2026-01-01T12:00:00Z"
    assert errors(ok) == []


def test_status_rules_on_ranked():
    rec = copy.deepcopy(EXAMPLE)
    rec["status"] = "ok"
    rec["ranked"] = []
    assert errors(rec)  # ok needs a ranking
    rec["status"] = "error"
    assert errors(rec) == []
    rec["ranked"] = copy.deepcopy(EXAMPLE["ranked"])
    assert errors(rec)  # error carries no ranking


def test_bad_hash_and_extra_field_rejected():
    bad = copy.deepcopy(EXAMPLE)
    bad["versions"]["config_sha256"] = "abc"
    assert errors(bad)
    bad = copy.deepcopy(EXAMPLE)
    bad["extra"] = 1
    assert errors(bad)
