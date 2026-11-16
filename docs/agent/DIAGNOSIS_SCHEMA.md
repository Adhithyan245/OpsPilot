# Diagnosis schema v1.1.0

Owner: Adhi. Consumers: Rohit (verifier), Sonika (evaluation). This is a shared interface
(CLAUDE.md section 4): do not change it without telling everyone, and bump the version on any change.

- Machine-readable schema: [schemas/diagnosis.v1.json](../../schemas/diagnosis.v1.json)
- Validation: `opspilot.agent.diagnosis.validate_diagnosis(diag, case_id=..., known_services=...)`. It
  accepts v1.0.0 and v1.1.0. The agent also passes `require_version="1.1.0"`, so every new
  submission is v1.1.0.

## Versions

| Version | Change | Agreed |
|---|---|---|
| 1.1.0 (current) | Anomaly claims must have a non-empty `signal`. Without it checks 2 and 3 can only abstain on the claim (Gate 0 run `agent-ollama-local-20261113T050848Z-37bd5e`). | Issue #23: proposed by Adhi, agreed by Rohit and Sonika (land before Stage 1 so every sweep diagnosis shares one version) |
| 1.0.0 | First version (task 0.4). Still accepted, so stored runs and fixtures stay valid. | PR review, task 0.4 |

## Example

```json
{
  "schema_version": "1.1.0",
  "case_id": "re2-ob-008",
  "root_cause": {"service": "cartservice", "fault_type": "cpu", "confidence": 0.7},
  "ranked_candidates": [
    {"service": "cartservice", "fault_type": "cpu", "confidence": 0.7},
    {"service": "redis-cart",  "fault_type": "mem", "confidence": 0.2}
  ],
  "claims": [
    {"claim_id": "c1", "type": "anomaly", "service": "cartservice",
     "signal": "container-cpu-usage-seconds-total", "onset_ts": "2024-01-25T01:20:04Z",
     "statement": "CPU rose far above its baseline p95 shortly before the alert",
     "evidence_ids": ["re2-ob-008/M/1532", "re2-ob-008/B/41"]},
    {"claim_id": "c2", "type": "propagation_path", "service": "cartservice",
     "path": ["cartservice", "frontend"],
     "statement": "frontend calls cartservice, so its latency follows",
     "evidence_ids": ["re2-ob-008/E/7"]}
  ],
  "summary": "CPU saturation in cartservice propagated to the frontend.",
  "produced_by": {"model_id": "claude-opus-5-5", "provider": "anthropic",
                  "agent_version": "0.1.0", "run_id": "agent-opus-5.5-...", "attempt": 1}
}
```

The evidence IDs above are illustrative, not taken from the store.

## Fields

| Field | Required | Meaning |
|---|---|---|
| `schema_version` | yes | `"1.1.0"` for new diagnoses (the agent must submit it). `"1.0.0"` is still accepted for stored ones. |
| `case_id` | yes | The case being diagnosed. Must match the run's case. |
| `root_cause` | yes | `{service, fault_type, confidence}`. The single answer used for AC@1. |
| `ranked_candidates` | yes | 1–3 candidates, ordered by confidence (highest first). Entry 0 must equal `root_cause`, confidence included. Used for AC@3. No duplicates. |
| `claims` | yes | At least one claim. Each cites at least one evidence ID. |
| `summary` | yes | Free text for humans. Nothing should depend on it. |
| `produced_by` | no | Filled in by the harness, never by the model: model, provider, agent version, run ID, attempt number (1 = first pass, 2–3 = router retries). |

`confidence` is a number from 0 to 1. `fault_type` must be one of the values in
`configs/agent.toml [fault_types]`: the six RE2 faults, the RE3 codes f1–f5, or `unknown`.

### Claims

| Field | Required | Meaning |
|---|---|---|
| `claim_id` | yes | `c1`, `c2`, … unique within the diagnosis. |
| `type` | yes | `anomaly`, `propagation_path`, `fault_signature`, `log_evidence`, `recent_change`, `other`. |
| `service` | yes | The service the claim is about. |
| `statement` | yes | The claim in one sentence. |
| `evidence_ids` | yes | `<case_id>/<KIND>/<seq>` IDs from this case (KIND table in [docs/data/STORE_SCHEMA.md](../data/STORE_SCHEMA.md)). |
| `signal` | **anomaly claims** (v1.1.0), otherwise no | Metric or signal name (anomaly and fault_signature claims); non-empty when required. The agent is told to use the **exact** metric name from a `query_metrics` result, not a pattern; Rohit's checks 2 and 3 match it exactly. |
| `onset_ts` | no | UTC time the agent says the anomaly started (anomaly claims). |
| `path` | for `propagation_path` | Services in order, from the root cause to the symptom service (the reverse of `get_trace_path`'s caller-first order). No path claim when the root cause is the symptom service. |

## What the harness checks, and what it does not

The agent harness rejects a submission and asks the model to fix it (up to 3 tries) when:

- it does not match the JSON schema;
- `ranked_candidates[0]` differs from `root_cause` (service, fault type or confidence), candidates
  repeat, or they are not ordered by confidence;
- a fault type is not in the allowed list;
- claim IDs repeat;
- a cited evidence ID belongs to another case;
- a service (in a candidate, a claim or a path) is not observed in the case;
- a `propagation_path` claim has no `path`, or an `onset_ts` is not an ISO-8601 time with a timezone.

It does **not** check whether the evidence supports the claim. That is the verifier's job.
It also does not reject evidence IDs the agent never saw. Those are recorded in the run record as
`cited_but_unseen_evidence_ids`, for check 1 and for the claim-consistency metric.

## Which fields the verifier is expected to read

This mapping follows the check names in the plan. The check definitions live in the Revised Proposal,
which is not in this repo, so **Rohit must confirm it**:

| Check (from the plan) | Fields it would read |
|---|---|
| Check 2 (has a BARO-onset ablation, task 3.3) | `claims[type=anomaly].onset_ts`, `signal` |
| Check 4: directed, every-hop-anomalous path | `claims[type=propagation_path].path` and its `evidence_ids` (KIND `E`) |
| Check 5: fault signature library | `root_cause.fault_type`, `claims[type=fault_signature]` |
| Check 7: second source | the evidence KINDs cited across claims (e.g. metrics plus logs or traces) |
| Checks 1 and 3 | Not described in the plans; to be filled in by Rohit |

## Changing the schema

1. Propose the change to Rohit and Sonika first.
2. A minor change (1.x, e.g. a field becoming required) stays in `schemas/diagnosis.v1.json`: add
   the version to the `schema_version` enum and gate the new rule on it (`allOf` / `if` at the top
   level), so older diagnoses still validate. A breaking change gets a new file,
   `schemas/diagnosis.v2.json`; keep v1 so old runs stay readable.
3. Update `SCHEMA_VERSION` in `src/opspilot/agent/diagnosis.py`, the versions table on this page,
   `agent_version` in `configs/agent.toml` and the tests in the same change.
