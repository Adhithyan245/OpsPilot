# 5. Results: Stage 1 sweep and the Gate 1 decision

Owner: Sonika (sweep runs: Adhi; pilot runs: Rohit). Status: **written from the Gate 1 decision record
([gate1_decision_record.md](../eval/gate1_decision_record.md)), final and signed off in writing on #81 (D15 (6)).**
Every number here is copied from that record; nothing was recomputed for this section. All figures are **dev only**:
the 60-case sweep, a 32-case pilot and the failure-mode coding. No main-study result is in this section, and none
uses the test split. The method is in [section 4](04_evaluation_design.md).

**How to read the outcomes.**

- **Point estimates decide; CIs are reported beside them.** The team chose this at sign-off, **after the results
  were seen** (decision record 6a; D15 (6)). Where a CI spans zero or a rule's margin, this section says so next to
  the point reading. The choice covers Gate 1's rules only, not the Stage 3 success criteria (D16 (3)).
- **Open-weights roster.** "Frontier model" in the rules means a model of the three-model Ollama roster (D8). The
  results are about weak agents (section 9.1).
- **Which sweep.** The rerun `sweep-20261120T015320Z-a09b6f` (agent 0.7.1) is the sweep; `7812a7` was set aside
  (D11) and is not an input. Sources and hashes of every input are in the record's section 0.

## 5.1 The sweep

60 dev cases, three models, one repeat. A case that did not submit counts as wrong. 95% CIs are cluster bootstrap
(B = 10000, seed 20261112, 41 groups).

| Model | Submitted | AC@1 | AC@3 | Time per case (s) |
|---|---|---|---|---|
| gpt-oss-20b | 28 | 0.133 [0.048, 0.233] | 0.150 [0.062, 0.254] | 184.5 [168.6, 200.1] |
| qwen3-14b | 38 | 0.017 [0.000, 0.053] | 0.083 [0.018, 0.161] | 175.6 [130.3, 229.9] |
| qwen3-8b | 21 | 0.033 [0.000, 0.088] | 0.033 [0.000, 0.088] | 271.2 [219.4, 324.6] |

*Table 5.1. Source: Gate 1 decision record, section 2.*

- **Validity:** valid for decisions. Every case has a repeat-1 record for each model; no unpriced call; every model
  prices at $0 (D8).
- **Run statuses (180 runs):** 87 submitted, 45 invalid_submission, 27 api_error, 19 max_tokens, 2 no_submission
  (matches D11). Non-submitted share: gpt-oss-20b 0.533, qwen3-14b 0.367, qwen3-8b 0.650.
- **All accuracies are low.** The sweep measures a verifier on weak agents. The 27 api_errors are context-limit
  stops and 20 of the 45 invalid submissions mention a too-short path, so part of the failure is the frozen setup,
  not only the models (section 9.4).

## 5.2 Failure modes (task 1.8, rule G1c)

Method: section 4.8. Codebook v1 (D13).

| Item | Result |
|---|---|
| Coded runs | 60 codable runs in 30 groups, 38 cases, three models (reserved groups skipped, D6) |
| Second coder | 15 runs second-coded; one (`18365c`) was unblinded and replaced by the next seeded run; 8 calibration runs excluded from agreement |
| **Agreement at the check level** | **κ = 0.79, 95% CI [0.41, 1.0]** (threshold 0.6, D13 (a)). The point estimate clears it; the CI's lower end does not |
| Order by failure-mode count (all checks) | check 1 (15), check 2 (10), check 5 (7), check 3 (2), checks 4 and 7 (0 each) |
| **Among checks 4, 5 and 7** | **check 5 first** (7 runs), then 4 and 7 (0 each). The same ranking in 99.7% of bootstrap resamples and when the 17 ambiguous runs take their alternative mode |
| Full order | **not robust**: the same ranks in only 54.1% of resamples. Only the 4/5/7 order is decision-grade |
| **Residual (M7 and M8, no check addresses them)** | **26 of 60 coded runs, 43.3% (95% CI 31.9% to 57.7%)**; 40% under the 15 s sensitivity of consistency correction 2 |

*Table 5.2. Source: decision record, G1c and section 5.*

