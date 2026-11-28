# Agent workstream (Adhi)

Agent, models and integration: diagnosis schema, tool interface, agent loop, Stage 1 sweep,
LLM-judge arm, model roster and cost log.

| Task | What | Where | State |
|---|---|---|---|
| 0.4 | Diagnosis JSON schema v1 | `schemas/diagnosis.v1.json`, [DIAGNOSIS_SCHEMA.md](DIAGNOSIS_SCHEMA.md) | Done (v1.1.0, issue #23) |
| 0.5 | Tool interface (4 read-only tools) over Pavani's backend | `src/opspilot/tools/interface.py` | Done (interface 1.1.0, compact query_metrics text, #52). The #75 hints were tried and not merged |
| 0.6 | Agent loop on one model | `src/opspilot/agent/loop.py` | Done; Gate 0 met (D7) |
| 1.3 | Freeze model roster | `configs/agent.toml [roster]` | Frozen 2026-11-15: gpt-oss-20b, qwen3-14b, qwen3-8b on local Ollama, $0 (D8) |
| 1.4 | Sweep on 60 dev cases | `python -m opspilot.agent sweep` | Done: `sweep-20261120T015320Z-a09b6f`, agent 0.7.1 (D11; the first sweep, 7812a7, was set aside) |
| 1.5 | Same models as LLM judges | `python -m opspilot.agent judge`, `src/opspilot/agent/judge.py` | Done: 261 judge runs on a09b6f, judge 0.2.0 at `45e1baf` (D14) |
| 2.5 | LLM-judge arm finalised | `src/opspilot/agent/prompts.py`, [JUDGE_ARM.md](JUDGE_ARM.md) | Prompt frozen as first written, not tuned; budget recorded (D17) |
| 2.6 | First-pass diagnosis sharing | `sweep.load_diagnoses` | Sharing done. No second model: G1d gives gpt-oss-20b alone (D13 (c), D15) |
| 2.3 (integration) | Agent plugged into Rohit's retry loop (`run_retry_loop`) | `src/opspilot/agent/integration.py` (`make_diagnose`) | Done and tested. Rohit writes the multi-case main-arm driver around it; Adhi reviews the agent side |
| — | Cost log and running total (rule 7.3) | `src/opspilot/agent/cost.py`, `python -m opspilot.agent costs` | Done; every roster model costs $0 (D8), time is used instead (D9 (e), (f)) |
| — | DiagGuard-prompt and sanitization arms (Should) | — | **Cut** (D15) |
| — | RQ3 cost and latency analysis | `python -m opspilot.agent latency` | The model comparison is cut (D15: one main model). Time per case and per accepted diagnosis is still reported (D9 (f)) |
| 5.2 | Diagnosis-schema documentation | [DIAGNOSIS_SCHEMA.md](DIAGNOSIS_SCHEMA.md) | Done for v1.1.0 |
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
