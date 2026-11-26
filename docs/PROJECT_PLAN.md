# OpsPilot: Complete Project Plan

**Project:** OpsPilot, a deterministic, agent-agnostic verifier for LLM root-cause diagnoses in microservice incidents.
**Companion documents:** Revised Proposal (the what and why) and Team Work Split (who does what).
**Assumptions:** 6 weeks, about 240 person-hours in total. Placeholders to fill in before we start: `[NEEDS: start date]`, ~~`[NEEDS: deadline]`~~ (work done by 2026-12-08, presentation 2026-12-09, submission by 2026-12-10; D15), ~~`[NEEDS: API budget]`~~ ($0, D8).

---

## 1. Objective and success definition

**Core question.** At matched coverage, does a deterministic verifier accept fewer wrong or unsupported diagnoses than an LLM-judge verifier and a BARO-agreement filter, on held-out RCAEval cases?

**The project succeeds if** we deliver:

1. A tested, reproducible OpsPilot package: ingestion, tools, verifier, router, audit log and replay.
2. A Stage 1 frontier-model comparison and a written Gate 1 decision.
3. A held-out comparison with risk–coverage curves and 95% confidence intervals.
4. An honest answer to the core question, positive or negative.

A negative result is a valid outcome if it is measured properly.

**Success thresholds**, set before Stage 1 runs:

| Threshold | Value |
|---|---|
| Coverage target | `[NEEDS]` (e.g. 50%) |
| Precision margin over both baselines | `[NEEDS]` percentage points |
| Poisoned false-accept ceiling | `[NEEDS]` |
| RQ3 cost-precision margin | `[NEEDS]` |

---

## 2. Scope

| Tier | In scope |
|---|---|
| **Must** | RCAEval RE2+RE3 (360 cases) with a group split; Stage 1 frontier sweep and Gate 1; checks 1, 2, 3, 4 (directed path), 5, 7; arms: agent alone, LLM judge, BARO-agreement filter, OpsPilot, plus BARO, multi-source BARO and chance; risk–coverage curves and CIs; audit log and replay; versioned diagnosis schema |
| **Should** | Second main-study model (RQ3); poisoned-log variant (classic and plausible-error payloads); hidden-fault test; OpenRCA 2.0 subset; DiagGuard-prompt and sanitization arms; reject-and-retry loop |
| **Could** | REST wrapper; one open-source observability connector; incident timeline; Stage E, showing the gap (section 3; Adhi) |
| **Out (this term)** | Check 6 (recent change) and the change-event testbed; production connectors; SSO, multi-tenancy, UI |

**Scope-cut order** if we fall behind: Stage E (showing the gap), then OpenRCA 2.0, then the DiagGuard and sanitization arms, then the second model, then RE3. The Must tier is never cut.

---

## 3. Phases, tasks and estimates

Hour estimates are planning figures, not commitments. Re-estimate at Gate 0.

### Stage 0: Foundations (week 1, about 40 h)

| ID | Task | Est. h | Depends on |
|---|---|---:|---|
| 0.1 | Download RCAEval RE2/RE3; inspect formats | 4 | none |
| 0.2 | Common UTC schema, evidence IDs, trust tags (spec) | 6 | 0.1 |
| 0.3 | Ingest one Train Ticket RE2 case end-to-end; time it | 8 | 0.2 |
| 0.4 | Diagnosis JSON schema v1; verdict-record schema v1 | 4 | 0.2 |
| 0.5 | Four read-only tool interfaces and backends (one case) | 8 | 0.3 |
| 0.6 | Agent loop on one model against that case | 6 | 0.4, 0.5 |
| 0.7 | Group-split spec, metric definitions, Gate 1 rules and thresholds written | 4 | none |

**Gate 0.** A single case flows from raw data to diagnosis to a prototype verdict, and ingestion time per case is known. If the full ingestion is projected at more than `[NEEDS]` hours, ingest by system in priority order and cut RE3 to a subset.

### Stage 1: Frontier sweep and BARO pilot (week 2, about 45 h)

