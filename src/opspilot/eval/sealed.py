"""Hash-verified sealed-label loader, run-once ledger and M2 freeze check (owner: Sonika; audit row 13).

This is the only code that may read the sealed test labels. `load_sealed_test_labels` does, in order:

1. refuses unless `final_test is True`;
2. M2 freeze check: every live config hash must equal its frozen hash (`assert_frozen`);
3. run-once ledger: refuses if the ledger already holds a sealed read, unless `allow_reread_reason` is a
   non-empty string (then the reason is recorded). This is checked BEFORE the sealed file is touched;
4. reads the sealed file's bytes once, computes their SHA-256, and refuses unless it equals
   `sealed_test_labels_sha256` in the split manifest. Nothing is parsed from a file that fails the hash;
   the labels are parsed from the very bytes that were hashed (no second read, so no swap between
   check and use);
5. checks that no test case, and no test group (manifest `group_key`), also appears in dev;
6. appends the read to the ledger (timestamp, harness commit, config hashes, labels hash, reason) and
   only then returns the labels. If the ledger cannot be written, nothing is returned.

`preflight_hash_check` (script: scripts/sealed_preflight.py --final-test) is a dry hash check, meant to be
run once on 2026-12-02 before the held-out analysis: it hashes the sealed file and compares it with the
manifest, and parses nothing, returns no labels and writes no ledger entry.

Ledger location: `data/sealed_ledger.json` (override with `ledger_path`). `data/*` is gitignored, so the
ledger stays on the machine of whoever opened the labels (Sonika); it is never committed. Sealed labels
default to `data/sealed/test_labels.csv` (docs/data/DATA_SETUP.md); the manifest to
`splits/split_manifest.json`. Dev labels for the overlap check default to `labels/dev_labels.csv`.

Which configs, and how they are hashed (`live_config_hashes`): the canonical-TOML hash that
`opspilot.verifier.record.config_hash` uses (sorted compact JSON of the parsed TOML, so comment-only edits
keep the hash). `agent` is configs/agent.toml without its `[judge]` table; `judge` is the `[judge]` table
alone; `verifier_main` is configs/verifier.toml. The full-system variant (checks 1-5 and 7, D15) has no
committed file yet, so its path must be passed explicitly. If the team defines another hash for any of
these at M2, pass those values as `live_config_hashes` instead; the freeze check compares whatever it is given.
"""
from __future__ import annotations

import hashlib
import io as _io
import json
import os
import subprocess
import tempfile
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .errors import SealedAccessError
from .guards import PROJECT_ROOT, SealedPaths, assert_not_sealed, open_text

SEALED_LABELS = PROJECT_ROOT / "data" / "sealed" / "test_labels.csv"
MANIFEST = PROJECT_ROOT / "splits" / "split_manifest.json"
DEFAULT_LEDGER = PROJECT_ROOT / "data" / "sealed_ledger.json"
DEV_LABELS_FILE = PROJECT_ROOT / "labels" / "dev_labels.csv"

# The four configs frozen at M2 (CLAUDE.md section 2, D15): agent, verifier main arm, verifier
# full-system variant, judge.
REQUIRED_CONFIGS = ("agent", "verifier_main", "verifier_full", "judge")


class SealedLoaderError(SealedAccessError):
    """Base: the sealed read was refused. Subclasses say why."""


class HashMismatchError(SealedLoaderError):
    pass


class SplitOverlapError(SealedLoaderError):
    pass


class AlreadyReadError(SealedLoaderError):
    pass


class FreezeError(SealedLoaderError):
    pass


# ---------------------------------------------------------------- config hashes and freeze check
def toml_hash(data: Mapping) -> str:
    """Same canonicalisation as opspilot.verifier.record.config_hash, applied to parsed TOML."""
    canon = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _parse_toml(path) -> dict:
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def live_config_hashes(*, verifier_full: Path | str, root: Path | str = PROJECT_ROOT,
                       agent: Path | str | None = None, verifier_main: Path | str | None = None) -> dict[str, str]:
    """Hashes of the live configs, keyed by REQUIRED_CONFIGS (see the module docstring)."""
    root = Path(root)
    agent_cfg = _parse_toml(agent or root / "configs" / "agent.toml")
    judge = agent_cfg.pop("judge", None)
    if judge is None:
        raise FreezeError("agent config has no [judge] table; cannot hash the judge config.")
    return {
        "agent": toml_hash(agent_cfg),
        "verifier_main": toml_hash(_parse_toml(verifier_main or root / "configs" / "verifier.toml")),
        "verifier_full": toml_hash(_parse_toml(verifier_full)),
        "judge": toml_hash(judge),
    }


