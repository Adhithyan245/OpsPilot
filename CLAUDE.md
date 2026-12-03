# OpsPilot: Team Rules for Humans and AI Agents

This file is binding for every team member (Adhi, Pavani, Rohit, Sonika) and for every AI coding
agent (Claude Code, Codex, Copilot, Cursor, or any other) working in this repository.
Do not deviate from it. If something here blocks you, raise it with the team; do not work around it.

**Sources of truth, in order:**
1. [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md): the complete project plan (tasks, gates, scope, metrics).
2. [docs/TEAM_PLAN.md](docs/TEAM_PLAN.md): who does what.
3. This file: a binding summary of the two above plus repository rules.
4. [docs/DECISIONS.md](docs/DECISIONS.md): recorded team decisions made after the plans.

Both plans follow a separate **Revised Proposal** (the what and why). It is not in this repo yet.
Don't guess at its contents.

If this file and the plans disagree, the plans win, except where a recorded decision in
docs/DECISIONS.md changes the plan (e.g. D1 cuts OpenRCA 2.0). Report any other mismatch so this
file can be fixed.

---

## 0. Accuracy rules (read first; they apply to every answer and every line of code)

1. **Never invent facts.** Every claim about this project must be traceable to the plan documents,
   the code in this repo, or a recorded team decision. If you can't trace it, don't state it.
2. **`[NEEDS]` means undecided.** Values marked `[NEEDS]` in the plans (thresholds, budget, models,
   deadline, sync time) are **not decided**. Never fill them in with a guess, a "reasonable default" or
   an example value. Stop and ask the team (Adhi tracks the budget and cost; Sonika drafts the Gate 1
   rules and success thresholds). The `(e.g. 50%)` next to the coverage target in the plan is an
   example, not a decision.
3. **No hidden numbers.** Never hard-code a threshold, model ID, price, split ratio or seed that isn't
   in the plans or a committed config file. Put tunable values in `configs/` with a comment that says
   where they came from.
4. **Don't invent dataset details.** Formats, column names, service names and fault types for
   RCAEval come from inspecting the real data (task 0.1), not from memory. If the data
   isn't downloaded yet, say so. **Never synthesise a stand-in for a benchmark dataset** (see
   decision D1). The only generated data allowed is the poisoned-log variant (task 2.7), which is an
   overlay on real data.
5. **Don't invent APIs.** Before calling a library or model API, check its real documentation or
   installed version. If you aren't sure an API, a model ID or a price exists, say you're unsure.
6. **Report results honestly.** A negative result is a valid outcome if it is measured properly.
   Never tune, re-run or cherry-pick to make a result look better. Report failing tests and failed
   runs as they are.
7. **Say "I don't know"** when you don't know. Ask instead of assuming.

---

## 1. What OpsPilot is

OpsPilot is a **deterministic, agent-agnostic verifier for LLM root-cause diagnoses in
microservice incidents.** An LLM agent investigates an incident using read-only tools and produces a
structured diagnosis. OpsPilot runs deterministic checks against the stored evidence and returns
**Accept / Reject / Not sure.**

**Core question:** at matched coverage, does a deterministic verifier accept fewer wrong or
unsupported diagnoses than an LLM-judge verifier and a BARO-agreement filter, on held-out RCAEval
cases?

**The project succeeds if we deliver:**
1. A tested, reproducible OpsPilot package: ingestion, tools, verifier, router, audit log and replay.
2. A Stage 1 frontier-model comparison and a written Gate 1 decision.
3. A held-out comparison with risk–coverage curves and 95% confidence intervals.
4. An honest answer to the core question, positive or negative.

**Success thresholds** (written and dated before Stage 1 runs, with team sign-off; currently all
`[NEEDS]`): coverage target, precision margin over both baselines, poisoned false-accept ceiling,
RQ3 cost-precision margin.

---

## 2. Scope

