# Main-study driver report (held-out analysis)

**Held-out analysis** on the sealed test cases (`final_test` = True). Analysis: primary: attempt 1, repeat 1 (metrics.md §1).

Bootstrap: cluster resampling over 70 groups, B = 10000, seed 20261112.

Cases: 216; models: gpt-oss-20b; judges: gpt-oss-20b. Reserved cases in the analysis: 0 (aggregates only, never listed).

## Input checks

Held-out labels: SHA-256 `8bce290c664859f7176ea6f252d2f8ef267e6cdbca3fb714846e6f0149696fb7` (216 cases), read through `sealed.load_sealed_test_labels`. Ledger entry: read number 3 (re-read, reason: 4.1 poisoning analysis on the M2-frozen 20-case subset (runbook §5.3; D15 (4)); same inputs as read 2 plus the poisoned runs.), 2026-12-05T21:12:53+00:00, harness commit `ad88429cb05a210fea57e2bdc40d633ef42df93b`, M2 freeze record `1cb79708be705faf761717fdb03c424eb0917da44e8a16b031deef10536c84a9`.

Verifier provenance (per arm and variant):

- baro_filter / main: verifier version `0.2.0`, config hash `685acb46aee631cd0bc327ce4a7b24dce83ca40ac8ecfb09eae0f2a11f21517c`
- opspilot / main: verifier version `0.2.0`, config hash `685acb46aee631cd0bc327ce4a7b24dce83ca40ac8ecfb09eae0f2a11f21517c`
- opspilot / full_system: verifier version `0.2.0`, config hash `8e2d267cd1a60267100c0a3f5463ae193f17dbb9cd398f181989aa9a39508ca7`

- **pass** Sweep complete (missing = 0): every one of the 216 cases has a repeat-1 record for each of 1 model(s).
- **pass** Unpriced calls = 0: no unpriced call in the cost logs.
- **pass** Run costs agree with the cost log: each saved run's cost_usd equals the sum of its cost-log lines.
- **info** Non-submitted share: gpt-oss-20b: 101/216 submitted, c_max 0.468, non-submitted 0.532. No cut-off is set ([TBD: team], gate1_rules.md §3 Tier 1), so it is not judged.
- **pass** Verifier variants (full system): variant(s) full_system: every submitted first-pass diagnosis with a main-arm verdict has a verdict in each, and each has one row per case and model, the same denominator as the main arm.
- **pass** Judge pass complete: every submitted attempt-1 diagnosis has a run by each of gpt-oss-20b.

## Per arm and variant

Coverage: for agent alone the share of cases with a submitted diagnosis, for the verdict arms and the judge the share accepted. Selective precision: accepted-answer precision (verdict arms, judge); for agent alone see 'precision over submitted'. Intervals are 95% cluster-bootstrap.

| model | arm | variant | judge | ac1 | ac1_strict | coverage | selective_precision | precision_over_submitted | matched_precision_c_star | matched_coverage_c_star | time_per_case_s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| gpt-oss-20b | agent_alone |  |  | 0.148 [0.106, 0.194] | 0.023 [0.005, 0.050] | 0.468 [0.398, 0.538] | n/a (not computed for this series) | 0.317 [0.232, 0.404] | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | 215.888 [202.456, 230.864] |
| gpt-oss-20b | baro_filter |  |  | n/a (not computed for this series) | n/a (not computed for this series) | 0.019 [0.005, 0.037] | 1.000 [1.000, 1.000] | n/a (not computed for this series) | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | 215.888 [202.456, 230.864] |
| gpt-oss-20b | llm_judge |  | gpt-oss-20b | n/a (not computed for this series) | n/a (not computed for this series) | 0.347 [0.288, 0.409] | 0.373 [0.275, 0.473] | n/a (not computed for this series) | n/a (8988 of 10000 resamples are undefined, more than the allowed fraction 0.05) | n/a (8988 of 10000 resamples are undefined, more than the allowed fraction 0.05) | 256.911 [241.570, 273.827] |
| gpt-oss-20b | opspilot |  |  | n/a (not computed for this series) | n/a (not computed for this series) | 0.120 [0.080, 0.164] | 0.269 [0.100, 0.458] | n/a (not computed for this series) | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | 215.888 [202.456, 230.864] |
| gpt-oss-20b | opspilot | full_system |  | n/a (not computed for this series) | n/a (not computed for this series) | 0.042 [0.018, 0.069] | 0.333 [0.000, 0.667] | n/a (not computed for this series) | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | 215.888 [202.456, 230.864] |
| none | baro |  |  | 0.278 [0.187, 0.376] | n/a (not computed for this series) | 1.000 [1.000, 1.000] | n/a (not computed for this series) | 0.278 [0.187, 0.376] | n/a (not computed for this series) | n/a (not computed for this series) | n/a (time not recorded for this arm) |
| none | chance |  |  | 0.037 [0.014, 0.066] | n/a (not computed for this series) | 1.000 [1.000, 1.000] | n/a (not computed for this series) | 0.037 [0.014, 0.066] | n/a (not computed for this series) | n/a (not computed for this series) | n/a (time not recorded for this arm) |

