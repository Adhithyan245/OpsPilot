"""Agent loop (task 0.6) and the shared tool-use loop the LLM judge also uses.

    from opspilot.agent.loop import run_agent
    record = run_agent("re2-tt-017", backend=EvidenceTools(run_id=rid), spec=config.MODELS["opus-5.5"], run_id=rid)

The model investigates with the four read-only tools and finishes by calling
`submit_diagnosis`. The harness validates the submission (schema v1 + semantic rules) and lets
the model fix an invalid one up to `max_submit_attempts` times. Hard caps on turns and tool
calls bound the cost of every case. Every model request is written to the cost log.

`feedback` / `previous_diagnosis` support the router's reject-and-retry loop (task 2.3,
Rohit): a retry is a NEW run with the verifier's feedback in the first message.
"""
from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from opspilot.tools.interface import (
    INTERFACE_VERSION,
    TOOL_NAMES,
    TOOL_SPECS,
    CaseTools,
)

from . import config, prompts
from .config import Caps, ModelSpec
from .cost import CostLog, budget_reached
from .diagnosis import (
    SCHEMA_VERSION,
    cited_evidence_ids,
    model_facing_schema,
    validate_diagnosis,
)
from .guards import HeldOutPass, assert_cases_allowed, assert_store_version
from .models import ModelSession, ToolResult, Usage, open_session

SessionFactory = Callable[[ModelSpec, str, list[dict], int], ModelSession]


def new_run_id(prefix: str = "run") -> str:
    return f"{prefix}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"


@dataclass
class LoopResult:
    status: str  # submitted | invalid_submission | no_submission | refusal | max_tokens | turn_limit | api_error | cost_limit
    submission: dict | None
    turns: int = 0
    tool_calls_used: int = 0
    tool_calls_not_run: int = 0   # refused by the per-turn cap (#47 review)
    submit_attempts: int = 0
    usage: Usage = field(default_factory=Usage)
    cost_usd: float | None = 0.0
    latency_s: float = 0.0
    validation_errors: list[str] = field(default_factory=list)
    refusal_category: str | None = None
    error: str | None = None
    served_models: list[str] = field(default_factory=list)


def tool_loop(*, session: ModelSession, tools: CaseTools, submit_name: str,
              validate: Callable[[dict], list[str]], caps: Caps, max_submit_attempts: int,
              first_message: str, cost_log: CostLog, spec: ModelSpec, run_id: str,
              case_id: str, role: str, nudge_text: str = prompts.NUDGE_SUBMIT,
              budget_text: str = prompts.TOOL_BUDGET_EXHAUSTED,
              max_cost_usd: float | None = None) -> LoopResult:
    """Run one tool-use conversation. `max_cost_usd` is checked after every request: the run
    stops (status "cost_limit") once its own spend reaches it, so it can overshoot by at most one
    request."""
    res = LoopResult(status="turn_limit", submission=None)
    t_start = time.perf_counter()
    pending_text: str | None = first_message
    pending_results: list[ToolResult] = []
    nudged = False

    while res.turns < caps.max_turns:
        try:
            turn = session.send(user_text=pending_text, tool_results=pending_results or None)
        except Exception as e:  # noqa: BLE001  any API failure ends this case only; the sweep continues
            u = getattr(e, "usage", None)
            if u is not None:   # the request ran (e.g. window full): log it like any other call (rule 7.3)
                res.usage += u
                c = cost_log.record(spec=spec, usage=u, run_id=run_id, case_id=case_id, role=role, request_id=None,
                                    latency_s=getattr(e, "latency_s", 0.0), served_model=getattr(e, "model", None),
                                    digest=getattr(session, "digest", None))
                res.cost_usd = None if (c is None or res.cost_usd is None) else round(res.cost_usd + c, 6)
            res.status, res.error = "api_error", f"{type(e).__name__}: {e}"
            break
        res.turns += 1
        res.usage += turn.usage
        if turn.model and turn.model not in res.served_models:
            res.served_models.append(turn.model)
        c = cost_log.record(spec=spec, usage=turn.usage, run_id=run_id, case_id=case_id, role=role,
                            request_id=turn.request_id, latency_s=turn.latency_s, served_model=turn.model,
                            digest=getattr(session, "digest", None))
        res.cost_usd = None if (c is None or res.cost_usd is None) else round(res.cost_usd + c, 6)
        pending_text, pending_results = None, []
        if max_cost_usd is not None and (res.cost_usd is None or budget_reached(res.cost_usd, max_cost_usd)):
            res.status = "cost_limit"
            break

        if turn.stop_reason == "refusal":
            res.status, res.refusal_category = "refusal", turn.refusal_category
            break
        if turn.stop_reason == "max_tokens":
            res.status = "max_tokens"
            break

        if not turn.tool_calls:
            if nudged:
                res.status = "no_submission"
                break
            nudged, pending_text = True, nudge_text
            continue

        done = False
        per_turn = 0
        for call in turn.tool_calls:
            if done:   # anything after an accepted submission in the same turn is ignored
                break
            if call.name == submit_name:
                res.submit_attempts += 1
                sub = call.input if isinstance(call.input, dict) else None
                errs = ["submission must be a JSON object"] if sub is None else validate(sub)
                if not errs:
                    res.status, res.submission, res.validation_errors, done = "submitted", sub, [], True
                    break
                res.validation_errors = errs
                if res.submit_attempts >= max_submit_attempts:
                    res.status = "invalid_submission"
                    res.submission = sub
                    done = True
                    break
                pending_results.append(ToolResult(call.id, "Submission rejected by schema validation. "
                                                  "Fix these problems and call it again:\n- " + "\n- ".join(errs), True))
            elif call.name in TOOL_NAMES:
                if res.tool_calls_used >= caps.max_tool_calls:
                    pending_results.append(ToolResult(call.id, budget_text, True))
                    continue
                if per_turn >= config.MAX_TOOL_CALLS_PER_TURN:   # #49: qwen3-8b made 25 calls in 2-3 turns
                    res.tool_calls_not_run += 1
                    pending_results.append(ToolResult(call.id, (
                        f"Not run: at most {config.MAX_TOOL_CALLS_PER_TURN} tool calls per turn. Look at the results "
                        "you have, then call the tools you still need in your next turn."), True))
                    continue
                per_turn += 1
                res.tool_calls_used += 1
                text, is_err = tools.call(call.name, call.input)
                pending_results.append(ToolResult(call.id, text, is_err))
            else:
                pending_results.append(ToolResult(call.id, f"Unknown tool {call.name!r}.", True))
        if done:
            break

    res.latency_s = round(time.perf_counter() - t_start, 3)
    return res


