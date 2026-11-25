"""Hints for empty search_logs and get_trace_path results (backend side; the interface attaches them).

Conditions from the backend-hints proposal: names and counts only (no evidence IDs, no data values),
from this case's store, about the service asked; not tool calls (not logged); results with data are
unchanged. Store tests use DEV cases outside the D6 reserved list only, and are skipped without the store.
"""
import re

import pandas as pd
import pytest

from opspilot.eval.config import EvalConfig
from opspilot.eval.reserved import load_reserved_case_ids
from opspilot.ingest import config
from opspilot.tools.backend import EvidenceTools, result_digest

HAVE_STORE = (config.STORE_DIR / "cases").exists()
needs_store = pytest.mark.skipif(not HAVE_STORE, reason="store not built")
EVIDENCE_ID = re.compile(r"\b[a-z0-9]+-[a-z]+-\d{3}/[A-Z]/\d+\b")
DECIMAL = re.compile(r"\d\.\d")


def _cases(n=6):
    reserved = load_reserved_case_ids(EvalConfig.load())
    stored = {d.name.split("=", 1)[1] for d in (config.STORE_DIR / "cases").glob("case_id=*")}
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv")
    dev = dev[dev.case_id.isin(stored) & ~dev.case_id.isin(reserved)].sort_values("case_id")
    return list(dev.groupby(["dataset", "system"]).head(1).case_id)[:n]


def _clean(hint: str) -> None:
    assert isinstance(hint, str) and hint
    assert not EVIDENCE_ID.search(hint), hint        # nothing a claim could cite
    assert not DECIMAL.search(hint), hint            # counts only, never a data value


@pytest.fixture(scope="module")
def tools():
    return EvidenceTools(log_calls=False)


@needs_store
def test_case_list_skips_the_reserved_cases():
    assert not load_reserved_case_ids(EvalConfig.load()) & set(_cases())


@needs_store
def test_hints_hold_names_and_counts_only(tools):
    for c in _cases():
        services = tools.get_alert(c)["case"]["services"][:4]
        for svc in services + [None, "no-such-service"]:
            _clean(tools.search_logs_hint(c, svc))
        for a, b in [(services[0], services[0]), (services[0], services[-1]), ("no-such-service", None),
                     (services[0], "no-such-service")]:
            _clean(tools.trace_path_hint(c, a, b, max_hops=3))


@needs_store
def test_hint_wording(tools):
    c = _cases(1)[0]
    svc = tools.get_alert(c)["case"]["services"][0]
    assert "same service" in tools.trace_path_hint(c, svc, svc)
    assert "no edges" in tools.trace_path_hint(c, "no-such-service", None)
    assert "No log lines at all" in tools.search_logs_hint(c, "no-such-service")
    assert "by level" in tools.search_logs_hint(c, None)


@needs_store
def test_hints_are_not_tool_calls(tools, monkeypatch):
    def no_log(*a, **k):
        raise AssertionError("a hint must not be logged as a tool call")
    monkeypatch.setattr(EvidenceTools, "_log", no_log)
    c = _cases(1)[0]
    tools.search_logs_hint(c, None)
    tools.trace_path_hint(c, "a", "a")


@needs_store
def test_results_with_data_are_unchanged_by_hint_calls(tools):
    # The hints are read-only: results that have data are byte-identical before and after asking for them.
    for c in _cases():
        services = tools.get_alert(c)["case"]["services"]
        calls = [("search_logs", dict(service=services[0], limit=20)),
                 ("search_logs", dict(service=services[0], group_by_template=True, limit=10)),
                 ("get_trace_path", dict(source=services[0])),
                 ("get_trace_path", dict(source=services[0], target=services[-1], max_hops=3))]
        before = [result_digest(getattr(tools, name)(c, **kw)) for name, kw in calls]
        for svc in services[:3]:
            tools.search_logs_hint(c, svc)
            tools.trace_path_hint(c, svc, services[-1], max_hops=3)
        after = [result_digest(getattr(tools, name)(c, **kw)) for name, kw in calls]
        assert before == after


@needs_store
def test_a_case_without_trace_data_says_so(tools):
    # Sock Shop has no traces in RCAEval (only shared-host edges): the hint names that, not the service.
    ss = [c for c in _cases() if "-ss-" in c]
    if not ss:
        pytest.skip("no Sock Shop dev case in this store")
    c = ss[0]
    svc = tools.get_alert(c)["case"]["services"][0]
    for a, b in [(svc, "no-such-service"), ("no-such-service", None), (svc, None)]:
        hint = tools.trace_path_hint(c, a, b)
        assert "no trace data" in hint and "Check the service name" not in hint
        _clean(hint)
    assert "same service" in tools.trace_path_hint(c, svc, svc)    # a self-path is still named as such


@needs_store
def test_a_valid_service_with_no_edges_is_not_called_a_bad_name(tools):
    # Adhi's review on #75: a valid answer without call edges in a traced case gets its own wording.
    for c in _cases():
        if "-ss-" in c:
            continue
        edged = {r[0] for r in tools._q(f"SELECT src FROM {tools._t('call_graph', c)} WHERE case_id = ? UNION "
                                         f"SELECT dst FROM {tools._t('call_graph', c)} WHERE case_id = ?", [c, c]).itertuples(index=False)}
        valid = [r[0] for r in tools._q(f"SELECT service FROM valid_services WHERE case_id = ?",
                                        [c]).itertuples(index=False)]
        lonely = [v for v in valid if v not in edged]
        if lonely:
            hint = tools.trace_path_hint(c, lonely[0], None)
            assert "is a valid service in this case but has no call edges" in hint
            _clean(hint)
            return
    pytest.skip("no valid service without call edges in the sampled traced cases")
