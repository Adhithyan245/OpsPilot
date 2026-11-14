# Weekly sync agenda: evaluation items

Prepared by Sonika. Sources: open items in [metrics.md](metrics.md) §11, every `[TBD]` in
[gate1_rules.md](gate1_rules.md) and [split_spec.md](split_spec.md). Date and attendees: `[TBD]`.
**Every default below is a proposal, not a decision.** Where I have no grounded number I say "no default":
a value in this table must not be taken from here (CLAUDE.md §0.2).

## Decide today (6 items)

The rows named in brackets are the detail tables below. A default is a proposal, not a decision.

| # | Decision | Recommended default |
|---|---|---|
| D1 | **Gate 1 sign-off: thresholds and precedence** (blocks the sweep) [rows 1, 2, 4, 6, 7] | Accept the §3 precedence as written (G1a over G1b if agreement persists; G1d then G1f); G1a "persists" = re-measured agreement rate still ≥ 90% on the disjoint set (the plan's metric), with the precision-difference CI (`ε = 5` points) as a separate, optional proposal; `τ = 0.8`, `δ = 5` points; "cheapest" = total spend / N from the agent cost log, joined to saved records. Do **not** fill the date line until rows 3, 5, 8, 9, 11 and 12 are also settled; they must be done before Stage 1 runs, so they cannot wait past this week |
| D2 | **Q10 score definition** (count of passed checks; then verdict tier, score, agent confidence) [row 13] | Sign off. R1 (integer score) is done in verdict_record v1.1.0 (PR #3, on `dev`); verify on a v1.1.0 record before relying on it (row 26) |
| D3 | **Ranker `no_anomaly` / `error` rule** (AC@1 = AC@3 = 0, abstain, still in N, separate counts; `error` follows the `api_error` re-run policy) [row 23] | Sign off |
| D4 | **Reserve clean re-measurement groups before Rohit's pilot runs** (option 2 of §0; the pilot is Rohit's task, not Adhi's) [rows 5, 34, 40; §0] | See the proposal below. Reserve first, then Rohit draws the pilot only from non-reserved groups |
| D5 | **`checks[]` completeness** (always list every configured check, `abstain` where it cannot run) [row 27] | Done in verdict_record v1.1.0 (rule 9, enforced by the validator against `configs/verifier.toml`); verify. One gap to raise with Rohit: the validator does not compare `versions.verifier_config_sha256` with the config it validates against |
| D6 | **Budget** (Adhi): the total, the planned runs and repeats, the projection formula [row 10] | The number is Adhi's; **no default**. Projection = cost per case × planned runs. Needed to evaluate G1f at all |

### Proposal for D4: draw the reserved groups now

*Needs team sign-off first. The file below is not created yet.*

- **What:** about 10 whole dev groups (group = `(dataset, system, root_cause_service, fault_type)`,
  split_spec.md §2), about 30 to 34 cases (groups have 3 or 4 cases). Dev only; test labels are not involved.
- **Where from:** outside the 60-case sweep where possible. Only 6 groups (18 cases, all RE2, 2 groups per
  system) lie outside it, so take all 6, then about 4 more whole groups drawn by seed from the sweep's
  remaining groups, **excluding the group containing re2-tt-004** (RE2, TT, ts-order-service, disk), which has
  already been inspected. That group is in the sweep, so the pool for the extra 4 is 40 groups and the 6
  outside-sweep groups are unchanged. RE3 has no group outside the sweep, so the extra 4 are the only chance of RE3 in the set;
  whether to stratify that draw by system is `[TBD: team]` (default: no, plain seeded draw).
- **Seed:** fixed, in a config under `configs/` with a source comment (CLAUDE.md §0.3), set before the
  draw. Value `[TBD: team]` (default: any fixed integer chosen at sign-off, as in row 15).
- **Record:** `splits/reserved_remeasure.json`, holding **case IDs only** (no labels, no group keys). The
  seed and procedure live in the config and split_spec.md, not in the file.
- **Rules once drawn:** nobody inspects these groups' diagnoses, verdicts or check outputs to strengthen
  checks 4, 5 or 7, and the failure-mode coding (G1c) skips them. They still count in the G1b and G1d model
  comparisons, which tune nothing. Rohit's pilot cases come only from non-reserved groups. Sonika's
  disjointness check (row 41) then covers the pilot, the strengthening log and this set.
- **Cost:** a smaller G1c coding sample. If the draw yields fewer than the minimum size (row 17), the
  team decides; nothing is substituted silently.
- **Ownership:** `splits/` holds Pavani's split files, so she confirms it is the right home before the file
  is created; the draw code is Sonika's (`src/opspilot/eval/`).
- **Order:** sign-off, then draw, then Rohit's pilot cases, then strengthening. The draw cannot follow the
  pilot, or the pilot may already have used some of those groups.

# Can wait / async

Rows already on today's list (1, 2, 4–7, 10, 13, 23, 27, and the pilot/reservation rows 5, 34, 40) are
decided above; the tables below keep the full detail and the remaining items.

## 0. Feasibility question (needs an answer before item 1 can be signed)

G1a's re-measurement needs a fresh 30-case dev subset, disjoint **by group** from the pilot and from the
cases used to strengthen checks 4, 5 and 7. From `labels/dev_labels.csv` and `splits/dev_sweep60.csv`:

- Dev has 144 cases in 47 groups. The 60-case sweep touches **41** of those groups.
- Only **6 groups (18 cases, all RE2, 6 per system)** lie wholly outside the sweep. RE3 has none.
- So if the pilot or the strengthening uses *any* sweep case in a group, a clean 30-case subset **does not
  exist** (18 < 30; and 6 groups is below the proposed 10-group minimum for a cluster CI).
- The pilot case list is not in the repo, and the pilot (task 1.7) depends on the sweep (1.4), so it very
  likely draws on sweep groups.

**Ask:** which of these? (a) shrink the subset to the 18 clean cases and accept no cluster CI; (b) reserve
the subset from groups outside the *pilot* only (about 10 groups, 30 cases, may be in the sweep), and
bar Rohit and the failure-mode coding (G1c) from inspecting those groups; (c) drop the CI criterion for
"persists". **Recommend (b):** the held-out groups still count in G1b/G1d model comparison, which tunes
nothing, and cost is a smaller G1c coding sample. Draw the reserved groups before Rohit picks the pilot
cases (D4), so no pilot list is needed first.

## 1. Team: Gate 1 sign-off (blocks the sweep, so first)

| # | Item | Recommended default |
|---|---|---|
| 1 | Date and sign-off of gate1_rules.md (before Stage 1 runs) | Sign at this meeting, with items 2–11 settled or explicitly left `[TBD]` and the rules then blocked |
| 2 | §3 rule precedence (G1a over G1b if agreement persists; G1d then G1f) | Accept as written |
| 3 | Compare point estimates or CI bounds in the rules | Point estimates decide, CIs reported beside them (a 60-case sweep gives CIs too wide to decide on) |
| 4 | G1a: "persists" = the agreement rate re-measured on the disjoint set is still ≥ 90% (the plan's metric). Separate proposal P2: upper 95% CI bound of (OpsPilot − BARO filter) precision at `c_ops` below `ε` | Accept the 90% reading; adopt P2 only as extra evidence, `ε = 5` points |
| 5 | G1a: disjoint re-measurement protocol, group-level draw seed, minimum size | Item 0 (b); minimum 20 cases and at least the min-groups figure (item 17); seed as in item 15 |
| 6 | G1b: rate threshold; τ; "wrong-but-confident" definition | τ = 0.8 and the definition as written; **threshold: no default** (needs team judgement) |
| 7 | G1d: δ; "cheapest" = total spend / N; if no model within δ | δ = 5 points; definition as written; if none, the top model runs alone and the second model stays Should tier |
| 8 | G1e: margin for "matches" | No default; set before the sweep, not after |
| 9 | G1c: failure-mode taxonomy, mode → check mapping, tie-break | Sonika drafts taxonomy by the next sync, Rohit maps modes to checks; ties go to the mode with more wrong-but-confident runs |
| 10 | G1f: budget, planned runs and repeats, reduced repeats | Budget from Adhi (no default); projection = cost per case × planned runs; reduced repeats = 1 |
| 11 | Tier 1 cut-offs for "measurement not trustworthy" | `missing` sweep cases ≠ 0 stops the rules, checked only after the resume completes; non-submitted-share cut-off: no default, judged on the data |
| 12 | Success thresholds (plan §1): coverage target `c*`, precision margin, poisoned false-accept ceiling, RQ3 margin | No default (plan's "e.g. 50%" is an example). Write them, dated, before the sweep |

## 2. Team: metric definitions (metrics.md §11)

| # | Item | Recommended default |
|---|---|---|
| 13 | Q10 sign-off (score = number of passed checks; tier, then score, then agent confidence) | Sign off; rows 26 and 27 are done in v1.1.0, verify |
| 52 | **Scoring bias of the pass count (proposal: the team decides).** `score` = the number of passed checks (Q10), so a check that does not apply counts as not passed. Example: check 3 abstains with no missing item when the root cause is the symptom service. Such a diagnosis scores at most `N − 1` and ranks below the full-score accepts in the same tier (metrics.md §8). Options: (a) keep it, as decided; (b) score passes over the applicable checks, which needs the record to tell "does not apply" (an abstain with no missing item) from "could not run" (an abstain with missing evidence). The choice changes the order inside a tier only, not the verdicts. **New evidence from PR #16 (check 4, not yet in `[checks]`):** once check 4 is added, a same-service diagnosis can reach at most `N − 2` (checks 3 and 4 both abstain as not applicable), and every Sock Shop case has no traces, so check 4 always abstains there and all Sock Shop records have a ceiling of `N − 1`. Pooled risk–coverage curves would mix systems with different score ranges. This strengthens the case for (b). *The Sock Shop no-traces claim is taken from the PR and not yet checked against the store.* | Decide **before check 4 enters the `opspilot` arm** (it changes the config hash); the PR #16 evidence favours (b). If the team keeps (a), disclose the bias and read curves per system |
| 14 | Service-only as the primary AC match; strict variant as sensitivity | Yes |
| 15 | Bootstrap seed and chance seed, and the config file | Any fixed integers chosen at the meeting, recorded in `configs/eval.toml` (created; these keys are unset until decided) with a source comment; no convention claimed |
| 16 | Coverage-matching tolerance | ±5 coverage points (one sweep case is 1.7 points) |
| 17 | Undefined-precision resample cut-off; minimum groups for a cluster CI | 5% of resamples; 10 groups (allows RE2 per system, 12 groups each; not RE3, 3–4) |
| 18 | Re-run policy for `api_error`, `cost_limit`, ranker `error` | Aligned with the runner. `cost_limit`: nothing to decide; it is not saved and the runner re-runs it on resume, and `missing ≠ 0` blocks Gate 1 only after the resume completes. `api_error`: its record is saved and a resume skips it, so default: Adhi re-runs up to 3 tries by deleting the record, same for all models, decided before results. Ranker `error`: same 3 tries |
| 19 | Summary of repeated runs | Primary analysis uses the first run; report the AC@1 range across repeats per model, never pooled |
| 20 | Judge ranked by verdict tier first, as the verifiers are | Yes (same rule for all three verdict arms); keep confidence-only as a sensitivity curve |
| 21 | Keep the (tier, score)-only sensitivity curve | Keep |
| 22 | Score and curve for BARO and multi-source BARO | Curve from the top-1 score, secondary to AC@k |
| 23 | Ranker `no_anomaly` / `error` rule (AC@k = 0, abstain, separate counts) | Sign off |
| 24 | ~~Valid-services asymmetry (BARO filtered, agents not) until store v1.1.0~~ **Mostly closed by store v1.1.0:** agents and rankers both start from `cases.services`, which no longer holds the network-only entities. What remains is D-7: `loadgenerator` in RE2 (excluded for rankers and chance, still visible to agents) and the other quirk entities (item 50) | Accept and disclose the remaining difference; it favours BARO, so it works against us |
| 25 | Split spec sign-off; Stage 3 hash re-check | Sign off; adopt the re-check |
| 47 | Sign off the proposals: "highest AC@1" as best/top model (G1b, G1d), `B = 10,000` and the percentile interpolation (metrics.md §7); all keys in `configs/eval.toml` with source comments | Accept all; set the values in `configs/eval.toml` in the sign-off PR |
| 48 | Sign off the metrics.md §12 definitions (unsupported-diagnosis rate, claim consistency, injection false-accept rate, cost and latency per case and per accepted diagnosis). Open asks: should Adhi store tool outputs (content-level claim consistency), should verdict records and ranker output carry a latency field (Rohit) | Accept as proposals; ask both |
| 49 | Ranker-output schema ownership: Sonika owns `schemas/ranker_output.v1.json`, Rohit produces the records. Propose a CLAUDE.md change (needs team agreement): repo map `schemas/` gains "Sonika (ranker-output schema; Rohit produces the records)", and the §4 shared-interfaces table gains "Ranker output (ranker, ranked, status, versions) \| Sonika (schema), Rohit (producer) \| Sonika (harness)" | Accept both lines |
| 43 | **Multi-source BARO (`mmbaro`) inputs.** It is a Must-tier arm (CLAUDE.md §2) and not a scope cut. The problem is a data dependency: the log and trace inputs it needs are not in the store in the form `mmbaro` needs. Rohit says exactly what `mmbaro` needs (tables, columns, granularity); Pavani says whether the store can provide it, and by when. The ranker schema already allows an all-null, rank-only ranking for `baro_multisource` | Keep the rank-only support. Resolve the inputs before Week 3 |

## 3. Rohit

| # | Item | Recommended default |
|---|---|---|
| 26 | ~~`score` is `number \| null`, provisional~~ **Done in verdict_record v1.1.0, verify:** `score` is a required integer equal to the pass count, set on every record (R1; validator rule 7) | Verify against a v1.1.0 record: NaN, null, float, bool and a wrong count are all rejected (checked on Rohit's fixtures) |
| 27 | ~~`checks[]` "holds only the checks that ran"~~ **Done in verdict_record v1.1.0, verify:** rule 9, `checks[]` equals the arm's list in `configs/verifier.toml [checks]`, `abstain` where a check cannot run | Verify; ask Rohit to also compare `versions.verifier_config_sha256` with the validating config |
| 28 | Location of replay records | A separate directory the harness is never given |
| 29 | Q7: BARO source and the agreement rule. Blocks tasks 1.6, 1.7 and G1a | Rohit proposes; needed before the pilot |
| 30 | Strengthening-case log: open it before strengthening starts (IDs only) | Yes, dated, frozen when strengthening ends |
| 31 | Producer of the ranker output (schema already defined) | Rohit, as in metrics.md §10 |
| 34 | Pilot case list (the pilot is Rohit's task): draw only from non-reserved groups | After the reservation (D4); send the list to Sonika |
| 51 | **Ranker `no_anomaly` versus `error` (Sonika's proposal).** BARO cases whose outcome is deterministic become `status = no_anomaly`: all columns constant, no rows on one side of the alert, a null `alert_ts`. Real exceptions (a crash, a missing package, bad input) stay `status = error`. The two statuses are counted separately (metrics.md §10), and `error` follows the re-run policy of item 18, which would give the same result again for a deterministic case | Rohit maps the deterministic cases to `no_anomaly` in the producer; the team confirms the list |

## 4. Adhi

| # | Item | Recommended default |
|---|---|---|
| 32 | ~~Does the cost log hold `cost_limit` spend that run records lack?~~ **Closed:** Adhi confirms it does (and that `costs` counts all submit attempts within a run and non-submitted runs). Repeats' spend is reported separately (main analysis `repeat = 1`), and log entries with no saved record are excluded from the comparison and reported separately | Harness computes cost per case itself; it does not use `CostLog.summary()["cost_per_case_usd"]` |
| 46 | After the sweep, compare the logged total with each provider's billing dashboard and record the gap; what gap counts as material | Record the gap (USD and % of billed); flag above 5% of billed; the G1d/G1f figures stay the log's |
| 33 | Which model's diagnoses the pilot uses; which judge for G1e | Pilot: top sweep model by AC@1; judge: same model family as the top agent |
| 35 | Roster freeze (OpenAI flagship, open-weights, low-cost models are still `[NEEDS]`) | Freeze before the sweep |

## 5. Pavani

| # | Item | Recommended default |
|---|---|---|
| 36 | Confirm split_spec.md matches `splits.py` (key includes `dataset`; seed; hash procedure) | Confirm or correct |
| 37 | ~~Date for store v1.1.0 (ends the valid-services workaround)~~ **Done:** store v1.1.0 is on dev and in use (now v1.2.0, which only adds `baselines` rows); the harness derives `valid_services` from the store (metrics.md §2, D-7) | None |
| 50 | **D-7 question. ANSWERED by Pavani; the store view is merged (store v1.3.0, PR #20) and the harness now reads it.** Sonika proposes excluding `loadgenerator` in RE2 (it is still in RE2 `cases.services` as a real pod; it is already excluded in RE3 by store v1.1.0). Which other entities that are observed only in `metrics.csv` and still in `cases.services` should be excluded from `valid_services`: `frontend-external` (118 OB cases), `PassthroughCluster`, `InboundPassthroughClusterIpv4`, `istio-init`, the Sock Shop containers seen in OB and the Online Boutique containers seen in SS? Why Pavani: she knows how they arise (STORE_SCHEMA.md, Known data quirks) and whether a store rule can drop them. **Answer:** Pavani checked all 360 cases and proposes one rule: an entity is dropped from `valid_services` if it never appears as a pod, a log source or a span service in any case of its system. It is applied per system, not per dataset, through a store view she will add. Her finding behind "per system": `frontend` is a leftover Online Boutique container in one RE3 SS case but the real entry service in RE3 OB, so the rule drops it in SS and keeps it in OB. `loadgenerator` is not covered by this rule (in RE2 it is a real pod): it stays a separate judgment exclusion in `configs/eval.toml`. The view is the `valid_services` view in store v1.3.0. The harness now reads valid services from it (a case with no row in the view stops the harness), so the other entities are no longer valid answers. Recorded in `configs/eval.toml` and `docs/eval/deviations.md` | Done in the harness PR that reads the view (paired with Adhi's #28 and Rohit's BARO wrapper switch; the three merge back to back); `exclude` keeps only `loadgenerator` |
| 38 | Hand test labels to Sonika privately **now** (task 1.2 seals them), if not already done; delete her copy afterwards. Sonika checks the hash on receipt and holds them unopened until Stage 3 | As the sealed README says: steps 1–3 at generation; opening only at Stage 3, after M2 |

## 6. Sonika (my own)

| # | Item | Recommended default |
|---|---|---|
| 39 | Test group count (needs the sealed labels) | Record at Stage 3 |
| 40 | Draw the fresh re-measurement subset by group, with a seed, before strengthening starts | After item 0 is answered |
| 41 | Check disjointness (by group) of the fresh subset and Rohit's log before the re-measurement | Yes; any overlap is an error |
| 42 | Draft the G1c taxonomy | Next sync (item 9) |
| 44 | Write negative harness fixtures for the non-submitted, `missing` and judge-failed paths (Rohit's joinable set has only `submitted` runs) | Hand-made like Rohit's, placeholder IDs, one per status in metrics.md §3 plus a submitted diagnosis whose judge did not submit; before the harness adapters are written |
| 45 | Add `rfc3339-validator` once Rohit lands it, to strengthen the ranker schema's date checks (today only a UTC-suffix pattern guards `onset_ts` and `produced_at`, so `garbageZ` passes) | Add it to `pyproject.toml` when it is on dev, add tests that a malformed timestamp is rejected, and re-run the ranker tests |
