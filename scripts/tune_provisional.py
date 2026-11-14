"""Tuning harness, prototype (task 2.9): sweep provisional [router] values from decision D5 over stored
DEV runs, and report accepted precision, coverage, false-rejection and not-sure rates per setting.

    python scripts/tune_provisional.py --records data/verifier/records \
        --runs data/runs/<sweep_id> data/verifier/runs \
        --sweep router.on_abstain_missing '"not_sure"' '"reject"'

--runs takes a sweep folder (attempt 1 under first-pass sharing), a sweep model folder, the verifier
runs/ folder, or run files, in any mix. Results are per model_key on repeat 1; --all-repeats gives
them per model_key and repeat.

Dev cases only. Calls Sonika's load_reserved_case_ids() first and refuses any reserved case (it fails
closed until the D4 draw exists). Never writes configs/verifier.toml: every setting is a temporary
copy. Writes a JSON report to data/verifier/tuning/ (git-ignored) and prints a table.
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
    default_reserved_loader,
    guard_cases,
    load_agent_runs,
    parse_sweep,
    tune,
    tuned_case_ids,
)


def _fmt(x) -> str:
    return "n/a" if x is None else f"{x:.3f}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--records", required=True, help="verdict records (directory or files)")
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

    from opspilot.eval.config import EvalConfig
    from opspilot.eval.errors import HarnessError
    from opspilot.eval.io import DEV_LABELS, load_dev_labels, load_records
    from opspilot.eval.services import valid_services_by_case

    try:
        d5 = (PROJECT_ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
        tree = tomllib.loads(Path(CONFIG_PATH).read_text(encoding="utf-8"))
        sweeps = []
        for spec in args.sweep:
            if len(spec) < 2:
                raise TuningError(f"--sweep {spec[0]} needs at least one value")
            sweeps.append(parse_sweep(spec[0], spec[1:], d5, tree))
        records = load_records(args.records)
        cases = tuned_case_ids(records)          # schema-checks every verdict record first
        # Dev and reserved guards first, before any label, run or store data is read (V4).
        guard_cases(cases, default_reserved_loader)
        runs, load_notes = load_agent_runs(args.runs, cases)   # only these cases' run files are opened
        labels = {c: lab for c, lab in load_dev_labels(args.labels or DEV_LABELS).items() if c in set(cases)}
        valid = valid_services_by_case(cases, config=EvalConfig.load())
        report = tune(records, runs, labels, valid, sweeps, repeats=None if args.all_repeats else (1,),
                      reserved_loader=default_reserved_loader)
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
    print("verifier_config_sha256 seen: " + ", ".join(f"{h[:12]}… ({n})" for h, n in report.config_hashes.items()))
    group = None
    for r in report.results:
        if r.group != group:
            group = r.group
            print(f"\n{' '.join(f'{k}={v}' for k, v in group.items())}")
            print(f"{'setting':60} {'n':>4} {'cov':>6} {'prec':>6} {'FRR':>6} {'NS':>6} {'chg':>4}")
        print(f"{json.dumps(r.setting)[:60]:60} {r.n:>4} {_fmt(r.coverage):>6} {_fmt(r.accepted_precision):>6} "
              f"{_fmt(r.false_rejection_rate):>6} {_fmt(r.not_sure_rate):>6} {r.verdict_changes:>4}")
    for n in report.notes:
        print(f"note: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
