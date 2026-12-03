# Task 2.9 tuning run: design (approved by Rohit 2026-11-25, with two adjustments); grid fixed 2026-11-26 (section 5), no run yet

**Adjustments at approval (2026-11-25):**
1. The case list is fixed on **2026-11-27**, not before. If the `[pilot] g1a_result` keys are set by then (after #81
   merges), the pilot's sweep cases are included (53 cases); otherwise the 21. The commit that fixes the grid records which.
2. `rohit/tuning-2-9` is rebased onto `rohit/full-system-variant` once that session has pushed it. Check 5 in the
   main arm comes from there, not from a duplicate change here. `dev` is not merged into the stack here.

The real sweep is not run until Rohit says so. Harness v2 is built (see TUNING.md, "Re-check mode").

Owner: Rohit. Branch `rohit/tuning-2-9`, cut from `rohit/full-system-variant` at `c3499eb` (= #77 head, which
contains #78). Written 2026-11-25. Scope from D15 (5) and #81: tune the **main arm** (checks 1, 2, 3, 5).
Checks 4 and 7 are not tuned (exploratory secondary variant, D15 (5)).

## 0. State of the base (read before implementing)

- `rohit/full-system-variant` is 8 commits ahead of and 37 behind `origin/dev`; `git merge-tree` shows a clean
  merge. It is local only (not pushed).
- The worktree `stage2-config-dry-run-d65737` has **uncommitted** work on that branch (`configs/verifier_full_system.toml`,
  router, audit, pilot changes). This branch does **not** have it. Anything the tuning run needs from it must be
  committed there first.
- `[checks].opspilot` is still `["check1", "check2", "check3"]`. D15 (5) says check 5 joins the main arm before M2.
  That change comes from `rohit/full-system-variant` (adjustment 2); it changes the config hash (tell Sonika).
- #77 and #78 are held until G1a is recorded; Gate 1 sign-off (#81) is planned for 2026-11-26. The PR for this
  work can only reach `dev` after them.

## 1. Does the #26 harness cover check parameters? No.

`src/opspilot/verifier/tuning.py` (v1) re-decides stored attempt-1 verdicts from the check results already in
each record. It refuses every check-level key (`parse_sweep`: "only [router] verdict rules are sweepable in v1").
So it covers the D5 router rules, not `persistence_unit` or `[check5]`.

**Smallest extension (v2): a re-check mode, same guards, same metrics, same report.**
- Input: the stored agent runs of `a09b6f` (attempt 1, repeat 1, `submitted`) instead of verdict records.
- Per setting: the existing `config_with` temp copy of `verifier.toml` (only swept keys change, checked by
  parsing; real file hashed before and after) → run the configured checks with the existing
  `pilot` check registry (`_c1`, `_c2`, `_c3`, `_c5`; each already takes `cfg_path`) and a read-only
  `StoreContext` → `make_record` / router → the existing `SettingResult` metrics. No model calls, nothing
  written except the report.
- Allow-list, not a refuse-list: `[check2|check3|check5] persistence_unit` and `[check5] verify_claims`.
  Still refused: `[check4]`, `[check7]`, `[onset]`, `[baro]`, `max_retries`, `send_back`, non-D5 keys.
- "Unset" is swept as its own value (key absent), distinct from the literal `"points"`.
- Regression guard: the reference setting (current config, checks 1-3) must reproduce the check statuses in the
  stored `sweep_verdicts/…a09b6f…` records for the same cases, or the run stops.
- Tests: fixtures only, in `tests/test_tuning_recheck.py` (built 2026-11-25).
- Results are also pooled over the three models (the selection rule needs all 27 diagnoses); per-model results
  stay in the report. v1 never pools; this is a v2 choice for review.
- "A one-diagnosis difference is a tie" is implemented as: a setting must change at least two verdicts from the
  reference's to replace it.

## 2. Cases and objective

**Cases (counted from case IDs only, 2026-11-25, nothing run):** dev 144 − reserved 32 − pilot 32 = 80 allowed
dev cases. Of `dev_sweep60.csv`, 7 are reserved and 32 are pilot, leaving **21 sweep cases** (re2-ss 7, re2-tt 6,
re2-ob 4, re3-tt 3, re3-ob 1). `a09b6f` attempt-1 submitted diagnoses on them: gpt-oss-20b 8, qwen3-14b 11,
qwen3-8b 8, so **27 diagnoses**. The correct/wrong split has not been looked at.

- Guards, in order (already in the harness): `assert_dev_cases`, `load_reserved_case_ids` (stop on any reserved
  case or helper error), `load_pilot_case_ids` with `g1a_result_unlock` (pilot cases refused while the
  `[pilot] g1a_result` keys are unset).
- The case list is fixed and hashed in the pre-registration commit on 2026-11-27 (adjustment 1): the 53 sweep cases
  if `g1a_result` is set by then, otherwise the 21. The commit says which. After it, the list does not change.
- **Objective:** separate correct from wrong root causes. `correct` = AC@1 (`correctness.agent_credit`).
  Per setting: accepts / rejects / not_sure split by correct vs wrong, false-rejection rate (rejected among correct),
  not-sure rate among correct, accepted precision (`n/a` when nothing accepted).
- **Selection rule (fixed in section 5, 2026-11-26, before any run):** among settings whose false-rejection count is no higher than
  the reference setting's, choose the one with the largest (accept rate on correct − accept rate on wrong). Ties,
  including any difference of one diagnosis, keep the reference (current) value. No `[NEEDS]` threshold is used
  (the "checks too strict" trigger stays open, D5 (1)).
- Known risk, reported either way: on `re2-tt-077` `distinct_samples` removes the symptom onset (CHECK4_STRENGTHEN.md).
  Check 3 reads the same istio symptom signals, so there it would show as an abstain with missing evidence
  (not_sure), not a reject. Counted in not-sure among correct.
- 27 diagnoses is small: report counts, not just rates; the report says the values are weakly determined.

## 3. What is swept

| Stage | Keys | Values | Settings |
|---|---|---|---|
| A (re-check) | `[check2]`, `[check3]`, `[check5]` `persistence_unit` | unset, `"distinct_samples"`, `"samples_or_duration"` each | |
| A (re-check) | one T shared by checks 2, 3, 5 (`shared.persistence_duration_s`) | unset, `30`, `60` s | 8 unit mixes with no `samples_or_duration` (T unset) + 19 with it × 2 T = 46 |
| A (re-check) | `[check5] verify_claims` | unset (absent = off, as on the base since #78), `true` | × 2 = **92** settings |
| ~~B (router)~~ | ~~router verdict rules~~ | **dropped (Rohit, 2026-11-26):** the D5 router values are confirmed as they are | |

**`samples_or_duration` (added 2026-11-26, Rohit, from a #78 finding).** `distinct_samples` misses a series that
jumps to a level and holds it (one distinct value), likely the re2-tt-077 false rejection, while `"points"` passes
brief blips. The third unit: a run of consecutive anomalous points qualifies at N distinct samples (N =
`[onset] persistence_points`, as `distinct_samples`) **or** once it has stayed anomalous for T seconds (first point
to latest). T is each check's `persistence_duration_s`: required with this unit, refused with any other, unset now.
The harness skips (and counts) combinations that mix a unit and T the detector would refuse. With T unreachable it
gives exactly `distinct_samples` (tested). **Decided by Rohit, 2026-11-26, and agreed by Sonika (as Rohit relayed it, 2026-11-26): the third unit, one shared T, and the T candidates 30 s and 60 s with the reasons below. All fixed before any tuning run:**
- **One T shared** by checks 2, 3 and 5 (not per check), to keep the grid small with this little data. In each
  setting the harness writes T to every one of those checks whose unit is `samples_or_duration`, and leaves it absent
  in the others; T set with no check on that unit is skipped (the same setting as T unset).
- **T candidates: 30 s and 60 s.** 60 s = the failure-mode coding criterion's "continuously outside for at least
  60 s" (rule 9, consistency correction 2, `docs/eval/gate1_decision_record.md` on dev; agreed by Sonika and Pavani
  before it was applied). 30 s = about twice the istio-latency series' 90th-percentile step length, 8–14 s by system
  (Pavani's measurements on #79, `docs/data/STORE_SCHEMA.md` "Metric series repeat values in steps" on dev).
- N stays `[onset] persistence_points` (5), as in `distinct_samples`; the coding criterion's own count (4 distinct
  values) is not used, since `persistence_points` is not being tuned.
- The five `persistence_duration_s` D5 rows say pr `TODO` until this lands in a PR (`check_provisional_values.py`
  accepts `TODO` and lists it on every run).

Confirmed as is (not swept; recorded as "confirmed" D5 rows at M2): all `[router]` values (Stage B dropped);
`max_retries`, `send_back` (need new agent attempts), `[check1]`, `[onset]` numbers, `[check2] signals/signal_type`, `[check3]` margin and symptom list,
`[check5] baseline_signal_type`, `no_signature`, the 11 signature entries (tuning per fault type on 27
diagnoses would overfit). `[check4]`/`[check7]`: unset = `"points"`, rules off, untuned (D15).
Still open, needs a team decision, not tuned: K series with no baseline; f1-f5 via logs (D5 open choices).

## 4. Plan to 2026-11-30

| Date | Step |
|---|---|
| 11-25 | Design approved. Harness v2 + fixture tests built (`PYTHONPATH=<worktree>/src`). Sonika reviews the selection rule. |
| 11-26 | Rebase onto `rohit/full-system-variant` once pushed (check 5 in the main arm comes from there). |
| 11-26 | Pre-registration commit (section 5): grid, selection rule, both T candidates, case list (53, pilot included) and its hash, config hash. |
| 11-27/28 | Stage A on Rohit's Mac (no Stage B), **only when Rohit says so**, after #99 is on the base (store reads only, $0). |
| 11-29 | PR into `dev`: chosen values in `verifier.toml`, a D5 row per value (value, cases used = list hash + count, date), report committed, HANDOFF updated. Still PROVISIONAL. |
| 11-30 | Buffer and review. M2 (12-02) removes the PROVISIONAL markers; no change after (rule 7.4). |

## 5. Fixed grid (pre-registration, committed 2026-11-26, before any tuning run)

Everything below is fixed by this commit and does not change after it. Nothing has been run on it.

**Base.** `rohit/tuning-2-9` rebased onto `rohit/full-system-variant` at `f84d385` (its suite green); full suite on
this branch with `PYTHONPATH=<worktree>/src`: 1519 passed, 58 skipped (2026-11-26).

**Config (the reference setting).** `configs/verifier.toml`, `config_hash` =
`0298a608cac513cae0b75e6ff740b175ddc5e7246a5c1a320c732d7f83372596`: main arm `[checks].opspilot` = checks 1, 2, 3, 5;
every `persistence_unit`, `persistence_duration_s` and `[check5] verify_claims` unset (absent); fault signature
library pinned by `[check5] library_sha256` = `3f720a5e…`. The run refuses to start if the file's hash differs.
*(Note added 2026-11-29, #120 review: this refusal isn't enforced in code; the harness records the hash but doesn't
compare it with a pinned value. It pinned the first run; the re-run on `ca332ccb…`, asked for in #107's review,
supersedes it. See TUNING_2_9_RESULT.md, "Before-run record".)*

**Cases.** `configs/tuning_2_9_cases.txt`, SHA-256 `a685cc7ac8315e94d4e4871b93292ff9c10789a2de2fa9ac2b6979c0da344bd9`:
**53 cases** = every dev case of the a09b6f sweep (`data/runs/sweep-20261120T015320Z-a09b6f`, whose run files cover
exactly `splits/dev_sweep60.csv`, 60 cases) minus the 7 reserved sweep cases (D6); **the 32 pilot cases are included**
(adjustment 1: `[pilot] g1a_result` is set, #99 merged on dev 2026-11-26). Built from case IDs only. Only the
submitted attempt-1, repeat-1 runs of these cases are re-checked; the rest are counted in the report.

**Grid (Stage A only): 92 settings plus the reference.**
- `persistence_unit` of checks 2, 3 and 5: unset, `"distinct_samples"`, `"samples_or_duration"`, each.
- One T shared by checks 2, 3 and 5 (`shared.persistence_duration_s`): unset, `30`, `60` s (reasons in section 3:
  60 s = the coding criterion's "continuously outside for at least 60 s"; 30 s = about twice the istio steps'
  90th percentile, 8–14 s, Pavani on #79). Written only to the checks on `samples_or_duration`; mixes the detector
  refuses are skipped and counted (35 of the 81 unit × T combinations; 162 combinations with `verify_claims`, 92 run).
- `[check5] verify_claims`: unset (off), `true`.
- No Stage B: the `[router]` values are confirmed as they are (Rohit, 2026-11-26).

**Selection rule** (`selection_rule` in `tuning.py`, on the results pooled over the three models): a setting can
replace the reference only if it (a) rejects no more correct diagnoses than the reference, (b) has a higher
separation = accept rate on correct − accept rate on wrong (correct = AC@1, `agent_credit`), and (c) changes at
least two verdicts from the reference's (a one-diagnosis difference is a tie; ties keep the reference). Among
those: highest separation, then fewest verdict changes, then sweep order. No candidate → every value stays unset.
The harness reports the candidate only; the chosen values go into `verifier.toml` and D5 by hand in a reviewed PR.

**Regression guard.** `--records` = the stored a09b6f attempt-1 opspilot records for the listed cases only
(`data/verifier/sweep_verdicts/sweep-20261120T015320Z-a09b6f-0e7d95f3458f/verdicts/<model_key>/<case>/*.a1.opspilot.json`,
picked by path from the case list, so no other case's file is opened). They were made with the pilot config (checks
1–3); the reference must reproduce their check 1–3 statuses, or the run stops. By path alone (2026-11-26): 75 such records on 43 of
the 53 cases (cases with no submitted run have none).

**Command** (run from the worktree, only on Rohit's go):

```bash
L=configs/tuning_2_9_cases.txt
V=/Users/rohitaradhya/dev/OpsPilot/data/verifier/sweep_verdicts/sweep-20261120T015320Z-a09b6f-0e7d95f3458f/verdicts
R=$(grep -v '^#' $L | while read c; do find "$V" -mindepth 3 -maxdepth 3 -path "*/$c/*.a1.opspilot.json"; done)
PYTHONPATH=$PWD/src python scripts/tune_provisional.py --recheck --cases $L \
    --runs /Users/rohitaradhya/dev/OpsPilot/data/runs/sweep-20261120T015320Z-a09b6f --records $R \
    --sweep check2.persistence_unit unset '"distinct_samples"' '"samples_or_duration"' \
    --sweep check3.persistence_unit unset '"distinct_samples"' '"samples_or_duration"' \
    --sweep check5.persistence_unit unset '"distinct_samples"' '"samples_or_duration"' \
    --sweep shared.persistence_duration_s unset 30 60 \
    --sweep check5.verify_claims unset true
```

**Before the run (resolved 2026-11-27):** the pilot unlock (#99) was on `dev` but not on `rohit/full-system-variant`.
`origin/dev` was merged into `rohit/tuning-2-9` only (`5339a30`). The case-list and config hashes are unchanged, and the
guard accepts the 32 pilot cases. **Result:** first run (`0298a608…`): no candidate. Re-run on the final config
(`ca332ccb…`, dev `87802f6`, 2026-11-28), with this grid, rule and case list unchanged: check 2 = `distinct_samples`,
adopted in #120. See [TUNING_2_9_RESULT.md](TUNING_2_9_RESULT.md).
