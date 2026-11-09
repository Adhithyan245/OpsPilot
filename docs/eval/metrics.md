# Evaluation metric definitions (task 0.7)

Owner: Sonika. Consumers: Adhi, Rohit, Pavani (so they know what the harness reads), and the report.
Status: **DRAFT for team sign-off.** Every threshold, target and seed value is `[TBD: team]`.
Nothing in this file has been run; no numbers here are results.

## 0. Scope and sources

Sources: [PROJECT_PLAN.md](../PROJECT_PLAN.md) §1 and §6, [CLAUDE.md](../../CLAUDE.md) §6,
[schemas/diagnosis.v1.json](../../schemas/diagnosis.v1.json),
[schemas/judge_verdict.v1.json](../../schemas/judge_verdict.v1.json),
`schemas/verdict_record.v1.json` and `docs/verifier/VERDICT_RECORD.md` (Rohit's branch
`origin/rohit/verdict-schema`, not yet on `dev`), [docs/data/STORE_SCHEMA.md](../data/STORE_SCHEMA.md),
[docs/agent/README.md](../agent/README.md) (run statuses), and open question Q10 in
`docs/verifier/verifier_interfaces.md` §6A (same branch).

Defined here: AC@1, AC@3, accepted precision, coverage, risk–coverage curves, AURC, bootstrap CIs,
handling of non-submitted runs, ranking scores, valid services.

**Not defined here** (plan §6 lists them; they need their own definitions): unsupported-diagnosis
rate, claim consistency, injection false-accept rate, cost and latency per accepted diagnosis.

**Field notation.** Three record types are read:

| Short name | What it is | Where it is defined |
|---|---|---|
| `label` | One row of `labels/dev_labels.csv` | CSV header: `case_id, root_cause_service, fault_type, …` |
| `agent_run` | Agent run record (one per case × model × attempt) | Returned by `run_agent` in `src/opspilot/agent/loop.py`. Its `diagnosis` field follows `schemas/diagnosis.v1.json`. Not a JSON schema itself. |
| `judge_run` | LLM-judge run record | Returned by `run_judge` in `src/opspilot/agent/judge.py`. Its `verdict` field follows `schemas/judge_verdict.v1.json`. |
| `verdict_record` | Verifier verdict | `schemas/verdict_record.v1.json` (Rohit) |

The harness reads only `case_id`, `root_cause_service` and `fault_type` from the label file. It never
reads `raw_key` or `root_cause_note` (the first encodes the answer; the second is free text).

**Sealed labels.** These definitions apply unchanged to the held-out run, but this file says
nothing about its contents. The harness never reads the sealed test labels before M2 (CLAUDE.md §7.1).

## 1. Evaluation set and unit of analysis

- The case list comes from the split file, **not** from the run records: `splits/dev.csv` (144 cases)
  or `splits/dev_sweep60.csv` (60 cases). `N` is the number of cases in that list. A case that has
  no record is still in `N` (see §3).
- Metrics are computed **per model**. Results from different models are never pooled.
- One run per (case, model, arm). Primary analysis uses the **first pass**
  (`agent_run.attempt = 1`, equivalently `verdict_record.diagnosis.attempt = 1`) for every arm, because
  the first diagnosis is shared across arms (task 2.6). Retry-loop results (final attempt) are a
  separate, labelled analysis.
- Repeated runs (the `--repeats` subset) are not pooled into the primary analysis. How they are
  summarised is `[TBD: team]`.
- Arms: agent alone, LLM judge, BARO-agreement filter, OpsPilot (all four read the same shared
  first-pass diagnosis), plus BARO, multi-source BARO and chance (root-cause rankers, no verdict).

## 2. Correctness: AC@1 and AC@3

**Join.** `agent_run.case_id = label.case_id`. A case in the split with no label row is an error and
stops the harness; it is never dropped.

**Match level (proposal, needs sign-off): the service alone is the primary match.** Service + fault type
is a secondary, stricter variant reported next to it.

Reasons: (a) the judge's `confidence` is defined as the probability that the diagnosed root-cause
*service* is correct (`judge_verdict.v1.json`), so the judge's ranking score is only meaningful against a
service-level label; (b) RE3 faults are opaque codes `f1`–`f5` (`configs/agent.toml [fault_types]`), so a
fault-type match is a weaker signal there. PROJECT_PLAN §6 does not say which level AC@k uses.

