"""Tuning harness prototype (task 2.9). Fixtures only: HAND-WRITTEN verdict records, agent runs and
labels for made-up dev case IDs (c1-c4), with the dev split patched as in Sonika's eval tests. These
are test inputs, not project data, and no number here is a tuned or chosen value."""
from __future__ import annotations

import hashlib
import json
import tomllib

import pytest

from opspilot.eval import io
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import SealedAccessError
from opspilot.eval.io import Label, Record
from opspilot.verifier import tuning
from opspilot.verifier.record import CONFIG_PATH, PROJECT_ROOT, config_hash
from opspilot.verifier.tuning import (
    TuningError,
    config_with,
    guard_cases,
    parse_sweep,
    tune,
)

D5 = (PROJECT_ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
TREE = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
DEV = frozenset({"c1", "c2", "c3", "c4"})


@pytest.fixture(autouse=True)
def dev_split(monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: DEV)


@pytest.fixture(autouse=True)
def real_config_untouched():
    before = hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest()
    yield
    assert hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest() == before


def _chk(cid, status, missing=()):
    return {"check_id": cid, "status": status, "reason": "hand-made", "evidence_ids_used": [],
            "missing_evidence": list(missing)}


HASH_A = "a" * 64   # made-up config hashes (fixtures, not real configs)
HASH_B = "b" * 64


def _verdict(case, run, verdict, checks, arm="opspilot", attempt=1, model_id="model-x", config_hash=HASH_A):
    """A hand-made verdict record that passes verdict_record.v1.json."""
    return Record(f"{case}.{run}.verdict.json", {
        "schema_version": "1.1.0", "case_id": case, "arm": arm, "variant": None,
        "diagnosis": {"run_id": run, "attempt": attempt, "model_id": model_id,
                      "previous_run_id": None if attempt == 1 else f"{run}-prev"},
        "verdict": verdict, "score": sum(c["status"] == "pass" for c in checks), "checks": checks,
        "missing_evidence": sorted({m for c in checks for m in c["missing_evidence"]}),
        "router": {"action": "final", "feedback": None},
        "versions": {"verifier_version": "0.1.0", "verifier_config_sha256": config_hash,
                     "store_schema_version": "1.3.0", "diagnosis_schema_version": "1.0.0"},
        "produced_at": "2026-11-13T00:00:00+00:00"})


def _run(case, run, service, model_key="mk-x", model_id="model-x", repeat=1, attempt=1):
    """A hand-made agent_run record with the fields Sonika's parse_agent_runs reads."""
    return Record(f"{case}.{run}.run.json", {
        "record_type": "agent_run", "run_id": run, "case_id": case, "attempt": attempt, "repeat": repeat,
        "model_key": model_key, "model_id": model_id, "status": "submitted",
        "diagnosis": {"root_cause": {"service": service, "fault_type": "cpu", "confidence": 0.5},
                      "ranked_candidates": [{"service": service, "fault_type": "cpu"}]}})


# c1: correct, a check abstains with missing evidence -> not_sure now
# c2: correct, every check passes                      -> accept
# c3: wrong, one check fails                           -> reject
# c4: wrong, a check abstains with missing evidence    -> not_sure now
VERDICTS = [
    _verdict("c1", "r1", "not_sure", [_chk("check1", "pass"), _chk("check2", "abstain", ["x"])]),
    _verdict("c2", "r2", "accept", [_chk("check1", "pass"), _chk("check2", "pass")]),
    _verdict("c3", "r3", "reject", [_chk("check1", "fail"), _chk("check2", "pass")]),
    _verdict("c4", "r4", "not_sure", [_chk("check1", "pass"), _chk("check2", "abstain", ["y"])]),
]
RUNS = [_run("c1", "r1", "svc-a"), _run("c2", "r2", "svc-a"), _run("c3", "r3", "svc-b"), _run("c4", "r4", "svc-b")]
LABELS = {c: Label(c, "RE2", "TT", "svc-a", "cpu") for c in sorted(DEV)}
VALID = {c: frozenset({"svc-a", "svc-b"}) for c in sorted(DEV)}
NONE_RESERVED = frozenset
NO_PILOT = frozenset


def _tune(sweeps, **kw):
    kw.setdefault("reserved_loader", NONE_RESERVED)
    kw.setdefault("pilot_loader", NO_PILOT)
    return tune(VERDICTS, RUNS, LABELS, VALID, sweeps, **kw)


# ---------------------------------------------------------------- sweep parsing


def test_parse_a_router_sweep():
    s = parse_sweep("router.on_abstain_missing", ['"not_sure"', '"accept"'], D5, TREE)
    assert (s.section, s.key, s.values) == ("router", "on_abstain_missing", ("not_sure", "accept"))


@pytest.mark.parametrize("spec, vals, msg", [
    ("router.max_retries", ["1", "2"], "needs new agent attempts"),
    ("router.send_back", ['["reject"]'], "needs new agent attempts"),
    ("baro.top_tie", ['"abstain"'], "only \\[router\\] verdict rules"),
    ("router.not_a_key", ['"x"'], "not a provisional value in D5"),
    ("router.on_fail", ["not toml"], "not a TOML literal"),
    ("router.on_fail", ['"reject"', '"reject"'], "distinct"),
    ("on_fail", ['"reject"'], "section.key"),
])
def test_bad_sweeps_refused(spec, vals, msg):
    with pytest.raises(TuningError, match=msg):
        parse_sweep(spec, vals, D5, TREE)


def test_config_with_changes_only_the_key():
    text = CONFIG_PATH.read_text()
    new = tomllib.loads(config_with(text, {("router", "on_abstain_missing"): "reject"}))
    old = tomllib.loads(text)
    assert new["router"]["on_abstain_missing"] == "reject"
    new["router"]["on_abstain_missing"] = old["router"]["on_abstain_missing"]
    assert new == old


def test_an_invalid_value_is_refused_by_the_real_loader():
    s = parse_sweep("router.on_fail", ['"maybe"'], D5, TREE)
    with pytest.raises(ValueError, match="on_fail must be one of"):
        _tune([s])


# ---------------------------------------------------------------- guards


def test_reserved_case_is_refused_with_a_count_only():
    s = parse_sweep("router.on_abstain_missing", ['"accept"'], D5, TREE)
    with pytest.raises(TuningError, match="1 case\\(s\\) are in the reserved") as e:
        _tune([s], reserved_loader=lambda: frozenset({"c3"}))
    assert "c3" not in str(e.value)       # reserved case IDs are never printed (Sonika's point 4)


def test_reserved_helper_failure_stops_the_run():
    from opspilot.eval.errors import ReservedFileError

    def missing():
        raise ReservedFileError("splits/reserved_remeasure.json does not exist")

    s = parse_sweep("router.on_abstain_missing", ['"accept"'], D5, TREE)
    with pytest.raises(TuningError, match="load_reserved_case_ids\\(\\) failed"):
        _tune([s], reserved_loader=missing)


# The default loaders on explicit temp files (Sonika's point 5): these don't depend on whether the real
# splits/reserved_remeasure.json or configs/eval.toml [reserved] exist on this checkout.


def _list_file(tmp_path, ids, name="reserved.json"):
    f = tmp_path / name
    f.write_text(json.dumps(sorted(ids)), encoding="utf-8")
    return f, hashlib.sha256(f.read_bytes()).hexdigest()


def _reserved_loader(path, sha):
    return lambda: tuning.default_reserved_loader(EvalConfig({"reserved": {"sha256": sha}}, "test.toml"), path)


def test_default_reserved_loader_refuses_a_missing_file(tmp_path):
    with pytest.raises(TuningError, match="load_reserved_case_ids\\(\\) failed.*does not exist"):
        guard_cases(["c1"], _reserved_loader(tmp_path / "nope.json", "0" * 64), NO_PILOT)


def test_default_reserved_loader_refuses_a_hash_mismatch(tmp_path):
    f, _ = _list_file(tmp_path, {"c3"})
    with pytest.raises(TuningError, match="load_reserved_case_ids\\(\\) failed.*SHA-256"):
        guard_cases(["c1"], _reserved_loader(f, "0" * 64), NO_PILOT)


def test_default_reserved_loader_reads_a_valid_file(tmp_path):
    f, sha = _list_file(tmp_path, {"c3"})
    assert guard_cases(["c1", "c2"], _reserved_loader(f, sha), NO_PILOT) == frozenset()
    with pytest.raises(TuningError, match="1 case\\(s\\) are in the reserved"):
        guard_cases(["c1", "c3"], _reserved_loader(f, sha), NO_PILOT)


# ---------------------------------------------------------------- G1a pilot cases (Sonika's point 2, D6)


def _g1a(tmp_path, *, path=None, sha=None, write=True):
    """A hand-made stand-in for the recorded G1a result, and an EvalConfig naming it with the given
    [pilot] g1a_result / g1a_result_sha256 (None = key unset). Not project data."""
    f = tmp_path / "gate1_decision.md"
    if write:
        f.write_text("hand-made stand-in for the recorded G1a result\n", encoding="utf-8")
    pilot = {"sha256": "0" * 64}
    if path is not None:
        pilot["g1a_result"] = str(path(f) if callable(path) else path)
    if sha is not None:
        pilot["g1a_result_sha256"] = sha(f) if callable(sha) else sha
    return f, EvalConfig({"pilot": pilot}, "eval.toml (test)")


def _file_sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


PILOT_C1_C2 = lambda: frozenset({"c1", "c2", "c-other"})  # noqa: E731


def test_pilot_cases_unlocked_by_the_real_eval_toml_but_reserved_stay_excluded():
    """Gate 1 is recorded: configs/eval.toml names the decision record and its hash, so pilot cases are allowed
    for tuning (D6); reserved groups are still refused."""
    out = tuning.g1a_result_unlock()
    assert out["g1a_result"] == "docs/eval/gate1_decision_record.md"
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    _tune([s], pilot_loader=PILOT_C1_C2)  # no longer refused
    with pytest.raises(TuningError, match="reserved"):
        _tune([s], reserved_loader=lambda: frozenset({"c1"}), pilot_loader=PILOT_C1_C2)


@pytest.mark.parametrize("path,sha,unset", [
    (None, None, "pilot.g1a_result and pilot.g1a_result_sha256 not set"),
    (lambda f: f, None, "pilot.g1a_result_sha256 not set"),
    (None, _file_sha, "pilot.g1a_result not set"),
    ("", "", "pilot.g1a_result and pilot.g1a_result_sha256 not set"),
])
def test_pilot_cases_stay_locked_if_a_key_is_unset(tmp_path, path, sha, unset):
    _, cfg = _g1a(tmp_path, path=path, sha=sha)
    with pytest.raises(TuningError, match=unset):
        tuning.g1a_result_unlock(cfg)
    with pytest.raises(TuningError, match="1 case\\(s\\) are G1a pilot cases"):
        guard_cases(["c1"], NONE_RESERVED, lambda: frozenset({"c1"}), g1a_loader=lambda: tuning.g1a_result_unlock(cfg))


def test_pilot_cases_stay_locked_if_the_file_is_missing(tmp_path):
    _, cfg = _g1a(tmp_path, path=lambda f: f, sha="1" * 64, write=False)
    with pytest.raises(TuningError, match="no such file"):
        tuning.g1a_result_unlock(cfg)
    with pytest.raises(TuningError, match="G1a pilot cases"):
        guard_cases(["c1"], NONE_RESERVED, lambda: frozenset({"c1"}), g1a_loader=lambda: tuning.g1a_result_unlock(cfg))


@pytest.mark.parametrize("sha", ["1" * 64, "not-a-hash", lambda f: _file_sha(f).upper()])
def test_pilot_cases_stay_locked_if_the_hash_is_wrong(tmp_path, sha):
    _, cfg = _g1a(tmp_path, path=lambda f: f, sha=sha)
    with pytest.raises(TuningError, match="SHA-256"):
        tuning.g1a_result_unlock(cfg)
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    with pytest.raises(TuningError, match="2 case\\(s\\) are G1a pilot cases"):
        _tune([s], pilot_loader=PILOT_C1_C2, g1a_loader=lambda: tuning.g1a_result_unlock(cfg))


@pytest.mark.parametrize("other", ["README.md", "configs/eval.toml", "docs/DECISIONS.md"])
def test_any_other_file_is_refused(tmp_path, other):
    """Pointing g1a_result at any other file (relative to the repo root) never unlocks the pilot cases:
    the recorded hash is the G1a result's, not that file's."""
    _, cfg = _g1a(tmp_path, path=other, sha=_file_sha)
    assert (PROJECT_ROOT / other).is_file()
    with pytest.raises(TuningError, match="SHA-256 differs"):
        tuning.g1a_result_unlock(cfg)
    with pytest.raises(TuningError, match="G1a pilot cases"):
        guard_cases(["c1"], NONE_RESERVED, lambda: frozenset({"c1"}), g1a_loader=lambda: tuning.g1a_result_unlock(cfg))


def test_a_sealed_file_is_refused(tmp_path):
    cfg = EvalConfig({"pilot": {"g1a_result": "splits/test_cases.json", "g1a_result_sha256": "1" * 64}}, "t")
    with pytest.raises(TuningError, match="sealed"):
        tuning.g1a_result_unlock(cfg)


def test_the_correct_file_unlocks_and_is_counted(tmp_path):
    f, cfg = _g1a(tmp_path, path=lambda f: f, sha=_file_sha)
    assert tuning.g1a_result_unlock(cfg) == {"g1a_result": str(f), "g1a_result_sha256": _file_sha(f)}
    unlock = lambda: tuning.g1a_result_unlock(cfg)  # noqa: E731
    assert guard_cases(["c1", "c3"], NONE_RESERVED, lambda: frozenset({"c1"}), g1a_loader=unlock) == {"c1"}
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    rep = _tune([s], pilot_loader=lambda: frozenset({"c1", "c2"}), g1a_loader=unlock)
    assert rep.pilot == {"cases": 2, "groups": 1, "g1a_result": str(f), "g1a_result_sha256": _file_sha(f)}
    assert any("2 G1a pilot case(s) in 1 group(s)" in n for n in rep.notes)
    assert _tune([s]).pilot == {"cases": 0, "groups": 0, "g1a_result": None}


def test_a_changed_file_relocks(tmp_path):
    f, cfg = _g1a(tmp_path, path=lambda f: f, sha=_file_sha)
    f.write_text("edited after the hash was recorded\n", encoding="utf-8")
    with pytest.raises(TuningError, match="SHA-256 differs"):
        tuning.g1a_result_unlock(cfg)


def test_without_pilot_cases_the_g1a_keys_are_not_needed():
    def never():
        raise AssertionError("g1a_loader must not be called without pilot cases")
    assert guard_cases(["c1"], NONE_RESERVED, NO_PILOT, g1a_loader=never) == frozenset()


def test_pilot_helper_failure_stops_the_run():
    def broken():
        raise RuntimeError("pilot.sha256 is not set")
    with pytest.raises(TuningError, match="load_pilot_case_ids\\(\\) failed.*pilot.sha256"):
        guard_cases(["c1"], NONE_RESERVED, broken)


def test_default_pilot_loader_fails_closed_without_the_helper(monkeypatch):
    # Until Sonika's PR #33 is on this checkout there is no load_pilot_case_ids; remove it if present,
    # so this test checks the missing-helper path on any checkout.
    from opspilot.eval import reserved
    monkeypatch.delattr(reserved, "load_pilot_case_ids", raising=False)
    with pytest.raises(TuningError, match="load_pilot_case_ids\\(\\) failed.*not on this checkout"):
        guard_cases(["c1"], NONE_RESERVED, tuning.default_pilot_loader)


def test_default_pilot_loader_calls_the_helper_with_config_and_path(monkeypatch, tmp_path):
    from opspilot.eval import reserved
    seen = []
    monkeypatch.setattr(reserved, "load_pilot_case_ids",
                        lambda config, path=None: seen.append((config, path)) or frozenset({"c2"}), raising=False)
    cfg = EvalConfig({}, "test.toml")
    assert tuning.default_pilot_loader(cfg, tmp_path / "p.json") == frozenset({"c2"})
    assert seen == [(cfg, tmp_path / "p.json")]


def test_non_dev_case_is_refused_before_the_reserved_check():
    called = []
    with pytest.raises(SealedAccessError):
        guard_cases(["c1", "re2-tt-001"], lambda: called.append(1) or frozenset())
    assert called == []


def test_records_without_an_agent_run_are_refused():
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    with pytest.raises(TuningError, match="have no agent run.*sweep folder"):
        tune(VERDICTS, RUNS[:3], LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)


def test_only_attempt_1_opspilot_records_count():
    extra = [_verdict("c1", "r9", "reject", [_chk("check1", "fail")], attempt=2),
             _verdict("c2", "r8", "accept", [_chk("baro_agreement", "pass")], arm="baro_filter"),
             RUNS[0]]   # a run record in the records input is left out, not read as a verdict
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    rep = tune(VERDICTS + extra, RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)
    assert rep.records == 4


# ---------------------------------------------------------------- metrics (by hand)


def test_metrics_per_setting():
    s = parse_sweep("router.on_abstain_missing", ['"not_sure"', '"accept"', '"reject"'], D5, TREE)
    rep = _tune([s])
    cur, ns, acc, rej = rep.results
    assert cur.setting == {"current config": True} and cur.verdict_changes == 0
    # not_sure: accepted {c2} (correct) -> precision 1, coverage 1/4; FRR 0 of 2 correct
    assert (ns.accepted, ns.coverage, ns.accepted_precision, ns.false_rejection_rate, ns.not_sure_rate) == \
           (1, 0.25, 1.0, 0.0, 0.5)
    # accept: accepted {c1, c2, c4} -> precision 2/3, coverage 3/4
    assert (acc.accepted, acc.coverage, acc.accepted_precision, acc.false_rejection_rate) == (3, 0.75, 2 / 3, 0.0)
    assert acc.verdict_changes == 2
    # reject: accepted {c2}; c1 (correct) rejected -> FRR 1/2
    assert (rej.accepted, rej.accepted_precision, rej.false_rejection_rate, rej.rejected) == (1, 1.0, 0.5, 3)


def test_precision_is_undefined_when_nothing_is_accepted():
    s = parse_sweep("router.on_all_pass", ['"not_sure"'], D5, TREE)
    rep = _tune([s])
    assert rep.results[1].accepted == 0 and rep.results[1].accepted_precision is None
    assert json.loads(json.dumps(rep.to_dict()))["results"][1]["accepted_precision"] is None


def test_two_sweeps_give_every_combination():
    a = parse_sweep("router.on_abstain_missing", ['"not_sure"', '"accept"'], D5, TREE)
    b = parse_sweep("router.accept_requires_pass", ["true", "false"], D5, TREE)
    rep = _tune([a, b])
    assert len(rep.results) == 1 + 4
    assert {json.dumps(r.setting, sort_keys=True) for r in rep.results[1:]} == {
        json.dumps({"router.on_abstain_missing": x, "router.accept_requires_pass": y}, sort_keys=True)
        for x in ("not_sure", "accept") for y in (True, False)}


def test_stored_verdicts_from_another_config_are_noted():
    odd = [_verdict("c1", "r1", "reject", VERDICTS[0].data["checks"]), *VERDICTS[1:]]
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    rep = tune(odd, RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)
    assert rep.results[0].verdict_changes == 1 and "another router config" in rep.notes[0]


# ---------------------------------------------------------------- per model and repeat (point 2)


def test_results_are_per_model_key_on_repeat_1_by_default():
    # c1, c2 by model mk-x; c3, c4 by mk-y; plus a repeat-2 run of c1 by mk-x, left out by default.
    verdicts = VERDICTS[:2] + [_verdict(r.data["case_id"], r.data["diagnosis"]["run_id"], r.data["verdict"],
                                        r.data["checks"], model_id="model-y") for r in VERDICTS[2:]]
    verdicts.append(_verdict("c1", "r1b", "not_sure", VERDICTS[0].data["checks"]))
    runs = RUNS[:2] + [_run("c3", "r3", "svc-b", "mk-y", "model-y"), _run("c4", "r4", "svc-b", "mk-y", "model-y"),
                       _run("c1", "r1b", "svc-a", repeat=2)]
    s = parse_sweep("router.on_abstain_missing", ['"accept"'], D5, TREE)
    rep = tune(verdicts, runs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)
    assert rep.repeats == [1] and rep.records == 4
    gx, gy = {"verifier_config_sha256": HASH_A, "model_key": "mk-x"}, {"verifier_config_sha256": HASH_A, "model_key": "mk-y"}
    assert [(r.group, r.n) for r in rep.results] == [(gx, 2)] * 2 + [(gy, 2)] * 2
    x_acc, y_acc = rep.results[1], rep.results[3]
    assert (x_acc.accepted, x_acc.accepted_precision) == (2, 1.0)     # c1, c2: both correct
    assert (y_acc.accepted, y_acc.accepted_precision) == (1, 0.0)     # c4 accepted, wrong; c3 rejected
    assert any("other repeats left out" in n for n in rep.notes)

    every = tune(verdicts, runs, LABELS, VALID, [s], repeats=None, reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)
    assert every.repeats is None and every.records == 5
    assert [r.group for r in every.results[::2]] == [{"verifier_config_sha256": HASH_A, "model_key": "mk-x", "repeat": 1},
                                                     {"verifier_config_sha256": HASH_A, "model_key": "mk-x", "repeat": 2},
                                                     {"verifier_config_sha256": HASH_A, "model_key": "mk-y", "repeat": 1}]


def test_a_verdict_whose_run_has_another_model_is_refused():
    runs = [_run("c1", "r1", "svc-a", model_id="model-other"), *RUNS[1:]]
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    with pytest.raises(TuningError, match="differs in case_id, attempt or model_id"):
        tune(VERDICTS, runs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)


# ---------------------------------------------------------------- malformed records (point 3)


@pytest.mark.parametrize("drop", ["case_id", "diagnosis", "checks", "versions"])
def test_a_malformed_verdict_record_is_a_tuning_error(drop):
    bad = Record("bad.json", {k: v for k, v in VERDICTS[0].data.items() if k != drop})
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    with pytest.raises(TuningError, match="bad.json: not a valid verdict record"):
        tune([bad, *VERDICTS[1:]], RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)
    with pytest.raises(TuningError, match="bad.json"):
        tuning.tuned_case_ids([bad])


# ---------------------------------------------------------------- config hashes (point 4)


def test_results_are_grouped_by_config_hash():
    mixed = VERDICTS[:3] + [_verdict("c4", "r4", "not_sure", VERDICTS[3].data["checks"], config_hash=HASH_B)]
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    rep = tune(mixed, RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)
    assert rep.config_hashes == {HASH_A: 3, HASH_B: 1}
    assert rep.to_dict()["config_hashes"] == {HASH_A: 3, HASH_B: 1}
    # never pooled: one block of results per hash (current config + 1 setting each)
    assert [(r.group["verifier_config_sha256"], r.n) for r in rep.results] == [(HASH_A, 3)] * 2 + [(HASH_B, 1)] * 2
    assert any("2 distinct verifier_config_sha256" in n and "never pooled" in n for n in rep.notes)
    assert any("2 input hash(es) differ from the current config" in n for n in rep.notes)


def test_current_hash_and_each_settings_hash_are_reported():
    s = parse_sweep("router.on_abstain_missing", ['"not_sure"', '"reject"'], D5, TREE)
    rep = _tune([s])
    current = config_hash(CONFIG_PATH)
    assert rep.current_config_sha256 == current == rep.to_dict()["current_config_sha256"]
    ref, *swept = rep.results
    assert ref.config_sha256 == current
    assert all(len(r.config_sha256) == 64 for r in swept)
    # a setting equal to the current value gives the current hash; a different value gives another
    same = [r for r in swept if r.setting["router.on_abstain_missing"] == TREE["router"]["on_abstain_missing"]]
    other = [r for r in swept if r.setting["router.on_abstain_missing"] != TREE["router"]["on_abstain_missing"]]
    assert all(r.config_sha256 == current for r in same) and all(r.config_sha256 != current for r in other)


# ---------------------------------------------------------------- run layouts (point 1)


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def _sweep_folder(root):
    """The shape opspilot.agent.sweep writes (run_sweep / run_judges): manifest.json, summary.json and
    cost_log.jsonl at the top, <model_key>/<case_id>.json (.rN.json for repeat N), and
    judge/<judge_key>/<run_id>.json with judge/cost_log.jsonl."""
    sweep = root / "runs" / "sweep-20261113T000000Z-abcdef"
    _write(sweep / "manifest.json", {"kind": "agent_sweep", "models": [{"key": "mk-x"}], "n_cases": 5, "repeats": 2})
    _write(sweep / "summary.json", {"status_counts": {"submitted": 5}, "stopped": None})
    _write(sweep / "cost_log.jsonl", "{}\n")
    for r in RUNS:
        _write(sweep / "mk-x" / f"{r.data['case_id']}.json", r.data)
    _write(sweep / "mk-x" / "c1.r2.json", _run("c1", "r1b", "svc-a", repeat=2).data)
    # A case that isn't tuned: must not be opened (it isn't even valid JSON).
    _write(sweep / "mk-x" / "c-untuned.json", "not json")
    _write(sweep / "judge" / "jk" / "r1.json", {"record_type": "judge_run", "run_id": "j1", "case_id": "c1"})
    _write(sweep / "judge" / "cost_log.jsonl", "{}\n")
    return sweep


def test_runs_are_read_from_the_real_sweep_layout(tmp_path):
    sweep = _sweep_folder(tmp_path)
    recs, notes = tuning.load_agent_runs([sweep], DEV)
    assert sorted(r.data["run_id"] for r in recs) == ["r1", "r1b", "r2", "r3", "r4"]
    assert notes == ["1 run file(s) for cases not being tuned were not opened"]
    s = parse_sweep("router.on_abstain_missing", ['"accept"'], D5, TREE)
    rep = tune(VERDICTS, recs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT)
    assert rep.records == 4 and rep.results[0].group == {"verifier_config_sha256": HASH_A, "model_key": "mk-x"}


def test_a_sweep_model_folder_and_the_verifier_runs_folder_combine(tmp_path):
    sweep = _sweep_folder(tmp_path)
    vruns = tmp_path / "verifier" / "runs"     # opspilot.audit.paths.runs_dir: <case_id>/<run_id>.json
    retry = _run("c3", "r3-a2", "svc-a", attempt=2)
    _write(vruns / "c3" / "r3-a2.json", retry.data)
    _write(vruns / "c9" / "x.json", "not json")    # an untuned case folder: not opened
    recs, notes = tuning.load_agent_runs([sweep / "mk-x", vruns, sweep], DEV)   # sweep twice: read once
    assert sorted(r.data["run_id"] for r in recs) == ["r1", "r1b", "r2", "r3", "r3-a2", "r4"]
    assert "2 run file(s)" in notes[0]
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    assert tune(VERDICTS, recs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED, pilot_loader=NO_PILOT).records == 4


@pytest.mark.parametrize("make, msg", [
    (lambda sw: _write(sw / "mk-x" / "c2.json", _run("c1", "r2", "svc-a").data), "differs from its file name"),
    (lambda sw: _write(sw / "mk-x" / "c2.json", _run("c2", "r2", "svc-a", model_key="mk-y").data), "sweep folder"),
    (lambda sw: _write(sw / "mk-x" / "c1.r2.json", _run("c1", "r1b", "svc-a", repeat=3).data), "repeat 3"),
    (lambda sw: _write(sw / "mk-x" / "notes.txt", "x"), "not a sweep run file"),
    (lambda sw: _write(sw / "stray.json", "{}"), "unexpected file in a sweep folder"),
    (lambda sw: _write(sw / "manifest.json", {"kind": "poison"}), "expected 'agent_sweep'"),
])
def test_sweep_files_that_disagree_with_their_path_are_refused(tmp_path, make, msg):
    sweep = _sweep_folder(tmp_path)
    make(sweep)
    with pytest.raises(TuningError, match=msg):
        tuning.load_agent_runs([sweep], DEV)


def test_judge_folder_and_unknown_layouts_are_refused(tmp_path):
    sweep = _sweep_folder(tmp_path)
    with pytest.raises(TuningError, match="judge runs are not agent runs"):
        tuning.load_agent_runs([sweep / "judge"], DEV)
    flat = tmp_path / "flat"
    _write(flat / "c1.json", RUNS[0].data)        # the old flat layout isn't a known one
    with pytest.raises(TuningError, match="neither a case folder nor in a sweep folder"):
        tuning.load_agent_runs([flat], DEV)
    with pytest.raises(TuningError, match="does not exist"):
        tuning.load_agent_runs([tmp_path / "nope"], DEV)


# ---------------------------------------------------------------- records and run files picked by path (Sonika's point 1)


def _records_folder(root, verdicts=VERDICTS):
    """The layout opspilot.audit.records.write_records writes: records/<case_id>/<file>.json."""
    rec = root / "records"
    for r in verdicts:
        _write(rec / r.data["case_id"] / r.source, r.data)
    return rec


def test_record_cases_come_from_folder_names_without_opening_files(tmp_path):
    rec = _records_folder(tmp_path, VERDICTS[:3])
    _write(rec / "c4" / "c4.r4.verdict.json", "not json")       # would fail if it were opened
    files = tuning.collect_record_files([rec])
    assert sorted({c for _, c in files}) == ["c1", "c2", "c3", "c4"]


def test_a_reserved_cases_invalid_record_is_never_opened(tmp_path):
    rec = _records_folder(tmp_path, VERDICTS[:3])
    _write(rec / "c4" / "c4.r4.verdict.json", "not json")       # reserved case, not valid JSON
    files = tuning.collect_record_files([rec])
    with pytest.raises(TuningError, match="1 case\\(s\\) are in the reserved"):
        guard_cases({c for _, c in files}, lambda: frozenset({"c4"}), NO_PILOT)
    # and a single record file is guarded the same way: its case is its folder's name
    (only,) = tuning.collect_record_files([rec / "c4" / "c4.r4.verdict.json"])
    assert only[1] == "c4"


def test_a_record_must_match_its_folder(tmp_path):
    rec = tmp_path / "records"
    _write(rec / "c2" / "x.json", VERDICTS[0].data)              # c1's record in c2's folder
    with pytest.raises(TuningError, match="differs from its folder") as e:
        tuning.load_verdict_records(tuning.collect_record_files([rec]))
    assert "'c1'" not in str(e.value)    # the misplaced record's own case_id is never printed (D6)


def test_records_outside_a_case_folder_are_refused(tmp_path):
    rec = _records_folder(tmp_path)
    _write(rec / "stray.json", "not json")
    with pytest.raises(TuningError, match="stray.json is not a case folder.*nothing was opened"):
        tuning.collect_record_files([rec])


def test_a_single_run_file_is_checked_by_path_before_it_is_opened(tmp_path):
    sweep = _sweep_folder(tmp_path)
    vruns = tmp_path / "verifier" / "runs"
    _write(vruns / "c9" / "x.json", "not json")                  # a case not being tuned (e.g. reserved)
    with pytest.raises(TuningError, match="has no verdict record being tuned; not opened"):
        tuning.collect_run_files([vruns / "c9" / "x.json"], DEV)
    with pytest.raises(TuningError, match="not opened"):
        tuning.collect_run_files([sweep / "mk-x" / "c-untuned.json"], DEV)   # sweep file, invalid JSON
    files, _ = tuning.collect_run_files([sweep / "mk-x" / "c1.r2.json"], DEV)
    assert [(c, mk, rp) for _, c, mk, rp in files] == [("c1", "mk-x", 2)]
    recs, _ = tuning.load_agent_runs([sweep / "mk-x" / "c1.r2.json"], DEV)
    assert [r.data["run_id"] for r in recs] == ["r1b"]


# ---------------------------------------------------------------- CLI


def _cli():
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("tune_provisional", PROJECT_ROOT / "scripts" / "tune_provisional.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _cli_inputs(tmp_path, verdicts=VERDICTS):
    rec, labels = _records_folder(tmp_path, verdicts), tmp_path / "labels.csv"
    labels.write_text("case_id,dataset,system,root_cause_service,fault_type\n"
                      + "".join(f"{c},RE2,TT,svc-a,cpu\n" for c in sorted(DEV)))
    return rec, _sweep_folder(tmp_path), labels


def _no_reserved_list():
    from opspilot.eval.errors import ReservedFileError
    raise ReservedFileError("splits/reserved_remeasure.json does not exist")


def test_cli_refuses_when_the_reserved_helper_fails(tmp_path, capsys, monkeypatch):
    mod = _cli()
    monkeypatch.setattr(mod, "default_reserved_loader", _no_reserved_list)
    rec, sweep, labels = _cli_inputs(tmp_path)
    rc = mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                   "--sweep", "router.on_abstain_missing", '"accept"', "--out", str(tmp_path / "r.json")])
    assert rc == 2 and "load_reserved_case_ids" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