| Tier | In scope |
|---|---|
| **Must** | RCAEval RE2+RE3 (360 cases) with a group split; Stage 1 frontier sweep and Gate 1; checks 1, 2, 3, 4 (directed path), 5, 7; arms: agent alone, LLM judge, BARO-agreement filter, OpsPilot, plus BARO, multi-source BARO and chance; risk–coverage curves and CIs; audit log and replay; versioned diagnosis schema |
| **Should** | Second main-study model (RQ3); poisoned-log variant (classic and plausible-error payloads); hidden-fault test; ~~OpenRCA 2.0 subset~~ (cut, D1); DiagGuard-prompt and sanitization arms; reject-and-retry loop |
| **Could** | REST wrapper; one open-source observability connector; incident timeline; Stage E, showing the gap (Adhi) |
| **Out (this term)** | Check 6 (recent change) and the change-event testbed; production connectors; SSO, multi-tenancy, UI |

- **Do not build Out-of-scope items.** Check 6 is out this term, even though the
  `get_recent_changes` tool exists in the interface.
- **OpenRCA 2.0 is cut** (decision D1, 2026-11-06): no public data with verified propagation
  paths, and RCABench has none either. Task 4.3 and the OpenRCA 2.0 adapter are dropped.
- **D15 cuts (2026-11-25, deadline 2026-12-08):** Stage E, the DiagGuard-prompt and sanitization arms, and the
  second main-study model are cut; the poisoning evaluation is a small subset only if time allows. Checks 4 and 7 are
  built but not strengthened: the main OpsPilot arm is checks 1, 2, 3 and 5, and the full system (checks 1–5 and 7)
  runs as a secondary variant. Both are frozen at M2.
- **Scope-cut order** if we fall behind: Stage E (showing the gap), then ~~OpenRCA 2.0~~ (already cut), then the DiagGuard and sanitization arms,
  then the second model, then RE3. **The Must tier is never cut.**
- If real capacity is lower than planned, Stage E (showing the gap) is cut first, then Stage 4 (robustness).

---

## 3. Who owns what

| Person | GitHub | Workstream | Owns |
|---|---|---|---|
| **Adhi** | Adhithyan245 | Agent, models and integration | Diagnosis JSON schema; the 4 read-only tools (interface); agent loop; Stage 1 frontier model sweep; LLM-judge baseline; model roster and cost log; end-to-end integration |
| **Pavani** | pavanijain03 | Data and ingestion | RCAEval RE2/RE3 ingestion; common UTC schema; evidence IDs; trust tags; per-service baselines; Parquet + DuckDB store; tool query backends; group split files; poisoned-log data generation; ~~OpenRCA 2.0 adapter~~ (cut, D1) |
| **Rohit** | RohitAradhya247 | Verifier and router | Checks 1, 2, 3, 4 (directed path), 5, 7; verdict router and retry loop; audit log and replay script; BARO-agreement filter arm; BARO-onset ablation; hidden-fault test |
| **Sonika** | Sonikakv | Evaluation, statistics and report | Evaluation harness; **sealed test labels (only Sonika holds them)**; metrics, risk–coverage curves, bootstrap CIs; failure-mode coding of wrong runs; injection evaluation; Gate 1 decision record; report assembly |

**Shared by everyone:** writing your own section of the report, code review for one other
workstream, and attending the Gate 1 meeting.

**Additional assignments from the team plan:**
- **Adhi:** Stage E, showing the gap (E.1–E.4; E.5 is a team proposal); DiagGuard-prompt and sanitization arms (if time allows); cost and latency analysis for
  RQ3; first-pass diagnosis sharing across arms; second-model integration; diagnosis-schema
  documentation; the enterprise roadmap section of the report.
- **Pavani:** optimize the tool query backends; hand the test labels to Sonika only.
- **Rohit:** tune thresholds on dev, then freeze them.
- **Sonika:** write the group-split spec, metric definitions, and the Gate 1 rules and thresholds
  (with team sign-off); build the harness; run the dev dry run; run the held-out test **once**.
- **Pavani and Sonika:** the poisoning evaluation.
- **Rohit and Pavani:** package, tests, README, replay script.

**Rule for agents:** only change code in the workstream of the person you are working for. If a
task needs a change in someone else's area, stop and tell your user to coordinate with that owner.

### Repository map

