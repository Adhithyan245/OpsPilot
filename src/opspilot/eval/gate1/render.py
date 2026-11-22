"""Render the Gate 1 report: Markdown, JSON (every number, with provenance) and the decision-record draft.

All three are deterministic: the same inputs and config give the same bytes, except the JSON's one
`generated_at` field. Wording is "the rules give ...": nothing here is a decision; the draft decision record
has [EDIT] and [PENDING] markers for what the team and Sonika still have to write.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import subprocess
from pathlib import Path

from ..config import EvalConfig
from ..cost import SpendReport
from ..guards import PROJECT_ROOT
from .agreement_sets import AgreementSet
from .inputs import ReservedInfo, SweepInputs
from .metrics import ModelMetrics, Num, SweepMetrics
from .rules import RulesReport
from .validity import Validity

REPORT_SCHEMA = "gate1_report.v1"


# ---------------------------------------------------------------------------------------------- provenance

def git_commit() -> str:
    """HEAD of the repository the tool runs from (`git rev-parse HEAD` only; nothing else is run)."""
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=20)
        return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def file_hashes(files) -> dict[str, str]:
    """SHA-256 of each input file, keyed by a machine-independent label."""
    return {label: hashlib.sha256(Path(path).read_bytes()).hexdigest() for label, path in sorted(files)}


def provenance(inputs: SweepInputs, config: EvalConfig, validity: Validity, extra_files=(), commit: str | None = None,
               config_path=None, store_cases_schema_versions=None, flagged=None) -> dict:
    files = list(inputs.input_files) + list(extra_files)
    if config_path is not None:
        files.append(("config/eval.toml", config_path))
    return {
        "flagged_runs": None if flagged is None else {"path": flagged.path, "sha256": flagged.sha256,
                                                      "sets": {k: len(v) for k, v in sorted(flagged.sets.items())}},
        "tool": "python -m opspilot.eval.gate1_report", "report_schema": REPORT_SCHEMA,
        "git_commit": git_commit() if commit is None else commit,
        "config": config.data, "store_schema_version": config.store_schema_version(),
        # `cases.schema_version` read from the store that was actually opened (--store), beside the config value
        "store_cases_schema_versions": None if store_cases_schema_versions is None else sorted(store_cases_schema_versions),
        "manifest": inputs.manifest, "summary": inputs.summary,
        "n_cases": len(inputs.cases), "models": list(inputs.model_keys), "judge_models": list(inputs.judge_keys),
        "input_files": file_hashes(files),
        "sign_off": next((c.detail for c in validity.checks if c.id == "sign_off"), None)}


# ---------------------------------------------------------------------------------------------- JSON

def jsonable(obj):
    if isinstance(obj, SpendReport):
        d = {f.name: jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
        d["total_usd"] = obj.total_usd
        return d
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [jsonable(v) for v in (sorted(obj) if isinstance(obj, (set, frozenset)) else obj)]
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "item"):                      # numpy scalar
        return obj.item()
    return obj


def report_dict(prov: dict, validity: Validity, metrics: SweepMetrics, rules: RulesReport, pilot: AgreementSet | None,
                remeasure: AgreementSet | None, reserved: ReservedInfo, inputs: SweepInputs, generated_at: str,
                sensitivity=None) -> dict:
    return jsonable({
        "generated_at": generated_at,
        "valid_for_decisions": validity.valid_for_decisions,
        "provenance": prov,
        "validity": {"checks": validity.checks},
        "metrics": metrics,
        "agreement_sets": {"pilot": pilot, "remeasure": remeasure},
        "reserved": {"available": reserved.available, "reason": reserved.reason, "n_ids": len(reserved.ids),
                     "in_sweep": sorted(reserved.ids & set(inputs.cases))},
        "rules": rules.results, "lead_question": rules.lead, "main_study_models": rules.main_study_models,
        "sensitivity": None if sensitivity is None else {
            "main_analysis_decides": True, "any_difference": sensitivity.any_difference,
            "file": sensitivity.file, "sets": sensitivity.sets},
    })


def dumps_json(d: dict) -> str:
    return json.dumps(d, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


# ---------------------------------------------------------------------------------------------- Markdown

def f(x, d=3):
    return "—" if x is None else f"{x:.{d}f}"


def c(n: Num, d=3, usd=False) -> str:
    """A number with its 95% cluster interval: `0.500 [0.333, 0.667]`; the reason if it is missing."""
    if n.point is None:
        return f"n/a ({n.note})" if n.note else "n/a"
    s = f"${n.point:.{d + 1}f}" if usd else f"{n.point:.{d}f}"
    if n.cluster is not None:
        lo, hi = n.cluster
        s += f" [{lo:.{d + (1 if usd else 0)}f}, {hi:.{d + (1 if usd else 0)}f}]"
    elif n.note:
        s += f" ({n.note})"
    return s


def _row(*cells) -> str:
    return "| " + " | ".join(str(x) for x in cells) + " |"


def _table(header, rows) -> list[str]:
    return [_row(*header), _row(*["---"] * len(header))] + [_row(*r) for r in rows] + [""]


def _tag(tainted: bool) -> str:
    return " **[NOT VALID FOR DECISIONS]**" if tainted else ""


def render_markdown(prov: dict, validity: Validity, metrics: SweepMetrics, rules: RulesReport,
                    pilot: AgreementSet | None, remeasure: AgreementSet | None, reserved: ReservedInfo,
                    inputs: SweepInputs, sensitivity=None) -> str:
    L: list[str] = ["# Gate 1 report", ""]
    if not validity.valid_for_decisions:
        L += ["> **NOT VALID FOR DECISIONS.** Failed checks: " + "; ".join(f"{x.title} ({x.id})" for x in validity.failed)
              + ". Everything that could still be computed is shown below, each part marked where a failed check "
                "touches it.", ""]
    if sensitivity is not None and sensitivity.any_difference:
        L += _sensitivity_banner(sensitivity)
    sign = next((x.detail for x in validity.checks if x.id == "sign_off"), "")
    L += [f"Generated from `{prov['report_schema']}` inputs at commit `{prov['git_commit']}`. {sign}",
          "This report states what the rules give. It takes no decision (the team does, at the Gate 1 meeting).",
          f"Every threshold is read from `configs/eval.toml`; a threshold that is unset says so. Store schema version "
          f"{prov['store_schema_version']} (config); `cases.schema_version` in the store opened: "
          f"{prov.get('store_cases_schema_versions')}; {prov['n_cases']} cases; models {prov['models']}; judges {prov['judge_models']}.",
          f"Intervals are 95% cluster-bootstrap (groups of dataset × system × service × fault type), B = "
          f"{metrics.bootstrap['n_resamples']}, seed {metrics.bootstrap['seed']}, {metrics.bootstrap['n_groups']} groups"
          + ("" if metrics.bootstrap["cluster_ci_reported"] else " (too few for an interval: point estimates only)") + ".", ""]

    L += ["## 1. Validity (Tier 0 and Tier 1)", ""]
    L += _table(["Check", "Status", "Detail"], [(x.title, x.status.upper(), x.detail) for x in validity.checks])

    L += ["## 2. Per-model results", "", "### Accuracy (over all N cases; a case that did not submit counts as wrong)", ""]
    L += _table(["Model", "N", "Submitted", "c_max", "AC@1", "AC@3", "AC@1 strict", "AC@3 strict", "AC@1 over submitted",
                 "Non-service answers"],
                [(m.model_key, m.n_cases, m.n_submitted, f(m.c_max), c(m.ac1), c(m.ac3), c(m.ac1_strict), c(m.ac3_strict),
                  c(m.cond_ac1), m.non_service_answers) for m in metrics.models])
    L += ["### Status counts (agent runs, attempt 1, repeat 1)", ""]
    statuses = sorted({s for m in metrics.models for s in m.status_counts})
    L += _table(["Model"] + statuses + ["Refusal categories", "Missing cases"],
                [(m.model_key, *[m.status_counts.get(s, 0) for s in statuses], m.refusal_categories or "—",
                  ", ".join(m.missing_cases) or "—") for m in metrics.models])
    L += ["### Cost and time (D9: G1d's tie-break is time per case = saved repeat-1 agent seconds over N; cost per case is kept for provenance; judge spend is separate)" + _tag(validity.tainted("cost")), ""]
    L += _table(["Model", "Cost per case", "Time per case (s, G1d tie-break)", "Main $", "Repeats $", "Unsaved $", "Retries $", "Cost per accepted",
                 "Latency per case (s)", "Latency per accepted (s)", "Cases without a record"],
                [(m.model_key, c(m.cost.cost_per_case, usd=True), c(m.cost.time_per_case, 1),
                  *(["n/a"] * 4 if m.cost.spend is None else
                    [f"${x:.4f}" for x in (m.cost.spend.main_usd, m.cost.spend.repeats_usd, m.cost.spend.unsaved_usd,
                                           m.cost.spend.retry_usd)]),
                  c(m.cost.cost_per_accepted, usd=True), c(m.cost.latency_per_case, 1), c(m.cost.latency_per_accepted, 1),
                  m.cost.n_without_record if m.cost.n_without_record is not None else "n/a") for m in metrics.models])
    if metrics.cost_reason:
        L += [f"Cost could not be fully computed: {metrics.cost_reason}", ""]
    L += ["### G1b: wrong-but-confident (submitted, wrong, confidence ≥ τ)", ""]
    L += _table(["Model", "τ", "Wrong-but-confident", "Submitted", "Rate over submitted (G1b)", "Rate over N (alongside)"],
                [(m.model_key, m.g1b.tau, m.g1b.n_wrong_confident, m.g1b.n_submitted, c(m.g1b.rate_submitted),
                  c(m.g1b.rate_n)) for m in metrics.models])

    judges = [(m, jk, j) for m in metrics.models for jk, j in sorted(m.judges.items())]
    if judges:
        L += ["### LLM-judge arm, per judge model" + _tag(validity.tainted("judge")), "",
              f"Ordering of the judge's curve: `{metrics.judge_order}`; c* = {metrics.c_star}.", ""]
        L += _table(["Diagnoses of", "Judge", "Coverage", "Accepted precision", "False-rejection", "Not-sure", "AURC",
                     "Matched precision at c*", "Matched precision at c_ops", "Gap to OpsPilot at c_ops", "Judge status counts",
                     "Not judged"],
                    [(m.model_key, jk, c(j.coverage), c(j.accepted_precision), c(j.false_rejection_rate), c(j.not_sure_rate),
                      c(j.aurc), c(j.matched_precision_c_star) + f" at {f(j.matched_coverage_c_star.point)}",
                      c(j.matched_precision_c_ops) + (f" at {f(j.matched_coverage_c_ops.point)}"
                                                      if j.matched_coverage_c_ops.point is not None else ""),
                      c(j.gap_vs_opspilot_c_ops), j.status_counts, j.not_judged) for m, jk, j in judges])
        L += ["### Judge cost (kept apart from G1d and G1f)", ""]
        L += _table(["Diagnoses of", "Judge", "Judge's own spend", "Agent + judge per case", "Agent + judge per accepted"],
                    [(m.model_key, jk, f"${j.judge_cost_usd:.4f}", c(j.cost_per_case_with_judge, usd=True),
                      c(j.cost_per_accepted_with_judge, usd=True)) for m, jk, j in judges])
        if metrics.judge_spend:
            L += _table(["Judge model", "Main $", "Repeats $", "Unsaved $", "Retries $", "Per case (over N)"],
                        [(s.model_key, f"${s.main_usd:.4f}", f"${s.repeats_usd:.4f}", f"${s.unsaved_usd:.4f}",
                          f"${s.retry_usd:.4f}", f"${s.cost_per_case:.4f}") for s in metrics.judge_spend])
        elif metrics.judge_spend_reason:
            L += [f"Judge spend not computed: {metrics.judge_spend_reason}", ""]
    verifiers = [(m, a, v) for m in metrics.models for a, v in sorted(m.verifiers.items())]
    if verifiers:
        L += ["### Verdict arms (OpsPilot prototype, BARO-agreement filter)", ""]
        L += _table(["Diagnoses of", "Arm", "Accept coverage", "Accepted precision", "False-rejection", "Not-sure", "AURC",
                     "AURC (tier, score only)", "Matched at c*", "Matched at c_ops"],
                    [(m.model_key, a, c(v.coverage), c(v.accepted_precision), c(v.false_rejection_rate), c(v.not_sure_rate),
                      c(v.aurc), c(v.aurc_sensitivity), c(v.matched_precision_c_star), c(v.matched_precision_c_ops))
                     for m, a, v in verifiers])
    if metrics.rankers:
        L += ["### BARO rankers and chance", ""]
        L += _table(["Arm", "Variant", "Status counts", "AC@1", "AC@3", "Coverage"],
                    [(r.arm, r.variant or "—", r.status_counts, c(r.ac1), c(r.ac3), c(r.coverage)) for r in metrics.rankers])

    L += ["## 3. The rules, in the §3 precedence order", "",
          "Status is one of holds, does_not_hold, applies (a rule that says \"always\"), or not_yet_computable; "
          "`proposal` replaces holds / does_not_hold / applies while Gate 1 is not signed off, because the outcome then "
          "rests on a pending proposal value (the would-be outcome is given in the text). "
          "\"the rules give\" is what the rule says; it is not a decision.", ""]
    for r in rules.results:
        lead_in = "Result" if r.rule == "Tier 0/1" else "The rules give"
        L += [f"### {r.rule}: {r.title}: **{r.status}**{_tag(r.tainted)}", "", f"{lead_in}: {r.says}.", ""]
        if r.thresholds:
            L += ["Thresholds (from `configs/eval.toml`):"] + [
                f"- {k}: " + (f"{v['value']} (`{v['key']}`)" if v["value"] is not None else f"**{v['note']}**")
                for k, v in r.thresholds.items()] + [""]
        if r.inputs and r.rule != "Tier 0/1":
            L += ["Inputs:"] + [f"- {k}: `{json.dumps(jsonable(v), sort_keys=True)}`" for k, v in r.inputs.items()] + [""]
        if r.missing:
            L += ["Not yet computable, needs:"] + [f"- {x}" for x in r.missing] + [""]
        if r.notes:
            L += ["Notes:"] + [f"- {x}" for x in r.notes] + [""]
    L += ["## 4. Lead research question", "",
          f"The rules give: **{rules.lead.value}**{' (PROVISIONAL)' if rules.lead.provisional else ''}. {rules.lead.reason}", ""]
    L += ["## 5. Reserved cases (decisions D6 and D12)", "",
          (f"{len(reserved.ids & set(inputs.cases))} of the {len(inputs.cases)} sweep cases are in the reserved groups; "
           "all sweep cases are used in every measurement, as D6 says, extended to G1e by D12 (reserved groups count normally; rule V4 bars only "
           "inspecting and tuning on them)." if reserved.available else
           f"The reserved file is not available ({reserved.reason}); all sweep cases are used."), ""]
    if sensitivity is not None:
        L += _sensitivity_section(sensitivity)
    return "\n".join(L).rstrip("\n") + "\n"


# ---------------------------------------------------------------------------------------------- decision record

def render_decision_record(prov: dict, validity: Validity, metrics: SweepMetrics, rules: RulesReport,
                           reserved: ReservedInfo, sensitivity=None) -> str:
    byrule = {r.rule: r for r in rules.results}
    L = ["# Gate 1 decision record (DRAFT)", "",
         "Generated from the Gate 1 report for Sonika to edit. Every line says what **the rules give**; the decisions "
         "are the team's. Edit the [EDIT] markers, fill the [PENDING] ones, and delete this paragraph.", ""]
    if not validity.valid_for_decisions:
        L += ["> **NOT VALID FOR DECISIONS.** Failed checks: " + "; ".join(x.title for x in validity.failed) +
              ". Do not record decisions from this draft until they are fixed and the report is re-run.", ""]
    if sensitivity is not None and sensitivity.any_difference:
        L += _sensitivity_banner(sensitivity)
    L += [f"- Date of the Gate 1 meeting: [PENDING]", "- Attendees: [PENDING] (Adhi, Pavani, Rohit, Sonika)",
          f"- Report commit: `{prov['git_commit']}`; sign-off state: {next((x.detail for x in validity.checks if x.id == 'sign_off'), '')}",
          "- Billing reconciliation (logged minus billed, USD and % of billed): [PENDING] (Adhi)", ""]
    g1d = byrule["G1d"]
    L += ["## 1. Main-study models (G1d)", "", f"The rules give: {g1d.says}.", ""]
    if g1d.missing:
        L += ["Not yet computable: " + "; ".join(g1d.missing) + "."]
    L += ["", "Decision: [EDIT: the team's choice of main-study models]", ""]
    L += ["## 2. Check build order (G1c)", "", f"The rules give: {byrule['G1c'].says}. Needs: " + "; ".join(byrule["G1c"].missing) + ".",
          "", "Decision: [EDIT]", ""]
    L += ["## 3. Lead research question (G1a, then G1b, §3)", "",
          f"The rules give: {rules.lead.value}" + (" (PROVISIONAL)" if rules.lead.provisional else "") + f". {rules.lead.reason}", "",
          "Decision: [EDIT]", ""]
    L += ["## 4. Rule outcomes", ""]
    L += _table(["Rule", "Status", "The rules give", "Missing"],
                [(r.rule, r.status, r.says, "; ".join(r.missing) or "—") for r in rules.results])
    L += ["## 5. Head-to-head (G1e) and cost (G1f)", "",
          f"G1e: {byrule['G1e'].status}. The rules give: {byrule['G1e'].says}.",
          f"G1f: {byrule['G1f'].status}. The rules give: {byrule['G1f'].says}. " +
          ("Needs: " + "; ".join(byrule['G1f'].missing) + "." if byrule['G1f'].missing else ""), "",
          "Reserved cases in G1e: " + next((n for n in byrule["G1e"].notes if n.startswith("Reserved cases")), "[EDIT]"), ""]
    L += ["## 6. Thresholds used", "", "Proposals pending the team's sign-off (`configs/eval.toml`):", ""]
    cfg = prov["config"]
    for sect in ("coverage", "bootstrap", "chance", "gate1", "success"):
        for k, v in sorted(cfg.get(sect, {}).items()):
            L.append(f"- {sect}.{k} = {v}")
    if sensitivity is not None:
        L += ["## 7. Sensitivity: flagged runs excluded", ""] + _sensitivity_summary(sensitivity) + [""]
    L += ["", f"## {8 if sensitivity is not None else 7}. Other notes", "", "[EDIT]", ""]
    return "\n".join(L).rstrip("\n") + "\n"


# ---------------------------------------------------------------------------------------------- sensitivity

def _sensitivity_banner(sens) -> list[str]:
    diffs = [f"`{s.name}`: " + ", ".join(s.differing_rules) for s in sens.sets if s.any_difference]
    return ["> **SENSITIVITY: A RULE OUTCOME CHANGES WHEN FLAGGED RUNS ARE EXCLUDED.** " + "; ".join(diffs) +
            ". The main analysis (all runs as recorded) is the one that decides; this is shown so the team sees that "
            "the outcome depends on the flagged runs. Details: the sensitivity section.", ""]


def _sensitivity_summary(sens) -> list[str]:
    L = [f"Flag file `{sens.file.path}`, SHA-256 `{sens.file.sha256}`. **The main analysis (all runs as recorded) "
         "decides; the sensitivity sets are not decisions.**"]
    for s in sens.sets:
        L.append(f"- `{s.name}` ({len(s.runs)} run(s) excluded): " + (
            "**outcome differs for " + ", ".join(s.differing_rules) + "**" if s.any_difference else
            "every rule outcome, the lead question and the main-study models are the same as in the main analysis"))
    return L


def _sensitivity_section(sens) -> list[str]:
    L = ["## 6. Sensitivity: flagged runs excluded", "",
         "**The main analysis (all runs as recorded, sections 2 to 5) decides. This section is a sensitivity view: it is "
         "not a decision and does not change the main result.** An excluded run is a flagged run left out of the "
         "measurement; it is not a missing run, so it does not affect validity (section 1 is computed on all runs).", "",
         f"Flag file: `{sens.file.path}`, SHA-256 `{sens.file.sha256}`. Each model is measured on the cases it still has "
         "once its flagged runs are excluded, so N differs between models.", ""]
    if sens.any_difference:
        L += _sensitivity_banner(sens)
    for s in sens.sets:
        L += [f"### Set `{s.name}`: {len(s.runs)} run(s) excluded", "",
              "Excluded (case, model): " + ", ".join(f"{c}/{m}" for c, m in s.runs), ""]
        L += _table(["Model", "N (main)", "N (set)", "AC@1 (main)", "AC@1 (set)"],
                    [(m.model_key, m.n_main, m.n_set, f(m.ac1_main), f(m.ac1_set)) for m in s.models])
        L += _table(["Rule", "Main analysis (decides)", "Set " + s.name, "Same?"],
                    [(x.rule, f"{x.main_status}: {x.main_says}", f"{x.set_status}: {x.set_says}",
                      "**DIFFERS**" if x.differs else "same") for x in s.comparison])
        L += [f"Lead question: main **{s.lead_main}**; set **{s.lead_set}**" + (" (**DIFFERS**)" if s.lead_main != s.lead_set else " (same)") + ".",
              f"Main-study models (G1d): main {s.top_second_main}; set {s.top_second_set}" + (" (**DIFFERS**)" if s.top_second_main != s.top_second_set else " (same)") + ".", ""]
    return L
