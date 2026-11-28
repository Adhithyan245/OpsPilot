"""Tuning harness, prototype (task 2.9): sweep provisional [router] values from decision D5 over stored
DEV runs, and report accepted precision, coverage, false-rejection and not-sure rates per setting.

    python scripts/tune_provisional.py --records data/verifier/records \
        --runs data/runs/<sweep_id> data/verifier/runs \
        --sweep router.on_abstain_missing '"not_sure"' '"reject"'

Re-check mode (v2, task 2.9; docs/verifier/TUNING_2_9_PLAN.md): re-runs the main arm's checks per setting
on stored attempt-1 runs, reading the store only, and can also sweep the allow-listed check keys:

    python scripts/tune_provisional.py --recheck --cases <case list> \
        --runs data/runs/<sweep_id> --records <stored verdict records of the same runs> \
        --sweep check2.persistence_unit unset '"distinct_samples"'

--cases is the fixed case list (one ID per line); it is guarded before anything else is opened.
--records is optional in this mode: it is the regression guard's reference.

--runs takes a sweep folder (attempt 1 under first-pass sharing), a sweep model folder, the verifier
runs/ folder, or run files, in any mix. Results are per model_key on repeat 1; --all-repeats gives
them per model_key and repeat.

Dev cases only. Case IDs are taken from paths (records/<case_id>/, run file and folder names) and
guarded before any record is opened: Sonika's load_reserved_case_ids() refuses reserved cases, and
load_pilot_case_ids() (D6) refuses G1a pilot cases unless configs/eval.toml [pilot] g1a_result and
g1a_result_sha256 (both set at Gate 1) name the recorded G1a result and its hash. All fail closed. Never writes configs/verifier.toml: every setting is a temporary copy. Writes a JSON report to data/verifier/tuning/ (git-ignored) and prints a table.
Exit codes: 0 done; 2 refused or could not run. See docs/verifier/TUNING.md.
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

from opspilot.verifier.record import CONFIG_PATH, PROJECT_ROOT
from opspilot.verifier.tuning import (
    TuningError,
    collect_record_files,
    default_pilot_loader,
    default_reserved_loader,
    g1a_result_unlock,
    guard_cases,
    load_agent_runs,
    load_case_list,
    load_verdict_records,
    parse_sweep,
    recheck,
    tune,
    tuned_case_ids,
)


def _fmt(x) -> str:
    return "n/a" if x is None else f"{x:.3f}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--recheck", action="store_true",
                    help="re-check mode: re-run the [checks].opspilot checks per setting (allows the check keys)")
    ap.add_argument("--cases", help="re-check mode: the fixed case list (one case ID per line)")
    ap.add_argument("--records", nargs="+",
                    help="verdict records: the records folder (<case_id>/<record>.json) or record files in it "
                         "(router mode: required; re-check mode: optional regression-guard reference)")
    ap.add_argument("--runs", required=True, nargs="+",
                    help="agent runs: sweep folder(s) data/runs/<sweep_id>, sweep model folders, the verifier runs/ "
                         "folder, or run files (several allowed)")
    ap.add_argument("--all-repeats", action="store_true",
                    help="use every repeat, reported per model_key and repeat (default: repeat 1 only)")
    ap.add_argument("--labels", help="dev labels CSV (default labels/dev_labels.csv)")
    ap.add_argument("--sweep", nargs="+", action="append", required=True, metavar=("KEY", "VALUE"),
                    help="a D5 key and TOML-literal values, e.g. router.on_abstain_missing '\"not_sure\"' '\"reject\"'")
    ap.add_argument("--out", help="report path (default data/verifier/tuning/<utc>.json)")
    args = ap.parse_args(argv)
    if args.recheck and not args.cases:
        ap.error("--recheck needs --cases")
    if not args.recheck and (args.cases or not args.records):
        ap.error("router mode needs --records and takes no --cases (use --recheck)")

    from opspilot.eval.config import EvalConfig
    from opspilot.eval.errors import HarnessError
    from opspilot.eval.io import DEV_LABELS, load_dev_labels
    from opspilot.eval.services import valid_services_by_case

    try:
        d5 = (PROJECT_ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
        tree = tomllib.loads(Path(CONFIG_PATH).read_text(encoding="utf-8"))
        sweeps = []
        for spec in args.sweep:
            if len(spec) < 2:
                raise TuningError(f"--sweep {spec[0]} needs at least one value")
            sweeps.append(parse_sweep(spec[0], spec[1:], d5, tree, recheck=args.recheck))
        if args.recheck:
            case_ids, list_sha = load_case_list(args.cases)
            # Dev, reserved and pilot guards on the case list before any run or record is opened (V4, D6).
            guard_cases(case_ids, default_reserved_loader, default_pilot_loader, g1a_loader=g1a_result_unlock)
            reference = None
            if args.records:
                record_files = collect_record_files(args.records)
                if outside := {case for _, case in record_files} - set(case_ids):
                    raise TuningError(f"--records: {len(outside)} case folder(s) outside the case list; nothing opened")
                reference = load_verdict_records(record_files)
            runs, load_notes = load_agent_runs(args.runs, case_ids)   # only these cases' run files are opened
            labels = {c: lab for c, lab in load_dev_labels(args.labels or DEV_LABELS).items() if c in set(case_ids)}
            valid = valid_services_by_case(case_ids, config=EvalConfig.load())
            report = recheck(runs, labels, valid, sweeps, case_ids=case_ids, case_list_sha256=list_sha,
                             reference_records=reference, repeats=None if args.all_repeats else (1,),
                             reserved_loader=default_reserved_loader, pilot_loader=default_pilot_loader,
                             g1a_loader=g1a_result_unlock)
        else:
            # Case IDs from the folder names; dev, reserved and pilot guards before any record is opened (V4, D6).
            record_files = collect_record_files(args.records)
            guard_cases({case for _, case in record_files}, default_reserved_loader, default_pilot_loader,
                        g1a_loader=g1a_result_unlock)
            records = load_verdict_records(record_files)
            cases = tuned_case_ids(records)          # schema-checks every verdict record
            runs, load_notes = load_agent_runs(args.runs, cases)   # only these cases' run files are opened
            labels = {c: lab for c, lab in load_dev_labels(args.labels or DEV_LABELS).items() if c in set(cases)}
            valid = valid_services_by_case(cases, config=EvalConfig.load())
            report = tune(records, runs, labels, valid, sweeps, repeats=None if args.all_repeats else (1,),
                          reserved_loader=default_reserved_loader, pilot_loader=default_pilot_loader,
                          g1a_loader=g1a_result_unlock)
        report.notes[:0] = load_notes
    except (TuningError, HarnessError, ValueError, OSError) as e:
        print(f"tuning refused or could not run: {e}", file=sys.stderr)
        return 2

    out = Path(args.out) if args.out else (PROJECT_ROOT / "data" / "verifier" / "tuning"
                                           / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report.to_dict(), indent=2, default=str), encoding="utf-8")
    reps = "all repeats" if report.repeats is None else f"repeat {', '.join(map(str, report.repeats))}"
    print(f"{report.records} records, {report.cases} cases, {reps}; report: {out}")
    cur = report.current_config_sha256
    print(f"current verifier_config_sha256: {cur[:12]}…")
    if report.mode == "router":
        print("verifier_config_sha256 seen: " + ", ".join(
            f"{h[:12]}… ({n}{', current' if h == cur else ''})" for h, n in report.config_hashes.items()))
    else:
        m = report.meta
        print(f"mode: recheck; checks {m['checks']}; case list {str(m['case_list_sha256'])[:12]}… "
              f"({m['case_list_cases']} cases); regression guard: {m['regression_guard']}")
    print(f"G1a pilot cases tuned on: {report.pilot['cases']} in {report.pilot['groups']} group(s)")
    group = None
    for r in report.results:
        if r.group != group:
            group = r.group
            h = group.get("verifier_config_sha256")
            rest = " ".join(f"{k}={v}" for k, v in group.items() if k != "verifier_config_sha256")
            head = f"verifier_config_sha256={h[:12]}…{' (current)' if h == cur else ''} " if h else ""
            print(f"\n{head}{rest}")
            print(f"{'setting':52} {'config':>12} {'n':>4} {'cov':>6} {'prec':>6} {'FRR':>6} {'NS':>6} "
                  f"{'sep':>6} {'chg':>4}")
        print(f"{json.dumps(r.setting)[:52]:52} {r.config_sha256[:12]:>12} {r.n:>4} {_fmt(r.coverage):>6} "
              f"{_fmt(r.accepted_precision):>6} {_fmt(r.false_rejection_rate):>6} {_fmt(r.not_sure_rate):>6} "
              f"{_fmt(r.separation):>6} {r.verdict_changes:>4}")
    if report.selection:
        print(f"\nselection rule (candidate only, decides nothing): {json.dumps(report.selection, default=str)}")
    for n in report.notes:
        print(f"note: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
