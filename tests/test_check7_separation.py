"""scripts/check7_separation.py guards and summary (task 2.2). Hand-made rows and dev-split case IDs; no store."""
import importlib.util
from pathlib import Path

import pytest

from opspilot.agent.guards import dev_case_ids

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check7_separation", ROOT / "scripts" / "check7_separation.py")
CS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CS)

DEV = sorted(dev_case_ids())[:6]


def test_run_list_drops_reserved_pilot_and_non_store_cases():
    store = DEV[:5] + ["not-a-dev-case"]
    assert CS.run_case_ids(store, DEV, reserved={DEV[0]}, pilot={DEV[1]}) == DEV[2:5]


def test_check_refuses_reserved_or_pilot_in_the_list():
    with pytest.raises(SystemExit, match="reserved or pilot"):
        CS.check_run_list(DEV[:2], reserved={DEV[0]}, pilot=set())
    with pytest.raises(SystemExit, match="reserved or pilot"):
        CS.check_run_list(DEV[:2], reserved=set(), pilot={DEV[1]})
    CS.check_run_list(DEV[:2], reserved={DEV[3]}, pilot={DEV[4]})


def test_check_refuses_non_dev_cases():
    from opspilot.eval.errors import SealedAccessError
    from opspilot.verifier.tuning import TuningError
    with pytest.raises((SealedAccessError, TuningError)):
        CS.check_run_list(["zz-made-up-case"], reserved=set(), pilot=set())


def test_main_fails_closed_when_the_reserved_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    def boom(*a, **k):
        raise R.ReservedFileError("missing")
    monkeypatch.setattr(R, "load_reserved_case_ids", boom)
    with pytest.raises(R.ReservedFileError):
        CS.main([])


def test_main_fails_closed_when_the_pilot_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    monkeypatch.setattr(R, "load_reserved_case_ids", lambda *a, **k: frozenset())
    monkeypatch.setattr(R, "load_pilot_case_ids", lambda *a, **k: (_ for _ in ()).throw(R.ReservedFileError("x")))
    with pytest.raises(R.ReservedFileError):
        CS.main([])


def _row(case, svc, root, status, onset=None, mag=None, n=4, no_data=(), shape=None):
    return {"case_id": case, "dataset": "RE2", "system": "TT", "service": svc, "is_root": root, "status": status,
            "onset_rank": onset, "magnitude_rank": mag, "n_valid": n, "no_data": list(no_data), "shape": shape or {}}


def test_summary_counts_and_random_wrong_rate():
    rows = [_row("c1", "r", True, "would_pass", 1, 1), _row("c1", "a", False, "would_pass", 2, 3),
            _row("c1", "b", False, "abstain"), _row("c1", "c", False, "fail", no_data=["logs"]),
            _row("c2", "r", True, "abstain"), _row("c2", "a", False, "abstain"),
            _row("c2", "b", False, "abstain"), _row("c2", "c", False, "abstain")]
    text = "\n".join(CS.summary(rows))
    assert "| **all** | | **2** | **1/2** | **16.7%** | **1** |" in text     # (1/3 + 0/3) / 2
    assert "onset_rank: correct [0.25]" in text and "magnitude_rank: correct [0.25]" in text
    assert "- fail: 1 of 1 (correct root causes: 0)" in text
