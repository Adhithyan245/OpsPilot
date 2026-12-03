"""Per-model metrics for the Gate 1 report (docs/eval/gate1_rules.md §1; metrics.md).

Every number carries its cluster-bootstrap interval (and the case-level sensitivity interval), from the
same shared resamples. Nothing here decides anything. A quantity that cannot be computed (a missing or
unpriced cost log, for example) is `None` with the reason, and the rest is still computed, so the report
can print what it can and mark the rest "not valid for decisions".

Per model: AC@1 and AC@3 (strict variants too), status counts and refusal categories, cost per case by the
G1d definition (saved `repeat = 1` agent spend over N, with the four-way split main / repeats / unsaved /
retries), cost per accepted diagnosis, the G1b wrong-but-confident rate (over submitted diagnoses, with the
rate over N alongside) and, for each judge model, the judge arm: coverage, accepted precision,
false-rejection rate, not-sure rate, AURC, matched precision at c* and c_ops, judge status counts, and the
judge's own spend, kept apart from G1d and G1f.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from ..bootstrap import BootstrapResult, Estimate, MetricKey, bootstrap_costs, bootstrap_metrics
from ..config import EvalConfig
from ..correctness import accuracy, row_credit
from ..cost import ArmCost, SpendReport, agent_spend, arm_costs, judge_spend
from ..errors import CostError, JoinError
from ..status import agent_status_counts, judge_status_counts, ranker_status_counts
from .inputs import SweepInputs
from .nonsubmitted import NonSubmitted, non_submitted_breakdown
from .validity import BuiltSweep, Validity


@dataclass(frozen=True)
class Num:
    """A number and its intervals. `point` is on the original sample; `None` means undefined or not computed."""
    point: float | None
    cluster: tuple[float, float] | None = None       # the primary 95% cluster-bootstrap interval
    case_level: tuple[float, float] | None = None    # the case-level sensitivity interval
    n_undefined: int | None = None                   # resamples where the metric was undefined (cluster)
    note: str | None = None                          # why a value or an interval is missing


def num(result: BootstrapResult | None, key: MetricKey, why: str = "not computed") -> Num:
    if result is None:
        return Num(None, note=why)
    est: Estimate | None = result.estimates.get(key)
    if est is None:
        return Num(None, note=why)
    return num_from_estimate(est)


def num_from_estimate(est: Estimate) -> Num:
    return Num(est.point,
               None if est.cluster is None else (est.cluster.lo, est.cluster.hi),
               None if est.case_level is None else (est.case_level.lo, est.case_level.hi),
               None if est.cluster is None else est.cluster.n_undefined, est.note)


@dataclass(frozen=True)
class G1bMetrics:
    tau: float
    n_wrong_confident: int            # submitted, wrong (AC@1 = 0) and root_cause.confidence >= tau
    n_submitted: int
    n_cases: int
    rate_submitted: Num               # over submitted diagnoses: the G1b rate
    rate_n: Num                       # over N (all cases), alongside


@dataclass(frozen=True)
class CostMetrics:
    spend: SpendReport | None                         # G1d/G1f spend and its four-way split
    cost_per_case: Num                                # saved-run cost / N (the G1d figure), with its interval
    cost_per_accepted: Num                            # agent alone: cost over the submitted diagnoses
    latency_per_case: Num
    latency_per_accepted: Num
    n_without_record: int | None
    reason: str | None                                # why spend or the per-arm figures are missing
    time_per_case: Num = Num(None)                    # D9 (e), G1d's tie-break: saved repeat-1 agent seconds / N


@dataclass(frozen=True)
class JudgeMetrics:
    judge_key: str
    status_counts: dict[str, int]                     # the judge's own statuses, over submitted diagnoses
    not_judged: int                                   # diagnoses that were not submitted: nothing to judge
    coverage: Num
    accepted_precision: Num
    false_rejection_rate: Num
    not_sure_rate: Num
    aurc: Num
    matched_precision_c_star: Num
    matched_coverage_c_star: Num
    matched_precision_c_ops: Num                      # needs OpsPilot's arm for c_ops; None without it
    matched_coverage_c_ops: Num
    gap_vs_opspilot_c_ops: Num                        # G1e: judge minus OpsPilot accepted precision at c_ops (percentage 0..1)
    judge_cost_usd: float | None                      # this judge's own spend on this model's diagnoses
    cost_per_case_with_judge: Num                     # agent plus judge, per case (metrics.md §12.4)
    cost_per_accepted_with_judge: Num


@dataclass(frozen=True)
class VerifierMetrics:
    """OpsPilot or the BARO-agreement filter on a model's diagnoses (verdict records)."""
    arm: str
    coverage: Num                                     # accept coverage; for OpsPilot this is c_ops
    accepted_precision: Num
    false_rejection_rate: Num
    not_sure_rate: Num
    aurc: Num
    aurc_sensitivity: Num
    matched_precision_c_star: Num
    matched_coverage_c_star: Num
    matched_precision_c_ops: Num
    matched_coverage_c_ops: Num


