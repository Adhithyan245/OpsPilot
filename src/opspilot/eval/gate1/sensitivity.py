"""Sensitivity view for the Gate 1 report: every rule again with flagged runs excluded.

A flag file (small, committed) names runs as (case_id, model_key) pairs in one or more NAMED sets, e.g. the
clear flag only and all flagged runs. For each set the report recomputes the per-model metrics and every
Gate 1 rule with those runs left out, and shows the outcome beside the MAIN analysis (all runs as recorded).

    {"sets": {"clear_flag_only": [{"case_id": "...", "model_key": "..."}, ...],
              "all_flagged":     [{"case_id": "...", "model_key": "..."}, ...]}}

Rules of this module:
- The main analysis decides. The sensitivity view is never a decision and never changes the main result.
- An excluded run is NOT a missing run. Validity (Tier 0/1) is computed once, on the full set of runs, and is
  reused: excluding a flagged run cannot make a report "not valid for decisions".
- Exclusion is per (case, model): a model's metrics are recomputed on the cases that model still has, so a
  model with flagged runs has a smaller N than one without. The report prints each N.
- A flagged pair that is not a run of this sweep (unknown case or model) is an error, not a no-op.
- The flag file is guarded like every other input; its SHA-256 goes into the report's provenance.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from ..config import EvalConfig
from ..errors import RecordError
from ..guards import PROJECT_ROOT, SealedPaths, assert_not_sealed, open_text
from .agreement_sets import AgreementSet, compute_agreement_set
from .inputs import AgreementSetInputs, ReservedInfo, SweepInputs, _rel
from .metrics import SweepMetrics, compute_sweep_metrics
from .rules import RulesReport, RuleResult, evaluate_rules
from .validity import BuiltSweep, Validity, build_sweep

CLEAR_SET, ALL_SET = "clear_flag_only", "all_flagged"      # the conventional names; any set name is allowed


class FlagFileError(RecordError):
    """The flagged-runs file is unusable."""


@dataclass(frozen=True)
class FlagFile:
    path: str                                       # as shown in the report
    sha256: str
    sets: dict[str, frozenset[tuple[str, str]]]     # name -> {(case_id, model_key)}


@dataclass(frozen=True)
class RuleComparison:
    rule: str
    title: str
    main_status: str
    main_says: str
    set_status: str
    set_says: str
    differs: bool


@dataclass(frozen=True)
class ModelN:
    model_key: str
    n_main: int
    n_set: int
    ac1_main: float | None
    ac1_set: float | None


@dataclass(frozen=True)
class SensitivitySet:
    name: str
    runs: tuple[tuple[str, str], ...]
    rules: RulesReport
    metrics: SweepMetrics
    comparison: tuple[RuleComparison, ...]
    models: tuple[ModelN, ...]
    lead_main: str
    lead_set: str
    top_second_main: tuple
    top_second_set: tuple

    @property
    def differing_rules(self) -> tuple[str, ...]:
        out = [c.rule for c in self.comparison if c.differs]
        if self.lead_main != self.lead_set:
            out.append("lead question")
        if self.top_second_main != self.top_second_set:
            out.append("main-study models (G1d)")
        return tuple(dict.fromkeys(out))

    @property
    def any_difference(self) -> bool:
        return bool(self.differing_rules)


@dataclass(frozen=True)
class SensitivityReport:
    file: FlagFile
    sets: tuple[SensitivitySet, ...]

    @property
    def any_difference(self) -> bool:
        return any(s.any_difference for s in self.sets)


# ------------------------------------------------------------------------------------------------ loading

def load_flag_file(path, inputs: SweepInputs, *, sealed: SealedPaths | None = None) -> FlagFile:
    p = assert_not_sealed(path, sealed=sealed)
    if not p.is_file():
        raise FlagFileError(f"{p}: flagged-runs file not found.")
    with open_text(p, sealed=sealed, newline="") as fh:          # the guard also covers the read; one read, no newline translation
        text = fh.read()
    raw = text.encode("utf-8")                                   # the same bytes as on disk, for the SHA-256
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise FlagFileError(f"{p}: not valid JSON ({e}).") from e
    if not isinstance(data, dict) or set(data) != {"sets"} or not isinstance(data["sets"], dict) or not data["sets"]:
        raise FlagFileError(f"{p}: expected an object with exactly one key 'sets', a non-empty object of named lists.")
    cases, models = set(inputs.cases), set(inputs.model_keys)
    sets: dict[str, frozenset] = {}
    for name, items in data["sets"].items():
        if not name or not isinstance(name, str) or not isinstance(items, list):
            raise FlagFileError(f"{p}: set {name!r} must be a list under a non-empty name.")
        pairs = []
        for it in items:
            if not isinstance(it, dict) or set(it) != {"case_id", "model_key"} or not all(
                    isinstance(v, str) and v for v in it.values()):
                raise FlagFileError(f"{p}: set {name!r}: each entry must be exactly {{case_id, model_key}} strings, got {it!r}.")
            pair = (it["case_id"], it["model_key"])
            if pair in pairs:
                raise FlagFileError(f"{p}: set {name!r}: {pair} is listed twice.")
            if pair[0] not in cases:
                raise FlagFileError(f"{p}: set {name!r}: case {pair[0]!r} is not a case of this sweep, so there is no run to exclude.")
            if pair[1] not in models:
                raise FlagFileError(f"{p}: set {name!r}: model {pair[1]!r} is not a model of this sweep {sorted(models)}.")
            pairs.append(pair)
        sets[name] = frozenset(pairs)
    if CLEAR_SET in sets and ALL_SET in sets and not sets[CLEAR_SET] <= sets[ALL_SET]:
        extra = sorted(sets[CLEAR_SET] - sets[ALL_SET])
        raise FlagFileError(f"{p}: '{CLEAR_SET}' must be a subset of '{ALL_SET}'; not in it: {extra[:3]}.")
    return FlagFile(_rel(p.resolve(), PROJECT_ROOT), hashlib.sha256(raw).hexdigest(), sets)


# ------------------------------------------------------------------------------------------------ computing

def _keep(records, cases: set[str]):
    return tuple(r for r in records if r.data.get("case_id") in cases)


def _restrict(inputs: SweepInputs, cases: list[str]) -> SweepInputs:
    keep = set(cases)
    own = lambda entries: None if entries is None else tuple(e for e in entries if e.case_id in keep)   # noqa: E731
    return dataclasses.replace(
        inputs, cases=tuple(cases), agent_records=_keep(inputs.agent_records, keep),
        judge_records=_keep(inputs.judge_records, keep), verdict_records=_keep(inputs.verdict_records, keep),
        ranker_records=_keep(inputs.ranker_records, keep), agent_cost_entries=own(inputs.agent_cost_entries),
        judge_cost_entries=own(inputs.judge_cost_entries))


def _restrict_set(aset: AgreementSetInputs | None, dropped: set[str]) -> AgreementSetInputs | None:
    if aset is None or not dropped & set(aset.cases):
        return aset
    keep = [c for c in aset.cases if c not in dropped]
    return dataclasses.replace(aset, cases=tuple(keep), verdict_records=_keep(aset.verdict_records, set(keep)))


def _outcome(r: RuleResult) -> tuple:
    extra = None
    if r.rule == "G1e":
        extra = tuple(sorted((e["model"], e["judge"], e["matches"]) for e in r.inputs.get("comparisons", [])))
    elif r.rule == "G1d":
        extra = (r.inputs.get("top"), r.inputs.get("second"))
    return (r.status, r.proposal_outcome, r.says, extra)


def compute_sensitivity(flags: FlagFile, inputs: SweepInputs, built: BuiltSweep, valid, config: EvalConfig,
                        validity: Validity, main_metrics: SweepMetrics, main_rules: RulesReport, reserved: ReservedInfo, *,
                        pilot_set: AgreementSetInputs | None = None, remeasure_set: AgreementSetInputs | None = None,
                        pilot_model: str | None = None, config_archive_dir=None,
                        g1c=None) -> SensitivityReport:
    """One SensitivitySet per named set. `validity` is the main one, passed through unchanged."""
    main_by_model = {m.model_key: m for m in main_metrics.models}
    out = []
    for name in sorted(flags.sets):
        flagged = flags.sets[name]
        models = {}
        for m in inputs.model_keys:
            drop = {c for c, k in flagged if k == m}
            if not drop:
                continue
            keep = [c for c in inputs.cases if c not in drop]
            if not keep:
                raise FlagFileError(f"set {name!r} excludes every case of model {m!r}: nothing is left to measure.")
            inputs_m = _restrict(inputs, keep)
            built_m = build_sweep(inputs_m, config, valid, config_archive_dir=config_archive_dir)
            models[m] = next(x for x in compute_sweep_metrics(inputs_m, built_m, valid, config, validity).models
                             if x.model_key == m)
        metrics = dataclasses.replace(main_metrics, models=tuple(models.get(m.model_key, m) for m in main_metrics.models))
        drop_pilot = {c for c, k in flagged if k == pilot_model}
        pilot = remeasure = None
        if pilot_set is not None:
            pilot = compute_agreement_set(_restrict_set(pilot_set, drop_pilot), inputs, pilot_model, valid, config)
        if remeasure_set is not None:
            remeasure = compute_agreement_set(_restrict_set(remeasure_set, drop_pilot), inputs, pilot_model, valid, config)
        rules = evaluate_rules(inputs, built, validity, metrics, config, pilot=pilot, remeasure=remeasure,
                               pilot_model=pilot_model, reserved=reserved, g1c=g1c)
        comparison = tuple(
            RuleComparison(a.rule, a.title, a.status, a.says, b.status, b.says, _outcome(a) != _outcome(b))
            for a, b in zip(main_rules.results, rules.results))
        n_main = len(inputs.cases)
        mn = tuple(ModelN(m, n_main, n_main - sum(k == m for _, k in flagged), main_by_model[m].ac1.point,
                          next(x for x in metrics.models if x.model_key == m).ac1.point) for m in inputs.model_keys)
        out.append(SensitivitySet(
            name, tuple(sorted(flagged)), rules, metrics, comparison, mn, main_rules.lead.value, rules.lead.value,
            (main_rules.main_study_models.get("top"), main_rules.main_study_models.get("second")),
            (rules.main_study_models.get("top"), rules.main_study_models.get("second"))))
    return SensitivityReport(flags, tuple(out))
