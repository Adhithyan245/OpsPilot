"""STAND-IN onset detector for check 4 (owner Rohit). DELETE when the shared one is on dev.

The real detector is `opspilot.verifier.onset` (checks 2-3, branch rohit/check2-3, not on dev on
2026-11-11). This module implements the same rules with the same configs/verifier.toml [onset]
keys and values, so check 4 can run now. To swap: point `check4.hop_onset` at
`onset.scan_signals` (or equivalent) and delete this file. Nothing here was tuned on any case.

A point x is compared with its signal's baseline (Pavani's B row) by the first rule that applies:
  robust_z  MAD > 0:            |x - median| / (mad_scale * MAD) > robust_z_k
  band      MAD = 0, p95 > p05: x outside [p05 - band_margin * w, p95 + band_margin * w], w = p95 - p05
  constant  MAD = 0, p95 = p05: |x - median| > constant_min_abs_delta
Onset = first point of the first run of persistence_points consecutive anomalous points (time
order; a missing value breaks a run) in [alert_ts + onset_search_start.offset_s, alert_ts + search_end_after_alert_s].
Aligned with onset.py's PR #15 fixes (2026-11-11): cut-off onsets are missing evidence, points are
taken in (ts, seq) order, and a NULL / non-finite baseline statistic is missing evidence; mad_scale and
robust_z_k must be > 0. Only trusted/derived fields are read (M ts/entity/metric/value; B statistics).
"""
from __future__ import annotations

import math
import re
import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .record import CONFIG_PATH

ONSET_KEYS = ("mad_scale", "robust_z_k", "band_margin", "constant_min_abs_delta",
              "persistence_points", "onset_search_start", "search_end_after_alert_s")
_NUMERIC_KEYS = tuple(k for k in ONSET_KEYS if k != "onset_search_start")
# Same accepted form as the shared onset.py: "alert_ts - 15 s" or "alert_ts + 0 s" (fail closed).
_START = re.compile(r"^alert_ts ([+-]) ([0-9]+(?:\.[0-9]+)?) s$")


class OnsetConfigError(ValueError):
    pass


@dataclass(frozen=True)
class OnsetConfig:
    mad_scale: float
    robust_z_k: float
    band_margin: float
    constant_min_abs_delta: float
    persistence_points: int
    search_end_after_alert_s: float
    search_start_offset_s: float     # parsed from onset_search_start, e.g. "alert_ts - 15 s" -> -15

    def window(self, alert_ts: datetime) -> tuple[datetime, datetime]:
        return (alert_ts + timedelta(seconds=self.search_start_offset_s),
                alert_ts + timedelta(seconds=self.search_end_after_alert_s))


def load_onset_config(path: Path | str = CONFIG_PATH) -> OnsetConfig:
    with open(path, "rb") as fh:
        sec = tomllib.load(fh).get("onset")
    if not isinstance(sec, dict):
        raise OnsetConfigError(f"{path}: missing [onset] table")
    if set(sec) != set(ONSET_KEYS):
        raise OnsetConfigError(f"{path}: [onset] must have exactly {list(ONSET_KEYS)}, got {sorted(sec)}")
    # Same bounds as onset.py (PR #15): mad_scale and robust_z_k > 0; the others >= 0.
    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    for k in ("mad_scale", "robust_z_k"):
        if not (num(sec[k]) and sec[k] > 0):
            raise OnsetConfigError(f"{path}: [onset].{k} must be a number > 0, got {sec[k]!r}")
    for k in ("band_margin", "constant_min_abs_delta", "search_end_after_alert_s"):
        if not (num(sec[k]) and sec[k] >= 0):
            raise OnsetConfigError(f"{path}: [onset].{k} must be a number >= 0, got {sec[k]!r}")
    pp = sec["persistence_points"]
    if not (isinstance(pp, int) and not isinstance(pp, bool) and pp >= 1):
        raise OnsetConfigError(f"{path}: [onset].persistence_points must be an integer >= 1")
    st = sec["onset_search_start"]
    m = _START.match(st) if isinstance(st, str) else None
    off = None if m is None else (-float(m.group(2)) if m.group(1) == "-" else float(m.group(2)))
    if off is None or off >= sec["search_end_after_alert_s"]:
        raise OnsetConfigError(f'{path}: [onset].onset_search_start must look like "alert_ts - 15 s" and be '
                               f"before alert_ts + search_end_after_alert_s, got {st!r}")
    return OnsetConfig(**{k: sec[k] for k in _NUMERIC_KEYS}, search_start_offset_s=off)


