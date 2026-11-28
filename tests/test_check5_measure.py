"""scripts/check5_measure.py guards (task 2.2, check 5 strengthening). Hand-made case IDs from the dev split and
tiny hand-written statuses; no store or labels are read."""
import importlib.util
from collections import Counter
from pathlib import Path

import pytest

from opspilot.agent.guards import dev_case_ids

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check5_measure", ROOT / "scripts" / "check5_measure.py")
CM = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CM)

DEV = sorted(dev_case_ids())[:6]


def test_run_list_drops_reserved_pilot_and_non_store_cases():
    store = DEV[:5] + ["not-a-dev-case"]
    assert CM.run_case_ids(store, DEV, reserved={DEV[0]}, pilot={DEV[1]}) == DEV[2:5]


def test_check_refuses_reserved_or_pilot_in_the_list():
    with pytest.raises(SystemExit, match="reserved or pilot"):
        CM.check_run_list(DEV[:2], reserved={DEV[0]}, pilot=set())
    with pytest.raises(SystemExit, match="reserved or pilot"):
        CM.check_run_list(DEV[:2], reserved=set(), pilot={DEV[1]})
    CM.check_run_list(DEV[:2], reserved={DEV[3]}, pilot={DEV[4]})   # a clean list passes


def test_check_refuses_non_dev_cases():
    from opspilot.eval.errors import SealedAccessError

    with pytest.raises(SealedAccessError):
        CM.check_run_list(["zz-made-up-case"], reserved=set(), pilot=set())


def test_main_fails_closed_when_the_reserved_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    monkeypatch.setattr(R, "load_reserved_case_ids", lambda *a, **k: (_ for _ in ()).throw(R.ReservedFileError("x")))
    with pytest.raises(R.ReservedFileError):
        CM.main([])


def test_main_fails_closed_when_the_pilot_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    monkeypatch.setattr(R, "load_reserved_case_ids", lambda *a, **k: frozenset())
    monkeypatch.setattr(R, "load_pilot_case_ids", lambda *a, **k: (_ for _ in ()).throw(R.ReservedFileError("x")))
    with pytest.raises(R.ReservedFileError):
        CM.main([])


def test_verdict_is_check5s_rule():
    assert CM.verdict([]) == "abstain"
    assert CM.verdict(["quiet", "onset"]) == "pass"
    assert CM.verdict(["quiet", "nobase"]) == "abstain"
    assert CM.verdict(["quiet", "quiet"]) == "fail"


def test_score_counts_the_three_diagnosis_kinds():
    meta = {"c": ("TT", "RE2", "a", "cpu")}
    svcs = {"c": {"a", "b"}}
    lib = {**{ft: ["K:x"] for ft in CM.FT["RE2"]}, "cpu": ["K:cpu"]}
    st = {("c", "a", "K:cpu", "points"): ("onset", 1), ("c", "a", "K:x", "points"): ("quiet", 0),
          ("c", "b", "K:cpu", "points"): ("nobase", 0)}
    out = CM.score(st, meta, svcs, lib, "points")
    assert out[("correct", "all", "all")] == Counter(pass_=0) + Counter({"pass": 1})
    assert out[("wrong_ft", "all", "all")] == Counter({"fail": 5})
    assert out[("wrong_svc", "all", "all")] == Counter({"abstain": 1})
