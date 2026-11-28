"""Check 5: the claimed fault type's signature shows on the root-cause service (task 2.2,
pre-Gate-1 prototype; owner Rohit).

Definition: DRAFT, docs/verifier/check_definitions_draft.md "Check 5", not confirmed by the team.
Library: configs/fault_signatures.toml (DRAFT, provisional; simple_metrics (K) names). Every entry
is a HYPOTHESIS (source = "hypothesis") written before any dev inspection, to be validated on dev
at task 2.9 (Adhi's PR #17 review, point 2). Rules: configs/verifier.toml [check5]; onsets from the
shared [onset] detector, in each signature metric's direction, with the same cut-off rule as
checks 2 and 3 (an onset whose run starts at the window's first point is missing evidence).
Doc: docs/verifier/CHECK5.md.

Reads root_cause.fault_type and root_cause.service, and (with [check5].verify_claims = true) the
`service` and `signal` of the diagnosis's fault_signature claims (task 2.2 strengthening, design note
docs/verifier/CHECK5_STRENGTHEN.md section 5 (d); Rohit, 2026-11-24; provisional D5 row).

Check 5 reads K (simple_metrics), and every K series is a point-for-point copy of one M series
(CHECK5_STRENGTHEN.md section 2), so its signature evidence is BARO's input. Relevant for Gate 1 G1a.

Claim rule (narrow): a fault_signature claim that names a `signal` is judged on the claimed service's
M series (metrics table, metric baseline), with the shared detector and no direction (claims carry
none). Refuted = baseline and points in the window and no onset. Claims without a signal are not
judged; a claim that can't be judged (no baseline, no points, cut-off onset) is listed as missing
evidence but doesn't change the status by itself. The rule doesn't depend on the library.

fail     a fault_signature claim is refuted (checked first, library or not); or every signature
         metric has a K baseline and points in the window, and none shows an onset in its direction.
pass     no claim is refuted, and some metric of root_cause.fault_type's signature shows an onset on
         root_cause.service in its direction (up/down).
abstain  (not applicable, no missing evidence) the fault type has no library entry ("unknown", or one
         removed for the hidden-fault test) and [check5].no_signature = "not_applicable" (#37,
         2026-11-27: a gap in the library isn't missing evidence about the case, so the other checks
         decide). With no_signature = "abstain" (the frozen pilot config, D12) it is an abstain with
         missing evidence "fault signature for <type>" instead.
abstain  (missing evidence) a signature metric has no usable K baseline (store v1.2.0 has K
         baselines, but not for series with no data in the baseline window; the verifier never
         computes them), no points, or an onset cut off by the window start, and no other one
         shows an onset. This includes the RE3 code-level types f1-f5, which have library entries
         (`error` up) but usually no K `error` baseline or points (CHECK5_STRENGTHEN.md (c)).

Single case per call; dev cases only; read-only. Returns a CheckResult, not a verdict record.
"""
from __future__ import annotations

import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .onset import (
    DIRECTIONS,
    OnsetConfig,
    OnsetConfigError,
    SignalData,
    Window,
    describe,
    load_case_times,
    load_signal,
    parse_onset_config,
    parse_persistence,
    scan_signals,
    search_window,
    unit_name,
    with_unit,
)
from .record import CONFIG_PATH, PROJECT_ROOT, CheckResult, config_hash

_KEYS = ("library", "library_sha256", "baseline_signal_type", "no_signature")
# [check5].no_signature: what a fault type with no library entry gives. "abstain" = abstain with missing
# evidence (router: not_sure; the frozen pilot config). "not_applicable" = abstain with no missing evidence
# (router: neutral, not counted as applicable, D9 (c)); decided on #37, 2026-11-27 (D5 row).
NO_SIGNATURE = ("abstain", "not_applicable")
# Optional keys (2026-11-25: absent = unset = off / current behaviour, so the frozen pilot config still loads):
# persistence_unit (absent: the detector default "points") and verify_claims (absent: false, claims not read).
_OPTIONAL = ("persistence_unit", "persistence_duration_s", "verify_claims")
# Prefix of a refuted-claim reason (the hidden-fault test, task 4.2, tells claim fails from signature ones).
REFUTED = "fault_signature claim refuted"
_ENTRY_KEYS = ("metrics", "reason", "source")
# Where an entry comes from. Only "hypothesis" exists so far: written before any dev inspection,
# not from a cited source (Adhi's PR #17 review, point 2). Anything else is refused (fail closed).
SOURCES = ("hypothesis",)
LIBRARY_SCHEMA = "fault_signatures/1"
LIBRARY_TABLE = "simple_metrics"
# simple_metrics (K) metric names, docs/data/STORE_SCHEMA.md / src/opspilot/ingest/schema.py.
K_METRICS = ("cpu", "mem", "diskio", "socket", "latency-50", "latency-90", "error", "workload")
MAX_METRICS = 2


