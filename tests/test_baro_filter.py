"""BARO ranking and the BARO-agreement filter (task 1.6, owner Rohit).

Unit tests use tiny synthetic frames and rankings built here. They test the code's logic only and
are not a stand-in for any benchmark data (decision D1 concerns datasets). Tests that need RCAEval
skip without the `baro` extra; tests that need the store skip unless re2-tt-004 is ingested. Only
dev case re2-tt-004 is ever run (rule V4).
"""
import dataclasses
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from opspilot.agent.guards import SplitGuardError
from opspilot.ingest import config as ingest_config
from opspilot.verifier import baro as B
from opspilot.verifier.baro_filter import (
    BaroFilterError,
    baro_agreement,
    baro_filter_record,
    record_from_agent_run,
)
from opspilot.verifier.record import CONFIG_PATH, config_hash, validate_verdict_record

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "verifier"
CASE = "re2-tt-004"
HAVE_CASE = (ingest_config.STORE_DIR / "cases" / f"case_id={CASE}").exists()
needs_case = pytest.mark.skipif(not HAVE_CASE, reason=f"{CASE} not ingested in the local store")
try:
    import RCAEval  # noqa: F401
    HAVE_RCAEVAL = True
except ImportError:
    HAVE_RCAEVAL = False
needs_rcaeval = pytest.mark.skipif(not HAVE_RCAEVAL, reason="RCAEval not installed (pip install -e '.[baro]')")
RANKER_SCHEMA = ROOT / "schemas" / "ranker_output.v1.json"   # Sonika's, on sonika/week1 (PR #4)
# Sonika's configs/eval.toml [valid_services] exclude (D-7), copied from sonika/harness f032123.
# Her file isn't on dev yet; once it is, the tests compare against the real file instead.
SONIKA_EXCLUDE = {"RE2": ["loadgenerator"], "RE3": []}
HAVE_EVAL_TOML = B.EVAL_CONFIG_PATH.is_file()


def _load_cfg(**kw):
    if HAVE_EVAL_TOML:
        return B.load_baro_config(**kw)
    return B.load_baro_config(eval_exclude=kw.pop("eval_exclude", SONIKA_EXCLUDE), **kw)


@pytest.fixture(scope="module")
def cfg():
    return _load_cfg()


def _fixture(name):
    with open(FIX / f"{CASE}.{name}.json", encoding="utf-8") as fh:
        return json.load(fh)


def _ranking(cfg, services, *, valid=None, status="ok", reason=None, missing=()):
    """A hand-built ranking in the saved format: services = [(name, best_column, score)]."""
    sr = [{"rank": i, "service": s, "best_column": c, "score": sc,
           "peak_evidence_id": f"{CASE}/K/{100 + i}" if sc is not None else None, "not_a_service": False}
          for i, (s, c, sc) in enumerate(services, start=1)]
    return {"format_version": B.RANKING_FORMAT_VERSION, "case_id": CASE, "dataset": "RE2", "system": "TT",
            "implementation": cfg.implementation_block,
            "valid_services": sorted(valid if valid is not None else [s for s, *_ in services]),
            "input": {}, "column_ranking": [], "service_ranking": sr, "ties": [], "status": status,
            "reason": reason, "missing_evidence": list(missing),
            "versions": {"ranker_version": B.RANKER_VERSION, "verifier_config_sha256": cfg.config_sha256,
                         "store_schema_version": ingest_config.SCHEMA_VERSION},
            "produced_at": "2026-11-10T00:00:00+00:00"}


def _frame(n_before=5, n_after=5, inject=1000):
    """Synthetic wide frame: `svc-a_cpu` spikes after the inject time; others are noise or flat."""
    t = np.arange(inject - n_before, inject + n_after)
    rng = np.random.default_rng(0)
    a = rng.normal(1, 0.1, len(t))
    a[t >= inject] += 50
    return pd.DataFrame({"time": t, "svc-a_cpu": a, "svc-b_cpu": rng.normal(1, 0.1, len(t)),
                         "svc-b_latency-50": rng.normal(1, 0.1, len(t)), "svc-c_mem": np.ones(len(t))})