SUBMIT_DIAGNOSIS_SPEC = {
    "name": "submit_diagnosis",
    "description": "Submit your final structured diagnosis for this incident. Call exactly once, at the end.",
    "input_schema": model_facing_schema(),
}


def run_seed(*parts: Any) -> int | None:
    """Seed for one run (rule 7.6): sha256 of the base seed and the run's identity, first 31 bits, so each run is
    reproducible and repeats differ (configs/agent.toml [ollama] seed). None if no base seed is configured."""
    import hashlib
    base = config.OLLAMA.get("seed")
    if base is None:
        return None
    key = ":".join(str(p) for p in (base, *parts))
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) & 0x7FFFFFFF


def apply_run_seed(session: Any, spec: ModelSpec, *parts: Any) -> int | None:
    """Put the run's derived seed into an Ollama session's request options; returns it (None for API models)."""
    opts = getattr(session, "options", None)
    if spec.provider != "ollama" or not isinstance(opts, dict):
        return None
    seed = run_seed(*parts)
    if seed is not None:
        opts["seed"] = seed
    return seed


def ollama_block(session: Any, spec: ModelSpec) -> dict | None:
    """Local-model facts for a run record (rule 7.6: model versions recorded). num_ctx is what was
    actually requested, digest the exact weights served, prompt_tokens [prompt_eval_count (the
    whole prompt), prompt_eval_cached_count (the cached part of it)] per request. None for API models."""
    if spec.provider != "ollama":
        return None
    return {"num_ctx": getattr(session, "options", {}).get("num_ctx", spec.num_ctx or config.OLLAMA.get("num_ctx")),
            "think": config.OLLAMA.get("think"), "digest": getattr(session, "digest", None),
            "prompt_tokens": getattr(session, "prompt_tokens", None),
            "peak_prompt_tokens": getattr(session, "peak_prompt_tokens", None),
            # decoding actually sent, where the temperature came from, and the server that ran it
            "seed": getattr(session, "options", {}).get("seed"),
            "seed_base": config.OLLAMA.get("seed"),
            "temperature": getattr(session, "options", {}).get("temperature"),
            "temperature_source": getattr(session, "temperature_source", None),
            "server_version": getattr(session, "server_version", None),
            "guard_chars_per_token": getattr(session, "guard_chars_per_token", None),
            "num_predict": getattr(session, "options", {}).get("num_predict")}