Let `s*` = `label.root_cause_service` and `t*` = `label.fault_type`. For a submitted run,
`agent_run.status = "submitted"` and `D = agent_run.diagnosis`:

| Metric | Fields | Definition (per case; 1 = hit, 0 = miss) |
|---|---|---|
| **AC@1** (primary) | `D.root_cause.service` | 1 iff `D.root_cause.service == s*` |
| **AC@3** (primary) | `D.ranked_candidates[0..2].service` | 1 iff `s*` ∈ { `c.service` for `c` in `D.ranked_candidates` } (1–3 entries) |
| AC@1-strict | `D.root_cause.service`, `D.root_cause.fault_type` | 1 iff service `== s*` **and** fault_type `== t*` |
| AC@3-strict | `D.ranked_candidates[].service`, `[].fault_type` | 1 iff some candidate has service `== s*` and fault_type `== t*` |

- String comparison is exact (case-sensitive, no normalisation). The agent may only emit values in
  `configs/agent.toml [fault_types].allowed`; `unknown` never matches a label.
- `ranked_candidates[0]` equals `root_cause` by schema rule, so AC@3 ≥ AC@1 for every case.
- A candidate list may repeat a service with a different fault type; AC@3 then covers fewer than 3
  distinct services. That is as submitted; no padding.
- Aggregate: `AC@k = (sum of per-case hits) / N` over **all** `N` cases, non-submitted runs counting 0 (§3).
  The conditional value (submitted runs only) is reported next to it, never instead of it.
- `correct_i` in later sections means the primary AC@1 hit for run `i`. Strict variants swap in the
  strict hit and are reported as a sensitivity analysis, not a second primary.

### Valid services (until store v1.1.0)

`ts`, `front`, `session`, `queue` and `loadgenerator` are not services
([STORE_SCHEMA.md](../data/STORE_SCHEMA.md), "Known data quirks"). Until store v1.1.0 the harness
defines, per case,

`valid_services = cases.services − {ts, front, session, queue, loadgenerator}`

(Field: `cases.services`, store table `cases`.) Effects:

- A diagnosis whose `root_cause.service` is outside `valid_services` is a **submitted, wrong** run
  (`correct_i = 0`), not a non-submitted one. The harness reports how many there are per model
  ("non-service answers"). It is not a separate status because the agent harness accepts it in v1.0.0
  (it checks against `cases.services`, which still lists these entities).
- The same applies to a `ranked_candidates[].service` outside `valid_services`: it can never match.
- The chance arm draws uniformly from `valid_services` of the case, with the fixed seed (§7).
- None of the five entities is a label in `labels/dev_labels.csv` (STORE_SCHEMA.md), so the exclusion
  never removes a correct answer. The harness asserts this and stops if a label is in the excluded set.
- When store v1.1.0 lands, this set is replaced by `cases.services` and this section is updated in the
  same PR.

## 3. Non-submitted runs

Statuses come from `agent_run.status` (list in [docs/agent/README.md](../agent/README.md)). A run is
**submitted** iff `status = "submitted"`; all seven others are **non-submitted**.

| `status` | Accuracy (AC@1, AC@3, strict variants) | Coverage | Score / curve |
|---|---|---|---|
| `submitted` | scored per §2 | accepted or not by the arm's decision (§4) | has a score (§5) |
| `invalid_submission` | **wrong** (0) | **abstain**: never accepted, stays in `N` | none |
| `no_submission` | wrong | abstain | none |
| `refusal` | wrong | abstain | none |
| `max_tokens` | wrong | abstain | none |
| `turn_limit` | wrong | abstain | none |
| `api_error` | wrong | abstain | none |
| `cost_limit` | wrong | abstain | none |

Rules:

1. **Denominator is `N`, never the submitted count.** Wrong-for-accuracy and abstain-for-coverage
   are both consequences of keeping non-submitted runs in `N`.
2. **Always reported separately per model:** a table of the count of each status
   (`agent_run.status`), plus `refusal_category` counts for refusals (`agent_run.refusal_category`).
   Also reported: the coverage ceiling `c_max = n_submitted / N`, and AC@k over submitted runs only.
3. **`invalid_submission` is not scored** even though `agent_run.rejected_submission` holds content;
   the field is never read by the harness.
4. **No record.** The sweep does not save `cost_limit` runs (docs/agent/README.md), and a resumed
   sweep re-runs them. A split case with no record is counted as non-submitted, status `missing`, and
   listed in the report. For a frozen dev or held-out result, `missing` should be zero; a non-zero
   count is a warning in the report, not a silent drop.