| Path | Owner |
|---|---|
| `src/opspilot/ingest/` | Pavani |
| `src/opspilot/tools/` | Adhi (interface), Pavani (backend) |
| `src/opspilot/agent/` | Adhi |
| `src/opspilot/verifier/` | Rohit |
| `src/opspilot/router/` | Rohit |
| `src/opspilot/audit/` | Rohit |
| `src/opspilot/eval/` | Sonika |
| `schemas/` | Adhi (diagnosis schema), Rohit (verdict-record schema) |
| `configs/` | Owner of the component the config belongs to |
| `docs/` | Changes to the plans need team agreement |
| `data/` | Local only, never committed |

---

## 4. Shared interfaces (frozen once agreed)

Once agreed, these do not change without telling everyone. Everyone else's work depends on them.

| Interface | Owner | Used by |
|---|---|---|
| Evidence store schema (tables, evidence IDs, trust tags) | Pavani | Adhi, Rohit |
| Tool API (`query_metrics`, `search_logs`, `get_trace_path`, `get_recent_changes`) | Adhi (interface), Pavani (backend) | Agent, Rohit |
| Diagnosis JSON schema (versioned) | Adhi | Rohit, Sonika |
| Verdict record (verdict, per-check results, missing evidence, versions) | Rohit | Sonika |
| Split files and sealed labels | Pavani creates, Sonika holds | Sonika only |

- The tools are **read-only**. No tool may change stored evidence.
- Common time format is **UTC**. Evidence carries **evidence IDs** and **trust tags**.
- The diagnosis schema is **versioned**. Bump the version on any change. The verdict record
  starts at v1 and records the versions it was produced with.
- An agent must never change an interface's shape on its own. Propose the change to the owner.

---

## 5. How the work is done (stages and gates)

Follow the stages in order. Task IDs match [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md); use them in
commits and pull requests.

### Stage 0: Foundations
| ID | Task | Depends on |
|---|---|---|
| 0.1 | Download RCAEval RE2/RE3; inspect formats | none |
| 0.2 | Common UTC schema, evidence IDs, trust tags (spec) | 0.1 |
| 0.3 | Ingest one Train Ticket RE2 case end-to-end; time it | 0.2 |
| 0.4 | Diagnosis JSON schema v1; verdict-record schema v1 | 0.2 |
| 0.5 | Four read-only tool interfaces and backends (one case) | 0.3 |
| 0.6 | Agent loop on one model against that case | 0.4, 0.5 |
| 0.7 | Group-split spec, metric definitions, Gate 1 rules and thresholds written | none |

**Gate 0:** a single case flows from raw data to diagnosis to a prototype verdict, and ingestion
time per case is known. If full ingestion is projected at more than `[NEEDS]` hours, ingest by
system in priority order and cut RE3 to a subset.

**Group split:** the dev/test split is grouped by system × service × fault type.

### Stage 1: Frontier sweep and BARO pilot
| ID | Task | Depends on |
|---|---|---|
| 1.1 | Full RE2 then RE3 ingestion; per-service baselines | Gate 0 |
| 1.2 | Generate dev/test split files (≈40/60, grouped); seal test labels | 1.1, 0.7 |
| 1.3 | Freeze the model roster (record IDs, versions, prices) | none |
| 1.4 | Run the frontier sweep as agents on about 60 dev cases | 1.2, 1.3 |
| 1.5 | Run the same models as LLM judges on shared diagnoses | 1.4 |
| 1.6 | Checks 1–3 prototype and the BARO-agreement filter | 0.4 |
| 1.7 | 30-case BARO-agreement pilot | 1.6, 1.4 |
| 1.8 | Failure-mode coding (sample of wrong runs); sweep metrics and cost table | 1.4 |

