# 12. Reproducibility appendix

Owners: Rohit and Pavani (package, tests, README, replay); Sonika (evaluation hashes and seeds). Status: **outline
with pointers.**

## Outline

1. **Setup.** Python 3.11 or later; `pip install -e ".[dev]"`; `pytest -q`; the git hook setup (CLAUDE.md §9).
2. **Building the evidence store** from the raw data on a clean machine, and how to verify it (DATA_SETUP).
3. **Versions to record.** Store schema, diagnosis schema, verdict-record schema, agent version, model IDs, digests
   and Ollama version (from the run operator's notes), RCAEval 1.12.0, verifier config hash.
   [RESULT: the full list of versions and hashes used in the held-out run; Table 12.1; Rohit and Adhi, Stage 3 run record]
4. **Seeds and hashes.** The split seed, bootstrap, chance, reserved, pilot and failure-mode seeds, and the SHA-256
   of the reserved and pilot files and of the sealed-label file (all in `configs/` and
   [section 4](04_evaluation_design.md)).
5. **Replaying a verdict** from the audit log and stored evidence with no model calls; what must match.
   [RESULT: replay match rate on the held-out verdicts; Table 12.2; Rohit, task 2.4 and 5.1]
6. **Re-running the harness** on dev; why the held-out run cannot be repeated by the team and what a reader with
   the sealed labels would do.
7. **Placeholders.** `python scripts/list_report_placeholders.py` lists what remains unfilled.
8. **Repository map** and owners (CLAUDE.md §3).

## 12.2 Building the evidence store

On a clean machine (docs/data/DATA_SETUP.md):
1. Install the package.
2. Place the RCAEval RE2 and RE3 zips in `data/`.
3. Run `python -m opspilot.ingest ingest --dataset RE2 --workers 3`, then the same with `--dataset RE3` (about
   10 minutes in all). Then run `python -m opspilot.ingest verify-store`, which must print "OK: store matches the
   reference fingerprint exactly." (against the committed `store_fingerprint.json`), and `pytest -q`, which must pass.
4. Regenerate the poisoned-log variant with `python -m opspilot.ingest poison`. It is deterministic (about 2 minutes).

Every tunable value (split ratio, seed, baseline window, entry services, poison settings) is in `configs/ingest.toml`,
with where it came from.

The store schema version and fingerprint used at M2 are recorded with the other versions in Table 12.1 (section 12.3).

## Draws from

[CLAUDE.md](../../CLAUDE.md) §3, §8, §9 · [docs/data/DATA_SETUP.md](../data/DATA_SETUP.md) ·
[verifier/AUDIT_REPLAY.md](../verifier/AUDIT_REPLAY.md) · [agent/RUNBOOK.md](../agent/RUNBOOK.md) ·
[split_spec.md](../eval/split_spec.md) · `configs/eval.toml`, `configs/agent.toml`, `configs/verifier.toml`.
