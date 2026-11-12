"""Tests for the OpsPilot data layer (Stages 0-1). Run: pytest -q

Tests that need the RCAEval zips (data/) or the built store (data/store/) are skipped when
those are absent, e.g. in CI.
"""
import pandas as pd
import pyarrow as pa
import pytest

from opspilot.ingest import config
from opspilot.ingest.catalog import load_catalog
from opspilot.ingest.pipeline import pod_to_service
from opspilot.ingest.schema import TABLES, untrusted_fields
from opspilot.ingest.splits import assign_split
from opspilot.ingest.templating import extract_level, template_messages

HAVE_STORE = (config.STORE_DIR / "cases").exists()
needs_store = pytest.mark.skipif(not HAVE_STORE, reason="store not built")
HAVE_RAW = any(config.RAW_DIR.glob("RE*-*.zip"))
needs_raw = pytest.mark.skipif(not HAVE_RAW, reason="RCAEval zips not in data/")


def _stored_cases() -> set[str]:
    return {d.name.split("=", 1)[1] for d in (config.STORE_DIR / "cases").glob("case_id=*")}


def _dev_case(system: str, dataset: str | None = None) -> str:
    """First DEV case of a system that is in the store (so a partial store works). Tests never
    touch test-split cases (CLAUDE.md rule 7.1). Skips the test if the store has none."""
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv")
    dev = dev[(dev.system == system) & (dev.case_id.isin(_stored_cases()))]
    if dataset:
        dev = dev[dev.dataset == dataset]
    if dev.empty:
        pytest.skip(f"no {dataset or ''} {system} dev case in this store")
    return sorted(dev.case_id)[0]


# ---------------------------------------------------------------- pure units
def test_templating_masks_ids_and_numbers():
    out = template_messages(pa.array([
        "2024-01-25 01:20:04.040  INFO 1 --- [io-12340-exec-6] x : user 4d2a46c7-71cb-4cf1-b5bb-b68406d9da6f",
        "took=6.874µs from 10.0.0.1:8080",
    ])).to_pylist()
    assert out[0] == "<TS> INFO <NUM> --- [io-<NUM>-exec-<NUM>] x : user <UUID>"
    assert out[1] == "took=<NUM>µs from <IP>"


def test_level_parsing_is_strict():
    lv = extract_level(pa.array(["... INFO 1 --- x", "level=error msg=x", "user info page", None])).to_pylist()
    assert lv == ["INFO", "ERROR", None, None]   # lowercase 'info' in prose is not a level


@pytest.mark.parametrize("pod,svc", [
    ("ts-auth-service-75dfb9459b-5dwch", "ts-auth-service"),
    ("frontend-588fbcd66b-rzd62", "frontend"),
    ("redis-cart-0", "redis-cart"),
])
def test_pod_to_service(pod, svc):
    assert pod_to_service(pod) == svc


def test_trust_tags_cover_user_text():
    assert {"message", "req_path", "error", "template"} <= set(untrusted_fields("logs"))
    for c, _, trust, _ in TABLES["metrics"]["columns"]:
        assert trust != "untrusted"


# ---------------------------------------------------------------- catalog / splits
@needs_raw
def test_catalog_has_360_cases_with_opaque_ids():
    cat = load_catalog()
    assert len(cat) == 360
    assert sum(c.dataset == "RE2" for c in cat) == 270
    assert len({c.case_id for c in cat}) == 360
    # Opaque IDs, checked without reading any label (CLAUDE.md rule 7.1).
    import re
    assert all(re.fullmatch(r"re[23]-(ob|ss|tt)-\d{3}", c.case_id) for c in cat)


def test_split_is_grouped_and_balanced():
    """Synthetic labels shaped like RE2 (3 systems x 5 services x 6 faults x 3 reps), so the
    split logic is tested without reading any real label (CLAUDE.md rule 7.1)."""
    rows = [{"case_id": f"{sy}-{sv}-{f}-{r}", "dataset": "RE2", "system": sy,
             "root_cause_service": f"svc{sv}", "fault_type": f, "repetition": r}
            for sy in ("OB", "SS", "TT") for sv in range(5)
            for f in ("cpu", "mem", "disk", "delay", "loss", "socket") for r in range(3)]
    lf = pd.DataFrame(rows)
    lf["split"] = assign_split(lf, config.SPLIT_DEV_FRAC, config.SPLIT_SEED)
    g = lf.groupby(["dataset", "system", "root_cause_service", "fault_type"])["split"].nunique()
    assert (g == 1).all(), "a fault group straddles dev/test"
    assert abs((lf.split == "dev").mean() - config.SPLIT_DEV_FRAC) < 0.05
    for _, sub in lf.groupby(["system", "fault_type"]):
        assert abs((sub.split == "dev").mean() - config.SPLIT_DEV_FRAC) <= 0.2