# ---------------------------------------------------------------- config


def test_committed_config_loads(cfg):
    assert cfg.config_sha256 == config_hash(CONFIG_PATH)
    assert cfg.half_rows == 600            # 20 minutes, RCAEval STANDARD_LENGTH
    assert cfg.verdict_for("pass") == "accept" and cfg.verdict_for("fail") == "reject"
    assert cfg.excluded_for("RE2") == {"loadgenerator"} and cfg.excluded_for("RE3") == frozenset()
    assert cfg.valid_services_source == "valid_services"


@pytest.mark.parametrize("old, new, fragment", [
    ('top_tie = "abstain"', 'top_tie = "first"', "top_tie"),
    ("fold_db_containers = false", "fold_db_containers = true", "fold_db_containers"),
    ('agreement_rule = "top1_exact"', 'agreement_rule = "top3"', "agreement_rule"),
    ("window_minutes = 20", "window_minutes = 15", "window_minutes"),
    ('fail = "reject"', 'fail = "accept"', "verdict_map"),
])
def test_unimplemented_config_values_are_refused(tmp_path, old, new, fragment):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "verifier.toml"
    p.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(B.BaroConfigError, match=fragment):
        B.load_baro_config(p, eval_exclude=SONIKA_EXCLUDE)


@pytest.mark.parametrize("old, new, fragment", [
    ('source = "valid_services"', 'source = "metrics.entity"', "source"),
    ('source = "valid_services"', 'source = "cases.services"', "source"),   # the pre-view source is refused
    ('exclude = { RE2 = ["loadgenerator"], RE3 = [] }',
     'exclude = { RE2 = ["loadgenerator"], RE3 = [] }\nnon_service_entities = ["ts"]', "exactly `source` and `exclude`"),
])
def test_valid_services_section_is_checked(tmp_path, old, new, fragment):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "verifier.toml"
    p.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(B.BaroConfigError, match=fragment):
        B.load_baro_config(p, eval_exclude=SONIKA_EXCLUDE)


def _eval_toml(tmp_path, exclude_line):
    p = tmp_path / "eval.toml"
    p.write_text(f"[store]\nschema_version = \"1.1.0\"\n\n[valid_services]\n{exclude_line}\n", encoding="utf-8")
    return p


def test_valid_services_copy_matches_eval_toml(tmp_path):
    same = _eval_toml(tmp_path, 'exclude = { RE3 = [], RE2 = ["loadgenerator"] }')
    assert B.load_baro_config(eval_config_path=same).excluded_for("RE2") == {"loadgenerator"}


@pytest.mark.parametrize("line", [
    'exclude = { RE2 = [], RE3 = [] }',
    'exclude = { RE2 = ["loadgenerator", "istio-init"], RE3 = [] }',
    'exclude = { RE2 = ["loadgenerator"] }',
])
def test_valid_services_copy_differs_from_eval_toml(tmp_path, line):
    with pytest.raises(B.BaroConfigError, match="differs from Sonika's configs/eval.toml"):
        B.load_baro_config(eval_config_path=_eval_toml(tmp_path, line))


def test_missing_eval_toml_is_refused(tmp_path):
    with pytest.raises(B.BaroConfigError, match="refusing to run without it"):
        B.load_baro_config(eval_config_path=tmp_path / "no-such-eval.toml")


@pytest.mark.skipif(not HAVE_EVAL_TOML, reason="Sonika's configs/eval.toml is not on this branch yet")
def test_committed_copy_matches_committed_eval_toml():
    B.load_baro_config()


def test_alias_copy_must_match_ingest(cfg):
    with pytest.raises(B.BaroConfigError, match="differs from configs/ingest.toml"):
        _load_cfg(ingest_aliases={"OB": {"frontendservice": "front"}})
    _load_cfg(ingest_aliases=ingest_config.SERVICE_ALIASES)


