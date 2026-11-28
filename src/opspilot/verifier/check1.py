"""Check 1: evidence exists (task 1.6, Stage 1 prototype; owner Rohit).

Definition: DRAFT, docs/verifier/check_definitions_draft.md "Check 1", not confirmed by the team.
Every rule and threshold comes from configs/verifier.toml [check1] (PROVISIONAL).

For one diagnosis, using only stored evidence (read-only, through EvidenceTools.get_evidence):

fail     a cited ID is malformed, belongs to another case, or doesn't exist (fabricated citation);
         or a claim's structured field is contradicted by its cited records:
           - service (anomaly / fault_signature claims only, [check1] service_rule_claim_types):
             none of the cited records names claim.service (service field, or an endpoint of a
             cited edge of any type). Other cited records, e.g. the alert's entry service or
             downstream hops, are context, not contradictions;
           - signal: none of the cited records with a signal field carries claim.signal (B rate
             baselines, signal 'all', are skipped);
           - onset_ts: outside [earliest - tol, latest + tol] of the claim's cited observation
             timestamps;
         or (with a run record, [check1].unseen_evidence = "fail") a cited ID exists but was never
         returned by the agent's tool calls (shown evidence, e.g. the alert, counts as returned:
         the agent's run record excludes it).
abstain  nothing contradicts, but a field can't be confirmed from trusted fields (no cited record
         names a service / carries a signal / has an observation time). Each item is named in
         missing_evidence, which is also kept on fail.
pass     every cited ID exists in this case and every checked field is confirmed.

onset_tolerance_s and unseen_evidence fill values the draft leaves open ([NEEDS]); they stay
provisional pending a team decision in docs/DECISIONS.md (Adhi's PR #13 review, point 5).

With a run record, run_check1 requires the diagnosis to be the run record's own, unchanged: a copy
whose `produced_by` was stripped (or otherwise edited) is refused as a different diagnosis.

Untrusted fields (store trust tag 'untrusted', e.g. log message/template) are never read: the
config may not map a service or signal to one, so they can't count as proof (draft, shared
conventions). Values quoted in `statement` aren't checked (Q1: diagnosis schema v1 has no value
field; no schema v2 here). Single case per call; dev cases only.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from opspilot.agent.diagnosis import cited_evidence_ids
from opspilot.ingest.schema import KIND_TO_TABLE, TABLES

from .record import CONFIG_PATH, EVIDENCE_ID_PATTERN, CheckResult, config_hash

_ID = re.compile(EVIDENCE_ID_PATTERN)
_UNSEEN = {"fail", "abstain"}
_EDGE_RULES = {"at_least_one"}


class Check1ConfigError(ValueError):
    """configs/verifier.toml [check1] is missing, malformed, or maps to an untrusted field."""


@dataclass(frozen=True)
class Check1Config:
    onset_tolerance_s: float
    unseen_evidence: str
    service_rule_claim_types: frozenset[str]
    match_rule: str
    edge_service_rule: str
    time_field: dict[str, str]
    service_field: dict[str, str]
    signal_field: dict[str, str]
    config_sha256: str


def _trust(kind: str, field: str) -> str | None:
    table = KIND_TO_TABLE.get(kind)
    if table is None:
        return None
    for c, _, t, _ in TABLES[table]["columns"]:
        if c == field:
            return t
    return None


def load_check1_config(path: Path = CONFIG_PATH) -> Check1Config:
    with open(path, "rb") as fh:
        doc = tomllib.load(fh)
    c = doc.get("check1")
    if not isinstance(c, dict):
        raise Check1ConfigError(f"{path}: missing [check1] table")
    need = {"onset_tolerance_s", "unseen_evidence", "service_rule_claim_types", "match_rule",
            "edge_service_rule", "time_field", "service_field", "signal_field"}
    if missing := sorted(need - set(c)):
        raise Check1ConfigError(f"{path}: [check1] is missing {missing}")
    if extra := sorted(set(c) - need):
        raise Check1ConfigError(f"{path}: [check1] has unknown keys {extra}")
    errs: list[str] = []
    tol = c["onset_tolerance_s"]
    if isinstance(tol, bool) or not isinstance(tol, (int, float)) or tol < 0:
        errs.append(f"onset_tolerance_s must be a number >= 0, got {tol!r}")
    if c["unseen_evidence"] not in _UNSEEN:
        errs.append(f"unseen_evidence must be one of {sorted(_UNSEEN)}, got {c['unseen_evidence']!r}")
    ct = c["service_rule_claim_types"]
    if not (isinstance(ct, list) and ct and all(isinstance(x, str) and x for x in ct)):
        errs.append(f"service_rule_claim_types must be a non-empty list of claim types, got {ct!r}")
    if c["match_rule"] != "at_least_one":
        errs.append(f"match_rule {c['match_rule']!r} is not implemented (at_least_one)")
    if c["edge_service_rule"] not in _EDGE_RULES:
        errs.append(f"edge_service_rule {c['edge_service_rule']!r} is not implemented ({sorted(_EDGE_RULES)})")
    for name in ("time_field", "service_field", "signal_field"):
        m = c[name]
        if not isinstance(m, dict):
            errs.append(f"[check1.{name}] must be a table kind -> field")
            continue
        for kind, field in m.items():
            t = _trust(kind, field)
            if kind == "E":
                errs.append(f"[check1.{name}].E: edges are matched by edge_service_rule, not a field")
            elif t is None:
                errs.append(f"[check1.{name}].{kind} = {field!r}: no such kind/field in the store schema")
            elif t == "untrusted":
                errs.append(f"[check1.{name}].{kind} = {field!r} is an untrusted field; untrusted fields "
                            "never count as proof")
    if errs:
        raise Check1ConfigError(f"{path}: [check1]: " + "; ".join(errs))
    return Check1Config(onset_tolerance_s=float(tol), unseen_evidence=c["unseen_evidence"],
                        service_rule_claim_types=frozenset(c["service_rule_claim_types"]),
                        match_rule=c["match_rule"], edge_service_rule=c["edge_service_rule"], time_field=dict(c["time_field"]),
                        service_field=dict(c["service_field"]), signal_field=dict(c["signal_field"]),
                        config_sha256=config_hash(path))


def _ts(v) -> datetime | None:
    """A stored timestamp. Raises on one without a time zone instead of skipping it (Sonika's
    PR #13 review, point 2): the store uses TIMESTAMPTZ, so a naive time is a data error."""
    if v is None:
        return None
    t = datetime.fromisoformat(str(v))
    if t.utcoffset() is None:
        raise ValueError(f"stored timestamp {v!r} has no time zone")
    return t


def _claim_ts(v) -> datetime | None:
    """A claim's onset_ts (diagnosis input): None if it isn't a UTC time (reported as a fail)."""
    try:
        t = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return t if t.utcoffset() is not None else None


def _kind(eid: str) -> str:
    return eid.split("/")[1]


def check1(diagnosis: dict, records: dict[str, dict | None], cfg: Check1Config,
           run_record: dict | None = None) -> CheckResult:
    """Check 1 on one diagnosis. `records` maps every cited ID to its stored record (None if it
    doesn't exist), as EvidenceTools.get_evidence() returns it. Pure: no store access here."""
    case_id = diagnosis["case_id"]
    fails: list[str] = []
    missing: list[str] = []
    notes: list[str] = []
    cited = cited_evidence_ids(diagnosis)

    resolved: set[str] = set()
    for eid in cited:
        if not _ID.match(eid):
            fails.append(f"{eid}: not a valid evidence ID")
        elif not eid.startswith(f"{case_id}/"):
            fails.append(f"{eid}: belongs to another case, not {case_id}")
        elif records.get(eid) is None:
            fails.append(f"{eid}: does not exist in the store")
        elif records[eid].get("case_id") != case_id or records[eid].get("evidence_id") != eid:
            fails.append(f"{eid}: the stored record does not match the ID")
        else:
            resolved.add(eid)

    for c in diagnosis.get("claims") or []:
        cid, svc = c["claim_id"], c["service"]
        recs = [(e, records[e]) for e in c["evidence_ids"] if e in resolved]

        # Service rule (anomaly/fault_signature claims only): at least one cited record names the
        # claimed service (a service field, or an endpoint of a cited edge). Others are context.
        if c.get("type") in cfg.service_rule_claim_types:
            named = [(e, r.get(cfg.service_field[_kind(e)])) for e, r in recs if _kind(e) in cfg.service_field]
            named = [(e, v) for e, v in named if v not in (None, "")]      # a record without the field names nothing
            edges = [(e, r) for e, r in recs if _kind(e) == "E"]
            hit = any(v == svc for _, v in named) or any(svc in (r.get("src"), r.get("dst")) for _, r in edges)
            if not hit and (named or edges):
                seen_svcs = sorted({str(v) for _, v in named} | {f"{r.get('src')}->{r.get('dst')}" for _, r in edges})
                fails.append(f"{cid}: service {svc!r} is named by none of its cited records ({', '.join(seen_svcs)})")
            elif not hit:
                missing.append(f"{cid}: a cited record naming service {svc!r}")

        # Signal rule: at least one cited record carries the claimed signal. B rate baselines
        # (signal 'all') are not signals and are skipped.
        if c.get("signal"):
            with_sig = [(e, r.get(cfg.signal_field[_kind(e)])) for e, r in recs if _kind(e) in cfg.signal_field]
            with_sig = [(e, v) for e, v in with_sig if not (_kind(e) == "B" and v == "all")]
            if with_sig and not any(v == c["signal"] for _, v in with_sig):
                fails.append(f"{cid}: signal {c['signal']!r} is carried by none of its cited records "
                             f"({', '.join(sorted({str(v) for _, v in with_sig}))})")
            elif not with_sig:
                missing.append(f"{cid}: a cited record with a trusted signal field for signal {c['signal']!r}")

        if c.get("onset_ts"):
            onset = _claim_ts(c["onset_ts"])
            times = [t for e, r in recs if _kind(e) in cfg.time_field and (t := _ts(r.get(cfg.time_field[_kind(e)])))]
            if onset is None:
                fails.append(f"{cid}: onset_ts {c['onset_ts']!r} is not a UTC time")
            elif not times:
                missing.append(f"{cid}: a cited observation record (timestamped) for onset_ts {c['onset_ts']}")
            else:
                tol = timedelta(seconds=cfg.onset_tolerance_s)
                lo, hi = min(times), max(times)
                if not (lo - tol <= onset <= hi + tol):
                    fails.append(f"{cid}: onset_ts {onset.isoformat()} is outside its cited records' time range "
                                 f"[{lo.isoformat()}, {hi.isoformat()}] +/- {cfg.onset_tolerance_s:g} s")

    if run_record is None:
        notes.append("no run record given, so the unseen-evidence rule was not applied")
    else:
        if "cited_but_unseen_evidence_ids" not in run_record:
            raise ValueError("run record has no cited_but_unseen_evidence_ids")
        unseen = [e for e in run_record["cited_but_unseen_evidence_ids"] if e in resolved]
        if unseen:
            msg = f"cited but never returned by the agent's tool calls: {', '.join(unseen)}"
            if cfg.unseen_evidence == "fail":
                fails.append(msg)
            else:
                missing.append(f"tool-call results containing {', '.join(unseen)}")

    used = [e for e in cited if e in resolved]
    n = len(cited)
    # On fail, missing_evidence keeps whatever else couldn't be confirmed (Sonika's PR #13 review,
    # point 3: it helps failure-mode coding of wrong runs).
    if fails:
        status, reason = "fail", f"{len(fails)} problem(s): " + "; ".join(fails)
    elif missing:
        status, reason = "abstain", "nothing contradicts the stored records, but not every field could be confirmed"
    else:
        status, reason = "pass", f"all {n} cited ID(s) exist in {case_id} and match each claim's service, signal and onset"
    if notes:
        reason += f" ({'; '.join(notes)})"
    return CheckResult(check_id="check1", status=status, reason=reason, evidence_ids_used=used,
                       missing_evidence=missing)


def run_check1(case_id: str, diagnosis: dict, run_record: dict | None = None, *, tools=None,
               cfg: Check1Config | None = None, held_out=None) -> CheckResult:
    """Check 1 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_cases_allowed

    if not isinstance(case_id, str):
        raise TypeError("run_check1 takes one case_id")
    assert_cases_allowed([case_id], held_out)   # a test case needs a HeldOutPass (open_held_out, #101)
    if diagnosis.get("case_id") != case_id:
        raise ValueError(f"diagnosis is for {diagnosis.get('case_id')!r}, not {case_id!r}")
    if run_record is not None and (run_record.get("case_id") != case_id or run_record.get("diagnosis") != diagnosis):
        raise ValueError("the run record is for another case or carries a different diagnosis")
    cfg = cfg or load_check1_config()
    if tools is None:
        from opspilot.tools.backend import EvidenceTools
        tools = EvidenceTools(log_calls=False)
    cited = cited_evidence_ids(diagnosis)
    well_formed = [e for e in cited if _ID.match(e) and e.startswith(f"{case_id}/")]
    records = tools.get_evidence(well_formed) if well_formed else {}
    return check1(diagnosis, records, cfg, run_record=run_record)


def main(argv: list[str] | None = None) -> int:
    """python -m opspilot.verifier.check1 --case <dev case> (--diagnosis <file> | --run <agent run>)

    Prints the check-1 result as JSON. One case per call. Free: no API calls."""
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier.check1")
    ap.add_argument("--case", required=True, help="one dev case_id")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--diagnosis", help="a bare diagnosis JSON (the unseen-evidence rule is skipped)")
    g.add_argument("--run", help="Adhi's agent run record (status submitted)")
    a = ap.parse_args(argv)
    with open(a.diagnosis or a.run, encoding="utf-8") as fh:
        doc = json.load(fh)
    run = None
    if a.run:
        if doc.get("status") != "submitted" or not doc.get("diagnosis"):
            raise SystemExit(f"run {doc.get('run_id')} has status {doc.get('status')!r} and no diagnosis")
        run, doc = doc, doc["diagnosis"]
    res = run_check1(a.case, doc, run)
    print(json.dumps(res.model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
