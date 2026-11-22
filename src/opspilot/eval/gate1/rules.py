"""Evaluate each Gate 1 rule in the §3 precedence order (docs/eval/gate1_rules.md).

For every rule the result shows its inputs, the threshold from `configs/eval.toml` (or "threshold unset:
<key>"), and one of: holds / does_not_hold / applies (the rule says "always") / not_yet_computable, with what
is missing. This module reports what the rules say. It takes no decision: the wording is "the rules give",
the lead question is labelled provisional until G1a has run and persisted, and a measurement that cannot be
trusted is flagged, not smoothed over.

Order shown: Tier 0/1 validity, then G1a (with "persists"), G1b, G1d, G1f, then G1c and G1e, which change no
lead question or model and are ranked by nothing (§3, "Independent of the order above").
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from ..config import EvalConfig
from .agreement_sets import AgreementSet
from .g1c import KAPPA_KEY, G1cSummary, g1c_inputs, show_order, why_not_valid
from .inputs import ReservedInfo, SweepInputs
from .metrics import ModelMetrics, SweepMetrics
from .validity import BuiltSweep, Validity

_EPS = 1e-12
HOLDS, NOT_HOLD, APPLIES, NOT_YET = "holds", "does_not_hold", "applies", "not_yet_computable"
NOT_VALID = "not_valid"    # computed, but the measurement it rests on fails its validity condition (G1c: second-coder agreement)
PROPOSAL = "proposal"      # the outcome rests on a pending proposal value (Gate 1 is not signed off): not a decision


@dataclass(frozen=True)
class RuleResult:
    rule: str
    title: str
    status: str                                   # holds | does_not_hold | applies | not_yet_computable | not_valid
    says: str                                     # "the rule gives ..." (what the rule says, not a decision)
    inputs: dict
    thresholds: dict                              # name -> {"key", "value", "note"}
    missing: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    tainted: bool = False                         # a failed validity check touches an input of this rule
    proposal_outcome: str | None = None           # status="proposal": what the rule would give if the proposals were signed off


@dataclass(frozen=True)
class Lead:
    value: str
    provisional: bool
    reason: str


@dataclass(frozen=True)
class RulesReport:
    results: tuple[RuleResult, ...]
    lead: Lead
    main_study_models: dict                       # what G1d gives: {"top": ..., "second": ..., "status": ...}


def _thr(config: EvalConfig, name: str, key: str) -> dict:
    v = config.get(key)
    return {name: {"key": key, "value": v, "note": None if v is not None else f"threshold unset: {key}"}}


def _pct(x):
    return None if x is None else round(100 * x, 4)


# ---------------------------------------------------------------------------------------------------
# G1d (first, because G1b's "best model" is the G1d top model, §3 tier 3)
# ---------------------------------------------------------------------------------------------------

def _g1d(models: tuple[ModelMetrics, ...], config: EvalConfig, inputs: SweepInputs, validity: Validity):
    thr = _thr(config, "delta_ac1_points", "gate1.delta_ac1_points")
    delta = config.get("gate1.delta_ac1_points")
    tainted = validity.tainted("cost")
    notes = ["Which number the rules compare (point estimate or CI bound) is [TBD: team] (§0): point estimates "
             "are used here and the intervals are shown in the model tables."]
    frozen = bool(inputs.manifest.get("roster_frozen", False))
    if not frozen:
        notes.append("This sweep's roster is not frozen: only frozen-roster models are eligible (task 1.3), so G1d, "
                     "and G1b (whose best model is the G1d top model), are not yet computable. The would-be top and "
                     "second models are shown as candidates only.")
    ac = {m.model_key: m.ac1.point for m in models}
    # D9 (e): every roster model costs $0 (D8), so the tie-break is time per case (saved repeat-1 agent wall-clock
    # seconds / N; a missing repeat-1 run makes it not computable, never 0). Cost per case is still reported, for provenance.
    cost = {m.model_key: m.cost.time_per_case.point for m in models}
    ins = {"ac1": ac, "time_per_case_s_g1d": cost,
           "cost_per_case_g1d": {m.model_key: m.cost.cost_per_case.point for m in models}, "n_cases": len(inputs.cases)}
    if any(v is None for v in ac.values()):
        return RuleResult("G1d", "Main-study models", NOT_YET, "nothing yet (not computable)", ins, thr,
                          ("AC@1 for every model",), tuple(notes), tainted), {"status": NOT_YET}
    best = max(ac.values())
    tied = [k for k, v in ac.items() if abs(v - best) <= _EPS]
    top, missing = None, []
    if len(tied) == 1:
        top = tied[0]
    elif any(cost[k] is None for k in tied):
        missing.append("time per case (D9 (e)) for the models tied on AC@1, to break the tie (§3 tier 3)")
    else:
        lo = min(cost[k] for k in tied)
        low = [k for k in tied if abs(cost[k] - lo) <= _EPS]
        if len(low) == 1:
            top = low[0]
            notes.append(f"Tie on AC@1 between {sorted(tied)} broken by the lower time per case (D9 (e), §3 tier 3).")
        else:
            missing.append(f"a tie on AC@1 and on time between {sorted(low)}: the rule is silent")
    second = None
    if top is not None and delta is not None:
        eligible = [k for k in ac if k != top and ac[k] >= ac[top] - delta / 100 - _EPS]
        ins["within_delta"] = sorted(eligible)
        if not eligible:
            notes.append("No other model is within delta of the top model: the rule gives no second model. D13 (c) "
                         "(PR #67, pending merge) decides this case: the main study uses the top model alone, and the "
                         "second model stays a Should-tier item.")
        elif any(cost[k] is None for k in eligible):
            missing.append("time per case (D9 (e)) for the models within delta")
        else:
            lo = min(cost[k] for k in eligible)
            low = [k for k in eligible if abs(cost[k] - lo) <= _EPS]
            if len(low) > 1:                                    # then the higher AC@1; then [TBD]
                hi = max(ac[k] for k in low)
                low = [k for k in low if abs(ac[k] - hi) <= _EPS]
            if len(low) == 1:
                second = low[0]
            else:
                notes.append(f"Models {sorted(low)} are still tied after time and AC@1: the rule is silent [TBD: team].")
    elif delta is None:
        missing.append(thr["delta_ac1_points"]["note"])
    ins.update({"top": top, "second": second})
    status = APPLIES if top is not None and not missing else NOT_YET
    says = (f"top model {top}" + (f", second model {second}" if second else
            ", no second model") if top else "no top model yet")
    if not frozen:
        # only frozen-roster models are eligible (task 1.3), so nothing is computable yet: the would-be models are
        # shown as candidates, and nothing downstream (G1b's best model) may use them
        ins.update({"top": None, "second": None, "candidate_top": top, "candidate_second": second})
        missing.append("a frozen roster (task 1.3): manifest.roster_frozen is false, so no model of this sweep is "
                       "eligible yet")
        says = "nothing yet (not computable): the roster is not frozen"
        return (RuleResult("G1d", "Main-study models (top model + fastest model within delta)", NOT_YET, says, ins, thr,
                           tuple(missing), tuple(notes), tainted),
                {"status": NOT_YET, "top": None, "second": None})
    return (RuleResult("G1d", "Main-study models (top model + fastest model within delta)", status, says, ins, thr,
                       tuple(missing), tuple(notes), tainted),
            {"status": status, "top": top, "second": second})


def _g1b(models, config, validity, top):
    thr = {**_thr(config, "rate_threshold", "gate1.g1b_rate_threshold"), **_thr(config, "tau", "gate1.tau")}
    tainted = validity.tainted("all")
    if top is None:
        return RuleResult("G1b", "Wrong-but-confident rate of the best model", NOT_YET, "nothing yet (not computable)", {}, thr,
                          ("the G1d top model (G1b's best model is the G1d top model, §3 tier 3), which needs a "
                           "frozen roster and a computable G1d",), (), tainted)
    m = next(x for x in models if x.model_key == top)
    g = m.g1b
    ins = {"best_model": top, "tau": g.tau, "n_wrong_confident": g.n_wrong_confident, "n_submitted": g.n_submitted,
           "n_cases": g.n_cases, "rate_over_submitted": g.rate_submitted.point, "rate_over_n": g.rate_n.point,
           "rate_over_submitted_interval": g.rate_submitted.cluster}
    t = thr["rate_threshold"]["value"]
    if t is None:
        return RuleResult("G1b", "Wrong-but-confident rate of the best model", NOT_YET, "nothing yet (not computable)", ins, thr,
                          (thr["rate_threshold"]["note"],), (), tainted)
    if g.rate_submitted.point is None:
        return RuleResult("G1b", "Wrong-but-confident rate of the best model", NOT_YET, "nothing yet (not computable)", ins, thr,
                          ("the rate is undefined: no diagnosis was submitted (§3 tier 1)",), (), tainted)
    holds = g.rate_submitted.point < t
    says = ("RQ3 (cost) and RQ2 (poisoning) lead, unless G1a overrides (§3)" if holds else
            "the rule changes nothing: the rate is not below the threshold")
    return RuleResult("G1b", "Wrong-but-confident rate of the best model", HOLDS if holds else NOT_HOLD, says, ins, thr,
                      (), ("The rate is over the model's submitted diagnoses; the rate over N is shown beside it.",),
                      tainted)


def _g1a(pilot: AgreementSet | None, remeasure: AgreementSet | None, config, pilot_model):
    thr = {**_thr(config, "agreement_threshold", "gate1.g1a_agreement_threshold"),
           **_thr(config, "epsilon_points", "gate1.epsilon_points")}
    t = thr["agreement_threshold"]["value"]
    ins: dict = {"pilot_model": pilot_model}
    notes = [f"The pilot uses the diagnoses of {pilot_model!r}, given on the command line. D9 (b) says the pilot model is the "
             "top sweep model or a model of its family; this report does not check that."
             if pilot_model else "The pilot model (whose diagnoses the pilot uses) is the top sweep model or a model of its "
             "family (D9 (b)); it must be named with --pilot-model."]
    if pilot is None:
        return (RuleResult("G1a", "Agreement of the prototype and the BARO-agreement filter", NOT_YET, "nothing yet (not computable)", ins, thr,
                           ("the 30-case BARO-agreement pilot (task 1.7): --pilot-verdicts, --pilot-cases, --pilot-model",
                            "G1a 'persists' additionally needs the strengthened checks 4, 5 and 7 and the disjoint "
                            "re-measurement set"), tuple(notes), False), {"ran": False, "holds": None, "persists": None})
    if pilot.agreement is None:
        return (RuleResult("G1a", "Agreement of the prototype and the BARO-agreement filter", NOT_YET, "nothing yet (not computable)", ins, thr,
                           (f"the pilot verdict records do not cover the pilot: {pilot.reason}",), tuple(notes), False),
                {"ran": False, "holds": None, "persists": None})
    a = pilot.agreement
    ins.update({"pilot_cases": a.n_cases, "n_submitted": a.n_submitted, "n_not_submitted": a.n_not_submitted,
                "n_no_stored_run": a.n_no_stored_run, "verifier_config_sha256": pilot.verifier_config_sha256,
                "n_agree": a.n_agree, "n_both_accept": a.n_both_accept, "n_both_not_accept": a.n_both_not_accept,
                "n_opspilot_only": a.n_opspilot_only, "n_filter_only": a.n_filter_only, "rate": a.rate,
                "p2_difference_opspilot_minus_filter": None if pilot.p2_difference is None else pilot.p2_difference.point})
    if a.rate is None or t is None:
        miss = ["no submitted diagnosis in the pilot: the rate is undefined"] if a.rate is None else [thr["agreement_threshold"]["note"]]
        return (RuleResult("G1a", "Agreement of the prototype and the BARO-agreement filter", NOT_YET, "nothing yet (not computable)", ins, thr,
                           tuple(miss), tuple(notes), False), {"ran": False, "holds": None, "persists": None})
    first = a.rate >= t - _EPS
    # "persists": the re-measured rate on the disjoint set is still at or above the threshold
    persists_status, persists_rate = NOT_YET, None
    pmiss: list[str] = []
    if not first:
        persists_status = "not_applicable"
    elif remeasure is None:
        pmiss.append("the strengthened checks 4, 5 and 7 and the disjoint re-measurement set: --remeasure-verdicts, "
                     "--remeasure-cases")
    elif remeasure.agreement is None or remeasure.agreement.rate is None:
        pmiss.append(f"the re-measurement set could not be computed: {remeasure.reason or 'no submitted diagnosis'}")
    else:
        persists_rate = remeasure.agreement.rate
        persists_status = HOLDS if persists_rate >= t - _EPS else NOT_HOLD
        ins["remeasure"] = {"n_cases": remeasure.n_cases, "n_submitted": remeasure.agreement.n_submitted,
                            "n_not_submitted": remeasure.agreement.n_not_submitted,
                            "n_no_stored_run": remeasure.agreement.n_no_stored_run,
                            "verifier_config_sha256": remeasure.verifier_config_sha256, "rate": persists_rate,
                            "p2_difference_opspilot_minus_filter": None if remeasure.p2_difference is None
                            else remeasure.p2_difference.point}
    ins["persists"] = {"status": persists_status, "rate": persists_rate}
    p2 = pilot.p2_difference if remeasure is None else remeasure.p2_difference
    eps = thr["epsilon_points"]["value"]
    if p2 is not None and p2.cluster is not None and eps is not None:
        notes.append(f"P2 (a separate proposal): the upper bound of the 95% interval of OpsPilot minus the filter is "
                     f"{_pct(p2.cluster[1])} points against epsilon {eps}: "
                     f"{'below' if 100 * p2.cluster[1] < eps else 'not below'} epsilon.")
    if first:
        says = ("strengthen checks 4, 5 and 7 first, then re-measure; if agreement persists, switch "
                "to Alternative A (the check-ablation study)")
    else:
        says = "the rule does not hold: agreement is below the threshold, so G1b decides the lead (§3)"
    return (RuleResult("G1a", "Agreement of the prototype and the BARO-agreement filter", HOLDS if first else NOT_HOLD,
                       says, ins, thr, tuple(pmiss), tuple(notes), False),
            {"ran": True, "holds": first, "persists": persists_status})


def _g1f(models, config, validity):
    thr = {**_thr(config, "budget_usd", "gate1.g1f_budget_usd"),
           **_thr(config, "planned_case_runs", "gate1.g1f_planned_case_runs")}
    budget, planned = thr["budget_usd"]["value"], thr["planned_case_runs"]["value"]
    ins = {"measured_cost_per_case_g1d": {m.model_key: m.cost.cost_per_case.point for m in models}}
    tainted = validity.tainted("cost")
    g1f_notes = (("With the $0 budget (D8) and $0 cost per case, the projection can never exceed the budget, so G1f's only "
                "open input is the planned runs (Adhi's call).",) if budget == 0 else ())
    missing = [v["note"] for v in thr.values() if v["note"]]
    if missing:
        missing.append("the planned case runs and repeats (the run plan, Adhi); the reduced number of repeats is "
                       "also [TBD: team]. The budget is $0 (D8)")
        return RuleResult("G1f", "Projected cost against the budget", NOT_YET, "nothing yet (not computable)", ins, thr, tuple(missing),
                          g1f_notes, tainted)
    if any(v is None for v in ins["measured_cost_per_case_g1d"].values()):
        return RuleResult("G1f", "Projected cost against the budget", NOT_YET, "nothing yet (not computable)", ins, thr,
                          ("the measured cost per case (G1d definition) for every model",), g1f_notes, tainted)
    proj = {k: v * planned for k, v in ins["measured_cost_per_case_g1d"].items()}
    ins["projection_usd"] = proj
    over = {k: v > budget for k, v in proj.items()}
    holds = any(over.values())
    return RuleResult("G1f", "Projected cost against the budget", HOLDS if holds else NOT_HOLD,
                      "drop to two models and reduce repeats" if holds else
                      "the rule changes nothing: the projection does not exceed the budget", ins, thr, (), g1f_notes, tainted)


def _g1c(summary: G1cSummary | None, config: EvalConfig) -> RuleResult:
    title = "Check build order"
    thr = _thr(config, "agreement_kappa_min", KAPPA_KEY)
    kappa_min = thr["agreement_kappa_min"]["value"]
    if summary is None:
        return RuleResult("G1c", title, NOT_YET, "nothing yet (not computable)", {}, thr,
                          ("the G1c summary JSON from the failure-mode coding (task 1.8, Sonika): run "
                           "scripts/g1c_failure_modes.py on the fully coded CSV, then pass it with --g1c-summary",),
                          ("Not computable without the summary: the check order comes from the coded failure modes.",), False)
    ins = g1c_inputs(summary, kappa_min)
    full, act = show_order(ins["order_full"]), show_order(ins["order_actionable"])
    resid = ins["residual_m7_m8"]
    notes = [
        f"Residual: {resid['count']} of {resid['of_runs']} coded runs (share {resid['share']:.3f}) are M7/M8, which no check "
        "addresses. The order says nothing about them.",
        "The order is the summary's own, from the main count, which keeps every coded run and decides. Counts are of coded "
        "runs; if the eligible runs were sampled they are sample counts.",
    ]
    exc = ins["excluding_uncatchable"]
    if exc is None:
        notes.append("This summary has no count without the uncatchable runs (summary_version 1): rerun "
                     "scripts/g1c_failure_modes.py to get it.")
    elif exc["n_kept"]:
        notes.append(f"Without the {exc['n_excluded']} run(s) no check can catch ({exc['n_excluded_by_rule']}): order {show_order(exc['order_full'])}; "
                     f"among checks 4, 5 and 7: {show_order(exc['order_actionable'])}. The main count decides; this one is shown beside it.")
    else:
        notes.append("Every coded run is one no check can catch: nothing is left to count without them.")
    sec = ins["second_coder"]
    if sec["complete"] is False:
        notes.append(f"Second coding is incomplete: {sec['n_second_coded']} of the {sec['n_expected_by_rule']} runs the rule expects.")
    if not ins["tie_break"].get("applied"):
        notes.append(f"The wrong-but-confident tie-break was not applied ({ins['tie_break'].get('reason_not_applied')}); "
                     "ties are left [TBD: team].")
    bad = why_not_valid(summary, kappa_min)
    if bad is not None:
        ins["not_valid_reason"] = bad
        return RuleResult("G1c", title, NOT_VALID,
                          f"NOT VALID for decisions: {bad}. The order is shown for information only: {full}; among checks 4, 5 and 7: {act}",
                          ins, thr, (), tuple(notes), True)
    return RuleResult("G1c", title, APPLIES, f"build the checks in this order: {full}. Among checks 4, 5 and 7: {act}",
                      ins, thr, (), tuple(notes), False)


def _g1e(models, config, built, validity, inputs, reserved: ReservedInfo):
    thr = _thr(config, "margin_points", "gate1.g1e_margin_points")
    margin = thr["margin_points"]["value"]
    tainted = validity.tainted("judge") or validity.tainted("verdicts")
    notes = ["Which judge model is the one compared with the prototype is [TBD: team]: each judge is shown.",
             "G1e's prototype is the single-pass verifier (D12): configs/verifier_pilot.toml (max_retries = 0), so every router "
             "action is final. This is not a result about the main study's retry loop."]
    cases = set(inputs.cases)
    # reserved cases (D6 / D12 / V4): said explicitly
    if reserved.available:
        in_sweep = sorted(reserved.ids & cases)
        with_records = {r.data["case_id"] for r in inputs.verdict_records}
        lacking = [c for c in in_sweep if c not in with_records]
        notes.append(f"Reserved cases (D6, extended to G1e by D12): {len(in_sweep)} of the {len(cases)} sweep cases are in the reserved groups. "
                     "They are INCLUDED in this measurement: D6 lets reserved groups count normally in measurements that tune "
                     "nothing, and D12 extends that to G1e (rule V4 only bars inspecting or tuning on them). The prototype is "
                     "the single-pass verifier, configs/verifier_pilot.toml (max_retries = 0), as in the G1a pilot (D12)."
                     + (f" Verdict records are missing for {len(lacking)} of them; if Rohit's V4 guard kept the verifier off "
                        "them, G1e cannot include them." if lacking else ""))
    else:
        notes.append("Reserved cases (D6, extended to G1e by D12): the reserved file is not available (" + str(reserved.reason) + "), so it "
                     "cannot be told which sweep cases are reserved. All sweep cases are used.")
    if not built.verdict_included:
        why = next((c.detail for c in validity.checks if c.id == "verdicts_complete"), None)
        return RuleResult("G1e", "Judge versus prototype", NOT_YET, "nothing yet (not computable)", {}, thr,
                          ("OpsPilot prototype verdict records on all sweep cases: --sweep-verdicts"
                           + (f" ({why})" if why else ""),), tuple(notes), tainted)
    if margin is None:
        return RuleResult("G1e", "Judge versus prototype", NOT_YET, "nothing yet (not computable)", {}, thr, (thr["margin_points"]["note"],),
                          tuple(notes), tainted)
    entries, miss = [], []
    for m in models:
        for jk, j in sorted(m.judges.items()):
            gap = j.gap_vs_opspilot_c_ops
            if gap.point is None:
                miss.append(f"{m.model_key}/{jk}: {gap.note or 'gap undefined'}")
                continue
            entries.append({"model": m.model_key, "judge": jk, "gap_points": _pct(gap.point),
                            "gap_interval_points": None if gap.cluster is None else [_pct(gap.cluster[0]), _pct(gap.cluster[1])],
                            "judge_precision_c_ops": j.matched_precision_c_ops.point,
                            "judge_realised_coverage": j.matched_coverage_c_ops.point,
                            "matches": abs(100 * gap.point) <= margin + _EPS})
    if not entries and not built.judge_included:
        miss.append("the judge arm")
    status = NOT_YET if not entries else APPLIES
    says = ("continue either way; the head-to-head is reported as found" if entries else "nothing yet (not computable)")
    return RuleResult("G1e", "Judge versus prototype", status, says, {"comparisons": entries}, thr, tuple(miss),
                      tuple(notes), tainted)


# ---------------------------------------------------------------------------------------------------

def _label_proposal(r: RuleResult) -> RuleResult:
    """Without sign-off, a holds / does_not_hold / applies outcome that used a pending threshold is a proposal."""
    if r.status in (HOLDS, NOT_HOLD, APPLIES) and any(v["value"] is not None for v in r.thresholds.values()):
        return replace(r, status=PROPOSAL, proposal_outcome=r.status, tainted=True,
                       says=f"PROPOSAL, not a decision (Gate 1 is not signed off). If the proposed thresholds were signed "
                            f"off, the rule would give: {r.says}")
    return r


def evaluate_rules(inputs: SweepInputs, built: BuiltSweep, validity: Validity, metrics: SweepMetrics,
                   config: EvalConfig, *, pilot: AgreementSet | None = None, remeasure: AgreementSet | None = None,
                   pilot_model: str | None = None, reserved: ReservedInfo,
                   g1c: G1cSummary | None = None) -> RulesReport:
    g1d, g1d_state = _g1d(metrics.models, config, inputs, validity)
    g1a, a_state = _g1a(pilot, remeasure, config, pilot_model)
    g1b = _g1b(metrics.models, config, validity, g1d_state.get("top"))
    g1f = _g1f(metrics.models, config, validity)
    g1e = _g1e(metrics.models, config, built, validity, inputs, reserved)

    # the lead question, by the §3 precedence: G1a first, then G1b. Never decided here.
    if not a_state["ran"]:
        lead = Lead("undetermined: Alternative A or RQ3 and RQ2", True,
                    "G1a has not run (the pilot is missing or incomplete), so the lead is provisional and G1b's "
                    "outcome is held, not applied (§3).")
    elif a_state["holds"]:
        if a_state["persists"] == HOLDS:
            lead = Lead("Alternative A (the check-ablation study)", False,
                        "G1a holds and agreement persists after strengthening: Alternative A leads and G1b does not "
                        "change the lead (§3).")
        elif a_state["persists"] == NOT_HOLD:
            lead = (Lead("RQ3 (cost) and RQ2 (poisoning)", False, "G1a held but agreement did not persist, so G1b decides (§3) "
                         "and its rate is below the threshold.") if g1b.status == HOLDS else
                    Lead("no change from the rules", False, "G1a held but agreement did not persist, so G1b decides (§3); "
                         "its rate is not below the threshold or could not be computed."
                         if g1b.status != NOT_YET else "G1b could not be computed."))
        else:
            lead = Lead("undetermined: Alternative A or RQ3 and RQ2", True,
                        "G1a held on the pilot but 'persists' has not been measured yet (strengthening and the disjoint "
                        "re-measurement set are needed), so the lead is provisional and G1b's outcome is held (§3).")
    else:
        lead = (Lead("RQ3 (cost) and RQ2 (poisoning)", False, "G1a does not hold, so G1b decides (§3), and its rate is "
                     "below the threshold.") if g1b.status == HOLDS else
                Lead("no change from the rules", False, "G1a does not hold, so G1b decides (§3); its rate is not below the "
                     "threshold." if g1b.status == NOT_HOLD else "G1a does not hold; G1b could not be computed."))

    validity_result = RuleResult(
        "Tier 0/1", "Validity and measurements", HOLDS if validity.valid_for_decisions else NOT_HOLD,
        "valid for decisions" if validity.valid_for_decisions else "NOT VALID FOR DECISIONS: "
        + "; ".join(c.title for c in validity.failed),
        {"checks": [{"id": c.id, "status": c.status, "title": c.title} for c in validity.checks]}, {}, (), (), False)
    results = (validity_result, g1a, g1b, g1d, g1f, _g1c(g1c, config), g1e)
    main = {"top": g1d_state.get("top"), "second": g1d_state.get("second"), "status": g1d_state["status"]}
    if not validity.signed_off:
        results = (results[0],) + tuple(_label_proposal(x) for x in results[1:])
        lead = Lead(lead.value, True, "Gate 1 is not signed off, so every threshold is a proposal and this lead is a "
                    "proposal, not a decision. " + lead.reason)
        if main["status"] in (HOLDS, NOT_HOLD, APPLIES):
            main = {**main, "status": PROPOSAL, "proposal_outcome": main["status"]}
    return RulesReport(results, lead, main)
