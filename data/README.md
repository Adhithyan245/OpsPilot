# data/

Not tracked by git. Download RCAEval RE2/RE3 here (see task 0.1).
Sealed test labels must never be placed in this repo.

## Sealed ledger (Sonika's machine only)

`data/sealed_ledger.json` records each read of the sealed test labels (timestamp, harness commit, config
hashes, labels SHA-256, re-read reason). It is written by `opspilot.eval.sealed.load_sealed_test_labels`,
is gitignored with the rest of `data/`, and is what makes the held-out test run once (a second read is
refused unless a reason is passed). Sealed labels themselves live in `data/sealed/` (never committed).
The router's multi-case driver does not exist on dev yet; when it is written it must get test labels only
through `io.load_dev_labels(final_test=True, frozen_config_hashes=..., live_config_hashes=...)`.

Preflight: `python scripts/sealed_preflight.py --final-test` (`opspilot.eval.sealed.preflight_hash_check`) hashes
the sealed file and compares it with the manifest, without parsing labels, returning content or writing a
ledger entry. Run it once on 2026-12-02, before the held-out analysis.
