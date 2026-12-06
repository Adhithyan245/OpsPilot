# 6. Results: held-out evaluation

Owner: Sonika. Status: **the main study has run once, on 216 test cases; results are in `docs/eval/results/heldout-20261204/` and
`docs/eval/results/heldout-20261205-4_1/`.** Numbers come only from that single held-out run after M2 (task 3.1);
none was computed, previewed or tuned before. The test split is sealed. Method in
[section 4](04_evaluation_design.md).

## Outline and placeholders

1. **Set-up of the run.** M2 was reached and the parameters frozen on 2026-12-01 (`docs/eval/m2_freeze.json`). The
   M2 freeze record is `1cb79708be705faf761717fdb03c424eb0917da44e8a16b031deef10536c84a9`, at harness commit
   `1024942`. The main analysis read the sealed labels as ledger read number 2 (section 9.10), at harness commit
   `313d6edb4974ff6bcedff39219ad793a5e8032fd`, as the main report records. The labels' SHA-256 is
   `8bce290c664859f7176ea6f252d2f8ef267e6cdbca3fb714846e6f0149696fb7` (216 cases), recorded in the report.
   The run covers N = 216 test cases in 70 groups; one model, `gpt-oss-20b`, which is also the judge. Intervals are
   95% cluster-bootstrap over the 70 groups, B = 10,000. The run was executed once.
   Source: [main_study_report.md](../eval/results/heldout-20261204/main_study_report.md).
   [RESULT: the group-size distribution of the 70 test groups; Table 6.0; Sonika, Stage 3]
2. **Accuracy and status.** Per-arm table, attempt 1 (headline), from the main report. Coverage is the share of cases
   with a submitted diagnosis for agent alone, and the share accepted for the verdict arms and the judge. Intervals
   in brackets.

   | arm | AC@1 | coverage | selective precision |
   |---|---|---|---|
   | agent alone | 0.148 [0.106, 0.194] | 0.468 [0.398, 0.538] | 0.317 [0.232, 0.404] (over submitted) |
   | LLM judge (gpt-oss-20b) | not computed | 0.347 [0.288, 0.409] | 0.373 [0.275, 0.473] |
   | BARO-agreement filter | not computed | 0.019 [0.005, 0.037] | 1.000 [1.000, 1.000] |
   | OpsPilot (main arm: checks 1, 2, 3, 5) | not computed | 0.120 [0.080, 0.164] | 0.269 [0.100, 0.458] |
   | OpsPilot, full system (checks 1–5, 7) | not computed | 0.042 [0.018, 0.069] | 0.333 [0.000, 0.667] |
   | BARO | 0.278 [0.187, 0.376] | 1.000 | not computed |
   | chance | 0.037 [0.014, 0.066] | 1.000 | not computed |

   Agent alone AC@1-strict is 0.023 [0.005, 0.050]. The agent submitted on 101 of 216 cases (c_max 0.468; non-submitted
   0.532). The multi-source BARO arm was not run (section 9.4, item 18). AC@3 per arm is not in the committed per-arm table, so none is given here.
3. **The core question: accepted precision at matched coverage.** The target c* = 0.5 could not be used: the curves
   never reach it for OpsPilot, the judge or the BARO filter, so the comparison is made at OpsPilot's own accept
   coverage, c_ops (D16 (4)). **Neither success criterion is met at c_ops.**
   - OpsPilot minus the main LLM judge: **−15.93 [−36.36, +5.20]** points; the threshold is 5 points.
   - OpsPilot minus the BARO-agreement filter: **−17.52 [−39.14, +4.97]** points; the threshold is 5 points.

   Why, in words: at c_ops (12.0% coverage) the judge is scored on its most confident 12.0% of cases, not on its
   own operating point, where it accepts 34.7%. OpsPilot's accepted answers were less often right than the
   judge's most confident answers, and the intervals include zero, so the data do not show a difference either way,
   but the signed-off criterion needs at least +5 and is not met. The answer to the core question is negative, as
   measured: the deterministic verifier did not accept fewer wrong diagnoses than either baseline at matched coverage.
   The poisoning criterion is in section 7. Rohit's held-out text for this item is in
   [6.3a (verifier_sections.md)](verifier_sections.md#63a-verifier-results-on-the-held-out-set).
4. **Risk–coverage curves.** The curve data for every arm are in
   [main_study_curves.csv](../eval/results/heldout-20261204/main_study_curves.csv); the per-arm and difference
   numbers are in `main_study_arms.csv` and `main_study_differences.csv` in the same folder.
   [RESULT: AURC over the common coverage range with 95% CI; Table 6.4; task 3.2]
   [RESULT: the risk–coverage figure; Figure 6.1; Sonika, task 3.2]
5. **Verifier behaviour.**
   [RESULT: false-rejection rate and not-sure rate per verdict arm; Table 6.5; task 3.2]
   [RESULT: unsupported-diagnosis rate of the agent and of accepted runs per arm; Table 6.5; task 3.2]
   [RESULT: claim consistency, and the share accepted with missing evidence; Table 6.5; task 3.2]
6. **Ablations and sanity checks.**
   Held-out text: [6.6a BARO-onset ablation](verifier_sections.md#66a-baro-onset-ablation-task-33) (Rohit, task 3.3).
   [RESULT: BARO-onset ablation for check 2; Table 6.6; Rohit, task 3.3]
   Held-out text: [6.6b path-check sanity](verifier_sections.md#66b-path-check-sanity-task-34) (Rohit, task 3.4).
   [RESULT: path-check and second-source pass rate on random wrong services; Table 6.7; task 3.4]
   [RESULT: per-check contribution (check ablation, if Alternative A leads); Table 6.8; Rohit and Sonika, per Gate 1]
7. **Breakdowns.** By dataset and system, labelled as subsets, with no interval where fewer than 10 groups.
8. **Retry loop.** A separate labelled analysis on the final attempt, never placed beside the judge's 37.3% selective
   precision. Held-out text: [6.8a (verifier_sections.md)](verifier_sections.md#68a-retry-loop-separate-analysis-not-the-headline).
   [RESULT: final-attempt accepted precision and coverage with the retry loop; Table 6.9; task 3.2]
9. **Failure analysis of wrong accepts.** Which failure modes OpsPilot accepted; the residual M7 and M8.
   [RESULT: failure modes among OpsPilot's wrong accepts; Table 6.10; Sonika, after task 3.1]

## Where the results are

Main study: [docs/eval/results/heldout-20261204/](../eval/results/heldout-20261204/main_study_report.md).
Task 4.1 (poisoning): [docs/eval/results/heldout-20261205-4_1/](../eval/results/heldout-20261205-4_1/README.md).
Rohit's held-out text is linked from items 3, 6 and 8 above and stays in `verifier_sections.md`.

**A note on the line "On dev data these are a rehearsal, not results."** It appears in the results files' success-criteria
section. It is harness template text that also prints on held-out reports; these numbers are the held-out results.

## Draws from

[metrics.md](../eval/metrics.md) · [gate1_rules.md](../eval/gate1_rules.md) §5 ·
[split_spec.md](../eval/split_spec.md) · [failure_modes.md](../eval/failure_modes.md) ·
[verifier/VERDICT_RECORD.md](../verifier/VERDICT_RECORD.md) · [verifier/check_definitions_draft.md](../verifier/check_definitions_draft.md)
(vacuous-path finding) · `src/opspilot/eval/`.
