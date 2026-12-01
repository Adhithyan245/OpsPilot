"""Verdict-record schema v1.2.0, and v1.3.0 for poisoned-overlay records (task 0.4, owner Rohit): Pydantic model, loading and validation.

Import: from opspilot.verifier.record import VerdictRecord, validate_verdict_record

The canonical schema is schemas/verdict_record.v1.json. The Pydantic models here mirror it so the
verifier can build records in code, and add the rules JSON Schema cannot express:

1. check_id values are unique within a record.
2. Every evidence ID belongs to the record's case ('<case_id>/...').
3. Top-level missing_evidence is the ordered, de-duplicated union of checks[].missing_evidence.
4. diagnosis.previous_run_id is null exactly when diagnosis.attempt is 1.
5. produced_at is ISO-8601 with a UTC offset.
6. arm 'baro_filter' holds exactly one check, 'baro_agreement'; arm 'opspilot' never holds it.
7. score: in a v1.2.0 record, passes over the APPLICABLE checks (decision D9 (c)): the number of
   checks with status 'pass' divided by the number of applicable checks, 0.0 when no check
   applies (D5, behaviour rule). A check does NOT apply when it abstains with an empty
   missing_evidence (the router's rule 3 line, sync agenda item 52); every other check
   (pass, fail, abstain naming missing evidence) applies. In a v1.1.0 record (still accepted so
   stored records stay readable): the number of checks with status 'pass'.
8. router.feedback is set exactly when router.action is 'sent_back'; an accept and any
   baro_filter record are always 'final'.
9. checks[] lists exactly the checks configured for the arm in configs/verifier.toml [checks],
   in that order, with status 'abstain' for a check that could not run (Sonika's rule, so the
   pass-count score is comparable across records). Validate a record against the config it was
   produced with (`config_path`); its hash is in versions.verifier_config_sha256.
10. versions.verifier_config_sha256 equals config_hash() of the config the record is validated
   against, so a placeholder (e.g. all zeros) or a record made with another config fails
   (Sonika's follow-up 1 on PR #3).
11. (1.3.0, task 4.1) `poison` {variant, overlay_sha256} is present exactly when schema_version is
   1.3.0. Only verdicts made on a poisoned-log overlay are 1.3.0; every clean-store record stays
   1.2.0. A 1.3.0 record follows 1.2.0's score rule.

Deliberately NOT enforced (undecided, see docs/verifier/VERDICT_RECORD.md): how check statuses
map to the verdict (Q8) and the retry cap (Q9).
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
    ValidationInfo,
    field_validator,
    model_serializer,
    model_validator,
)

from . import VERIFIER_VERSION

SCHEMA_VERSION = "1.2.0"   # 1.2.0: score = passes over the applicable checks (D9 (c))
# 1.3.0 = 1.2.0 plus the `poison` block (task 4.1). Written ONLY for a record made on a poisoned-log overlay, so
# every clean-store record stays 1.2.0 and nothing already stored or produced changes (rule 11).
POISON_SCHEMA_VERSION = "1.3.0"
# Versions the validator accepts. A 1.1.0 record keeps its own rule 7 (score = pass count).
ACCEPTED_SCHEMA_VERSIONS = ("1.1.0", "1.2.0", "1.3.0")
PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = PROJECT_ROOT / "schemas" / "verdict_record.v1.json"
CONFIG_PATH = PROJECT_ROOT / "configs" / "verifier.toml"

EVIDENCE_ID_PATTERN = r"^[A-Za-z0-9._-]+/[A-Z]/[0-9]+$"

Verdict = Literal["accept", "reject", "not_sure"]
CheckId = Literal["check1", "check2", "check3", "check4", "check5", "check7", "baro_agreement"]
Arm = Literal["opspilot", "baro_filter"]
ARMS: tuple[str, ...] = ("opspilot", "baro_filter")
CHECK_IDS: tuple[str, ...] = ("check1", "check2", "check3", "check4", "check5", "check7", "baro_agreement")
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


class Router(_Strict):
    action: Literal["final", "sent_back"]
    feedback: NonEmpty | None


class DiagnosisRef(_Strict):
    run_id: NonEmpty
    attempt: Annotated[int, Field(ge=1)]
    model_id: NonEmpty
    previous_run_id: NonEmpty | None


class Versions(_Strict):
    verifier_version: NonEmpty
    verifier_config_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    store_schema_version: NonEmpty
    diagnosis_schema_version: NonEmpty


class Poison(_Strict):
    """Schema 1.3.0 (task 4.1): the poisoned-log overlay the checks read through (rule 11)."""
    variant: NonEmpty
    overlay_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class VerdictRecord(_Strict):
    schema_version: Literal["1.1.0", "1.2.0", "1.3.0"] = SCHEMA_VERSION
    case_id: NonEmpty
    arm: Arm
    variant: NonEmpty | None = None
    poison: Poison | None = None
    diagnosis: DiagnosisRef
    verdict: Verdict
    # v1.2.0: passes over the applicable checks, 0..1 (D9 (c)); v1.1.0: pass count (V3). Rule 7.
    score: Annotated[int | float, Field(ge=0)]
    checks: Annotated[list[CheckResult], Field(min_length=1)]
    missing_evidence: list[NonEmpty]
    router: Router
    versions: Versions
    produced_at: str

    @model_serializer(mode="wrap")
    def _drop_absent_poison(self, handler):
        """A clean-store record (1.1.0 / 1.2.0) is dumped without a `poison` key, exactly as before 1.3.0, so
        stored and replayed clean records compare equal and pass the JSON Schema (rule 11)."""
        d = handler(self)
        if d.get("poison", 0) is None:
            del d["poison"]
        return d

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
    def _semantic(self, info: ValidationInfo) -> VerdictRecord:
        errs: list[str] = []
        ids = [c.check_id for c in self.checks]
        if len(ids) != len(set(ids)):
            errs.append("check_id values must be unique")

        ctx = info.context or {}
        cfg_path = ctx.get("config_path", CONFIG_PATH)
        configured = ctx.get("configured_checks") or configured_checks(cfg_path)
        want_hash = config_hash(cfg_path)
        if self.versions.verifier_config_sha256 != want_hash:
            errs.append(f"versions.verifier_config_sha256 {self.versions.verifier_config_sha256} does not match "
                        f"the hash of the verifier config it is validated against ({want_hash}); validate a "
                        f"record against the config it was produced with")
        want = configured[self.arm]
        if ids != want:
            missing = [c for c in want if c not in ids]
            extra = [c for c in ids if c not in want]
            detail = (f"missing {missing}" if missing else "") + ("; " if missing and extra else "") \
                + (f"not configured {extra}" if extra else "")
            errs.append(f"checks must list exactly the checks configured for arm '{self.arm}', in order "
                        f"{want} (abstain for a check that cannot run); got {ids}"
                        + (f" ({detail})" if detail else " (wrong order)"))

        for c in self.checks:
            for eid in c.evidence_ids_used:
                if not eid.startswith(f"{self.case_id}/"):
                    errs.append(f"{c.check_id}: evidence {eid!r} is not from case {self.case_id}")

        if self.schema_version == "1.1.0":
            n_pass = pass_count(self.checks)
            if isinstance(self.score, float) or self.score != n_pass:
                errs.append(f"score must equal the number of checks with status 'pass' ({n_pass}), "
                            f"got {self.score} (v1.1.0 rule 7)")
        else:
            want_score = applicable_score(self.checks)
            if self.score != want_score:
                errs.append(f"score must equal passes over the applicable checks ({pass_count(self.checks)}/"
                            f"{applicable_count(self.checks)} = {want_score}; 0.0 when no check applies), "
                            f"got {self.score} (rule 7, D9 (c))")

        expected = union_missing_evidence(self.checks)
        if self.missing_evidence != expected:
            errs.append(f"missing_evidence must be the ordered union of the checks' missing_evidence "
                        f"{expected!r}, got {self.missing_evidence!r}")

        d = self.diagnosis
        if (d.attempt == 1) != (d.previous_run_id is None):
            errs.append("diagnosis.previous_run_id must be null exactly when diagnosis.attempt is 1")

        r = self.router
        if (r.action == "sent_back") != (r.feedback is not None):
            errs.append("router.feedback must be set exactly when router.action is 'sent_back'")
        if r.action == "sent_back" and self.verdict == "accept":
            errs.append("an accepted attempt is never sent back (router.action must be 'final')")
        if r.action == "sent_back" and self.arm == "baro_filter":
            errs.append("arm 'baro_filter' has no retry loop (router.action must be 'final')")

        if (self.schema_version == POISON_SCHEMA_VERSION) != (self.poison is not None):
            errs.append(f"a record carries the poison block exactly when schema_version is {POISON_SCHEMA_VERSION} "
                        "(rule 11)")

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


@lru_cache(maxsize=8)
def _hash_cached(path: str, mtime_ns: int) -> str:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    canon = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def config_hash(path: Path = CONFIG_PATH) -> str:
    """SHA-256 of the parsed TOML as sorted, compact JSON. Comment-only edits keep the hash.

    Cached by resolved path and modification time (st_mtime_ns), like configured_checks(), so
    validating many records parses the file once; an edit that changes the mtime is picked up.
    """
    p = Path(path).resolve()
    return _hash_cached(str(p), p.stat().st_mtime_ns)


def _load_checks_config(path: Path) -> dict[str, list[str]]:
    with open(path, "rb") as fh:
        section = tomllib.load(fh).get("checks")
    if not isinstance(section, dict):
        raise ValueError(f"{path}: missing [checks] table (the checks each arm runs)")
    errs: list[str] = []
    if set(section) != set(ARMS):
        errs.append(f"[checks] must have exactly the arms {list(ARMS)}, got {sorted(section)}")
    for arm, ids in section.items():
        if not (isinstance(ids, list) and ids and all(isinstance(c, str) for c in ids)):
            errs.append(f"[checks].{arm} must be a non-empty list of check IDs")
            continue
        if len(ids) != len(set(ids)):
            errs.append(f"[checks].{arm} has duplicate check IDs")
        if bad := [c for c in ids if c not in CHECK_IDS]:
            errs.append(f"[checks].{arm} has unknown check IDs {bad}")
    if section.get("baro_filter") not in (None, ["baro_agreement"]):
        errs.append("[checks].baro_filter must be exactly ['baro_agreement'] (rule 6)")
    if "baro_agreement" in (section.get("opspilot") or []):
        errs.append("[checks].opspilot must not include 'baro_agreement' (rule 6)")
    if errs:
        raise ValueError(f"{path}: " + "; ".join(errs))
    return {arm: list(ids) for arm, ids in section.items()}


@lru_cache(maxsize=8)
def _checks_cached(path: str, mtime_ns: int) -> dict[str, list[str]]:
    return _load_checks_config(Path(path))


def configured_checks(config_path: Path = CONFIG_PATH) -> dict[str, list[str]]:
    """{arm: [check_id, ...]} from configs/verifier.toml [checks]: what every record of that arm lists."""
    p = Path(config_path).resolve()
    return {k: list(v) for k, v in _checks_cached(str(p), p.stat().st_mtime_ns).items()}


def current_versions(diagnosis_schema_version: str, config_path: Path = CONFIG_PATH) -> Versions:
    """Versions block for a record produced now. diagnosis_schema_version comes from the run record."""
    from opspilot.ingest import config as ingest_config
    return Versions(verifier_version=VERIFIER_VERSION, verifier_config_sha256=config_hash(config_path),
                    store_schema_version=ingest_config.SCHEMA_VERSION,
                    diagnosis_schema_version=diagnosis_schema_version)


def pass_count(checks: list[CheckResult] | list[dict]) -> int:
    """How many checks have status 'pass' (the v1.1.0 score; the numerator of the v1.2.0 one)."""
    return sum((c.status if isinstance(c, CheckResult) else c.get("status")) == "pass" for c in checks)


def is_applicable(check: CheckResult | dict) -> bool:
    """False only for a check that does not apply: status 'abstain' with an empty missing_evidence
    (e.g. check 3 when the root cause is the symptom service). The same line as router rule 3. An
    abstain that names missing evidence could not run, but the check applied (D9 (c))."""
    if isinstance(check, CheckResult):
        status, missing = check.status, check.missing_evidence
    else:
        status, missing = check.get("status"), check.get("missing_evidence")
    return not (status == "abstain" and not missing)


def applicable_count(checks: list[CheckResult] | list[dict]) -> int:
    """How many checks apply (the denominator of the v1.2.0 score)."""
    return sum(is_applicable(c) for c in checks)


def applicable_score(checks: list[CheckResult] | list[dict]) -> float:
    """The v1.2.0 score (decision D9 (c)): passes over the applicable checks, in 0..1. 0.0 when no
    check applies (D5, behaviour rule: such a record is never accepted while accept_requires_pass
    is true, and ranks last in its tier). A not-applicable check is left out of both counts; a pass
    always applies, so the result never exceeds 1."""
    n = applicable_count(checks)
    return pass_count(checks) / n if n else 0.0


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


def semantic_errors(rec: dict, config_path: Path = CONFIG_PATH) -> list[str]:
    try:
        VerdictRecord.model_validate(rec, context={"config_path": config_path})
    except ValidationError as e:
        return [f"{'/'.join(map(str, err['loc'])) or '<root>'}: {err['msg']}" for err in e.errors()]
    return []


def validate_verdict_record(rec: dict, config_path: Path = CONFIG_PATH) -> list[str]:
    """All problems with a verdict record, as readable strings. Empty list = valid.
    JSON Schema first (shape and types), then the Pydantic model (semantic rules).
    `config_path` is the verifier config the record was produced with (rule 9: the checks each arm
    lists; rule 10: its hash must equal versions.verifier_config_sha256); it defaults to the
    committed configs/verifier.toml."""
    errs = schema_errors(rec)
    if not errs:
        errs = semantic_errors(rec, config_path)
    return errs
