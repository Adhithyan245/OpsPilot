"""Hidden-fault test prototype (task 4.2). Pure tests use tiny HAND-WRITTEN series (not stand-ins for
RCAEval data). The store-backed tests run on dev case re2-tt-004 with the hand-made diagnosis
fixtures and skip unless it is ingested; they assert the expectation (since #37: check 5 not applicable,
and the arm verdict is the other arm checks' verdict), which is what task 4.2 tests, not a tuned outcome."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from opspilot.verifier.check5 import check5, load_check5_config
from opspilot.verifier.hidden_fault import (
    LIBRARY_PATH,
    HiddenFaultError,
    hidden_fault,
    main_arm_checks,
    remove_signatures,
    run_hidden_fault,
    write_reduced_config,
)
from opspilot.verifier.record import CONFIG_PATH, PROJECT_ROOT, CheckResult
from tests.test_check5 import _diag, _k
from tests.test_checks_2_3 import needs_store
from tests.test_onset import WIN

FIX = Path(__file__).parent / "fixtures" / "verifier"
CASE = "re2-tt-004"
LIB_TEXT = LIBRARY_PATH.read_text(encoding="utf-8")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def real_files_untouched():
    before = {p: _sha(p) for p in (CONFIG_PATH, LIBRARY_PATH)}
    yield
    assert {p: _sha(p) for p in (CONFIG_PATH, LIBRARY_PATH)} == before


# ---------------------------------------------------------------- library copy


def test_remove_signatures_drops_only_the_named_tables():
    new = tomllib.loads(remove_signatures(LIB_TEXT, ["disk", "f3"]))
    old = tomllib.loads(LIB_TEXT)
    assert set(new["signatures"]) == set(old["signatures"]) - {"disk", "f3"}
    assert all(new["signatures"][k] == old["signatures"][k] for k in new["signatures"])
    assert (new["schema"], new["table"]) == (old["schema"], old["table"])


@pytest.mark.parametrize("remove, msg", [(["unknown"], "not in the signature library"),
                                         (["disk", "nope"], "not in the signature library"),
                                         ([], "at least one")])
def test_bad_remove_lists_are_refused(remove, msg):
    with pytest.raises(HiddenFaultError, match=msg):
        remove_signatures(LIB_TEXT, remove)


def test_reduced_config_loads_and_lacks_the_entry(tmp_path):
    cfg = load_check5_config(write_reduced_config(["cpu"], tmp_path))
    assert "cpu" not in cfg.signatures and "mem" in cfg.signatures
    assert cfg.library == tmp_path / "fault_signatures.toml"
    # everything else in the config is the real one
    real = tomllib.loads(CONFIG_PATH.read_text())
    copy = tomllib.loads((tmp_path / "verifier.toml").read_text())
    assert {k: v for k, v in copy.items() if k != "check5"} == {k: v for k, v in real.items() if k != "check5"}


# ---------------------------------------------------------------- pure (hand-written data)


def test_removed_fault_type_makes_check5_not_applicable():
    # #37 (no_signature = "not_applicable"): an abstain with NO missing evidence. Alone, nothing applies -> not_sure.
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    r = hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, data, WIN, cfg))
    assert r.control.status == "pass"           # the real library: the signature shows
    assert r.reduced.status == "abstain" and r.reduced.missing_evidence == []
    assert r.verdict == "not_sure" and r.ok and r.expected == "not applicable (check 5 alone: not_sure)"


def test_a_failing_diagnosis_also_becomes_not_applicable():
    diag = _diag(ft="mem")
    data = {"mem": _k("mem", [10] * 8)}       # quiet: check 5 fails with the real library
    r = hidden_fault(diag, ["mem"], lambda cfg: check5(diag, data, WIN, cfg))
    assert r.control.status == "fail" and r.reduced.status == "abstain" and r.reduced.missing_evidence == []
    assert r.ok


def test_removing_another_type_changes_nothing():
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    r = hidden_fault(diag, ["mem", "disk"], lambda cfg: check5(diag, data, WIN, cfg))
    assert r.expected == "unchanged" and r.reduced == r.control and r.ok and r.verdict == "accept"


def test_shared_signature_removed_for_one_type_only():
    # f1-f5 share a signature; removing f2 must hide f2 only
    data = {"error": _k("error", [50] * 5)}
    r2 = hidden_fault(_diag(ft="f2"), ["f2"], lambda cfg: check5(_diag(ft="f2"), data, WIN, cfg))
    r3 = hidden_fault(_diag(ft="f3"), ["f2"], lambda cfg: check5(_diag(ft="f3"), data, WIN, cfg))
    assert r2.reduced.status == "abstain" and r2.reduced.missing_evidence == [] and r2.ok
    assert r3.reduced.status == "pass" and r3.ok


# ---------------------------------------------------------------- full main-arm routing (D15 (5))


def _cr(check_id: str, status: str, missing=()) -> CheckResult:
    return CheckResult(check_id=check_id, status=status, reason=f"{check_id} {status} (hand-made)",
                       evidence_ids_used=[], missing_evidence=list(missing))


def _others(**status) -> dict[str, CheckResult]:
    s = {"check1": "pass", "check2": "pass", "check3": "pass", **status}
    return {c: _cr(c, v) for c, v in s.items()}


def test_main_arm_is_checks_1_2_3_5():
    assert main_arm_checks() == ["check1", "check2", "check3", "check5"]


def test_arm_removed_type_falls_to_checks_1_3_accept():
    """#37: check 5 not applicable, so checks 1-3 decide. All three pass: the arm still accepts."""
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    r = hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, data, WIN, cfg), others=_others())
    assert r.arm_checks == ("check1", "check2", "check3", "check5")
    assert r.arm_verdict_control == r.arm_verdict_reduced == r.arm_verdict_without_check5 == "accept"
    assert r.expected == "not applicable + accept (the other arm checks decide)" and r.ok
    assert r.to_dict()["arm"]["verdict_reduced"] == r.to_dict()["arm"]["verdict_without_check5"] == "accept"


