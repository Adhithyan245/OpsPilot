# LLM-judge arm: what it is and its prompt-effort budget (task 2.5)

Owner: Adhi. Rule 7.7 (CLAUDE.md): the LLM judge gets the same evidence as OpsPilot and a **recorded
prompt-effort budget**. This file is that record. It is frozen at M2 with the rest of `configs/agent.toml`.
Decision: D17 (`docs/DECISIONS.md`).

## What the judge is

| Part | Value | Where |
|---|---|---|
| Model | gpt-oss-20b for the head-to-head (D14 point 1); qwen3-14b and qwen3-8b reported alongside | `configs/agent.toml [roster]` |
| Code | `run_judge` | `src/opspilot/agent/judge.py` |
| Version | `judge_version` 0.2.1 | `configs/agent.toml [judge]` |
| System prompt | `JUDGE_SYSTEM` | `src/opspilot/agent/prompts.py` |
| First message | the incident alert, the case metadata and the diagnosis, **without** `produced_by`, so the judge is blind to which model wrote it | `prompts.judge_first_message` |
| Tools | the same four read-only tools, the same `CaseTools` interface (1.1.0) and the same evidence store as the agent | `TOOL_SPECS` |
| Output | `submit_verdict`: a verdict (`accept`, `reject` or `not_sure`) and a confidence, the judge's probability that the diagnosed root-cause service is correct | the verdict schema in `judge.py` |
| Ordering in the harness | by verdict tier, then confidence (`judge_order = "tier_first"`) | `configs/eval.toml` |
| Decoding | a per-run seed derived from `[ollama] seed` and the judged run's ID; the model's own published temperature, read from Ollama and recorded | `loop.apply_run_seed`, `loop.ollama_block` |

**Same evidence as OpsPilot.** The judge reads the same stored evidence through the same tools. It doesn't see
OpsPilot's verdicts or check results, and OpsPilot doesn't see the judge's.

## The budget

**Run budget** (per judged diagnosis, `configs/agent.toml [judge]`):

| Cap | Value |
|---|---|
| Tool calls | 15 (`max_tool_calls`) |
| Turns | 20 (`max_turns`) |
| Reply tokens | `min([judge] max_tokens = 8000, the model's max_tokens)`: 5,000 for gpt-oss-20b, 4,500 for qwen3-14b, 6,500 for qwen3-8b (#65) |
| Context guard, result cap, tool calls per turn | the same as the agent's (docs/agent/RUNBOOK.md) |

**Prompt-design effort: one version, never tuned.**
- `JUDGE_SYSTEM` was written once, on 2026-11-06 (commit `5f59d9b`, task 1.5), **before any judge or agent result
  existed**. It has not changed since (`git log -L` on `JUDGE_SYSTEM` shows that one commit).
- Every later judge version changed the setup, not the prompt: 0.2.0 capped replies per model (#65), and 0.2.1 kept
  Ollama's HTTP error body in `error` (#72).
- **No judge output was used to change the prompt.** The Stage 1 judge pass (a09b6f, D14) and G1e were computed with
  this prompt as it was.
- Wall-clock effort spent on the prompt: not tracked separately. It was written as part of the 2026-11-06 agent
  workstream commit.

## Why it isn't tuned (D17)

The plan's task 2.5 says "tuned prompt". The team decided (D17) to freeze the prompt as it is, because:
- with M2 on 2026-12-02 (D15), a tuning round would need Mac time in the Stage 2 window and would tune on a small dev
  sample;
- an untuned prompt with a recorded history is easier to defend than one tuned on a few cases;
- the judge's run budget is already the agent's budget, on the same evidence.

**What the report must say.** The effort is **not equal in kind**: OpsPilot's thresholds are tuned on dev (task 2.9),
and the judge's prompt is not. That favours OpsPilot, and the report states it in the threats to validity
(`docs/report/10_threats_to_validity.md`, "Unequal evidence or effort across arms") and as a deviation from task
2.5. A positive result for OpsPilot over the judge is therefore against an untuned judge.
