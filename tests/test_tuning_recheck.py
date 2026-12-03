"""Tuning harness v2, re-check mode (task 2.9; docs/verifier/TUNING_2_9_PLAN.md). Fixtures only:
HAND-WRITTEN agent runs, labels and stand-in checks for made-up dev case IDs (c1-c4), with the dev split
patched as in Sonika's eval tests. The stand-in checks read the swept keys from the temporary config
they are given, so a sweep changes their results. No store, no model call; no number here is a tuned or
chosen value."""
from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path

import pytest

from opspilot.eval import io
from opspilot.eval.io import Label, Record
from opspilot.ingest import config as ingest_config
from opspilot.verifier.record import CONFIG_PATH, PROJECT_ROOT, CheckResult
from opspilot.verifier.tuning import (
    UNSET,
    UNSET_LABEL,
    TuningError,
    config_with,
    load_case_list,
    parse_sweep,
    recheck,
)

_D5_LIVE = (PROJECT_ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
_C2_ROW = "| verifier.toml | check2 | persistence_unit | "
# D5 as at the grid's base: check 2's row unset, like BASE_TEXT below.
D5 = "\n".join(l.replace(_C2_ROW + '`"distinct_samples"`', _C2_ROW + "unset", 1) if l.startswith(_C2_ROW) else l
                for l in _D5_LIVE.split("\n"))
# The 2.9 grid's base: every tuned key unset, as when the grid was fixed (1c2a828). Task 2.9 then set
# [check2] persistence_unit in the live config (re-run, 2026-11-28; TUNING_2_9_RESULT.md), so these fixture tests
# build that base by removing it; they test the harness, not the chosen value.
BASE_TEXT = config_with(CONFIG_PATH.read_text(encoding="utf-8"), {("check2", "persistence_unit"): UNSET})
TREE = tomllib.loads(BASE_TEXT)
DEV = frozenset({"c1", "c2", "c3", "c4"})
CASES = sorted(DEV)


@pytest.fixture(autouse=True)
def dev_split(monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: DEV)


@pytest.fixture(autouse=True)
def real_config_untouched():
    before = hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest()
    yield
    assert hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest() == before


def _run(case, run, service, *, model_key="mk-x", status="submitted", attempt=1, repeat=1):
    return Record(f"{case}.{run}.run.json", {
        "record_type": "agent_run", "run_id": run, "case_id": case, "attempt": attempt, "repeat": repeat,
        "model_key": model_key, "model_id": f"model-{model_key}", "status": status,
        "store_schema_version": ingest_config.SCHEMA_VERSION,
        "diagnosis": {"root_cause": {"service": service, "fault_type": "cpu", "confidence": 0.5},
                      "ranked_candidates": [{"service": service, "fault_type": "cpu"}]}})


# c1, c2: correct (svc-a is the label); c3, c4: wrong.
RUNS = [_run("c1", "r1", "svc-a"), _run("c2", "r2", "svc-a"), _run("c3", "r3", "svc-b"), _run("c4", "r4", "svc-b")]
LABELS = {c: Label(c, "RE2", "TT", "svc-a", "cpu") for c in CASES}
VALID = {c: frozenset({"svc-a", "svc-b"}) for c in CASES}


def _res(cid, status, missing=()):
    return CheckResult(check_id=cid, status=status, reason="stand-in", evidence_ids_used=[],
                       missing_evidence=list(missing))


def _unit(cfg_path, section):
    return tomllib.loads(Path(cfg_path).read_text(encoding="utf-8")).get(section, {}).get("persistence_unit")


def stand_in_checks(*, c2_fails=("c3", "c4"), c3_abstains=("c1",), c3_fails=("c2",), c5_fails=()):
    """check2 fails `c2_fails` under distinct_samples; check3 under distinct_samples abstains (missing
    evidence) on `c3_abstains` and fails `c3_fails`; check5 fails `c5_fails` while verify_claims is true."""
    seen = []

    def c1(case, run, cfg_path, ctx):
        seen.append(cfg_path)
        return _res("check1", "pass")

    def c2(case, run, cfg_path, ctx):
        bad = _unit(cfg_path, "check2") == "distinct_samples" and case in c2_fails
        return _res("check2", "fail" if bad else "pass")

    def c3(case, run, cfg_path, ctx):
        if _unit(cfg_path, "check3") == "distinct_samples":
            if case in c3_abstains:
                return _res("check3", "abstain", ["symptom onset (stand-in)"])
            if case in c3_fails:
                return _res("check3", "fail")
        return _res("check3", "pass")

    def c5(case, run, cfg_path, ctx):
        on = tomllib.loads(Path(cfg_path).read_text(encoding="utf-8"))["check5"].get("verify_claims", False)   # absent = off (#78)
        return _res("check5", "fail" if on and case in c5_fails else "pass")

    return {"check1": c1, "check2": c2, "check3": c3, "check5": c5}, seen


def _sweeps(*specs):
    return [parse_sweep(k, vals, D5, TREE, recheck=True) for k, *vals in specs]


UNITS = ("unset", '"distinct_samples"')


@pytest.fixture(scope="module", autouse=True)
def base_config(tmp_path_factory):
    """BASE_TEXT on disk: the reference setting of these fixture runs (the grid's all-unset base)."""
    global BASE_PATH
    BASE_PATH = tmp_path_factory.mktemp("base") / "verifier.toml"
    BASE_PATH.write_text(BASE_TEXT, encoding="utf-8")


def _recheck(sweeps, checks=None, **kw):
    kw.setdefault("config_path", BASE_PATH)
    kw.setdefault("reserved_loader", frozenset)
    kw.setdefault("pilot_loader", frozenset)
    kw.setdefault("case_ids", CASES)
    return recheck(kw.pop("runs", RUNS), LABELS, VALID, sweeps, checks=checks or stand_in_checks()[0],
                   ctx=object(), **kw)


def _pooled(rep):
    return [r for r in rep.results if r.group == {"model_key": "(all models)"}]


# ---------------------------------------------------------------- sweep parsing


@pytest.mark.parametrize("spec", ["check2.persistence_unit", "check3.persistence_unit", "check5.persistence_unit"])
def test_check_keys_need_the_recheck_mode(spec):
    with pytest.raises(TuningError, match="needs the re-check mode"):
        parse_sweep(spec, ["unset"], D5, TREE)
    s = parse_sweep(spec, list(UNITS), D5, TREE, recheck=True)
    assert s.values == (UNSET, "distinct_samples")


@pytest.mark.parametrize("spec, vals, msg", [
    ("check4.persistence_unit", ["unset"], "not sweepable in the re-check mode"),
    ("check7.persistence_unit", ["unset"], "not sweepable in the re-check mode"),
    ("onset.robust_z_k", ["3.0"], "not sweepable in the re-check mode"),
    ("check3.clock_skew_margin_s", ["10"], "not sweepable in the re-check mode"),
    ("router.max_retries", ["1"], "needs new agent attempts"),
    ("router.on_fail", ["unset"], "'unset' \\(key absent\\) is only a value"),
    ("check2.persistence_unit", ["unset", "unset"], "distinct"),
])
def test_bad_recheck_sweeps_refused(spec, vals, msg):
    with pytest.raises(TuningError, match=msg):
        parse_sweep(spec, vals, D5, TREE, recheck=True)


def test_router_keys_are_still_sweepable_in_recheck_mode():
    s = parse_sweep("router.on_abstain_missing", ['"not_sure"', '"reject"'], D5, TREE, recheck=True)
    assert s.values == ("not_sure", "reject")


def test_verify_claims_takes_unset_and_booleans():
    assert "verify_claims" not in TREE["check5"]          # unset on the base (#78): absent = off
    s = parse_sweep("check5.verify_claims", ["unset", "true", "false"], D5, TREE, recheck=True)
    assert s.values == (UNSET, True, False)


# ---------------------------------------------------------------- config_with: insert and remove


def test_config_with_inserts_an_absent_key_and_changes_nothing_else():
    text = BASE_TEXT
    assert "persistence_unit" not in tomllib.loads(text)["check2"]
    new = tomllib.loads(config_with(text, {("check2", "persistence_unit"): "distinct_samples"}))
    assert new["check2"].pop("persistence_unit") == "distinct_samples"
    assert new == tomllib.loads(text)


def test_config_with_unset_removes_a_key_and_is_a_no_op_when_absent():
    text = BASE_TEXT
    assert config_with(text, {("check3", "persistence_unit"): UNSET}) == text
    added = config_with(text, {("check3", "persistence_unit"): "distinct_samples"})
    assert tomllib.loads(config_with(added, {("check3", "persistence_unit"): UNSET})) == tomllib.loads(text)


def test_config_with_refuses_an_unknown_section():
    with pytest.raises(TuningError, match="could not find \\[nope\\]"):
        config_with(BASE_TEXT, {("nope", "persistence_unit"): "points"})


# ---------------------------------------------------------------- metrics and the selection rule (by hand)


def test_recheck_metrics_per_setting_and_selection():
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS), ("check3.persistence_unit", *UNITS)))
    assert rep.mode == "recheck" and rep.meta["checks"] == TREE["checks"]["opspilot"]
    ref, uu, ud, du, dd = _pooled(rep)
    # reference = current config: every check passes, all 4 accepted -> separation 1 - 1 = 0
    assert ref.setting == {"current config": True}
    assert (ref.accepted, ref.correct, ref.wrong, ref.separation, ref.verdict_changes) == (4, 2, 2, 0.0, 0)
    # unset/unset is the current behaviour
    assert uu.setting == {"check2.persistence_unit": UNSET_LABEL, "check3.persistence_unit": UNSET_LABEL}
    assert (uu.accepted, uu.verdict_changes) == (4, 0)
    # check3 distinct: c1 not_sure, c2 rejected (correct) -> accept rate correct 0, wrong 1
    assert (ud.not_sure_correct, ud.rejected_correct, ud.false_rejection_rate, ud.separation) == (1, 1, 0.5, -1.0)
    assert ud.check_statuses["check3"] == {"abstain": 1, "fail": 1, "pass": 2}
    # check2 distinct: c3, c4 rejected (wrong) -> separation 1, two verdict changes
    assert (du.accepted, du.accepted_precision, du.rejected_correct, du.separation, du.verdict_changes) == \
           (2, 1.0, 0, 1.0, 2)
    assert (dd.rejected, dd.rejected_correct, dd.separation) == (3, 1, 0.0)
    sel = rep.selection
    assert sel["candidate"] == {"check2.persistence_unit": "distinct_samples",
                                "check3.persistence_unit": UNSET_LABEL}
    assert sel["candidate_separation"] == 1.0 and sel["reference_separation"] == 0.0


