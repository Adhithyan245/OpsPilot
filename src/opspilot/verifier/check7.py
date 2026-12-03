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

missing_evidence. A family that is judged but shows no onset for the root cause ("quiet": every
judged signal has data and a usable baseline, none has an onset) is a negative finding, not a data
gap. All quiet families go in ONE item marked "(negative finding)" (not one per family, so counts
don't inflate; Sonika's PR #41 review, non-blocking 2), as check 3 marks a quiet root cause, so
failure-mode coding (docs/eval/metrics.md section 12.5) counts it apart from data gaps:
  fail, nothing missing  "root-cause onset for X in [<families>] (signals [...]) in W: data present,
                         no onset (negative finding) for [...]"  (the only root-cause-side item)
  otherwise              "quiet families [<families>] for X (signals [...]) in W[, besides the onset
                         in [...]]: data present, no onset (negative finding) for [...]"  (no
                         "root-cause " prefix: either the root cause did show an onset, or a family
                         can't be judged / a baseline is unusable, so the root cause may well have
                         been anomalous; not M2 evidence. Sonika's PR #41 review, B1)
Real data gaps keep their wording ("an onset in <family> for X" for a family that can't be judged,
"a baselined <family> series ...", unusable baselines, cut-off onsets). Quiet families are NOT
listed on the "fewer than min_families" abstain: that abstain can have no data gap at all, and an
item there would turn a neutral abstain into a not_sure verdict. Routing is unchanged on every
other status: the router reads missing_evidence only on abstain, and those abstains already list
items.

A family the case has a source for but with no baselined series for X in the window ("a baselined
<family> series for X in W") is listed as missing on EVERY status, not only on the "fewer than
min_families" abstain (Sonika's #41 follow-up, option (b) in docs/verifier/CHECK7_STRENGTHEN.md). No
status changes; a fail that lists it is no longer root-cause side (the M2 item needs nothing missing).

Specificity (task 2.2 strengthening, docs/verifier/CHECK7_STRENGTHEN.md). On re2-tt-004 latency rose on
many services, so 2+ families also supported a wrong root cause. A would-be pass (min_families
families support X) must also be specific to X among the case's valid services (the store's
valid_services view minus [baro.valid_services] exclude, the pinned D-7 rule). Every service, X
included, gets a claim-free profile from the same signals ([check7] metric/span/log signals, no claimed
signals, so services are compared like for like):
  confirmation  the time the service's min_families-th family shows its earliest real onset;
  magnitude     the largest share of anomalous points from alert_ts to the window end over its judged
                metrics-family signals.
