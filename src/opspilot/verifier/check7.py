"""Check 7: second source agrees (task 2.2; owner Rohit). PRE-GATE-1 PROTOTYPE.

The plan puts task 2.2 after Gate 1 (Stage 2); rule G1c may reorder or change it. Built early at
Rohit's request, 2026-11-11. Definition: DRAFT, docs/verifier/check_definitions_draft.md "Check 7";
Q6 answered provisionally. Rules: configs/verifier.toml [check7] and the shared [onset] detector
(onset.py, checks 2-3). Every value PROVISIONAL.

The root cause (root_cause.service) is "supported" by a signal family when one of the family's
configured signals shows an [onset] onset in the shared search window. Families:

  metrics  M rows of [check7] metric_signals (+ the root cause's claimed signals), vs their metric
           baselines. simple_metrics (K) has no baselines in the store and is not used.
  spans    span_latency_us: each span's duration vs the per-span baseline; span_error_rate: error
           spans per rate bin vs its baseline. is_error is derived from the trusted status code.
  logs     log_rate: log lines per rate bin vs its baseline, from trusted ts/service only.
           Untrusted fields (message, template, parsed level) are never read.

Baselines (B) are the reference, not a separate source. Rate bins use ingest's RATE_BIN_S, as the
baselines do; only bins fully inside the window are used.

abstain  fewer than min_families families exist for this case and service (a family exists when
         the case has that source and the service has a baselined series of one of its signals
         in the window; e.g. Sock Shop has no spans), or exactly one family supports
         ([check7] one_supporting).
fail     at least min_families families exist and none supports ([check7] none_supporting).
pass     at least min_families families support.
The verifier finds the second source in the store itself; the agent needn't have cited it.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .onset import (
    Baseline,
    OnsetConfig,
    Point,
    Window,
    detect_onset,
    load_onset_config,
    search_window,
)
from .record import CONFIG_PATH, CheckResult, config_hash

FAMILIES = ("metrics", "spans", "logs")
_SPAN_SIGNALS = {"span_latency_us", "span_error_rate"}
_LOG_SIGNALS = {"log_rate"}           # log_error_rate uses the untrusted `level`: never allowed


class Check7ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Check7Config:
    metric_signals: tuple[str, ...]
    root_cause_claimed_signals: bool
    span_signals: tuple[str, ...]
    log_signals: tuple[str, ...]
    min_families: int
    one_supporting: str
    none_supporting: str
    config_sha256: str


def load_check7_config(path: Path = CONFIG_PATH) -> Check7Config:
    with open(path, "rb") as fh:
        c = tomllib.load(fh).get("check7")
    if not isinstance(c, dict):
        raise Check7ConfigError(f"{path}: missing [check7] table")
    keys = {"metric_signals", "root_cause_claimed_signals", "span_signals", "log_signals", "min_families",
            "one_supporting", "none_supporting"}
    if set(c) != keys:
        raise Check7ConfigError(f"{path}: [check7] must have exactly {sorted(keys)}, got {sorted(c)}")
    errs = []

    def names(k, allowed=None):
        v = c[k]
        if not (isinstance(v, list) and v and all(isinstance(x, str) and x for x in v) and len(set(v)) == len(v)):
            errs.append(f"{k} must be a non-empty list of distinct names, got {v!r}")
        elif allowed is not None and not set(v) <= allowed:
            errs.append(f"{k} {sorted(set(v) - allowed)} not allowed (allowed: {sorted(allowed)}; "
                        "log_error_rate uses the untrusted `level` field)")
    names("metric_signals")
    names("span_signals", _SPAN_SIGNALS)
    names("log_signals", _LOG_SIGNALS)
    if not isinstance(c["root_cause_claimed_signals"], bool):
        errs.append("root_cause_claimed_signals must be true or false")
    mf = c["min_families"]
    if isinstance(mf, bool) or not isinstance(mf, int) or not 2 <= mf <= len(FAMILIES):
        errs.append(f"min_families must be an integer from 2 to {len(FAMILIES)}, got {mf!r}")
    if c["one_supporting"] not in {"abstain", "fail"}:
        errs.append("one_supporting must be 'abstain' or 'fail'")
    if c["none_supporting"] not in {"abstain", "fail"}:
        errs.append("none_supporting must be 'abstain' or 'fail'")
    if errs:
        raise Check7ConfigError(f"{path}: [check7]: " + "; ".join(errs))
    return Check7Config(tuple(c["metric_signals"]), c["root_cause_claimed_signals"], tuple(c["span_signals"]),
                        tuple(c["log_signals"]), mf, c["one_supporting"], c["none_supporting"], config_hash(path))


def metric_signals_for(diagnosis: dict, cfg: Check7Config) -> list[str]:
    out = list(cfg.metric_signals)
    root = diagnosis["root_cause"]["service"]
    if cfg.root_cause_claimed_signals:
        for c in diagnosis.get("claims") or []:
            if c.get("type") == "anomaly" and c.get("service") == root and c.get("signal") and c["signal"] not in out:
                out.append(c["signal"])
    return out


# ---------------------------------------------------------------- pure core


@dataclass(frozen=True)
class Series:
    """One signal of one family: its baseline (None if missing) and its points in the window."""
    family: str
    signal: str
    baseline: Baseline | None
    points: tuple[Point, ...]


def check7(diagnosis: dict, series: list[Series], sources: dict[str, bool], window: Window,
           onset_cfg: OnsetConfig, cfg: Check7Config) -> CheckResult:
    """Pure core. `sources[family]` says whether the case has that source at all (cases.has_*)."""
    root = diagnosis["root_cause"]["service"]
    exists, support, used = {}, {}, []
    for fam in FAMILIES:
        fam_series = [s for s in series if s.family == fam]
        judged = [s for s in fam_series if s.baseline is not None and any(window.start <= p.ts <= window.end
                                                                         for p in s.points)]
        exists[fam] = sources.get(fam, False) and bool(judged)
        if not exists[fam]:
            continue
        onsets = [o for s in judged if (o := detect_onset(s.points, s.baseline, window, onset_cfg))]
        if onsets:
            first = min(onsets, key=lambda o: (o.ts, o.signal))
            support[fam] = f"{fam}: {first.signal} onset {first.ts.isoformat()} ({first.rule})"
            used.extend(e for e in first.evidence_ids if e)

    have = [f for f in FAMILIES if exists[f]]
    lacking_source = [f for f in FAMILIES if not sources.get(f, False)]
    no_data = [f for f in FAMILIES if sources.get(f, False) and not exists[f]]
    note = (f"; no {', '.join(lacking_source)} in this case" if lacking_source else "")

    def res(status, reason, missing=()):
        return CheckResult(check_id="check7", status=status, reason=reason,
                           evidence_ids_used=list(dict.fromkeys(used)), missing_evidence=list(missing))

    if len(have) < cfg.min_families:
        return res("abstain", f"only {len(have)} signal family/families can be judged for {root} "
                              f"({', '.join(have) or 'none'}), fewer than {cfg.min_families}{note}",
                   [f"a baselined {f} series for {root} in {window}" for f in no_data])
    if len(support) >= cfg.min_families:
        return res("pass", f"{len(support)} families support {root}: " + "; ".join(support.values()))
    quiet = [f for f in have if f not in support]
    if support:
        reason = (f"only one family supports {root} ({next(iter(support.values()))}); "
                  f"{', '.join(quiet)} judged and quiet{note}")
        return res(cfg.one_supporting, reason,
                   [f"an onset in {f} for {root}" for f in quiet] if cfg.one_supporting == "abstain" else [])
    reason = f"none of the {len(have)} judged families ({', '.join(have)}) shows an onset for {root}{note}"
    return res(cfg.none_supporting, reason,
               [f"an onset in {f} for {root}" for f in have] if cfg.none_supporting == "abstain" else [])


# ---------------------------------------------------------------- store (read-only)


def _baseline(con, case_id, entity, signal_type, signal) -> Baseline | None:
    rows = con.execute("SELECT evidence_id, median, mad, p05, p95 FROM baselines WHERE case_id = ? AND entity = ? "
                       "AND signal_type = ? AND signal = ?", [case_id, entity, signal_type, signal]).fetchall()
    if len(rows) > 1:
        raise ValueError(f"{case_id}: {len(rows)} baseline rows for {entity} {signal_type} {signal}")
    if not rows or None in rows[0][1:]:
        return None
    eid, median, mad, p05, p95 = rows[0]
    label = signal_type if signal == "all" else signal      # e.g. span_latency_us, not 'all'
    return Baseline(eid, entity, label, float(median), float(mad), float(p05), float(p95))


def rate_points(rows: list[tuple[datetime, str]], window: Window, bin_s: int) -> tuple[Point, ...]:
    """Counts per bin_s bin (aligned like ingest's rate series: floored timestamps), zero-filled,
    only bins fully inside the window. A bin's evidence ID is its first row's ('' when empty)."""
    first = (window.start.timestamp() // bin_s) * bin_s
    t = datetime.fromtimestamp(first, tz=window.start.tzinfo)
    if t < window.start:
        t += timedelta(seconds=bin_s)
    counts: dict[datetime, list] = {}
    for ts, eid in rows:
        b = datetime.fromtimestamp((ts.timestamp() // bin_s) * bin_s, tz=ts.tzinfo)
        counts.setdefault(b, []).append(eid)
    out = []
    while t + timedelta(seconds=bin_s) <= window.end:
        ids = counts.get(t, [])
        out.append(Point(ids[0] if ids else "", t, float(len(ids))))
        t += timedelta(seconds=bin_s)
    return tuple(out)


def load_series(con, case_id: str, diagnosis: dict, window: Window, cfg: Check7Config, bin_s: int) -> list[Series]:
    root = diagnosis["root_cause"]["service"]
    out = []
    for sig in metric_signals_for(diagnosis, cfg):
        pts = con.execute("SELECT evidence_id, ts, value FROM metrics WHERE case_id = ? AND entity = ? "
                          "AND entity_type = 'service' AND metric = ? AND ts BETWEEN ? AND ? ORDER BY ts, seq",
                          [case_id, root, sig, window.start, window.end]).fetchall()
        out.append(Series("metrics", sig, _baseline(con, case_id, root, "metric", sig),
                          tuple(Point(e, t, None if v is None else float(v)) for e, t, v in pts)))
    for sig in cfg.span_signals:
        b = _baseline(con, case_id, root, sig, "all")
        if sig == "span_latency_us":
            rows = con.execute("SELECT evidence_id, ts, duration_us FROM spans WHERE case_id = ? AND service = ? "
                               "AND ts BETWEEN ? AND ? ORDER BY ts, seq", [case_id, root, window.start, window.end]).fetchall()
            pts = tuple(Point(e, t, None if v is None else float(v)) for e, t, v in rows)
        else:
            rows = con.execute("SELECT ts, evidence_id FROM spans WHERE case_id = ? AND service = ? AND is_error "
                               "AND ts BETWEEN ? AND ? ORDER BY ts, seq", [case_id, root, window.start, window.end]).fetchall()
            pts = rate_points(rows, window, bin_s)
        out.append(Series("spans", sig, b, pts))
    for sig in cfg.log_signals:
        rows = con.execute("SELECT ts, evidence_id FROM logs WHERE case_id = ? AND service = ? "
                           "AND ts BETWEEN ? AND ? ORDER BY ts, seq", [case_id, root, window.start, window.end]).fetchall()
        out.append(Series("logs", sig, _baseline(con, case_id, root, sig, "all"), rate_points(rows, window, bin_s)))
    return out


def run_check7(case_id: str, diagnosis: dict, *, con=None, cfg: Check7Config | None = None,
               onset_cfg: OnsetConfig | None = None) -> CheckResult:
    """Check 7 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_dev_cases
    from opspilot.ingest import config as ingest_config

    if not isinstance(case_id, str):
        raise TypeError("run_check7 takes one case_id")
    assert_dev_cases([case_id])
    if diagnosis.get("case_id") != case_id:
        raise ValueError(f"diagnosis is for {diagnosis.get('case_id')!r}, not {case_id!r}")
    cfg = cfg or load_check7_config()
    onset_cfg = onset_cfg or load_onset_config()
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect()
    try:
        row = con.execute("SELECT alert_ts, has_metrics, has_traces, has_logs FROM cases WHERE case_id = ?",
                          [case_id]).fetchone()
        if row is None:
            raise LookupError(f"case {case_id!r} is not in the evidence store")
        window = search_window(row[0], onset_cfg)
        sources = {"metrics": bool(row[1]), "spans": bool(row[2]), "logs": bool(row[3])}
        series = load_series(con, case_id, diagnosis, window, cfg, int(ingest_config.RATE_BIN_S))
        return check7(diagnosis, series, sources, window, onset_cfg, cfg)
    finally:
        if own:
            con.close()


def main(argv: list[str] | None = None) -> int:
    """python -m opspilot.verifier.check7 --case <dev case> --diagnosis <file>"""
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier.check7")
    ap.add_argument("--case", required=True, help="one dev case_id")
    ap.add_argument("--diagnosis", required=True, help="a diagnosis JSON (or an agent run record)")
    a = ap.parse_args(argv)
    with open(a.diagnosis, encoding="utf-8") as fh:
        doc = json.load(fh)
    if doc.get("record_type") == "agent_run":
        doc = doc["diagnosis"]
    print(json.dumps(run_check7(a.case, doc).model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
