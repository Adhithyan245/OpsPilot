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

## Draws from

[CLAUDE.md](../../CLAUDE.md) §3, §8, §9 · [docs/data/DATA_SETUP.md](../data/DATA_SETUP.md) ·
[verifier/AUDIT_REPLAY.md](../verifier/AUDIT_REPLAY.md) · [agent/RUNBOOK.md](../agent/RUNBOOK.md) ·
[split_spec.md](../eval/split_spec.md) · `configs/eval.toml`, `configs/agent.toml`, `configs/verifier.toml`.