class Check5ConfigError(ValueError):
    """[check5] or the fault signature library is missing, malformed, or doesn't match its pin."""


@dataclass(frozen=True)
class Signature:
    fault_type: str
    metrics: tuple[tuple[str, str], ...]  # (K metric, direction)
    reason: str
    source: str


@dataclass(frozen=True)
class Check5Config:
    library: Path
    library_sha256: str
    baseline_signal_type: str
    no_signature: str
    signatures: dict[str, Signature]
    onset: OnsetConfig  # [onset], with [check5].persistence_unit applied (with_unit)
    verify_claims: bool = False  # [check5].verify_claims; absent = False (off, current behaviour)


def _fault_types() -> tuple[str, ...]:
    from opspilot.agent import config as agent_config
    return tuple(agent_config.FAULT_TYPES)


def parse_library(data: dict, path: Path | str) -> dict[str, Signature]:
    errs: list[str] = []
    if data.get("schema") != LIBRARY_SCHEMA:
        errs.append(f"schema must be {LIBRARY_SCHEMA!r}")
    if data.get("table") != LIBRARY_TABLE:
        errs.append(f"table must be {LIBRARY_TABLE!r}")
    if extra := sorted(set(data) - {"schema", "table", "signatures"}):
        errs.append(f"unknown top-level keys {extra}")
    sigs = data.get("signatures")
    if not isinstance(sigs, dict) or not sigs:
        errs.append("[signatures] must be a non-empty table")
        sigs = {}
    allowed = set(_fault_types()) - {"unknown"}
    out: dict[str, Signature] = {}
    for ft, entry in sigs.items():
        if ft not in allowed:
            errs.append(f"signatures.{ft}: not a fault type with a signature (allowed {sorted(allowed)})")
            continue
        if not isinstance(entry, dict) or set(entry) != set(_ENTRY_KEYS):
            errs.append(f"signatures.{ft} must have exactly {list(_ENTRY_KEYS)}")
            continue
        ms = entry["metrics"]
        if not (isinstance(ms, list) and 1 <= len(ms) <= MAX_METRICS):
            errs.append(f"signatures.{ft}.metrics must list 1 to {MAX_METRICS} metrics")
            continue
        pairs = []
        for m in ms:
            if not (isinstance(m, dict) and set(m) == {"signal", "direction"}):
                errs.append(f"signatures.{ft}.metrics entries must have exactly signal and direction")
            elif m["signal"] not in K_METRICS:
                errs.append(f"signatures.{ft}: {m['signal']!r} is not a simple_metrics name {list(K_METRICS)}")
            elif m["direction"] not in DIRECTIONS:
                errs.append(f"signatures.{ft}: direction must be one of {list(DIRECTIONS)}")
            else:
                pairs.append((m["signal"], m["direction"]))
        if len({s for s, _ in pairs}) != len(pairs):
            errs.append(f"signatures.{ft}: a metric is listed twice")
        if not (isinstance(entry["reason"], str) and entry["reason"]):
            errs.append(f"signatures.{ft}.reason must be a non-empty string")
        if entry["source"] not in SOURCES:
            errs.append(f"signatures.{ft}.source must be one of {list(SOURCES)}, got {entry['source']!r}")
        out[ft] = Signature(ft, tuple(pairs), entry["reason"] if isinstance(entry["reason"], str) else "",
                            entry["source"])
    if errs:
        raise Check5ConfigError(f"{path}: " + "; ".join(errs))
    return out