5. **`api_error` and `cost_limit` are not model behaviour.** They count as above (your proposal), but
   whether they are re-run before a result is frozen is `[TBD: team]`. Any re-run policy is decided
   before the result is seen and applies to all models.
6. **Judge runs.** `judge_run.status` uses the same list. If the agent did not submit, there is nothing
   to judge and the case is already non-submitted for every arm. If the agent submitted but the judge
   did not (`judge_run.status ≠ "submitted"`), the judge arm **abstains** on that case: not accepted,
   no score, counted in `N`. Judge statuses are tabulated separately from agent statuses.
7. **Accuracy belongs to the diagnosis, not the verifier.** AC@1 and AC@3 are identical across arms that
   share a first-pass diagnosis. Verifier arms change which diagnoses are accepted, not which are right.

## 4. Acceptance precision and coverage

**Decision `d_i`** for run `i` (case, model):

| Arm | Field | Mapping |
|---|---|---|
| Agent alone | `agent_run.status` | `accept` if submitted, else abstain. The agent has no verdict. |
| LLM judge | `judge_run.verdict.verdict` | `accept` / `reject` / `not_sure` as given; abstain if `judge_run.status ≠ "submitted"` |
| OpsPilot | `verdict_record.verdict` where `arm = "opspilot"` and `variant` is null | as given |
| BARO-agreement filter | `verdict_record.verdict` where `arm = "baro_filter"` | as given |

Join judge to diagnosis via `judge_run.judged_run_id = agent_run.run_id`. Join the verdict record to
the diagnosis via `verdict_record.diagnosis.run_id = agent_run.run_id`. Abstain is the same as
"not accepted" for the formulas below. Ablation variants (`verdict_record.variant` non-null, e.g.
`baro_onset`) are analysed separately.

Let `A` = set of runs with `d_i = accept`, `N` as in §1.

| Metric | Formula | Fields used |
|---|---|---|
| **Coverage** | `\|A\| / N` | decision fields above; `N` from the split file |
| **Accepted precision** (primary) | `(Σ_{i∈A} correct_i) / \|A\|`; **undefined** if `\|A\| = 0` (reported as "n/a", never 0) | decision fields; `correct_i` from §2 |
| Accepted wrong rate (selective risk) | `1 − accepted precision` | same |
| False-rejection rate | among submitted runs with `correct_i = 1`: fraction with `d_i = reject` | decision fields; `correct_i` |
| Not-sure rate | `\|{i : d_i = not_sure}\| / N` | decision fields |

- Accepted precision for the agent-alone arm equals AC@1 over submitted runs, and its coverage equals
  `c_max`. It is the reference "accept everything" point.
- Precision is conditioned on acceptance, so it can look high at tiny coverage. It is always printed
  with coverage and `|A|`.
- **Matched coverage.** The primary comparison (plan §1, §6) is accepted precision at equal coverage.
  Because OpsPilot's three-way verdict gives one operating point, matching is defined on the
  risk–coverage curves in §6, not on verdicts alone.

## 5. Ranking score per arm

A ranking score `s_i` orders runs for the curve in §6. Higher = more likely correct. Only submitted
runs have one.

| Arm | Score | Field (exact path) | Range |
|---|---|---|---|
| Agent alone | agent confidence in its root cause | `agent_run.diagnosis.root_cause.confidence` | [0, 1] (`diagnosis.v1.json`); equals `ranked_candidates[0].confidence` by Adhi's rule |
| LLM judge | judge confidence that the diagnosed service is correct | `judge_run.verdict.confidence` | [0, 1] (`judge_verdict.v1.json`) |
| OpsPilot | verifier score | `verdict_record.score` (`arm = "opspilot"`) | **Undecided (Q10).** Nullable and provisional in the schema |
| BARO-agreement filter | verifier score | `verdict_record.score` (`arm = "baro_filter"`) | `[TBD: team]`: Q10 is stated for OpsPilot only |
| BARO, multi-source BARO | none defined | – | accuracy only; curve `[TBD: team]` (depends on what score BARO exposes) |
| Chance | seeded uniform random number per case | none (generated by the harness) | [0, 1); gives a flat expected curve |

Rules:

