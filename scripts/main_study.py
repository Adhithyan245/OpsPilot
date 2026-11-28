"""Main-study driver (harness audit row 14). Thin wrapper: see src/opspilot/eval/main_study.py.

    python scripts/main_study.py --sweep data/runs/<sweep_id> --out <folder> [--sweep-verdicts DIR] [--ranker-dir DIR] \\
        [--n-resamples B] [--baro-onset DIR] [--hidden-fault DIR] [--poison-runs ROOT --poison-decoys ROOT]

Dev data only (`final_test` is False) on this branch. `--baro-onset` (task 3.3), `--hidden-fault` (4.2) and
`--poison-runs/--poison-decoys` (4.1) add one report section each (src/opspilot/eval/stage34.py,
docs/eval/stage34_readers.md); without them the sections read "not run".
"""
import sys

from opspilot.eval.main_study import main

if __name__ == "__main__":
    sys.exit(main())
