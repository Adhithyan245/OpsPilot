"""Audit log for one retry loop on one case (task 2.4, owner Rohit).

    from opspilot.audit import AuditLog
    run_retry_loop(case_id, diagnose, verify, audit=AuditLog(case_id))

Append-only JSONL at <root>/audit/<case_id>/<loop_id>.jsonl. Every line is one event with:
seq (0, 1, 2, ...), ts (UTC), event, case_id, loop_id and versions (verifier_version,
store_schema_version, verifier_config_sha256). Events, in order:

    loop_start   router config and variant (None = main); the config file is archived under its hash
    attempt      the full agent run record, previous_run_id, feedback_in, saved_by ('loop' or
                 'sweep'), run_record_path                                   (one per attempt)
    checks       every check result for that attempt, in order
    verdict      the full verdict record and the path of the original written to <root>/records
    retry        next_attempt and the feedback sent (only when the attempt was sent back)
    loop_end     reason ('final' or 'no_diagnosis') and n_records

An attempt whose run has no diagnosis has no checks or verdict event and is followed by loop_end.
A loop that crashed leaves a log without loop_end (and maybe a cut-off last line); parse_audit()
reads it and reports it as incomplete (Adhi's PR #12 review, point 4).

store_schema_version (rule 7.6, Adhi's point 3): loop_start stamps the code's
ingest_config.SCHEMA_VERSION (no run read yet). Every attempt must carry the run record's own
store_schema_version (the version of the case actually read); a missing or different value is
refused, and from then on the events stamp the run's value.
The log holds everything a replay needs (scripts/replay.py); it never calls a model.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from opspilot.verifier import VERIFIER_VERSION
from opspilot.verifier.record import CONFIG_PATH, CheckResult, VerdictRecord, utc_now

from .config_archive import archive_config
from .paths import audit_dir, records_dir, to_portable, verifier_dir
from .records import record_key, write_records

EVENTS = ("loop_start", "attempt", "checks", "verdict", "retry", "loop_end")


def _store_schema_version() -> str:
    from opspilot.ingest import config as ingest_config
    return ingest_config.SCHEMA_VERSION


def check_store_version(run_record: dict) -> str:
    """Rule 7.6: refuse a run whose store_schema_version (the version of the case it actually read)
    is missing or differs from the code's ingest_config.SCHEMA_VERSION. Returns it. Used by
    run_retry_loop for every attempt, with or without an audit log (Sonika's PR #12 point 1)."""
    got, code = run_record.get("store_schema_version"), _store_schema_version()
    if got != code:
        raise ValueError(f"run {run_record.get('run_id')!r} read store schema {got!r}, but the code is "
                         f"store schema {code!r}; re-run against a store built by this code (rule 7.6)")
    return got


class AuditLog:
    def __init__(self, case_id: str, root: Path | str | None = None,
                 config_path: Path | str = CONFIG_PATH, loop_id: str | None = None, variant: str | None = None,
                 poison: dict | None = None):
        if not isinstance(case_id, str) or not case_id:
            raise ValueError("an audit log covers exactly one case_id (a non-empty string)")
        self.case_id, self.root, self.config_path = case_id, root, Path(config_path)
        self.variant = variant           # logged at loop_start; replay rebuilds records with it
        # Task 4.1: {variant, overlay_sha256, poison_dir} of the poisoned-log overlay the checks read through, or
        # None (clean store). Logged at loop_start; replay rebuilds the record's poison block from it and resolves
        # evidence through the same overlay. Absent from loop_start on the clean store, so clean logs are unchanged.
        self.poison = dict(poison) if poison is not None else None
        self.loop_id = loop_id or (f"{case_id}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-"
                                   f"{uuid.uuid4().hex[:6]}")
        self.path = audit_dir(root) / case_id / f"{self.loop_id}.jsonl"
        self.records_dir = records_dir(root)
        self.config_sha256: str | None = None
        self._store_version = _store_schema_version()
        self._seq = 0

    # ------------------------------------------------------------ writing

    def _emit(self, event: str, **fields) -> dict:
        if self.config_sha256 is None:
            raise RuntimeError("loop_start must be the first audit event")
        line = {"seq": self._seq, "ts": utc_now(), "event": event, "case_id": self.case_id,
                "loop_id": self.loop_id,
                "versions": {"verifier_version": VERIFIER_VERSION,
                             "store_schema_version": self._store_version,
                             "verifier_config_sha256": self.config_sha256},
                **fields}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "x" if self._seq == 0 else "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line, default=str, sort_keys=True) + "\n")
        self._seq += 1
        return line

    def loop_start(self, router_config) -> None:
        self.config_sha256 = archive_config(self.config_path, self.root)
        # The verifier root, so replay finds runs/, records/ and configs/ without being told
        # (Sonika's PR #12 point 4). Repo-relative when inside the repo (point 5).
        extra = {"poison": self.poison} if self.poison is not None else {}
        self._emit("loop_start", router_config=asdict(router_config),
                   verifier_root=to_portable(verifier_dir(self.root)), variant=self.variant, **extra)

    def check_run(self, run_record: dict) -> str:
        """Refuse a run for another case, or whose store_schema_version is missing or differs from
        the code's (rule 7.6). Returns the run's store version."""
        if run_record.get("case_id") != self.case_id:
            raise ValueError(f"audit log for {self.case_id!r} got a run for {run_record.get('case_id')!r}")
        return check_store_version(run_record)

    def attempt(self, run_record: dict, previous_run_id: str | None, feedback_in: str | None, *,
                saved_by: str = "loop", run_record_path: str | None = None) -> None:
        """saved_by: 'loop' (saved to <root>/runs/ by the retry loop) or 'sweep' (attempt 1 from a
        sweep run, not saved again; R5). run_record_path: where the run record is (None if a sweep
        run was passed as a dict)."""
        if saved_by not in ("loop", "sweep"):
            raise ValueError(f"saved_by must be 'loop' or 'sweep', got {saved_by!r}")
        self._store_version = self.check_run(run_record)
        self._emit("attempt", attempt=run_record.get("attempt"), run_record=run_record,
                   previous_run_id=previous_run_id, feedback_in=feedback_in,
                   saved_by=saved_by, run_record_path=run_record_path)

    def checks(self, attempt: int, checks: list[CheckResult] | list[dict]) -> None:
        self._emit("checks", attempt=attempt,
                   checks=[c.model_dump() if isinstance(c, CheckResult) else c for c in checks])

    def write_record(self, rec: VerdictRecord) -> Path:
        """Write the original record to <root>/records and log its verdict event."""
        if rec.case_id != self.case_id:
            raise ValueError(f"audit log for {self.case_id!r} got a record for {rec.case_id!r}")
        if rec.variant != self.variant:
            raise ValueError(f"audit log for variant {self.variant!r} got a record for variant {rec.variant!r}")
        want = None if self.poison is None else {k: self.poison[k] for k in ("variant", "overlay_sha256")}
        got = None if rec.poison is None else rec.poison.model_dump()
        if got != want:
            raise ValueError(f"audit log for poison {want!r} got a record with poison {got!r}")
        (path,) = write_records([rec], self.records_dir)
        self._emit("verdict", attempt=rec.diagnosis.attempt, key=list(record_key(rec)),
                   record=rec.model_dump(), record_path=str(path))
        return path

    def retry(self, next_attempt: int, feedback: str) -> None:
        self._emit("retry", next_attempt=next_attempt, feedback=feedback)

    def loop_end(self, reason: str, n_records: int) -> None:
        self._emit("loop_end", reason=reason, n_records=n_records)


# ---------------------------------------------------------------- reading


@dataclass(frozen=True)
class AuditRead:
    events: list[dict]
    complete: bool
    incomplete_reason: str | None


def parse_audit(path: Path | str) -> AuditRead:
    """Events of one audit log, checked: one case, one loop, one config hash, seq 0..n-1, and the
    event order in the module docstring. A log that stops early (no loop_end; a cut-off last
    line is dropped) is accepted and reported as incomplete. Raises ValueError on anything else."""
    with open(path, encoding="utf-8") as fh:
        lines = [line for line in fh if line.strip()]
    events, notes = [], []
    for n, line in enumerate(lines):
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError as e:
            if n == len(lines) - 1:
                notes.append("last line is cut off (dropped)")
            else:
                raise ValueError(f"{path}: line {n + 1} is not valid JSON: {e}") from e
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

    # Event order as a small state machine: (previous event) -> allowed next events.
    nxt = {"loop_start": {"attempt"}, "attempt": {"checks", "loop_end"}, "checks": {"verdict"},
           "verdict": {"retry", "loop_end"}, "retry": {"attempt"}, "loop_end": set()}
    if events[0]["event"] != "loop_start":
        raise ValueError(f"{path}: the first event must be loop_start")
    attempt = 0
    for i, e in enumerate(events[1:], start=1):
        prev, name = events[i - 1]["event"], e["event"]
        if name not in nxt[prev]:
            raise ValueError(f"{path}: event {i} {name!r} can't follow {prev!r}")
        if name == "attempt":
            attempt += 1
            if e.get("attempt") != attempt:
                raise ValueError(f"{path}: event {i} should be attempt {attempt}, got {e.get('attempt')!r}")
        elif name in ("checks", "verdict") and e.get("attempt") != attempt:
            raise ValueError(f"{path}: event {i} {name!r} is for attempt {e.get('attempt')!r}, not {attempt}")
        elif name == "retry" and e.get("next_attempt") != attempt + 1:
            raise ValueError(f"{path}: retry at event {i} must name attempt {attempt + 1}")
    complete = events[-1]["event"] == "loop_end"
    if not complete:
        notes.insert(0, f"no loop_end: the loop stopped after event {len(events) - 1} ({events[-1]['event']!r})")
    return AuditRead(events, complete, "; ".join(notes) or None)


def read_audit(path: Path | str) -> list[dict]:
    """parse_audit(path).events: checked events, complete or not."""
    return parse_audit(path).events