def test_a_one_diagnosis_difference_keeps_the_reference():
    checks, _ = stand_in_checks(c2_fails=("c3",))
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS)), checks)
    du = _pooled(rep)[2]
    assert du.separation == 0.5 and du.verdict_changes == 1
    assert rep.selection["candidate"] is None


def test_a_setting_that_rejects_more_correct_diagnoses_is_not_a_candidate():
    checks, _ = stand_in_checks(c2_fails=("c2", "c3", "c4"))   # c2 is correct
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS)), checks)
    du = _pooled(rep)[2]
    assert du.rejected_correct == 1 and du.separation > _pooled(rep)[0].separation
    assert rep.selection["candidate"] is None


def test_selection_is_undefined_without_wrong_diagnoses():
    runs = [_run("c1", "r1", "svc-a"), _run("c2", "r2", "svc-a")]
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS)), runs=runs, case_ids=["c1", "c2"])
    assert rep.selection["candidate"] is None and "undefined" in rep.selection["why"]


def test_results_per_model_and_pooled():
    runs = [_run("c1", "r1", "svc-a", model_key="m1"), _run("c3", "r3", "svc-b", model_key="m1"),
            _run("c2", "r2", "svc-a", model_key="m2"), _run("c4", "r4", "svc-b", model_key="m2")]
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS)), runs=runs)
    groups = [r.group["model_key"] for r in rep.results]
    assert groups == ["m1"] * 3 + ["m2"] * 3 + ["(all models)"] * 3
    assert [r.n for r in rep.results] == [2, 2, 2, 2, 2, 2, 4, 4, 4]


