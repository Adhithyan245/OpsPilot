# Agent workstream (Adhi)

Agent, models and integration: diagnosis schema, tool interface, agent loop, Stage 1 sweep,
LLM-judge arm, model roster and cost log.

| Task | What | Where | State |
|---|---|---|---|
| 0.4 | Diagnosis JSON schema v1 | `schemas/diagnosis.v1.json`, [DIAGNOSIS_SCHEMA.md](DIAGNOSIS_SCHEMA.md) | Done. Rohit and Sonika to review |
| 0.5 | Tool interface (4 read-only tools) over Pavani's backend | `src/opspilot/tools/interface.py` | Done |
| 0.6 | Agent loop on one model | `src/opspilot/agent/loop.py` | Code done and unit-tested. **Not yet run on a real case** |
| 1.3 (prep) | Gemini 4 Carbon adapter | `GeminiSession` in `src/opspilot/agent/models.py`, roster entry in `configs/agent.toml` | Unit-tested with the real SDK types and a fake client; **not yet run against the API** |
| Gate 0 (prep) | Free options: Gemini 3.8 Flash free tier, local Ollama model | `GeminiSession`, `OllamaSession` in `src/opspilot/agent/models.py`; roster keys `gemini-3.8-flash-free`, `ollama-local` | Unit-tested with fake clients; **not yet run against the real services** |
| 1.3 | Freeze model roster | `configs/agent.toml [roster]` | **Blocked**: 4 of 6 candidates and the freeze date are `[NEEDS]` |
| 1.4 | Frontier sweep on ~60 dev cases | `python -m opspilot.agent sweep` | Runner done. **Not run**: needs roster, budget, Gate 1 sign-off |
| 1.5 | Same models as LLM judges | `python -m opspilot.agent judge`, `src/opspilot/agent/judge.py` | Runner done. **Not run** (needs 1.4) |
| 2.5 | LLM-judge arm finalised (tuned prompt) | `src/opspilot/agent/prompts.py` | First version only. Tuning on dev happens after Gate 1 |
| 2.6 | First-pass diagnosis sharing; second model | `sweep.load_diagnoses`, roster | Sharing done. Second model is chosen at Gate 1 (G1d) |
| 2.3 (integration) | Agent plugged into Rohit's retry loop (`run_retry_loop`) | `src/opspilot/agent/integration.py` (`make_diagnose`) | Done and tested against the real router with scripted model turns |
| — | Cost log and running total (rule 7.3) | `src/opspilot/agent/cost.py`, `python -m opspilot.agent costs` | Done |
| — | DiagGuard-prompt and sanitization arms (Should) | — | **Not started**: their definitions are in the Revised Proposal, which is not in the repo |
| — | RQ3 cost and latency analysis | — | Stage 3. Cost per case already logged; cost per *accepted* diagnosis needs Sonika's harness and Rohit's verdicts |
| 5.2 | Diagnosis-schema documentation | [DIAGNOSIS_SCHEMA.md](DIAGNOSIS_SCHEMA.md) | Done for v1 |
| — | Enterprise roadmap section | [docs/report/enterprise_roadmap.md](../report/enterprise_roadmap.md) | Draft from plan section 10 |

## Running

Prerequisites: Pavani's store built under `data/store/` (see [docs/data/DATA_SETUP.md](../data/DATA_SETUP.md))
and Anthropic credentials (`ANTHROPIC_API_KEY`, or an `ant auth login` profile).

```bash
# Gate 0 run: one model, one named dev case, $1 limit (checked after every request), roster not yet frozen
python -m opspilot.agent sweep --models opus-5.5 --case re2-tt-004 --max-cost-usd 1 --allow-unfrozen

# Full Stage 1 sweep (after the roster is frozen and Gate 1 rules are signed off)
python -m opspilot.agent sweep --models opus-5.5 sonnet-5.5 --max-cost-usd <budget>

# LLM judges on the stored diagnoses (first-pass sharing)
python -m opspilot.agent judge --sweep-dir data/runs/<sweep_id> --judge-models opus-5.5 sonnet-5.5 --max-cost-usd <budget>

# Running cost total
python -m opspilot.agent costs
```

Outputs go to `data/runs/<sweep_id>/` (git-ignored): one JSON run record per model and case,
`manifest.json`, `summary.json`, `cost_log.jsonl`, and `judge/<model>/...` for judge runs.
Pavani's backend also writes every tool call to `data/store/tool_calls/<run_id>.jsonl`.

