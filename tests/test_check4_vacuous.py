"""scripts/check4_vacuous.py: guards and pure helpers (task 2.1 strengthening). Hand-made edges and case IDs from
the dev split are test inputs, not benchmark data; no store needed."""
import importlib.util
import random
from datetime import UTC, datetime
from pathlib import Path

import pytest

from opspilot.agent.guards import dev_case_ids
from opspilot.verifier.check4 import load_check4_config

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check4_vacuous", ROOT / "scripts" / "check4_vacuous.py")
CV = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CV)

DEV = sorted(dev_case_ids())[:6]
T0 = datetime(2024, 1, 1, tzinfo=UTC)


def _e(src, dst, edge_type="call"):
    return {"src": src, "dst": dst, "edge_type": edge_type, "evidence_id": f"{DEV[0]}/E/1"}


def test_run_list_drops_reserved_pilot_untraced_and_non_dev_cases():
    traced = DEV[:5] + ["not-a-dev-case"]
    assert CV.run_case_ids(traced, DEV, reserved={DEV[0]}, pilot={DEV[1]}) == DEV[2:5]


def test_check_refuses_reserved_or_pilot_in_the_list():
    with pytest.raises(SystemExit, match="reserved or pilot"):
        CV.check_run_list(DEV[:2], reserved={DEV[0]}, pilot=set())
    with pytest.raises(SystemExit, match="reserved or pilot"):
        CV.check_run_list(DEV[:2], reserved=set(), pilot={DEV[1]})
    CV.check_run_list(DEV[:2], reserved={DEV[3]}, pilot={DEV[4]})


def test_main_fails_closed_when_the_reserved_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    monkeypatch.setattr(R, "load_reserved_case_ids", lambda *a, **k: (_ for _ in ()).throw(R.ReservedFileError("x")))
    with pytest.raises(R.ReservedFileError):
        CV.main([])


def test_main_fails_closed_when_the_pilot_loader_fails(monkeypatch):
    from opspilot.eval import reserved as R

    monkeypatch.setattr(R, "load_reserved_case_ids", lambda *a, **k: frozenset())
    monkeypatch.setattr(R, "load_pilot_case_ids", lambda *a, **k: (_ for _ in ()).throw(R.ReservedFileError("x")))
    with pytest.raises(R.ReservedFileError):
        CV.main([])


def test_shortest_path_walks_callees_and_ignores_shared_host():
    types = {"call", "entry_call"}
    edges = [_e("front", "a", "entry_call"), _e("a", "root"), _e("front", "b"), _e("b", "c"), _e("c", "root"),
             _e("front", "root", "shared_host")]
    assert CV.shortest_path(edges, types, "root", "front") == ["root", "a", "front"]
    assert CV.shortest_path(edges, types, "front", "front") == ["front"]
    assert CV.shortest_path(edges, types, "z", "front") is None
    assert CV.shortest_path([_e("root", "front")], types, "root", "front") is None   # wrong direction


def test_judge_case_labels_correct_and_wrong():
    cfg = load_check4_config()
    edges = [_e("front", "root"), _e("front", "other")]

    def hop(s):
        return {"status": "anomalous", "onset": T0, "signal": "x", "evidence_ids": [], "n_signals": 1,
                "missing": [], "cut_off": []}

    r = CV.judge_case(DEV[0], "root", "front", ["root", "other", "db", "front"], edges, hop, cfg, random.Random(0))
    assert r["correct"] == {"status": "pass", "hops": 1}
    assert r["wrong"] == {"db": {"status": "no_path"}, "other": {"status": "pass", "hops": 1}}
    assert r["random_wrong"] in {"db", "other"}


def test_summary_counts_wrong_passes_only_where_the_correct_root_passes():
    rows = [{"case_id": "a", "correct": {"status": "pass"}, "random_wrong": "x",
             "wrong": {"x": {"status": "pass"}, "y": {"status": "fail"}, "z": {"status": "no_path"}}},
            {"case_id": "b", "correct": {"status": "abstain"}, "random_wrong": None,
             "wrong": {"x": {"status": "pass"}}}]
    s = CV.summary(rows)
    assert s[2] == "| a | pass | 1 / 2 | 1 / 3 | pass |"
    assert "wrong services with a path that pass 1 / 2" in s[-1] and "at least one wrong service also passes: 1" in s[-1]
