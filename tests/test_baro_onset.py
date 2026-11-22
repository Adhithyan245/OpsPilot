"""The baro_onset BARO variant (task 3.3 prep, D9 (d); owner Rohit).

Unit tests run on a tiny in-memory store built here, with hand-made names and values. They test the
code's logic only and are not a stand-in for any benchmark data (decision D1 concerns datasets). BARO
itself is replaced by a deterministic stub that scores each column from the split it is given, so the
tests need no RCAEval. Real-case tests skip unless re2-tt-004 is ingested; only that dev case is run.
"""
import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from opspilot.ingest import config as ingest_config
from opspilot.verifier import baro as B
from opspilot.verifier import baro_onset as BO
from opspilot.verifier.baro_filter import BaroFilterError, baro_filter_record
from opspilot.verifier.check3 import load_check3_config

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "verifier"
GOLDEN_MAIN = FIX / "baro_main_v0.5.0.synthetic.json"   # main-arm output of RANKER_VERSION 0.5.0 (origin/dev a8fe883)
RANKER_SCHEMA = ROOT / "schemas" / "ranker_output.v1.json"
CASE = "re2-tt-004"   # a dev case ID, so the dev guard passes; every row below is synthetic
T0 = datetime(2024, 1, 1, 0, 10, tzinfo=UTC)               # alert_ts of the synthetic case
T0_UNIX = int(T0.timestamp())
ONSET_AFTER_S = 60                                          # the synthetic symptom onset: alert_ts + 60 s
HAVE_CASE = (ingest_config.STORE_DIR / "cases" / f"case_id={CASE}").exists()
needs_case = pytest.mark.skipif(not HAVE_CASE, reason=f"{CASE} not ingested in the local store")
try:
    import RCAEval  # noqa: F401
    HAVE_RCAEVAL = True
except ImportError:
    HAVE_RCAEVAL = False
needs_rcaeval = pytest.mark.skipif(not HAVE_RCAEVAL, reason="RCAEval not installed (pip install -e '.[baro]')")


@pytest.fixture(scope="module")
def cfg():
    return B.load_baro_config()


@pytest.fixture(scope="module")
def c3():
    """[check3] of the committed config with one synthetic symptom signal; [onset] unchanged."""
    return dataclasses.replace(load_check3_config(), symptom_signals=("lat",))


# ---------------------------------------------------------------- synthetic store and stub BARO


def symptom_values(kind):
    """Symptom series `svc-ui lat`, one point per second over [alert_ts - 15 s, alert_ts + 600 s] (the
    [onset] search window). Baseline median 1, MAD 0.1."""
    secs = range(-15, 601)
    if kind == "onset":
        return [(s, 10.0 if s >= ONSET_AFTER_S else 1.0) for s in secs]
    if kind == "cut_off":
        return [(s, 10.0) for s in secs]       # anomalous from the window's first point
    if kind == "quiet":
        return [(s, 1.0) for s in secs]
    if kind == "none":
        return []
    raise ValueError(kind)


