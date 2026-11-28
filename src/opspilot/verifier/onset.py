"""Onset detector shared by checks 2, 3, 4 and 7 (task 1.6, owner Rohit).

Settings: configs/verifier.toml [onset], all PROVISIONAL (Rohit, 2026-11-11). Doc:
docs/verifier/CHECKS_2_3.md.

A point x of one signal is compared with that signal's baseline row (Pavani's `baselines`, B, window
[data_start, alert_ts - 30 s]) by the first rule that applies:

  robust_z   MAD > 0:             |x - median| / (mad_scale * MAD) > robust_z_k
  band       MAD = 0, p95 > p05:  x < p05 - band_margin * w  or  x > p95 + band_margin * w,  w = p95 - p05
  constant   MAD = 0, p95 = p05:  |x - median| > constant_min_abs_delta

A signal is never skipped. The onset is the timestamp of the first point of the first run of
`persistence_points` consecutive anomalous points (in time order, missing values break a run),
searched in [onset_search_start, alert_ts + search_end_after_alert_s]. onset_search_start is
"alert_ts - 15 s" (provisional): alert_ts is the injection time, so onsets well before it can't be
the fault.

Cut-off onsets (Adhi's PR #15 review, point 3): if the first run starts at the first point in the
window, the series was already anomalous when the window opened, so the true onset may be earlier
and is unknown. That signal is recorded as missing evidence ("onset cut off at window start"), not
as an onset. Not a tuned value: a logic rule, adopted from review.

A baseline row with a NULL or non-finite statistic is unusable and is recorded as missing evidence
(point 5). Points are read in (ts, seq) order, so ties at one timestamp are deterministic (point 4).
Persistence unit (task 2.2, check 5 design note docs/verifier/CHECK5_STRENGTHEN.md section 4): what
"consecutive" counts. "points" (the detector default, and the behaviour since #15): every stored point.
"distinct_samples": consecutive points with the same value are first collapsed into one sample, so a
value that is stored at 1 s points but held for several seconds counts once. Each check chooses its
own unit with an optional `persistence_unit` in its own section. Unset (the key absent, as for every check
until task 2.9; D5 rows say `unset`) means the detector default "points", i.e. current behaviour
(Rohit, 2026-11-24). The unit is not an [onset] key: OnsetConfig carries it, set per check with with_unit().
"samples_or_duration" (added 2026-11-26 for task 2.9, from a #78 finding: distinct_samples misses a series
that jumps to a level and stays there, one distinct value, while "points" passes brief blips): a run of
consecutive anomalous points qualifies when it holds `persistence_points` distinct samples (as
"distinct_samples") OR stays anomalous for at least T seconds, from its first point to its latest. T is the
check's own `persistence_duration_s` key, required with this unit and refused with any other (unset, i.e.
absent, until task 2.9; [NEEDS]). The onset is the run's first point, and the cut-off rule is unchanged.

Only trusted/derived store fields
are read (M ts/entity/metric/value, B statistics), so no untrusted text can count as proof.
"""
from __future__ import annotations

import math
import re
import tomllib
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

from .record import CONFIG_PATH

ONSET_KEYS = ("mad_scale", "robust_z_k", "band_margin", "constant_min_abs_delta",
              "persistence_points", "onset_search_start", "search_end_after_alert_s")
# What "consecutive" counts (module docstring). DEFAULT_PERSISTENCE_UNIT is the detector's behaviour
# since #15; a check whose persistence_unit is unset (key absent, [NEEDS] until task 2.9) uses it.
PERSISTENCE_UNITS = ("points", "distinct_samples", "samples_or_duration")
DEFAULT_PERSISTENCE_UNIT = "points"
# The optional per-check key. Absent = unset = DEFAULT_PERSISTENCE_UNIT (current behaviour).
PERSISTENCE_KEY = "persistence_unit"
# The unit that needs a duration, and the optional per-check key holding it (T, seconds; [NEEDS] until 2.9).
DURATION_UNIT = "samples_or_duration"
DURATION_KEY = "persistence_duration_s"
PERSISTENCE_KEYS = frozenset({PERSISTENCE_KEY, DURATION_KEY})   # the optional keys a check section may have
# "alert_ts - 15 s", "alert_ts + 0 s": the only form accepted (fail closed).
_START = re.compile(r"^alert_ts ([+-]) ([0-9]+(?:\.[0-9]+)?) s$")


