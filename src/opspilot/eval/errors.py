"""Harness errors (docs/eval/metrics.md §9, §10).

Every input problem stops the harness with one of these. Nothing is repaired, dropped, or turned
into an abstain: a malformed or inconsistent record is an error, naming the files involved.
"""
from __future__ import annotations


class HarnessError(RuntimeError):
    """Base class for every evaluation-harness input error."""


class SealedAccessError(HarnessError):
    """A read of splits/test.csv or data/sealed/ without the explicit final-test flag, or a path
    the guard could not classify (fail closed)."""


class RecordError(HarnessError):
    """A record that is unreadable, fails its schema, or lacks a field the harness needs."""


class NotARecordError(RecordError):
    """A JSON file in the input that is not a record (for example a replay report): the harness is
    pointed at the wrong place, not at a record with a problem."""


class DuplicateKeyError(HarnessError):
    """Two records with the same key (metrics.md §9 R5). Never 'keep first'."""


class JoinError(HarnessError):
    """A join failure or a disagreement between a record and the run it points to (R2, R6)."""


class ChainError(HarnessError):
    """A broken attempt chain (R3 a-d)."""


class MissingRecordError(HarnessError):
    """A record that must exist (R5 completeness, adapter B, adapter D) is absent."""


class MixedVersionError(HarnessError):
    """More than one verifier_version or verifier_config_sha256 in one comparison (§8)."""


class CostError(HarnessError):
    """Cost data that cannot be used: an unpriced call, a missing run cost, or a run whose recorded
    cost disagrees with the cost log (metrics.md §12.4; gate1_rules.md G1d, Tier 1)."""


class VerifierConfigError(HarnessError):
    """No verifier config can be found for the hash a verdict record names (metrics.md §8, §9)."""


class ReservedFileError(HarnessError):
    """The reserved re-measurement file is missing or does not match its recorded hash (decision D6).
    The harness fails closed: it never carries on without the list."""


class ConfigError(HarnessError):
    """A value in configs/eval.toml that is present but malformed."""


class ConfigUnsetError(ConfigError):
    """A value the harness needs is not set in configs/eval.toml (still [TBD: team])."""


class StoreVersionError(HarnessError):
    """The evidence store is not the schema version the harness was written for, or it breaks a
    rule the harness relies on (e.g. a network_group entity listed in cases.services)."""


class IncompleteTableError(HarnessError):
    """The run table does not have exactly one primary row per case and arm (§10)."""
