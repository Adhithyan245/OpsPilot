"""Guarded input readers for the harness: JSON records, split files, dev labels.

Every read goes through `guards.open_text`. Only explicit file or directory arguments are read; the
harness is never given the replay directory (metrics.md §9 R4) or anything sealed.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from .errors import JoinError, NotARecordError, RecordError, SealedAccessError
from .guards import PROJECT_ROOT, SealedPaths, assert_not_sealed, open_text

SCHEMAS_DIR = PROJECT_ROOT / "schemas"
DEV_SPLIT = PROJECT_ROOT / "splits" / "dev.csv"
DEV_LABELS = PROJECT_ROOT / "labels" / "dev_labels.csv"


@dataclass(frozen=True)
class Record:
    """One JSON record and the file it came from (used to name files in errors)."""

    source: str
    data: dict


@lru_cache(maxsize=None)
def schema_validator(name: str) -> Draft202012Validator:
    """Validator for schemas/<name> (e.g. 'verdict_record.v1.json')."""
    schema = json.loads((SCHEMAS_DIR / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def schema_problems(name: str, data) -> list[str]:
    errs = sorted(schema_validator(name).iter_errors(data), key=lambda e: list(e.absolute_path))
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errs]


def iter_json_files(path, *, final_test: bool = False, sealed: SealedPaths | None = None) -> list[Path]:
    """A file, or every *.json under a directory (sorted). The directory and each file are guarded; a sealed
    path is refused even with final_test=True."""
    p = assert_not_sealed(path, final_test=final_test, sealed=sealed)
    if p.is_dir():
        files = sorted(f for f in p.rglob("*.json") if f.is_file())
    elif p.is_file():
        files = [p]
    else:
        raise RecordError(f"{path} does not exist.")
    for f in files:
        assert_not_sealed(f, final_test=final_test, sealed=sealed)
    return files


# What makes a JSON object a record. Agent and judge runs carry `record_type`; verdict records and
# ranker output do not (their schemas have none), so they are recognised by the keys that define them.
_VERDICT_KEYS = frozenset({"arm", "verdict", "checks", "diagnosis", "versions"})
_RANKER_KEYS = frozenset({"ranker", "ranked", "status", "versions"})


def looks_like_record(data: dict) -> bool:
    return "record_type" in data or _VERDICT_KEYS <= data.keys() or _RANKER_KEYS <= data.keys()


def load_records(paths, *, final_test: bool = False, sealed: SealedPaths | None = None) -> list[Record]:
    """Read JSON object records from explicit files or directories, behind the guard. A sealed path is
    refused even with final_test=True (the flag only matters for non-sealed Stage 3 records)."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    out: list[Record] = []
    for path in paths:
        for f in iter_json_files(path, final_test=final_test, sealed=sealed):
            try:
                with open_text(f, final_test=final_test, sealed=sealed) as fh:
                    data = json.load(fh)
            except json.JSONDecodeError as e:
                raise RecordError(f"{f}: not valid JSON ({e}).") from e
            if not isinstance(data, dict):
                raise RecordError(f"{f}: expected a JSON object, got {type(data).__name__}.")
            if not looks_like_record(data):
                raise NotARecordError(
                    f"{f}: not a record (no record_type, and not a verdict record or a ranker output); it looks like "
                    "a report or another file, for example a replay report. Point the harness at one input set "
                    "(records/, or replays/<replay_id>/ for a replay run), not at a folder that also holds reports, and never "
                    "at originals and replays together.")
            out.append(Record(str(f), data))
    return out


@lru_cache(maxsize=1)
def dev_case_ids() -> frozenset[str]:
    """Allowlist: the cases in splits/dev.csv. Missing or empty file: nothing is allowed."""
    if not DEV_SPLIT.exists():
        raise SealedAccessError(f"{DEV_SPLIT} not found; refusing (fail closed).")
    with open_text(DEV_SPLIT, newline="") as fh:
        ids = frozenset(r["case_id"] for r in csv.DictReader(fh))
    if not ids:
        raise SealedAccessError(f"{DEV_SPLIT} is empty; refusing.")
    return ids