@dataclass(frozen=True)
class Baseline:
    entity: str
    signal: str
    median: float
    mad: float
    p05: float
    p95: float
    evidence_id: str


def is_anomalous(x: float | None, b: Baseline, cfg: OnsetConfig) -> bool:
    if x is None or not math.isfinite(x):
        return False
    if b.mad > 0:
        return abs(x - b.median) / (cfg.mad_scale * b.mad) > cfg.robust_z_k
    if b.p95 > b.p05:
        w = b.p95 - b.p05
        return x < b.p05 - cfg.band_margin * w or x > b.p95 + cfg.band_margin * w
    return abs(x - b.median) > cfg.constant_min_abs_delta


def detect_onset(points: list[tuple[datetime, float | None, str]], b: Baseline, start: datetime,
                 end: datetime, cfg: OnsetConfig) -> tuple[datetime, list[str], bool] | None:
    """points: (ts, value, evidence_id), read in (ts, seq) order. Returns (onset ts, evidence IDs of
    the run, cut_off) or None. The sort is stable, so points with the same ts keep their (ts, seq)
    order (onset.py, PR #15 point 4). cut_off is True when the run starts at the window's first
    point: the series was already anomalous when the window opened, so the true onset is unknown."""
    pts = sorted((p for p in points if start <= p[0] <= end), key=lambda p: p[0])
    run: list[tuple[datetime, str, int]] = []
    for i, (ts, x, eid) in enumerate(pts):
        if is_anomalous(x, b, cfg):
            run.append((ts, eid, i))
            if len(run) == cfg.persistence_points:
                return run[0][0], [b.evidence_id, *(e for _, e, _ in run)], run[0][2] == 0
        else:
            run = []
    return None


def service_onset(con, case_id: str, service: str, alert_ts: datetime, cfg: OnsetConfig,
                  signals: list[str]) -> dict:
    """Earliest real onset over `signals` of `service`, following onset.py (PR #15):
      - a signal whose baseline row is missing, or has a NULL / non-finite statistic, or that has no
        points in the window, is missing evidence (never skipped silently);
      - a signal whose first anomalous run starts at the window's first point is "cut off": missing
        evidence, not an onset.
    Returns {"status", "onset", "signal", "evidence_ids", "n_signals", "missing"}:
      anomalous  at least one signal has a real (not cut-off) onset;
      normal     every requested signal was judged (baseline + data) and none has an onset;
      no_data    otherwise: nothing real, and something missing or cut off (can't judge).
    """
    start, end = cfg.window(alert_ts)
    rows = {r[0]: r for r in con.execute(
        "SELECT signal, median, mad, p05, p95, evidence_id FROM baselines "
        "WHERE case_id = ? AND entity = ? AND signal_type = 'metric' AND list_contains(?, signal)",
        [case_id, service, list(signals)]).fetchall()}
    best, n, missing = None, 0, []
    for signal in signals:
        row = rows.get(signal)
        if row is None:
            missing.append(f"metric baseline for {service} {signal}")
            continue
        _, median, mad, p05, p95, eid = row
        bad = [k for k, v in zip(("median", "mad", "p05", "p95"), (median, mad, p05, p95), strict=True)
               if v is None or not math.isfinite(float(v))]
        if bad:
            missing.append(f"usable baseline for {service} {signal} (row {eid} has NULL or non-finite {bad})")
            continue
        pts = con.execute(
            "SELECT ts, value, evidence_id FROM metrics WHERE case_id = ? AND entity = ? "
            "AND entity_type = 'service' AND metric = ? AND ts BETWEEN ? AND ? ORDER BY ts, seq",
            [case_id, service, signal, start, end]).fetchall()
        if not pts:
            missing.append(f"metric series for {service} {signal} in [{start.isoformat()}, {end.isoformat()}]")
            continue
        n += 1
        hit = detect_onset(pts, Baseline(service, signal, float(median), float(mad), float(p05), float(p95), eid),
                           start, end, cfg)
        if hit is None:
            continue
        if hit[2]:
            missing.append(f"onset for {service} {signal}: cut off at window start (anomalous from the "
                           f"window's first point, {start.isoformat()})")
        elif best is None or (hit[0], signal) < (best[0], best[1]):
            best = (hit[0], signal, hit[1])
    base = {"n_signals": n, "missing": missing}
    if best is not None:
        return {"status": "anomalous", "onset": best[0], "signal": best[1], "evidence_ids": best[2], **base}
    if not missing:
        return {"status": "normal", "onset": None, "signal": None, "evidence_ids": [], **base}
    return {"status": "no_data", "onset": None, "signal": None, "evidence_ids": [], **base}
