"""Check 5 and the fault signature library (task 2.2). Pure-function tests use tiny HAND-WRITTEN
series (not stand-ins for RCAEval data). The store-backed tests run on dev case re2-tt-004 with the
hand-made diagnosis fixtures and skip unless it is ingested. Their outcomes are observations
recorded in docs/verifier/CHECK5.md, not expected outputs, so they assert invariants only."""
from __future__ import annotations

import dataclasses
import json
import shutil
import tomllib
from pathlib import Path

import pytest

from opspilot.verifier.check5 import (
    REFUTED,
    Check5ConfigError,
    check5,
    load_check5_config,
    run_check5,
)
from opspilot.verifier.onset import SignalData, detect_onset, on_side
from opspilot.verifier.record import CONFIG_PATH, PROJECT_ROOT, config_hash
from tests.test_checks_2_3 import needs_store
from tests.test_onset import CFG, WIN, b, pts

LIB = PROJECT_ROOT / "configs" / "fault_signatures.toml"
FIX = Path(__file__).parent / "fixtures" / "verifier"
CASE = "re2-tt-004"
C5 = load_check5_config()


def _diag(rc="svc-a", ft="cpu") -> dict:
    return {"case_id": "x-001", "root_cause": {"service": rc, "fault_type": ft, "confidence": 0.5}, "claims": []}


def _k(signal: str, values, start=10) -> SignalData:
    """Normal points (the baseline median, 10) from 0 to start - 1, then `values`, so the onset
    isn't cut off by the window start (checks 2, 3 and 5 share the cut-off rule)."""
    return SignalData(b(signal=signal), tuple(pts([10] * start) + pts(values, start=start)))


# ---------------------------------------------------------------- library and config


def test_committed_library():
    # RE3 f1-f5 have no entry (#37, 2026-11-27, D5 amendment)
    assert sorted(C5.signatures) == ["cpu", "delay", "disk", "loss", "mem", "socket"]
    want = {"cpu": "cpu", "mem": "mem", "disk": "diskio", "socket": "socket", "delay": "latency-90", "loss": "error"}
    assert {ft: s.metrics for ft, s in C5.signatures.items()} == {ft: ((m, "up"),) for ft, m in want.items()}
    assert "unknown" not in C5.signatures
    assert C5.library_sha256 == config_hash(LIB) and C5.baseline_signal_type == "simple_metric"
    # every entry is a hypothesis, and no entry cites a code file (Adhi's PR #17 review, point 2)
    assert {s.source for s in C5.signatures.values()} == {"hypothesis"}
    assert not any(".py" in s.reason for s in C5.signatures.values())
    assert ".py" not in "".join(l for l in LIB.read_text().splitlines(True) if not l.startswith("#"))


def _copy(tmp_path: Path, lib_edit=None, cfg_edit=None):
    """A copy of verifier.toml + library under tmp_path (library path made absolute)."""
    lib = tmp_path / "fault_signatures.toml"
    shutil.copy(LIB, lib)
    if lib_edit:
        lib.write_text(lib_edit(lib.read_text()))
    cfg = tmp_path / "verifier.toml"
    # A TOML literal string with a POSIX path: a Windows path in a basic string would make "\U..."
    # an invalid escape (Adhi's PR #17 review, point 1).
    text = CONFIG_PATH.read_text().replace('library = "configs/fault_signatures.toml"',
                                           f"library = '{lib.as_posix()}'")
    text = text.replace(C5.library_sha256, config_hash(lib))
    cfg.write_text(cfg_edit(text) if cfg_edit else text)
    return cfg


def test_library_copy_loads(tmp_path):
    assert load_check5_config(_copy(tmp_path)).signatures == C5.signatures


