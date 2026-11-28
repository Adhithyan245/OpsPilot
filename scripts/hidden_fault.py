"""Hidden-fault test (task 4.2): remove fault types from a TEMPORARY copy of the signature library and
route the FULL main-arm record ([checks].opspilot: checks 1, 2, 3, 5). Since #37 (no_signature =
"not_applicable"), check 5 must be not applicable for a removed fault type and the arm verdict must equal
the other arm checks' verdict (they decide; it can be accept). One dev case per run.

    python scripts/hidden_fault.py --case re2-tt-004 --remove disk \
        --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json

The real configs/fault_signatures.toml and configs/verifier.toml are never written (their SHA-256 is
checked before and after). Prints a JSON report. Exit codes: 0 the expectation holds (when the diagnosis's
fault type was removed: check 5 not applicable and the arm verdict = checks 1-3's verdict, or, with
no_signature = "abstain", check 5 abstains with missing evidence and the arm gives not_sure / reject;
otherwise check 5 and the arm verdict are unchanged); 1 it doesn't;
2 the test could not run (bad input; a record for another case; a run that isn't submitted).
For an agent run record it prints the run's store_schema_version (stderr and the report's input block). See docs/verifier/HIDDEN_FAULT.md.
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
    is_run = doc.get("record_type") == "agent_run"
    # Adhi's PR #25 review, point 4: the record must be for --case and a submitted run.
    if doc.get("case_id") != args.case:
        print(f"{'run' if is_run else 'diagnosis'} is for case {doc.get('case_id')!r}, not --case {args.case!r}; "
              "refusing", file=sys.stderr)
        return 2
    store_version = doc.get("store_schema_version") if is_run else None
    if is_run:
        print(f"run {doc.get('run_id')!r}: status {doc.get('status')!r}, store_schema_version "
              f"{store_version!r}", file=sys.stderr)
        if doc.get("status") != "submitted":
            print(f"run {doc.get('run_id')!r} has status {doc.get('status')!r}, not 'submitted' "
                  "(no diagnosis to test); refusing", file=sys.stderr)
            return 2
    diag = doc.get("diagnosis") if is_run else doc
    if not isinstance(diag, dict):
        print(f"run {doc.get('run_id')!r} has no diagnosis; nothing to test", file=sys.stderr)
        return 2
    remove = [t.strip() for t in args.remove.split(",") if t.strip()]
    try:
        report = run_hidden_fault(args.case, diag, remove, run_record=doc if is_run else None)
    except HiddenFaultError as e:
        print(f"hidden-fault test could not run: {e}", file=sys.stderr)
        return 2
    out = report.to_dict()
    out["input"] = {"record_type": "agent_run" if is_run else "diagnosis", "run_id": doc.get("run_id"),
                    "store_schema_version": store_version}
    print(json.dumps(out, indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
