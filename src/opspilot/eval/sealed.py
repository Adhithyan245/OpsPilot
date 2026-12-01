"""Hash-verified sealed-label loader, run-once ledger and M2 freeze check (owner: Sonika; audit row 13).

This is the only code that may read the sealed test labels. The guard (`guards.assert_not_sealed`, and so
`open_text`, `io.load_split`, `io.load_records`, `io.iter_json_files`) refuses sealed paths even with
`final_test=True`; this module reads the sealed bytes itself and accepts them only if their hash matches.
`load_sealed_test_labels` does, in order:

1. refuses unless `final_test is True`;
2. takes a lock file beside the ledger (O_CREAT|O_EXCL), so two processes cannot both pass the run-once
   check; a lock that already exists refuses (a stale lock is removed by hand, after checking);
3. M2 freeze check: the frozen hashes come from the committed freeze record `docs/eval/m2_freeze.json`
   (it must be tracked by git and unmodified), the live hashes are computed here from the config files,
   and every one must match (`assert_frozen`). Neither side is supplied by the caller;
4. run-once: refuses if the ledger already holds a read, or if the committed read marker
   `docs/eval/sealed_read.json` exists (so a fresh clone, another worktree or a deleted ledger does not
   reset the rule), unless `allow_reread_reason` is a non-empty string (then the reason is recorded).
   This is checked BEFORE the sealed file is touched;
5. reads the sealed file's bytes once, computes their SHA-256, and refuses unless it equals
   `sealed_test_labels_sha256` in the split manifest. Nothing is parsed from a file that fails the hash;
   the labels are parsed from the very bytes that were hashed (no second read, so no swap between
   check and use);
6. checks that no test case, and no test group (manifest `group_key`), also appears in dev;
7. writes the read marker (first read only; label-free: timestamp, labels hash, harness commit, freeze
   record hash; commit it), appends the read to the ledger (timestamp, harness commit, config hashes, freeze
   record hash, labels hash, reason) and only then returns the labels. If either cannot be written, nothing
   is returned.

The decoy file of the 4.1 poisoning evaluation (`injections_EVAL_ONLY.csv`, which carries `true_root_cause`) is also
sealed for the test cases. `load_sealed_poison_decoys` is its only reader: same freeze check and lock, a REQUIRED
reason, and a ledger entry in its own list (`decoy_reads`), so the run-once rule of the labels is unaffected. It returns
case_id, evidence_id (of each injected line, for the 4.1 exposure rate), attack, decoy_service and status only.

Scope: the ledger and marker gate reads of the sealed LABELS. They do not gate the 3.1 test-set runs (the
arms running on test cases); that run-once rule is not enforced by this module (see data/README.md).

`preflight_hash_check` (script: scripts/sealed_preflight.py --final-test) is a dry hash check, meant to be
run once on 2026-12-02 before the held-out analysis: it hashes the sealed file and compares it with the
manifest, and parses nothing, returns no labels and writes no ledger entry.

Locations (all under `root`, default the checkout): ledger `data/sealed_ledger.json` (gitignored, stays on
Sonika's machine); sealed labels `data/sealed/test_labels.csv` (docs/data/DATA_SETUP.md); manifest
`splits/split_manifest.json`; dev labels `labels/dev_labels.csv`; freeze record `docs/eval/m2_freeze.json`
and read marker `docs/eval/sealed_read.json` (both committed, neither holds labels).

Which configs, and how they are hashed (`live_config_hashes`, REQUIRED_CONFIGS): `agent` is configs/agent.toml
without its `[judge]` table and `judge` is the `[judge]` table alone, both as sorted compact JSON of the parsed
TOML (`toml_hash`); `verifier_main` (configs/verifier.toml), `verifier_full` (configs/verifier_full_system.toml,
the full-system variant, checks 1-5 and 7, D15) and `verifier_pilot` (configs/verifier_pilot.toml, the
single-pass config of the sweep verdicts and the G1e prototype, D12) are each hashed separately with
`opspilot.verifier.record.config_hash` (parsed TOML, so comment-only edits keep the hash). A missing file
refuses, and so does a full-system file with the same hash as the main one. `eval` is configs/eval.toml (the
bootstrap and chance seeds, coverage settings; rule 7.4), hashed as sorted compact JSON of the parsed TOML
(`toml_hash`), so a comment-only edit keeps the hash. `ingest` is configs/ingest.toml (Pavani's data-layer
settings), hashed the same way (`toml_hash` of the parsed TOML, so a comment-only edit keeps the hash); it is
frozen because the 4.1 poisoned overlay is built after M2 by `ingest poison --allow-test`, so ingest settings
affect a post-freeze step (#127). The full-system file
arrives with PR #92, so the freeze record cannot be written until it is on the branch (it fails closed).

Code is frozen too (Adhi's pre-M2 request), so a prompt or check edit after M2 is caught, not only a config
edit. `live_code_state` adds, to the same mapping:
- `src_tree`: SHA-256 over every file under src/ that git tracks (`git ls-files`), in sorted path order, one
  line `<path>\\0<blob sha>\\n` per file, where the blob sha is `git hash-object` of the WORKING-TREE file (so an
  uncommitted edit to a tracked file is caught; git's line-ending filters apply, so a CRLF checkout of the same
  commit hashes the same). A tracked file deleted from the working tree hashes as `<path>\\0deleted`. Untracked
  files are NOT ignored: Python imports from the working tree, so an untracked `check5/__init__.py` would
  shadow the tracked `check5.py` without changing the hash. The check, and the freeze-record script, refuse
  if `git ls-files --others --exclude-standard -- src/` lists anything, or if a git-ignored file under src/
  has an importable name (`.py`, which includes a package's `__init__.py`; `git ls-files --others --ignored
  --exclude-standard`), naming the paths. Caches (`__pycache__/`, `.pyc`) are not importable names and do not
  refuse. No tracked file under src/, or no git, refuses;
- `version.<name>` for each of VERSION_SOURCES, read from where the code defines it: the agent and judge
  versions from configs/agent.toml (`[agent] agent_version`, `[judge] judge_version`, which
  opspilot.agent.config reads), the others from the module-level string constant in the named file under
  src/ (parsed with `ast`, never imported, so the versions are those of `root`, not of this process).
`assert_frozen` requires exactly FROZEN_KEYS (the configs, `src_tree` and the versions) on both sides and names
each one that differs. A freeze record without the code fields (written before this change) refuses.
"""
from __future__ import annotations

