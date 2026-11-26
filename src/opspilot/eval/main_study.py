"""The main-study driver (harness audit row 14): a thin layer over what `gate1_report` already assembles.

    python scripts/main_study.py --sweep data/runs/<sweep_id> --out <folder> \\
        [--judge-dir DIR] [--sweep-verdicts DIR ...] [--retry-runs DIR --retry-cost-log FILE ...] [--ranker-dir DIR] \\
        [--n-resamples B] [--cases ...] [--labels ...]

It reuses the Gate 1 loaders (`load_sweep_inputs`), the run table (`build_sweep`), the cluster bootstrap
(`bootstrap_metrics`, `bootstrap_costs`), the risk-coverage curves (`risk_coverage`) and the file-hash provenance
(`render.provenance`). It adds one thing: a per-(model, arm, variant) summary of the primary analysis (attempt 1,
repeat 1; metrics.md §1) and the paired differences of each OpsPilot series against the LLM judge(s) and the
BARO-agreement filter, on the same bootstrap resamples.

Per (model, arm, variant, judge): AC@1 and AC@1-strict (agent alone; AC@1 of the rankers), coverage, selective
precision (`accepted_precision` for the verdict arms and the judge; `cond_ac1`, the precision over submitted
diagnoses, for agent alone), matched precision at c* with its realised coverage, and time per case, each with a
95% cluster-bootstrap interval (and the case-level sensitivity interval beside it). The coverage-precision curve
points go to a CSV.

Written into `--out`: main_study_report.md, main_study_report.json, main_study_arms.csv,
main_study_differences.csv, main_study_curves.csv.

**Several verdict folders.** `--sweep-verdicts` can be repeated (the main-arm records, the full-system records, ...).
The records of all folders are read together and grouped by their own (arm, variant), so the coverage checks apply
across them. A repeated (arm, variant, case, model, attempt) in two folders is refused (counts only). Provenance
lists each folder's hash. One `--sweep-verdicts` works exactly as before.

**Retry input.** The main-arm driver (`opspilot.router.main_arm`, docs/verifier/MAIN_ARM.md) leaves attempt 1 in the
sweep (`<sweep>/<model>/<case>.json`) and attempts 2+ in `<out>/runs/<case>/<run_id>.json`, with its own
`<out>/cost_log.jsonl`. `--retry-runs <out>/runs --retry-cost-log <out>/cost_log.jsonl` (a pair per driver output;
repeatable) loads them so the chain rules (R3) find every attempt, and adds a `retry_chains` section with the time
per case summed over each chain. `abandoned/` is never read, and an input inside it, a folder holding it, or a chain
linking into it is refused. Without a retry input nothing changes: the primary analysis is attempt 1 only.

**Dev data only for now.** `final_test` is always False here. The pieces the held-out run needs are hooks that
raise "not implemented yet" (`load_sealed_inputs`, `config_hashes_per_arm_variant`, `retry_analysis`,
`evaluate_success`); nothing guesses in their place.

**Reserved cases (D6, D12).** They count normally in every number, as in the Gate 1 report. Only aggregates are
written: the number of reserved cases in the case list, never their IDs, and the provenance hashes fold the
files of reserved cases into one entry (`render.file_hashes`).

Exit code 0: written and the input checks pass; 1: written, but an input check failed; 2: refused or unusable
input (nothing written).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .bootstrap import BootstrapResult, Estimate, MetricKey, bootstrap_costs, bootstrap_metrics
from .config import EVAL_CONFIG, EvalConfig
from .curves import risk_coverage
from .errors import ConfigError, HarnessError, JoinError, CostError
from .gate1.inputs import ReservedInfo, SweepInputs, SweepLayoutError, check_output_dir, load_reserved, load_sweep_inputs
from .gate1.render import dumps_json, provenance
from .gate1.validity import AGENT_TOML, build_sweep, run_validity
from .cost import arm_costs, chain_time_per_case
from .guards import PROJECT_ROOT, SealedPaths
from .io import DEV_LABELS
from .services import valid_services_by_case

REPORT_SCHEMA = "main_study_report.v1"
DEFAULT_CASES = PROJECT_ROOT / "splits" / "dev_sweep60.csv"
OUT_FILES = ("main_study_report.md", "main_study_report.json", "main_study_arms.csv",
             "main_study_differences.csv", "main_study_curves.csv")

# (column, harness metric name). Each is read from the bootstrap result when the series has it.
ARM_METRICS = (
    ("ac1", "ac1"),
    ("ac1_strict", "ac1_strict"),
    ("coverage", "coverage"),
    ("selective_precision", "accepted_precision"),
    ("precision_over_submitted", "cond_ac1"),
    ("matched_precision_c_star", "matched_precision_c_star"),
    ("matched_coverage_c_star", "matched_coverage_c_star"),
    ("time_per_case_s", "latency_per_case"),
)
# the quantities compared in the paired differences (OpsPilot series minus the reference series)
DIFF_METRICS = (("coverage", "coverage"), ("selective_precision", "accepted_precision"),
                ("matched_precision_c_star", "matched_precision_c_star"),
                ("matched_precision_c_ops", "matched_precision_c_ops"))
# Gate 1 only: the Gate 1 sign-off, the billing placeholder and the pilot size say nothing about the main study.
GATE1_ONLY_CHECKS = frozenset({"sign_off", "billing", "pilot_size"})


# ---------------------------------------------------------------------------------------------- hooks

def load_sealed_inputs(*args, **kwargs):
    """Audit row 13: the sealed test loader (opened once, at Stage 3, by Sonika)."""
    raise NotImplementedError("not implemented yet: the sealed test loader (harness audit row 13). "
                              "The driver reads dev data only (final_test=False).")


def config_hashes_per_arm_variant(*args, **kwargs):
    """Audit row 5: a config hash recorded per (arm, variant), asserted frozen at M2."""
    raise NotImplementedError("not implemented yet: per-(arm, variant) config hashes (harness audit row 5).")


def retry_analysis(*args, **kwargs):
    """Audit row 4: the retry-loop (final attempt) analysis, separate from the primary attempt-1 analysis."""
    raise NotImplementedError("not implemented yet: the retry analysis (harness audit row 4).")


def evaluate_success(*args, **kwargs):
    """Audit row 12: the success evaluator (the thresholds in CLAUDE.md §1, still [NEEDS])."""
    raise NotImplementedError("not implemented yet: the success evaluator (harness audit row 12).")


# ---------------------------------------------------------------------------------------------- results

@dataclass(frozen=True)
class SeriesKey:
    model_key: str
    arm: str
    variant: str | None
    judge_model_key: str | None

    def sort_key(self):
        return (self.model_key, self.arm, self.variant or "", self.judge_model_key or "")


def _est(e: Estimate | None, why: str | None = None) -> dict:
    if e is None:
        return {"point": None, "ci_lo": None, "ci_hi": None, "case_lo": None, "case_hi": None,
                "n_undefined": None, "note": why or "not computed for this series"}
    return {"point": e.point,
            "ci_lo": None if e.cluster is None else e.cluster.lo, "ci_hi": None if e.cluster is None else e.cluster.hi,
            "case_lo": None if e.case_level is None else e.case_level.lo,
            "case_hi": None if e.case_level is None else e.case_level.hi,
            "n_undefined": None if e.cluster is None else e.cluster.n_undefined, "note": e.note}


def _key(k: SeriesKey, metric: str) -> MetricKey:
    return MetricKey(k.model_key, k.arm, k.variant, k.judge_model_key, metric)


def series_keys(table) -> list[SeriesKey]:
    """Every (model, arm, variant, judge) series of the primary analysis (attempt 1, repeat 1)."""
    return sorted({SeriesKey(r.model_key, r.arm, r.variant, r.judge_model_key) for r in table.primary()},
                  key=SeriesKey.sort_key)


def arm_summaries(keys, boot: BootstrapResult, cost_boot: BootstrapResult | None, cost_reason: str | None) -> list[dict]:
    rows = []
    for k in keys:
        metrics = {}
        for col, name in ARM_METRICS:
            if name == "latency_per_case":
                est = None if cost_boot is None else cost_boot.estimates.get(_key(k, name))
                why = cost_reason or ("time not recorded for this arm" if cost_boot is not None else None)
            else:
                est, why = boot.estimates.get(_key(k, name)), None
            metrics[col] = _est(est, why)
        rows.append({"model_key": k.model_key, "arm": k.arm, "variant": k.variant,
                     "judge_model_key": k.judge_model_key, "metrics": metrics})
    return rows


def paired_differences(keys, boot: BootstrapResult) -> list[dict]:
    """OpsPilot (every variant) minus each judge and minus the BARO-agreement filter, per model, on the same
    resamples (the interval is that of the per-resample differences)."""
    out = []
    for o in (k for k in keys if k.arm == "opspilot"):
        refs = [k for k in keys if k.model_key == o.model_key
                and (k.arm == "llm_judge" or (k.arm == "baro_filter" and k.variant is None))]
        for r in refs:
            diffs = {}
            for col, name in DIFF_METRICS:
                a, b = _key(o, name), _key(r, name)
                if a not in boot.estimates or b not in boot.estimates:
                    diffs[col] = _est(None, "metric not computed for one of the two series")
                else:
                    diffs[col] = _est(boot.difference(a, b))
            out.append({"model_key": o.model_key, "opspilot_variant": o.variant, "reference_arm": r.arm,
                        "reference_variant": r.variant, "reference_judge_model_key": r.judge_model_key,
                        "difference": "opspilot minus reference", "metrics": diffs})
    return out


def curve_rows(comparisons) -> list[dict]:
    """The coverage-precision points of every arm's curve (original sample), each series once."""
    seen, rows = set(), []
    for cmp_ in comparisons:
        for a in cmp_.arms:
            sk = SeriesKey(a.model_key, a.arm, a.variant, a.judge_model_key)
            if a.curve is None or sk in seen:
                continue
            seen.add(sk)
            for i, p in enumerate(a.curve.points, 1):
                rows.append({"model_key": a.model_key, "arm": a.arm, "variant": a.variant,
                             "judge_model_key": a.judge_model_key, "point": i, "coverage": p.coverage,
                             "precision": p.precision, "n_accepted": p.n_accepted, "n_correct": p.n_correct})
    return sorted(rows, key=lambda r: (r["model_key"], r["arm"], r["variant"] or "", r["judge_model_key"] or "", r["point"]))


