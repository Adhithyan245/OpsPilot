# Check definitions: DRAFT for team confirmation

> **DRAFT. Nothing on this page is decided.** It exists because the plans name checks 1, 2, 3, 5
> and 7 but don't define them. Under decision V1 (amended, [HANDOFF_verifier.md](HANDOFF_verifier.md)):
> where the plans define something, the plans win; where they are silent, the proposal's wording is
> used here as a **draft only**. The team confirms or changes every row before any check code is
> written. No check code exists yet.

**Owner:** Rohit. **Written:** 2026-11-08.
**Sources:** **Prop** = `docs/OpsPilot_Proposal.pdf` §4 "Method" (quoted verbatim) and the Figure 1
labels. **PP** = docs/PROJECT_PLAN.md. **TP** = docs/TEAM_PLAN.md. Field and table names come from
[verifier_interfaces.md](verifier_interfaces.md) §1–3. Question numbers (Q1–Q11) refer to
verifier_interfaces.md §6A.

## Shared conventions (DRAFT)

**Three outcomes per check.** Each check returns one of:

| Outcome | Meaning (DRAFT) | Basis |
|---|---|---|
| `pass` | The evidence supports the claim | Prop: "all applicable checks passing gives Accept" |
| `fail` | The evidence **contradicts** the claim | Prop: "Any contradiction gives Reject" |
| `abstain` | The check can't run or can't decide: the evidence is missing, or the check doesn't apply to this case | Prop: "missing evidence gives Not sure" |

The router mapping is the proposal's, in DRAFT: any `fail` gives Reject; all applicable checks
`pass` gives Accept; otherwise Not sure. The plan says only "Router (Accept / Reject / Not sure);
retry loop capped at 2" (PP §3 task 2.3). Q8 and Q9 stay open.

**Untrusted fields.** Prop: "Untrusted fields never count as the sole proof of a claim." No check may
`pass` on untrusted fields alone: log `message`, `template`, `template_id`, `req_path`, `error`, and
`level` unless `level_source='structured'` (store trust tags). They may still be shown as context.

**Thresholds.** Every threshold below is `[NEEDS]`. They are set by tuning on dev only (PP §3 task
2.9), stored in `configs/verifier.toml` with their source (Q11), and frozen at M2. This draft
proposes no numbers.

**Every abstain says why.** Each `abstain` names the missing evidence, so it fills the verdict
record's "missing evidence" field (TP §3).

---

## Check 1: evidence exists

| | |
|---|---|
| **Proposal** | "(1) every cited value appears in the retrieved evidence". Figure 1 label: "Evidence exists". |
| **Plan adds or overrides** | Nothing beyond the name. Check 1 is part of the "Checks 1–3 prototype" (PP §3 task 1.6), prototyped in week 1 on Adhi's sample diagnosis (TP §2). The related **metric** "Claim consistency between the final report and the tool-call log" (PP §6) is Sonika's, not this check. |
| **Diagnosis fields** | `claims[].evidence_ids`, `claims[].service`, `claims[].signal`, `claims[].onset_ts`, `case_id`. From the run record: `tool_calls[].evidence_ids` and `cited_but_unseen_evidence_ids`. |
| **Store tables** | Any table, resolved through `EvidenceTools.get_evidence()`, by KIND: A, M, K, L, S, E, H, B, C. |
| **pass** (DRAFT) | Every cited ID resolves to a stored record, **and** was returned by one of the agent's tool calls, **and** each claim's structured fields agree with the cited records: `service` is the record's `entity`/`service` (or an endpoint of an `E` edge), `signal` is the record's `metric`, and `onset_ts` falls within the cited records' time range. |
| **fail** (DRAFT) | Any cited ID doesn't exist (fabricated citation); or a claim's `service`/`signal` contradicts the record it cites. |
| **abstain** (DRAFT) | Every ID resolves and matches, but some were never returned to the agent (`cited_but_unseen_evidence_ids` is non-empty). These are real records the agent didn't see, so it's not a contradiction, but it isn't supported by the agent's investigation either. **Team to decide** whether this should be `fail`. |
| **Open** | Q1. The proposal says "cited **value**", but diagnosis schema v1 has no structured value field: numbers appear only in the free-text `statement` (I5). Comparing numbers would mean parsing free text, or a schema v2 from Adhi. This draft checks IDs and structured fields only. |
| **Fixture** | `re2-tt-004.nonexistent_evidence.json` cites `re2-tt-004/M/9999999`, which doesn't exist, so it would `fail` under this draft. |

## Check 2: anomalous versus baseline