def test_committed_split_matches_config():
    """The committed split files agree with configs/ingest.toml and with each other."""
    import json
    m = json.loads((config.SPLITS_DIR / "split_manifest.json").read_text())
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv")
    test = pd.read_csv(config.SPLITS_DIR / "test.csv")
    sweep = pd.read_csv(config.SPLITS_DIR / "dev_sweep60.csv")
    assert (m["dev_frac_target"], m["seed"]) == (config.SPLIT_DEV_FRAC, config.SPLIT_SEED)
    assert (m["n_dev"], m["n_test"], m["n_dev_sweep"]) == (len(dev), len(test), len(sweep))
    assert len(dev) + len(test) == 360 and not set(dev.case_id) & set(test.case_id)
    assert set(sweep.case_id) <= set(dev.case_id) and len(sweep) == config.SWEEP_N
    assert m["group_leakage_between_dev_and_test"] == 0
    labels = pd.read_csv(config.LABELS_DIR / "dev_labels.csv")
    assert set(labels.case_id) == set(dev.case_id), "dev_labels must cover exactly the dev split"


def test_split_files_have_no_labels():
    for f in ("dev.csv", "test.csv", "dev_sweep60.csv"):
        p = config.SPLITS_DIR / f
        if p.exists():
            assert list(pd.read_csv(p).columns) == ["case_id", "dataset", "system"]


# ---------------------------------------------------------------- store + tools
@needs_store
def test_tools_return_evidence_ids_that_resolve():
    from opspilot.tools.backend import EvidenceTools
    t = EvidenceTools(log_calls=False)
    cid = _dev_case("TT")
    alert = t.get_alert(cid)["alert"]
    svc = t.con.execute("SELECT entity FROM metrics WHERE case_id=? AND entity_type='service' AND metric LIKE '%cpu-usage%' LIMIT 1", [cid]).fetchone()[0]
    pts = t.query_metrics(cid, svc, "%cpu%", max_points=10)["points"]
    logs = t.search_logs(cid, limit=5)["records"]
    assert pts and logs
    assert logs[0]["_untrusted"]
    ids = [pts[0]["evidence_id"], logs[0]["evidence_id"], alert["evidence_id"], "nope/X/1"]
    got = t.get_evidence(ids)
    assert got[pts[0]["evidence_id"]]["value"] == pts[0]["value"]
    assert got[logs[0]["evidence_id"]]["message"] == logs[0]["message"]
    assert got["nope/X/1"] is None
    assert t.get_recent_changes(cid)["events"] == []


@needs_store
def test_trace_path_from_symptom_reaches_services():
    from opspilot.tools.backend import EvidenceTools
    t = EvidenceTools(log_calls=False)
    for system in ("OB", "TT"):
        cid = _dev_case(system)
        sym = config.ENTRY_SERVICE[system]
        dst = t.con.execute("""SELECT dst FROM call_graph WHERE case_id=? AND edge_type<>'shared_host'
                               AND src<>? LIMIT 1""", [cid, sym]).fetchone()[0]
        r = t.get_trace_path(cid, sym, dst, include_shared_host=False)
        assert r["paths"], f"{system}: no path {sym} -> {dst}"
    # Sock Shop has no traces, so it has no call edges: only shared-host edges (observed
    # pod placement). Nothing is filled in from outside the data (CLAUDE.md rule 0.4).
    cid = _dev_case("SS")
    types = set(t.con.execute("SELECT DISTINCT edge_type FROM call_graph WHERE case_id=?", [cid]).df().edge_type)
    assert types == {"shared_host"}


@needs_store
def test_store_has_no_label_columns():
    from opspilot.ingest.store import connect
    con = connect()
    cols = set(con.execute("DESCRIBE cases").df().column_name)
    assert not cols & {"root_cause_service", "fault_type", "raw_key"}



# ---------------------------------------------------------------- store v1.1.0
def test_new_tables_have_unique_kinds_and_tagged_untrusted_counts():
    kinds = [v["kind"] for v in TABLES.values() if v["kind"]]
    assert len(kinds) == len(set(kinds))
    assert TABLES["log_template_counts"]["kind"] == "G" and TABLES["trace_op_series"]["kind"] == "O"
    assert {"template_key", "count"} <= set(untrusted_fields("log_template_counts"))


@needs_store
def test_network_groups_are_not_services():
    from opspilot.ingest.store import connect
    con = connect()
    for system in ("TT", "SS"):
        cid = _dev_case(system)
        groups = con.execute("""SELECT entity, bool_and(metric LIKE ? || '%') only_net FROM metrics
                                WHERE case_id=? AND entity_type='network_group' GROUP BY 1""",
                             [config.NETWORK_ONLY_PREFIX, cid]).df()
        services = set(con.execute("SELECT services FROM cases WHERE case_id=?", [cid]).fetchone()[0])
        assert len(groups) and groups.only_net.all(), system
        assert not set(groups.entity) & services, system
        assert config.ENTRY_SERVICE[system] in services, system


