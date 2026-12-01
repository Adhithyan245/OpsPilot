# Verdict record schema v1.2.0 (and v1.3.0 for poisoned-overlay records)

Owner: Rohit. Consumer: Sonika (evaluation harness). Task 0.4. This is a shared interface
(CLAUDE.md section 4): it does not change without telling everyone, and any change bumps the version.

- Machine-readable schema: [schemas/verdict_record.v1.json](../../schemas/verdict_record.v1.json)
- Pydantic model and validation: `opspilot.verifier.record` (`VerdictRecord`,
  `validate_verdict_record(rec) -> list[str]`, where an empty list means valid)
- Examples (hand-made, **illustrative only**):
  [valid](../../tests/fixtures/verifier/verdict_record.valid.json),
  [invalid](../../tests/fixtures/verifier/verdict_record.invalid.json), and a
  [joinable set](../../tests/fixtures/verifier/joinable/README.md) (agent runs + judge run + verdict
  records for `re2-tt-004`) for testing the harness end to end

**One record = one verdict on one diagnosis attempt from one of Rohit's arms.** Every attempt gets
its own record, not only the final one, so first-pass metrics can be computed (Sonika, PR #2
review). The LLM-judge arm has its own format (Adhi's
[schemas/judge_verdict.v1.json](../../schemas/judge_verdict.v1.json)). Both use the same verdict
values: `accept / reject / not_sure`.

> **Still provisional.** No check is defined yet (open questions Q1–Q7 in
> [verifier_interfaces.md](verifier_interfaces.md) §6A). The router mapping and retry cap (Q8, Q9)
> have provisional answers in [ROUTER.md](ROUTER.md). The schema fixes the *shape*. The check
> results in the examples are made up and are **not** expected outputs. Q10 (`score`) is answered
> by decision V3 (below), with the score changed by D9 (c) in v1.2.0.

## v1.3.0: the `poison` block (task 4.1, 2026-11-30)

| Change | Why |
|---|---|
| Optional `poison: {variant, overlay_sha256}` (strict: both fields, nothing else; the hash is 64 lowercase hex characters) | Records made by the poisoned-mode producer ([POISON_VERDICTS.md](POISON_VERDICTS.md)) say which payload variant and which overlay bytes the checks read through. `variant` cannot carry it: it names a *verifier* variant (e.g. `full_system`), and #122 reads the poisoned main arm as `variant` null |
| `schema_version` `"1.3.0"` is written **only** on a record with `poison`; rule 11: `poison` is present exactly when the version is 1.3.0 | Every clean-store record stays 1.2.0, byte for byte (a clean record is dumped with no `poison` key), so nothing stored, replayed or produced by the other producers changes |
| A 1.3.0 record follows 1.2.0's score rule (passes over applicable checks) | Same score as the clean main arm, so the two are comparable |

**Harness (Sonika):** `eval.adapters._check_score` on dev applies the 1.2.0 score rule only when
`schema_version == "1.2.0"`, and treats everything else as 1.1.0, so it refuses 1.3.0 records today. The fix is to
use `!= "1.1.0"` there. The JSON Schema and `validate_verdict_record` (which the harness also runs) accept 1.3.0
already. 1.1.0 and 1.2.0 records are read as before.

## Changes from v1.1.0 (D9 (c), 2026-11-20)

| Change | Why |
|---|---|
| `score` = **passes over the applicable checks**: the number of checks with status `pass` divided by the number of applicable checks, a number in 0..1; **0.0 when no check applies** (D5, behaviour rule). A check does **not apply** when it abstains with an empty `missing_evidence`; `pass`, `fail` and an abstain that names missing evidence all apply. Schema type `integer` → `number`, maximum 1. Validator rule 7 changed to match | [D9 (c)](../DECISIONS.md) (sync agenda item 52, option (b)): a diagnosis to which a check does not apply should not rank below fully-scored ones. With check 4 in the arm, same-service diagnoses and every Sock Shop case would otherwise have a lower ceiling |
| `schema_version` `"1.2.0"`; the validator still accepts `"1.1.0"` records under their own rule 7 (score = pass count, integer) | Stored records stay readable, as Adhi's diagnosis schema does with 1.0.0. The file name stays `verdict_record.v1.json` |
| `verifier_version` 0.2.0 | The score's meaning changed; the harness never mixes verifier versions in one comparison (metrics.md §8) |
| Router rule 4a reads "no check applies" instead of "no check passed" ([ROUTER.md](ROUTER.md)) | Uses the same applicability line as the score. Identical verdicts and router actions on every input (exhaustive test in `tests/test_router.py`) |