def test_check5_keys_with_check5_in_the_arm():
    assert "check5" in TREE["checks"]["opspilot"]       # main arm = checks 1, 2, 3, 5 (D15 (5))
    checks, _ = stand_in_checks(c5_fails=("c3",))
    rep = _recheck(_sweeps(("check5.verify_claims", "unset", "true")), checks)
    ref, off, on = _pooled(rep)
    assert (ref.rejected, off.rejected, on.rejected, on.verdict_changes) == (0, 0, 1, 1)


def test_checks_see_the_setting_config_not_the_real_file():
    checks, seen = stand_in_checks()
    _recheck(_sweeps(("check2.persistence_unit", *UNITS)), checks)
    assert seen and all(p != CONFIG_PATH and p.name.startswith("verifier.") for p in seen)
    assert len({str(p) for p in seen}) == 3     # reference + 2 settings


def test_a_check_without_a_rerun_hook_is_refused():
    checks, _ = stand_in_checks()
    del checks["check3"]
    with pytest.raises(TuningError, match="no re-run hook"):
        _recheck(_sweeps(("check2.persistence_unit", *UNITS)), checks)


# ---------------------------------------------------------------- inputs and guards


def test_non_submitted_and_later_attempts_are_skipped_and_counted():
    runs = RUNS + [_run("c1", "r5", "svc-a", model_key="mk-y", status="invalid_submission"),
                   _run("c2", "r6", "svc-a", attempt=2), _run("c3", "r7", "svc-b", repeat=2)]
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS)), runs=runs)
    assert rep.records == 4 and {r.group["model_key"] for r in rep.results} == {"mk-x", "(all models)"}
    assert rep.meta["skipped_runs"] == {"not attempt 1": 1, "repeat not in [1]": 1, "status invalid_submission": 1}


