# OpsPilot verification API: design (extension, proposal)

Owner: Adhi. Status: **design agreed by the team** (team chat, 2026-12-03, as Adhi reports): build it as an extension. The three open questions at the end are still open. Plan scope: the Could tier's "REST wrapper"
(CLAUDE.md section 2), and Phase 2's "REST/gRPC API" in the enterprise roadmap (`docs/report/enterprise_roadmap.md`).
**Not part of the measured study:** it is built after M2, changes nothing that was frozen, and the report presents
it as an extension, outside the results.

## 1. What it is

A small HTTP service that verifies one diagnosis at a time. Any agent (ours or someone else's) sends a structured
diagnosis for a case in the evidence store and gets back **Accept / Reject / Not sure**, the per-check results, the
missing evidence, the router's feedback for a retry, and the exact versions and config hashes the verdict was made
with. It makes **no model call** and costs $0. It is a thin wrapper over the frozen verifier: the same check
functions, router and verdict record as `opspilot.verifier.sweep_verdicts`, so the same run gets the same verdict
here and in the batch producer.

Why it is worth building: it makes "agent-agnostic" concrete (any agent can call it), it is the first step of the
roadmap's pilot phase, and it gives the Dec 9 presentation a live demo.

## 2. Constraints (from the freeze and the team rules)

| Constraint | How the design meets it |
|---|---|
| M2 freeze: nothing under `src/` or `configs/` changes (rule 7.4; `docs/eval/m2_freeze.json` hashes the git-tracked `src/` tree and seven configs) | The code lives in a new top-level folder, `extensions/rest_api/`, outside `src/`, and only **imports** the frozen `opspilot` package. It adds **no dependency**: the HTTP layer is the standard library's `http.server` (the installed FastAPI 0.115.0 doesn't run with the installed Starlette 1.10.0, and a new dependency isn't worth it), so `pyproject.toml` is unchanged. The held-out freeze checks keep passing |
| The test set is sealed (rule 7.1) | Dev cases only. Every check already calls `guards.assert_cases_allowed([case_id], None)`, which refuses a test case without a `HeldOutPass`. The API never calls `open_held_out()`, so it can't verify, or probe, a test case. Reserved (D6) cases are refused too (`pilot.load_reserved`) |
| Tools are read-only (CLAUDE.md section 4) | The API reads the store through `EvidenceTools(log_calls=False)`, the same read-only connection the batch producers use. It writes only its own request log under `data/` (never committed) |
| No invented numbers (rule 0.3) | It adds no threshold or setting: every check reads `configs/verifier.toml` (or `verifier_full_system.toml`) exactly as frozen. Its only settings (host, port, request-size cap) are in `extensions/rest_api/settings.toml`, each with its source |
| Reproducibility (rule 7.6) | Every response carries `versions` (verifier, diagnosis schema, config SHA-256) and whether the live configs match the M2 record |

## 3. Endpoints (version 1)

### `POST /v1/verify`

Request:

```json
{
  "case_id": "re2-tt-004",
  "diagnosis": { "...": "a diagnosis v1.1.0 (schemas/diagnosis.v1.json)" },
  "attempt": 1,
  "variant": "main",
  "run_context": {
    "run_id": "my-agent-run-42",
    "model_id": "my-agent",
    "cited_but_unseen_evidence_ids": [],
    "previous_run_id": null
  }
}
```

- `diagnosis` (required): validated with `opspilot.agent.diagnosis.validate_diagnosis(diag, case_id)`, the same
  schema and semantic rules the agent's submit step uses. An invalid diagnosis gets a 422 with the error list, the
  same messages the agent sees.
- `attempt` (default 1): which attempt this is, so the router can send a non-accepted diagnosis back up to
  `max_retries` (2 in the main config) with feedback (`router.build_feedback`). `run_context.previous_run_id` is
  required exactly when `attempt > 1` (verdict-record rule 4), and an attempt over the router's cap is a 422.
- `variant`: `"main"` (checks 1, 2, 3, 5; `configs/verifier.toml`) or `"full_system"` (checks 1–5 and 7;
  `configs/verifier_full_system.toml`, exploratory per D15 (5)).
- `run_context` (optional): an external agent's own run ID and model ID for the record. If it also gives
  `cited_but_unseen_evidence_ids`, check 1 applies its unseen-evidence rule. If not, check 1 records "no run record
  given, so the unseen-evidence rule was not applied" (its existing behaviour, `check1.py`), and the response says
  so. An agent that wants that rule must report which evidence IDs its tools returned.

What happens:
1. Refuse a test case, a reserved case or an unknown case (sections 2 and 4).
2. Validate the diagnosis.
3. Build a minimal run record: `record_type`, `case_id`, `run_id`, `model_id`, `attempt`, `diagnosis`,
   `diagnosis_schema_version`, `store_schema_version` (the store's own, so `check_store_version` passes), and
   `cited_but_unseen_evidence_ids` only if given.
4. Run the configured checks: `record.configured_checks(config)["opspilot"]` through `pilot.CHECKS`, with one
   `pilot.StoreContext`.
5. Build and validate the record with `router.make_record(run, results, previous_run_id=None, config_path=...,
   variant=...)`.

Response (200):

```json
{
  "verdict": "accept | reject | not_sure",
  "score": 0.75,
  "checks": [ { "check_id": "check1", "status": "...", "...": "CheckResult as in the verdict record" } ],
  "missing_evidence": [ "..." ],
  "router": { "action": "final | sent_back", "feedback": "..." },
  "verdict_record": { "...": "the full VerdictRecord, schema-valid (record.validate_verdict_record)" },
  "versions": { "verifier_version": "0.2.0", "diagnosis_schema_version": "1.1.0", "verifier_config_sha256": "..." },
  "frozen": { "matches_m2_record": true, "m2_freeze_record_sha256": "1cb79708..." },
  "notes": [ "..." ]
}
```

### `GET /v1/health`

The versions, both config hashes, the store schema version, and `frozen.matches_m2_record`: the live hashes compared
with `docs/eval/m2_freeze.json` (`sealed.read_freeze_record` and `sealed.live_config_hashes`, read-only). That
tells a caller the API runs exactly the verifier that was measured.

### `GET /v1/schemas/diagnosis`

The diagnosis schema an agent must produce (`agent.diagnosis.model_facing_schema()`), so an external agent can be
built against it without reading the repo.

## 4. Errors

| Code | When |
|---|---|
| 422 | the body or the diagnosis fails validation (the error list is returned) |
| 403 | a test-split or reserved case (the message never says which, so it can't be used to learn the split) |
| 404 | the case isn't in the store |
| 409 | the store's schema version differs from the code's (rule 7.6) |
| 413 | the request is over the size cap |
| 500 | anything else. The response says only that verification failed, and the details go to the server log, as `sweep_verdicts` keeps errors out of its records (`_redacted`) |

## 5. Safety and operations

- **Local by default.** It binds to `127.0.0.1`. There is no authentication: SSO and multi-tenancy are Out of scope
  this term and Phase 3 in the roadmap. Exposing it beyond localhost needs that first, and the doc says so.
- **Untrusted text stays marked.** Responses carry evidence IDs and check messages, not raw log text. If an evidence
  lookup endpoint is added later, every field in a record's `_untrusted` list is returned masked by default
  (Phase 2's "redaction of untrusted fields").
- **One request at a time per store connection.** DuckDB connections aren't shared across threads, so requests are
  serialised with a lock. Throughput isn't a goal; a verification takes seconds.
- **Request log.** Each request appends one JSON line (time, case, request SHA-256, verdict, versions) to
  `data/api/requests.jsonl`, so any verdict it gave can be traced back to its inputs. Never committed.

## 6. Tests (in `extensions/rest_api/tests/`, run by `pytest -q` with the rest)

1. **Parity.** For stored dev runs with existing main-arm verdict records (a `sweep_verdicts` output), `POST
   /v1/verify` with the same run gives the same `verdict`, `score`, per-check `status` and config hash. This is the
   main test: the API must not be a second verifier.
2. **Refusals:** a test case, a reserved case, an unknown case, an invalid diagnosis and an oversized body each
   give their code, and nothing is written except the request log.
3. **Router:** a non-accepted attempt 1 comes back `sent_back` with feedback, and attempt 3 is `final`.
4. **Health:** `matches_m2_record` is true on the frozen tree, and false when a config hash is faked.
5. **No model call:** the test fails if any `opspilot.agent.models` session is created.

Synthetic or dev data only, as in the rest of the suite.

## 7. Plan and size

| Step | Size |
|---|---|
| Team OK on this design (it is new code after the freeze) | done, 2026-12-03 |
| `extensions/rest_api/` with the three endpoints, on `http.server` (no new dependency) | done (branch `adhi/rest-api`) |
| Tests 1–5 | done: 12 tests, parity on the three `re2-tt-004` fixtures |
| A demo script posting real dev diagnoses, and a README | done: `extensions/rest_api/demo.py`, `README.md` |
| PR into dev with one approval (D10). No real-Ollama check is needed: it makes no model call | — |

**Merge timing.** Its files are outside `src/` and `configs/`, so merging doesn't change the freeze hashes. To keep
every risk off the held-out days, it merges only after Sonika's sealed analysis is done.

## 8. What the report says

One paragraph in section 3 or 11, marked as an extension:
- what the API does;
- that it reuses the frozen verifier unchanged, as shown by the parity test;
- that it was not part of the measured study;
- what it lacks for production: authentication, multi-tenancy, real-telemetry connectors (roadmap Phases 2–3).

## Open questions for the team

1. OK to build it as an extension in `extensions/rest_api/`, outside `src/`?
2. Should it also serve the full-system variant, or the main arm only (simpler, and the arm the results report)?
3. Should a later evidence-lookup endpoint (with redaction) be added, or is the verify endpoint enough for the demo?
