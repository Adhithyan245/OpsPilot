"""Check 4: propagation path, directed (task 2.1; owner Rohit). PRE-GATE-1 PROTOTYPE.

The plan puts task 2.1 after Gate 1 (Stage 2); rule G1c may reorder or change it. Built early at
Rohit's request, 2026-11-11. Definition: DRAFT, docs/verifier/check_definitions_draft.md "Check 4";
plan wording: "directed, every-hop-anomalous path, using caller/callee direction from spans".
Every rule comes from configs/verifier.toml [check4] and [onset] (PROVISIONAL).

Only FULL path claims are judged: path[0] = root_cause.service and path[-1] = cases.symptom_service
(root cause -> symptom, i.e. callee -> caller). Partial paths are context: noted in the reason, never
a failure on their own (Adhi's PR #16 review, point 5).

abstain  not applicable: the case has no traces (all Sock Shop), or the root cause IS the symptom
         service ([check4] same_service; Adhi's point 1). Missing evidence: no full path claim
         (whether one is required is open, Adhi's point 2), a case missing from the store, or a
         service whose anomaly can't be judged (no usable baseline or data for its judged signals,
         or an onset cut off at the window's first point).
fail     a hop (a, b) of a full path has no call/entry_call edge with src = b, dst = a in call_graph
         (calls run symptom -> cause, so the path walks dst -> src: verifier_interfaces.md I1;
         shared_host edges never count); or a service on it was judged on its signals ([check4]
         hop_signals: latency and error; plus, for the root cause, its claimed signals) and none
         shows an onset.
pass     every hop of every full path has a directed edge and every service on it shows an onset.

Strengthening rules (after G1a; docs/verifier/CHECK4_STRENGTHEN.md). Each is OFF by default, and its
value is unset until task 2.9 tunes it on dev; switching one on with its value unset is a config error.
All their keys are optional: absent = off, so a config without them judges exactly as before.
  A  onset_order             on a full path of >= onset_order_min_hops hops, each service's onset must be
                             <= the next service's (towards the symptom) + onset_order_margin_s; else fail.
  B1 root_before_neighbours  every anomalous call-graph neighbour of the root that is not on the path
                             must have its onset >= root onset - neighbour_margin_s; else fail. A
                             neighbour with a cut-off onset (and no real one) is missing evidence.
  C  specificity_guard       a would-be pass becomes a not-applicable abstain (no missing evidence, so the
                             router treats check 4 as neutral) when more than max_anomalous_share of the
                             judged call-graph services (normal or anomalous) show an onset.
A and B1 only run on paths whose services all show an onset (otherwise the hop rule already decides).
missing_evidence is kept on every status. The diagnosis is validated on entry (validate_diagnosis).

Per-hop anomaly goes through `hop_onset`, which uses the shared onset detector (onset.py:
load_signal + scan_signals with the [onset] settings), the same one checks 2, 3 and 7 use.
Single case per call; dev cases only. Reads the store only.
"""
from __future__ import annotations

import math
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from itertools import pairwise
from pathlib import Path

from .onset import DEFAULT_PERSISTENCE_UNIT
from .record import CONFIG_PATH, CheckResult, config_hash

_EDGE_TYPES = {"call", "entry_call"}     # shared_host is never allowed
# Strengthening rule flag -> the value it needs (unset, i.e. absent from the file, until task 2.9).
_RULE_VALUES = {"specificity_guard": "max_anomalous_share", "root_before_neighbours": "neighbour_margin_s",
                "onset_order": "onset_order_margin_s"}


def _num(v) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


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
    same_service: str
    config_sha256: str
    # [check4].persistence_unit, resolved (absent = unset -> the detector default "points"); applied in run_check4
    persistence_unit: str = DEFAULT_PERSISTENCE_UNIT
    persistence_duration_s: float | None = None   # T with "samples_or_duration" ([check4].persistence_duration_s)
    # Strengthening rules (all off by default; values None = unset, [NEEDS] until task 2.9).
    specificity_guard: bool = False
    max_anomalous_share: float | None = None
    root_before_neighbours: bool = False
    neighbour_margin_s: float | None = None
    onset_order: bool = False
    onset_order_min_hops: int | None = None    # absent: rule A can't be switched on
    onset_order_margin_s: float | None = None