[RESULT: raw agreement and Cohen's kappa at mode level (the check-level κ is above); Table 5.3; Sonika, task 1.8]

Two **consistency corrections** were applied to the coding after κ was computed (rule A, moving four runs to M1;
an operational form of rule 9, recoding 9 of 19 runs, posted on #37 before it was applied). They are listed in
section 9.6. The conclusions do not depend on them: check 5 is first among 4/5/7 before and after, and the
residual is 35%, 30% and 43% under the independent codes, after rule A and after both corrections. The findings
for Stage 2 (checks 1 and 2 often miss the failure they are mapped to; checks 4 and 7 address none of the observed
failures; M7 is invisible to the prototype) are in the record's section 5.

## 5.3 Gate 1 rules, applied

One row per rule, in the signed-off precedence order (G1a, G1b, G1d, G1f, G1c, G1e).

| Rule | Measured | Threshold | Outcome |
|---|---|---|---|
| **G1a** BARO-agreement pilot | **70.6% (12 of 17)** on the 17 submitted attempt-1 diagnoses of gpt-oss-20b in the 32-case pilot (15 not submitted). Both accept 1; both do not accept 11; OpsPilot accepts and the filter does not 5; the reverse 0 | 90% | **does not hold.** G1b decides the lead. The "persists after strengthening" part is **not measured** (a limitation, section 9.4) |
| **G1b** wrong-but-confident, best model | gpt-oss-20b **68% (19 of 28; 95% CI 51.6% to 84.9%)** of submitted; 31.7% [21.2%, 42.6%] over all 60. Alongside: qwen3-14b 73.7%, qwen3-8b 76.2% | below 10% | **no change**: far above the threshold, so the core question stays the lead |
| **G1d** main-study models | top by AC@1: gpt-oss-20b 0.133; the next, qwen3-8b, 0.033; none within δ = 5 points | δ = 5 AC@1 points | **the main study uses gpt-oss-20b alone** (D13 (c)); no second model. CIs beside: 0.133 [0.048, 0.233], 0.017 [0.000, 0.053], 0.033 [0.000, 0.088] |
| **G1f** projected cost | $0 per case for every model, budget $0 | exceeds budget | **not triggered** under D8 (D14 (2)) |
| **G1c** check build order | see 5.2 | always | **check 5 first among checks 4, 5, 7**; κ 0.79 used at its point estimate (the CI's lower bound is 0.41) |
| **G1e** judge vs prototype | judge minus prototype at OpsPilot's coverage: **−8.3 points, 95% CI [−52.4, +8.5]** (judge 33.3% at realised coverage 30.0%; prototype 41.7%, CI 12.5% to 71.4%) | within 5 points | **continue either way; reported as found.** The prototype is numerically ahead, but the CI spans zero, so the data cannot separate the two. The 5-point margin is not met (`matches` false) |

*Table 5.4. Source: decision record, section 2.*

Notes on the rows:

- **G1a's pilot** runs the single-pass verifier of checks 1 to 3 (`configs/verifier_pilot.toml`, no retries), not the
  main study's arm (D12). The report's extra note (a proposal, not a rule): the upper bound of the 95% interval for
  OpsPilot minus the filter is 66.7 points against ε = 5, so not below ε; the point difference is 27.8 points.
- **G1e's judge** is gpt-oss-20b judging gpt-oss-20b's diagnoses (D14 (1)). The qwen3 rows rest on very few accepted
  cases and decide nothing.
- **23 judge runs failed on setup** (8 gpt-oss-20b HTTP 500s, 15 qwen3-14b guard stops). Each counts as a judge
  abstain (metrics.md §3 rule 6; D14 (3)); none was rerun. **Sensitivity:** excluding the 2 headline cases whose
  gpt-oss-20b judge run failed, the gap is −12.1 points, CI [−61.4, +4.2], so the prototype is numerically ahead and
  the interval still spans zero. Excluding all 8 failed cases gives the same. G1e's outcome is the same in every set.

## 5.4 Gate 1 decision

Signed off in writing by each member's approval of PR #81 (no Gate 1 meeting; D15 (6)). From the record:

- **Lead research question:** unchanged, the core question (G1a does not hold; G1b changes nothing). It is
  **provisional** on G1a's unmeasured "persists" part.
- **Main-study model:** `gpt-oss-20b` alone, as agent and as judge (D13 (c), D14 (1), D16 (6)).
- **Check build order:** check 5 first among 4, 5 and 7. Checks 4 and 7 are built but not strengthened: the main
  arm is checks 1, 2, 3 and 5; the full system (checks 1 to 5 and 7) is a secondary, exploratory variant; both are
  frozen at M2 (D15 (5)). Checks 4 and 7 are reported as negative findings. The exploratory evidence (a dev sample
  of 15 to 22 cases, untuned, not pre-registered): check 4 passes 73% of wrong services that have a path to the
  symptom; check 7's two sources are mostly istio and span latency from the same requests.
- **Open at sign-off:** G1c's tie-break for equal counts (checks 4 and 7 tie at 0). G1d's time-per-case tie-break
  (D9 (e)) was not needed.

## 5.5 Sensitivity: flagged runs excluded (D11)

The seven flagged runs (D11, "Flags on the rerun", fixed before anyone saw accuracy) are left out in two views.
**Every rule's outcome is the same as in the main analysis**, and so are the lead question and the G1d model.
AC@1 moves only in the third decimal (qwen3-14b 0.017 to 0.018 and qwen3-8b 0.033 to 0.035 in `all_flagged`;
gpt-oss-20b is unaffected). The main analysis decides.

## 5.6 What follows into the main study

Gate 1 is the only result in this section; main-study results are in section 6.
[RESULT: the frozen main-study configuration (model, arms, config hashes, M2 freeze record); Table 6.1; Rohit and Sonika, M2]

## Draws from

[gate1_decision_record.md](../eval/gate1_decision_record.md) · [gate1_rules.md](../eval/gate1_rules.md) ·
[failure_modes.md](../eval/failure_modes.md) · [metrics.md](../eval/metrics.md) ·
[verifier/PILOT.md](../verifier/PILOT.md) · [agent/RUNBOOK.md](../agent/RUNBOOK.md) ·
DECISIONS.md D8, D11 to D15.
