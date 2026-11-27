"""Check 2: the root-cause service shows an anomaly onset (task 1.6, Stage 1 prototype; owner Rohit).

Definition: DRAFT, docs/verifier/check_definitions_draft.md "Check 2", not confirmed by the team.
Q2 answered provisionally (Rohit, 2026-11-11): the onset comes from the shared detector
(opspilot.verifier.onset, configs/verifier.toml [onset]) on Pavani's baselines, independent of
BARO (metric baselines B and series M; never simple_metrics K, BARO's input). Rules in [check2].

Signals: the `signal` of every `anomaly` claim whose `service` is root_cause.service.

pass     some claimed signal shows an onset in the search window (missing_evidence still lists
         any other claimed signal that lacked data or whose onset was cut off).
fail     every claimed signal has a baseline and points in the window, and none shows an onset.
abstain  (missing evidence) no anomaly claim with a signal on the root-cause service; or a
         claimed signal has no usable baseline, no points in the window, or an onset cut off by
         the window start, and no other one shows an onset.

missing_evidence is kept on every status (Sonika's PR #15 review, points 1 and 4; as check 1).
Signals with data but no onset ("quiet") are a negative finding, not missing data. They are listed
in missing_evidence as one item marked "(negative finding)", worded as check 3 words a quiet root
cause, so failure-mode coding (docs/eval/metrics.md section 12.5) counts them apart from data gaps:
  fail             "root-cause onset for X (signals [...]) in W: data present, no onset (negative
                   finding) for [...]"  (every claimed signal is quiet and none is missing: identical
                   to check 3's item, so the record-level union holds it once)
  pass             "claimed signal(s) on X besides the onset in S (W): data present, no onset
                   (negative finding) for [...]"  (no "root-cause " prefix: the root cause did show
                   an onset, so this is not evidence that it was quiet)
  abstain          not listed; quiet signals are named in reason only. Some claimed signal lacks
                   data or has a cut-off onset, so the root cause may well have been anomalous: this
                   is not M2 evidence (docs/eval/failure_modes.md, "not check 2 abstain with a data
                   gap"; Sonika's PR #41 review, B1). As check 3, which says "not found" here.
Routing is unchanged: the router reads missing_evidence only on abstain, and the abstain items are
exactly as before. Real data gaps keep their wording. The agent's claims[].onset_ts is NOT read or
verified: the onset is always recomputed by the detector (Adhi's point 2). claims[].signal must be
an exact metric name (agent >= v0.3.0 asks for that; Adhi's point 1).

Single case per call; dev cases only; read-only. Returns a CheckResult, not a verdict record.
"""
from __future__ import annotations

import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .onset import (
    PERSISTENCE_KEY,
    OnsetConfig,
    OnsetConfigError,
    SignalData,
    Window,
    describe,
    load_case_times,
    load_signal,
    parse_onset_config,
    parse_persistence_unit,
    scan_signals,
    search_window,
    unit_name,
    with_unit,
)
from .record import CONFIG_PATH, CheckResult

_KEYS = ("signals", "signal_type")  # plus the optional persistence_unit (onset.PERSISTENCE_KEY)
# Marks a quiet signal (data present, no onset) in missing_evidence; Sonika's failure-mode coding
# (docs/eval/metrics.md section 12.5) looks for "(negative finding)". Same text as check 3.
_NEGATIVE = "data present, no onset (negative finding)"


class Check2ConfigError(ValueError):
    """configs/verifier.toml [check2] is missing or malformed."""


@dataclass(frozen=True)
class Check2Config:
    signals: str
    signal_type: str
    onset: OnsetConfig  # [onset], with [check2].persistence_unit applied (with_unit)


def parse_check2_config(data: dict, path: Path | str = CONFIG_PATH) -> Check2Config:
    section = data.get("check2")
    if not isinstance(section, dict):
        raise Check2ConfigError(f"{path}: missing [check2] table")
    errs = []
    if set(section) - {PERSISTENCE_KEY} != set(_KEYS):
        errs.append(f"[check2] must have exactly {list(_KEYS)} (and may have {PERSISTENCE_KEY}), got {sorted(section)}")
    elif section["signals"] != "claimed":
        errs.append(f"[check2].signals: only 'claimed' is implemented, got {section['signals']!r}")
    elif section["signal_type"] != "metric":
        errs.append(f"[check2].signal_type: only 'metric' is implemented, got {section['signal_type']!r}")
    if errs:
        raise Check2ConfigError(f"{path}: " + "; ".join(errs))
    try:
        unit = parse_persistence_unit(section, "[check2].persistence_unit")
    except OnsetConfigError as e:
        raise Check2ConfigError(f"{path}: {e}") from e
    return Check2Config(section["signals"], section["signal_type"],
                        with_unit(parse_onset_config(data.get("onset"), path), unit))


def load_check2_config(path: Path | str = CONFIG_PATH) -> Check2Config:
    with open(path, "rb") as fh:
        return parse_check2_config(tomllib.load(fh), path)