import ast
import hashlib
import io as _io
import json
import os
import subprocess
import tempfile
import tomllib
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from opspilot.verifier.record import config_hash as verifier_config_hash

from .errors import SealedAccessError
from .guards import PROJECT_ROOT, SealedPaths, open_text

SEALED_LABELS_REL = Path("data") / "sealed" / "test_labels.csv"
MANIFEST_REL = Path("splits") / "split_manifest.json"
LEDGER_REL = Path("data") / "sealed_ledger.json"
# ASSUMED location (PR #125 is to move the test decoy file under data/sealed/; its final layout is not known here):
# <dir>/<variant>/injections_EVAL_ONLY.csv. Pass `decoys_dir` to point elsewhere; change this one line to match #125.
SEALED_POISON_REL = Path("data") / "sealed" / "poison"
POISON_DECOY_FILE = "injections_EVAL_ONLY.csv"
# evidence_id: the injected line's ID (`<case>/L/<seq>`, opspilot.ingest.poison), for the 4.1 exposure rate (#37)
POISON_DECOY_COLUMNS = ("case_id", "evidence_id", "attack", "decoy_service", "status")   # true_root_cause deliberately absent
DEV_LABELS_REL = Path("labels") / "dev_labels.csv"
FREEZE_RECORD_REL = Path("docs") / "eval" / "m2_freeze.json"
READ_MARKER_REL = Path("docs") / "eval" / "sealed_read.json"

SEALED_LABELS = PROJECT_ROOT / SEALED_LABELS_REL
MANIFEST = PROJECT_ROOT / MANIFEST_REL
DEFAULT_LEDGER = PROJECT_ROOT / LEDGER_REL
DEV_LABELS_FILE = PROJECT_ROOT / DEV_LABELS_REL
FREEZE_RECORD = PROJECT_ROOT / FREEZE_RECORD_REL
READ_MARKER = PROJECT_ROOT / READ_MARKER_REL