def assert_frozen(frozen: Mapping[str, str], live: Mapping[str, str]) -> None:
    """M2 freeze check: both mappings must name exactly REQUIRED_CONFIGS and every live hash must equal
    the frozen one. Any difference, missing or extra key refuses."""
    for label, m in (("frozen", frozen), ("live", live)):
        if set(m) != set(REQUIRED_CONFIGS):
            raise FreezeError(f"{label} config hashes must name exactly {list(REQUIRED_CONFIGS)}, got {sorted(m)}.")
    changed = [k for k in REQUIRED_CONFIGS if frozen[k] != live[k]]
    if changed:
        raise FreezeError(
            "M2 freeze check failed: live config hash differs from the frozen hash for "
            f"{changed}. Nothing may change after M2 (CLAUDE.md rule 7.4); refusing.")


# ---------------------------------------------------------------- ledger
def _read_ledger(path: Path) -> dict:
    if not path.exists():
        return {"reads": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise AlreadyReadError(f"sealed ledger {path} is unreadable ({e}); refusing (fail closed).") from e
    if not isinstance(data, dict) or not isinstance(data.get("reads"), list):
        raise AlreadyReadError(f"sealed ledger {path} has no 'reads' list; refusing (fail closed).")
    return data


def _write_ledger(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".sealed_ledger.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def harness_commit(root: Path | str = PROJECT_ROOT) -> str:
    """`git rev-parse HEAD` of the harness checkout, with '-dirty' if tracked files are modified."""
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return head + ("-dirty" if dirty else "")


# ---------------------------------------------------------------- split checks
def _group_of(row: Mapping, group_key) -> tuple:
    return tuple(row[k] for k in group_key)


def check_no_overlap(test_labels: Mapping, dev_labels: Mapping, group_key) -> None:
    """No case and no group (the manifest's `group_key`) may be in both dev and test."""
    shared_cases = sorted(set(test_labels) & set(dev_labels))
    if shared_cases:
        raise SplitOverlapError(f"{len(shared_cases)} case(s) are in both dev and test (e.g. {shared_cases[:3]}).")
    dev_groups = {_group_of(vars(l), group_key) for l in dev_labels.values()}
    shared_groups = sorted({g for g in (_group_of(vars(l), group_key) for l in test_labels.values())
                            if g in dev_groups})
    if shared_groups:
        raise SplitOverlapError(
            f"{len(shared_groups)} group(s) {list(group_key)} are in both dev and test (e.g. {shared_groups[:3]}).")


# ---------------------------------------------------------------- preflight
@dataclass(frozen=True)
class PreflightResult:
    """Outcome of `preflight_hash_check`. Carries hashes and flags only, never label content."""

    ok: bool
    path_exists: bool
    manifest_readable: bool
    actual_sha256: str | None
    expected_sha256: str | None
    message: str


def preflight_hash_check(*, final_test: bool = False, labels_path: Path | str = SEALED_LABELS,
                         manifest_path: Path | str = MANIFEST, sealed: SealedPaths | None = None) -> PreflightResult:
    """Dry check that the sealed file is the one the manifest names. Meant to be run ONCE on 2026-12-02,
    before the held-out analysis, so a changed or missing file is found early.

    With final_test=True it reads the sealed file's bytes only to compute their SHA-256 and compares that
    with the manifest's `sealed_test_labels_sha256`. It checks that the path exists and the manifest is
    readable. It does not parse the labels, return any label content, check the freeze, or touch the ledger
    (so it does not count as the once-only read). A missing file, unreadable manifest or mismatch is
    reported in the result (ok=False), not raised; final_test not True raises SealedAccessError."""
    if final_test is not True:
        raise SealedAccessError("the sealed preflight needs final_test=True (CLAUDE.md rule 7.1).")
    expected = None
    manifest_ok = False
    try:
        m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        expected = m.get("sealed_test_labels_sha256") if isinstance(m, dict) else None
        manifest_ok = isinstance(expected, str) and bool(expected)
    except (OSError, ValueError):
        pass
    path = assert_not_sealed(labels_path, final_test=True, sealed=sealed)
    exists = path.is_file()
    actual = None
    if exists:
        try:
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            exists = False
    if not manifest_ok:
        msg = f"manifest {manifest_path} is unreadable or has no sealed_test_labels_sha256."
    elif not exists:
        msg = f"sealed labels file {path} does not exist or cannot be read."
    elif actual != expected:
        msg = f"MISMATCH: file hash {actual} != manifest {expected}."
    else:
        msg = f"MATCH: file hash equals the manifest's sealed_test_labels_sha256 ({actual})."
    return PreflightResult(manifest_ok and exists and actual == expected, exists, manifest_ok, actual, expected, msg)


# ---------------------------------------------------------------- the loader
def load_sealed_test_labels(*, final_test: bool = False, frozen_config_hashes: Mapping[str, str],
                            live_config_hashes: Mapping[str, str], allow_reread_reason: str | None = None,
                            labels_path: Path | str = SEALED_LABELS, manifest_path: Path | str = MANIFEST,
                            dev_labels_path: Path | str = DEV_LABELS_FILE, ledger_path: Path | str = DEFAULT_LEDGER,
                            commit: str | None = None, sealed: SealedPaths | None = None) -> dict:
    """Return the sealed test labels as {case_id: io.Label}, or raise (see the module docstring)."""
    from . import io   # late: io imports this module lazily too

    if final_test is not True:
        raise SealedAccessError("the sealed labels may only be read with final_test=True (CLAUDE.md rule 7.1).")
    if allow_reread_reason is not None and (not isinstance(allow_reread_reason, str) or not allow_reread_reason.strip()):
        raise AlreadyReadError("allow_reread_reason must be a non-empty string when given.")

    assert_frozen(frozen_config_hashes, live_config_hashes)

    ledger_path = Path(ledger_path)
    ledger = _read_ledger(ledger_path)
    if ledger["reads"] and allow_reread_reason is None:
        first = ledger["reads"][0].get("timestamp_utc")
        raise AlreadyReadError(
            f"the sealed labels were already read ({first}); the test is analysed once (CLAUDE.md rule 7.5). "
            "Pass allow_reread_reason (recorded in the ledger) only to re-render the same frozen results.")

    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    want = manifest.get("sealed_test_labels_sha256")
    group_key = manifest.get("group_key")
    if not isinstance(want, str) or not group_key:
        raise HashMismatchError(f"{manifest_path} lacks sealed_test_labels_sha256 or group_key; refusing.")

    path = assert_not_sealed(labels_path, final_test=True, sealed=sealed)
    raw = path.read_bytes()                       # the only read of the sealed file
    got = hashlib.sha256(raw).hexdigest()
    if got != want:
        raise HashMismatchError(
            f"sealed labels hash {got} != manifest sealed_test_labels_sha256 {want}; refusing, nothing parsed.")

    test_labels = io._read_labels(_io.StringIO(raw.decode("utf-8"), newline=""), path)
    n_test = manifest.get("n_test")
    if n_test is not None and len(test_labels) != n_test:
        raise SplitOverlapError(f"sealed labels have {len(test_labels)} cases, manifest n_test is {n_test}; refusing.")
    with open_text(dev_labels_path, newline="") as fh:     # dev labels, not sealed
        dev_labels = io._read_labels(fh, dev_labels_path)
    check_no_overlap(test_labels, dev_labels, group_key)

    ledger["reads"].append({
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "harness_commit": commit if commit is not None else harness_commit(),
        "config_hashes": dict(live_config_hashes),
        "labels_sha256": got,
        "reread_reason": allow_reread_reason,
    })
    _write_ledger(ledger_path, ledger)
    return test_labels
