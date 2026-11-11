"""Check 4: propagation path, directed (task 2.1; owner Rohit). PRE-GATE-1 PROTOTYPE.

The plan puts task 2.1 after Gate 1 (Stage 2); rule G1c may reorder or change it. Built early at
Rohit's request, 2026-11-11. Definition: DRAFT, docs/verifier/check_definitions_draft.md "Check 4";
plan wording: "directed, every-hop-anomalous path, using caller/callee direction from spans".
Every rule comes from configs/verifier.toml [check4] and [onset] (PROVISIONAL).

For the diagnosis's propagation_path claims (path ordered root cause -> symptom):

abstain  the case has no traces (all Sock Shop: not applicable); no propagation_path claim; or a
         service on the path has no baselined series of its judged signals (can't be judged).
fail     path[0] != root_cause.service or path[-1] != cases.symptom_service; a hop (a, b) has no
         call/entry_call edge with src = b, dst = a in call_graph (calls run symptom -> cause, so
         the path walks dst -> src: verifier_interfaces.md I1; shared_host edges never count); or
         a service on the path has data for its judged signals ([check4] hop_signals: latency and
         error; plus, for the root cause, its claimed signals) and none shows an onset.
pass     endpoints right, every hop has a directed edge, every service on the path shows an onset.

Per-hop anomaly goes through `hop_onset`, which today calls a STAND-IN detector
(check4_onset_standin.py) using the shared [onset] settings. When the shared detector (onset.py,
checks 2-3) is on dev, `hop_onset` calls it instead and the stand-in is deleted.
Single case per call; dev cases only. Reads the store only.
"""
from __future__ import annotations

import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from .record import CONFIG_PATH, CheckResult, config_hash

_EDGE_TYPES = {"call", "entry_call"}     # shared_host is never allowed


class Check4ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Check4Config:
    edge_types: frozenset[str]
    direction: str
    require_endpoints: bool
    hop_signals: tuple[str, ...]
    root_cause_claimed_signals: bool
    no_traces: str
    config_sha256: str


def load_check4_config(path: Path = CONFIG_PATH) -> Check4Config:
    with open(path, "rb") as fh:
        c = tomllib.load(fh).get("check4")
    if not isinstance(c, dict):
        raise Check4ConfigError(f"{path}: missing [check4] table")
    keys = {"edge_types", "direction", "require_endpoints", "hop_signals", "root_cause_claimed_signals", "no_traces"}
    if set(c) != keys:
        raise Check4ConfigError(f"{path}: [check4] must have exactly {sorted(keys)}, got {sorted(c)}")
    errs = []
    et = c["edge_types"]
    if not (isinstance(et, list) and et and set(et) <= _EDGE_TYPES):
        errs.append(f"edge_types must be a non-empty subset of {sorted(_EDGE_TYPES)} "
                    f"(shared_host never counts), got {et!r}")
    if c["direction"] != "dst_to_src":
        errs.append(f"direction {c['direction']!r} is not implemented (dst_to_src, I1)")
    if c["require_endpoints"] is not True:
        errs.append("require_endpoints = false is not implemented")
    hs = c["hop_signals"]
    if not (isinstance(hs, list) and hs and all(isinstance(x, str) and x for x in hs) and len(set(hs)) == len(hs)):
        errs.append(f"hop_signals must be a non-empty list of distinct metric names, got {hs!r}")
    if not isinstance(c["root_cause_claimed_signals"], bool):
        errs.append("root_cause_claimed_signals must be true or false")
    if c["no_traces"] != "abstain":
        errs.append(f"no_traces {c['no_traces']!r} is not implemented (abstain)")
    if errs:
        raise Check4ConfigError(f"{path}: [check4]: " + "; ".join(errs))
    return Check4Config(edge_types=frozenset(et), direction=c["direction"], require_endpoints=True,
                        hop_signals=tuple(c["hop_signals"]), root_cause_claimed_signals=c["root_cause_claimed_signals"],
                        no_traces=c["no_traces"], config_sha256=config_hash(path))


