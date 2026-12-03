"""Bootstrap confidence intervals (docs/eval/metrics.md §7).

Primary: cluster resampling. A group is (dataset, system, root_cause_service, fault_type), read from
the labels. Draw G groups with replacement; the resample is all cases of the drawn groups, so its size
N_b varies and every metric is recomputed with N_b as its denominator. Sensitivity: draw N cases with
replacement. A resample is a weight per case (how many times it was drawn), so the metric code is the
same for the original sample (all weights 1) and for every resample, and the curve metrics reuse
`curves.build_curve`, `curves.aurc` and `curves.matched_precision` unchanged.

* The draws come from one seed (`bootstrap.seed`) and are shared by every arm, model and metric, so
  arms are compared on the same resampled cases; a difference's interval is the interval of the
  per-resample differences.
* The interval is the 2.5th and 97.5th percentile (95%, CLAUDE.md §6) of the defined resamples,
  with the interpolation from the config. A point estimate is computed on the original sample.
* A resample in which a metric is undefined (no accepted run, or a curve that does not reach the
  fixed c_cmp) is left out and counted. If more than `bootstrap.max_undefined_fraction` of the B
  resamples are undefined, no interval is reported for that metric.
* c* and c_cmp are fixed from the original sample; c_ops is recomputed in each resample.
* With fewer than `bootstrap.min_groups_for_cluster_ci` groups no resampling is done: only point
  estimates and the group count are reported (the case-level sensitivity is dropped with it, since
  it is read next to the primary interval).

Nothing here reads a label except through `correctness` (labels are arguments).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Mapping, NamedTuple

import numpy as np

from .adapters import Answer
from .config import BootstrapSettings, EvalConfig
from .correctness import Credit, agent_credit, check_scoring_inputs, ranker_credit
from .curves import (RANKER_ARMS, VERDICT_ARMS, Item, aurc, build_curve, matched_precision, rank_key,
                     risk_coverage)
from .errors import JoinError
from .cost import ArmCost
from .io import Label, assert_labels_cover
from .table import NO_MODEL, RunRow, RunTable

# 95% percentile interval (CLAUDE.md §6, metrics.md §7)
LOWER_PERCENTILE, UPPER_PERCENTILE = 2.5, 97.5
CHANCE_AND_RANKERS = ("baro", "baro_multisource", "chance")


class MetricKey(NamedTuple):
    """`model_key` is the model the metric belongs to. For BARO, multi-source BARO and chance, the
    curve metrics (aurc, matched_*) appear once per model, because AURC depends on that model's
    common coverage range; their other metrics are under model_key 'none'."""
    model_key: str
    arm: str
    variant: str | None
    judge_model_key: str | None
    metric: str


@dataclass(frozen=True)
class Interval:
    lo: float
    hi: float
    n_undefined: int
    n_resamples: int


@dataclass(frozen=True)
class Estimate:
    point: float | None                    # None: undefined on the original sample
    cluster: Interval | None               # primary
    case_level: Interval | None            # sensitivity
    note: str | None = None                # why an interval is missing


def percentile_interval(values: np.ndarray, settings: BootstrapSettings) -> tuple[Interval | None, str | None]:
    """Percentile interval of the defined values (NaN = undefined), or (None, reason)."""
    total = len(values)
    ok = values[~np.isnan(values)]
    undefined = total - len(ok)
    if len(ok) == 0:
        return None, f"all {total} resamples are undefined"
    if undefined / total > settings.max_undefined_fraction:
        return None, (f"{undefined} of {total} resamples are undefined, more than the allowed fraction "
                      f"{settings.max_undefined_fraction}")
    lo, hi = np.percentile(ok, [LOWER_PERCENTILE, UPPER_PERCENTILE], method=settings.interpolation)
    return Interval(float(lo), float(hi), undefined, total), None


def _counts(draws: np.ndarray, k: int) -> np.ndarray:
    """(B, m) draws of indices in [0, k) -> (B, k) how many times each index was drawn."""
    b = draws.shape[0]
    flat = (draws + np.arange(b)[:, None] * k).ravel()
    return np.bincount(flat, minlength=b * k).reshape(b, k).astype(float)


def draw_weights(settings: BootstrapSettings, group_of_case: np.ndarray, n_groups: int
                 ) -> tuple[np.ndarray, np.ndarray]:
    """(cluster weights, case weights), each (B, N): the number of times each case is in a resample.
    One seed, two independent streams, so the cluster draws do not depend on the case-level ones."""
    cluster_stream, case_stream = np.random.SeedSequence(settings.seed).spawn(2)
    b, n = settings.n_resamples, len(group_of_case)
    groups = np.random.default_rng(cluster_stream).integers(0, n_groups, size=(b, n_groups))
    cases = np.random.default_rng(case_stream).integers(0, n, size=(b, n))
    return _counts(groups, n_groups)[:, group_of_case], _counts(cases, n)


def case_groups(cases: list[str], labels: Mapping[str, Label]) -> tuple[np.ndarray, dict[int, int]]:
    """Group index per case (groups sorted, so the index is deterministic) and the group-size
    distribution {size: number of groups}."""
    key = {c: (labels[c].dataset, labels[c].system, labels[c].root_cause_service, labels[c].fault_type)
           for c in cases}
    order = {g: i for i, g in enumerate(sorted(set(key.values())))}
    idx = np.array([order[key[c]] for c in cases], dtype=int)
    sizes = Counter(Counter(idx.tolist()).values())
    return idx, dict(sorted(sizes.items()))


def _ratio(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    out = np.full(len(num), np.nan)
    np.divide(num, den, out=out, where=den > 0)
    return out


@dataclass
class _Series:
    arm: str
    model_key: str
    variant: str | None
    judge_model_key: str | None
    scored: np.ndarray                   # the diagnosis was submitted / the ranking is ok
    correct: np.ndarray                  # primary correct_i (fractional for BARO), 0 where not scored
    ac1: np.ndarray | None = None        # agent alone and rankers
    ac3: np.ndarray | None = None
    ac1_strict: np.ndarray | None = None
    ac3_strict: np.ndarray | None = None
    accepted: np.ndarray | None = None   # verdict arms and agent alone
    rejected: np.ndarray | None = None
    not_sure: np.ndarray | None = None
    ranked: list | None = None           # (case index, key, sensitivity key, correct); None = no curve
    reason: str | None = None
    wrong_confident: np.ndarray | None = None   # agent alone, only if gate1.tau is set: submitted, wrong, confidence >= tau


class Prepared:
    """Per-case data for every series, and `evaluate(W)` for a (B, N) weight matrix."""

    def __init__(self, table: RunTable, cases: list[str], answers: Mapping[str, Answer],
                 labels: Mapping[str, Label], valid: Mapping[str, frozenset[str]], config: EvalConfig):
        check_scoring_inputs(table, cases, labels, valid)
        self.cases = cases
        self.n = len(cases)
        self.c_star = config.coverage_target()
        judge_order = config.judge_order()
        self.tau = config.get("gate1.tau")      # G1b's confidence cut-off; the wrong-but-confident metrics need it
        comparisons = risk_coverage(table, cases, answers, labels, valid, config)
        self.c_cmp = {m.model_key: m.c_cmp for m in comparisons}
        idx = {c: i for i, c in enumerate(cases)}
        groups: dict[tuple, list[RunRow]] = defaultdict(list)
        for r in table.primary():
            groups[(r.model_key, r.arm, r.variant, r.judge_model_key)].append(r)
        self.series = [self._build(rows, idx, answers, labels, valid, judge_order)
                       for _, rows in sorted(groups.items(), key=lambda kv: tuple(map(str, kv[0])))]
        self.models = sorted({s.model_key for s in self.series if s.model_key != NO_MODEL})

    def _build(self, rows, idx, answers, labels, valid, judge_order) -> _Series:
        n = self.n
        a = rows[0]
        s = _Series(a.arm, a.model_key, a.variant, a.judge_model_key, np.zeros(n, bool), np.zeros(n))
        independent = a.arm in CHANCE_AND_RANKERS
        if independent or a.arm == "agent_alone":
            s.ac1, s.ac3 = np.zeros(n), np.zeros(n)
        if a.arm == "agent_alone":
            s.ac1_strict, s.ac3_strict = np.zeros(n), np.zeros(n)
            if self.tau is not None:
                s.wrong_confident = np.zeros(n, bool)
        if a.arm in ("agent_alone",) + VERDICT_ARMS + ("llm_judge",):
            s.accepted, s.rejected, s.not_sure = np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool)
        ranked = []
        for r in rows:
            i = idx[r.case_id]
            if independent:
                credit, scored = ranker_credit(r, labels[r.case_id]), r.status == "ok"
            else:
                ans = answers.get(r.run_id) if r.run_id is not None else None
                credit = agent_credit(ans, labels[r.case_id], valid[r.case_id]) if ans else Credit(0, 0, 0, 0)
                scored = ans is not None
                if r.decision == "accept" and not scored:
                    raise JoinError(f"{r.arm} row for case {r.case_id!r} accepts a diagnosis that was not submitted.")
            s.scored[i] = scored
            s.correct[i] = credit.ac1
            if s.ac1 is not None:
                s.ac1[i], s.ac3[i] = credit.ac1, credit.ac3
            if s.ac1_strict is not None:
                s.ac1_strict[i], s.ac3_strict[i] = credit.ac1_strict, credit.ac3_strict
            if s.wrong_confident is not None:
                s.wrong_confident[i] = bool(scored and credit.ac1 == 0 and r.agent_confidence is not None
                                            and r.agent_confidence >= self.tau)
            if s.accepted is not None:
                s.accepted[i] = r.decision == "accept"
                s.rejected[i] = r.decision == "reject"
                s.not_sure[i] = r.decision == "not_sure"
            if r.decision != "abstain":
                sens = rank_key(r, judge_order, tier_score_only=True) if r.arm in VERDICT_ARMS else None
                ranked.append((i, rank_key(r, judge_order), sens, credit.ac1))
        if a.arm in RANKER_ARMS and any(r.score is None for r in rows if r.decision != "abstain"):
            s.reason = "rank-only ranking: no curve"
        else:
            s.ranked = ranked
        return s

    # ------------------------------------------------------------------------------------------

    def evaluate(self, W: np.ndarray) -> dict[MetricKey, np.ndarray]:
        """Every metric for each row of the (B, N) weight matrix. NaN = undefined."""
        W = np.asarray(W, dtype=float)
        if W.ndim != 2 or W.shape[1] != self.n:
            raise ValueError(f"weights must have shape (B, {self.n}), got {W.shape}")
        nb = W.sum(axis=1)
        out: dict[MetricKey, np.ndarray] = {}

        def put(s: _Series, metric: str, values: np.ndarray, model_key: str | None = None):
            out[MetricKey(s.model_key if model_key is None else model_key, s.arm, s.variant,
                          s.judge_model_key, metric)] = values

        for s in self.series:
            sc = W @ s.scored
            if s.ac1 is not None:
                put(s, "ac1", _ratio(W @ s.ac1, nb))
                put(s, "ac3", _ratio(W @ s.ac3, nb))
                put(s, "cond_ac1", _ratio(W @ (s.ac1 * s.scored), sc))
                put(s, "cond_ac3", _ratio(W @ (s.ac3 * s.scored), sc))
                put(s, "coverage", _ratio(sc, nb))           # c_max: the share of cases with a diagnosis / ranking
            if s.ac1_strict is not None:
                put(s, "ac1_strict", _ratio(W @ s.ac1_strict, nb))
                put(s, "ac3_strict", _ratio(W @ s.ac3_strict, nb))
            if s.wrong_confident is not None:
                # G1b: submitted, wrong and confident. Over the submitted diagnoses (the agreed denominator),
                # and over N (all cases) alongside (gate1_rules.md section 1, G1b).
                wc = W @ s.wrong_confident
                put(s, "wrong_confident_rate", _ratio(wc, sc))
                put(s, "wrong_confident_rate_n", _ratio(wc, nb))
            if s.arm in VERDICT_ARMS + ("llm_judge",):
                acc = W @ s.accepted
                put(s, "coverage", _ratio(acc, nb))
                put(s, "accepted_precision", _ratio(W @ (s.accepted * s.correct), acc))
                put(s, "false_rejection_rate", _ratio(W @ (s.rejected * s.scored * s.correct),
                                                      W @ (s.scored * s.correct)))
                put(s, "not_sure_rate", _ratio(W @ s.not_sure, nb))
        self._curve_metrics(W, nb, out)
        return out

    def _curve_metrics(self, W: np.ndarray, nb: np.ndarray, out: dict) -> None:
        """AURC and matched precision. One curve per series and resample, built with the same
        `build_curve` as the point estimate; the metrics are then read per model comparison."""
        b = len(W)
        with_curve = [s for s in self.series if s.ranked is not None]
        ops_cov = {s.model_key: _ratio(W @ s.accepted, nb) for s in self.series
                   if s.arm == "opspilot" and s.variant is None}

        targets = []      # (comparison model, series, {metric name: output array})
        for m in self.models:
            for s in with_curve:
                if s.model_key not in (m, NO_MODEL):
                    continue
                names = ["aurc", "matched_precision_c_star", "matched_coverage_c_star"]
                if s.arm in VERDICT_ARMS:
                    names.append("aurc_sensitivity")
                if m in ops_cov:
                    names += ["matched_precision_c_ops", "matched_coverage_c_ops"]
                slot = {}
                for name in names:
                    slot[name] = out[MetricKey(m, s.arm, s.variant, s.judge_model_key, name)] = np.full(b, np.nan)
                targets.append((m, s, slot))

        w_lists = W.tolist()
        for k in range(b):
            w, n_b = w_lists[k], nb[k]
            if n_b <= 0:
                continue        # an empty resample (cannot come from the draws): every metric stays undefined
            curves, sens = {}, {}
            for s in with_curve:
                curves[id(s)] = build_curve([Item(key, c, w[i]) for i, key, _, c in s.ranked if w[i] > 0], n_b)
                if s.arm in VERDICT_ARMS:
                    sens[id(s)] = build_curve([Item(sk, c, w[i]) for i, _, sk, c in s.ranked if w[i] > 0], n_b)
            for m, s, slot in targets:
                curve, c_cmp = curves[id(s)], self.c_cmp.get(m)
                v = aurc(curve, c_cmp)
                slot["aurc"][k] = np.nan if v is None else v
                if "aurc_sensitivity" in slot:
                    v = aurc(sens[id(s)], c_cmp)
                    slot["aurc_sensitivity"][k] = np.nan if v is None else v
                mp = matched_precision(curve, self.c_star)
                if mp is not None:
                    slot["matched_precision_c_star"][k] = mp.precision
                    slot["matched_coverage_c_star"][k] = mp.realised_coverage
                if "matched_precision_c_ops" in slot and ops_cov[m][k] > 0:   # NaN > 0 is False   # c_ops is recomputed per resample
                    mp = matched_precision(curve, float(ops_cov[m][k]))
                    if mp is not None:
                        slot["matched_precision_c_ops"][k] = mp.precision
                        slot["matched_coverage_c_ops"][k] = mp.realised_coverage


@dataclass(frozen=True)
class BootstrapResult:
    scope: str
    n_cases: int
    n_groups: int
    group_sizes: dict[int, int]            # {group size: number of groups}
    settings: BootstrapSettings
    cluster_ci_reported: bool              # False when there are fewer than min_groups groups
    estimates: dict[MetricKey, Estimate]
    samples: dict[MetricKey, tuple[np.ndarray, np.ndarray]] = field(repr=False, default_factory=dict)

    def difference(self, a: MetricKey, b: MetricKey) -> Estimate:
        """`a` minus `b`: the point difference and the interval of the per-resample differences
        (the same resamples for both, so the pairing is kept)."""
        ea, eb = self.estimates[a], self.estimates[b]
        point = None if ea.point is None or eb.point is None else ea.point - eb.point
        if a not in self.samples or b not in self.samples:
            return Estimate(point, None, None, "no resamples (too few groups)")
        (ca, na), (cb, nb_) = self.samples[a], self.samples[b]
        cluster, note = percentile_interval(ca - cb, self.settings)
        case, note2 = percentile_interval(na - nb_, self.settings)
        return Estimate(point, cluster, case, note or note2)


def _bootstrap(scope: str, cases: list[str], labels: Mapping[str, Label], settings: BootstrapSettings,
               evaluate) -> BootstrapResult:
    """The resampling shared by every bootstrap here: `evaluate(W)` maps a (B, N) weight matrix to
    {MetricKey: (B,) values}. The draws depend only on the seed, the case order and the groups, so
    two calls with the same case list use the same resamples."""
    point = evaluate(np.ones((1, len(cases))))
    group_of_case, sizes = case_groups(cases, labels)
    g = int(group_of_case.max()) + 1
    enough = g >= settings.min_groups

    samples: dict[MetricKey, tuple[np.ndarray, np.ndarray]] = {}
    if enough:
        w_cluster, w_case = draw_weights(settings, group_of_case, g)
        cl, cs = evaluate(w_cluster), evaluate(w_case)
        samples = {k: (cl[k], cs[k]) for k in point}

    estimates = {}
    for k, v in point.items():
        p = None if np.isnan(v[0]) else float(v[0])
        if not enough:
            estimates[k] = Estimate(p, None, None, f"{g} groups, fewer than {settings.min_groups}: "
                                                   "point estimate only")
            continue
        cluster, note = percentile_interval(samples[k][0], settings)
        case, note2 = percentile_interval(samples[k][1], settings)
        estimates[k] = Estimate(p, cluster, case, note or note2)
    return BootstrapResult(scope, len(cases), g, sizes, settings, enough, estimates, samples)


def bootstrap_metrics(table: RunTable, case_ids: Iterable[str], answers: Mapping[str, Answer],
                      labels: Mapping[str, Label], valid: Mapping[str, frozenset[str]],
                      config: EvalConfig, *, scope: str = "all cases") -> BootstrapResult:
    """Point estimates and 95% intervals (cluster primary, case-level sensitivity) for every metric.

    For a subset (one system, RE3 only, ...) pass the subset's case IDs and a table restricted to
    them (`RunTable.restricted_to`), and say so in `scope`; resampling is then within the subset.
    Unset [bootstrap] settings, c* or judge_order stop here, naming the key.
    """
    settings = config.bootstrap_settings()
    cases = list(case_ids)
    prep = Prepared(table, cases, answers, labels, valid, config)
    return _bootstrap(scope, cases, labels, settings, prep.evaluate)


def evaluate_costs(costs: Iterable[ArmCost], W: np.ndarray) -> dict[MetricKey, np.ndarray]:
    """Cost and latency per case and per accepted diagnosis for each row of the (B, N) weight matrix.
    Per case = weighted cost / N_b; per accepted = weighted cost / weighted number accepted (NaN if
    none is accepted). Latency is left out for arms that do not record it."""
    W = np.asarray(W, dtype=float)
    nb = W.sum(axis=1)
    out: dict[MetricKey, np.ndarray] = {}
    for a in costs:
        if a.case_costs is None:
            continue                           # not computable (a case has no saved run): no figure, no interval
        if W.shape[1] != len(a.case_costs):
            raise ValueError(f"{a.arm}: {len(a.case_costs)} per-case values for {W.shape[1]} cases")
        acc = None if a.case_accepted is None else W @ np.asarray(a.case_accepted, dtype=float)
        for name, vec in (("cost", a.case_costs), ("latency", a.case_latencies)):
            if vec is None:
                continue
            total = W @ np.asarray(vec, dtype=float)
            key = lambda metric: MetricKey(a.model_key, a.arm, a.variant, a.judge_model_key, metric)  # noqa: E731
            out[key(f"{name}_per_case")] = _ratio(total, nb)
            if acc is not None:
                out[key(f"{name}_per_accepted")] = _ratio(total, acc)
    return out


def bootstrap_costs(costs: Iterable[ArmCost], case_ids: Iterable[str], labels: Mapping[str, Label],
                    config: EvalConfig, *, scope: str = "all cases") -> BootstrapResult:
    """95% intervals for cost and latency per case and per accepted diagnosis (metrics.md §12.4).

    `case_ids` must be the list, in the same order, that `cost.arm_costs` was called with (the
    per-case vectors follow it). With the same config and case list the resamples are the ones
    `bootstrap_metrics` uses, so a cost can be compared with an accuracy on the same draws.
    """
    settings = config.bootstrap_settings()
    cases = list(case_ids)
    costs = list(costs)
    assert_labels_cover(cases, labels)
    return _bootstrap(scope, cases, labels, settings, lambda W: evaluate_costs(costs, W))
