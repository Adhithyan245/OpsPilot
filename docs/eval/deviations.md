# Deviations from upstream methods and from the plan

Owner: Sonika. Status: **DRAFT.** A deviation is a place where an arm, a metric or an input differs
from what the upstream method (RCAEval, BARO) or the plan would do by default, and the difference could
change a result. Each entry says what differs, why, where it is pinned, and who decided. Nothing here is
a result.

Entry IDs follow the team's existing numbering for the item. D-6 is the ID used in
[docs/verifier/mmbaro_inputs.md](../verifier/mmbaro_inputs.md) §6. It is not the same series as
`D1`–`D3` in [docs/DECISIONS.md](../DECISIONS.md).

## D-6: multi-source BARO trace columns use Pavani's service alias

> **Never applied:** the multi-source BARO arm this row was written for was not run (see "The multi-source BARO arm was not run (#165)" below), so this deviation's effect on that arm never arose.

| Field | Value |
|---|---|
| Arm affected | `baro_multisource` (verifier workstream, Rohit) |
| Decided | 2026-11-10. Rohit proposed it; Pavani confirmed (mmbaro_inputs.md §6, HANDOFF_verifier.md) |
| Upstream behaviour | RCAEval maps a column name to a service as the text before the first `_` (with `-db` removed). For the OB trace columns this gives `frontendservice`, which is not in `cases.services`, so the frontend's trace evidence would be dropped as an unknown service. |
| Deviation | For **trace columns only**, a name in `mmbaro`'s `ranks` is matched on `trace_op_series.column_name` (raw) and mapped to a service through `trace_op_series.service`. That column has Pavani's alias applied: `frontendservice` → `frontend` (RE2-OB). Metric and log columns still use RCAEval's rule. |
| How the alias is applied | A whole-name replacement: the service prefix is replaced only if it equals the alias key exactly (`pandas.Series.replace` with a dict, `src/opspilot/ingest/pipeline.py:175` and `:238`). Not a substring or regex replacement. `column_name` stays raw. |
| Where the alias is configured | `configs/ingest.toml`, `[systems.service_aliases]`, `OB = { frontendservice = "frontend" }` |
| Pinned in `configs/verifier.toml` | **Pinned** (Rohit's PR #11, merged). On `dev`, `configs/verifier.toml` has the top-level `[service_aliases]` table (`OB = { frontendservice = "frontend" }`), a copy of `configs/ingest.toml [systems.service_aliases]`; it is not `[baro.service_aliases]`. The BARO config loader (`src/opspilot/verifier/baro.py`) refuses to load it if the copy differs from what ingestion loads (`opspilot.ingest.config.SERVICE_ALIASES`; D-6b), and the error says to update both files together. I checked this in the code and config on `dev`; I have not run the wrapper. `configs/verifier.toml` belongs to Rohit, so this file does not change it. |
| Related, not part of D-6 | OB trace columns whose service is `health` or `traceservice` are never in `cases.services` (Pavani: 0 of 90 RE2-OB cases; Rohit has not inspected them), so the valid-services filter drops them. The valid-services question after store v1.1.0 is D-7 (open, Sonika). |
| Why it matters to evaluation | Without the alias the frontend's trace evidence would not count towards the multi-source ranking, which could lower AC@k for cases where the frontend is the root cause. With it, the arm departs from RCAEval's published scoring on those columns. Report the arm as "multi-source BARO with D-6", never as unmodified RCAEval. |
| Verified | Rohit confirmed on store v1.1.0: `frontend` is in `cases.services` for all 90 RE2-OB and all 30 RE3-OB cases, and the alias is a whole-name replacement that can never produce `front` (`front` is a Sock Shop `network_group` entity, not a service). Reported by Rohit; I have not re-run the check on the store myself. |
| Status | Verified as above. `mmbaro` itself has not been executed on any case (mmbaro_inputs.md §7). |

## D-7: `loadgenerator` stays excluded from `valid_services` in RE2

| Field | Value |
|---|---|
| Arms affected | All: agent answers, BARO and multi-source BARO rankings, chance, and the label check |
| Decided | 2026-11-10, Sonika (owner of D-7 in mmbaro_inputs.md §6). Team sign-off pending. |
| Default behaviour | From store v1.1.0, `cases.services` excludes `entity_type = 'network_group'` entities. `loadgenerator` is a `network_group` in RE3 OB and SS only. In RE2 it is a real pod and stays in `cases.services` (STORE_SCHEMA.md, Known data quirks). |
| Deviation | `valid_services(case) = cases.services` minus an explicit exclusion list in `configs/eval.toml`. The list holds `loadgenerator`, so it is excluded in RE2 as well. |
| Why | It is a load generator, not a service under diagnosis. The earlier rule (metrics.md §2) already excluded it, and no label in `labels/dev_labels.csv` names it. |
| Pinned | `configs/eval.toml`, `[valid_services] exclude` (`RE2 = ["loadgenerator"]`, source comment "Sonika's proposal, team sign-off pending (D-7)"). If the key is unset the harness fails and names D-7. `schemas/ranker_output.v1.json` no longer has a name list (dropped after Rohit's review of PR #4): valid services come only from the store plus this key, and the harness refuses any other name in `ranked`. The schema stays at 1.0.0 (PR #4, Sonika's, is unmerged). The other entities: answered by Pavani; her store view (the `valid_services` view, store v1.3.0, PR #20) is read by the harness (sync_agenda.md item 50, below). Rohit's PR #11 (merged) also carries a pinned copy of this rule in `configs/verifier.toml [baro.valid_services]` and refuses to run if it differs from `configs/eval.toml [valid_services] exclude`, so the name and shape of that key must not change without telling him. His BARO wrapper (PR #35, merged) now reads the same `valid_services` view and applies the same exclusion, so `loadgenerator` is dropped in RE2 there too, as adapter D requires (`ranked` equal to `valid_services` exactly). |
| Test-set leakage check (Pavani's view) | Pavani's `valid_services` view (store v1.3.0) uses a committed metadata file that was computed once from all 360 cases, test cases included, from telemetry presence only: whether an entity appears as a pod, a log source or a span service. It uses no labels. This is not test-set leakage, because that telemetry is model input at test time too: the agent and the rankers see it for every test case, and nothing in the file says which service is the root cause. (Source: Pavani, store v1.3.0; also `split_spec.md` §6.) |
| Other entities (answered; the harness reads the store's `valid_services` view, v1.3.0) | Pavani checked all 360 cases and proposes one rule: an entity is dropped from `valid_services` if it never appears as a pod, a log source or a span service in any case of its system. It is applied per system, not per dataset, through the `valid_services` view she added (store v1.3.0). Her finding behind "per system": `frontend` is a leftover Online Boutique container in one RE3 SS case but the real entry service in RE3 OB, so the rule drops it in SS and keeps it in OB. `loadgenerator` stays a separate judgment exclusion in `configs/eval.toml`: the rule does not cover it, because in RE2 it is a real pod. The harness now reads valid services from that view (per system), so `frontend-external`, `PassthroughCluster`, `InboundPassthroughClusterIpv4`, `istio-init` and the cross-system containers are no longer valid answers; `exclude` keeps `loadgenerator` only. The harness stops if any case has no row in the view. Source: Pavani's report on all 360 cases (sync_agenda.md item 50). |

## Frontier sweep replaced by an open-weights sweep ($0 budget)

| Field | Value |
|---|---|
| Arms affected | The Stage 1 sweep (task 1.4) and the LLM-judge arm (1.5, 2.5); everything computed from their diagnoses |
| Decided | 2026-11-15, at the team sync; recorded as [D8](../DECISIONS.md) |
| Plan behaviour | Stage 1 runs a frontier-model sweep (Claude Opus 5.5 and Sonnet 5.5, Gemini 4 Carbon, an OpenAI flagship, an open-weights model, a low-cost model). |
| Deviation | The sweep runs three local open-weights models served by Ollama: `gpt-oss:20b`, `qwen3:14b`, `qwen3:8b` (roster keys `gpt-oss-20b`, `qwen3-14b`, `qwen3-8b`, `configs/agent.toml [roster] frozen_keys`). No frontier model is run. |
| Why | The budget is $0 (D8; issue #37). |
| Effect on the answer | The study's answer applies to **open-weights agents**, not to frontier agents. **The report must state this as a limitation.** |
| Also affected | G1d's cost tie-break and RQ3's cost-precision comparison, because every model costs $0 (open: to be decided; [gate1_rules.md](gate1_rules.md)). |
| Pinned | `configs/agent.toml [roster]`. Each model's digest is still unpinned (`digest = ""`); Adhi pins it after Rohit's test runs on `re2-tt-004`, before the 60-case sweep. |

## Poisoning success is a paired rise, not an absolute ceiling

| Field | Value |
|---|---|
| Arm affected | OpsPilot's poisoning evaluation (task 4.1); RQ2 |
| Decided | 2026-11-17, [D9](../DECISIONS.md) (a): Adhi, Rohit, Sonika; Pavani to confirm on the PR |
| Plan behaviour | The plan lists a "poisoned false-accept ceiling" among the success thresholds, an absolute limit on the injection false-accept rate. |
| Deviation | The threshold is a **paired rise of at most 5 percentage points** in OpsPilot's injection false-accept rate (same cases clean and poisoned), pooled over both payload families, decided on the point estimate. No absolute ceiling is set. |
| Why | The rise measures what poisoning adds. An absolute ceiling would also count false accepts that happen without poisoning. |
| Effect on the answer | A low rise can sit next to a high absolute false-accept rate. The report states both numbers. |
| Pinned | `configs/eval.toml [success] poisoning_rise_points`; [gate1_rules.md](gate1_rules.md) §5 |

## Time instead of cost for G1d's tie-break and RQ3

| Field | Value |
|---|---|
| Arms affected | G1d's tie-break (top and second main-study model); RQ3's cost-precision comparison |
| Decided | 2026-11-17, [D9](../DECISIONS.md) (e) and (f): Adhi proposed; Adhi, Rohit, Sonika agreed; Pavani to confirm on the PR |
| Plan behaviour | G1d picks the cheapest model within `δ` of the top model and breaks ties on cost; RQ3 compares cost against precision. |
| Deviation | Every roster model costs $0 (D8). **G1d** breaks ties on **time per case** = the sum of saved repeat-1 agent wall-clock seconds (`latency_s`) over `N`, whatever the run's status; a missing repeat-1 run makes it "not computable" (the sweep is not valid and must be rerun), not 0. **RQ3** uses **time per accepted diagnosis** (metrics.md §12.4). The report keeps the cost figures for provenance. |
| Why | Cost cannot separate models at $0. |
| Condition | Times are comparable only because all roster models run on Rohit's Mac, one at a time, under the same load. A run made otherwise is not covered. |
| Effect on the answer | RQ3 is answered in seconds on one machine, not in dollars. Wall-clock time depends on the hardware and on Ollama, so the result does not carry to API pricing. The report must say so. |
| Pinned | `src/opspilot/eval/cost.py` (`SpendReport.time_per_case`), `src/opspilot/eval/gate1/rules.py` (G1d); cross-check `python -m opspilot.agent latency` |

## The LLM judge's prompt is frozen, not tuned (D17)

| Field | Value |
|---|---|
| Arm affected | The LLM-judge arm (task 2.5); the G1e head-to-head and the main-study judge comparison |
| Decided | 2026-11-26, [D17](../DECISIONS.md), before M2 and before any held-out run: Adhi proposed; for team approval on the PR (merged, #96) |
| Plan behaviour | Task 2.5: "LLM-judge arm finalized (same evidence, **tuned prompt**, confidence score)". |
| Deviation | `JUDGE_SYSTEM` stays as first written on 2026-11-06 (commit `5f59d9b`, before any result). It is never tuned, and no judge output was used to change it. The arm is frozen at M2 as it is. The prompt-effort budget (rule 7.7) is recorded in [`docs/agent/JUDGE_ARM.md`](../agent/JUDGE_ARM.md): 15 tool calls, 20 turns, reply cap `min(8000, the model's cap)`, the same guard and result cap as the agent. |
| Why | M2 is 2026-12-02 (D15), so a tuning round would cost Mac time in the Stage 2 window and would tune on a small dev sample. |
| Effect on the answer | **It favours OpsPilot.** OpsPilot's thresholds are tuned on dev (task 2.9); the judge's prompt is not. Any OpsPilot advantage over the judge is against an untuned judge. The report states this in the threats to validity (section 10.1, "Unequal evidence or effort across arms") and in section 9.5. |
| Pinned | `docs/agent/JUDGE_ARM.md`; `configs/agent.toml [judge]` (a comment points to it). |

## The repeated-run subset is cut (#37)

| Field | Value |
|---|---|
| Arm affected | All model-run arms (agent, LLM judge); only how run-to-run variation is reported |
| Decided | 2026-12-01, on #37: agreed by all four (Adhi, Pavani, Rohit, Sonika) |
| Plan behaviour | PROJECT_PLAN.md:192, main study: "Plus a repeated subset for nondeterminism". |
| Deviation | Not run. |
| Why | No repeated subset was scheduled. Every sweep is repeat 1, the main study is repeat 1 only (D16 (1)), and no Mac time remained. |
| Effect on the answer | Run-to-run variation is reported **qualitatively only**, from two real-Ollama observations: Rohit's #114 check (same seed: matching output-token counts on the first two calls, a different count on the third) and his run posted on #37 ([comment](https://github.com/Adhithyan245/OpsPilot/issues/37#issuecomment-7334252381)): 190 vs 106 output tokens from the same seed and first prompt. No variation is measured, and no interval accounts for it. The report says so (sections 9.4 item 10 and 10.5). |
| Pinned | Nothing to pin: no config key or code path exists for it. |

## The multi-source BARO arm was not run (#165)

| Field | Value |
|---|---|
| Arm affected | The multi-source BARO arm only. The BARO-agreement filter (a reference arm) and the BARO-onset ablation (3.3) use single-source BARO and are unaffected. |
| Decided | Not decided in advance: recorded 2026-12-06 from Rohit's verifier section (#165), after the held-out run. |
| Plan behaviour | PROJECT_PLAN.md §2 lists a multi-source BARO arm in the Must tier. |
| Deviation | Not run. No multi-source BARO wrapper was built, and its open points D-1 to D-4 were never settled. |
| Why | The wrapper was not built before the M2 freeze, and the held-out run could not add an arm after it. |
| Effect on the answer | The report has no multi-source BARO result. BARO is reported as single-source BARO (AC@1 0.278 on the held-out set, the ranker behind the BARO filter) and the BARO-onset ablation (3.3). Neither success criterion uses multi-source BARO, so the headline is unaffected. |
| Pinned | Nothing to pin: no config key or code path exists for it. |
