"""Held-out mode for the verifier producers (task 3.1 and Stage 3/4 runs, after M2; owner Rohit).
Doc: docs/verifier/HELD_OUT.md.

The same pattern as the agent's held-out mode (Adhi, #101), so there is one definition of "frozen" and
one run-once rule for everyone:

1. `open_pass()` is Adhi's `opspilot.agent.guards.open_held_out`: the M2 freeze check FIRST (Sonika's
   `read_freeze_record` / `assert_frozen` against the committed docs/eval/m2_freeze.json, live hashes of
   the configs, the src/ tree and the versions computed by `live_config_hashes` itself, #89), and only
   then the test case IDs (IDs only, never labels). It returns a `HeldOutPass`; every check and BARO
   accept a test case only with that pass (`assert_cases_allowed`). This module never opens the freeze
   record or the test split itself.
2. `check_not_reserved()` loads the reserved re-measurement list (rule V4) after the freeze check and
   refuses any overlap (there should be none: the reserved groups are dev groups).
3. `claim_folder()` is the run-once rule (CLAUDE.md rule 7.5), as `agent.sweep._claim_held_out_folder`:
   the first held-out run of a producer records its output folder in
   `<verifier dir>/held_out_<producer>.json`; any OTHER folder is refused, and so is the same folder
   under another freeze record. The same folder may be run again only to complete an interrupted run
   (the write-once producers refuse by themselves if their outputs already exist; the driver skips
   finished cases).
4. `held_out_sweep()` checks that a sweep folder is the agent's held-out sweep (#101's manifest
   `held_out`) and ran under the same freeze record.

No label is read anywhere in this module or by the held-out producers: test labels are Sonika's, read
once through `opspilot.eval.sealed.load_sealed_test_labels` after every run has finished.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from opspilot.audit.paths import to_portable, verifier_dir

from . import VERIFIER_VERSION
from .pilot import PilotError, load_reserved

HELD_OUT_DIR = "heldout"                 # <verifier dir>/heldout/<producer>-.../


class HeldOutError(PilotError):
    """A held-out run is refused; nothing is run or written."""


def open_pass(case_ids=None):
    """Adhi's open_held_out (#101): the M2 freeze check, then the test case IDs. `case_ids=None` = every
    test case. A refusal becomes HeldOutError."""
    from opspilot.agent.guards import SplitGuardError, open_held_out
    try:
        return open_held_out(case_ids)
    except SplitGuardError as e:
        raise HeldOutError(str(e)) from e


def check_not_reserved(ticket, eval_config_path=None, reserved_path=None) -> frozenset[str]:
    """Rule V4, after the freeze check: no held-out case may be in the reserved list (counts only)."""
    reserved = load_reserved(eval_config_path, reserved_path)
    if n := len(ticket.case_ids & reserved):
        raise HeldOutError(f"{n} held-out case(s) are in the reserved re-measurement list; refusing.")
    return reserved


def held_out_root(root: Path | str | None = None) -> Path:
    return verifier_dir(root) / HELD_OUT_DIR


def cases_sha256(case_ids) -> str:
    """SHA-256 of the sorted case IDs, one per line (the held-out runs have no case-list file)."""
    return hashlib.sha256("".join(f"{c}\n" for c in sorted(case_ids)).encode("utf-8")).hexdigest()


def marker_path(producer: str, root: Path | str | None = None) -> Path:
    if not producer or "/" in producer or os.sep in producer:
        raise HeldOutError(f"bad producer name {producer!r}")
    return verifier_dir(root) / f"held_out_{producer}.json"


def claim_folder(producer: str, out_dir: Path | str, ticket, *, root: Path | str | None = None) -> dict:
    """Run once (rule 7.5). The first held-out run of `producer` records `out_dir`; another folder, or the
    same folder under another freeze record, is refused. Returns the marker entry."""
    marker = marker_path(producer, root)
    entry = {"producer": producer, "out_dir": str(Path(out_dir).resolve()),
             "freeze_record_sha256": ticket.freeze_record_sha256, "verifier_version": VERIFIER_VERSION,
             "n_cases": len(ticket.case_ids), "cases_sha256": cases_sha256(ticket.case_ids)}
    if marker.exists():
        try:
            old = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise HeldOutError(f"held-out marker {marker} is unreadable ({e}); refusing (fail closed).") from e
        if not isinstance(old, dict) or old.get("out_dir") != entry["out_dir"]:
            got = old.get("out_dir") if isinstance(old, dict) else None
            raise HeldOutError(f"a held-out {producer} run already exists ({got}); the held-out set runs once "
                               "(rule 7.5). Complete that folder instead of starting another.")
        for k in ("freeze_record_sha256", "verifier_version", "cases_sha256"):
            if old.get(k) != entry[k]:
                raise HeldOutError(f"{k} differs from the one this held-out {producer} run started under "
                                   f"({old.get(k)!r} -> {entry[k]!r}); refusing.")
        return old
    marker.parent.mkdir(parents=True, exist_ok=True)
    entry["started_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    try:
        with open(marker, "x", encoding="utf-8") as fh:      # two processes cannot both claim
            fh.write(json.dumps(entry, indent=2) + "\n")
    except FileExistsError:
        raise HeldOutError(f"{marker} appeared while claiming; another held-out {producer} run started. "
                           "Refusing.") from None
    return entry


def is_held_out_sweep(sweep_dir: Path | str) -> bool:
    """True if the sweep's manifest has #101's `held_out` block (a dev run must refuse it). A missing or
    unreadable manifest is left to the caller's own manifest check."""
    p = Path(sweep_dir) / "manifest.json"
    try:
        m = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(m, dict) and m.get("held_out") is not None


def held_out_sweep(sweep_dir: Path | str, ticket) -> dict:
    """The agent's held-out sweep manifest block (#101) of `sweep_dir`; it must name the same freeze record
    as `ticket`. A dev sweep (no `held_out`) is refused: dev and held-out runs never mix."""
    p = Path(sweep_dir) / "manifest.json"
    try:
        m = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise HeldOutError(f"{p}: cannot read the sweep manifest ({e}); refusing.") from e
    ho = m.get("held_out") if isinstance(m, dict) else None
    if not isinstance(ho, dict):
        raise HeldOutError(f"{sweep_dir} is not a held-out sweep (its manifest has no 'held_out'); a held-out "
                           "run judges only the agent's held-out sweep (opspilot.agent.sweep --held-out).")
    if ho.get("freeze_record_sha256") != ticket.freeze_record_sha256:
        raise HeldOutError("the M2 freeze record differs from the one the held-out sweep ran under; refusing.")
    return {"freeze_record_sha256": ho["freeze_record_sha256"], "started_at": ho.get("started_at"),
            "manifest": to_portable(p)}


def provenance(ticket, entry: dict) -> dict:
    """The label-free held-out block every held-out summary carries."""
    return {"freeze_record_sha256": ticket.freeze_record_sha256, "n_cases": len(ticket.case_ids),
            "cases_sha256": cases_sha256(ticket.case_ids), "started_at": entry.get("started_at"),
            "note": "Held-out run (after M2). Case IDs from opspilot.agent.guards.open_held_out after the M2 "
                    "freeze check; no labels were read."}
