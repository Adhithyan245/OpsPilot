"""Check 3: the root-cause onset comes before the symptom's onset (task 1.6, Stage 1 prototype; owner Rohit).

Definition: DRAFT, docs/verifier/check_definitions_draft.md "Check 3", not confirmed by the team.
Provisional answers (Rohit, 2026-11-11): the symptom time is the symptom service's OWN detected
onset, not alert_ts (alert_ts is the RCAEval injection time, verifier_interfaces.md I6). Both
onsets come from the shared detector (configs/verifier.toml [onset]); rules in [check3].

  root-cause onset  earliest onset over the claimed signals of root_cause.service (as check 2)
  symptom onset     earliest onset over [check3].symptom_signals of cases.symptom_service

pass     root-cause onset <= symptom onset + clock_skew_margin_s.
fail     root-cause onset is later than symptom onset + clock_skew_margin_s.
abstain  not applicable (no missing evidence) when the root cause is the symptom service;
         missing evidence when either onset can't be found, or when any signal on either side
         has an onset cut off by the window start (its true onset may be earlier than every
         onset found, so the earliest onset on that side is unknown; Adhi's PR #15 point 3).

A root cause whose signals all have data but no onset is a negative finding, not a data gap;
its missing_evidence item says so ("data present, no onset", Sonika's point 3). It stays in
missing_evidence so the router still gives not_sure. missing_evidence is kept on every status
(Sonika's point 1). The agent's onset_ts is not read (Adhi's point 2).

Single case per call; dev cases only; read-only. Returns a CheckResult, not a verdict record.
"""
from __future__ import annotations

import math
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .check2 import Check2Config, _con, _validate, claimed_signals, parse_check2_config
from .onset import (
    DEFAULT_PERSISTENCE_UNIT,
    PERSISTENCE_KEYS,
    OnsetConfigError,
    SignalData,
    Window,
    describe,
    load_case_times,
    load_signal,
    parse_persistence,
    scan_signals,
    search_window,
    with_unit,
)
from .record import CONFIG_PATH, CheckResult

_KEYS = ("symptom_signals", "clock_skew_margin_s", "same_service")  # plus the optional persistence_unit


class Check3ConfigError(ValueError):
    """configs/verifier.toml [check3] is missing or malformed."""


@dataclass(frozen=True)
class Check3Config:
    symptom_signals: tuple[str, ...]
    clock_skew_margin_s: float
    same_service: str
    check2: Check2Config  # root-cause signals and the shared [onset] detector
    # [check3].persistence_unit, resolved (absent = unset -> the detector default "points"); used on both sides of check 3
    persistence_unit: str = DEFAULT_PERSISTENCE_UNIT
    persistence_duration_s: float | None = None   # T with "samples_or_duration" ([check3].persistence_duration_s)


def parse_check3_config(data: dict, path: Path | str = CONFIG_PATH) -> Check3Config:
    section = data.get("check3")
    if not isinstance(section, dict):
        raise Check3ConfigError(f"{path}: missing [check3] table")
    errs = []
    if set(section) - PERSISTENCE_KEYS != set(_KEYS):
        raise Check3ConfigError(f"{path}: [check3] must have exactly {list(_KEYS)} (and may have {sorted(PERSISTENCE_KEYS)}), "
                                f"got {sorted(section)}")
    sig = section["symptom_signals"]
    if not (isinstance(sig, list) and sig and all(isinstance(s, str) and s for s in sig) and len(sig) == len(set(sig))):
        errs.append("[check3].symptom_signals must be a non-empty list of distinct metric names")
    m = section["clock_skew_margin_s"]
    if not (isinstance(m, int | float) and not isinstance(m, bool) and math.isfinite(m) and m >= 0):
        errs.append("[check3].clock_skew_margin_s must be a number >= 0")
    if section["same_service"] != "abstain":
        errs.append(f"[check3].same_service: only 'abstain' is implemented, got {section['same_service']!r}")
    try:
        unit, dur = parse_persistence(section, "[check3]")
    except OnsetConfigError as e:
        errs.append(str(e))
    if errs:
        raise Check3ConfigError(f"{path}: " + "; ".join(errs))
    return Check3Config(tuple(sig), m, section["same_service"], parse_check2_config(data, path), unit, dur)


def load_check3_config(path: Path | str = CONFIG_PATH) -> Check3Config:
    with open(path, "rb") as fh:
        return parse_check3_config(tomllib.load(fh), path)


