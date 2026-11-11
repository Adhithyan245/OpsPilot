"""Check 5 and the fault signature library (task 2.2). Pure-function tests use tiny HAND-WRITTEN
series (not stand-ins for RCAEval data). The store-backed tests run on dev case re2-tt-004 with the
hand-made diagnosis fixtures and skip unless it is ingested. The store has no simple_metrics (K)
baselines yet, so today they abstain; that is observed, not tuned."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from opspilot.verifier.check5 import (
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
    return SignalData(b(signal=signal), tuple(pts(values, start=start)))


# ---------------------------------------------------------------- library and config


def test_committed_library():
    assert sorted(C5.signatures) == ["cpu", "delay", "disk", "f1", "f2", "f3", "f4", "f5", "loss", "mem", "socket"]
    want = {"cpu": "cpu", "mem": "mem", "disk": "diskio", "socket": "socket", "delay": "latency-90", "loss": "error",
            **{f"f{i}": "error" for i in range(1, 6)}}
    assert {ft: s.metrics for ft, s in C5.signatures.items()} == {ft: ((m, "up"),) for ft, m in want.items()}
    assert "unknown" not in C5.signatures
    assert C5.library_sha256 == config_hash(LIB) and C5.baseline_signal_type == "simple_metric"


def _copy(tmp_path: Path, lib_edit=None, cfg_edit=None):
    """A copy of verifier.toml + library under tmp_path (library path made absolute)."""
    lib = tmp_path / "fault_signatures.toml"
    shutil.copy(LIB, lib)
    if lib_edit:
        lib.write_text(lib_edit(lib.read_text()))
    cfg = tmp_path / "verifier.toml"
    text = CONFIG_PATH.read_text().replace('library = "configs/fault_signatures.toml"', f'library = "{lib}"')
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
        load_check5_config(_copy(tmp_path, cfg_edit=lambda t: t.replace('no_signature = "abstain"', 'no_signature = "pass"')))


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


# ---------------------------------------------------------------- check 5 (pure)


def test_check5_pass():
    r = check5(_diag(ft="cpu"), {"cpu": _k("cpu", [50] * 5)}, WIN, C5)
    assert r.status == "pass" and r.missing_evidence == [] and r.evidence_ids_used[0] == "x-001/B/1"


def test_check5_wrong_direction_fails():
    r = check5(_diag(ft="cpu"), {"cpu": _k("cpu", [-50] * 5)}, WIN, C5)  # cpu falls: not the signature
    assert r.status == "fail"


def test_check5_quiet_fails():
    assert check5(_diag(ft="mem"), {"mem": _k("mem", [10] * 8)}, WIN, C5).status == "fail"


@pytest.mark.parametrize("ft", ["unknown", "not-in-library"])
def test_check5_no_signature_abstains_with_missing_evidence(ft):
    r = check5(_diag(ft=ft), {}, WIN, C5)
    assert r.status == "abstain" and r.missing_evidence == [f"fault signature for {ft}"]


def test_check5_no_k_baseline_abstains():
    r = check5(_diag(ft="disk"), {"diskio": SignalData(None, tuple(pts([50] * 5)))}, WIN, C5)
    assert r.status == "abstain" and r.missing_evidence == ["no K baseline for svc-a diskio"]


def test_check5_f1_to_f5_share_a_signature():
    data = {"error": _k("error", [50] * 5)}
    assert {check5(_diag(ft=f"f{i}"), data, WIN, C5).status for i in range(1, 6)} == {"pass"}


# ---------------------------------------------------------------- store-backed: re2-tt-004 (observations)


@needs_store
@pytest.mark.parametrize("fixture", ["correct", "wrong_service", "nonexistent_evidence"])
def test_store_backed_abstains_without_k_baselines(fixture):
    diag = json.loads((FIX / f"{CASE}.{fixture}.json").read_text())
    r = run_check5(CASE, diag)
    sig = C5.signatures[diag["root_cause"]["fault_type"]]
    assert r.status == "abstain"
    assert r.missing_evidence == [f"no K baseline for {diag['root_cause']['service']} {s}" for s, _ in sig.metrics]
    assert run_check5(CASE, diag) == r


def test_run_check5_guards():
    from opspilot.agent.guards import SplitGuardError
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text())
    with pytest.raises(SplitGuardError):
        run_check5("re2-tt-001", dict(diag, case_id="re2-tt-001"))
    with pytest.raises(TypeError):
        run_check5([CASE], diag)  # type: ignore[arg-type]