- **Null score.** If any submitted run of an arm has `score = null`, the harness reports only that arm's
  single operating point (coverage and precision at its accepts). It does not plot a curve, compute
  AURC, or substitute 0. This is the state of OpsPilot until Q10 is decided.
- The agent-alone and judge scores are self-reported by LLMs and may be coarse or bunched (many runs at
  the same value). Ties are handled in §6; the number of distinct score values is reported per arm.
- The judge verdict (`accept`/`reject`/`not_sure`) and the judge confidence are separate outputs.
  The curve uses the confidence; the operating point uses the verdict.
- Scores never use the label. Any tuned score parameter is fitted on dev only and frozen at M2.

## 6. Risk–coverage curves and area under them

For one arm and model, with ranking score `s_i` on submitted runs:

- For each distinct score value `τ` (descending), let `S(τ) = {submitted i : s_i ≥ τ}`.
  - `coverage(τ) = |S(τ)| / N`
  - `risk(τ) = 1 − (Σ_{i∈S(τ)} correct_i) / |S(τ)|`  (= 1 − precision)
- The curve is the set of points `(coverage(τ), risk(τ))`, plus the start `coverage = 0`.
- **Ties** are never split: all runs with the same score enter together, so the curve has a point per
  distinct score, not per run. No random or file-order tie-break.
- The curve ends at `c_max = n_submitted / N` because non-submitted runs have no score and are never
  accepted (§3). It does not extend to coverage 1 unless every run submitted.

**Operating point.** For arms with a verdict (judge, OpsPilot, BARO filter) the point
`(coverage, risk)` of §4 is plotted on top of the curve. It is the arm's actual decision; the curve
shows what a different threshold would do.

**Area (AURC).** Lower is better. To compare arms with different `c_max`, areas are taken over the
**common coverage range** `[0, c_cmp]`:

`AURC(c_cmp) = ∫₀^{c_cmp} risk(c) dc`, computed as a step function (risk held constant between
consecutive curve points, risk at the first point extended back to coverage 0), then divided by
`c_cmp` so it reads as a mean risk.

- `c_cmp = min(c_max)` over the arms and model being compared. Each arm's own `c_max` is printed.
- Not normalising by `c_max` would favour arms that submit less; extending the curve past `c_max`
  (treating non-submitted as accepted-wrong) would contradict §3.
- Reference lines: the chance arm (§5) and the "perfect ranking" curve (all correct runs first),
  both computed with the same code. The perfect curve uses labels and is a plot reference only.

**Precision at matched coverage (primary).** For a target coverage `c`, an arm's matched precision is
the precision of the smallest set `S(τ)` with `coverage(τ) ≥ c`. Because of ties the realised coverage
can exceed `c`; it is printed with the result. Two targets:

1. `c*` = coverage target from plan §1, **`[TBD: team]`**. (The "e.g. 50%" in the plan is an example,
   not a decision, and is not used here.)
2. `c_ops` = OpsPilot's own accept coverage (§4), so baselines are compared at OpsPilot's operating
   point. In a bootstrap resample, `c_ops` is recomputed on that resample.

If realised coverages of the compared arms differ by more than `[TBD: team]`, the comparison is
marked "not matched".

## 7. Bootstrap confidence intervals

Applies to every metric in this file (AC@1, AC@3, coverage, accepted precision, rates, matched
precision, AURC).

- **Resampling unit:** the case. Draw `N` case IDs with replacement from the evaluation set (§1),
  including cases whose runs did not submit. A case brings along all of its runs and labels.