@pytest.mark.parametrize("lib_edit, fragment", [
    (lambda t: t.replace("[signatures.cpu]", "[signatures.unknown]"), "not a fault type with a signature"),
    (lambda t: t.replace('signal = "cpu"', 'signal = "container-cpu-usage-seconds-total"'), "not a simple_metrics name"),
    (lambda t: t.replace('{ signal = "cpu", direction = "up" }', '{ signal = "cpu", direction = "sideways" }'), "direction"),
    (lambda t: t.replace('metrics = [{ signal = "cpu", direction = "up" }]',
                         'metrics = [{ signal = "cpu", direction = "up" }, { signal = "mem", direction = "up" }, '
                         '{ signal = "socket", direction = "up" }]'), "1 to 2 metrics"),
    (lambda t: t.replace('table = "simple_metrics"', 'table = "metrics"'), "table must be"),
    (lambda t: t.replace('\nsource = "hypothesis"', '\nsource = "rcaeval_paper"', 1), "source must be one of"),
    (lambda t: t.replace('\nsource = "hypothesis"\n', '\n', 1), "must have exactly"),
])
def test_bad_library_refused(tmp_path, lib_edit, fragment):
    with pytest.raises(Check5ConfigError, match=fragment):
        load_check5_config(_copy(tmp_path, lib_edit=lib_edit))


def test_library_hash_pin_is_enforced(tmp_path):
    cfg = _copy(tmp_path)
    lib = tmp_path / "fault_signatures.toml"
    lib.write_text(lib.read_text().replace('signal = "cpu"', 'signal = "workload"'))  # edited, pin not updated
    with pytest.raises(Check5ConfigError, match="update both together"):
        load_check5_config(cfg)


def test_bad_check5_section_refused(tmp_path):
    with pytest.raises(Check5ConfigError, match="no_signature"):
        load_check5_config(_copy(tmp_path, cfg_edit=lambda t: t.replace('no_signature = "not_applicable"',
                                                                         'no_signature = "pass"')))


# ---------------------------------------------------------------- detector direction


def test_direction():
    base = b(median=10.0)
    assert on_side(11, base, "up") and not on_side(9, base, "up")
    assert on_side(9, base, "down") and on_side(9, base, None)
    up = pts([50] * 5)
    assert detect_onset(up, base, WIN, CFG, "up") is not None
    assert detect_onset(up, base, WIN, CFG, "down") is None
    assert detect_onset(pts([-50] * 5), base, WIN, CFG, "down") is not None
    with pytest.raises(ValueError):
        on_side(1, base, "sideways")


def test_direction_and_cut_off_together():
    """Check 5's direction and the shared cut-off rule apply at once."""
    from opspilot.verifier.onset import scan_signals
    base = b(median=10.0, signal="cpu")
    # up from the window's first point: an onset in the right direction, but cut off
    o = detect_onset(pts([50] * 5), base, WIN, CFG, "up")
    assert o is not None and o.cut_off
    # down from the first point, then up later: the down run doesn't count for "up", so the up
    # onset at 6 is a real one, not cut off
    o = detect_onset(pts([-50] * 6 + [50] * 5), base, WIN, CFG, "up")
    assert o is not None and not o.cut_off and o.ts == WIN.start + (pts([0] * 7)[6].ts - WIN.start)
    # and in a scan, the cut-off one is missing evidence, not an onset
    s = scan_signals("svc-a", {"cpu": SignalData(base, tuple(pts([50] * 5)))}, WIN, CFG, {"cpu": "up"})
    assert s.onsets == [] and s.cut_off == ["cpu"] and "cut off at window start" in s.missing[0]