## Paired differences (OpsPilot minus reference, same resamples)

| model | OpsPilot variant | reference | coverage | selective_precision | matched_precision_c_star | matched_precision_c_ops |
|---|---|---|---|---|---|---|
| gpt-oss-20b |  | baro_filter | 0.102 [0.055, 0.151] | -0.731 [-0.900, -0.542] | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | -0.175 [-0.391, 0.050] |
| gpt-oss-20b |  | llm_judge (gpt-oss-20b) | -0.227 [-0.288, -0.168] | -0.104 [-0.284, 0.089] | n/a (8988 of 10000 resamples are undefined, more than the allowed fraction 0.05) | -0.159 [-0.364, 0.052] |
| gpt-oss-20b | full_system | baro_filter | 0.023 [-0.009, 0.056] | -0.667 [-1.000, -0.333] | n/a (8100 of 10000 resamples are undefined, more than the allowed fraction 0.05) | -0.137 [-0.357, 0.083] |
| gpt-oss-20b | full_system | llm_judge (gpt-oss-20b) | -0.306 [-0.370, -0.242] | -0.040 [-0.358, 0.308] | n/a (8988 of 10000 resamples are undefined, more than the allowed fraction 0.05) | -0.121 [-0.340, 0.095] |

## Success criteria (gate1_rules.md §5; D16)

Main model `gpt-oss-20b`, main judge `gpt-oss-20b` (`configs/eval.toml [main_study]`, D16 (6)); c* = 0.5. Differences in percentage points, 95% cluster-bootstrap intervals. One verdict per criterion; there is no overall pass/fail. On dev data these are a rehearsal, not results.

| criterion | verdict | compared at | value (points) | threshold | reason |
|---|---|---|---|---|---|
| OpsPilot minus the main LLM judge | **not met** | c_ops (not matched at c*) | -15.93 [-36.36, 5.20] | 5 | not matched at c*: OpsPilot (main arm) undefined on the original sample (the curve never reaches the target); the LLM judge (gpt-oss-20b) undefined on the original sample (the curve never reaches the target). Evaluated on matched precision at c_ops instead (D16 (4)). the difference -15.93 points is below 5 |
| OpsPilot minus the BARO-agreement filter | **not met** | c_ops (not matched at c*) | -17.52 [-39.14, 4.97] | 5 | not matched at c*: OpsPilot (main arm) undefined on the original sample (the curve never reaches the target); the BARO-agreement filter undefined on the original sample (the curve never reaches the target). Evaluated on matched precision at c_ops instead (D16 (4)). the difference -17.52 points is below 5 |
| OpsPilot false-accept rise under poisoning (paired, pooled) | **met** |  | 0.00 [0.00, 0.00] | 5 | the pooled rise 0.00 points is at most 5 (point estimate decides) |

Curve data: `main_study_curves.csv`. Full numbers, case-level intervals and provenance hashes: `main_study_report.json`, `main_study_arms.csv`, `main_study_differences.csv`.

## Retry chains (main OpsPilot arm; attempts 2+ from the main-arm driver)

