"""One command from a sweep's output to what the Gate 1 meeting needs.

    python -m opspilot.eval.gate1_report --sweep data/runs/<sweep_id> --out reports/gate1 \\
        [--judge-dir DIR] [--cost-log F] [--judge-cost-log F] [--ranker-dir DIR] [--sweep-verdicts DIR] \\
        [--pilot-verdicts DIR [--pilot-cases splits/pilot_cases.json] --pilot-model KEY] [--remeasure-verdicts DIR --remeasure-cases CSV] \\
        [--flagged-runs FILE] [--g1c-summary FILE] [--cases splits/dev_sweep60.csv] [--labels labels/dev_labels.csv] [--config configs/eval.toml] [--store data/store]

Writes `gate1_report.md`, `gate1_report.json` and `gate1_decision_record.draft.md` into `--out`. Dev data only:
every path goes through the sealed-data guard and every case must be a dev case. The report states what the
rules give; it takes no decision. Exit code 0: written and valid for decisions; 1: written, but a validity check
failed ("not valid for decisions"); 2: refused or unusable input (nothing written).
"""
from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from .config import EVAL_CONFIG, EvalConfig
from .errors import HarnessError, JoinError
from .gate1.agreement_sets import AgreementSet, compute_agreement_set
from .gate1.g1c import load_g1c_summary
from .gate1.inputs import (SweepLayoutError, check_output_dir, load_agreement_set, load_reserved, load_sweep_inputs)
from .gate1.metrics import compute_sweep_metrics
from .gate1.render import (dumps_json, provenance, render_decision_record, render_markdown, report_dict)
from .gate1.rules import evaluate_rules
from .gate1.sensitivity import compute_sensitivity, load_flag_file
from .gate1.validity import AGENT_TOML, build_sweep, run_validity
from .guards import PROJECT_ROOT, SealedPaths
from .reserved import PILOT_FILE, load_pilot_case_ids, load_reserved_case_ids
from .io import DEV_LABELS
from .services import valid_services_by_case

DEFAULT_CASES = PROJECT_ROOT / "splits" / "dev_sweep60.csv"
OUT_FILES = ("gate1_report.md", "gate1_report.json", "gate1_decision_record.draft.md")


