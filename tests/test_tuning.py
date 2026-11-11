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


def _verdict(case, run, verdict, checks, arm="opspilot", attempt=1):
    return Record(f"{case}.{run}.verdict.json", {"case_id": case, "arm": arm, "verdict": verdict, "checks": checks,
                                                  "diagnosis": {"run_id": run, "attempt": attempt}})


def _run(case, run, service):
    return Record(f"{case}.{run}.run.json", {
        "record_type": "agent_run", "run_id": run, "case_id": case, "status": "submitted",
        "diagnosis": {"root_cause": {"service": service, "fault_type": "cpu"},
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
    with pytest.raises(TuningError, match="no submitted agent run"):
        tune(VERDICTS, RUNS[:3], LABELS, VALID, [s], reserved_loader=NONE_RESERVED)


def test_only_attempt_1_opspilot_records_count():
    extra = [_verdict("c1", "r9", "reject", [_chk("check1", "fail")], attempt=2),
             _verdict("c2", "r8", "accept", [_chk("baro_agreement", "pass")], arm="baro_filter")]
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


# ---------------------------------------------------------------- CLI


def test_cli_refuses_while_the_reserved_list_is_missing(tmp_path, capsys):
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location("tune_provisional", PROJECT_ROOT / "scripts" / "tune_provisional.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    rec, runs, labels = tmp_path / "rec", tmp_path / "runs", tmp_path / "labels.csv"
    rec.mkdir(), runs.mkdir()
    for r in VERDICTS:
        (rec / r.source).write_text(json.dumps(r.data))
    for r in RUNS:
        (runs / r.source).write_text(json.dumps(r.data))
    labels.write_text("case_id,dataset,system,root_cause_service,fault_type\n"
                      + "".join(f"{c},RE2,TT,svc-a,cpu\n" for c in sorted(DEV)))
    rc = mod.main(["--records", str(rec), "--runs", str(runs), "--labels", str(labels),
                   "--sweep", "router.on_abstain_missing", '"accept"', "--out", str(tmp_path / "r.json")])
    assert rc == 2 and "load_reserved_case_ids" in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()
