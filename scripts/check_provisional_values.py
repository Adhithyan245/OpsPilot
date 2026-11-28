"""Two-way check of decision D5's provisional-values table (docs/DECISIONS.md) against the configs.

    python scripts/check_provisional_values.py                      # this checkout's configs
    python scripts/check_provisional_values.py --ref dev=origin/dev --ref 15=origin/rohit/check2-3

D5 has two machine-readable tables:
  provisional-values  one row per provisional value (file, section, key, value, kind, pr, ...)
  provisional-scope   which files, sections and keys are covered or excluded

The check runs both ways:
  1. every row's value equals its config (the TOML literal in backticks, parsed), and its
     (file, section, key) is in covered scope;
  2. every key found in the config files is either a row or excluded by the scope table. A key in
     a section the scope table doesn't name (e.g. a brand-new [check8]) is an error, so a new
     section can't slip past.

Sources: with no --ref, every row is checked against this checkout's configs/. A row whose key isn't
in them is reported as absent (its PR isn't merged here); that is an error only for pr "dev".
--ref PR=GITREF checks the rows of that PR against `git show GITREF:configs/...` instead, and
walks those files for completeness too.

A value cell `unset` (the bare word, no backticks) records a provisional value that is still [NEEDS]
(e.g. a new threshold to be tuned at task 2.9): the key must be ABSENT from the config it is checked
against, and setting it there without changing the row is an error. Read-only. Exit 0 when everything matches, 1 otherwise,
2 when the tables can't be read.
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECISIONS = ROOT / "docs" / "DECISIONS.md"
CONFIG_FILES = {"verifier.toml": "configs/verifier.toml",
                "fault_signatures.toml": "configs/fault_signatures.toml",
                # The task 1.7 pilot config (max_retries = 0), frozen at config hash 0e7d95f3… (D12, PR #78);
                # the pilot runner refuses any other hash (opspilot.verifier.pilot.check_pilot_config).
                "verifier_pilot.toml": "configs/verifier_pilot.toml",
                # The D15 (5) full-system copy (checks 1-5 and 7, max_retries = 0); its runner refuses any other
                # difference (opspilot.verifier.pilot.check_full_system_config).
                "verifier_full_system.toml": "configs/verifier_full_system.toml"}
# A row's pr cell before its change is in a PR (2026-11-26, task 2.9): accepted, listed as a warning on every run,
# and replaced by the PR number when the change lands in a PR. Absent keys are reported as for a PR row.
PR_TODO = "TODO"
VALUES_HEADER = ["file", "section", "key", "value", "kind", "pr", "what it does"]
SCOPE_HEADER = ["file", "section", "key", "scope", "why"]
KINDS = ("number", "behaviour")
SCOPES = ("covered", "excluded")
TOP = "(top)"      # keys at the top level of a file
TABLE = "(table)"  # a row whose value is the whole section


UNSET_CELL = "unset"


class _Unset:
    def __repr__(self) -> str:
        return "unset"


UNSET = _Unset()   # a row's value when D5 records it as unset ([NEEDS]); the key must be absent


class TableError(ValueError):
    """A D5 table is missing or malformed."""


@dataclass(frozen=True)
class Row:
    file: str
    section: str
    key: str
    value: object
    kind: str
    pr: str


@dataclass(frozen=True)
class Scope:
    file: str
    section: str  # may be a glob, e.g. signatures.*
    key: str      # a key, or * for the whole section
    scope: str


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)  # rows not present in the source checked
    rows: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors


def _block(text: str, name: str) -> list[list[str]]:
    begin, end = f"<!-- {name}:begin -->", f"<!-- {name}:end -->"
    if text.count(begin) != 1 or text.count(end) != 1:
        raise TableError(f"expected exactly one {begin} ... {end} block")
    body = text.split(begin)[1].split(end)[0]
    lines = [ln.strip() for ln in body.strip().splitlines() if ln.strip()]
    rows = [[c.strip() for c in ln.strip("|").split("|")] for ln in lines]
    if len(rows) < 2 or not all(set(c) <= set("-: ") for c in rows[1]):
        raise TableError(f"{name}: expected a header row and a separator row")
    return [rows[0]] + rows[2:]


def parse_values(text: str) -> list[Row]:
    rows = _block(text, "provisional-values")
    if rows[0] != VALUES_HEADER:
        raise TableError(f"provisional-values header must be {VALUES_HEADER}, got {rows[0]}")
    out, seen = [], set()
    for r in rows[1:]:
        if len(r) != len(VALUES_HEADER):
            raise TableError(f"provisional-values row has {len(r)} cells: {r}")
        f, sec, key, val, kind, pr, what = r
        if f not in CONFIG_FILES or kind not in KINDS or not what or not re.fullmatch(rf"dev|\d+|{PR_TODO}", pr):
            raise TableError(f"bad provisional-values row: {r}")
        m = re.fullmatch(r"`(.*)`", val)
        if val == UNSET_CELL:
            value = UNSET
        elif not m:
            raise TableError(f"value must be a TOML literal in backticks: {r}")
        else:
            try:
                value = tomllib.loads("v = " + m.group(1))["v"]
            except tomllib.TOMLDecodeError as e:
                raise TableError(f"value is not a TOML literal: {r} ({e})") from e
        if (f, sec, key) in seen:
            raise TableError(f"duplicate row {(f, sec, key)}")
        seen.add((f, sec, key))
        out.append(Row(f, sec, key, value, kind, pr))
    return out


def parse_scope(text: str) -> list[Scope]:
    rows = _block(text, "provisional-scope")
    if rows[0] != SCOPE_HEADER:
        raise TableError(f"provisional-scope header must be {SCOPE_HEADER}, got {rows[0]}")
    out = []
    for r in rows[1:]:
        if len(r) != len(SCOPE_HEADER) or r[0] not in CONFIG_FILES or r[3] not in SCOPES or not r[4]:
            raise TableError(f"bad provisional-scope row: {r}")
        out.append(Scope(*(c.strip("`") for c in r[:4])))
    return out


def scope_of(scopes: list[Scope], f: str, section: str, key: str) -> str | None:
    """'covered', 'excluded' or None (not named). Most specific wins: an exact section over a glob,
    then a named key over '*'."""
    best, rank = None, -1
    for s in scopes:
        if s.file != f or not fnmatch.fnmatchcase(section, s.section) or s.key not in (key, "*"):
            continue
        r = (2 if s.section == section else 0) + (1 if s.key == key else 0)
        if r > rank:
            best, rank = s.scope, r
    return best


def section_named(scopes: list[Scope], f: str, section: str) -> bool:
    return any(s.file == f and fnmatch.fnmatchcase(section, s.section) for s in scopes)


def _walk(f: str, node: dict, path: list[str], rows: set, scopes: list[Scope], label: str, errs: list[str]):
    sec = ".".join(path) or TOP
    if (f, sec, TABLE) in rows:
        return
    for k, v in node.items():
        if isinstance(v, dict) and (f, sec, k) not in rows:
            sub = ".".join(path + [k])
            if not section_named(scopes, f, sub):
                errs.append(f"{label}: {f} [{sub}] is a section D5 doesn't name (add it to provisional-scope)")
            elif scope_of(scopes, f, sub, "*") != "excluded" or (f, sub, TABLE) in rows:
                _walk(f, v, path + [k], rows, scopes, label, errs)
            continue
        sc = scope_of(scopes, f, sec, k)
        if sc is None:
            errs.append(f"{label}: {f} [{sec}] {k} is in a section D5 doesn't name (add it to provisional-scope)")
        elif sc == "covered" and (f, sec, k) not in rows:
            errs.append(f"{label}: {f} [{sec}] {k} = {v!r} is covered but has no row in D5")


def _lookup(conf: dict, sec: str, key: str):
    node = conf
    for part in ([] if sec == TOP else sec.split(".")):
        if not isinstance(node, dict) or part not in node:
            return _MISSING
        node = node[part]
    if key == TABLE:
        return node
    return node.get(key, _MISSING) if isinstance(node, dict) else _MISSING


_MISSING = object()


def check(doc_text: str, sources: dict[str, dict[str, dict | None]], default: str = "tree") -> Result:
    """sources: {source name: {file: parsed TOML or None (file absent)}}. Each row is checked against
    sources[row.pr] if present, else sources[default]. Every source is walked for completeness."""
    rows, scopes = parse_values(doc_text), parse_scope(doc_text)
    res, keys = Result(rows=len(rows)), {(r.file, r.section, r.key) for r in rows}
    for r in rows:
        sc = scope_of(scopes, r.file, r.section, "*" if r.key == TABLE else r.key)
        if sc != "covered":
            res.errors.append(f"row {r.file} [{r.section}] {r.key}: its scope is {sc or 'not named'}, not covered")
        name = r.pr if r.pr in sources else default
        conf = sources[name].get(r.file)
        got = _MISSING if conf is None else _lookup(conf, r.section, r.key)
        where = f"{r.file} [{r.section}] {r.key} (pr {r.pr}, checked on {name})"
        if r.value is UNSET:
            if got is not _MISSING:
                res.errors.append(f"mismatch: {where}: D5 says unset ([NEEDS]), config has {got!r}")
        elif got is _MISSING:
            (res.errors if r.pr == "dev" or name != default else res.absent).append(f"absent: {where}")
        elif got != r.value:
            res.errors.append(f"mismatch: {where}: D5 says {r.value!r}, config has {got!r}")
    for name, files in sources.items():
        for f, conf in files.items():
            if conf is not None:
                _walk(f, conf, [], keys, scopes, name, res.errors)
    return res


def _load_tree(root: Path) -> dict[str, dict | None]:
    out = {}
    for f, rel in CONFIG_FILES.items():
        p = root / rel
        out[f] = tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    return out


def _load_ref(ref: str, root: Path) -> dict[str, dict | None]:
    out = {}
    for f, rel in CONFIG_FILES.items():
        p = subprocess.run(["git", "show", f"{ref}:{rel}"], check=False, cwd=root, capture_output=True, text=True)
        out[f] = tomllib.loads(p.stdout) if p.returncode == 0 else None
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--decisions", default=str(DECISIONS), help="the decision log (default docs/DECISIONS.md)")
    ap.add_argument("--ref", action="append", default=[], metavar="PR=GITREF",
                    help="check that PR's rows against a git ref, e.g. 15=origin/rohit/check2-3 or dev=origin/dev")
    args = ap.parse_args(argv)
    sources = {"tree": _load_tree(ROOT)}
    for spec in args.ref:
        pr, sep, ref = spec.partition("=")
        if not sep or not re.fullmatch(r"dev|\d+", pr):
            ap.error(f"--ref must look like 15=origin/rohit/check2-3, got {spec!r}")
        sources[pr] = _load_ref(ref, ROOT)
    try:
        res = check(Path(args.decisions).read_text(encoding="utf-8"), sources)
    except TableError as e:
        print(f"D5 table error: {e}", file=sys.stderr)
        return 2
    print(f"{res.rows} rows; sources: {', '.join(sources)}")
    for r in parse_values(Path(args.decisions).read_text(encoding="utf-8")):
        if r.pr == PR_TODO:
            print(f"  (TODO: pr not yet known; set it when this lands in a PR) {r.file} [{r.section}] {r.key}")
    for a in res.absent:
        print(f"  (not on this checkout) {a}")
    for e in res.errors:
        print(f"  ERROR {e}")
    print("OK: every row matches, and every key is a row or excluded" if res.ok else f"{len(res.errors)} error(s)")
    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
