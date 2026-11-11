"""Find the verifier config a verdict record was produced with (docs/eval/metrics.md §8, §9).

A record names its config by hash (`versions.verifier_config_sha256`). Records are validated against
that config (rules 9 and 10 of `opspilot.verifier.record.validate_verdict_record`), so the harness
needs the file whose parsed content has that hash:

1. the archived config `<archive>/<hash>.toml` (the layout of PR #12), if it exists; the archive is
   `$OPSPILOT_VERIFIER_DIR` if set, else `data/verifier/configs`;
2. otherwise `configs/verifier.toml`, but only if its `config_hash()` equals the record's hash;
3. otherwise an error naming the hash. Nothing is guessed and no other config is tried.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from opspilot.verifier.record import CONFIG_PATH, config_hash

from .errors import RecordError, VerifierConfigError
from .guards import PROJECT_ROOT, assert_not_sealed

DEFAULT_ARCHIVE_DIR = PROJECT_ROOT / "data" / "verifier" / "configs"
ARCHIVE_ENV = "OPSPILOT_VERIFIER_DIR"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def archive_dir() -> Path:
    """Where archived verifier configs are kept: the directory named by the environment variable
    OPSPILOT_VERIFIER_DIR (the archive itself, holding `<hash>.toml` files), else `data/verifier/configs`.
    Read at each call, so a test or a run can set it without re-importing."""
    env = os.environ.get(ARCHIVE_ENV)
    return Path(env) if env else DEFAULT_ARCHIVE_DIR


def resolve_verifier_config(sha256: str, *, archive: Path | None = None, current: Path = CONFIG_PATH) -> Path:
    """The config file whose `config_hash()` is `sha256`, or VerifierConfigError.
    `archive` overrides the directory from `archive_dir()`."""
    if not isinstance(sha256, str) or not _SHA256.match(sha256):
        raise RecordError(f"verifier_config_sha256 must be 64 lowercase hex characters, got {sha256!r}.")
    archived = Path(archive if archive is not None else archive_dir()) / f"{sha256}.toml"
    assert_not_sealed(archived)
    if archived.is_file():
        actual = config_hash(archived)
        if actual != sha256:
            raise VerifierConfigError(f"{archived} is named for hash {sha256} but its content hashes to {actual}.")
        return archived
    if Path(current).is_file() and config_hash(Path(current)) == sha256:
        return Path(current)
    have = config_hash(Path(current)) if Path(current).is_file() else "(file not found)"
    raise VerifierConfigError(
        f"no verifier config for hash {sha256}: not archived at {archived}, and {current} has hash {have}.")
