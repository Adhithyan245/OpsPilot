"""LLM-judge baseline arm (task 1.5; finalised at 2.5).

The judge reviews a stored diagnosis with the SAME read-only tools and evidence store the agent
had (rule 7.7: same evidence as OpsPilot), under a recorded prompt-effort budget
(configs/agent.toml [judge]). It returns accept / reject / not_sure plus a confidence score, so
Sonika can draw its risk-coverage curve.

First-pass sharing (task 2.6): the judge never re-runs the agent. It reads the diagnoses a sweep
already stored, so every arm verifies the same first-pass diagnoses.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

from opspilot.tools.interface import INTERFACE_VERSION, TOOL_SPECS, CaseTools

from . import config, prompts
from .config import Caps, ModelSpec
from .cost import CostLog
from .guards import HeldOutPass, assert_cases_allowed, assert_store_version
from .loop import SessionFactory, apply_run_seed, new_run_id, ollama_block, tool_loop
from .models import open_session

VERDICT_SCHEMA_PATH = config.SCHEMAS_DIR / "judge_verdict.v1.json"


@lru_cache(maxsize=1)
def verdict_schema() -> dict:
    with open(VERDICT_SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def validate_verdict(v: dict) -> list[str]:
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
            for e in Draft202012Validator(verdict_schema()).iter_errors(v)]


def _submit_spec() -> dict:
    s = {k: v for k, v in verdict_schema().items() if k not in ("$schema", "$id", "title")}
    return {"name": "submit_verdict", "description": "Submit your verdict on the diagnosis. Call exactly once, at the end.",
            "input_schema": s}


def run_judge(diagnosis: dict, *, backend: Any, spec: ModelSpec, run_id: str | None = None,
              cost_log: CostLog | None = None, session_factory: SessionFactory = open_session,
              caps: Caps | None = None, max_cost_usd: float | None = None,
              held_out: HeldOutPass | None = None) -> dict:
    case_id = diagnosis["case_id"]
    assert_cases_allowed([case_id], held_out)   # a test case needs a pass from guards.open_held_out()
    run_id = run_id or new_run_id("judge")
    caps = caps or config.JUDGE_CAPS
    cost_log = cost_log or CostLog()
    tools = CaseTools(backend, case_id)
    alert = tools.alert()
    assert_store_version(alert)
    session = session_factory(spec, prompts.JUDGE_SYSTEM, TOOL_SPECS + [_submit_spec()],
                              config.reply_cap(spec, caps.max_tokens))
    apply_run_seed(session, spec, "judge", case_id, (diagnosis.get("produced_by") or {}).get("run_id"))
    res = tool_loop(
        session=session, tools=tools, submit_name="submit_verdict", validate=validate_verdict,
        caps=caps, max_submit_attempts=config.MAX_SUBMIT_ATTEMPTS,
        first_message=prompts.judge_first_message(alert, diagnosis), cost_log=cost_log,
        spec=spec, run_id=run_id, case_id=case_id, role="judge",
        nudge_text=prompts.JUDGE_NUDGE_SUBMIT, budget_text=prompts.JUDGE_TOOL_BUDGET_EXHAUSTED,
        max_cost_usd=max_cost_usd)
    produced = diagnosis.get("produced_by") or {}
    return {
        "record_type": "judge_run", "run_id": run_id, "case_id": case_id,
        "judged_run_id": produced.get("run_id"), "judged_model_id": produced.get("model_id"),
        "judge_model_key": spec.key, "judge_model_id": spec.model_id, "provider": spec.provider,
        "served_models": res.served_models, "effort": spec.effort,
        "roster_frozen": config.in_frozen_roster(spec.key),
        "ollama": ollama_block(session, spec),
        "judge_version": config.JUDGE_VERSION, "interface_version": INTERFACE_VERSION,
        "store_schema_version": alert.get("case", {}).get("schema_version"),
        "status": res.status, "verdict": res.submission if res.status == "submitted" else None,
        "validation_errors": res.validation_errors, "refusal_category": res.refusal_category,
        "error": res.error, "turns": res.turns, "tool_calls_used": res.tool_calls_used,
        "prompt_effort_budget": caps.__dict__, "usage": res.usage.as_dict(),
        "cost_usd": res.cost_usd, "latency_s": res.latency_s,
        "tool_calls": [c.__dict__ for c in tools.calls],
        "finished_at": datetime.now(UTC).isoformat(),
    }
