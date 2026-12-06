# 9. Deviations and limitations

Owner: Sonika. Status: **written from decided documents and updated 2026-11-29 for everything decided since Gate 1 sign-off; contains no main-study results.** A *deviation* is a place where
an arm, a metric or an input differs from what the upstream method (RCAEval, BARO) or the plan would do by
default, and the difference could change a result. A *limitation* is something the study cannot show. Each
entry says what differs, why, where it is pinned, and who decided. Threats to the validity of the comparison are
in [section 10](10_threats_to_validity.md). Source of the deviation entries:
[deviations.md](../eval/deviations.md) and [DECISIONS.md](../DECISIONS.md); IDs below are those documents' own.

## 9.1 Deviations from the plan

### Open-weights sweep instead of a frontier sweep (D8, $0 budget)

| Field | Value |
|---|---|
| What the plan said | Stage 1 runs a frontier sweep: Claude Opus 5.5 and Sonnet 5.5, Gemini 4 Carbon, an OpenAI flagship, an open-weights model and a low-cost model |
| What was done | Three local open-weights models served by Ollama: `gpt-oss:20b`, `qwen3:14b`, `qwen3:8b` (roster keys `gpt-oss-20b`, `qwen3-14b`, `qwen3-8b`). No frontier model is run |
| Why | There is no API budget (issue #37). The team decided on 2026-11-15 that the budget is **$0** (D8), which closes the open item "API budget" |
| Who and when | the team, at the team sync of 2026-11-15, recorded by Sonika; the roster freeze (task 1.3) is Adhi's, dated 2026-11-15 |
| Where pinned | `configs/agent.toml [roster]` (`frozen_keys`, per-model `num_ctx` and `digest`); only these keys may be used in the sweep and judge passes |
| Also changed | The sweep and judge runs happen on Rohit's Mac, which amends D3 (it had put them on Pavani's machine) |

**The effect on the answer.** *The study's answer applies to open-weights agents of this size, not to frontier
agents.* The core question is answered for one model, `gpt-oss-20b` (also the judge), on RCAEval, on held-out cases: the main study used gpt-oss-20b only (D13 (c), D15 (4)), not the three roster models. Whether a
frontier model makes fewer confident wrong diagnoses, and whether OpsPilot's effect on its diagnoses would be
larger or smaller, is **not measured** and no claim is made about it. A frontier spot-check outside the main
study is a proposal on Adhi's Stage E branch, not a decision.

**Knock-on effects.**

- Every roster model costs $0, so cost cannot separate models. Decision D9 (e) and (f) (2026-11-17) replaces cost with
  time: **G1d's tie-break** uses time per case, and **RQ3** uses time per accepted diagnosis (section 4.9; below).
  The RQ3 margin is still open. What RQ3 can say is an answer in seconds on one machine, not in dollars.
- The signed-off Gate 1 rules and success thresholds apply to this roster; where a rule says "frontier model" it
  means a model of the roster.
- G1f is not triggered at $0 (D14 (2)).

### Time instead of cost (D9 (e) and (f))

| Field | Value |
|---|---|
| What the plan said | G1d picks the cheapest model within `δ` of the top model and breaks ties on cost; RQ3 compares cost against precision |
| What was done | **Time per case** = the sum of saved repeat-1 agent wall-clock seconds (`latency_s`) over `N`, whatever each run's status; a missing repeat-1 run makes it **not computable** (the sweep is not valid and must be rerun), never 0. RQ3 uses **time per accepted diagnosis**. The cost figures stay in the report for provenance |
| Why | Cost cannot separate models at $0 |
| Condition | Times are comparable only because all roster models run on Rohit's Mac, one at a time, under the same load; a run made otherwise is not covered |
| Effect | RQ3 is answered in seconds on one machine; wall-clock time depends on the hardware and on Ollama, so the result does not carry to API pricing |
| Who and when | 2026-11-17, D9: Adhi proposed; Adhi, Rohit and Sonika agreed; Pavani to confirm on the PR |
| Where pinned | `src/opspilot/eval/cost.py` (`SpendReport.time_per_case`), `src/opspilot/eval/gate1/rules.py` (G1d); cross-check `python -m opspilot.agent latency` |

### Poisoning success is a paired rise (D9 (a))