def load_check4_config(path: Path = CONFIG_PATH) -> Check4Config:
    with open(path, "rb") as fh:
        c = tomllib.load(fh).get("check4")
    if not isinstance(c, dict):
        raise Check4ConfigError(f"{path}: missing [check4] table")
    keys = {"edge_types", "direction", "require_endpoints", "hop_signals", "root_cause_claimed_signals", "no_traces",
            "same_service"}
    # Optional keys; absent = unset = off / current behaviour, so a config without them (e.g. a frozen
    # pilot copy) judges exactly as before: the three rule flags (absent = false), onset_order_min_hops
    # (needed only when onset_order is on), the three rule values ([NEEDS], task 2.9) and #78's
    # persistence_unit (absent = the detector default "points") with its T, persistence_duration_s.
    optional = {*_RULE_VALUES, *_RULE_VALUES.values(), "onset_order_min_hops", "persistence_unit",
                "persistence_duration_s"}
    if not keys <= set(c) or not set(c) <= keys | optional:
        raise Check4ConfigError(f"{path}: [check4] must have {sorted(keys)} and may have {sorted(optional)}, "
                                f"got {sorted(c)}")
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
    if c["same_service"] != "abstain":
        errs.append(f"same_service {c['same_service']!r} is not implemented (abstain)")
    if c["no_traces"] != "abstain":
        errs.append(f"no_traces {c['no_traces']!r} is not implemented (abstain)")
    from .onset import OnsetConfigError, parse_persistence
    unit, dur = DEFAULT_PERSISTENCE_UNIT, None
    try:
        unit, dur = parse_persistence(c, "[check4]")
    except OnsetConfigError as e:
        errs.append(str(e))
    flags = {f: c.get(f, False) for f in _RULE_VALUES}          # absent = off
    for flag, value_key in _RULE_VALUES.items():
        if not isinstance(flags[flag], bool):
            errs.append(f"{flag} must be true or false")
        elif flags[flag] and value_key not in c:
            errs.append(f"{flag} = true needs {value_key}, which is unset ([NEEDS], task 2.9)")
        if value_key in c:
            v = c[value_key]
            if not _num(v) or v < 0 or (value_key == "max_anomalous_share" and v > 1):
                errs.append(f"{value_key} must be a number " + ("in [0, 1]" if value_key == "max_anomalous_share"
                                                                else ">= 0") + f", got {v!r}")
    mh = c.get("onset_order_min_hops")
    if mh is None:
        if flags["onset_order"] is True:
            errs.append("onset_order = true needs onset_order_min_hops, which is absent")
    elif not (isinstance(mh, int) and not isinstance(mh, bool) and mh >= 1):
        errs.append(f"onset_order_min_hops must be an integer >= 1, got {mh!r}")
    if errs:
        raise Check4ConfigError(f"{path}: [check4]: " + "; ".join(errs))
    rule = {**flags, "onset_order_min_hops": mh}
    rule.update({v: (float(c[v]) if v in c else None) for v in _RULE_VALUES.values()})
    return Check4Config(**rule, persistence_unit=unit, persistence_duration_s=dur, edge_types=frozenset(et), direction=c["direction"], require_endpoints=True,
                        hop_signals=tuple(c["hop_signals"]), root_cause_claimed_signals=c["root_cause_claimed_signals"],
                        same_service=c["same_service"], no_traces=c["no_traces"], config_sha256=config_hash(path))


