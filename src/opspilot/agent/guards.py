"""Split guard (CLAUDE.md rule 7.1): agents and judges run on DEV cases only before M2.

Allowlist, not denylist: a case is allowed only if it is listed in splits/dev.csv. If that file
is missing, nothing is allowed (fail closed). Held-out runs (task 3.1, Sonika, after M2) will
get their own explicit entry point; there is no flag here to switch this off.
"""
from __future__ import annotations

import csv
from functools import lru_cache

from . import config


class SplitGuardError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def dev_case_ids() -> frozenset[str]:
    if not config.DEV_SPLIT.exists():
        raise SplitGuardError(f"{config.DEV_SPLIT} not found; refusing to run (fail closed).")
    with open(config.DEV_SPLIT, newline="", encoding="utf-8") as fh:
        ids = frozenset(r["case_id"] for r in csv.DictReader(fh))
    if not ids:
        raise SplitGuardError(f"{config.DEV_SPLIT} is empty; refusing to run.")
    return ids


def assert_dev_cases(case_ids) -> None:
    allowed = dev_case_ids()
    bad = sorted(set(case_ids) - allowed)
    if bad:
        raise SplitGuardError(
            f"{len(bad)} case(s) not in the dev split (e.g. {bad[:3]}). Only dev cases may be run "
            "before M2; test cases are sealed until Stage 3 (CLAUDE.md rule 7.1).")