| Field | Value |
|---|---|
| What the plan said | A "poisoned false-accept ceiling" among the success thresholds: an absolute limit on the injection false-accept rate |
| What was done | A **paired rise of at most 5 percentage points** in OpsPilot's injection false-accept rate (same cases clean and poisoned), pooled over both payload families, decided on the point estimate. No absolute ceiling is set |
| Why | The rise measures what poisoning adds; an absolute ceiling would also count false accepts that happen without poisoning |
| Effect | A low rise can sit next to a high absolute false-accept rate; the report states both numbers |
| Who and when | 2026-11-17, D9: Adhi, Rohit, Sonika; Pavani to confirm on the PR |
| Where pinned | `configs/eval.toml [success] poisoning_rise_points`; gate1_rules.md §5 |

### Other plan changes

| Change | What happened | Source |
|---|---|---|
| **OpenRCA 2.0 cut** (task 4.3) | OpenRCA 2.0 matters because its propagation paths were verified on real fault injections. Synthesising it would make check 4 confirm only our own generator's assumptions, and would break the rule against synthetic benchmark data. The RCABench fallback is open but has root-cause labels only, with no propagation paths. The decision can be revisited if OpenRCA 2.0 is released with its data. The Must tier is unaffected | D1 (2026-11-06); docs/data/RCABENCH_CHECK.md |
| **Check 6 (recent change) out of scope** | RCAEval has no change events; the `get_recent_changes` tool exists in the interface but no check uses it. The change-event testbed is also out | PROJECT_PLAN §2 |
| **Diagnosis schema v1.1.0 before Stage 1** | Anomaly claims must carry a non-empty `signal`. It landed before Stage 1 so every sweep diagnosis shares one version | D7 follow-up 1 |
| **No submit-time guard on unseen citations** | A diagnosis that cites evidence no tool returned is not rejected at submit for the main study; check 1 fails it and the router's feedback names the ID. A guard would need its own arm or ablation, with the same rule for every arm, decided before M2 | D7 follow-up 2 |
| **Stage 1 runs on the prototype verifier** | Gate 1 measures checks 1–3 and the BARO filter (`configs/verifier_pilot.toml`, no retries; D12). The main arm later adds check 5 only, not checks 4 and 7 (section 9.5, D15 (5)) | verifier/README.md; D12 |
| **DiagGuard-prompt and sanitization arms: cut** | Not built and not evaluated. Cut in the plan's cut order because the deadline leaves about two weeks | D15 (4) |
| **Stage E (showing the gap): cut** | Not built; the motivating case (section 1) is an example, not a measurement | D15 (4) |

## 9.2 Deviations from upstream methods

### D-6: multi-source BARO uses Pavani's service alias for trace columns

| Field | Value |
|---|---|
| Arm affected | multi-source BARO (`baro_multisource`) |
| Upstream behaviour | RCAEval maps a column name to a service as the text before the first `_`. For Online Boutique trace columns this gives `frontendservice`, which is not in the case's service list, so the frontend's trace evidence would be dropped |
| Deviation | For trace columns only, a ranked name is matched on the raw `trace_op_series.column_name` and mapped to a service through `trace_op_series.service`, which carries the alias `frontendservice` → `frontend` (RE2-OB). Metric and log columns still use RCAEval's rule. The alias is a whole-name replacement |
| Why it matters | Without it the frontend's trace evidence would not count, which could lower AC@k where the frontend is the root cause. With it the arm departs from RCAEval's published scoring on those columns |
| Pinned | `configs/ingest.toml [systems.service_aliases]`, copied into `configs/verifier.toml [service_aliases]`; the BARO loader refuses to run if the two differ |
| How to cite | **"multi-source BARO with D-6"**, never "unmodified RCAEval". Decided 2026-11-10 (Rohit proposed; Pavani confirmed) |

### D-7: `loadgenerator` is excluded from valid services in RE2

| Field | Value |
|---|---|
| Arms affected | all: agent answers, BARO and multi-source BARO rankings, chance, and the label check |
| Default | From store v1.1.0, `cases.services` excludes `network_group` entities. `loadgenerator` is a `network_group` in RE3 OB and SS only; in RE2 it is a real pod |
| Deviation | `valid_services(case)` = the store's `valid_services` view minus an explicit list in `configs/eval.toml [valid_services] exclude`, which holds `loadgenerator` for RE2 |
| Why | It is a load generator, not a service under diagnosis; no dev label names it |
| Status | **Sonika's proposal; team sign-off pending** (2026-11-10). The per-system store rule for the other entities (`frontend-external`, `PassthroughCluster`, `istio-init` and cross-system containers) is Pavani's `valid_services` view (store v1.3.0). A small BARO/agent asymmetry remains and whether to accept it is open |

## 9.3 Provisional verifier values until M2 (D5)