def test_missing_dataset_in_exclude_is_refused(cfg):
    with pytest.raises(B.BaroConfigError, match="no entry for dataset"):
        cfg.excluded_for("RE9")


def test_rcaeval_version_mismatch_is_refused(cfg):
    with pytest.raises(B.BaroEnvironmentError):
        B.check_rcaeval_version(dataclasses.replace(cfg, rcaeval_version="0.0.0-not-installed"))


@needs_rcaeval
def test_installed_rcaeval_matches_config(cfg):
    B.check_rcaeval_version(cfg)


# ---------------------------------------------------------------- pure steps


def test_prepare_frame_follows_rcaeval(cfg):
    wide = pd.DataFrame({"time": [3, 1, 2], "x_latency-90": [np.inf, 1.0, np.nan],
                         "x_latency-50": [1.0, 1.0, 1.0], "y_cpu": [np.nan, np.nan, 2.0]})
    df, dropped = B.prepare_frame(wide, cfg)
    assert dropped == ["x_latency-50"]
    assert list(df.columns) == ["time", "x_latency", "y_cpu"]
    assert df["time"].tolist() == [1, 2, 3]
    assert df["x_latency"].tolist() == [1.0, 1.0, 1.0]       # NaN and inf forward-filled
    assert df["y_cpu"].tolist() == [0.0, 2.0, 2.0]           # leading NaN -> 0


def test_window_keeps_half_rows_each_side(cfg):
    small = dataclasses.replace(cfg, window_minutes=2)       # 60 rows each side
    df = pd.DataFrame({"time": np.arange(0, 200)})
    win, n_b, n_a = B.window(df, 100, small)
    assert (n_b, n_a) == (60, 60) and win["time"].min() == 40 and win["time"].max() == 159


def test_sort_columns_tie_break_and_nonfinite_last():
    rows = B.sort_columns({"b_x": 2.0, "a_x": 2.0, "c_x": 5.0, "d_x": float("nan"), "e_x": float("inf")}, 10)
    assert [r["column"] for r in rows] == ["c_x", "a_x", "b_x", "d_x", "e_x"]
    assert [r["rank"] for r in rows] == [1, 2, 3, 4, 5]
    assert rows[3]["score"] is None and rows[3]["nonfinite"]
    assert B.tie_groups(rows) == [{"score": 2.0, "columns": ["a_x", "b_x"]}]


def test_sort_is_independent_of_input_order():
    s = {"b_x": 1.0, "a_x": 1.0, "c_y": 3.0}
    assert B.sort_columns(s, 10) == B.sort_columns(dict(reversed(list(s.items()))), 10)


def test_scores_differing_only_in_float_rounding_tie_and_sort_by_name(cfg):
    # Real pair from re2-tt-004 (ts-preserve-mongo vs ts-ticket-office-mongo): equal to 10 digits.
    hi, lo = 5.000000000001261, 4.999999999999685
    assert hi != lo
    rows = B.sort_columns({"z-svc_mem": hi, "a-svc_mem": lo}, cfg.score_significant_digits)
    assert [r["column"] for r in rows] == ["a-svc_mem", "z-svc_mem"]          # by name, not raw score
    assert rows[0]["score"] == rows[1]["score"] == 5.0
    assert (rows[0]["score_raw"], rows[1]["score_raw"]) == (lo, hi)
    assert B.tie_groups(rows) == [{"score": 5.0, "columns": ["a-svc_mem", "z-svc_mem"]}]
    # Last-bit difference (one ulp) ties as well, in either input order.
    a, b = 1.4, 1.4000000000000001
    x = B.sort_columns({"b_y": a, "a_y": b}, cfg.score_significant_digits)
    assert [r["column"] for r in x] == ["a_y", "b_y"] and x[0]["score"] == x[1]["score"]
    # A real difference is kept.
    y = B.sort_columns({"a_z": 1.0, "b_z": 1.001}, cfg.score_significant_digits)
    assert [r["column"] for r in y] == ["b_z", "a_z"]