def check4(diagnosis: dict, case: dict, edges: list[dict], hop: Callable[[str], dict],
           cfg: Check4Config) -> CheckResult:
    """Pure core. `case`: {"has_traces", "symptom_service"}. `edges`: call_graph rows
    ({"src", "dst", "edge_type", "evidence_id"}). `hop(service)` returns the per-service anomaly
    result ({"status": "anomalous" | "normal" | "no_data", "onset", "signal", "evidence_ids"})."""
    case_id = diagnosis["case_id"]

    def res(status, reason, used=(), missing=()):
        return CheckResult(check_id="check4", status=status, reason=reason,
                           evidence_ids_used=list(dict.fromkeys(used)), missing_evidence=list(missing))

    if not case["has_traces"]:
        return res("abstain", f"not applicable: {case_id} has no traces (cases.has_traces = false), "
                              "so call direction can't be checked")
    claims = [c for c in diagnosis.get("claims") or [] if c.get("type") == "propagation_path"]
    if not claims:
        return res("abstain", "no propagation_path claim to check",
                   missing=[(f"a propagation_path claim from {diagnosis['root_cause']['service']} "
                            f"to {case['symptom_service']}")])

    by_pair: dict[tuple[str, str], list[str]] = {}
    for e in edges:
        if e["edge_type"] in cfg.edge_types:
            by_pair.setdefault((e["src"], e["dst"]), []).append(e["evidence_id"])
    root, symptom = diagnosis["root_cause"]["service"], case["symptom_service"]
    fails, missing, used, ok_notes = [], [], [], []
    hop_cache: dict[str, dict] = {}

    for c in claims:
        cid, path = c["claim_id"], c["path"]
        if path[0] != root:
            fails.append(f"{cid}: path starts at {path[0]!r}, not root_cause.service {root!r}")
        if path[-1] != symptom:
            fails.append(f"{cid}: path ends at {path[-1]!r}, not the symptom service {symptom!r}")
        for a, b in pairwise(path):
            eids = by_pair.get((b, a))
            if eids:
                used.extend(sorted(eids))
            else:
                fails.append(f"{cid}: hop {a} -> {b} has no {'/'.join(sorted(cfg.edge_types))} edge "
                             f"{b} -> {a} (caller -> callee) in call_graph")
        for s in dict.fromkeys(path):
            h = hop_cache.setdefault(s, hop(s))
            if h["status"] == "anomalous":
                used.extend(h["evidence_ids"])
                ok_notes.append(f"{s} onset {h['onset'].isoformat()} ({h['signal']})")
            elif h["status"] == "normal":
                fails.append(f"{cid}: {s} shows no anomaly onset on any of its {h.get('n_signals', '?')} "
                             f"judged signals ({', '.join(hop_signals_for(s, diagnosis, cfg))})")
            else:
                missing.append(f"{cid}: a baselined series of {', '.join(hop_signals_for(s, diagnosis, cfg))} for {s}")

    if fails:
        return res("fail", f"{len(fails)} problem(s): " + "; ".join(dict.fromkeys(fails)), used)
    if missing:
        return res("abstain", "every hop has a directed edge, but some services' anomaly can't be judged",
                   used, dict.fromkeys(missing))
    return res("pass", "every hop follows a directed call edge (dst -> src) and every service on the path "
                       "shows an onset: " + "; ".join(dict.fromkeys(ok_notes)), used)


def hop_signals_for(service: str, diagnosis: dict, cfg: Check4Config) -> list[str]:
    """[check4] hop_signals, plus (root-cause hop only, if configured) the signals named in the
    diagnosis's anomaly claims about root_cause.service."""
    out = list(cfg.hop_signals)
    if cfg.root_cause_claimed_signals and service == diagnosis["root_cause"]["service"]:
        for c in diagnosis.get("claims") or []:
            if c.get("type") == "anomaly" and c.get("service") == service and c.get("signal") and c["signal"] not in out:
                out.append(c["signal"])
    return out


def hop_onset(con, case_id: str, service: str, signals: list[str], alert_ts, onset_cfg) -> dict:
    """Per-service anomaly on `signals`. SWAP POINT: today the stand-in; later the shared onset.py."""
    from .check4_onset_standin import service_onset
    return service_onset(con, case_id, service, alert_ts, onset_cfg, signals)


def run_check4(case_id: str, diagnosis: dict, *, con=None, cfg: Check4Config | None = None,
               onset_cfg=None) -> CheckResult:
    """Check 4 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_dev_cases

    from .check4_onset_standin import load_onset_config

    if not isinstance(case_id, str):
        raise TypeError("run_check4 takes one case_id")
    assert_dev_cases([case_id])
    if diagnosis.get("case_id") != case_id:
        raise ValueError(f"diagnosis is for {diagnosis.get('case_id')!r}, not {case_id!r}")
    cfg = cfg or load_check4_config()
    onset_cfg = onset_cfg or load_onset_config()
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect()
    try:
        row = con.execute("SELECT has_traces, symptom_service, alert_ts FROM cases WHERE case_id = ?",
                          [case_id]).fetchone()
        if row is None:
            raise LookupError(f"case {case_id!r} is not in the evidence store")
        case = {"has_traces": bool(row[0]), "symptom_service": row[1]}
        alert_ts = row[2]
        edges = [dict(zip(("src", "dst", "edge_type", "evidence_id"), r)) for r in con.execute(
            "SELECT src, dst, edge_type, evidence_id FROM call_graph WHERE case_id = ?", [case_id]).fetchall()]
        return check4(diagnosis, case, edges,
                      lambda s: hop_onset(con, case_id, s, hop_signals_for(s, diagnosis, cfg), alert_ts, onset_cfg), cfg)
    finally:
        if own:
            con.close()


def main(argv: list[str] | None = None) -> int:
    """python -m opspilot.verifier.check4 --case <dev case> --diagnosis <file>"""
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier.check4")
    ap.add_argument("--case", required=True, help="one dev case_id")
    ap.add_argument("--diagnosis", required=True, help="a diagnosis JSON (or an agent run record)")
    a = ap.parse_args(argv)
    with open(a.diagnosis, encoding="utf-8") as fh:
        doc = json.load(fh)
    if doc.get("record_type") == "agent_run":
        doc = doc["diagnosis"]
    print(json.dumps(run_check4(a.case, doc).model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