def test_cli_never_opens_a_reserved_cases_record(tmp_path, capsys, monkeypatch):
    mod = _cli()
    monkeypatch.setattr(mod, "default_reserved_loader", lambda: frozenset({"c4"}))
    monkeypatch.setattr(mod, "default_pilot_loader", NO_PILOT)
    rec, sweep, labels = _cli_inputs(tmp_path, VERDICTS[:3])
    _write(rec / "c4" / "c4.r4.verdict.json", "not json")
    rc = mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                   "--sweep", "router.on_fail", '"reject"', "--out", str(tmp_path / "r.json")])
    err = capsys.readouterr().err
    assert rc == 2 and "1 case(s) are in the reserved" in err
    assert "not valid JSON" not in err and "c4" not in err


def test_cli_refuses_pilot_cases_without_the_g1a_result(tmp_path, capsys, monkeypatch):
    mod = _cli()

    def _locked(config=None):  # the real eval.toml now sets both keys; simulate them unset
        raise TuningError("pilot.g1a_result and pilot.g1a_result_sha256 not set")
    monkeypatch.setattr(mod, "g1a_result_unlock", _locked)
    monkeypatch.setattr(mod, "default_reserved_loader", NONE_RESERVED)
    monkeypatch.setattr(mod, "default_pilot_loader", lambda: frozenset({"c1"}))
    rec, sweep, labels = _cli_inputs(tmp_path)
    rc = mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                   "--sweep", "router.on_fail", '"reject"', "--out", str(tmp_path / "r.json")])
    assert rc == 2 and "G1a pilot cases" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


