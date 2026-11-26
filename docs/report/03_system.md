# 3. System: agent, evidence store and verifier

Owners: Adhi (agent and tools), Rohit (checks, router, audit and replay, BARO filter), Pavani (store and tool
backends). Status: **outline with pointers.** Check definitions are provisional until M2 (D5); state which
version of each was frozen.

## Outline

1. **Architecture figure.** Raw data → store → read-only tools → agent → diagnosis → verifier → verdict → router
   (retry at most twice) → audit log; where the judge and the BARO filter attach.
2. **Agent and tools (Adhi).** The four read-only tools (`query_metrics`, `search_logs`, `get_trace_path`,
   `get_recent_changes`; the last has no check this term), the agent loop and its safety rails, run statuses, the
   frozen roster, per-model context size and pinned digests, cost logging.
3. **Diagnosis schema (Adhi).** Versioned (v1.1.0 at the time of writing), required fields, what the harness checks
   at submit and what it does not, which fields the verifier reads.
4. **Verifier checks (Rohit).** One subsection each, with its rule, status values (pass, fail, abstain), what it
   reads, and what it cannot see: check 1 (evidence exists), 2 (anomaly onset), 3 (temporal order), 4 (directed,
   every-hop-anomalous path), 5 (fault signature), 7 (second source). The shared onset detector.
   Check 6 is out of scope.
5. **Router and retry loop (Rohit).** First matching rule wins: any fail rejects, an abstain with missing evidence
   gives not sure, otherwise accept only if at least one check passed; a rejected diagnosis returns to the agent
   with feedback.
6. **Verdict record (Rohit).** Schema v1.1.0, the score, and the config hash.
7. **Audit log and replay (Rohit).** What is logged, how a verdict is rebuilt from stored evidence with no model call.
8. **Baselines.** The LLM-judge arm (Adhi): same evidence, recorded prompt-effort budget; the BARO-agreement filter
   and multi-source BARO (Rohit), with the deviations D-6 and D-7 cited (section 9.2).
9. **Frozen configuration.** [RESULT: frozen verifier config hash, check set in the opspilot arm, and agent version at M2; Table 3.1; Rohit and Adhi, task 2.9]

## Draws from

Agent: [docs/agent/README.md](../agent/README.md), [DIAGNOSIS_SCHEMA.md](../agent/DIAGNOSIS_SCHEMA.md),
[RUNBOOK.md](../agent/RUNBOOK.md), `schemas/diagnosis.v1.json`, `configs/agent.toml`.
Verifier: [docs/verifier/README.md](../verifier/README.md), [CHECKS_2_3.md](../verifier/CHECKS_2_3.md),
[CHECK5.md](../verifier/CHECK5.md), [check_definitions_draft.md](../verifier/check_definitions_draft.md),
[ROUTER.md](../verifier/ROUTER.md), [VERDICT_RECORD.md](../verifier/VERDICT_RECORD.md),
[AUDIT_REPLAY.md](../verifier/AUDIT_REPLAY.md), [baro_filter_plan.md](../verifier/baro_filter_plan.md),
[mmbaro_inputs.md](../verifier/mmbaro_inputs.md), [TUNING.md](../verifier/TUNING.md), `configs/verifier.toml`.
Store: [docs/data/STORE_SCHEMA.md](../data/STORE_SCHEMA.md). Decisions: [DECISIONS.md](../DECISIONS.md) D5, D7.
