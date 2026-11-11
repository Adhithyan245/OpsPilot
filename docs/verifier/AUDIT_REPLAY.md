# Audit log and replay (task 2.4)

Owner: Rohit. Code: `src/opspilot/audit/` (`opspilot.audit`), CLI [scripts/replay.py](../../scripts/replay.py).
Tests: `tests/test_audit_replay.py` (hand-made fixtures, one case, empty store, no model calls).
Depends on the router (PR #10, [ROUTER.md](ROUTER.md)).

PROJECT_PLAN §8: every verdict is "replayable from stored evidence". This page answers Sonika's
**R4** (where replays go) and her **PR #5 follow-up 2** (where old configs are kept).

## Where things are (local, under `data/`, never committed)

```
data/verifier/                                  ($OPSPILOT_VERIFIER_DIR overrides the root)
  runs/<case_id>/<run_id>.json                           EVERY attempt's agent run record, any status
  records/<case_id>/<run_id>.a<attempt>.opspilot.json   original verdict records
  audit/<case_id>/<loop_id>.jsonl                        one audit log per retry loop (one case)
  configs/<sha256>.toml                                  every verifier config used, by its hash
  replays/<replay_id>/<case_id>/...json                  replayed records (R4: never in records/)
  replays/<replay_id>/replay_report.json                 what matched, diffs, evidence status
```

**For the harness (R4):** read `data/verifier/records/` only. Never point it at `replays/`.
`runs/` holds the agent run record of every retry attempt, written by `run_retry_loop` as soon as
the attempt returns, including non-submitted and `cost_limit` attempts (Sonika's PR #10 review).
Records in `runs/` and `records/` are written as they are made, never only at loop end.

## Audit log

`run_retry_loop(case_id, diagnose, verify, audit=AuditLog(case_id))` writes one JSONL line per
event. Every line has `seq` (0, 1, ...), `ts` (UTC), `event`, `case_id`, `loop_id` and `versions`
(`verifier_version`, `store_schema_version`, `verifier_config_sha256`).

| Event | Extra fields |
|---|---|
| `loop_start` | `router_config` (the `[router]` values used). The config file is archived under its hash at this point |
| `attempt` | `attempt`, `run_record` (the full agent run record), `previous_run_id`, `feedback_in` |
| `checks` | `attempt`, `checks` (every check result, in order) |
| `verdict` | `attempt`, `key` (R5 key), `record` (the full verdict record), `record_path` (original in `records/`) |
| `retry` | `next_attempt`, `feedback` (only when the attempt was sent back) |
| `loop_end` | `reason` (`final` / `no_diagnosis`), `n_records` |

An attempt with no diagnosis has no `checks` or `verdict` event and is followed by `loop_end`.
`read_audit()` refuses a log with more than one case or loop, gaps in `seq`, mixed config hashes or
events out of order.

## Config archive (Sonika's PR #5 follow-up 2)

`archive_config()` copies the exact bytes of the config to `configs/<config_hash>.toml` when a loop
starts. It never overwrites; an existing copy must still hash to its name. `archived_config(sha)`
refuses a missing or edited copy. Comment-only edits keep the hash (it's over the parsed TOML), so
the first file written for a hash is the one kept.

## Replay

```bash
python scripts/replay.py --audit data/verifier/audit/re2-tt-004/<loop_id>.jsonl
# options: --out <dir>  --originals <dir>  --root <dir>  --store <dir>
```

One audit log = one case. No model calls: the agent's run records come from the log. For each
verified attempt the replay:

1. loads the config by the log's hash from the archive (not `configs/verifier.toml`, which may have changed);
2. takes the **recorded check results** (mode `recorded_checks`). `replay_audit(..., verify=...)`
   re-runs checks instead (mode `rerun_checks`), for when checks 1–3 exist;
3. rebuilds the record with `opspilot.router.make_record` and that config;
4. re-resolves every `evidence_ids_used` in the evidence store (`EvidenceTools.get_evidence`, no
   tool-call log). If the case isn't in the store, the report says `skipped`, never `ok`;
5. compares the rebuilt record with the original, field by field, **ignoring only `produced_at`**,
   and checks the log's copy of the record against the original file;
6. writes the replayed records and `replay_report.json` to a directory that must not be, contain,
   or sit inside the originals' directory.

Exit code: `0` everything matches, `1` a difference or unresolved evidence, `2` the replay could not run
(broken log, missing or edited archived config, replay dir not separate, duplicate key).

**Duplicates (R5).** Records are keyed `(case_id, arm, variant, diagnosis.run_id, diagnosis.attempt)`,
absent variant = null. `write_records()` raises before writing if a key repeats in the batch or is
already in the output directory, naming both files. So replaying twice into the same directory fails;
use a new `replay_id`.

Checked by hand on 2026-11-10 against Rohit's local `re2-tt-004` store (read-only): the joinable
fixtures' 6 evidence IDs resolve, and `re2-tt-004/M/9999999` is reported unresolved.

## Open points and follow-ups

1. **BARO-filter records aren't covered.** The BARO-agreement filter (PR #11) writes its own
   records. **Follow-up after #11 merges:** replay also rebuilds `baro_filter` records from the
   saved BARO ranking and the archived config.
2. **Until checks exist, replay checks the router, config and record build**, not the check logic:
   it re-uses the recorded check results. Once checks 1–3 exist, pass them as `verify`.
3. **Evidence re-resolution only runs where the case is ingested.** With no store (as in CI) it is
   reported as skipped.
4. **Code versions:** a replay uses the current code. If `verifier_version` or the store schema
   version changed since the original, the comparison reports it as a difference (by design).
5. **No multi-case replay.** One that loops over audit logs must first call Sonika's
   `load_reserved_case_ids()` (rule V4).