def test_arm_removed_type_turns_a_check5_reject_into_the_checks_1_3_verdict():
    """Check 5 failed with the real library (reject); hidden, it no longer counts, and checks 1-3 accept."""
    diag = _diag(ft="mem")
    data = {"mem": _k("mem", [10] * 8)}
    r = hidden_fault(diag, ["mem"], lambda cfg: check5(diag, data, WIN, cfg), others=_others())
    assert r.arm_verdict_control == "reject" and r.arm_verdict_reduced == "accept" and r.ok


def test_arm_removed_type_with_another_fail_is_reject():
    """Router rule 1 (any fail) decides: the other checks' verdict is reject."""
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    r = hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, data, WIN, cfg), others=_others(check2="fail"))
    assert r.verdict == "not_sure"                       # check 5 alone (the prototype's view): nothing applies
    assert r.arm_verdict_control == r.arm_verdict_reduced == "reject"
    assert r.expected == "not applicable + reject (the other arm checks decide)" and r.ok


def test_arm_removed_type_next_to_a_missing_evidence_abstain_is_not_sure():
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    others = {**_others(), "check3": _cr("check3", "abstain", ["onset of svc-a"])}   # missing evidence: rule 2
    r = hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, data, WIN, cfg), others=others)
    assert r.arm_verdict_control == r.arm_verdict_reduced == "not_sure" and r.ok


def test_arm_removed_type_next_to_a_not_applicable_abstain_is_accept():
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    others = {**_others(), "check3": _cr("check3", "abstain")}   # no missing evidence: neutral
    r = hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, data, WIN, cfg), others=others)
    assert r.arm_verdict_control == r.arm_verdict_reduced == "accept" and r.ok


def test_arm_ok_is_false_when_the_reduced_check5_is_not_not_applicable():
    """The rule really checks: a run whose reduced check 5 still carries missing evidence is not ok."""
    diag = _diag(ft="cpu")
    r = hidden_fault(diag, ["cpu"], lambda cfg: _cr("check5", "abstain", ["fault signature for cpu"]),
                     others=_others())
    assert r.expected.startswith("not applicable") and not r.ok


