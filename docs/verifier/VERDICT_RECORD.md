# Verdict record schema v1.0.0

Owner: Rohit. Consumer: Sonika (evaluation harness). Task 0.4. This is a shared interface
(CLAUDE.md section 4): it does not change without telling everyone, and any change bumps the version.

- Machine-readable schema: [schemas/verdict_record.v1.json](../../schemas/verdict_record.v1.json)
- Pydantic model and validation: `opspilot.verifier.record` (`VerdictRecord`,
  `validate_verdict_record(rec) -> list[str]`, where an empty list means valid)
- Examples (hand-made, **illustrative only**):
  [valid](../../tests/fixtures/verifier/verdict_record.valid.json),
  [invalid](../../tests/fixtures/verifier/verdict_record.invalid.json)

One record = one verdict on one diagnosis from one of Rohit's arms. The LLM-judge arm has its own
format (Adhi's [schemas/judge_verdict.v1.json](../../schemas/judge_verdict.v1.json)). Both use the
same verdict values: `accept / reject / not_sure`.

> **Provisional parts.** No check, router mapping or score is defined yet (open questions Q1–Q10 in
> [verifier_interfaces.md](verifier_interfaces.md) §6A). The schema fixes the *shape* only. The
> check results in the examples are made up and are **not** expected outputs.

## Example (abridged from the valid example)

```json
{
  "schema_version": "1.0.0",
  "case_id": "re2-tt-004",
  "arm": "opspilot",
  "variant": null,
  "diagnosis": {"run_id": "example-run-2", "attempt": 2, "model_id": "example-model"},
  "verdict": "not_sure",
  "score": null,
  "checks": [
    {"check_id": "check1", "status": "pass", "reason": "...",
     "evidence_ids_used": ["re2-tt-004/M/1159008"], "missing_evidence": []},
    {"check_id": "check3", "status": "abstain", "reason": "...",
     "evidence_ids_used": [], "missing_evidence": ["symptom onset for ts-ui-dashboard"]}
  ],
  "missing_evidence": ["symptom onset for ts-ui-dashboard"],
  "retries": [
    {"attempt": 1, "run_id": "example-run-1", "verdict": "reject",
     "reasons": ["..."], "check_ids": ["check1"]}
  ],
  "versions": {"verifier_version": "0.1.0", "verifier_config_sha256": "44136fa3...",
               "store_schema_version": "1.0.0", "diagnosis_schema_version": "1.0.0"},
  "produced_at": "2026-11-08T12:00:00+00:00"
}
```

## Fields

All fields are required unless marked optional. No extra fields are allowed at any level.

| Field | Meaning |
|---|---|
| `schema_version` | Always `"1.0.0"` for this version. |
| `case_id` | The case the diagnosis is about. |
| `arm` | `opspilot` or `baro_filter` (the BARO-agreement filter). Both are Rohit's arms (TEAM_PLAN §1). |
| `variant` | Optional. `null` or absent for the main version of the arm; otherwise a name for an ablation, e.g. `baro_onset` for the BARO-onset ablation of check 2 (task 3.3). |
| `diagnosis` | Which diagnosis was judged: `run_id`, `attempt` (1 = first pass, 2+ = router retries; same meaning as Adhi's `produced_by.attempt`), `model_id`. All copied from the agent's run record. |
| `verdict` | `accept`, `reject` or `not_sure`. |
| `score` | Number or `null`. **Provisional (Q10).** It orders accepted diagnoses on the risk–coverage curve. Its definition and range aren't decided, so it is `null` until they are. It is required so that every record says explicitly that it has no score yet. |
| `checks` | At least one `check_result`, one per check that ran (see below). |
| `missing_evidence` | The union of every check's `missing_evidence`, in check order, without duplicates. Build it with `union_missing_evidence(checks)`. |
| `retries` | Earlier attempts on this case that the router sent back, oldest first. Empty for a first pass (see below). |
| `versions` | `verifier_version` (`opspilot.verifier.VERIFIER_VERSION`), `verifier_config_sha256` (see below), `store_schema_version` (`opspilot.ingest.config.SCHEMA_VERSION`), `diagnosis_schema_version` (from the run record). `current_versions(diagnosis_schema_version)` fills it. |
| `produced_at` | ISO-8601 time, with a UTC offset (`Z` or `+00:00`), when the record was produced. |

### `checks[]`

| Field | Meaning |
|---|---|
| `check_id` | `check1`, `check2`, `check3`, `check4`, `check5`, `check7` (opspilot arm), or `baro_agreement` (baro_filter arm). Check 6 is out of scope this term. Adding it would mean a version bump. |
| `status` | `pass` (evidence supports the claim), `fail` (evidence contradicts it), `abstain` (the check can't run or decide). These meanings are the DRAFT in [check_definitions_draft.md](check_definitions_draft.md). |
| `reason` | Why, in words. Never empty. |
| `evidence_ids_used` | Stored records the check read (`<case_id>/<KIND>/<seq>`). May be empty. |
| `missing_evidence` | What the check needed but couldn't find, in words (missing evidence has no ID). May be empty. |

The list holds only the checks that actually ran. In Stage 1 that's checks 1–3 at most.

### `retries[]`

| Field | Meaning |
|---|---|
| `attempt` | The earlier attempt's number. |
| `run_id` | That attempt's agent run (each attempt is its own run). |
| `verdict` | `reject` or `not_sure`. An accepted diagnosis is never sent back. |
| `reasons` | Why it was sent back (the feedback given to the agent). At least one. |
| `check_ids` | Checks that failed or abstained on that attempt. |

The schema sets **no cap** on the number of retries. "Retry loop capped at 2" (PROJECT_PLAN task
2.3) is still ambiguous (Q9), and the router enforces the cap. The retry loop itself is in the Should tier.

### Config hash

`verifier_config_sha256` is the SHA-256 of [configs/verifier.toml](../../configs/verifier.toml)
**after parsing**, serialised as sorted, compact JSON (`config_hash()`). Comment-only edits don't
change it; any change to a value does. The file holds no values yet: thresholds are `[NEEDS]` and set
at task 2.9.

## Rules the validator enforces

`validate_verdict_record` runs JSON Schema first (shape and types), then the Pydantic model, which adds:

1. `check_id` values are unique within a record.
2. Every evidence ID starts with `<case_id>/`.
3. `missing_evidence` equals the ordered, de-duplicated union of `checks[].missing_evidence`.
4. `retries[].attempt` strictly increases and is lower than `diagnosis.attempt`.
5. `produced_at` has a UTC offset.
6. A `baro_filter` record holds exactly one check, `baro_agreement`. An `opspilot` record never holds it.

## Deliberately not enforced (undecided)

- **How check statuses map to the verdict** (Q8). For example, the schema doesn't require a
  `fail` to give `reject`. The router decides, once the team agrees the mapping.
- **The retry cap** (Q9).
- **What `score` means and its range** (Q10).
- **Whether every `abstain` must name missing evidence.** A check that doesn't apply (e.g. check 3
  when the root cause is the symptom service) has nothing missing.

## Replay

A replayed verdict should match the original record field for field, **except `produced_at`**,
which is the wall-clock time the record was written and so differs between a run and its replay.
Replay comparisons (task 2.4) must ignore `produced_at`. Everything else, including
`verifier_config_sha256`, must match. A hash mismatch means the config changed in between.

## Changing this schema

Bump `schema_version` (and the file name for a major change), update this page, the JSON Schema and
`opspilot.verifier.record` together, and tell Sonika before merging.
