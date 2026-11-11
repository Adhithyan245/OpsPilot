"""Validity checks that come before any Gate 1 rule (docs/eval/gate1_rules.md §3, Tier 0 and Tier 1).

A failed check does not stop the report: everything that can still be computed is, and the report is
marked "not valid for decisions". Each check says which parts of the report it taints (`affects`):
'all', 'cost' (G1d, G1f and every cost figure), 'judge' (the judge arm and G1e). The cut-offs for the
non-submitted share and for the pilot size are `[TBD: team]`, so those are reported, not judged.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .. import adapters as ad
from ..build import RunInputs, build_run_table
from ..config import EvalConfig
from ..cost import agent_spend, judge_spend
from ..errors import CostError, JoinError, MissingRecordError
from ..guards import PROJECT_ROOT, open_text
from ..status import agent_status_counts
from .inputs import SweepInputs

AGENT_TOML = PROJECT_ROOT / "configs" / "agent.toml"


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    status: str                       # pass | fail | info | placeholder
    detail: str
    affects: tuple[str, ...] = ()     # which parts a failure taints: all | cost | judge


@dataclass(frozen=True)
class Validity:
    checks: tuple[Check, ...]

    @property
    def failed(self) -> tuple[Check, ...]:
        return tuple(c for c in self.checks if c.status == "fail")

    @property
    def valid_for_decisions(self) -> bool:
        return not self.failed

    def tainted(self, tag: str) -> bool:
        """True if a failed check taints `tag` (or taints everything)."""
        return any("all" in c.affects or tag in c.affects for c in self.failed)


@dataclass(frozen=True)
class BuiltSweep:
    run_inputs: RunInputs
    judge_included: bool
    checks: tuple[Check, ...]         # problems met while building the run table


def build_sweep(inputs: SweepInputs, config: EvalConfig) -> BuiltSweep:
    """The run table for the sweep. If the judge pass is incomplete (a submitted diagnosis with no judge
    run) the judge arm is left out and a failed check says so; any other input problem raises."""
    cases = list(inputs.cases)
    judge = list(inputs.judge_records) if inputs.judge_records else None
    try:
        return BuiltSweep(build_run_table(cases, inputs.agent_records, config, judge_records=judge), judge is not None, ())
    except MissingRecordError as e:
        if judge is None or "judge run" not in str(e):
            raise
        check = Check("judge_complete", "Judge pass complete", "fail",
                      f"{e} The judge arm is left out of this report.", ("judge",))
        return BuiltSweep(build_run_table(cases, inputs.agent_records, config), False, (check,))


def _unpriced(entries, role: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for e in entries or ():
        if e.role == role and (e.price_missing or e.cost_usd is None):
            out[e.model_key] = out.get(e.model_key, 0) + 1
    return out


def sign_off_state(agent_toml: Path = AGENT_TOML) -> Check:
    with open_text(agent_toml) as fh:
        g = tomllib.loads(fh.read()).get("gate1", {})
    date = g.get("signed_off_date", "")
    if not g.get("signed_off"):
        return Check("sign_off", "Gate 1 sign-off", "info", "Not signed off: every threshold is a proposal.")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
        return Check("sign_off", "Gate 1 sign-off", "info", f"Signed off on {date}.")
    return Check("sign_off", "Gate 1 sign-off", "info",
                 f"signed_off is true but the date is {date!r}, not YYYY-MM-DD: the thresholds are proposals "
                 "pending the team's agreement.")


def run_validity(inputs: SweepInputs, built: BuiltSweep, config: EvalConfig, *,
                 agent_toml: Path = AGENT_TOML, n_pilot_submitted: int | None = None) -> Validity:
    table, runs = built.run_inputs.table, built.run_inputs.runs
    cases = list(inputs.cases)
    checks: list[Check] = list(built.checks)

    # 1. sweep completeness: every case has a saved repeat-1 record for every model
    statuses = agent_status_counts(table, cases, runs)
    by_model = {s.model_key: s for s in statuses}
    absent = [k for k in inputs.model_keys if k not in by_model]
    missing = {s.model_key: s.missing_cases for s in statuses if s.missing_cases}
    for k in absent:
        missing[k] = tuple(cases)
    stopped = (inputs.summary or {}).get("stopped")
    if missing:
        detail = "; ".join(f"{k}: {len(v)} missing ({', '.join(v[:5])}{', ...' if len(v) > 5 else ''})"
                           for k, v in sorted(missing.items()))
        if stopped:
            detail += f". The sweep stopped ({stopped}): finish the resume before judging this check."
        checks.append(Check("sweep_complete", "Sweep complete (missing = 0)", "fail", detail, ("all",)))
    else:
        checks.append(Check("sweep_complete", "Sweep complete (missing = 0)", "pass",
                            f"every one of the {len(cases)} cases has a repeat-1 record for each of "
                            f"{len(inputs.model_keys)} model(s)."))

    # 2. unpriced calls (cost validity, hard)
    if inputs.agent_cost_entries is None:
        checks.append(Check("cost_log", "Agent cost log found", "fail",
                            f"{inputs.sweep_dir / 'cost_log.jsonl'} not found: no cost figure can be computed.",
                            ("cost",)))
    else:
        bad = _unpriced(inputs.agent_cost_entries, "agent")
        bad_j = _unpriced(inputs.judge_cost_entries, "judge")
        if bad or bad_j:
            checks.append(Check("unpriced_calls", "Unpriced calls = 0", "fail",
                                f"agent log {dict(sorted(bad.items()))}, judge log {dict(sorted(bad_j.items()))} (per model_key): the cost "
                                "per case is understated until the prices are supplied.", ("cost",)))
        else:
            checks.append(Check("unpriced_calls", "Unpriced calls = 0", "pass", "no unpriced call in the cost logs."))
            try:                                                       # run costs agree with the cost log
                agent_spend(inputs.agent_cost_entries, runs, cases)
                if inputs.judge_cost_entries is not None and built.judge_included:
                    judge_spend(inputs.judge_cost_entries, built.run_inputs.judge_costs, runs, cases)
                checks.append(Check("cost_agrees", "Run costs agree with the cost log", "pass",
                                    "each saved run's cost_usd equals the sum of its cost-log lines."))
            except (CostError, JoinError) as e:
                checks.append(Check("cost_agrees", "Run costs agree with the cost log", "fail", str(e), ("cost",)))

    # 3. non-submitted share (reported; the cut-off is [TBD: team])
    parts = [f"{s.model_key}: {s.counts['submitted']}/{s.n} submitted, c_max {s.c_max:.3f}, non-submitted "
             f"{1 - s.c_max:.3f}" for s in statuses]
    checks.append(Check("non_submitted", "Non-submitted share", "info",
                        "; ".join(parts) + ". No cut-off is set ([TBD: team], gate1_rules.md §3 Tier 1), so it is not judged."))

    # 4. pilot size (reported; the minimum is [TBD: team])
    if n_pilot_submitted is not None:
        checks.append(Check("pilot_size", "Usable pilot diagnoses", "info",
                            f"{n_pilot_submitted} submitted attempt-1 diagnoses in the pilot; no minimum is set ([TBD: team])."))

    # 5. billing reconciliation (Adhi, by hand) and the sign-off state
    checks.append(Check("billing", "Billing reconciliation", "placeholder",
                        "Adhi to fill: logged total minus the provider billing dashboard, in USD and as a share of "
                        "billed (gate1_rules.md §3, Tier 0). Not computed here."))
    checks.append(sign_off_state(agent_toml))
    return Validity(tuple(checks))