class OnsetConfigError(ValueError):
    """configs/verifier.toml [onset] is missing or malformed."""


@dataclass(frozen=True)
class OnsetConfig:
    mad_scale: float
    robust_z_k: float
    band_margin: float
    constant_min_abs_delta: float
    persistence_points: int
    onset_search_start: str
    search_end_after_alert_s: float
    # Not an [onset] key: set per check from its own persistence_unit (with_unit), default "points".
    persistence_unit: str = DEFAULT_PERSISTENCE_UNIT
    # T for "samples_or_duration" (the check's persistence_duration_s); None with every other unit.
    persistence_duration_s: float | None = None

    def __post_init__(self):
        if self.persistence_unit not in PERSISTENCE_UNITS:
            raise OnsetConfigError(f"persistence_unit must be one of {list(PERSISTENCE_UNITS)}, "
                                   f"got {self.persistence_unit!r}")
        d = self.persistence_duration_s
        if self.persistence_unit == DURATION_UNIT:
            if not (_num(d) and d > 0):
                raise OnsetConfigError(f"persistence_unit {DURATION_UNIT!r} needs {DURATION_KEY}, a number of "
                                       f"seconds > 0, got {d!r}")
        elif d is not None:
            raise OnsetConfigError(f"{DURATION_KEY} is only used with persistence_unit {DURATION_UNIT!r}, "
                                   f"not {self.persistence_unit!r}")

    @property
    def search_start_offset_s(self) -> float:
        """onset_search_start as seconds relative to alert_ts (negative = before)."""
        sign, n = _START.match(self.onset_search_start).groups()
        return -float(n) if sign == "-" else float(n)


def _num(v) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def parse_onset_config(section: object, path: Path | str = CONFIG_PATH) -> OnsetConfig:
    if not isinstance(section, dict):
        raise OnsetConfigError(f"{path}: missing [onset] table")
    errs: list[str] = []
    if missing := [k for k in ONSET_KEYS if k not in section]:
        errs.append(f"[onset] is missing {missing}")
    if extra := sorted(set(section) - set(ONSET_KEYS)):
        errs.append(f"[onset] has unknown keys {extra}")
    if errs:
        raise OnsetConfigError(f"{path}: " + "; ".join(errs))
    for k in ("mad_scale", "robust_z_k"):
        if not (_num(section[k]) and section[k] > 0):
            errs.append(f"[onset].{k} must be a number > 0")
    for k in ("band_margin", "constant_min_abs_delta", "search_end_after_alert_s"):
        if not (_num(section[k]) and section[k] >= 0):
            errs.append(f"[onset].{k} must be a number >= 0")
    pp = section["persistence_points"]
    if not (isinstance(pp, int) and not isinstance(pp, bool) and pp >= 1):
        errs.append("[onset].persistence_points must be an integer >= 1")
    st = section["onset_search_start"]
    if not (isinstance(st, str) and _START.match(st)):
        errs.append(f'[onset].onset_search_start must look like "alert_ts - 15 s", got {st!r}')
    elif _num(section["search_end_after_alert_s"]):
        sign, n = _START.match(st).groups()
        if (-float(n) if sign == "-" else float(n)) >= section["search_end_after_alert_s"]:
            errs.append("[onset].onset_search_start must be before alert_ts + search_end_after_alert_s")
    if errs:
        raise OnsetConfigError(f"{path}: " + "; ".join(errs))
    return OnsetConfig(**{k: section[k] for k in ONSET_KEYS})


