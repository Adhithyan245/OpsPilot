# Enterprise roadmap (draft report section)

Owner: Adhi (team plan, week 6). Source: [docs/PROJECT_PLAN.md](../PROJECT_PLAN.md) section 10.
This draft restates the plan. It will be updated with this term's results at task 5.3.
Items marked `[NEEDS]` are undecided in the plan.

## Where this term leaves OpsPilot

This term tests the method on public benchmarks (RCAEval RE2/RE3). It shows whether a
deterministic verifier works. Only a shadow pilot on real incidents can show whether it is worth
deploying.

Out of scope this term, and so the starting point for the roadmap: check 6 (recent change) and a
change-event testbed, production connectors, SSO, multi-tenancy and a UI.

## Phases

| Phase | Goal | Key work | Exit criterion |
|---|---|---|---|
| **2: Pilot readiness** (timeframe `[NEEDS]`) | Run on real telemetry | OpenTelemetry ingestion; Prometheus, log and trace connectors; check 6 from CI/CD and Kubernetes events; REST/gRPC API with a latency target; redaction of untrusted fields; chat, paging or ticketing integration for Not-sure cases | Works in shadow mode on a design partner's incidents (partner `[NEEDS]`) |
| **2b: Shadow pilot** | Prove production value | OpsPilot verifies real agent diagnoses without acting; engineers label each verdict | Measured accepted precision, false rejection, override rate and time-to-confirm |
| **3: Enterprise hardening** | Deployable at scale | SSO and roles; multi-tenancy; data residency; security controls aligned with SOC 2; signed rule packs; high availability; self-monitoring | First paid or committed deployment |

## To add at task 5.3

- This term's held-out results and what they imply for each phase.
- Which parts of the package carry over unchanged: the agent-agnostic tool interface and the
  versioned diagnosis schema are designed so a different agent or data source can plug in.
- Cost per accepted diagnosis (RQ3), as the basis for any pricing discussion.
