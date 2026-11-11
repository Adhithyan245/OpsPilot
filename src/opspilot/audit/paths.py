"""Where the verifier keeps its local outputs (task 2.4). Everything is under data/, which is
never committed (CLAUDE.md §8). Set OPSPILOT_VERIFIER_DIR to use another root (tests do).

    <root>/runs/<case_id>/<run_id>.json  every attempt's agent run record (any status)
    <root>/records/<case_id>/...json     original verdict records
    <root>/audit/<case_id>/<loop_id>.jsonl audit logs, one per retry loop
    <root>/configs/<sha256>.toml          a copy of every verifier config used, keyed by its hash
    <root>/replays/<replay_id>/...        replayed records + replay_report.json (Sonika's R4)
"""
from __future__ import annotations

import os
from pathlib import Path

from opspilot.verifier.record import PROJECT_ROOT


def verifier_dir(root: Path | str | None = None) -> Path:
    if root is not None:
        return Path(root)
    return Path(os.environ.get("OPSPILOT_VERIFIER_DIR", PROJECT_ROOT / "data" / "verifier"))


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