- **Resamples:** `B = 10,000`.
- **Interval:** 95% percentile interval: the 2.5th and 97.5th percentiles of the `B` resampled
  values (linear interpolation, numpy's default).
- **Seed:** one fixed seed. Value `[TBD: team]`, stored in a committed config under `configs/` with a
  comment saying where it came from (CLAUDE.md §0.3); not hard-coded.
- **Shared resamples:** the `B × N` index matrix is generated once from the seed and reused for every
  arm, model and metric. So arms are compared on the same resampled cases.
- **Differences:** a CI on "arm X minus arm Y" (e.g. precision margin over a baseline, at the same
  matched coverage) is the percentile interval of the per-resample differences, not a comparison of two
  separate intervals.
- **Undefined resamples.** Accepted precision is undefined when `|A| = 0`. Such resamples are left out
  of the percentile calculation, and their number is printed beside the interval. If it is more than
  `[TBD: team]`, no CI is reported for that metric.
- **Point estimate** is computed on the original sample, not the bootstrap mean.
- Per-system and per-dataset (RE2/RE3, OB/SS/TT) breakdowns, if reported, are bootstrapped within the
  subset and labelled as such.

**Limitation to state in the report.** Case-level resampling treats cases as independent. The labels
file has a `repetition` column (the same service and fault injected repeatedly), and the split is
grouped by system × service × fault type, so cases within a group are correlated. Case-level CIs are
then probably too narrow. A group-level (cluster) bootstrap would address this; whether to report it as
a secondary is `[TBD: team]`.

## 8. Open question Q10: the OpsPilot verifier score

`verdict_record.score` is `null` in schema v1 ("PROVISIONAL (open question Q10)"). A three-way verdict
is one operating point; the curve needs an ordering. Owner: Rohit (schema and verifier) with Sonika
(metric). **No option is chosen here.**

**Requirements any option must meet** (from §5–6): defined for every submitted run, not only accepted
ones (otherwise the curve stops at the accept coverage); deterministic and replayable (VERDICT_RECORD.md
replay rule); computed without labels; a documented range written into the schema and
`verdict_record.score` filled in (a schema-doc update, version bump if the type changes).

| | Option A: fraction of checks passed | Option B: dev-fitted weighted combination | Option C: continuous check margins |
|---|---|---|---|
| **What** | `pass` count over checks that ran (`verdict_record.checks[].status`); a rule for `abstain` is needed (count as not passed, or leave out of the denominator) | Weights per check status, fitted on dev (e.g. a logistic fit of `correct_i`), frozen at M2 | Each check reports how far its measured statistic is from its threshold; combine (e.g. the smallest or the mean normalised margin) |
| **Needs from the schema** | Nothing new: uses `checks[].status` | Nothing new in the record; adds fitted weights to `configs/verifier.toml` | A per-check numeric field, which `check_result` does not have: a schema change (bump, Rohit's interface) |
| **Pros** | Simplest; no tuning; easy to audit and replay; keeps the verifier label-free | Finer ordering; can be read as a probability; can weight strong checks more | Many distinct values, so smooth curve and well-resolved AURC; reflects how robustly supported a claim is |
| **Cons** | At most about 7 distinct values (6 checks), so a coarse staircase with many ties; equal weights are arbitrary; the score scale changes between Stage 1 (checks 1–3) and the full set; the `abstain` rule changes the ordering | Uses labels, so it is no longer purely rule-based; 144 correlated dev cases risk overfitting; more parameters to freeze at M2; the judge gets no equivalent fitting (fairness, CLAUDE.md §7.7) | Thresholds are undecided (task 2.9), so margins are undefined now; margins on different checks have different scales and need normalising; heavier to audit; larger change to every check |

**Considerations across options**

- **Tie-breaking by agent confidence.** Any coarse score (mainly A) could be refined by
  `root_cause.confidence`. That makes OpsPilot's curve partly the agent-alone curve, which blurs the
  comparison the project is about. If used, it must be stated and a no-tie-break version reported.
- **Gating.** Whether `reject` and `not_sure` runs also get a score (full-ranking curve) or only
  accepted ones do (curve ends at the accept coverage). The first needs a score for every verdict.
- **Same question for the BARO-agreement filter** (`verdict_record.score` with `arm = "baro_filter"`),
  and for what BARO exposes as a score.
- **Timing.** The choice must be made and any tuning frozen before M2; for tuned options it must be
  recorded before the dev dry run (task 2.10).

## 9. Open items (all `[TBD: team]`)

| Item | Used in |
|---|---|
| Coverage target `c*` (plan §1) | §6 |
| Coverage-matching tolerance | §6 |
| Bootstrap seed value and the config file that holds it | §7 |
| Cut-off for undefined-precision resamples | §7 |
| Secondary cluster bootstrap: yes or no | §7 |
| Re-run policy for `api_error` and `cost_limit` | §3 |
| Summary of repeated runs | §1 |
| Verifier score definition (Q10), also for the BARO filter | §5, §8 |
| Score for BARO and multi-source BARO | §5 |
| Sign-off on service-only as the primary AC match | §2 |
| Success thresholds: precision margin, poisoned false-accept ceiling, RQ3 margin | plan §1 |

Reminder: success thresholds and Gate 1 rules are written and dated before Stage 1 runs, with team
sign-off (CLAUDE.md §7.2).