| ID | Task | Est. h | Depends on |
|---|---|---:|---|
| 1.1 | Full RE2 then RE3 ingestion; per-service baselines | 12 | Gate 0 |
| 1.2 | Generate dev/test split files (≈40/60, grouped); seal test labels | 3 | 1.1, 0.7 |
| 1.3 | Freeze the model roster (record IDs, versions, prices) | 1 | none |
| 1.4 | Run the frontier sweep as agents on about 60 dev cases | 10 | 1.2, 1.3 |
| 1.5 | Run the same models as LLM judges on shared diagnoses | 4 | 1.4 |
| 1.6 | Checks 1–3 prototype and the BARO-agreement filter | 8 | 0.4 |
| 1.7 | 30-case BARO-agreement pilot | 2 | 1.6, 1.4 |
| 1.8 | Failure-mode coding (sample of wrong runs); sweep metrics and cost table | 5 | 1.4 |

**Candidate roster.** Confirm availability and price on the freeze date:

- Anthropic: Claude Opus 5.5 and Sonnet 5.5.
- Google: Gemini 4 Carbon.
- OpenAI: current flagship `[NEEDS]`.
- One open-weights model `[NEEDS]`.
- One low-cost model `[NEEDS]`.

**Gate 1 (end of week 2).** Apply the pre-written rules:

| Rule | If… | Then… |
|---|---|---|
| G1a | The prototype and the BARO filter make the same accept decision on ≥ 90% of pilot cases | Strengthen checks 4, 5 and 7 first. If agreement persists, switch to Alternative A (the check-ablation study). |
| G1b | The best frontier model's wrong-but-confident rate is below `[NEEDS]` | RQ3 (cost) and RQ2 (poisoning) lead. |
| G1c | Always | Build checks in order of the most frequent observed failure modes. |
| G1d | Always | Main-study models are the top frontier model plus the cheapest model within `[NEEDS]` points of it. |
| G1e | An LLM judge matches the prototype | Continue; report the head-to-head as found. |
| G1f | Projected cost exceeds budget | Drop to two models and reduce repeats. |

**Output:** a written Gate 1 decision record.

### Stage 2: Build and tune, dev only (weeks 3–4, about 80 h)

| ID | Task | Est. h | Depends on |
|---|---|---:|---|
| 2.1 | Check 4: directed, every-hop-anomalous path, using caller/callee direction from spans | 12 | Gate 1 |
| 2.2 | Check 5 (fault signature library) and check 7 (second source) | 12 | Gate 1 |
| 2.3 | Router (Accept / Reject / Not sure); retry loop capped at 2 | 6 | 2.1, 2.2 |
| 2.4 | Audit log and replay script | 6 | 2.3 |
| 2.5 | LLM-judge arm finalized (same evidence, tuned prompt, confidence score) | 6 | 1.5 |
| 2.6 | First-pass diagnosis sharing across arms; second model integrated | 6 | Gate 1 |
| 2.7 | Poisoned-log variant: classic and plausible-error payloads (Should) | 10 | 1.1 |
| 2.8 | Harness: all arms, risk–coverage curves, bootstrap CIs | 12 | 0.7 |
| 2.9 | Tune thresholds on dev; track false rejection; freeze all parameters | 8 | 2.3, 2.8 |
| 2.10 | Full dry run on dev | 2 | 2.9 |

**Milestone M2 (end of week 4).** All parameters are frozen. No changes after this point.

### Stage 3: Held-out evaluation (week 5, about 25 h)

| ID | Task | Est. h | Depends on |
|---|---|---:|---|
| 3.1 | Run every Must arm on the test set, **once** | 8 | M2 |
| 3.2 | Compute metrics, curves and CIs; cost and latency per accepted diagnosis | 8 | 3.1 |
| 3.3 | BARO-onset ablation for check 2 | 4 | 3.1 |
| 3.4 | Sanity checks: path-check pass rate on random wrong services | 5 | 3.1 |

### Stage 4: Robustness (week 5, about 20 h, Should)

| ID | Task | Est. h | Depends on |
|---|---|---:|---|
| 4.1 | Poisoning evaluation: false-accept rate by arm and payload family | 8 | 2.7, M2 |
| 4.2 | Hidden-fault test (fault types removed from the signature library) | 4 | M2 |
| 4.3 | OpenRCA 2.0 subset path-check evaluation | 8 | adapter |