def test_a_reserved_case_in_the_list_is_refused_with_a_count_only():
    with pytest.raises(TuningError, match="1 case\\(s\\) are in the reserved") as e:
        _recheck(_sweeps(("check2.persistence_unit", *UNITS)), reserved_loader=lambda: frozenset({"c3"}))
    assert "c3" not in str(e.value)


def test_pilot_cases_stay_locked_without_the_g1a_result():
    def locked():
        raise TuningError("g1a_result not set")
    with pytest.raises(TuningError, match="G1a pilot cases; refusing"):
        _recheck(_sweeps(("check2.persistence_unit", *UNITS)), pilot_loader=lambda: frozenset({"c2"}),
                 g1a_loader=locked)


def test_a_non_dev_case_is_refused():
    with pytest.raises(Exception, match="(?i)dev"):
        _recheck(_sweeps(("check2.persistence_unit", *UNITS)), case_ids=CASES + ["t9"])


def test_runs_outside_the_case_list_are_refused():
    with pytest.raises(TuningError, match="outside the case list"):
        _recheck(_sweeps(("check2.persistence_unit", *UNITS)), case_ids=["c1", "c2", "c3"])


# ---------------------------------------------------------------- regression guard


def _stored(case, run, statuses):
    checks = [{"check_id": c, "status": s, "reason": "stored", "evidence_ids_used": [], "missing_evidence": []}
              for c, s in statuses.items()]
    return Record(f"{case}.{run}.a1.opspilot.json", {
        "schema_version": "1.1.0", "case_id": case, "arm": "opspilot", "variant": None,
        "diagnosis": {"run_id": run, "attempt": 1, "model_id": "model-mk-x", "previous_run_id": None},
        "verdict": "accept", "score": 3, "checks": checks, "missing_evidence": [],
        "router": {"action": "final", "feedback": None},
        "versions": {"verifier_version": "0.1.0", "verifier_config_sha256": "a" * 64,
                     "store_schema_version": "1.3.0", "diagnosis_schema_version": "1.0.0"},
        "produced_at": "2026-11-20T00:00:00+00:00"})