def parse_persistence_unit(section: dict, where: str) -> str:
    """A check's section -> the unit the detector uses. Key absent (unset) -> the default "points", current
    behaviour; a value present must be one of PERSISTENCE_UNITS (fail closed). `where` names the key."""
    if PERSISTENCE_KEY not in section:
        return DEFAULT_PERSISTENCE_UNIT
    value = section[PERSISTENCE_KEY]
    if value not in PERSISTENCE_UNITS:
        raise OnsetConfigError(f"{where} must be one of {list(PERSISTENCE_UNITS)} or absent (unset), got {value!r}")
    return value


def parse_persistence(section: dict, where: str) -> tuple[str, float | None]:
    """A check's section -> (unit, T). The unit as parse_persistence_unit; T is `persistence_duration_s`,
    required with "samples_or_duration" (a number > 0) and refused with any other unit, including unset
    (fail closed). `where` names the section, e.g. "[check2]"."""
    unit = parse_persistence_unit(section, f"{where}.{PERSISTENCE_KEY}")
    d = section.get(DURATION_KEY)
    if unit == DURATION_UNIT:
        if not (_num(d) and d > 0):
            raise OnsetConfigError(f"{where}.{PERSISTENCE_KEY} = {DURATION_UNIT!r} needs {where}.{DURATION_KEY}, "
                                   f"a number of seconds > 0, got {d!r}")
        return unit, float(d)
    if DURATION_KEY in section:
        raise OnsetConfigError(f"{where}.{DURATION_KEY} is only used with {PERSISTENCE_KEY} = {DURATION_UNIT!r}, "
                               f"not {unit!r}")
    return unit, None


def with_unit(cfg: OnsetConfig, unit: str, duration_s: float | None = None) -> OnsetConfig:
    """cfg with persistence_unit (and, for "samples_or_duration", its T) set: a check's resolved setting,
    from parse_persistence."""
    return replace(cfg, persistence_unit=unit, persistence_duration_s=duration_s)


def unit_name(cfg: OnsetConfig) -> str:
    """How reasons name the persistence unit: "points", "distinct samples", or
    "distinct samples (or T s continuously)"."""
    if cfg.persistence_unit == DURATION_UNIT:
        return f"distinct samples (or {cfg.persistence_duration_s:g} s continuously)"
    return cfg.persistence_unit.replace("_", " ")


def load_onset_config(path: Path | str = CONFIG_PATH) -> OnsetConfig:
    with open(path, "rb") as fh:
        return parse_onset_config(tomllib.load(fh).get("onset"), path)


# ---------------------------------------------------------------- data


@dataclass(frozen=True)
class Baseline:
    evidence_id: str
    entity: str
    signal: str
    median: float
    mad: float
    p05: float
    p95: float


@dataclass(frozen=True)
class Point:
    evidence_id: str
    ts: datetime
    value: float | None


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    def __str__(self) -> str:
        return f"[{self.start.isoformat()}, {self.end.isoformat()}]"


@dataclass(frozen=True)
class SignalData:
    """One signal of one service: its baseline row (None if missing) and its points in the window.
    baseline_problem: why the baseline is None when a row exists but is unusable (NULL statistic)."""
    baseline: Baseline | None
    points: tuple[Point, ...] = ()
    baseline_problem: str | None = None


@dataclass(frozen=True)
class Onset:
    entity: str
    signal: str
    ts: datetime
    rule: str
    evidence_ids: tuple[str, ...]  # baseline row, then the run's points
    cut_off: bool = False          # the run starts at the window's first point (true onset unknown)


def search_window(alert_ts: datetime, cfg: OnsetConfig) -> Window:
    """[alert_ts + search_start_offset_s, alert_ts + search_end_after_alert_s]."""
    return Window(alert_ts + timedelta(seconds=cfg.search_start_offset_s),
                  alert_ts + timedelta(seconds=cfg.search_end_after_alert_s))


# ---------------------------------------------------------------- detection


def anomaly_rule(b: Baseline) -> str:
    if b.mad > 0:
        return "robust_z"
    return "band" if b.p95 > b.p05 else "constant"


