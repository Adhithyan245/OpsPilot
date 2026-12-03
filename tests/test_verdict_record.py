"""Verdict-record schema v1.2.0 (task 0.4, owner Rohit): JSON Schema and Pydantic model agree, the
semantic rules reject what they should, and the joinable fixture set is consistent.

All fixtures here are hand-made and illustrative: their check results and verdicts are not expected
outputs of any check (tests/fixtures/verifier/README.md)."""
import copy
import json
import os
from pathlib import Path

import pytest

from opspilot.agent.diagnosis import SCHEMA_VERSION as DIAGNOSIS_SCHEMA_VERSION
from opspilot.agent.diagnosis import cited_evidence_ids, validate_diagnosis
from opspilot.agent.guards import assert_dev_cases
from opspilot.agent.judge import validate_verdict
from opspilot.ingest import config as ingest_config
from opspilot.verifier import VERIFIER_VERSION
from opspilot.verifier.fixture_hashes import main, regenerate, stale_fixtures
from opspilot.verifier.record import (
    ACCEPTED_SCHEMA_VERSIONS,
    CONFIG_PATH,
    SCHEMA_PATH,
    SCHEMA_VERSION,
    VerdictRecord,
    _hash_cached,
    applicable_count,
    applicable_score,
    config_hash,
    configured_checks,
    current_versions,
    is_applicable,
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
    assert SCHEMA_VERSION == "1.2.0"
    assert _read(SCHEMA_PATH)["properties"]["schema_version"]["enum"] == list(ACCEPTED_SCHEMA_VERSIONS) \
        == ["1.1.0", "1.2.0", "1.3.0"]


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


# ---------------------------------------------------------------- score over applicable checks (D9 (c))

_NA = {"status": "abstain", "missing_evidence": []}            # does not apply
_MISS = {"status": "abstain", "missing_evidence": ["x"]}       # could not run: applies
_PASS, _FAIL = {"status": "pass", "missing_evidence": []}, {"status": "fail", "missing_evidence": []}


@pytest.mark.parametrize("checks, n_app, score", [
    ([_PASS, _PASS, _PASS], 3, 1.0),
    ([_PASS, _PASS, _NA], 2, 1.0),             # a not-applicable check no longer lowers the score
    ([_PASS, _NA, _NA], 1, 1.0),
    ([_PASS, _FAIL, _MISS], 3, 1 / 3),         # fail and could-not-run both count as not passed
    ([_PASS, _MISS, _NA], 2, 0.5),
    ([_FAIL, _NA], 1, 0.0),
    ([_NA, _NA, _NA], 0, 0.0),                 # nothing applies: 0.0 (D5 behaviour rule)
    ([{"status": "fail", "missing_evidence": ["y"]}], 1, 0.0),
])
def test_applicable_score(checks, n_app, score):
    assert applicable_count(checks) == n_app
    assert applicable_score(checks) == score
    assert 0.0 <= applicable_score(checks) <= 1.0
    assert [is_applicable(c) for c in checks] == [c is not _NA for c in checks]


def test_is_applicable_reads_check_results_and_dicts(valid):
    rec = VerdictRecord.model_validate(valid, context={"config_path": CONFIG_PATH})
    assert [is_applicable(c) for c in rec.checks] == [is_applicable(c) for c in valid["checks"]]


@pytest.fixture
def valid_v12(valid) -> dict:
    """The v1.1.0 example as a v1.2.0 record: same checks, score = passes over the applicable checks."""
    r = copy.deepcopy(valid)
    r.update(schema_version="1.2.0", score=applicable_score(r["checks"]))
    return r


def test_v12_record_passes_both_layers(valid_v12):
    assert valid_v12["score"] == 1 / 3          # 1 pass; both abstains name missing evidence, so 3 apply
    assert validate_verdict_record(valid_v12) == []


def test_v12_not_applicable_abstain_leaves_the_denominator(valid_v12):
    valid_v12["checks"][2].update(status="abstain", missing_evidence=[])
    valid_v12["missing_evidence"] = union_missing_evidence(valid_v12["checks"])
    valid_v12["score"] = 0.5
    assert validate_verdict_record(valid_v12) == []
    valid_v12["score"] = 1 / 3
    assert any("passes over the applicable checks" in e for e in validate_verdict_record(valid_v12))


def test_v12_nothing_applicable_scores_zero(valid_v12):
    for c in valid_v12["checks"]:
        c.update(status="abstain", missing_evidence=[])
    valid_v12.update(missing_evidence=[], score=0.0)
    assert validate_verdict_record(valid_v12) == []
    valid_v12["score"] = 0                       # an integer 0 equals 0.0 too
    assert validate_verdict_record(valid_v12) == []


@pytest.mark.parametrize("bad", [1, 0.5, 2 / 3, -0.0 - 1, 1.5, True, float("nan"), "0.33"])
def test_v12_wrong_score_rejected(valid_v12, bad):
    valid_v12["score"] = bad
    assert validate_verdict_record(valid_v12) != []


def test_v12_score_above_one_fails_schema(valid_v12):
    valid_v12["score"] = 2
    assert any("maximum" in e or "less than or equal" in e for e in schema_errors(valid_v12))


def test_v11_keeps_the_pass_count_rule(valid):
    assert valid["schema_version"] == "1.1.0" and valid["score"] == pass_count(valid["checks"])
    assert validate_verdict_record(valid) == []
    valid["score"] = 1 / 3                       # the v1.2.0 value is wrong for a v1.1.0 record
    assert validate_verdict_record(valid) != []
    valid["score"] = 1.0                         # v1.1.0 scores are integers
    assert validate_verdict_record(valid) != []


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
    "effort", "agent_version", "interface_version", "diagnosis_schema_version", "roster_frozen",
    "store_schema_version", "status",
    "diagnosis", "rejected_submission", "validation_errors", "refusal_category", "error", "turns",
    "tool_calls_used", "submit_attempts", "caps", "usage", "cost_usd", "latency_s", "tool_calls",
    "cited_but_unseen_evidence_ids", "finished_at"}
