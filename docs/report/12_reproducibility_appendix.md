# 12. Reproducibility appendix

Owners: Rohit and Pavani (package, tests, README, replay); Sonika (evaluation hashes and seeds). Status: **outline
with pointers.**

## Outline

1. **Setup.** Python 3.11 or later; `pip install -e ".[dev]"`; `pytest -q`; the git hook setup (CLAUDE.md §9).
2. **Building the evidence store** from the raw data on a clean machine, and how to verify it (DATA_SETUP).
3. **Versions to record.** Store schema, diagnosis schema, verdict-record schema, agent version, model IDs, digests
   and Ollama version (from the run operator's notes), RCAEval 1.12.0, verifier config hash.
   Table 12.1 (section 12.3).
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

## 12.3 Versions and hashes

**Table 12.1: versions and hashes of the held-out run** (from the M2 freeze record `docs/eval/m2_freeze.json`, frozen
2026-12-01T19:25:47Z at harness commit `1024942a40fafa8bd51544a5d3274fcdb32e93c2`; the record's own SHA-256,
`1cb79708be705faf761717fdb03c424eb0917da44e8a16b031deef10536c84a9`, is the one each held-out ledger entry names, see
`docs/eval/results/heldout-20261204/main_study_report.md`)

| Component | Version | Where it is read from |
|---|---|---|
| Agent | 0.8.1 | `configs/agent.toml`: `agent.agent_version` |
| LLM judge | 0.2.1 | `configs/agent.toml`: `judge.judge_version` |
| Verifier | 0.2.0 | `src/opspilot/verifier/__init__.py`: `VERIFIER_VERSION` |
| BARO ranker | 0.6.1 | `src/opspilot/verifier/baro.py`: `RANKER_VERSION` |
| Tool interface | 1.1.0 | `src/opspilot/tools/interface.py`: `INTERFACE_VERSION` |
| Store schema | 1.3.0 | `src/opspilot/ingest/config.py`: `SCHEMA_VERSION` |
| Harness | 1.0.0 | `src/opspilot/eval/__init__.py`: `HARNESS_VERSION` |
| Diagnosis schema | 1.1.0 (1.0.0 still validates) | `schemas/diagnosis.v1.json`; `src/opspilot/agent/diagnosis.py` |
| Verdict-record schema | 1.2.0 (1.3.0 for poisoned-overlay verdicts, task 4.1) | `schemas/verdict_record.v1.json`; `src/opspilot/verifier/record.py` |

| Config | File | SHA-256 |
|---|---|---|
| Verifier, main arm | `configs/verifier.toml` | `685acb46aee631cd0bc327ce4a7b24dce83ca40ac8ecfb09eae0f2a11f21517c` |
| Verifier, full system | `configs/verifier_full_system.toml` | `8e2d267cd1a60267100c0a3f5463ae193f17dbb9cd398f181989aa9a39508ca7` |
| Verifier, Gate 1 pilot | `configs/verifier_pilot.toml` | `0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55` |
| Agent (`agent.toml` without its `[judge]` table) | `configs/agent.toml` | `19c942f918f047723b453c22f9045ef9dc366ea963907dcea45ed68c4f8f5673` |
| Judge (the `[judge]` table alone) | `configs/agent.toml` | `ee86ed562226230f5e6c96eea5096a72821637dd20cbc6851cf2e574972d3c3e` |
| Evaluation | `configs/eval.toml` | `996c85d837ea7c45de6f2086edc7f3a0c0703b32bff9187dadeb7bf3baf6d4cd` |
| Ingestion | `configs/ingest.toml` | `4488b7069b5415ecc6a925a021309ed2cf2f05ee17f8e848b10586d6c47396f9` |
| `src/` tree (96 tracked files) | method in the record's `src_tree_method` | `6a1ed2374e057485d4be7fdde1930968ffb0c8dc47383afa30a04d8bfb0d2685` |

The held-out report records the same verifier version and config hashes for each arm (main and BARO filter
`685acb46…`, full system `8e2d267c…`). Model: roster key `gpt-oss-20b` (Ollama tag `gpt-oss:20b`) as agent and judge (`configs/eval.toml [main_study]`). Config hashes are taken over the parsed TOML, not the file bytes, so comment-only edits keep them (`opspilot.eval.sealed`, `live_config_hashes`).

Not in the freeze record, from the run operator's records (Rohit, #164, 2026-12-06): **Ollama server 0.40.11** (one
server start in its log, no restart across the sweep, the judge, the driver and the 4.1 sweeps) and **`gpt-oss:20b`
digest `f38aa0c53da5f8c49d08c43a99df24ff53167fe68e24664a7777288e7656fdfe`**, the only digest in all nine cost logs
and the one the sweep, driver and 4.1 manifests record.

## Draws from

[CLAUDE.md](../../CLAUDE.md) §3, §8, §9 · [docs/data/DATA_SETUP.md](../data/DATA_SETUP.md) ·
[verifier/AUDIT_REPLAY.md](../verifier/AUDIT_REPLAY.md) · [agent/RUNBOOK.md](../agent/RUNBOOK.md) ·
[split_spec.md](../eval/split_spec.md) · `configs/eval.toml`, `configs/agent.toml`, `configs/verifier.toml`.
