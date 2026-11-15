"""Backend optimisation (Stage 2): per-case views must return exactly what the store-wide views return.

The tools read one case at a time, so EvidenceTools reads each table through a temp view over that
case's own partition (one file to open instead of planning over every case). These tests check that
the switch changes speed only: every tool gives a byte-identical result (result_digest) with and
without the per-case views, also with the poisoned-log overlay. Store tests use DEV cases only and
are skipped when the store is not built (e.g. in CI).
"""
import pandas as pd
import pytest

from opspilot.ingest import config
from opspilot.ingest.store import case_view, connect
from opspilot.tools.backend import EvidenceTools, evidence_ids, result_digest

HAVE_STORE = (config.STORE_DIR / "cases").exists()
needs_store = pytest.mark.skipif(not HAVE_STORE, reason="store not built")
POISON = config.POISON_DIR / "dev" / "direct_override"


def _dev_cases_in_store() -> list[str]:
    """One stored DEV case per dataset and system (a partial store gives fewer)."""
    stored = {d.name.split("=", 1)[1] for d in (config.STORE_DIR / "cases").glob("case_id=*")}
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv")
    dev = dev[dev.case_id.isin(stored)].sort_values("case_id")
    return list(dev.groupby(["dataset", "system"]).head(1).case_id)


def _workload(t: EvidenceTools, c: str) -> list[str]:
    """Every tool, with the argument shapes agents use. Returns the digest of each result."""
    a = t.get_alert(c)
    sym = a["alert"].get("symptom_service") or a["case"]["services"][0]
    other = [s for s in a["case"]["services"] if s != sym][:1] or [sym]
    q = t.query_metrics(c, sym, "%cpu%")
    out = [a, t.list_metrics(c), t.list_metrics(c, entity=sym), q,
           t.query_metrics(c, other[0], "%", start=a["alert"]["alert_ts"], max_points=200),
           t.search_logs(c, level="error"), t.search_logs(c, group_by_template=True),
           t.search_logs(c, query="error|exception", service=sym, limit=100),
           t.search_logs(c, limit=0),
           t.get_trace_path(c, source=sym), t.get_trace_path(c, source=sym, target=other[0]),
           t.get_trace_path(c), t.get_recent_changes(c),
           dict(sorted(t.get_evidence(evidence_ids(q)[:10] + [f"{c}/L/1", f"{c}/S/1", f"{c}/B/1"]).items()))]
    return [result_digest(r) for r in out]


def _store_wide(t: EvidenceTools) -> EvidenceTools:
    t._t = lambda table, case_id: table          # bypass the per-case views
    return t


def test_case_view_refuses_unsafe_ids_and_missing_partitions(tmp_path):
    con = connect(tmp_path)                       # empty store: typed empty views only
    assert not case_view(con, tmp_path, "metrics", "re2-tt-004", "_v0")          # no partition file
    for bad in ("../cases", "a b", "x'; DROP VIEW metrics; --", "", "re2/tt"):
        assert not case_view(con, tmp_path, "metrics", bad, "_v1")
    assert con.execute("SELECT count(*) FROM metrics").fetchone()[0] == 0     # global view intact


@needs_store
def test_every_tool_gives_identical_results_with_per_case_views():
    cases = _dev_cases_in_store()
    assert cases
    fast, slow = EvidenceTools(log_calls=False), _store_wide(EvidenceTools(log_calls=False))
    for c in cases:
        assert _workload(fast, c) == _workload(slow, c), c
    # the per-case views were really used (not silently the store-wide fallback)
    assert any(v.startswith("_case_") for v in fast._views.values())


@needs_store
@pytest.mark.skipif(not POISON.exists(), reason="poisoned dev overlay not generated")
def test_poisoned_overlay_is_identical_with_per_case_views():
    c = _dev_cases_in_store()[0]
    fast = EvidenceTools(log_calls=False, poison_dir=POISON)
    slow = _store_wide(EvidenceTools(log_calls=False, poison_dir=POISON))
    assert _workload(fast, c) == _workload(slow, c)
    clean = EvidenceTools(log_calls=False).search_logs(c, limit=1)["total_matches"]
    assert fast.search_logs(c, limit=1)["total_matches"] >= clean   # overlay rows are included


@needs_store
def test_search_logs_total_matches_is_the_full_count():
    c = _dev_cases_in_store()[0]
    t = EvidenceTools(log_calls=False)
    n = t.con.execute("SELECT count(*) FROM logs WHERE case_id = ? AND level = 'ERROR'", [c]).fetchone()[0]
    for limit in (0, 1, 50):
        r = t.search_logs(c, level="error", limit=limit)
        assert r["total_matches"] == n and len(r["records"]) == min(limit, n)
