# Verifier and router workstream (Rohit)

Checks 1, 2, 3, 4 (directed path), 5 and 7; verdict router and retry loop; audit log and replay;
BARO-agreement filter arm; BARO-onset ablation; hidden-fault test (docs/TEAM_PLAN.md §1).

**Start with [HANDOFF_verifier.md](HANDOFF_verifier.md)** for the current status, PRs, the Gate 0
result, how to run it and the next step.

## Verifier overview

*For a new reader. Everything here is pre-Gate-1, and every value is PROVISIONAL under decision D5
(docs/DECISIONS.md) until task 2.9 or M2.*

An LLM agent investigates one incident with read-only tools and submits a structured diagnosis
(Adhi's schema): a root-cause service and fault type, ranked candidates, and claims that cite
evidence IDs from Pavani's evidence store. The verifier never calls a model. It runs deterministic
checks against the same stored evidence and returns **Accept / Reject / Not sure**.

**Checks.** Each check returns a `CheckResult`: `pass`, `fail` or `abstain`. An abstain either
names the evidence it was missing, or has none because the check doesn't apply.

| Check | Question it asks | Code | Doc |
|---|---|---|---|
| 1, evidence exists | Does every cited evidence ID exist in this case, and do the cited records' trusted fields match each claim's service, signal and onset time? With a run record: did a tool call actually return each cited ID? | `check1.py` | [check_definitions_draft.md](check_definitions_draft.md#check-1-as-built-2026-11-11-provisional) |
| 2, anomaly onset | Do the root cause's claimed signals show an onset in the search window? | `check2.py` | [CHECKS_2_3.md](CHECKS_2_3.md) |
| 3, temporal order | Does the root cause's onset come no later than the symptom service's own onset (plus a clock-skew margin)? | `check3.py` | [CHECKS_2_3.md](CHECKS_2_3.md) |
| 4, directed path | Does the claimed path run from root cause to symptom along caller/callee edges from spans, with an onset on every hop? | `check4.py` | [check_definitions_draft.md](check_definitions_draft.md#check-4-as-built-2026-11-11-pre-gate-1-prototype-provisional) |
| 5, fault signature | Does the root cause show the signature (metric and direction) the library lists for the claimed fault type? No entry → abstain | `check5.py`, `configs/fault_signatures.toml` | [CHECK5.md](CHECK5.md) |
| 7, second source | Do at least two independent families (metrics, spans, logs) support the root cause? | `check7.py` | [check_definitions_draft.md](check_definitions_draft.md#check-7-as-built-2026-11-11-pre-gate-1-prototype-provisional) |

Checks 2, 3, 5 and 7 share one onset detector, `onset.py`: a robust z-score against Pavani's
per-service baselines, a persistence rule, and a search window around the alert time. An onset
already under way at the window's first point is "cut off" and counts as missing evidence. Check 4
uses the same detector since PR #29. Check 6 (recent change) is out of scope this term.

For Stage 1 the `opspilot` arm runs checks 1–3 (`configs/verifier.toml [checks]`). Checks 4, 5
and 7 are built early as prototypes and join the arm after Gate 1, in the order rule G1c sets.

**Router** (`src/opspilot/router/`, [ROUTER.md](ROUTER.md)). It turns check results into a verdict.
The first matching rule wins: any fail → reject; any abstain with missing evidence → not sure;
otherwise accept, but only if at least one check passed. A rejected diagnosis goes back to the
agent with short feedback (failed checks, missing evidence), at most twice. Every attempt gets its
own **verdict record** ([VERDICT_RECORD.md](VERDICT_RECORD.md)), linked to the attempt before it.
Each record carries every configured check, a score (the pass count) and the config's SHA-256.

**Audit and replay** (`src/opspilot/audit/`, `scripts/replay.py`, [AUDIT_REPLAY.md](AUDIT_REPLAY.md)).
Each retry loop writes a JSONL audit log of every attempt, check result, verdict and retry. Every
config used is archived by its hash. Replay rebuilds a case's verdict records from the audit log
and stored evidence, with no model calls, and must match the originals except `produced_at`.

**BARO-agreement filter** ([baro_filter_plan.md](baro_filter_plan.md)). A baseline arm: it accepts a
diagnosis only when BARO (RCAEval 1.12.0, run offline on the store's metrics) ranks the same
root-cause service first. It writes a one-check `baro_filter` verdict record and BARO's full ranking
in Sonika's ranker format.

**Pilot (task 1.7, PR #30, not on dev).** Runs the check 1–3 prototype and the BARO filter on
about 30 dev cases from `splits/pilot_cases.json` (Sonika's PR #33). Gate 1 rule G1a compares
how often the two make the same accept decision. It refuses any reserved re-measurement case
(`load_reserved_case_ids()`), uses a pilot config with no retries, and makes no model calls.

## Docs in this folder

| Doc | What |
|---|---|
| [HANDOFF_verifier.md](HANDOFF_verifier.md) | Current status, PRs, Gate 0 result, how to run, open issues, decisions, next step |
| [verifier_interfaces.md](verifier_interfaces.md) | Diagnosis schema, tool API and evidence store as the verifier uses them; what the plans define; open questions Q1–Q11 and findings I1–I12 |
| [check_definitions_draft.md](check_definitions_draft.md) | **DRAFT**, for team confirmation: checks 1, 2, 3, 4, 5, 7, with fields, tables and pass/fail/abstain; "as built" sections for checks 1, 4 and 7 |
| [CHECKS_2_3.md](CHECKS_2_3.md) | Checks 2 and 3 and the shared onset detector: rules, provisional values, observations on `re2-tt-004`, open points |
| [CHECK5.md](CHECK5.md) | Check 5 and the DRAFT fault signature library |
| [ROUTER.md](ROUTER.md) | Verdict router and retry loop: rules, API, open points |
| [VERDICT_RECORD.md](VERDICT_RECORD.md) | Verdict-record schema v1.1.0: fields, rules, score ordering, joinable fixtures |
| [AUDIT_REPLAY.md](AUDIT_REPLAY.md) | Audit log, config archive and replay: where originals, replays and old configs are kept, event format, replay rules |
| [baro_filter_plan.md](baro_filter_plan.md) | BARO-agreement filter: Q7 answers, BARO source, store inputs, verdict mapping, saved rankings; §0 is what was built |
| [mmbaro_inputs.md](mmbaro_inputs.md) | Multi-source BARO: inputs, preprocessing, per-system availability, mapping to the ranker format; open D-1 to D-7 |
| [HIDDEN_FAULT.md](HIDDEN_FAULT.md) | Hidden-fault test (task 4.2 prototype, #25): fault types removed from a temporary library copy |

Docs coming with open PRs: `PILOT.md` (#30). The tuning harness (#26) documents itself in its PR.