def test_significant_digits_config_is_checked(tmp_path):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    p = tmp_path / "verifier.toml"
    p.write_text(text.replace("score_significant_digits = 10", "score_significant_digits = 0"), encoding="utf-8")
    with pytest.raises(B.BaroConfigError, match="score_significant_digits"):
        B.load_baro_config(p, eval_exclude=SONIKA_EXCLUDE)


def test_service_ranking_best_column_and_flag():
    rows = B.sort_columns({"svc-a_cpu": 3.0, "svc-a_mem": 9.0, "ts_net": 5.0}, 10)
    sr = B.service_ranking(rows, frozenset({"svc-a"}))     # `valid`: ts is not a valid service
    assert [(s["service"], s["best_column"], s["not_a_service"]) for s in sr] == \
        [("svc-a", "svc-a_mem", False), ("ts", "ts_net", True)]


def test_valid_services(cfg):
    # D-7: the case's valid_services view rows minus the dataset's exclusions only; no hard-coded deny list.
    assert B.valid_services(["b", "a", "loadgenerator"], "RE2", cfg) == ["a", "b"]
    assert B.valid_services(["b", "a", "loadgenerator"], "RE3", cfg) == ["a", "b", "loadgenerator"]


def test_rank_frame_abstains_when_one_side_is_empty(cfg):
    res = B.rank_frame(_frame(n_before=0), 1000, "re2-tt", cfg, baro_fn=lambda *a, **k: 1 / 0)
    assert res["status"] == "abstain" and "before" in res["reason"]


def test_rank_frame_abstains_when_baro_raises(cfg):
    def boom(*a, **k):
        raise ValueError("bad input")
    res = B.rank_frame(_frame(), 1000, "re2-tt", cfg, baro_fn=boom)
    assert res["status"] == "abstain" and "ValueError: bad input" in res["reason"]


@needs_rcaeval
def test_rank_frame_with_real_baro(cfg):
    res = B.rank_frame(_frame(), 1000, "re2-tt", cfg)
    assert res["status"] == "ok"
    cols = [r["column"] for r in res["column_ranking"]]
    assert cols[0] == "svc-a_cpu"
    assert "time" not in cols and "svc-c_mem" not in cols        # constant column dropped
    assert "svc-b_latency-50" not in cols and res["input"]["dropped_columns"] == ["svc-b_latency-50"]
    assert res["column_ranking"][0]["peak_ts_unix"] >= 1000


# ---------------------------------------------------------------- the check


def test_agreement_pass_and_fail(cfg):
    r = _ranking(cfg, [("ts-order-service", "ts-order-service_diskio", 9.0),
                       ("ts-route-service", "ts-route-service_cpu", 2.0)])
    ok = baro_agreement(_fixture("correct"), r, cfg)
    assert ok.status == "pass" and ok.evidence_ids_used == [f"{CASE}/K/101"]
    bad = baro_agreement(_fixture("wrong_service"), r, cfg)
    assert bad.status == "fail" and bad.missing_evidence == []
    assert bad.evidence_ids_used == [f"{CASE}/K/101", f"{CASE}/K/102"]
    assert "BARO rank 2" in bad.reason


def test_top1_skips_invalid_services(cfg):
    r = _ranking(cfg, [("loadgenerator", "loadgenerator_cpu", 99.0),
                       ("ts-order-service", "ts-order-service_diskio", 9.0)], valid=["ts-order-service"])
    assert baro_agreement(_fixture("correct"), r, cfg).status == "pass"


def test_top_tie_abstains(cfg):
    r = _ranking(cfg, [("ts-order-service", "ts-order-service_diskio", 9.0),
                       ("ts-route-service", "ts-route-service_cpu", 9.0)])
    c = baro_agreement(_fixture("correct"), r, cfg)
    assert c.status == "abstain" and "tie" in c.reason and c.missing_evidence == []


