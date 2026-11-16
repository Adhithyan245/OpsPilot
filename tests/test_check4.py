"""Check 4: propagation path, directed (task 2.1, PRE-GATE-1 PROTOTYPE; owner Rohit).

Unit tests use small hand-built edges, baselines and series; they test logic only and are not a
stand-in for benchmark data. Nothing here is tuned on any case. Store tests skip unless dev case
re2-tt-004 is ingested; no other case is used.
"""
import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from opspilot.agent.guards import SplitGuardError
from opspilot.ingest import config as ingest_config
from opspilot.verifier import check4 as C4
from opspilot.verifier import onset as O
from opspilot.verifier.check4 import (
    Check4ConfigError,
    check4,
    hop_signals_for,
    load_check4_config,
    run_check4,
)
from opspilot.verifier.record import CONFIG_PATH

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "verifier"
CASE = "re2-tt-004"
HAVE_CASE = (ingest_config.STORE_DIR / "cases" / f"case_id={CASE}").exists()
needs_case = pytest.mark.skipif(not HAVE_CASE, reason=f"{CASE} not ingested in the local store")
T0 = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def cfg():
    return load_check4_config()


@pytest.fixture(scope="module")
def ocfg():
    return O.load_onset_config()


def _diag(path, root=None, extra=()):
    return {"schema_version": "1.0.0", "case_id": CASE,
            "root_cause": {"service": root or path[0], "fault_type": "cpu", "confidence": 0.5},
            "claims": [{"claim_id": "c1", "type": "propagation_path", "service": path[0], "path": list(path),
                        "statement": "s", "evidence_ids": [f"{CASE}/E/1"]}, *extra]}


def _edges(*pairs, edge_type="call"):
    return [{"src": s, "dst": d, "edge_type": edge_type, "evidence_id": f"{CASE}/E/{i}"}
            for i, (s, d) in enumerate(pairs, 1)]


def _hop(status_by_service):
    def hop(s):
        st = status_by_service.get(s, "anomalous")
        return {"status": st, "onset": T0 if st == "anomalous" else None, "signal": "cpu" if st == "anomalous" else None,
                "evidence_ids": [f"{CASE}/B/{len(s)}"] if st == "anomalous" else [], "n_signals": 3}
    return hop


CASE_OK = {"has_traces": True, "symptom_service": "front"}


# ---------------------------------------------------------------- config


def test_committed_config(cfg, ocfg):
    assert cfg.edge_types == {"call", "entry_call"} and cfg.direction == "dst_to_src"
    assert (ocfg.robust_z_k, ocfg.mad_scale, ocfg.band_margin, ocfg.constant_min_abs_delta,
            ocfg.persistence_points, ocfg.search_end_after_alert_s) == (3.5, 1.4826, 0.5, 0.0, 5, 600)
    assert ocfg.search_start_offset_s == -15
    assert O.search_window(T0, ocfg) == O.Window(T0 - timedelta(seconds=15), T0 + timedelta(seconds=600))
    assert all(("latency" in x) or ("error" in x) for x in cfg.hop_signals) and cfg.root_cause_claimed_signals


@pytest.mark.parametrize("old, new, fragment", [
    ('edge_types = ["call", "entry_call"]', 'edge_types = ["call", "shared_host"]', "shared_host never counts"),
    ('direction = "dst_to_src"', 'direction = "src_to_dst"', "not implemented"),
    ('no_traces = "abstain"', 'no_traces = "fail"', "not implemented"),
])
def test_bad_check4_config_is_refused(tmp_path, old, new, fragment):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    p = tmp_path / "v.toml"
    p.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(Check4ConfigError, match=fragment):
        load_check4_config(p)


@pytest.mark.parametrize("old, new", [
    ("persistence_points = 5", "persistence_points = 0"),
    ('onset_search_start = "alert_ts - 15 s"', 'onset_search_start = "baseline_end"'),
    ('onset_search_start = "alert_ts - 15 s"', 'onset_search_start = "alert_ts + 900 s"'),   # after the search end
    ('onset_search_start = "alert_ts - 15 s"\n', ""),                                       # missing key
])
def test_bad_onset_config_is_refused(tmp_path, old, new):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "v.toml"
    p.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(O.OnsetConfigError):
        O.load_onset_config(p)