def make_store(symptom="onset", symptom_service="svc-ui"):
    """In-memory DuckDB with what run_baro and the onset loader read: cases, valid_services,
    simple_metrics (K, 1 s rows over alert_ts +- 700 s), metrics (M) and baselines (B).
    K: svc-b_cpu has a blip in [alert_ts, alert_ts + 60 s), svc-a_cpu a smaller step from alert_ts + 60 s,
    svc-ui_cpu is flat. Split at alert_ts, the blip wins; split at the onset, svc-a wins."""
    import duckdb
    con = duckdb.connect()
    con.execute("CREATE TABLE cases (case_id VARCHAR, dataset VARCHAR, system VARCHAR, alert_ts TIMESTAMPTZ, "
                "baseline_end TIMESTAMPTZ, symptom_service VARCHAR, services VARCHAR[], schema_version VARCHAR)")
    con.execute("INSERT INTO cases VALUES (?, 'RE2', 'TT', ?, ?, ?, ?, ?)",
                [CASE, T0, T0 - timedelta(seconds=30), symptom_service, ["svc-a", "svc-b", "svc-ui"],
                 ingest_config.SCHEMA_VERSION])
    con.execute("CREATE TABLE valid_services (case_id VARCHAR, dataset VARCHAR, system VARCHAR, service VARCHAR)")
    for s in ("svc-a", "svc-b", "svc-ui"):
        con.execute("INSERT INTO valid_services VALUES (?, 'RE2', 'TT', ?)", [CASE, s])
    rows, seq = [], 0
    for sec in range(-700, 700):
        for ent, val in (("svc-a", 1.0 + (50.0 if sec >= ONSET_AFTER_S else 0.0)),
                         ("svc-b", 1.0 + (100.0 if 0 <= sec < ONSET_AFTER_S else 0.0)),
                         ("svc-ui", 1.0)):
            seq += 1
            rows.append((CASE, T0 + timedelta(seconds=sec), ent, "cpu", val + 0.001 * (sec % 7), f"{CASE}/K/{seq}", seq))
    con.execute("CREATE TABLE simple_metrics (case_id VARCHAR, ts TIMESTAMPTZ, entity VARCHAR, metric VARCHAR, "
                "value DOUBLE, evidence_id VARCHAR, seq BIGINT)")
    con.executemany("INSERT INTO simple_metrics VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute("CREATE TABLE baselines (case_id VARCHAR, entity VARCHAR, signal_type VARCHAR, signal VARCHAR, "
                "evidence_id VARCHAR, median DOUBLE, mad DOUBLE, p05 DOUBLE, p95 DOUBLE)")
    con.execute("INSERT INTO baselines VALUES (?, 'svc-ui', 'metric', 'lat', ?, 1.0, 0.1, 0.9, 1.1)",
                [CASE, f"{CASE}/B/1"])
    con.execute("CREATE TABLE metrics (case_id VARCHAR, ts TIMESTAMPTZ, entity VARCHAR, entity_type VARCHAR, "
                "metric VARCHAR, value DOUBLE, evidence_id VARCHAR, seq BIGINT)")
    m_rows = [(CASE, T0 + timedelta(seconds=s), v, f"{CASE}/M/{i}", i)
              for i, (s, v) in enumerate(symptom_values(symptom), start=1)]
    if m_rows:
        con.executemany("INSERT INTO metrics VALUES (?, ?, 'svc-ui', 'service', 'lat', ?, ?, ?)", m_rows)
    return con


class StubBaro:
    """Deterministic stand-in for RCAEval's baro(): splits at the time it is given, as baro() does,
    and scores each column max(anomalous) - median(normal). Records its calls."""

    def __init__(self):
        self.calls = []

    def __call__(self, data, inject_time, dataset=None):
        self.calls.append({"inject_time": inject_time, "t_min": int(data["time"].min()),
                           "t_max": int(data["time"].max()), "n": len(data)})
        normal, anom = data[data["time"] < inject_time], data[data["time"] >= inject_time]
        return {"scores": {c: float(anom[c].max() - np.median(normal[c])) for c in data.columns if c != "time"}}


def strip(d):
    """A record without the two fields allowed to differ from 0.5.0: produced_at and ranker_version."""
    d = json.loads(json.dumps(d))
    d.pop("produced_at", None)
    d["versions"].pop("ranker_version", None)
    return d


# ---------------------------------------------------------------- the main arm is unchanged


def test_main_arm_unchanged_from_0_5_0(cfg):
    """The 0.5.0 main-arm ranking and ranker output on the synthetic store, made with origin/dev a8fe883's
    baro.py and the same StubBaro, equal today's except ranker_version and produced_at. (If configs/
    verifier.toml changes, its hash in the fixture changes too and this test must be regenerated.)"""
    golden = json.loads(GOLDEN_MAIN.read_text(encoding="utf-8"))
    assert golden["ranking"]["versions"]["ranker_version"] == "0.5.0"
    r = B.run_baro(CASE, con=make_store(), cfg=cfg, baro_fn=StubBaro())
    assert strip(r) == strip(golden["ranking"])
    assert strip(B.to_ranker_output(r)) == strip(golden["ranker_output"])
    assert r["versions"]["ranker_version"] == B.RANKER_VERSION == "0.6.1"


def test_main_arm_splits_at_alert_ts_and_never_sets_onset(cfg):
    stub = StubBaro()
    r = B.run_baro(CASE, con=make_store(), cfg=cfg, baro_fn=stub)
    assert [c["inject_time"] for c in stub.calls] == [T0_UNIX]
    assert "variant" not in r and "onset" not in r and "onset_ts" not in r["input"]
    out = B.to_ranker_output(r)
    assert out["variant"] is None and out["onset_ts"] is None
    assert out["run_id"] == f"baro-main-{CASE}-{cfg.config_sha256[:12]}"
    assert out["ranked"][0]["service"] == "svc-b"            # the blip right after alert_ts


def test_main_arm_ignores_the_symptom_series(cfg):
    """The main arm reads no M/B rows: a cut-off symptom series changes nothing."""
    a = B.run_baro(CASE, con=make_store("onset"), cfg=cfg, baro_fn=StubBaro())
    b = B.run_baro(CASE, con=make_store("cut_off"), cfg=cfg, baro_fn=StubBaro())
    assert {k: v for k, v in a.items() if k != "produced_at"} == {k: v for k, v in b.items() if k != "produced_at"}


# ---------------------------------------------------------------- the variant


def test_variant_splits_at_the_onset_from_onset_py(cfg, c3):
    """The split time is onset.py's onset (via check 3's symptom scan), and the window is centred on it."""
    con = make_store("onset")
    expected = BO.load_case_onset(con, CASE, c3)
    assert expected["status"] == "ok" and expected["onset_unix"] == T0_UNIX + ONSET_AFTER_S
    assert expected["signal"] == "lat" and expected["rule"] == "robust_z"
    assert expected["evidence_ids"][0] == f"{CASE}/B/1"
    stub = StubBaro()
    r = B.run_baro(CASE, con=con, cfg=cfg, baro_fn=stub, variant="baro_onset", onset_cfg=c3)
    split = T0_UNIX + ONSET_AFTER_S
    assert stub.calls == [{"inject_time": split, "t_min": split - cfg.half_rows, "t_max": split + cfg.half_rows - 1,
                           "n": 2 * cfg.half_rows}]
    assert r["status"] == "ok" and r["variant"] == "baro_onset" and r["onset"] == expected
    assert r["input"]["inject_unix"] == T0_UNIX and r["input"]["onset_unix"] == split
    out = B.to_ranker_output(r)
    assert out["variant"] == "baro_onset" and out["status"] == "ok"
    assert out["onset_ts"] == (T0 + timedelta(seconds=ONSET_AFTER_S)).isoformat()
    assert out["run_id"] == f"baro-baro_onset-{CASE}-{cfg.config_sha256[:12]}"
    assert out["ranked"][0]["service"] == "svc-a"            # the blip is now in the normal part
    assert B.ranked_order_problems(out) == []


def test_variant_uses_the_committed_check3_symptom_signals_by_default(cfg, monkeypatch):
    seen = {}
    original = BO.load_case_onset

    def spy(con, case_id, cfg_=None, **kw):
        seen["cfg"] = cfg_
        return original(con, case_id, cfg_, **kw)
    monkeypatch.setattr(BO, "load_case_onset", spy)
    B.run_baro(CASE, con=make_store(), cfg=cfg, baro_fn=StubBaro(), variant="baro_onset")
    assert seen["cfg"] is None                                   # -> load_check3_config(): [check3] symptom_signals
    assert original(make_store(), CASE)["signals"] == list(load_check3_config().symptom_signals)


@pytest.mark.parametrize("symptom, onset_status, ranking_status, out_status", [
    ("cut_off", "cut_off", "abstain", "error"),
    ("quiet", "no_onset", "no_anomaly", "no_anomaly"),
    ("none", "no_data", "abstain", "error"),
])
def test_variant_without_a_usable_onset_never_falls_back_to_alert_ts(cfg, c3, symptom, onset_status,
                                                                     ranking_status, out_status):
    stub = StubBaro()
    r = B.run_baro(CASE, con=make_store(symptom), cfg=cfg, baro_fn=stub, variant="baro_onset", onset_cfg=c3)
    assert stub.calls == []                                      # BARO is never run at alert_ts instead
    assert r["onset"]["status"] == onset_status and r["status"] == ranking_status
    assert r["column_ranking"] == [] and r["input"]["onset_unix"] is None
    out = B.to_ranker_output(r)
    assert out["status"] == out_status and out["ranked"] == [] and out["onset_ts"] is None
    assert out["variant"] == "baro_onset"
    if out_status == "error":
        assert out["error_reason"] == r["onset"]["reason"] and r["missing_evidence"]
    else:
        assert "error_reason" not in out and r["missing_evidence"] == []


def test_cut_off_onset_is_missing_evidence(cfg, c3):
    r = B.run_baro(CASE, con=make_store("cut_off"), cfg=cfg, baro_fn=StubBaro(), variant="baro_onset", onset_cfg=c3)
    assert r["onset"]["cut_off_signals"] == ["lat"]
    assert len(r["missing_evidence"]) == 2 and "no clean onset" in r["missing_evidence"][0]
    assert "cut off at window start" in r["missing_evidence"][1]
    assert "no fallback to alert_ts" in r["reason"]


def _two_signal_data(first, second):
    """Symptom data for signals ('lat', 'lat2'), each taken from a store built with that series kind
    ('onset', 'cut_off', 'quiet' or 'none')."""
    from opspilot.verifier.onset import load_signal, search_window
    w = search_window(T0, load_check3_config().check2.onset)
    return w, {name: load_signal(make_store(kind), CASE, "svc-ui", "lat", w, "metric")
               for name, kind in (("lat", first), ("lat2", second))}


def test_earliest_clean_onset_wins_and_a_cut_off_signal_is_skipped(c3):
    """PR #60 rule (2026-11-22): a cut-off signal no longer blocks the case; the earliest clean onset
    among the other symptom signals is the case onset. The skipped signal stays listed."""
    cfg2 = dataclasses.replace(c3, symptom_signals=("lat", "lat2"))
    w, data = _two_signal_data("onset", "cut_off")
    o = BO.case_onset("svc-ui", data, w, cfg2)
    assert o["status"] == "ok" and o["signal"] == "lat" and o["onset_unix"] == T0_UNIX + ONSET_AFTER_S
    assert o["cut_off_signals"] == ["lat2"]
    assert any("lat2" in m and "cut off at window start" in m for m in o["missing_evidence"])
    assert "skipped" in o["reason"] and "lat2" in o["reason"]


def test_variant_ranks_when_one_signal_is_cut_off_and_another_is_clean(cfg, c3, monkeypatch):
    """End to end: BARO is called once, at the clean onset, despite the cut-off signal."""
    cfg2 = dataclasses.replace(c3, symptom_signals=("lat", "lat2"))
    w, data = _two_signal_data("onset", "cut_off")
    monkeypatch.setattr(BO, "load_signal", lambda con, cid, ent, sig, win, st: data[sig])
    stub = StubBaro()
    r = B.run_baro(CASE, con=make_store(), cfg=cfg, baro_fn=stub, variant="baro_onset", onset_cfg=cfg2)
    assert [c["inject_time"] for c in stub.calls] == [T0_UNIX + ONSET_AFTER_S]
    assert r["status"] == "ok" and r["missing_evidence"] == [] and r["onset"]["cut_off_signals"] == ["lat2"]
    assert B.to_ranker_output(r)["status"] == "ok"


@pytest.mark.parametrize("first, second, status", [
    ("onset", "onset", "ok"),
    ("onset", "quiet", "ok"),
    ("onset", "none", "ok"),          # a missing signal is skipped too
    ("cut_off", "cut_off", "cut_off"),  # every signal cut off -> error
    ("cut_off", "none", "cut_off"),     # cut off or missing -> error
    ("none", "none", "no_data"),        # every signal missing -> error
    ("quiet", "cut_off", "cut_off"),    # quiet + cut off: not no_anomaly (Rohit, 2026-11-22) -> error
    ("quiet", "none", "no_data"),       # quiet + missing: not no_anomaly -> error
    ("quiet", "quiet", "no_onset"),     # full data, no onset -> no_anomaly
])
def test_two_signal_outcomes(c3, first, second, status):
    cfg2 = dataclasses.replace(c3, symptom_signals=("lat", "lat2"))
    w, data = _two_signal_data(first, second)
    o = BO.case_onset("svc-ui", data, w, cfg2)
    assert o["status"] == status
    assert (o["onset_unix"] is not None) == (status == "ok")
    if status in ("cut_off", "no_data"):
        assert "no clean onset" in o["missing_evidence"][0] and "no fallback to alert_ts" in o["reason"]


def test_missing_symptom_service_is_no_data(cfg, c3):
    r = B.run_baro(CASE, con=make_store(symptom_service=None), cfg=cfg, baro_fn=StubBaro(),
                   variant="baro_onset", onset_cfg=c3)
    assert r["onset"]["status"] == "no_data" and r["status"] == "abstain"
    assert r["missing_evidence"] == [f"cases.symptom_service for {CASE}"]


def test_unknown_variant_is_refused(cfg):
    with pytest.raises(ValueError, match="variant"):
        B.run_baro(CASE, con=make_store(), cfg=cfg, baro_fn=StubBaro(), variant="main")


def test_baro_filter_refuses_a_variant_ranking(cfg, c3):
    r = B.run_baro(CASE, con=make_store(), cfg=cfg, baro_fn=StubBaro(), variant="baro_onset", onset_cfg=c3)
    diag = json.loads((FIX / f"{CASE}.correct.json").read_text(encoding="utf-8"))
    with pytest.raises(BaroFilterError, match="main BARO ranking"):
        baro_filter_record(case_id=CASE, run_id="r1", attempt=1, model_id="m", previous_run_id=None,
                           diagnosis_schema_version=diag["schema_version"], diagnosis=diag, ranking=r, cfg=cfg)


@pytest.mark.parametrize("symptom", ["onset", "cut_off", "quiet", "none"])
def test_variant_output_matches_sonikas_schema(cfg, c3, symptom):
    from jsonschema import Draft202012Validator
    v = Draft202012Validator(json.loads(RANKER_SCHEMA.read_text(encoding="utf-8")))
    r = B.run_baro(CASE, con=make_store(symptom), cfg=cfg, baro_fn=StubBaro(), variant="baro_onset", onset_cfg=c3)
    assert [e.message for e in v.iter_errors(B.to_ranker_output(r))] == []
    main = B.run_baro(CASE, con=make_store(symptom), cfg=cfg, baro_fn=StubBaro())
    assert [e.message for e in v.iter_errors(B.to_ranker_output(main))] == []


def test_cli_writes_variant_files_apart_from_main(cfg, c3, tmp_path, monkeypatch):
    from opspilot.verifier import __main__ as cli
    real_run = B.run_baro
    monkeypatch.setattr(cli, "run_baro", lambda case, cfg=None, variant=None: real_run(
        case, con=make_store(), cfg=cfg, baro_fn=StubBaro(), variant=variant, onset_cfg=c3))
    assert cli.main(["baro", "--case", CASE, "--out-root", str(tmp_path)]) == 0
    assert cli.main(["baro", "--case", CASE, "--variant", "baro_onset", "--out-root", str(tmp_path)]) == 0
    d = B.out_dir(cfg, tmp_path)
    assert sorted(p.name for p in d.iterdir()) == sorted([f"{CASE}.json", f"{CASE}.ranker_output.json",
                                                          f"{CASE}.baro_onset.json",
                                                          f"{CASE}.baro_onset.ranker_output.json"])
    assert json.loads((d / f"{CASE}.ranker_output.json").read_text())["variant"] is None
    assert json.loads((d / f"{CASE}.baro_onset.ranker_output.json").read_text())["variant"] == "baro_onset"
    with pytest.raises(SystemExit):
        cli.main(["baro", "--case", CASE, "--variant", "baro_onset", "--diagnosis", "d.json",
                  "--run-id", "r", "--model-id", "m"])


# ---------------------------------------------------------------- the real case (local store only)


@needs_case
@needs_rcaeval
def test_real_case_variant_uses_the_earliest_clean_onset(cfg):
    """re2-tt-004 (inspected 2026-11-20): istio-latency-99 on ts-ui-dashboard is cut off at the window
    start and is skipped; the earliest clean onset is istio-latency-95 at 04:49:42 UTC."""
    r = B.run_baro(CASE, cfg=cfg, variant="baro_onset")
    o = r["onset"]
    assert o["status"] == "ok" and o["service"] == "ts-ui-dashboard"
    assert o["cut_off_signals"] == ["istio-latency-99"] and o["signal"] == "istio-latency-95"
    assert o["onset_ts"] == "2024-01-23T04:49:42+00:00"
    out = B.to_ranker_output(r)
    assert out["status"] == "ok" and out["onset_ts"] == o["onset_ts"] and out["ranked"]
