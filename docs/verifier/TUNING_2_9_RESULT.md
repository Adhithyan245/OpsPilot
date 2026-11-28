# Task 2.9 tuning result (Stage A, main arm)

**Result: no candidate.** No setting in the pre-committed grid beats the reference (the current config) under the
pre-committed selection rule. Every tuned value stays **unset**, which is the current behaviour:
`persistence_unit` for checks 2, 3 and 5 is absent (the detector default, `"points"`), the shared
`persistence_duration_s` is absent, and `[check5] verify_claims` is absent (off). D5 records these as
"confirmed unset". They stay PROVISIONAL until M2.

The design and the fixed grid are in [TUNING_2_9_PLAN.md](TUNING_2_9_PLAN.md) (section 5). The grid, the selection
rule, both T candidates with their reasons, the case-list hash and the config hash were committed in `1c2a828`,
before any run.

## Inputs

| item | value |
|---|---|
| Run | 2026-11-27 UTC, report `data/verifier/tuning/20261127T021726Z.json` (local; `data/` is never committed) |
| Report SHA-256 | `d4c7244b1b75bb09d413f09e0e346a08bc8dd3ad494a7d59d13eba29439ccd07` (a copy sits in the main checkout's `data/verifier/tuning/`) |
| Case list | `configs/tuning_2_9_cases.txt`, SHA-256 `a685cc7ac8315e94d4e4871b93292ff9c10789a2de2fa9ac2b6979c0da344bd9`, 53 cases: the a09b6f sweep's 60 dev cases minus the 7 reserved ones, with the 32 pilot cases included |
| Config | `configs/verifier.toml`, `config_hash` `0298a608cac513cae0b75e6ff740b175ddc5e7246a5c1a320c732d7f83372596`; main arm = checks 1, 2, 3, 5 |
| Code | `rohit/tuning-2-9` at merge `5339a30`: the grid commit `1c2a828` plus `origin/dev` (merged into this branch only, for #99's pilot unlock; `verifier.toml` unchanged) |
| Guards | dev cases only; reserved cases refused (`load_reserved_case_ids`); pilot cases allowed by the recorded G1a result (`docs/eval/gate1_decision_record.md`, SHA-256 `e3fd8b37…`) |
| Command | as in TUNING_2_9_PLAN.md section 5, with `OPSPILOT_STORE_DIR` pointing at the main checkout's `data/store` (a worktree has no `data/`) and `$R` word-split for zsh (`${=R}`) |

**Re-checked:** 75 attempt-1 diagnoses on 43 of the 53 cases, including 25 pilot cases in 18 groups. Runs with no
submitted diagnosis are not re-checked: 27 `api_error`, 37 `invalid_submission`, 18 `max_tokens`, 2 `no_submission`.
The other 10 cases have no submitted attempt-1 diagnosis. No model calls were made.

**Grid:** 162 combinations, of which 70 were skipped by design: a T set with no check on `samples_or_duration`, or
`samples_or_duration` with T unset, is refused by the detector or is the same setting as T unset. That leaves 92
settings plus the reference.

## Regression guard

The reference must reproduce the check 1–3 statuses stored in the a09b6f verdict records: **75 compared, 0
mismatched.**

## Reference, per model

| model | n | correct | wrong | accepted | rejected | not sure | accepted wrong | rejected correct | coverage | precision | FRR | separation |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-oss-20b | 25 | 7 | 18 | 10 | 11 | 4 | 5 | 1 | 0.400 | 0.500 | 0.143 | 0.437 |
| qwen3-14b | 32 | 1 | 31 | 3 | 22 | 7 | 3 | 1 | 0.094 | 0.000 | 1.000 | −0.097 |
| qwen3-8b | 18 | 2 | 16 | 0 | 12 | 6 | 0 | 1 | 0.000 | – | 0.500 | 0.000 |
| **all models** | 75 | 10 | 65 | 13 | 45 | 17 | 8 | 3 | 0.173 | 0.385 | 0.300 | **0.377** |

"correct" = AC@1 (`agent_credit`). Separation = accept rate on correct − accept rate on wrong.

## Pooled results: all 12 distinct outcomes

The 93 pooled rows (92 settings plus the reference) fall into 12 distinct outcomes. Rejected-correct is 3 in every
row. ds = `distinct_samples`, sod = `samples_or_duration`.

| outcome (acc / rej / NS) | accepted wrong | separation | verdict changes vs reference | settings | what drives it |
|---|---|---|---|---|---|
| 13 / 45 / 17 | 8 | 0.377 | 0 | 3 | reference; all unset (`verify_claims` unset or true) |
| 13 / 46 / 16 | 8 | 0.377 | 1 | 6 | check 5 on ds or sod |
| 13 / 47 / 15 | 8 | 0.377 | 2 | 6 | check 2 on ds or sod |
| 13 / 48 / 14 | 8 | 0.377 | 3 | 14 | checks 2 and 5 on ds or sod |
| 11 / 47 / 17 | 7 | 0.292 | 3 | 2 | check 3 on sod, T = 30 |
| 11 / 48 / 16 | 7 | 0.292 | 4 | 4 | as above, plus check 5 |
| 11 / 49 / 15 | 7 | 0.292 | 5 | 4 | as above, plus check 2 |
| 11 / 50 / 14 | 7 | 0.292 | 6 | 8 | as above, plus checks 2 and 5 |
| 10 / 47 / 18 | 7 | 0.192 | 4 | 4 | check 3 on ds, or on sod with T = 60 |
| 10 / 48 / 17 | 7 | 0.192 | 5 | 10 | as above, plus check 5 |
| 10 / 49 / 16 | 7 | 0.192 | 6 | 10 | as above, plus check 2 |
| 10 / 50 / 15 | 7 | 0.192 | 7 | 22 | as above, plus checks 2 and 5 |

The per-setting rows for all four groups (each model and pooled) are in the report's `results`.

## Why there is no candidate

The rule, on the pooled results: a setting can replace the reference only if it (a) rejects no more correct
diagnoses, (b) has a higher separation, and (c) changes at least two verdicts.

- **Checks 2 and 5:** both new units only turn not-sure verdicts into rejects. Accepts don't change, so separation
  stays at 0.377. They fail (b).
- **Check 3:** every new-unit setting drops accepts, and at least one of each two dropped is a correct diagnosis.
  Separation falls to 0.292 (sod, T = 30) or 0.192 (ds, or sod with T = 60). They fail (b).
- **`[check5] verify_claims = true`:** it turns some check 5 passes into fails in 92 of the 184 on/off pairs (each
  model and pooled), but changes no verdict: those diagnoses are already rejected or not sure because of other checks.
  It never separates two outcomes.
- The harness's selection output: "no setting beats the reference under the rule: keep the reference".

## Limits

- Attempt 1 only; the retry loop isn't simulated (it needs new agent runs).
- 75 diagnoses with 10 correct, so one diagnosis moves the pooled accept rate on correct by 0.1. That is why the rule
  needs at least two verdict changes.
- The 3 rejected-correct diagnoses are unchanged by every setting; this grid can't recover them.
- Checks 4 and 7 were not tuned (D15 (5)); their `persistence_unit` rows stay unset as before.