def test_ranking_abstain_passes_its_missing_evidence(cfg):
    miss = [f"simple_metrics (K) for {CASE}"]
    r = _ranking(cfg, [], status="abstain", reason="no simple_metrics rows for the case", missing=miss)
    c = baro_agreement(_fixture("correct"), r, cfg)
    assert c.status == "abstain" and c.missing_evidence == miss


def test_no_valid_scored_service_abstains(cfg):
    r = _ranking(cfg, [("ts", "ts_net", 5.0)], valid=["ts-order-service"])
    c = baro_agreement(_fixture("correct"), r, cfg)
    assert c.status == "abstain" and c.missing_evidence == [f"BARO ranking with a real service for {CASE}"]


def test_diagnosis_naming_an_invalid_service_fails(cfg):
    d = _fixture("correct")
    d["root_cause"]["service"] = "ts"
    r = _ranking(cfg, [("ts-order-service", "ts-order-service_diskio", 9.0)])
    c = baro_agreement(d, r, cfg)
    assert c.status == "fail" and "not a valid service" in c.reason


# ---------------------------------------------------------------- the record


def _record(cfg, diag_name, ranking, **kw):
    return baro_filter_record(case_id=CASE, run_id=f"handmade-{diag_name}", attempt=1, model_id="handmade",
                              previous_run_id=None, diagnosis_schema_version="1.0.0",
                              diagnosis=_fixture(diag_name), ranking=ranking, cfg=cfg, **kw)


@pytest.mark.parametrize("diag, verdict, score", [("correct", "accept", 1), ("wrong_service", "reject", 0)])
def test_record_is_valid(cfg, diag, verdict, score):
    r = _ranking(cfg, [("ts-order-service", "ts-order-service_diskio", 9.0),
                       ("ts-route-service", "ts-route-service_cpu", 2.0)])
    rec = _record(cfg, diag, r)
    assert validate_verdict_record(rec) == []
    assert (rec["verdict"], rec["score"], rec["router"]) == (verdict, score, {"action": "final", "feedback": None})
    assert rec["versions"]["verifier_config_sha256"] == cfg.config_sha256


def test_abstain_record_is_not_sure(cfg):
    r = _ranking(cfg, [], status="abstain", reason="x", missing=[f"simple_metrics (K) for {CASE}"])
    rec = _record(cfg, "correct", r)
    assert rec["verdict"] == "not_sure" and rec["missing_evidence"] == [f"simple_metrics (K) for {CASE}"]


def test_stale_ranking_is_refused(cfg):
    r = _ranking(cfg, [("ts-order-service", "c", 1.0)])
    r["versions"]["verifier_config_sha256"] = "0" * 64
    with pytest.raises(BaroFilterError, match="another verifier config"):
        _record(cfg, "correct", r)


def test_case_mismatch_is_refused(cfg):
    r = _ranking(cfg, [("ts-order-service", "c", 1.0)])
    r["case_id"] = "re2-tt-999"
    with pytest.raises(BaroFilterError):
        _record(cfg, "correct", r)


def test_agent_run_status_and_attempts(cfg):
    with open(FIX / "joinable" / CASE / "agent_run.a2.json", encoding="utf-8") as fh:
        run = json.load(fh)
    r = _ranking(cfg, [("ts-order-service", "ts-order-service_diskio", 9.0)])
    run["store_schema_version"] = r["versions"]["store_schema_version"]   # match the ranking's store version
    with pytest.raises(BaroFilterError, match="previous_run_id"):
        record_from_agent_run(run, r, cfg=cfg)
    rec = record_from_agent_run(run, r, previous_run_id="example-agent-run-a1", cfg=cfg)
    assert rec["diagnosis"]["attempt"] == 2 and rec["verdict"] == "accept"
    run = dict(run, status="refused", diagnosis=None)
    with pytest.raises(BaroFilterError, match="no verdict record"):
        record_from_agent_run(run, r, previous_run_id="example-agent-run-a1", cfg=cfg)


# ---------------------------------------------------------------- dev only, one case


