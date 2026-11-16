"""Keep a copy of every verifier config used, keyed by its hash (Sonika's PR #5 follow-up 2).

A verdict record's versions.verifier_config_sha256 only helps a replay if the config that produced
it can still be found. archive_config() copies the exact file bytes to <root>/configs/<sha256>.toml
when a loop starts; archived_config() returns that copy for a replay and refuses it if its hash no
longer matches. The hash is opspilot.verifier.record.config_hash (parsed TOML), so two files that
differ only in comments share one archive entry (the first one written is kept).
"""
from __future__ import annotations

import os
from pathlib import Path

from opspilot.verifier.record import CONFIG_PATH, config_hash

from .paths import configs_dir


def archive_config(config_path: Path | str = CONFIG_PATH, root: Path | str | None = None) -> str:
    """Copy config_path into the archive under its hash (never overwrites). Returns the hash."""
    sha = config_hash(Path(config_path))
    dest = configs_dir(root) / f"{sha}.toml"
    if dest.exists():
        if config_hash(dest) != sha:
            raise ValueError(f"archived config {dest} no longer hashes to {sha}; it was edited")
        return sha
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(f".tmp{os.getpid()}")
    tmp.write_bytes(Path(config_path).read_bytes())
    tmp.replace(dest)
    return sha


def archived_config(sha: str, root: Path | str | None = None) -> Path:
    """Path of the archived config with this hash; refuses a missing or edited copy."""
    path = configs_dir(root) / f"{sha}.toml"
    if not path.exists():
        raise FileNotFoundError(f"no archived verifier config for hash {sha} (looked for {path})")
    if (got := config_hash(path)) != sha:
        raise ValueError(f"archived config {path} hashes to {got}, not {sha}; it was edited")
    return path