def retry_chain_summary(ri, inputs: SweepInputs, cases) -> list[dict]:
    """Per model, the main OpsPilot arm's retry chains and the time per case summed over each chain (#90's
    `chain_time_per_case`, attempts = the chain's length). Counts and times only; the retry-loop metrics themselves
    are `retry_analysis` (not implemented yet). None where a latency or an attempt is missing (never 0)."""
    n_retry_runs = Counter(r.data.get("model_key") for r in inputs.retry_records)
    out = []
    for m in inputs.model_keys:
        length = {c: 1 for c in cases}
        for row in ri.table.rows(model_key=m, arm="opspilot", variant=None, repeat=1):
            length[row.case_id] = max(length.get(row.case_id, 1), row.attempt)
        out.append({"model_key": m, "arm": "opspilot", "variant": None, "n_cases": len(cases),
                    "n_retry_runs_loaded": n_retry_runs.get(m, 0),
                    "n_cases_retried": sum(v > 1 for v in length.values()),
                    "time_per_case_attempt_1_s": chain_time_per_case(ri.runs, cases, m, attempts=1),
                    "time_per_case_chain_s": chain_time_per_case(ri.runs, cases, m, attempts=length)})
    return out


def with_resamples(config: EvalConfig, n_resamples: int | None) -> EvalConfig:
    """The config with B replaced (a smoke-test run). Everything else, the seed included, is the signed-off value."""
    if n_resamples is None:
        return config
    if isinstance(n_resamples, bool) or not isinstance(n_resamples, int) or n_resamples < 1:
        raise ConfigError(f"--n-resamples must be an integer >= 1, got {n_resamples!r}.")
    data = {**config.data, "bootstrap": {**config.data.get("bootstrap", {}), "n_resamples": n_resamples}}
    return EvalConfig(data, config.source)


