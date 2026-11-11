"""Replay the verdict records of one audit log (task 2.4). No model calls; one case per run.

    python scripts/replay.py --audit data/verifier/audit/re2-tt-004/<loop_id>.jsonl

Rebuilds every verdict record in the log with the archived verifier config (by hash) and the
recorded check results, re-resolves their evidence in the store (skipped, and said so, when the
case isn't ingested), and compares each with its original, ignoring produced_at. Replays are
written to a separate directory (default data/verifier/replays/<replay_id>/) with
a report beside it (<replay folder>.report.json). Exit codes:
  0  the log is complete and everything matches
  1  a mismatch (record, saved run record, unresolved evidence, or store schema version)
  2  the replay could not run (broken log, missing/edited archived config, replay dir not
     separate, duplicate key)
  3  the log is incomplete (the loop crashed), but everything present matches
See docs/verifier/AUDIT_REPLAY.md.
"""
from __future__ import annotations

import argparse
import json
import sys

from opspilot.audit.replay import replay_audit


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--audit", required=True, help="one audit log (.jsonl): one retry loop on one case")
    ap.add_argument("--out", help="replay directory (default <root>/replays/<replay_id>)")
    ap.add_argument("--originals", help="original records directory (default <root>/records)")
    ap.add_argument("--root", help="verifier data root (default $OPSPILOT_VERIFIER_DIR or data/verifier)")
    ap.add_argument("--store", help="evidence store (default $OPSPILOT_STORE_DIR or data/store)")
    args = ap.parse_args(argv)
    try:
        report = replay_audit(args.audit, args.out, root=args.root, originals_dir=args.originals,
                              store=args.store)
    except (ValueError, FileNotFoundError) as e:
        print(f"replay failed: {e}", file=sys.stderr)
        return 2
    summary = {"matches": report.matches, "complete": report.complete,
               "incomplete_reason": report.incomplete_reason, "exit_code": report.exit_code,
               "case_id": report.case_id, "mode": report.mode,
               "out_dir": report.out_dir, "report": report.report_path, "evidence": report.evidence["status"],
               "store_version": report.store_version["status"],
               "attempts": [{"attempt": a.attempt, "diffs": a.diffs} for a in report.attempts]}
    print(json.dumps(summary, indent=2))
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