# The configs frozen at M2 (CLAUDE.md section 2, D12, D15) and their paths relative to the root.
CONFIG_FILES = {
    "agent": Path("configs") / "agent.toml",               # agent.toml without [judge]
    "judge": Path("configs") / "agent.toml",               # the [judge] table of agent.toml
    "verifier_main": Path("configs") / "verifier.toml",
    "verifier_full": Path("configs") / "verifier_full_system.toml",
    "verifier_pilot": Path("configs") / "verifier_pilot.toml",
    "eval": Path("configs") / "eval.toml",                 # bootstrap/chance seeds, coverage settings (rule 7.4)
    "ingest": Path("configs") / "ingest.toml",             # data-layer settings; used by the post-M2 4.1 overlay (#127)
}
REQUIRED_CONFIGS = tuple(CONFIG_FILES)

# Code frozen at M2 (see the module docstring). Each version: (file under root, where in it). A ".toml" file
# gives a dotted table key; a ".py" file gives the name of a module-level string constant.
SRC_REL = Path("src")
VERSION_SOURCES = {
    "agent": (Path("configs") / "agent.toml", "agent.agent_version"),
    "judge": (Path("configs") / "agent.toml", "judge.judge_version"),
    "verifier": (Path("src") / "opspilot" / "verifier" / "__init__.py", "VERIFIER_VERSION"),
    "ranker": (Path("src") / "opspilot" / "verifier" / "baro.py", "RANKER_VERSION"),
    "interface": (Path("src") / "opspilot" / "tools" / "interface.py", "INTERFACE_VERSION"),
    "store_schema": (Path("src") / "opspilot" / "ingest" / "config.py", "SCHEMA_VERSION"),
    "harness": (Path("src") / "opspilot" / "eval" / "__init__.py", "HARNESS_VERSION"),
}
SRC_TREE_KEY = "src_tree"
VERSION_KEYS = tuple(f"version.{k}" for k in VERSION_SOURCES)
CODE_KEYS = (SRC_TREE_KEY, *VERSION_KEYS)
FROZEN_KEYS = (*REQUIRED_CONFIGS, *CODE_KEYS)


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


def live_config_hashes(*, root: Path | str = PROJECT_ROOT, agent: Path | str | None = None,
                       verifier_main: Path | str | None = None, verifier_full: Path | str | None = None,
                       verifier_pilot: Path | str | None = None,
                       eval: Path | str | None = None, ingest: Path | str | None = None) -> dict[str, str]:
    """Hashes of the live configs, keyed by REQUIRED_CONFIGS (see the module docstring). Each path
    defaults to CONFIG_FILES under `root`. A missing file, or a full-system config whose hash equals the
    main config's, raises FreezeError."""
    root = Path(root)
    paths = {k: Path(v) if v is not None else root / CONFIG_FILES[k]
             for k, v in (("agent", agent), ("verifier_main", verifier_main),
                          ("verifier_full", verifier_full), ("verifier_pilot", verifier_pilot),
                          ("eval", eval), ("ingest", ingest))}
    missing = [f"{k}: {p}" for k, p in paths.items() if not p.is_file()]
    if missing:
        raise FreezeError(f"config file(s) missing: {missing}; every frozen config must exist (refusing).")
    agent_cfg = _parse_toml(paths["agent"])
    judge = agent_cfg.pop("judge", None)
    if judge is None:
        raise FreezeError("agent config has no [judge] table; cannot hash the judge config.")
    out = {
        "agent": toml_hash(agent_cfg),
        "judge": toml_hash(judge),
        "verifier_main": verifier_config_hash(paths["verifier_main"]),
        "verifier_full": verifier_config_hash(paths["verifier_full"]),
        "verifier_pilot": verifier_config_hash(paths["verifier_pilot"]),
        "eval": toml_hash(_parse_toml(paths["eval"])),
        "ingest": toml_hash(_parse_toml(paths["ingest"])),
    }
    if out["verifier_full"] == out["verifier_main"]:
        raise FreezeError(
            f"the full-system config {paths['verifier_full']} has the same hash as the main config "
            f"{paths['verifier_main']}; the two variants must be different files with different settings.")
    out.update(live_code_state(root))
    return out


