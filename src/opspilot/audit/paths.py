"""Where the verifier keeps its local outputs (task 2.4). Everything is under data/, which is
never committed (CLAUDE.md §8). Set OPSPILOT_VERIFIER_DIR to use another root (tests do).

    <root>/runs/<case_id>/<run_id>.json  every attempt's agent run record (any status)
    <root>/records/<case_id>/...json     original verdict records
    <root>/audit/<case_id>/<loop_id>.jsonl audit logs, one per retry loop
    <root>/configs/<sha256>.toml          a copy of every verifier config used, keyed by its hash
    <root>/replays/<replay_id>/...        replayed records (Sonika's R4)
    <root>/replays/<replay_id>.report.json the replay report, beside the folder, not inside it
                                          (audit.replay.report_path_for)
"""
from __future__ import annotations

import os
from pathlib import Path

from opspilot.verifier.record import PROJECT_ROOT


def verifier_dir(root: Path | str | None = None) -> Path:
    if root is not None:
        return Path(root)
    # An empty value counts as unset, as in the harness (opspilot.eval.verifier_config; Sonika's
    # PR #12 point 3): Path("") would be the current folder.
    env = os.environ.get("OPSPILOT_VERIFIER_DIR")
    return Path(env) if env else PROJECT_ROOT / "data" / "verifier"


def records_dir(root: Path | str | None = None) -> Path:
    return verifier_dir(root) / "records"


def audit_dir(root: Path | str | None = None) -> Path:
    return verifier_dir(root) / "audit"


def configs_dir(root: Path | str | None = None) -> Path:
    return verifier_dir(root) / "configs"


def replays_dir(root: Path | str | None = None) -> Path:
    return verifier_dir(root) / "replays"


def runs_dir(root: Path | str | None = None) -> Path:
    return verifier_dir(root) / "runs"


def to_portable(path: Path | str) -> str:
    """A path as stored in audit logs: relative to the repo root when it is inside the repo (so a
    log survives moving the repo; Sonika's PR #12 point 5), else absolute."""
    p = Path(path).resolve()
    try:
        return p.relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return str(p)


def from_portable(stored: str) -> Path:
    """Inverse of to_portable: a relative path is resolved against the repo root."""
    p = Path(stored)
    return p if p.is_absolute() else PROJECT_ROOT / p
