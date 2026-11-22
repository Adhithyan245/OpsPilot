"""Why runs did not submit: a per-model breakdown of `invalid_submission` and `api_error`, from the agent run records.

Read from the records themselves (attempt 1, repeat 1, the same runs as the status counts): `validation_errors`
(the schema and semantic messages of the last rejected submission) for `invalid_submission`, and `error` (the exception
type and message) for `api_error`. Label-free; nothing here is a result about the verifier.

* `invalid_submission` reasons, by what the validation errors say: `path too short` (a propagation path with too few
  hops, or none), `missing signal` (a claim without its `signal`), `extra fields` (a field the schema does not allow),
  `other`. A run is counted once under each reason that appears among its errors, so the reasons can sum to more than the
  number of runs; a run that recorded no validation error is counted under `other`.
* `api_error` is split into `context limit` (the error is a ContextLimitError: the local model's context window was cut or
  full, a setup limit that docs/agent/RUNBOOK.md says to look at rather than a model mistake) and `other`, so a high
  `api_error` share is not read as an unreliable setup without looking at which kind it is.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..io import Record

INVALID_REASONS = ("path too short", "missing signal", "extra fields", "other")
CONTEXT_LIMIT_ERROR = "ContextLimitError"


@dataclass(frozen=True)
class NonSubmitted:
    model_key: str
    n_runs: int                              # first-pass runs of this model with a record
    invalid_submission: int
    invalid_reasons: dict[str, int]          # runs per reason (a run can be under several)
    api_error: int
    api_error_context_limit: int
    api_error_other: int


def invalid_reasons(errors) -> set[str]:
    """The reasons one rejected submission's validation errors fall under."""
    out: set[str] = set()
    for e in errors if isinstance(errors, list) else ():
        text = str(e)
        low = text.lower()
        if "additional properties are not allowed" in low:
            out.add("extra fields")
        elif "'signal'" in text and "required" in low:
            out.add("missing signal")
        elif (("too short" in low or "non-empty" in low) and "path" in text.split(":", 1)[0].lower()) \
                or "need a path" in low:
            out.add("path too short")
        else:
            out.add("other")
    return out or {"other"}


def non_submitted_breakdown(agent_records, model_keys) -> tuple[NonSubmitted, ...]:
    first: dict[str, list[Record]] = {k: [] for k in model_keys}
    for r in agent_records:
        d = r.data
        if d.get("attempt") == 1 and d.get("repeat", 1) == 1 and d.get("model_key") in first:
            first[d["model_key"]].append(r)
    out = []
    for key in model_keys:
        recs = first[key]
        reasons = {k: 0 for k in INVALID_REASONS}
        n_inv = n_api = n_ctx = 0
        for r in recs:
            status = r.data.get("status")
            if status == "invalid_submission":
                n_inv += 1
                for k in invalid_reasons(r.data.get("validation_errors")):
                    reasons[k] += 1
            elif status == "api_error":
                n_api += 1
                if str(r.data.get("error") or "").startswith(CONTEXT_LIMIT_ERROR):
                    n_ctx += 1
        out.append(NonSubmitted(key, len(recs), n_inv, reasons, n_api, n_ctx, n_api - n_ctx))
    return tuple(out)
