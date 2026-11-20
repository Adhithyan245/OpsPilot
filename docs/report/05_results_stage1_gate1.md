# 5. Results: Stage 1 sweep and the Gate 1 decision

Owner: Sonika (sweep runs: Adhi; pilot runs: Rohit). Status: **outline; every result is pending.** All figures
here are **dev only**. The method is in [section 4](04_evaluation_design.md); this section holds only results.
Nothing here may use the test split.

## Outline and placeholders

1. **The sweep.** 60 dev cases, three models, first pass shared with the judge.
   - [RESULT: AC@1 and AC@3 with 95% group-bootstrap CI, per model, over all N; Table 5.1; Adhi runs (task 1.4), Sonika metrics (task 1.8)]
   - [RESULT: count of each run status and coverage ceiling c_max per model; Table 5.1; task 1.4]
2. **Failure modes (method in section 4.8).**
   - [RESULT: number of eligible, coded and second-coded runs; Table 5.2; task 1.8]
   - [RESULT: wrong runs per failure mode and per mapped check, with group-bootstrap CI and residual share; Table 5.2; task 1.8]
   - [RESULT: raw agreement and Cohen's kappa between coders at mode and check level; Table 5.3; task 1.8]
   - [RESULT: check build order and its rank stability; Table 5.2; G1c]
3. **Gate 1 rules, applied.** One row per rule, with the measured value, the signed-off threshold, and the outcome.
   - [RESULT: G1a agreement rate on the pilot, with the count of pilot cases not in the rate; Table 5.4; Rohit pilot (task 1.7), Sonika Gate 1 report]
   - [RESULT: G1a re-measured agreement after strengthening checks 4, 5 and 7; Table 5.4; Rohit and Sonika, after Gate 1]
   - [RESULT: G1b wrong-but-confident rate of the top model (of submitted, and over N); Table 5.4; task 1.8]
   - [RESULT: G1d top model and second model; Table 5.4; task 1.8]
   - [RESULT: G1e accepted-precision gap, judge minus prototype, at OpsPilot's coverage, with CI; Table 5.4; task 1.5 and 1.6]
   - [RESULT: G1f projected cost against the budget; Table 5.4; open: planned runs not decided]
4. **Gate 1 decision.** [RESULT: main-study models, check build order and lead research question; Gate 1 decision record; Sonika, Gate 1 meeting]
   Reproduce the committed record, with its date. State which rules were not applied because their inputs are open
   (G1f's planned runs; G1d's tie-break now uses time per case, D9 (e)), as the record says.
5. **Judge versus prototype.** Report the head-to-head as found, whatever the gap (G1e continues either way).

## Draws from

[gate1_rules.md](../eval/gate1_rules.md) · [failure_modes.md](../eval/failure_modes.md) ·
[metrics.md](../eval/metrics.md) · [verifier/PILOT.md](../verifier/PILOT.md) ·
[agent/RUNBOOK.md](../agent/RUNBOOK.md) · the Gate 1 decision record (not yet written) ·
`python -m opspilot.eval.gate1_report` output.
