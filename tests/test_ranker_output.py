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
    """The order rules the harness enforces (JSON Schema cannot).

    Scored entries first, score descending then service name ascending; then unscored entries
    (score null) in service-name order. If no entry is scored (rank-only, baro_multisource), the list
    is the ranker's own order and only uniqueness is checked.
    """
    ranked = record["ranked"]
    names = [e["service"] for e in ranked]
    problems = []
    if len(set(names)) != len(names):
        problems.append("duplicate service")
    scored = [e for e in ranked if e["score"] is not None]
    if not scored:
        return problems
    n = len(scored)
    if any(e["score"] is not None for e in ranked[n:]) or any(e["score"] is None for e in ranked[:n]):
        problems.append("unscored entry before a scored one")
    keys = [(-e["score"], e["service"]) for e in scored]
    if keys != sorted(keys):
        problems.append("not sorted by score descending, then service name")
    unscored = [e["service"] for e in ranked if e["score"] is None]
    if unscored != sorted(unscored):
        problems.append("unscored entries not in service-name order")
    return problems


def n_unscored(record):
    return sum(e["score"] is None for e in record["ranked"])


def ac_credit(record, true_service, k):
    """Tie-aware AC@k credit for one status-ok record (reference for metrics.md section 10).

    credit = (positions of the tied block inside the top k) / (size of the tied block).
    A null-score entry is never a hit, except in a rank-only ranking (all null), where position
    is the rank and there are no ties.
    """
    ranked = record["ranked"]
    names = [e["service"] for e in ranked]
    if true_service not in names:
        raise ValueError("true service not ranked")
    i = names.index(true_service)
    score = ranked[i]["score"]
    if all(e["score"] is None for e in ranked):
        return 1.0 if i < k else 0.0
    if score is None:
        return 0.0
    lo = min(j for j, e in enumerate(ranked) if e["score"] == score)
    hi = max(j for j, e in enumerate(ranked) if e["score"] == score)
    inside = max(0, min(hi, k - 1) - lo + 1)
    return inside / (hi - lo + 1)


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
    base = copy.deepcopy(EXAMPLE)
    base["ranker"] = "baro_multisource"  # main baro never sets onset_ts
    bad = copy.deepcopy(base)
    bad[field] = "2026-01-01T12:00:00+01:00"
    assert errors(bad)
    bad[field] = "2026-01-01T12:00:00"
    assert errors(bad)
    ok = copy.deepcopy(base)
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


def test_required_run_id_and_implementation():
    for field in ("run_id", "implementation"):
        bad = copy.deepcopy(EXAMPLE)
        del bad[field]
        assert errors(bad)
    bad = copy.deepcopy(EXAMPLE)
    del bad["implementation"]["function"]
    assert errors(bad)
    bad = copy.deepcopy(EXAMPLE)
    bad["implementation"]["extra"] = "x"
    assert errors(bad)


def test_example_onset_is_null_and_has_unscored_tail():
    assert EXAMPLE["onset_ts"] is None
    assert n_unscored(EXAMPLE) == 2


def test_baro_main_never_sets_onset_but_variants_may():
    bad = copy.deepcopy(EXAMPLE)
    bad["onset_ts"] = "2026-01-01T12:00:00Z"
    assert errors(bad)
    ok = copy.deepcopy(bad)
    ok["variant"] = "baro_onset"
    assert errors(ok) == []
    ok = copy.deepcopy(bad)
    ok["ranker"] = "baro_multisource"
    assert errors(ok) == []


def test_null_scores_only_after_scored_entries():
    assert ranked_order_problems(EXAMPLE) == []
    bad = copy.deepcopy(EXAMPLE)
    bad["ranked"][1]["score"] = None  # unscored entry before scored ones
    assert errors(bad) == []  # schema alone cannot see it
    assert ranked_order_problems(bad)
    bad = copy.deepcopy(EXAMPLE)
    bad["ranked"][4], bad["ranked"][5] = bad["ranked"][5], bad["ranked"][4]  # unscored not in name order
    assert ranked_order_problems(bad)


def test_all_null_only_for_multisource():
    rec = copy.deepcopy(EXAMPLE)
    for e in rec["ranked"]:
        e["score"] = None
    assert errors(rec)  # baro must have a scored entry
    rec["ranker"] = "baro_multisource"
    assert errors(rec) == []
    # rank-only: the ranker's own order is allowed to differ from name order
    rec["ranked"] = [{"service": "service-z", "score": None}, {"service": "service-a", "score": None}]
    assert errors(rec) == [] and ranked_order_problems(rec) == []


def test_error_reason_only_with_error():
    rec = copy.deepcopy(EXAMPLE)
    rec["error_reason"] = "why"
    assert errors(rec)  # status ok
    rec["status"] = "error"
    rec["ranked"] = []
    assert errors(rec) == []
    rec["error_reason"] = ""
    assert errors(rec)


def test_tie_aware_credit():
    # example: scores 0.91, 0.40, 0.40, 0.05, null, null
    assert ac_credit(EXAMPLE, "service-b", 1) == 1.0
    assert ac_credit(EXAMPLE, "service-a", 1) == 0.0
    assert ac_credit(EXAMPLE, "service-a", 2) == 0.5  # block of 2 at ranks 2-3, one slot inside top 2
    assert ac_credit(EXAMPLE, "service-c", 2) == 0.5
    assert ac_credit(EXAMPLE, "service-c", 3) == 1.0
    assert ac_credit(EXAMPLE, "service-e", 3) == 0.0 and ac_credit(EXAMPLE, "service-e", 6) == 0.0
    big = copy.deepcopy(EXAMPLE)
    big["ranked"] = [{"service": f"s{i}", "score": 1.0 if i > 0 else 2.0} for i in range(6)]
    assert ac_credit(big, "s3", 3) == 2 / 5  # block of 5 at ranks 2-6, slots 2 and 3 inside top 3
    assert ac_credit(big, "s0", 1) == 1.0
    for k1, k2 in ((1, 3),):
        for e in big["ranked"]:
            assert ac_credit(big, e["service"], k1) <= ac_credit(big, e["service"], k2)


def test_rank_only_credit_uses_position():
    rec = copy.deepcopy(EXAMPLE)
    rec["ranker"] = "baro_multisource"
    rec["ranked"] = [{"service": n, "score": None} for n in ("service-z", "service-a", "service-m", "service-b")]
    assert ac_credit(rec, "service-z", 1) == 1.0
    assert ac_credit(rec, "service-m", 3) == 1.0
    assert ac_credit(rec, "service-b", 3) == 0.0


def test_no_anomaly_with_empty_ranked_is_valid():
    rec = copy.deepcopy(EXAMPLE)
    rec["status"] = "no_anomaly"
    rec["ranked"] = []
    assert errors(rec) == []


def test_error_reason_on_no_anomaly_is_rejected():
    rec = copy.deepcopy(EXAMPLE)
    rec["status"] = "no_anomaly"
    rec["ranked"] = []
    rec["error_reason"] = "why"
    assert errors(rec)
