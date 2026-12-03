"""Main-study driver (harness audit row 14). Thin wrapper: see src/opspilot/eval/main_study.py.

    python scripts/main_study.py --sweep data/runs/<sweep_id> --out <folder> [--sweep-verdicts DIR] [--ranker-dir DIR] \\
        [--n-resamples B] [--baro-onset DIR] [--hidden-fault DIR] [--poison-runs ROOT [--poison-decoys ROOT]] \\
        [--final-test [--sealed-reread-reason WHY]]

Dev data by default. `--final-test` is the held-out analysis: the labels come only through
`opspilot.eval.sealed.load_sealed_test_labels` (M2 freeze check, run-once ledger, hash check); a second read needs
`--sealed-reread-reason`. `--baro-onset` (task 3.3), `--hidden-fault` (4.2), `--poison-runs` (4.1) and the path-sanity
folder `--path-sanity` (3.4) add one report section each (src/opspilot/eval/stage34.py, docs/eval/stage34_readers.md);
without them the sections read "not run". With `--final-test` the 4.1 decoys come only through
`opspilot.eval.sealed.load_sealed_poison_decoys` (`--poison-decoys` is dev only).
"""
import sys

from opspilot.eval.main_study import main

if __name__ == "__main__":
    sys.exit(main())