def test_run_baro_refuses_non_dev_case(cfg):
    with pytest.raises(SplitGuardError):
        B.run_baro("zz-made-up-case", cfg=cfg, baro_fn=lambda *a, **k: None)


def test_run_baro_takes_one_case(cfg):
    with pytest.raises(TypeError, match="one case_id"):
        B.run_baro([CASE], cfg=cfg)


# ---------------------------------------------------------------- valid services from the store's view (v1.3.0)


def _view_store(services, view):
    """In-memory DuckDB with the columns run_baro reads: a `cases` row and a `valid_services` table
    shaped like the store v1.3.0 view (hand-made names; a logic test, not benchmark data)."""
    import duckdb
    con = duckdb.connect()
    con.execute("CREATE TABLE cases (case_id VARCHAR, dataset VARCHAR, system VARCHAR, alert_ts TIMESTAMPTZ, "
                "services VARCHAR[], schema_version VARCHAR)")
    con.execute("INSERT INTO cases VALUES (?, 'RE2', 'TT', NULL, ?, ?)", [CASE, services, ingest_config.SCHEMA_VERSION])
    con.execute("CREATE TABLE valid_services (case_id VARCHAR, dataset VARCHAR, system VARCHAR, service VARCHAR)")
    for s in view:
        con.execute("INSERT INTO valid_services VALUES (?, 'RE2', 'TT', ?)", [CASE, s])
    return con


def test_run_baro_valid_services_come_from_the_view(cfg):
    """An entity in cases.services but not in the view (e.g. frontend-external) is not a valid service;
    the D-7 exclude (loadgenerator in RE2) still applies on top of the view."""
    con = _view_store(["svc-a", "svc-b", "frontend-external", "loadgenerator"], ["svc-a", "svc-b", "loadgenerator"])
    r = B.run_baro(CASE, con=con, cfg=cfg, baro_fn=lambda *a, **k: None)
    assert r["valid_services"] == ["svc-a", "svc-b"]


def test_not_a_service_marks_view_gaps_and_the_exclude_but_ranked_and_top1_ignore_it(cfg):
    """not_a_service marks both kinds of non-service: missing from the valid_services view
    (frontend-external) and the D-7 exclude (loadgenerator). ranked and top-1 come from
    valid_services only, so they are the same as filtering on the old exclude-only flag plus the view."""
    con = _view_store(["svc-a", "svc-b", "frontend-external", "loadgenerator"], ["svc-a", "svc-b", "loadgenerator"])
    con.execute("UPDATE cases SET alert_ts = TIMESTAMPTZ '2024-01-01 00:10:00+00'")
    scores = {"frontend-external_latency": 9.0, "loadgenerator_cpu": 8.0, "svc-b_cpu": 7.0, "svc-a_mem": 3.0}

    def fake_rank(wide, inject_unix, baro_dataset, cfg_, baro_fn=None):
        rows = B.sort_columns(scores, cfg_.score_significant_digits)
        return {"input": {}, "column_ranking": rows, "ties": B.tie_groups(rows), "status": "ok",
                "reason": None, "missing": None}          # the shape rank_frame returns when it ranks

    import unittest.mock as um
    with um.patch.object(B, "load_simple_metrics_wide", lambda con_, cid: pd.DataFrame({"time": [0], "x": [1.0]})), \
         um.patch.object(B, "rank_frame", fake_rank), um.patch.object(B, "peak_evidence_ids", lambda *a, **k: {}):
        r = B.run_baro(CASE, con=con, cfg=cfg, baro_fn=lambda *a, **k: None)
    flags = {s["service"]: s["not_a_service"] for s in r["service_ranking"]}
    assert flags == {"frontend-external": True, "loadgenerator": True, "svc-b": False, "svc-a": False}
    ro = B.to_ranker_output(r)
    assert [x["service"] for x in ro["ranked"]] == ["svc-b", "svc-a"]       # top-1 svc-b, not frontend-external