ALL_PASS = {"check1": "pass", "check2": "pass", "check3": "pass"}


def test_regression_guard_passes_when_the_reference_reproduces_the_stored_statuses():
    ref = [_stored(c, f"r{i}", ALL_PASS) for i, c in enumerate(CASES, 1)]
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS)), reference_records=ref)
    assert rep.meta["regression_guard"] == {"compared": 4, "mismatched": 0}


def test_regression_guard_stops_the_run_on_a_mismatch():
    ref = [_stored("c1", "r1", {**ALL_PASS, "check2": "fail"})]
    with pytest.raises(TuningError, match="regression guard.*1 of 1"):
        _recheck(_sweeps(("check2.persistence_unit", *UNITS)), reference_records=ref)


def test_regression_guard_refuses_a_reference_outside_the_case_list():
    ref = [_stored("c1", "r1", ALL_PASS)]
    with pytest.raises(TuningError, match="outside the case list"):
        _recheck(_sweeps(("check2.persistence_unit", *UNITS)), runs=RUNS[1:], case_ids=["c2", "c3", "c4"],
                 reference_records=ref)


# ---------------------------------------------------------------- case list file


def test_load_case_list(tmp_path):
    f = tmp_path / "cases.txt"
    f.write_text("# fixed 2026-11-27\nc1\n\nc2  # a comment\n")
    ids, sha = load_case_list(f)
    assert ids == ["c1", "c2"] and sha == hashlib.sha256(f.read_bytes()).hexdigest()


@pytest.mark.parametrize("body, msg", [("c1\nc1\n", "twice"), ("c1,c2\n", "not a case ID"), ("# none\n", "no case IDs")])
def test_bad_case_lists_are_refused(tmp_path, body, msg):
    f = tmp_path / "cases.txt"
    f.write_text(body)
    with pytest.raises(TuningError, match=msg):
        load_case_list(f)


# ---------------------------------------------------------------- CLI arguments


