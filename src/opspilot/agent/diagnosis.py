"""Diagnosis JSON schema v1 (task 0.4): loading and validation.

Import: from opspilot.agent.diagnosis import validate_diagnosis, DIAGNOSIS_SCHEMA

Two layers of checks:
1. JSON Schema (schemas/diagnosis.v1.json): shape and types.
2. `semantic_errors`: rules JSON Schema cannot express (the first ranked candidate equals
   root_cause, claim IDs are unique, cited evidence belongs to this case, fault types come
   from configs/agent.toml).

These checks are about well-formedness only. Whether the evidence actually SUPPORTS a claim is
the verifier's job (Rohit), not this module's.
"""
from __future__ import annotations

import difflib
import json
from functools import lru_cache

from jsonschema import Draft202012Validator, FormatChecker

from . import config

SCHEMA_VERSION = "1.1.0"   # what the agent submits; 1.0.0 diagnoses still validate (stored runs)
ACCEPTED_VERSIONS = ("1.0.0", "1.1.0")
SCHEMA_PATH = config.SCHEMAS_DIR / "diagnosis.v1.json"


@lru_cache(maxsize=1)
def diagnosis_schema() -> dict:
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = diagnosis_schema()
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _where(diag: dict, path: list) -> str:
    """Human label for a JSON path, e.g. ['claims', 1] -> "claim c2 (claims[1])"."""
    if len(path) >= 2 and path[0] == "claims" and isinstance(path[1], int):
        claims = diag.get("claims") if isinstance(diag, dict) else None
        cid = claims[path[1]].get("claim_id") if isinstance(claims, list) and path[1] < len(claims) \
            and isinstance(claims[path[1]], dict) else None
        return f"claim {cid} (claims[{path[1]}])" if cid else f"claims[{path[1]}]"
    return "/".join(map(str, path)) or "the diagnosis"


def _field_help(field: str) -> str:
    """The schema's own description of a field, if it has one, to say what to put there."""
    s = diagnosis_schema()
    for props in (s.get("properties", {}), s["$defs"]["claim"]["properties"], s["$defs"]["candidate"]["properties"]):
        d = (props.get(field) or {}).get("description")
        if d:
            return f" ({d})"
    return {"statement": " (the claim in one sentence)", "summary": " (a short plain-text summary)"}.get(field, "")


def schema_errors(diag: dict) -> list[str]:
    errs = sorted(_validator().iter_errors(diag), key=lambda e: list(e.absolute_path))
    out = []
    for e in errs:
        path = list(e.absolute_path)
        if e.validator == "required":
            # Gate 0 on Rohit's machine (gpt-oss:20b): "claims/1: 'statement' is a required property"
            # was not fixed in 3 tries. Say which claim and exactly which field to add.
            missing = [f for f in e.validator_value if isinstance(e.instance, dict) and f not in e.instance]
            for f in missing:
                out.append(f"{_where(diag, path)} is missing the required field {f!r}{_field_help(f)}. "
                           "Add it and submit the whole diagnosis again.")
            if missing:
                continue
        out.append(f"{'/'.join(map(str, path)) or '<root>'}: {e.message}")
    return out


def _is_utc_iso(v) -> bool:
    """ISO-8601 with an explicit timezone. Checked here because jsonschema's `date-time` format
    check silently does nothing unless an extra package is installed."""
    from datetime import datetime
    if not isinstance(v, str):
        return False
    try:
        return datetime.fromisoformat(v).tzinfo is not None
    except ValueError:
        return False