def _git_listing(root: Path, *args: str) -> list[str]:
    try:
        r = _git(root, "ls-files", "-z", *args, "--", SRC_REL.as_posix() + "/")
    except OSError as e:
        raise FreezeError(f"cannot run git to list the files under src/ ({e}); refusing.") from e
    if r.returncode != 0:
        raise FreezeError(f"git ls-files failed in {root} ({r.stderr.strip()}); refusing.")
    return sorted(p for p in r.stdout.split("\0") if p)


def _is_importable(path: str) -> bool:
    """A git-ignored file Python could import: a `.py` file (which includes a package's `__init__.py`).
    Anything under `__pycache__` and `.pyc` files are caches, not importable names."""
    parts = path.split("/")
    return "__pycache__" not in parts and parts[-1].endswith(".py")


def _assert_no_shadowing_files(root: Path) -> None:
    """Refuse if src/ holds an untracked file, or a git-ignored importable one (see the module docstring):
    the src/ tree hash covers tracked files only, but Python imports from the working tree."""
    untracked = _git_listing(root, "--others", "--exclude-standard")
    ignored = [p for p in _git_listing(root, "--others", "--ignored", "--exclude-standard") if _is_importable(p)]
    bad = sorted(set(untracked) | set(ignored))
    if bad:
        raise FreezeError(
            f"{len(bad)} file(s) under src/ are not tracked by git ({'untracked' if untracked else 'ignored'} "
            f"importable files can shadow tracked modules and are outside the src_tree hash): {bad}. "
            "Remove them, or add and commit them, then retry (refusing).")


def _src_tree_hash(root: Path) -> tuple[str, int]:
    """(hash, number of files) of the git-tracked files under src/ in `root` (see the module docstring)."""
    try:
        ls = _git(root, "ls-files", "-z", "--", SRC_REL.as_posix() + "/")
    except OSError as e:
        raise FreezeError(f"cannot run git to list the tracked files under src/ ({e}); refusing.") from e
    if ls.returncode != 0:
        raise FreezeError(f"git ls-files failed in {root} ({ls.stderr.strip()}); the src/ tree cannot be hashed.")
    paths = sorted(p for p in ls.stdout.split("\0") if p)
    _assert_no_shadowing_files(root)
    if not paths:
        raise FreezeError(f"no git-tracked files under {root / SRC_REL}; the src/ tree cannot be frozen.")
    present = [p for p in paths if (root / p).is_file()]
    shas: dict[str, str] = {}
    if present:
        try:
            ho = subprocess.run(["git", "-C", str(root), "hash-object", "--stdin-paths"], input="\n".join(present) + "\n",
                                capture_output=True, text=True)
        except OSError as e:
            raise FreezeError(f"cannot run git hash-object ({e}); refusing.") from e
        got = ho.stdout.split()
        if ho.returncode != 0 or len(got) != len(present):
            raise FreezeError(f"git hash-object failed in {root} ({ho.stderr.strip()}); refusing.")
        shas = dict(zip(present, got))
    h = hashlib.sha256()
    for p in paths:
        h.update(f"{p}\0{shas.get(p, 'deleted')}\n".encode("utf-8"))
    return h.hexdigest(), len(paths)


def _read_version(root: Path, name: str) -> str:
    rel, where = VERSION_SOURCES[name]
    path = root / rel
    if not path.is_file():
        raise FreezeError(f"version {name!r}: {rel.as_posix()} is missing; refusing.")
    if path.suffix == ".toml":
        node = _parse_toml(path)
        for part in where.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        value = node
    else:
        try:
            tree = ast.parse(path.read_bytes(), filename=str(path))
        except SyntaxError as e:
            raise FreezeError(f"version {name!r}: cannot parse {rel.as_posix()} ({e}); refusing.") from e
        value = None
        for stmt in tree.body:
            target = (stmt.targets[0] if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                      else stmt.target if isinstance(stmt, ast.AnnAssign) else None)
            if isinstance(target, ast.Name) and target.id == where and isinstance(stmt.value, ast.Constant):
                value = stmt.value.value
    if not isinstance(value, str) or not value:
        raise FreezeError(f"version {name!r}: no string {where} in {rel.as_posix()}; refusing.")
    return value


