"""Split guard (CLAUDE.md rule 7.1): agents and judges run on DEV cases only before M2.

Allowlist, not denylist: a case is allowed only if it is listed in splits/dev.csv. If that file
is missing, nothing is allowed (fail closed).

Held-out runs (task 3.1, after M2) have one explicit entry point, `open_held_out()`. It runs the M2
freeze check first (the committed freeze record must exist and every live config hash must equal it;
`opspilot.eval.sealed`, #89), and only then reads the test case IDs (splits/test.csv: IDs only, never
labels). It returns a `HeldOutPass`, and `run_agent` / `run_judge` accept a test case only with a pass
that covers it. There is no flag that skips the check: a pass can't be made any other way.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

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


# Only open_held_out() holds this, so a HeldOutPass built anywhere else is refused.
_PASS_KEY = object()


@dataclass(frozen=True)
class HeldOutPass:
    """Proof that the M2 freeze check passed in this process, and for which test cases."""
    case_ids: frozenset[str]
    freeze_record_sha256: str
    _key: object = field(default=None, repr=False, compare=False)


def _test_case_ids(path: Path) -> frozenset[str]:
    if not path.exists():
        raise SplitGuardError(f"{path} not found; refusing to run held-out cases (fail closed).")
    with open(path, newline="", encoding="utf-8") as fh:
        ids = frozenset(r["case_id"] for r in csv.DictReader(fh))
    if not ids:
        raise SplitGuardError(f"{path} is empty; refusing.")
    return ids


def open_held_out(case_ids=None, *, root: Path | str | None = None) -> HeldOutPass:
    """The M2 freeze check, then the held-out case list. `case_ids=None` means every test case.
    Raises SplitGuardError if there is no committed freeze record, if any live config hash differs
    from it (rule 7.4), or if a case is not a test case or is a dev case."""
    import opspilot
    from opspilot.eval import sealed
    base = Path(root) if root is not None else config.PROJECT_ROOT
    # The freeze check hashes the src/ under `base`; the code actually running must be that src/, or a run
    # could pass the check while importing other code (Rohit, e.g. an editable install pointing at another
    # checkout).
    running = Path(opspilot.__file__).resolve().parent
    if not running.is_relative_to((base / "src").resolve()):
        raise SplitGuardError(f"held-out run refused: the running code ({running}) is not the src/ under {base}, "
                              "which the freeze check hashes. Run from that checkout.")
    # Same for the agent config: the freeze check hashes <root>/configs/agent.toml, so OPSPILOT_AGENT_CONFIG pointing
    # anywhere else would run another prompt budget, caps or judge config with the check passing (Rohit, #127).
    loaded = Path(config.CONFIG_FILE).resolve()
    if loaded != (base / "configs" / "agent.toml").resolve():
        raise SplitGuardError(f"held-out run refused: the agent config in use ({loaded}) is not "
                              f"{base / 'configs' / 'agent.toml'}, which the freeze check hashes. Unset "
                              "OPSPILOT_AGENT_CONFIG.")
    try:
        frozen, record_sha = sealed.read_freeze_record(base)
        sealed.assert_frozen(frozen, sealed.live_config_hashes(root=base))
    except sealed.SealedAccessError as e:
        raise SplitGuardError(f"held-out run refused: {e}") from e
    # Only now, after the freeze check, are the test case IDs read (IDs only; labels stay sealed).
    test_ids = _test_case_ids(config.TEST_SPLIT if root is None else base / "splits" / "test.csv")
    ids = test_ids if case_ids is None else frozenset(case_ids)
    not_test = sorted(ids - test_ids)
    if not_test:
        raise SplitGuardError(f"{len(not_test)} case(s) are not test cases (e.g. {not_test[:3]}); refusing.")
    both = sorted(ids & dev_case_ids())
    if both:
        raise SplitGuardError(f"{len(both)} case(s) are in both the dev and the test split (e.g. {both[:3]}); "
                              "refusing.")
    return HeldOutPass(ids, record_sha, _PASS_KEY)


def assert_cases_allowed(case_ids, held_out: HeldOutPass | None = None) -> None:
    """Dev cases without a pass; with a pass, only the test cases it covers."""
    if held_out is None:
        assert_dev_cases(case_ids)
        return
    if not isinstance(held_out, HeldOutPass) or held_out._key is not _PASS_KEY:
        raise SplitGuardError("held_out must be a HeldOutPass from guards.open_held_out(); refusing.")
    outside = sorted(set(case_ids) - held_out.case_ids)
    if outside:
        raise SplitGuardError(f"{len(outside)} case(s) are not covered by the held-out pass "
                              f"(e.g. {outside[:3]}); refusing.")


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