def assert_dev_cases(case_ids, *, final_test: bool = False) -> None:
    """Unless the final-test flag is set, every case must be in splits/dev.csv. This catches a copy
    of a sealed file that sits at an unguarded path."""
    if final_test is True:
        return
    bad = sorted(set(case_ids) - dev_case_ids())
    if bad:
        raise SealedAccessError(
            f"{len(bad)} case(s) not in the dev split (e.g. {bad[:3]}). Only dev cases may be read "
            "before M2 (CLAUDE.md rule 7.1).")


def load_split(path, *, final_test: bool = False, sealed: SealedPaths | None = None) -> list[str]:
    """Case IDs of a split file, in file order. Guarded by path and by content (dev ids only).

    splits/test* is refused even with final_test=True; the harness gets the test case IDs as the keys of
    `sealed.load_sealed_test_labels`. With final_test=True the dev-only content check is lifted for a
    non-sealed case list."""
    with open_text(path, final_test=final_test, sealed=sealed, newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None or "case_id" not in reader.fieldnames:
            raise RecordError(f"{path}: no case_id column.")
        ids = [r["case_id"] for r in reader]
    if len(set(ids)) != len(ids):
        raise RecordError(f"{path}: duplicate case_id in the split file.")
    assert_dev_cases(ids, final_test=final_test)
    return ids


@dataclass(frozen=True)
class Label:
    """The only label fields the harness reads (metrics.md §0). `raw_key` and `root_cause_note`
    are never kept."""

    case_id: str
    dataset: str
    system: str
    root_cause_service: str
    fault_type: str


def _read_labels(fh, path) -> dict[str, Label]:
    """Parse a label CSV (an open text handle) into {case_id: Label}. No guard and no dev check: callers
    do those."""
    reader = csv.DictReader(fh)
    need = ("case_id", "dataset", "system", "root_cause_service", "fault_type")
    missing = [c for c in need if c not in (reader.fieldnames or [])]
    if missing:
        raise RecordError(f"{path}: missing column(s) {missing}.")
    labels: dict[str, Label] = {}
    for r in reader:
        lab = Label(*(r[c] for c in need))
        if lab.case_id in labels:
            raise RecordError(f"{path}: duplicate label row for {lab.case_id}.")
        labels[lab.case_id] = lab
    return labels


def load_dev_labels(path=DEV_LABELS, *, final_test: bool = False,
                    sealed: SealedPaths | None = None, cases=None, **sealed_args) -> dict[str, Label]:
    """Dev labels by case_id. Sealed paths are refused by the guard, and outside the final test every
    case must be a dev case.

    final_test=True is the held-out read and goes only through `sealed.load_sealed_test_labels` (M2 freeze
    check against the committed freeze record, run-once ledger and marker, hash check, dev/test overlap
    check). `path` is then ignored; `sealed_args` are passed to the loader (root, allow_reread_reason,
    labels_path, manifest_path, dev_labels_path, ledger_path, commit). Without final_test, extra arguments
    are an error.

    `cases` (optional): return only the labels for these case IDs. Outside the final test, any
    requested case that is not a dev case is refused (SealedAccessError) before the file is
    opened; a dev case with no label row raises JoinError. Default (None): all labels."""
    if final_test is True:
        from . import sealed as _sealed
        labels = _sealed.load_sealed_test_labels(final_test=True, sealed=sealed, **sealed_args)
        if cases is not None:
            wanted = list(dict.fromkeys(cases))
            assert_labels_cover(wanted, labels)
            labels = {c: labels[c] for c in wanted}
        return labels
    if sealed_args:
        raise TypeError(f"unexpected arguments without final_test=True: {sorted(sealed_args)}")
    wanted = None
    if cases is not None:
        wanted = list(dict.fromkeys(cases))
        assert_dev_cases(wanted, final_test=final_test)
    with open_text(path, final_test=final_test, sealed=sealed, newline="") as fh:
        labels = _read_labels(fh, path)
    assert_dev_cases(labels, final_test=final_test)
    if wanted is not None:
        assert_labels_cover(wanted, labels)
        labels = {c: labels[c] for c in wanted}
    return labels


def assert_labels_cover(case_ids, labels: dict[str, Label]) -> None:
    """A case in the split with no label row stops the harness (metrics.md §2)."""
    missing = sorted(set(case_ids) - set(labels))
    if missing:
        raise JoinError(f"{len(missing)} split case(s) have no label row (e.g. {missing[:3]}).")