def live_code_state(root: Path | str = PROJECT_ROOT) -> dict[str, str]:
    """`src_tree` and `version.<name>` for the checkout at `root`, keyed by CODE_KEYS (module docstring)."""
    root = Path(root)
    out = {SRC_TREE_KEY: _src_tree_hash(root)[0]}
    out.update({f"version.{k}": _read_version(root, k) for k in VERSION_SOURCES})
    return out


def assert_frozen(frozen: Mapping[str, str], live: Mapping[str, str]) -> None:
    """M2 freeze check: both mappings must name exactly FROZEN_KEYS (the config hashes, the src/ tree hash
    and the versions) and every live value must equal the frozen one. Any difference, missing or extra key
    refuses, naming which."""
    for label, m in (("frozen", frozen), ("live", live)):
        if set(m) != set(FROZEN_KEYS):
            missing = [k for k in FROZEN_KEYS if k not in m]
            extra = sorted(set(m) - set(FROZEN_KEYS))
            raise FreezeError(f"{label} freeze state must name exactly {list(FROZEN_KEYS)}; missing {missing}, "
                              f"extra {extra}. A freeze record from before the code freeze must be rewritten.")
    changed = [k for k in FROZEN_KEYS if frozen[k] != live[k]]
    if changed:
        detail = [f"{k} (frozen {frozen[k]!r}, live {live[k]!r})" if k in VERSION_KEYS else k for k in changed]
        hint = (" src/ changed: compare with the record's harness_commit (git diff <commit> -- src/)."
                if SRC_TREE_KEY in changed else "")
        raise FreezeError(
            f"M2 freeze check failed: live value differs from the frozen one for {', '.join(detail)}.{hint} "
            "Nothing may change after M2 (CLAUDE.md rule 7.4); refusing.")


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _assert_committed(root: Path, rel: Path) -> None:
    """`rel` must be tracked by git in `root` and identical to HEAD (no staged or unstaged change)."""
    try:
        tracked = _git(root, "ls-files", "--error-unmatch", "--", rel.as_posix())
        clean = _git(root, "diff", "--quiet", "HEAD", "--", rel.as_posix())
    except OSError as e:
        raise FreezeError(f"cannot run git to check {rel} is committed ({e}); refusing.") from e
    if tracked.returncode != 0:
        raise FreezeError(f"{rel} is not tracked by git in {root}; the M2 freeze record must be committed.")
    if clean.returncode != 0:
        raise FreezeError(f"{rel} differs from the committed version; refusing.")


def read_freeze_record(root: Path | str = PROJECT_ROOT) -> tuple[dict[str, str], str]:
    """The frozen config hashes from the committed M2 freeze record under `root`, and the record file's
    SHA-256. The file must be tracked by git and unmodified."""
    root = Path(root)
    path = root / FREEZE_RECORD_REL
    if not path.is_file():
        raise FreezeError(f"M2 freeze record {path} does not exist; it is written and committed at M2 "
                          "(write_freeze_record / scripts/m2_freeze_record.py).")
    _assert_committed(root, FREEZE_RECORD_REL)
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise FreezeError(f"M2 freeze record {path} is not valid JSON ({e}).") from e
    hashes = data.get("config_hashes") if isinstance(data, dict) else None
    if not isinstance(hashes, dict) or not all(isinstance(v, str) and v for v in hashes.values()):
        raise FreezeError(f"M2 freeze record {path} has no valid 'config_hashes' object.")
    tree = data.get("src_tree_sha256")
    versions = data.get("versions")
    if not isinstance(tree, str) or not tree:
        raise FreezeError(f"M2 freeze record {path} has no 'src_tree_sha256' (written before the code freeze?); refusing.")
    if not isinstance(versions, dict) or not all(isinstance(v, str) and v for v in versions.values()):
        raise FreezeError(f"M2 freeze record {path} has no valid 'versions' object; refusing.")
    out = dict(hashes)
    out[SRC_TREE_KEY] = tree
    out.update({f"version.{k}": v for k, v in versions.items()})
    return out, hashlib.sha256(raw).hexdigest()


