"""List every unfilled marker in the report (docs/report/*.md), grouped by kind.

    python scripts/list_report_placeholders.py                 # list them
    python scripts/list_report_placeholders.py --fail-if-any   # exit 1 while any is left (release gate)

Three kinds of marker:

    [RESULT: <metric>; <table or figure>; <source task or owner>]   a number or finding not known yet;
                                                                    all three parts are required
    [PENDING: <what is undecided or not yet known, and who>]        an open decision or setting
    [DATE: <who fills it>]                                          a date still to be written in

A filled value replaces the whole bracket. Markers inside fenced code blocks and inline code spans are
examples, not markers, and are ignored. A `[RESULT`, `[PENDING` or `[DATE` that does not follow its form
(not closed, no colon, empty text, or a RESULT without exactly three parts) is reported as malformed
(exit 2), so a typo can't hide an unfilled marker.

Read-only. Exit 0: listed (or none left); 1: some are left and --fail-if-any was given; 2: malformed.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_DIR = ROOT / "docs" / "report"

KINDS = ("RESULT", "PENDING", "DATE")

_FENCE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_OPEN = re.compile(r"\[(?:RESULT|PENDING|DATE)\b")
_FULL = re.compile(r"\[(RESULT|PENDING|DATE):\s*([^\]]*?)\s*\]")


@dataclass(frozen=True)
class Marker:
    kind: str
    file: str
    line: int
    text: str  # for RESULT: "metric | table or figure | source"


@dataclass(frozen=True)
class Malformed:
    file: str
    line: int
    text: str
    why: str


def scan_text(text: str, name: str = "<text>") -> tuple[list[Marker], list[Malformed]]:
    found: list[Marker] = []
    bad: list[Malformed] = []
    in_fence = False
    for n, raw in enumerate(text.splitlines(), start=1):
        if _FENCE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        line = _INLINE_CODE.sub("", raw)
        opens = len(_OPEN.findall(line))
        if not opens:
            continue
        matched = 0
        for m in _FULL.finditer(line):
            matched += 1
            kind, body = m.group(1), m.group(2)
            if kind == "RESULT":
                parts = [p.strip() for p in body.split(";")]
                if len(parts) != 3 or not all(parts):
                    bad.append(Malformed(name, n, m.group(0),
                                         "a RESULT needs exactly three non-empty parts: "
                                         "metric; table or figure; source"))
                else:
                    found.append(Marker(kind, name, n, " | ".join(parts)))
            elif not body:
                bad.append(Malformed(name, n, m.group(0), f"a {kind} marker needs text after the colon"))
            else:
                found.append(Marker(kind, name, n, body))
        if matched < opens:
            bad.append(Malformed(name, n, line.strip(), "a marker is not closed or has no colon"))
    return found, bad


def scan_dir(directory: Path) -> tuple[list[Marker], list[Malformed]]:
    found: list[Marker] = []
    bad: list[Malformed] = []
    for path in sorted(directory.glob("*.md")):
        f, b = scan_text(path.read_text(encoding="utf-8"), path.name)
        found += f
        bad += b
    return found, bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", type=Path, default=REPORT_DIR, help="report folder (default docs/report)")
    ap.add_argument("--fail-if-any", action="store_true",
                    help="exit 1 if any RESULT, PENDING or DATE marker is left")
    args = ap.parse_args(argv)
    if not args.dir.is_dir():
        print(f"not a folder: {args.dir}", file=sys.stderr)
        return 2
    found, bad = scan_dir(args.dir)
    for b in bad:
        print(f"MALFORMED {b.file}:{b.line}: {b.why}: {b.text}", file=sys.stderr)
    for kind in KINDS:
        items = [m for m in found if m.kind == kind]
        by_file: dict[str, list[Marker]] = {}
        for m in items:
            by_file.setdefault(m.file, []).append(m)
        print(f"== {kind} ({len(items)} in {len(by_file)} file(s))")
        for name, group in by_file.items():
            print(f"{name} ({len(group)})")
            for m in group:
                print(f"  line {m.line}: {m.text}")
    counts = ", ".join(f"{sum(m.kind == k for m in found)} {k}" for k in KINDS)
    print(f"{len(found)} unfilled marker(s): {counts}; {len(bad)} malformed")
    if bad:
        return 2
    return 1 if (found and args.fail_if_any) else 0


if __name__ == "__main__":
    sys.exit(main())