@dataclass(frozen=True)
class RankerMetrics:
    """BARO, multi-source BARO or chance (model-independent)."""
    arm: str
    variant: str | None
    status_counts: dict[str, int]
    ac1: Num
    ac3: Num
    coverage: Num                                     # the share of cases with a usable ranking


@dataclass(frozen=True)
class ModelMetrics:
    model_key: str
    n_cases: int
    n_submitted: int
    c_max: float
    status_counts: dict[str, int]
    refusal_categories: dict[str, int]
    missing_cases: tuple[str, ...]
    non_service_answers: int
    ac1: Num
    ac3: Num
    ac1_strict: Num
    ac3_strict: Num
    cond_ac1: Num                                     # over submitted diagnoses only
    cost: CostMetrics
    g1b: G1bMetrics
    judges: dict[str, JudgeMetrics] = field(default_factory=dict)
    verifiers: dict[str, VerifierMetrics] = field(default_factory=dict)


@dataclass(frozen=True)
class SweepMetrics:
    models: tuple[ModelMetrics, ...]
    judge_spend: tuple[SpendReport, ...]              # per judge model, all diagnosed models together; never in G1d/G1f
    judge_spend_reason: str | None
    rankers: tuple[RankerMetrics, ...]
    c_star: float
    judge_order: str
    bootstrap: dict                                   # B, seed, interpolation, groups, group sizes, whether CIs were reported
    cost_reason: str | None                           # set if the cost log could not be used
    valid_for_decisions: bool
    non_submitted: tuple[NonSubmitted, ...] = ()      # why runs did not submit (invalid_submission reasons, api_error kinds)


def _bootstrap_summary(res: BootstrapResult) -> dict:
    s = res.settings
    return {"n_resamples": s.n_resamples, "seed": s.seed, "interpolation": s.interpolation,
            "max_undefined_fraction": s.max_undefined_fraction, "min_groups": s.min_groups,
            "n_cases": res.n_cases, "n_groups": res.n_groups, "group_sizes": dict(res.group_sizes),
            "cluster_ci_reported": res.cluster_ci_reported}