| | |
|---|---|
| **Proposal** | "(2) the anomaly stands out against the same service's own baseline, with onset taken from BARO's Bayesian change-point detection". Figure 1: "Anomalous vs baseline". |
| **Plan adds or overrides** | Part of the "Checks 1–3 prototype" (PP §3 task 1.6). Stage 3 has a "BARO-onset ablation for check 2" (PP §3 task 3.3), and the risk register lists "decoupled check 2" as a mitigation for "OpsPilot only reproduces BARO" (PP §7). **Possible conflict:** the proposal takes onset *from BARO*, while the plan's ablation and "decoupled" suggest the main check 2 should **not** depend on BARO, with BARO onset as the ablation variant. The plan doesn't say which. **Team to decide** (Q2). |
| **Diagnosis fields** | `root_cause.service`; `claims[type=anomaly]`: `service`, `signal`, `onset_ts`, `evidence_ids`. |
| **Store tables** | `metrics` (M), `baselines` (B; window `[data_start, alert_ts − 30 s]`), `simple_metrics` (K, if BARO is used), and span/log baselines (`span_latency_us`, `span_error_rate`, `log_rate`, `log_error_rate`) for non-metric signals. `cases` for the window bounds. |
| **pass** (DRAFT) | The root-cause service's claimed signal, after the onset, deviates from that service's own baseline by more than a threshold `[NEEDS]`, with the deviation measure also `[NEEDS]` (e.g. against p95 or a MAD-based score; the store provides mean, std, median, MAD, p05, p95). |
| **fail** (DRAFT) | Data and baseline exist for the claimed signal, and the signal does not exceed the threshold after onset. |
| **abstain** (DRAFT) | No anomaly claim about the root-cause service; the claimed signal or its baseline isn't in the store; or the onset can't be determined. |
| **Open** | Q2: onset source (agent's `onset_ts`, BARO, or the verifier's own detector) and what "decoupled" means. No BARO code exists in the repo (I11). **Provisional answer (Rohit, 2026-11-11, decision V6):** the verifier's own detector on Pavani's baselines (`[onset]`), independent of BARO, over the signals of the root cause's anomaly claims. BARO onset stays the task 3.3 ablation. Built: [CHECKS_2_3.md](CHECKS_2_3.md). |
| **Fixtures** | `correct`: fs write bytes ≈1.04e7 at 04:48:06 against a baseline p95 of ≈2.24e5, likely `pass`. `wrong_service`: CPU mean after the alert is ≈0.15 std above its baseline mean, peak just above p95, likely `fail` for most thresholds. That depends on the threshold chosen at task 2.9. |

## Check 3: cause precedes symptom

| | |
|---|---|
| **Proposal** | "(3) the cause starts before the symptom, within a clock-skew margin". Figure 1: "Cause precedes symptom". |
| **Plan adds or overrides** | Nothing beyond the name. Part of the "Checks 1–3 prototype" (PP §3 task 1.6), prototyped in week 1 (TP §2). |
| **Diagnosis fields** | Root-cause onset: `claims[type=anomaly, service=root_cause.service].onset_ts`, or the onset check 2 finds. |
| **Store tables** | `cases`/`alerts` (`symptom_service`, `alert_ts`); `metrics`, `baselines` and span tables for the symptom service's own onset. |
| **pass** (DRAFT) | Root-cause onset ≤ symptom onset + clock-skew margin `[NEEDS]`. |
| **fail** (DRAFT) | Root-cause onset is later than symptom onset by more than the margin. |
| **abstain** (DRAFT) | Either onset can't be determined: no root-cause onset, or the symptom service shows no detectable onset. |
| **Open** | Q3, plus **what the "symptom onset" is.** `alert_ts` is the RCAEval **injection time** (I6), so the fault starts at `alert_ts` and its anomaly appears at or after it. Using `alert_ts` as the symptom time would make almost every correct diagnosis `fail`. This draft measures the symptom onset on the symptom service's own signals instead. **Team to confirm.** Also: if the root cause *is* the symptom service, check 3 should probably `abstain` (not applicable). **Provisional answer (Rohit, 2026-11-11, V6):** symptom onset = the symptom service's own detected onset over its latency and error metrics (`[check3].symptom_signals`); 15 s margin; abstain (not applicable) when root cause = symptom. Built: [CHECKS_2_3.md](CHECKS_2_3.md). Observed on `re2-tt-004`: the correct fixture **fails** (symptom run already under way at window start; see that page). |

## Check 4: propagation path (directed)