def test_load_signal_simple_metrics_orders_ties_by_seq():
    duckdb = pytest.importorskip("duckdb")
    from datetime import timedelta

    from opspilot.verifier.onset import load_signal
    con = duckdb.connect()
    con.execute("CREATE TABLE baselines (case_id VARCHAR, entity VARCHAR, signal_type VARCHAR, signal VARCHAR, "
                "evidence_id VARCHAR, median DOUBLE, mad DOUBLE, p05 DOUBLE, p95 DOUBLE)")
    con.execute("CREATE TABLE simple_metrics (case_id VARCHAR, entity VARCHAR, metric VARCHAR, "
                "evidence_id VARCHAR, ts TIMESTAMPTZ, seq BIGINT, value DOUBLE)")
    con.execute("INSERT INTO baselines VALUES ('x-001', 'svc', 'simple_metric', 'cpu', 'x-001/B/1', 10, 1, 8, 12)")
    t = WIN.start + timedelta(seconds=5)
    for eid, seq in (("x-001/K/9", 9), ("x-001/K/3", 3), ("x-001/K/5", 5)):
        con.execute("INSERT INTO simple_metrics VALUES ('x-001', 'svc', 'cpu', ?, ?, ?, 1.0)", [eid, t, seq])
    got = load_signal(con, "x-001", "svc", "cpu", WIN, "simple_metric", table="simple_metrics")
    assert [p.evidence_id for p in got.points] == ["x-001/K/3", "x-001/K/5", "x-001/K/9"]


# ---------------------------------------------------------------- check 5 (pure)


def test_check5_pass():
    r = check5(_diag(ft="cpu"), {"cpu": _k("cpu", [50] * 5)}, WIN, C5)
    assert r.status == "pass" and r.missing_evidence == [] and r.evidence_ids_used[0] == "x-001/B/1"


def test_check5_wrong_direction_fails():
    r = check5(_diag(ft="cpu"), {"cpu": _k("cpu", [-50] * 5)}, WIN, C5)  # cpu falls: not the signature
    assert r.status == "fail"


def test_check5_quiet_fails():
    assert check5(_diag(ft="mem"), {"mem": _k("mem", [10] * 8)}, WIN, C5).status == "fail"


C5_ABSTAIN = dataclasses.replace(C5, no_signature="abstain")   # the frozen pilot's setting (D12)


@pytest.mark.parametrize("ft", ["unknown", "not-in-library"])
def test_check5_no_signature_is_not_applicable(ft):
    # #37, 2026-11-27 (D5 row): a fault type with no library entry is an abstain with NO missing evidence
    r = check5(_diag(ft=ft), {}, WIN, C5)
    assert r.status == "abstain" and r.missing_evidence == [] and r.reason.startswith("not applicable")


@pytest.mark.parametrize("ft", ["unknown", "not-in-library"])
def test_check5_no_signature_abstain_setting_keeps_missing_evidence(ft):
    # the frozen pilot config (no_signature = "abstain") keeps the old behaviour
    r = check5(_diag(ft=ft), {}, WIN, C5_ABSTAIN)
    assert r.status == "abstain" and r.missing_evidence == [f"fault signature for {ft}"]


def test_committed_no_signature_settings():
    assert C5.no_signature == "not_applicable"
    assert load_check5_config(PROJECT_ROOT / "configs" / "verifier_full_system.toml").no_signature == "not_applicable"
    # the frozen pilot (D12) still pins the pre-#37 library hash 3f720a5e..., so its [check5] section no longer loads;
    # the pilot never runs check 5 (checks 1-3 and baro_agreement only)
    with pytest.raises(Check5ConfigError, match="library_sha256 is 3f720a5e"):
        load_check5_config(PROJECT_ROOT / "configs" / "verifier_pilot.toml")


def test_no_signature_values_other_than_the_two_are_refused(tmp_path):
    for ok in ("abstain", "not_applicable", "bad"):
        (tmp_path / ok).mkdir()
    for ok in ("abstain", "not_applicable"):
        cfg = _copy(tmp_path / ok, cfg_edit=lambda t, ok=ok: t.replace('no_signature = "not_applicable"',
                                                                       f'no_signature = "{ok}"'))
        assert load_check5_config(cfg).no_signature == ok
    with pytest.raises(Check5ConfigError, match=r"no_signature must be one of \['abstain', 'not_applicable'\]"):
        load_check5_config(_copy(tmp_path / "bad", cfg_edit=lambda t: t.replace(
            'no_signature = "not_applicable"', 'no_signature = "neutral"')))


