"""Case onset for the `baro_onset` BARO variant (task 3.3 prep, owner Rohit; decision D9 (d)).

RCAEval's `baro()` has no onset detection of its own: it splits normal from anomalous rows at the
time it is given (baro_filter_plan.md Q7h). The main BARO arm gives it `cases.alert_ts`. D9 (d) says
task 3.3 uses the shared onset detector (`onset.py`) as BARO's onset source instead. D9 does not say
how the detector's per-signal onsets become ONE case onset, so this module fixes that rule. It is a
behaviour rule in code, listed under D5 "Behaviour rules in code" (PROVISIONAL until M2). Revised
2026-11-22 on PR #60, before task 3.3 ran (Adhi agreed, Pavani no objection; confirmed by Sonika on
#60, 2026-11-22), from "any cut-off signal -> error" to "earliest clean onset", on Pavani's onset-step count
(80 non-reserved, non-pilot dev cases: 12 of 13 cut-off cases had another clean symptom signal):

  signals      [check3] symptom_signals of `cases.symptom_service`, scanned exactly as check 3's
               symptom side: metric baselines (B) and series (M), [onset] settings and search window.
  ok           the case onset is the EARLIEST CLEAN onset among those signals. A signal whose onset is
               cut off at the window start (anomalous from the first point, true onset unknown) is
               skipped, as is a signal with no usable baseline or no points; both stay listed in the
               onset block's missing_evidence.
  no_onset     every symptom signal has a baseline and points in the window, none is cut off and none
               shows an onset -> ranker output status "no_anomaly".
  cut_off      no clean onset, and at least one signal is cut off (the others quiet or missing)
               -> the ranking abstains (ranker output status "error").
  no_data      no clean onset, none cut off, and some signal has no usable baseline or points (or there
               is no symptom service / alert_ts) -> status "error".
  A quiet signal next to a cut-off or missing one is not "no anomaly": a cut-off signal is anomalous and
  a missing one is unknown, so that mix is an error, not no_anomaly (Rohit, 2026-11-22).
  Never a fallback to alert_ts: that would mix the two arms silently.

Read-only; one case per call. Uses no labels (symptom_service is the alerting service, which the
agent's alert names too) and makes no paid calls.
"""
from __future__ import annotations

import math
from datetime import UTC
from pathlib import Path

from .check3 import Check3Config, load_check3_config
from .onset import (
    DEFAULT_PERSISTENCE_UNIT,
    Scan,
    SignalData,
    Window,
    describe,
    load_case_times,
    load_signal,
    scan_signals,
    search_window,
    with_unit,
)
from .record import CONFIG_PATH

VARIANT = "baro_onset"
STATUSES = ("ok", "cut_off", "no_onset", "no_data")


def _iso(ts) -> str:
    return ts.astimezone(UTC).isoformat()


def case_onset_from_scan(scan: Scan, signals: list[str], window: Window) -> dict:
    """Pure rule (module docstring) on check 3's symptom-side scan."""
    base = {"service": scan.entity, "signals": list(signals), "window": str(window),
            "cut_off_signals": list(scan.cut_off), "quiet_signals": list(scan.quiet),
            "baseline_evidence_ids": list(scan.baseline_ids), "missing_evidence": list(scan.missing),
            "onset_ts": None, "onset_unix": None, "signal": None, "rule": None, "evidence_ids": []}
    o = scan.earliest   # scan.onsets holds clean onsets only: cut-off signals are in scan.cut_off
    if o is not None:
        skipped = f"; skipped (cut off at the window start): {scan.cut_off}" if scan.cut_off else ""
        return {**base, "status": "ok", "onset_ts": _iso(o.ts), "onset_unix": math.floor(o.ts.timestamp()),
                "signal": o.signal, "rule": o.rule, "evidence_ids": list(o.evidence_ids),
                "reason": f"symptom {scan.entity}: earliest clean onset: {describe(o)}{skipped}"}
    if scan.quiet and not scan.missing:   # scan.missing also lists cut-off signals
        return {**base, "status": "no_onset",
                "reason": f"no onset on symptom service {scan.entity} (signals {list(signals)}) in {window}: "
                          f"data present, no onset"}
    gap = (f"no clean onset on symptom service {scan.entity} (signals {list(signals)}) in {window}: "
           f"cut off {scan.cut_off}, quiet {scan.quiet}, without usable data "
           f"{[x for x in signals if x not in scan.cut_off and x not in scan.quiet]}")
    return {**base, "status": "cut_off" if scan.cut_off else "no_data",
            "reason": f"{gap}; no fallback to alert_ts",
            "missing_evidence": [(f"symptom onset for {scan.entity} (signals {list(signals)}) in {window}: "
                                  "no clean onset"), *scan.missing]}


def case_onset(symptom_service: str, data: dict[str, SignalData], window: Window, cfg: Check3Config) -> dict:
    """Check 3's symptom-side scan (as check3.check3, but always with the detector's default persistence unit),
    then the rule."""
    sigs = list(cfg.symptom_signals)
    scan = scan_signals(symptom_service, {s: data.get(s, SignalData(None)) for s in sigs}, window,
                        # The D5-confirmed rule uses the [onset] settings; it has no persistence_unit of its own
                        # and stays on the detector default until the team decides otherwise (task 2.9).
                        with_unit(cfg.check2.onset, DEFAULT_PERSISTENCE_UNIT))
    return case_onset_from_scan(scan, sigs, window)


def load_case_onset(con, case_id: str, cfg: Check3Config | None = None,
                    config_path: Path | str = CONFIG_PATH) -> dict:
    """The case onset of ONE case from the store (read-only), as check3.run_check3 loads the symptom side."""
    cfg = cfg or load_check3_config(config_path)
    times = load_case_times(con, case_id)
    if times is None or times["alert_ts"] is None:
        what = "case not in the evidence store" if times is None else "cases.alert_ts is null"
        return {"status": "no_data", "reason": f"{case_id}: {what}", "service": None,
                "signals": list(cfg.symptom_signals), "window": None, "cut_off_signals": [], "quiet_signals": [],
                "baseline_evidence_ids": [], "missing_evidence": [f"cases.alert_ts for {case_id}"],
                "onset_ts": None, "onset_unix": None, "signal": None, "rule": None, "evidence_ids": []}
    window = search_window(times["alert_ts"], cfg.check2.onset)
    sym = times["symptom_service"]
    if not sym:
        return {"status": "no_data", "reason": f"{case_id}: cases.symptom_service is null", "service": None,
                "signals": list(cfg.symptom_signals), "window": str(window), "cut_off_signals": [],
                "quiet_signals": [], "baseline_evidence_ids": [],
                "missing_evidence": [f"cases.symptom_service for {case_id}"],
                "onset_ts": None, "onset_unix": None, "signal": None, "rule": None, "evidence_ids": []}
    st = cfg.check2.signal_type
    data = {s: load_signal(con, case_id, sym, s, window, st) for s in cfg.symptom_signals}
    return case_onset(sym, data, window, cfg)