| | |
|---|---|
| **Proposal** | "(4) a path connects cause and symptom through service calls or a shared host". Figure 1: "Propagation path". |
| **Plan adds or overrides** | **The plan defines this one and overrides the proposal:** "directed, every-hop-anomalous path, using caller/callee direction from spans" (PP §3 task 2.1). This draft reads that as excluding shared-host links, which the proposal allowed (Q4c). The plan also adds a **random-service control**: "path-check pass rate on random wrong services" (PP §3 task 3.4; PP §7 risk "Path check vacuous", trigger "Random wrong services pass > `[NEEDS]`"). |
| **Diagnosis fields** | `root_cause.service`; `claims[type=propagation_path]`: `path` (ordered **root cause → symptom**) and `evidence_ids` (KIND `E`). |
| **Store tables** | `call_graph` (E): `edge_type` in (`call`, `entry_call`), `src` = caller, `dst` = callee. `cases.has_traces`, `cases.symptom_service`. Per-hop anomaly: the same data as check 2 (`metrics`, `baselines`, span baselines). |
| **pass** (DRAFT) | The path starts at `root_cause.service` and ends at `symptom_service`. For each consecutive pair (a, b) in the path, a call edge exists with `src = b`, `dst = a` (b calls a). Calls run symptom → cause, so the path runs against call direction (I1). **And** every service on the path is anomalous by check 2's test (threshold `[NEEDS]`). |
| **fail** (DRAFT) | The case has traces, and some consecutive pair has no call edge in that direction; or a hop has data and is not anomalous; or the path's endpoints are not root cause and symptom. |
| **abstain** (DRAFT) | No traces (`has_traces = false`: all Sock Shop cases, 46 of 144 dev cases); no `propagation_path` claim; or no data to judge a hop's anomaly. |
| **Open** | Q4: (a) the per-hop anomaly test; (b) whether `entry_call` counts (Train Ticket's untraced gateway); (c) shared-host exclusion; (d) Sock Shop handling. Also: should the verifier only judge the agent's path, or search for its own when none is claimed? This draft only judges the claimed path. |
| **Fixtures** | `correct`: path `[ts-order-service, ts-ui-dashboard]`; `E/64` is `entry_call` `ts-ui-dashboard → ts-order-service`, so the result depends on Q4(b) and on whether `ts-ui-dashboard` is anomalous. `wrong_service`: path `[ts-route-service, ts-travel-service, ts-ui-dashboard]` has real edges (`E/46` call, `E/67` entry_call), so it should fail on the every-hop-anomalous part (ts-route-service), not on the edges. This is the case the random-service control is for. |

## Check 5: fault signature match

| | |
|---|---|
| **Proposal** | "(5) the signal matches the claimed fault's signature, for example memory rising before latency for a leak". Figure 1: "Fault signature match". The proposal also says the hidden-fault test checks "that OpsPilot answers Not sure rather than accepting a wrong cause". |
| **Plan adds or overrides** | "Check 5 (fault signature library)" (PP §3 task 2.2), and a hidden-fault test with "fault types removed from the signature library" (PP §3 task 4.2). The plan doesn't say what the library contains. |
| **Diagnosis fields** | `root_cause.fault_type`, `root_cause.service`; `claims[type=fault_signature]`: `signal`, `evidence_ids`. |
| **Store tables** | `metrics` (M), `simple_metrics` (K: `cpu, mem, diskio, socket, latency-50, latency-90, error, workload`), `baselines` (B), and span baselines (`span_latency_us`, `span_error_rate`). |
| **pass** (DRAFT) | `fault_type` has a library entry, and the root-cause service's signals match that entry (signals and ordering per the entry; thresholds `[NEEDS]`). |
| **fail** (DRAFT) | `fault_type` has a library entry, the entry's signals have data, and they don't match: e.g. the fault is claimed as `disk` but no disk signal departs from baseline. |
| **abstain** (DRAFT) | `fault_type` has no library entry. That covers `unknown`, RE3 `f1`–`f5` until they are described, and any type removed for the hidden-fault test (which, per the proposal, should then lead to Not sure). It also covers entries whose signals have no data. |
| **Library contents** | **Not defined anywhere.** The proposal gives one example (a memory leak). The entries must be built from dev data at task 2.2, in the order G1c sets. Nothing is proposed here, except one observation from fixture case `re2-tt-004` (`disk`): fs read/write bytes, fs read/write counts and block I/O all rose by orders of magnitude after the alert. That is one dev case, not a signature. |
| **Open** | Q5: library contents for `cpu, mem, disk, delay, loss, socket`; what RE3 `f1`–`f5` are (opaque codes, I11); whether entries include temporal order (the proposal's example does). |

## Check 7: second source agrees

| | |
|---|---|
| **Proposal** | "(7) key claims are confirmed by a second independent source, such as a log line and a metric". Figure 1: "Second source agrees". |
| **Plan adds or overrides** | "check 7 (second source)" (PP §3 task 2.2). Nothing more. |
| **Diagnosis fields** | `root_cause.service`; `claims[]`: `type`, `service`, `evidence_ids` (their KINDs); `onset_ts` for the time window. |
| **Store tables** | Sources by KIND: metrics (M, K), logs (L), spans (S), with their baselines (B). |
| **pass** (DRAFT) | The key claim (draft: the root-cause anomaly claim) is backed by at least two independent sources showing an anomaly on the root-cause service around its onset. Untrusted log text can't be one of them on its own (shared conventions). |
| **fail** (DRAFT) | A second source has data for the root-cause service in the window and is clearly normal while the first is anomalous. **Team to decide** whether this is a contradiction (`fail`) or just no confirmation (`abstain`): some faults may legitimately show in only one source. |
| **abstain** (DRAFT) | Only one source has data for the root-cause service (e.g. no spans, or no logs in the window). |
| **Open** | Q6: what counts as independent (are M and K one source? are B separate from M? does a log *rate*, computed from trusted timestamps, count while log *text* doesn't?); which claims are "key"; whether the agent must have cited the second source, or the verifier may find it in the store itself. |

---

### Check 7 as built (2026-11-11, PRE-GATE-1 PROTOTYPE, provisional)

Built on `rohit/check7` (stacked on `rohit/check2-3`, PR #15, for the shared `[onset]` detector):
`src/opspilot/verifier/check7.py`, tests in `tests/test_check7.py`, rules in
`configs/verifier.toml [check7]`. **Task 2.2 is Stage 2, after Gate 1; this is an early prototype,
and G1c may reorder or change it.** Q6 answered provisionally (Rohit, 2026-11-11):

| Q6 part | As built |
|---|---|
| Sources | three signal **families**: metrics (M; simple_metrics K has **no baselines** in the store, so K isn't used until Pavani provides them; nothing is added to the store), spans (S), logs (L) |
| Baselines | not a separate source: the reference each family is compared with |
| Logs | only via trusted fields: `log_rate` (lines per 10 s bin from `ts`/`service`). `log_error_rate` is refused, since `level` is untrusted unless `level_source = 'structured'` |
| Which signals | metrics: the root cause's latency/error metrics (`metric_signals`) **plus its claimed signals** from `anomaly` **and `fault_signature`** claims (Adhi's PR #18 review, point 1); spans: `span_latency_us`, `span_error_rate`; logs: `log_rate`. **Claimed signals count toward the metrics family** (`root_cause_claimed_signals = true`, Adhi's point 2): kept for now, because the claimed signal is still observed data (the check verifies it moved, not that the claim is true), and on re2-tt-004 the generic latency/error signals don't separate right from wrong while the claimed signal did (check 4). It's a behaviour choice listed in **D5 (PR #19)** for the team, and task 2.9 can test both settings on dev |
| Who finds the second source | the verifier, in the store; the agent needn't have cited it |
| Support | a family supports the root cause with a **real** `[onset]` onset (shared detector `onset.py`, with PR #15's fixes picked up by cherry-picking `7db60c3`). An onset **cut off** at the window's first point, or a series whose baseline has a NULL or non-finite statistic, is **missing evidence**: that family is *unknown*, not quiet. Rate bins use ingest's `RATE_BIN_S` (10 s), only bins fully inside the window |
| Outcome | ≥ 2 families support → **pass**. Fewer than 2 families exist for the case/service (e.g. Sock Shop has no spans) → **abstain**, not applicable. Exactly one supports → **abstain** (`one_supporting`). None supports and every judged family is quiet → **fail** (`none_supporting`); none supports but a family is unknown (cut off / unusable baseline) → **abstain**. A case missing from the store → **abstain** (Adhi's point 4). `missing_evidence` is kept on every status, and `evidence_ids_used` cites **every judged baseline row** plus each supporting onset's run, so fails can be audited and replayed (Adhi's point 3) |

**Results on `re2-tt-004` (hand-made fixtures; nothing tuned):** `correct` → pass (metrics:
`istio-latency-99` at 04:47:46 and the claimed `container-fs-writes-bytes-total` at 04:48:06;
spans: `span_latency_us` at 04:49:31; logs quiet). `wrong_service` → **pass** (metrics:
`istio-latency-50` at 04:48:52, while its claimed CPU signal stays quiet; spans: `span_latency_us`
at 04:49:05; logs quiet). As for check 4, latency rises on many services during the fault, so a
second source confirms the wrong root cause's latency too. Recorded with the vacuous-path finding
for task 3.4 (see "Check 4 as built"; Adhi's PR #18 point 5); not tuned.

## Not covered here

- **Check 6** (recent change) is out of scope this term (PP §2). RCAEval has no change events.
- **BARO-agreement filter** (PP §2, §3 tasks 1.6–1.7, G1a). It's an arm, not a check. Its definition is Q7.
- **Thresholds:** none proposed. All are `[NEEDS]`, tuned on dev at task 2.9.

## What the team needs to confirm

For each check, confirm or change: the description, the pass/fail/abstain rules above, and the
fields and tables. The decisions that change the most are Q1 (check 1 values versus IDs), Q2 (onset
source and BARO decoupling), the symptom-onset question in check 3, Q4(b–d) for check 4, and Q6
for check 7.
