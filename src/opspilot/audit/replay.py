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
from .log import parse_audit
from .paths import from_portable, records_dir, replays_dir, runs_dir, verifier_dir
from .records import assert_separate, index_records, record_key, write_records

IGNORED_FIELDS = ("produced_at",)


def report_path_for(out_dir: Path | str) -> Path:
    """The replay report sits beside the replay folder: replays/<replay_id>.report.json."""
    out = Path(out_dir)
    return out.parent / f"{out.name}.report.json"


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


def check_evidence(case_id: str, evidence_ids: list[str], store: Path | str | None = None, *,
                   poison_dir: Path | str | None = None) -> dict:
    """Re-resolve evidence IDs in the store. status: ok, failed, or skipped (case not in the store,
    or nothing to check)."""
    if not evidence_ids:
        return {"status": "skipped", "reason": "no evidence IDs used", "n_checked": 0, "unresolved": []}
    from opspilot.tools.backend import EvidenceTools
    tools = EvidenceTools(store=store, log_calls=False, poison_dir=poison_dir)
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


def check_store_version(case_id: str, run_versions: list[str | None], store: Path | str | None = None) -> dict:
    """Compare the store_schema_version the runs read with the store's current
    cases.schema_version for this case (rule 7.6, Adhi's PR #12 point 3). status: ok, failed, or
    skipped (case not in the store, or no runs)."""
    out = {"status": "skipped", "reason": None, "runs": sorted({str(v) for v in run_versions}), "store": None}
    if not run_versions:
        out["reason"] = "no run records in the log"
        return out
    from opspilot.tools.backend import EvidenceTools
    try:
        row = EvidenceTools(store=store, log_calls=False).con.execute(
            "SELECT schema_version FROM cases WHERE case_id = ?", [case_id]).fetchone()
    except Exception as e:  # noqa: BLE001  (no usable store at all)
        out["reason"] = f"evidence store not readable: {e}"
        return out
    if row is None:
        out["reason"] = f"case {case_id} is not in the evidence store"
        return out
    out["store"] = row[0]
    bad = [v for v in run_versions if v != row[0]]
    out["status"] = "failed" if bad else "ok"
    if bad:
        out["reason"] = f"runs read store schema {sorted({str(v) for v in bad})}, the store now has {row[0]!r}"
    return out


@dataclass
class AttemptReplay:
    attempt: int
    run_id: str | None
    key: list | None = None                 # None for an attempt without a verdict record
    original_path: str | None = None
    replay_path: str | None = None
    diffs: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # checks that were skipped, never failures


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
    report_path: str
    originals_dir: str
    evidence: dict
    store_version: dict
    complete: bool
    incomplete_reason: str | None
    attempts: list[AttemptReplay]
    produced_at: str

    @property
    def matches(self) -> bool:
        """Everything present matches: no diffs, evidence and store version not failed. An
        incomplete log can still match (scripts/replay.py exits 3 for that)."""
        return (all(not a.diffs for a in self.attempts) and self.evidence["status"] != "failed"
                and self.store_version["status"] != "failed")

    @property
    def exit_code(self) -> int:
        """0 complete and matching; 1 a mismatch; 3 incomplete log, everything present matches.
        (2 = the replay could not run, from scripts/replay.py.)"""
        if not self.matches:
            return 1
        return 0 if self.complete else 3

    def to_dict(self) -> dict:
        return {**asdict(self), "matches": self.matches, "exit_code": self.exit_code}


Verify = Callable[[dict], list[CheckResult] | list[dict]]


