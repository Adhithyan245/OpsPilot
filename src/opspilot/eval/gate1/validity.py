"""Validity checks that come before any Gate 1 rule (docs/eval/gate1_rules.md §3, Tier 0 and Tier 1).

A failed check does not stop the report: everything that can still be computed is, and the report is
marked "not valid for decisions". Each check says which parts of the report it taints (`affects`):
'all', 'cost' (G1d, G1f and every cost figure), 'judge' (the judge arm and G1e). The cut-offs for the
non-submitted share and for the pilot size are `[TBD: team]`, so those are reported, not judged.
"""
from __future__ import annotations

import datetime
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
    def signed_off(self) -> bool:
        """True only if the sign-off check ran and passed (a missing check counts as not signed off)."""
        return any(c.id == "sign_off" and c.status == "pass" for c in self.checks)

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
    verdict_included: bool = False    # OpsPilot / BARO-filter verdict records are in the table
    verdict_models: tuple[str, ...] = ()
    verifier_arms: tuple[str, ...] = ()
    rankers_included: bool = False    # BARO / multi-source BARO ranker output
    chance_included: bool = False


def build_sweep(inputs: SweepInputs, config: EvalConfig, valid=None, *, config_archive_dir=None,
                verifier_config=None, final_test: bool = False) -> BuiltSweep:
    """The run table for the sweep. Optional sources that are incomplete are left out and a failed check says
    so: a judge pass with a submitted diagnosis that has no judge run, or verdict records that do not cover
    every submitted diagnosis of the models they are for. Any other input problem raises. `valid` (the valid
    services per case) is needed for ranker output and the chance arm."""
    cases = list(inputs.cases)
    runs = ad.parse_agent_runs(inputs.agent_records)
    by_run = {r.run_id: r for r in runs}
    v_records = list(inputs.verdict_records) or None
    v_models = tuple(sorted({by_run[v.data["diagnosis"]["run_id"]].model_key for v in (v_records or [])
                             if v.data.get("diagnosis", {}).get("run_id") in by_run}))
    arms = tuple(sorted({v.data["arm"] for v in (v_records or [])} & set(ad.VERIFIER_ARMS)))
    use = {"judge": bool(inputs.judge_records), "verdict": v_records is not None}
    rankers = list(inputs.ranker_records) or None
    chance_seed = config.get("chance.seed") if valid is not None else None
    extra = {} if verifier_config is None else {"verifier_config": verifier_config}
    extra = {**extra, "final_test": final_test}
    checks: list[Check] = []
    for _ in range(3):
        try:
            built = build_run_table(
                cases, inputs.agent_records, config,
                judge_records=list(inputs.judge_records) if use["judge"] else None,
                verdict_records=v_records if use["verdict"] else None,
                ranker_records=rankers if valid is not None else None, valid_services=valid,
                chance_seed=chance_seed, verifier_arms=arms or ad.VERIFIER_ARMS,
                verdict_model_keys=v_models if use["verdict"] else None,
                config_archive_dir=config_archive_dir, **extra)
            return BuiltSweep(built, use["judge"], tuple(checks), use["verdict"], v_models if use["verdict"] else (),
                              arms if use["verdict"] else (), rankers is not None and valid is not None,
                              chance_seed is not None)
        except MissingRecordError as e:
            if use["judge"] and "judge run" in str(e):
                use["judge"] = False
                checks.append(Check("judge_complete", "Judge pass complete", "fail",
                                    f"{e} The judge arm is left out of this report.", ("judge",)))
            elif use["verdict"] and "verdict record" in str(e):
                use["verdict"] = False
                checks.append(Check("verdicts_complete", "Verdict records complete", "fail",
                                    f"{e} The verdict arms are left out of this report (so no matched precision at "
                                    "c_ops and no G1e).", ("verdicts",)))
            else:
                raise
    raise AssertionError("unreachable")


def _unpriced(entries, role: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for e in entries or ():
        if e.role == role and (e.price_missing or e.cost_usd is None):
            out[e.model_key] = out.get(e.model_key, 0) + 1
    return out


def sign_off_state(agent_toml: Path = AGENT_TOML) -> Check:
    """Tier 0: Gate 1 is signed off with a real YYYY-MM-DD date (CLAUDE.md §7.2: rules and thresholds are written
    and dated before Stage 1 runs). Without it every threshold is a proposal and the report is not valid for
    decisions (it taints everything); the rules that use a proposal value are labelled "proposal"."""
    with open_text(agent_toml) as fh:
        g = tomllib.loads(fh.read()).get("gate1", {})
    date = g.get("signed_off_date", "")
    if not g.get("signed_off"):
        return Check("sign_off", "Gate 1 sign-off", "fail",
                     "Not signed off (configs/agent.toml [gate1] signed_off is not true): every threshold is a "
                     "proposal, so no rule outcome is a decision.", ("all",))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(date)):
        try:
            datetime.date.fromisoformat(str(date))
        except ValueError:
            pass
        else:
            return Check("sign_off", "Gate 1 sign-off", "pass", f"Signed off on {date}.")
    return Check("sign_off", "Gate 1 sign-off", "fail",
                 f"signed_off is true but signed_off_date is {date!r}, not a real YYYY-MM-DD date: the thresholds are "
                 "proposals pending the team's agreement.", ("all",))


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

    # 3b. judge pass absent: G1e cannot be computed. Information, not a failure (an incomplete pass is the failed
    # 'judge_complete' check from build_sweep)
    if not inputs.judge_records:
        checks.append(Check("judge_pass", "Judge pass present", "info",
                            "No judge records were found, so the judge arm is left out and G1e cannot be computed. "
                            "This is not a failure: run the judge pass (task 1.5) and re-run the report to get G1e."))

    # 3c. verifier variants (the full-system variant). Coverage itself is enforced when the table is built
    # ('verdicts_complete' fails, counts only); with no variant records the variant is simply absent: information.
    if built.verdict_included:
        variants = sorted({r.variant for r in table.primary() if r.arm in ad.VERIFIER_ARMS and r.variant is not None})
        if not variants:
            checks.append(Check("verdict_variants", "Verifier variants (full system)", "info",
                                "variant absent: no full-system verdict records were found, so only the main "
                                "OpsPilot arm is reported. This is not a failure."))
        else:
            checks.append(Check("verdict_variants", "Verifier variants (full system)", "pass",
                                f"variant(s) {', '.join(variants)}: every submitted first-pass diagnosis with a "
                                "main-arm verdict has a verdict in each, and each has one row per case and model, "
                                "the same denominator as the main arm."))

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
