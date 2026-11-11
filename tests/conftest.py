"""Shared test setup (all workstreams). Flagged in PR #12 as a shared file.

Every test gets its own verifier output root, so no test can write verdict records, run records,
audit logs or replays into the real data/verifier/ that the harness reads (Adhi's PR #12 review,
point 1). Tests that need a specific root still pass `root=` or set OPSPILOT_VERIFIER_DIR
themselves; monkeypatch undoes it after each test.
"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolated_verifier_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("OPSPILOT_VERIFIER_DIR", str(tmp_path_factory.mktemp("verifier_dir")))