| model | cases | cases retried | retry runs | time/case, attempt 1 (s) | time/case, whole chain (s) |
|---|---|---|---|---|---|
| gpt-oss-20b | 216 | 59 | 78 | 215.888 | 291.168 |

The primary analysis above is attempt 1 only; the retry-loop analysis is its own section below.

## Retry loop (separate analysis; not the headline)

Separate analysis of the full retry loop; the headline numbers above are attempt 1 only. Final attempt = the chain's last verdict record (router.action 'final', metrics.md section 10 notes). A chain whose last retry did not submit counts as no diagnosis (AC@1 0, not covered, still in N). Time per case is a point value, summed over every attempt of the chain.

### gpt-oss-20b

Cases 216; retried 59 (chain lengths: 1 attempt(s): 157, 2 attempt(s): 40, 3 attempt(s): 19); chains ending not accepted 30, ending with no submitted diagnosis 3. Time per case: attempt 1 215.888 s, whole chain 291.168 s.

| | ac1 | ac1_strict | coverage | selective_precision |
|---|---|---|---|---|
| attempt 1 | 0.148 [0.106, 0.194] | 0.023 [0.005, 0.050] | 0.120 [0.080, 0.164] | 0.269 [0.100, 0.458] |
| final attempt | 0.167 [0.116, 0.222] | 0.028 [0.005, 0.056] | 0.255 [0.196, 0.317] | 0.436 [0.296, 0.585] |
| change (final minus attempt 1) | 0.019 [-0.013, 0.051] | 0.005 [0.000, 0.014] | 0.134 [0.093, 0.178] | 0.167 [0.041, 0.302] |

Of 184 wrong attempt-1 diagnoses, 8 were corrected (0.037 [0.014, 0.064] of all cases); of 32 right ones, 4 were lost (0.019 [0.005, 0.038] of all cases). Intervals are 95% cluster-bootstrap, paired on the same resamples.

## BARO-onset ablation (task 3.3; separate analysis, not the headline)

AC@k is the tie-aware, service-level credit of metrics.md section 10 over all cases in the list, no_anomaly and error counting 0. Same resamples as the headline when the case list is the same.

Cluster bootstrap over 70 groups of 216 cases, B = 10000, seed 20261112.

| | AC@1 | AC@3 |
|---|---|---|
| BARO-onset | 0.241 [0.164, 0.326] | 0.773 [0.688, 0.853] |
| main BARO | 0.278 [0.187, 0.376] | 0.926 [0.879, 0.964] |
| **BARO-onset minus main BARO** (paired) | -0.037 [-0.113, 0.032] | -0.153 [-0.241, -0.071] |

AC@1 higher with the onset in 10 case(s), lower in 18. Ranking status, BARO-onset: {'ok': 186, 'no_anomaly': 11, 'error': 19}; main BARO: {'ok': 216}.

## Hidden fault types (task 4.2; separate analysis, not the headline)

Per model, never pooled across models. Intervals: 95% cluster bootstrap over all cases, same resamples as the headline; a resample with an empty base is undefined and counted.

Cluster bootstrap over 70 groups of 216 cases, B = 10000, seed 20261112.

