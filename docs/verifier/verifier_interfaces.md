# Verifier interfaces: what the verifier reads, and what the plan defines

**Owner:** Rohit (verifier and router workstream). **Status:** mapping only; no verifier code yet.
**Written:** 2026-11-08, against `dev` at commit `b099319`.

This page maps every interface the verifier depends on: the diagnosis schema (Adhi), the tool API
(Adhi's interface over Pavani's backend) and the evidence store (Pavani). It also lists what the
plans say about the verifier's own checks and where the plans leave gaps.

**Sources of truth.** Definitions come from [docs/PROJECT_PLAN.md](../PROJECT_PLAN.md) and
[docs/TEAM_PLAN.md](../TEAM_PLAN.md) only, each with a section citation. Where the plans are
silent, section 6 lists it as an open question. Under decision V1 (amended, in
[HANDOFF_verifier.md](HANDOFF_verifier.md)), the proposal's descriptions of checks 1, 2, 3, 5 and 7
are collected separately as a **DRAFT for team confirmation** in
[check_definitions_draft.md](check_definitions_draft.md). This page uses only the plans.

Everything in sections 1–4 was checked against the code on `dev`. The examples in section 2 come
from real calls on dev case `re2-tt-004`.

---

## 1. Diagnosis JSON schema (owner: Adhi)

| Item | Value |
|---|---|
| Schema file | [schemas/diagnosis.v1.json](../../schemas/diagnosis.v1.json) (JSON Schema draft 2020-12) |
| Version | `"1.0.0"` (`schema_version` is a `const`; `SCHEMA_VERSION` in `src/opspilot/agent/diagnosis.py`) |
| Human doc | [docs/agent/DIAGNOSIS_SCHEMA.md](../agent/DIAGNOSIS_SCHEMA.md) |
| Validator | `opspilot.agent.diagnosis.validate_diagnosis(diag, case_id=None, known_services=None) -> list[str]` (empty list = valid) |
| Helper | `opspilot.agent.diagnosis.cited_evidence_ids(diag) -> list[str]` (every cited ID, in order, no duplicates) |

### Top level (`additionalProperties: false`)

| Field | Type | Required | Notes |
|---|---|---|---|
| `schema_version` | string, const `"1.0.0"` | yes | |
| `case_id` | string, minLength 1 | yes | Must match the run's case |
| `root_cause` | `candidate` | yes | The single answer (AC@1) |
| `ranked_candidates` | array of `candidate`, 1–3 items | yes | Entry 0 must equal `root_cause`, confidence included; sorted by confidence, highest first; no duplicate (service, fault_type) pairs (semantic rules) |
| `claims` | array of `claim`, ≥ 1 item | yes | |
| `summary` | string, minLength 1 | yes | Free text; nothing should depend on it |
| `produced_by` | object | no | Filled by the harness, never the model: `model_id` (string), `provider` (string), `agent_version` (string), `run_id` (string), `attempt` (integer ≥ 1; 1 = first pass) |

### `candidate` (`additionalProperties: false`)

| Field | Type | Required | Notes |
|---|---|---|---|
| `service` | string, minLength 1 | yes | Must be in the case's observed `services` (semantic rule) |
| `fault_type` | string, minLength 1 | yes | Must be in `configs/agent.toml [fault_types] allowed`: `cpu, mem, disk, delay, loss, socket, f1, f2, f3, f4, f5, unknown` |
| `confidence` | number in [0, 1] | yes | |

### `claim` (`additionalProperties: false`)

| Field | Type | Required | Notes |
|---|---|---|---|
| `claim_id` | string matching `^c[0-9]+$` | yes | Unique within the diagnosis |
| `type` | enum: `anomaly`, `propagation_path`, `fault_signature`, `log_evidence`, `recent_change`, `other` | yes | |
| `service` | string, minLength 1 | yes | Must be an observed service |
| `statement` | string, minLength 1 | yes | Free text, one sentence |
| `evidence_ids` | array of `evidence_id`, ≥ 1 item | yes | Pattern `^[A-Za-z0-9._-]+/[A-Z]/[0-9]+$`; must start with `<case_id>/` (semantic rule) |
| `signal` | string | no | Metric or signal name (anomaly and fault_signature claims) |
| `onset_ts` | string, `date-time` | no | Must be ISO-8601 **with a timezone** (semantic rule; the jsonschema format check alone does nothing) |
| `path` | array of string, ≥ 2 items | only for `propagation_path` | Services in order, **from root cause to symptom**; each must be observed |

