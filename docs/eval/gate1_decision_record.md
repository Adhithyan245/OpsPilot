# Gate 1 decision record — DRAFT

> **DRAFT. Not a decision record yet.** This is a skeleton written before the Gate 1 report has been run on the
> rerun. Nothing below is an outcome unless it is cited to a recorded decision. `[FROM REPORT: …]` marks a number the
> report will supply; `[PENDING: …]` marks something the team still has to decide or supply. Remove this banner only
> when every marker is resolved and the team has signed off. Do not point `configs/eval.toml [pilot] g1a_result` at
> this file while it is a draft (`gate1_rules.md`, "Gate 1 decision record and `[pilot] g1a_result`").

- Date of the Gate 1 meeting: [PENDING]
- Attendees: [PENDING] (Adhi, Pavani, Rohit, Sonika)
- Rules and precedence: [`gate1_rules.md`](gate1_rules.md), signed off 2026-11-15 (#22); §3 precedence order below.
- Report commit: [FROM REPORT: git commit]
- Billing reconciliation: not applicable at a $0 budget (D8) [PENDING: Adhi to confirm and say so].

## 0. Inputs

All paths and hashes come from the report's `provenance` and `input_files`. Hashes are placeholders until the report
is run on the final inputs.

| Input | Path | SHA-256 |
|---|---|---|
| Sweep (rerun, D11) | `data/runs/sweep-20261120T015320Z-a09b6f` | folder hash in D11: `8b24f1817ff032dea987e4e861ee2371adcb09af9bec11686db191d71555880c` (2026-11-20) [FROM REPORT: confirm] |
| Case list | `splits/dev_sweep60.csv` | [FROM REPORT] |
| Dev labels | `labels/dev_labels.csv` | [FROM REPORT] |
| Judge pass | `<sweep>/judge` | [FROM REPORT] |
| Agent cost log | `<sweep>/cost_log.jsonl` | [FROM REPORT] |
| Judge cost log | `<sweep>/judge/cost_log.jsonl` | [FROM REPORT] |
| Sweep verdicts (G1e prototype, `configs/verifier_pilot.toml`) | [FROM REPORT] | [FROM REPORT]; verifier config hash `0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55` (D12) |
| Pilot verdicts (G1a) and pilot case list | [FROM REPORT] | [FROM REPORT] |
| Re-measurement verdicts and cases (G1a "persists") | [PENDING: protocol, #37 item 5] | [PENDING] |
| Flagged runs | `docs/eval/flags/a09b6f_flags.json` | [FROM REPORT] (the file's own hash at writing time: `853132183e283cde2a0aab6c9c88eb3afc149eec548f52ff8c090d5b0ccd71a9`; recompute if it changes) |
| G1c summary (`scripts/g1c_failure_modes.py`) | [PENDING: after second coding and adjudication] | [PENDING] |
| `configs/eval.toml` | `configs/eval.toml` | [FROM REPORT] |
| Agent config / roster | `configs/agent.toml` | [FROM REPORT] |
| Set aside, not used (D11) | `sweep-20261117T013013Z-7812a7` | not an input; folder hash in D11 |

## 1. Validity

[FROM REPORT: Tier 0 and Tier 1 checks, `valid_for_decisions`: yes or no, with each failed check named.]

- Sweep completeness: every case has a saved repeat-1 run for every model (`missing = 0`) [FROM REPORT].
- Cost validity: `unpriced_calls = 0` for every model [FROM REPORT]; every roster model prices at $0 (D8).
- Run statuses of the rerun, as recorded in D11: 180 runs, 87 submitted, 45 invalid_submission, 27 api_error,
  19 max_tokens, 2 no_submission [FROM REPORT: confirm].
- Validity is computed on all runs and is the same for the main analysis and both sensitivity views (the flagged runs
  are excluded from measurement, not missing).
- The main analysis counts every run as recorded; the sweep is valid under D9 (e) (D11).

## 2. Rules, in the §3 precedence order

Order: G1a, G1b, G1d, G1f, G1c, G1e (G1d before G1f; G1c and G1e change no lead or model). Each line says what the
rules give; the team's decision goes under it.

### G1a — BARO-agreement pilot

- Rests on: D4/D6 (reserved groups), D9 (b) (pilot model is the top sweep model or a model of its family),
  #37 items 4 and 5 (the "persists" definition and the disjoint re-measurement protocol) [PENDING: item 5 is still
  open in `gate1_rules.md` §4; cite once recorded].
- Pilot model: [PENDING: named by the team; one report takes one `--pilot-model`].
- Agreement rate on the pilot: [FROM REPORT]; threshold 90%.
- Persists after strengthening: [PENDING: needs the re-measurement set].
- Outcome: [FROM REPORT]

Decision: [PENDING]

### G1b — wrong-but-confident rate of the best model

- Rests on: D9 (e) (the "best model" is the G1d top model; AC@1 ties go to the lower time per case); the 10% threshold,
  τ = 0.8 and the definition signed off 2026-11-15 (#22).
- Best model: [FROM REPORT]. Wrong-but-confident rate, share of submitted diagnoses: [FROM REPORT] (95% CI [FROM REPORT]).
- Outcome: [FROM REPORT]. If G1a holds and persists, G1b does not change the lead and its rate is only recorded.

Decision: [PENDING]

### G1d — main-study models

- Rests on: D8 (open-weights roster, $0), D9 (e) (time per case instead of cost), D13 (c) (no second model within
  δ: the top model alone, second model stays Should; Adhi to confirm), D12 and D6 (reserved groups count normally),
  D11 (rerun).
- Top model by AC@1: [FROM REPORT]. Models within δ = 5 points: [FROM REPORT]. Time per case: [FROM REPORT].
- Outcome: [FROM REPORT]

Decision: [PENDING]

### G1f — projected cost against budget

- Rests on: D8 (budget = 0); G1f's planned runs and repeats are still `[TBD: team]` in `gate1_rules.md` §4.
- Outcome: [FROM REPORT]

Decision: [PENDING]

### G1c — check build order

- Rests on: D13 (codebook v1, κ ≥ 0.6 at the check level, adjudication by Adhi, `final_mode`), D6 (failure-mode coding
  skips the reserved groups), `failure_modes.md`.
- Coded runs and sample rule: [FROM REPORT]. Second-coder agreement (κ, check level): [FROM REPORT].
- [PENDING: `final_mode` for the two disagreements, set by Adhi per D13 (b); G1c is not computed until they are
  filled.]
- Order of checks by failure-mode count: [FROM REPORT]; among checks 4, 5, 7: [FROM REPORT]. Bootstrap stability and
  alt-mode stability: [FROM REPORT].
- Residual (M7/M8, no check addresses these): [FROM REPORT: count of coded runs, share].
- Tie-break for equal counts: [PENDING: still `[TBD: team]`].

Decision: [PENDING]

### G1e — head-to-head with the LLM judge

- Rests on: D12 (reserved groups count normally; the prototype is the single-pass verifier,
  `configs/verifier_pilot.toml`, `max_retries = 0`; the head-to-head says so and is not a result about the retry loop).
- Which judge: [PENDING: still open in `gate1_rules.md` §4].
- Failed judge runs: 23. [PENDING: the team's decision on the 23 failed judge runs (rerun, count as recorded, or
  exclude); until it is made, G1e is reported with them as recorded and says so.]
- Margin and coverage tolerance (5 points, ±5 coverage points): signed off 2026-11-15 (#22).
- Outcome: [FROM REPORT]. G1e has no branch; the result is reported as found.

Decision: [PENDING]

## 3. Lead research question

The rules give: [FROM REPORT: lead and whether provisional]. Reason: [FROM REPORT].

Decision: [PENDING]

## 4. Sensitivity: flagged runs excluded (D11)

Flags are from D11 ("Flags on the rerun"), agreed before anyone saw accuracy. File:
`docs/eval/flags/a09b6f_flags.json`. The main analysis decides; the views change nothing in it. qwen3-14b `re2-tt-046`
is in neither view (D11: a status mislabel, counted as recorded).

| View | Runs left out | N per model | Any rule, lead question or G1d model differs from the main analysis? |
|---|---|---|---|
| Main analysis | none | [FROM REPORT] | — |
| (a) `clear_flag_only` | qwen3-8b on `re2-ss-063` | [FROM REPORT] | [FROM REPORT] |
| (b) `all_flagged` | that run, plus qwen3-14b on `re2-ss-040`, `re2-ss-059`, `re2-ss-084`, `re3-ss-021` and qwen3-8b on `re2-tt-059`, `re2-tt-060` | [FROM REPORT] | [FROM REPORT] |

[FROM REPORT: per-rule comparison. If anything differs, say so here in a banner, as D11 requires.]

## 5. Deviations from the plan and the signed-off rules

- **D8, open-weights roster.** The budget is $0 and Stage 1 ran three local Ollama models (`gpt-oss-20b`, `qwen3-14b`,
  `qwen3-8b`) instead of a frontier sweep; "frontier model" in the rules means a model of this roster
  (`deviations.md`). The plan text still lists the original candidates.
- **D11, rerun.** Sweep `7812a7` was set aside for setup failures (117 of 180 runs affected) and the whole sweep was
  rerun on agent 0.7.1 as `a09b6f`. The rerun was not a rerun of selected runs. Seven flagged runs are handled by the
  sensitivity views (section 4), not by exclusion.
- **D12, G1e single pass.** G1e's prototype is the single-pass verifier (`max_retries = 0`), not the main study's OpsPilot
  arm with retries.
- **D9 (e), (f), time instead of cost.** G1d's tie-break and RQ3 use time per case and per accepted diagnosis, valid only
  because all roster models ran on Rohit's Mac, one at a time, under the same load. [PENDING: confirm no run broke that
  condition.]
- **Second-coder replacement (`18365c`).** Run `18365c`'s first code was given to the second coder as a worked example
  on 2026-11-22 before she coded it, so it is excluded from the agreement check and replaced by the next seeded run
  (`failure_modes.md`). Its first coding stays in the G1c counts.
- [PENDING: D13's items for sign-off, and the #37 items 4 and 5 once recorded.]

## 6. Limitations

- **Low accuracy.** [FROM REPORT: AC@1 per model.] The models are small open-weights models; the study measures a
  verifier on weak agents, not frontier ones.
- **Invalid submissions come mostly from the `path: []` retry message.** Of the 45 invalid_submission runs,
  [FROM REPORT: count] fail on `path: []` for non-path claims, and the retry message does not tell the model to drop the
  path (`docs/verifier/HANDOFF_verifier.md`). These are a property of the prompt and retry text as frozen for the rerun,
  not only of the models.
- **RE3 Train Ticket.** Check 3 always abstains there (the symptom service `ts-ui-dashboard` has no latency metric;
  `failure_modes.md`, `DECISIONS.md`), so M3 coverage on those cases is missing, not zero.
- **The M7 share no check addresses.** M7 (plausible neighbour) and M8 have no mapped check; checks 1–5 and 7 are expected
  to pass on them. Residual share: [FROM REPORT]. Strengthening checks 4, 5 and 7 cannot reduce it.
- Seven flagged runs with unresolved or setup-caused stops (section 4); the six borderline ones cannot be measured now.
- One repeat per case and model; [FROM REPORT: bootstrap CIs, which are wide at N = 60].
- The reserved groups (D6) count in G1b, G1d and G1e (D12) but not in building checks or failure-mode coding.
- Dev set only; the test set is sealed and not used.

## 7. Thresholds used

[FROM REPORT: `configs/eval.toml` values, listed with their sign-off date (2026-11-15, #22) or D9.]