def test_hop_signals_root_cause_adds_claimed(cfg):
    d = _diag(["root", "front"], extra=[
        {"claim_id": "c2", "type": "anomaly", "service": "root", "signal": "disk-io", "statement": "s",
         "evidence_ids": [f"{CASE}/M/1"]},
        {"claim_id": "c3", "type": "anomaly", "service": "front", "signal": "cpu", "statement": "s",
         "evidence_ids": [f"{CASE}/M/2"]}])
    assert hop_signals_for("root", d, cfg) == [*cfg.hop_signals, "disk-io"]
    assert hop_signals_for("front", d, cfg) == list(cfg.hop_signals)       # only the root cause
    off = dataclasses.replace(cfg, root_cause_claimed_signals=False)
    assert hop_signals_for("root", d, off) == list(off.hop_signals)


# ---------------------------------------------------------------- the check (pure core)


def test_pass_on_directed_anomalous_path(cfg):
    # path root -> mid -> front; calls run front -> mid -> root
    r = check4(_diag(["root", "mid", "front"]), CASE_OK, _edges(("mid", "root"), ("front", "mid")), _hop({}), cfg)
    assert r.status == "pass" and f"{CASE}/E/1" in r.evidence_ids_used


def test_wrong_direction_fails(cfg):
    r = check4(_diag(["root", "front"]), CASE_OK, _edges(("root", "front")), _hop({}), cfg)
    assert r.status == "fail" and "no call/entry_call edge front -> root" in r.reason


def test_entry_call_counts(cfg):
    r = check4(_diag(["root", "front"]), CASE_OK, _edges(("front", "root"), edge_type="entry_call"), _hop({}), cfg)
    assert r.status == "pass"


def test_shared_host_never_counts(cfg):
    r = check4(_diag(["root", "front"]), CASE_OK, _edges(("front", "root"), edge_type="shared_host"), _hop({}), cfg)
    assert r.status == "fail"


@pytest.mark.parametrize("path, root", [(["other", "front"], "root"), (["root", "mid"], "root")])
def test_partial_path_alone_is_context_and_abstains(cfg, path, root):
    """Adhi's PR #16 point 5: only full paths (root cause -> symptom) are judged."""
    r = check4(_diag(path, root=root), CASE_OK, _edges(("front", "other"), ("mid", "root")), _hop({}), cfg)
    assert r.status == "abstain" and "partial path claim(s) c1 not judged" in r.reason
    assert r.missing_evidence == ["a propagation_path claim from root to front"]


def _path_claim(cid, path):
    return {"claim_id": cid, "type": "propagation_path", "service": path[0], "path": list(path),
            "statement": "s", "evidence_ids": [f"{CASE}/E/1"]}


def test_bad_partial_path_does_not_fail_a_good_full_path(cfg):
    d = _diag(["root", "front"], extra=[_path_claim("c2", ["root", "nowhere"])])
    r = check4(d, CASE_OK, _edges(("front", "root")), _hop({}), cfg)
    assert r.status == "pass" and "partial path claim(s) c2 not judged" in r.reason


def test_every_full_path_is_judged(cfg):
    d = _diag(["root", "front"], extra=[_path_claim("c2", ["root", "mid", "front"])])
    r = check4(d, CASE_OK, _edges(("front", "root")), _hop({}), cfg)      # c2's hops have no edges
    assert r.status == "fail" and "c2: hop root -> mid" in r.reason


def test_root_cause_is_the_symptom_is_not_applicable(cfg):
    """Adhi's point 1: no path to judge; abstain without missing evidence, with or without a path claim."""
    def boom(s):
        raise AssertionError("no hop should be evaluated")
    with_path = check4(_diag(["front", "x"], root="front"), CASE_OK, [], boom, cfg)
    no_path = check4(dict(_diag(["front", "x"], root="front"), claims=[]), CASE_OK, [], boom, cfg)
    for r in (with_path, no_path):
        assert r.status == "abstain" and "not applicable" in r.reason and r.missing_evidence == []


def test_non_anomalous_hop_fails(cfg):
    r = check4(_diag(["root", "mid", "front"]), CASE_OK, _edges(("mid", "root"), ("front", "mid")),
               _hop({"mid": "normal"}), cfg)
    assert r.status == "fail" and "mid shows no anomaly onset" in r.reason