def parse_check5_config(data: dict, path: Path | str = CONFIG_PATH, root: Path = PROJECT_ROOT) -> Check5Config:
    section = data.get("check5")
    if not isinstance(section, dict) or set(section) - set(_OPTIONAL) != set(_KEYS):
        raise Check5ConfigError(f"{path}: [check5] must have exactly {list(_KEYS)} (and may have {list(_OPTIONAL)})")
    if section["no_signature"] not in NO_SIGNATURE:
        raise Check5ConfigError(f"{path}: [check5].no_signature must be one of {list(NO_SIGNATURE)}, "
                                f"got {section['no_signature']!r}")
    if not (isinstance(section["baseline_signal_type"], str) and section["baseline_signal_type"]):
        raise Check5ConfigError(f"{path}: [check5].baseline_signal_type must be a non-empty string")
    verify_claims = section.get("verify_claims", False)    # absent = off (current behaviour)
    if not isinstance(verify_claims, bool):
        raise Check5ConfigError(f"{path}: [check5].verify_claims must be true or false")
    try:
        unit, dur = parse_persistence(section, "[check5]")
    except OnsetConfigError as e:
        raise Check5ConfigError(f"{path}: {e}") from e
    lib = Path(section["library"])
    lib = lib if lib.is_absolute() else root / lib
    if not lib.exists():
        raise Check5ConfigError(f"{path}: fault signature library {lib} not found")
    if (got := config_hash(lib)) != section["library_sha256"]:
        raise Check5ConfigError(f"{path}: library {lib} hashes to {got}, but [check5].library_sha256 is "
                                f"{section['library_sha256']}; update both together")
    with open(lib, "rb") as fh:
        signatures = parse_library(tomllib.load(fh), lib)
    return Check5Config(lib, section["library_sha256"], section["baseline_signal_type"],
                        section["no_signature"], signatures,
                        with_unit(parse_onset_config(data.get("onset"), path), unit, dur), verify_claims)


def load_check5_config(path: Path | str = CONFIG_PATH, root: Path = PROJECT_ROOT) -> Check5Config:
    with open(path, "rb") as fh:
        return parse_check5_config(tomllib.load(fh), path, root)


def signature_claims(diagnosis: dict) -> list[tuple[str, str]]:
    """(service, signal) of the fault_signature claims that name a signal, in claim order, no duplicates."""
    out: list[tuple[str, str]] = []
    for c in diagnosis.get("claims") or []:
        if (c.get("type") == "fault_signature" and c.get("signal") and c.get("service")
                and (k := (c["service"], c["signal"])) not in out):
            out.append(k)
    return out


@dataclass
class ClaimScan:
    refuted: list[str]
    missing: list[str]
    supported_ids: list[str]
    baseline_ids: list[str]


def scan_claims(diagnosis: dict, claim_data: dict[tuple[str, str], SignalData], window: Window,
                cfg: Check5Config) -> ClaimScan:
    """The claim rule (module docstring). claim_data maps (service, signal) to its M baseline and points."""
    out = ClaimScan([], [], [], [])
    if not cfg.verify_claims:
        return out
    for svc, signal in signature_claims(diagnosis):
        scan = scan_signals(svc, {signal: claim_data.get((svc, signal), SignalData(None))}, window, cfg.onset)
        out.baseline_ids += [i for i in scan.baseline_ids if i not in out.baseline_ids]
        if scan.onsets:
            out.supported_ids += [i for i in scan.onsets[0].evidence_ids if i not in out.supported_ids]
        elif scan.quiet:
            out.refuted.append(f"{svc} {signal}")
        else:
            out.missing += [f"fault_signature claim on {svc} {signal}: {m}" for m in scan.missing]
    return out


