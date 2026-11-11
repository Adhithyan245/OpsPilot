"""Audit log for one retry loop on one case (task 2.4, owner Rohit).

    from opspilot.audit import AuditLog
    run_retry_loop(case_id, diagnose, verify, audit=AuditLog(case_id))

Append-only JSONL at <root>/audit/<case_id>/<loop_id>.jsonl. Every line is one event with:
seq (0, 1, 2, ...), ts (UTC), event, case_id, loop_id and versions (verifier_version,
store_schema_version, verifier_config_sha256). Events, in order:

    loop_start   router config; the config file is archived under its hash
    attempt      the full agent run record, previous_run_id, feedback_in   (one per attempt)
    checks       every check result for that attempt, in order
    verdict      the full verdict record and the path of the original written to <root>/records
    retry        next_attempt and the feedback sent (only when the attempt was sent back)
    loop_end     reason ('final' or 'no_diagnosis') and n_records

An attempt whose run has no diagnosis has no checks or verdict event and is followed by loop_end.
The log holds everything a replay needs (scripts/replay.py); it never calls a model.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from opspilot.verifier import VERIFIER_VERSION
from opspilot.verifier.record import CONFIG_PATH, CheckResult, VerdictRecord, utc_now

from .config_archive import archive_config
from .paths import audit_dir, records_dir
from .records import record_key, write_records

EVENTS = ("loop_start", "attempt", "checks", "verdict", "retry", "loop_end")


def _store_schema_version() -> str:
    from opspilot.ingest import config as ingest_config
    return ingest_config.SCHEMA_VERSION


class AuditLog:
    def __init__(self, case_id: str, root: Path | str | None = None,
                 config_path: Path | str = CONFIG_PATH, loop_id: str | None = None):
        if not isinstance(case_id, str) or not case_id:
            raise ValueError("an audit log covers exactly one case_id (a non-empty string)")
        self.case_id, self.root, self.config_path = case_id, root, Path(config_path)
        self.loop_id = loop_id or (f"{case_id}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-"
                                   f"{uuid.uuid4().hex[:6]}")
        self.path = audit_dir(root) / case_id / f"{self.loop_id}.jsonl"
        self.records_dir = records_dir(root)
        self.config_sha256: str | None = None
        self._seq = 0

    # ------------------------------------------------------------ writing

    def _emit(self, event: str, **fields) -> dict:
        if self.config_sha256 is None:
            raise RuntimeError("loop_start must be the first audit event")
        line = {"seq": self._seq, "ts": utc_now(), "event": event, "case_id": self.case_id,
                "loop_id": self.loop_id,
                "versions": {"verifier_version": VERIFIER_VERSION,
                             "store_schema_version": _store_schema_version(),
                             "verifier_config_sha256": self.config_sha256},
                **fields}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "x" if self._seq == 0 else "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, default=str, sort_keys=True) + "\n")
        self._seq += 1
        return line

    def loop_start(self, router_config) -> None:
        self.config_sha256 = archive_config(self.config_path, self.root)
        self._emit("loop_start", router_config=asdict(router_config))

    def attempt(self, run_record: dict, previous_run_id: str | None, feedback_in: str | None) -> None:
        if run_record.get("case_id") != self.case_id:
            raise ValueError(f"audit log for {self.case_id!r} got a run for {run_record.get('case_id')!r}")
        self._emit("attempt", attempt=run_record.get("attempt"), run_record=run_record,
                   previous_run_id=previous_run_id, feedback_in=feedback_in)

    def checks(self, attempt: int, checks: list[CheckResult] | list[dict]) -> None:
        self._emit("checks", attempt=attempt,
                   checks=[c.model_dump() if isinstance(c, CheckResult) else c for c in checks])

    def write_record(self, rec: VerdictRecord) -> Path:
        """Write the original record to <root>/records and log its verdict event."""
        if rec.case_id != self.case_id:
            raise ValueError(f"audit log for {self.case_id!r} got a record for {rec.case_id!r}")
        (path,) = write_records([rec], self.records_dir)
        self._emit("verdict", attempt=rec.diagnosis.attempt, key=list(record_key(rec)),
                   record=rec.model_dump(), record_path=str(path))
        return path

    def retry(self, next_attempt: int, feedback: str) -> None:
        self._emit("retry", next_attempt=next_attempt, feedback=feedback)

    def loop_end(self, reason: str, n_records: int) -> None:
        self._emit("loop_end", reason=reason, n_records=n_records)


# ---------------------------------------------------------------- reading


def read_audit(path: Path | str) -> list[dict]:
    """Events of one audit log, checked: one case, one loop, one config hash, seq 0..n-1, and the
    event order described in the module docstring. Raises ValueError on any problem."""
    with open(path, encoding="utf-8") as fh:
        events = [json.loads(line) for line in fh if line.strip()]
    if not events:
        raise ValueError(f"{path}: empty audit log")
    errs: list[str] = []
    if [e.get("seq") for e in events] != list(range(len(events))):
        errs.append("seq must run 0, 1, 2, ... without gaps")
    for field, label in (("case_id", "case"), ("loop_id", "loop")):
        if len(vals := {e.get(field) for e in events}) != 1:
            errs.append(f"an audit log covers exactly one {label}, found {sorted(map(str, vals))}")
    if len({e.get("versions", {}).get("verifier_config_sha256") for e in events}) != 1:
        errs.append("every event must carry the same verifier_config_sha256")
    if bad := sorted({e.get("event") for e in events} - set(EVENTS)):
        errs.append(f"unknown events {bad}")
    if errs:
        raise ValueError(f"{path}: " + "; ".join(errs))

    names = [e["event"] for e in events]
    if names[0] != "loop_start" or names[-1] != "loop_end" or names.count("loop_start") != 1 \
            or names.count("loop_end") != 1:
        raise ValueError(f"{path}: must start with loop_start and end with loop_end (exactly once each)")
    i, expect_attempt = 1, 1
    while names[i] != "loop_end":
        if names[i] != "attempt" or events[i].get("attempt") != expect_attempt:
            raise ValueError(f"{path}: event {i} should be 'attempt' {expect_attempt}, got {names[i]!r}")
        if names[i + 1] == "loop_end":
            i += 1
            break
        if names[i + 1: i + 3] != ["checks", "verdict"] or \
                {events[i + 1].get("attempt"), events[i + 2].get("attempt")} != {expect_attempt}:
            raise ValueError(f"{path}: attempt {expect_attempt} must be followed by its checks and verdict")
        i += 3
        if names[i] == "retry":
            if events[i].get("next_attempt") != expect_attempt + 1:
                raise ValueError(f"{path}: retry at event {i} must name attempt {expect_attempt + 1}")
            i += 1
        expect_attempt += 1
    if i != len(events) - 1:
        raise ValueError(f"{path}: events after loop_end")
    return events