**Not changed:** verdicts, router actions, feedback, `configs/verifier.toml` values and so
`verifier_config_sha256` (still `bc5ad633…`), and the ordering rule (verdict tier, then score, then
confidence). Only the order inside a tier can change.

**Harness (Sonika):** reads 1.2.0 since #61 (merged 2026-11-21): `src/opspilot/eval/adapters.py`
accepts the fractional score (passes / applicable) for 1.2.0 and keeps the pass count for 1.1.0, and
metrics.md §8 and §9 R1 describe it. The joinable `re2-tt-004` fixtures are 1.2.0 since then.

## Changes from v1.0.0

| Change | Why |
|---|---|
| `score` is a required integer ≥ 0 = number of checks with status `pass`; no longer nullable | Decision V3 (answers Q10), Sonika's PR #2 review item 1 |
| `retries` removed; `router` (`action`, `feedback`) and `diagnosis.previous_run_id` added | One record per attempt (review item 2). Each earlier attempt now has its own record, so copying it into `retries` would duplicate it |
| `checks` lists **every check configured for the arm** (`configs/verifier.toml [checks]`), in that order, with `abstain` for a check that can't run. New validator rule 9 | Sonika's rule (docs/eval/metrics.md §8 on `sonika/week1`): a pass count is only comparable across records that list the same checks |
| `schema_version` const `"1.1.0"` | Version bump. The file name stays `verdict_record.v1.json` |

No v1.0.0 records were produced, so nothing needs migrating.

## Example (abridged from the joinable set: OpsPilot on attempt 2, v1.2.0)

```json
{
  "schema_version": "1.2.0",
  "case_id": "re2-tt-004",
  "arm": "opspilot",
  "variant": null,
  "diagnosis": {"run_id": "example-agent-run-a2", "attempt": 2, "model_id": "example-model",
                "previous_run_id": "example-agent-run-a1"},
  "verdict": "accept",
  "score": 1.0,
  "checks": [
    {"check_id": "check1", "status": "pass", "reason": "...",
     "evidence_ids_used": ["re2-tt-004/M/1159008"], "missing_evidence": []},
    {"check_id": "check2", "status": "pass", "reason": "...", "evidence_ids_used": ["..."], "missing_evidence": []},
    {"check_id": "check3", "status": "pass", "reason": "...", "evidence_ids_used": ["..."], "missing_evidence": []}
  ],
  "missing_evidence": [],
  "router": {"action": "final", "feedback": null},
  "versions": {"verifier_version": "0.2.0", "verifier_config_sha256": "bc5ad633...",
               "store_schema_version": "1.0.0", "diagnosis_schema_version": "1.0.0"},
  "produced_at": "2026-11-09T12:11:00+00:00"
}
```

## Fields

All fields are required unless marked optional. No extra fields are allowed at any level.

