# OpsPilot verification API (extension)

A local HTTP service that verifies one LLM root-cause diagnosis at a time with OpsPilot's frozen deterministic
checks, and returns **Accept / Reject / Not sure** with the reasons. Any agent can call it. Design:
[docs/agent/REST_API_DESIGN.md](../../docs/agent/REST_API_DESIGN.md).

**It is an extension, not part of the measured study.** It lives outside `src/`, imports the frozen `opspilot`
package and changes nothing in it, so the M2 freeze hashes don't move. It serves **dev cases only** (the test split
and the reserved groups are refused), makes **no model call**, and binds to localhost.

## Run it

From the repo root, with the package installed (`pip install -e ".[dev]"`) and the store built
(`docs/data/DATA_SETUP.md`). It needs nothing else: the HTTP layer is Python's standard library.

macOS or Linux:

```bash
PYTHONPATH=extensions/rest_api:src python -m opspilot_api
```

Windows (PowerShell):

```powershell
$env:PYTHONPATH = "extensions/rest_api;src"; python -m opspilot_api
```

It listens on `http://127.0.0.1:8765` (`settings.toml`). The demo starts its own server on a free port and verifies
three dev diagnoses of `re2-tt-004` (it sets its own import path, so the same command works on every system):

```bash
python extensions/rest_api/demo.py
```

## Endpoints

| Method and path | What it does |
|---|---|
| `POST /v1/verify` | Verifies one diagnosis (below) |
| `GET /v1/health` | Versions, the checks that run, the config SHA-256, and whether the live configs, `src/` tree and versions match the M2 freeze record |
| `GET /v1/schemas/diagnosis` | The diagnosis schema an agent must produce |
| `GET /v1/evidence?case_id=…&ids=a,b` | Stored records for evidence IDs of one dev case, with every `_untrusted` field masked to its length and SHA-256 (at most `max_evidence_ids` per request) |
| `GET /v1/openapi.json` | An OpenAPI 3.1 description of these endpoints (written by hand; no framework generates it) |

`POST /v1/verify` body:

```json
{
  "case_id": "re2-tt-004",
  "diagnosis": { "schema_version": "1.1.0", "case_id": "re2-tt-004", "root_cause": {}, "...": "..." },
  "attempt": 1,
  "run_context": {
    "run_id": "my-run",
    "model_id": "my-agent",
    "cited_but_unseen_evidence_ids": [],
    "previous_run_id": null
  }
}
```

- **`diagnosis`** follows `schemas/diagnosis.v1.json`. It's checked with the same rules as the agent's own submit
  step, and an invalid one gets a 422 with the list of problems.
- **`cited_but_unseen_evidence_ids`** lets check 1 apply its rule that a diagnosis may cite only evidence the agent's
  tools returned. If you leave it out, that rule isn't applied, and `notes` says so.
- **`attempt` and `previous_run_id`** let an agent use the reject-and-retry loop. A non-accepted attempt 1 or 2 comes
  back with `router.action = "sent_back"` and feedback for the agent. A later attempt names the run it retries.
- **`variant`** is `"main"` only: checks 1, 2, 3 and 5, `configs/verifier.toml`.

The response gives `verdict`, `score`, per-check results (`checks`), `missing_evidence`, `router` (action and
feedback), the full verdict record (`verdict_record`, the same record the batch producers write), `versions`,
`frozen` (the freeze match) and `notes`.

| Status | When |
|---|---|
| 403 | the case is outside the dev split or in a reserved group (one message for both) |
| 404 | the case isn't in the store |
| 409 | the store was built with another schema version |
| 411 / 413 | no `Content-Length`, or a body over `max_body_bytes` |
| 422 | the body, the diagnosis or a field is invalid |
| 500 | anything else; the details stay in the server log |

## Tests

`extensions/rest_api/tests/` runs with the rest of the suite (`pytest -q`). The main test is **parity**: on the
three fixture diagnoses, the API returns the same verdict record as the batch producers' path
(`pilot.CHECKS` + `router.make_record`), apart from `produced_at`. The tests that need the store skip when it isn't
built.

## Limits

No authentication, so localhost only. SSO and multi-tenancy are Out of scope this term (roadmap Phase 3). One
request at a time. Each verify request appends one line to `data/api/requests.jsonl`: case, request SHA-256, verdict
and versions, not the request itself. That file is under `data/` and never committed.

## Verification card

`extensions/verification_card/card.py` renders one diagnosis of one dev case as a self-contained HTML page:
- the verdict and each check's result with its reason;
- each claim, with its claimed metric drawn as a timeline: the baseline p05–p95 band, the cited readings, the alert
  and the claimed onset;
- the cited evidence resolved from the store, with untrusted text escaped and marked;
- the feedback a retry would get.

It uses the same service as the API, so the verdict is the frozen verifier's own.

