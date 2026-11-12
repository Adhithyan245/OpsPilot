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


class StoreVersionError(RuntimeError):
    """The case was read from a store built with a different schema version than the code."""


def assert_store_version(alert: dict) -> None:
    """Refuse, before any model call, a case whose store version differs from the code's
    (ingest SCHEMA_VERSION). The harness and BARO refuse mismatched records anyway, so a run on a
    stale store copy would only waste money (rule 7.6: replayable against the right store)."""
    from opspilot.ingest import config as ingest_config
    have = (alert.get("case") or {}).get("schema_version")
    if have != ingest_config.SCHEMA_VERSION:
        raise StoreVersionError(
            f"case {(alert.get('case') or {}).get('case_id')!r} comes from store version {have!r}, but the "
            f"code expects {ingest_config.SCHEMA_VERSION!r}. Rebuild or re-copy the store "
            "(docs/data/DATA_SETUP.md). No model call was made.")
