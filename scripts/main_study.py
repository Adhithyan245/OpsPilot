"""Main-study driver (harness audit row 14). Thin wrapper: see src/opspilot/eval/main_study.py.

    python scripts/main_study.py --sweep data/runs/<sweep_id> --out <folder> [--sweep-verdicts DIR] [--ranker-dir DIR] \\
        [--n-resamples B] [--final-test [--sealed-reread-reason WHY]]

Dev data by default. `--final-test` is the held-out analysis: the labels come only through
`opspilot.eval.sealed.load_sealed_test_labels` (M2 freeze check, run-once ledger, hash check); a second read needs
`--sealed-reread-reason`.
"""
import sys

from opspilot.eval.main_study import main

if __name__ == "__main__":
    sys.exit(main())
