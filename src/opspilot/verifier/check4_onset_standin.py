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
order; a missing value breaks a run) in [baseline_end, alert_ts + search_end_after_alert_s].
Only trusted/derived fields are read (M ts/entity/metric/value; B statistics).
"""
from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .record import CONFIG_PATH

ONSET_KEYS = ("mad_scale", "robust_z_k", "band_margin", "constant_min_abs_delta",
              "persistence_points", "search_end_after_alert_s")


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


def load_onset_config(path: Path | str = CONFIG_PATH) -> OnsetConfig:
    with open(path, "rb") as fh:
        sec = tomllib.load(fh).get("onset")
    if not isinstance(sec, dict):
        raise OnsetConfigError(f"{path}: missing [onset] table")
    if set(sec) != set(ONSET_KEYS):
        raise OnsetConfigError(f"{path}: [onset] must have exactly {list(ONSET_KEYS)}, got {sorted(sec)}")
    for k in ONSET_KEYS:
        v = sec[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise OnsetConfigError(f"{path}: [onset].{k} must be a finite number >= 0, got {v!r}")
    if not isinstance(sec["persistence_points"], int) or sec["persistence_points"] < 1:
        raise OnsetConfigError(f"{path}: [onset].persistence_points must be an integer >= 1")
    if sec["mad_scale"] <= 0:
        raise OnsetConfigError(f"{path}: [onset].mad_scale must be > 0")
    return OnsetConfig(**{k: sec[k] for k in ONSET_KEYS})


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
                 end: datetime, cfg: OnsetConfig) -> tuple[datetime, list[str]] | None:
    """points: (ts, value, evidence_id). Returns (onset ts, evidence IDs of the run) or None."""
    run: list[tuple[datetime, str]] = []
    for ts, x, eid in sorted((p for p in points if start <= p[0] <= end), key=lambda p: p[0]):
        if is_anomalous(x, b, cfg):
            run.append((ts, eid))
            if len(run) == cfg.persistence_points:
                return run[0][0], [b.evidence_id, *(e for _, e in run)]
        else:
            run = []
    return None


def service_onset(con, case_id: str, service: str, baseline_end: datetime, alert_ts: datetime,
                  cfg: OnsetConfig) -> dict:
    """Earliest onset over every metric of `service` that has a metric baseline.

    Returns {"status": "anomalous" | "normal" | "no_data", "onset": datetime | None,
    "signal": str | None, "evidence_ids": [...], "n_signals": int}.
    """
    start, end = baseline_end, alert_ts + timedelta(seconds=cfg.search_end_after_alert_s)
    rows = con.execute(
        "SELECT signal, median, mad, p05, p95, evidence_id FROM baselines "
        "WHERE case_id = ? AND entity = ? AND signal_type = 'metric' ORDER BY signal",
        [case_id, service]).fetchall()
    best = None
    n = 0
    for signal, median, mad, p05, p95, eid in rows:
        if None in (median, mad, p05, p95):
            continue
        pts = con.execute(
            "SELECT ts, value, evidence_id FROM metrics WHERE case_id = ? AND entity = ? "
            "AND entity_type = 'service' AND metric = ? AND ts BETWEEN ? AND ? ORDER BY ts, seq", [case_id, service, signal, start, end]).fetchall()
        if not pts:
            continue
        n += 1
        hit = detect_onset(pts, Baseline(service, signal, median, mad, p05, p95, eid), start, end, cfg)
        if hit and (best is None or (hit[0], signal) < (best[0], best[1])):
            best = (hit[0], signal, hit[1])
    if n == 0:
        return {"status": "no_data", "onset": None, "signal": None, "evidence_ids": [], "n_signals": 0}
    if best is None:
        return {"status": "normal", "onset": None, "signal": None, "evidence_ids": [], "n_signals": n}
    return {"status": "anomalous", "onset": best[0], "signal": best[1], "evidence_ids": best[2], "n_signals": n}
