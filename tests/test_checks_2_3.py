"""Checks 2 and 3 (task 1.6). Pure-function tests use tiny HAND-WRITTEN series (not stand-ins for
RCAEval data). The store-backed tests run the checks on dev case re2-tt-004 with the three
hand-made diagnosis fixtures and skip unless that case is ingested. Their outcomes are
observations recorded in docs/verifier/CHECKS_2_3.md, not expected outputs, so those tests only
assert invariants; nothing is tuned on them."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from opspilot.verifier.check2 import (
    Check2ConfigError,
    check2,
    load_check2_config,
    run_check2,
)
from opspilot.verifier.check3 import (
    Check3ConfigError,
    check3,
    load_check3_config,
    run_check3,
)
from opspilot.verifier.onset import SignalData
from opspilot.verifier.record import CONFIG_PATH, CheckResult
from tests.test_onset import WIN, b, pts

FIX = Path(__file__).parent / "fixtures" / "verifier"
CASE = "re2-tt-004"


def _diag(name: str) -> dict:
    return json.loads((FIX / f"{CASE}.{name}.json").read_text())


def _hand(rc="svc-a", signals=("sig1",)) -> dict:
    """A minimal hand-written diagnosis (only the fields checks 2 and 3 read)."""
    return {"case_id": "x-001", "root_cause": {"service": rc, "fault_type": "cpu", "confidence": 0.5},
            "claims": [{"claim_id": f"c{i}", "type": "anomaly", "service": rc, "signal": s,
                        "statement": "hand-made", "evidence_ids": ["x-001/M/1"]}
                       for i, s in enumerate(signals, 1)]}


C2 = load_check2_config()
C3 = load_check3_config()
HOT = SignalData(b(signal="sig1"), tuple(pts([50] * 5, start=10)))
QUIET = SignalData(b(signal="sig1"), tuple(pts([10] * 10)))


# ---------------------------------------------------------------- config


def test_committed_configs():
    assert (C2.signals, C2.signal_type) == ("claimed", "metric")
    assert C3.symptom_signals == ("istio-latency-50", "istio-latency-90", "istio-latency-95",
                                  "istio-latency-99", "istio-error-total")
    assert C3.clock_skew_margin_s == 15 and C3.same_service == "abstain"
    assert C3.check2 == C2  # check 3 reads the same [onset] detector and root-cause signals


@pytest.mark.parametrize("old, new, err", [
    ('signals = "claimed"', 'signals = "all"', Check2ConfigError),
    ('signal_type = "metric"', 'signal_type = "simple_metrics"', Check2ConfigError),
    ("clock_skew_margin_s = 15", "clock_skew_margin_s = -1", Check3ConfigError),
    ('same_service = "abstain"', 'same_service = "pass"', Check3ConfigError),
    ('"istio-error-total"]', '"istio-error-total", "istio-error-total"]', Check3ConfigError),
])
def test_bad_check_configs_refused(tmp_path, old, new, err):
    text = CONFIG_PATH.read_text()
    assert old in text
    p = tmp_path / "v.toml"
    p.write_text(text.replace(old, new))
    with pytest.raises(err):
        (load_check2_config if err is Check2ConfigError else load_check3_config)(p)


# ---------------------------------------------------------------- check 2 (pure)


def test_check2_pass():
    r = check2(_hand(), {"sig1": HOT}, WIN, C2)
    assert r.status == "pass" and r.missing_evidence == []
    assert r.evidence_ids_used[0] == "x-001/B/1" and len(r.evidence_ids_used) == 6


def test_check2_fail_when_every_claimed_signal_is_quiet():
    r = check2(_hand(), {"sig1": QUIET}, WIN, C2)
    assert r.status == "fail" and r.evidence_ids_used == ["x-001/B/1"]


def test_check2_abstain_without_anomaly_claim():
    d = _hand()
    d["claims"][0]["type"] = "fault_signature"
    r = check2(d, {}, WIN, C2)
    assert r.status == "abstain" and r.missing_evidence == ["an anomaly claim with a signal on root-cause service svc-a"]


def test_check2_abstain_when_a_claimed_signal_has_no_data_and_others_are_quiet():
    r = check2(_hand(signals=("sig1", "sig2")), {"sig1": QUIET}, WIN, C2)
    assert r.status == "abstain" and r.missing_evidence == ["metric baseline for svc-a sig2"]


def test_check2_pass_even_if_another_claimed_signal_is_missing():
    r = check2(_hand(signals=("sig2", "sig1")), {"sig1": HOT}, WIN, C2)
    assert r.status == "pass"


def test_check2_ignores_claims_about_other_services():
    d = _hand()
    d["claims"].append({"claim_id": "c9", "type": "anomaly", "service": "svc-b", "signal": "other",
                        "statement": "x", "evidence_ids": ["x-001/M/2"]})
    assert check2(d, {"sig1": HOT}, WIN, C2).status == "pass"


# ---------------------------------------------------------------- check 3 (pure)


def _sym(start: int) -> dict[str, SignalData]:
    return {"istio-latency-99": SignalData(b(signal="istio-latency-99"), tuple(pts([50] * 5, start=start)))}


def _rc(start: int) -> dict[str, SignalData]:
    return {"sig1": SignalData(b(signal="sig1"), tuple(pts([50] * 5, start=start)))}


@pytest.mark.parametrize("rc_start, sym_start, status", [
    (5, 20, "pass"),    # cause 15 s before symptom
    (20, 20, "pass"),   # same time
    (35, 20, "pass"),   # 15 s after: equal to the margin
    (36, 20, "fail"),   # 16 s after: beyond the margin
])
def test_check3_margin(rc_start, sym_start, status):
    r = check3(_hand(), _rc(rc_start), "svc-front", _sym(sym_start), WIN, C3)
    assert r.status == status, r.reason
    assert r.missing_evidence == []


def test_check3_same_service_is_not_applicable():
    r = check3(_hand(rc="svc-front"), {}, "svc-front", {}, WIN, C3)
    assert r.status == "abstain" and r.missing_evidence == [] and "not applicable" in r.reason


def test_check3_abstains_when_an_onset_is_missing():
    no_rc = check3(_hand(), {"sig1": QUIET}, "svc-front", _sym(20), WIN, C3)
    assert no_rc.status == "abstain" and no_rc.missing_evidence[0].startswith("root-cause onset for svc-a")
    no_sym = check3(_hand(), _rc(5), "svc-front", {}, WIN, C3)
    assert no_sym.status == "abstain" and no_sym.missing_evidence[0].startswith("symptom onset for svc-front")
    # each missing symptom signal is named too
    assert "metric baseline for svc-front istio-error-total" in no_sym.missing_evidence


def test_check3_uses_earliest_symptom_onset():
    sym = {**_sym(30), "istio-error-total": SignalData(b(signal="istio-error-total", mad=0.0, p05=0, p95=0, median=0),
                                                       tuple(pts([1] * 5, start=10)))}
    r = check3(_hand(), _rc(40), "svc-front", sym, WIN, C3)
    assert r.status == "fail" and "istio-error-total onset" in r.reason


# ---------------------------------------------------------------- store-backed: re2-tt-004 (observations)


def _store_has_case() -> bool:
    try:
        from opspilot.tools.backend import EvidenceTools
        con = EvidenceTools(log_calls=False).con
        return bool(con.execute("SELECT count(*) FROM cases WHERE case_id = ?", [CASE]).fetchone()[0])
    except Exception:  # noqa: BLE001
        return False


needs_store = pytest.mark.skipif(not _store_has_case(), reason=f"{CASE} is not ingested in the evidence store")


@needs_store
@pytest.mark.parametrize("fixture", ["correct", "wrong_service", "nonexistent_evidence"])
@pytest.mark.parametrize("run", [run_check2, run_check3])
def test_store_backed_invariants(fixture, run):
    diag = _diag(fixture)
    r = run(CASE, diag)
    assert isinstance(r, CheckResult) and r.reason
    assert all(e.startswith(f"{CASE}/") for e in r.evidence_ids_used)
    if r.status != "abstain":
        assert r.missing_evidence == []  # only an abstain names missing evidence
    assert run(CASE, copy.deepcopy(diag)) == r  # deterministic
    from opspilot.tools.backend import EvidenceTools
    got = EvidenceTools(log_calls=False).get_evidence(r.evidence_ids_used)
    assert all(v is not None for v in got.values())  # every ID it used resolves


def test_run_refuses_a_test_case_and_a_mismatched_diagnosis():
    from opspilot.agent.guards import SplitGuardError
    with pytest.raises(SplitGuardError):
        run_check2("re2-tt-001", dict(_diag("correct"), case_id="re2-tt-001"))  # re2-tt-001 is a test case
    with pytest.raises(ValueError, match="diagnosis is for"):
        run_check3(CASE, dict(_diag("correct"), case_id="re2-tt-005"))
    with pytest.raises(TypeError):
        run_check2([CASE], _diag("correct"))  # type: ignore[arg-type]