```bash
python extensions/verification_card/card.py --case re2-tt-004 --diagnosis tests/fixtures/verifier/re2-tt-004.wrong_service.json
```

(The same command on macOS, Linux and Windows: the script sets its own import path.)

The page is written to `data/cards/` (never committed).

## Demo page (demo-only extension, outside the plan's scope)

CLAUDE.md lists UI as out of scope this term. This page is a demo of the API only, agreed as a demo-only extension
(Pavani, 2026-12-05), and not part of the study or its results. With the server running, open
`http://127.0.0.1:8765/`:
It's a control room, laid out like an on-call observability tool, with seven screens (left rail; Ctrl+K opens a
command palette; **Guided tour** plays a two-minute walkthrough that drives every screen, also via `/?tour=1`;
`/?fixture=wrong_service&run=1` opens straight to a verified result):
- **Overview:** what OpsPilot does, the pipeline (click a stage to open its screen), the live verifier and freeze
  status, and the held-out headline.
- **Incident:** the case's service map from the stored call graph (rings = call hops from the alerting service, edge
  width = calls, red = errors), the incident timeline, and for any service its fault-signature metrics with baseline
  bands, its calls and its log templates (text masked). **Blame** a service for a fault type: a rule-based builder
  assembles a schema-1.0.0 diagnosis from stored evidence (a demo helper, not an LLM and not part of the study) and
  the frozen verifier decides.
- **Investigate:** the agent's read-only tools, run live with capped, masked output and their evidence IDs and result
  hashes; **Play an investigation** runs the first calls an agent would make, scripted (no model).
- **Verify:** the claimed metric drawn over the incident window with its baseline band, alert, claimed onset and cited
  readings; the cited evidence; the checks one by one; the verdict and the retry feedback. Keys 1-4 pick a diagnosis,
  Ctrl+Enter verifies. The four ready-made diagnoses: three verifier fixtures on `re2-tt-004` (supported, wrong
  service, made-up evidence) and one on `re2-tt-019` assembled by the builder (`opspilot_api/demo_fixtures/`), the
  same disk fault in `ts-order-service`. On `re2-tt-004` the supported one is Not sure (check 3 can't time the
  symptom's onset, which is anomalous from the window's first point); on `re2-tt-019` all four checks pass and it is
  accepted (`/?fixture=accepted&run=1`). Every verdict is made live; none is stored.
- **Attack lab:** eight one-change attacks on the supported diagnosis (invented or borrowed evidence, wrong fault type,
  blaming the alerting service, a rewritten onset, no evidence, prompt injection, inflated confidence). Each is a real
  verification; six should be caught and two should be ignored, and the scoreboard reports what happened, misses
  included, with the verifier's own reasons. (On `re2-tt-004`, relabelling the disk fault as CPU is missed: check 5
  finds a CPU onset on the same service too.)
- **Audit:** every verification in the session with the SHA-256 of its input and the config hash; **Replay** re-sends
  the input and compares verdict, score, each check's status and reason, and the config. Export as JSON.
- **Post-mortem:** every arm's acceptance and precision with 95% intervals, the success criteria, an interactive
  risk-coverage chart, the retry loop, path sanity, poisoning exposure and hidden fault types, parsed from the
  committed held-out reports (`docs/eval/results/`, #152 and #159) by `opspilot_api/results.py`; nothing is
  recomputed and no case ID is included.

Only dev cases outside the reserved groups are served (the same refusal as `/v1/verify`); on this machine's store
that is the cases that have been ingested. The **Case** picker in the top bar (or `/?case=re2-ob-010`) switches every
screen to another of those dev cases. With only the Gate 0 case ingested, the picker has `re2-tt-004` alone and the
`re2-tt-019` diagnosis is marked as needing the full store (docs/data/DATA_SETUP.md). Some store times reach the tools
without a UTC offset; the demo endpoints add `+00:00` (`service.utc`) so the page doesn't read them as local time. The page is `demo.html` plus `demo_static/app.css` and `app.js`, served at
`/static/` (only those files). Endpoints the page uses, all read-only:
- `GET /v1/demo/fixtures`: the four dev diagnoses; `GET /v1/demo/results`: the held-out numbers;
- `GET /v1/demo/cases`, `GET /v1/demo/incident?case_id=`, `GET /v1/demo/service?case_id=&name=`
  (`opspilot_api/workspace.py`);
- `POST /v1/demo/tool`: one call of `get_alert`, `list_metrics`, `query_metrics`, `search_logs`, `get_trace_path` or
  `get_recent_changes`, output capped and `_untrusted` fields masked;
- `POST /v1/demo/build`: the rule-based diagnosis for `{case_id, service, fault_type}`;
- `POST /v1/demo/console`: one verification (same call and refusals as `/v1/verify`) plus what the Verify screen draws
  (`opspilot_api/console.py`).

`POST /v1/card` (the verification card's HTML, attempt 1 of the main arm only) is still available.
