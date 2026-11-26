# 6. Results: held-out evaluation

Owner: Sonika. Status: **outline; every result is pending Stage 3.** Numbers come only from the single held-out run
after M2 (task 3.1); none is computed, previewed or tuned before. The test split is sealed. Method in
[section 4](04_evaluation_design.md).

## Outline and placeholders

1. **Set-up of the run.** M2 reached and parameters frozen; hash of the sealed file checked before opening; the run
   executed once. [RESULT: date of M2, frozen config hash, and the hash check result; Table 6.0; Sonika, Stage 3 run record]
   [RESULT: number of test cases N and number of test groups G with the group-size distribution; Table 6.0; Sonika, Stage 3]
2. **Accuracy and status.**
   [RESULT: AC@1 and AC@3 with 95% CI per model and per ranker (BARO, multi-source BARO, chance); Table 6.1; task 3.2]
   [RESULT: AC@1-strict and AC@3-strict (sensitivity); Table 6.1; task 3.2]
   [RESULT: run-status counts and c_max per model; Table 6.1; task 3.2]
3. **The core question: accepted precision at matched coverage.**
   [RESULT: accepted precision at c* = 0.5 for agent alone, LLM judge (per judge model), BARO-agreement filter and OpsPilot, with coverage, number accepted and realised coverage; Table 6.2; task 3.2]
   [RESULT: OpsPilot minus judge and OpsPilot minus filter, in points, with 95% cluster-bootstrap CI of each difference; Table 6.2; task 3.2]
   [RESULT: whether each success threshold is met (at least 5 points and CI excluding 0) and any "not matched" flag; Table 6.3; task 3.2]
   [RESULT: the same comparison at OpsPilot's own accept coverage; Table 6.2; task 3.2]
   State the answer to the core question in words, positive or negative, as measured.
4. **Risk–coverage curves.**
   [RESULT: risk–coverage curves for all arms, with the OpsPilot (tier, score)-only curve; Figure 6.1; task 3.2]
   [RESULT: AURC over the common coverage range with 95% CI; Table 6.4; task 3.2]
5. **Verifier behaviour.**
   [RESULT: false-rejection rate and not-sure rate per verdict arm; Table 6.5; task 3.2]
   [RESULT: unsupported-diagnosis rate of the agent and of accepted runs per arm; Table 6.5; task 3.2]
   [RESULT: claim consistency, and the share accepted with missing evidence; Table 6.5; task 3.2]
6. **Ablations and sanity checks.**
   [RESULT: BARO-onset ablation for check 2; Table 6.6; Rohit, task 3.3]
   [RESULT: path-check and second-source pass rate on random wrong services; Table 6.7; task 3.4]
   [RESULT: per-check contribution (check ablation, if Alternative A leads); Table 6.8; Rohit and Sonika, per Gate 1]
7. **Breakdowns.** By dataset and system, labelled as subsets, with no interval where fewer than 10 groups.
8. **Retry loop.** A separate labelled analysis on the final attempt.
   [RESULT: final-attempt accepted precision and coverage with the retry loop; Table 6.9; task 3.2]
9. **Failure analysis of wrong accepts.** Which failure modes OpsPilot accepted; the residual M7 and M8.
   [RESULT: failure modes among OpsPilot's wrong accepts; Table 6.10; Sonika, after task 3.1]

## Draws from

[metrics.md](../eval/metrics.md) · [gate1_rules.md](../eval/gate1_rules.md) §5 ·
[split_spec.md](../eval/split_spec.md) · [failure_modes.md](../eval/failure_modes.md) ·
[verifier/VERDICT_RECORD.md](../verifier/VERDICT_RECORD.md) · [verifier/check_definitions_draft.md](../verifier/check_definitions_draft.md)
(vacuous-path finding) · `src/opspilot/eval/`.
