"""Sealed-data guard for the evaluation harness (CLAUDE.md rule 7.1; owner Sonika).

The harness refuses **any `splits/test*` file or folder** (every name under `splits/` that starts with
"test", whatever follows, case-insensitively) and anything under `data/sealed/`, with or without
`final_test=True`. The prefix rule is deliberately wide: it also refuses names such as `test.csv.txt` or
`test_labels.csv`, because a copy or a variant of the sealed split is as sealed as the original. It fails closed, like src/opspilot/agent/guards.py:

* the flag must be the boolean `True` (no truthy strings or numbers);
* paths are resolved through symlinks, `..` and case differences before they are compared, and
  hard links are caught with `samefile`;
* a path that cannot be resolved is refused, not allowed;
* if the project root cannot be located (no `splits/` directory beside the sealed locations), every
  check refuses.

No flag opens sealed material here. `final_test=True` only lifts the dev-only content checks for
non-sealed inputs at Stage 3; the sealed labels are read only by `opspilot.eval.sealed.load_sealed_test_labels`,
which reads the bytes itself and accepts them only if their hash matches the split manifest (after the M2
freeze check and the run-once ledger).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .errors import SealedAccessError

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _norm(path: str | os.PathLike) -> str:
    """Resolved (symlinks, '..') and case-folded, so macOS/Windows case variants compare equal.
    Case-folding also blocks 'Test.csv' on a case-sensitive disk, which is the safe direction."""
    return os.path.normcase(os.path.realpath(os.fspath(path))).casefold()


TEST_PREFIX = "test"      # any entry of splits/ whose name starts with this is sealed (compared case-folded)


@dataclass(frozen=True)
class SealedPaths:
    """Where the sealed material lives, relative to one project root."""

    root: Path = PROJECT_ROOT

    @property
    def files(self) -> tuple[Path, ...]:
        """The one named sealed file. Anything else under splits/ named test* is covered by `splits_dir`
        and TEST_PREFIX (see `is_sealed`)."""
        return (self.root / "splits" / "test.csv",)

    @property
    def splits_dir(self) -> Path:
        return self.root / "splits"

    def test_entries(self) -> list[Path]:
        """The entries of splits/ whose name starts with TEST_PREFIX (a directory listing: names only;
        nothing is opened). Used to catch a hard link to one of them."""
        return [p for p in sorted(self.splits_dir.iterdir()) if p.name.casefold().startswith(TEST_PREFIX)]

    @property
    def dirs(self) -> tuple[Path, ...]:
        return (self.root / "data" / "sealed",)

    def root_is_sane(self) -> bool:
        return (self.root / "splits").is_dir()


def is_sealed(path: str | os.PathLike, sealed: SealedPaths | None = None) -> bool:
    """True if `path` is, or is inside, sealed material. Raises SealedAccessError if the path
    cannot be classified."""
    sealed = sealed or SealedPaths()
    if not sealed.root_is_sane():
        raise SealedAccessError(
            f"cannot locate the project's splits/ directory under {sealed.root}; refusing (fail closed).")
    try:
        target = _norm(path)
        target_exists = os.path.exists(path)
    except (OSError, ValueError, TypeError) as e:
        raise SealedAccessError(f"cannot resolve {path!r} ({e}); refusing (fail closed).") from e

    for f in sealed.files:
        if target == _norm(f):
            return True
    splits = _norm(sealed.splits_dir).rstrip(os.sep) + os.sep
    if target.startswith(splits) and target[len(splits):].split(os.sep, 1)[0].startswith(TEST_PREFIX):
        return True          # splits/test*, a file or a folder (and anything inside it)
    if target_exists:        # hard links, bind mounts: compare with every existing splits/test* file
        try:
            for f in sealed.test_entries():
                if f.is_file() and os.path.samefile(path, f):
                    return True
        except OSError as e:
            raise SealedAccessError(f"cannot compare {path!r} with the splits/test* files ({e}); refusing.") from e
    for d in sealed.dirs:
        dn = _norm(d)
        if target == dn or target.startswith(dn.rstrip(os.sep) + os.sep):
            return True
    return False


def assert_not_sealed(path: str | os.PathLike, *, final_test: bool = False,
                      sealed: SealedPaths | None = None) -> Path:
    """Return `path` as a Path if it may be read; raise SealedAccessError otherwise.

    A sealed path is refused whatever the flag says. `final_test=True` no longer unlocks it: the only way
    to the sealed labels is `opspilot.eval.sealed.load_sealed_test_labels` (hash check, M2 freeze check,
    run-once ledger). The flag is still accepted (it must be a bool) because, at Stage 3, it lifts the
    dev-cases-only content checks for non-sealed inputs such as test-run records."""
    if final_test is not True and final_test is not False:
        raise SealedAccessError(f"final_test must be the boolean True or False, got {final_test!r}.")
    if is_sealed(path, sealed):
        if final_test is True:
            raise SealedAccessError(
                f"{path} is sealed (a splits/test* file or data/sealed/) and cannot be opened directly, even "
                "with final_test=True. The only way in is opspilot.eval.sealed.load_sealed_test_labels "
                "(hash check, M2 freeze check, run-once ledger); test case IDs are the keys it returns.")
        raise SealedAccessError(
            f"{path} is sealed (a splits/test* file or data/sealed/). It is read only through "
            "opspilot.eval.sealed.load_sealed_test_labels, once, at Stage 3 (CLAUDE.md rule 7.1).")
    return Path(path)


def open_text(path: str | os.PathLike, *, final_test: bool = False,
              sealed: SealedPaths | None = None, encoding: str = "utf-8", newline: str | None = None):
    """open() for reading text, behind the guard. The only way harness code opens an input file. Sealed
    paths are always refused (see `assert_not_sealed`)."""
    p = assert_not_sealed(path, final_test=final_test, sealed=sealed)
    return open(p, "r", encoding=encoding, newline=newline)