def test_no_signature_not_applicable_is_ignored_by_the_router():
    from opspilot.router import decide_verdict, load_router_config
    from opspilot.verifier.record import CheckResult, applicable_count
    rc = load_router_config()
    na = check5(_diag(ft="unknown"), {}, WIN, C5)
    p = CheckResult(check_id="check1", status="pass", reason="r", evidence_ids_used=[], missing_evidence=[])
    f = p.model_copy(update={"status": "fail"})
    assert decide_verdict([p, p, p, na], rc) == decide_verdict([p, p, p], rc) == "accept"
    assert decide_verdict([p, f, p, na], rc) == "reject"
    assert applicable_count([p, p, p, na]) == 3
    # with the old setting the same diagnosis can't be accepted
    assert decide_verdict([p, p, p, check5(_diag(ft="unknown"), {}, WIN, C5_ABSTAIN)], rc) == "not_sure"
    # check 5 alone, not applicable: nothing applies, so not_sure (D9 (c), accept_requires_pass)
    assert decide_verdict([na], rc) == "not_sure"


def test_existing_entries_are_unchanged_by_no_signature():
    cases = [("cpu", {"cpu": _k("cpu", [50] * 5)}), ("mem", {"mem": _k("mem", [10] * 8)}),
             ("disk", {"diskio": SignalData(None, tuple(pts([50] * 5)))}),
             ("loss", {"error": _k("error", [50] * 5)})]
    for ft, data in cases:
        assert check5(_diag(ft=ft), data, WIN, C5) == check5(_diag(ft=ft), data, WIN, C5_ABSTAIN)


def test_check5_cut_off_onset_abstains():
    r = check5(_diag(ft="cpu"), {"cpu": SignalData(b(signal="cpu"), tuple(pts([50] * 5)))}, WIN, C5)
    assert r.status == "abstain" and "svc-a cpu: cut off at window start" in r.missing_evidence[0]


def test_check5_no_k_baseline_abstains():
    r = check5(_diag(ft="disk"), {"diskio": SignalData(None, tuple(pts([50] * 5)))}, WIN, C5)
    assert r.status == "abstain" and r.missing_evidence == ["no K baseline for svc-a diskio"]


@pytest.mark.parametrize("ft", [f"f{i}" for i in range(1, 6)])
def test_check5_re3_code_level_types_are_not_applicable(ft):
    # #37, 2026-11-27 (D5 amendment): f1-f5 have no entry, so even with an error onset check 5 is not applicable
    data = {"error": _k("error", [50] * 5)}
    r = check5(_diag(ft=ft), data, WIN, C5)
    assert r.status == "abstain" and r.missing_evidence == [] and r.reason.startswith("not applicable")
    assert check5(_diag(ft=ft), data, WIN, C5_ABSTAIN).missing_evidence == [f"fault signature for {ft}"]


# ---------------------------------------------------------------- store-backed: re2-tt-004 (observations)


@needs_store
@pytest.mark.parametrize("fixture", ["correct", "wrong_service", "nonexistent_evidence"])
def test_store_backed_invariants(fixture):
    import copy

    from opspilot.tools.backend import EvidenceTools
    diag = json.loads((FIX / f"{CASE}.{fixture}.json").read_text())
    r = run_check5(CASE, diag)
    assert r.reason and all(e.startswith(f"{CASE}/") for e in r.evidence_ids_used)
    if r.status == "abstain":
        assert r.missing_evidence
    assert run_check5(CASE, copy.deepcopy(diag)) == r  # deterministic
    got = EvidenceTools(log_calls=False).get_evidence(r.evidence_ids_used)
    assert all(v is not None for v in got.values())  # every ID it used resolves


@pytest.mark.parametrize("bad", [None, "drop_root_cause"])
def test_run_check5_refuses_invalid_diagnosis(bad):
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    if bad is None:
        with pytest.raises(TypeError):
            run_check5(CASE, None)  # type: ignore[arg-type]
    else:
        del diag["root_cause"]
        with pytest.raises(ValueError, match="invalid diagnosis"):
            run_check5(CASE, diag)


