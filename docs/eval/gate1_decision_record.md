# Gate 1 decision record

> **Status: final.** Gate 1 is signed off by each team member's approval of PR #81 (a written sign-off, with no meeting: a deviation; see D15 and section 6a).
> The figures below come from the Gate 1 report (`data/reports/gate1-20261124b/`, not committed; it replaces the earlier
> `gate1-20261123` figures).

- Gate 1 sign-off: in writing, by each team member's approval of PR #81; no meeting was held (deviation, section 6 and 6a; D15).
- Rules and precedence: [`gate1_rules.md`](gate1_rules.md), signed off 2026-11-15 (#22); §2 below follows the rules'
  §3 precedence order.
- Report commit: `efd3df2a50d82f3ac263256ddd3b93c822bef3a6` (tool `python -m opspilot.eval.gate1_report`, schema
  `gate1_report.v1`).
- Billing reconciliation: not applicable at a $0 budget (D8). The report marks it PLACEHOLDER (Adhi to fill); "not applicable" is confirmed by approval of PR #81.

## 0. Inputs

All hashes are the report's `provenance.input_files` (SHA-256). The report records hashes per file; it records no
single folder hash for the sweep, so none is given here (D11's folder hash is not repeated; the per-file hashes
below are the report's).

| Input | Path | SHA-256 |
|---|---|---|
| Sweep (rerun, D11): manifest | `data/runs/sweep-20261120T015320Z-a09b6f/manifest.json` | `7aaeecfdbe4408a6981ad928403ff2d06b653af1b48d409a25e7092c9219a7d5` |
| Sweep summary | `…/summary.json` | `3c0800fa12a7e651bdec0d486ce97dfcc3ddb6b4576a7dba2f5ba65c86ca1a37` |
| Sweep run records | `…/<model>/<case>.json` (162 sweep files hashed in all, including the three above) | per file, in `provenance.input_files` of `gate1_report.json` |
| Agent cost log | `…/cost_log.jsonl` | `d28588aacafafd3fff301f137ed62bbf0be46f097cd6d752b6c0ee383b2201c1` |
| Case list | `splits/dev_sweep60.csv` | `d7e53ca8e6b143ace693e8f9dcc452c19657474dc1e0a45a88aed3f5548a7bce` |
| Dev labels | `labels/dev_labels.csv` | `adaeb1836a978e668a7bd1b91b35e509e0591150af9015a4dfdc888b7a10f660` |
| Judge pass (task 1.5) | `<sweep>/judge` (judges: gpt-oss-20b, qwen3-14b, qwen3-8b; the sweep ran agent 0.7.1, the judge pass judge 0.2.0 at commit `45e1baf`) | 261 judge run records and the judge cost log, hashed per file in `provenance.input_files` (262 `judge/` files). Bundle as posted on #37: zip SHA-256 `b471d3834bd22f01378013e4d4c84f5bbbf79ef7338f596083cd35f0894f581d`, `judge/` digest `60b235405009adcbecaee18665cae0ad775f338814c4b6e51ca56121acf82eb1` (verified locally on 2026-11-24: zip OK, 262 files, digest matches with both sort orders) |
| Sweep verdicts (G1e prototype, `configs/verifier_pilot.toml`) | 150 verdict files in the report's `verdicts/` group | per file, in `provenance.input_files`; verifier config `0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55` (D12) |
| Pilot case list (G1a) | pilot cases, 32 cases | `807e27c50b75489f6a74b66d5a701ca41dee35a7bde69e4078f41fbacb4c45ce` |
| Pilot verdicts (G1a) | 34 pilot verdict files (17 diagnoses × OpsPilot and BARO filter) | per file, in `provenance.input_files` |
| Re-measurement verdicts and cases (G1a "persists") | not produced | not measured; a limitation (section 7; see G1a) |
| Reserved-case files (D6) | 52 files | group hash `1217b69afa51d12200b8a209201be5fb2ccbf58a8bb6660eeca6328dfade41b7`; reserved list `286bd554f821e571ecabc9ff47a94ba89c85844ff6d7da12bbe8b19ca7fa8ddb` |
| Flagged runs | `docs/eval/flags/a09b6f_flags.json` | `853132183e283cde2a0aab6c9c88eb3afc149eec548f52ff8c090d5b0ccd71a9` |
| G1c summary (`scripts/g1c_failure_modes.py`) | `failure_modes/g1c_summary_v1.json` (not committed) | `7148b441e116cd8549442fa3a062a29a9113d6e23b667ebb2683bb45386dac34` (codebook 1, summary version 2; coded CSV `99fd1325fa714ea1ecd976fb8c46bfbe03881df3b0bacd1dfb07264f408822bb`) |
| Calibration rows excluded from agreement (8) | sorted run IDs | `e14a596e34e95959b20b0e2b07800525eea50b9b772514ae98c52c057a41f754` |
| `configs/eval.toml` | `configs/eval.toml` | `386dae09a1618cfc65c42bfbbab60dec899eba5c025d74abe0076f4156a1d9be` |
| Agent config / roster | `configs/agent.toml` | recorded in the sweep manifest (agent 0.7.1, models `gpt-oss:20b`, `qwen3:14b`, `qwen3:8b`); no separate hash in the report |
| Set aside, not used (D11) | `sweep-20261117T013013Z-7812a7` | not an input |

## 1. Validity

Result: **valid for decisions** (Tier 0/1 holds). Every check passes or is informational:

- Sweep completeness: PASS. Every one of the 60 cases has a repeat-1 record for each of the 3 models (`missing = 0`).
- Cost validity: PASS. No unpriced call (`unpriced_calls = 0`); each run's `cost_usd` equals the sum of its cost-log
  lines; every roster model prices at $0 (D8).
- Gate 1 sign-off: PASS (2026-11-15).
- Run statuses of the rerun (agent 0.7.1): 180 runs: 87 submitted, 45 invalid_submission, 27 api_error, 19 max_tokens,
  2 no_submission. This matches D11.
- Non-submitted share (INFO, no cut-off set, so not judged): gpt-oss-20b 28/60 submitted (non-submitted 0.533);
  qwen3-14b 38/60 (0.367); qwen3-8b 21/60 (0.650).
- Usable pilot diagnoses (INFO, no minimum set): 17 submitted attempt-1 diagnoses in the pilot.
- Judge pass present: the report reads judge records for all three judge models; G1e is computed (section 2, G1e).
- Billing reconciliation: PLACEHOLDER in the report (see header).
- Validity is computed on all runs and is the same for the main analysis and both sensitivity views (the flagged runs
  are excluded from measurement, not missing).
- The main analysis counts every run as recorded; the sweep is valid under D9 (e) (D11).

## 2. Rules, in the §3 precedence order

Order: G1a, G1b, G1d, G1f, G1c, G1e. Each entry says what the rules give; the team's decision goes under it.

Per-model results the rules draw on (60 cases each; a case that did not submit counts as wrong; 95% cluster-bootstrap
CIs, B = 10000, seed 20261112, 41 groups):

| Model | Submitted | AC@1 | AC@3 | Time per case (s) |
|---|---|---|---|---|
| gpt-oss-20b | 28 | 0.133 [0.048, 0.233] | 0.150 [0.062, 0.254] | 184.5 [168.6, 200.1] |
| qwen3-14b | 38 | 0.017 [0.000, 0.053] | 0.083 [0.018, 0.161] | 175.6 [130.3, 229.9] |
| qwen3-8b | 21 | 0.033 [0.000, 0.088] | 0.033 [0.000, 0.088] | 271.2 [219.4, 324.6] |

### G1a — BARO-agreement pilot

- Rests on: D4/D6 (reserved groups), D9 (b) (pilot model is the top sweep model or a model of its family), and
  Adhi's Gate 1 list on issue #37. (#37 items 4 and 5 are items of that list, not of `gate1_rules.md`; neither is a
  G1a input: item 4 concerns the judges, item 5 G1f.)
- Pilot model: `gpt-oss-20b`, the top sweep model. Pilot cases: 32; submitted attempt-1 diagnoses: 17; not submitted: 15.
- Agreement on the pilot: **70.6% (12 of 17)**; threshold 90%. Both accept: 1; both do not accept: 11; OpsPilot
  accepts and the filter does not: 5; filter accepts and OpsPilot does not: 0.
- Report note (a separate proposal, P2): the upper bound of the 95% interval of OpsPilot minus the filter is 66.7
  points against ε = 5, so not below ε. Point difference 27.8 points.
- Persists after strengthening: **not measured.** The report gives `not_applicable` because G1a does not hold. The
  "persists" part is moved to the limitations (section 7; team decision at sign-off, section 6a).
- Outcome: **the rule does not hold.** Agreement is below the threshold, so G1b decides the lead.

Decision: G1a does not hold, so G1b decides the lead (agreed on #81; signed off by each member's approval of this PR).

### G1b — wrong-but-confident rate of the best model

- Rests on: D9 (e) (the "best model" is the G1d top model); the 10% threshold, τ = 0.8 and the definition signed off
  2026-11-15 (#22).
- Best model: `gpt-oss-20b`. Wrong-but-confident, share of submitted diagnoses: **68% (19 of 28; 95% CI 51.6% to
  84.9%)**. Over all 60 cases: 31.7% [21.2%, 42.6%] (alongside, not the rule's rate). The other two models, alongside:
  qwen3-14b 73.7% (28 of 38), qwen3-8b 76.2% (16 of 21).
- Outcome: **the rule changes nothing**: the rate is far above the 10% threshold. Because G1a does not hold and G1b
  makes no change, the lead stays the core question.

Decision: no change, so the core question stays the lead (agreed on #81; signed off by each member's approval of this PR).

### G1d — main-study models

- Rests on: D8 (open-weights roster, $0), D9 (e) (time per case instead of cost), D13 (c) (no second model within δ:
  the top model alone, the second model stays Should), D12 and D6 (reserved groups count normally), D11 (rerun).
- Top model by AC@1: `gpt-oss-20b` (0.133). The next model is qwen3-8b at 0.033, so no model is within δ = 5 points
  (`within_delta = []`). The report compares point estimates; the point-estimate reading applies (section 6a), with the AC@1 CIs reported beside it: gpt-oss-20b 0.133 [0.048, 0.233], qwen3-14b 0.017 [0.000, 0.053], qwen3-8b 0.033 [0.000, 0.088].
- Time per case (the tie-break, not needed here): 184.5 s, 175.6 s, 271.2 s for gpt-oss-20b, qwen3-14b, qwen3-8b.
- Outcome: **applies: the main study uses `gpt-oss-20b` alone** (D13 (c)); no second model.

Decision: the main study uses `gpt-oss-20b` alone, D13 (c) (confirmed by approval of PR #81); agreed on #81; signed off by each member's approval of this PR.

### G1f — projected cost against budget

- Rests on: D8 (budget = 0, $0 per case measured for every model) and D14 point 2 (2026-11-24, agreed on #37 by all
  four): **G1f is not triggered under D8**, because the budget is $0 and every roster model costs $0 per case, so the
  projection is $0 for any number of planned runs and never exceeds the budget.
- The report gives `not_yet_computable`, because `gate1.g1f_planned_case_runs` is unset in `configs/eval.toml`. At a
  $0 budget and $0 cost per case the projection cannot exceed the budget.
- Outcome: **not triggered** (D14 point 2). The planned number of runs is still needed for the main-study run plan,
  as a time question for RQ3 (D9 (f)), not for G1f.

### G1c — check build order

- Rests on: D13 (codebook v1, κ ≥ 0.6 at the check level, adjudication by Adhi, `final_mode`), D6 (failure-mode coding
  skips the reserved groups), `failure_modes.md`.
- Coded runs: 60 codable runs in 30 groups, 38 cases, three models.
  Summary hash and calibration hash are in section 0.
- **Failure-mode process.**
  - Calibration: 8 runs, chosen by a seeded draw stratified by model, coded independently by both coders. The primary mode agreed on 5 of 8 with the original codes and on 7 of 8 once both read the series directly, so most of the disagreement came from the method, not the modes. The remaining differences were settled by discussion and produced decision rules 5–11. These 8 are left out of the agreement figure.
  - Second coder: 15 runs second-coded of the 15 expected. One row (`18365c`) was unblinded: its first code was shown
    to the second coder as a worked example on 2026-11-22 before she coded it, so it is excluded from the agreement
    check and replaced by the next seeded run. Its first coding stays in the counts.
  - The two disagreements (4b250f, c85ba9) were settled by discussion between the two coders, so Adhi did not need to adjudicate (D13 (b)). The path of `4b250f`, in one place: independent codes (Sonika M2 with alternative M7, Pavani M7), then discussion (M2), then consistency correction 2 below (M3). Its final code is M3.
  - AI assistance (codebook follow-up 5): both coders used AI assistance under the same written rules. Each code is the coder’s own final judgement, and the agreement check measures consistency between the two coders’ final judgements.
  - **Consistency correction 1 (rule A)** moved four runs to M1 (`4740d5`, `a2a590`, `8d69ec`, `bcd558`). Rule A, as agreed:
    > M1 is primary only when no claim about the blamed service cites evidence from the claimed signal (never returned, another signal or service, or only alert/baseline/edge); if at least one does, even with normal values (as calibration 2e9bbb), the data-based mode stays primary, with M1 as a secondary.

    The two coders agreed it in the team chat on 2026-11-23, after an audit had listed the candidate runs but before any `final_mode` was changed. Unlike correction 2, it was not posted on GitHub beforehand.
  - **Consistency correction 2 (rule 9, 2026-11-24).** Rohit's diagnosis of check 2 showed that the coding's onset
    reading (it flagged only rises above 1.2× the baseline p95) missed sustained drops and small sustained shifts. An
    operational form of rule 9 was agreed by Sonika, Pavani and Rohit and posted on #37 **before it was applied**. It
    is deliberately independent of check 2's robust-z rule. As posted:
    > A **sustained shift** is a stretch of consecutive points **outside the baseline's [min, max]**, on one side
    > (either direction), within **the injection to +10 min**, that **either** contains **at least 4 distinct values**,
    > **or** stays outside the range **continuously for at least 60 s**; on a **claimed signal of the blamed service**
    > (any of its signals if no claim names one, rule 2).

    It was applied mechanically to the 19 runs whose effective code was M2: 9 changed, 10 stayed M2. `4b250f` moved
    to M3; `2e9bbb`, `f5dca8`, `51b07b`, `6389e5`, `330a1a`, `146e4d`, `89515e` and `36349b` moved to M7. Two of the
    nine are calibration rows, changed with Pavani's agreement. Pavani's independent implementation of the criterion
    confirmed the list. Changes go in `final_mode` and the adjudication log (`failure_modes/adjudication_v1.csv`, not
    committed); the independent codes and κ are untouched.
  - **Sensitivity of correction 2:** `36349b` and `6389e5` move only on 3 to 5 s CPU dips. With a 15 s minimum they
    would stay M2, and the residual would be 40% instead of 43%. The G1c conclusions below are the same either way.
- **Second-coder agreement at the check level: κ = 0.79, 95% CI [0.41, 1.0]** (unchanged by the corrections). The
  point estimate clears the 0.6 threshold; the CI's lower end (0.41) is below 0.6. The point-estimate reading applies (section 6a), with the CI's lower bound of 0.41 reported beside it.
- Order by failure-mode count (all checks): check 1 (15), check 2 (10), check 5 (7), check 3 (2), checks 4 and 7 (0,
  equal; the rules' tie-break for equal counts remains TBD). Check 4 sits at 0 with check 7.
- Among checks 4, 5, 7: **check 5 first** (7), then checks 4 and 7 (0 each). This is stable: the same ranking in
  99.7% of bootstrap resamples and when the 17 ambiguous runs are switched to their alternative mode.
- **The full order is not robust.** The same ranks appear in only 54.1% of resamples, and the order changes when the
  17 ambiguous runs are switched to their alternative mode. **Only the 4/5/7 order is decision-grade.** Without the 1
  run no check can catch (an RE3 strict-only run counted toward check 5), check 5 has 6 and the order is unchanged.
- **Residual (M7/M8, which no check addresses): 26 of 60 coded runs, 43.3% (95% CI 31.9% to 57.7%).** The order says
  nothing about them.
- Outcome: **applies.** Among checks 4, 5, 7, build check 5 first.

Decision: check 5 first among checks 4, 5 and 7, with point estimates deciding (6a) (agreed on #81; signed off by each member's approval of this PR).

### G1e — head-to-head with the LLM judge

- Rests on: D12 (reserved groups count normally; the prototype is the single-pass verifier,
  `configs/verifier_pilot.toml`, `max_retries = 0`; the head-to-head says so and is not a result about the retry
  loop) and Adhi's Gate 1 list on issue #37, item 4: all three models as judges, the top sweep model as the G1e judge,
  the other two reported alongside. Recorded as D14 point 1 (agreed on #37 by all four).
- Margin and coverage tolerance (5 points, ±5 coverage points): signed off 2026-11-15 (#22).
- The report gives **applies: continue either way; the head-to-head is reported as found.** G1e has no branch.
- **The G1e judge is gpt-oss-20b** (D14 point 1, #37 item 4), judging gpt-oss-20b's diagnoses. At OpsPilot's coverage, the judge's
  matched precision is 33.3% (realised coverage 30.0%) and the prototype's is 41.7% (95% CI 12.5% to 71.4%). The
  report's gap is judge minus prototype: **−8.3 points, 95% CI [−52.4, +8.5]**. In other words, **the prototype's
  matched precision is 41.7% against the judge's 33.3%: the prototype is numerically ahead by 8.3 points, but the CI
  spans zero, so the data cannot separate them.** The point gap is outside the 5-point margin. The report's `matches` flag is false for this pair.
- The qwen3 rows (qwen3-14b and qwen3-8b judging, and the qwen3 models as the diagnosed model) rest on very few
  accepted cases (several intervals are undefined or very wide in the report). They are reported alongside only and
  decide nothing.
- **Failed judge runs.** 23 judge runs ended on setup failures: 8 gpt-oss-20b (HTTP 500) and 15 qwen3-14b (guard
  stops). Under metrics.md §3 rule 6 a judge run that did not submit makes the judge arm abstain on that case (not
  accepted, no score, counted in N). That is D14 point 3 (agreed on #37 by all four), and none is rerun. They are
  recorded here as **setup-caused**, not as judge errors. D14 also asks for the sensitivity view below.
- **Sensitivity view (D14).** Of the 23 judge failures, 8 were gpt-oss HTTP 500s, and only 2 of those were on gpt-oss's own diagnoses (the G1e headline). 2 of the 8 are on reserved cases, so the case list is kept locally and not committed. Excluding the 2 headline cases: gap −12.1 points (judge minus prototype), 95% CI [−61.4, +4.2], judge precision 33.3% at realised coverage 31%, so the prototype is numerically ahead by 12.1 points, but the interval still spans zero. Excluding all 8 gives the same. G1e's outcome is "same" in every set, so the judge failures do not change G1e; D11's flag sets also leave G1e unchanged (−8.3).

## 3. Lead research question

The rules give: **no change** (the core question stays the lead: at matched coverage, does a deterministic verifier
accept fewer wrong or unsupported diagnoses than an LLM judge and a BARO-agreement filter). Reason: G1a does not hold
(70.6%, 12 of 17, below 90%), so G1b decides, and the best model's wrong-but-confident rate (68%) is not below 10%.
G1a's "persists" part is not measured and is a limitation (section 7); the lead is provisional on it.

Decision: the lead stays the core question (agreed on #81; signed off by each member's approval of this PR).

## 4. Sensitivity: flagged runs excluded (D11)

Flags are from D11 ("Flags on the rerun"), agreed before anyone saw accuracy. File:
`docs/eval/flags/a09b6f_flags.json`. The main analysis decides; the views change nothing in it. qwen3-14b `re2-tt-046`
is in neither view (D11: a status mislabel, counted as recorded).

| View | Runs left out | N (gpt-oss-20b / qwen3-14b / qwen3-8b) | AC@1 (gpt-oss-20b / qwen3-14b / qwen3-8b) |
|---|---|---|---|
| Main analysis | none | 60 / 60 / 60 | 0.133 / 0.017 / 0.033 |
| `clear_flag_only` | qwen3-8b on `re2-ss-063` | 60 / 60 / 59 | 0.133 / 0.017 / 0.034 |
| `all_flagged` | that run, plus qwen3-14b on `re2-ss-040`, `re2-ss-059`, `re2-ss-084`, `re3-ss-021` and qwen3-8b on `re2-tt-059`, `re2-tt-060` | 60 / 56 / 57 | 0.133 / 0.018 / 0.035 |

**In both sets, every rule's outcome is the same as in the main analysis** (Tier 0/1, G1a, G1b, G1d, G1f, G1c, G1e),
as are the lead question and the G1d model. The flagged runs change no Gate 1 outcome. AC@1 moves only in the third
decimal (qwen3-14b 0.017 → 0.018, qwen3-8b 0.033 → 0.035 in `all_flagged`; gpt-oss-20b unaffected). The G1c order
and its among-4/5/7 order are identical in both sets. No banner is needed under D11, because nothing differs.

## 5. Findings for Stage 2

These come from the G1c coding set (checks vs coded failure modes, `failure_modes/g1c_summary_v1.json`, after
consistency correction 2) and are inputs to Stage 2, not Gate 1 outcomes.

1. **Checks 1 and 2 often miss the failure they are mapped to.**
   - On the 10 runs coded M2, check 2 fails 3, passes 7 and abstains on none.
   - On the 15 runs coded M1, check 1 fails 9, passes 1 and abstains on 5. The rule-7 kinds of M1 are not caught by
     check 1's cited-but-unseen test.
   - On the 2 runs coded M3, check 3 fails none (1 pass, 1 abstain).
   - Rohit's diagnosis of check 2 (#37 and chat; diagnosis only, nothing tuned): it counts "5 in a row" on 1-second
     points, while the istio values change only every few seconds, and its robust-z bound can fall inside the
     baseline's own spread. His proposed fixes are persistence counted in real samples, a point outside the baseline
     band, and a direction field on claims (a diagnosis schema change: version bump, prompt change and a real-Ollama test, so it needs Adhi's sign-off). **They wait until G1a is recorded**, because 9 of the 13 runs he read
     were pilot cases.
2. **Checks 4 and 7 address none of the observed failures** (0 coded runs each). That is why the rules give check 5
   first among 4/5/7. For the 7 M5 runs the cross-tab has no automatic status for check 5 (`(none)`).
3. **M7 is invisible to the prototype: 26 of 60 coded runs, 43.3% (CI 31.9% to 57.7%).** No check addresses it, and
   strengthening checks 4, 5 and 7 cannot reduce it. On those 26 runs check 1 passes 15, fails 10 and abstains on 1;
   check 2 passes 16, fails 2 and abstains on 8; check 3 abstains on 23.

## 6. Deviations from the plan and the signed-off rules

- **D8, open-weights roster.** The budget is $0 and Stage 1 ran three local Ollama models (`gpt-oss-20b`, `qwen3-14b`,
  `qwen3-8b`) instead of a frontier sweep; "frontier model" in the rules means a model of this roster
  (`deviations.md`). The plan text still lists the original candidates.
- **D11, rerun.** Sweep `7812a7` was set aside for setup failures (117 of 180 runs affected) and the whole sweep was
  rerun on agent 0.7.1 as `a09b6f`. The rerun was not a rerun of selected runs. Seven flagged runs are handled by the
  sensitivity views (section 4), not by exclusion.
- **D12, G1e single pass.** G1e's prototype is the single-pass verifier (`max_retries = 0`), not the main study's OpsPilot
  arm with retries.
- **D9 (e), (f), time instead of cost.** G1d's tie-break and RQ3 use time per case and per accepted diagnosis, valid only
  because all roster models ran on Rohit's Mac, one at a time, under the same load. Rohit's confirmation (#81): every
  sweep, judge and pilot run used for Gate 1 ran on his Mac, one model at a time, with no other model work running at
  the same time. The Mac was otherwise lightly used but not strictly controlled, so timings compare well but are not
  from a locked-down machine.
- **Second-coder replacement (`18365c`).** See G1c. Its first coding stays in the G1c counts.
- **Failure-mode consistency correction 2.** Nine of the 19 effective-M2 runs were recoded by an operational form of
  rule 9 agreed and posted on #37 before it was applied (see G1c). Independent codes and κ are untouched.
  It was applied **after κ and the G1c counts were computed**, prompted by Rohit's check 2 diagnosis (D13 keeps the check
  owner out of adjudication; the codes stayed the coders' call). Both coders had seen results under the original
  criterion before the 15 s amendment was proposed and withdrawn. The G1c conclusions do not depend on the corrections:
  order among checks 4/5/7 and residual: independent primary codes, check 5 first, 35% (21 of 60); after discussion
  and rule A, before correction 2, check 5 first (stable in 99.7% of resamples), 30% (18 of 60); final, check 5 first
  (99.7%), 43% (26 of 60).
- **Failed judge runs count as abstains.** The 23 failed judge runs (8 gpt-oss-20b HTTP 500s, 15 qwen3-14b guard
  stops) are judge abstains under metrics.md §3 rule 6, as recorded in D14 point 3, and are setup-caused.
- **Scope change: checks 4 and 7.** They are Must tier in the plan, but run only in the secondary variant, not the main arm, on the evidence in section 6a.
- **Point estimates decide (G1c, G1d and G1e).** κ 0.79 is used rather than its CI's lower bound 0.41; G1d ranks models by their AC@1 point estimates, and G1e reads the head-to-head gap at its point estimate (its CI spans zero). This choice was made after the results were seen (section 6a).
- **No Gate 1 meeting.** Gate 1 is signed off in writing on #81, by each member's approval, instead of the plan's shared Gate 1 meeting (section 6a).
- **Adhi's Gate 1 list on issue #37.** Items 4 (judges) and 5 (G1f not triggered under D8) and the judge-abstain
  decision are recorded in D14 (2026-11-24, agreed on #37 by all four). D13 was decided and merged with #67 (codebook v1 after calibration; κ ≥ 0.6, adjudication, G1d with no second model).

## 6a. Team decisions at sign-off

Agreed on #81.

- **Point estimates decide; CIs are reported prominently.** This is a choice made **after the results were seen**,
  and it is stated as such here. Where a CI spans zero or the rule's margin, the record says so next to the point
  reading.
- **Both arms.** Main-study arm: checks 1, 2, 3 and 5. Secondary variant: the full system (checks 1–5 and 7, with 4 and 7 untuned and their guards off) on the same diagnoses: no model calls, reported as exploratory, fixed now and frozen at M2 before any held-out run (proposed by Pavani; Rohit said he was fine either way and Adhi supported it; agreed on #81; recorded in D15). Checks 4 and 7 are reported as negative findings, not reworked.
- **Exploratory evidence for those negative findings** (from #76 and #77, which are open and held until G1a, not merged; a dev sample of 15–22 cases measured during the Gate 1 review, untuned, not pre-registered): check 4 passes 73% of wrong services with a path to the symptom (correct paths are one hop, and most services are anomalous); check 7's two sources are mostly istio and span latency from the same requests, so not independent.
- **Gate 1 is signed off in writing on #81 instead of in a meeting.** This is a deviation from the plan's shared
  meeting duty (all four attend the Gate 1 meeting).

## 7. Limitations

- **Low accuracy.** AC@1 is 0.133 (gpt-oss-20b), 0.017 (qwen3-14b) and 0.033 (qwen3-8b). The models are small
  open-weights models; the study measures a verifier on weak agents, not frontier ones.
- **Invalid submissions.** Of the 45 invalid_submission runs, the report counts 20 with a "path too short" error among
  their reasons (gpt-oss-20b 9, qwen3-14b 7, qwen3-8b 4; reasons overlap, so this is not an exact split). The report
  does not separate non-path claims, so the `path: []` retry-message effect
  (`docs/verifier/HANDOFF_verifier.md`) is not quantified here. These are a property of the prompt and retry text as
  frozen for the rerun, not only of the models.
- **Context limits.** All 27 api_error runs are context-limit errors (qwen3-14b 15, qwen3-8b 12): a setup limit
  (`docs/agent/RUNBOOK.md`), not a model mistake.
- **RE3 Train Ticket.** Check 3 always abstains there (the symptom service `ts-ui-dashboard` has no latency metric;
  `failure_modes.md`, `DECISIONS.md`), so M3 coverage on those cases is missing, not zero.
- **The M7/M8 share no check addresses:** 26 of 60 coded runs, 43.3% (CI 31.9% to 57.7%); 40% under the 15 s sensitivity.
- **The full G1c order is not robust** (54.1% of resamples; it changes under the alternative modes). Only the
  4/5/7 order is decision-grade.
- **G1e rests on few accepted cases.** The head-to-head gap CI [−52.4, +8.5] spans zero; the qwen3 rows are very thin.
- **Agreement.** κ = 0.79 has a wide CI [0.41, 1.0] (15 second-coded runs).
- Seven flagged runs with unresolved or setup-caused stops (section 4); the six borderline ones cannot be measured now.
- One repeat per case and model; bootstrap CIs are wide at N = 60 (41 groups).
- Several verdict-arm intervals are undefined in many resamples (the report says so); precision at matched coverage is
  not reported here.
- The reserved groups (D6) count in G1b, G1d and G1e (D12) but not in building checks or failure-mode coding.
- **G1a "persists" is a limitation, not an open gate item.** The disjoint re-measurement was not produced (team
  decision at sign-off, above: agreed on #81). The lead is provisional on it.
- Dev set only; the test set is sealed and not used.

## 8. Thresholds used

From `configs/eval.toml` (hash in section 0), signed off 2026-11-15 (#22) unless noted:

- G1a agreement threshold 0.9; ε = 5 points (P2 proposal only).
- G1b rate threshold 0.1; τ = 0.8.
- G1d δ = 5 AC@1 points.
- G1e margin 5 points.
- G1f budget $0 (D8); planned case runs unset.
- Failure modes: κ minimum 0.6; sample size 60; census max 60; second-coder fraction 0.25, minimum 15; seed 20261116.
- Coverage target 0.5 and match tolerance 0.05 appear in the config; the config is the source, and the plan's
  `(e.g. 50%)` remains only an example. Stage 3 uses them, not Gate 1.
- Bootstrap: B = 10000, seed 20261112; chance seed 20261113; pilot seed 20261115; reserved seed 20261114.
- Success margins (poisoning rise 5 points; precision margin vs filter and vs judge 5 points) are in the config but
  apply to Stage 3, not Gate 1.
