# Joinable fixture set (hand-made)

**Hand-written, not agent, judge or verifier output.** Rohit wrote these on 2026-11-09 so Sonika's
harness can be tested end to end before any real run exists. Run IDs, model keys and model IDs are
placeholders (`example-*`); usage, cost and latency are zero. The verdicts, check results and judge
verdict are **illustrative**, not expected outputs: checks 1, 2, 3 and the BARO-agreement rule are
not defined yet (docs/verifier/check_definitions_draft.md).

One dev case, `re2-tt-004`, with a two-attempt story:

| File | Format | What it is |
|---|---|---|
| `agent_run.a1.json` | Adhi's run record (`run_agent`, `record_type: agent_run`) | Attempt 1. Diagnosis = `../re2-tt-004.nonexistent_evidence.json`; cites `M/9999999`, so it appears in `cited_but_unseen_evidence_ids` |
| `agent_run.a2.json` | same | Attempt 2. Diagnosis = `../re2-tt-004.correct.json` |
| `judge_run.json` | Adhi's judge run record (`run_judge`); `verdict` follows `schemas/judge_verdict.v1.json` | The LLM judge on attempt 1 only (first-pass sharing, task 2.6) |
| `verdict_record.opspilot.a1.json` | verdict record v1.2.0 (verifier 0.2.0; score = passes over the applicable checks, D9 (c)) | OpsPilot on attempt 1: `reject`, `router.action = sent_back`, score 1/3 (check 3's abstain names missing evidence, so it applies) |
| `verdict_record.opspilot.a2.json` | same | OpsPilot on attempt 2: `accept`, `final`, `previous_run_id` = attempt 1, score 1.0 |
| `verdict_record.baro_filter.a1.json` | same | BARO-agreement filter on attempt 1: one `baro_agreement` check, `final`, score 1.0 |

All three run records (`agent_run.a1`, `agent_run.a2`, `judge_run`) carry `store_schema_version` `"1.3.0"`, as `run_agent`/`run_judge` write it and as Sonika's `build_run_table` requires (added 2026-11-11, PR #12).

Join keys: `agent_run.run_id` = `verdict_record.diagnosis.run_id` = `judge_run.judged_run_id`;
`agent_run.attempt` = `verdict_record.diagnosis.attempt`. The harness de-duplicates verdict records
on `(case_id, arm, variant, diagnosis.run_id, diagnosis.attempt)`; all three are unique.
`tests/test_verdict_record.py` checks every join and validates each file against its schema.