def _abstain_config(tmp_path) -> Path:
    """A copy of the committed verifier.toml with the old [check5] no_signature = "abstain" (the frozen pilot's
    setting): the old 4.2 rule still applies to it."""
    text = CONFIG_PATH.read_text(encoding="utf-8")
    old = 'no_signature = "not_applicable"'
    assert text.count(old) == 1
    cfg = tmp_path / "verifier.toml"
    cfg.write_text(text.replace(old, 'no_signature = "abstain"'), encoding="utf-8")
    return cfg


def test_abstain_setting_keeps_the_old_rule_not_sure_or_reject(tmp_path):
    cfg = _abstain_config(tmp_path)
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    r = hidden_fault(diag, ["cpu"], lambda c: check5(diag, data, WIN, c), others=_others(), config_path=cfg)
    assert r.reduced.missing_evidence == ["fault signature for cpu"]
    assert r.arm_verdict_control == "accept" and r.arm_verdict_reduced == "not_sure"
    assert r.expected == "abstain + not_sure" and r.ok
    r = hidden_fault(diag, ["cpu"], lambda c: check5(diag, data, WIN, c), others=_others(check2="fail"),
                     config_path=cfg)
    assert r.arm_verdict_reduced == "reject" and r.expected == "abstain + reject (another check fails)" and r.ok
    r = hidden_fault(diag, ["cpu"], lambda c: check5(diag, data, WIN, c), config_path=cfg)   # alone
    assert r.verdict == "not_sure" and r.expected == "abstain + not_sure" and r.ok


def test_arm_unrelated_removal_leaves_the_arm_verdict_unchanged():
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    r = hidden_fault(diag, ["mem"], lambda cfg: check5(diag, data, WIN, cfg), others=_others())
    assert r.expected == "unchanged" and r.ok
    assert r.arm_verdict_control == r.arm_verdict_reduced == "accept"


def test_arm_refuted_claim_is_unchanged():
    from tests.test_check5 import QUIET, _cdiag, _claim

    diag = _cdiag(_claim(), ft="cpu")
    claim_data = {("svc-a", "container-cpu-usage-seconds-total"): QUIET}
    import dataclasses

    # the claim rule is unset (off) in the committed config (#78); switch it on for both runs, as #78's test does
    r = hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, {"cpu": _k("cpu", [50] * 5)}, WIN,
                                                       dataclasses.replace(cfg, verify_claims=True), claim_data),
                     others=_others())
    assert r.expected == "unchanged (refuted claim)" and r.ok
    assert r.arm_verdict_control == r.arm_verdict_reduced == "reject"


@pytest.mark.parametrize("others", [{"check1": None}, {"check1": None, "check2": None},
                                    {"check1": None, "check2": None, "check3": None, "check4": None},
                                    {"check1": None, "check2": None, "check3": None, "check5": None}])
def test_arm_others_must_be_exactly_the_other_arm_checks(others):
    others = {c: _cr(c, "pass") for c in others}
    diag = _diag(ft="cpu")
    with pytest.raises(HiddenFaultError, match="other main-arm checks"):
        hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, {}, WIN, cfg), others=others)


def test_arm_needs_check5_in_the_arm(tmp_path):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    old = 'opspilot = ["check1", "check2", "check3", "check5"]'
    assert old in text
    cfg = tmp_path / "verifier.toml"
    cfg.write_text(text.replace(old, 'opspilot = ["check1", "check2", "check3"]'), encoding="utf-8")
    with pytest.raises(HiddenFaultError, match="no check5"):
        main_arm_checks(cfg)


@pytest.mark.parametrize("ft", ["f1", "f2", "f3", "f4", "f5"])
def test_f1_to_f5_hidden_together_as_one_group(ft):
    """The f1-f5 group (identical entries, so one condition instead of five) hidden together: every f type
    is not applicable. Hiding one alone would also hide it; check 5 reads only the claimed type's entry."""
    group = ["f1", "f2", "f3", "f4", "f5"]
    data = {"error": _k("error", [50] * 5)}
    diag = _diag(ft=ft)
    r = hidden_fault(diag, group, lambda cfg: check5(diag, data, WIN, cfg), others=_others())
    assert r.control.status == "pass" and r.reduced.status == "abstain" and r.reduced.missing_evidence == []
    assert r.arm_verdict_reduced == r.arm_verdict_without_check5 == "accept" and r.ok