# ---------------------------------------------------------------------------------------------- the driver

def run_main_study(*, sweep, out, cases_file=DEFAULT_CASES, labels_file=DEV_LABELS, config_path=EVAL_CONFIG,
                   judge_dir=None, cost_log=None, judge_cost_log=None, ranker_dir=None, sweep_verdicts=None,
                   retry_runs=None, retry_cost_log=None, n_resamples=None, store=None, con=None, agent_toml=AGENT_TOML, reserved_file=None,
                   sealed: SealedPaths | None = None, commit: str | None = None, now: str | None = None,
                   config_archive_dir=None, final_test: bool = False) -> int:
    if final_test is not False:
        load_sealed_inputs()                       # raises NotImplementedError; there is no sealed path yet
    out_dir = check_output_dir(out, sealed)
    base_config = EvalConfig.load(config_path)
    config = with_resamples(base_config, n_resamples)
    inputs: SweepInputs = load_sweep_inputs(sweep, cases_file=cases_file, labels_file=labels_file,
                                            judge_dir=judge_dir, cost_log=cost_log, judge_cost_log=judge_cost_log,
                                            verdicts_dir=sweep_verdicts, ranker_dir=ranker_dir,
                                            retry_runs=retry_runs, retry_cost_log=retry_cost_log, sealed=sealed)
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect(store)
    try:
        valid = valid_services_by_case(inputs.cases, config=config, con=con)
        ids = list(inputs.cases)
        store_versions = {r[0] for r in con.execute(
            "SELECT DISTINCT schema_version FROM cases WHERE list_contains(?, case_id)", [ids]).fetchall()}
    finally:
        if own:
            con.close()

    built = build_sweep(inputs, config, valid, config_archive_dir=config_archive_dir)
    validity = run_validity(inputs, built, config, agent_toml=agent_toml)
    checks = [c for c in validity.checks if c.id not in GATE1_ONLY_CHECKS]
    failed = [c for c in checks if c.status == "fail"]

    ri, cases = built.run_inputs, list(inputs.cases)
    boot = bootstrap_metrics(ri.table, cases, ri.answers, inputs.labels, valid, config, scope="main study, attempt 1")
    cost_boot, cost_reason = None, None
    try:
        cost_boot = bootstrap_costs(arm_costs(ri.table, cases, ri.runs, ri.judge_costs), cases, inputs.labels, config,
                                    scope="main study, time")
    except (CostError, JoinError) as e:
        cost_reason = str(e)
    comparisons = risk_coverage(ri.table, cases, ri.answers, inputs.labels, valid, config)

    keys = series_keys(ri.table)
    arms = arm_summaries(keys, boot, cost_boot, cost_reason)
    diffs = paired_differences(keys, boot)
    curves = curve_rows(comparisons)
    reserved: ReservedInfo = load_reserved(config, inputs.cases, reserved_file)
    n_reserved = len(reserved.ids & set(cases)) if reserved.available else None

    prov = {**provenance(inputs, config, validity, commit=commit, config_path=config_path,
                         store_cases_schema_versions=store_versions, reserved_ids=reserved.ids),
            "tool": "python scripts/main_study.py", "report_schema": REPORT_SCHEMA}
    prov.pop("sign_off", None)
    b_cfg = base_config.require("bootstrap.n_resamples")
    report = {
        "report_schema": REPORT_SCHEMA, "generated_at": now or datetime.now(UTC).isoformat(),
        "analysis": "primary: attempt 1, repeat 1 (metrics.md §1)", "final_test": False,
        "provenance": prov,
        "bootstrap": {**_bootstrap_summary(boot), "n_resamples_config": b_cfg,
                      "n_resamples_overridden": n_resamples is not None and n_resamples != b_cfg},
        "reserved": {"available": reserved.available, "n_reserved_cases_in_analysis": n_reserved,
                     "note": "reserved cases count normally in every number; aggregates only, never listed (D6, D12)"
                             + ("" if reserved.available else f"; reserved file unavailable: {reserved.reason}")},
        "input_checks": [{"id": c.id, "title": c.title, "status": c.status, "detail": c.detail} for c in checks],
        "arms": arms, "paired_differences": diffs, "time_note": cost_reason,
    }
    if inputs.retry_records:
        report["retry_chains"] = retry_chain_summary(ri, inputs, cases)
    check_ids = {"cases": len(cases), "models": list(inputs.model_keys), "judge_models": list(inputs.judge_keys)}
    report["inputs"] = check_ids

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "main_study_report.json").write_text(dumps_json(report), encoding="utf-8")
    (out_dir / "main_study_report.md").write_text(render_markdown(report), encoding="utf-8")
    _write_csv(out_dir / "main_study_arms.csv", ["model_key", "arm", "variant", "judge_model_key"], arms, "metrics",
               [c for c, _ in ARM_METRICS])
    _write_csv(out_dir / "main_study_differences.csv",
               ["model_key", "opspilot_variant", "reference_arm", "reference_variant", "reference_judge_model_key"],
               diffs, "metrics", [c for c, _ in DIFF_METRICS])
    with open(out_dir / "main_study_curves.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["model_key", "arm", "variant", "judge_model_key", "point", "coverage",
                                           "precision", "n_accepted", "n_correct"], lineterminator="\n")
        w.writeheader()
        w.writerows({k: ("" if v is None else v) for k, v in r.items()} for r in curves)
    return 1 if failed else 0