### What the harness already rejects, and what it leaves to the verifier

The agent harness makes the model resubmit (up to 3 tries) on schema errors and the semantic rules
above. It does **not** check whether evidence supports a claim. It also does **not** reject cited
evidence IDs that no tool returned. Those are listed in the run record as
`cited_but_unseen_evidence_ids` (`src/opspilot/agent/loop.py`).

### Where the verifier gets diagnoses

`run_agent()` returns a run record (JSON); the sweep saves one per model and case under
`data/runs/<sweep_id>/<model_key>/<case_id>.json`. Fields the verifier will use:

| Run-record field | Use |
|---|---|
| `diagnosis` | The diagnosis (null unless `status == "submitted"`) |
| `status` | One of `submitted, invalid_submission, no_submission, refusal, max_tokens, turn_limit, api_error, cost_limit` |
| `tool_calls[]` | `{tool, args, ok, evidence_ids, error}` per call: which evidence the agent actually retrieved |
| `cited_but_unseen_evidence_ids` | Cited IDs that no tool call returned |
| `run_id`, `attempt`, `model_id`, `agent_version`, `interface_version`, `diagnosis_schema_version` | Versions to copy into the verdict record |

`opspilot.agent.sweep.load_diagnoses(sweep_dir, model_key=None)` loads the stored first-pass
diagnoses (task 2.6 sharing). The backend also logs every tool call to
`data/store/tool_calls/<run_id>.jsonl`, with returned evidence IDs and a SHA-256 of each result.

---

## 2. Tool API (interface: Adhi; backend: Pavani)

| Item | Value |
|---|---|
| Interface | `src/opspilot/tools/interface.py`, `INTERFACE_VERSION = "1.0.0"` |
| Backend | `src/opspilot/tools/backend.py`, class `EvidenceTools(store=None, run_id=None, log_calls=True, poison_dir=None)` |
| Read-only | Yes. Nothing in either module writes to the store (only the tool-call log) |

There are two layers:
- **`CaseTools(backend, case_id)`** is what the model sees. It binds one case (the model never passes
  `case_id`), validates arguments against `TOOL_SPECS`, refuses results over 60,000 characters
  instead of truncating them, and records each call. `CaseTools.call(name, args) -> (text, is_error)`.
- **`EvidenceTools`** is the backend. The verifier can call it directly. All methods return a `dict`.

### The four tools (backend signatures)

| Tool | Signature | Returns |
|---|---|---|
| `query_metrics` | `query_metrics(case_id, service, metric=None, start=None, end=None, max_points=60)` (default from `configs/agent.toml [tools] max_points_default`) | `{points: [{evidence_id, ts, entity, metric, value}], baseline: [{evidence_id, entity, metric, window_start, window_end, n, mean, std, median, mad, p05, p95, min, max}], n_series}`. `metric` is a SQL LIKE pattern. Long series are thinned by stride; every point is a real reading. |
| `search_logs` | `search_logs(case_id, query=None, service=None, level=None, start=None, end=None, limit=50, group_by_template=False)` | Default: `{records: [{evidence_id, ts, service, level, level_source, template_id, message, req_path, error, _untrusted}], total_matches}`. Grouped: `{templates: [{service, template_id, template, count, first_ts, last_ts, sample_evidence_ids, levels, _untrusted}]}`. `query` is a case-insensitive regex. |
| `get_trace_path` | `get_trace_path(case_id, source=None, target=None, trace_id=None, include_shared_host=True, max_hops=6)` | `trace_id`: `{spans: [...]}`. `source`+`target`: `{paths: [{services, hops, direction, edge_types, evidence_ids}], edges}`. `source` only: `{edges}` touching it. Nothing: `{edges}` (all). |
| `get_recent_changes` | `get_recent_changes(case_id, start=None, end=None, service=None)` | `{events: [], note}`. Always empty: RCAEval has no change events, and check 6 is out of scope. |