def test_f1_to_f5_group_leaves_other_types_unchanged():
    diag = _diag(ft="cpu")
    data = {"cpu": _k("cpu", [50] * 5)}
    r = hidden_fault(diag, ["f1", "f2", "f3", "f4", "f5"], lambda cfg: check5(diag, data, WIN, cfg),
                     others=_others())
    assert r.expected == "unchanged" and r.ok and r.arm_verdict_reduced == "accept"


# ---------------------------------------------------------------- store-backed: re2-tt-004


@needs_store
@pytest.mark.parametrize("fixture, remove", [("correct", ["disk"]), ("wrong_service", ["cpu"]),
                                             ("nonexistent_evidence", ["disk", "cpu"])])
def test_store_backed_removed_type_is_not_applicable_and_checks_1_3_decide(fixture, remove):
    diag = json.loads((FIX / f"{CASE}.{fixture}.json").read_text())
    r = run_hidden_fault(CASE, diag, remove)
    assert r.ok, r.to_dict()
    assert r.reduced.status == "abstain" and r.reduced.missing_evidence == []
    assert r.arm_checks == ("check1", "check2", "check3", "check5")
    assert r.arm_verdict_reduced == r.arm_verdict_without_check5


@needs_store
def test_store_backed_unrelated_removal_is_unchanged():
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    r = run_hidden_fault(CASE, diag, ["cpu"])
    assert r.expected == "unchanged" and r.reduced == r.control and r.ok
    assert r.arm_verdict_reduced == r.arm_verdict_control


def test_run_hidden_fault_refuses_a_reserved_case_before_reading_data(monkeypatch):
    """D6: the reserved list is loaded first; a reserved case is refused before any check runs."""
    from opspilot.verifier import hidden_fault as hf
    from opspilot.verifier import pilot

    monkeypatch.setattr(pilot, "load_reserved", lambda *a, **k: frozenset({CASE}))
    monkeypatch.setattr(hf, "other_arm_results", lambda *a, **k: pytest.fail("case data read for a reserved case"))
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    with pytest.raises(HiddenFaultError, match="reserved re-measurement list"):
        run_hidden_fault(CASE, diag, ["disk"])


def test_run_hidden_fault_fails_closed_when_the_reserved_list_cannot_load(monkeypatch):
    from opspilot.eval.errors import ReservedFileError
    from opspilot.verifier import pilot

    def boom(*a, **k):
        raise ReservedFileError("hash differs")
    monkeypatch.setattr(pilot, "load_reserved", boom)
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    with pytest.raises(ReservedFileError):
        run_hidden_fault(CASE, diag, ["disk"])


def test_the_real_reserved_list_loads_and_does_not_hold_the_test_case():
    """The real loader runs (hash-checked) and re2-tt-004's group is never reserved (D6 (3))."""
    from opspilot.verifier.pilot import load_reserved
    reserved = load_reserved()
    assert reserved and CASE not in reserved


# ---------------------------------------------------------------- run-record path (Adhi's review on #93, point 3)

RUN = FIX / "joinable" / CASE / "agent_run.a1.json"