def test_cli_has_no_g1a_result_flag(tmp_path, capsys, monkeypatch):
    """The unlock is only the [pilot] keys in configs/eval.toml; the old flag is an unknown argument."""
    mod = _cli()
    monkeypatch.setattr(mod, "default_reserved_loader", NONE_RESERVED)
    monkeypatch.setattr(mod, "default_pilot_loader", lambda: frozenset({"c1"}))
    rec, sweep, labels = _cli_inputs(tmp_path)
    with pytest.raises(SystemExit) as e:
        mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                  "--sweep", "router.on_fail", '"reject"', "--g1a-result", str(PROJECT_ROOT / "README.md"),
                  "--out", str(tmp_path / "r.json")])
    assert e.value.code == 2 and "unrecognized arguments: --g1a-result" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


def test_cli_exits_2_on_a_malformed_verdict_record(tmp_path, capsys, monkeypatch):
    mod = _cli()
    monkeypatch.setattr(mod, "default_reserved_loader", NONE_RESERVED)
    monkeypatch.setattr(mod, "default_pilot_loader", NO_PILOT)
    bad = Record("bad.json", {k: v for k, v in VERDICTS[0].data.items() if k != "missing_evidence"})
    rec, sweep, labels = _cli_inputs(tmp_path, [bad, *VERDICTS[1:]])
    rc = mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                   "--sweep", "router.on_fail", '"reject"', "--out", str(tmp_path / "r.json")])
    err = capsys.readouterr().err
    assert rc == 2 and "bad.json: not a valid verdict record" in err and "Traceback" not in err


