# 4. Evaluation design

Owner: Sonika. Status: **written from decided documents; contains no results.** Sources are named at the
end of each subsection. Every value comes from [configs/eval.toml](../../configs/eval.toml), the signed-off
[Gate 1 rules](../eval/gate1_rules.md), or the definitions in [metrics.md](../eval/metrics.md). Where a value
is not decided, this section says **open** and does not fill it in (CLAUDE.md §0.2). Section 4.10 lists the
status of each definition.

## 4.1 The question and what counts as an answer

**Core question** (PROJECT_PLAN §1): at matched coverage, does a deterministic verifier accept fewer wrong or
unsupported diagnoses than an LLM-judge verifier and a BARO-agreement filter, on held-out RCAEval cases?

The plan treats a negative result as valid if it is measured properly. The success thresholds were written
and dated before Stage 1 ran, with team sign-off on **2026-11-15 (#22)**, and are not tuned after that
(gate1_rules.md §5):

| Threshold | Value | Config key |
|---|---|---|
| Coverage target `c*` | 0.5 | `[coverage] target` |
| Precision margin over the LLM judge | at least 5 percentage points at `c*`, **and** the 95% cluster-bootstrap interval of the difference excludes 0 | `[success] precision_margin_vs_judge_points` |
| Precision margin over the BARO-agreement filter | the same rule | `[success] precision_margin_vs_filter_points` |
| Poisoning: rise in OpsPilot's false-accept rate, paired (same cases clean and poisoned) | at most 5 percentage points; decided on the pooled point estimate over both payload families, with per-family results and the 95% interval reported alongside. A paired rise, not the plan's absolute "poisoned false-accept ceiling" (D9 (a), 2026-11-17) | `[success] poisoning_rise_points` |
| RQ3 margin | **open: to be decided.** The plan names no formula. RQ3 compares time per accepted diagnosis, not cost, because cost is 0 for every model (D9 (f); section 4.9); the form of the margin is still open. RQ3's comparison between two models is **not run**: the main study uses one model, `gpt-oss-20b` (D13 (c), D15 (4)) | not set |

The plan's "(e.g. 50%)" next to the coverage target was an example; the team separately signed off `c* = 0.5`.

*Sources: PROJECT_PLAN §1; gate1_rules.md §5; configs/eval.toml `[coverage]`, `[success]`.*

## 4.2 Data, the split and the sealed test set

**Data.** RCAEval RE2 and RE3 (360 cases: three systems, Online Boutique, Sock Shop and Train Ticket, 90 RE2
and 30 RE3 cases each). They are ingested into one evidence store (schema v1.3.0, section 2). No benchmark
data is synthesised (decision D1).

**Group split.** The split is grouped so that repeated injections of the same fault never fall on both sides.

| Item | Value |
|---|---|
| Group key | `(dataset, system, root_cause_service, fault_type)`. CLAUDE.md §5 says "system × service × fault type"; the implementation also keeps `dataset`, so RE2 and RE3 groups are never merged |
| Stratum used to balance | `(dataset, system, fault_type)` (31 strata) |
| Dev / test | 144 / 216 cases (dev share target 0.4; 144 of 360 is exactly 0.4) |
| Group leakage between dev and test | 0 groups |
| Seed | 20261104, fixed in `configs/ingest.toml` |
| Dev groups | 47 (44 of size 3, 3 of size 4) |
| Stage 1 sweep subset | 60 dev cases (`dev_sweep60.csv`), 41 groups (24 of size 1, 15 of size 2, 2 of size 3); a subset of cases, not of groups, so a group can straddle the sweep and the rest of dev |
| Test group count | 70 (main report, `docs/eval/results/heldout-20261204/main_study_report.md`) |

| Dataset | System | Dev | Test | Total |
|---|---|---:|---:|---:|
| RE2 | OB, SS, TT | 36 each | 54 each | 90 each |
| RE3 | OB | 12 | 18 | 30 |
| RE3 | SS | 10 | 20 | 30 |
| RE3 | TT | 14 | 16 | 30 |

Cases are assigned group by group, within a stratum, to whichever side has the larger deficit against its
target. The same seed and sorted inputs reproduce the files. The split is not regenerated to improve a
result; any change to the seed, the fraction, the key or the files changes the sealed hash and needs a new
team sign-off.

**Sealed test set.**

- Only Sonika holds the test labels. By the hand-off procedure, Pavani generates the split, sends the labels to
  Sonika once, privately, and then deletes her copy.
- The labels are not in the repository. The SHA-256 of the sealed file is recorded in the public split
  manifest (`8bce290c664859f7176ea6f252d2f8ef267e6cdbca3fb714846e6f0149696fb7`). On receipt of the labels from Pavani,
  Sonika ran `shasum -a 256` on `test_labels.csv`; the result **matched `sealed_test_labels_sha256` in
  `splits/split_manifest.json` exactly**. Date of the check: 2026-11-09. Sonika holds the file
  unopened until Stage 3. The hash proves the file is byte-for-byte the one the split was
  generated with; it says nothing about the labels' contents.
- Nothing is tuned, and nothing runs on the test split, before milestone M2 (parameters frozen). The test
  labels are opened once, at Stage 3, and every Must arm runs once (CLAUDE.md §7.1, §7.4, §7.5).
- The harness refuses `splits/test*` and `data/sealed/` through its guards, and the reserved and pilot loaders
  fail closed on a missing file or a hash mismatch.
- **Adopted:** the sealed file's hash is re-checked before opening it, and the held-out report records the labels'
  hash (`8bce290c…6fb7`), which equals `sealed_test_labels_sha256` in `splits/split_manifest.json` (the loader
  refuses on a mismatch, `src/opspilot/eval/sealed.py`; split_spec.md §5).
- **Not test-set leakage:** the store's `valid_services` view uses a metadata file computed once from all 360
  cases from telemetry presence only (whether an entity appears as a pod, a log source or a span service). It
  uses no labels, and that telemetry is model input at test time too (split_spec.md §6).

*Sources: split_spec.md §1–§6; configs/ingest.toml; CLAUDE.md §7.*

## 4.3 Reserved re-measurement groups and the pilot (decision D6)

Gate 1 rule G1a asks whether the prototype verifier only reproduces the BARO-agreement filter. If it does,
the checks are strengthened and agreement is **re-measured**. To keep that re-measurement honest, some dev
groups are held back and not inspected while the checks are strengthened.

| Item | Value |
|---|---|
| Reserved set | 10 whole groups, 32 cases: the 6 dev groups with no case in the sweep (18 RE2 cases, 2 per system), plus 4 groups drawn from the RE3 dev groups that have a case in the sweep (14 cases) |
| Draw | each pool group ranked by the SHA-256 of `[seed, dataset, system, root_cause_service, fault_type]`; the 4 smallest ranks taken; seed `reserved.seed = 20261114`, fixed before any pilot result |
| Exclusion | the group of `re2-tt-004` is never reserved, because that case had been inspected already |
| RE3-only pool | the agenda said "about 4 drawn by seed" and did not say RE3 only. The RE3-only pool was confirmed by Pavani, Rohit and Adhi after the draw; the draw was **not** redone, because the result was known and a redraw would look like cherry-picking |
| Reserved file hash | `286bd554f821e571ecabc9ff47a94ba89c85844ff6d7da12bbe8b19ca7fa8ddb` |
| Pilot list | 22 groups, 32 cases, drawn with `pilot.seed = 20261115` from sweep groups that are not reserved, added in seeded rank order until at least 30 sweep cases are held (the last group overshoots to 32) |
| Pilot file hash | `807e27c50b75489f6a74b66d5a701ca41dee35a7bde69e4078f41fbacb4c45ce` |
| One redraw | the first pilot draw listed every dev case of its groups, including cases with no sweep diagnosis. It was replaced once with the sweep-only rule, before any use or results. No other redraw is allowed |

The 30-case pilot (task 1.7) compares the prototype verifier and the BARO-agreement filter. It runs with no
retries, so a rejected first attempt is final. It uses dev data only and refuses any reserved case. The pilot's
diagnoses come from the top sweep model, or a model of its family (D9 (b), 2026-11-17).

*Sources: DECISIONS.md D6, D9; split_spec.md §8; configs/eval.toml `[reserved]`, `[pilot]`; verifier/PILOT.md.*

## 4.4 Arms and the shared first pass

| Arm | What it decides |
|---|---|
| Agent alone | accepts every submitted diagnosis; the "accept everything" reference |
| LLM judge | accept / reject / not sure from an LLM that sees the same evidence as OpsPilot; one arm **per judge model**, never pooled |
| BARO-agreement filter | accepts only when BARO (RCAEval 1.12.0, run offline on the store's metrics) ranks the same root-cause service first |
| OpsPilot (main arm) | checks 1, 2, 3 and 5 against stored evidence, routed to accept / reject / not sure (D15 (5), agreed on #81). The results report this arm |
| OpsPilot, full-system variant (secondary, exploratory) | checks 1 to 5 and 7 on the same diagnoses, with checks 4 and 7 untuned and their guards off; no model calls, `max_retries = 0`, its own config hash (D15 (5), D16 (2)). Both configurations are frozen at M2, before any held-out run |
| BARO, multi-source BARO, chance | root-cause rankers with no verdict; references for accuracy |

- **First-pass sharing.** The verdict arms (the judge, the filter and OpsPilot, main and full-system) read the same first diagnosis from the same agent run, so
  they differ only in what they accept (task 2.6). AC@1 and AC@3 are therefore identical across arms that
  share a diagnosis; verifiers change which diagnoses are accepted, not which are right.
- **Fairness.** The judge gets the same evidence as OpsPilot and a recorded prompt-effort budget (CLAUDE.md §7.7): 15 tool calls, 20 turns, replies capped at `min(8000, the model's cap)` tokens (`docs/agent/JUDGE_ARM.md`). Its prompt is frozen as first written and never tuned (D17), a departure from task 2.5's "tuned prompt" that favours OpsPilot (sections 9 and 10).
- **Models.** The main study uses `gpt-oss-20b` alone, as the diagnosing model and as the judge (D13 (c), D14, D16 (6)). The second main-study model and the RQ3 model comparison are not run (D15 (4)). The DiagGuard-prompt and sanitization arms and Stage E are cut (D15 (4)).
- **Primary analysis** uses attempt 1 and repeat 1 for every arm. The retry loop (rejected diagnoses go back at
  most twice, so at most 3 attempts) is a separate, labelled analysis on the final attempt. Repeated runs are
  not pooled into the primary analysis; how repeats are summarised is open (`[TBD: team]` in metrics.md §1).
- **Roster.** Stage 1 results are per `model_key` and never pooled across models. The roster is three local open-weights
  models (section 9, decision D8).
- **Deviations that change an arm** (multi-source BARO's trace-column alias D-6, the `loadgenerator`
  exclusion D-7) are listed in section 9 and must be cited wherever those arms appear.

*Sources: metrics.md §1, §5, §10; DECISIONS.md D8; deviations.md.*

## 4.5 Metrics

Plan §6 lists the metrics; all get bootstrap 95% intervals. Definitions are in
[metrics.md](../eval/metrics.md) and are summarised here.

**Correctness (AC@1, AC@3).** The primary match is the **service** alone. `AC@1 = 1` iff the diagnosed
root-cause service equals the label's service; `AC@3 = 1` iff the label's service is among the (1 to 3) ranked
candidates. Service plus fault type is reported as a stricter secondary variant (AC@1-strict, AC@3-strict),
as a sensitivity analysis rather than a second primary. Reasons for service-level: the judge's confidence is
defined as the probability that the *service* is right, and RE3 fault types are opaque codes `f1`–`f5`. String
comparison is exact. `unknown` never matches a label.

**Non-submitted runs.** A run is submitted iff `status = "submitted"`. The other seven statuses
(`invalid_submission`, `no_submission`, `refusal`, `max_tokens`, `turn_limit`, `api_error`, `cost_limit`) count
as **wrong** for accuracy and as **abstain** for coverage, and a split case with no record counts as status
`missing`. The denominator is always `N`, the number of cases in the list, never the submitted count. Reported
beside every result: the count of each status, the coverage ceiling `c_max = n_submitted / N`, and AC@k over
submitted runs only. A diagnosis that was submitted but has no verifier record is a harness error, not an abstain.

**Acceptance.** Let `A` be the runs the arm accepts.

| Metric | Definition |
|---|---|
| Coverage | `\|A\| / N` |
| Accepted precision (**primary**) | share of `A` that is correct; undefined (reported "n/a", never 0) if `\|A\| = 0`; always printed with coverage and `\|A\|` |
| False-rejection rate | among submitted runs that are correct, the share the arm rejects |
| Not-sure rate | `not_sure / N` |
| Unsupported-diagnosis rate | share of submitted diagnoses with at least one cited evidence ID that no tool call of the run returned; also reported among accepted runs, and "wrong or unsupported" accepted |
| Claim consistency | claims whose cited IDs were all seen / all claims. It checks that cited evidence was seen, not that a claim matches what the tool returned (tool outputs are not stored) |
| Injection false-accept rate | accepted **and** the diagnosed service is the decoy the payload blames, by payload family, paired against the clean cases |
| Cost and latency | per case (over all `N`) and per accepted diagnosis (all spend divided by `\|A\|`). RQ3 uses time per accepted diagnosis: the arm's latency summed over all `N` cases, divided by the number accepted (D9 (f)) |

**Risk–coverage curves.** For each arm and model, submitted runs are ordered by the arm's score and a curve of
`(coverage, risk = 1 − precision)` is traced. Ties are never split: runs with an identical rank key enter
together. The curve ends at `c_max`.

| Arm | Ordering |
|---|---|
| Agent alone | agent confidence in its root cause |
| LLM judge | verdict tier (`accept` > `not_sure` > `reject`), then judge confidence (`ranking.judge_order = "tier_first"`; a proposal, see 4.10) |
| OpsPilot | verdict tier, then `score` (the number of passes over the **applicable** checks; a check that does not apply is left out, not counted as not passed; D9 (c)), then agent confidence |
| BARO-agreement filter | the same three keys, with its one check |
| BARO, multi-source BARO | score of the top-ranked service |
| Chance | a number derived from the SHA-256 of (seed, case ID) |

Because OpsPilot's third key is the agent's own confidence, OpsPilot and the filter are also plotted with
ordering (tier, score) only, so the reader can see how much of the curve comes from the verifier and how much
from the agent's confidence. A missing score in a verifier record stops the harness; it is never set to 0.

**Matched coverage (primary comparison).** At target coverage `c`, an arm's matched precision is the precision
of the smallest accepted prefix whose coverage is at least `c`. Two targets are used: `c* = 0.5` (fixed in every
resample) and OpsPilot's own accept coverage `c_ops` (recomputed per resample). Because of ties the realised
coverage can exceed the target, so it is printed beside the result. If two compared arms' realised coverages
differ by more than `coverage.match_tolerance = 0.05` (signed off 2026-11-15), the comparison is flagged
**not matched**; an arm that never reaches the target is also flagged.

**Area under the risk–coverage curve (AURC).** Lower is better. It is taken over the common range `[0, c_cmp]`,
where `c_cmp` is the smallest `c_max` among the arms compared, and divided by `c_cmp` so it reads as a mean
risk. `c_cmp` is computed on the original sample and held fixed in every resample. A resample whose curve does
not reach `c_cmp` has an undefined AURC and is counted with the undefined resamples.

*Sources: metrics.md §2–§6, §12; configs/eval.toml `[coverage]`, `[ranking]`.*

## 4.6 Bootstrap confidence intervals

All of these were **signed off on 2026-11-15 (#22)** and live in `configs/eval.toml [bootstrap]` and `[chance]`.

| Setting | Value |
|---|---|
| Primary resampling | **cluster (group-level)**: draw `G` groups with replacement, the resample is all cases of the drawn groups, and every metric is recomputed with that resample's own size as its denominator |
| Why | cases in a group are repeated injections of one fault and are correlated; a case-level bootstrap would give intervals that are too narrow |
| Group | `(dataset, system, root_cause_service, fault_type)`, read from the label file |
| Resamples `B` | 10,000 |
| Interval | 95% percentile interval, linear interpolation (numpy's default) |
| Seed | `bootstrap.seed = 20261112`; the chance arm has its own, `chance.seed = 20261113`. Both were fixed before any result was seen, and the values are arbitrary |
| Shared resamples | the group draws are generated once from the seed and reused for every arm, model and metric, so arms are compared on the same resampled cases |
| Differences | a CI on "arm X minus arm Y" is the percentile interval of the per-resample differences, not a comparison of two separate intervals |
| Undefined resamples | resamples where a metric is undefined (empty denominator, or an AURC curve that does not reach `c_cmp`, or an unreached matched point) are left out and counted beside the interval. If more than `max_undefined_fraction = 0.05` of the `B` resamples are undefined, no interval is reported and the point estimate stays |
| Too few groups | with fewer than `min_groups_for_cluster_ci = 10` groups (for a subset such as one system or RE3 only), no interval of any kind is reported: only the point estimate and the group count |
| Point estimate | computed on the original sample, not the bootstrap mean |
| Sensitivity | a case-level resample (draw `N` cases with replacement) is reported next to the primary and labelled as a sensitivity check; the headline interval is the cluster one |
| Subsets | per-system and per-dataset breakdowns are bootstrapped within the subset, by group, and labelled as such |

The harness prints the group count and group-size distribution with every result. On dev the intervals will be
wide: the 60-case sweep has only 41 groups.

**Open (§0 of gate1_rules.md):** whether the Gate 1 rules compare **point estimates or interval bounds**. One
choice will apply to all rules. Until it is made, each rule is written against the point estimate and the
interval is reported beside it. For the held-out success thresholds the sign-off fixes the test: the precision
margin needs both a point difference of at least 5 points and an interval excluding 0, and the poisoning rule
is decided on the pooled point estimate.

*Sources: metrics.md §7; configs/eval.toml `[bootstrap]`, `[chance]`.*

## 4.7 Gate 1: rules, pre-registration and sign-off

Gate 1 is decided by rules written and dated **before Stage 1 ran** (CLAUDE.md §7.2). The team signed them off
on **2026-11-15 (#22)**; Adhi, Pavani, Rohit and Sonika approved. The sign-off also set
`[gate1] signed_off = true` in `configs/agent.toml`, which is what unlocked sweep and judge passes of more than
one run. The team follows the rules even if it dislikes the outcome.

Gate 1 decides three things: the main-study models, the check build order, and the lead research question. All
Gate 1 measurements use **dev only**: the 60-case sweep for G1b, G1d, G1e and G1f's cost, and the 30-case pilot
for G1a. The prototype verifier (checks 1–3) is what is measured, not the final one.

| Rule | Plan wording (if → then) | Measurable condition and signed-off values |
|---|---|---|
| **G1a** | prototype and BARO filter make the same accept decision on ≥ 90% of pilot cases → strengthen checks 4, 5 and 7 first; if agreement persists, switch to Alternative A (the check-ablation study) | agreement rate on submitted attempt-1 diagnoses in the pilot, "same" meaning both accept or both not accept; threshold 0.9. Pilot cases with no submitted diagnosis are not in the rate and are counted separately. **Persists** = the re-measured agreement on the disjoint set is still at least 90%, with a precision-difference condition (`ε = 5` points) as a labelled addition. The pilot uses the top sweep model or a model of its family (D9 (b)). **Open:** the protocol for the disjoint set |
| **G1b** | the best model's wrong-but-confident rate is below `[NEEDS]` → RQ3 (cost) and RQ2 (poisoning) lead | wrong-but-confident = submitted, wrong, and `confidence ≥ τ`, over the model's submitted diagnoses. `τ = 0.8`; rate threshold 10%. The rate over all `N` is reported alongside |
| **G1c** | always → build checks in order of the most frequent observed failure modes | counts of wrong runs per coded failure mode, mapped to the check that would catch each (section 4.8). **Open:** the taxonomy sign-off, the sample size, and the tie-break |
| **G1d** | always → main-study models are the top model plus the cheapest model within `[NEEDS]` points of it | top = highest AC@1 on the sweep over all `N`; second = among models within `δ = 5` AC@1 points of the top, the one with the lowest time per case, in place of cost (D9 (e); section 4.9). **Open:** what to do if no model is within `δ` |
| **G1e** | an LLM judge matches the prototype → continue; report the head-to-head as found | accepted-precision gap, judge minus prototype, both at OpsPilot's accept coverage; "matches" if the absolute gap is at most 5 points (coverage tolerance ±5 points). The outcome is the same either way, so the rule changes no decision. **Open:** which judge |
| **G1f** | projected cost exceeds budget → drop to two models and reduce repeats | measured cost per case × planned case runs. The budget is now 0 (D8). **Open: the planned runs and repeats, and the reduced number of repeats** |

**Precedence** (signed off): tier 0 measures everything and decides nothing; tier 1 are hard constraints
(measurement validity, with unpriced calls and incomplete sweeps blocking the cost rules); tier 2 picks the lead
question: G1a first, so that if agreement persists Alternative A leads and G1b does not change the lead, otherwise G1b decides;
tier 3 breaks ties by time per case (D9 (e)). G1d is applied before G1f. G1c and G1e change no lead question or model and sit
outside the order. The reasoning given: a rule about the verifier outranks a rule about the agent, because if
the verifier only reproduces BARO, cost and poisoning results would describe an uninteresting system.

Where a rule says "frontier model" it means a model of the frozen open-weights roster (section 9). The Gate 1
decision record is written by Sonika after the rules are applied; its results are in section 5.

*Sources: gate1_rules.md; DECISIONS.md D8; configs/eval.toml `[gate1]`; PROJECT_PLAN Stage 1.*

## 4.8 Failure-mode coding (method)

This is the method for task 1.8 and rule G1c. Its **results** are in section 5. Codebook version 1 and the sizes
below are a draft awaiting team sign-off, and Rohit confirms the mode → check mapping. The taxonomy is a
judgement, so it is written down and signed off **before any coded run is counted**.

**Which runs are coded.** A run is eligible iff all hold: it is first-pass (`attempt = 1`, `repeat = 1`); its
status is `submitted` (other statuses are counted by status, not coded); it is wrong at service level (including a
service outside `valid_services`) or the service is right and the fault type wrong (`strict_only`); and its case is
in the sweep split and **not** in a reserved group. Reserved-group run files are not opened. Counts are reported both
ways so check 5 does not get zero by construction.

**How many.** If at most `census_max = 60` runs are eligible, all are coded. If more, a seeded sample of
`sample_size = 60`, stratified by `model_key`, ranked within a model by the SHA-256 of `[seed, model_key, case_id]`,
with `failure_modes.seed = 20261116`, fixed before the number of wrong runs was known. The population is pooled
across models, with per-model counts beside it. If sampled, counts are of coded runs, not population counts.

**The eight modes.**

| Code | Mode | Check that could catch it |
|---|---|---|
| M1 | unsupported citation | check 1 |
| M2 | cause not anomalous | check 2 (check 7 in part) |
| M3 | onset after symptom | check 3 |
| M4 | broken path | check 4 |
| M5 | fault-type mismatch | check 5 |
| M6 | single source only | check 7 |
| M7 | plausible neighbour (a real, anomalous victim or neighbour of the true cause) | none |
| M8 | scope or label issue | none |

M7 and M8 are real categories with no mapped check. They are reported as the **residual** and are not forced onto
a check. "Catches" says what a check could flag by its definition, not that the prototype does; checks 4, 5 and 7
may be vacuous (task 3.4 measures this).

**How a coder decides.**

- The coder sees the diagnosis, the run record, the dev label's service and fault type (never `raw_key`), and
  read-only store queries on that dev case. The coder does **not** see any automatic column or verdict-record
  output until the row's coding is saved; those live in a separate file.
- Exactly one **primary mode**: the earliest step in the agent's reasoning, visible in its claims and tool
  calls, where the diagnosis went wrong. Up to two secondary modes. A one-line evidence note.
- If two modes fit about equally, the better one is primary, `ambiguous = 1`, and the runner-up goes in `alt_mode`.
  The ranking is later recomputed with every ambiguous run switched to its `alt_mode` to test stability.
- If the evidence cannot be rebuilt, `codable = 0` with a reason; such runs are reported, never forced into a mode.
- Modes are decided from the data (the diagnosis and the store), not from what a check says. The checks' outputs
  are compared afterwards in a cross-tab.
- A coder can see which tools were called, with which arguments, and which evidence IDs came back, and can confirm
  a re-run query returns an identical result by digest, but cannot read what the agent read; content is re-derived
  by re-running the query.

**Calibration, second coder and agreement.**

- Before the counted coding, Sonika and Pavani code about 8 runs together to settle the codebook. Calibration changes
  only the wording of codebook v1; the runs are then coded under the frozen wording like all others.
- **Second coder: Pavani**, not Rohit, who owns the checks being ranked. The second sheet is **blind** (no mode, note
  or automatic column).
- The second coder codes a seeded random subset of the saved, codable rows of size
  `ceil(second_coder_fraction × coded runs)`, with `second_coder_fraction = 0.25`, at least `second_coder_min = 15`,
  never more than were coded.
- **Agreement reported:** raw agreement and Cohen's κ on the primary mode, and the same at the **check level**
  (the mapped check, with `none` for M7 and M8), which is what G1c uses; intervals by the group bootstrap.
  **The acceptance threshold for agreement is not decided** (`[TBD: team]`), and no number is assumed.
- Disagreements are adjudicated by discussion with a third person (neither coder settles their own disagreement) and the
  result goes in `final_mode`. If check-level agreement fails the future threshold, the codebook is fixed **before**
  any count is looked at.

**What G1c computes.** From codable rows with a saved effective mode: counts per mode and per check (residual shown
as a share); distinct cases and groups per mode; group-bootstrap 95% intervals; **rank stability** of the check order
(the share of resamples with the same order, and whether it holds with ambiguous runs switched to `alt_mode`); a
cross-tab of mode against each check's status; and the checks ordered by descending count. The tie-break
(more wrong-but-confident runs first) is a proposal, and anything still tied stays `[TBD: team]`. Checks 1–3 are
already prototyped, so the actionable order is among 4, 5 and 7; the six-way order is reported too. The stage-2
summary records the coding file's SHA-256 and refuses a file whose rows carry more than one verifier-config hash.

*Sources: failure_modes.md; configs/eval.toml `[failure_modes]`; gate1_rules.md G1c.*

## 4.9 What cannot be measured at a $0 budget

Decision D8 (2026-11-15) set the budget to $0 and replaced the frontier sweep with three local open-weights
models. Every roster model's price fields are `0.0`, so:

- cost per case and cost per accepted diagnosis are 0 for every model and arm;
- **G1d's tie-break** ("cheapest within `δ`") and **RQ3's cost-precision comparison** have no cost signal.
  Decision D9 (2026-11-17) replaces cost with time (e, f):
  - **Time per case** = the sum of `latency_s` over all `N` saved repeat-1 agent runs (attempt 1), whatever their
    status (a run that ended in `api_error`, `max_tokens`, `turn_limit` and so on counts its real time), divided by `N`.
    **A missing repeat-1 run is neither counted as 0 nor dropped**: a sweep with a missing repeat-1 run is not valid
    and must be rerun, and time per case is then **not computable**, never 0. Counting it as 0 would make a model that
    crashes look faster; dropping it would hide the hard cases.
  - G1d's tie-breaks (gate1_rules.md §3 tier 3) use "lower time per case" in place of "lower cost per case".
  - RQ3 uses time per accepted diagnosis (the arm's latency over all `N` cases, divided by the number accepted).
  - **Condition:** times are comparable across models only because all roster models run on Rohit's Mac (D8), one at
    a time, under the same load. If that stops being true for any run, this does not apply to it and the report says so.
  - The cost figure stays in the report for provenance.

The form of the **RQ3 margin** is still open. Task 3.3 (BARO-onset ablation for check 2) uses the shared onset
detector (`onset.py`) as BARO's onset source (D9 (d)).

## 4.10 Status of each definition

As of 2026-11-29, from the source documents and decisions D9 to D17. "Signed off" means the team agreed on
2026-11-15 (#22); "decided" means recorded in DECISIONS.md; anything else is open or a proposal, and the section that
relies on it says so. Check the source before finalising the report.

| Item | Status |
|---|---|
| `c* = 0.5`, tolerance ±5 points, the 5-point precision margins | signed off |
| Poisoning threshold: a paired rise of at most 5 points | decided, D9 (a) (2026-11-17); the 5 points and pooling signed off 2026-11-15 |
| Bootstrap: `B`, interpolation, undefined-resample cut-off, minimum groups, both seeds | signed off |
| G1a threshold, the "persists" definition, `ε`; G1b `τ` and 10%; G1d `δ`; G1e margin; precedence | signed off |
| G1a pilot model: the top sweep model, or a model of its family | decided, D9 (b) |
| Verifier scoring over the applicable checks (a check that does not apply is left out) | decided, D9 (c); Rohit implements it before check 4 joins the `opspilot` arm |
| BARO's onset source for task 3.3: `onset.py` | decided, D9 (d) |
| G1d tie-break: time per case instead of cost; a missing repeat-1 run makes it not computable, never 0 | decided, D9 (e) |
| RQ3 uses time per accepted diagnosis instead of cost | decided, D9 (f); condition: one Mac, one model at a time (D8) |
| Reserved groups and pilot (D6) | decided; RE3-only pool confirmed after the draw |
| **RQ3 margin** | **open** (its form; D9 (f) fixes only the quantity) |
| G1f planned runs, repeats, reduced repeats | closed: G1f is not triggered at a $0 budget (D14 (2)); the planned runs are still needed for the run plan as a time question |
| G1c taxonomy, agreement threshold | decided, D13: codebook v1 after calibration, κ ≥ 0.6 at the check level, adjudication. The tie-break for equal counts remains open (checks 4 and 7 tied at 0 at Gate 1) |
| §0: point estimates vs interval bounds | decided at Gate 1 sign-off: point estimates decide, CIs reported beside them; a choice made after the results were seen (D15 (6), #81). It covers Gate 1's rules only, not the success criteria (D16 (3)) |
| Which judge for G1e; no-model-within-`δ` behaviour | decided: gpt-oss-20b (D14 (1)); the top model alone (D13 (c)) |
| G1a disjoint-set protocol ("persists") | not measured; a limitation (Gate 1 decision record, 6a) |
| Service-level as the primary AC match; `ranking.judge_order = "tier_first"`; D-7 (`loadgenerator`) | proposals awaiting sign-off |
| Definitions in metrics.md §12 (unsupported, claim consistency, injection false-accept, cost and latency) | proposals in the source; sign-off to be confirmed |