def semantic_errors(diag: dict, case_id: str | None = None,
                    known_services: list[str] | None = None) -> list[str]:
    errs: list[str] = []
    cid = case_id or diag.get("case_id")
    if case_id and diag.get("case_id") != case_id:
        errs.append(f"case_id: expected {case_id!r}, got {diag.get('case_id')!r}")

    rc = diag.get("root_cause") or {}
    cands = diag.get("ranked_candidates") or []
    key = ("service", "fault_type", "confidence")
    if cands and tuple(cands[0].get(k) for k in key) != tuple(rc.get(k) for k in key):
        errs.append("ranked_candidates[0] must equal root_cause (same service, fault_type and confidence)")
    confs = [c.get("confidence") for c in cands]
    if all(isinstance(x, (int, float)) for x in confs) and confs != sorted(confs, reverse=True):
        errs.append("ranked_candidates must be ordered by confidence, highest first")
    seen_c = [(c.get("service"), c.get("fault_type")) for c in cands]
    if len(seen_c) != len(set(seen_c)):
        # Gate 0 on Rohit's machine (qwen3:14b) repeated the same pair on all 3 attempts when told
        # only "contains duplicates". Name the repeated pair and say what is allowed.
        dups = sorted({f"{s}/{f}" for s, f in seen_c if seen_c.count((s, f)) > 1})
        errs.append(f"ranked_candidates repeats the same (service, fault_type): {', '.join(dups)}. "
                    "Each candidate must be a different (service, fault_type) pair. Give 1 to 3 "
                    "distinct candidates; a single candidate (the same as root_cause) is fine.")

    for c in [rc] + cands:
        ft = c.get("fault_type")
        if ft is not None and ft not in config.FAULT_TYPES:
            errs.append(f"fault_type {ft!r} not in allowed list {list(config.FAULT_TYPES)}")
            break

    ids = [c.get("claim_id") for c in diag.get("claims") or []]
    if len(ids) != len(set(ids)):
        errs.append("claim_id values must be unique")

    for c in diag.get("claims") or []:
        if c.get("type") == "propagation_path" and not c.get("path"):
            errs.append(f"claim {c.get('claim_id')}: propagation_path claims need a path")
        if c.get("onset_ts") is not None and not _is_utc_iso(c["onset_ts"]):
            errs.append(f"claim {c.get('claim_id')}: onset_ts {c['onset_ts']!r} is not an ISO-8601 "
                        "timestamp with a timezone (e.g. 2024-01-25T01:20:04Z)")
        for eid in c.get("evidence_ids") or []:
            if cid and not str(eid).startswith(f"{cid}/"):
                errs.append(f"claim {c.get('claim_id')}: evidence {eid!r} is not from case {cid}")

    if known_services:
        ks = set(known_services)
        unknown: list[str] = []

        def bad(where: str, s: str) -> str:
            unknown.append(s)
            near = difflib.get_close_matches(s, sorted(ks), n=3, cutoff=0.5)
            hint = f" (closest valid names: {', '.join(near)})" if near else ""
            return f"{where}service {s!r} is not observed in this case{hint}"

        for c in [rc] + cands:
            s = c.get("service")
            if s and s not in ks:
                errs.append(bad("", s))
        for c in diag.get("claims") or []:
            if c.get("service") and c["service"] not in ks:
                errs.append(bad(f"claim {c.get('claim_id')}: ", c["service"]))
            for s in c.get("path") or []:
                if s not in ks:
                    errs.append(bad(f"claim {c.get('claim_id')}: path ", s))
        if unknown:
            # Same list the agent already got in the case metadata; repeated here because a model that
            # misnames a service (e.g. 'travelservice' for 'ts-travel-service', Gate 0 on Rohit's
            # machine) tends to repeat the same name when told only that it is wrong.
            errs.append("Use service names exactly as written in this case's list: " + ", ".join(sorted(ks)))
    return errs


def validate_diagnosis(diag: dict, case_id: str | None = None,
                       known_services: list[str] | None = None,
                       require_version: str | None = None) -> list[str]:
    """All problems with a diagnosis, as readable strings. Empty list = valid.

    Any accepted schema version validates (1.0.0 or 1.1.0), so stored diagnoses stay readable by
    the verifier and the harness. The agent passes `require_version=SCHEMA_VERSION`, so a new
    submission must be the current version (issue #23: every Stage 1 diagnosis shares one version).

    Both layers always run, so the model gets the plain-language semantic message (e.g. "needs a
    timezone") even when the schema layer also flags the same field. That matters once
    `rfc3339-validator` is installed, because jsonschema then checks `format: date-time` too. If
    the diagnosis is too malformed for the semantic rules to run, only schema errors are returned.
    """
    errs = schema_errors(diag)
    if require_version and isinstance(diag, dict) and diag.get("schema_version") != require_version:
        errs.append(f"schema_version must be {require_version!r} (got {diag.get('schema_version')!r}). "
                    "Set it and submit the whole diagnosis again.")
    try:
        sem = semantic_errors(diag, case_id=case_id, known_services=known_services)
    except (AttributeError, TypeError, KeyError):
        sem = []   # shape is broken; the schema errors already say why
    return errs + [e for e in sem if e not in errs]


def cited_evidence_ids(diag: dict) -> list[str]:
    """Every evidence ID the diagnosis cites, in order, without duplicates."""
    out: list[str] = []
    for c in diag.get("claims") or []:
        for e in c.get("evidence_ids") or []:
            if e not in out:
                out.append(e)
    return out


def model_facing_schema() -> dict:
    """Schema shown to the model in the submit_diagnosis tool: v1 without the
    harness-filled `produced_by` block."""
    s = json.loads(json.dumps(diagnosis_schema()))
    s["properties"].pop("produced_by", None)
    # if/then is not needed by the model and may not be accepted by every provider's tool-schema
    # parser; the same rule (propagation_path needs a path) is enforced in semantic_errors.
    s["$defs"]["claim"].pop("allOf", None)
    # The model always submits the current version. Its version rule (v1.1.0: anomaly claims need
    # `signal`) is an if/then too, so it is dropped here and enforced by validate_diagnosis; the
    # `signal` description tells the model.
    s.pop("allOf", None)
    s["properties"]["schema_version"] = {"const": SCHEMA_VERSION}
    for k in ("$schema", "$id", "title"):
        s.pop(k, None)
    s["$defs"]["candidate"]["properties"]["fault_type"] = {
        "type": "string", "enum": list(config.FAULT_TYPES)}
    return s
