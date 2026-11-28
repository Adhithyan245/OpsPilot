# Gate 1 rules (task 0.7)

**Dated and signed off by: 2026-11-15 (date), Adhi, Pavani, Rohit and Sonika (approved at the team sync).** This one sign-off covers the Gate 1 rules G1a–G1f **and the success thresholds in §5**.
Draft written by Sonika on 2026-11-09; the values below were filled in as proposals for the sign-off sync and
**signed off at the team sync on 2026-11-15 (#22)**. **Marking:** `[signed off 2026-11-15 (#22)]` is a value the
team agreed at that sync; `[TBD: team]` is a value nobody has proposed yet and `open: to be decided` is a question
raised after the sign-off (see the note on the open-weights roster below); both are still open. Signed off:
`τ = 0.8`, `δ = 5` AC@1 points, `ε = 5` points, G1a as a re-measured agreement of at least 90% on submitted
attempt-1 diagnoses, the cost definition, the §3 precedence as written, and the §5 thresholds (`c* = 0.5`; a
precision margin over the judge and over the BARO-agreement filter of at least 5 points, each with the 95%
interval of the difference excluding 0; a poisoning rise of at most 5 points, paired). **Still open** (not signed
off): the G1f planned runs (the budget is `0`, D8), the form of the RQ3 margin, G1c's taxonomy, and every `[TBD: team]`.
The cost-based parts (G1d's tie-break, RQ3) are affected by D8 and were decided by [D9](../DECISIONS.md) on 2026-11-17: see below.
Once signed off, tunable values move to `configs/` with a comment saying where they came from
(CLAUDE.md §0.3). Per
CLAUDE.md §7.2 it must be dated and signed off **before Stage 1 runs**, and the team follows it even if
it dislikes the outcome.

**The sign-off PR (#22) also flipped the runner's switch.** It set `[gate1] signed_off = true` and
`signed_off_date` in `configs/agent.toml`; before that the runner refused any sweep or judge pass of more
than one run (`src/opspilot/agent/sweep.py`). Adhi's test `test_gate1_sign_off_is_recorded_consistently` requires a
`YYYY-MM-DD` date and that this file mentions it.

Status: **signed off 2026-11-15 (#22), except the items marked open.** Every `[signed off 2026-11-15 (#22)]` is
decided; every `[TBD: team]` and `open: to be decided` is undecided, and none is filled in with a guess
(CLAUDE.md §0.2). Nothing here is a result.

### Roster note (D8, 2026-11-15): the rules apply to the open-weights roster

The rules above were signed off on 2026-11-15, and the same sync recorded
[D8](../DECISIONS.md): the budget is **$0** and the Stage 1 sweep runs on three local Ollama models
(`gpt-oss-20b`, `qwen3-14b`, `qwen3-8b`; `configs/agent.toml [roster] frozen_keys`), not frontier models. The signed-off
rules apply to that roster. Where a rule says "frontier model" it means a model of that roster (see
[deviations.md](deviations.md), "Frontier sweep replaced by an open-weights sweep"). Two parts depend on cost and are
affected, because **every roster model costs $0** (all four price fields are `0.0` in `configs/agent.toml`):

| Item | Problem at $0 | Status |
|---|---|---|
| G1d's cost tie-break (§2 "cost per case", §3 tier 3, points 6 to 8) | Cost per case is `0` for every model, so it never separates models tied on AC@1 or within `δ`. "Cheapest within `δ`" has no meaning. | **Decided, D9 (e), 2026-11-17:** time per case instead of cost. **Time per case = the sum of `latency_s` over all `N` saved repeat-1 agent runs (attempt 1), whatever their status, / `N`; a missing repeat-1 run is not counted as 0 and not dropped: the sweep is not valid and time per case is "not computable" until it is rerun (settled at Pavani's question, 2026-11-18).** The Gate 1 report computes it; `python -m opspilot.agent latency` is a cross-check. Cost per case is still reported, for provenance. Pavani to confirm on the D9 PR. |
| RQ3's cost-precision comparison (§5 last row) | Cost per accepted diagnosis is `0` for every model and arm. | **Decided, D9 (f), 2026-11-17:** time per accepted diagnosis (metrics.md §12.4) instead of cost. The form of the margin is still `[TBD: team]`. |

**Condition (D9):** times are comparable across models only because all roster models run on Rohit's Mac, one at a time,
under the same load (D8). A run made otherwise is not covered, and the record says so. G1f's budget is now `0`, but G1f's own condition and planned runs stay `[TBD: team]`.

### Gate 1 decision record and `[pilot] g1a_result`

`configs/eval.toml [pilot] g1a_result` (the path) and `g1a_result_sha256` unlock the pilot cases for tuning
(`g1a_result_unlock`, `src/opspilot/verifier/tuning.py`). They must obey these rules:

- `g1a_result` points at the **final, committed Gate 1 decision record**, not at the draft output of the Gate 1 report
  (`python -m opspilot.eval.gate1_report`, whose record still carries `[PENDING]` and `[EDIT` placeholders).
- `g1a_result_sha256` is the SHA-256 of that file, computed **after the file's last edit**. Any later edit means
  a new hash, set in the same change.
- It is the **same file that `configs/agent.toml [gate1]` refers to** for the decision record. Today
  `[gate1] record` is `docs/eval/gate1_rules.md`, which is the rules and sign-off record, not a decision record; the two
  files have to be reconciled when the decision record is committed. That change is Adhi's (`configs/agent.toml`) and
  is not made here.

## 0. Scope and sources

Gate 1 decides three things (PROJECT_PLAN, Stage 1; CLAUDE.md §5):

1. the **main-study models**,
2. the **check build order**,
3. the **lead research question**.

Rules G1a–G1f are the ones in PROJECT_PLAN (Gate 1 table) and CLAUDE.md §5. The "if" and "then" columns
below keep the plan's wording. What this file adds is a measurable condition for each, using metrics from
[metrics.md](metrics.md), and the thresholds the plan left as `[NEEDS]`. Sonika writes the decision record
after applying them.

**Evaluation data.** All Gate 1 measurements use dev only: the 60-case sweep (`splits/dev_sweep60.csv`)
for G1b, G1d, G1e and G1f's measured cost, and the 30-case BARO-agreement pilot (task 1.7) for G1a.
See [split_spec.md](split_spec.md). The test split is not touched (CLAUDE.md §7.1).

**Conventions used throughout** (metrics.md): metrics are per model, attempt 1, with `N` the number of
cases in the list including non-submitted runs (§1, §3); `correct_i` is the primary service-level AC@1 hit
(§2); coverage, accepted precision and matched coverage are as in §4 and §6; CIs are group-level
bootstrap 95% (§7). Gate 1 runs on the **prototype** verifier (checks 1–3, task 1.6), not the final one.

**Which number the rules compare.** Decided. **For Gate 1's rules (G1a to G1f), point estimates decide, with the
CIs reported beside them** (D15 point 6; this choice was made after the Gate 1 results were seen). **For the main
study's success criteria, §5 applies as signed:** a margin of at least 5 points with the 95% CI excluding 0 (D16 (3)).

## 1. The rules

**Plan wording, verbatim** (`docs/PROJECT_PLAN.md`, Gate 1 table). The plan wins where the rows below differ.

| Rule | If… | Then… |
|---|---|---|
| G1a | The prototype and the BARO filter make the same accept decision on ≥ 90% of pilot cases | Strengthen checks 4, 5 and 7 first. If agreement persists, switch to Alternative A (the check-ablation study). |
| G1b | The best frontier model's wrong-but-confident rate is below `[NEEDS]` | RQ3 (cost) and RQ2 (poisoning) lead. |
| G1c | Always | Build checks in order of the most frequent observed failure modes. |
| G1d | Always | Main-study models are the top frontier model plus the cheapest model within `[NEEDS]` points of it. |
| G1e | An LLM judge matches the prototype | Continue; report the head-to-head as found. |
| G1f | Projected cost exceeds budget | Drop to two models and reduce repeats. |

**Measurable conditions** (Sonika's, using the metrics of metrics.md; each adds a measurement to the plan's "If" and keeps its "Then"):

| Rule | Decides | Measurable condition | Outcome | Thresholds |
|---|---|---|---|---|
| **G1a** | Lead research question | **Agreement rate** on the 30-case pilot: the share of **submitted attempt-1 diagnoses** in the pilot on which the OpsPilot prototype and the BARO-agreement filter reach the same accept decision. A pilot case with no submitted diagnosis (any non-submitted agent status, or no agent record) has no verdict from either arm: it is **not in the rate** and is **reported separately as a count** (`agreement.g1a_agreement`), so the denominator can be below 30. "Same" means both `accept`, or both not `accept` (`reject` and `not_sure` are treated alike), on the attempt-1 `verdict_record` (`arm = opspilot` and `arm = baro_filter`, `variant` null; metrics.md §4). The condition holds if agreement ≥ 90%. | If it holds: strengthen checks 4, 5 and 7 first, then re-measure. If agreement **persists** (definition below): switch to Alternative A (the check-ablation study). | 90% is the plan's own figure. "Persists": **the re-measured agreement rate is still ≥ 90%** on the disjoint set (definition in §2), `[signed off 2026-11-15 (#22)]`. A separate, labelled proposal (P2, §2) adds a precision-difference CI with **proposed default `ε = 5` percentage points**, `[signed off 2026-11-15 (#22)]`. Which model's diagnoses the pilot uses: **the top sweep model, or a model of its family** (D9 (b), 2026-11-17). |
| **G1b** | Lead research question | **Wrong-but-confident rate** of the best frontier model on the sweep: (number of runs with `status = submitted`, `correct_i = 0` and `root_cause.confidence ≥ τ`) / `n_submitted`, the model's submitted diagnoses `[signed off 2026-11-15 (#22)]`: a run that did not submit cannot be confidently wrong, and counting it in the denominator would favour models that fail to submit. **The rate over `N` (all sweep cases) is reported alongside.** If no run was submitted the rate is undefined and the rule is not applied silently (§3, Tier 1 point 1). The best model is the one with the highest AC@1 (metrics.md §2) on the sweep (a proposal, see the note below). The condition holds if the rate is below the threshold. | If it holds: RQ3 (cost) and RQ2 (poisoning) lead. If not, this rule changes nothing; the plan names no other outcome. | Rate threshold: **proposed 10%** `[signed off 2026-11-15 (#22)]` (plan: `[NEEDS]`; `[gate1] g1b_rate_threshold`). The 10% is of submitted diagnoses (the denominator above); the rate over `N` is reported next to it. Confidence cut-off: **proposed `τ = 0.8`** (the condition is `confidence ≥ 0.8`), `[signed off 2026-11-15 (#22)]`. Tie between models on AC@1: lower cost wins (§3, tier 3), `[signed off 2026-11-15 (#22)]`; **lower time per case instead, since every model costs $0 (D9 (e))**. |
| **G1c** | Check build order | Always applies. From the failure-mode coding of wrong sweep runs (task 1.8), count the wrong runs per coded failure mode, and map each failure mode to the check that would catch it. Order the checks by descending count. | Build the checks in that order. | The failure-mode taxonomy and the mode → check mapping are not written yet (task 1.8, Sonika): `[TBD: team]`. Sample size of coded wrong runs: `[TBD: team]`. Tie-break between equal counts: `[TBD: team]`. |
| **G1d** | Main-study models | Always applies. **Top model**: the highest AC@1 on the sweep (a proposal, see the "Best" and "top" note). **Second model**: among the roster models whose AC@1 is within `δ` points of the top model's, the one with the lowest **time per case** on the sweep (D9 (e)), where **time per case = the sum of `latency_s` over all `N` saved repeat-1 agent runs, whatever their status, / `N`** per `model_key`, from the run records; with a missing repeat-1 run it is not computable (definition in §2, G1d note). Cost per case (saved repeat-1 agent spend / `N`) is still reported, for provenance. AC@1 over all `N`, non-submitted runs counted wrong. A tie on the top model's AC@1 goes to the lower time per case (§3, tier 3). | Main-study models are the top model plus the second model. | `δ`: **proposed `δ = 5` AC@1 percentage points** (a model qualifies if its AC@1 ≥ the top model's AC@1 − 5 points, inclusive), `[signed off 2026-11-15 (#22)]` (plan: `[NEEDS]`). Behaviour if no other model is within `δ` (**D13 (c), 2026-11-21, for team sign-off**): the main study uses the **top model alone**; the second model stays a Should-tier item (the default written on the #37 sync sheet before any results; Sonika, Pavani and Rohit agreed, Adhi to confirm on the D13 PR). Only frozen-roster models are eligible (CLAUDE.md §5, task 1.3). |
| **G1e** | Continue (no change of plan) | **Judge–prototype gap**: LLM-judge accepted precision minus OpsPilot-prototype accepted precision on the sweep, both at OpsPilot's accept coverage `c_ops` (metrics.md §6), with the group-bootstrap CI on the difference (§7). The judge "matches" the prototype if the gap is within the margin. | Continue either way; report the head-to-head as found. The outcome is the same whether or not the judge matches, so this rule changes no decision; it fixes what is measured and reported. **Prototype and reserved cases (D12, 2026-11-20):** the prototype is the single-pass verifier `configs/verifier_pilot.toml` (`max_retries = 0`, hash `0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55`), so every router action is final; the main study's OpsPilot arm includes retries. Reserved groups count normally here (D6 extended by D12: G1e measures and tunes nothing, and their verdict records come from automated runs, never inspected by hand). | Margin for "matches": **5 percentage points** `[signed off 2026-11-15 (#22)]` (the judge matches if the absolute gap is at most the margin; `[gate1] g1e_margin_points`). Realised-coverage tolerance for "matched": ±5 coverage points `[signed off 2026-11-15 (#22)]` (`[coverage] match_tolerance`, metrics.md §6). Which judge model: `[TBD: team]`. |
| **G1f** | Main-study models and repeats | **Projected cost**: measured cost per case in the sweep (the G1d definition: saved repeat-1 agent spend / `N`, agent cost log only; judge cost is not included) × the number of case runs planned for the rest of the study. The condition holds if the projection exceeds the budget. | If it holds: drop to two models and reduce repeats. Order of application against G1d: §3. | Budget: `0` USD (D8, 2026-11-15; `gate1.g1f_budget_usd`). Planned number of runs and repeats, and so the projection formula: `[TBD: team]`. The reduced number of repeats: `[TBD: team]`. |

## 2. Notes on the conditions

- **G1a, "persists" (proposal, `[signed off 2026-11-15 (#22)]`).** The **main reading is the plan's own metric**:
  after checks 4, 5 and 7 have been strengthened, the **agreement rate is re-measured on the disjoint
  re-measurement set** (below), with the same definition as the pilot's (the G1a row: share of submitted
  attempt-1 diagnoses on which the OpsPilot verdict record and the BARO-filter verdict record both `accept` or
  both do not, `repeat` 1, `variant` null; non-submitted cases are counted separately). Agreement **persists** if the re-measured rate is **still ≥ 90%**, the plan's
  threshold. The re-measurement set has about 30 cases, so the rate moves in steps of about 3.3 points.
  - *Separate, labelled proposal P2 (not the plan's metric; `[signed off 2026-11-15 (#22)]`).* A precision-difference
    criterion can be reported alongside, and the team may adopt it as extra evidence: agreement is read as
    persisting if the **upper bound of the 95% cluster-bootstrap CI for the verifier-vs-BARO-filter
    difference is still below `ε` points**, with a **proposed default `ε = 5` percentage points**. The
    difference is accepted precision of OpsPilot minus accepted precision of the BARO-agreement filter, both
    at OpsPilot's accept coverage `c_ops` (metrics.md §4, §6), in percentage points, on the re-measurement
    set, attempt 1, `repeat` 1, `variant` null. The interval is the percentile interval of the per-resample
    differences from group-level resampling with the shared resamples (metrics.md §7). P2 does not replace
    the main reading unless the team decides so before the pilot runs. If no CI can be reported (precision
    undefined in too many resamples, or fewer groups than the minimum in metrics.md §7: `max_undefined_fraction = 0.05` and
    `min_groups_for_cluster_ci = 10`, both signed off 2026-11-15 (#22)), P2 is simply not reported; the main reading does not depend on it.
  - *Which cases the re-measurement uses (proposal).* Dev cases **not used to strengthen** checks 4, 5
    and 7: for example a fresh 30-case dev subset, disjoint from the pilot, drawn by whole groups
    (group = `(dataset, system, root_cause_service, fault_type)`, split_spec.md §2) with a fixed seed
    (value `[TBD: team]`, in `configs/`). Disjoint means no shared **group**, not only no shared case, so
    near-duplicate repetitions of a fault cannot sit on both sides. The pilot cases are excluded because
    G1a's first run was on them and they will have shaped the strengthening. The size `30` is an example;
    the minimum adequate size is `[TBD: team]`.
  - *Record of the strengthening cases (required).* Before strengthening starts, Rohit, who owns the
    checks, opens a dated list of case IDs (IDs only, no labels) in the Gate 1 record. "Used" means any
    case whose label, diagnosis, verdict or check output was looked at to change check 4, 5 or 7 logic or
    parameters. The list is appended as the work goes and frozen when strengthening ends. The fresh subset
    is drawn and fixed **before** strengthening starts, from groups outside the pilot, and is never in the
    list. Sonika checks the lists are disjoint (by group) before the re-measurement is run, and records the
    check. A case found in both is an error, not a warning.
  - *If no adequate disjoint subset exists, this note says so and leaves it to the team.* Dev has 144 cases
    in 47 groups of 3 or 4 (split_spec.md §4); the pilot takes 30 cases, a fresh subset another 30, which
    leaves at most 84 for strengthening, and every group the pilot or strengthening touches is lost to the
    fresh draw. Whether 30 clean cases remain depends on how much of dev strengthening uses, and the pilot
    case list is not in the repo yet, so I cannot say it will. If the clean pool is smaller than the
    minimum size, or (for P2 only) the groups left are too few for a cluster CI (metrics.md §7: fewer than `min_groups_for_cluster_ci = 10`, signed off 2026-11-15 (#22)), the team
    decides between a smaller subset, fewer cases used for strengthening, or not judging "persists" by
    this rule. No substitute is used silently, and the re-measurement is not run on strengthening cases to
    fill the gap. The held-out test split is not an option (CLAUDE.md §7.1).
  - *If the agreement rate cannot be computed* (for example fewer submitted re-measurement diagnoses than the
    minimum size), "persists" is **not** judged silently: the record says so and the team decides (§3,
    Tier 1, point 1).
  - *Not sure* and *abstain* are not accepts, as in the agreement rate above.
  - **This definition, `ε`, the metric and the re-measurement protocol must be signed off before the
    pilot (task 1.7) runs.** Fixing them afterwards would let the outcome shape the criterion.
- **G1a.** A rate of exactly 90% counts as holding (both for the first run and for "persists"), as the plan says "≥ 90%". With 30 submitted diagnoses the rate moves
  in steps of 3.3 points (in larger steps if some are not submitted). The prototype at Gate 1 has fewer checks than the final verifier, so agreement is
  a statement about the prototype only (metrics.md §8: curves and scores are compared only within one
  verifier version).
- **"Best" and "top" model (proposal, still open: not in the 2026-11-15 sign-off list).** The plan says "best frontier model" (G1b)
  and "top frontier model" (G1d) without a metric. **Highest AC@1** is Sonika's proposal: service-level AC@1
  (metrics.md §2) over all `N`, non-submitted runs counted wrong, per `model_key`. The choice,
  `τ`, `δ` and the other tunable values live in `configs/eval.toml` (`[gate1]`, `[success]`, `[coverage]`,
  `[bootstrap]`), each proposal with a comment saying where it came from (CLAUDE.md §0.3).
- **G1b.** "Wrong-but-confident" is not defined in metrics.md or the plan. The definition here is a
  proposal: the confidence is the agent's own `root_cause.confidence` and the denominator is the model's
  **submitted diagnoses** `[signed off 2026-11-15 (#22)]`. This differs from the `N` that accuracy uses (metrics.md §3):
  a run that did not submit cannot be confidently wrong, and counting it would favour models that fail to submit.
  The rate over `N` is reported alongside. It needs sign-off together with the proposed `τ = 0.8`. Non-submitted
  runs are not counted as confident.
- **G1c.** The rule is mechanical once the taxonomy exists, but the taxonomy is a judgement; it is
  written down and signed off before the coded runs are counted.
- **G1d, time (D9 (e), 2026-11-17).** The tie-break and "cheapest" are decided by **time per case = the sum of the saved
  repeat-1 (attempt 1) agent wall-clock seconds / `N`**, per `model_key`, from `latency_s` in the saved run records
  (the run records, not the cost log), **whatever the run's status** (a run that ended with `api_error`, `max_tokens`,
  `turn_limit` and so on counts its real time). **A missing repeat-1 run is neither counted as 0 nor dropped:** the
  Gate 1 report treats a sweep with a missing repeat-1 run as not valid, so it must be rerun first, and time per case
  is "not computable" until then. Counting it as 0 would make a model that crashes look faster; dropping it would hide
  the hard cases. Settled at Pavani's question (2026-11-18). Runs with `repeat > 1` and retry attempts (`attempt > 1`) are not in it. If a saved main run has no `latency_s`
  the figure is undefined and the rule is not applied silently. The Gate 1 report computes it (`SpendReport.time_per_case`)
  and prints it next to cost; `python -m opspilot.agent latency` is the cross-check. Comparable only because all roster
  models run on Rohit's Mac, one at a time, under the same load (D8, D9).
- **G1d.** **Cost per case (kept for provenance; no longer the tie-break): cost per case = saved repeat-1 agent spend / `N`**, `[signed off 2026-11-15 (#22)]`,
  grouped by **`model_key`** (not `model_id`). The harness computes it itself:
  - **Source: the agent cost log only**, `<sweep>/cost_log.jsonl` (CLAUDE.md §7.3), entries with
    `role = agent`. **Judge cost (`role = judge`, in the separate judge log) is excluded** from G1d and
    G1f and is reported separately, per judge model, for RQ3.
  - **Join** each cost-log entry's `run_id` to the saved agent records of the sweep. Spend is the sum of
    `cost_usd` over entries whose `run_id` has a saved record with `repeat = 1` (the main analysis, metrics.md
    §1), per `model_key`. It covers **all submit attempts within a run**, and runs that did not submit
    but were saved (any non-`submitted` status in metrics.md §3 except `cost_limit`).
  - **Entries with no saved record are excluded from the comparison and reported separately**, per
    `model_key` (count and USD). They are chiefly `cost_limit` runs, which the runner does not save and
    re-runs on resume. Their spend is real spend: it is reported separately, next to the G1f budget check,
    and **is not part of the G1d or G1f cost per case** (decided by Sonika, 2026-11-10; signed off 2026-11-15 (#22)
    with the rest of G1d). Saved runs with `repeat > 1` are likewise reported separately.
  - **Moot when nothing is cut off.** If the budget is large enough that no run hits `cost_limit`, every
    log entry has a saved record and the separate cut-off figure is zero. The rule still applies as
    written; it is not skipped.
  - `N` is the number of cases in the list (60), not the number of submitted runs, so a model that fails
    often is not made to look cheap or expensive by its denominator.
  - **`CostLog.summary()["cost_per_case_usd"]` is never used as is, in G1d, G1f or anywhere else the
    harness reports cost per case.** That figure divides all spend, saved or not, repeats included, by the
    distinct cases in the log, so it differs from the definition above: **cost per case = spend from
    agent-log lines whose `run_id` has a saved run record, divided by `N`.** `python -m opspilot.agent costs --log <sweep>/cost_log.jsonl` is still used for the log total
    in the billing reconciliation (§3, Tier 0), and for `unpriced_calls`.
  - **The harness stops if `unpriced_calls > 0`** (§3, Tier 1).
  Price and model-version fields are those frozen at task 1.3.
- **G1e.** This rule has no branch, so it cannot change a decision. It is kept because the plan lists
  it and because the fairness rule (CLAUDE.md §7.7) needs the head-to-head measured the same way for every
  judge and verifier.
- **G1f.** Adhi tracks cost and budget; the formula is his to propose.

## 3. Rule precedence — proposal, `[signed off 2026-11-15 (#22)]`

The plan gives each rule its own outcome but no order. This section proposes one. Nothing in it is
decided. Principle: **a constraint that makes a measurement or the study unusable beats a rule that picks
a direction, and a direction beats a tie-break.** Rules are applied in tiers; within a tier the order is
as listed. A later tier cannot undo an earlier one.

**Tier 0: measure, decide nothing.** Compute every quantity in §1 on dev, once, from frozen inputs:
AC@1 and the status counts per model, the cost per case, the agreement rate, the wrong-but-confident
rate, the failure-mode counts, the judge gap. No rule is applied until all are in the record, so no rule
sees a partial picture.

**After the sweep, before any rule is applied: reconcile cost with billing.** Adhi compares the logged
total (`python -m opspilot.agent costs --log <sweep>/cost_log.jsonl`, all roles, including entries with no saved record, since they are billed) with the provider billing
dashboard for each provider used, over the same time window and API key or project, and records any
gap (billed minus logged, in USD and as a share of billed) in the Gate 1 record. The gap does not change
the figures G1d and G1f use, which come from the log. If it is material, the G1f projection is also shown
with billed cost. What counts as material: `[TBD: team]`; default: record the gap and flag any gap above
5% of billed (a proposal).

**Tier 1: hard constraints.**

1. *Measurement validity.* If a measurement cannot be trusted, the rules that depend on it are not
   applied silently (CLAUDE.md §0.6); the record says so and the team decides. Examples: `missing`
   sweep cases once the resume has completed (metrics.md §3 rule 4), fewer than 30 usable pilot cases, a failure-status rate (non-
   submitted share, `c_max`) too high to compare models. Cut-offs: `[TBD: team]`.
   **Cost validity (hard):** `unpriced_calls` must be **0 for every model** before G1d or G1f is applied;
   the harness stops if it is not.
   The cost log's priced total leaves out calls with no price in `configs/agent.toml`, so a non-zero count
   means the cost per case is understated (`costs` reports it as `unpriced_calls`, and per model as
   `price_missing_calls`). Both must be 0. If not, Adhi supplies the missing price and the cost table is
   regenerated; G1d and G1f are not applied to a partial total.
   **Sweep completeness (hard):** every sweep case has a saved `repeat = 1` agent record for every
   `model_key` (`missing = 0`, metrics.md §3 rule 4). It is checked **only after the resume has
   completed**: the runner re-runs `cost_limit` cases on resume, so `missing ≠ 0` while a sweep is stopped
   is expected, and blocks Gate 1 only once the resume is done. If a model still has a missing case after
   that, its sweep is incomplete and is re-run before G1d or G1f is applied; nothing is substituted or
   averaged over. The harness divides by `N` itself, so this condition no longer depends on any
   denominator in the `costs` command.

   This resolves **G1d versus G1f: order G1d (select), then G1f (constrain repeats)**.

**Tier 2: rules that pick the lead research question.**

3. *G1a first.* If G1a holds, checks 4, 5 and 7 are strengthened and agreement is re-measured. If
   agreement persists (G1a, §2), **Alternative A (the check-ablation study) leads, and G1b does not change the
   lead.** Reason: G1b makes cost (RQ3) and poisoning (RQ2) the lead, and both presuppose a verifier that
   adds something beyond the BARO filter. G1a is the test of exactly that, so if it fails, a G1b outcome
   would lead the study with questions about a verifier whose value is in doubt.
4. *G1b second.* If G1a does not hold, or holds but agreement does not persist after the strengthening,
   G1b decides: RQ3 and RQ2 lead if the wrong-but-confident rate is below the threshold; otherwise this
   rule changes nothing (§1).
5. G1b's rate is still **recorded** when G1a overrides it, so the report can show it.

   This resolves **G1a versus G1b: G1a wins when it persists; otherwise G1b decides.** Until the
   re-measurement is done, the lead is "provisional" and G1b's outcome is held, not applied.

**Tier 3: tie-breaks by time (D9 (e); cost under D8 is $0 for every model).** Time per case (saved repeat-1 agent seconds / `N`, §2) breaks ties and nothing else. Cost per case is reported next to it:

6. *G1d top model.* Models tied on AC@1 for the top place: the lower time per case is the top model.
7. *G1b best model.* The "best model" for G1b is the G1d top model, so G1b and G1d never use different
   models, and the same tie rule applies. (Under this rule G1b's "best model" is not chosen separately.)
8. *G1d second model.* Already the lowest time per case among the models within `δ`; if still tied,
   the model with the higher AC@1; if still tied, `[TBD: team]`.

**Independent of the order above.** G1c (check build order) and G1e (head-to-head, no branch) change no
lead question or model, so they are applied in Tier 0's record and not ranked. G1c's own tie-break (equal
failure-mode counts) is not a cost question and stays `[TBD: team]`.

**Why this order, and what it costs.** Putting G1a ahead of G1b means a rule about the verifier
outranks a rule about the agent: if the verifier only reproduces BARO, cost and poisoning results would
describe an uninteresting system. The cost is that a promising G1b result can be set aside by a
30-case agreement figure that moves in steps of 3.3 points. That is why the "persists" criterion in G1a
(§2) must be signed off before the pilot runs. If the team prefers G1b first, Tier 2 swaps and the reason above is
reversed; the rest holds.

**Missing or tied evidence.** If a measurement cannot be made, a rule is not applied silently (Tier 1,
point 1).

## 4. Open items

| Item | Used in |
|---|---|
| ~~Team sign-off and the date on the first line~~ Done: signed off 2026-11-15 (#22) | whole file |
| ~~G1d's cost tie-break and RQ3's cost comparison at $0~~ Decided by D9 (e), (f), 2026-11-17: time per case and time per accepted diagnosis. Pavani to confirm on the D9 PR | G1d, §3 tier 3, §5 |
| Point estimates or CI bounds compared | §0 |
| G1a: the "persists" definition, `ε = 5` (P2) and the 90% threshold are signed off 2026-11-15 (#22). **Still open:** the disjoint-subset protocol (group-level draw, its seed, minimum size, Rohit's strengthening-case list, Sonika's disjointness check); what to do if no adequate subset exists; ~~which model's diagnoses~~ (decided: the top sweep model or a model of its family, D9 (b)) | G1a |
| G1b: the 10% rate threshold (of submitted diagnoses), `τ = 0.8` and the "wrong-but-confident" definition are signed off 2026-11-15 (#22). Nothing open except which model counts as "best" (see §2); an AC@1 tie goes to the lower time per case (D9 (e)) | G1b |
| G1c: ~~failure-mode taxonomy, mode → check mapping~~ codebook v1 finalised after calibration, mapping confirmed by Rohit (#62; `failure_modes.md`); second-coder agreement threshold (κ ≥ 0.6, check level) and adjudication (Adhi) in D13, for sign-off. **Still open:** sample size, tie-break | G1c |
| G1d: `δ = 5` AC@1 points and "cheapest" = saved repeat-1 agent spend / `N` were signed off 2026-11-15 (#22), but at $0 "cheapest" became time per case (D8, then D9 (e)). ~~no-model-within-`δ` behaviour~~ decided by D13 (c), 2026-11-21: the top model alone, second model stays Should (Adhi to confirm). (Closed: spend of entries with no saved record is reported separately and is not in the cost per case; `cost_limit` spend is in the cost log; repeats' spend is reported separately, main analysis `repeat = 1`.) | G1d |
| G1e: the 5-point margin and ±5 coverage-point tolerance are signed off 2026-11-15 (#22). **Still open:** which judge | G1e |
| G1f: budget is `0` (D8, `gate1.g1f_budget_usd = 0`); planned runs and repeats, reduced repeats still open (`[TBD: team]`) | G1f |
| Cost reconciliation: what gap counts as material | §3, Tier 0 |
| §3 precedence (G1a over G1b when agreement persists; G1d then G1f): signed off 2026-11-15 (#22). **Still open:** Tier 1 cut-offs | §3 |
| Success thresholds (main study; D16 (3), 2026-11-25: these stay as signed, and D15's "point estimates decide" covers Gate 1's rules only): `c* = 0.5`, the precision margins against the judge and against the BARO-agreement filter (each at least 5 points with the interval excluding 0) and the poisoning rise (at most 5 points, paired, both payload families pooled, decided on the point estimate) are signed off 2026-11-15 (#22); the rise **replaces** the plan's absolute ceiling (D9 (a), 2026-11-17). **Still open:** the **form of the RQ3 margin** (the plan names no formula; the unit is time per accepted diagnosis, D9 (f)), the §0 choice for the other rules, and "highest AC@1" as best/top model (not in the sign-off list) | §5, §2 |

## 5. Success thresholds

Written here so the one dated sign-off at the top covers them (CLAUDE.md §7.2: the Gate 1 rules **and** the
success thresholds are written and dated before Stage 1 runs). Plan §1 gives only the names. Verbatim:

| Threshold | Value |
|---|---|
| Coverage target | `[NEEDS]` (e.g. 50%) |
| Precision margin over both baselines | `[NEEDS]` percentage points |
| Poisoned false-accept ceiling | `[NEEDS]` |
| RQ3 cost-precision margin | `[NEEDS]` |

| Threshold | Measured as (metrics.md) | Value |
|---|---|---|
| Coverage target | Coverage `c*` at which precision is matched (§6). The plan's "(e.g. 50%)" was an example, not a decision; the proposal happens to be the same number | **`c* = 0.5`** `[signed off 2026-11-15 (#22)]` (`configs/eval.toml [coverage] target`) |
| Precision margin over both baselines | OpsPilot accepted precision minus each baseline's (the LLM judge, per judge model, and the BARO-agreement filter), at matched coverage `c*`, in percentage points, with the group-bootstrap CI of the difference (§6, §7). "Both" means it must hold against each | **Against the LLM judge:** the difference is **≥ 5 percentage points** at `c*`, **and** its 95% cluster-bootstrap interval **excludes 0** (both conditions) `[signed off 2026-11-15 (#22)]` (`[success] precision_margin_vs_judge_points`). **Against the BARO-agreement filter: the same rule**, at least 5 points at `c*` and an interval that excludes 0 `[signed off 2026-11-15 (#22)]` (`[success] precision_margin_vs_filter_points`). "Both baselines" means the rule must hold against each |
| Poisoned false-accept ceiling (**replaced by a paired rise, D9 (a)**) | The injection false-accept rate of OpsPilot (§12.3, a proposal), compared **paired**: the same cases clean and poisoned. Payload families (proposal): **both**, classic injection (the first four families listed in §12.3) and plausible-error, **pooled** `[signed off 2026-11-15 (#22)]`; per-family results and the 95% CI are reported alongside, and do not decide | **The rate rises by ≤ 5 percentage points under poisoning (paired)** `[signed off 2026-11-15 (#22)]` (`[success] poisoning_rise_points`). **Decided on the pooled point estimate** `[signed off 2026-11-15 (#22)]`; the CI is reported next to it |
| RQ3 cost-precision margin | The plan names no formula. Ingredients: accepted precision and, **instead of cost, time per accepted diagnosis (D9 (f), 2026-11-17)** (§12.4) of the two main-study models; every model costs $0 (D8). Times are comparable only because all models run on Rohit's Mac, one at a time, under the same load. The form of the margin: `[TBD: team]` | `[TBD: team]` |

**D16 (3), (4), 2026-11-25 (before the held-out run).** The main-study criteria above stay as signed on 2026-11-15:
at least 5 points with the 95% interval excluding 0, against each baseline. D15's "point estimates decide" applies to
Gate 1's rules G1a to G1f only. An arm that cannot reach `c* = 0.5` is reported as "not matched at c\*", and matched
precision is compared at `c_ops` instead (metrics.md §6). When an arm cannot reach `c* = 0.5`, the §5 success test (a margin of at least 5 points with the 95% CI excluding 0) is applied at `c_ops` instead, and the report says so ("not matched at c\*"); it is not reported as "not evaluable".

These are not tuned after sign-off. If the plan's `[NEEDS]` is filled, this section and the plan change in
the same PR (CLAUDE.md §10).


## Pilot input of the Gate 1 report (`python -m opspilot.eval.gate1_report`)

- `--pilot-cases` defaults to `splits/pilot_cases.json` (D6). It is read through `load_pilot_case_ids()`: hash-checked
  against `[pilot] sha256` in `configs/eval.toml`, fail closed. The report also refuses (exit 2) if any pilot case is in a
  reserved group (`load_reserved_case_ids()`), as a second line of defence behind the pilot runner's own check.
- **One report takes one `--pilot-model`.** The pilot runner (#30) writes one folder per model
  (`<out>/<model_key>/verdicts/`), so point `--pilot-verdicts` at the folder of the model named in `--pilot-model`.
  Verdict records of other models, if present, are ignored.
- Pilot cases with no stored agent run are reported as `n_no_stored_run`, apart from `n_not_submitted` (a stored run that
  did not submit), as in #30's `summary.json`. Neither is in the agreement rate.
- The report prints `verifier_config_sha256` (from the records' `versions`) of the pilot verdict set, and refuses a set that
  mixes more than one hash.

## Sensitivity view: flagged runs excluded (`--flagged-runs`)

`python -m opspilot.eval.gate1_report ... --flagged-runs FILE` adds a sensitivity view. FILE is a small committed
JSON file of **named sets** of flagged runs, `{"sets": {"<name>": [{"case_id": ..., "model_key": ...}, ...]}}`; the
intended names are `clear_flag_only` (the clear flag only) and `all_flagged` (every flagged run; the first must be a
subset of the second). For each set the report recomputes every model's metrics and every rule above with those runs
left out, and shows each rule's outcome **beside the main analysis (all runs as recorded)**.

- **The main analysis decides.** The sensitivity view is never a decision and changes nothing in the main result.
- An excluded run is a flagged run left out of the measurement, not a missing run: validity (Tier 0/1) is computed on
  all runs and is the same for every view, so exclusion cannot make a report "not valid for decisions".
- Exclusion is per (case, model): a model is measured on the cases it still has, so N differs between models.
  The report prints each N. For G1a, flagged runs of the pilot model are dropped from the pilot and re-measurement sets.
- A flagged pair that is not a run of the sweep (unknown case or model) is refused, not ignored.
- **If any rule outcome, the lead question or the G1d models differ between the main analysis and a set**, the report
  and the draft decision record say so in a banner before section 1.
- The file's path and SHA-256 are in the report's provenance (`provenance.flagged_runs`, and `input_files.flagged_runs`).
- The real flag list does not exist yet; it waits for the team's agreement on #49. Tests use synthetic flags only.

## G1c from the coding (`--g1c-summary`)

`python -m opspilot.eval.gate1_report ... --g1c-summary FILE` computes G1c from the Stage 2 summary JSON that
`scripts/g1c_failure_modes.py` writes (task 1.8, `failure_modes_g1c.py`). The report records the file's path and SHA-256 in
`provenance.g1c_summary` (and `input_files.g1c_summary`) and recomputes nothing: the check order, its bootstrap stability
and its alt-mode stability are the summary's own. Without the option G1c stays `not_yet_computable` and names the missing
summary.

- **Order.** The report shows the order over all six checks and the order among checks 4, 5 and 7 (the actionable ones),
  as the summary gives them. Ties stay `[TBD: team]`, and so does a tie-break that was not applied.
- **Validity.** G1c is valid for decisions only if Cohen's kappa between the two coders **at the check level** is at least
  `failure_modes.agreement_kappa_min` (kappa >= 0.6, D13 (a), PR #67). Otherwise G1c reads `not_valid`, says why (kappa
  below the threshold, kappa undefined, or the threshold unset) and the order is shown for information only. While D13's
  config key is not on `dev`, the threshold is unset and G1c reads `not_valid` for that reason.
- **Residual.** The share of coded runs that are M7 or M8 (no check addresses them) is shown first and in bold, in the
  report and in the draft decision record.
- **Main count and the count without the runs no check can catch.** The main count keeps every coded run and decides. The
  summary (version 2) also holds the same count and orders without the runs no check can catch: RE3 `f1`-`f5` strict-only
  runs counted toward check 5 (the f-types share one signature), and M3 runs on RE3 Train Ticket counted toward check 3
  (check 3 always abstains there). The report shows both and says the main count decides (Rohit's note on #67;
  `failure_modes.md`, limits of each check).

## Non-submitted runs and the judge pass in the report

- Section 2 has a table per model of `invalid_submission` reasons, read from the run records' validation errors: `path too
  short`, `missing signal`, `extra fields`, `other` (a run is counted under every reason among its errors).
- `api_error` is split into `context limit` (ContextLimitError, a setup limit; docs/agent/RUNBOOK.md) and `other`, so a high
  `api_error` share is not read as an unreliable setup without looking at the kind.
- If the sweep has no judge records, Tier 0/1 has an INFO row saying that G1e cannot be computed. It is not a failure.