def test_cli_run_without_diagnosis_exits_2(tmp_path, capsys):
    from opspilot.verifier.check5 import main
    p = tmp_path / "run.json"
    p.write_text(json.dumps({"record_type": "agent_run", "run_id": "r1", "status": "max_steps", "diagnosis": None}))
    assert main(["--case", CASE, "--diagnosis", str(p)]) == 2
    assert "no diagnosis" in capsys.readouterr().err


def test_run_check5_guards():
    from opspilot.agent.guards import SplitGuardError
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    with pytest.raises(SplitGuardError):
        run_check5("re2-tt-001", dict(diag, case_id="re2-tt-001"))
    with pytest.raises(TypeError):
        run_check5([CASE], diag)  # type: ignore[arg-type]


# ---------------------------------------------------------------- claim rule (verify_claims, 2026-11-24)


def _claim(svc="svc-a", signal="container-cpu-usage-seconds-total"):
    return {"type": "fault_signature", "service": svc, "statement": "a claim", "evidence_ids": ["x-001/M/1"],
            **({"signal": signal} if signal else {})}


def _cdiag(*claims, rc="svc-a", ft="cpu"):
    return dict(_diag(rc, ft), claims=list(claims))


SIG = {"cpu": _k("cpu", [50] * 5)}          # the cpu signature passes
ONSET = _k("m", [50] * 5)                    # an M series with a real onset
QUIET = _k("m", [10] * 8)                    # baseline and points, no onset


C5ON = dataclasses.replace(C5, verify_claims=True)   # the rule switched on (unset = off in the committed config)
KEY = ("svc-a", "container-cpu-usage-seconds-total")


def _with_check5_key(line: str):
    """cfg_edit for _copy: add one line to [check5] (its optional keys are absent in the committed config)."""
    return lambda t: t.replace("\n[check5]\n", f"\n[check5]\n{line}\n", 1)


def test_committed_config_leaves_the_claim_rule_unset_and_names_k_as_baros_input():
    """unset = off / current behaviour (Sonika's #78 review): no config hash moves."""
    assert C5.verify_claims is False and C5.onset.persistence_unit == "points"
    assert "verify_claims" not in tomllib.loads(CONFIG_PATH.read_text())["check5"]
    import opspilot.verifier.check5 as mod
    assert "BARO's input" in mod.__doc__


def test_unset_claim_rule_ignores_claims():
    assert check5(_cdiag(_claim()), SIG, WIN, C5, {KEY: QUIET}).status == "pass"


def test_refuted_claim_fails_even_when_the_signature_passes():
    r = check5(_cdiag(_claim()), SIG, WIN, C5ON, {KEY: QUIET})
    assert r.status == "fail" and r.reason.startswith(REFUTED) and "svc-a container-cpu-usage-seconds-total" in r.reason
    assert r.evidence_ids_used == ["x-001/B/1"]


def test_supported_claim_adds_its_evidence_and_keeps_pass():
    r = check5(_cdiag(_claim()), SIG, WIN, C5ON, {KEY: ONSET})
    assert r.status == "pass" and r.missing_evidence == []
    assert "x-001/M/10" in r.evidence_ids_used


def test_unjudgeable_claim_is_missing_evidence_but_does_not_change_pass():
    r = check5(_cdiag(_claim(svc="svc-b")), SIG, WIN, C5ON, {})   # no data for that claim
    assert r.status == "pass"
    assert r.missing_evidence == [("fault_signature claim on svc-b container-cpu-usage-seconds-total: "
                                   "metric baseline for svc-b container-cpu-usage-seconds-total")]


def test_cut_off_claim_is_missing_evidence_not_a_refutation():
    cut = SignalData(b(signal="m"), tuple(pts([50] * 6)))         # anomalous from the window's first point
    r = check5(_cdiag(_claim()), SIG, WIN, C5ON, {KEY: cut})
    assert r.status == "pass"
    assert len(r.missing_evidence) == 1 and "cut off at window start" in r.missing_evidence[0]


