#!/usr/bin/env python
"""Write the M2 freeze record (owner: Sonika). Run ONCE, at M2, after every config is final.

Writes docs/eval/m2_freeze.json with the hashes of the seven frozen configs (agent, judge, verifier main,
verifier full system, verifier pilot, eval, ingest), the hash of the git-tracked src/ tree, the agent, judge, verifier, ranker,
interface, store-schema and harness versions (see opspilot.eval.sealed), the harness commit and a timestamp. Refuses if
the record already exists, a config is missing, or src/ holds an untracked file or a git-ignored importable (.py) file. Commit the file: the sealed loader only accepts a committed,
unmodified record. Reads no sealed data.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opspilot.eval.sealed import PROJECT_ROOT, write_freeze_record  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=PROJECT_ROOT, type=Path)
    a = ap.parse_args(argv)
    print(f"wrote {write_freeze_record(a.root)}; commit it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