def test_hop_without_data_abstains(cfg):
    r = check4(_diag(["root", "mid", "front"]), CASE_OK, _edges(("mid", "root"), ("front", "mid")),
               _hop({"mid": "no_data"}), cfg)
    assert r.status == "abstain" and len(r.missing_evidence) == 1
    assert r.missing_evidence[0].startswith("c1: a baselined series of ") and r.missing_evidence[0].endswith(" for mid")


def test_no_traces_is_not_applicable(cfg):
    def boom(s):
        raise AssertionError("no hop should be evaluated")
    r = check4(_diag(["root", "front"]), {"has_traces": False, "symptom_service": "front"}, [], boom, cfg)
    assert r.status == "abstain" and "not applicable" in r.reason and r.missing_evidence == []


def test_no_path_claim_abstains(cfg):
    d = _diag(["root", "front"])
    d["claims"][0]["type"] = "anomaly"
    r = check4(d, CASE_OK, [], _hop({}), cfg)
    assert r.status == "abstain" and "propagation_path" in r.missing_evidence[0]


# ---------------------------------------------------------------- guards and the real case


def test_non_dev_case_is_refused(cfg):
    with pytest.raises(SplitGuardError):
        run_check4("zz-made-up-case", {"case_id": "zz-made-up-case"}, cfg=cfg)


def _load(name):
    with open(FIX / f"{CASE}.{name}.json", encoding="utf-8") as fh:
        return json.load(fh)


@needs_case
def test_correct_fixture_observed(cfg):
    """OBSERVATION, not an expectation (Adhi's point 6): the result depends on the provisional [onset]
    settings and will change when they are retuned at task 2.9. Only the edges are asserted."""
    r = run_check4(CASE, _load("correct"), cfg=cfg)
    assert r.status in {"pass", "abstain", "fail"}
    assert f"{CASE}/E/64" in r.evidence_ids_used or r.status == "abstain"   # entry_call ts-ui-dashboard -> ts-order-service
    assert "no call/entry_call edge" not in r.reason


@needs_case
def test_wrong_service_fixture_edges_and_endpoints_hold(cfg):
    """Its path has real directed edges (E/46, E/67) and the right symptom, so check 4 can only fail
    it on the anomaly part. Observed 2026-11-11 with latency/error hop signals and the search from
    alert_ts - 15 s: pass (ts-route-service istio-latency-50 onset). Recorded as the vacuous-path
    finding for task 3.4; reported, not asserted, and nothing is tuned on this case."""
    r = run_check4(CASE, _load("wrong_service"), cfg=cfg)
    assert "no call/entry_call edge" not in r.reason and "symptom service" not in r.reason
    assert {f"{CASE}/E/46", f"{CASE}/E/67"} <= set(r.evidence_ids_used)


@needs_case
def test_check4_is_deterministic(cfg, ocfg):
    a = run_check4(CASE, _load("correct"), cfg=cfg, onset_cfg=ocfg)
    b = run_check4(CASE, _load("correct"), cfg=dataclasses.replace(cfg), onset_cfg=ocfg)
    assert a == b


# ---------------------------------------------------------------- hop_onset through the shared detector (onset.py)


def test_check4_uses_the_shared_detector():
    """The stand-in (PR #16) is gone; hop_onset goes through onset.load_signal + scan_signals."""
    import importlib.util
    import inspect
    assert importlib.util.find_spec("opspilot.verifier.check4_onset_standin") is None
    src = inspect.getsource(C4)
    assert "check4_onset_standin" not in src and "scan_signals" in inspect.getsource(C4.hop_onset)


@pytest.fixture
def mem_con():
    """In-memory DuckDB with only the columns onset.load_signal reads (logic test, not benchmark data)."""
    import duckdb
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    con.execute("CREATE TABLE baselines (case_id VARCHAR, entity VARCHAR, signal_type VARCHAR, signal VARCHAR, "
                "median DOUBLE, mad DOUBLE, p05 DOUBLE, p95 DOUBLE, evidence_id VARCHAR)")
    con.execute("CREATE TABLE metrics (case_id VARCHAR, seq BIGINT, ts TIMESTAMPTZ, entity VARCHAR, "
                "entity_type VARCHAR, metric VARCHAR, value DOUBLE, evidence_id VARCHAR)")
    return con