Interface-level differences from the backend:
- `query_metrics` **without** `metric` returns `list_metrics(case_id, entity=service)`, i.e.
  `{series: [{entity, entity_type, metric, n}]}`, not readings.
- The model-facing tool limits come from `configs/agent.toml [tools]`: `max_points` 10–1000, logs
  `limit` ≤ 200, `max_hops` ≤ 10.

Backend extras (not agent tools):
- `get_alert(case_id) -> {alert: {...evidence_id}, case: {...}}`: what the agent is given at the start.
- `list_metrics(case_id, entity=None)`.
- **`get_evidence(evidence_ids) -> {id: record | None}`**: resolves IDs to stored rows (adds `_table`).
  Unknown IDs, or unknown KINDs, map to `None`. It is not logged as a tool call. This is the
  verifier's main entry point for re-reading raw evidence.
- `opspilot.tools.backend.evidence_ids(result)` lists every evidence ID in a tool result.

**How `get_trace_path` treats direction:** call and entry_call edges are directed (`src` = caller,
`dst` = callee); shared_host edges are undirected. With `source`+`target` it searches call-only paths
in **both** orientations, then adds paths that need a shared-host hop. It sorts by number of
shared-host hops, then length. The verifier should not reuse this ranking for check 4; see 6.B.

### Calling them on a dev case (verified on `re2-tt-004`)

```python
from opspilot.tools.backend import EvidenceTools
t = EvidenceTools(run_id="rohit-dev", log_calls=False)   # log_calls=False: don't write tool_calls/
C = "re2-tt-004"                                          # dev split, Train Ticket, RE2
t.get_alert(C)["alert"]
# {'alert_ts': '2024-01-23T04:48:01+00:00', 'symptom_service': 'ts-ui-dashboard',
#  'source': 'inject_time+entry_service', 'evidence_id': 're2-tt-004/A/0', ...}
t.query_metrics(C, "ts-route-service", metric="%cpu%", max_points=20)
# points: [{'evidence_id': 're2-tt-004/M/1538205', 'ts': ..., 'metric': 'container-cpu-system-seconds-total', 'value': 0.4997...}]
# baseline: [{'evidence_id': 're2-tt-004/B/1160', 'n': 691, 'mean': 0.539, 'p95': 0.631, ...}]
t.search_logs(C, query="error", group_by_template=True, limit=5)
t.get_trace_path(C, source="ts-ui-dashboard", target="ts-route-service")
# paths: [{'services': ['ts-ui-dashboard', 'ts-travel-service', 'ts-route-service'],
#          'edge_types': ['entry_call', 'call'], 'evidence_ids': ['re2-tt-004/E/67', 're2-tt-004/E/46']}]
t.get_recent_changes(C)          # {'events': [], 'note': 'No change events recorded ...'}
t.get_evidence([f"{C}/M/5", f"{C}/E/1"])
```

---

## 3. Evidence store (owner: Pavani)

Full reference: [docs/data/STORE_SCHEMA.md](../data/STORE_SCHEMA.md) (store schema v1.0.0).
Source of truth in code: `src/opspilot/ingest/schema.py` (`TABLES`, `KIND_TO_TABLE`, `untrusted_fields`).

- **Layout:** `data/store/<table>/case_id=<id>/data.parquet` (zstd, Hive-partitioned by case), opened
  with `opspilot.ingest.store.connect()`, which returns a DuckDB connection with one view per table.
