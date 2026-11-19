"""Compact query_metrics text for the model (tools.backend.render_tool_result).

The stored result, the tool-call log and the run's evidence IDs are unchanged; only the text the agent
reads gets smaller. The key guarantee for the verifier (Rohit, #47): every evidence ID in the compact
text is identical to today's, in the same order, so check 1 can rebuild each one exactly. Store tests
use DEV cases only and are skipped without the store (e.g. in CI).
"""
import copy
import json

import pandas as pd
import pytest

from opspilot.agent.config import TOOL_LIMITS
from opspilot.ingest import config
from opspilot.tools.backend import (EvidenceTools, compact_evidence_ids, compact_query_metrics,
                                    evidence_ids, render_tool_result)

HAVE_STORE = (config.STORE_DIR / "cases").exists()
needs_store = pytest.mark.skipif(not HAVE_STORE, reason="store not built")
DIGITS = TOOL_LIMITS["compact_value_digits"]

RESULT = {
    "points": [
        {"evidence_id": "c1/M/7", "ts": "2024-01-23T04:36:01+00:00", "entity": "svc", "metric": "cpu", "value": 0.123456789},
        {"evidence_id": "c1/M/9", "ts": "2024-01-23T04:36:06+00:00", "entity": "svc", "metric": "cpu", "value": 12345.678901},
        {"evidence_id": "c1/M/3", "ts": "2024-01-23T04:36:01+00:00", "entity": "svc", "metric": "mem", "value": None},
    ],
    "baseline": [
        {"evidence_id": "c1/B/1", "entity": "svc", "metric": "cpu", "window_start": "2024-01-23T04:00:00+00:00",
         "window_end": "2024-01-23T04:30:00+00:00", "n": 300, "mean": 0.111111111, "std": 0.0123456789},
        {"evidence_id": "c1/B/2", "entity": "svc", "metric": "mem", "window_start": "2024-01-23T04:00:00+00:00",
         "window_end": "2024-01-23T04:30:00+00:00", "n": 300, "mean": 123456789.0, "std": 1.5},
    ],
    "n_series": 2,
    "hint": "kept as is",
}


def _ts(s):
    return pd.Timestamp(s)


def test_digits_come_from_the_config():
    assert isinstance(DIGITS, int) and DIGITS >= 4


def test_compact_keeps_every_evidence_id_in_order_and_does_not_touch_the_result():
    before = copy.deepcopy(RESULT)
    c = json.loads(render_tool_result("query_metrics", RESULT))
    assert RESULT == before                                    # the stored result is not modified
    assert compact_evidence_ids(c) == evidence_ids(RESULT)     # Rohit's condition: identical IDs, same order
    assert c["point_columns"] == ["ts", "value", "evidence_id"]
    assert [s["metric"] for s in c["series"]] == ["cpu", "mem"]
    assert c["baseline_window"] == ["2024-01-23T04:00:00Z", "2024-01-23T04:30:00Z"]
    assert "window_start" not in c["baseline"][0]
    assert c["hint"] == "kept as is" and c["n_series"] == 2
    assert c["date_utc"] == "2024-01-23"                       # one date for every point: written once
    cpu = c["series"][0]["points"]
    assert cpu[0] == ["04:36:01", float(f"{0.123456789:.{DIGITS}g}"), "c1/M/7"]
    assert c["series"][1]["points"][0][1] is None              # missing values stay missing
    assert c["baseline"][1]["n"] == 300                        # integers are never rounded


def test_a_result_that_spans_midnight_keeps_full_timestamps():
    late = copy.deepcopy(RESULT)
    late["points"][1]["ts"] = "2024-01-24T00:00:04+00:00"
    c = json.loads(render_tool_result("query_metrics", late))
    assert "date_utc" not in c
    assert c["series"][0]["points"][1][0] == "2024-01-24T00:00:04Z"
    assert compact_evidence_ids(c) == evidence_ids(late)


def _full_ts(comp, ts):
    return f'{comp["date_utc"]}T{ts}Z' if "date_utc" in comp else ts


def test_points_with_unknown_fields_fall_back_to_the_plain_form():
    odd = copy.deepcopy(RESULT)
    odd["points"][0]["_untrusted"] = ["value"]
    assert compact_query_metrics(odd, DIGITS) is None
    assert render_tool_result("query_metrics", odd) == json.dumps(odd, default=str, ensure_ascii=False)


def test_other_tools_and_empty_results_are_unchanged():
    for tool, res in [("search_logs", {"records": [], "total_matches": 0}),
                      ("query_metrics", {"points": [], "baseline": [], "n_series": 0, "hint": "x"}),
                      ("query_metrics", {"series": [{"entity": "a", "metric": "m", "n": 3}]})]:   # list_metrics form
        assert render_tool_result(tool, res) == json.dumps(res, default=str, ensure_ascii=False)


def _dev_cases(n=4):
    stored = {d.name.split("=", 1)[1] for d in (config.STORE_DIR / "cases").glob("case_id=*")}
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv")
    dev = dev[dev.case_id.isin(stored)].sort_values("case_id")
    return list(dev.groupby(["dataset", "system"]).head(1).case_id)[:n]


@needs_store
def test_real_results_keep_every_point_id_time_and_value():
    t = EvidenceTools(log_calls=False)
    checked = 0
    for c in _dev_cases():
        a = t.get_alert(c)
        for svc in a["case"]["services"][:3]:
            for pattern in ("%cpu%", "%"):
                res = t.query_metrics(c, svc, pattern)
                if not res["points"]:
                    continue
                comp = json.loads(render_tool_result("query_metrics", res))
                assert compact_evidence_ids(comp) == evidence_ids(res)
                flat = [(s["entity"], s["metric"], *pt) for s in comp["series"] for pt in s["points"]]
                assert len(flat) == len(res["points"])
                for (ent, met, ts, val, eid), p in zip(flat, res["points"]):
                    assert (ent, met, eid) == (p["entity"], p["metric"], p["evidence_id"])
                    assert _ts(_full_ts(comp, ts)) == _ts(p["ts"])
                    if p["value"] is None:
                        assert val is None
                    else:
                        assert val == pytest.approx(p["value"], rel=10 ** (1 - DIGITS), abs=1e-300)
                checked += 1
    assert checked > 0


@needs_store
def test_compact_text_is_much_smaller_on_a_real_case():
    t = EvidenceTools(log_calls=False)
    c = _dev_cases(1)[0]
    svc = t.get_alert(c)["alert"]["symptom_service"]
    res = t.query_metrics(c, svc, "%")
    plain = len(json.dumps(res, default=str, ensure_ascii=False))
    compact = len(render_tool_result("query_metrics", res))
    assert compact * 2.5 < plain
