# Handoff: verifier and router workstream (Rohit)

**Last updated:** 2026-11-10 (BARO filter built). Branches:
- `rohit/verdict-config-hash`: merged into dev as PR [Adhithyan245/OpsPilot#5](https://github.com/Adhithyan245/OpsPilot/pull/5) (`5a74e9b`). Done.
- `rohit/baro-filter-impl` (**new, 2026-11-10**): the BARO-agreement filter **built for one case** (task 1.6), in PR [Adhithyan245/OpsPilot#11](https://github.com/Adhithyan245/OpsPilot/pull/11) into dev with **Sonika** requested as reviewer. Branched from `origin/dev` (`79c45c3`); its first commit is the clean squashed plan commit `dfeb258` cherry-picked from `rohit/baro-filter` (no raw case folder name in it). It **supersedes draft PR [Adhithyan245/OpsPilot#6](https://github.com/Adhithyan245/OpsPilot/pull/6)**, which is closed with a link to the new PR and a note that Pavani's two comments there (the raw folder name, the stale "series not ingested" line) were addressed.
- `rohit/baro-filter`: the plan only (PR #6, closed as superseded). Squashed and force-pushed 2026-11-10 (`dfeb258`) to drop a raw case folder name Pavani flagged. Keep the branch; nothing new goes on it.
- `rohit/mmbaro-inputs`: merged into dev as PR [Adhithyan245/OpsPilot#7](https://github.com/Adhithyan245/OpsPilot/pull/7) (`79c45c3`). Done.
- `rohit/config-hash-followups`: merged into dev as PR [Adhithyan245/OpsPilot#8](https://github.com/Adhithyan245/OpsPilot/pull/8) (`7a7a46e`): cached `config_hash()`, fixture-hash script `python -m opspilot.verifier.fixture_hashes`. Done; merged into `rohit/baro-filter-impl` 2026-11-10.
- `rohit/mmbaro-d6-notes` (PR [Adhithyan245/OpsPilot#9](https://github.com/Adhithyan245/OpsPilot/pull/9)): open. Both touch this handoff, and #8 the fixture hashes, so expect conflicts with the BARO filter PR; whichever merges later keeps both sides.
- `rohit/verdict-schema-v1.1`: merged into dev as PR [Adhithyan245/OpsPilot#3](https://github.com/Adhithyan245/OpsPilot/pull/3). Done.

Read this first if you are picking up the verifier work. The technical map of everything the
verifier depends on is [verifier_interfaces.md](verifier_interfaces.md).

## Status

| Item | State |
|---|---|
| Interface mapping (schema, tools, store, plan definitions) | **Done:** [verifier_interfaces.md](verifier_interfaces.md) |
| Check definitions | **DRAFT, awaiting team confirmation:** [check_definitions_draft.md](check_definitions_draft.md) (checks 1, 2, 3, 4, 5, 7; proposal wording where the plans are silent, per amended V1). No check code |
| Local setup (venv, tests, one dev case ingested) | Done on Rohit's machine; `re2-tt-004` ingested in 7.1 s. 2026-11-09 on `rohit/verdict-config-hash` with an empty store: `pytest -q` → 128 passed, 14 skipped |
| One real diagnosis on a dev case | **Not run yet.** Checked 2026-11-08: no stored sweep diagnoses exist (no `data/runs/` locally, nothing in git on `origin/dev` or `origin/main`; docs/agent/README.md says tasks 0.6 and 1.4 have "not yet run on a real case"). Per decision D3 (2026-11-09, docs/DECISIONS.md), the Gate 0 run on `re2-tt-004` and the sweep run on **Pavani's machine** (docs/agent/RUNBOOK.md); run records stay under her `data/` and aren't committed |
| Test fixtures for the verifier | **Done, hand-made:** three diagnoses for `re2-tt-004` in `tests/fixtures/verifier/` (correct, wrong service, nonexistent evidence ID), checked by `tests/test_verifier_fixtures.py`. **They are hand-written, not agent output. Replace them with real run records once the Gate 0 run exists (task 0.6, on Pavani's machine per D3).** |
| Verdict-record schema v1.0.0 (task 0.4) | **On dev** (PR [#2](https://github.com/Adhithyan245/OpsPilot/pull/2), approved by Sonika on GitHub, merge `06089c1`) |
| Verdict-record schema v1.1.0 (Sonika's PR #2 follow-ups) | **On dev** (PR [#3](https://github.com/Adhithyan245/OpsPilot/pull/3), merge `1fb9587`, 2026-11-09 23:41 UTC). **Merged before Sonika's review; she approved after the merge** (23:47 UTC), with follow-ups 1–3 (see Open issues). `score` = pass count (V3, answers Q10); `retries` replaced by `router` + `diagnosis.previous_run_id` (one record per attempt); joinable fixture set `tests/fixtures/verifier/joinable/re2-tt-004/`; **`checks[]` lists every check configured for the arm** (rule 9, Sonika's rule; `configs/verifier.toml [checks]`). `tests/test_verdict_record.py`: 62 passing. **`rfc3339-validator` not added yet** (see Open issues) |
| Config-hash follow-ups (Sonika's PR #5 items 1 and 3) | **In PR [#8](https://github.com/Adhithyan245/OpsPilot/pull/8) from `rohit/config-hash-followups`, Sonika requested.** (1) `config_hash()` is cached by resolved path and `st_mtime_ns` (`_hash_cached`, same pattern as `configured_checks()`). (3) `python -m opspilot.verifier.fixture_hashes` rewrites the hash in every fixture under `tests/fixtures/verifier/` (`--check` lists stale files, exit 1); note on when to run it in `tests/fixtures/verifier/README.md` and VERDICT_RECORD.md. New tests: cache hit/invalidation, committed fixtures not stale, regeneration on a temp copy. Empty store: 133 passed, 17 skipped |
| Config-hash check (Sonika's PR #3 follow-up 1) | **On dev:** PR #5, approved by Sonika, merged 2026-11-10 (`5a74e9b`). Her three non-blocking follow-ups are under Open issues. Validator rule 10: `versions.verifier_config_sha256` must equal `config_hash()` of the config the record is validated against; an all-zero or mismatched hash fails. Tests in `tests/test_verdict_record.py` (all-zero, mismatched, fixtures carry the committed hash). No schema change: the JSON Schema already required 64 hex chars, so v1.1.0 stays |
| Joinable fixture set for the harness | **Done, hand-made:** two agent runs, one judge run and three verdict records for `re2-tt-004`, consistent with each other and checked by tests. Placeholder IDs; illustrative results |
| Checks 1–3 prototype (task 1.6) | Not started. Blocked on the definitions (Q1–Q3) |
| BARO-agreement filter (task 1.6) | **Built for one case, in PR [Adhithyan245/OpsPilot#11](https://github.com/Adhithyan245/OpsPilot/pull/11)** (2026-11-10). `src/opspilot/verifier/baro.py` (BARO ranking, saved ranking, ranker output), `baro_filter.py` (`baro_agreement` check → `baro_filter` verdict record v1.1.0), CLI `python -m opspilot.verifier baro`, `tests/test_baro_filter.py`. **Every choice is PROVISIONAL and in `configs/verifier.toml`** (`[baro]`, `[baro.valid_services]`, `[service_aliases]`): Q7 (a)–(c), the window, tie-break, top-tie rule, DB folding, verdict map, the valid-service rule (pinned copy of Sonika's D-7 rule in `configs/eval.toml`; refuses to run if they differ), alias copy. Run on **`re2-tt-004` only**, with hand-made diagnoses: correct → pass/accept, wrong_service → fail/reject. Details and departures from the plan: [baro_filter_plan.md §0](baro_filter_plan.md#0-what-was-built-2026-11-10). **Pilot (task 1.7) and any multi-case run blocked until D4 is signed off** (rule V4) |
| Sonika's BARO ranker format (`schemas/ranker_output.v1.json`, `sonika/week1`, PR #4, **not on dev**) | **Produced** for `re2-tt-004` (`data/baro/<hash12>/re2-tt-004.ranker_output.json`). Follows her v1.0.0 exactly; validated against her schema on both `sonika/week1` and `sonika/harness` and through her `ranker_rows` adapter (from a read-only export in a scratch folder; nothing of hers is imported or committed here). The schema test in `tests/test_baro_filter.py` **skips on dev** until her schema is there. Unscored services are `score: null` at the end of `ranked`, because her schema requires it; **her preference for a separate `unscored` list is an open point for her** (see Open issues). My 2026-11-09 review reply: not sent yet |
| Multi-source BARO inputs (Must-tier arm; sync agenda item 43) | **Written up 2026-11-09:** [mmbaro_inputs.md](mmbaro_inputs.md), from reading RCAEval 1.12.0 (`baro.py`, plus `main.py` at tag 1.12.0) and inspecting `re2-tt-004` only. `mmbaro` reads `simple_metrics.csv`, `logts.csv`, `tracets_err.csv`, `tracets_lat.csv`. **RE3 has none of the three series files** (all 90 cases; our zips match Zenodo), so upstream `mmbaro` can't run on RE3 (decision D-1). **Store side done:** Pavani added the tables in store v1.1.0 (`b0a13c9`); on re2-tt-004 they rebuild all four inputs exactly (checked 2026-11-10). Option A (keep scores, verify against upstream order) proposed for the ranker output. **`mmbaro` itself not run** (running the downloaded package was blocked in the session) |
| Checks 4, 5, 7, router, audit/replay (tasks 2.1–2.4) | Not started (Stage 2, after Gate 1) |

## What's on dev

- **PR [#1](https://github.com/Adhithyan245/OpsPilot/pull/1)** (`rohit/setup`): merged into dev
  2026-11-09 with a merge commit (`4760570`). It brought these docs (interface map, check-definitions
  draft, this handoff), the hand-made fixtures and `tests/test_verifier_fixtures.py`.
- **PR [#2](https://github.com/Adhithyan245/OpsPilot/pull/2)** (`rohit/verdict-schema`): verdict-record
  schema v1.0.0, approved by Sonika on GitHub with follow-ups, merged 2026-11-09 (`06089c1`).
- **PR [#3](https://github.com/Adhithyan245/OpsPilot/pull/3)** (`rohit/verdict-schema-v1.1`):
  verdict-record v1.1.0, merged 2026-11-09 23:41 UTC (`1fb9587`) by RohitAradhya247. **It was merged
  before any approving review**; Sonika approved on GitHub afterwards (23:47 UTC). Her approval is on
  record, but for rule 8 future PRs wait for the approval before merging.
- **PR [#7](https://github.com/Adhithyan245/OpsPilot/pull/7)** (`rohit/mmbaro-inputs`): `docs/verifier/mmbaro_inputs.md`, merged 2026-11-10 (`79c45c3`).
- **PR [#8](https://github.com/Adhithyan245/OpsPilot/pull/8)** (`rohit/config-hash-followups`): cached `config_hash()` and the fixture-hash script, merged 2026-11-10 (`7a7a46e`).
- **Not on dev yet:** the BARO-agreement filter (plan + code, PR [Adhithyan245/OpsPilot#11](https://github.com/Adhithyan245/OpsPilot/pull/11); supersedes PR #6, closed) and PR #9 (D-6 notes). `router/` and `audit/` are still empty `__init__.py` files.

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
pip install -e ".[dev,baro]" && pytest -q     # the baro extra pulls RCAEval==1.12.0 + scikit-learn
# Ingest one dev case from the RCAEval zips (free, ~10 s). Zips are in ~/Downloads on Rohit's machine.
OPSPILOT_RAW_DIR=~/Downloads python -m opspilot.ingest ingest --case-id re2-tt-004 --workers 1
# BARO ranking + ranker output + BARO-agreement verdict for ONE dev case (free, ~1 s):
python -m opspilot.verifier baro --case re2-tt-004 \
    --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json --run-id handmade-correct --model-id handmade-fixture
# or from an agent run record: --run <agent_run.json> [--previous-run-id <id> for attempt > 1]
# Until Sonika's configs/eval.toml is on dev, add --eval-config <copy of hers>, e.g. from
#   git show origin/sonika/harness:configs/eval.toml > /tmp/eval.toml
# Outputs: data/baro/<config_sha256[:12]>/ (git-ignored)
# After editing configs/verifier.toml: refresh the config hash in the verdict-record fixtures
python -m opspilot.verifier.fixture_hashes
```

The BARO CLI takes exactly one `--case`. Don't loop it over cases: multi-case runs wait for D4 and
Sonika's `load_reserved_case_ids()` (rule V4).

Exploring the evidence (free) and getting a diagnosis (paid) are covered in sections 2 and 4 of
[verifier_interfaces.md](verifier_interfaces.md). Use dev cases only. `re2-tt-001` is a **test**
case: don't use it.

## Interfaces I own

| Interface | State | Used by |
|---|---|---|
| Verdict record | **v1.0.0 on dev; v1.1.0 in draft PR.** `schemas/verdict_record.v1.json`; `opspilot.verifier.record.VerdictRecord` and `validate_verdict_record`; doc [VERDICT_RECORD.md](VERDICT_RECORD.md). v1.1.0 fields (`checks` = every check configured for the arm): `arm` (`opspilot` / `baro_filter`), optional `variant` (e.g. `baro_onset`), `diagnosis` (`run_id`, `attempt`, `model_id`, `previous_run_id`), `verdict`, `score` (pass count), `checks` (incl. `baro_agreement` for the filter), `missing_evidence` union, `router` (`action`, `feedback`), `versions` (incl. config hash), `produced_at`. **One record per attempt** | Sonika |
| `configs/verifier.toml` (file name confirmed by Rohit, settles Q11's name part) | `[checks]` (PR #3) plus, on the BARO filter PR, **`[baro]`, `[baro.valid_services]` and `[service_aliases]`**, all provisional with source comments. No tuned thresholds yet (task 2.9). Its parsed-content SHA-256 goes into every verdict record and ranker output; **hash on the BARO filter branch `801b5f15…`** (dev: `56fcc0fa…`). The hand-made fixtures carry the new hash | Sonika (via the hash) |
| BARO ranker output (producer; format is Sonika's) | `opspilot.verifier.baro.to_ranker_output`, her `ranker_output.v1.json` v1.0.0. `ranker_version` = `opspilot.verifier.baro.RANKER_VERSION` (`0.1.0`); `run_id` = `{ranker}-{variant or "main"}-{case_id}-{config hash[:12]}` (`ranker_run_id()`, built from the record's own `ranker` and `variant`, so `baro` / `baro_multisource` and main / `baro_onset` never collide; e.g. `baro-main-re2-tt-004-<hash12>`) | Sonika |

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

Rule 9 (Rohit, 2026-11-09, Sonika's rule from docs/eval/metrics.md §8 on `sonika/week1`): `checks[]`
lists exactly the checks in `configs/verifier.toml [checks]` for the arm, in that order, with
`abstain` when a check can't run, so the pass-count score is comparable across records. Kept
inside v1.1.0 (no new version) because v1.1.0 isn't on dev yet and no records exist. The lists live
in the config, so they're covered by the config hash. Validate a record against the config it was
made with: `validate_verdict_record(rec, config_path=...)`.

### Tests and a partial store

With only `re2-tt-004` ingested, `pytest -q` gives **2 failures in Pavani's tests**
(`test_ingest.py::test_trace_path_from_symptom_reaches_services`,
`test_poison.py::test_every_variant_poisons_every_case`). They skip when no store exists, but once a
store exists they assume the full one: they pick the first dev OB/SS case, which isn't ingested
here. That's not a code bug. With no store (as in CI): 133 passed, 17 skipped (2026-11-10, `rohit/config-hash-followups`). With the full store
built per docs/data/DATA_SETUP.md, they should pass. Before opening a PR, either build the full
store or run with `OPSPILOT_STORE_DIR` pointing at an empty folder.

## Who's unblocked

- **Sonika** can build the harness's reader against verdict record v1.1.0 (on dev since PR #3), test
  it end to end on the joinable set and use `score` for ordering. Since PR #5,
  `validate_verdict_record` also rejects a record whose config hash doesn't match.
- **Adhi and Pavani** can read the verifier's interface map and check-definitions draft on dev.
- **Sonika** (once the BARO filter PR merges) can read real `baro_filter` verdict records and a real
  `baro` ranker output for `re2-tt-004`, and test her ranker adapter and the BARO arm's AC@k on it.

Messages to send now:

- **To Sonika (BARO filter PR, reviewer):** "The BARO-agreement filter is in the PR from rohit/baro-filter-impl, and you're requested as reviewer. Run on re2-tt-004 only (no other case until D4 is signed off). It writes a baro_filter verdict record (v1.1.0, one baro_agreement check) and BARO's full ranking in your ranker_output v1.0.0 format. The output passes your schema on sonika/week1 and on sonika/harness, and your ranker_rows adapter accepts it (68 services, none unscored). Every choice is provisional and in configs/verifier.toml, including score rounding to 10 significant digits before the tie-break (so float near-ties sort by name). Valid services follow your D-7 rule exactly (cases.services minus loadgenerator for RE2), and ranked must equal them exactly. Open points for you: (1) unscored services: your schema still requires them in ranked with score null, so that's what I write; you mentioned preferring a separate `unscored` list with ranked holding scored services only. If you change the schema I'll switch (only to_ranker_output changes). (2) Agent runs that didn't submit get no baro_filter record; how should the harness count them? (3) Your schema is on PR #4, not on dev, so the schema test skips on dev until it merges. (4) The config hash changes to 801b5f15… (fixtures updated). (5) D-7: [baro.valid_services] is a pinned copy of your eval.toml rule (source = cases.services, exclude RE2 = [loadgenerator]); the wrapper refuses to run if they differ. Since neither your eval.toml nor your helper is on dev, it reads eval.toml directly (or --eval-config) and will switch to your helper once it lands. On re2-tt-004 my 68 valid services equal your valid_services_by_case()."
- **To the team (Q7):** "The BARO-agreement filter is built with the Q7 draft answers as provisional settings in configs/verifier.toml: top-1 exact match, single-source BARO, RCAEval 1.12.0, ±10 min window, ties at the top abstain, no DB-container folding. Changing any of them is a config edit, not code, and the config hash keeps the results apart. Still needs your confirmation before the pilot (task 1.7), which also waits for D4."
- **To Sonika (PR #5 follow-ups), PR #8 merged:** "Your follow-ups 1 and 3 from PR #5 are in PR #8 (rohit/config-hash-followups), and you're requested as reviewer. (1) config_hash() is now cached by path and modification time, like configured_checks(). (3) python -m opspilot.verifier.fixture_hashes rewrites the config hash in every verdict-record fixture after configs/verifier.toml changes (--check just lists stale ones); the fixtures README says when to run it. A test also fails if the committed fixtures go stale. Item 2 (where old configs live for replay) stays with task 2.4. PR #6 is caught up with dev too, still a draft."

- **To Sonika (config-hash PR):** "Follow-up 1 is in the PR from rohit/verdict-config-hash, and you're requested as reviewer. validate_verdict_record now checks versions.verifier_config_sha256 against config_hash() of the config it validates with (rule 10), so an all-zero or mismatched hash fails, even when the [checks] lists match. Tests cover both cases. 2 (replay directory) goes in with task 2.4; 3 (rfc3339-validator) once Adhi's test fix is on dev. Also: PR #3 was merged before your review; sorry, I'll wait for your approval next time."

- **To Sonika (v1.1), sent, PR #3 merged:** "Your follow-ups 1, 2 and 5 are in the draft PR 'Verifier: verdict-record v1.1', and you're requested as reviewer. (1) `score` is now required on every record: the number of checks with status pass. Your ordering (verdict, then score, then root_cause.confidence) is documented in docs/verifier/VERDICT_RECORD.md; confidence comes from joining diagnosis.run_id to the agent run record. (2) One record per attempt: `retries` is gone; each record has `router.action` (final / sent_back), `router.feedback`, and `diagnosis.previous_run_id`. First pass = attempt 1; final = action final. (5) Joinable set for re2-tt-004 in tests/fixtures/verifier/joinable/: two agent runs, one judge run, three verdict records, all hand-made with placeholder IDs and illustrative results. (4) rfc3339-validator waits for a fix from Adhi (it breaks one of his tests); until then date-time format checking is off. Your point 3 (replays in a separate directory, de-dupe key) is noted for the audit/replay task, and I'll produce the BARO ranker output (6) once you send the format."
- **To Sonika (rule 9):** "Your §8 point is in PR #3: checks[] now always lists every check configured for the arm (configs/verifier.toml [checks]: opspilot = check1–3 for Stage 1, baro_filter = baro_agreement), with abstain when a check can't run. The validator enforces it, so `score` is comparable across records with the same config hash. When checks 4, 5 and 7 are added the hash changes, so compare curves within one hash. That closes your §11 item 'fixed check set per record, or a normalised score'."
- **To Sonika (ranker format):** the review reply drafted 2026-11-09 (in Rohit's chat, not in the repo).
- **To the team (Q7, BARO filter):** "Draft answers for the BARO-agreement filter, for confirmation: (a) agreement = BARO's top-1 service equals the diagnosis's root_cause.service; (b) single-source BARO on simple_metrics, with multi-source BARO as its own arm; (c) RCAEval's own baro() from PyPI, pinned to 1.12.0. It runs offline, costs nothing and takes about 0.2 s per case. Five smaller questions are in docs/verifier/baro_filter_plan.md §1 (DB containers like ts-order-mongo, network-only diagnoses, top-score ties, the ±10 min window, and the fact that this BARO has no change-point onset, which affects the BARO-onset ablation in task 3.3)."
- **To Pavani (multi-source BARO):** "Thanks for store v1.1.0. I re-ingested re2-tt-004 and log_template_counts, trace_op_series and simple_metrics_columns rebuild logts.csv, both tracets files and the simple_metrics header order exactly, so the mmbaro wrapper can read the store alone. docs/verifier/mmbaro_inputs.md (draft PR #7) is updated. Thanks also for confirming D-6 (match on column_name, map through your aliased service column); it's recorded in the doc. Still open for the team: RE3 has no series (D-1) and poisoned variants (D-4)."
- **To Sonika (D4):** "I'll hold the BARO pilot until D4 is signed off, then draw the pilot cases only from non-reserved groups and check every multi-case run against splits/reserved_remeasure.json. One heads-up: my hand-made fixtures and BARO probes all use re2-tt-004. Its group isn't one of the 6 outside the sweep, but it could come up in the seeded draw of the other ~4. If it does, I'll move my fixtures to another case. Could you tell me once the file exists?"
- **To Adhi (rfc3339):** Rohit is messaging him directly (2026-11-09) about `test_review_fixes_semantic_rules[timezone]`; see Open issues.

- **To Adhi:** "I've mapped your diagnosis schema and tool interface for the verifier (docs/verifier/verifier_interfaces.md). I can't confirm the field-per-check table in DIAGNOSIS_SCHEMA.md until the team defines checks 1, 2, 3, 5 and 7; the plan only names them. Heads-up: if check 1 ends up comparing cited numbers with stored values, the schema has no structured value field, so that would be a v2 change."
- **To Pavani:** "Thanks for the network_group fix (I10). Once the Gate 0 run on re2-tt-004 is done (D3), can you share the run record with me (outside git) so I can replace my hand-made fixtures?"
- **To the team:** "Recorded decision: PROJECT_PLAN.md and TEAM_PLAN.md are the source of truth for the verifier's checks, the BARO-agreement filter and the router. The proposal PDF is background only. The plan only names checks 1, 2, 3, 5 and 7; we need definitions before task 1.6 (list in docs/verifier/verifier_interfaces.md §6A). Also, PROJECT_PLAN.md still lists OpenRCA 2.0 although D1 cut it."

## Open issues

- **BARO filter PR [Adhithyan245/OpsPilot#11](https://github.com/Adhithyan245/OpsPilot/pull/11) (2026-11-10), open points:**
  - **Unscored services in the ranker output.** Sonika prefers a separate `unscored` list with `ranked` holding scored services only. Her schema (`sonika/week1` `1f5d2e3`) still requires every valid service in `ranked`, with `score: null` last, and forbids extra top-level fields, so the build follows the schema. If she changes it, only `to_ranker_output` changes (and `RANKER_VERSION`).
  - **Her schema isn't on dev** (PR #4). The conformance test skips on dev. Re-check once it merges, and against any later version.
  - **D-7 pin (valid services).** `[baro.valid_services]` (`source = "cases.services"`, `exclude = { RE2 = ["loadgenerator"], RE3 = [] }`) is a pinned copy of Sonika's `configs/eval.toml [valid_services]` (provisional, pending Pavani and team sign-off). The wrapper refuses to run if they differ. **Her `eval.toml` and helper aren't on dev**, so the wrapper reads `configs/eval.toml` directly, refuses when it's missing, and takes `--eval-config <copy>` meanwhile (the re2-tt-004 run used `git show f032123:configs/eval.toml`). **TODO once her helper is on dev:** replace `eval_valid_services_exclude()` in `baro.py` with her function, and drop `--eval-config`. If D-7 changes, update both files together and bump `RANKER_VERSION`.
  - **CI doesn't install the `baro` extra** (`.github/workflows/tests.yml` installs `.[dev]` only), so the tests that call RCAEval skip in CI; the pure-logic tests still run. Adding `,baro` there is a team decision (the workflow isn't mine).
  - **Float near-ties: handled by rounding.** Scores are rounded to `[baro].score_significant_digits` (10, provisional) before the tie-break, so the 12 near-equal pairs on `re2-tt-004` now tie and sort by name. 13 tie groups after rounding (the plan said 10; neither 7 nor 13 matches it). The raw score is kept as `score_raw`. Two scores either side of a rounding boundary can still round apart. `RANKER_VERSION` 0.3.0.
  - **No golden raw-zip test.** It would need `ingest.catalog.load_catalog()`, which parses every folder name in the zip, test cases included (rule 7.1). Equality was checked once, on 2026-11-09.
  - **Non-submitted agent runs** get no `baro_filter` record. How the harness counts them is open for Sonika.
  - **The filter accepts a diagnosis that cites a nonexistent evidence ID** (`agent_run.a1`, root cause `ts-order-service`). That's expected: the filter only compares the top-1 service, and citation checks are OpsPilot's job (check 1). Worth keeping as a concrete example for the core-question comparison.
- **Raw folder name in old PR #6 commits (2026-11-10).** The pre-squash commits of `rohit/baro-filter` (`459f6d2`, `b2e444f`, `1bc3ce3`) named a raw case folder. They're gone from the branch, but GitHub keeps force-pushed commits reachable by SHA. Removing them for good needs GitHub Support. A local backup branch `backup/baro-filter-pre-squash` exists on Rohit's machine; delete it once the squash is confirmed. The new branch carries only `dfeb258`.
- **`labels/dev_labels.csv` raw folder-path column:** Pavani is keeping it (`raw_key`; same format as the sealed test file, ignored by Sonika's harness). Closed.

The questions for Rohit (Q1–Q11) and the plan-vs-code findings (I1–I12) are in
[verifier_interfaces.md §6](verifier_interfaces.md#6-missing-unclear-or-inconsistent). The ones that block the next tasks:

- **Q1–Q3:** checks 1, 2 and 3 are named in the plan but not defined. These block task 1.6.
- **Q7:** DRAFT answers in `docs/verifier/baro_filter_plan.md` §1 (on `rohit/baro-filter`), pending team confirmation, plus sub-questions Q7d–Q7h (DB containers, network-only diagnoses, top ties, window, no change-point onset). Blocks tasks 1.6 and 1.7, and Gate 1 rule G1a, until confirmed.
- **Multi-source BARO arm:** inputs in [mmbaro_inputs.md](mmbaro_inputs.md). Open: D-1 (RE3 has no series files: RE2-only, error, derive with `rcaeval-convert`, or metrics-only), D-2 (scored vs rank-only output; needs Sonika), D-3 (`-db` folding, links to Q7d), D-4 (poisoned variants), D-7 (`valid_services` after v1.1.0; Sonika). D-5 done (store v1.1.0). **D-6 decided 2026-11-10** (Pavani confirmed): trace names in mmbaro's `ranks` are matched on `trace_op_series.column_name` (raw) and mapped to a service through `trace_op_series.service` (alias applied, `frontendservice` → `frontend`). OB `health` and `traceservice` trace columns are never in `cases.services` (Pavani: 0 of 90 RE2-OB cases), so the valid-services filter drops them. Not yet run on re2-tt-004. **Task 3.3:** RCAEval's `baro()` produces no onset (Q7h).
- **Local venv:** `import opspilot` fails on Python 3.14 because macOS set the `hidden` flag on `.venv/lib/python3.14/site-packages/__editable__.opspilot-0.0.1.pth`, and Python 3.14 skips hidden `.pth` files. Workaround `PYTHONPATH=src`; fix `chflags nohidden <that file>`.
- **Q8–Q9:** router mapping and retry count. The verdict record leaves both unenforced, so answering them needs no schema change.
- **Q10: answered** (V3, 2026-11-09).
- **Sonika's PR #3 follow-ups (approval 2026-11-09):** (1) config hash checked against the config: **done**, PR from `rohit/verdict-config-hash` (rule 10). (2) **Replay directory, task 2.4:** the replay location (her R4) is only documented; name the directory when replay is built (see "Notes for later tasks"). (3) **`rfc3339-validator`:** add it to `pyproject.toml` once Adhi's test fix is on dev; her ranker schema relies on it too (see the date-time item below). (4) the catch-up merge with dev's sweep-guard commit `e36b1f6` was already in PR #3's merge.
- **Sonika's PR #5 follow-ups (approved 2026-11-10; non-blocking):**
  1. **Cache `config_hash()` by file modification time: done** in PR #8 (`rohit/config-hash-followups`) (`_hash_cached`, keyed on resolved path and `st_mtime_ns`, like `_checks_cached`).
  2. **Record where old config versions are kept for replay** (part of her R4, task 2.4). A record's `verifier_config_sha256` only helps a replay if the config that produced it can still be found.
  3. **Fixture-hash regeneration: done** in the same PR. `python -m opspilot.verifier.fixture_hashes` (`--check` to list only); when to run it is in `tests/fixtures/verifier/README.md`. It rewrites only the hash; a `[checks]` change still needs the records' `checks[]` edited by hand (rule 9).
- **Stray revert branch: deleted 2026-11-09.** `origin/revert-3-rohit/verdict-schema-v1.1` (commit `03d0e4a`, a GitHub Revert-button branch for PR #3, created 23:47 UTC under RohitAradhya247) had no PR and was not merged. Rohit confirmed it was unintended and deleted it. dev still has v1.1.0.
- **Date-time format checking is off** until Adhi's fix lands. jsonschema checks `format: date-time` only if `rfc3339-validator` is installed, and it isn't a dependency. Adding it makes `tests/test_agent.py::test_review_fixes_semantic_rules[<lambda>-timezone]` fail: a missing timezone in `onset_ts` is then caught by the schema layer, `validate_diagnosis` stops before its semantic check, and the error no longer says "timezone" (the agent also gets that vaguer message). Adhi's tests were not silently skipping date-time validation: his semantic layer (`_is_utc_iso`) covers it. `produced_at` in verdict records is checked by Pydantic regardless. **Add `rfc3339-validator` to `pyproject.toml` once Adhi's fix is on dev** (Sonika's item 4), then rerun the suite: `test_produced_at_must_be_utc` already accepts either layer's message.
- **Reserved dev groups (D4, rule V4):** no BARO pilot runs until the team signs off D4 (docs/eval/sync_agenda.md on `sonika/week1`). Once drawn (proposed file `splits/reserved_remeasure.json`, case IDs only, not created yet), nothing is run, inspected or tuned on those groups when building or strengthening checks, and every multi-case run is checked against the file first. **How, once available:** after the sync on Wednesday 2026-11-11, Sonika adds `load_reserved_case_ids()` in `src/opspilot/eval/`, reading `splits/reserved_remeasure.json` with a hash check. Every verifier or BARO script that runs on more than one case calls it first and raises if any of its cases is in the list. **Not written yet, on purpose:** that call waits until her helper is on dev (checked 2026-11-09: not on dev or `sonika/week1`). Until then, no multi-case verifier or BARO script is written or run. **Risk:** `re2-tt-004` (fixtures, BARO probes) is in a sweep group, so it can only be reserved through the seeded draw of ~4 extra groups. If it is, the fixtures move to another dev case.
- **I10 / store v1.1.0 (on dev, `b0a13c9`): what changes for the verifier.** `ts` (TT), `front`/`session`/`queue` (SS) and `loadgenerator` in **RE3 only** now have `entity_type = 'network_group'` and are out of `cases.services`. `loadgenerator` **stays** in RE2 `services` (it's a real pod there), and `frontend-external`, `PassthroughCluster`, `InboundPassthroughClusterIpv4`, `istio-init` and a few cross-system containers stay too (STORE_SCHEMA.md "Other non-service entities").
  - **Verifier code (`src/opspilot/verifier`, `router`, `audit`): nothing to change.** It has no list of these names (checked 2026-11-10).
  - **PR #6, `baro_filter_plan.md` (not edited yet): can be simplified.** The hard-coded removal of `ts, front, session, queue, loadgenerator` (§1 (a), §5 line "Let `top1`…") and the `network_only_entities` config key (§5) can become "keep BARO entities that are in `cases.services`". No name list in code or config, and the store's `entity_type` can fill the saved ranking's `network_only` flag (§6). Q7e's premise ("`ts` is in `cases.services`") is out of date: a diagnosis naming `ts` still fails agreement, because `ts` can never be BARO's filtered top-1. **Not fully name-free:** if `loadgenerator` must never count as an answer in RE2, or the other non-service entities above must be dropped, that's a `valid_services` rule (D-7), not something the store now does. The plan's line about verdict record v1.1.0 being "draft PR #3, not on dev" is stale too.
  - **Sonika's side (`sonika/week1`):** `metrics.md` §2/§10 and `schemas/ranker_output.v1.json` hard-code the five names. After v1.1.0, four of them are redundant but harmless; `loadgenerator` still matters for RE2; the other non-service entities are not excluded at all (D-7 in mmbaro_inputs.md).

### Notes for later tasks (from Sonika's PR #2 review)

- **Audit log and replay (task 2.4):** write replayed verdict records to a **separate directory** from the originals. The harness de-duplicates on `(case_id, arm, variant, diagnosis.run_id, diagnosis.attempt)` and **errors on duplicates**, so a replay next to its original breaks it. Replay comparisons ignore `produced_at`.
- **BARO ranker output (item 6):** Sonika's format is `schemas/ranker_output.v1.json` on `sonika/week1` (not on dev). Rohit produces it from the saved per-case ranking (baro_filter_plan.md §6). Review reply drafted 2026-11-09; the BARO step's output should follow her answer.

## Decisions

| ID | Date | Decision | By |
|---|---|---|---|
| V1 (amended) | 2026-11-08 | **docs/PROJECT_PLAN.md and docs/TEAM_PLAN.md are the source of truth wherever they define something:** checks 1, 2, 3, 4, 5 and 7, the BARO-agreement filter and the router's verdict types. **Where the plans are silent (checks 1, 2, 3, 5 and 7), the proposal's check descriptions are used as a DRAFT only, for the team to confirm:** [check_definitions_draft.md](check_definitions_draft.md). Nothing in that draft is decided until the team confirms it. Anything neither the plans nor the proposal settle stays an open question. | Rohit |
| V1 (original, superseded) | 2026-11-08 | The plans are the source of truth for all verifier definitions; the proposal PDF is background only; gaps are asked, not filled from the proposal. | Rohit ("the team has moved on from the proposal") |
| V2 | 2026-11-08 | Verifier workstream docs live in `docs/verifier/`, following `docs/agent/` and `docs/data/`. | Rohit |
| V4 | 2026-11-09 | **No BARO pilot runs (task 1.7) until the team signs off D4.** Once the reserved dev groups are defined, the verifier workstream never runs, inspects or tunes anything on them when building or strengthening checks. If a reserved-groups file exists, every multi-case run is checked against it first: every verifier or BARO script that runs on more than one case calls Sonika's `load_reserved_case_ids()` (`src/opspilot/eval/`, due after 2026-11-11) first and raises on any reserved case. That code waits until her helper is on dev. Also in Rohit's local instructions. | Rohit |
| V3 | 2026-11-09 | **Answers Q10.** Every verdict record carries `score` = number of checks with status `pass` (integer 0..N, never null). The harness orders records by verdict (accept > not_sure > reject), then `score`, then the diagnosis's `root_cause.confidence`. In verdict record v1.1.0. | Sonika (PR #2 review), agreed by Rohit |
| D-6 (mmbaro) | 2026-11-10 | **Multi-source BARO trace columns:** match each trace name in `mmbaro`'s `ranks` on `trace_op_series.column_name` (raw), then map it to a service through `trace_op_series.service`, which has the `configs/ingest.toml` alias applied (`frontendservice` → `frontend`). Departs from RCAEval's own name rule for trace columns only. See [mmbaro_inputs.md](mmbaro_inputs.md) §5 step 3 | Rohit proposed, Pavani confirmed |

V1–V4 are recorded here as verifier-workstream decisions (V3 agreed with Sonika, the verdict
record's consumer). If one should bind the whole team, it belongs in `docs/DECISIONS.md`, which needs
team agreement.

## Next step

1. **BARO filter PR [Adhithyan245/OpsPilot#11](https://github.com/Adhithyan245/OpsPilot/pull/11):** wait for Sonika's review and approval on GitHub before merging (rule 8). Send her and the team the messages above.
2. Get Q7 confirmed by the team. Changing any answer means editing `configs/verifier.toml`, running `python -m opspilot.verifier.fixture_hashes`, and re-running the one case. The pilot (task 1.7) waits for D4 sign-off, then the reserved draw, then Sonika's `load_reserved_case_ids()` on dev. Only then add a multi-case BARO command, which calls it first and raises on any reserved case.
3. No paid runs from Rohit (2026-11-08); per D3 they run on Pavani's machine. Get the Gate 0 run record for `re2-tt-004` from Pavani and run the filter on it (`--run`), next to the hand-made fixtures.
4. Take [check_definitions_draft.md](check_definitions_draft.md) to the team for confirmation (Q1–Q6). Then prototype checks 1–3 (task 1.6); every record lists check1–3 (rule 9).
5. Multi-source BARO: take D-1, D-2 and D-7 from mmbaro_inputs.md §6 to the sync. Its wrapper can reuse `[service_aliases]` and `[baro.valid_services]` from this PR.
6. After Adhi's date-time fix is on dev, add `rfc3339-validator` to `pyproject.toml` (Sonika's follow-up 3).
