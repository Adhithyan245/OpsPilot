"""query_metrics' default max_points comes from configs/agent.toml [tools] (rule 0.3)."""
import inspect
from collections import Counter

import pytest

from opspilot.agent.config import TOOL_LIMITS
from opspilot.tools.interface import TOOL_SPECS, CaseTools

DEFAULT = TOOL_LIMITS["max_points_default"]


def test_default_is_configured_and_inside_the_allowed_range():
    assert TOOL_LIMITS["max_points_min"] <= DEFAULT <= TOOL_LIMITS["max_points_max"]


def test_backend_interface_and_tool_spec_share_the_configured_default():
    from opspilot.tools.backend import EvidenceTools
    from opspilot.tools.interface import Backend
    for fn in (EvidenceTools.query_metrics, Backend.query_metrics):
        assert inspect.signature(fn).parameters["max_points"].default == DEFAULT
    spec = next(s for s in TOOL_SPECS if s["name"] == "query_metrics")
    assert f"(default {DEFAULT})" in spec["input_schema"]["properties"]["max_points"]["description"]


def test_agent_call_without_max_points_uses_the_default():
    seen = {}

    class Backend:
        con = None
        def query_metrics(self, case_id, service, metric=None, start=None, end=None, max_points=-1):
            seen["max_points"] = max_points
            return {"points": [{"evidence_id": "c/M/1"}], "baseline": [], "n_series": 1}

    CaseTools(Backend(), "c").call("query_metrics", {"service": "s", "metric": "%cpu%"})
    assert seen["max_points"] == DEFAULT


def test_real_store_series_are_capped_at_the_default():
    from opspilot.ingest import config as ingest_config
    if not (ingest_config.STORE_DIR / "cases" / "case_id=re2-tt-004").exists():
        pytest.skip("re2-tt-004 not in the local store")
    from opspilot.tools.backend import EvidenceTools
    res = EvidenceTools(log_calls=False).query_metrics("re2-tt-004", "ts-ui-dashboard", "%cpu%")
    per_series = Counter((p["entity"], p["metric"]) for p in res["points"])
    assert per_series and max(per_series.values()) <= DEFAULT
