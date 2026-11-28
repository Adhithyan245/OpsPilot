#!/usr/bin/env python
"""Sealed-labels preflight (owner: Sonika). Run ONCE on 2026-12-02, before the held-out analysis.

Hashes data/sealed/test_labels.csv and compares it with `sealed_test_labels_sha256` in
splits/split_manifest.json, and checks the file exists and the manifest is readable. It parses no labels,
prints no label content and writes no ledger entry (the once-only read is untouched). Needs --final-test.
Exit code 0 on a match, 1 otherwise.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opspilot.eval.sealed import MANIFEST, SEALED_LABELS, preflight_hash_check  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--final-test", action="store_true", help="required: acknowledges this touches the sealed file")
    ap.add_argument("--labels", default=SEALED_LABELS)
    ap.add_argument("--manifest", default=MANIFEST)
    a = ap.parse_args(argv)
    if not a.final_test:
        ap.error("--final-test is required")
    res = preflight_hash_check(final_test=True, labels_path=a.labels, manifest_path=a.manifest)
    print(res.message)
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(main())
