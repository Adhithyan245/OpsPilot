"""Verdict-record schema v1 (task 0.4, owner Rohit): Pydantic model, loading and validation.

Import: from opspilot.verifier.record import VerdictRecord, validate_verdict_record

The canonical schema is schemas/verdict_record.v1.json. The Pydantic models here mirror it so the
verifier can build records in code, and add the rules JSON Schema cannot express:

1. check_id values are unique within a record.
2. Every evidence ID belongs to the record's case ('<case_id>/...').
3. Top-level missing_evidence is the ordered, de-duplicated union of checks[].missing_evidence.
4. retries[].attempt strictly increases and is lower than diagnosis.attempt.
5. produced_at is ISO-8601 with a UTC offset.
6. arm 'baro_filter' holds exactly one check, 'baro_agreement'; arm 'opspilot' never holds it.

Deliberately NOT enforced (undecided, see docs/verifier/VERDICT_RECORD.md): how check statuses
map to the verdict (Q8), the retry cap (Q9), and what `score` means (Q10).
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from jsonschema import Draft202012Validator, FormatChecker
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from . import VERIFIER_VERSION

SCHEMA_VERSION = "1.0.0"
PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = PROJECT_ROOT / "schemas" / "verdict_record.v1.json"
CONFIG_PATH = PROJECT_ROOT / "configs" / "verifier.toml"

EVIDENCE_ID_PATTERN = r"^[A-Za-z0-9._-]+/[A-Z]/[0-9]+$"

Verdict = Literal["accept", "reject", "not_sure"]
CheckId = Literal["check1", "check2", "check3", "check4", "check5", "check7", "baro_agreement"]
Arm = Literal["opspilot", "baro_filter"]
EvidenceId = Annotated[str, Field(pattern=EVIDENCE_ID_PATTERN)]
NonEmpty = Annotated[str, Field(min_length=1)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class CheckResult(_Strict):
    check_id: CheckId
    status: Literal["pass", "fail", "abstain"]
    reason: NonEmpty
    evidence_ids_used: list[EvidenceId]
    missing_evidence: list[NonEmpty]


class Retry(_Strict):
    attempt: Annotated[int, Field(ge=1)]
    run_id: NonEmpty
    verdict: Literal["reject", "not_sure"]
    reasons: Annotated[list[NonEmpty], Field(min_length=1)]
    check_ids: list[CheckId]


class DiagnosisRef(_Strict):
    run_id: NonEmpty
    attempt: Annotated[int, Field(ge=1)]
    model_id: NonEmpty


class Versions(_Strict):
    verifier_version: NonEmpty
    verifier_config_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    store_schema_version: NonEmpty
    diagnosis_schema_version: NonEmpty


class VerdictRecord(_Strict):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    case_id: NonEmpty
    arm: Arm
    variant: NonEmpty | None = None
    diagnosis: DiagnosisRef
    verdict: Verdict
    score: float | None  # PROVISIONAL (Q10): required, null until defined
    checks: Annotated[list[CheckResult], Field(min_length=1)]
    missing_evidence: list[NonEmpty]
    retries: list[Retry]
    versions: Versions
    produced_at: str

    @field_validator("produced_at")
    @classmethod
    def _utc(cls, v: str) -> str:
        try:
            ts = datetime.fromisoformat(v)
        except ValueError as e:
            raise ValueError(f"produced_at {v!r} is not ISO-8601") from e
        if ts.utcoffset() is None or ts.utcoffset().total_seconds() != 0:
            raise ValueError(f"produced_at {v!r} must carry a UTC offset (e.g. ...Z or +00:00)")
        return v

    @model_validator(mode="after")
    def _semantic(self) -> VerdictRecord:
        errs: list[str] = []
        ids = [c.check_id for c in self.checks]
        if len(ids) != len(set(ids)):
            errs.append("check_id values must be unique")

        for c in self.checks:
            for eid in c.evidence_ids_used:
                if not eid.startswith(f"{self.case_id}/"):
                    errs.append(f"{c.check_id}: evidence {eid!r} is not from case {self.case_id}")

        expected = union_missing_evidence(self.checks)
        if self.missing_evidence != expected:
            errs.append(f"missing_evidence must be the ordered union of the checks' missing_evidence "
                        f"{expected!r}, got {self.missing_evidence!r}")

        prev = 0
        for r in self.retries:
            if r.attempt <= prev:
                errs.append("retries must be in strictly increasing attempt order")
                break
            prev = r.attempt
        if self.retries and self.retries[-1].attempt >= self.diagnosis.attempt:
            errs.append(f"retries must be earlier than diagnosis.attempt ({self.diagnosis.attempt})")

        if self.arm == "baro_filter" and ids != ["baro_agreement"]:
            errs.append("arm 'baro_filter' must hold exactly one check, 'baro_agreement'")
        if self.arm == "opspilot" and "baro_agreement" in ids:
            errs.append("arm 'opspilot' must not hold the 'baro_agreement' check")

        if errs:
            raise ValueError("; ".join(errs))
        return self


# ---------------------------------------------------------------- helpers


def union_missing_evidence(checks: list[CheckResult] | list[dict]) -> list[str]:
    """checks[].missing_evidence merged in check order, without duplicates."""
    out: list[str] = []
    for c in checks:
        items = c.missing_evidence if isinstance(c, CheckResult) else c.get("missing_evidence") or []
        for m in items:
            if m not in out:
                out.append(m)
    return out


def config_hash(path: Path = CONFIG_PATH) -> str:
    """SHA-256 of the parsed TOML as sorted, compact JSON. Comment-only edits keep the hash."""
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    canon = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def current_versions(diagnosis_schema_version: str, config_path: Path = CONFIG_PATH) -> Versions:
    """Versions block for a record produced now. diagnosis_schema_version comes from the run record."""
    from opspilot.ingest import config as ingest_config
    return Versions(verifier_version=VERIFIER_VERSION, verifier_config_sha256=config_hash(config_path),
                    store_schema_version=ingest_config.SCHEMA_VERSION,
                    diagnosis_schema_version=diagnosis_schema_version)


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


# ---------------------------------------------------------------- validation


@lru_cache(maxsize=1)
def verdict_record_schema() -> dict:
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = verdict_record_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def schema_errors(rec: dict) -> list[str]:
    errs = sorted(_validator().iter_errors(rec), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errs]


def semantic_errors(rec: dict) -> list[str]:
    try:
        VerdictRecord.model_validate(rec)
    except ValidationError as e:
        return [f"{'/'.join(map(str, err['loc'])) or '<root>'}: {err['msg']}" for err in e.errors()]
    return []


def validate_verdict_record(rec: dict) -> list[str]:
    """All problems with a verdict record, as readable strings. Empty list = valid.
    JSON Schema first (shape and types), then the Pydantic model (semantic rules)."""
    errs = schema_errors(rec)
    if not errs:
        errs = semantic_errors(rec)
    return errs
