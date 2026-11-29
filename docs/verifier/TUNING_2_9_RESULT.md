# Task 2.9 tuning result (Stage A, main arm)

**Result (re-run, 2026-11-28 UTC): `[check2] persistence_unit = "distinct_samples"`**, chosen by the pre-committed
selection rule. Every other tuned value stays **unset** (current behaviour): `persistence_unit` for checks 3 and 5,
the shared `persistence_duration_s`, and `[check5] verify_claims`. All of these stay PROVISIONAL (D5) until M2.

The grid was run twice, unchanged, on the same case list:

| | first run | re-run (the result) |
|---|---|---|
| Date (UTC) | 2026-11-27 | 2026-11-28 |
| Main config | `0298a608cac513cae0b75e6ff740b175ddc5e7246a5c1a320c732d7f83372596` (stack under #92) | `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72` (dev after #92 and #111) |
| What differs | check 5: no library entry = abstain with missing evidence; f1–f5 in the library | check 5 `no_signature = "not_applicable"` (#92), f1–f5 dropped (#111) |
| Code | `rohit/tuning-2-9` `5339a30` | `rohit/tuning-2-9-rerun` from dev `87802f6` |
| Report | `data/verifier/tuning/20261127T021726Z.json` | `data/verifier/tuning/20261128T225931Z.json` |
| Report SHA-256 | `d4c7244b1b75bb09d413f09e0e346a08bc8dd3ad494a7d59d13eba29439ccd07` | `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4` |
| Regression guard | 75/75 on checks 1–3 | 75/75 on checks 1–3 |
| Selection rule | no candidate | candidate: check 2 on `distinct_samples` |

Both reports are local (`data/` is never committed); copies sit in the main checkout's `data/verifier/tuning/`.
With the chosen value, the main config hash is `685acb46aee631cd0bc327ce4a7b24dce83ca40ac8ecfb09eae0f2a11f21517c`
and the full-system copy's is `8e2d267cd1a60267100c0a3f5463ae193f17dbb9cd398f181989aa9a39508ca7`. The frozen pilot
config is unchanged (`0e7d95f3…`).

The design and the fixed grid are in [TUNING_2_9_PLAN.md](TUNING_2_9_PLAN.md) (section 5). The grid, the selection
rule, both T candidates with their reasons, the case-list hash and the first run's config hash were committed in
`1c2a828`, before any run. Neither the grid nor the rule changed for the re-run.

## Before-run record (the procedure, stated plainly)

- **Rule, grid and case list:** fixed in `1c2a828` (2026-11-26, TUNING_2_9_PLAN.md section 5), before the first run.
  Between `1c2a828` and the re-run's base, section 5 changed only in its closing status note (`357f4c4`, recording the
  first run's result); the grid, the rule, both T values and the case list (`a685cc7a…`) are unchanged.
  `selection_rule` in `tuning.py` implements that rule.
- **Why a re-run:** Sonika asked for it in her review of #107 (2026-11-28), on the final config after #92 and #111.
- **The re-run's reference config:** `ca332ccb…`, as on dev at `87802f6` (the #111 merge, 2026-11-28 22:35:06 UTC;
  the config is the same at `4184579`, #111's last commit). It came from already-merged PRs (#92, #111), not from
  this task. `rohit/tuning-2-9-rerun` was created from `87802f6` at 22:36:26 UTC; the run log records head `87802f6`
  and `current_config_sha256` = `ca332ccb…`; the report was written at 22:59:31 UTC (`20261128T225931Z`). The
  adoption commit (`55cffb6`, 23:17:03 UTC) came after the report.
- **No separate "before the run" commit** names `ca332ccb…` as the reference: the before-run record is `1c2a828` (rule,
  grid, cases) plus dev at `87802f6` (the config).
- **Plan section 5's hash refusal isn't enforced in code.** The plan says the run refuses to start if the config's
  hash differs from `0298a608…`; the harness records the hash (`current_config_sha256`) but doesn't compare it with a
  pinned value. That line pinned the first run; the re-run on `ca332ccb…`, asked for in review, supersedes it.
- **The candidate is what's committed:** row 29 of the re-run in [TUNING_2_9_TABLES.md](TUNING_2_9_TABLES.md) has
  config hash `685acb46aee6`, equal to the committed `configs/verifier.toml` (`685acb46…`).

## Inputs (both runs)

| item | value |
|---|---|
| Case list | `configs/tuning_2_9_cases.txt`, SHA-256 `a685cc7ac8315e94d4e4871b93292ff9c10789a2de2fa9ac2b6979c0da344bd9`, 53 cases: the a09b6f sweep's 60 dev cases minus the 7 reserved ones, with the 32 pilot cases included |
| Main arm | checks 1, 2, 3, 5 |
| Guards | dev cases only; reserved cases refused (`load_reserved_case_ids`); pilot cases allowed by the recorded G1a result (`docs/eval/gate1_decision_record.md`, SHA-256 `e3fd8b37…`) |
| Command | as in TUNING_2_9_PLAN.md section 5, with `OPSPILOT_STORE_DIR` pointing at the main checkout's `data/store` (a worktree has no `data/`) and `$R` word-split for zsh (`${=R}`) |

**Re-checked:** 75 attempt-1 diagnoses on 43 of the 53 cases, including 25 pilot cases in 18 groups. Runs with no
submitted diagnosis are not re-checked: 27 `api_error`, 37 `invalid_submission`, 18 `max_tokens`, 2 `no_submission`.
The other 10 cases have no submitted attempt-1 diagnosis. No model calls were made.

**Grid:** 162 combinations, of which 70 were skipped by design: a T set with no check on `samples_or_duration`, or
`samples_or_duration` with T unset, is refused by the detector or is the same setting as T unset. That leaves 92
settings plus the reference.

**Regression guard:** the reference must reproduce the check 1–3 statuses stored in the a09b6f verdict records.
Both runs: **75/75 on checks 1–3** (75 compared, 0 mismatched). It covers checks 1–3 only: the stored records were made
with the pilot config (checks 1–3), so check 5, which joined the main arm in #92, has no stored status to compare
against and is not guarded.

## What changed between the runs

Pooled over the three models:

| | accepted | rejected | not sure | wrong accepted | correct rejected | separation |
|---|---|---|---|---|---|---|
| first run, reference (`0298a608…`) | 13 | 45 | 17 | 8 | 3 | 0.377 |
| re-run, reference (`ca332ccb…`) | 15 | 44 | 16 | 10 | 3 | **0.346** |
| re-run, candidate (check 2 = `distinct_samples`) | 13 | 46 | 16 | 8 | 3 | **0.377** |

Check 5's not_applicable rule (#92/#111) lets 2 wrong qwen diagnoses through. By the per-model counts, one is from
qwen3-14b (not sure 7 → 6, accepted 3 → 4) and one from qwen3-8b (rejected 12 → 11, accepted 0 → 1). Check 2 on
`distinct_samples` rejects both again.
gpt-oss-20b is unchanged on this data. The margin is 2 diagnoses, the minimum rule (c) allows.

**Known risk:** `distinct_samples` counts distinct values, so it can miss a series that steps to a level and holds it
(one distinct value). That is the likely cause of check 4's re2-tt-077 false rejection (#78), and the reason
`samples_or_duration` was added. In this grid, `samples_or_duration` on check 2 reaches the same outcome with
either T (30 s or 60 s), also with 2 verdict changes; the last tie-break, sweep order, picks `distinct_samples`.

## Reference, per model

| model | run | n | correct | accepted | rejected | not sure | accepted wrong | rejected correct | coverage | precision | FRR | separation |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-oss-20b | first | 25 | 7 | 10 | 11 | 4 | 5 | 1 | 0.400 | 0.500 | 0.143 | 0.437 |
| gpt-oss-20b | re-run | 25 | 7 | 10 | 11 | 4 | 5 | 1 | 0.400 | 0.500 | 0.143 | 0.437 |
| qwen3-14b | first | 32 | 1 | 3 | 22 | 7 | 3 | 1 | 0.094 | 0.000 | 1.000 | −0.097 |
| qwen3-14b | re-run | 32 | 1 | 4 | 22 | 6 | 4 | 1 | 0.125 | 0.000 | 1.000 | −0.129 |
| qwen3-8b | first | 18 | 2 | 0 | 12 | 6 | 0 | 1 | 0.000 | – | 0.500 | 0.000 |
| qwen3-8b | re-run | 18 | 2 | 1 | 11 | 6 | 1 | 1 | 0.056 | 0.000 | 0.500 | −0.062 |
| **all models** | first | 75 | 10 | 13 | 45 | 17 | 8 | 3 | 0.173 | 0.385 | 0.300 | 0.377 |
| **all models** | re-run | 75 | 10 | 15 | 44 | 16 | 10 | 3 | 0.200 | 0.333 | 0.300 | 0.346 |

"correct" = AC@1 (`agent_credit`). Separation = accept rate on correct − accept rate on wrong.

The candidate, per model on the re-run: gpt-oss-20b unchanged (10 / 11 / 4); qwen3-14b 3 / 23 / 6 (wrong accepted 3);
qwen3-8b 0 / 12 / 6 (wrong accepted 0).

## Pooled results: all distinct outcomes, both runs

Each run's 93 pooled rows (92 settings plus the reference) fall into 12 distinct outcomes. Correct rejected is 3 in
every row of both runs. ds = `distinct_samples`, sod = `samples_or_duration`; "+ check N" adds that check on ds or sod.

**First run** (`0298a608…`):

| outcome (acc / rej / NS) | wrong accepted | separation | verdict changes | settings | what drives it |
|---|---|---|---|---|---|
| 13 / 45 / 17 | 8 | 0.377 | 0 | 3 | reference; all unset (`verify_claims` unset or true) |
| 13 / 46 / 16 | 8 | 0.377 | 1 | 6 | check 5 on ds or sod |
| 13 / 47 / 15 | 8 | 0.377 | 2 | 6 | check 2 on ds or sod |
| 13 / 48 / 14 | 8 | 0.377 | 3 | 14 | checks 2 and 5 |
| 11 / 47 / 17 | 7 | 0.292 | 3 | 2 | check 3 on sod, T = 30 |
| 11 / 48 / 16 | 7 | 0.292 | 4 | 4 | as above + check 5 |
| 11 / 49 / 15 | 7 | 0.292 | 5 | 4 | as above + check 2 |
| 11 / 50 / 14 | 7 | 0.292 | 6 | 8 | as above + checks 2 and 5 |
| 10 / 47 / 18 | 7 | 0.192 | 4 | 4 | check 3 on ds, or sod with T = 60 |
| 10 / 48 / 17 | 7 | 0.192 | 5 | 10 | as above + check 5 |
| 10 / 49 / 16 | 7 | 0.192 | 6 | 10 | as above + check 2 |
| 10 / 50 / 15 | 7 | 0.192 | 7 | 22 | as above + checks 2 and 5 |

No candidate: check 2 and 5 settings kept separation at 0.377 (they only turned not-sure verdicts into rejects), and
every check 3 setting lowered it.

**Re-run** (`ca332ccb…`):

| outcome (acc / rej / NS) | wrong accepted | separation | verdict changes | settings | what drives it |
|---|---|---|---|---|---|
| 15 / 44 / 16 | 10 | 0.346 | 0 | 3 | reference; all unset (`verify_claims` unset or true) |
| 15 / 45 / 15 | 10 | 0.346 | 1 | 6 | check 5 on ds or sod |
| **13 / 46 / 16** | **8** | **0.377** | **2** | 6 | **check 2 on ds, or sod with T = 30 or 60 (the candidate: c2 = ds)** |
| 13 / 47 / 15 | 8 | 0.377 | 3 | 14 | checks 2 and 5 |
| 11 / 48 / 16 | 7 | 0.292 | 5 | 4 | check 2 + check 3 on sod, T = 30 |
| 11 / 49 / 15 | 7 | 0.292 | 6 | 8 | as above + check 5 |
| 13 / 46 / 16 | 9 | 0.262 | 3 | 2 | check 3 on sod, T = 30 |
| 13 / 47 / 15 | 9 | 0.262 | 4 | 4 | as above + check 5 |
| 10 / 48 / 17 | 7 | 0.192 | 6 | 10 | check 2 + check 3 on ds, or sod with T = 60 |
| 10 / 49 / 16 | 7 | 0.192 | 7 | 22 | as above + check 5 |
| 12 / 46 / 17 | 9 | 0.162 | 4 | 4 | check 3 on ds, or sod with T = 60 |
| 12 / 47 / 16 | 9 | 0.162 | 5 | 10 | as above + check 5 |

All 93 pooled rows of each run: [TUNING_2_9_TABLES.md](TUNING_2_9_TABLES.md). The per-model rows are in each report's
`results`.

## Why the rule picks check 2 on the re-run

The rule, on the pooled results: a setting can replace the reference only if it (a) rejects no more correct
diagnoses, (b) has a higher separation, and (c) changes at least two verdicts. Among those: highest separation, then
fewest verdict changes, then sweep order.

- **Check 2 on ds** (and on sod with T = 30 or 60): correct rejected stays 3 (a), separation 0.346 → 0.377 (b),
  2 verdict changes (c). The "checks 2 and 5" settings reach the same separation with 3 changes, so they lose on
  fewest changes. Among the 6 tied settings, sweep order gives c2 = ds with everything else unset.
- **Check 5's unit:** only turns not-sure verdicts into rejects; separation unchanged; fails (b).
- **Check 3:** every new-unit setting lowers separation; fails (b).
- **`[check5] verify_claims = true`:** turns some check 5 passes into fails but changes no verdict in either run.
- The harness's output: candidate check 2 = ds, "highest separation among settings that reject no more correct
  diagnoses and change >= 2 verdicts". As the plan says, the harness only names the candidate. The value was put
  into `verifier.toml` and D5 by hand (Rohit's decision, 2026-11-28: adopt it as the pre-committed rule says).

## Limits

- Attempt 1 only; the retry loop isn't simulated (it needs new agent runs).
- 75 diagnoses with 10 correct. The candidate's whole gain is 2 wrong qwen diagnoses; gpt-oss-20b doesn't change.
- The 3 rejected-correct diagnoses are unchanged by every setting in both runs; this grid can't recover them.
- The known held-step risk of `distinct_samples` (above) isn't exercised by these 75 diagnoses (correct rejected
  doesn't rise), but it could show up on other cases.
- Checks 4 and 7 were not tuned (D15 (5)); their `persistence_unit` rows stay unset as before.
- **Tie, for the report:** `samples_or_duration` on check 2 alone (re-run rows 57–60, T = 30 or 60, with or without
  `verify_claims`) ties `distinct_samples` exactly (separation 0.377, 2 verdict changes) and loses only on sweep
  order. The tie-break was pre-registered, so `distinct_samples` stays; the tie is reported, not re-decided.
- **Decision record:** the change from "no candidate" (#107) to check 2 = `distinct_samples` is recorded as a D5
  amendment (docs/DECISIONS.md), in force once the team approves it on #120.
