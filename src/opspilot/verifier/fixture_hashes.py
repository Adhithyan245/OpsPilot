"""Regenerate the config hash in the verdict-record test fixtures (Sonika's PR #5 follow-up 3).

The hand-made verdict-record fixtures under tests/fixtures/verifier/ carry
versions.verifier_config_sha256 = config_hash(configs/verifier.toml), and validator rule 10 fails
them after any non-comment change to that config. Run this after editing configs/verifier.toml:

    python -m opspilot.verifier.fixture_hashes           # rewrite stale hashes in place
    python -m opspilot.verifier.fixture_hashes --check   # list stale files, exit 1 if any

Only the hash value is replaced (a text substitution on that one field), so the rest of each file,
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


def stale_fixtures(root: Path = FIXTURES_DIR, config_path: Path = CONFIG_PATH) -> list[Path]:
    """JSON files under root holding a verifier_config_sha256 other than config_hash(config_path)."""
    want = config_hash(config_path)
    return [p for p in sorted(Path(root).rglob("*.json"))
            if any(m.group(2) != want for m in _FIELD.finditer(p.read_text(encoding="utf-8")))]


def regenerate(root: Path = FIXTURES_DIR, config_path: Path = CONFIG_PATH) -> list[Path]:
    """Set every verifier_config_sha256 under root to config_hash(config_path); return changed files."""
    want = config_hash(config_path)
    changed = stale_fixtures(root, config_path)
    for p in changed:
        text = p.read_text(encoding="utf-8")
        p.write_text(_FIELD.sub(lambda m: m.group(1) + want + m.group(3), text), encoding="utf-8")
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
    print(f"{len(files)} file(s) {verb}; config hash {config_hash(args.config)}")
    return 1 if (args.check and files) else 0


if __name__ == "__main__":
    sys.exit(main())
