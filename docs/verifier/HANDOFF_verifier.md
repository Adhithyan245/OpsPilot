# Handoff: verifier and router workstream (Rohit)

**Last updated:** 2026-11-09. **Branch:** `rohit/verdict-schema-v1.1`, branched from `origin/dev` at `06089c1` (PR #2 merged). It holds verdict-record v1.1.0, in a draft PR into dev titled "Verifier: verdict-record v1.1".

Read this first if you are picking up the verifier work. The technical map of everything the
verifier depends on is [verifier_interfaces.md](verifier_interfaces.md).

## Status

| Item | State |
|---|---|
| Interface mapping (schema, tools, store, plan definitions) | **Done:** [verifier_interfaces.md](verifier_interfaces.md) |
| Check definitions | **DRAFT, awaiting team confirmation:** [check_definitions_draft.md](check_definitions_draft.md) (checks 1, 2, 3, 4, 5, 7; proposal wording where the plans are silent, per amended V1). No check code |
| Local setup (venv, tests, one dev case ingested) | Done on Rohit's machine; `re2-tt-004` ingested in 7.1 s. 2026-11-09 on `rohit/verdict-schema-v1.1` with an empty store: `pytest -q` → 109 passed, 14 skipped |
| One real diagnosis on a dev case | **Not run yet.** Checked 2026-11-08: no stored sweep diagnoses exist (no `data/runs/` locally, nothing in git on `origin/dev` or `origin/main`; docs/agent/README.md says tasks 0.6 and 1.4 have "not yet run on a real case"). Per decision D3 (2026-11-09, docs/DECISIONS.md), the Gate 0 run on `re2-tt-004` and the sweep run on **Pavani's machine** (docs/agent/RUNBOOK.md); run records stay under her `data/` and aren't committed |
| Test fixtures for the verifier | **Done, hand-made:** three diagnoses for `re2-tt-004` in `tests/fixtures/verifier/` (correct, wrong service, nonexistent evidence ID), checked by `tests/test_verifier_fixtures.py`. **They are hand-written, not agent output. Replace them with real run records once the Gate 0 run exists (task 0.6, on Pavani's machine per D3).** |
| Verdict-record schema v1.0.0 (task 0.4) | **On dev** (PR [#2](https://github.com/Adhithyan245/OpsPilot/pull/2), approved by Sonika on GitHub, merge `06089c1`) |
| Verdict-record schema v1.1.0 (Sonika's PR #2 follow-ups) | **Draft PR "Verifier: verdict-record v1.1"**, branch `rohit/verdict-schema-v1.1`, Sonika requested as reviewer. `score` = pass count (V3, answers Q10); `retries` replaced by `router` + `diagnosis.previous_run_id` (one record per attempt); joinable fixture set `tests/fixtures/verifier/joinable/re2-tt-004/`. `tests/test_verdict_record.py`: 48 passing. **`rfc3339-validator` not added yet** (see Open issues) |
| Joinable fixture set for the harness | **Done, hand-made:** two agent runs, one judge run and three verdict records for `re2-tt-004`, consistent with each other and checked by tests. Placeholder IDs; illustrative results |
| Checks 1–3 prototype, BARO-agreement filter (task 1.6) | Not started. Blocked on the definitions (Q1–Q3, Q7 in the interfaces doc) |
| Checks 4, 5, 7, router, audit/replay (tasks 2.1–2.4) | Not started (Stage 2, after Gate 1) |

## What's on dev

- **PR [#1](https://github.com/Adhithyan245/OpsPilot/pull/1)** (`rohit/setup`): merged into dev
  2026-11-09 with a merge commit (`4760570`). It brought these docs (interface map, check-definitions
  draft, this handoff), the hand-made fixtures and `tests/test_verifier_fixtures.py`.
- **PR [#2](https://github.com/Adhithyan245/OpsPilot/pull/2)** (`rohit/verdict-schema`): verdict-record
  schema v1.0.0, approved by Sonika on GitHub with follow-ups, merged 2026-11-09 (`06089c1`).
- **Not on dev yet:** verdict-record v1.1.0 (draft PR "Verifier: verdict-record v1.1"). `router/` and
  `audit/` are still empty `__init__.py` files.

**Review process.** CLAUDE.md §7 rule 8: every merge is reviewed by one other team member. Rohit's
working agreement with Adhi (2026-11-09): Adhi approves Rohit's PRs into `dev`, and reviews every
`dev` → `main` PR (CLAUDE.md §8). This agreement does **not** remove the review requirement for
`dev`: that would need a team decision in docs/DECISIONS.md. **Note:** PR #1 shows no review on
GitHub; it was merged by RohitAradhya247 on Adhi's approval given outside GitHub. For later PRs,
the approval goes on GitHub before merging, so the rule-8 review is on record (PR #2: Sonika approved on GitHub).

Dependencies already on dev, which the verifier builds on:
- Adhi: diagnosis schema v1.0.0 (`schemas/diagnosis.v1.json`), tool interface v1.0.0, agent loop, sweep runner.
- Pavani: evidence store schema v1.0.0, tool backend (`EvidenceTools`, including `get_evidence`), dev/test split (144 / 216).

New on dev since the last handoff (2026-11-09):
- **I10 answered** (`8806aa8`, docs/data/STORE_SCHEMA.md): `ts` (TT), `front`/`session`/`queue` (SS) and `loadgenerator` in `cases.services` are **not services**: they carry only the 8 `container-network-*` metrics because RCAEval labels network metrics by the pod name cut at the first hyphen. A fix is planned for store **v1.1.0**. Until then, the verifier must not treat every `services` entry as a real service. When v1.1.0 lands, verdict records carry the new `store_schema_version`.
- **RE3 faults f1–f5** are now described in the agent prompt, from the RCAEval paper (arXiv 2412.17015, §3.2); agent_version 0.2.0 (`c9f0698`). That partly answers I11/Q5's "opaque codes"; check 5's library contents are still open.
- **D3:** agent runs (Gate 0, sweep, judge) happen on Pavani's machine; `--case` option for single-case runs (`20059cd`).

## How to run it

```bash
git config core.hooksPath .githooks
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]" && pytest -q
# Ingest one dev case from the RCAEval zips (free, ~10 s). Zips are in ~/Downloads on Rohit's machine.
OPSPILOT_RAW_DIR=~/Downloads python -m opspilot.ingest ingest --case-id re2-tt-004 --workers 1
```

Exploring the evidence (free) and getting a diagnosis (paid) are covered in sections 2 and 4 of
[verifier_interfaces.md](verifier_interfaces.md). Use dev cases only. `re2-tt-001` is a **test**
case: don't use it.

## Interfaces I own

| Interface | State | Used by |
|---|---|---|
| Verdict record | **v1.0.0 on dev; v1.1.0 in draft PR.** `schemas/verdict_record.v1.json`; `opspilot.verifier.record.VerdictRecord` and `validate_verdict_record`; doc [VERDICT_RECORD.md](VERDICT_RECORD.md). v1.1.0 fields: `arm` (`opspilot` / `baro_filter`), optional `variant` (e.g. `baro_onset`), `diagnosis` (`run_id`, `attempt`, `model_id`, `previous_run_id`), `verdict`, `score` (pass count), `checks` (incl. `baro_agreement` for the filter), `missing_evidence` union, `router` (`action`, `feedback`), `versions` (incl. config hash), `produced_at`. **One record per attempt** | Sonika |
| `configs/verifier.toml` (file name confirmed by Rohit, settles Q11's name part) | **Created, header only, no values.** Thresholds come at task 2.9. Its parsed-content SHA-256 goes into every verdict record | — |

Verdict-record design decisions (Rohit, 2026-11-08): `pydantic>=2` added to `pyproject.toml`
(was only a transitive dependency of `anthropic`, which allows v1; **flag in the PR**, shared file);
config hash is over the parsed TOML so comment edits don't change it; `score` is required and
nullable (superseded in v1.1.0 by V3); `diagnosis_schema_version` lives only in `versions`; no retry
cap in the schema (Q9); verdict-vs-check mapping not enforced (Q8); `produced_at` is excluded from
replay comparisons.

v1.1.0 design (Rohit, 2026-11-09, from Sonika's PR #2 review): one verdict record per attempt. The
v1.0.0 `retries` list is dropped because it would duplicate the earlier attempts' own records; each
record instead says what the router did (`router.action` `final` / `sent_back`, plus the `feedback`
sent to the agent) and links to the attempt it retries (`diagnosis.previous_run_id`). An accept and
any `baro_filter` record are always `final`.

### Tests and a partial store

With only `re2-tt-004` ingested, `pytest -q` gives **2 failures in Pavani's tests**
(`test_ingest.py::test_trace_path_from_symptom_reaches_services`,
`test_poison.py::test_every_variant_poisons_every_case`). They skip when no store exists, but once a
store exists they assume the full one: they pick the first dev OB/SS case, which isn't ingested
here. That's not a code bug. With no store (as in CI): 109 passed, 14 skipped (2026-11-09, `rohit/verdict-schema-v1.1`). With the full store
built per docs/data/DATA_SETUP.md, they should pass. Before opening a PR, either build the full
store or run with `OPSPILOT_STORE_DIR` pointing at an empty folder.

## Who's unblocked

- **Sonika** can build the harness's reader against verdict record v1.0.0 now (on dev). Once the
  v1.1 PR merges, she can test the harness end to end on the joinable set and use `score` for
  ordering.
- **Adhi and Pavani** can read the verifier's interface map and check-definitions draft on dev.

Messages to send now:

- **To Sonika (v1.1):** "Your follow-ups 1, 2 and 5 are in the draft PR 'Verifier: verdict-record v1.1', and you're requested as reviewer. (1) `score` is now required on every record: the number of checks with status pass. Your ordering (verdict, then score, then root_cause.confidence) is documented in docs/verifier/VERDICT_RECORD.md; confidence comes from joining diagnosis.run_id to the agent run record. (2) One record per attempt: `retries` is gone; each record has `router.action` (final / sent_back), `router.feedback`, and `diagnosis.previous_run_id`. First pass = attempt 1; final = action final. (5) Joinable set for re2-tt-004 in tests/fixtures/verifier/joinable/: two agent runs, one judge run, three verdict records, all hand-made with placeholder IDs and illustrative results. (4) rfc3339-validator waits for a fix from Adhi (it breaks one of his tests); until then date-time format checking is off. Your point 3 (replays in a separate directory, de-dupe key) is noted for the audit/replay task, and I'll produce the BARO ranker output (6) once you send the format."
- **To Adhi (rfc3339):** Rohit is messaging him directly (2026-11-09) about `test_review_fixes_semantic_rules[timezone]`; see Open issues.

- **To Adhi:** "I've mapped your diagnosis schema and tool interface for the verifier (docs/verifier/verifier_interfaces.md). I can't confirm the field-per-check table in DIAGNOSIS_SCHEMA.md until the team defines checks 1, 2, 3, 5 and 7; the plan only names them. Heads-up: if check 1 ends up comparing cited numbers with stored values, the schema has no structured value field, so that would be a v2 change."
- **To Pavani:** "Thanks for documenting the network-only entities (I10). The verifier will skip them until store v1.1.0. Can you tell me when v1.1.0 lands? Verdict records record the store schema version. Also, once the Gate 0 run on re2-tt-004 is done (D3), can you share the run record with me (outside git) so I can replace my hand-made fixtures?"
- **To the team:** "Recorded decision: PROJECT_PLAN.md and TEAM_PLAN.md are the source of truth for the verifier's checks, the BARO-agreement filter and the router. The proposal PDF is background only. The plan only names checks 1, 2, 3, 5 and 7; we need definitions before task 1.6 (list in docs/verifier/verifier_interfaces.md §6A). Also, PROJECT_PLAN.md still lists OpenRCA 2.0 although D1 cut it."

## Open issues

The questions for Rohit (Q1–Q11) and the plan-vs-code findings (I1–I12) are in
[verifier_interfaces.md §6](verifier_interfaces.md#6-missing-unclear-or-inconsistent). The ones that block the next tasks:

- **Q1–Q3:** checks 1, 2 and 3 are named in the plan but not defined. These block task 1.6.
- **Q7:** the BARO-agreement filter's "agreement" rule and BARO source are undefined, and no BARO code exists. Blocks tasks 1.6 and 1.7, and Gate 1 rule G1a.
- **Q8–Q9:** router mapping and retry count. The verdict record leaves both unenforced, so answering them needs no schema change.
- **Q10: answered** (V3, 2026-11-09).
- **Date-time format checking is off** until Adhi's fix lands. jsonschema checks `format: date-time` only if `rfc3339-validator` is installed, and it isn't a dependency. Adding it makes `tests/test_agent.py::test_review_fixes_semantic_rules[<lambda>-timezone]` fail: a missing timezone in `onset_ts` is then caught by the schema layer, `validate_diagnosis` stops before its semantic check, and the error no longer says "timezone" (the agent also gets that vaguer message). Adhi's tests were not silently skipping date-time validation: his semantic layer (`_is_utc_iso`) covers it. `produced_at` in verdict records is checked by Pydantic regardless. **Add `rfc3339-validator` to `pyproject.toml` once Adhi's fix is on dev** (Sonika's item 4), then rerun the suite: `test_produced_at_must_be_utc` already accepts either layer's message.
- **I10 / store v1.1.0:** the network-only entities in `cases.services` (see above).

### Notes for later tasks (from Sonika's PR #2 review)

- **Audit log and replay (task 2.4):** write replayed verdict records to a **separate directory** from the originals. The harness de-duplicates on `(case_id, arm, variant, diagnosis.run_id, diagnosis.attempt)` and **errors on duplicates**, so a replay next to its original breaks it. Replay comparisons ignore `produced_at`.
- **BARO ranker output (item 6):** Sonika defines the format in the harness; Rohit agreed (PR #2 comment) to produce it, since he runs BARO for the filter arm. Waiting for her format. No BARO code exists yet (Q7, I11).

## Decisions

| ID | Date | Decision | By |
|---|---|---|---|
| V1 (amended) | 2026-11-08 | **docs/PROJECT_PLAN.md and docs/TEAM_PLAN.md are the source of truth wherever they define something:** checks 1, 2, 3, 4, 5 and 7, the BARO-agreement filter and the router's verdict types. **Where the plans are silent (checks 1, 2, 3, 5 and 7), the proposal's check descriptions are used as a DRAFT only, for the team to confirm:** [check_definitions_draft.md](check_definitions_draft.md). Nothing in that draft is decided until the team confirms it. Anything neither the plans nor the proposal settle stays an open question. | Rohit |
| V1 (original, superseded) | 2026-11-08 | The plans are the source of truth for all verifier definitions; the proposal PDF is background only; gaps are asked, not filled from the proposal. | Rohit ("the team has moved on from the proposal") |
| V2 | 2026-11-08 | Verifier workstream docs live in `docs/verifier/`, following `docs/agent/` and `docs/data/`. | Rohit |
| V3 | 2026-11-09 | **Answers Q10.** Every verdict record carries `score` = number of checks with status `pass` (integer 0..N, never null). The harness orders records by verdict (accept > not_sure > reject), then `score`, then the diagnosis's `root_cause.confidence`. In verdict record v1.1.0. | Sonika (PR #2 review), agreed by Rohit |

V1–V3 are recorded here as verifier-workstream decisions (V3 agreed with Sonika, the verdict
record's consumer). If one should bind the whole team, it belongs in `docs/DECISIONS.md`, which needs
team agreement.

## Next step

1. No paid runs from Rohit (2026-11-08); per D3 they run on Pavani's machine. Get the Gate 0 run record for `re2-tt-004` from Pavani and add it next to the hand-made fixtures.
2. Take [check_definitions_draft.md](check_definitions_draft.md) to the team for confirmation (it also covers Q1–Q6 and the check-3 symptom-onset question). Get answers to Q7–Q9.
3. Verdict record v1.1: send Sonika the message above. The PR stays draft until Rohit says otherwise; then mark it ready, get an approving review on GitHub, merge into dev. After Adhi's date-time fix is on dev, add `rfc3339-validator` to `pyproject.toml` in a small follow-up PR.
4. Prototype checks 1 and 3 on the fixtures (TP week 1), emitting verdict records, then check 2 and the BARO-agreement filter (task 1.6).