### Stage 5: Package and report (week 6, about 30 h)

| ID | Task | Est. h | Depends on |
|---|---|---:|---|
| 5.1 | Package, tests, README, install and replay instructions | 10 | M2 |
| 5.2 | Diagnosis-schema documentation | 3 | 2.6 |
| 5.3 | Report: results, Gate 1 record, limitations, enterprise roadmap | 15 | 3.2 |
| 5.4 | Final review and submission | 2 | all |

**Total:** about 240 h. Stages 0–3 and Stage 5 (the Must path) come to about 220 h, leaving roughly 20 h for Stage 4. If real capacity is lower, Stage E is cut first, then Stage 4.

### Stage E: Showing the gap (Could; Adhi)

Added by proposal (PR, team agreement). Purpose: make the problem and OpsPilot's effect concrete,
using only the project's own measurements. Every claim comes from our run, verdict and audit
records. No claim is made about frontier models that isn't measured or sourced.

| ID | Task | Depends on |
|---|---|---|
| E.1 | Motivating case: every recorded run on `re2-tt-004` (dev, not reserved) with its diagnosis, confidence and the dev label, labelled as one case (an anecdote, not a result) | none |
| E.2 | Headline view per model: wrong-but-confident rate (G1b's definition and τ) and unsupported-claim rate (cited evidence no tool returned), for the agent alone and for what OpsPilot accepts, using Sonika's metric definitions | 1.4, 1.6 (dev); final figures from 3.2 |
| E.3 | Verification card: one page per case, built from the run record, the verdict record and the audit log: each claim, each check's result, the evidence IDs, and what was missing | 2.4 |
| E.4 | Agent-agnostic view: E.2 side by side for every roster model, to show whether OpsPilot's effect holds whatever model wrote the diagnosis | E.2 |
| E.5 | **Proposal, not decided:** a small frontier spot-check outside the main study (a few dev cases that are neither reserved nor in the pilot, on a free tier), clearly labelled illustrative. Needs a team decision first (D8 freezes the roster at $0; free-tier terms may let the provider use prompts) | team decision |

Rules for Stage E:
- It only **reads** other workstreams' outputs (run, verdict and audit records, the eval metrics); it
  changes none of their code or interfaces.
- Dev cases only until the held-out run (3.1) has happened once. Held-out cards and figures come only
  from Stage 3's single run (rule 7.5); nothing in Stage E tunes or re-runs anything.
- Small numbers are reported as small (one case is an example, not a finding).
- Stage E is the **first** thing cut if we fall behind (scope-cut order, section 2), before Stage 4.
- **No hours are budgeted for it.** It is done only out of slack; the ~240 h total and the Stage 4
  margin above don't include it.


---

## 4. Timeline and milestones

| Week | Stage | Milestone / gate |
|---|---|---|
| 1 | Stage 0 | **Gate 0:** one case end-to-end; ingestion timed |
| 2 | Stage 1 | **Gate 1:** models, check order and lead RQ decided |
| 3 | Stage 2 | Checks 4, 5, 7 working on dev |
| 4 | Stage 2 | **M2:** parameters frozen; dev dry run passes |
| 5 | Stages 3–4 | **M3:** held-out results computed |
| 6 | Stage 5 | **M4:** package and report submitted |

**Critical path:** ingestion (0.3) → tools (0.5) → agent (0.6) → full ingestion (1.1) → frontier sweep (1.4) → Gate 1 → checks 4/5/7 (2.1–2.2) → router (2.3) → tuning (2.9) → held-out run (3.1) → report (5.3).

Any slip in ingestion moves everything. Ingestion is the single biggest schedule risk.

---

## 5. Budget and resources

| Item | Estimate | Notes |
|---|---|---|
| Stage 1 sweep | ~60 cases × 5–6 models × (agent + judge) | Price per case varies by more than 10× between models; log actual cost per run |
| Main study | ~360 cases × 2 models (first pass shared across arms) plus retries | Plus a repeated subset for nondeterminism |
| Robustness | Poisoned subset × 2 models | Should tier |
| Total API budget | $0 (D8, 2026-11-15) | Gate 1 rule G1f enforces it (not triggered, D14) |
| Compute | Laptop or lab machine; DuckDB + Parquet | RE2 raw data is several GB |
| Data | RCAEval (public), OpenRCA 2.0 (public on Hugging Face) | No approvals needed |

---

## 6. Metrics

Bootstrap 95% CIs on all of these.

- AC@1 and AC@3.
- Risk–coverage curve; **accepted-answer precision at matched coverage** (primary).
- Unsupported-diagnosis rate; false-rejection rate; Not-sure rate.
- Claim consistency between the final report and the tool-call log.
- Injection false-accept rate, by payload family.
- Cost and latency per case and per accepted diagnosis.

---

## 7. Risk register

| Risk | Likelihood | Impact | Mitigation | Trigger |
|---|---|---|---|---|
| Ingestion slower than planned | High | High | Gate 0 timing; ingest by system in priority order | Gate 0 projection over budget |
| OpsPilot only reproduces BARO | Medium | Critical | BARO-filter arm; decoupled check 2; G1a | Pilot agreement ≥ 90% |
| API cost overrun | Medium | Medium | First-pass sharing; G1f; per-run cost log | Spend reaches 50% of budget before Stage 3 |
| Checks too strict | Medium | High | Dev tuning; false rejection tracked | False rejection above `[NEEDS]` on dev |
| Path check vacuous | Medium | High | Directed every-hop definition; random-service control | Random wrong services pass > `[NEEDS]` |
| Test-set leakage | Low | Critical | Group split; labels sealed | Any test access before M2 |
| Frontier models change mid-project | Medium | Low | Frozen roster with recorded versions | Model deprecation notice |
| Team member unavailable | Medium | High | Shared interfaces and code review in pairs | Missed weekly deliverable |

---

## 8. Quality controls

- **Pre-registration:** Gate 1 rules and success thresholds are written and dated before Stage 1 runs.
- **Sealed test set:** labels are opened once, at Stage 3.
- **Reproducibility:** fixed seeds and decoding; every verdict is replayable from stored evidence; model versions are recorded.
- **Fairness:** the LLM judge gets the same evidence and a recorded prompt-effort budget.
- **Review:** every merge is reviewed by one other team member.

---

## 9. Deliverables

| # | Deliverable | Stage | Tier |
|---|---|---|---|
| D1 | Diagnosis JSON schema and docs | 0, 5 | Must |
| D2 | Stage 1 frontier comparison and Gate 1 decision record | 1 | Must |
| D3 | OpsPilot package: ingestion, tools, verifier, router, audit, replay | 2, 5 | Must |
| D4 | Held-out comparison: curves, metrics, CIs, cost | 3 | Must |
| D5 | Robustness results: poisoning, hidden-fault test, OpenRCA 2.0 | 4 | Should |
| D6 | Final report including the enterprise roadmap | 5 | Must |

---

## 10. After this term: enterprise roadmap

| Phase | Goal | Key work | Exit criterion |
|---|---|---|---|
| **2: Pilot readiness** `[NEEDS: timeframe]` | Run on real telemetry | OpenTelemetry ingestion; Prometheus, log and trace connectors; check 6 from CI/CD and Kubernetes events; REST/gRPC API with a latency target; redaction of untrusted fields; chat, paging or ticketing integration for Not-sure cases | Works in shadow mode on a design partner's incidents `[NEEDS: partner]` |
| **2b: Shadow pilot** | Prove production value | OpsPilot verifies real agent diagnoses without acting; engineers label each verdict | Measured accepted precision, false rejection, override rate and time-to-confirm |
| **3: Enterprise hardening** | Deployable at scale | SSO and roles; multi-tenancy; data residency; security controls aligned with SOC 2; signed rule packs; high availability; self-monitoring | First paid or committed deployment |

The benchmark results this term show whether the method works. Only the shadow pilot shows whether it is worth deploying.

---

## 11. Open items before we start

- [ ] Start date and hours per person. (Deadline decided in D15: work done by 2026-12-08, presentation 2026-12-09.)
- [x] API budget: $0 (D8, 2026-11-15).
- [ ] Success thresholds (section 1).
- [ ] Model roster frozen (Stage 1).
- [ ] Weekly sync time.