def is_anomalous(x: float | None, b: Baseline, cfg: OnsetConfig) -> bool:
    if x is None or not math.isfinite(x):
        return False
    rule = anomaly_rule(b)
    if rule == "robust_z":
        return abs(x - b.median) / (cfg.mad_scale * b.mad) > cfg.robust_z_k
    if rule == "band":
        w = b.p95 - b.p05
        return x < b.p05 - cfg.band_margin * w or x > b.p95 + cfg.band_margin * w
    return abs(x - b.median) > cfg.constant_min_abs_delta


DIRECTIONS = ("up", "down")


def on_side(x: float | None, b: Baseline, direction: str | None) -> bool:
    """True if x lies on `direction`'s side of the baseline median (always True without one)."""
    if direction is None:
        return True
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {DIRECTIONS} or None, got {direction!r}")
    return x is not None and (x > b.median if direction == "up" else x < b.median)


def detect_onset(points: tuple[Point, ...] | list[Point], baseline: Baseline, window: Window,
                 cfg: OnsetConfig, direction: str | None = None) -> Onset | None:
    """First run of persistence_points consecutive anomalous points inside the window ("distinct_samples":
    consecutive equal values are collapsed into one sample first, keeping the first point of each). With a
    direction ("up"/"down"), a point counts only if it is also on that side of the median
    (check 5's signatures); checks 2 and 3 pass none. cut_off is True when that run starts at the
    window's first point. The sort is stable, so points with the same ts keep the order they were
    read in (ts, seq)."""
    pts = sorted((p for p in points if window.start <= p.ts <= window.end), key=lambda p: p.ts)
    if cfg.persistence_unit == DURATION_UNIT:
        return _detect_samples_or_duration(pts, baseline, cfg, direction)
    if cfg.persistence_unit == "distinct_samples":
        pts = collapse_repeats(pts)
    run: list[Point] = []
    for p in pts:
        if is_anomalous(p.value, baseline, cfg) and on_side(p.value, baseline, direction):
            run.append(p)
            if len(run) == cfg.persistence_points:
                return Onset(baseline.entity, baseline.signal, run[0].ts, anomaly_rule(baseline),
                             (baseline.evidence_id, *(q.evidence_id for q in run)),
                             cut_off=run[0] is pts[0])
        else:
            run = []
    return None


def _detect_samples_or_duration(pts: list[Point], baseline: Baseline, cfg: OnsetConfig,
                                direction: str | None) -> Onset | None:
    """"samples_or_duration" on the window's points (sorted): walk runs of consecutive anomalous points;
    a run qualifies at the first point where it holds persistence_points distinct samples (consecutive
    equal values count once, exactly as "distinct_samples" counts them) or spans at least T seconds
    (latest point's ts - first point's ts >= persistence_duration_s). Evidence: the baseline row, then
    the first point of each distinct sample in the run, then (duration case) the point that reached T."""
    run: list[Point] = []
    samples: list[Point] = []
    for p in pts:
        if not (is_anomalous(p.value, baseline, cfg) and on_side(p.value, baseline, direction)):
            run, samples = [], []
            continue
        run.append(p)
        if not samples or p.value != samples[-1].value:
            samples.append(p)
        by_samples = len(samples) >= cfg.persistence_points
        by_time = (p.ts - run[0].ts).total_seconds() >= cfg.persistence_duration_s
        if by_samples or by_time:
            ids = [q.evidence_id for q in samples]
            if not by_samples and p is not samples[-1]:
                ids.append(p.evidence_id)
            return Onset(baseline.entity, baseline.signal, run[0].ts, anomaly_rule(baseline),
                         (baseline.evidence_id, *ids), cut_off=run[0] is pts[0])
    return None


def collapse_repeats(pts: list[Point]) -> list[Point]:
    """Consecutive points with the same value become one sample (its first point). None never equals a
    number, and consecutive Nones collapse too (they break a run either way)."""
    out: list[Point] = []
    for p in pts:
        if not out or p.value != out[-1].value:
            out.append(p)
    return out