X's onset rank is 1 + the services confirmed strictly earlier; its magnitude rank is 1 + the services
with a strictly larger magnitude (none if X has none or a zero magnitude). A rank counts when it is at
most ceil(fraction * n_valid) (specificity_onset_fraction / specificity_magnitude_fraction), so the rule
scales with the number of valid services. specificity_rule combines them ("either", "both", "onset",
"magnitude"); a would-be pass that is not specific gets not_specific ("abstain" or "fail").
All four keys are UNSET ([NEEDS]: absent from [check7]; provisional D5 rows with value `unset`, tuned at
task 2.9 with the harness). Same convention as #78's persistence_unit and #77's check 4: unset = OFF =
current behaviour. With specificity_rule unset, check 7 passes exactly as before (same status, reason,
evidence and missing evidence; peers are not read). Task 2.9 turns it on with real values. A half-set
configuration (a rule without the keys it needs, or values without a rule) is refused at load.
The [onset] persistence issue (5 one-second points vs ~15 s istio steps) affects check 7 too; it is
left to the shared detector, decided with check 2 at task 2.9 (design note section 2).
"""
from __future__ import annotations

import math
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .onset import (
    DEFAULT_PERSISTENCE_UNIT,
    Baseline,
    OnsetConfig,
    OnsetConfigError,
    Point,
    Window,
    detect_onset,
    is_anomalous,
    load_onset_config,
    parse_persistence,
    search_window,
    with_unit,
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
    # [check7].persistence_unit, resolved (absent = unset -> the detector default "points"); applied in check7()
    persistence_unit: str = DEFAULT_PERSISTENCE_UNIT
    persistence_duration_s: float | None = None   # T with "samples_or_duration" ([check7].persistence_duration_s)
    # Specificity: None = unset ([NEEDS], key absent). specificity_rule unset = the condition is OFF, i.e. check
    # 7's behaviour before it was added (same convention as #78's persistence_unit and #77's check 4).
    specificity_rule: str | None = None
    specificity_onset_fraction: float | None = None
    specificity_magnitude_fraction: float | None = None
    not_specific: str | None = None

    @property
    def specificity_on(self) -> bool:
        return self.specificity_rule is not None

    def needed_specificity_keys(self) -> list[str]:
        """The keys the chosen rule needs besides specificity_rule itself (empty when the condition is off)."""
        rule = self.specificity_rule
        if rule is None:
            return []
        need = ["not_specific"]
        if rule in ("either", "both", "onset"):
            need.append("specificity_onset_fraction")
        if rule in ("either", "both", "magnitude"):
            need.append("specificity_magnitude_fraction")
        return need


SPECIFICITY_KEYS = ("specificity_rule", "specificity_onset_fraction", "specificity_magnitude_fraction",
                    "not_specific")
REQUIRED_KEYS = frozenset({"metric_signals", "root_cause_claimed_signals", "span_signals", "log_signals",
                           "min_families", "one_supporting", "none_supporting"})
# Optional: absent = unset ([NEEDS]) = off / current behaviour (D5 value `unset`; as #77 and #78).
OPTIONAL_KEYS = frozenset({"persistence_unit", "persistence_duration_s", *SPECIFICITY_KEYS})
SPECIFICITY_RULES = ("either", "both", "onset", "magnitude")


def load_check7_config(path: Path = CONFIG_PATH) -> Check7Config:
    with open(path, "rb") as fh:
        c = tomllib.load(fh).get("check7")
    if not isinstance(c, dict):
        raise Check7ConfigError(f"{path}: missing [check7] table")
    if not REQUIRED_KEYS <= set(c) or not set(c) <= REQUIRED_KEYS | OPTIONAL_KEYS:
        raise Check7ConfigError(f"{path}: [check7] must have exactly {sorted(REQUIRED_KEYS)}, plus optionally "
                                f"{sorted(OPTIONAL_KEYS)} (absent = unset = off/current behaviour), got {sorted(c)}")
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
    unit, dur = DEFAULT_PERSISTENCE_UNIT, None
    try:
        unit, dur = parse_persistence(c, "[check7]")
    except OnsetConfigError as e:
        errs.append(str(e))
    spec = {k: c.get(k) for k in SPECIFICITY_KEYS}
    if spec["specificity_rule"] is not None and spec["specificity_rule"] not in SPECIFICITY_RULES:
        errs.append(f"specificity_rule must be absent (off) or one of {list(SPECIFICITY_RULES)}, "
                    f"got {spec['specificity_rule']!r}")
    if spec["not_specific"] is not None and spec["not_specific"] not in {"abstain", "fail"}:
        errs.append("not_specific must be absent, 'abstain' or 'fail'")
    for k in ("specificity_onset_fraction", "specificity_magnitude_fraction"):
        v = spec[k]
        if v is not None and not (isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)
                                  and 0 < v <= 1):
            errs.append(f"{k} must be absent or a fraction of the case's valid services, 0 < {k} <= 1, got {v!r}")
        elif v is not None:
            spec[k] = float(v)
    if spec["specificity_rule"] is None:
        if extra := [k for k in SPECIFICITY_KEYS if spec[k] is not None]:
            errs.append(f"{extra} set while specificity_rule is unset (off): set the rule too, or leave them "
                        "unset")
    elif spec["specificity_rule"] in SPECIFICITY_RULES:
        probe = Check7Config((), False, (), (), 2, "abstain", "fail", "", "points", **spec)
        if missing := [k for k in probe.needed_specificity_keys() if spec[k] is None]:
            errs.append(f"specificity_rule = {spec['specificity_rule']!r} needs {missing}, which are unset")
    if errs:
        raise Check7ConfigError(f"{path}: [check7]: " + "; ".join(errs))
    return Check7Config(tuple(c["metric_signals"]), c["root_cause_claimed_signals"], tuple(c["span_signals"]),
                        tuple(c["log_signals"]), mf, c["one_supporting"], c["none_supporting"], config_hash(path),
                        unit, dur, **spec)


def metric_signals_for(diagnosis: dict, cfg: Check7Config) -> list[str]:
    out = list(cfg.metric_signals)
    root = diagnosis["root_cause"]["service"]
    if cfg.root_cause_claimed_signals:
        for c in diagnosis.get("claims") or []:
            # anomaly and fault_signature claims both carry `signal` (diagnosis schema; Adhi's PR #18 point 1)
            if (c.get("type") in ("anomaly", "fault_signature") and c.get("service") == root and c.get("signal")
                    and c["signal"] not in out):
                out.append(c["signal"])
    return out


# ---------------------------------------------------------------- pure core


# Marks a quiet family in missing_evidence; Sonika's failure-mode coding (docs/eval/metrics.md
# section 12.5) looks for "(negative finding)". Same text as checks 2 and 3.
_NEGATIVE = "data present, no onset (negative finding)"


@dataclass(frozen=True)
class Series:
    """One signal of one family: its baseline (None if missing) and its points in the window."""
    family: str
    signal: str
    baseline: Baseline | None
    points: tuple[Point, ...]
    baseline_problem: str | None = None    # why baseline is None although a row exists (NULL / non-finite stat)


@dataclass
class Judgement:
    """What the families show for one service (shared by check7() and the separation script)."""
    exists: dict[str, bool]
    support: dict[str, str]                  # family -> description of its earliest real onset
    support_ts: dict[str, datetime]          # family -> that onset's time
    unknown: set[str]
    used: list[str]
    missing: list[str]
    judged_signals: dict[str, list[str]]
    no_data: list[str]                       # families with a source but no baselined series in the window


def judge_families(root: str, series: list[Series], sources: dict[str, bool], window: Window,
                   onset_cfg: OnsetConfig) -> Judgement:
    """Per family: a series is *judged* when it has a usable baseline and points in the window. A family
    *supports* with a real onset; a cut-off onset or an unusable baseline makes it *unknown*. A family with a
    source but no judged series is listed as missing (#41 follow-up (b)), on every status."""
    exists, support, support_ts, unknown, used, missing = {}, {}, {}, set(), [], []
    judged_signals: dict[str, list[str]] = {}
    for fam in FAMILIES:
        fam_series = [s for s in series if s.family == fam]
        for s in fam_series:
            if s.baseline is None and s.baseline_problem:
                missing.append(f"usable baseline for {root} {fam} {s.signal} ({s.baseline_problem})")
                if sources.get(fam, False):
                    unknown.add(fam)
        judged = [s for s in fam_series if s.baseline is not None and any(window.start <= p.ts <= window.end
                                                                         for p in s.points)]
        exists[fam] = sources.get(fam, False) and bool(judged)
        if not exists[fam]:
            continue
        used.extend(s.baseline.evidence_id for s in judged)          # every baseline judged (audit trail)
        judged_signals[fam] = list(dict.fromkeys(s.signal for s in judged))
        onsets = [o for s in judged if (o := detect_onset(s.points, s.baseline, window, onset_cfg))]
        for o in onsets:
            if o.cut_off:
                missing.append(f"onset for {root} {o.signal}: cut off at window start (anomalous from the "
                               f"window's first point, {window.start.isoformat()})")
                unknown.add(fam)
        real = [o for o in onsets if not o.cut_off]
        if real:
            first = min(real, key=lambda o: (o.ts, o.signal))
            support[fam] = f"{fam}: {first.signal} onset {first.ts.isoformat()} ({first.rule})"
            support_ts[fam] = first.ts
            used.extend(e for e in first.evidence_ids if e)
    no_data = [f for f in FAMILIES if sources.get(f, False) and not exists[f]]
    missing.extend(f"a baselined {f} series for {root} in {window}" for f in no_data)
    return Judgement(exists, support, support_ts, unknown, used, missing, judged_signals, no_data)


# ---------------------------------------------------------------- specificity


@dataclass(frozen=True)
class Profile:
    """One service's claim-free profile, compared across the case's valid services (module docstring)."""
    service: str
    confirmation: datetime | None    # the min_families-th family's earliest real onset; None if fewer support
    magnitude: float                 # largest anomalous share after alert_ts over judged metrics-family signals
    evidence_ids: tuple[str, ...] = ()   # the baseline rows judged for this profile


def profile(service: str, series: list[Series], sources: dict[str, bool], window: Window, alert_ts: datetime,
            onset_cfg: OnsetConfig, cfg: Check7Config) -> Profile:
    """Onsets use [check7] persistence_unit (#78), as check7() does; the magnitude counts every point."""
    onset_cfg = with_unit(onset_cfg, cfg.persistence_unit, cfg.persistence_duration_s)
    j = judge_families(service, series, sources, window, onset_cfg)
    times = sorted(j.support_ts.values())
    confirmation = times[cfg.min_families - 1] if len(times) >= cfg.min_families else None
    magnitude = 0.0
    for s in series:
        if s.family != "metrics" or s.baseline is None or not sources.get("metrics", False):
            continue
        post = [p for p in s.points if alert_ts <= p.ts <= window.end]
        if post:
            magnitude = max(magnitude, sum(is_anomalous(p.value, s.baseline, onset_cfg) for p in post) / len(post))
    ids = tuple(dict.fromkeys(s.baseline.evidence_id for s in series
                              if s.baseline is not None and j.exists.get(s.family, False)
                              and any(window.start <= p.ts <= window.end for p in s.points)))
    return Profile(service, confirmation, magnitude, ids)


def ranks(root: Profile, others: list[Profile]) -> tuple[int | None, int | None]:
    """(onset rank, magnitude rank) of `root` among `others` (root excluded from them). Ties share the
    better rank. None when the root has no confirmation / a zero magnitude."""
    onset = (None if root.confirmation is None else
             1 + sum(o.confirmation is not None and o.confirmation < root.confirmation for o in others))
    mag = None if root.magnitude <= 0 else 1 + sum(o.magnitude > root.magnitude for o in others)
    return onset, mag


def rank_limit(fraction: float, n_valid: int) -> int:
    """ceil(fraction * n_valid), rounded first so 0.1 * 30 is 3, not 4."""
    return max(1, math.ceil(round(fraction * n_valid, 9)))


@dataclass
class Specificity:
    specific: bool
    detail: str
    item: str                        # missing_evidence item when not specific
    evidence_ids: list[str] = field(default_factory=list)


def specificity(root: Profile, others: list[Profile], n_valid: int, cfg: Check7Config) -> Specificity:
    if not cfg.specificity_on or [k for k in cfg.needed_specificity_keys() if getattr(cfg, k) is None]:
        raise Check7ConfigError("specificity() needs specificity_rule and the keys it uses set")
    rule = cfg.specificity_rule
    onset_rank, mag_rank = ranks(root, others)
    parts, ok, ahead = [], {}, set()
    if rule in ("either", "both", "onset"):
        lim = rank_limit(cfg.specificity_onset_fraction, n_valid)
        ok["onset"] = onset_rank is not None and onset_rank <= lim
        parts.append(f"onset rank {onset_rank if onset_rank is not None else 'none'} (needs <= {lim})")
        if root.confirmation is not None:
            ahead |= {o for o in others if o.confirmation is not None and o.confirmation < root.confirmation}
    if rule in ("either", "both", "magnitude"):
        lim = rank_limit(cfg.specificity_magnitude_fraction, n_valid)
        ok["magnitude"] = mag_rank is not None and mag_rank <= lim
        parts.append(f"metrics magnitude rank {mag_rank if mag_rank is not None else 'none'} (needs <= {lim})")
        ahead |= {o for o in others if o.magnitude > root.magnitude}
    specific = any(ok.values()) if rule == "either" else all(ok.values())
    detail = f"specificity ({rule}) among {n_valid} valid services: " + ", ".join(parts)
    item = f"an onset specific to {root.service} ({detail}): not specific"
    ids = [*root.evidence_ids, *(e for o in sorted(ahead, key=lambda p: p.service) for e in o.evidence_ids)]
    return Specificity(specific, detail, item, list(dict.fromkeys(ids)))


# The peers a would-be pass is compared with: (the root's claim-free profile, the other valid services'
# profiles, the number of valid services). Called only when a pass needs it.
Peers = Callable[[], tuple[Profile, list[Profile], int]]


def check7(diagnosis: dict, series: list[Series], sources: dict[str, bool], window: Window,
           onset_cfg: OnsetConfig, cfg: Check7Config, peers: Peers | None = None) -> CheckResult:
    """Pure core. `sources[family]` says whether the case has that source at all (cases.has_*).

    missing_evidence is kept on every status, and evidence_ids_used cites every judged baseline row plus
    each supporting onset's run (Adhi's PR #18 review, point 3: an audit trail on every status). A would-be
    pass also needs specificity (module docstring) when specificity_rule is set: `peers` is called then.
    With specificity_rule unset (off) the pass is returned as before specificity existed."""
    onset_cfg = with_unit(onset_cfg, cfg.persistence_unit, cfg.persistence_duration_s)       # [check7] persistence_unit (#78)
    root = diagnosis["root_cause"]["service"]
    j = judge_families(root, series, sources, window, onset_cfg)
    exists, support, unknown, used, missing = j.exists, j.support, j.unknown, j.used, j.missing
    judged_signals = j.judged_signals

    have = [f for f in FAMILIES if exists[f]]
    lacking_source = [f for f in FAMILIES if not sources.get(f, False)]
    note = (f"; no {', '.join(lacking_source)} in this case" if lacking_source else "")

    def res(status, reason, extra=()):
        return CheckResult(check_id="check7", status=status, reason=reason,
                           evidence_ids_used=list(dict.fromkeys(used)),
                           missing_evidence=list(dict.fromkeys([*missing, *extra])))

    if len(have) < cfg.min_families:
        return res("abstain", f"only {len(have)} signal family/families can be judged for {root} "
                              f"({', '.join(have) or 'none'}), fewer than {cfg.min_families}{note}")
    quiet = [f for f in have if f not in support and f not in unknown]
    unsure = [f for f in have if f not in support and f in unknown]

    def negative(fams: list[str], root_side: bool = False) -> list[str]:
        """One item for all quiet families (data present, no onset), not one per family (Sonika's
        PR #41 review, non-blocking 2). The "root-cause " prefix only when root_side (B1)."""
        if not fams:
            return []
        sigs = list(dict.fromkeys(s for f in fams for s in judged_signals[f]))
        if root_side:
            return [f"root-cause onset for {root} in {fams} (signals {sigs}) in {window}: {_NEGATIVE} for {sigs}"]
        besides = f", besides the onset in {list(support)}" if support else ""
        return [f"quiet families {fams} for {root} (signals {sigs}) in {window}{besides}: {_NEGATIVE} for {sigs}"]

    if len(support) >= cfg.min_families:
        if not cfg.specificity_on:          # unset = off: check 7's behaviour before specificity (D5)
            return res("pass", f"{len(support)} families support {root}: " + "; ".join(support.values()),
                       negative(quiet))
        if peers is None:
            raise ValueError("check7: a would-be pass needs `peers` (the case's valid-service profiles)")
        root_profile, others, n_valid = peers()
        spec = specificity(root_profile, others, n_valid, cfg)
        used.extend(spec.evidence_ids)
        reason = f"{len(support)} families support {root}: " + "; ".join(support.values())
        if spec.specific:
            return res("pass", f"{reason}; specific: {spec.detail}", negative(quiet))
        return res(cfg.not_specific, f"{reason}; but not specific to {root}: {spec.detail}",
                   [*negative(quiet), spec.item])
    tail = (f"; {', '.join(unsure)} can't be judged (cut-off onset or unusable baseline)" if unsure else "") + note
    if support:
        reason = (f"only one family supports {root} ({next(iter(support.values()))}); "
                  f"{', '.join(quiet) or 'no other family'} judged and quiet{tail}")
        return res(cfg.one_supporting, reason,
                   [*negative(quiet), *(f"an onset in {f} for {root}" for f in unsure)])
    if unsure:
        # Nothing supports, but a family is unknown, not quiet: no contradiction can be stated, and the
        # root cause may have been anomalous, so the quiet families are not root-cause-side (B1).
        return res("abstain", f"no family shows a real onset for {root}{tail}",
                   [*negative(quiet), *(f"an onset in {f} for {root}" for f in unsure)])
    # Every judged family is quiet. Root-cause side (M2 evidence) only on a fail with no data gap at all
    # (a family with a source but no baselined series is a gap too: #41 follow-up).
    return res(cfg.none_supporting, f"none of the {len(have)} judged families ({', '.join(have)}) shows an onset "
                                    f"for {root}{note}",
               negative(have, root_side=cfg.none_supporting == "fail" and not missing))


# ---------------------------------------------------------------- store (read-only)


def _baseline(con, case_id, entity, signal_type, signal) -> tuple[Baseline | None, str | None]:
    """(baseline, problem). A row with a NULL or non-finite statistic is unusable: (None, why), as in
    onset.load_signal (PR #15). No row: (None, None)."""
    rows = con.execute("SELECT evidence_id, median, mad, p05, p95 FROM baselines WHERE case_id = ? AND entity = ? "
                       "AND signal_type = ? AND signal = ?", [case_id, entity, signal_type, signal]).fetchall()
    if len(rows) > 1:
        raise ValueError(f"{case_id}: {len(rows)} baseline rows for {entity} {signal_type} {signal}")
    if not rows:
        return None, None
    eid, *stats = rows[0]
    bad = [n for n, v in zip(("median", "mad", "p05", "p95"), stats, strict=True)
           if v is None or not math.isfinite(float(v))]
    if bad:
        return None, f"baseline row {eid} has NULL or non-finite {bad}"
    label = signal_type if signal == "all" else signal      # e.g. span_latency_us, not 'all'
    return Baseline(eid, entity, label, *(float(v) for v in stats)), None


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
        b, prob = _baseline(con, case_id, root, "metric", sig)
        out.append(Series("metrics", sig, b, tuple(Point(e, t, None if v is None else float(v)) for e, t, v in pts), prob))
    for sig in cfg.span_signals:
        b, prob = _baseline(con, case_id, root, sig, "all")
        if sig == "span_latency_us":
            rows = con.execute("SELECT evidence_id, ts, duration_us FROM spans WHERE case_id = ? AND service = ? "
                               "AND ts BETWEEN ? AND ? ORDER BY ts, seq", [case_id, root, window.start, window.end]).fetchall()
            pts = tuple(Point(e, t, None if v is None else float(v)) for e, t, v in rows)
        else:
            rows = con.execute("SELECT ts, evidence_id FROM spans WHERE case_id = ? AND service = ? AND is_error "
                               "AND ts BETWEEN ? AND ? ORDER BY ts, seq", [case_id, root, window.start, window.end]).fetchall()
            pts = rate_points(rows, window, bin_s)
        out.append(Series("spans", sig, b, pts, prob))
    for sig in cfg.log_signals:
        rows = con.execute("SELECT ts, evidence_id FROM logs WHERE case_id = ? AND service = ? "
                           "AND ts BETWEEN ? AND ? ORDER BY ts, seq", [case_id, root, window.start, window.end]).fetchall()
        b, prob = _baseline(con, case_id, root, sig, "all")
        out.append(Series("logs", sig, b, rate_points(rows, window, bin_s), prob))
    return out


def _validate(diagnosis: dict, case_id: str) -> None:
    """Refuse an invalid diagnosis, one for another case, or a run without a diagnosis (same as
    checks 2-4)."""
    from opspilot.agent.diagnosis import validate_diagnosis

    if not isinstance(diagnosis, dict):
        raise TypeError("a check takes one diagnosis (a dict); a run without a diagnosis can't be checked")
    if diagnosis.get("case_id") != case_id:
        raise ValueError(f"diagnosis is for {diagnosis.get('case_id')!r}, not {case_id!r}")
    if errs := validate_diagnosis(diagnosis, case_id=case_id):
        raise ValueError(f"invalid diagnosis for {case_id}: " + "; ".join(errs))


def run_check7(case_id: str, diagnosis: dict, *, con=None, cfg: Check7Config | None = None,
               onset_cfg: OnsetConfig | None = None, held_out=None) -> CheckResult:
    """Check 7 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_cases_allowed
    from opspilot.ingest import config as ingest_config

    if not isinstance(case_id, str):
        raise TypeError("run_check7 takes one case_id")
    assert_cases_allowed([case_id], held_out)   # a test case needs a HeldOutPass (open_held_out, #101)
    _validate(diagnosis, case_id)
    cfg = cfg or load_check7_config()
    onset_cfg = onset_cfg or load_onset_config()
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect()
    try:
        row = con.execute("SELECT alert_ts, has_metrics, has_traces, has_logs FROM cases WHERE case_id = ?",
                          [case_id]).fetchone()
        if row is None:       # abstain, as checks 2-5 do (Adhi's PR #18 review, point 4)
            return CheckResult(check_id="check7", status="abstain", reason=f"case {case_id} is not in the evidence store",
                               evidence_ids_used=[], missing_evidence=[f"case {case_id} in the evidence store"])
        window = search_window(row[0], onset_cfg)
        sources = {"metrics": bool(row[1]), "spans": bool(row[2]), "logs": bool(row[3])}
        bin_s = int(ingest_config.RATE_BIN_S)
        series = load_series(con, case_id, diagnosis, window, cfg, bin_s)
        root = diagnosis["root_cause"]["service"]
        return check7(diagnosis, series, sources, window, onset_cfg, cfg,
                      peers=lambda: case_peers(con, case_id, root, window, row[0], sources, cfg, onset_cfg, bin_s))
    finally:
        if own:
            con.close()


def valid_services(con, case_id: str) -> list[str]:
    """The case's valid services: the store's valid_services view minus [baro.valid_services] exclude for
    its dataset (the pinned D-7 rule, checked against configs/eval.toml by load_baro_config)."""
    from .baro import load_baro_config

    dataset = con.execute("SELECT dataset FROM cases WHERE case_id = ?", [case_id]).fetchone()[0]
    excluded = load_baro_config().excluded_for(dataset)
    view = [r[0] for r in con.execute("SELECT service FROM valid_services WHERE case_id = ? ORDER BY service",
                                      [case_id]).fetchall()]
    if not view:
        raise ValueError(f"{case_id}: no rows in the store's valid_services view; refusing to judge specificity "
                         "against an empty list")
    return [s for s in view if s not in excluded]


def case_peers(con, case_id: str, root: str, window: Window, alert_ts: datetime, sources: dict[str, bool],
               cfg: Check7Config, onset_cfg: OnsetConfig, bin_s: int) -> tuple[Profile, list[Profile], int]:
    """Claim-free profiles of the root and every other valid service of the case (read-only)."""
    def prof(svc):
        s = load_series(con, case_id, {"root_cause": {"service": svc}, "claims": []}, window, cfg, bin_s)
        return profile(svc, s, sources, window, alert_ts, onset_cfg, cfg)
    valid = valid_services(con, case_id)
    return prof(root), [prof(s) for s in valid if s != root], len(valid)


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
    diag = doc.get("diagnosis") if doc.get("record_type") == "agent_run" else doc
    if not isinstance(diag, dict):
        print(f"run {doc.get('run_id')!r} has status {doc.get('status')!r} and no diagnosis; nothing to check",
              file=sys.stderr)
        return 2
    print(json.dumps(run_check7(a.case, diag).model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
