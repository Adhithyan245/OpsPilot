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
3. `held_out_lock()` and `claim()` are the run-once rule (CLAUDE.md rule 7.5), as strong as the agent's
   (#101 at fce14da) and the same helper for every verifier producer (the main-arm driver, #106, claims the
   same way):
   - an O_EXCL lock, `<verifier dir>/held_out_<producer>.lock`, for the whole run;
   - the folder's own manifest, `<folder>/held_out_manifest.json` (freeze record, cases, producer), written
     first, then the committed marker `docs/verifier/held_out/<producer>.json` (the folder NAME only, so
     it is portable), written once straight after it. The operator commits the marker at once, so no
     clone, other machine or changed OPSPILOT_VERIFIER_DIR can start a second run;
   - an existing marker allows only a resume of the same folder, and only if the marker is committed
     unchanged in HEAD, names this folder, and shares the freeze record with the pass and with the folder's
     manifest. A marker whose folder (manifest) is missing is refused: the run is never started again;
   - the write-once producers then refuse by themselves if their outputs already exist.
4. `held_out_sweep()` checks that a sweep folder is the agent's held-out sweep (#101's manifest
   `held_out`) and ran under the same freeze record.

No label is read anywhere in this module or by the held-out producers: test labels are Sonika's, read
once through `opspilot.eval.sealed.load_sealed_test_labels` after every run has finished.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from opspilot.audit.paths import to_portable, verifier_dir

from . import VERIFIER_VERSION
from .pilot import PilotError, load_reserved

HELD_OUT_DIR = "heldout"                 # <verifier dir>/heldout/<producer>-.../
REPO_ROOT = Path(__file__).resolve().parents[3]
MARKER_DIR_REL = Path("docs") / "verifier" / "held_out"      # committed run-once markers, one per producer
FOLDER_MANIFEST = "held_out_manifest.json"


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


def _check_producer(producer: str) -> str:
    if not isinstance(producer, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", producer):
        raise HeldOutError(f"bad producer name {producer!r}")
    return producer


def marker_path(producer: str) -> Path:
    """The committed run-once marker of `producer`: docs/verifier/held_out/<producer>.json in the repo."""
    return REPO_ROOT / MARKER_DIR_REL / f"{_check_producer(producer)}.json"


def marker_rel(path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return Path(path).name


def marker_committed(path: Path, repo: Path | None = None) -> bool:
    """True if `path` is committed in HEAD of the repo with exactly its current content (#106's check)."""
    repo = Path(repo or REPO_ROOT)
    try:
        rel = Path(path).resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return False
    try:
        r = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{rel}"], capture_output=True, check=False)
    except OSError:
        return False
    return r.returncode == 0 and Path(path).is_file() and r.stdout == Path(path).read_bytes()


@contextmanager
def held_out_lock(producer: str, root: Path | str | None = None):
    """One held-out run of `producer` at a time on this machine, for the whole run. A hard kill leaves the lock:
    delete it by hand after checking no run is going, then run again to resume (HELD_OUT.md)."""
    lock = verifier_dir(root) / f"held_out_{_check_producer(producer)}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise HeldOutError(f"another held-out {producer} run is going ({lock} exists). If none is, a killed run "
                           "left it: delete it by hand, then run again to resume.") from None
    try:
        os.write(fd, json.dumps({"pid": os.getpid(),
                                 "at": datetime.now(UTC).isoformat(timespec="seconds")}).encode())
        os.close(fd)
        yield lock
    finally:
        lock.unlink(missing_ok=True)


def _read_json(path: Path, what: str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise HeldOutError(f"{what} {path} is unreadable ({e}); refusing (fail closed).") from e
    if not isinstance(data, dict):
        raise HeldOutError(f"{what} {path} is not a JSON object; refusing (fail closed).")
    return data


def _write_new(path: Path, obj: dict, what: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as fh:          # two processes cannot both write it
            fh.write(json.dumps(obj, indent=2) + "\n")
    except FileExistsError:
        raise HeldOutError(f"{path} appeared while claiming ({what}); another held-out run started. Refusing.") from None


def claim(producer: str, out_dir: Path | str, ticket, *, log=print) -> dict:
    """Run once (rule 7.5; module docstring, step 3). Call under `held_out_lock(producer)`, after the freeze
    check. Returns the claim entry (its `started_at` goes into the summaries)."""
    marker = marker_path(producer)
    out = Path(out_dir)
    mpath = out / FOLDER_MANIFEST
    want = {"producer": producer, "folder": out.name, "freeze_record_sha256": ticket.freeze_record_sha256,
            "verifier_version": VERIFIER_VERSION, "n_cases": len(ticket.case_ids),
            "cases_sha256": cases_sha256(ticket.case_ids)}
    if marker.exists():                                          # resume only
        old = _read_json(marker, "held-out marker")
        if old.get("folder") != out.name:
            raise HeldOutError(f"a held-out {producer} run already exists ({old.get('folder')}, {marker_rel(marker)}); "
                               "the held-out set runs once (rule 7.5). Complete that folder instead of starting another.")
        for k in ("freeze_record_sha256", "cases_sha256", "verifier_version"):
            if old.get(k) != want[k]:
                raise HeldOutError(f"{k} differs from the one this held-out {producer} run started under "
                                   f"({old.get(k)!r} -> {want[k]!r}); refusing.")
        if not mpath.is_file():
            raise HeldOutError(f"{marker_rel(marker)} claims folder {out.name}, but {mpath} does not exist here; the "
                               "held-out set runs once (rule 7.5), so it is not started again. Resume on the machine "
                               "that holds the folder.")
        if _read_json(mpath, "held-out folder manifest").get("freeze_record_sha256") != old["freeze_record_sha256"]:
            raise HeldOutError(f"{out.name}'s manifest is not under the marker's freeze record; refusing.")
        if not marker_committed(marker):
            raise HeldOutError(f"commit {marker_rel(marker)} (unchanged) before resuming (rule 7.5); refusing.")
        return old
    if mpath.is_file():                                          # a crash between manifest and marker: claim it now
        m = _read_json(mpath, "held-out folder manifest")
        if {k: m.get(k) for k in want} != want:
            raise HeldOutError(f"{mpath} was written by another held-out run (producer, freeze record or cases "
                               "differ); refusing.")
        entry = {**want, "started_at": m.get("started_at")}
    else:
        if out.exists() and any(out.iterdir()):
            raise HeldOutError(f"{out} already holds files but no held-out manifest; refusing (fail closed).")
        entry = {**want, "started_at": datetime.now(UTC).isoformat(timespec="seconds")}
        _write_new(mpath, entry, "folder manifest")              # 1. the folder's manifest
    _write_new(marker, entry, "marker")                          # 2. straight after it, the marker
    log(f"Held-out {producer} run claimed: commit {marker_rel(marker)} now (rule 7.5), so no clone can start another. "
        "A resume needs it committed.")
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
