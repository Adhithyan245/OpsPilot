# Handoff: verifier and router workstream (Rohit)

**Last updated:** 2026-11-09. **Branch:** `rohit/verdict-schema`, pushed, with `origin/dev` (at `4760570`, PR #1 merged) merged in. Its only change against dev is the verdict-record work, in draft PR [Adhithyan245/OpsPilot#2](https://github.com/Adhithyan245/OpsPilot/pull/2).

Read this first if you are picking up the verifier work. The technical map of everything the
verifier depends on is [verifier_interfaces.md](verifier_interfaces.md).

## Status

| Item | State |
|---|---|
| Interface mapping (schema, tools, store, plan definitions) | **Done:** [verifier_interfaces.md](verifier_interfaces.md) |
| Check definitions | **DRAFT, awaiting team confirmation:** [check_definitions_draft.md](check_definitions_draft.md) (checks 1, 2, 3, 4, 5, 7; proposal wording where the plans are silent, per amended V1). No check code |
| Local setup (venv, tests, one dev case ingested) | Done on Rohit's machine; `re2-tt-004` ingested in 7.1 s. 2026-11-09 on `rohit/verdict-schema` with an empty store: `pytest -q` → 90 passed, 14 skipped |
| One real diagnosis on a dev case | **Not run yet.** Checked 2026-11-08: no stored sweep diagnoses exist (no `data/runs/` locally, nothing in git on `origin/dev` or `origin/main`; docs/agent/README.md says tasks 0.6 and 1.4 have "not yet run on a real case"). Per decision D3 (2026-11-09, docs/DECISIONS.md), the Gate 0 run on `re2-tt-004` and the sweep run on **Pavani's machine** (docs/agent/RUNBOOK.md); run records stay under her `data/` and aren't committed |
| Test fixtures for the verifier | **Done, hand-made:** three diagnoses for `re2-tt-004` in `tests/fixtures/verifier/` (correct, wrong service, nonexistent evidence ID), checked by `tests/test_verifier_fixtures.py`. **They are hand-written, not agent output. Replace them with real run records once the Gate 0 run exists (task 0.6, on Pavani's machine per D3).** |
| Verdict-record schema v1 (task 0.4) | **Draft PR [#2](https://github.com/Adhithyan245/OpsPilot/pull/2) into dev, not on dev yet.** Diff checked 2026-11-09: only the 12 verdict-record files (+723 / −11). CI (`commit-messages`, `pytest`) passes. Sonika requested as reviewer; no review yet. Rohit keeps it draft for now. Files: [schemas/verdict_record.v1.json](../../schemas/verdict_record.v1.json), Pydantic model `src/opspilot/verifier/record.py`, doc [VERDICT_RECORD.md](VERDICT_RECORD.md), tests `tests/test_verdict_record.py` (29 passing) with hand-made valid/invalid examples. `score` is provisional (null) until Q10 |
| Checks 1–3 prototype, BARO-agreement filter (task 1.6) | Not started. Blocked on the definitions (Q1–Q3, Q7 in the interfaces doc) |
| Checks 4, 5, 7, router, audit/replay (tasks 2.1–2.4) | Not started (Stage 2, after Gate 1) |

## What's on dev

- **PR [#1](https://github.com/Adhithyan245/OpsPilot/pull/1)** (`rohit/setup`): merged into dev
  2026-11-09 with a merge commit (`4760570`). It brought these docs (interface map, check-definitions
  draft, this handoff), the hand-made fixtures and `tests/test_verifier_fixtures.py`.
- **Not on dev yet:** the verdict-record schema (draft PR #2). `src/opspilot/verifier/` on dev is
  still an empty `__init__.py`; `router/` and `audit/` likewise.

**Review process.** CLAUDE.md §7 rule 8: every merge is reviewed by one other team member. Rohit's
working agreement with Adhi (2026-11-09): Adhi approves Rohit's PRs into `dev`, and reviews every
`dev` → `main` PR (CLAUDE.md §8). This agreement does **not** remove the review requirement for
`dev`: that would need a team decision in docs/DECISIONS.md. **Note:** PR #1 shows no review on
GitHub; it was merged by RohitAradhya247 on Adhi's approval given outside GitHub. For later PRs,
the approval goes on GitHub before merging, so the rule-8 review is on record.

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
| Verdict record v1.0.0 | **Draft PR #2** (not yet reviewed or merged). `schemas/verdict_record.v1.json`; `opspilot.verifier.record.VerdictRecord` and `validate_verdict_record`; doc [VERDICT_RECORD.md](VERDICT_RECORD.md). Fields: `arm` (`opspilot` / `baro_filter`), optional `variant` (e.g. `baro_onset`), diagnosis ref, verdict, provisional `score`, `checks` (incl. `baro_agreement` for the filter), `missing_evidence` union, `retries`, `versions` (incl. config hash), `produced_at` | Sonika |
| `configs/verifier.toml` (file name confirmed by Rohit, settles Q11's name part) | **Created, header only, no values.** Thresholds come at task 2.9. Its parsed-content SHA-256 goes into every verdict record | — |

Verdict-record design decisions (Rohit, 2026-11-08): `pydantic>=2` added to `pyproject.toml`
(was only a transitive dependency of `anthropic`, which allows v1; **flag in the PR**, shared file);
config hash is over the parsed TOML so comment edits don't change it; `score` is required and
nullable; `diagnosis_schema_version` lives only in `versions`; no retry cap in the schema (Q9);
verdict-vs-check mapping not enforced (Q8); `produced_at` is excluded from replay comparisons.

### Tests and a partial store

With only `re2-tt-004` ingested, `pytest -q` gives **2 failures in Pavani's tests**
(`test_ingest.py::test_trace_path_from_symptom_reaches_services`,
`test_poison.py::test_every_variant_poisons_every_case`). They skip when no store exists, but once a
store exists they assume the full one: they pick the first dev OB/SS case, which isn't ingested
here. That's not a code bug. With no store (as in CI): 90 passed, 14 skipped (2026-11-09). With the full store
built per docs/data/DATA_SETUP.md, they should pass. Before opening a PR, either build the full
store or run with `OPSPILOT_STORE_DIR` pointing at an empty folder.

## Who's unblocked

With PR #1 on dev, Adhi and Pavani can read the verifier's interface map and check-definitions
draft there. Once PR #2 merges, Sonika can build the harness's reader for OpsPilot and
BARO-filter verdicts against the verdict record.

Messages to send now:

- **To Sonika (verdict record):** "I've drafted verdict-record schema v1 for your harness: schemas/verdict_record.v1.json, explained in docs/verifier/VERDICT_RECORD.md, with valid/invalid examples in tests/fixtures/verifier/. One record per diagnosis per arm: `arm` is `opspilot` or `baro_filter`, `variant` names an ablation (e.g. `baro_onset`), `verdict` is accept / reject / not_sure (same values as Adhi's judge). Validate with `opspilot.verifier.record.validate_verdict_record`. Two things need you: (1) `score`, which orders accepts on the risk–coverage curve, is null until we agree what it is (Q10); it ties into your metric definitions (0.7). (2) For replay comparisons, ignore `produced_at`. It's in draft PR #2 (https://github.com/Adhithyan245/OpsPilot/pull/2), and you're requested as reviewer; could you review it on GitHub?"

- **To Adhi:** "I've mapped your diagnosis schema and tool interface for the verifier (docs/verifier/verifier_interfaces.md). I can't confirm the field-per-check table in DIAGNOSIS_SCHEMA.md until the team defines checks 1, 2, 3, 5 and 7; the plan only names them. Heads-up: if check 1 ends up comparing cited numbers with stored values, the schema has no structured value field, so that would be a v2 change."
- **To Pavani:** "Thanks for documenting the network-only entities (I10). The verifier will skip them until store v1.1.0. Can you tell me when v1.1.0 lands? Verdict records record the store schema version. Also, once the Gate 0 run on re2-tt-004 is done (D3), can you share the run record with me (outside git) so I can replace my hand-made fixtures?"
- **To the team:** "Recorded decision: PROJECT_PLAN.md and TEAM_PLAN.md are the source of truth for the verifier's checks, the BARO-agreement filter and the router. The proposal PDF is background only. The plan only names checks 1, 2, 3, 5 and 7; we need definitions before task 1.6 (list in docs/verifier/verifier_interfaces.md §6A). Also, PROJECT_PLAN.md still lists OpenRCA 2.0 although D1 cut it."

## Open issues

The questions for Rohit (Q1–Q11) and the plan-vs-code findings (I1–I12) are in
[verifier_interfaces.md §6](verifier_interfaces.md#6-missing-unclear-or-inconsistent). The ones that block the next tasks:

- **Q1–Q3:** checks 1, 2 and 3 are named in the plan but not defined. These block task 1.6.
- **Q7:** the BARO-agreement filter's "agreement" rule and BARO source are undefined, and no BARO code exists. Blocks tasks 1.6 and 1.7, and Gate 1 rule G1a.
- **Q8–Q10:** router mapping, retry count, OpsPilot’s risk–coverage score. The verdict record v1 leaves all three open (not enforced; `score` is null), so answering them needs no schema change unless `score`’s type changes.

## Decisions

| ID | Date | Decision | By |
|---|---|---|---|
| V1 (amended) | 2026-11-08 | **docs/PROJECT_PLAN.md and docs/TEAM_PLAN.md are the source of truth wherever they define something:** checks 1, 2, 3, 4, 5 and 7, the BARO-agreement filter and the router's verdict types. **Where the plans are silent (checks 1, 2, 3, 5 and 7), the proposal's check descriptions are used as a DRAFT only, for the team to confirm:** [check_definitions_draft.md](check_definitions_draft.md). Nothing in that draft is decided until the team confirms it. Anything neither the plans nor the proposal settle stays an open question. | Rohit |
| V1 (original, superseded) | 2026-11-08 | The plans are the source of truth for all verifier definitions; the proposal PDF is background only; gaps are asked, not filled from the proposal. | Rohit ("the team has moved on from the proposal") |
| V2 | 2026-11-08 | Verifier workstream docs live in `docs/verifier/`, following `docs/agent/` and `docs/data/`. | Rohit |

V1 is recorded here as Rohit's workstream decision. If it should bind the whole team, it belongs in
`docs/DECISIONS.md`, which needs team agreement.

## Next step

1. No paid runs from Rohit (2026-11-08); per D3 they run on Pavani's machine. Get the Gate 0 run record for `re2-tt-004` from Pavani and add it next to the hand-made fixtures.
2. Take [check_definitions_draft.md](check_definitions_draft.md) to the team for confirmation (it also covers Q1–Q6 and the check-3 symptom-onset question). Get answers to Q7–Q10.
3. Verdict record: send Sonika the message above. **PR #2 stays draft until Rohit says otherwise.** When he does: mark it ready, get an approving review on GitHub (Sonika or Adhi), then merge into dev. When Q10 is answered, define `score` (a doc change, plus a version bump if its type changes).
4. Prototype checks 1 and 3 on the fixtures (TP week 1), emitting verdict records, then check 2 and the BARO-agreement filter (task 1.6).