def _validate(diagnosis: dict, case_id: str) -> None:
    """Refuse an invalid diagnosis or one for another case (Adhi's PR #15 review, point 5)."""
    from opspilot.agent.diagnosis import validate_diagnosis

    if not isinstance(diagnosis, dict):
        raise TypeError("a check takes one diagnosis (a dict); a run without a diagnosis can't be checked")
    if diagnosis.get("case_id") != case_id:
        raise ValueError(f"diagnosis is for {diagnosis.get('case_id')!r}, not {case_id!r}")
    if errs := validate_diagnosis(diagnosis, case_id=case_id):
        raise ValueError(f"invalid diagnosis for {case_id}: " + "; ".join(errs))


def claimed_signals(diagnosis: dict) -> tuple[str, list[str]]:
    """(root-cause service, signals of its anomaly claims, in claim order, without duplicates)."""
    rc = diagnosis["root_cause"]["service"]
    out: list[str] = []
    for c in diagnosis.get("claims", []):
        if c.get("type") == "anomaly" and c.get("service") == rc and c.get("signal") and c["signal"] not in out:
            out.append(c["signal"])
    return rc, out


def check2(diagnosis: dict, data: dict[str, SignalData], window: Window, cfg: Check2Config) -> CheckResult:
    """Pure check 2. `data` maps each claimed signal to its baseline and points (see run_check2)."""
    rc, signals = claimed_signals(diagnosis)
    if not signals:
        return CheckResult(check_id="check2", status="abstain",
                           reason=f"no anomaly claim with a signal on the root-cause service {rc}",
                           evidence_ids_used=[],
                           missing_evidence=[f"an anomaly claim with a signal on root-cause service {rc}"])
    scan = scan_signals(rc, {s: data.get(s, SignalData(None)) for s in signals}, window, cfg.onset)
    if scan.onsets:
        first = scan.earliest
        others = [describe(o) for o in scan.onsets if o is not first]
        reason = (f"{rc}: {describe(first)} in {window}"
                  + (f"; also {', '.join(others)}" if others else "")
                  + (f"; no onset in {scan.quiet}" if scan.quiet else "")
                  + (f"; missing {scan.missing}" if scan.missing else ""))
        ids = [i for o in [first, *[o for o in scan.onsets if o is not first]] for i in o.evidence_ids]
        quiet = ([(f"claimed signal(s) on {rc} besides the onset in {first.signal} ({window}): "
                   f"{_NEGATIVE} for {scan.quiet}")] if scan.quiet else [])
        return CheckResult(check_id="check2", status="pass", reason=reason,
                           evidence_ids_used=list(dict.fromkeys(ids)), missing_evidence=[*quiet, *scan.missing])
    if scan.missing:
        # A data gap next to the quiet signals: not M2 evidence, so quiet signals stay in reason only (B1).
        return CheckResult(check_id="check2", status="abstain",
                           reason=f"{rc}: no onset in {scan.quiet or 'any signal with data'}, and "
                                  f"{len(scan.missing)} claimed signal(s) lack a usable baseline or data, or "
                                  f"have an onset cut off by the window start, in {window}",
                           evidence_ids_used=scan.baseline_ids, missing_evidence=scan.missing)
    return CheckResult(check_id="check2", status="fail",
                       reason=f"{rc}: no run of {cfg.onset.persistence_points} anomalous {unit_name(cfg.onset)} in {window} "
                              f"for claimed signal(s) {scan.quiet}",
                       evidence_ids_used=scan.baseline_ids,
                       missing_evidence=[(f"root-cause onset for {rc} (signals {signals}) in {window}: "
                                         f"{_NEGATIVE} for {scan.quiet}")])


def _con(tools):
    from opspilot.tools.backend import EvidenceTools
    return (tools or EvidenceTools(log_calls=False)).con


def run_check2(case_id: str, diagnosis: dict, *, tools=None, cfg: Check2Config | None = None, held_out=None) -> CheckResult:
    """Check 2 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_cases_allowed

    if not isinstance(case_id, str):
        raise TypeError("run_check2 takes one case_id")
    assert_cases_allowed([case_id], held_out)   # a test case needs a HeldOutPass (open_held_out, #101)
    _validate(diagnosis, case_id)
    cfg = cfg or load_check2_config()
    con = _con(tools)
    times = load_case_times(con, case_id)
    if times is None:
        return CheckResult(check_id="check2", status="abstain", reason=f"case {case_id} is not in the evidence store",
                           evidence_ids_used=[], missing_evidence=[f"case {case_id} in the evidence store"])
    window = search_window(times["alert_ts"], cfg.onset)
    rc, signals = claimed_signals(diagnosis)
    data = {s: load_signal(con, case_id, rc, s, window, cfg.signal_type) for s in signals}
    return check2(diagnosis, data, window, cfg)


def main(argv: list[str] | None = None) -> int:
    """python -m opspilot.verifier.check2 --case <dev case> --diagnosis <file>. One case; no API calls."""
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Check 2 on one dev case (prints a CheckResult as JSON).")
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
    print(json.dumps(run_check2(args.case, diag).model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
