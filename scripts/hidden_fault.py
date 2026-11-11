"""Hidden-fault test, prototype (task 4.2): remove fault types from a TEMPORARY copy of the signature
library and check that check 5 abstains and the router gives not_sure. One dev case per run.

    python scripts/hidden_fault.py --case re2-tt-004 --remove disk \
        --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json

The real configs/fault_signatures.toml and configs/verifier.toml are never written (their SHA-256 is
checked before and after). Prints a JSON report. Exit codes: 0 the expectation holds (abstain +
not_sure when the diagnosis's fault type was removed, otherwise an unchanged result); 1 it doesn't;
2 the test could not run (bad input, a run without a diagnosis). See docs/verifier/HIDDEN_FAULT.md.
"""
from __future__ import annotations

import argparse
import json
import sys

from opspilot.verifier.hidden_fault import HiddenFaultError, run_hidden_fault


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--case", required=True, help="one dev case_id")
    ap.add_argument("--diagnosis", required=True, help="a diagnosis JSON (or an agent run record)")
    ap.add_argument("--remove", required=True, help="fault type(s) to remove, comma-separated (e.g. disk,cpu)")
    args = ap.parse_args(argv)
    with open(args.diagnosis, encoding="utf-8") as fh:
        doc = json.load(fh)
    diag = doc.get("diagnosis") if doc.get("record_type") == "agent_run" else doc
    if not isinstance(diag, dict):
        print(f"run {doc.get('run_id')!r} has status {doc.get('status')!r} and no diagnosis; nothing to test",
              file=sys.stderr)
        return 2
    remove = [t.strip() for t in args.remove.split(",") if t.strip()]
    try:
        report = run_hidden_fault(args.case, diag, remove)
    except HiddenFaultError as e:
        print(f"hidden-fault test could not run: {e}", file=sys.stderr)
        return 2
    print(json.dumps(report.to_dict(), indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