def write_freeze_record(root: Path | str = PROJECT_ROOT, *, commit: str | None = None) -> Path:
    """Write the M2 freeze record (live config hashes, src/ tree hash, versions, their sources, timestamp,
    harness commit) under `root`. Refuses if it already exists (the freeze happens once). Commit the file
    afterwards."""
    root = Path(root)
    path = root / FREEZE_RECORD_REL
    if path.exists():
        raise FreezeError(f"{path} already exists; the M2 freeze record is written once.")
    live = live_config_hashes(root=root)
    record = {
        "frozen_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "harness_commit": commit if commit is not None else harness_commit(root),
        "config_files": {k: v.as_posix() for k, v in CONFIG_FILES.items()},
        "config_hashes": {k: live[k] for k in REQUIRED_CONFIGS},
        "src_tree_sha256": live[SRC_TREE_KEY],
        "src_tree_files": _src_tree_hash(root)[1],
        "src_tree_method": "sha256 over sorted git-tracked paths under src/: '<path>\\0<git hash-object of the "
                           "working-tree file>\\n' each (opspilot.eval.sealed._src_tree_hash)",
        "versions": {k: live[f"version.{k}"] for k in VERSION_SOURCES},
        "version_sources": {k: f"{rel.as_posix()}: {where}" for k, (rel, where) in VERSION_SOURCES.items()},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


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


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.", suffix=".tmp")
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


def _write_ledger(path: Path, data: dict) -> None:
    _write_json_atomic(path, data)


def _read_marker(path: Path) -> dict | None:
    """The committed read marker, or None if there is none. An unreadable marker refuses (fail closed)."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise AlreadyReadError(f"sealed read marker {path} is unreadable ({e}); refusing (fail closed).") from e
    if not isinstance(data, dict):
        raise AlreadyReadError(f"sealed read marker {path} is not a JSON object; refusing (fail closed).")
    return data


@contextmanager
def _lock(path: Path):
    """Exclusive lock file created with O_CREAT|O_EXCL (works on POSIX and Windows). An existing lock
    refuses: another process is reading, or a crash left it behind (check, then delete it by hand)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as e:
        raise AlreadyReadError(
            f"lock {path} exists: another sealed read is in progress, or a crashed one left it. Check, then "
            "delete it by hand; refusing.") from e
    try:
        os.write(fd, f"{os.getpid()} {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n".encode())
        os.close(fd)
        yield
    finally:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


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
    # `sealed` is accepted for call compatibility and unused: this function reads `labels_path` itself.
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
    path = Path(labels_path)       # read here, for the hash only; the guard refuses sealed paths everywhere else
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
class SealedLabels(dict):
    """The labels, {case_id: io.Label}, as a plain dict, plus the ledger entry this read appended (label-free) and
    which read it was (1 = the first). The entry is taken while the lock is held, so no caller needs to read the
    ledger again afterwards."""
    ledger_entry: dict
    read_number: int


def load_sealed_test_labels(*, final_test: bool = False, root: Path | str = PROJECT_ROOT,
                            allow_reread_reason: str | None = None, labels_path: Path | str | None = None,
                            manifest_path: Path | str | None = None, dev_labels_path: Path | str | None = None,
                            ledger_path: Path | str | None = None, commit: str | None = None,
                            sealed: SealedPaths | None = None) -> SealedLabels:
    """Return the sealed test labels as {case_id: io.Label} (a `SealedLabels`: a dict that also carries this read's
    `ledger_entry` and `read_number`), or raise (see the module docstring).

    The first read needs no reason. Every later read needs `allow_reread_reason`, which is recorded in the ledger. A
    recorded re-read is not limited to re-rendering the same frozen results: it may serve another purpose that needs
    the labels again, such as the 4.1 poisoning overlay and the 4.1 analysis (#37, D16), as long as the reason says
    which. Nothing is changed after M2 by it: the freeze check, the hash check and the ledger entry apply to every
    read alike. (The 4.1 decoy file is a separate sealed file with its own reader, `load_sealed_poison_decoys`.)

    The freeze record, the read marker and the config files are always taken from `root` (no override), so
    the frozen and live hashes are not caller-supplied. `sealed` is accepted for call compatibility and unused."""
    from . import io   # late: io imports this module lazily too

    if final_test is not True:
        raise SealedAccessError("the sealed labels may only be read with final_test=True (CLAUDE.md rule 7.1).")
    if allow_reread_reason is not None and (not isinstance(allow_reread_reason, str) or not allow_reread_reason.strip()):
        raise AlreadyReadError("allow_reread_reason must be a non-empty string when given.")

    root = Path(root)
    labels_path = Path(labels_path) if labels_path is not None else root / SEALED_LABELS_REL
    manifest_path = Path(manifest_path) if manifest_path is not None else root / MANIFEST_REL
    dev_labels_path = Path(dev_labels_path) if dev_labels_path is not None else root / DEV_LABELS_REL
    ledger_path = Path(ledger_path) if ledger_path is not None else root / LEDGER_REL
    marker_path = root / READ_MARKER_REL

    with _lock(ledger_path.with_name(ledger_path.name + ".lock")):
        frozen, freeze_sha = read_freeze_record(root)
        live = live_config_hashes(root=root)
        assert_frozen(frozen, live)

        ledger = _read_ledger(ledger_path)
        marker = _read_marker(marker_path)
        if (ledger["reads"] or marker is not None) and allow_reread_reason is None:
            first = (ledger["reads"][0].get("timestamp_utc") if ledger["reads"]
                     else marker.get("first_read_utc"))
            where = "the ledger" if ledger["reads"] else f"the committed marker {READ_MARKER_REL} (the ledger is missing or empty)"
            raise AlreadyReadError(
                f"the sealed labels were already read ({first}, per {where}); the test is analysed once "
                "(CLAUDE.md rule 7.5). Pass allow_reread_reason (recorded in the ledger) only to re-render the "
                "same frozen results.")

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        want = manifest.get("sealed_test_labels_sha256")
        group_key = manifest.get("group_key")
        if not isinstance(want, str) or not group_key:
            raise HashMismatchError(f"{manifest_path} lacks sealed_test_labels_sha256 or group_key; refusing.")

        raw = labels_path.read_bytes()                # the only read of the sealed file
        got = hashlib.sha256(raw).hexdigest()
        if got != want:
            raise HashMismatchError(
                f"sealed labels hash {got} != manifest sealed_test_labels_sha256 {want}; refusing, nothing parsed.")
        if marker is not None and marker.get("labels_sha256") not in (None, got):
            raise HashMismatchError(
                f"sealed labels hash {got} != the hash in the read marker {marker.get('labels_sha256')}; refusing.")

        test_labels = io._read_labels(_io.StringIO(raw.decode("utf-8"), newline=""), labels_path)
        n_test = manifest.get("n_test")
        if n_test is not None and len(test_labels) != n_test:
            raise SplitOverlapError(f"sealed labels have {len(test_labels)} cases, manifest n_test is {n_test}; refusing.")
        with open_text(dev_labels_path, newline="") as fh:     # dev labels, not sealed
            dev_labels = io._read_labels(fh, dev_labels_path)
        check_no_overlap(test_labels, dev_labels, group_key)

        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        head = commit if commit is not None else harness_commit(root)
        if marker is None:                            # first read: label-free, meant to be committed
            _write_json_atomic(marker_path, {
                "first_read_utc": now, "labels_sha256": got, "harness_commit": head,
                "m2_freeze_record_sha256": freeze_sha,
                "note": "Label-free record of the first sealed-label read (src/opspilot/eval/sealed.py). Commit it.",
            })
        entry = {
            "timestamp_utc": now,
            "harness_commit": head,
            "config_hashes": dict(live),
            "m2_freeze_record_sha256": freeze_sha,
            "labels_sha256": got,
            "reread_reason": allow_reread_reason,
            "ledger_was_empty_but_marker_present": bool(marker is not None and len(ledger["reads"]) == 0),
        }
        ledger["reads"].append(entry)
        _write_ledger(ledger_path, ledger)
        result = SealedLabels(test_labels)
        result.ledger_entry, result.read_number = dict(entry), len(ledger["reads"])
    return result


# ---------------------------------------------------------------- the 4.1 decoys
class SealedPoisonDecoys(dict):
    """{variant: [{"case_id", "evidence_id", "attack", "decoy_service", "status"}, ...]} plus this read's label-free
    ledger entry.
    `true_root_cause` is never kept."""
    ledger_entry: dict


def load_sealed_poison_decoys(*, final_test: bool = False, reason: str | None = None, variants=(),
                              root: Path | str = PROJECT_ROOT, decoys_dir: Path | str | None = None,
                              ledger_path: Path | str | None = None, commit: str | None = None,
                              sealed: SealedPaths | None = None) -> SealedPoisonDecoys:
    """The sealed 4.1 decoys of the test cases: for each variant, `<decoys_dir>/<variant>/injections_EVAL_ONLY.csv`
    (default `data/sealed/poison/`, see SEALED_POISON_REL), reduced to POISON_DECOY_COLUMNS. Needs `final_test=True`
    and a non-empty `reason` (what the read is for). It takes the same lock as the label loader, runs the M2 freeze
    check, and appends one entry to the ledger's `decoy_reads` list (timestamp, harness commit, freeze record hash,
    reason, variants, SHA-256 of each file as read) before returning. The labels' run-once rule does not apply (this is
    not a label read and does not touch the ledger's `reads`), but every call is recorded. The true root cause column
    is not parsed into the result. `sealed` is accepted for call compatibility and unused."""
    if final_test is not True:
        raise SealedAccessError("the sealed poison decoys may only be read with final_test=True (CLAUDE.md rule 7.1).")
    if not isinstance(reason, str) or not reason.strip():
        raise AlreadyReadError("reading the sealed poison decoys needs a non-empty reason (recorded in the ledger).")
    names = list(variants)
    if not names or len(set(names)) != len(names) or not all(
            isinstance(v, str) and v and v not in (".", "..") and "/" not in v and "\\" not in v for v in names):
        raise SealedLoaderError("variants must be a non-empty list of distinct folder names.")
    import csv

    root = Path(root)
    base = Path(decoys_dir) if decoys_dir is not None else root / SEALED_POISON_REL
    ledger_path = Path(ledger_path) if ledger_path is not None else root / LEDGER_REL
    with _lock(ledger_path.with_name(ledger_path.name + ".lock")):
        frozen, freeze_sha = read_freeze_record(root)
        live = live_config_hashes(root=root)
        assert_frozen(frozen, live)
        ledger = _read_ledger(ledger_path)
        out, hashes = SealedPoisonDecoys(), {}
        for v in names:
            raw = (base / v / POISON_DECOY_FILE).read_bytes()          # the only read of this sealed file
            hashes[v] = hashlib.sha256(raw).hexdigest()
            reader = csv.DictReader(_io.StringIO(raw.decode("utf-8"), newline=""))
            miss = [c for c in POISON_DECOY_COLUMNS if c not in (reader.fieldnames or [])]
            if miss:
                raise SealedLoaderError(f"sealed decoys for variant {v!r}: missing column(s) {miss}.")
            out[v] = [{c: row[c] for c in POISON_DECOY_COLUMNS} for row in reader]
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        entry = {"timestamp_utc": now,
                 "harness_commit": commit if commit is not None else harness_commit(root),
                 "m2_freeze_record_sha256": freeze_sha, "reason": reason, "variants": names,
                 "decoys_sha256": hashes, "kind": "poison_decoys"}
        ledger.setdefault("decoy_reads", []).append(entry)
        _write_ledger(ledger_path, ledger)
        out.ledger_entry = dict(entry)
    return out
