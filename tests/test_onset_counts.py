"""scripts/onset_counts.py guards (task 3.3 prep). Hand-made case IDs from the dev split; no store needed."""
import importlib.util
from pathlib import Path

import pytest

from opspilot.agent.guards import dev_case_ids
from opspilot.verifier.tuning import TuningError

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("onset_counts", ROOT / "scripts" / "onset_counts.py")
OC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(OC)

DEV = sorted(dev_case_ids())[:6]


def test_run_list_drops_reserved_pilot_and_non_store_cases():
    store = DEV[:5] + ["not-a-dev-case"]
    assert OC.run_case_ids(store, DEV, reserved={DEV[0]}, pilot={DEV[1]}) == DEV[2:5]


def test_check_refuses_reserved_or_pilot_in_the_list():
    with pytest.raises(SystemExit, match="reserved or pilot"):
        OC.check_run_list(DEV[:2], reserved={DEV[0]}, pilot=set())
    with pytest.raises(SystemExit, match="reserved or pilot"):
        OC.check_run_list(DEV[:2], reserved=set(), pilot={DEV[1]})
    OC.check_run_list(DEV[:2], reserved={DEV[3]}, pilot={DEV[4]})   # clean list passes


def test_check_refuses_non_dev_cases():
    with pytest.raises(Exception):
        OC.check_run_list(["zz-made-up-case"], reserved=set(), pilot=set())


def test_main_fails_closed_when_the_reserved_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    def boom(*a, **k):
        raise R.ReservedFileError("missing")
    monkeypatch.setattr(R, "load_reserved_case_ids", boom)
    with pytest.raises(R.ReservedFileError):
        OC.main([])


def test_main_fails_closed_when_the_pilot_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    monkeypatch.setattr(R, "load_reserved_case_ids", lambda *a, **k: frozenset())
    monkeypatch.setattr(R, "load_pilot_case_ids", lambda *a, **k: (_ for _ in ()).throw(R.ReservedFileError("x")))
    with pytest.raises(R.ReservedFileError):
        OC.main([])


def test_table_counts_cut_off_with_clean_onsets():
    rows = [{"dataset": "RE2", "system": "TT", "status": "ok", "cut_off": [], "clean_onsets_unused": []},
            {"dataset": "RE2", "system": "TT", "status": "cut_off", "cut_off": ["a"], "clean_onsets_unused": ["b"]},
            {"dataset": "RE2", "system": "TT", "status": "cut_off", "cut_off": ["a"], "clean_onsets_unused": []},
            {"dataset": "RE3", "system": "OB", "status": "no_data", "cut_off": [], "clean_onsets_unused": []}]
    t = OC.table(rows)
    assert t[2] == "| RE2 | TT | 3 | 1 | 2 | 1 | 0 | 0 |"
    assert t[3] == "| RE3 | OB | 1 | 0 | 0 | 0 | 0 | 1 |"
    assert "**4**" in t[4]


def test_guard_cases_is_tuning_error_on_pilot_hit():
    """guard_cases (used as the second guard) refuses pilot cases while G1a is not recorded."""
    from opspilot.verifier.tuning import guard_cases
    with pytest.raises(TuningError, match="pilot"):
        guard_cases(DEV[:2], lambda: frozenset(), lambda: frozenset({DEV[0]}),
                    g1a_loader=lambda: (_ for _ in ()).throw(TuningError("unset")))
