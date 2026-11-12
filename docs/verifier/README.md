# Verifier and router workstream (Rohit)

Checks 1, 2, 3, 4 (directed path), 5 and 7; verdict router and retry loop; audit log and replay;
BARO-agreement filter arm; BARO-onset ablation; hidden-fault test (docs/TEAM_PLAN.md §1).

| Doc | What |
|---|---|
| [verifier_interfaces.md](verifier_interfaces.md) | Diagnosis schema, tool API and evidence store as the verifier uses them; what the plans define; open questions |
| [check_definitions_draft.md](check_definitions_draft.md) | **DRAFT**, for team confirmation: checks 1, 2, 3, 4, 5, 7 from the proposal plus the plan, with fields, tables and pass/fail/abstain. Check 1 is **built** with provisional rules (section "Check 1 as built"); check 4 is **built as a pre-Gate-1 prototype** (section "Check 4 as built"); check 7 is **built as a pre-Gate-1 prototype** (section "Check 7 as built") |
| [CHECK5.md](CHECK5.md) | Check 5, fault signature match (task 2.2): DRAFT library `configs/fault_signatures.toml` (simple_metrics names), rule; K baselines are in the store |
| [CHECKS_2_3.md](CHECKS_2_3.md) | Checks 2 and 3 and the shared onset detector (task 1.6): **DRAFT** rules, **provisional** `[onset]`/`[check2]`/`[check3]` values, observations on `re2-tt-004`, open points |
| [VERDICT_RECORD.md](VERDICT_RECORD.md) | Verdict-record schema v1.1.0 (task 0.4): fields, rules, score ordering, router, replay, joinable fixtures |
| [AUDIT_REPLAY.md](AUDIT_REPLAY.md) | Audit log, config archive and `scripts/replay.py` (task 2.4): where originals, replays and old configs are kept (Sonika's R4), event format, replay rules |
| [baro_filter_plan.md](baro_filter_plan.md) | BARO-agreement filter (task 1.6): DRAFT Q7 answers, BARO source, feeding it from the store, timing, verdict-record mapping, saved rankings. **Built for one case** (§0); every choice in `configs/verifier.toml`, provisional |
| [ROUTER.md](ROUTER.md) | Verdict router and retry loop (task 2.3): **provisional** rules in `configs/verifier.toml [router]`, API, open points |
| [mmbaro_inputs.md](mmbaro_inputs.md) | Multi-source BARO: files it reads, preprocessing, per-system availability, suggested store tables, mapping to the ranker format |
| [HANDOFF_verifier.md](HANDOFF_verifier.md) | Current status, how to run, decisions, next step |