def _spy_checks(monkeypatch):
    """Replace checks 1, 2, 3 (both the registry and check 1's direct path) and run_check5 with spies, so the
    run-record plumbing is tested without the store. Returns the list of (check_id, run_record) calls."""
    from opspilot.verifier import check1, pilot
    from opspilot.verifier import check5 as c5mod

    calls = []

    def reg(cid):
        def f(case_id, run, cfg_path, ctx):
            calls.append((cid, run))
            return _cr(cid, "pass")
        return f

    for cid in ("check1", "check2", "check3"):
        monkeypatch.setitem(pilot.CHECKS, cid, reg(cid))

    def direct_check1(case_id, diagnosis, run_record, *, tools=None, cfg=None):
        calls.append(("check1-direct", run_record))
        return _cr("check1", "pass")
    monkeypatch.setattr(check1, "run_check1", direct_check1)

    def fake_check5(case_id, diagnosis, *, tools=None, cfg=None):
        ft = diagnosis["root_cause"]["fault_type"]
        if ft in cfg.signatures:
            return _cr("check5", "pass")
        if cfg.no_signature == "not_applicable":                      # #37: as check5() does
            return _cr("check5", "abstain")
        return _cr("check5", "abstain", [f"fault signature for {ft}"])
    monkeypatch.setattr(c5mod, "run_check5", fake_check5)
    monkeypatch.setattr(pilot, "StoreContext", lambda tools=None: SimpleNamespace(tools=None, con=None))  # no store
    return calls


def test_run_record_goes_to_check1_through_the_registry(monkeypatch):
    calls = _spy_checks(monkeypatch)
    run = json.loads(RUN.read_text())
    r = run_hidden_fault(CASE, run["diagnosis"], ["disk"], run_record=run)
    by = dict(calls)
    assert by["check1"] is run                          # check 1 reads the run's tool-call log
    assert "check1-direct" not in by
    for cid in ("check2", "check3"):                    # the others get the same record (they read its diagnosis)
        assert by[cid] is run
    assert r.ok and r.arm_verdict_control == r.arm_verdict_reduced == "accept"   # checks 1-3 pass and decide


def test_without_a_run_record_check1_gets_none(monkeypatch):
    calls = _spy_checks(monkeypatch)
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    r = run_hidden_fault(CASE, diag, ["disk"])
    by = dict(calls)
    assert by["check1-direct"] is None and "check1" not in by
    for cid in ("check2", "check3"):
        assert by[cid] == {"case_id": CASE, "diagnosis": diag}
    assert r.ok


def test_a_run_record_with_another_diagnosis_is_refused_before_any_check(monkeypatch):
    calls = _spy_checks(monkeypatch)
    run = json.loads(RUN.read_text())
    other = json.loads((FIX / f"{CASE}.correct.json").read_text())
    assert other != run["diagnosis"]
    with pytest.raises(HiddenFaultError, match="different diagnosis"):
        run_hidden_fault(CASE, other, ["disk"], run_record=run)
    assert calls == []


@needs_store
def test_cli_with_a_run_record_routes_the_full_arm():
    r = _cli("--case", CASE, "--diagnosis", str(RUN), "--remove", "disk")
    assert r.returncode in (0, 1), r.stderr
    out = json.loads(r.stdout)
    assert out["input"]["record_type"] == "agent_run"
    assert out["arm"]["checks"] == ["check1", "check2", "check3", "check5"]
    assert out["arm"]["verdict_reduced"] == out["arm"]["verdict_without_check5"]
    assert out["ok"] is True, out


def test_run_hidden_fault_is_dev_only():
    from opspilot.agent.guards import SplitGuardError
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    with pytest.raises(SplitGuardError):
        run_hidden_fault("re2-tt-001", dict(diag, case_id="re2-tt-001"), ["disk"])
    with pytest.raises(TypeError):
        run_hidden_fault([CASE], diag, ["disk"])  # type: ignore[arg-type]


# ---------------------------------------------------------------- CLI


def _cli(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts" / "hidden_fault.py"), *args],
                          check=False, capture_output=True, text=True, cwd=PROJECT_ROOT,
                          env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT / "src")})


def test_cli_refuses_unknown_type_and_run_without_diagnosis(tmp_path):
    r = _cli("--case", CASE, "--diagnosis", str(FIX / f"{CASE}.correct.json"), "--remove", "unknown")
    assert r.returncode == 2 and "not in the signature library" in r.stderr
    p = tmp_path / "run.json"
    p.write_text(json.dumps({"record_type": "agent_run", "run_id": "r1", "case_id": CASE, "status": "max_steps",
                             "diagnosis": None}))
    r = _cli("--case", CASE, "--diagnosis", str(p), "--remove", "disk")
    assert r.returncode == 2 and "no diagnosis" in r.stderr


