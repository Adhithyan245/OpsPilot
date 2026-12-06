# 10. Threats to validity

Owner: Sonika. Status: **written from decided documents; contains no results.** Each threat says what could go
wrong, what the design does about it, and what remains. Threats that are limitations of scope are in
[section 9](09_deviations_limitations.md).

## 10.1 Internal validity: could the comparison be unfair or biased?

| Threat | What the design does | What remains |
|---|---|---|
| **Test-set leakage** | Group split by `(dataset, system, root_cause_service, fault_type)` with 0 groups on both sides; sealed labels held only by Sonika; nothing tuned or run on test before M2; guards refuse `splits/test*` and `data/sealed/`; the held-out run happens once | The store's `valid_services` metadata was computed from all 360 cases, but only from telemetry presence and without labels, and that telemetry is model input at test time too (split_spec.md §6). No access to the test side is recorded before M2 [RESULT: confirmation of no test access before M2; section 12; Sonika, Stage 3 run record] |
| **Tuning on the evaluation data** | All tuning on dev; thresholds fixed in `configs/`; every provisional value is tuned or confirmed at task 2.9 and then frozen at M2 (D5). The tuning harness keeps the pilot cases locked until the committed Gate 1 decision record is hash-pinned. The 2.9 selection rule, grid and case list were fixed before the run | Dev is small. The reserved groups protect only the re-measurement, not later tuning on the remaining dev data. **The one adopted setting (check 2 `distinct_samples`) won at the rule's minimum margin of 2 diagnoses, did not change gpt-oss-20b, and its known weakness on held steps is not exercised by the 75 tuning diagnoses** (section 9.7; #107, #120). A tie with `samples_or_duration` was settled only by the pre-registered sweep-order tie-break |
| **Re-measurement contaminated by strengthening** | Ten whole groups (32 cases) are reserved and not inspected while checks 4, 5 and 7 are strengthened (D6); the draw was by a seeded hash before any pilot result | The RE3-only pool for the four extra groups was confirmed after the draw. It was not redrawn, because the result was known |
| **Cherry-picking runs or seeds** | One seed fixed per purpose before results (bootstrap, chance, reserved, pilot, failure-mode sample); the first diagnosis is shared across arms; the held-out run is once; a negative result is reported as found | The repeated-run subset was cut (#37, 2026-12-01), so run-to-run variation is not measured (section 9.4, point 10) |
| **Unequal evidence or effort across arms** | The judge sees the same evidence as OpsPilot, with a recorded prompt-effort budget; all verdict arms read the same first-pass diagnosis; matched coverage rather than raw accept rates | **The judge's prompt is frozen as first written and never tuned (D17), while OpsPilot's thresholds were tuned on dev at task 2.9.** The effort is not equal in kind, and that **favours OpsPilot**: any OpsPilot advantage over the judge is against an untuned judge, so it may overstate the advantage over a judge whose prompt had been tuned. Recorded prompt-effort budget (rule 7.7, `docs/agent/JUDGE_ARM.md`): 15 tool calls, 20 turns, reply cap `min(8000, the model's cap)`, the same guard and result cap as the agent. This is a departure from task 2.5's "tuned prompt" (section 9.5, D17) |
| **Judge ordering** | OpsPilot and the filter order by verdict tier first; the judge is given the same rule (`tier_first`) so the verdict arms are compared under one ordering | This is a proposal awaiting sign-off, and the alternative (confidence alone) can be reported as a sensitivity curve |
| **Confidence as a hidden driver** | OpsPilot's curve ends with the agent's own confidence as a third key; a (tier, score)-only curve is plotted beside it so the verifier's contribution can be separated | The (tier, score)-only curve is an addition by the report's author, not a team decision |
| **Matched coverage not reached** | Realised coverage is printed; a comparison whose arms differ by more than ±5 points of coverage is flagged "not matched"; an arm that never reaches the target is flagged | With ties, coverage can overshoot the target. Verdict arms give one operating point, so matching relies on the curve |
| **Non-submitted runs favouring weak models** | The denominator is always `N`; non-submitted runs count as wrong and abstained; `c_max` and status counts are reported | G1b uses submitted diagnoses as its denominator (signed off), which could favour a model that submits rarely; the rate over `N` is reported beside it |
| **Single arm scored with its own input** | Check 2 deliberately avoids the K series that BARO ranks, to stay independent of BARO | Check 5 reads the series BARO ranks, and the prototype checks 4 and 7 may also depend on shared signals. That makes the check-ablation (Alternative A) and the BARO-onset ablation (task 3.3) the right controls. Agreement with the filter is exactly what G1a tests |
| **Vacuous checks** | The path check requires a directed, every-hop-anomalous path, and a random-wrong-service control (task 3.4) measures how often a wrong service passes | On the one case examined the control would pass wrong paths. The trigger value in the risk register is still `[NEEDS]`, so the report states the measured rate and does not apply a threshold |
| **Failure-mode coding bias** | Coder blind to the automatic columns until saved; a blind second coder (not the owner of the checks) on a seeded subset; calibration on about 8 runs with wording frozen after; check-level agreement and Cohen's κ reported; rank stability tested | The agreement threshold is open; the coding is of a sample; the mapping is a judgement; the codebook is a draft until signed off. M7 and M8 are residual by design |
| **Checks that cannot see what they are meant to check** | Check 5 abstains or is not applicable where it has no library entry or no K series; checks 4 and 7 are untuned and run only in the exploratory variant | **Check 5 no longer checks RE3 code-level fault types** (f1–f5 dropped, #111; no entry gives "not applicable", #92), so wrong claims of those types are judged by checks 1–3 alone. Check 2 was over-permissive at Gate 1: it passed 7 of 10 runs coded M2. A claimed `unknown` type is likewise outside check 5 (G1c count only, #128). These limit what the main arm can reject (section 9.5) |
| **Run-once and freeze gaps on the held-out path** | The freeze check runs before any test case ID is read; run-once uses a committed marker and a lock; the ledger logs every label read with its reason | Gaps found after merge (#127: the agent-config override, no history check in the driver and verifier, interruption handling, one cut-off-log rule) must be closed before the freeze record is written. [PENDING: which #127 items were closed before M2, listed by item (section 9.9); Adhi and Rohit] If any stay open, a held-out run could be repeated or run with a config the freeze did not hash, and the report says so |
| **Review bypassed on some merges** | Branch protection on `dev` (D10); the review rules of D18 | #100 and #106 merged on relayed approvals with a change request dismissed by hand (section 9.12); the held-out code was partly reviewed after merge (#127) |
| **Versions differ between Gate 1 and the main study** | Each record states the versions it was produced with; Gate 1's result is not re-derived | The main arm differs from the Gate 1 prototype (check 5, `distinct_samples`, retries, judge 0.2.1); Gate 1's numbers describe the prototype, not the main arm (section 9.11) |
| **Implementation errors in the harness** | Hand-made fixtures and synthetic tests; every verdict is replayable from stored evidence with no model calls and must match except its timestamp; a script checks provisional values against the configs; the harness stops on unset keys and unpriced calls | Tests use fixtures, not real data. Not every definition has run on a real sweep before Stage 3 |

## 10.2 Construct validity: do the metrics measure what the question asks?

- **"Wrong or unsupported."** *Wrong* is a service-level mismatch with the label. *Unsupported* is defined as citing
  evidence no tool returned. This captures invented citations, not a true statement that is poorly supported, and
  it is a proposal in metrics.md §12.1 whose sign-off is to be confirmed. It does not capture a claim whose text
  contradicts a returned record.
- **Label granularity.** Service-level correctness ignores fault type, and a "right service, wrong fault" diagnosis
  counts as correct for the primary metric. The strict variants are reported as a sensitivity analysis.
- **Accepted precision is conditional.** Precision can look high at tiny coverage, so it is always printed with
  coverage and the number accepted, and the comparison is at matched coverage.
- **The judge's confidence** is defined as the probability that the diagnosed service is correct. It is a
  self-reported number from an LLM and may be coarse or bunched; the number of distinct ranking values is reported
  per arm.
- **Cost under $0.** Cost per accepted diagnosis cannot be computed, so RQ3 cannot be assessed on money. The team
  decided that time per accepted diagnosis stands in (D9 (f)); it is reported in section 8 as point estimates.
- **BARO as a baseline.** The filter accepts only when BARO's top-1 service equals the diagnosed service, with ties
  abstaining and a pinned RCAEval version; a different filter rule (for example top-3) could behave differently.

## 10.3 External validity: how far do the results generalise?

- **Open-weights models only** (section 9.1). No claim is made about frontier models.
- **Benchmark faults.** Three demo systems with injected faults, 360 cases; the group split means results describe
  new fault groups within these systems, not new systems.
- **Per-system and per-dataset results are small.** Subsets such as RE3 alone (90 cases in total) can have too few
  groups for an interval (fewer than 10 groups gives point estimates only).
- **Production incidents differ.** Real incidents have unlabelled causes, partial telemetry, change events (check 6)
  and adversarial or noisy logs that the poisoned variant covers only in part. The shadow pilot in the roadmap is
  the test of that, not this term.
- **Ingestion choices.** The common UTC schema, evidence IDs, trust tags and per-service baselines are our design;
  other ingestion choices could change which onsets are detected. Onset detection uses a robust z-score with
  provisional parameters frozen at M2.

## 10.4 Conclusion validity: are the statistics sound?

- **Correlated cases.** The primary bootstrap resamples whole groups, because repeated injections of one fault are
  correlated; a case-level interval is reported only as a sensitivity check.
- **Few groups.** The sweep has 41 groups and dev 47; the test set has 70 groups. With fewer
  than 10 groups no interval is reported.
- **Multiple comparisons.** Several arms, models and metrics are compared. The success thresholds are fixed in
  advance (precision margins over both baselines, each with an interval excluding 0, and a poisoning rise limit),
  and no further adjustment is planned; secondary results are labelled secondary.
- **Undefined resamples** (empty accept sets, curves that do not reach `c_cmp`) are excluded and counted beside the
  interval; above 5% of resamples, no interval is shown.
- **Point estimates decided Gate 1, and the choice was made after the results were seen** (D15 (6), #81). Several
  intervals span zero or the rule's margin: κ 0.79 has a CI of [0.41, 1.0] against the threshold 0.6, and the G1e gap
  (−8.3 points) has a CI of [−52.4, +8.5]. Had the lower bounds decided, G1c's agreement condition would not have been
  met. The reading does not extend to the Stage 3 success criteria, which stay as signed (D16 (3)).
- **Sealed labels are read more than once.** The ledger logs every read with its reason: the main analysis, the 4.1
  overlay build and the 4.1 analysis (section 9.10). Each is recorded, and none is used to change a frozen parameter.
- **Retries.** The retry loop changes which diagnosis is final; the primary analysis uses attempt 1, and the
  final-attempt result is a separate labelled analysis.

## 10.5 Reproducibility threats

- Local-model nondeterminism and silent context truncation by the serving layer. The agent records the model ID,
  digest and context size, and stops a run instead of continuing on a cut prompt (agent guards, versions 0.4.x).
- Models served by Ollama on one machine; digest pins are in `configs/agent.toml`, and the Ollama version is taken from
  the run operator's notes.
- **Decoding.** Fixed decoding was introduced in agent 0.5.0 (merged in #47); the rerun runs on agent 0.7.1 (#53). The exact
  version is recorded in the rerun's manifest. Each run sends a fixed seed and the model's own temperature (if a build
  declares none, none is sent and `temperature_source` says so), both
  recorded in the run record's `ollama` block (`seed`, `seed_base`, `temperature`, `temperature_source`). The seed is derived per
  run from the base seed in `configs/agent.toml` and the run's identity (role, case, repeat, attempt; for the judge also the
  judged run's ID; `loop.run_seed`), so repeats of a case differ. The temperature
  is the default each model's Ollama build declares (read from `/api/show` on the run's first request), not a team-chosen value, so sampling is still random. Run-to-run variation is **not measured**: the repeated-run subset was cut (#37,
  2026-12-01; section 9.4, point 10). Results are read with it in mind, and the two observations below are the only
  evidence.
- **Ollama runs are not exactly reproducible (rule 7.6).** With the same seed and the same first prompt, `gpt-oss` gave
  190 output tokens in one run and 106 in another (Rohit's run, posted on #37: https://github.com/Adhithyan245/OpsPilot/issues/37#issuecomment-7334252381). In Rohit's #114 check the same seed gave
  matching token counts on the first two calls and a different one on the third (109 vs 90). The likely cause is the
  prompt cache; this has not been tested. A recorded seed therefore does not guarantee the same run, and no repeated
  subset exists to measure the variation.
- Verifier and router are deterministic and replayable from the audit log and stored evidence; model runs are not
  re-run in replay. [RESULT: replay match rate on the held-out verdicts; section 12; Rohit, task 2.4 / 5.1]
