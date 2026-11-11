"""End-to-end integration (Adhi): plug the agent into Rohit's router retry loop (task 2.3).

    from opspilot.agent.integration import make_diagnose
    from opspilot.router import run_retry_loop
    diagnose = make_diagnose("re2-tt-004", spec=config.MODELS["opus-5.5"], max_cost_usd=1.0,
                             save_dir=Path("data/runs/<sweep_id>/retries"))
    records = run_retry_loop("re2-tt-004", diagnose, verify)

`make_diagnose` returns the `diagnose(attempt, feedback, previous_diagnosis)` callable that
`opspilot.router.run_retry_loop` expects. Each call is a NEW agent run (its own run_id) with the
verifier's feedback and the previous diagnosis in the first message, so attempt N never sees
attempt N-1's tool results, only what the verifier said about them.

- One spending limit covers all attempts of the case: each attempt gets what is left, and an
  attempt with nothing left raises CaseBudgetExhausted before any model call.
- Every attempt is written to the cost log, like any run.
- With `save_dir`, attempt N's run record is saved as `<case_id>.attempt<N>.json`. Attempt 1 of a
  retry chain is a different run from the sweep's first-pass record, so it is not written into the
  sweep's `<model_key>/` folder (the harness reads first passes from there).
- The dev-split guard applies (run_agent checks it). The Gate 1 guard does not: retries are
  Stage 2 work, which comes after Gate 1.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import ModelSpec
from .cost import CostLog
from .loop import new_run_id, run_agent, save_record

Diagnose = Callable[[int, "str | None", "dict | None"], dict]


class CaseBudgetExhausted(RuntimeError):
    """Raised before any model call when the case's spend limit is already used up."""


def _default_backend(run_id: str):
    from opspilot.tools.backend import EvidenceTools
    return EvidenceTools(run_id=run_id)


def make_diagnose(case_id: str, *, spec: ModelSpec, max_cost_usd: float | None = None,
                  cost_log: CostLog | None = None, save_dir: Path | str | None = None,
                  backend_factory: Callable[[str], Any] = _default_backend,
                  session_factory=None) -> Diagnose:
    cost_log = cost_log or CostLog()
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
                        max_cost_usd=remaining, **kw)
        spent["usd"] = round(spent["usd"] + (rec["cost_usd"] or 0), 6)
        if save_dir is not None:
            save_record(rec, Path(save_dir) / f"{case_id}.attempt{attempt}.json")
        return rec

    return diagnose