def run_agent(case_id: str, *, backend: Any, spec: ModelSpec, run_id: str | None = None,
              cost_log: CostLog | None = None, session_factory: SessionFactory = open_session,
              caps: Caps | None = None, attempt: int = 1, feedback: str | None = None,
              previous_diagnosis: dict | None = None, max_cost_usd: float | None = None,
              repeat: int = 1, held_out: HeldOutPass | None = None) -> dict:
    """Run the agent on one case. Returns a JSON-serialisable run record (never raises for
    model or API problems; those become the record's `status`). A test case needs `held_out`, a pass
    from guards.open_held_out() (the M2 freeze check); without it only dev cases run."""
    assert_cases_allowed([case_id], held_out)
    run_id = run_id or new_run_id("agent")
    caps = caps or config.AGENT_CAPS
    cost_log = cost_log or CostLog()
    tools = CaseTools(backend, case_id)
    alert = tools.alert()
    assert_store_version(alert)
    services = list(alert.get("case", {}).get("services") or [])

    session = session_factory(spec, prompts.AGENT_SYSTEM, TOOL_SPECS + [SUBMIT_DIAGNOSIS_SPEC],
                              config.reply_cap(spec, caps.max_tokens))
    apply_run_seed(session, spec, "agent", case_id, repeat, attempt)
    res = tool_loop(
        session=session, tools=tools, submit_name="submit_diagnosis",
        validate=lambda d: validate_diagnosis(d, case_id=case_id, known_services=services or None,
                                      require_version=SCHEMA_VERSION),
        caps=caps, max_submit_attempts=config.MAX_SUBMIT_ATTEMPTS,
        first_message=prompts.agent_first_message(alert, feedback, previous_diagnosis),
        cost_log=cost_log, spec=spec, run_id=run_id, case_id=case_id, role="agent",
        max_cost_usd=max_cost_usd)

    diagnosis = None
    if res.status == "submitted":
        diagnosis = dict(res.submission)
        diagnosis["produced_by"] = {"model_id": spec.model_id, "provider": spec.provider,
                                    "agent_version": config.AGENT_VERSION, "run_id": run_id,
                                    "attempt": attempt}
    seen = tools.seen_evidence_ids()
    cited = cited_evidence_ids(diagnosis) if diagnosis else []
    return {
        "record_type": "agent_run", "run_id": run_id, "case_id": case_id, "attempt": attempt,
        "model_key": spec.key, "model_id": spec.model_id, "provider": spec.provider,
        "served_models": res.served_models, "effort": spec.effort,
        "agent_version": config.AGENT_VERSION, "interface_version": INTERFACE_VERSION,
        "diagnosis_schema_version": SCHEMA_VERSION, "roster_frozen": config.in_frozen_roster(spec.key),
        # Store version of the case actually read (cases.schema_version), for replay (rule 7.6).
        "store_schema_version": alert.get("case", {}).get("schema_version"),
        # Local-model settings that change what the model can see (e.g. a truncated context).
        "ollama": ollama_block(session, spec),
        "status": res.status, "diagnosis": diagnosis,
        "rejected_submission": res.submission if res.status == "invalid_submission" else None,
        "validation_errors": res.validation_errors, "refusal_category": res.refusal_category,
        "error": res.error,
        "turns": res.turns, "tool_calls_used": res.tool_calls_used, "tool_calls_not_run": res.tool_calls_not_run,
        "submit_attempts": res.submit_attempts,
        "caps": caps.__dict__, "usage": res.usage.as_dict(), "cost_usd": res.cost_usd,
        "latency_s": res.latency_s,
        "tool_calls": [c.__dict__ for c in tools.calls],
        "shown_evidence_ids": sorted(tools.shown_evidence_ids),   # e.g. the alert, shown in the first message
        # For claim-consistency (Sonika) and check 1 (Rohit): cited IDs no tool ever returned.
        "cited_but_unseen_evidence_ids": [e for e in cited if e not in seen],
        "finished_at": datetime.now(UTC).isoformat(),
    }


def save_record(record: dict, path) -> None:
    from pathlib import Path
    import os
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Atomic: a kill mid-write must not leave a half-written record that a resume would take as done (D16 (5)).
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, default=str)
    os.replace(tmp, p)
