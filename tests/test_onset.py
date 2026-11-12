"""Shared onset detector (task 1.6). The series here are tiny HAND-WRITTEN test inputs for the
detector's rules, not stand-ins for RCAEval data (CLAUDE.md rule 0.4); no store is read."""
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from opspilot.verifier.onset import (
    Baseline,
    OnsetConfig,
    OnsetConfigError,
    Point,
    SignalData,
    Window,
    anomaly_rule,
    detect_onset,
    is_anomalous,
    load_onset_config,
    scan_signals,
    search_window,
)
from opspilot.verifier.record import CONFIG_PATH

T0 = datetime(2030, 1, 1, tzinfo=UTC)
CFG = OnsetConfig(mad_scale=1.4826, robust_z_k=3.5, band_margin=0.5, constant_min_abs_delta=0.0,
                  persistence_points=5, onset_search_start="alert_ts - 15 s", search_end_after_alert_s=600)
WIN = Window(T0, T0 + timedelta(seconds=60))


def b(median=10.0, mad=1.0, p05=8.0, p95=12.0, signal="s") -> Baseline:
    return Baseline("x-001/B/1", "svc", signal, median, mad, p05, p95)


def pts(values, start=0) -> list[Point]:
    return [Point(f"x-001/M/{start + i}", T0 + timedelta(seconds=start + i), v) for i, v in enumerate(values)]


def test_committed_onset_config():
    assert load_onset_config() == CFG


@pytest.mark.parametrize("edit, fragment", [
    ("robust_z_k = 3.5", "robust_z_k = 0"),
    ("persistence_points = 5", "persistence_points = 0"),
    ("persistence_points = 5", "persistence_points = 2.5"),
    ("band_margin = 0.5", "band_margin = -1"),
    ("mad_scale = 1.4826", "mad_scale = true"),
    ("search_end_after_alert_s = 600", "search_end_after_alert_s = 600\nextra = 1"),
    ("constant_min_abs_delta = 0.0\n", ""),
    ('onset_search_start = "alert_ts - 15 s"', 'onset_search_start = "baseline_end"'),
    ('onset_search_start = "alert_ts - 15 s"', 'onset_search_start = "alert_ts - 15s"'),
    ('onset_search_start = "alert_ts - 15 s"', 'onset_search_start = -15'),
    ('onset_search_start = "alert_ts - 15 s"', 'onset_search_start = "alert_ts + 600 s"'),  # not before the end
])
def test_bad_onset_config_refused(tmp_path: Path, edit, fragment):
    text = CONFIG_PATH.read_text()
    assert edit in text
    p = tmp_path / "v.toml"
    p.write_text(text.replace(edit, fragment))
    with pytest.raises(OnsetConfigError):
        load_onset_config(p)


def test_rule_selection():
    assert anomaly_rule(b(mad=1.0)) == "robust_z"
    assert anomaly_rule(b(mad=0.0, p05=8, p95=12)) == "band"
    assert anomaly_rule(b(mad=0.0, p05=10, p95=10)) == "constant"


def test_robust_z_threshold():
    base = b(median=10.0, mad=1.0)
    edge = 10.0 + 3.5 * 1.4826
    assert not is_anomalous(edge, base, CFG)          # equal to k: not above
    assert is_anomalous(edge + 1e-6, base, CFG)
    assert is_anomalous(10.0 - 3.5 * 1.4826 - 1e-6, base, CFG)  # two-sided


def test_band_fallback_when_mad_is_zero():
    base = b(median=10.0, mad=0.0, p05=8.0, p95=12.0)    # w = 4, margin 0.5 -> [6, 14]
    assert not is_anomalous(14.0, base, CFG) and not is_anomalous(6.0, base, CFG)
    assert is_anomalous(14.01, base, CFG) and is_anomalous(5.99, base, CFG)


def test_constant_baseline_any_change_counts():
    base = b(median=0.0, mad=0.0, p05=0.0, p95=0.0)
    assert not is_anomalous(0.0, base, CFG)
    assert is_anomalous(1e-9, base, CFG) and is_anomalous(-1e-9, base, CFG)


@pytest.mark.parametrize("v", [None, math.nan, math.inf])
def test_missing_values_are_not_anomalous(v):
    assert not is_anomalous(v, b(), CFG)


def test_persistence_four_points_do_not_count_five_do():
    base = b()
    assert detect_onset(pts([10, 50, 50, 50, 50, 10, 10]), base, WIN, CFG) is None
    o = detect_onset(pts([10, 50, 50, 50, 50, 10, 50, 50, 50, 50, 50, 10]), base, WIN, CFG)
    assert o is not None and o.ts == T0 + timedelta(seconds=6) and o.rule == "robust_z"
    assert o.evidence_ids == ("x-001/B/1", *(f"x-001/M/{i}" for i in range(6, 11)))


def test_missing_value_breaks_a_run():
    assert detect_onset(pts([50, 50, None, 50, 50, 50, 50]), b(), WIN, CFG) is None


def test_window_bounds_and_order():
    base = b()
    early = pts([50] * 5, start=-10)                           # before the window
    assert detect_onset(early, base, WIN, CFG) is None
    late = pts([50] * 5, start=61)                             # after the window
    assert detect_onset(late, base, WIN, CFG) is None
    shuffled = list(reversed(pts([50] * 5, start=56)))         # ends exactly at window end
    assert detect_onset(shuffled, base, WIN, CFG).ts == T0 + timedelta(seconds=56)