def check4(diagnosis: dict, case: dict, edges: list[dict], hop: Callable[[str], dict],
           cfg: Check4Config) -> CheckResult:
    """Pure core. `case`: {"has_traces", "symptom_service"}. `edges`: call_graph rows
    ({"src", "dst", "edge_type", "evidence_id"}). `hop(service)` returns the per-service anomaly
    result ({"status": "anomalous" | "normal" | "no_data", "onset", "signal", "evidence_ids", and
    optionally "cut_off": the signals whose onset is cut off at the window start})."""
    case_id = diagnosis["case_id"]

    def res(status, reason, used=(), missing=()):
        return CheckResult(check_id="check4", status=status, reason=reason,
                           evidence_ids_used=list(dict.fromkeys(used)), missing_evidence=list(missing))

    if not case["has_traces"]:
        return res("abstain", f"not applicable: {case_id} has no traces (cases.has_traces = false), "
                              "so call direction can't be checked")
    root, symptom = diagnosis["root_cause"]["service"], case["symptom_service"]
    if root == symptom:
        # Adhi's PR #16 review, point 1: nothing to propagate; not applicable, like check 3.
        return res("abstain", f"not applicable: the root cause {root} is the symptom service, so there is no "
                              "propagation path to judge")
    claims = [c for c in diagnosis.get("claims") or [] if c.get("type") == "propagation_path"]
    # Only full paths are judged: root cause -> ... -> symptom (Adhi's point 5). A partial path
    # (another start or end) is context: noted in the reason, never a failure on its own.
    full = [c for c in claims if c["path"][0] == root and c["path"][-1] == symptom]
    partial = [c["claim_id"] for c in claims if c not in full]
    note = (f"; partial path claim(s) {', '.join(partial)} not judged (context only)" if partial else "")
    if not full:
        # Whether a path claim is required is open (Adhi's point 2, for the sync); until then a
        # missing full path is missing evidence, which the router turns into not_sure.
        return res("abstain", "no propagation_path claim from the root cause to the symptom service" + note,
                   missing=[f"a propagation_path claim from {root} to {symptom}"])

    by_pair: dict[tuple[str, str], list[str]] = {}
    for e in edges:
        if e["edge_type"] in cfg.edge_types:
            by_pair.setdefault((e["src"], e["dst"]), []).append(e["evidence_id"])
    neighbours: dict[str, set[str]] = {}
    for a, b in by_pair:
        neighbours.setdefault(a, set()).add(b)
        neighbours.setdefault(b, set()).add(a)
    fails, missing, used, ok_notes = [], [], [], []
    hop_cache: dict[str, dict] = {}

    for c in full:
        cid, path = c["claim_id"], c["path"]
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
                items = h.get("missing") or [f"a baselined series of {', '.join(hop_signals_for(s, diagnosis, cfg))} for {s}"]
                missing.extend(f"{cid}: {m}" for m in items)
        if all(hop_cache[s]["status"] == "anomalous" for s in path):
            onset = {s: hop_cache[s]["onset"] for s in path}
            if cfg.onset_order and len(path) - 1 >= cfg.onset_order_min_hops:
                fails.extend(_order_fails(cid, path, onset, cfg))
            if cfg.root_before_neighbours:
                f, m, u, n = _neighbour_rule(cid, path, onset[root], neighbours.get(root, set()) - set(path),
                                             lambda s: hop_cache.setdefault(s, hop(s)), cfg)
                fails.extend(f)
                missing.extend(m)
                used.extend(u)
                ok_notes.extend(n)

    # missing_evidence is kept on every status (as checks 1-3 do).
    if fails:
        return res("fail", f"{len(fails)} problem(s): " + "; ".join(dict.fromkeys(fails)) + note, used,
                   dict.fromkeys(missing))
    if missing:
        return res("abstain", "every hop has a directed edge, but some services' anomaly can't be judged" + note,
                   used, dict.fromkeys(missing))
    if cfg.specificity_guard:
        population = sorted({s for pair in by_pair for s in pair})
        status = {s: hop_cache.setdefault(s, hop(s))["status"] for s in population}
        judged = [s for s in population if status[s] in ("anomalous", "normal")]
        n_anom = sum(status[s] == "anomalous" for s in judged)
        if judged and n_anom / len(judged) > cfg.max_anomalous_share:
            # Not applicable (no missing evidence): the path test can't discriminate in this case, so
            # check 4 neither supports nor opposes the diagnosis (the router treats it as neutral).
            return res("abstain", f"not applicable: the path would pass, but {n_anom} of {len(judged)} judged "
                                  f"call-graph services show an onset (share {n_anom / len(judged):.2f} > "
                                  f"max_anomalous_share {cfg.max_anomalous_share}), so every-hop-anomalous "
                                  "can't tell this path from others" + note)
    return res("pass", "every hop follows a directed call edge (dst -> src) and every service on the path "
                       "shows an onset: " + "; ".join(dict.fromkeys(ok_notes)) + note, used)


def _order_fails(cid: str, path: list[str], onset: dict, cfg: Check4Config) -> list[str]:
    """Rule A: along the path (root first), each onset <= the next one's + onset_order_margin_s."""
    margin = timedelta(seconds=cfg.onset_order_margin_s)
    return [f"{cid}: {a} onset {onset[a].isoformat()} is more than {cfg.onset_order_margin_s:g} s after "
            f"{b} onset {onset[b].isoformat()}, the next service towards the symptom (onset order)"
            for a, b in pairwise(path) if onset[a] > onset[b] + margin]