```
data/runs/<sweep_id>/
  manifest.json, summary.json        # sweep metadata (not run records)
  cost_log.jsonl                     # agent spend, one line per model request
  <model_key>/<case_id>.json         # agent_run, repeat 1
  <model_key>/<case_id>.r<N>.json    # agent_run, repeat N (attempt stays 1)
  judge/cost_log.jsonl               # judge spend
  judge/<judge_key>/<judged run_id>.json   # judge_run
```

### Feeding the evaluation harness

Point the harness at the record folders, **not** the sweep folder: agent runs from
`<sweep>/<model_key>/` and judge runs from `<sweep>/judge/<judge_key>/`. Loading the whole sweep
folder mixes agent and judge records (and the manifest), and the harness stops on the first
record of the wrong type. This was checked end to end on 2026-11-10: runner output (3 dev cases,
2 repeats, one case that never submits, one judge model; scripted model turns, no API calls) went
through `sonika/harness` adapters A (agent alone) and B (LLM judge) without errors.

## Safety rails in the runner

- Runs only cases listed in `splits/dev.csv` (allowlist; refuses everything if the file is
  missing). The agent and judge functions check this too, not just the CLI. There is no override (rule 7.1).
- Refuses to run until `configs/agent.toml` says `frozen = true`, unless `--allow-unfrozen`.
  Every record stores `roster_frozen`.
- `--max-cost-usd` is required, and models without a full price are refused. Spend is checked
  after every model request, so a run can overshoot by at most one request. A case cut off by the
  limit is not saved, so resuming redoes it; its spend stays in the cost log.
- A tool result over `max_result_chars` is not truncated: the model is told to narrow its query.
- Hard caps per run: tool calls, turns and tokens (`configs/agent.toml [agent]` and `[judge]`).
- The model never passes a `case_id`; the harness binds each run to one case.
- Resumable: re-running skips cases that already have a record.

## Run statuses (failure modes)

Every run record has a `status`. Sonika's harness should count each separately, per model:

| Status | Meaning |
|---|---|
| `submitted` | Valid diagnosis (or verdict) |
| `invalid_submission` | Still failed validation after 3 tries |
| `no_submission` | Stopped without submitting, even after one reminder |
| `refusal` | The model declined (category recorded) |
| `max_tokens` | One response hit the token cap (`[agent] max_tokens`); thinking counts toward it |
| `turn_limit` | Used all turns without submitting |
| `api_error` | Network or API failure |
| `cost_limit` | The run hit the spend limit (not saved by the sweep) |

## Decisions that need team confirmation

These are Adhi's proposals, not plan facts. They are in `configs/agent.toml` or the code, each marked:

1. **Effort `high`** for both Anthropic models (Opus 5.5 defaults to `medium` if unset).
2. **Caps**: 25 tool calls and 30 turns for the agent; 15 and 20 for the judge; 3 submit attempts.
3. **No refusal fallbacks.** Anthropic can re-run a refused request on another model. That is off,
   so every answer comes from the model named in the record. A refusal is recorded as `refusal`.
4. **Decoding cannot be fixed.** Claude Opus 5.5 and Sonnet 5.5 reject temperature, top_p and
   top_k. Plan section 8 asks for fixed decoding; for these models we rely on the plan's repeated
   subset (`--repeats`) to measure nondeterminism instead.
5. **The judge reviews with tools.** It gets the same four tools, store, alert and case metadata as
   the agent (rule 7.7), and is not told which model wrote the diagnosis.
6. **`query_metrics` without `metric`** lists the available series instead of returning every reading.
7. **Tool limits** in `configs/agent.toml [tools]`: 60,000-character result cap, `max_points` 10–1000
   (default 60, `max_points_default`), log `limit` up to 200, `max_hops` up to 10.
8. **Diagnosis rules beyond the plan:** candidates ordered by confidence, and `ranked_candidates[0]`
   identical to `root_cause` (including confidence), so every consumer reads the same confidence.

## Still needed from the team

- The remaining roster entries and the freeze date (task 1.3). Adapters for Google, OpenAI and the
  other providers are written once those are known.
- The API budget (`[NEEDS]`), to set `--max-cost-usd`.
- Gate 1 rules and success thresholds signed off (rule 7.2) before the full sweep.
- Pavani: confirm the backend signatures used by the interface (they are used as proposed).
- Rohit: confirm which diagnosis fields each check reads ([DIAGNOSIS_SCHEMA.md](DIAGNOSIS_SCHEMA.md)).
- The Revised Proposal in `docs/`, so the DiagGuard-prompt and sanitization arms can be built.
