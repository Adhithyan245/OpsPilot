"""Tuning harness prototype (task 2.9). Fixtures only: HAND-WRITTEN verdict records, agent runs and
labels for made-up dev case IDs (c1-c4), with the dev split patched as in Sonika's eval tests. These
are test inputs, not project data, and no number here is a tuned or chosen value."""
from __future__ import annotations

import hashlib
import json
import tomllib

import pytest

from opspilot.eval import io
from opspilot.eval.errors import SealedAccessError
from opspilot.eval.io import Label, Record
from opspilot.verifier import tuning
from opspilot.verifier.record import CONFIG_PATH, PROJECT_ROOT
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


def _tune(sweeps, **kw):
    kw.setdefault("reserved_loader", NONE_RESERVED)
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


def test_reserved_case_is_refused():
    s = parse_sweep("router.on_abstain_missing", ['"accept"'], D5, TREE)
    with pytest.raises(TuningError, match="reserved"):
        _tune([s], reserved_loader=lambda: frozenset({"c3"}))


def test_reserved_helper_failure_stops_the_run():
    from opspilot.eval.errors import ReservedFileError

    def missing():
        raise ReservedFileError("splits/reserved_remeasure.json does not exist")

    s = parse_sweep("router.on_abstain_missing", ['"accept"'], D5, TREE)
    with pytest.raises(TuningError, match="load_reserved_case_ids\\(\\) failed"):
        _tune([s], reserved_loader=missing)


def test_the_real_reserved_helper_fails_closed_today():
    # With no reserved file and no [reserved] sha in configs/eval.toml, the default loader refuses.
    with pytest.raises(TuningError, match="load_reserved_case_ids"):
        guard_cases(["c1"], tuning.default_reserved_loader)


def test_non_dev_case_is_refused_before_the_reserved_check():
    called = []
    with pytest.raises(SealedAccessError):
        guard_cases(["c1", "re2-tt-001"], lambda: called.append(1) or frozenset())
    assert called == []


def test_records_without_an_agent_run_are_refused():
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    with pytest.raises(TuningError, match="have no agent run.*sweep folder"):
        tune(VERDICTS, RUNS[:3], LABELS, VALID, [s], reserved_loader=NONE_RESERVED)


def test_only_attempt_1_opspilot_records_count():
    extra = [_verdict("c1", "r9", "reject", [_chk("check1", "fail")], attempt=2),
             _verdict("c2", "r8", "accept", [_chk("baro_agreement", "pass")], arm="baro_filter"),
             RUNS[0]]   # a run record in the records input is left out, not read as a verdict
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    rep = tune(VERDICTS + extra, RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED)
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
    rep = tune(odd, RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED)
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
    rep = tune(verdicts, runs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED)
    assert rep.repeats == [1] and rep.records == 4
    assert [(r.group, r.n) for r in rep.results] == [({"model_key": "mk-x"}, 2)] * 2 + [({"model_key": "mk-y"}, 2)] * 2
    x_acc, y_acc = rep.results[1], rep.results[3]
    assert (x_acc.accepted, x_acc.accepted_precision) == (2, 1.0)     # c1, c2: both correct
    assert (y_acc.accepted, y_acc.accepted_precision) == (1, 0.0)     # c4 accepted, wrong; c3 rejected
    assert any("other repeats left out" in n for n in rep.notes)

    every = tune(verdicts, runs, LABELS, VALID, [s], repeats=None, reserved_loader=NONE_RESERVED)
    assert every.repeats is None and every.records == 5
    assert [r.group for r in every.results[::2]] == [{"model_key": "mk-x", "repeat": 1},
                                                     {"model_key": "mk-x", "repeat": 2},
                                                     {"model_key": "mk-y", "repeat": 1}]


def test_a_verdict_whose_run_has_another_model_is_refused():
    runs = [_run("c1", "r1", "svc-a", model_id="model-other"), *RUNS[1:]]
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    with pytest.raises(TuningError, match="differs in case_id, attempt or model_id"):
        tune(VERDICTS, runs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED)


# ---------------------------------------------------------------- malformed records (point 3)


@pytest.mark.parametrize("drop", ["case_id", "diagnosis", "checks", "versions"])
def test_a_malformed_verdict_record_is_a_tuning_error(drop):
    bad = Record("bad.json", {k: v for k, v in VERDICTS[0].data.items() if k != drop})
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    with pytest.raises(TuningError, match="bad.json: not a valid verdict record"):
        tune([bad, *VERDICTS[1:]], RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED)
    with pytest.raises(TuningError, match="bad.json"):
        tuning.tuned_case_ids([bad])


# ---------------------------------------------------------------- config hashes (point 4)


def test_distinct_config_hashes_are_reported():
    mixed = VERDICTS[:3] + [_verdict("c4", "r4", "not_sure", VERDICTS[3].data["checks"], config_hash=HASH_B)]
    s = parse_sweep("router.on_fail", ['"reject"'], D5, TREE)
    rep = tune(mixed, RUNS, LABELS, VALID, [s], reserved_loader=NONE_RESERVED)
    assert rep.config_hashes == {HASH_A: 3, HASH_B: 1}
    assert rep.to_dict()["config_hashes"] == {HASH_A: 3, HASH_B: 1}
    assert any("2 distinct verifier_config_sha256" in n for n in rep.notes)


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
    rep = tune(VERDICTS, recs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED)
    assert rep.records == 4 and rep.results[0].group == {"model_key": "mk-x"}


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
    assert tune(VERDICTS, recs, LABELS, VALID, [s], reserved_loader=NONE_RESERVED).records == 4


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
    rec, labels = tmp_path / "rec", tmp_path / "labels.csv"
    for r in verdicts:
        _write(rec / r.source, r.data)
    labels.write_text("case_id,dataset,system,root_cause_service,fault_type\n"
                      + "".join(f"{c},RE2,TT,svc-a,cpu\n" for c in sorted(DEV)))
    return rec, _sweep_folder(tmp_path), labels


def test_cli_refuses_while_the_reserved_list_is_missing(tmp_path, capsys):
    mod = _cli()
    rec, sweep, labels = _cli_inputs(tmp_path)
    rc = mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                   "--sweep", "router.on_abstain_missing", '"accept"', "--out", str(tmp_path / "r.json")])
    assert rc == 2 and "load_reserved_case_ids" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


def test_cli_exits_2_on_a_malformed_verdict_record(tmp_path, capsys):
    mod = _cli()
    bad = Record("bad.json", {k: v for k, v in VERDICTS[0].data.items() if k != "case_id"})
    rec, sweep, labels = _cli_inputs(tmp_path, [bad, *VERDICTS[1:]])
    rc = mod.main(["--records", str(rec), "--runs", str(sweep), "--labels", str(labels),
                   "--sweep", "router.on_fail", '"reject"', "--out", str(tmp_path / "r.json")])
    err = capsys.readouterr().err
    assert rc == 2 and "bad.json: not a valid verdict record" in err and "Traceback" not in err


def test_cli_end_to_end_on_the_sweep_layout(tmp_path, capsys, monkeypatch):
    from opspilot.eval import services
    mod = _cli()
    monkeypatch.setattr(mod, "default_reserved_loader", NONE_RESERVED)   # the real list doesn't exist yet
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
    assert {json.dumps(r["group"]) for r in rep["results"]} == {json.dumps({"model_key": "mk-x"})}
    assert "model_key=mk-x" in printed and "verifier_config_sha256 seen: aaaaaaaaaaaa" in printed
