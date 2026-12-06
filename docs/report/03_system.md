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
6. **Verdict record (Rohit).** Schema 1.2.0, and 1.3.0 for the 4.1 poisoned-overlay verdicts (`SCHEMA_VERSION` and `POISON_SCHEMA_VERSION` in `src/opspilot/verifier/record.py`); the score, and the config hash.
7. **Audit log and replay (Rohit).** What is logged, how a verdict is rebuilt from stored evidence with no model call.
8. **Baselines.** The LLM-judge arm (Adhi): same evidence, recorded prompt-effort budget; the BARO-agreement filter
   and multi-source BARO (Rohit), with the deviations D-6 and D-7 cited (section 9.2).
9. **Frozen configuration.** Table 3.1 (in Adhi's part, `agent_sections.md`, until it moves here), from the M2
   freeze record (`docs/eval/m2_freeze.json`, `1cb79708…`):
   - the main arm's verifier config `685acb46…` (checks 1, 2, 3 and 5; up to 2 retries);
   - the full system's `8e2d267c…` (checks 1–5 and 7, single pass, no retries);
   - the pilot's `0e7d95f3…` (checks 1–3, frozen, D12);
   - verifier 0.2.0 (ranker 0.6.1);
   - the task 2.9 settings: check 2 counts persistence in distinct samples (#120), and check 5 treats a fault type
     with no signature as not applicable (#92), with RE3 f1–f5 having none (#111);
   - agent 0.8.1, judge 0.2.1, interface 1.1.0 and the `src/` tree hash.

## Item 2, continued: tool backends (Pavani)

The four tools read the store only; no tool can change stored evidence (the store is described in section 2.4). The
backend also logs each call to `data/store/tool_calls/<run_id>.jsonl` with its arguments, latency, the evidence IDs it
returned and a SHA-256 of the full result, which round 2 below uses. Check 1 does not read that log: it reads the run
record's own `tool_calls[].evidence_ids` and `cited_but_unseen_evidence_ids` (docs/verifier/check_definitions_draft.md).

The backend was optimised twice:

- **Round 1: speed (PR #38).** Per-case DuckDB views, and one scan for `search_logs`. On all 144 dev cases (2,304 calls
  covering every tool), the benchmark went from 97.3 s to 36.8 s (2.64×), with **0 of 2,304 results different**
  by SHA-256.
- **Compact `query_metrics` text (PR #52, interface 1.0.0 → 1.1.0).** Each series name is written once, and each point
  as `[time, value, evidence ID]` with values to 6 significant digits. Only the text the model reads changes; the
  stored result and evidence IDs don't. It is 3.48× smaller in characters, with 0 evidence-ID and 0 timestamp
  differences over 1,181 results on the 144 dev cases. It was needed so qwen3-14b's 32k window could fit the results.
- **Round 2: empty results (after Gate 1; tried in PR #75, closed unmerged; numbers in docs/data/BACKEND_ROUND2.md).** On
  sweep a09b6f's tool-call logs, the 159 non-reserved runs (pilot cases included), the backend took 30 s in total over
  2,249 calls, so speed is no longer a factor. But many calls came back empty:
  - search_logs: 93%, mostly a level filter on lines that have no level (25.7% of the store's log lines have none);
  - get_trace_path: 36%, mostly a path from a service to itself;
  - query_metrics: 27%, even with the existing metric-name hint.

  #75 tried short hints for empty search_logs and get_trace_path results, with names and counts only, so they can't
  be cited. Rohit's before-and-after run on real Ollama (gpt-oss-20b, 5 clean pairs of non-reserved, non-pilot dev
  cases, same seed; review on #75) showed no clear benefit: empty search_logs went from 19 of 21 to 19 of 24, and
  runs got a little longer (91 → 102 turns). There was also a reason not to ship the log hint at all: per-service
  WARN and ERROR counts would give the model a weak anomaly signal it cannot cite (Rohit's review on #75). So #75
  was not merged, and the main study uses the tools as they were at Gate 1 (interface 1.1.0), the same tools the
  Stage 1 measurements used. #75 was closed on 2026-11-28; hints that say why a result is empty, without counts,
  are future work (section 11).

## Draws from

Agent: [docs/agent/README.md](../agent/README.md), [DIAGNOSIS_SCHEMA.md](../agent/DIAGNOSIS_SCHEMA.md),
[RUNBOOK.md](../agent/RUNBOOK.md), `schemas/diagnosis.v1.json`, `configs/agent.toml`.
Verifier: [docs/verifier/README.md](../verifier/README.md), [CHECKS_2_3.md](../verifier/CHECKS_2_3.md),
[CHECK5.md](../verifier/CHECK5.md), [check_definitions_draft.md](../verifier/check_definitions_draft.md),
[ROUTER.md](../verifier/ROUTER.md), [VERDICT_RECORD.md](../verifier/VERDICT_RECORD.md),
[AUDIT_REPLAY.md](../verifier/AUDIT_REPLAY.md), [baro_filter_plan.md](../verifier/baro_filter_plan.md),
[mmbaro_inputs.md](../verifier/mmbaro_inputs.md), [TUNING.md](../verifier/TUNING.md), `configs/verifier.toml`.
Store: [docs/data/STORE_SCHEMA.md](../data/STORE_SCHEMA.md). Decisions: [DECISIONS.md](../DECISIONS.md) D5, D7.