JUDGE_RUN_KEYS = {
    "record_type", "run_id", "case_id", "judged_run_id", "judged_model_id", "judge_model_key",
    "judge_model_id", "provider", "served_models", "effort", "judge_version", "interface_version",
    "store_schema_version", "status",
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


# ---------------------------------------------------------------- rule 9: every configured check is listed


def _cfg(tmp_path, body: str) -> Path:
    p = tmp_path / "verifier.toml"
    p.write_text(body, encoding="utf-8")
    return p


def test_committed_config_lists_checks():
    # Main arm: checks 1, 2, 3 and 5 (D15 (5)).
    assert configured_checks() == {"opspilot": ["check1", "check2", "check3", "check5"],
                                   "baro_filter": ["baro_agreement"]}


def test_fixtures_list_every_configured_check(valid, joinable):
    cfg = configured_checks()
    for rec in [valid, *joinable["verdicts"]]:
        assert [c["check_id"] for c in rec["checks"]] == cfg[rec["arm"]]


@pytest.mark.parametrize("mutate, fragment", [
    (lambda r: (r["checks"].pop(), r.update(missing_evidence=union_missing_evidence(r["checks"]))),
     "missing ['check5']"),
    (lambda r: r["checks"].append({"check_id": "check4", "status": "abstain", "reason": "x",
                                   "evidence_ids_used": [], "missing_evidence": []}),
     "not configured ['check4']"),
    (lambda r: (r["checks"].reverse(), r.update(missing_evidence=union_missing_evidence(r["checks"]))),
     "(wrong order)"),
])
def test_checks_must_match_configured_list(valid, mutate, fragment):
    mutate(valid)
    errs = validate_verdict_record(valid)
    assert any("configured for arm 'opspilot'" in e and fragment in e for e in errs), errs


def test_abstain_keeps_a_check_that_cannot_run(valid):
    # A check that cannot run stays in the list as abstain; it never counts towards the score.
    for c in valid["checks"]:
        c.update(status="abstain", evidence_ids_used=[])
    valid.update(score=0, verdict="not_sure")
    assert validate_verdict_record(valid) == []


def test_validate_against_the_config_a_record_was_made_with(valid, tmp_path):
    later = _cfg(tmp_path, '[checks]\nopspilot = ["check1", "check2", "check3", "check5", "check4"]\n'
                           'baro_filter = ["baro_agreement"]\n')
    assert any("missing ['check4']" in e for e in validate_verdict_record(valid, config_path=later))
    valid["versions"]["verifier_config_sha256"] = config_hash(later)
    valid["checks"].append({"check_id": "check4", "status": "abstain", "reason": "Stage 2 check not run.",
                            "evidence_ids_used": [], "missing_evidence": []})
    assert validate_verdict_record(valid, config_path=later) == []
    assert any("not configured ['check4']" in e for e in validate_verdict_record(valid, config_path=CONFIG_PATH))


@pytest.mark.parametrize("body, fragment", [
    ("", "missing [checks] table"),
    ('[checks]\nopspilot = ["check1"]\n', "exactly the arms"),
    ('[checks]\nopspilot = []\nbaro_filter = ["baro_agreement"]\n', "non-empty list"),
    ('[checks]\nopspilot = ["check1", "check1"]\nbaro_filter = ["baro_agreement"]\n', "duplicate"),
    ('[checks]\nopspilot = ["check6"]\nbaro_filter = ["baro_agreement"]\n', "unknown check IDs"),
    ('[checks]\nopspilot = ["check1"]\nbaro_filter = ["check1"]\n', "exactly ['baro_agreement']"),
    ('[checks]\nopspilot = ["check1", "baro_agreement"]\nbaro_filter = ["baro_agreement"]\n',
     "must not include 'baro_agreement'"),
])
def test_bad_checks_config_is_refused(tmp_path, body, fragment):
    with pytest.raises(ValueError, match=None) as e:
        configured_checks(_cfg(tmp_path, body))
    assert fragment in str(e.value)


# ---------------------------------------------------------------- rule 10: the config hash matches the config


def test_fixtures_carry_the_committed_config_hash(valid, joinable):
    for rec in [valid, *joinable["verdicts"]]:
        assert rec["versions"]["verifier_config_sha256"] == config_hash(CONFIG_PATH)


def test_all_zero_config_hash_fails(valid):
    valid["versions"]["verifier_config_sha256"] = "0" * 64
    assert schema_errors(valid) == []  # well-formed hex; only the semantic layer catches it
    errs = validate_verdict_record(valid)
    assert any("verifier_config_sha256" in e and "does not match" in e for e in errs), errs


def test_mismatched_config_hash_fails(valid, tmp_path):
    # Same [checks] lists, different contents: rule 9 passes, rule 10 must still fail.
    other = _cfg(tmp_path, '[checks]\nopspilot = ["check1", "check2", "check3", "check5"]\n'
                           'baro_filter = ["baro_agreement"]\n[unrelated]\nk = 1\n')
    assert configured_checks(other) == configured_checks(CONFIG_PATH)
    assert config_hash(other) != config_hash(CONFIG_PATH)
    errs = validate_verdict_record(valid, config_path=other)
    assert len(errs) == 1 and "does not match" in errs[0] and config_hash(other) in errs[0], errs
    valid["versions"]["verifier_config_sha256"] = config_hash(other)
    assert validate_verdict_record(valid, config_path=other) == []
    assert any("does not match" in e for e in validate_verdict_record(valid))  # committed config now mismatches


# ---------------------------------------------------------------- config_hash cache and fixture regeneration


def test_config_hash_is_cached_by_mtime(tmp_path):
    p = _cfg(tmp_path, "[x]\nk = 1\n")
    first = config_hash(p)
    before = _hash_cached.cache_info().hits
    assert config_hash(p) == first and _hash_cached.cache_info().hits == before + 1  # not re-parsed
    st = p.stat()
    p.write_text("[x]\nk = 2\n", encoding="utf-8")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))  # guarantee a new mtime
    assert config_hash(p) != first  # the edit is picked up