def run_report(*, sweep, out, cases_file=DEFAULT_CASES, labels_file=DEV_LABELS, config_path=EVAL_CONFIG,
               judge_dir=None, cost_log=None, judge_cost_log=None, ranker_dir=None, sweep_verdicts=None,
               pilot_verdicts=None, pilot_cases=None, pilot_model=None, remeasure_verdicts=None, remeasure_cases=None,
               store=None, con=None, agent_toml=AGENT_TOML, reserved_file=None, sealed: SealedPaths | None = None,
               commit: str | None = None, now: str | None = None, config_archive_dir=None, flagged_runs=None, g1c_summary=None) -> int:
    out_dir = check_output_dir(out, sealed)
    if pilot_verdicts is not None and pilot_model is None:
        raise SweepLayoutError("--pilot-verdicts needs --pilot-model (whose diagnoses the pilot uses is [TBD: team], "
                               "so the tool will not guess).")
    if remeasure_verdicts is not None and (remeasure_cases is None or pilot_model is None or pilot_verdicts is None):
        raise SweepLayoutError("--remeasure-verdicts needs --remeasure-cases, and the pilot (--pilot-verdicts, "
                               "--pilot-model): 'persists' is judged against the pilot.")
    config = EvalConfig.load(config_path)
    inputs = load_sweep_inputs(sweep, cases_file=cases_file, labels_file=labels_file, judge_dir=judge_dir,
                               cost_log=cost_log, judge_cost_log=judge_cost_log, verdicts_dir=sweep_verdicts,
                               ranker_dir=ranker_dir, sealed=sealed)
    if pilot_model is not None and pilot_model not in inputs.model_keys:
        raise SweepLayoutError(f"--pilot-model {pilot_model!r} is not a model of this sweep {list(inputs.model_keys)}.")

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
    pilot = remeasure = pset = rset = None
    extra_files: list = []
    if pilot_verdicts is not None:
        # the pilot list is splits/pilot_cases.json (D6), read through the hash-checked, fail-closed loader
        pilot_path = PILOT_FILE if pilot_cases is None else Path(pilot_cases)
        pilot_ids = load_pilot_case_ids(config, pilot_path)
        # second line of defence behind the pilot runner's own check: no pilot case may be in a reserved group (D6)
        reserved_ids = load_reserved_case_ids(config, None if reserved_file is None else Path(reserved_file))
        overlap = sorted(pilot_ids & reserved_ids)
        if overlap:
            raise JoinError(f"pilot: {len(overlap)} pilot case(s) are in a reserved group; "
                            "the pilot must not touch the reserved re-measurement groups (D6). Refusing.")
        pset = load_agreement_set("pilot", pilot_verdicts, sweep_cases=inputs.cases, sealed=sealed,
                                  case_ids=pilot_ids, cases_source=pilot_path)
        pilot = compute_agreement_set(pset, inputs, pilot_model, valid, config)
        extra_files += list(pset.input_files)
    if remeasure_verdicts is not None:
        rset = load_agreement_set("remeasure", remeasure_verdicts, remeasure_cases, sweep_cases=inputs.cases, sealed=sealed)
        remeasure = compute_agreement_set(rset, inputs, pilot_model, valid, config)
        extra_files += list(rset.input_files)

    g1c = None
    if g1c_summary is not None:
        # the Stage 2 summary of the failure-mode coding (scripts/g1c_failure_modes.py): counts only, hashed into provenance
        g1c = load_g1c_summary(g1c_summary, sealed=sealed)
        extra_files.append(("g1c_summary", Path(g1c_summary)))
    validity = run_validity(inputs, built, config, agent_toml=agent_toml,
                            n_pilot_submitted=None if pilot is None or pilot.agreement is None else pilot.agreement.n_submitted)
    metrics = compute_sweep_metrics(inputs, built, valid, config, validity)
    reserved = load_reserved(config, inputs.cases, reserved_file)
    rules = evaluate_rules(inputs, built, validity, metrics, config, pilot=pilot, remeasure=remeasure,
                           pilot_model=pilot_model, reserved=reserved, g1c=g1c)

    sensitivity = flags = None
    if flagged_runs is not None:
        # a sensitivity view only: validity above and the main rules are untouched by it
        flags = load_flag_file(flagged_runs, inputs, sealed=sealed)
        sensitivity = compute_sensitivity(flags, inputs, built, valid, config, validity, metrics, rules, reserved,
                                          pilot_set=pset, remeasure_set=rset, pilot_model=pilot_model,
                                          config_archive_dir=config_archive_dir, g1c=g1c)
        extra_files.append(("flagged_runs", Path(flagged_runs)))
    prov = provenance(inputs, config, validity, extra_files, commit=commit, config_path=config_path,
                   store_cases_schema_versions=store_versions, flagged=flags, g1c=g1c,
                   reserved_ids=reserved.ids)
    generated_at = now or datetime.now(UTC).isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "gate1_report.md").write_text(render_markdown(prov, validity, metrics, rules, pilot, remeasure, reserved, inputs, sensitivity),
                                             encoding="utf-8")
    (out_dir / "gate1_report.json").write_text(
        dumps_json(report_dict(prov, validity, metrics, rules, pilot, remeasure, reserved, inputs, generated_at, sensitivity)),
        encoding="utf-8")
    (out_dir / "gate1_decision_record.draft.md").write_text(
        render_decision_record(prov, validity, metrics, rules, reserved, sensitivity), encoding="utf-8")
    return 0 if validity.valid_for_decisions else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.eval.gate1_report", description=__doc__.split("\n\n")[0])
    ap.add_argument("--sweep", required=True, help="the sweep folder (manifest.json, <model>/, judge/)")
    ap.add_argument("--out", required=True, help="folder for the report files")
    ap.add_argument("--judge-dir", help="default: <sweep>/judge")
    ap.add_argument("--cost-log", help="default: <sweep>/cost_log.jsonl")
    ap.add_argument("--judge-cost-log", help="default: <judge-dir>/cost_log.jsonl")
    ap.add_argument("--ranker-dir", help="BARO / multi-source BARO ranker output (optional)")
    ap.add_argument("--sweep-verdicts", help="OpsPilot (and BARO-filter) verdict records on the sweep cases (optional; G1e, c_ops)")
    ap.add_argument("--pilot-verdicts", help="G1a pilot verdict records (OpsPilot and BARO filter) of the --pilot-model: the pilot "
                    "runner's <out>/<model_key>/verdicts/ folder for that model")
    ap.add_argument("--pilot-cases", help="the pilot list: a JSON array, hash-checked against [pilot] sha256 in the config (default: splits/pilot_cases.json)")
    ap.add_argument("--pilot-model", help="whose diagnoses the pilot uses ([TBD: team]; must be named). One report takes ONE pilot model; the pilot "
                    "runner (#30) writes one folder per model (<out>/<model_key>/verdicts/), so point --pilot-verdicts at "
                    "the folder of the model named here (other models' records are ignored if present)")
    ap.add_argument("--remeasure-verdicts", help="G1a re-measurement verdict records ('persists')")
    ap.add_argument("--remeasure-cases", help="the re-measurement set's case list")
    ap.add_argument("--flagged-runs", help="a committed JSON file of named sets of flagged runs (case_id, model_key): adds a "
                    "sensitivity view with those runs excluded, beside the main analysis (which decides); see gate1/sensitivity.py")
    ap.add_argument("--g1c-summary", help="the Stage 2 summary JSON written by scripts/g1c_failure_modes.py: G1c is computed from it "
                    "(its path and SHA-256 go into the provenance). Without it G1c stays not_yet_computable. G1c is valid for "
                    "decisions only if second-coder agreement meets failure_modes.agreement_kappa_min")
    ap.add_argument("--cases", default=str(DEFAULT_CASES), help="the sweep's case list (default: splits/dev_sweep60.csv)")
    ap.add_argument("--labels", default=str(DEV_LABELS), help="dev labels (default: labels/dev_labels.csv)")
    ap.add_argument("--config", default=str(EVAL_CONFIG), help="default: configs/eval.toml")
    ap.add_argument("--store", help="the evidence store (default: data/store)")
    ap.add_argument("--agent-toml", default=str(AGENT_TOML))
    ap.add_argument("--reserved-file", help="the D6 reserved-groups file (default: splits/reserved_remeasure.json)")
    a = ap.parse_args(argv)
    try:
        code = run_report(sweep=a.sweep, out=a.out, cases_file=a.cases, labels_file=a.labels, config_path=a.config,
                          judge_dir=a.judge_dir, cost_log=a.cost_log, judge_cost_log=a.judge_cost_log,
                          ranker_dir=a.ranker_dir, sweep_verdicts=a.sweep_verdicts, pilot_verdicts=a.pilot_verdicts,
                          pilot_cases=a.pilot_cases, pilot_model=a.pilot_model, remeasure_verdicts=a.remeasure_verdicts,
                          remeasure_cases=a.remeasure_cases, store=a.store, agent_toml=Path(a.agent_toml),
                          reserved_file=a.reserved_file, flagged_runs=a.flagged_runs, g1c_summary=a.g1c_summary)
    except HarnessError as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(f"wrote {', '.join(OUT_FILES)} in {a.out}" + ("" if code == 0 else "  (NOT VALID FOR DECISIONS)"))
    return code


if __name__ == "__main__":
    sys.exit(main())
