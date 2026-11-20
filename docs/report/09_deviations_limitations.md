# 9. Deviations and limitations

Owner: Sonika. Status: **written from decided documents; contains no results.** A *deviation* is a place where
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
agents.* The core question is answered for the three roster models, on RCAEval, on held-out cases. Whether a
frontier model makes fewer confident wrong diagnoses, and whether OpsPilot's effect on its diagnoses would be
larger or smaller, is **not measured** and no claim is made about it. A frontier spot-check outside the main
study is a proposal on Adhi's Stage E branch, not a decision.

**Knock-on effects.**

- Every roster model costs $0, so cost cannot separate models. Decision D9 (e) and (f) (2026-11-17) replaces cost with
  time: **G1d's tie-break** uses time per case, and **RQ3** uses time per accepted diagnosis (section 4.9; below).
  The RQ3 margin is still open. What RQ3 can say is an answer in seconds on one machine, not in dollars.
- The signed-off Gate 1 rules and success thresholds apply to this roster; where a rule says "frontier model" it
  means a model of the roster.
- G1f's budget is now 0, but its planned runs and repeats are still open.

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
| **Stage 1 runs on the prototype verifier** | Gate 1 measures checks 1–3 and the BARO filter. Checks 4, 5 and 7 are built early as prototypes and join the `opspilot` arm after Gate 1, in the order rule G1c sets | verifier/README.md |
| **DiagGuard-prompt and sanitization arms** | Their definitions are in the Revised Proposal, which is not in this repository. [RESULT: whether these arms were built, and their outcome; section 7; Adhi, task 2.6 / 4.1] | agent/README.md |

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
- which signal the RE3 code-level faults f1–f5 should use. Their library entries key on the K `error` metric as
  hypotheses, but RCAEval says these root causes are found from stack traces in logs; f1–f5 also share one signature,
  so check 5 cannot tell them apart.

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
   cases. Intervals will be wide, and agreement on 30 cases moves in steps of about 3.3 points.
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
    0.7.0 (#47), and the rerun runs on agent 0.7.1 (#53); the exact version is recorded in the rerun's manifest. Each run
    sends a fixed seed and the model's own temperature, and both are recorded in the run record's `ollama` block. The seed is
    derived per run from the base seed `[ollama] seed = 20261117` in `configs/agent.toml` and the run's identity
    (role, case, repeat, attempt), so every run is reproducible from its record while repeats of a case get different
    seeds. The temperature is not set by the team: it is each model's own published default (read from Ollama's
    `/api/show` at the start of the run), recorded with its source in `temperature_source`. Because the temperature is
    above zero, the seed fixes a run only on the same model digest, Ollama version and settings; run-to-run variation
    is still measured on the repeated subset (rule 7.6).
11. **Frozen roster, no later change.** After M2 no parameter, threshold, prompt or check changes, and the held-out
    test runs once. A mistake found after M2 is reported, not fixed.
12. **The Revised Proposal is not in this repository.** Wording of the research questions beyond the core question,
    and the definitions of the DiagGuard and sanitization arms, are not restated here (see section 1).
13. **Open decisions** at the time of writing: the RQ3 margin (its form; D9 (f) fixed the quantity as time), G1f's planned runs, G1c's taxonomy and the
    choice between point estimates and interval bounds (section 4.10). Each is reported as open until the team decides.