def _bootstrap_summary(res: BootstrapResult) -> dict:
    s = res.settings
    return {"n_resamples": s.n_resamples, "seed": s.seed, "interpolation": s.interpolation,
            "max_undefined_fraction": s.max_undefined_fraction, "min_groups": s.min_groups,
            "n_cases": res.n_cases, "n_groups": res.n_groups, "group_sizes": dict(res.group_sizes),
            "cluster_ci_reported": res.cluster_ci_reported}


def _write_csv(path: Path, id_cols: list[str], rows: list[dict], group: str, metric_cols: list[str]) -> None:
    parts = ("point", "ci_lo", "ci_hi", "case_lo", "case_hi", "n_undefined", "note")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(id_cols + [f"{m}.{p}" for m in metric_cols for p in parts])
        for r in rows:
            w.writerow(["" if r[c] is None else r[c] for c in id_cols]
                       + ["" if r[group][m][p] is None else r[group][m][p] for m in metric_cols for p in parts])


# ---------------------------------------------------------------------------------------------- Markdown

def _fmt(m: dict, pct: bool = False) -> str:
    p = m["point"]
    if p is None:
        return "n/a" + (f" ({m['note']})" if m.get("note") else "")
    f = (lambda x: f"{x:.3f}")
    s = f(p)
    return s + (f" [{f(m['ci_lo'])}, {f(m['ci_hi'])}]" if m["ci_lo"] is not None else " (no CI)")


