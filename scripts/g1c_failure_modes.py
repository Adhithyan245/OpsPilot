#!/usr/bin/env python
"""G1c, stage 2 (task 1.8): count the coded failure modes, order the checks, write the JSON summary.
Codebook and plan: docs/eval/failure_modes.md. Owner: Sonika.

    python scripts/g1c_failure_modes.py [--coded failure_modes/coding_v1.csv] [--split splits/dev_sweep60.csv]
                                        [--out failure_modes/g1c_summary_v1.json] [--overwrite]

Refuses a CSV that fails validation, has uncoded rows, names a reserved (D6) case or a case outside the sweep split.
Stops while [bootstrap] in configs/eval.toml is unset. Prints counts and orders only, never case or run IDs.
Does not touch splits/test*, data/sealed/ or the Gate 1 report.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opspilot.eval import failure_modes as fm                                  # noqa: E402
from opspilot.eval import failure_modes_g1c as g1c                             # noqa: E402
from opspilot.eval.config import EvalConfig                                    # noqa: E402
from opspilot.eval.errors import HarnessError                                  # noqa: E402
from opspilot.eval.io import load_split                                        # noqa: E402
from opspilot.eval.reserved import load_reserved_case_ids                      # noqa: E402

DEFAULT_CODED = ROOT / "failure_modes" / "coding_v1.csv"
DEFAULT_SPLIT = ROOT / "splits" / "dev_sweep60.csv"
DEFAULT_OUT = ROOT / "failure_modes" / "g1c_summary_v1.json"


def show(order: list[dict]) -> str:
    parts = []
    for o in order:
        names = " = ".join(o["checks"]) + ("  " + g1c.TBD if o["tied"] else "")
        parts.append(f"{o['rank']}. {names} ({o['count']})")
    return "; ".join(parts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--coded", default=str(DEFAULT_CODED))
    ap.add_argument("--split", default=str(DEFAULT_SPLIT))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    cfg = EvalConfig.load()
    reserved = frozenset()
    try:
        reserved = load_reserved_case_ids(cfg)
        summary = g1c.g1c_summary(args.coded, cfg, reserved, frozenset(load_split(args.split)))
        out = g1c.write_summary(summary, args.out, overwrite=args.overwrite)
    except HarnessError as e:
        print(f"error: {fm.redact(str(e), reserved)}", file=sys.stderr)
        return 2
    i, h = summary["input"], summary["headline"]
    print(f"{i['n_codable']} codable runs ({i['n_uncodable']} uncodable, {i['n_strict_only']} strict-only, "
          f"{i['n_ambiguous']} ambiguous) in {i['n_groups']} groups, {i['n_cases']} cases; models {i['models']}")
    print("order, all checks:  " + show(h["order_full"]))
    print("order, 4 / 5 / 7:   " + show(h["order_actionable"]))
    tb = h["tie_break"]
    print("tie-break: " + ("applied" if tb["applied"] else f"not applied ({tb['reason_not_applied']})"))
    u = summary["uncatchable"]
    print(f"without {u['n_excluded']} run(s) no check can catch ({u['n_excluded_by_rule']}); the main count decides:")
    if u["n_kept"]:
        print("  order, all checks:  " + show(u["order_full"]))
        print("  order, 4 / 5 / 7:   " + show(u["order_actionable"]))
    print(f"residual (M7, M8): {h['residual_share']:.3f} of coded runs")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