@dataclass
class Scan:
    """Onsets over several signals of one service, plus what was missing or quiet."""
    entity: str
    onsets: list[Onset] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    quiet: list[str] = field(default_factory=list)       # data present, no onset
    cut_off: list[str] = field(default_factory=list)     # signals anomalous from the window's first point
    baseline_ids: list[str] = field(default_factory=list)

    @property
    def earliest(self) -> Onset | None:
        return min(self.onsets, key=lambda o: (o.ts, o.signal)) if self.onsets else None


def scan_signals(entity: str, data: dict[str, SignalData], window: Window, cfg: OnsetConfig,
                 directions: dict[str, str] | None = None) -> Scan:
    """Run detect_onset on each signal (in the given order), with its direction if given. A signal
    without a usable baseline, without points in the window, or whose onset is cut off by the
    window start is recorded as missing, never skipped silently."""
    s = Scan(entity)
    for signal, d in data.items():
        if d.baseline is None:
            s.missing.append(f"metric baseline for {entity} {signal}"
                             + (f" ({d.baseline_problem})" if d.baseline_problem else ""))
            continue
        s.baseline_ids.append(d.baseline.evidence_id)
        if not any(window.start <= p.ts <= window.end for p in d.points):
            s.missing.append(f"metric series for {entity} {signal} in {window}")
            continue
        onset = detect_onset(d.points, d.baseline, window, cfg, (directions or {}).get(signal))
        if onset is None:
            s.quiet.append(signal)
        elif onset.cut_off:
            s.cut_off.append(signal)
            s.missing.append(f"onset for {entity} {signal}: cut off at window start (anomalous from the "
                             f"first point in {window}; the true onset may be earlier)")
        else:
            s.onsets.append(onset)
    return s


def describe(o: Onset) -> str:
    return f"{o.signal} onset at {o.ts.isoformat()} ({o.rule} rule)"


# ---------------------------------------------------------------- store (read-only)


def load_case_times(con, case_id: str) -> dict | None:
    row = con.execute("SELECT alert_ts, baseline_end, symptom_service FROM cases WHERE case_id = ?",
                      [case_id]).fetchone()
    return None if row is None else {"alert_ts": row[0], "baseline_end": row[1], "symptom_service": row[2]}


_SERIES_SQL = {
    "metrics": "SELECT evidence_id, ts, value FROM metrics WHERE case_id = ? AND entity = ? "
               "AND entity_type = 'service' AND metric = ? AND ts BETWEEN ? AND ? ORDER BY ts, seq",
    "simple_metrics": "SELECT evidence_id, ts, value FROM simple_metrics WHERE case_id = ? AND entity = ? "
                      "AND metric = ? AND ts BETWEEN ? AND ? ORDER BY ts, seq",
}


def load_signal(con, case_id: str, entity: str, signal: str, window: Window,
                signal_type: str = "metric", table: str = "metrics") -> SignalData:
    """Baseline row (B, given signal_type) and points of one signal, read-only. table: 'metrics'
    (M, entity_type 'service'; checks 2-3) or 'simple_metrics' (K; check 5)."""
    if table not in _SERIES_SQL:
        raise ValueError(f"table must be one of {sorted(_SERIES_SQL)}, got {table!r}")
    rows = con.execute(
        "SELECT evidence_id, median, mad, p05, p95 FROM baselines "
        "WHERE case_id = ? AND entity = ? AND signal_type = ? AND signal = ?",
        [case_id, entity, signal_type, signal]).fetchall()
    if len(rows) > 1:
        raise ValueError(f"{case_id}: {len(rows)} baseline rows for {entity} {signal_type} {signal}")
    baseline, problem = None, None
    if rows:
        eid, *stats = rows[0]
        bad = [n for n, v in zip(("median", "mad", "p05", "p95"), stats, strict=True)
               if v is None or not math.isfinite(float(v))]
        if bad:
            problem = f"baseline row {eid} has NULL or non-finite {bad}"
        else:
            baseline = Baseline(eid, entity, signal, *(float(v) for v in stats))
    pts = con.execute(_SERIES_SQL[table], [case_id, entity, signal, window.start, window.end]).fetchall()
    return SignalData(baseline, tuple(Point(e, t, None if v is None else float(v)) for e, t, v in pts),
                      problem)
