# Enterprise roadmap (report section)

Owner: Adhi (team plan, week 6). Status: **draft for review; held-out results pending.** Last updated 2026-11-26.
Sources: [docs/PROJECT_PLAN.md](../PROJECT_PLAN.md) section 10 for the phases; the decisions and findings cited
below for the lessons. Items marked `[NEEDS]` are undecided in the plan and stay that way here.

## Where this term leaves OpsPilot

This term tests the method on public benchmarks (RCAEval RE2 and RE3) with small open-weights models on one
machine (D8). It shows whether a deterministic verifier works on recorded incidents. Only a shadow pilot on real
incidents can show whether it is worth deploying.

Out of scope this term, and so the starting point for the roadmap: check 6 (recent change) and a change-event
testbed, production connectors, SSO, multi-tenancy and a UI (CLAUDE.md section 2). Also not done this term, and so
open for a pilot: Stage E (showing the gap), the DiagGuard-prompt and sanitization arms, and a second main-study
model (all cut by D15).

[RESULT: what the held-out comparison (task 3.2) implies for each phase below, positive or negative; section 6 and Table 6.1; Adhi, after 3.2]

## What carries over unchanged

These parts were built to be independent of the benchmark, the agent and the model:
- **Agent-agnostic interface.** The verifier reads a versioned diagnosis (schema v1.1.0) and stored evidence, not
  the agent. Another agent, or another model, plugs in by producing the same JSON (section 3.3).
- **Read-only tools over an evidence store with evidence IDs and trust tags.** Every claim cites rows that can be
  checked, and user-influenced text is marked as such (sections 2.3 and 3.2). A production connector would populate
  the same store schema.
- **Deterministic verdicts with an audit log and replay.** Every verdict records its config hash and can be rebuilt
  from stored evidence with no model call (section 3.7). That is the property an operations team needs before it
  lets a verifier gate an automated action.
- **The evaluation discipline.** Pinned model digests, fixed decoding, a config freeze before the held-out run, and
  a sealed test set opened once (rules 7.1, 7.4 to 7.6). The same discipline is what a shadow pilot needs, so that a
  measured precision is not tuned to the pilot's own incidents.

## What this term showed that the roadmap has to plan for

Each point is a recorded finding of this term, not a projection.

1. **Setup fails more often than the model does.** In the first sweep, 117 of 180 runs were affected by setup
   failures (context-guard misfires, prompt cuts, full context windows), not by model reasoning (D11). The model
   server did not report when it cut a prompt. Production needs the same rails this term had to build: a pre-send
   context guard, result-size caps, pinned model versions, and a check of the server's own logs. **Phase 2 work.**
2. **Telemetry quality limits what can be checked.** A quarter of all log lines (25.7%) have no level, up to 99.8% on
   one system, so any check or tool filter that relies on log levels sees almost nothing there (STORE_SCHEMA.md,
   "Known data quirks"). Some metric pairs are exact copies (filesystem reads and writes). Connectors must normalise
   levels and flag duplicate series before checks run. **Phase 2 work.**
3. **"A second source" must mean independent instrumentation.** Check 7's two sources were mostly istio latency and
   span latency, measured from the same requests, so they are not independent (CHECK7_STRENGTHEN.md on #76; D15). In
   production, the second-source rule has to be defined over sources that fail independently. That is a design
   question for the pilot, not a threshold to tune.
4. **Path checks depend on the topology.** On the traced dev cases, every correct path was one hop and most services
   showed an onset, so check 4 passed 73% of wrong services that had a path to the symptom (CHECK4_STRENGTHEN.md on #77).
   Real systems with deeper call chains may separate better or worse. The pilot should measure it rather than
   assume it.
5. **Tool changes need measuring, not intuition.** Hints for empty tool results looked helpful, but a before-and-after
   run showed no benefit and slightly longer runs, so they were not adopted (BACKEND_ROUND2.md, #75). Any connector
   or tool change in a pilot should get the same before-and-after check.
6. **Coverage depends on the agent.** The main model submitted a diagnosis on 46.7% of dev cases in the rehearsal
   (#88), so no arm could reach the planned 50% coverage, and the headline comparison moved to the coverage OpsPilot
   reaches (D16 (4)). The verifier can only accept what an agent submits. A pilot with a stronger agent would test
   OpsPilot at higher coverage; the verifier itself does not change.
7. **Latency, not cost, is the constraint for paging.** Every model this term cost $0 (D8). The main model took about
   185 s per case on one machine (the Gate 1 record, G1d). For a verifier in the incident path, time to a verdict
   matters more than token cost, which is why Phase 2 has a latency target.
   [RESULT: time per accepted diagnosis for each arm on the held-out set (D9 (f)); section 8, Table 8.1; Adhi, after 3.2]

## Phases

From the plan, section 10, unchanged except for the notes in the last column.

| Phase | Goal | Key work | Exit criterion | Notes from this term |
|---|---|---|---|---|
| **2: Pilot readiness** (timeframe `[NEEDS]`) | Run on real telemetry | OpenTelemetry ingestion; Prometheus, log and trace connectors; check 6 from CI/CD and Kubernetes events; REST/gRPC API with a latency target; redaction of untrusted fields; chat, paging or ticketing integration for Not-sure cases | Works in shadow mode on a design partner's incidents (partner `[NEEDS]`) | Add the setup rails (lesson 1) and the telemetry normalisation (lesson 2) to the connector work; set the latency target from lesson 7 |
| **2b: Shadow pilot** | Prove production value | OpsPilot verifies real agent diagnoses without acting; engineers label each verdict | Measured accepted precision, false rejection, override rate and time-to-confirm | Measure checks 4 and 7 on real topologies and real independent sources (lessons 3 and 4); freeze the config before the pilot's labelled period, as this term froze it before the held-out run |
| **3: Enterprise hardening** | Deployable at scale | SSO and roles; multi-tenancy; data residency; security controls aligned with SOC 2; signed rule packs; high availability; self-monitoring | First paid or committed deployment | Signed rule packs extend this term's config hashes: a verdict names the exact rules it ran |

The benchmark results this term show whether the method works. Only the shadow pilot shows whether it is worth
deploying.