def _cli():
    import importlib.util
    spec = importlib.util.spec_from_file_location("tune_provisional", PROJECT_ROOT / "scripts" / "tune_provisional.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_recheck_needs_cases():
    with pytest.raises(SystemExit) as e:
        _cli().main(["--recheck", "--runs", "x", "--sweep", "check2.persistence_unit", "unset"])
    assert e.value.code == 2


def test_cli_router_mode_refuses_cases():
    with pytest.raises(SystemExit) as e:
        _cli().main(["--records", "x", "--cases", "y", "--runs", "x", "--sweep", "router.on_fail", '"reject"'])
    assert e.value.code == 2


def test_cli_refuses_a_reserved_case_list_before_opening_runs(tmp_path, monkeypatch):
    from opspilot.verifier import tuning
    f = tmp_path / "cases.txt"
    f.write_text("c1\nc2\n")
    monkeypatch.setattr(tuning, "default_reserved_loader", lambda: frozenset({"c2"}))
    cli = _cli()
    monkeypatch.setattr(cli, "default_reserved_loader", lambda: frozenset({"c2"}))
    opened = []
    monkeypatch.setattr(cli, "load_agent_runs", lambda *a, **k: opened.append(a) or ([], []))
    assert cli.main(["--recheck", "--cases", str(f), "--runs", str(tmp_path),
                     "--sweep", "check2.persistence_unit", "unset"]) == 2
    assert not opened


# ---------------------------------------------------------------- the real check loaders read the temp configs


@pytest.mark.parametrize("unit", [UNSET, "distinct_samples"])
def test_real_check_loaders_read_a_swept_temp_config(tmp_path, unit):
    from opspilot.verifier.check2 import load_check2_config
    from opspilot.verifier.check3 import load_check3_config
    from opspilot.verifier.check5 import load_check5_config

    overrides = {(s, "persistence_unit"): unit for s in ("check2", "check3", "check5")}
    overrides[("check5", "verify_claims")] = False
    cfg = tmp_path / "verifier.toml"
    cfg.write_text(config_with(BASE_TEXT, overrides), encoding="utf-8")
    want = "points" if unit is UNSET else unit
    c2, c3, c5 = load_check2_config(cfg), load_check3_config(cfg), load_check5_config(cfg)
    assert c5.verify_claims is False and c5.onset.persistence_unit == want
    assert c2.onset.persistence_unit == want and c3.persistence_unit == want   # check 3 holds its resolved unit


# ---------------------------------------------------------------- samples_or_duration and its T in the grid


def test_t_is_sweepable_for_checks_2_3_5_only():
    for sec in ("check2", "check3", "check5"):
        s = parse_sweep(f"{sec}.persistence_duration_s", ["unset", "5", "10.5"], D5, TREE, recheck=True)
        assert s.values == (UNSET, 5, 10.5)
    for sec in ("check4", "check7"):
        with pytest.raises(TuningError, match="not sweepable in the re-check mode"):
            parse_sweep(f"{sec}.persistence_duration_s", ["5"], D5, TREE, recheck=True)
    with pytest.raises(TuningError, match="needs the re-check mode"):
        parse_sweep("check2.persistence_duration_s", ["5"], D5, TREE)


def test_persistence_mix_ok():
    from opspilot.verifier.tuning import persistence_mix_ok
    U, T = ("check2", "persistence_unit"), ("check2", "persistence_duration_s")
    assert persistence_mix_ok({U: UNSET, T: UNSET}, TREE)
    assert persistence_mix_ok({U: "distinct_samples"}, TREE)
    assert persistence_mix_ok({U: "samples_or_duration", T: 5}, TREE)
    assert not persistence_mix_ok({U: "samples_or_duration", T: UNSET}, TREE)
    assert not persistence_mix_ok({U: "samples_or_duration"}, TREE)        # T absent in the config
    assert not persistence_mix_ok({U: "points", T: 5}, TREE)
    assert not persistence_mix_ok({T: 5}, TREE)                            # unit absent in the config


def test_unit_and_t_mixes_the_detector_refuses_are_skipped_and_counted():
    seen = []

    def c2(case, run, cfg_path, ctx):
        sec = tomllib.loads(Path(cfg_path).read_text(encoding="utf-8"))["check2"]
        seen.append((sec.get("persistence_unit"), sec.get("persistence_duration_s")))
        return _res("check2", "pass")

    checks, _ = stand_in_checks()
    checks["check2"] = c2
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS, '"samples_or_duration"'),
                           ("check2.persistence_duration_s", "unset", "5", "10")), checks)
    assert rep.meta["combinations_skipped_unit_t_mix"] == 5
    assert [r.setting for r in _pooled(rep)][1:] == [
        {"check2.persistence_unit": UNSET_LABEL, "check2.persistence_duration_s": UNSET_LABEL},
        {"check2.persistence_unit": "distinct_samples", "check2.persistence_duration_s": UNSET_LABEL},
        {"check2.persistence_unit": "samples_or_duration", "check2.persistence_duration_s": 5},
        {"check2.persistence_unit": "samples_or_duration", "check2.persistence_duration_s": 10}]
    assert set(seen) == {(None, None), ("distinct_samples", None), ("samples_or_duration", 5),
                         ("samples_or_duration", 10)}


