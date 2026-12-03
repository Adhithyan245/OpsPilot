#!/usr/bin/env python
"""Failure-mode coding sheets (task 1.8, rule G1c; codebook: docs/eval/failure_modes.md). Owner: Sonika.

Seven steps. Every command prints counts only, never case IDs, and error messages have reserved case IDs removed.
Dev data only: splits/test* and data/sealed/ are refused by the harness guards, and the D6 reserved cases are
skipped before their records are read.

  list          how many first-pass runs are eligible (wrong, submitted, not reserved), by model and wrongness
                level, how many would be coded, census or sample; writes nothing.
  sheet         writes the coding sheet (what the coder sees) and, apart from it, the auto file (check statuses,
                unseen citations, confidence, ...). Neither is overwritten if it exists.
  auto          regenerates only the auto file (e.g. once --verdicts exist) for the same sampled rows as the coding
                sheet, which it reads for run keys only and never writes. The draw is seeded; if it does not give
                exactly the sheet's rows it refuses and writes nothing. Replacing an existing auto file needs --overwrite.
  calibrate     marks rows (by run ID) as calibration rows, coded jointly by both coders: calibration = 1 in the sheet.
  second-sheet  the second coder's sheet: a seeded subset of the coded rows, with no mode and no auto column;
                calibration rows are left out of the draw (their number is printed).
  replace       replaces a second-coder row that is no longer blind: --run-id ID --reason TEXT marks that row
                unblinded_excluded (left out of the agreement check) and appends the next run from the same seeded
                second-coder order (calibration rows and runs already drawn skipped), so the counted set keeps its size.
                Refuses if the run is not in the second sheet or was already replaced.
  reveal        merges the auto columns into coding_v1.csv for the rows whose manual coding is saved only.

    python scripts/failure_mode_sheet.py list  --sweep data/runs/<sweep_id> [--verdicts DIR]
    python scripts/failure_mode_sheet.py sheet --sweep data/runs/<sweep_id> [--verdicts DIR]
    python scripts/failure_mode_sheet.py auto  --sweep data/runs/<sweep_id> --verdicts DIR [--overwrite]
    python scripts/failure_mode_sheet.py calibrate --run-id ID [ID ...]
    python scripts/failure_mode_sheet.py second-sheet
    python scripts/failure_mode_sheet.py replace --run-id ID --reason TEXT
    python scripts/failure_mode_sheet.py reveal [--second failure_modes/second_sheet_v1.csv] [--overwrite]

The coder works in the sheet only. The auto file is a separate file under data/ (git-ignored); keeping it closed
while coding is a working rule, not a technical lock.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opspilot.eval import adapters as ad                                   # noqa: E402
from opspilot.eval import failure_modes as fm                              # noqa: E402
from opspilot.eval.config import EvalConfig                                # noqa: E402
from opspilot.eval.errors import HarnessError                              # noqa: E402
from opspilot.eval.io import assert_labels_cover, load_dev_labels, load_split   # noqa: E402
from opspilot.eval.reserved import load_reserved_case_ids                  # noqa: E402
from opspilot.eval.services import valid_services_by_case                  # noqa: E402

DEFAULT_SPLIT = ROOT / "splits" / "dev_sweep60.csv"
DEFAULT_SHEET = ROOT / "failure_modes" / "coding_sheet_v1.csv"
DEFAULT_SECOND = ROOT / "failure_modes" / "second_sheet_v1.csv"
DEFAULT_FINAL = ROOT / "failure_modes" / "coding_v1.csv"
DEFAULT_AUTO = ROOT / "data" / "failure_modes" / "auto_v1.csv"


def gather(args, cfg: EvalConfig):
    reserved = load_reserved_case_ids(cfg)
    split = frozenset(load_split(args.split))
    labels = load_dev_labels()
    assert_labels_cover(split, labels)
    agent = fm.load_non_reserved(args.sweep, reserved, split, want="agent_run")
    runs = ad.parse_agent_runs(agent.records)
    answers = ad.parse_agent_answers(agent.records)
    submitted_cases = sorted({r.case_id for r in runs if r.status == "submitted"})
    valid = valid_services_by_case(submitted_cases, config=cfg) if submitted_cases else {}
    elig = fm.eligible_runs(runs, answers, labels, valid)
    return reserved, agent, elig, {r.data["run_id"]: r.data for r in agent.records}


def report(reserved, agent, elig: fm.Eligibility, chosen, mode: str) -> None:
    print(f"reserved cases (D6): {len(reserved)}; run files skipped unopened: {agent.skipped_reserved_files}; "
          f"records dropped after reading: {agent.skipped_reserved_records}")
    print(f"first-pass runs (attempt 1, repeat 1): {elig.n_first_pass}; correct (service and fault type): "
          f"{elig.n_correct}; not submitted (not coded): {sum(elig.not_submitted.values())} "
          f"{dict(sorted(elig.not_submitted.items()))}")
    print(f"eligible wrong runs: {len(elig.eligible)}  "
          f"by level {dict(sorted(Counter(r.wrongness_level for r in elig.eligible).items()))}  "
          f"by model {dict(sorted(Counter(r.model_key for r in elig.eligible).items()))}")
    print(f"non-service answers among them: {sum(r.non_service for r in elig.eligible)}")
    print(f"to code: {len(chosen)} ({mode})  by model {dict(sorted(Counter(r.model_key for r in chosen).items()))}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "sheet", "auto"):
        p = sub.add_parser(name)
        p.add_argument("--sweep", required=True, help="sweep output directory (agent run records)")
        p.add_argument("--verdicts", help="directory of verdict records (optional; auto columns only)")
        p.add_argument("--split", default=str(DEFAULT_SPLIT))
        if name in ("sheet", "auto"):
            p.add_argument("--sheet", default=str(DEFAULT_SHEET))
            p.add_argument("--auto", default=str(DEFAULT_AUTO))
        if name == "auto":
            p.add_argument("--overwrite", action="store_true", help="replace an existing auto file")
    p = sub.add_parser("calibrate")
    p.add_argument("--sheet", default=str(DEFAULT_SHEET))
    p.add_argument("--run-id", nargs="+", required=True, help="run IDs of the jointly coded calibration rows")
    p.add_argument("--second", default=None, help="the second coder's sheet (default: second_sheet_v1.csv next to "
                   "--sheet); calibrate refuses once it exists")
    p = sub.add_parser("second-sheet")
    p.add_argument("--sheet", default=str(DEFAULT_SHEET))
    p.add_argument("--out", default=str(DEFAULT_SECOND))
    p = sub.add_parser("replace")
    p.add_argument("--sheet", default=str(DEFAULT_SHEET))
    p.add_argument("--second", default=str(DEFAULT_SECOND))
    p.add_argument("--run-id", required=True, help="run ID of the second-coder row that is no longer blind")
    p.add_argument("--reason", required=True, help="why it is excluded (reported by stage 2; no run IDs in it)")
    p = sub.add_parser("reveal")
    p.add_argument("--sheet", default=str(DEFAULT_SHEET))
    p.add_argument("--auto", default=str(DEFAULT_AUTO))
    p.add_argument("--second")
    p.add_argument("--out", default=str(DEFAULT_FINAL))
    p.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)

    cfg = EvalConfig.load()
    reserved = frozenset()
    try:
        reserved = load_reserved_case_ids(cfg)
        if args.cmd in ("list", "sheet", "auto"):
            reserved, agent, elig, run_recs = gather(args, cfg)
            chosen, mode = fm.select_runs(elig.eligible, cfg)
            report(reserved, agent, elig, chosen, mode)
            if args.cmd in ("sheet", "auto"):
                verdicts = {}
                if args.verdicts:
                    v = fm.load_non_reserved(args.verdicts, reserved, frozenset(load_split(args.split)),
                                             want="verdict")
                    verdicts = fm.verdict_for_run(v.records)
                with_v = sum(1 for r in chosen if r.run_id in verdicts)
                if args.cmd == "sheet":
                    n = fm.write_sheets(chosen, run_recs, verdicts, args.sheet, args.auto)
                    print(f"wrote {n} rows to the coding sheet and the auto file ({with_v} with a verdict record)")
                else:
                    n = fm.write_auto_only(chosen, run_recs, verdicts, args.sheet, args.auto,
                                           overwrite=args.overwrite)
                    print(f"wrote {n} rows to the auto file ({with_v} with a verdict record); "
                          "same rows as the coding sheet, which was not touched")
        elif args.cmd == "calibrate":
            n = fm.mark_calibration(args.sheet, args.run_id, args.second)
            print(f"{n} calibration row(s) now marked in the sheet")
        elif args.cmd == "second-sheet":
            n_cal = fm.count_calibration(args.sheet)
            print(f"wrote {fm.write_second_sheet(args.sheet, args.out, cfg)} rows to the second coder's sheet "
                  f"({n_cal} calibration row(s) in the sheet, left out of the draw)")
        elif args.cmd == "replace":
            st = fm.replace_second_coder_row(args.sheet, args.second, args.run_id, args.reason, cfg)
            print(f"1 row excluded from the agreement check; 1 replacement appended from the seeded order. "
                  f"Second sheet: {st['rows']} rows, {st['counted']} counted, {st['excluded']} excluded in all")
        else:
            stats = fm.reveal(args.sheet, args.auto, args.out, args.second, overwrite=args.overwrite)
            print(f"{stats['rows']} rows; auto columns revealed for {stats['saved']}, "
                  f"{stats['pending']} still pending manual coding")
    except HarnessError as e:
        print(f"error: {fm.redact(str(e), reserved)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
