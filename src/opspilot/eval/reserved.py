"""The reserved re-measurement case IDs (decision D6, docs/DECISIONS.md).

`splits/reserved_remeasure.json` lists whole dev groups that nobody may inspect or tune on while the
checks are being strengthened. Every multi-case verifier or BARO run is meant to call
`load_reserved_case_ids()` first and stop if any of its cases is in the list. `load_pilot_case_ids()` reads the
pilot list (`splits/pilot_cases.json`, `[pilot] sha256`) the same way.

The loader **fails closed**: if the file does not exist (D6 is not signed off, or the draw is not made),
if its SHA-256 differs from the value recorded in `configs/eval.toml [reserved] sha256`, or if that
value is unset, it raises. It never returns an empty list in place of a missing one. This module does not
create the file.

File format: a JSON array of case ID strings, case IDs only (no labels, no group keys), as the D6 proposal
says. Every ID must be a dev case (CLAUDE.md §7.1).
"""
from __future__ import annotations

import hashlib
import json
import re

from .config import EvalConfig
from .errors import RecordError, ReservedFileError
from .guards import PROJECT_ROOT, assert_not_sealed
from .io import assert_dev_cases

RESERVED_FILE = PROJECT_ROOT / "splits" / "reserved_remeasure.json"
PILOT_FILE = PROJECT_ROOT / "splits" / "pilot_cases.json"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _load_verified(path, config: EvalConfig, key: str, what: str) -> frozenset[str]:
    assert_not_sealed(path)
    if not path.is_file():
        raise ReservedFileError(f"{path} does not exist: the D6 {what} is not drawn or not signed off. "
                                "Refusing to carry on without the list (fail closed).")
    expected = config.require(key)
    if not isinstance(expected, str) or not _SHA256.match(expected):
        raise ReservedFileError(f"{config.source}: {key} must be 64 lowercase hex characters, got {expected!r}.")
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise ReservedFileError(f"{path} has SHA-256 {actual}, but {config.source} records {expected}; "
                                "the file changed after it was recorded. Refusing (fail closed).")
    try:
        ids = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise RecordError(f"{path}: not valid JSON ({e}).") from e
    if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
        raise RecordError(f"{path}: expected a JSON array of distinct, non-empty case ID strings.")
    assert_dev_cases(ids)
    return frozenset(ids)


def load_reserved_case_ids(config: EvalConfig, path=None) -> frozenset[str]:
    """The reserved case IDs, after checking the file's SHA-256 against `reserved.sha256` in the config.

    Raises ReservedFileError if the file is missing or its hash differs, ConfigUnsetError if the
    recorded hash is unset, and RecordError if the file is not a JSON array of distinct non-empty strings.
    """
    return _load_verified(RESERVED_FILE if path is None else path, config, "reserved.sha256", "reserved groups")


def load_pilot_case_ids(config: EvalConfig, path=None) -> frozenset[str]:
    """The pilot case IDs, after checking the file's SHA-256 against `pilot.sha256` in the config.

    Fails closed exactly like `load_reserved_case_ids`: a missing file, an unset or malformed recorded hash, a
    different file hash, bad content, or an ID that is not a dev case all raise.
    """
    return _load_verified(PILOT_FILE if path is None else path, config, "pilot.sha256", "pilot list")
