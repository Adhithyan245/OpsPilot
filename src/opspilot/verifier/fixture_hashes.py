"""Regenerate the config hash and store schema version in the verifier test fixtures (Sonika's PR #5
follow-up 3; store_schema_version added 2026-11-11).

The hand-made fixtures under tests/fixtures/verifier/ carry
versions.verifier_config_sha256 = config_hash(configs/verifier.toml), and validator rule 10 fails
them after any non-comment change to that config. They also carry store_schema_version (verdict
records under `versions`, agent and judge runs at the top level), which should be the store version
the code expects (opspilot.ingest.config.SCHEMA_VERSION). Run this after editing
configs/verifier.toml or after a store schema bump:

    python -m opspilot.verifier.fixture_hashes           # rewrite stale hashes / store versions in place
    python -m opspilot.verifier.fixture_hashes --check   # list stale files, exit 1 if any

Only those two values are replaced (text substitution on those fields), so the rest of each file,
including its formatting, is left as it is. It does not touch anything else a config change may
need (e.g. the checks[] lists rule 9 compares with [checks]); edit those by hand.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .record import CONFIG_PATH, PROJECT_ROOT, config_hash

FIXTURES_DIR = PROJECT_ROOT / "tests" / "fixtures" / "verifier"
_FIELD = re.compile(r'("verifier_config_sha256"\s*:\s*")([0-9a-fA-F]*)(")')
# Every store_schema_version in the fixtures: verdict records (versions.store_schema_version) and
# agent / judge run records (top level).
_STORE = re.compile(r'("store_schema_version"\s*:\s*")([^"]*)(")')


def _store_version(store_schema_version: str | None) -> str:
    if store_schema_version is not None:
        return store_schema_version
    from opspilot.ingest import config as ingest_config
    return ingest_config.SCHEMA_VERSION


def _stale(text: str, want_hash: str, want_store: str) -> bool:
    return (any(m.group(2) != want_hash for m in _FIELD.finditer(text))
            or any(m.group(2) != want_store for m in _STORE.finditer(text)))


def stale_fixtures(root: Path = FIXTURES_DIR, config_path: Path = CONFIG_PATH,
                   store_schema_version: str | None = None) -> list[Path]:
    """JSON files under root holding a verifier_config_sha256 other than config_hash(config_path), or
    a store_schema_version other than the code's (opspilot.ingest.config.SCHEMA_VERSION by default)."""
    want, store = config_hash(config_path), _store_version(store_schema_version)
    return [p for p in sorted(Path(root).rglob("*.json")) if _stale(p.read_text(encoding="utf-8"), want, store)]


def regenerate(root: Path = FIXTURES_DIR, config_path: Path = CONFIG_PATH,
               store_schema_version: str | None = None) -> list[Path]:
    """Set every verifier_config_sha256 under root to config_hash(config_path) and every
    store_schema_version to the code's store version; return the changed files. Only those two
    values are replaced (text substitution), so the rest of each file keeps its formatting."""
    want, store = config_hash(config_path), _store_version(store_schema_version)
    changed = stale_fixtures(root, config_path, store)
    for p in changed:
        text = p.read_text(encoding="utf-8")
        text = _FIELD.sub(lambda m: m.group(1) + want + m.group(3), text)
        text = _STORE.sub(lambda m: m.group(1) + store + m.group(3), text)
        p.write_text(text, encoding="utf-8")
    return changed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="only report stale files; exit 1 if any")
    ap.add_argument("--config", type=Path, default=CONFIG_PATH, help="config to hash (default: %(default)s)")
    ap.add_argument("--root", type=Path, default=FIXTURES_DIR, help="fixture directory (default: %(default)s)")
    args = ap.parse_args(argv)
    files = stale_fixtures(args.root, args.config) if args.check else regenerate(args.root, args.config)
    verb = "stale" if args.check else "updated"
    for p in files:
        print(f"{verb}: {p}")
    print(f"{len(files)} file(s) {verb}; config hash {config_hash(args.config)}; "
          f"store_schema_version {_store_version(None)}")
    return 1 if (args.check and files) else 0


if __name__ == "__main__":
    sys.exit(main())