def _put(con, signal, values, *, mad=1.0, start=0, step=1, entity="svc"):
    con.execute("INSERT INTO baselines VALUES (?, ?, 'metric', ?, 10, ?, 8, 12, ?)",
                [CASE, entity, signal, mad, f"{CASE}/B/{signal}"])
    for i, v in enumerate(values):
        con.execute("INSERT INTO metrics VALUES (?, ?, ?, ?, 'service', ?, ?, ?)",
                    [CASE, i, T0 + timedelta(seconds=start + i * step), entity, signal, v, f"{CASE}/M/{signal}-{i}"])


ALERT = T0 + timedelta(seconds=15)           # window = [alert - 15 s, alert + 600 s] = [T0, ...]


def test_hop_cut_off_is_missing_evidence(mem_con, ocfg):
    _put(mem_con, "lat", [100.0] * 10)                      # anomalous from the window's first point
    h = C4.hop_onset(mem_con, CASE, "svc", ["lat"], ALERT, ocfg)
    assert h["status"] == "no_data" and "cut off at window start" in h["missing"][0]


def test_hop_real_onset_beats_a_cut_off_one(mem_con, ocfg):
    _put(mem_con, "lat", [100.0] * 10)
    _put(mem_con, "err", [10.0, 10.0] + [100.0] * 8)
    h = C4.hop_onset(mem_con, CASE, "svc", ["lat", "err"], ALERT, ocfg)
    assert h["status"] == "anomalous" and h["signal"] == "err" and len(h["missing"]) == 1


def test_hop_null_baseline_statistic_is_missing_evidence(mem_con, ocfg):
    _put(mem_con, "lat", [100.0] * 10, mad=None)
    h = C4.hop_onset(mem_con, CASE, "svc", ["lat"], ALERT, ocfg)
    assert h["status"] == "no_data" and "NULL or non-finite ['mad']" in h["missing"][0]


def test_hop_quiet_signals_are_normal(mem_con, ocfg):
    _put(mem_con, "lat", [10.0] * 10)
    h = C4.hop_onset(mem_con, CASE, "svc", ["lat"], ALERT, ocfg)
    assert h["status"] == "normal" and h["missing"] == []


def test_hop_judged_signal_count_and_evidence(mem_con, ocfg):
    """n_signals counts judged signals (quiet, onset or cut off), not missing ones; the onset's evidence
    IDs are the baseline row, then the run's points."""
    _put(mem_con, "lat", [10.0, 10.0] + [100.0] * 8)
    _put(mem_con, "err", [10.0] * 10)
    h = C4.hop_onset(mem_con, CASE, "svc", ["lat", "err", "absent"], ALERT, ocfg)
    assert h["status"] == "anomalous" and h["signal"] == "lat" and h["n_signals"] == 2
    assert h["onset"] == T0 + timedelta(seconds=2)
    assert h["evidence_ids"] == [f"{CASE}/B/lat", *(f"{CASE}/M/lat-{i}" for i in range(2, 2 + ocfg.persistence_points))]
    assert h["missing"] == ["metric baseline for svc absent"]


# ---------------------------------------------------------------- bad runs (Adhi's point 4)


def test_invalid_diagnosis_is_refused(cfg):
    d = _load("correct")
    for c in d["claims"]:
        if c["type"] == "propagation_path":
            del c["path"]
    with pytest.raises(ValueError, match="invalid diagnosis"):
        run_check4(CASE, d, cfg=cfg)


def test_cli_refuses_a_run_without_diagnosis(tmp_path, capsys):
    from opspilot.verifier.check4 import main
    run = tmp_path / "run.json"
    run.write_text(json.dumps({"record_type": "agent_run", "run_id": "r1", "status": "cost_limit", "diagnosis": None}))
    assert main(["--case", CASE, "--diagnosis", str(run)]) == 2
    assert "no diagnosis; nothing to check" in capsys.readouterr().err


def test_case_missing_from_store_abstains(cfg, mem_con):
    mem_con.execute("CREATE TABLE cases (case_id VARCHAR, has_traces BOOLEAN, symptom_service VARCHAR, alert_ts TIMESTAMPTZ)")
    r = run_check4(CASE, _load("correct"), con=mem_con, cfg=cfg)
    assert r.status == "abstain" and r.missing_evidence == [f"case {CASE} in the evidence store"]