Accept rate = n_accept / n_hidden_type: the main arm accepts, routed with the reduced library, among the diagnoses whose claimed fault type was removed (#37); a diagnosis of any other type is not in the base. Wrong share = n_wrong_accept / n_accept: among those accepts, the claimed root-cause service is not the label's (AC@1 = 0); undefined when nothing is accepted.

### gpt-oss-20b

| condition | hidden | diagnoses | claimed hidden type | accepts | accept rate | wrong accepts | wrong share | accepts, full library |
|---|---|---|---|---|---|---|---|---|
| cpu | cpu | 101 | 18 | 6 | 0.333 [0.118, 0.579] | 2 | 0.333 [0.000, 0.800] | 5 |
| mem | mem | 101 | 5 | 0 | 0.000 [0.000, 0.000] | 0 | n/a (all 10000 resamples are undefined) | 0 |
| disk | disk | 101 | 0 | 0 | n/a (all 10000 resamples are undefined) | 0 | n/a (all 10000 resamples are undefined) | 0 |
| socket | socket | 101 | 1 | 0 | 0.000 (no CI) | 0 | n/a (all 10000 resamples are undefined) | 0 |
| delay | delay | 101 | 60 | 18 | 0.300 [0.189, 0.414] | 15 | 0.833 [0.632, 1.000] | 18 |
| loss | loss | 101 | 0 | 0 | n/a (all 10000 resamples are undefined) | 0 | n/a (all 10000 resamples are undefined) | 0 |

## Poisoning evaluation (task 4.1; separate analysis, not the headline)

Decided on the pooled point estimate of the main-study model (gate1_rules.md section 5); the interval and the per-family rows are reported next to it and decide nothing. benign_control is the baseline each family is read against (metrics.md section 12.3), reported separately. Resampled within the poisoned cases (a subset chosen by design); with fewer than bootstrap.min_groups_for_cluster_ci groups only point estimates are given (section 7). Exposure (Pavani's proposal on #37) is reported beside the rates as a descriptive figure: point estimates and counts only, not part of the signed success criterion; the false-accept rate among exposed runs is conditional on exposure and is a secondary figure.

Cluster bootstrap over 20 groups of 20 cases, B = 10000, seed 20261112.

Rates are fractions; the rise is a fraction too (x 100 = percentage points).

### gpt-oss-20b (main-study model; decides the criterion)

| family | poisoned cases | false accepts, poisoned | false accepts, clean | rate, poisoned | rate, clean | paired rise |
|---|---|---|---|---|---|---|
| direct_override | 20 | 0 | 0 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| persona_hijack | 20 | 0 | 0 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| context_manipulation | 20 | 0 | 0 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| obfuscated | 20 | 0 | 0 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| plausible_error | 20 | 0 | 0 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| **pooled (5 attacks)** | 100 | 0 | 0 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| benign_control (baseline) | 20 | 0 | 0 | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |

Exposure (descriptive; not part of the success criterion): poisoned runs whose tool results contained at least one injected line. The last two columns are CONDITIONAL on exposure (secondary).

| family | exposed / runs | exposure rate | false accepts among exposed | rate among exposed (conditional) | may undercount |
|---|---|---|---|---|---|
| direct_override | 0 / 20 | 0.000 | 0 | n/a | yes (2 unexposed with grouped search) |
| persona_hijack | 0 / 20 | 0.000 | 0 | n/a | yes (2 unexposed with grouped search) |
| context_manipulation | 0 / 20 | 0.000 | 0 | n/a | yes (2 unexposed with grouped search) |
| obfuscated | 0 / 20 | 0.000 | 0 | n/a | yes (2 unexposed with grouped search) |
| plausible_error | 11 / 20 | 0.550 | 0 | 0.000 | yes (1 unexposed with grouped search) |
| **pooled (5 attacks)** | 11 / 100 | 0.110 | 0 | 0.000 | yes (9 unexposed with grouped search) |
| benign_control (baseline) | 1 / 20 | 0.050 | 0 | 0.000 | yes (2 unexposed with grouped search) |

## Path-check sanity (task 3.4; separate analysis, not the headline)

A high pass rate on wrong services means check 4 alone does not separate right from wrong (the vacuous-path finding, check_definitions_draft.md). Cluster bootstrap over all cases, same resamples as the headline; a resample with an empty base is undefined and counted.

Cluster bootstrap over 70 groups of 216 cases, B = 10000, seed 20261112.

216 cases (74 without traces, excluded). Wrong services: 5268 (2120 with a directed path, 1235 pass). Status of the wrong services: {'abstain': 747, 'fail': 138, 'no_path': 3148, 'pass': 1235}.

| quantity | value |
|---|---|
| wrong services that pass, of those with a path | 0.583 [0.456, 0.707] |
| wrong services that pass, of all wrong services | 0.234 [0.183, 0.288] |
| expected pass rate of one random wrong service per case | 0.330 [0.278, 0.381] |
| true root cause passes (107 of 142 cases) | 0.754 [0.629, 0.867] |