- **Time:** every timestamp is `TIMESTAMPTZ`, UTC, microsecond precision.
- **Evidence ID:** `<case_id>/<KIND>/<seq>`, where `seq` is unique within a case and table.
- **Labels are never in the store.** Dev labels are in `labels/dev_labels.csv`. Test labels are sealed with Sonika.
- **Baseline window:** `[data_start, alert_ts − 30 s]`; rate signals use 10 s bins (`configs/ingest.toml [baseline]`, Pavani's choice, team to confirm).

### Tables, KINDs and columns

| KIND | Table | Columns (trust tag) |
|---|---|---|
| — | `cases` | case_id (meta), dataset (meta: RE2/RE3), system (meta: OB/SS/TT), data_start, data_end, alert_ts, symptom_service (trusted), baseline_start, baseline_end (derived), has_metrics, has_logs, has_traces (meta), services VARCHAR[] (trusted), schema_version (meta) |
| `A` | `alerts` | case_id, seq (meta), alert_ts (trusted, = RCAEval inject time), symptom_service (trusted, = system entry service), source (meta) |
| `M` | `metrics` | case_id, seq (meta), ts, entity, entity_type (`service`/`node`), metric, value (all trusted); 1 s resolution |
| `K` | `simple_metrics` | case_id, seq (meta), ts, entity, metric (`cpu, mem, diskio, socket, latency-50, latency-90, error, workload`), value (trusted). Marked "used by BARO" |
| `L` | `logs` | case_id, seq (meta), ts, service, pod, node (trusted); **level** (untrusted unless `level_source='structured'`), level_source (meta), **template_id, template, message, req_path, error (untrusted)** |
| `S` | `spans` | case_id, seq (meta), ts, trace_id, span_id, parent_span_id, service, operation, method, duration_us, status_code (trusted), is_error (derived) |
| `E` | `call_graph` | case_id, seq, edge_type (`call`/`entry_call`/`shared_host`), trust (meta); src, dst, host (trusted); n_calls, n_errors, p50_duration_us, first_seen, last_seen (derived) |
| `H` | `hosts` | case_id, seq, source (meta); service, pod, node (trusted) |
| `B` | `baselines` | case_id, seq, signal_type (`metric, log_rate, log_error_rate, span_latency_us, span_error_rate`), signal (meta); entity (trusted); window_start, window_end, n, mean, std, median, mad, p05, p95, min, max (derived) |
| `C` | `changes` | case_id, seq (meta), ts, service, change_type (trusted), description (untrusted). Empty for RCAEval |

### Trust tags (view `field_trust`: table_name, column_name, type, trust, description)

| Tag | Meaning (from `schema.py`) |
|---|---|
| `trusted` | System-written; may be used as proof |
| `untrusted` | User-influenced text or anything derived from it; never the sole proof of a claim |
| `derived` | Computed by ingestion from trusted fields only |
| `reference` | Static knowledge not observed in the case |
| `meta` | Identifiers and bookkeeping |

Every record a tool returns that has untrusted fields carries an `_untrusted` list naming them.

### Source coverage that matters for the verifier

- **Sock Shop (RE2-SS, RE3-SS) has no traces**, so it has no `call`/`entry_call` edges, only
  `shared_host` edges (STORE_SCHEMA "Source coverage").
- **Train Ticket's gateway is not traced**, so root spans are attributed to it as `entry_call` edges.
- Observed in `re2-tt-004`: 55 `call`, 14 `entry_call` and **739 `shared_host`** edges; 1,719 baseline
  rows (1,575 metric, 45 log_rate, 45 log_error_rate, 27 span_latency_us, 27 span_error_rate);
  69 entries in `services`.

---

## 4. Loading one dev case end-to-end and getting a diagnosis

Prerequisites: Python ≥ 3.11, the RCAEval zip for the case's system, and Anthropic credentials
(`ANTHROPIC_API_KEY`, or an `ant auth login` profile) for the model step.

```bash
# 1. Install (once)
git config core.hooksPath .githooks
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]" && pytest -q

# 2. Ingest one dev case (free, ~10 s). Zips stay zipped; OPSPILOT_RAW_DIR points at them.
OPSPILOT_RAW_DIR=~/Downloads python -m opspilot.ingest ingest --case-id re2-tt-004 --workers 1

# 3. One-case list for the runner (any CSV with a case_id column; data/ is git-ignored)
printf 'case_id\nre2-tt-004\n' > data/one_case.csv

# 4. Run the agent on that case: PAID API CALL. Roster isn't frozen, so --allow-unfrozen is required.
#    --max-cost-usd is required; the value is the caller's choice (the API budget is [NEEDS]).
python -m opspilot.agent sweep --models sonnet-5.5 --cases data/one_case.csv \
    --max-cost-usd <limit> --allow-unfrozen --out data/runs/rohit-smoke

# 5. The run record (diagnosis + tool calls + cost) is at:
#    data/runs/rohit-smoke/sonnet-5.5/re2-tt-004.json
python -m opspilot.agent costs --log data/runs/rohit-smoke/cost_log.jsonl
```

Guards the runner enforces: only `splits/dev.csv` cases run (allowlist, fail-closed; there is no
override); the roster must be frozen or `--allow-unfrozen` given; models without a full price are
refused; spend is checked after every request.

From Python, the same step is `opspilot.agent.loop.run_agent(case_id, backend=EvidenceTools(run_id=rid), spec=config.MODELS["sonnet-5.5"], run_id=rid, max_cost_usd=...)`.

Then load it for the verifier:

```python
import json
rec = json.load(open("data/runs/rohit-smoke/sonnet-5.5/re2-tt-004.json"))
diag = rec["diagnosis"]                         # None unless rec["status"] == "submitted"
seen = {e for c in rec["tool_calls"] for e in c["evidence_ids"]}
t.get_evidence(cited_evidence_ids(diag))        # re-read every cited record from the store
```

Do not use `re2-tt-001` (Pavani's task 0.3 case): it later fell in the **test** split.

---

## 5. Definitions from the plans

Citations: **PP** = docs/PROJECT_PLAN.md, **TP** = docs/TEAM_PLAN.md, **CM** = CLAUDE.md. Quotes are
verbatim. This is everything the plans say, and the plans say very little. See section 6.

### Checks

| Check | What the plans say | Where |
|---|---|---|
| Set in scope | "checks 1, 2, 3, 4 (directed path), 5, 7" are Must. "Check 6 (recent change)" is Out this term. | PP §2 Scope |
| 1 | Named only. Built in Stage 1 as part of "Checks 1–3 prototype". Week 1: "Prototype checks 1 and 3 on Adhi's sample diagnosis." | PP §3 task 1.6; TP §2 Week 1 |
| 2 | Named only, plus: there is a "BARO-onset ablation for check 2" (Stage 3), and the risk register lists "decoupled check 2" as a mitigation for "OpsPilot only reproduces BARO". | PP §3 tasks 1.6, 3.3; PP §7 |
| 3 | Named only. Part of "Checks 1–3 prototype"; prototyped in week 1. | PP §3 task 1.6; TP §2 Week 1 |
| 4 | "directed, every-hop-anomalous path, using caller/callee direction from spans." Risk "Path check vacuous": mitigation "Directed every-hop definition; random-service control", trigger "Random wrong services pass > `[NEEDS]`". Stage 3 sanity check: "path-check pass rate on random wrong services". | PP §3 task 2.1; PP §7; PP §3 task 3.4 |
| 5 | "fault signature library". Hidden-fault test: "fault types removed from the signature library". | PP §3 tasks 2.2, 4.2 |
| 7 | "second source". | PP §3 task 2.2 |
| Build order | Checks are built "in order of the most frequent observed failure modes" (G1c). If G1a fires: "Strengthen checks 4, 5 and 7 first." | PP §3 Gate 1 |
| Thresholds | "Tune thresholds on dev; track false rejection; freeze all parameters" (task 2.9). Frozen at M2. | PP §3 task 2.9, M2 |

### BARO-agreement filter

| What the plans say | Where |
|---|---|
| An arm in the Must tier: "arms: agent alone, LLM judge, BARO-agreement filter, OpsPilot, plus BARO, multi-source BARO and chance". | PP §2 Scope |
| Core question compares OpsPilot against "an LLM-judge verifier and a BARO-agreement filter". | PP §1 |
| Built with checks 1–3 (task 1.6); "30-case BARO-agreement pilot" (task 1.7). | PP §3 Stage 1 |
| G1a: if "the prototype and the BARO filter make the same accept decision on ≥ 90% of pilot cases", strengthen checks 4, 5, 7; if agreement persists, switch to "Alternative A (the check-ablation study)". | PP §3 Gate 1 |
| Owner: Rohit ("BARO-agreement filter arm; BARO-onset ablation"). | TP §1 |

### Router and verdict

| What the plans say | Where |
|---|---|
| "Router (Accept / Reject / Not sure); retry loop capped at 2". | PP §3 task 2.3 |
| "reject-and-retry loop" is in the **Should** tier. | PP §2 Scope |
| Verdict record contents: "verdict, per-check results, missing evidence, versions". Owner Rohit, used by Sonika. | TP §3; CM §4 |
| "The verdict record starts at v1 and records the versions it was produced with." | CM §4 |
| Verdict-record schema v1 is task 0.4 (with the diagnosis schema); Rohit drafts it in week 1. | PP §3 task 0.4; TP §2 Week 1 |
| Every verdict is "replayable from stored evidence"; audit log and replay script (task 2.4). | PP §8; PP §3 task 2.4 |
| Metrics that depend on verdicts: accepted-answer precision at matched coverage (primary), unsupported-diagnosis, false-rejection and Not-sure rates. | PP §6 |

---

## 6. Missing, unclear or inconsistent

### A. Not defined in the plans: questions for Rohit (please answer; I won't fill these in)

| # | Question | Why it blocks |
|---|---|---|
| Q1 | **What does check 1 test?** The plans give only its number. | Task 1.6; week-1 prototype |
| Q2 | **What does check 2 test, and where does its onset come from by default?** The plans imply BARO onset is one option (task 3.3 "BARO-onset ablation") and that check 2 is "decoupled" from BARO (§7), but don't say what the main version uses. | Task 1.6; G1a depends on how independent check 2 is from BARO |
| Q3 | **What does check 3 test?** Only its number is given. | Task 1.6; week-1 prototype |
| Q4 | **Check 4 details:** (a) "anomalous" by which test (check 2's, or another)? (b) Do `entry_call` edges count as spans-derived caller/callee edges? (c) Are `shared_host` edges excluded, since the plan says "direction from spans"? (d) What should check 4 return for Sock Shop, which has no spans? | Task 2.1; (d) affects 46 of 144 dev cases (note below) |
| Q5 | **Check 5: what is in the fault signature library?** No signatures are given for the six RE2 faults, and RE3 faults are opaque codes `f1`–`f5` with no description in the repo. | Task 2.2; hidden-fault test 4.2 |
| Q6 | **Check 7: what counts as a "second source"?** Different table KIND (metrics vs logs vs spans)? Are `metrics` (M) and `simple_metrics` (K) one source or two? Are `baselines` (B) a separate source, given they're derived from M? Can a log line count, given its message is untrusted? | Task 2.2 |
| Q7 | **BARO-agreement filter:** (a) what is "agreement": BARO's top-1 service equals `root_cause.service`, or a top-k match, or service plus fault type? (b) single-source BARO on `simple_metrics`, or multi-source BARO? (c) which BARO implementation? There is none in the repo. **DRAFT answers (2026-11-09, pending team confirmation):** [baro_filter_plan.md §1](baro_filter_plan.md#1-q7-draft-answers-pending-team-confirmation). **Built 2026-11-10 with these answers as provisional settings in `configs/verifier.toml`** ([baro_filter_plan.md §0](baro_filter_plan.md#0-what-was-built-2026-11-10)); still pending confirmation. | Task 1.6, 1.7 pilot; G1a |
| Q8 | **Router mapping:** how per-check results combine into Accept / Reject / Not sure. When is a failed check "Reject" versus "Not sure" (missing evidence)? **Provisionally answered 2026-11-10 (Rohit, V5):** fail → reject; abstain with missing evidence → not_sure; not-applicable abstain neutral; else accept, needing ≥ 1 pass. Only reject is sent back. See [ROUTER.md](ROUTER.md). | Task 2.3 |
| Q9 | **Retry count:** "capped at 2" = 2 retries (3 attempts), or 2 attempts in total? Adhi's schema doc assumes attempts 2–3 are retries. **Provisionally answered 2026-11-10 (Rohit, V5):** 2 retries = 3 attempts (`[router] max_retries = 2`). | Task 2.3 |
| Q10 | **Risk–coverage curve for OpsPilot:** a three-way verdict gives one operating point, not a curve. What score orders OpsPilot's accepts (e.g. number of checks passed)? This also needs Sonika (metric definitions, task 0.7). **Answered 2026-11-09 (decision V3, HANDOFF_verifier.md):** `score` = number of checks with status `pass`; the harness orders by verdict (accept > not_sure > reject), then score, then `root_cause.confidence`. See VERDICT_RECORD.md. | PP §6 primary metric |
| Q11 | **Thresholds:** tuned on dev at task 2.9. Every threshold goes in a `configs/verifier.toml` with its source, per CLAUDE.md rule 0.3. Confirm that file name. | Task 2.9 |

Note on Q4(d): `splits/dev.csv` has 36 RE2-SS and 10 RE3-SS cases (46 of 144 dev cases), all
without spans.

### B. Plan versus code: things to know or raise with an owner

| # | Finding | Owner |
|---|---|---|
| I1 | **Path direction is reversed relative to calls.** The diagnosis `path` runs "from the root cause to the symptom service"; the symptom is the entry service, which is the *caller*. So a valid path walks `call_graph` edges from `dst` to `src`. Not a bug; check 4 must handle it. | Rohit (note) |
| I2 | **`get_trace_path` is permissive.** It returns paths in both orientations and adds shared-host paths. It suits exploration, but check 4 ("directed") should read `call_graph` directly rather than trust the tool's ranking. | Rohit (note) |
| I3 | **`call_graph` edges carry no time series**, only whole-case aggregates (`n_calls`, `n_errors`, `p50_duration_us`, `first_seen`, `last_seen`). "Every-hop-anomalous" has to be judged on each hop's service signals (spans, metrics, baselines), not on the edge. | Rohit (note) |
| I4 | **Shared-host edges are dense:** 739 versus 69 call/entry_call edges in `re2-tt-004`. Any check that allows shared-host hops will connect almost any pair of services. This is the "path check vacuous" risk in PP §7. | Rohit; ties to Q4(c) |
| I5 | **No structured "cited value" in the diagnosis.** Numbers appear only in the free-text `statement`; claims carry evidence IDs, `signal` and `onset_ts`. If check 1 must compare cited values with stored ones (Q1), the schema may need a field. That would be a v2 change by Adhi. | Adhi, depending on Q1 |
| I6 | **The alert gives the agent the injection time.** `alert_ts` = RCAEval inject time, at the entry service (Pavani's decision 2, team to confirm). Any timing check (Q2, Q3) compares against a known injection time, not an independently detected symptom onset. | Pavani / team |
| I7 | **Resolved:** verdict-record schema v1.0.0 merged in PR #2 (2026-11-09), v1.1.0 in progress; see VERDICT_RECORD.md. *Original finding:* **Verdict-record schema v1 does not exist yet.** Task 0.4 lists it next to the diagnosis schema, and TP week 1 assigns the draft to Rohit. `schemas/` has only `diagnosis.v1.json` and Adhi's `judge_verdict.v1.json` (verdict enum `accept / reject / not_sure`). Sonika's harness needs it. | Rohit (next step) |
| I8 | **Adhi's open request:** DIAGNOSIS_SCHEMA.md asks Rohit to confirm which diagnosis fields each check reads, and notes checks 1 and 3 are undefined. It can't be confirmed until Q1–Q6 are answered. | Rohit → Adhi |
| I9 | **PROJECT_PLAN.md still lists OpenRCA 2.0** (§2 Should, §3 task 4.3, §5 Data). Decision D1 cut it, and CLAUDE.md is updated, but the plan isn't. Changing it needs team agreement. | Team |
| I10 | **`services` includes an entity named `ts`** in `re2-tt-004`, alongside real services. It's not clear whether it is a service. The verifier treats `services` as the valid-service list. | Pavani |
| I11 | **The plans don't define BARO itself or where it comes from** (see Q7). `simple_metrics` is marked "Used by BARO" in the store schema, but no BARO code exists. | Rohit |
| I12 | **Fixed decoding is impossible for the Anthropic models** (`configs/agent.toml [decoding]`). Verdicts are deterministic, but the diagnoses they verify are not; replay must use stored diagnoses, not re-run the agent. | Rohit (task 2.4 design) |

### C. Proposal versus plan (per decision V1, amended)

The proposal PDF differs from the plans in several places. Listed so nobody builds from the PDF
by mistake: it treats OpenRCA 2.0 as a main dataset (cut, D1); it describes seven checks, including
check 6 (out of scope, PP §2); it uses a split stratified by system and fault type (the plan groups
by system × service × fault type, CM §5); it has no BARO-agreement filter, no Gate 1 and no
frontier sweep. Its descriptions of checks 1–7 are **not** used on this page. Where the plans are
silent, they appear as a DRAFT in [check_definitions_draft.md](check_definitions_draft.md), which
also marks where the plan overrides the proposal (check 4: directed, spans only).