| Field | Meaning |
|---|---|
| `schema_version` | `"1.2.0"` for records produced now; `"1.1.0"` is still accepted (older score rule). |
| `case_id` | The case the diagnosis is about. |
| `arm` | `opspilot` or `baro_filter` (the BARO-agreement filter). Both are Rohit's arms (TEAM_PLAN §1). |
| `variant` | Optional. `null` or absent for the main version of the arm; otherwise a name for an ablation, e.g. `baro_onset` for the BARO-onset ablation of check 2 (task 3.3). |
| `diagnosis` | Which attempt was judged: `run_id`, `attempt` (1 = first pass, 2+ = router retries; same meaning as Adhi's `produced_by.attempt`), `model_id`, all copied from the agent's run record; and `previous_run_id`, the `run_id` of the attempt this one retries (`null` exactly when `attempt` is 1). |
| `verdict` | `accept`, `reject` or `not_sure`. |
| `score` | v1.2.0: **passes over the applicable checks**, a number in 0..1 (`applicable_score(checks)`): `pass_count(checks) / applicable_count(checks)`, or 0.0 when no check applies. A check does not apply when it abstains with an empty `missing_evidence` (`is_applicable`). Set on every record, whatever the verdict. Decisions V3 and D9 (c). v1.1.0: the integer pass count. |
| `checks` | One `check_result` per check **configured for the arm**, in the configured order (see below). |
| `missing_evidence` | The union of every check's `missing_evidence`, in check order, without duplicates. Build it with `union_missing_evidence(checks)`. |
| `router` | What the router did with this attempt (see below). |
| `versions` | `verifier_version` (`opspilot.verifier.VERIFIER_VERSION`), `verifier_config_sha256` (see below), `store_schema_version` (`opspilot.ingest.config.SCHEMA_VERSION`), `diagnosis_schema_version` (from the run record). `current_versions(diagnosis_schema_version)` fills it. |
| `produced_at` | ISO-8601 time, with a UTC offset (`Z` or `+00:00`), when the record was produced. See "Date-time checking" below. |

### `checks[]`

| Field | Meaning |
|---|---|
| `check_id` | `check1`, `check2`, `check3`, `check4`, `check5`, `check7` (opspilot arm), or `baro_agreement` (baro_filter arm). Check 6 is out of scope this term. Adding it would mean a version bump. |
| `status` | `pass` (evidence supports the claim), `fail` (evidence contradicts it), `abstain` (the check can't run or decide). These meanings are the DRAFT in [check_definitions_draft.md](check_definitions_draft.md). |
| `reason` | Why, in words. Never empty. |
| `evidence_ids_used` | Stored records the check read (`<case_id>/<KIND>/<seq>`). May be empty. |
| `missing_evidence` | What the check needed but couldn't find, in words (missing evidence has no ID). May be empty. |

**The list always holds every check configured for the arm**, in the order of
[configs/verifier.toml](../../configs/verifier.toml) `[checks]`. A check that can't run (missing
evidence, or it doesn't apply to the case) is still listed, with status `abstain` and a reason. So
`score` (the pass count) is comparable across records made with the same config: a record never
scores lower just because a check was left out. Configured now (Stage 1, task 1.6): `opspilot` =
`check1, check2, check3`; `baro_filter` = `baro_agreement`. Checks 4, 5 and 7 are added to the
config after Gate 1. That changes `verifier_config_sha256`, so records from before and after are told
apart. Compare scores only between records with the same config hash.

### `router`

| Field | Meaning |
|---|---|
| `action` | `final`: this attempt's verdict stands. `sent_back`: the agent was asked to try again, so a record for attempt + 1 should follow. |
| `feedback` | The text sent to the agent for the next attempt (what `run_agent(feedback=...)` receives). A non-empty string exactly when `action` is `sent_back`; otherwise `null`. |

An `accept` is never sent back, and a `baro_filter` record is always `final` (the filter has no
retry loop). The schema sets **no cap** on attempts: the router (`opspilot.router`, task 2.3)
enforces it from `configs/verifier.toml [router]`, and decides which verdicts are sent back.
Provisional values (Q8, Q9): 2 retries = 3 attempts, only `reject` is sent back. See [ROUTER.md](ROUTER.md).

**For the harness:** first-pass results are the records with `diagnosis.attempt == 1`; the final
outcome per (case, arm, variant, model) is the record with `router.action == "final"`. The attempt
chain is linked by `diagnosis.previous_run_id`.

### Config hash

`verifier_config_sha256` is the SHA-256 of [configs/verifier.toml](../../configs/verifier.toml)
**after parsing**, serialised as sorted, compact JSON (`config_hash()`). Comment-only edits don't
change it; any change to a value does. Today the file holds only `[checks]` (the checks each arm
lists). Thresholds are `[NEEDS]` and set at task 2.9. The validator checks the stored hash
against the config it validates with (rule 10). `config_hash()` is cached by path and file
modification time, like `configured_checks()`, so validating many records parses the file once.

**After any non-comment edit to `configs/verifier.toml`**, the hand-made fixtures under
`tests/fixtures/verifier/` carry the old hash and fail rule 10. Regenerate them:
`python -m opspilot.verifier.fixture_hashes` (`--check` only lists stale files and exits 1). See
[tests/fixtures/verifier/README.md](../../tests/fixtures/verifier/README.md).

## Ordering for the risk–coverage curve (decision V3)

Agreed with Sonika in her PR #2 review (2026-11-09); answers Q10. The harness orders records by:

1. `verdict`: `accept` > `not_sure` > `reject`;
2. then `score` (higher first);
3. then the diagnosis's `root_cause.confidence` (higher first).

`root_cause.confidence` is **not** in the verdict record. The harness gets it by joining
`diagnosis.run_id` to the agent's run record (`run_record.diagnosis.root_cause.confidence`).

## Rules the validator enforces

`validate_verdict_record` runs JSON Schema first (shape and types), then the Pydantic model, which adds:

1. `check_id` values are unique within a record.
2. Every evidence ID starts with `<case_id>/`.
3. `missing_evidence` equals the ordered, de-duplicated union of `checks[].missing_evidence`.
4. `diagnosis.previous_run_id` is `null` exactly when `diagnosis.attempt` is 1.
5. `produced_at` has a UTC offset.
6. A `baro_filter` record holds exactly one check, `baro_agreement`. An `opspilot` record never holds it.
7. `score` equals passes over the applicable checks (0.0 when none applies) in a v1.2.0 record;
   the integer number of checks with status `pass` in a v1.1.0 record.
8. `router.feedback` is set exactly when `router.action` is `sent_back`. An `accept`, and any `baro_filter` record, is always `final`.
9. `checks[].check_id` equals the arm's list in `configs/verifier.toml [checks]`: same checks, same
   order. `validate_verdict_record(rec, config_path=...)` takes the config the record was produced
   with (default: the committed file). `configured_checks()` reads the lists, and refuses a config
   whose `[checks]` is missing, has unknown or duplicate IDs, or breaks rule 6.
10. `versions.verifier_config_sha256` equals `config_hash()` of the config the record is validated
   against (the same `config_path` as rule 9). A placeholder such as 64 zeros, or a hash from any
   other config, fails even when the `[checks]` lists match. Sonika's follow-up 1 on PR #3.
11. (v1.3.0) `poison` is present exactly when `schema_version` is `"1.3.0"`.

## Date-time checking

**JSON Schema `date-time` format checking is currently off.** jsonschema only checks the format
when the `rfc3339-validator` package is installed, and it isn't a dependency yet. `produced_at` is
still checked, by the Pydantic layer (rule 5).

Adding the package makes one of Adhi's diagnosis-schema tests fail (a missing timezone in
`onset_ts` is then caught by the schema layer with a different message). Rohit has asked Adhi for a
fix. **The `rfc3339-validator` dependency is added to `pyproject.toml` once Adhi's fix is on dev.**

## Deliberately not enforced by the validator

- **How check statuses map to the verdict** (Q8). For example, the schema doesn't require a
  `fail` to give `reject`. The router applies the mapping from `configs/verifier.toml [router]`
  (provisional, [ROUTER.md](ROUTER.md)); the validator doesn't re-check it.
- **The retry cap** (Q9). Enforced by the router, not the schema.
- **Whether every `abstain` must name missing evidence.** A check that doesn't apply (e.g. check 3
  when the root cause is the symptom service) has nothing missing.

## Replay

A replayed verdict should match the original record field for field, **except `produced_at`**,
which is the wall-clock time the record was written and so differs between a run and its replay.
Replay comparisons (task 2.4) must ignore `produced_at`. Everything else, including
`verifier_config_sha256`, must match. A hash mismatch means the config changed in between.

Replays are written to a **separate directory** from the original records. The harness
de-duplicates on `(case_id, arm, variant, diagnosis.run_id, diagnosis.attempt)` and errors on
duplicates (Sonika, PR #2 review item 3), so a replay in the same directory would break it.

Built in task 2.4 ([AUDIT_REPLAY.md](AUDIT_REPLAY.md)): originals in `data/verifier/records/`, replays in
`data/verifier/replays/<replay_id>/`, every config kept as `data/verifier/configs/<sha256>.toml`, and
`scripts/replay.py` to rebuild and compare one case's records from its audit log.

## Changing this schema

Bump `schema_version` (and the file name for a major change), update this page, the JSON Schema and
`opspilot.verifier.record` together, and tell Sonika before merging.