def check3(diagnosis: dict, rc_data: dict[str, SignalData], symptom_service: str,
           symptom_data: dict[str, SignalData], window: Window, cfg: Check3Config) -> CheckResult:
    """Pure check 3. rc_data: the root cause's claimed signals; symptom_data: [check3].symptom_signals."""
    rc, signals = claimed_signals(diagnosis)
    if rc == symptom_service:
        return CheckResult(check_id="check3", status="abstain",
                           reason=f"not applicable: the root cause {rc} is the symptom service",
                           evidence_ids_used=[], missing_evidence=[])
    if not signals:
        return CheckResult(check_id="check3", status="abstain",
                           reason=f"no anomaly claim with a signal on the root-cause service {rc}",
                           evidence_ids_used=[],
                           missing_evidence=[f"an anomaly claim with a signal on root-cause service {rc}"])
    onset_cfg = with_unit(cfg.check2.onset, cfg.persistence_unit, cfg.persistence_duration_s)
    rcs = scan_signals(rc, {s: rc_data.get(s, SignalData(None)) for s in signals}, window, onset_cfg)
    sym = scan_signals(symptom_service, {s: symptom_data.get(s, SignalData(None)) for s in cfg.symptom_signals},
                       window, onset_cfg)
    missing, used = [], rcs.baseline_ids + [i for i in sym.baseline_ids if i not in rcs.baseline_ids]
    def side_gap(side: str, ent: str, sigs: list[str], s) -> list[str]:
        if s.cut_off:   # the true earliest onset on this side may be before the window
            return [*s.missing]
        if s.earliest is not None:
            return []
        what = (f"data present, no onset (negative finding) for {s.quiet}" if s.quiet and not s.missing
                else "not found")
        return [f"{side} onset for {ent} (signals {sigs}) in {window}: {what}", *s.missing]

    missing += side_gap("root-cause", rc, signals, rcs)
    missing += side_gap("symptom", symptom_service, list(cfg.symptom_signals), sym)
    if missing:
        return CheckResult(check_id="check3", status="abstain",
                           reason="cannot compare onsets: "
                                  + "; ".join(x for x in [
                                      _side("root cause", rc, rcs), _side("symptom", symptom_service, sym)]),
                           evidence_ids_used=used, missing_evidence=list(dict.fromkeys(missing)))
    a, b = rcs.earliest, sym.earliest
    gap = (a.ts - b.ts).total_seconds()
    ok = gap <= cfg.clock_skew_margin_s
    reason = (f"root cause {rc}: {describe(a)}; symptom {symptom_service}: {describe(b)}; root cause is "
              f"{abs(gap):g} s {'after' if gap > 0 else 'before'} the symptom "
              f"({'within' if ok else 'beyond'} the {cfg.clock_skew_margin_s:g} s margin)")
    return CheckResult(check_id="check3", status="pass" if ok else "fail", reason=reason,
                       evidence_ids_used=list(dict.fromkeys([*a.evidence_ids, *b.evidence_ids])),
                       missing_evidence=list(dict.fromkeys([*rcs.missing, *sym.missing])))


def _side(label: str, ent: str, s) -> str:
    if s.cut_off:
        return f"{label}: onset of {s.cut_off} on {ent} cut off at window start"
    return f"{label}: {describe(s.earliest)}" if s.earliest else f"no onset for {ent}"


def run_check3(case_id: str, diagnosis: dict, *, tools=None, cfg: Check3Config | None = None, held_out=None) -> CheckResult:
    """Check 3 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_cases_allowed

    if not isinstance(case_id, str):
        raise TypeError("run_check3 takes one case_id")
    assert_cases_allowed([case_id], held_out)   # a test case needs a HeldOutPass (open_held_out, #101)
    _validate(diagnosis, case_id)
    cfg = cfg or load_check3_config()
    con = _con(tools)
    times = load_case_times(con, case_id)
    if times is None:
        return CheckResult(check_id="check3", status="abstain", reason=f"case {case_id} is not in the evidence store",
                           evidence_ids_used=[], missing_evidence=[f"case {case_id} in the evidence store"])
    window = search_window(times["alert_ts"], cfg.check2.onset)
    rc, signals = claimed_signals(diagnosis)
    sym = times["symptom_service"]
    st = cfg.check2.signal_type
    rc_data = {s: load_signal(con, case_id, rc, s, window, st) for s in signals} if rc != sym else {}
    sym_data = {s: load_signal(con, case_id, sym, s, window, st) for s in cfg.symptom_signals} if rc != sym else {}
    return check3(diagnosis, rc_data, sym, sym_data, window, cfg)


def main(argv: list[str] | None = None) -> int:
    """python -m opspilot.verifier.check3 --case <dev case> --diagnosis <file>. One case; no API calls."""
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Check 3 on one dev case (prints a CheckResult as JSON).")
    ap.add_argument("--case", required=True, help="one dev case_id")
    ap.add_argument("--diagnosis", required=True, help="a diagnosis JSON (or an agent run record)")
    args = ap.parse_args(argv)
    with open(args.diagnosis, encoding="utf-8") as fh:
        doc = json.load(fh)
    diag = doc.get("diagnosis") if doc.get("record_type") == "agent_run" else doc
    if not isinstance(diag, dict):
        # A run that didn't submit has diagnosis null (Adhi's PR #15 review, point 5).
        print(f"run {doc.get('run_id')!r} has status {doc.get('status')!r} and no diagnosis; nothing to check",
              file=sys.stderr)
        return 2
    print(json.dumps(run_check3(args.case, diag).model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
