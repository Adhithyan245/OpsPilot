#!/usr/bin/env python
"""Draw the D4 reserved re-measurement groups (docs/eval/sync_agenda.md, "Proposal for D4").

Groups are whole dev groups: (dataset, system, root_cause_service, fault_type) from labels/dev_labels.csv.
The reserved set is

  1. every group with **no** case in the sweep list (splits/dev_sweep60.csv), and
  2. `--n-draw` (default 4) more whole groups, drawn by a fixed seed from the groups that have at least one
     case in the sweep and are **RE3** (so RE3 is covered), leaving out any group that contains an excluded
     case (default: re2-tt-004, already inspected).

The draw ranks the pool groups by SHA-256 of the JSON encoding of [seed, dataset, system, service, fault]
(smallest first) and takes the first n. SHA-256 and JSON are fixed by their specifications, so the draw does not
depend on the Python version or on the order of the files. The seed is `reserved.seed` in configs/eval.toml.

The output is `splits/reserved_remeasure.json`: a JSON array of distinct dev case IDs, sorted, nothing else (no
labels, no group keys), the format `opspilot.eval.reserved.load_reserved_case_ids` reads. The script prints the
file's SHA-256 (to record as `reserved.sha256`) and the group and case counts per dataset and system. It never
prints case IDs. It refuses to overwrite an existing file. `--dry-run` prints only the counts, writes nothing, and
prints no hash (the hash would only come from the IDs).

The same run also draws the pilot list (D4 order: reserved first, then the pilot), `splits/pilot_cases.json`:
whole dev groups chosen from the groups that have at least one case in the sweep and are **not reserved**, ranked
by the same rule with `pilot.seed`, taken in rank order until they hold at least `pilot.min_cases` **sweep** cases.
Only the cases of those groups that are in the sweep list are written (the pilot judges the sweep's first-pass
diagnoses, so every pilot case has one). Pilot and reserved are disjoint by group. `--pilot-only` writes just the
pilot file: it recomputes the reserved set, requires the existing reserved file to be byte-identical to it, and
never writes the reserved file. Same file format, same refusals; the script
prints the file's SHA-256 (to record as `pilot.sha256`) and the counts per dataset and system, never case IDs.

Dev data only: labels and splits are read through the harness guards, and splits/test* and data/sealed/ are
refused. Do not run this for real before D4 is agreed.

    python scripts/draw_reserved_groups.py --dry-run
    python scripts/draw_reserved_groups.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

from opspilot.eval.config import EVAL_CONFIG, EvalConfig
from opspilot.eval.errors import HarnessError
from opspilot.eval.guards import PROJECT_ROOT, SealedPaths, assert_not_sealed
from opspilot.eval.io import DEV_LABELS, DEV_SPLIT, assert_dev_cases, load_dev_labels, load_split

DEFAULT_SWEEP = PROJECT_ROOT / "splits" / "dev_sweep60.csv"
DEFAULT_OUT = PROJECT_ROOT / "splits" / "reserved_remeasure.json"
DEFAULT_PILOT_OUT = PROJECT_ROOT / "splits" / "pilot_cases.json"
DEFAULT_EXCLUDE = ("re2-tt-004",)        # inspected already (sync_agenda.md, proposal for D4)
DEFAULT_N_DRAW = 4                       # "about 4 more whole groups" (the proposal)


class DrawError(HarnessError):
    """The draw cannot be made as asked."""


def _rank(seed: int, key: tuple) -> int:
    return int.from_bytes(hashlib.sha256(json.dumps([seed, *key], ensure_ascii=True).encode("ascii")).digest(), "big")


def draw(labels, dev_cases, sweep_cases, *, seed: int, n_draw: int, exclude_cases=()):
    """Return (outside_groups, drawn_groups): each a list of (group key, sorted case IDs). `labels` is
    {case_id: Label}; only dev cases that have a label are grouped."""
    in_dev = set(dev_cases)
    sweep = set(sweep_cases)
    unknown = sorted(sweep - in_dev)
    if unknown:
        raise DrawError(f"{len(unknown)} sweep case(s) are not dev cases (IDs are not printed).")
    groups: dict[tuple, list[str]] = defaultdict(list)
    for c in sorted(in_dev):
        if c not in labels:
            raise DrawError("a dev case has no label row (the ID is not printed).")
        lab = labels[c]
        groups[(lab.dataset, lab.system, lab.root_cause_service, lab.fault_type)].append(c)
    for e in exclude_cases:
        if e not in in_dev:
            raise DrawError(f"excluded case {e!r} is not a dev case.")
    excluded = {k for k, cs in groups.items() if set(cs) & set(exclude_cases)}

    outside = sorted(k for k, cs in groups.items() if not (set(cs) & sweep) and k not in excluded)
    pool = [k for k, cs in groups.items() if k[0] == "RE3" and (set(cs) & sweep) and k not in excluded]
    if len(pool) < n_draw:
        raise DrawError(f"only {len(pool)} RE3 group(s) in the sweep are available for the draw; {n_draw} asked.")
    drawn = sorted(sorted(pool, key=lambda k: (_rank(seed, k), k))[:n_draw])
    return [(k, sorted(groups[k])) for k in outside], [(k, sorted(groups[k])) for k in drawn]


def draw_pilot(labels, dev_cases, sweep_cases, reserved_cases, *, seed: int, min_cases: int):
    """Return the pilot as a list of (group key, sorted case IDs): whole dev groups with a case in the sweep and no
    case in `reserved_cases`, in rank order, until at least `min_cases` sweep cases are held. Each group lists only
    its cases that are in the sweep."""
    in_dev, sweep, reserved = set(dev_cases), set(sweep_cases), set(reserved_cases)
    groups: dict[tuple, list[str]] = defaultdict(list)
    for c in sorted(in_dev):
        if c not in labels:
            raise DrawError("a dev case has no label row (the ID is not printed).")
        lab = labels[c]
        groups[(lab.dataset, lab.system, lab.root_cause_service, lab.fault_type)].append(c)
    pool = [k for k, cs in groups.items() if (set(cs) & sweep) and not (set(cs) & reserved)]
    chosen, n = [], 0
    for k in sorted(pool, key=lambda k: (_rank(seed, k), k)):
        if n >= min_cases:
            break
        members = sorted(set(groups[k]) & sweep)
        chosen.append((k, members))
        n += len(members)
    if n < min_cases:
        raise DrawError(f"the non-reserved sweep groups hold only {n} sweep case(s); the pilot needs at least {min_cases}.")
    return sorted(chosen)


def counts(parts: dict[str, list]) -> list[str]:
    """Group and case counts per dataset and system, for each part (outside the sweep, drawn, total)."""
    keys = sorted({(k[0], k[1]) for part in parts.values() for k, _ in part})
    rows = [f"{'dataset':8} {'system':7} " + " ".join(f"{name + ' groups':>20} {name + ' cases':>16}" for name in parts)]
    totals = {name: [0, 0] for name in parts}
    for ds, sysm in keys:
        cells = []
        for name, part in parts.items():
            g = [cs for k, cs in part if (k[0], k[1]) == (ds, sysm)]
            cells.append(f"{len(g):>20} {sum(len(x) for x in g):>16}")
            totals[name][0] += len(g)
            totals[name][1] += sum(len(x) for x in g)
        rows.append(f"{ds:8} {sysm:7} " + " ".join(cells))
    rows.append(f"{'total':16} " + " ".join(f"{totals[n][0]:>20} {totals[n][1]:>16}" for n in parts))
    return rows


def main(argv: list[str] | None = None, sealed: SealedPaths | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--labels", default=str(DEV_LABELS))
    ap.add_argument("--dev-cases", default=str(DEV_SPLIT))
    ap.add_argument("--sweep-cases", default=str(DEFAULT_SWEEP))
    ap.add_argument("--config", default=str(EVAL_CONFIG), help="where reserved.seed is read from")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--pilot-out", default=str(DEFAULT_PILOT_OUT))
    ap.add_argument("--n-draw", type=int, default=DEFAULT_N_DRAW)
    ap.add_argument("--exclude-case", action="append", default=None,
                    help=f"a case whose whole group is left out (default: {', '.join(DEFAULT_EXCLUDE)})")
    ap.add_argument("--pilot-only", action="store_true",
                    help="write only the pilot file; the reserved file must exist and equal the recomputed set")
    ap.add_argument("--dry-run", action="store_true", help="print only the counts: no file, no IDs, no hash")
    a = ap.parse_args(argv)
    try:
        out = assert_not_sealed(Path(a.out), sealed=sealed)
        pilot_out = assert_not_sealed(Path(a.pilot_out), sealed=sealed)
        cfg = EvalConfig.load(a.config)
        seed, pilot_seed, pilot_min = cfg.reserved_seed(), cfg.pilot_seed(), cfg.pilot_min_cases()
        labels = load_dev_labels(a.labels, sealed=sealed)
        dev_cases = load_split(a.dev_cases, sealed=sealed)
        sweep_cases = load_split(a.sweep_cases, sealed=sealed)
        outside, drawn = draw(labels, dev_cases, sweep_cases, seed=seed, n_draw=a.n_draw,
                              exclude_cases=tuple(a.exclude_case if a.exclude_case is not None else DEFAULT_EXCLUDE))
        ids = sorted({c for _, cs in outside + drawn for c in cs})
        assert_dev_cases(ids)
        if len(ids) != sum(len(cs) for _, cs in outside + drawn):
            raise DrawError("a case is in two groups; the draw is inconsistent.")
        data = (json.dumps(ids, indent=2) + "\n").encode("utf-8")
        pilot = draw_pilot(labels, dev_cases, sweep_cases, ids, seed=pilot_seed, min_cases=pilot_min)
        pilot_ids = sorted({c for _, cs in pilot for c in cs})
        assert_dev_cases(pilot_ids)
        if set(pilot_ids) & set(ids) or not set(pilot_ids) <= set(sweep_cases) or len(pilot_ids) != sum(len(cs) for _, cs in pilot):
            raise DrawError("the pilot overlaps the reserved set or repeats a case; the draw is inconsistent.")
        pilot_data = (json.dumps(pilot_ids, indent=2) + "\n").encode("utf-8")
        print(f"seed {seed} (reserved.seed); {len(outside)} group(s) outside the sweep, {len(drawn)} drawn from the RE3 "
              f"groups in the sweep; {len(ids)} cases in all")
        for line in counts({"outside the sweep": outside, "drawn": drawn, "reserved": outside + drawn}):
            print(line)
        print(f"pilot: seed {pilot_seed} (pilot.seed); {len(pilot)} group(s) (sweep cases only), {len(pilot_ids)} cases "
              f"(at least {pilot_min}, pilot.min_cases); disjoint from the reserved set by group")
        for line in counts({"pilot": pilot}):
            print(line)
        if a.dry_run:
            print("dry run: nothing written" + ("; note: an output file exists, a real run would refuse"
                                              if out.exists() or pilot_out.exists() else ""))
            return 0
        if a.pilot_only:
            if not out.is_file() or out.read_bytes() != data:
                raise DrawError(f"{out} is missing or differs from the recomputed reserved set; not writing the pilot.")
            todo = ((pilot_out, pilot_data, "pilot"),)
        else:
            todo = ((out, data, "reserved"), (pilot_out, pilot_data, "pilot"))
        for f, _, _ in todo:
            if f.exists():
                raise DrawError(f"{f} already exists; refusing to overwrite it (delete it by hand if D4 is being redone).")
        for f, d, key in todo:
            with open(f, "xb") as fh:                                # exclusive create: never overwrites
                fh.write(d)
            n = len(ids) if key == "reserved" else len(pilot_ids)
            print(f"wrote {f} ({n} case IDs)")
            print(f"{key} sha256 {hashlib.sha256(d).hexdigest()}   (record it as {key}.sha256 in configs/eval.toml)")
        return 0
    except (HarnessError, OSError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
