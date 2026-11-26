# OpsPilot: Team Work Split

**Team:** Adhi · Pavani · Rohit · Sonika

This plan follows the revised proposal (Stages 0–5, Gate 1). It assumes a 6-week plan at about 10 hours per person per week. Adjust the week labels once we confirm the deadline: ~~`[NEEDS: deadline]`~~ work done by 2026-12-08, presentation 2026-12-09, submission by 2026-12-10 (D15).

Owners are assigned by workstream. If someone is stronger in another area, swap owners. Keep the interfaces in section 3 unchanged, because everyone else's work depends on them.

---

## 1. Who owns what

| Person | Workstream | Owns |
|---|---|---|
| **Adhi** | Agent, models and integration | Diagnosis JSON schema; the 4 read-only tools (interface); agent loop; **Stage 1 frontier model sweep**; LLM-judge baseline; model roster and cost log; end-to-end integration |
| **Pavani** | Data and ingestion | RCAEval RE2/RE3 ingestion; common UTC schema; evidence IDs; trust tags; per-service baselines; Parquet + DuckDB store; tool query backends; group split files; poisoned-log data generation; OpenRCA 2.0 adapter (Should) |
| **Rohit** | Verifier and router | Checks 1, 2, 3, 4 (directed path), 5, 7; verdict router and retry loop; audit log and replay script; BARO-agreement filter arm; BARO-onset ablation; hidden-fault test |
| **Sonika** | Evaluation, statistics and report | Evaluation harness; **sealed test labels (only Sonika holds them)**; metrics, risk–coverage curves, bootstrap CIs; failure-mode coding of wrong runs; injection evaluation; Gate 1 decision record; report assembly |

**Shared by everyone:** writing your own section of the report, code review for one other workstream, and attending the Gate 1 meeting.

---

## 2. Week-by-week

### Week 1: Stage 0 (Foundations)

- **Pavani:**
  - Ingest one Train Ticket RE2 case end-to-end and time it.
  - Publish the store schema.
- **Adhi:**
  - Write diagnosis schema v1.
  - Write the tool interfaces.
  - Get the agent loop running on one model against Pavani's case.
- **Rohit:**
  - Prototype checks 1 and 3 on Adhi's sample diagnosis.
  - Draft the verdict-record schema.
- **Sonika:**
  - Write the group-split spec (system × service × fault type).
  - Write the metric definitions.
  - Draft the Gate 1 rules and success thresholds, and get team sign-off.
  - Build the harness skeleton.

✅ **Gate 0 (end of week 1):** one case flows from raw data to diagnosis to verdict, and ingestion time per case is known.

### Week 2: Stage 1 (Frontier sweep and pilot)

- **Pavani:**
  - Ingest all of RE2, then RE3.
  - Generate the dev/test split files.
  - Hand the test labels to Sonika only.
- **Adhi:**
  - Freeze the model roster and record versions and prices.
  - Run the frontier sweep on about 60 dev cases.
  - Run each model as an LLM judge too.
- **Rohit:**
  - Build checks 1–3 and the BARO-agreement filter.
  - Run the 30-case BARO-agreement pilot.
- **Sonika:**
  - Code the failure modes on a sample of wrong runs.
  - Compute the sweep metrics and the cost table.

✅ **Gate 1 meeting (end of week 2):** apply the pre-written rules G1a–G1f, decide the main-study models, the check build order and the lead research question. Sonika writes the decision record.

### Weeks 3–4: Stage 2 (Build and tune, dev set only)

- **Pavani:**
  - Optimize the tool query backends.
  - Build the poisoned-log variant (classic injection plus plausible-error payloads).
  - Start the OpenRCA 2.0 adapter if time allows.
- **Adhi:**
  - Finalize the LLM-judge arm (same evidence, tuned prompt, confidence score).
  - Implement first-pass diagnosis sharing across arms.
  - Integrate the second model for RQ3.
- **Rohit:**
  - Build checks 4, 5 and 7, plus the router and retry loop.
  - Build the audit log and replay.
  - Tune thresholds on dev, then freeze them.
- **Sonika:**
  - Finish the harness: all arms, risk–coverage curves, bootstrap CIs.
  - Do a dry run on dev.

✅ **End of week 4:** all parameters frozen. No changes after this point.

### Week 5: Stages 3–4 (Held-out evaluation and robustness)

- **Sonika:** run the held-out test **once**, for all Must arms.
- **Rohit:** run the hidden-fault test.
- **Pavani and Sonika:** run the poisoning evaluation.
- **Adhi:** analyse cost and latency for RQ3; complete the DiagGuard-prompt and sanitization arms if time allows.

### Week 6: Stage 5 (Package and report)

- **Rohit and Pavani:** package, tests, README, replay script.
- **Adhi:** documentation for the diagnosis schema and the enterprise roadmap section.
- **Sonika:** assemble the report; everyone writes their own section.

### Stage E: Showing the gap (Could; Adhi, alongside the stages above)

- **Adhi:** all of Stage E (PROJECT_PLAN section 3): the motivating case (E.1) now; the headline view per model (E.2)
  and the agent-agnostic view (E.4) once the sweep and the prototype verdicts exist; the verification card (E.3) once
  the audit log is in (2.4). It reads the other workstreams' records and changes none of their code.
- **Everyone:** E.5 (a frontier spot-check) is a proposal for the team to decide, not an assignment.
- Stage E is cut first if we fall behind, then Stage 4. It has no hours of its own: it comes out of
  slack only.

---

## 3. Interfaces (agree in week 1, then do not change without telling everyone)

| Interface | Owner | Used by |
|---|---|---|
| Evidence store schema (tables, evidence IDs, trust tags) | Pavani | Adhi, Rohit |
| Tool API (`query_metrics`, `search_logs`, `get_trace_path`, `get_recent_changes`) | Adhi (interface), Pavani (backend) | Agent, Rohit |
| Diagnosis JSON schema (versioned) | Adhi | Rohit, Sonika |
| Verdict record (verdict, per-check results, missing evidence, versions) | Rohit | Sonika |
| Split files and sealed labels | Pavani creates, Sonika holds | Sonika only |

---

## 4. Team rules

1. **Test set is sealed.** Only Sonika touches the test labels. All tuning happens on dev.
2. **Gate 1 rules are written before the sweep runs.** We follow them even if we don't like the outcome.
3. **Log every API call's cost.** Adhi keeps the running total against our budget of `[NEEDS: budget]`.
4. **Scope cuts go in this order** if we fall behind: OpenRCA 2.0, then the DiagGuard and sanitization arms, then the second model, then RE3. Never cut the Must tier.
5. **Weekly sync** `[NEEDS: day/time]`. Each owner reports three things: done, blocked, and next.

---

## 5. Open items before we start

- [ ] Confirm hours per person. (Deadline decided in D15.)
- [ ] Confirm the API budget.
- [ ] Set the success thresholds (coverage target, precision margin, poisoning threshold).
- [ ] Confirm or swap owners based on skills.
- [ ] Pick the weekly sync time.