def test_refuted_claim_about_another_service_fails_too():
    """Intended (Sonika's and Adhi's #78 question): a false claim about stored evidence is wrong wherever it
    points. Check 2 limits its claims to the root cause because it tests the root cause's own anomaly."""
    other = ("svc-b", "container-cpu-usage-seconds-total")
    r = check5(_cdiag(_claim(svc="svc-b")), SIG, WIN, C5ON, {other: QUIET})
    assert r.status == "fail" and "svc-b container-cpu-usage-seconds-total" in r.reason


def test_claim_without_signal_is_not_judged():
    r = check5(_cdiag(_claim(signal=None)), SIG, WIN, C5ON, {})
    assert r.status == "pass" and r.missing_evidence == []


def test_refuted_claim_fails_without_a_library_entry():
    r = check5(_cdiag(_claim(signal="s"), ft="unknown"), {}, WIN, C5ON, {("svc-a", "s"): QUIET})
    assert r.status == "fail" and r.reason.startswith(REFUTED)


def test_no_library_entry_abstain_cites_the_claims_baselines():
    """Audit trail on every status (Sonika's and Adhi's #78 point): judged claim baselines are cited here too."""
    for cfg, missing in ((C5ON, []), (dataclasses.replace(C5ON, no_signature="abstain"), ["fault signature for unknown"])):
        r = check5(_cdiag(_claim(), ft="unknown"), {}, WIN, cfg, {KEY: ONSET})
        assert r.status == "abstain" and r.missing_evidence == missing
        assert r.evidence_ids_used[0] == "x-001/B/1" and "x-001/M/10" in r.evidence_ids_used


def test_not_applicable_keeps_unjudged_claims_out_of_missing_evidence():
    # a claim check 5 can't judge is named in the reason, so the abstain stays not applicable
    r = check5(_cdiag(_claim(), ft="unknown"), {}, WIN, C5ON, {})
    assert r.status == "abstain" and r.missing_evidence == [] and "unjudged claims:" in r.reason


def test_other_claim_types_are_not_judged():
    anomaly = dict(_claim(), type="anomaly")
    assert check5(_cdiag(anomaly), SIG, WIN, C5ON, {KEY: QUIET}).status == "pass"


def test_verify_claims_config(tmp_path):
    assert load_check5_config(_copy(tmp_path, cfg_edit=_with_check5_key("verify_claims = true"))).verify_claims is True
    with pytest.raises(Check5ConfigError, match="verify_claims"):
        load_check5_config(_copy(tmp_path, cfg_edit=_with_check5_key('verify_claims = "yes"')))
    with pytest.raises(Check5ConfigError, match="may have"):
        load_check5_config(_copy(tmp_path, cfg_edit=_with_check5_key("verify_claim = true")))   # a typo is refused


def test_run_check5_loads_claim_data_from_m_only_when_on(monkeypatch):
    """run_check5's store path: the claimed (service, signal) is read from metrics (M) with a metric baseline."""
    import opspilot.verifier.check2 as c2
    import opspilot.verifier.check5 as mod

    calls = []

    def fake_load(con, case_id, ent, sig, window, signal_type="metric", table="metrics"):
        calls.append((ent, sig, signal_type, table))
        return QUIET if table == "metrics" else _k(sig, [50] * 5)

    monkeypatch.setattr(c2, "_validate", lambda d, c: None)
    monkeypatch.setattr(c2, "_con", lambda tools: None)
    monkeypatch.setattr(mod, "load_case_times", lambda con, c: {"alert_ts": WIN.start + (WIN.end - WIN.start) / 4})
    monkeypatch.setattr(mod, "load_signal", fake_load)
    diag = dict(_cdiag(_claim()), case_id=CASE)
    r = mod.run_check5(CASE, diag, cfg=C5ON)
    assert ("svc-a", "container-cpu-usage-seconds-total", "metric", "metrics") in calls
    assert r.status == "fail" and r.reason.startswith(REFUTED)
    calls.clear()
    assert mod.run_check5(CASE, diag, cfg=C5).status == "pass"
    assert all(t == "simple_metrics" for *_, t in calls)          # off: claims are never read