def render_markdown(rep: dict) -> str:
    b = rep["bootstrap"]
    L = ["# Main-study driver report (dress rehearsal on dev data)", "",
         f"Analysis: {rep['analysis']}. Dev data only (`final_test` = False). Not a result of the main study.", "",
         f"Bootstrap: cluster resampling over {b['n_groups']} groups, B = {b['n_resamples']}, seed {b['seed']}"
         + (f" (**B overridden for a smoke test; the signed-off value is {b['n_resamples_config']}: do not read these "
            "intervals**)" if b["n_resamples_overridden"] else "") + ".", "",
         f"Cases: {rep['inputs']['cases']}; models: {', '.join(rep['inputs']['models'])}; judges: "
         f"{', '.join(rep['inputs']['judge_models']) or 'none'}. Reserved cases in the analysis: "
         f"{rep['reserved']['n_reserved_cases_in_analysis']} (aggregates only, never listed).", "",
         "## Input checks", ""]
    L += [f"- **{c['status']}** {c['title']}: {c['detail']}" for c in rep["input_checks"]]
    L += ["", "## Per arm and variant", "",
          "Coverage: for agent alone the share of cases with a submitted diagnosis, for the verdict arms and the judge "
          "the share accepted. Selective precision: accepted-answer precision (verdict arms, judge); for agent alone see "
          "'precision over submitted'. Intervals are 95% cluster-bootstrap.", ""]
    cols = [c for c, _ in ARM_METRICS]
    L += ["| model | arm | variant | judge | " + " | ".join(cols) + " |", "|" + "---|" * (4 + len(cols))]
    for r in rep["arms"]:
        L.append(f"| {r['model_key']} | {r['arm']} | {r['variant'] or ''} | {r['judge_model_key'] or ''} | "
                 + " | ".join(_fmt(r["metrics"][c]) for c in cols) + " |")
    L += ["", "## Paired differences (OpsPilot minus reference, same resamples)", ""]
    dcols = [c for c, _ in DIFF_METRICS]
    L += ["| model | OpsPilot variant | reference | " + " | ".join(dcols) + " |", "|" + "---|" * (3 + len(dcols))]
    for d in rep["paired_differences"]:
        ref = d["reference_arm"] + (f" ({d['reference_judge_model_key']})" if d["reference_judge_model_key"] else "")
        L.append(f"| {d['model_key']} | {d['opspilot_variant'] or ''} | {ref} | "
                 + " | ".join(_fmt(d["metrics"][c]) for c in dcols) + " |")
    L += ["", "Curve data: `main_study_curves.csv`. Full numbers, case-level intervals and provenance hashes: "
          "`main_study_report.json`, `main_study_arms.csv`, `main_study_differences.csv`.", ""]
    if rep.get("retry_chains"):
        L += ["## Retry chains (main OpsPilot arm; attempts 2+ from the main-arm driver)", "",
              "| model | cases | cases retried | retry runs | time/case, attempt 1 (s) | time/case, whole chain (s) |",
              "|---|---|---|---|---|---|"]
        for r in rep["retry_chains"]:
            f = lambda x: "n/a" if x is None else f"{x:.3f}"   # noqa: E731
            L.append(f"| {r['model_key']} | {r['n_cases']} | {r['n_cases_retried']} | {r['n_retry_runs_loaded']} | "
                     f"{f(r['time_per_case_attempt_1_s'])} | {f(r['time_per_case_chain_s'])} |")
        L += ["", "The primary analysis above is attempt 1 only; the retry-loop analysis is not implemented yet.", ""]
    if rep.get("time_note"):
        L += [f"Time per case not computed: {rep['time_note']}", ""]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python scripts/main_study.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--sweep", required=True, help="the sweep folder (manifest.json, <model>/, judge/)")
    ap.add_argument("--out", required=True, help="folder for the report files")
    ap.add_argument("--judge-dir", help="default: <sweep>/judge")
    ap.add_argument("--cost-log", help="default: <sweep>/cost_log.jsonl")
    ap.add_argument("--judge-cost-log", help="default: <judge-dir>/cost_log.jsonl")
    ap.add_argument("--ranker-dir", help="BARO / multi-source BARO ranker output (optional)")
    ap.add_argument("--sweep-verdicts", action="append",
                    help="OpsPilot and BARO-filter verdict records on the sweep cases; repeat for several folders "
                         "(main arm, full system, ...), grouped by each record's (arm, variant)")
    ap.add_argument("--retry-runs", action="append",
                    help="the main-arm driver's <out>/runs (attempts 2+); repeat per driver output, with --retry-cost-log")
    ap.add_argument("--retry-cost-log", action="append", help="the main-arm driver's <out>/cost_log.jsonl (one per --retry-runs)")
    ap.add_argument("--n-resamples", type=int, help="replace bootstrap.n_resamples (smoke test only; the seed stays)")
    ap.add_argument("--cases", default=str(DEFAULT_CASES), help="default: splits/dev_sweep60.csv")
    ap.add_argument("--labels", default=str(DEV_LABELS), help="dev labels (default: labels/dev_labels.csv)")
    ap.add_argument("--config", default=str(EVAL_CONFIG), help="default: configs/eval.toml")
    ap.add_argument("--store", help="the evidence store (default: data/store)")
    ap.add_argument("--agent-toml", default=str(AGENT_TOML))
    ap.add_argument("--reserved-file", help="the D6 reserved-groups file (default: splits/reserved_remeasure.json)")
    a = ap.parse_args(argv)
    try:
        code = run_main_study(sweep=a.sweep, out=a.out, cases_file=a.cases, labels_file=a.labels, config_path=a.config,
                              judge_dir=a.judge_dir, cost_log=a.cost_log, judge_cost_log=a.judge_cost_log,
                              ranker_dir=a.ranker_dir, sweep_verdicts=a.sweep_verdicts,
                              retry_runs=a.retry_runs, retry_cost_log=a.retry_cost_log, n_resamples=a.n_resamples,
                              store=a.store, agent_toml=Path(a.agent_toml), reserved_file=a.reserved_file)
    except HarnessError as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(f"wrote {', '.join(OUT_FILES)} in {a.out}" + ("" if code == 0 else "  (an input check failed; see the report)"))
    return code


if __name__ == "__main__":
    sys.exit(main())
