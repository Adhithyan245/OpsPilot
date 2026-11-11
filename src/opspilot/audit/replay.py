"""Replay verdict records from an audit log and the stored evidence (task 2.4). No model calls.

    from opspilot.audit.replay import replay_audit
    report = replay_audit("data/verifier/audit/re2-tt-004/<loop_id>.jsonl")

One audit log = one retry loop on ONE case. For each verified attempt the replay:
1. loads the verifier config by the hash in the log, from the archive (<root>/configs/<sha>.toml);
2. takes the attempt's check results: re-run with `verify(run_record)` when given (once real checks
   exist), otherwise the results recorded in the log (mode 'recorded_checks');
3. rebuilds the verdict record with the router (opspilot.router.make_record) and that config;
4. re-resolves every evidence ID the checks used in the evidence store. If the case isn't in the
   store, that step is reported as skipped, never as passed;
5. compares the rebuilt record with the original in <root>/records, field by field, ignoring
   only produced_at; and checks the log's copy of the record against the original file.
Replayed records go to a separate directory (Sonika's R4) and never share a key (R5).

Only opspilot-arm records are replayed. baro_filter records (PR #11) are a follow-up.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from opspilot.router import load_router_config, make_record
from opspilot.verifier.record import CheckResult, utc_now

from .config_archive import archived_config
from .log import read_audit
from .paths import records_dir, replays_dir
from .records import assert_separate, index_records, record_key, write_records

IGNORED_FIELDS = ("produced_at",)


def compare_records(original: dict, replay: dict, ignore: tuple[str, ...] = IGNORED_FIELDS) -> list[str]:
    """Field-by-field differences between two verdict records, ignoring top-level `ignore` fields."""
    diffs: list[str] = []

    def walk(a, b, path: str) -> None:
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                if not path and k in ignore:
                    continue
                if k not in a or k not in b:
                    diffs.append(f"{path}{k}: only in {'replay' if k in b else 'original'}")
                else:
                    walk(a[k], b[k], f"{path}{k}.")
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                diffs.append(f"{path.rstrip('.')}: {len(a)} items in original, {len(b)} in replay")
            for i, (x, y) in enumerate(zip(a, b, strict=False)):
                walk(x, y, f"{path}{i}.")
        elif a != b or type(a) is not type(b):
            diffs.append(f"{path.rstrip('.')}: original {a!r}, replay {b!r}")

    walk(original, replay, "")
    return diffs


def check_evidence(case_id: str, evidence_ids: list[str], store: Path | str | None = None) -> dict:
    """Re-resolve evidence IDs in the store. status: ok, failed, or skipped (case not in the store,
    or nothing to check)."""
    if not evidence_ids:
        return {"status": "skipped", "reason": "no evidence IDs used", "n_checked": 0, "unresolved": []}
    from opspilot.tools.backend import EvidenceTools
    tools = EvidenceTools(store=store, log_calls=False)
    try:
        (n,) = tools.con.execute("SELECT count(*) FROM cases WHERE case_id = ?", [case_id]).fetchone()
    except Exception as e:  # noqa: BLE001  (no usable store at all)
        return {"status": "skipped", "reason": f"evidence store not readable: {e}", "n_checked": 0,
                "unresolved": []}
    if not n:
        return {"status": "skipped", "reason": f"case {case_id} is not in the evidence store {tools.store}",
                "n_checked": 0, "unresolved": []}
    got = tools.get_evidence(evidence_ids)
    unresolved = [e for e in evidence_ids if got.get(e) is None]
    return {"status": "failed" if unresolved else "ok", "reason": None, "n_checked": len(evidence_ids),
            "unresolved": unresolved}


@dataclass
class AttemptReplay:
    attempt: int
    key: list
    original_path: str | None
    replay_path: str | None = None
    diffs: list[str] = field(default_factory=list)


@dataclass
class ReplayReport:
    replay_id: str
    audit_path: str
    case_id: str
    loop_id: str
    verifier_config_sha256: str
    archived_config: str
    mode: str
    out_dir: str
    originals_dir: str
    evidence: dict
    attempts: list[AttemptReplay]
    produced_at: str

    @property
    def matches(self) -> bool:
        return all(not a.diffs for a in self.attempts) and self.evidence["status"] != "failed"

    def to_dict(self) -> dict:
        return {**asdict(self), "matches": self.matches}


Verify = Callable[[dict], list[CheckResult] | list[dict]]


def replay_audit(audit_path: Path | str, out_dir: Path | str | None = None, *,
                 root: Path | str | None = None, originals_dir: Path | str | None = None,
                 store: Path | str | None = None, verify: Verify | None = None,
                 replay_id: str | None = None) -> ReplayReport:
    """Rebuild the verdict records of one audit log; write them and replay_report.json to out_dir
    (default <root>/replays/<replay_id>/). Raises on a broken log, a missing or edited archived
    config, a replay directory that isn't separate, or a duplicate key; mismatches and evidence
    failures are reported (ReplayReport.matches is False)."""
    events = read_audit(audit_path)
    start = events[0]
    case_id, loop_id = start["case_id"], start["loop_id"]
    sha = start["versions"]["verifier_config_sha256"]
    cfg_path = archived_config(sha, root)
    cfg = load_router_config(cfg_path)
    if asdict(cfg) != {k: (tuple(v) if isinstance(v, list) else v) for k, v in start["router_config"].items()}:
        raise ValueError(f"router config in the audit log differs from the archived config {cfg_path}")

    replay_id = replay_id or f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
    originals_dir = Path(originals_dir) if originals_dir is not None else records_dir(root)
    out_dir = Path(out_dir) if out_dir is not None else replays_dir(root) / replay_id
    assert_separate(out_dir, originals_dir)
    originals = index_records(originals_dir)

    by_attempt: dict[int, dict[str, dict]] = {}
    for e in events:
        if e["event"] in ("attempt", "checks", "verdict"):
            by_attempt.setdefault(e["attempt"], {})[e["event"]] = e

    rebuilt, results, used_ids = [], [], []
    for attempt in sorted(by_attempt):
        ev = by_attempt[attempt]
        if "verdict" not in ev:
            continue  # attempt without a diagnosis: no record to replay
        run = ev["attempt"]["run_record"]
        checks = verify(run) if verify is not None else ev["checks"]["checks"]
        rec = make_record(run, checks, previous_run_id=ev["attempt"]["previous_run_id"], cfg=cfg,
                          config_path=cfg_path)
        d = rec.model_dump()
        key = record_key(rec)
        orig_path = originals.get(key)
        res = AttemptReplay(attempt=attempt, key=list(key), original_path=str(orig_path) if orig_path else None)
        if orig_path is None:
            res.diffs.append(f"no original record with key {key} in {originals_dir}")
        else:
            with open(orig_path, encoding="utf-8") as fh:
                original = json.load(fh)
            res.diffs += compare_records(original, d)
            res.diffs += [f"audit log copy differs from the original file: {x}"
                          for x in compare_records(original, ev["verdict"]["record"], ignore=())]
        for c in d["checks"]:
            used_ids += [i for i in c["evidence_ids_used"] if i not in used_ids]
        rebuilt.append(rec)
        results.append(res)

    for res, path in zip(results, write_records(rebuilt, out_dir), strict=True):
        res.replay_path = str(path)
    report = ReplayReport(
        replay_id=replay_id, audit_path=str(audit_path), case_id=case_id, loop_id=loop_id,
        verifier_config_sha256=sha, archived_config=str(cfg_path),
        mode="rerun_checks" if verify is not None else "recorded_checks",
        out_dir=str(out_dir), originals_dir=str(originals_dir),
        evidence=check_evidence(case_id, used_ids, store), attempts=results, produced_at=utc_now())
    with open(out_dir / "replay_report.json", "w", encoding="utf-8") as fh:
        json.dump(report.to_dict(), fh, indent=2)
        fh.write("\n")
    return report
