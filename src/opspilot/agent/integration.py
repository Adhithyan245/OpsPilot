"""End-to-end integration (Adhi): plug the agent into Rohit's router retry loop (task 2.3).

    from opspilot.agent.integration import make_diagnose
    from opspilot.router import run_retry_loop
    diagnose = make_diagnose("re2-tt-004", spec=config.MODELS["opus-5.5"], max_cost_usd=1.0,
                             cost_log=CostLog("data/runs/<sweep_id>/cost_log.jsonl"))
    records = run_retry_loop("re2-tt-004", diagnose, verify,
                             sweep_run="data/runs/<sweep_id>/opus-5.5/re2-tt-004.json")

`make_diagnose` returns the `diagnose(attempt, feedback, previous_diagnosis)` callable that
`opspilot.router.run_retry_loop` expects. Each call is a NEW agent run (its own run_id) with the
verifier's feedback and the previous diagnosis in the first message, so attempt N never sees
attempt N-1's tool results, only what the verifier said about them.

- One spending limit covers all attempts of the case: each attempt gets what is left, and an
  attempt with nothing left raises CaseBudgetExhausted before any model call.
- Every attempt is written to `cost_log`, which is required: pass the sweep's own
  `<sweep>/cost_log.jsonl`, so retry spend sits next to the first pass it belongs to and the
  harness finds it (no silent fallback to a default log).
- This module saves nothing. The router saves each retry's run record in one place,
  `<verifier root>/runs/<case_id>/<run_id>.json` (Rohit, PR #12). With `sweep_run=`, the sweep's
  first-pass record is attempt 1 and `diagnose` is only called for attempts 2 and up; without it,
  `diagnose` also runs attempt 1.
- The dev-split guard applies (run_agent checks it). The Gate 1 guard does not: retries are
  Stage 2 work, which comes after Gate 1.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .config import ModelSpec
from .cost import CostLog
from .loop import new_run_id, run_agent

Diagnose = Callable[[int, "str | None", "dict | None"], dict]


class CaseBudgetExhausted(RuntimeError):
    """Raised before any model call when the case's spend limit is already used up."""


def _default_backend(run_id: str):
    from opspilot.tools.backend import EvidenceTools
    return EvidenceTools(run_id=run_id)


def make_diagnose(case_id: str, *, spec: ModelSpec, max_cost_usd: float | None = None,
                  cost_log: CostLog,
                  backend_factory: Callable[[str], Any] = _default_backend,
                  session_factory=None, held_out=None) -> Diagnose:
    spent = {"usd": 0.0}

    def diagnose(attempt: int, feedback: str | None, previous_diagnosis: dict | None) -> dict:
        if attempt > 1 and (feedback is None or previous_diagnosis is None):
            raise ValueError(f"attempt {attempt} needs the verifier's feedback and the previous diagnosis")
        rid = new_run_id(f"agent-{spec.key}")
        remaining = None if max_cost_usd is None else round(max_cost_usd - spent["usd"], 6)
        if remaining is not None and remaining <= 0:
            raise CaseBudgetExhausted(f"{case_id}: spend limit ${max_cost_usd} used up before attempt "
                                      f"{attempt}; no model call made")
        kw = {"session_factory": session_factory} if session_factory else {}
        rec = run_agent(case_id, backend=backend_factory(rid), spec=spec, run_id=rid, cost_log=cost_log,
                        attempt=attempt, feedback=feedback, previous_diagnosis=previous_diagnosis,
                        max_cost_usd=remaining, held_out=held_out, **kw)
        spent["usd"] = round(spent["usd"] + (rec["cost_usd"] or 0), 6)
        return rec

    return diagnose