def test_search_window_starts_15_s_before_alert():
    alert = T0 + timedelta(seconds=30)
    w = search_window(alert, CFG)
    assert CFG.search_start_offset_s == -15
    assert w.start == alert - timedelta(seconds=15) and w.end == alert + timedelta(seconds=600)


@pytest.mark.parametrize("text, offset", [("alert_ts - 15 s", -15), ("alert_ts + 0 s", 0), ("alert_ts - 2.5 s", -2.5)])
def test_search_start_forms(text, offset):
    from dataclasses import replace
    assert replace(CFG, onset_search_start=text).search_start_offset_s == offset


def test_scan_never_skips_a_signal():
    data = {
        "hot": SignalData(b(signal="hot"), tuple(pts([10] + [50] * 5))),
        "quiet": SignalData(b(signal="quiet"), tuple(pts([10] * 5))),
        "no_baseline": SignalData(None, tuple(pts([50] * 5))),
        "no_points": SignalData(b(signal="no_points"), ()),
    }
    s = scan_signals("svc", data, WIN, CFG)
    assert [o.signal for o in s.onsets] == ["hot"] and s.quiet == ["quiet"]
    assert s.missing == ["metric baseline for svc no_baseline", f"metric series for svc no_points in {WIN}"]
    assert s.earliest.signal == "hot"


# ---------------------------------------------------------------- cut-off onsets (Adhi's PR #15 point 3)


def test_onset_at_the_windows_first_point_is_cut_off():
    base = b()
    cut = detect_onset(pts([50] * 5), base, WIN, CFG)           # anomalous from the first point
    assert cut is not None and cut.cut_off
    ok = detect_onset(pts([10] + [50] * 5), base, WIN, CFG)     # one normal point first
    assert ok is not None and not ok.cut_off and ok.ts == T0 + timedelta(seconds=1)
    # points before the window don't count: the window's first point is what matters
    assert detect_onset(pts([10] * 3, start=-3) + pts([50] * 5), base, WIN, CFG).cut_off


def test_scan_records_a_cut_off_onset_as_missing_not_as_an_onset():
    data = {"cut": SignalData(b(signal="cut"), tuple(pts([50] * 5))),
            "hot": SignalData(b(signal="hot"), tuple(pts([10] * 3 + [50] * 5)))}
    s = scan_signals("svc", data, WIN, CFG)
    assert [o.signal for o in s.onsets] == ["hot"] and s.cut_off == ["cut"]
    assert s.missing == [f"onset for svc cut: cut off at window start (anomalous from the first point in "
                         f"{WIN}; the true onset may be earlier)"]


def test_unusable_baseline_is_named_in_missing():
    s = scan_signals("svc", {"x": SignalData(None, tuple(pts([50] * 5)), "baseline row r has NULL or "
                                             "non-finite ['mad']")}, WIN, CFG)
    assert s.missing == ["metric baseline for svc x (baseline row r has NULL or non-finite ['mad'])"]


# ---------------------------------------------------------------- load_signal on a tiny in-memory store


def _mini_store(baseline_row, metric_rows):
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute("CREATE TABLE baselines (case_id VARCHAR, entity VARCHAR, signal_type VARCHAR, signal VARCHAR, "
                "evidence_id VARCHAR, median DOUBLE, mad DOUBLE, p05 DOUBLE, p95 DOUBLE)")
    con.execute("CREATE TABLE metrics (case_id VARCHAR, entity VARCHAR, entity_type VARCHAR, metric VARCHAR, "
                "evidence_id VARCHAR, ts TIMESTAMPTZ, seq BIGINT, value DOUBLE)")
    if baseline_row:
        con.execute("INSERT INTO baselines VALUES ('x-001', 'svc', 'metric', 's', ?, ?, ?, ?, ?)", baseline_row)
    for r in metric_rows:
        con.execute("INSERT INTO metrics VALUES ('x-001', 'svc', 'service', 's', ?, ?, ?, ?)", r)
    return con


def test_load_signal_orders_ties_by_seq():
    from opspilot.verifier.onset import load_signal
    t = T0 + timedelta(seconds=5)
    # inserted out of seq order, same ts: the read must come back in seq order (rule 7.6)
    con = _mini_store(("x-001/B/1", 10, 1, 8, 12), [("x-001/M/9", t, 9, 1.0), ("x-001/M/3", t, 3, 2.0),
                                                    ("x-001/M/5", t, 5, 3.0)])
    got = load_signal(con, "x-001", "svc", "s", WIN)
    assert [p.evidence_id for p in got.points] == ["x-001/M/3", "x-001/M/5", "x-001/M/9"]


def test_load_signal_null_baseline_statistic_is_missing_not_a_crash():
    from opspilot.verifier.onset import load_signal
    con = _mini_store(("x-001/B/1", 10, None, 8, 12), [("x-001/M/1", T0, 1, 50.0)])
    got = load_signal(con, "x-001", "svc", "s", WIN)
    assert got.baseline is None and got.baseline_problem == "baseline row x-001/B/1 has NULL or non-finite ['mad']"
    assert len(got.points) == 1