def test_cli_end_to_end_on_the_sweep_layout(tmp_path, capsys, monkeypatch):
    from opspilot.eval import services
    mod = _cli()
    monkeypatch.setattr(mod, "default_reserved_loader", NONE_RESERVED)   # fixtures: c1-c4 aren't real cases
    monkeypatch.setattr(mod, "default_pilot_loader", NO_PILOT)
    monkeypatch.setattr(services, "valid_services_by_case", lambda cases, config: {c: VALID[c] for c in cases})
    rec, sweep, labels = _cli_inputs(tmp_path)
    out = tmp_path / "r.json"
    rc = mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                   "--sweep", "router.on_abstain_missing", '"accept"', "--out", str(out)])
    cap = capsys.readouterr()
    printed = cap.out
    assert rc == 0, cap.err
    rep = json.loads(out.read_text())
    assert rep["records"] == 4 and rep["repeats"] == [1] and rep["config_hashes"] == {HASH_A: 4}
    assert {json.dumps(r["group"]) for r in rep["results"]} == {
        json.dumps({"verifier_config_sha256": HASH_A, "model_key": "mk-x"})}
    assert rep["current_config_sha256"] == config_hash(CONFIG_PATH) and rep["pilot"]["cases"] == 0
    assert "model_key=mk-x" in printed and "verifier_config_sha256 seen: aaaaaaaaaaaa" in printed
    assert "current verifier_config_sha256: " + config_hash(CONFIG_PATH)[:12] in printed
