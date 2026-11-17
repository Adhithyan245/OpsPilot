"""List every unfilled result placeholder in the report (docs/report/*.md).

    python scripts/list_report_placeholders.py                 # list them, grouped by file
    python scripts/list_report_placeholders.py --fail-if-any   # exit 1 while any is left (release gate)

A placeholder has the form

    [RESULT: <metric>; <table or figure>; <source task or document>]

All three parts are required, so a placeholder always says what number goes there, where it goes and which
task produces it. A filled number replaces the whole bracket. Placeholders inside fenced code blocks and
inline code spans are examples, not placeholders, and are ignored. A `[RESULT` that does not follow the
form is reported as malformed (exit 2), so a typo can't hide an unfilled number.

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

_FENCE = re.compile(r"^\s*(```|~~~)")
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_OPEN = re.compile(r"\[RESULT\b")
_FULL = re.compile(r"\[RESULT:\s*([^\]]*?)\s*\]")


@dataclass(frozen=True)
class Placeholder:
    file: str
    line: int
    metric: str
    where: str
    source: str


@dataclass(frozen=True)
class Malformed:
    file: str
    line: int
    text: str
    why: str


def scan_text(text: str, name: str = "<text>") -> tuple[list[Placeholder], list[Malformed]]:
    found: list[Placeholder] = []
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
            parts = [p.strip() for p in m.group(1).split(";")]
            if len(parts) != 3 or not all(parts):
                bad.append(Malformed(name, n, m.group(0),
                                     "needs exactly three non-empty parts: metric; table or figure; source"))
            else:
                found.append(Placeholder(name, n, *parts))
        if matched < opens:
            bad.append(Malformed(name, n, line.strip(), "a `[RESULT` is not closed or has no colon"))
    return found, bad


def scan_dir(directory: Path) -> tuple[list[Placeholder], list[Malformed]]:
    found: list[Placeholder] = []
    bad: list[Malformed] = []
    for path in sorted(directory.glob("*.md")):
        f, b = scan_text(path.read_text(encoding="utf-8"), path.name)
        found += f
        bad += b
    return found, bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", type=Path, default=REPORT_DIR, help="report folder (default docs/report)")
    ap.add_argument("--fail-if-any", action="store_true", help="exit 1 if any placeholder is left")
    args = ap.parse_args(argv)
    if not args.dir.is_dir():
        print(f"not a folder: {args.dir}", file=sys.stderr)
        return 2
    found, bad = scan_dir(args.dir)
    for b in bad:
        print(f"MALFORMED {b.file}:{b.line}: {b.why}: {b.text}", file=sys.stderr)
    by_file: dict[str, list[Placeholder]] = {}
    for p in found:
        by_file.setdefault(p.file, []).append(p)
    for name, items in by_file.items():
        print(f"{name} ({len(items)})")
        for p in items:
            print(f"  line {p.line}: {p.metric} | {p.where} | {p.source}")
    print(f"{len(found)} unfilled placeholder(s) in {len(by_file)} file(s); {len(bad)} malformed")
    if bad:
        return 2
    return 1 if (found and args.fail_if_any) else 0


if __name__ == "__main__":
    sys.exit(main())