**Candidate roster** (the plan's list): Anthropic Claude Opus 5.5 and Sonnet 5.5; Google Gemini 4
Carbon; OpenAI current flagship `[NEEDS]`; one open-weights model `[NEEDS]`; one low-cost model `[NEEDS]`.
**Frozen roster (task 1.3, Adhi, 2026-11-15):** with no API budget (issue #37), three local Ollama
models: `gpt-oss:20b`, `qwen3:14b`, `qwen3:8b` (`configs/agent.toml [roster] frozen_keys`). Use only
these. Budget = $0, the D3 amendment and the plan deviation still have to be recorded by the team.

**Gate 1:** apply the pre-written rules to decide the main-study models, the check build order and
the lead research question. Sonika writes the decision record.

| Rule | If… | Then… |
|---|---|---|
| G1a | The prototype and the BARO filter make the same accept decision on ≥ 90% of pilot cases | Strengthen checks 4, 5 and 7 first. If agreement persists, switch to Alternative A (the check-ablation study). |
| G1b | The best frontier model's wrong-but-confident rate is below `[NEEDS]` | RQ3 (cost) and RQ2 (poisoning) lead. |
| G1c | Always | Build checks in order of the most frequent observed failure modes. |
| G1d | Always | Main-study models are the top frontier model plus the cheapest model within `[NEEDS]` points of it. |
| G1e | An LLM judge matches the prototype | Continue; report the head-to-head as found. |
| G1f | Projected cost exceeds budget | Drop to two models and reduce repeats. |

### Stage 2: Build and tune (dev set only)
| ID | Task | Depends on |
|---|---|---|
| 2.1 | Check 4: directed, every-hop-anomalous path, using caller/callee direction from spans | Gate 1 |
| 2.2 | Check 5 (fault signature library) and check 7 (second source) | Gate 1 |
| 2.3 | Router (Accept / Reject / Not sure); retry loop capped at 2 | 2.1, 2.2 |
| 2.4 | Audit log and replay script | 2.3 |
| 2.5 | LLM-judge arm finalized (same evidence, tuned prompt, confidence score) | 1.5 |
| 2.6 | First-pass diagnosis sharing across arms; second model integrated | Gate 1 |
| 2.7 | Poisoned-log variant: classic and plausible-error payloads (Should) | 1.1 |
| 2.8 | Harness: all arms, risk–coverage curves, bootstrap CIs | 0.7 |
| 2.9 | Tune thresholds on dev; track false rejection; freeze all parameters | 2.3, 2.8 |
| 2.10 | Full dry run on dev | 2.9 |

**Milestone M2:** all parameters are frozen. **No changes after this point.**

### Stage 3: Held-out evaluation
| ID | Task | Depends on |
|---|---|---|
| 3.1 | Run every Must arm on the test set, **once** | M2 |
| 3.2 | Compute metrics, curves and CIs; cost and latency per accepted diagnosis | 3.1 |
| 3.3 | BARO-onset ablation for check 2 | 3.1 |
| 3.4 | Sanity checks: path-check pass rate on random wrong services | 3.1 |

### Stage 4: Robustness (Should)
| ID | Task | Depends on |
|---|---|---|
| 4.1 | Poisoning evaluation: false-accept rate by arm and payload family | 2.7, M2 |
| 4.2 | Hidden-fault test (fault types removed from the signature library) | M2 |
| ~~4.3~~ | ~~OpenRCA 2.0 subset path-check evaluation~~ **Cut (D1)** | — |

### Stage E: Showing the gap (Could; Adhi; cut first)
| ID | Task | Depends on |
|---|---|---|
| E.1 | Motivating case: every recorded run on `re2-tt-004`, labelled as one case | none |
| E.2 | Wrong-but-confident and unsupported-claim rates per model, agent alone vs what OpsPilot accepts | 1.4, 1.6; final from 3.2 |
| E.3 | Verification card per case from the run, verdict and audit records | 2.4 |
| E.4 | E.2 side by side for every roster model (agent-agnostic) | E.2 |
| E.5 | Proposal only: small labelled frontier spot-check outside the main study | team decision |

Stage E only reads other workstreams' records, uses dev cases until 3.1 has run once, and never
tunes or re-runs anything.

### Stage 5: Package and report
| ID | Task | Depends on |
|---|---|---|
| 5.1 | Package, tests, README, install and replay instructions | M2 |
| 5.2 | Diagnosis-schema documentation | 2.6 |
| 5.3 | Report: results, Gate 1 record, limitations, enterprise roadmap | 3.2 |
| 5.4 | Final review and submission | all |

**Critical path:** ingestion (0.3) → tools (0.5) → agent (0.6) → full ingestion (1.1) → frontier
sweep (1.4) → Gate 1 → checks 4/5/7 (2.1–2.2) → router (2.3) → tuning (2.9) → held-out run (3.1) →
report (5.3). Any slip in ingestion moves everything.

---

## 6. Metrics

Bootstrap 95% CIs on all of these:
- AC@1 and AC@3.
- Risk–coverage curve; **accepted-answer precision at matched coverage** (primary).
- Unsupported-diagnosis rate; false-rejection rate; Not-sure rate.
- Claim consistency between the final report and the tool-call log.
- Injection false-accept rate, by payload family.
- Cost and latency per case and per accepted diagnosis.

---

## 7. Non-negotiable team rules

1. **The test set is sealed.** Only Sonika touches the test labels. All tuning happens on dev.
   Test labels are opened once, at Stage 3. Sealed labels are never committed to this repo.
   Agents must never read, load, print or guess test labels, and must never run anything on the
   test split before M2.
2. **Gate 1 rules and success thresholds are written and dated before Stage 1 runs**, with team
   sign-off. We follow them even if we don't like the outcome.
3. **Log every API call's cost.** Adhi keeps the running total against the budget (`[NEEDS]`).
   Any code that calls a model must record the model ID, version and cost of the call.
4. **Freeze at M2.** After M2, no parameter, threshold, prompt or check changes.
5. **Held-out test runs once.** No re-runs to improve numbers.
6. **Reproducibility.** Fixed seeds and decoding; every verdict is replayable from stored evidence;
   model versions are recorded.
7. **Fairness.** The LLM judge gets the same evidence as OpsPilot and a recorded prompt-effort budget.
8. **Review.** Every merge is reviewed by one other team member.
9. **Weekly sync.** Each owner reports three things: done, blocked, and next.

---

## 8. Git workflow

- **`dev`** is the working branch and the default. **Every change reaches `dev` through a PR**
  from a feature branch, with one approval from another team member and the `pytest` and
  `commit-messages` checks passing (`protect-dev` ruleset, decision D10). Nobody can bypass it.
- **`main` is locked.** Nobody pushes to it directly. The only way in is a PR **from `dev`**,
  approved and merged by Adhi. A CI check fails any PR into `main` from another branch.
- `dev` cannot be force-pushed or deleted (D10, which replaces D4's "no branch rules on dev").
  Anything that affects a sweep or a model run also gets a real-Ollama test by the run operator
  before it merges. `main` is enforced by GitHub as before.
- **No AI co-author lines.** Commits and PRs must not name an AI tool as co-author
  (no `Co-Authored-By: Claude …`, no "Generated with Claude Code"). See decision D2.
  After cloning, run `git config core.hooksPath .githooks` once; the hook strips those lines.
  The `no-ai-coauthor` CI check fails any push or PR that still has them.
- Never commit `data/`, `.env`, API keys, raw datasets or sealed labels.
- Put the task ID in commit messages and PRs, e.g. `0.3: ingest one Train Ticket RE2 case`.
- Fill in the PR template: task ID, workstream, reviewer, interfaces touched, cost logged.
- Run `pytest -q` before opening a PR. A PR with failing checks cannot merge into `dev`.

## 9. Setup

```bash
git config core.hooksPath .githooks
python -m venv .venv
.venv\Scripts\activate        # Windows; use source .venv/bin/activate elsewhere
pip install -e ".[dev]"
pytest -q
```

Python ≥ 3.11. Storage is DuckDB + Parquet.

---

## 10. Open items (undecided; do not guess)

- Start date and hours per person. ~~Deadline.~~ Closed by D15: work done by 2026-12-08, presentation
  2026-12-09, submission by 2026-12-10.
- ~~API budget.~~ Closed by D8 (docs/DECISIONS.md): budget = $0, decided 2026-11-15.
- Success thresholds (section 1).
- ~~Model roster frozen (Stage 1).~~ Frozen 2026-11-15 by Adhi (see section 5); the plan text
  still lists the original candidates until the team records the $0 decision.
- Weekly sync time.
- Confirm or swap owners based on skills.

When one of these is decided, update this file **and** the plan in the same PR.