def test_committed_fixtures_are_not_stale():
    assert stale_fixtures() == []


def test_committed_fixtures_carry_the_codes_store_version():
    from opspilot.ingest import config as ingest_config
    for p in sorted(FIXTURES.rglob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        v = d.get("store_schema_version", (d.get("versions") or {}).get("store_schema_version"))
        if v is not None:
            assert v == ingest_config.SCHEMA_VERSION, p


def test_fixture_store_version_regeneration(tmp_path):
    """fixture_hashes also sets every store_schema_version (verdict records under `versions`, agent and
    judge runs at the top level) to the code's store version, changing nothing else."""
    from opspilot.ingest import config as ingest_config
    root = tmp_path / "fx"
    root.mkdir()
    rec_src = (FIXTURES / "verdict_record.valid.json").read_text(encoding="utf-8")
    run_src = (JOIN / "agent_run.a1.json").read_text(encoding="utf-8")
    want = ingest_config.SCHEMA_VERSION
    old_rec = rec_src.replace(f'"store_schema_version": "{want}"', '"store_schema_version": "0.9.0"')
    old_run = run_src.replace(f'"store_schema_version": "{want}"', '"store_schema_version": "0.9.0"')
    assert old_rec != rec_src and old_run != run_src
    (root / "rec.json").write_text(old_rec, encoding="utf-8")
    (root / "run.json").write_text(old_run, encoding="utf-8")
    assert [p.name for p in stale_fixtures(root)] == ["rec.json", "run.json"]
    assert main(["--check", "--root", str(root)]) == 1
    assert len(regenerate(root)) == 2
    assert (root / "rec.json").read_text(encoding="utf-8") == rec_src      # only the version changed
    assert (root / "run.json").read_text(encoding="utf-8") == run_src
    assert stale_fixtures(root) == [] and main(["--check", "--root", str(root)]) == 0
    # An explicit version can be given (e.g. to prepare fixtures for a store bump).
    assert len(regenerate(root, store_schema_version="9.9.9")) == 2
    assert json.loads((root / "rec.json").read_text())["versions"]["store_schema_version"] == "9.9.9"


def test_fixture_hash_regeneration(tmp_path):
    root = tmp_path / "fx"
    (root / "sub").mkdir(parents=True)
    for src in (FIXTURES / "verdict_record.valid.json", JOIN / "verdict_record.baro_filter.a1.json"):
        (root / "sub" / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    (root / "no_hash.json").write_text('{"a": 1}\n', encoding="utf-8")
    cfg = _cfg(tmp_path, '[checks]\nopspilot = ["check1", "check2", "check3", "check5"]\n'
                         'baro_filter = ["baro_agreement"]\n[unrelated]\nk = 1\n')
    want = config_hash(cfg)
    assert len(stale_fixtures(root, cfg)) == 2
    assert main(["--check", "--root", str(root), "--config", str(cfg)]) == 1
    before = (root / "sub" / "verdict_record.valid.json").read_text(encoding="utf-8")
    assert len(regenerate(root, cfg)) == 2
    after = (root / "sub" / "verdict_record.valid.json").read_text(encoding="utf-8")
    assert after == before.replace(config_hash(CONFIG_PATH), want)  # only the hash changed
    assert stale_fixtures(root, cfg) == [] and regenerate(root, cfg) == []
    assert main(["--check", "--root", str(root), "--config", str(cfg)]) == 0
    rec = json.loads(after)
    assert validate_verdict_record(rec, config_path=cfg) == []