def test_run_baro_refuses_a_case_with_no_view_rows(cfg):
    con = _view_store(["svc-a"], [])
    with pytest.raises(B.BaroEnvironmentError, match="no rows in the store's valid_services view"):
        B.run_baro(CASE, con=con, cfg=cfg, baro_fn=lambda *a, **k: None)


# ---------------------------------------------------------------- Sonika's ranker output


def test_ranker_output_order_and_nulls(cfg):
    r = _ranking(cfg, [("b", "b_x", 2.0), ("a", "a_x", 2.0), ("c", "c_x", 7.0), ("ts", "ts_n", 50.0)],
                 valid=["a", "b", "c", "e", "d"])
    out = B.to_ranker_output(r)
    assert [(e["service"], e["score"]) for e in out["ranked"]] == \
        [("c", 7.0), ("a", 2.0), ("b", 2.0), ("d", None), ("e", None)]
    assert B.ranked_order_problems(out) == []
    assert out["status"] == "ok" and out["onset_ts"] is None and out["ranker"] == "baro"
    assert out["versions"]["config_sha256"] == cfg.config_sha256
    assert out["run_id"] == f"baro-main-{CASE}-{cfg.config_sha256[:12]}"


def test_ranker_run_id_is_built_from_ranker_and_variant(cfg):
    h = cfg.config_sha256
    ids = {
        ("baro", None): B.ranker_run_id("baro", None, CASE, h),
        ("baro_multisource", None): B.ranker_run_id("baro_multisource", None, CASE, h),
        ("baro", "baro_onset"): B.ranker_run_id("baro", "baro_onset", CASE, h),
    }
    assert ids[("baro", None)] == f"baro-main-{CASE}-{h[:12]}"
    assert ids[("baro_multisource", None)] == f"baro_multisource-main-{CASE}-{h[:12]}"
    assert ids[("baro", "baro_onset")] == f"baro-baro_onset-{CASE}-{h[:12]}"
    assert ids[("baro", None)] != ids[("baro_multisource", None)]        # same case and config, other ranker
    assert ids[("baro", None)] != ids[("baro", "baro_onset")]            # main vs the baro_onset variant
    assert len(set(ids.values())) == 3


def test_ranker_output_run_id_follows_its_own_fields(cfg):
    out = B.to_ranker_output(_ranking(cfg, [("a", "a_x", 1.0)], valid=["a"]))
    assert out["run_id"] == B.ranker_run_id(out["ranker"], out["variant"], out["case_id"], out["versions"]["config_sha256"])


@pytest.mark.parametrize("variant", ["", "main", 3])
def test_ranker_run_id_rejects_bad_variants(cfg, variant):
    with pytest.raises(ValueError):
        B.ranker_run_id("baro", variant, CASE, cfg.config_sha256)


def test_ranker_output_must_equal_valid_services(cfg):
    r = _ranking(cfg, [("a", "a_x", 1.0)], valid=["a", "b"])
    r["valid_services"] = ["a", "b", "b"]          # a duplicated valid service can't be listed exactly
    with pytest.raises(ValueError, match="exactly"):
        B.to_ranker_output(r)


def test_ranker_output_error_when_ranking_abstained(cfg):
    out = B.to_ranker_output(_ranking(cfg, [], status="abstain", reason="no rows"))
    assert out["status"] == "error" and out["ranked"] == [] and out["error_reason"] == "no rows"


@pytest.mark.skipif(not RANKER_SCHEMA.exists(), reason="Sonika's ranker_output.v1.json is not on this branch (PR #4)")
def test_ranker_output_matches_sonikas_schema(cfg):
    from jsonschema import Draft202012Validator
    schema = json.loads(RANKER_SCHEMA.read_text(encoding="utf-8"))
    v = Draft202012Validator(schema)
    for r in (_ranking(cfg, [("a", "a_x", 1.0)], valid=["a", "b"]),
              _ranking(cfg, [], status="abstain", reason="no rows")):
        assert list(v.iter_errors(B.to_ranker_output(r))) == []


# ---------------------------------------------------------------- the real case (local store only)


