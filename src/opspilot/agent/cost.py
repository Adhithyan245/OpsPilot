"""Per-call cost logging (team rule 7.3: log every API call's cost; Adhi keeps the total).

Every model request appends one line to <runs_dir>/cost_log.jsonl with the model ID, the
token counts the API reported, and the cost computed from the roster prices in
configs/agent.toml. If a price is missing, cost is null and `price_missing` is true: the cost
is never guessed.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from . import config
from .config import ModelSpec
from .models import Usage


def budget_reached(spent: float, cap: float) -> bool:
    """True once spending has used up the budget. A $0 budget (the open-weights sweep, issue #37)
    allows free local calls and stops at the first call that costs anything: with `spent >= cap`
    alone, 0 >= 0 would stop a $0 run before its first case."""
    return spent > cap or (cap > 0 and spent >= cap)


def call_cost(spec: ModelSpec, u: Usage) -> float | None:
    """USD cost of one request, or None if any needed price is missing.

    Anthropic reports input_tokens EXCLUDING cached tokens; cache reads and cache writes are
    reported separately and priced separately."""
    parts = [(u.input_tokens, spec.input_per_mtok), (u.output_tokens, spec.output_per_mtok),
             (u.cache_read_input_tokens, spec.cache_read_per_mtok),
             (u.cache_creation_input_tokens, spec.cache_write_per_mtok)]
    total = 0.0
    for n, price in parts:
        if n:
            if price is None:
                return None
            total += n * price / 1_000_000
    return round(total, 6)


class CostLog:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or config.RUNS_DIR / "cost_log.jsonl")

    def record(self, *, spec: ModelSpec, usage: Usage, run_id: str, case_id: str, role: str,
               request_id: str | None, latency_s: float, served_model: str | None = None,
               digest: str | None = None) -> float | None:
        cost = call_cost(spec, usage)
        entry = {
            "ts": datetime.now(UTC).isoformat(),
            "run_id": run_id, "case_id": case_id, "role": role,   # role: agent | judge
            "model_key": spec.key, "provider": spec.provider, "model_id": spec.model_id,
            "served_model": served_model,
            "digest": digest,   # local weights digest (Ollama); None for API models (rule 7.3: model version)
            "roster_frozen": config.in_frozen_roster(spec.key),
            "usage": usage.as_dict(), "cost_usd": cost, "price_missing": cost is None,
            "request_id": request_id, "latency_s": latency_s,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return cost

    def entries(self) -> list[dict]:
        """Every complete line. A cut-off LAST line (a hard kill mid-write) is skipped, never a line in the
        middle: that would mean a corrupt log, and it still raises. The file itself is never rewritten."""
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as fh:
            lines = [ln for ln in fh.read().split("\n") if ln.strip()]
        out = []
        for i, ln in enumerate(lines):
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                if i == len(lines) - 1:
                    break
                raise
        return out

    def cut_last_line(self) -> bool:
        """True if the last line is cut off (not valid JSON): partial output of an interrupted call."""
        if not self.path.exists():
            return False
        lines = [ln for ln in self.path.read_text(encoding="utf-8").split("\n") if ln.strip()]
        if not lines:
            return False
        try:
            json.loads(lines[-1])
            return False
        except json.JSONDecodeError:
            return True

    def total(self) -> float:
        """Priced spend only. Calls with a missing price are counted by `unpriced_calls()`;
        `summary()` reports both, so the total is never silently understated."""
        return round(sum(e["cost_usd"] or 0 for e in self.entries()), 6)

    def unpriced_calls(self) -> int:
        return sum(1 for e in self.entries() if e["price_missing"])

    def summary(self) -> dict:
        """Totals per model_key/role for THIS log file (agent and judge logs are separate files).

        Caveats for Gate 1 (G1d/G1f), so nobody reads more into these numbers than they hold:
        - cost_per_case_usd = spend / number of distinct cases with at least one logged call in
          this file. It equals spend / N only if every case was attempted.
        - It counts ALL logged spend, including runs cut off by the spending limit (status
          cost_limit). Those runs are not saved and a resumed sweep re-runs the case, so that
          case's spend is counted twice. To exclude it, keep only log lines whose run_id has a
          saved run record.
        - Calls with no price count as $0 here; check unpriced_calls first.
        """
        """Running total plus per-model and per-role breakdown (for the budget check, G1f)."""
        by: dict[str, dict] = {}
        for e in self.entries():
            k = f"{e['model_key']}/{e['role']}"
            s = by.setdefault(k, {"calls": 0, "cost_usd": 0.0, "price_missing_calls": 0,
                                  "cases": set(), "input_tokens": 0, "output_tokens": 0})
            s["calls"] += 1
            s["cost_usd"] += e["cost_usd"] or 0
            s["price_missing_calls"] += int(e["price_missing"])
            s["cases"].add(e["case_id"])
            s["input_tokens"] += e["usage"]["input_tokens"]
            s["output_tokens"] += e["usage"]["output_tokens"]
        for s in by.values():
            s["n_cases"] = len(s.pop("cases"))
            s["cost_usd"] = round(s["cost_usd"], 6)
            s["cost_per_case_usd"] = round(s["cost_usd"] / s["n_cases"], 6) if s["n_cases"] else None
        return {"total_usd": self.total(), "unpriced_calls": self.unpriced_calls(),
                "note": None if not self.unpriced_calls() else
                "total_usd excludes calls with no price in configs/agent.toml",
                "by_model_role": by}