def compute_sweep_metrics(inputs: SweepInputs, built: BuiltSweep, valid: Mapping[str, frozenset[str]],
                          config: EvalConfig, validity: Validity | None = None) -> SweepMetrics:
    ri = built.run_inputs
    table, runs, answers, labels = ri.table, ri.runs, ri.answers, inputs.labels
    cases = list(inputs.cases)
    n = len(cases)
    tau = config.require("gate1.tau")

    boot = bootstrap_metrics(table, cases, answers, labels, valid, config, scope="sweep")
    acc = {a.model_key: a for a in accuracy(table, cases, answers, labels, valid) if a.arm == "agent_alone"}
    statuses = {s.model_key: s for s in agent_status_counts(table, cases, runs)}
    jstatus = {(j.model_key, j.judge_model_key): j for j in
               (judge_status_counts(table, cases, runs) if built.judge_included else [])}

    # ---- cost (each part is optional: a problem is reported, not raised)
    cost_reason = None
    spend: dict[str, SpendReport] = {}
    if inputs.agent_cost_entries is None:
        cost_reason = "the agent cost log was not found"
    else:
        try:
            spend = {r.model_key: r for r in agent_spend(inputs.agent_cost_entries, runs, cases)}
        except (CostError, JoinError) as e:
            cost_reason = str(e)
    judge_spends: tuple[SpendReport, ...] = ()
    judge_spend_reason = None
    if built.judge_included:
        if inputs.judge_cost_entries is None:
            judge_spend_reason = "the judge cost log was not found"
        else:
            try:
                judge_spends = tuple(judge_spend(inputs.judge_cost_entries, ri.judge_costs, runs, cases))
            except (CostError, JoinError) as e:
                judge_spend_reason = str(e)
    arm_reason = None
    arm: dict[tuple, ArmCost] = {}
    cost_boot: BootstrapResult | None = None
    try:
        arms = arm_costs(table, cases, runs, ri.judge_costs)
        arm = {(a.model_key, a.arm, a.judge_model_key): a for a in arms}
        cost_boot = bootstrap_costs(arms, cases, labels, config, scope="sweep cost")
    except (CostError, JoinError) as e:
        arm_reason = str(e)

    models = []
    for m in inputs.model_keys:
        st, ac = statuses[m], acc[m]
        wc = 0
        for row in table.primary():
            if row.arm == "agent_alone" and row.model_key == m:
                credit, scored = row_credit(row, answers, labels, valid)
                wc += bool(scored and credit.ac1 == 0 and row.agent_confidence is not None
                           and row.agent_confidence >= tau)
        k = lambda metric, **kw: MetricKey(m, "agent_alone", None, None, metric)       # noqa: E731
        g1b = G1bMetrics(tau, wc, st.n_submitted, n, num(boot, k("wrong_confident_rate")),
                         num(boot, k("wrong_confident_rate_n")))
        ck = lambda metric, arm_name="agent_alone", jk=None: MetricKey(m, arm_name, None, jk, metric)  # noqa: E731
        a_cost = arm.get((m, "agent_alone", None))
        sp = spend.get(m)
        cost = CostMetrics(
            sp,
            Num(None, note=cost_reason) if sp is None else Num(sp.cost_per_case,
                                                                 *_cost_ci(cost_boot, ck("cost_per_case"))),
            num(cost_boot, ck("cost_per_accepted")), num(cost_boot, ck("latency_per_case")),
            num(cost_boot, ck("latency_per_accepted")),
            None if a_cost is None else a_cost.n_without_record,
            cost_reason or arm_reason,
            Num(None, note=cost_reason) if sp is None else Num(sp.time_per_case,
                                                                 *_cost_ci(cost_boot, ck("latency_per_case"))))

        judges = {}
        for jk in (inputs.judge_keys if built.judge_included else ()):
            jm = lambda metric: MetricKey(m, "llm_judge", None, jk, metric)           # noqa: E731
            js = jstatus.get((m, jk))
            jcost = sum(ri.judge_costs[(row.run_id, jk)].cost_usd or 0.0 for row in table.primary()
                        if row.arm == "agent_alone" and row.model_key == m and (row.run_id, jk) in ri.judge_costs)
            judges[jk] = JudgeMetrics(
                jk, dict(js.counts) if js else {}, js.not_judged if js else 0,
                num(boot, jm("coverage")), num(boot, jm("accepted_precision")), num(boot, jm("false_rejection_rate")),
                num(boot, jm("not_sure_rate")), num(boot, jm("aurc")),
                num(boot, jm("matched_precision_c_star")), num(boot, jm("matched_coverage_c_star")),
                num(boot, jm("matched_precision_c_ops")), num(boot, jm("matched_coverage_c_ops")),
                _gap(boot, jm("matched_precision_c_ops"), MetricKey(m, "opspilot", None, None, "matched_precision_c_ops")),
                jcost, num(cost_boot, ck("cost_per_case", "llm_judge", jk)),
                num(cost_boot, ck("cost_per_accepted", "llm_judge", jk)))
        verifiers = {}
        for arm_name in (built.verifier_arms if m in built.verdict_models else ()):
            vm = lambda metric, a=arm_name: MetricKey(m, a, None, None, metric)       # noqa: E731
            verifiers[arm_name] = VerifierMetrics(
                arm_name, num(boot, vm("coverage")), num(boot, vm("accepted_precision")),
                num(boot, vm("false_rejection_rate")), num(boot, vm("not_sure_rate")), num(boot, vm("aurc")),
                num(boot, vm("aurc_sensitivity")), num(boot, vm("matched_precision_c_star")),
                num(boot, vm("matched_coverage_c_star")), num(boot, vm("matched_precision_c_ops")),
                num(boot, vm("matched_coverage_c_ops")))
        models.append(ModelMetrics(
            m, n, st.n_submitted, st.c_max, dict(st.counts), dict(st.refusal_categories), st.missing_cases,
            ac.non_service_answers, num(boot, k("ac1")), num(boot, k("ac3")), num(boot, k("ac1_strict")),
            num(boot, k("ac3_strict")), num(boot, k("cond_ac1")), cost, g1b, judges, verifiers))

    rankers = []
    rstat = {(r.arm, r.variant): r.counts for r in ranker_status_counts(table, cases)}
    for arm_name, variant in sorted({(r.arm, r.variant) for r in table.primary()
                                     if r.arm in ("baro", "baro_multisource", "chance")}, key=lambda t: (t[0], t[1] or "")):
        rk = lambda metric: MetricKey("none", arm_name, variant, None, metric)        # noqa: E731
        rankers.append(RankerMetrics(arm_name, variant, dict(rstat.get((arm_name, variant), {"ok": n})),
                                     num(boot, rk("ac1")), num(boot, rk("ac3")), num(boot, rk("coverage"))))
    return SweepMetrics(tuple(models), judge_spends, judge_spend_reason, tuple(rankers), config.coverage_target(),
                        config.judge_order(), _bootstrap_summary(boot), cost_reason,
                        True if validity is None else validity.valid_for_decisions,
                        non_submitted_breakdown(inputs.agent_records, inputs.model_keys))


def _gap(res: BootstrapResult, a: MetricKey, b: MetricKey) -> Num:
    """`a` minus `b` with the interval of the paired per-resample differences (the same resamples for both)."""
    if a not in res.estimates or b not in res.estimates:
        return Num(None, note="needs OpsPilot verdict records on the sweep cases")
    return num_from_estimate(res.difference(a, b))


def _cost_ci(res: BootstrapResult | None, key: MetricKey):
    n = num(res, key)
    return n.cluster, n.case_level, n.n_undefined, n.note