# ---------------------------------------------------------------- Adhi's PR #25 review, point 4


def test_cli_refuses_a_record_for_another_case():
    run = FIX / "joinable" / CASE / "agent_run.a1.json"
    r = _cli("--case", "re2-tt-005", "--diagnosis", str(run), "--remove", "disk")
    assert r.returncode == 2 and "not --case 're2-tt-005'" in r.stderr
    r = _cli("--case", "re2-tt-005", "--diagnosis", str(FIX / f"{CASE}.correct.json"), "--remove", "disk")
    assert r.returncode == 2 and "not --case" in r.stderr


@pytest.mark.parametrize("status", ["max_steps", "error", "refused"])
def test_cli_refuses_a_run_that_is_not_submitted(tmp_path, status):
    doc = json.loads((FIX / "joinable" / CASE / "agent_run.a1.json").read_text())
    doc["status"] = status          # the diagnosis is still there: status alone must refuse it
    p = tmp_path / "run.json"
    p.write_text(json.dumps(doc))
    r = _cli("--case", CASE, "--diagnosis", str(p), "--remove", "disk")
    assert r.returncode == 2 and "not 'submitted'" in r.stderr


def test_cli_prints_the_run_store_schema_version():
    run = FIX / "joinable" / CASE / "agent_run.a1.json"
    want = json.loads(run.read_text())["store_schema_version"]
    r = _cli("--case", CASE, "--diagnosis", str(run), "--remove", "disk")
    assert f"store_schema_version {want!r}" in r.stderr
    if r.returncode in (0, 1):       # it ran (with or without the store): the report carries it too
        assert json.loads(r.stdout)["input"]["store_schema_version"] == want


# ---------------------------------------------------------------- Adhi's PR #25 review, point 3


def test_temp_config_edit_touches_only_check5():
    from opspilot.verifier.hidden_fault import point_check5_at
    text = CONFIG_PATH.read_text()
    pin = tomllib.loads(text)["check5"]["library_sha256"]
    # a decoy table with its own `library =` line and the same hash string
    decoy = f'\n[zz_decoy]\nlibrary = "keep-me.toml"\nnote = "{pin}"\n'
    new = tomllib.loads(point_check5_at(text + decoy, "/tmp/lib.toml", "0" * 64))
    assert new["check5"]["library"] == "/tmp/lib.toml" and new["check5"]["library_sha256"] == "0" * 64
    assert new["zz_decoy"] == {"library": "keep-me.toml", "note": pin}
    old = tomllib.loads(text + decoy)
    for k in old:
        if k != "check5":
            assert new[k] == old[k], k
    assert {k: v for k, v in new["check5"].items() if k not in ("library", "library_sha256")} == \
           {k: v for k, v in old["check5"].items() if k not in ("library", "library_sha256")}


def test_temp_config_edit_refuses_when_check5_lacks_a_key():
    from opspilot.verifier.hidden_fault import point_check5_at
    text = "\n".join(line for line in CONFIG_PATH.read_text().splitlines()
                     if not line.startswith("library_sha256")) + "\n"
    with pytest.raises(HiddenFaultError, match="no \\['library_sha256'\\] line"):
        point_check5_at(text, "/tmp/lib.toml", "0" * 64)


def test_refuted_claim_is_unchanged_when_its_type_is_removed():
    """The claim rule fails before the library is read, so removing the fault type changes nothing."""
    from tests.test_check5 import QUIET, _cdiag, _claim

    diag = _cdiag(_claim(), ft="cpu")
    claim_data = {("svc-a", "container-cpu-usage-seconds-total"): QUIET}
    import dataclasses

    # the claim rule is unset (off) in the committed config; switch it on for both runs
    r = hidden_fault(diag, ["cpu"], lambda cfg: check5(diag, {"cpu": _k("cpu", [50] * 5)}, WIN,
                                                       dataclasses.replace(cfg, verify_claims=True), claim_data))
    assert r.control.status == r.reduced.status == "fail"
    assert r.expected == "unchanged (refuted claim)" and r.ok and r.verdict == "reject"
