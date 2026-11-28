"""Main-study driver (harness audit row 14). Thin wrapper: see src/opspilot/eval/main_study.py.

    python scripts/main_study.py --sweep data/runs/<sweep_id> --out <folder> [--sweep-verdicts DIR] [--ranker-dir DIR] \\
        [--n-resamples B]

Dev data only (`final_test` is False); the sealed loader, per-arm config hashes, retry analysis and success
evaluator are hooks that raise "not implemented yet".
"""
import sys

from opspilot.eval.main_study import main

if __name__ == "__main__":
    sys.exit(main())