def _neighbour_rule(cid: str, path: list[str], root_onset, off_path: set[str], hop, cfg: Check4Config):
    """Rule B1: the root's onset is no later than any anomalous off-path call-graph neighbour's onset +
    neighbour_margin_s. Returns (fails, missing, evidence ids used, notes)."""
    root, margin = path[0], timedelta(seconds=cfg.neighbour_margin_s)
    fails, missing, used, compared = [], [], [], 0
    for n in sorted(off_path):
        h = hop(n)
        if h["status"] == "anomalous":
            compared += 1
            if root_onset > h["onset"] + margin:
                used.extend(h["evidence_ids"])
                fails.append(f"{cid}: {root} onset {root_onset.isoformat()} is more than {cfg.neighbour_margin_s:g} s "
                             f"after its off-path neighbour {n} onset {h['onset'].isoformat()} ({h['signal']}), so "
                             "the anomaly reached a neighbour first (root before neighbours)")
        elif h.get("cut_off"):
            missing.append(f"{cid}: onset of {root}'s off-path neighbour {n}: cut off at window start "
                           f"({', '.join(h['cut_off'])}), so it can't be ordered against {root}")
    note = (f"{root} precedes its {compared} anomalous off-path neighbour(s)" if compared
            else f"{root} has no anomalous off-path neighbour (root-before-neighbours not informative)")
    return fails, missing, used, ([note] if not fails else [])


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
    """Per-service anomaly on `signals`, through the shared detector (onset.load_signal + scan_signals).
    Returns {"status", "onset", "signal", "evidence_ids", "n_signals", "missing", "cut_off"}:
      anomalous  at least one signal has a real (not cut-off) onset; the earliest (ts, signal) wins;
      normal     every signal was judged (usable baseline + points in the window) and none has an onset;
      no_data    otherwise: no real onset, and some signal is missing or cut off (can't judge).
    A signal without a usable baseline, without points in the window, or whose onset is cut off by the
    window start is missing evidence (scan_signals). n_signals counts the signals that were judged."""
    from .onset import load_signal, scan_signals, search_window

    window = search_window(alert_ts, onset_cfg)
    scan = scan_signals(service, {s: load_signal(con, case_id, service, s, window) for s in signals},
                        window, onset_cfg)
    base = {"n_signals": len(scan.onsets) + len(scan.quiet) + len(scan.cut_off), "missing": list(scan.missing),
            "cut_off": list(scan.cut_off)}
    first = scan.earliest
    if first is not None:
        return {"status": "anomalous", "onset": first.ts, "signal": first.signal,
                "evidence_ids": list(first.evidence_ids), **base}
    status = "normal" if not scan.missing else "no_data"
    return {"status": status, "onset": None, "signal": None, "evidence_ids": [], **base}


def _validate(diagnosis: dict, case_id: str) -> None:
    """Refuse an invalid diagnosis, one for another case, or a run without a diagnosis (Adhi's PR #16
    review, point 4; same as checks 2-3 on PR #15). An unvalidated path claim could lack `path`."""
    from opspilot.agent.diagnosis import validate_diagnosis

    if not isinstance(diagnosis, dict):
        raise TypeError("a check takes one diagnosis (a dict); a run without a diagnosis can't be checked")
    if diagnosis.get("case_id") != case_id:
        raise ValueError(f"diagnosis is for {diagnosis.get('case_id')!r}, not {case_id!r}")
    if errs := validate_diagnosis(diagnosis, case_id=case_id):
        raise ValueError(f"invalid diagnosis for {case_id}: " + "; ".join(errs))


def run_check4(case_id: str, diagnosis: dict, *, con=None, cfg: Check4Config | None = None,
               onset_cfg=None, held_out=None) -> CheckResult:
    """Check 4 on ONE dev case, reading the store (read-only)."""
    from opspilot.agent.guards import assert_cases_allowed

    from .onset import load_onset_config, with_unit

    if not isinstance(case_id, str):
        raise TypeError("run_check4 takes one case_id")
    assert_cases_allowed([case_id], held_out)   # a test case needs a HeldOutPass (open_held_out, #101)
    _validate(diagnosis, case_id)
    cfg = cfg or load_check4_config()
    onset_cfg = with_unit(onset_cfg or load_onset_config(), cfg.persistence_unit, cfg.persistence_duration_s)
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect()
    try:
        row = con.execute("SELECT has_traces, symptom_service, alert_ts FROM cases WHERE case_id = ?",
                          [case_id]).fetchone()
        if row is None:       # as checks 2-3 (PR #15): abstain, naming what's missing (Adhi's point 4)
            return CheckResult(check_id="check4", status="abstain", reason=f"case {case_id} is not in the evidence store",
                               evidence_ids_used=[], missing_evidence=[f"case {case_id} in the evidence store"])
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
    diag = doc.get("diagnosis") if doc.get("record_type") == "agent_run" else doc
    if not isinstance(diag, dict):
        # A run that didn't submit has diagnosis null (Adhi's point 4): refuse cleanly, as checks 2-3 do.
        print(f"run {doc.get('run_id')!r} has status {doc.get('status')!r} and no diagnosis; nothing to check",
              file=sys.stderr)
        return 2
    print(json.dumps(run_check4(a.case, diag).model_dump(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