def check5(diagnosis: dict, data: dict[str, SignalData], window: Window, cfg: Check5Config,
           claim_data: dict[tuple[str, str], SignalData] | None = None) -> CheckResult:
    """Pure check 5. `data` maps each signature metric to its K baseline (None if missing) and points;
    `claim_data` maps each claimed (service, signal) to its M baseline and points (claim rule)."""
    rc = diagnosis["root_cause"]["service"]
    ft = diagnosis["root_cause"]["fault_type"]
    claims = scan_claims(diagnosis, claim_data or {}, window, cfg)
    if claims.refuted:
        return CheckResult(check_id="check5", status="fail",
                           reason=f"{REFUTED}: no run of {cfg.onset.persistence_points} anomalous "
                                  f"{unit_name(cfg.onset)} in {window} for {', '.join(claims.refuted)} "
                                  f"(data present)",
                           evidence_ids_used=claims.baseline_ids, missing_evidence=claims.missing)
    sig = cfg.signatures.get(ft)
    if sig is None and cfg.no_signature == "not_applicable":
        # Not applicable: an abstain with NO missing evidence, so the router ignores it (rule 3, neutral) and it
        # doesn't count as applicable (D9 (c)). Claims check 5 couldn't judge go in the reason, not in
        # missing_evidence, which would make this a missing-evidence abstain (not_sure).
        unjudged = f"; unjudged claims: {'; '.join(claims.missing)}" if claims.missing else ""
        return CheckResult(check_id="check5", status="abstain",
                           reason=f"not applicable: fault type {ft!r} has no entry in the signature library{unjudged}",
                           evidence_ids_used=list(dict.fromkeys(claims.baseline_ids + claims.supported_ids)),
                           missing_evidence=[])
    if sig is None:
        return CheckResult(check_id="check5", status="abstain",
                           reason=f"fault type {ft!r} has no entry in the signature library",
                           evidence_ids_used=list(dict.fromkeys(claims.baseline_ids + claims.supported_ids)),
                           missing_evidence=[f"fault signature for {ft}", *claims.missing])
    missing = [f"no K baseline for {rc} {s}" for s, _ in sig.metrics if data.get(s, SignalData(None)).baseline is None]
    present = {s: data[s] for s, _ in sig.metrics if data.get(s, SignalData(None)).baseline is not None}
    scan = scan_signals(rc, present, window, cfg.onset, dict(sig.metrics))
    expected = ", ".join(f"{s} {d}" for s, d in sig.metrics)
    if scan.onsets:
        first = scan.earliest
        ids = [i for o in [first, *[o for o in scan.onsets if o is not first]] for i in o.evidence_ids]
        return CheckResult(check_id="check5", status="pass",
                           reason=f"{ft} signature ({expected}) on {rc}: {describe(first)} in {window}",
                           evidence_ids_used=list(dict.fromkeys(ids + claims.supported_ids)),
                           missing_evidence=claims.missing)
    missing += scan.missing
    if missing:
        return CheckResult(check_id="check5", status="abstain",
                           reason=f"{ft} signature ({expected}) on {rc} can't be judged: "
                                  f"{len(missing)} signature metric(s) lack a usable K baseline or data, or "
                                  f"have an onset cut off by the window start",
                           evidence_ids_used=list(dict.fromkeys(scan.baseline_ids + claims.supported_ids)),
                           missing_evidence=missing + claims.missing)
    return CheckResult(check_id="check5", status="fail",
                       reason=f"{ft} signature ({expected}) on {rc}: no run of {cfg.onset.persistence_points} "
                              f"anomalous {unit_name(cfg.onset)} in the expected direction in {window}",
                       evidence_ids_used=list(dict.fromkeys(scan.baseline_ids + claims.supported_ids)),
                       missing_evidence=claims.missing)


def run_check5(case_id: str, diagnosis: dict, *, tools=None, cfg: Check5Config | None = None, held_out=None) -> CheckResult:
    """Check 5 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_cases_allowed

    from .check2 import _con, _validate

    if not isinstance(case_id, str):
        raise TypeError("run_check5 takes one case_id")
    assert_cases_allowed([case_id], held_out)   # a test case needs a HeldOutPass (open_held_out, #101)
    _validate(diagnosis, case_id)  # as checks 2 and 3 (Adhi's PR #15 review, point 5)
    cfg = cfg or load_check5_config()
    con = _con(tools)
    times = load_case_times(con, case_id)
    if times is None:
        return CheckResult(check_id="check5", status="abstain", reason=f"case {case_id} is not in the evidence store",
                           evidence_ids_used=[], missing_evidence=[f"case {case_id} in the evidence store"])
    window = search_window(times["alert_ts"], cfg.onset)
    rc, ft = diagnosis["root_cause"]["service"], diagnosis["root_cause"]["fault_type"]
    sig = cfg.signatures.get(ft)
    data = {s: load_signal(con, case_id, rc, s, window, cfg.baseline_signal_type, table=LIBRARY_TABLE)
            for s, _ in (sig.metrics if sig else ())}
    claim_data = ({k: load_signal(con, case_id, k[0], k[1], window, "metric", table="metrics")
                   for k in signature_claims(diagnosis)} if cfg.verify_claims else {})
    return check5(diagnosis, data, window, cfg, claim_data)


def main(argv: list[str] | None = None) -> int:
    """python -m opspilot.verifier.check5 --case <dev case> --diagnosis <file>. One case; no API calls."""
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Check 5 on one dev case (prints a CheckResult as JSON).")
    ap.add_argument("--case", required=True, help="one dev case_id")
    ap.add_argument("--diagnosis", required=True, help="a diagnosis JSON (or an agent run record)")
    args = ap.parse_args(argv)
    with open(args.diagnosis, encoding="utf-8") as fh:
        doc = json.load(fh)
    diag = doc.get("diagnosis") if doc.get("record_type") == "agent_run" else doc
    if not isinstance(diag, dict):
        # A run that didn't submit has diagnosis null (same as checks 2 and 3).
        print(f"run {doc.get('run_id')!r} has status {doc.get('status')!r} and no diagnosis; nothing to check",
              file=sys.stderr)
        return 2
    print(json.dumps(run_check5(args.case, diag).model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
