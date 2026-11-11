# Verifier and router workstream (Rohit)

Checks 1, 2, 3, 4 (directed path), 5 and 7; verdict router and retry loop; audit log and replay;
BARO-agreement filter arm; BARO-onset ablation; hidden-fault test (docs/TEAM_PLAN.md §1).

| Doc | What |
|---|---|
| [verifier_interfaces.md](verifier_interfaces.md) | Diagnosis schema, tool API and evidence store as the verifier uses them; what the plans define; open questions |
| [check_definitions_draft.md](check_definitions_draft.md) | **DRAFT**, for team confirmation: checks 1, 2, 3, 4, 5, 7 from the proposal plus the plan, with fields, tables and pass/fail/abstain. Check 4 is **built as a pre-Gate-1 prototype** (section "Check 4 as built") |
| [VERDICT_RECORD.md](VERDICT_RECORD.md) | Verdict-record schema v1.1.0 (task 0.4): fields, rules, score ordering, router, replay, joinable fixtures |
| [mmbaro_inputs.md](mmbaro_inputs.md) | Multi-source BARO: files it reads, preprocessing, per-system availability, suggested store tables, mapping to the ranker format |
| [HANDOFF_verifier.md](HANDOFF_verifier.md) | Current status, how to run, decisions, next step |