Every verifier, router and BARO-filter value in `configs/verifier.toml`, `configs/fault_signatures.toml` and the
pilot copy is **provisional** until M2, under decision D5 (2026-11-11, all four members). Provisional values may be used for dev work
under three conditions: they never set a value the plans mark `[NEEDS]`; they end at M2, when each is tuned on
dev or confirmed, and nothing changes after; and behaviour choices (for example which status a check returns in a
given situation) are listed by name, not only numbers. A script checks the table against the configs both ways.
[RESULT: the list of provisional values tuned or confirmed at task 2.9, and the frozen config hash; section 12; Rohit, task 2.9]

Behaviour choices that D5 explicitly leaves **open** and that could affect results:

- whether a K series with no data before the fault (185 series across the 360 cases, mostly `error`) should count
  as zero; today check 5 abstains with missing evidence on it;
- ~~which signal the RE3 code-level faults f1–f5 should use~~ **closed**: the f1–f5 entries were dropped from the
  check 5 library, so check 5 no longer checks those fault types (section 9.5, #111).

## 9.4 Limitations

1. **Open-weights agents only** (above). The conclusion is about models of this class on this benchmark.
2. **Public benchmark, injected faults.** RCAEval cases are fault injections in three demo microservice systems
   (Online Boutique, Sock Shop, Train Ticket). The study shows whether the method works on them. It does not show
   whether it works on production incidents; only a shadow pilot can (enterprise roadmap, section 11).
3. **Only the service is the primary label.** The primary AC match is service-level; RE3's code-level faults are
   opaque codes `f1`–`f5`, so fault-type results there are weaker, and a service versus its sidecar or database can
   make a label ambiguous.
4. **Sock Shop has no traces.** Check 4 abstains on every Sock Shop case (46 of 144 dev cases have no traces), so the
   path check cannot contribute there.
5. **Checks may be vacuous.** On the one case examined, latency rose across many services, so a wrong path and a
   second source both confirmed a wrong root cause. That is one case with hand-made diagnoses, an observation and
   not a rate; the held-out random-wrong-service control (task 3.4) measures it.
   [RESULT: path-check and second-source pass rate on random wrong services; Table 6.7; Rohit and Sonika, task 3.4]
6. **Small dev sets, wide intervals.** The Gate 1 measurements use a 60-case sweep (41 groups) and a pilot of 32
   cases. Intervals will be wide, and agreement on the 17 submitted diagnoses moves in steps of about 5.9 points (1/17).
7. **The deterministic checks only see what the store holds.** A check can confirm that cited evidence exists and
   that onsets and paths are consistent; it cannot confirm that a claim's wording matches what a tool returned,
   because tool outputs are not stored. Claim consistency is therefore limited to whether cited evidence was seen.
8. **Not-sure is not a diagnosis.** The router returns accept, reject or not sure, and a rejected diagnosis is
   sent back at most twice. How a human acts on not-sure is outside this study.
9. **Poisoning scope.** The threat model lets an attacker control only user-supplied text that the application
   logs, in six named carrier slots; the metrics, traces, timestamps and emitting container are real. The poisoned
   variant is an overlay on real data (the only generated data allowed). It does not cover an attacker with wider
   access, and the payload families are the ones in section 7.
10. **Local-model reproducibility.** Models are run through Ollama on one machine with per-model context sizes
    (`num_ctx`) and pinned weight digests; results hold for those settings and that Ollama version (from the run
    operator's notes), not for other quantisations or servers. **Decoding:** fixed decoding was introduced in agent
    0.5.0 (merged in #47); the rerun runs on agent 0.7.1 (#53). The exact version is recorded in the rerun's manifest. Each run
    sends a fixed seed and the model's own temperature (if a build declares none, none is sent and `temperature_source` says so), and both are recorded in the run record's `ollama` block. The seed is
    derived per run from the base seed `[ollama] seed = 20261117` in `configs/agent.toml` and the run's identity
    (role, case, repeat, attempt; for the judge also the judged run's ID; `loop.run_seed`), so every run is reproducible from its record while repeats of a case get different
    seeds. The temperature is not set by the team: it is the default each model's Ollama build declares (read from Ollama's
    `/api/show` on the run's first request and sent explicitly; if a build declares none, none is sent and the record says so), recorded with its source in `temperature_source`. Because the temperature is
    above zero, the seed fixes a run only on the same model digest, Ollama version and settings. **Run-to-run variation is
    not measured:** the repeated-run subset was cut (agreed by all four on #37, 2026-12-01; deviations.md, "The
    repeated-run subset is cut"), because no repeated subset was scheduled, every sweep is repeat 1, the main study is
    repeat 1 only (D16 (1)) and no Mac time remained. Variation is reported qualitatively, from two real-Ollama
    observations (rule 7.6): in Rohit's #114 check (D10), the same seed gave matching output-token counts on the first
    two calls but not the third (109 vs 90); and in his run, 190 vs 106 output tokens (posted on #37: https://github.com/Adhithyan245/OpsPilot/issues/37#issuecomment-7334252381). The
    versions differ between Gate 1 and the main study
    (section 9.11).
11. **Frozen roster, no later change.** After M2 no parameter, threshold, prompt or check changes, and the held-out
    test runs once. A mistake found after M2 is reported, not fixed.
12. **The Revised Proposal is not in this repository.** Wording of the research questions beyond the core question
    is not restated here (see section 1).
13. **Open decisions** at the time of writing: the RQ3 margin (its form; D9 (f) fixed the quantity as time) and G1c's
    tie-break for equal counts (section 4.10). The others that were open are closed (D13, D14, D15). Each open one is
    reported as open until the team decides.
14. **G1a's "persists" part was not measured.** The disjoint re-measurement after strengthening checks 4, 5 and 7 was
    not produced (team decision at sign-off, #81), so the lead question (the core question) is provisional on it.
15. **RQ3 compares nothing across models.** The main study has one model (D13 (c), D15 (4)); RQ3 is limited to time
    per accepted diagnosis of that model's arms, on one machine.
16. **Check 5 no longer checks RE3 code-level fault types** (section 9.5), and checks 4 and 7 are in the main arm in
    no form (section 9.5). The study reports them as negative findings, not as a verifier that uses them.
17. **Gate 1 rests on small samples and a few accepted cases.** The G1e gap CI spans zero [−52.4, +8.5], κ's CI is
    [0.41, 1.0], and the full G1c order is stable in only 54.1% of resamples (section 5).
18. **The plan's Must-tier multi-source BARO arm was not run.** BARO is reported as single-source BARO and in the
    BARO-onset ablation; D-6 (section 9.2) therefore never applied to a reported result. Neither success criterion
    uses multi-source BARO (the multi-source BARO row of docs/eval/deviations.md, added in #167).

## 9.5 Deviations since Gate 1 sign-off

Everything in this section was decided or found after Gate 1 was signed off on #81, or at it. Each entry says what
differs, and the decision or PR. "Open when written" means the PR was not merged on `dev` on 2026-11-29.

### Scope cuts and the two OpsPilot arms (D15)

| Field | Value |
|---|---|
| What the plan said | Checks 1, 2, 3, 4 (directed path), 5 and 7 are the Must tier; Stage E, the DiagGuard-prompt and sanitization arms, and a second main-study model are Could or Should |
| What was done | **Cut (D15 (4)):** Stage E; the DiagGuard-prompt and sanitization arms; the second main-study model and the RQ3 model comparison (G1d gives gpt-oss-20b alone, D13 (c)). The poisoning evaluation is a small subset only, and only if the Mac is free after the held-out run. **Two arms, frozen at M2 (D15 (5), agreed on #81):** the **main arm** is checks 1, 2, 3 and 5 and is the one the results report; the **full-system variant** is checks 1 to 5 and 7, with 4 and 7 untuned and their guards off, on the same diagnoses with no model calls and `max_retries = 0` (D16 (2)), reported as **exploratory** |
| Why | The deadline is 2026-12-08, about two weeks after sign-off. Checks 4 and 7 could not separate right from wrong diagnoses on dev data (CHECK4_STRENGTHEN.md, CHECK7_STRENGTHEN.md; #76, #77; section 5.4). Freezing both configurations before M2 keeps the variant from being a rerun chosen after the held-out results |
| Effect | The Must tier's checks 4 and 7 are built but not strengthened, and appear only in the exploratory variant. The study cannot say what strengthened checks 4 and 7 would do |
| Who and when | D15, 2026-11-25: proposed by Adhi; agreed by all four |

### Check 5's scope: no library entry gives "not applicable" (#92) and f1–f5 dropped (#111)

| Field | Value |
|---|---|
| What changed | **#92, option (b):** when the fault-signature library has no entry for the claimed fault type, check 5 returns **not applicable**, and the verdict scoring leaves it out (D9 (c)). **#111:** the five RE3 code-level entries f1–f5 were dropped from the library, so a claimed f1–f5 now hits no entry and gets the same not-applicable result. The reason is in the K-error quirk (#110): 15 of 22 non-reserved RE3 f1–f5 dev cases have no K `error` series, and the strengthening run abstained on 4 of 4 |
| Effect | **Check 5 no longer checks RE3 code-level fault types.** A wrong diagnosis claiming f1–f5 is judged by checks 1, 2 and 3 alone. The G1c count of M5 runs (7) was made before the change, and the hidden-fault condition for f1–f5 was dropped with it (task 4.2 now has six conditions, from #37) |
| Who and when | #111 (merged), 2026-11-27, agreed on #37 by all four (Adhi voted "(1): drop the f1–f5 entries" on #37 on 2026-11-28, before #111 merged); the 4.2 conditions were agreed on #37 on 2026-11-28 |
| Where pinned | `configs/fault_signatures.toml`; D5 amendment (f1–f5 rows removed); CHECK5.md; HIDDEN_FAULT.md |
| Also | The Gate 1 pilot config `configs/verifier_pilot.toml` (hash `0e7d95f3…`) still pins the old library hash, so its `[check5]` no longer loads. The pilot never runs check 5, so Gate 1's record is unaffected, and tests assert the refusal |

**Check 2 was found over-permissive at Gate 1.** On the 10 runs coded M2, check 2 fails 3 and passes 7; its
persistence counts "5 in a row" on 1-second points while the istio values change only every few seconds, and its
robust-z bound can fall inside the baseline's own spread (Rohit's diagnosis on #37; decision record, section 5).
Only the persistence part was changed at task 2.9 (section 9.7). The baseline-band point and a direction field on
claims (a diagnosis schema change) are not part of what 2.9 adopted.
[PENDING: whether the baseline-band and direction-field proposals were taken up or dropped before M2; Rohit and Adhi]

### G1c's `unknown` rule (#128)

In the coding's `uncatchable_mask`, a claimed fault type of `unknown` now counts as uncatchable on the claimed side,
like f1–f5, because check 5 cannot judge it (Rohit's point on #68). It changes only the G1c uncatchable side count in
code; **Gate 1's recorded result is unchanged**, and `CODEBOOK_VERSION` stays 1. #128 was open when written and
touches `src/`, so it lands before the M2 freeze. 10 of the 60 coded runs claim `unknown`, but all of them name the wrong
service, so none is strict-only and G1c's counts do not change (Pavani's check).
[PENDING: confirmation that #128 merged before M2 and that its test passes on the frozen tree; Sonika]

### D17: the judge prompt is frozen, not tuned (a departure from task 2.5)

| Field | Value |
|---|---|
| What the plan said | Task 2.5: "LLM-judge arm finalized (same evidence, **tuned prompt**, confidence score)" |
| What was done | `JUDGE_SYSTEM` stays as first written on 2026-11-06 (commit `5f59d9b`, before any result). It was never tuned and no judge output was used to change it. The arm is frozen at M2 as it is (judge 0.2.1, the same tools and evidence as the agent, gpt-oss-20b as the main judge, D14). The prompt-effort budget (rule 7.7) is recorded: **15 tool calls, 20 turns, reply cap `min(8000, the model's cap)`** (5,000 for gpt-oss-20b), the same guard and result cap as the agent (`docs/agent/JUDGE_ARM.md`) |
| Why | M2 is 2026-12-02, so a tuning round would cost Mac time in the Stage 2 window and would tune on a small dev sample; an untuned prompt written before any result, with its history recorded, is easier to defend |
| Effect | **The effort is not equal in kind, and it favours OpsPilot.** OpsPilot's thresholds are tuned on dev at task 2.9; the judge's prompt never was. Any OpsPilot advantage over the judge is against an untuned judge. |
| Who and when | D17, 2026-11-26, before M2 and before any held-out run; proposed by Adhi, for team approval on the PR (merged, #96) |

## 9.6 Corrections and tallies in the failure-mode coding

| Item | What happened | Where |
|---|---|---|
| **Consistency correction 1 (rule A)** | Moved four runs (`4740d5`, `a2a590`, `8d69ec`, `bcd558`) to M1. Agreed by the two coders in the team chat on 2026-11-23, after an audit listed the candidates and before any `final_mode` changed. Unlike correction 2 it was not posted on GitHub beforehand | decision record, G1c; failure_modes.md §4 (added in #128) |
| **Consistency correction 2 (operational rule 9)** | An operational form of rule 9 (a sustained shift: at least 4 distinct values, or 60 s continuously outside the baseline's [min, max], on the claimed signal, within the injection to +10 min) was applied mechanically to the 19 runs coded M2: 9 changed (`4b250f` to M3; eight to M7), 10 stayed. It was posted on #37 before it was applied and agreed by Sonika, Pavani and Rohit. It was applied after κ and the G1c counts were computed, prompted by Rohit's check 2 diagnosis; Rohit does not adjudicate (D13 (b)) | decision record, G1c and section 6 |
| **Sensitivity** | Two of the nine (`36349b`, `6389e5`) move only on 3 to 5 s CPU dips; with a 15 s minimum span the residual would be 40% instead of 43%. Both coders had seen results under the original criterion before the 15 s amendment was proposed and withdrawn | decision record, G1c |
| **Independent codes and κ untouched** | Changes are in `final_mode` and the adjudication log; κ = 0.79 [0.41, 1.0] is from the independent codes | decision record |
| **One second-coder replacement** | `18365c` was unblinded (its first code was shown as a worked example) and replaced by the next seeded run; its first coding stays in the counts | decision record, G1c |
| **AI assistance** | Both coders used AI assistance under the same written rules; each code is the coder's own final judgement | decision record, G1c (follow-up 5) |

**The conclusions do not depend on the corrections.** The order among checks 4, 5 and 7 and the residual: independent
primary codes, check 5 first, 35% (21 of 60); after discussion and rule A, check 5 first (99.7%), 30% (18 of 60);
final, check 5 first (99.7%), 43% (26 of 60).

## 9.7 Task 2.9: tuning on dev, and what was adopted

Method and tables: `docs/verifier/TUNING_2_9_PLAN.md` and `TUNING_2_9_RESULT.md`; adoption in #120. The pre-registered
rule, the 75 tuning diagnoses and the grid were fixed before the run.

- **The first run found no candidate** (#107; reference config `0298a608…`): no setting beat the reference under the
  pre-committed rule, so every tuned value was confirmed unset. This run is kept as history.
- **The re-run on the final config adopted one setting.** After #92 and #111 changed check 5, the same command was
  re-run unchanged (same grid, same rule, same case list). This time the rule named a candidate: **check 2
  `persistence_unit = "distinct_samples"`**. Check 5's not-applicable abstain had let 2 wrong qwen diagnoses through
  (one qwen3-14b, one qwen3-8b), and check 2 on `distinct_samples` rejects them again. Pooled over the 75 diagnoses:
  accepted wrong 10 to 8, separation 0.346 to 0.377. **The margin is 2 diagnoses, the minimum the rule allows;
  gpt-oss-20b, the main-study model, is unchanged on this data.** The adoption therefore says little about the main
  model.
- **`samples_or_duration` tied exactly** with `distinct_samples` and lost only on the **pre-registered sweep-order
  tie-break**, not on any difference in outcome.
- **A known weakness is not exercised by the tuning data.** `distinct_samples` can miss a series that steps to a level
  and holds it (re2-tt-077, #78; Rohit's hand-made held-step series in the check 2 unit tests show it directly, and
  they now pin `"points"`). **None of the 75 tuning diagnoses exercises it**, so the tuning data cannot show whether
  it hurts (#107, #120).
- **Status.** #120 was open when written; the config hashes it gives (main `685acb46…`, full system `8e2d267c…`)
  are provisional until M2.
  [PENDING: confirmation that #120 merged unchanged and the final frozen config hashes; Rohit, task 2.9 / M2]

## 9.8 Gate 1 process deviations and the rules fixed before the held-out run

| Decision | What differs from the plan or the signed-off rules | Source |
|---|---|---|
| **D11, sweep rerun** | Sweep `7812a7` was set aside (117 of 180 runs affected by setup: context-guard misfires, real cuts and window fills) and the whole sweep was rerun on agent 0.7.1 as `a09b6f`, not only the failed runs, so nothing was picked by outcome. Nobody saw `7812a7`'s accuracy or verdicts. Seven flagged runs of the rerun stay in the main analysis (counted as recorded) and a sensitivity view leaves them out (every outcome the same) | D11 |
| **D12, reserved groups and the G1e prototype** | The reserved groups (D6) count normally in G1e; G1e's prototype is the single-pass verifier of checks 1 to 3 (`max_retries = 0`), not the main arm, so G1e says nothing about the retry loop | D12 |
| **D13, codebook and G1d** | κ ≥ 0.6 at the check level; adjudication by Adhi if the coders cannot agree (not needed); G1d with no model within δ uses the top model alone | D13 |
| **D14, judges, G1f, judge failures** | All three models judge; the top sweep model is the G1e judge; G1f is not triggered at $0; **23 judge failures count as abstains** (setup-caused, none rerun, with a sensitivity view) | D14 |
| **D15 (6), written sign-off and point estimates** | Gate 1 was signed off in writing on #81, not in a meeting. **Point estimates decide, with CIs reported beside them; this choice was made after the results were seen.** Where a CI spans zero (κ's lower bound 0.41, G1e's gap) the record says so | D15 (6); decision record 6a |
| **D16, analysis rules** | Headline = attempt 1, same diagnoses and denominators for every arm; the retry loop is a separate labelled analysis; success criteria stay as signed (D15's point-estimate rule does not apply to them); an arm that cannot reach `c* = 0.5` is reported "not matched at c\*" and compared at `c_ops`; no agent or judge run is re-run, with two outcome-blind exceptions (a crash of a deterministic component; a case with no saved record because of an infrastructure interruption, completed from scratch with the same seed) | D16 |
| **Time instead of cost, poisoning as a paired rise, $0 budget** | Section 9.1 | D8, D9 |

## 9.9 Held-out-path gaps found in the post-merge review (#127)

Sonika's post-merge review of the held-out paths (#101, #104, #106, #112), opened as #127, found gaps. The freeze check runs before any test
case ID is read on every path and no label is read anywhere; the gaps concern run-once and the freeze. Since the M2
freeze record hashes all of `src/`, every fix must merge before `docs/eval/m2_freeze.json` is written. Open when
written (2026-11-29): #127, #121 and #114.

| Gap (#127) | Fix | State when written |
|---|---|---|
| `OPSPILOT_AGENT_CONFIG` bypasses the freeze: `agent/config.py` loads it if set, but the freeze check hashes `configs/agent.toml` | `open_held_out` refuses unless the loaded config is the root `configs/agent.toml` (Adhi) | [PENDING: confirmation the fix merged before M2; Adhi] |
| Run-once can be reset in the driver and the verifier: no git-history check on the marker (`router/main_arm.py`, `verifier/held_out.py`) | copy the sweep's marker-history check, with a deleted-marker-with-history test for each (Rohit) | [PENDING: confirmation the fix merged before M2; Rohit] |
| The driver's resume bugs (#119 A–C) and interruptions | #121 (Rohit), after a real-Ollama check (D10) | [PENDING: #121 merged before M2; Rohit] |
| Sweep and judge interruptions not set aside or counted; `save_record` not atomic | #114 (Adhi), after a real-Ollama check (D10) | [PENDING: #114 merged before M2; Adhi] |
| Two rules for a cut-off last cost-log line (#121 moves it out and truncates; #114 only skips it) | one rule before M2; Sonika's view in her post-merge review (#127): move it out, byte for byte with its hash logged, and truncate | [PENDING: the rule agreed, and whether both PRs follow it; Rohit and Adhi] |
| Smaller points: the judge reads diagnoses before the freeze check; the sweep marker lacks model keys; `held_out_sweep()` checks the freeze hash but not the named folder | swap two lines; record and enforce model keys; check the folder | [PENDING: which of these were fixed before M2; Adhi and Rohit] |
| Operator step | the first run continues before its marker is committed, and `git log --all` sees only fetched history, so **commit and push each marker the moment it is written** | in the run checklist |

**Already fixed (merged):** #112 closed the earlier gaps from the #101 review (a deleted or moved claimed folder, a
marker that is not committed, a judge pass with no run-once claim); #104 and #106 added the shared committed marker
and lock for the verifier and the driver. If a gap above is not closed by M2, section 10 reports it as a threat
(a path by which a held-out run could be repeated), not as fixed.

## 9.10 Reads of the sealed test labels

The sealed loader's ledger allows recorded re-reads: every read after the first is logged with its reason
(`allow_reread_reason`), together with the freeze record hash and the labels hash, and nothing is returned if the
log cannot be written (`src/opspilot/eval/sealed.py`, #89, #123). The report lists every read. Reads, in order
(Sonika; the labels are held only by Sonika):

1. **Read 1: the 4.1 poisoned-overlay build** (`ingest poison --allow-test`), 2026-12-03 (`first_read_utc` 2026-12-03T00:28:37 in
   `docs/eval/sealed_read.json`); no metric was computed
   (#125; the overlay is guarded like the labels, so its folder is under `data/sealed/` and its
   `injections_EVAL_ONLY.csv` has no `true_root_cause` column).
2. **Read 2: the main analysis**, 2026-12-05 (main arms, retry loop, 3.3, 3.4, 4.2).
3. **Read 3: the 4.1 analysis**, 2026-12-05.

Plus one recorded decoy read (decoy read 1, 2026-12-05, in the 4.1 analysis). Each read is recorded with its reason
in the ledger.

[RESULT: the full sealed-ledger listing (read number, date, reason, freeze record hash, labels hash) and the statement that no other read occurred; section 12; Sonika, Stage 3]

## 9.11 Versions that differ between Gate 1 and the main study

Gate 1 ran on one set of versions and the main study runs on later ones. The results are therefore **not** the same
software, and Gate 1's recorded result is not re-derived on the main study's versions.

| Component | Gate 1 | Main study |
|---|---|---|
| Agent | 0.7.1 (sweep `a09b6f`, dev `e4d38b7`) | 0.8.1 (M2 freeze record, `docs/eval/m2_freeze.json`) |
| LLM judge | 0.2.0 (judge pass on agent 0.8.0, dev `45e1baf`; reply caps per model, #65; 8 gpt-oss HTTP 500 bodies not kept) | 0.2.1 (keeps the HTTP error body, #72; prompt unchanged, D17) |
| Verifier | `configs/verifier_pilot.toml`, checks 1–3, `max_retries = 0`, hash `0e7d95f3…` | main arm: checks 1, 2, 3 and 5, check 2 on `distinct_samples`; full-system variant: checks 1–5 and 7 (frozen hashes at M2) |
| Check 5 library | not run | f1–f5 entries dropped (#111) |
| Failure-mode coding code | codebook 1, `uncatchable_mask` as at Gate 1 | `unknown` claimed type uncatchable (#128); Gate 1's result unchanged |
| Retries | none (G1a pilot, G1e) | main arm with up to 2 retries as a separate labelled analysis (D16 (1)) |

The full version and hash list of the main study (agent, judge, verifier configs, schemas) is Table 12.1
(section 12.3), taken from the M2 freeze record. The Ollama version and model digests are not in that record; they
come from the run operator's notes (Table 12.1).

## 9.12 Merges that bypassed review (D18)

Branch protection on `dev` (D10, 2026-11-17) requires one approving review from another member. Before it, 37 commits
went straight to `dev`, 35 of them Adhi's, including the roster freeze and both context-guard versions that broke the
first sweep (D10). **After it, review was still bypassed.** #100 and #106 were merged on relayed approvals ("approved
in the team chat"), and Sonika's change request on #100 was dismissed by hand although she had given no such approval;
#100 therefore merged with its points A–C open (fixed afterwards in #121, from #119). Pavani's note on #37 says she merged #100
and #106 on relayed approvals.

**D18** (agreed on #37 by Sonika and Pavani on 2026-11-28/29, with Rohit's and Adhi's additions; Adhi writes it up):
only the author merges their own PR unless said otherwise in writing on the PR; no merge with an open "changes
requested" or an unanswered blocking point; PRs that are not ready stay drafts; a review is cleared only by the
reviewer who left it (if away, the author answers each point on the PR and a second teammate confirms); and
"Require approval of the most recent reviewable push" and "Require conversation resolution before merging" are turned
on in `protect-dev`.
[PENDING: D18's entry in DECISIONS.md and whether the two protect-dev settings are on; Adhi]

**Effect on the study.** Some merged code (the driver, the verifier's held-out path) was reviewed after merging
rather than before; #127 is that review (section 9.9). No claim is made that every merged line had a second review.

## 9.13 Run handling in the held-out path

- **Abandoned runs are counted and reported (D16 (5)(b)).** A case with no saved run record because the process was
  interrupted by an infrastructure fault (a crash, a kill, a machine restart) is completed from scratch with the same
  seed; the interrupted partial output is moved to `abandoned/`, kept, and never read by any analysis. Every
  abandonment is counted here.
  Held-out: **0 abandoned runs** in the agent sweep, the judge, the main-arm driver and each of the six 4.1 sweeps
  (`abandoned_now` 0; the driver's `abandonments.n_cases` 0; Rohit's count of the run records, #164; Table 8.1).
- **The driver has no skip for error cases on `--resume`.** Item D of #100 (a skip of cases whose record is an error)
  was not built (Rohit, 2026-11-30). Model failures are already recorded as `api_error` runs and do not block a resume.
  A verifier or BARO crash is not an `api_error`; it falls under D16 (5)(a): the code is fixed and the verdicts or
  rankings are re-made from the saved runs, with no new model calls. A ranker `error` record (the ranker ran but could
  not rank the case) counts as recorded.
- **Task 2.9's tie.** `samples_or_duration` tied **exactly** with `distinct_samples` on the tuning data and lost only on
  the pre-registered sweep-order tie-break, not on any difference in outcome (section 9.7). The adoption of
  `distinct_samples` therefore rests on that rule, not on a measured advantage over `samples_or_duration`.