@needs_store
def test_series_tables_and_flags():
    from opspilot.tools.backend import EvidenceTools
    t = EvidenceTools(log_calls=False)
    cid = _dev_case("TT", "RE2")
    c = t.con.execute("SELECT has_log_series, has_trace_series FROM cases WHERE case_id=?", [cid]).fetchone()
    assert c == (True, True)
    g = t.con.execute("SELECT evidence_id, count FROM log_template_counts WHERE case_id=? AND count > 0 LIMIT 1", [cid]).fetchone()
    o = t.con.execute("SELECT evidence_id, series FROM trace_op_series WHERE case_id=? LIMIT 1", [cid]).fetchone()
    got = t.get_evidence([g[0], o[0]])
    assert got[g[0]]["count"] == g[1] and "count" in got[g[0]]["_untrusted"]
    assert got[o[0]]["series"] == o[1]
    # RCAEval publishes no series for RE3, and no trace series for Sock Shop.
    for system, dataset, want in (("TT", "RE3", (False, False)), ("SS", "RE2", (True, False))):
        cid = _dev_case(system, dataset)
        assert t.con.execute("SELECT has_log_series, has_trace_series FROM cases WHERE case_id=?",
                             [cid]).fetchone() == want


@needs_raw
@needs_store
def test_series_reproduce_raw_files():
    """log_template_counts and trace_op_series pivot back to RCAEval's files exactly."""
    import io
    import zipfile
    import numpy as np
    from opspilot.ingest.catalog import get_case
    from opspilot.ingest.store import connect
    con = connect()
    cid = _dev_case("TT", "RE2")
    ref = get_case(cid)
    with zipfile.ZipFile(ref.zip_path) as z:
        for fname, sql in (("logts.csv", "SELECT epoch(ts)::BIGINT t, column_name c, count::DOUBLE v, col_order "
                                         "FROM log_template_counts WHERE case_id=?"),
                           ("tracets_lat.csv", "SELECT epoch(ts)::BIGINT t, column_name c, value v, col_order "
                                               "FROM trace_op_series WHERE case_id=? AND series='lat'")):
            raw = pd.read_csv(io.BytesIO(z.read(ref.prefix + fname))).set_index("time")
            df = con.execute(sql, [cid]).df()
            order = df.drop_duplicates("c").sort_values("col_order").c.tolist()
            wide = df.pivot(index="t", columns="c", values="v")[order]
            assert list(raw.columns) == order, fname
            assert np.array_equal(raw.index.values, wide.index.values), fname
            assert np.allclose(raw.astype(float).values, wide.values, equal_nan=True), fname


# ---------------------------------------------------------------- store v1.2.0
@needs_store
def test_simple_metric_baselines_follow_the_other_rows():
    """K baselines (signal_type='simple_metric') come after every other baselines row, so evidence
    IDs from earlier store versions keep their seq; one row per (entity, signal)."""
    from opspilot.ingest.store import connect
    con = connect()
    cid = _dev_case("TT", "RE2")
    b = con.execute("SELECT seq, entity, signal_type, signal, window_start, window_end FROM baselines "
                    "WHERE case_id=? ORDER BY seq", [cid]).df()
    k = b[b.signal_type == "simple_metric"]
    assert len(k) and k.seq.min() == (b.signal_type != "simple_metric").sum()
    assert not b.duplicated(["entity", "signal_type", "signal"]).any()
    assert b.window_start.nunique() == 1 and b.window_end.nunique() == 1
    kn = set(con.execute("SELECT DISTINCT metric FROM simple_metrics WHERE case_id=?", [cid]).df().metric)
    assert set(k.signal) <= kn


# ---------------------------------------------------------------- store v1.3.0
def test_valid_services_view_uses_the_committed_file(tmp_path):
    """The view joins cases.services with docs/data/observed_services.json, so it needs no
    cross-case computation and works on any store, partial or full."""
    from opspilot.ingest.valid_services import load
    data = load()
    assert data is not None and set(data["systems"]) == set(config.SYSTEMS)
    assert all(data["systems"][s] for s in config.SYSTEMS)
    assert data["schema_version"] == config.SCHEMA_VERSION


@needs_store
def test_valid_services_drop_only_unobserved_entities():
    from opspilot.ingest.store import connect
    con = connect()
    for system in ("OB", "SS", "TT"):
        cid = _dev_case(system)
        services = set(con.execute("SELECT services FROM cases WHERE case_id=?", [cid]).fetchone()[0])
        valid = set(con.execute("SELECT service FROM valid_services WHERE case_id=?", [cid]).df().service)
        assert valid and valid <= services, system
        assert config.ENTRY_SERVICE[system] in valid, system
    labels = pd.read_csv(config.LABELS_DIR / "dev_labels.csv")
    vs = con.execute("SELECT case_id, service FROM valid_services").df()
    have = set(zip(vs.case_id, vs.service))
    stored = _stored_cases()
    for cid, rc in zip(labels.case_id, labels.root_cause_service):
        if cid in stored:
            assert (cid, rc) in have, cid