def test_real_check_loaders_read_samples_or_duration_from_a_temp_config(tmp_path):
    from opspilot.verifier.check2 import load_check2_config
    from opspilot.verifier.check3 import load_check3_config
    from opspilot.verifier.check5 import load_check5_config

    overrides = {}
    for s in ("check2", "check3", "check5"):
        overrides[(s, "persistence_unit")] = "samples_or_duration"
        overrides[(s, "persistence_duration_s")] = 20
    cfg = tmp_path / "verifier.toml"
    cfg.write_text(config_with(BASE_TEXT, overrides), encoding="utf-8")
    c2, c3, c5 = load_check2_config(cfg), load_check3_config(cfg), load_check5_config(cfg)
    assert (c2.onset.persistence_unit, c2.onset.persistence_duration_s) == ("samples_or_duration", 20.0)
    assert (c3.persistence_unit, c3.persistence_duration_s) == ("samples_or_duration", 20.0)
    assert (c5.onset.persistence_unit, c5.onset.persistence_duration_s) == ("samples_or_duration", 20.0)


# ---------------------------------------------------------------- one shared T for checks 2, 3, 5 (2026-11-26)

SOD = '"samples_or_duration"'
UNITS3 = (*UNITS, SOD)


def test_shared_t_parses_to_its_three_checks():
    s = parse_sweep("shared.persistence_duration_s", ["unset", "30", "60"], D5, TREE, recheck=True)
    assert (s.name, s.values, s.targets) == ("shared.persistence_duration_s", (UNSET, 30, 60),
                                             ("check2", "check3", "check5"))
    with pytest.raises(TuningError, match="needs the re-check mode"):
        parse_sweep("shared.persistence_duration_s", ["30"], D5, TREE)


def test_shared_t_and_a_per_check_t_cannot_be_swept_together():
    sw = _sweeps(("check2.persistence_unit", SOD), ("check2.persistence_duration_s", "30"),
                 ("shared.persistence_duration_s", "60"))
    with pytest.raises(TuningError, match="can't be swept together"):
        _recheck(sw)


def test_shared_t_goes_only_to_the_checks_on_samples_or_duration():
    seen = {}

    def spy(cid):
        def f(case, run, cfg_path, ctx):
            sec = tomllib.loads(Path(cfg_path).read_text(encoding="utf-8"))[cid]
            seen.setdefault(cfg_path.name, {})[cid] = (sec.get("persistence_unit"), sec.get("persistence_duration_s"))
            return _res(cid, "pass")
        return f

    checks, _ = stand_in_checks()
    for cid in ("check2", "check3", "check5"):
        checks[cid] = spy(cid)
    rep = _recheck(_sweeps(("check2.persistence_unit", *UNITS3), ("check3.persistence_unit", *UNITS3),
                           ("check5.persistence_unit", *UNITS3), ("shared.persistence_duration_s", "unset", "30", "60")),
                   checks)
    # 27 unit mixes x 3 T: 8 mixes with no samples_or_duration run with T unset only; 19 run with 30 and 60
    assert len(_pooled(rep)) == 1 + 8 + 19 * 2 and rep.meta["combinations_skipped_unit_t_mix"] == 81 - 46
    labels = [r.setting for r in _pooled(rep)[1:]]
    assert all(set(x) == {"check2.persistence_unit", "check3.persistence_unit", "check5.persistence_unit",
                          "shared.persistence_duration_s"} for x in labels)
    for cfg in seen.values():
        for unit, t in cfg.values():
            assert (unit == "samples_or_duration") == (t is not None)
    mixed = {"check2": ("samples_or_duration", 30), "check3": ("distinct_samples", None), "check5": (None, None)}
    assert mixed in seen.values()