def replay_audit(audit_path: Path | str, out_dir: Path | str | None = None, *,
                 root: Path | str | None = None, originals_dir: Path | str | None = None,
                 store: Path | str | None = None, verify: Verify | None = None,
                 replay_id: str | None = None) -> ReplayReport:
    """Rebuild the verdict records of one audit log and write them to out_dir (default
    <root>/replays/<replay_id>/). The report goes BESIDE that folder, as <out_dir>.report.json, so the
    replay folder holds only verdict records and the harness can read it as an input set (metrics.md
    R4; Sonika's PR #12 point 2). Raises on a broken log, a missing or edited archived
    config, a replay directory that isn't separate, or a duplicate key. Mismatches (records, saved
    run records, evidence, store version) are reported (ReplayReport.matches is False); a log from
    a crashed loop is replayed as far as it goes and reported as incomplete."""
    parsed = parse_audit(audit_path)
    events = parsed.events
    start = events[0]
    case_id, loop_id = start["case_id"], start["loop_id"]
    sha = start["versions"]["verifier_config_sha256"]
    # The log records its verifier root (Sonika's PR #12 point 4). Without root=, use it; a
    # different explicit root is refused (couldn't run), not reported as a mismatch.
    logged_root = start.get("verifier_root")
    if logged_root is not None:
        logged = from_portable(logged_root).resolve()
        if root is None:
            root = logged
        elif verifier_dir(root).resolve() != logged:
            raise ValueError(f"replay root {verifier_dir(root).resolve()} differs from the root the loop "
                             f"used ({logged}, from the audit log); omit --root or point it there")
    cfg_path = archived_config(sha, root)
    cfg = load_router_config(cfg_path)
    if asdict(cfg) != {k: (tuple(v) if isinstance(v, list) else v) for k, v in start["router_config"].items()}:
        raise ValueError(f"router config in the audit log differs from the archived config {cfg_path}")

    # Task 4.1: a log made on a poisoned-log overlay names it at loop_start. The record's poison block is rebuilt
    # from it, and evidence is resolved through the same overlay (an injected line the checks used exists only
    # there). The overlay must still hash as logged, or the replay is refused (it would not be the same evidence).
    poison = start.get("poison")
    poison_block, poison_dir = None, None
    if poison is not None:
        from opspilot.verifier.poison_verdicts import overlay_sha256
        poison_block = {"variant": poison["variant"], "overlay_sha256": poison["overlay_sha256"]}
        poison_dir = from_portable(poison["poison_dir"])
        if (now := overlay_sha256(poison_dir)) != poison["overlay_sha256"]:
            raise ValueError(f"the poisoned-log overlay {poison_dir} hashes {now[:12]}, not {poison['overlay_sha256'][:12]} "
                             "as logged; refusing to replay against other evidence")

    replay_id = replay_id or f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
    originals_dir = Path(originals_dir) if originals_dir is not None else records_dir(root)
    out_dir = Path(out_dir) if out_dir is not None else replays_dir(root) / replay_id
    assert_separate(out_dir, originals_dir)
    originals = index_records(originals_dir)

    by_attempt: dict[int, dict[str, dict]] = {}
    for e in events:
        if e["event"] in ("attempt", "checks", "verdict"):
            by_attempt.setdefault(e["attempt"], {})[e["event"]] = e

    rebuilt, with_record, results, used_ids, run_versions = [], [], [], [], []
    for attempt in sorted(by_attempt):
        ev = by_attempt[attempt]
        run = ev["attempt"]["run_record"]
        run_versions.append(run.get("store_schema_version"))
        res = AttemptReplay(attempt=attempt, run_id=run.get("run_id"))
        results.append(res)
        # The saved run record must equal the log's copy (Adhi's PR #12 point 5). A sweep-owned
        # attempt 1 (R5) isn't in runs/: compare with the sweep's file when the log names it.
        att = ev["attempt"]
        if att.get("saved_by", "loop") == "sweep":
            saved = from_portable(att["run_record_path"]) if att.get("run_record_path") else None
            if saved is None:
                res.notes.append("run record check skipped: sweep-owned attempt 1 passed without its file path")
        else:
            saved = runs_dir(root) / case_id / f"{run.get('run_id')}.json"
        if saved is None:
            pass
        elif not saved.exists():
            res.diffs.append(f"no saved run record {saved}")
        else:
            with open(saved, encoding="utf-8") as fh:
                res.diffs += [f"saved run record differs from the audit log: {x}"
                              for x in compare_records(json.load(fh), run, ignore=())]
        if "verdict" not in ev:
            continue  # no diagnosis, or the loop stopped before the verdict: no record to replay
        checks = verify(run) if verify is not None else ev["checks"]["checks"]
        rec = make_record(run, checks, previous_run_id=ev["attempt"]["previous_run_id"],
                          config_path=cfg_path, variant=start.get("variant"),  # absent in older logs = main
                          poison=poison_block)
        d = rec.model_dump()
        key = record_key(rec)
        orig_path = originals.get(key)
        res.key, res.original_path = list(key), str(orig_path) if orig_path else None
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
        with_record.append(res)

    # Create the replay folder (and replays/ above it) even when there is nothing to write: a complete
    # log whose attempt 1 produced no diagnosis (loop_end reason no_diagnosis) has no verdict records,
    # and its report still has to land beside the (empty) folder.
    out_dir.mkdir(parents=True, exist_ok=True)
    for res, path in zip(with_record, write_records(rebuilt, out_dir), strict=True):
        res.replay_path = str(path)
    report = ReplayReport(
        replay_id=replay_id, audit_path=str(audit_path), case_id=case_id, loop_id=loop_id,
        verifier_config_sha256=sha, archived_config=str(cfg_path),
        mode="rerun_checks" if verify is not None else "recorded_checks",
        out_dir=str(out_dir), report_path=str(report_path_for(out_dir)), originals_dir=str(originals_dir),
        evidence=check_evidence(case_id, used_ids, store, poison_dir=poison_dir),
        store_version=check_store_version(case_id, run_versions, store),
        complete=parsed.complete, incomplete_reason=parsed.incomplete_reason,
        attempts=results, produced_at=utc_now())
    with open(report_path_for(out_dir), "w", encoding="utf-8") as fh:
        json.dump(report.to_dict(), fh, indent=2)
        fh.write("\n")
    return report