@pytest.fixture(scope="module")
def real(cfg):
    if not (HAVE_CASE and HAVE_RCAEVAL):
        pytest.skip(f"needs {CASE} in the local store and RCAEval")
    from opspilot.ingest.store import connect
    con = connect()
    try:
        have = con.execute("SELECT schema_version FROM cases WHERE case_id = ?", [CASE]).fetchone()[0]
    finally:
        con.close()
    if have != ingest_config.SCHEMA_VERSION:
        pytest.skip(f"local {CASE} is store {have}, the code expects {ingest_config.SCHEMA_VERSION}: re-ingest it")
    return B.run_baro(CASE, cfg=cfg)


@needs_case
@needs_rcaeval
def test_real_case_matches_plan(real):
    """Numbers from baro_filter_plan.md §3/§5 (inspected 2026-11-09)."""
    assert real["status"] == "ok"
    assert real["input"]["n_columns_in"] == 371 and real["input"]["n_columns_ranked"] == 287
    assert (real["input"]["n_rows_normal"], real["input"]["n_rows_anomalous"]) == (600, 600)
    top = real["service_ranking"][0]
    assert (top["service"], top["best_column"]) == ("ts-order-service", "ts-order-service_diskio")
    assert math.isclose(top["score"], 535238.74, rel_tol=1e-6)
    assert top["peak_evidence_id"].startswith(f"{CASE}/K/")


@needs_case
@needs_rcaeval
def test_real_case_is_replayable(cfg, real):
    again = B.run_baro(CASE, cfg=cfg)
    strip = lambda d: {k: v for k, v in d.items() if k != "produced_at"}
    assert strip(again) == strip(real)


@needs_case
@needs_rcaeval
@pytest.mark.parametrize("diag, status", [("correct", "pass"), ("wrong_service", "fail")])
def test_real_case_fixtures(cfg, real, diag, status):
    rec = _record(cfg, diag, real)
    assert validate_verdict_record(rec) == [] and rec["checks"][0]["status"] == status
    out = B.to_ranker_output(real)
    assert B.ranked_order_problems(out) == [] and {e["service"] for e in out["ranked"]} == set(real["valid_services"])


def _run_a1(store_schema_version):
    with open(FIX / "joinable" / CASE / "agent_run.a1.json", encoding="utf-8") as fh:
        run = json.load(fh)
    if store_schema_version is None:
        run.pop("store_schema_version", None)  # the fixture now carries it (Sonika, PR #14 / #12)
    else:
        run["store_schema_version"] = store_schema_version
    return run


def test_agent_run_store_version_must_match_the_ranking(cfg):
    """Adhi's PR #11 review, point 2."""
    r = _ranking(cfg, [("ts-order-service", "ts-order-service_diskio", 9.0)])
    same = r["versions"]["store_schema_version"]
    assert record_from_agent_run(_run_a1(same), r, cfg=cfg)["verdict"] == "accept"
    with pytest.raises(BaroFilterError, match="read store '0.9.0', but the ranking was made on store"):
        record_from_agent_run(_run_a1("0.9.0"), r, cfg=cfg)
    with pytest.raises(BaroFilterError, match="has no store_schema_version"):
        record_from_agent_run(_run_a1(None), r, cfg=cfg)


def test_eval_config_text_is_current(tmp_path):
    """configs/eval.toml is on dev (PR #14): no help text, error or comment says it isn't."""
    import inspect

    from opspilot.verifier import __main__ as cli
    for text in (inspect.getsource(B), inspect.getsource(cli), CONFIG_PATH.read_text(encoding="utf-8")):
        assert "not on dev yet" not in text and "until it lands" not in text and "once it lands" not in text
    with pytest.raises(B.BaroConfigError) as e:
        B.eval_valid_services_exclude(tmp_path / "missing.toml")
    assert "refusing to run without it" in str(e.value) and "not on dev" not in str(e.value)
    assert B.EVAL_CONFIG_PATH.is_file()
