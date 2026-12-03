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
  replays/<replay_id>.report.json                        BESIDE the replay folder: what matched, diffs, evidence status
```

**For the harness (metrics.md R4):** it reads **one input set per run**: either the originals
(`records/`), or one replay folder (`replays/<replay_id>/`), never both together. A replay folder holds
only verdict records (its report sits beside it), so it can be read like `records/`. Comparing a replay
with its original is a separate step, `scripts/replay.py`'s job, not part of a harness run.
`runs/` holds the agent run record of every retry attempt, written by `run_retry_loop` as soon as
the attempt returns, including non-submitted and `cost_limit` attempts (Sonika's PR #10 review).
Records in `runs/` and `records/` are written as they are made, never only at loop end.

## Audit log

`run_retry_loop(case_id, diagnose, verify, audit=AuditLog(case_id))` writes one JSONL line per
event. Every line has `seq` (0, 1, ...), `ts` (UTC), `event`, `case_id`, `loop_id` and `versions`
(`verifier_version`, `store_schema_version`, `verifier_config_sha256`).

| Event | Extra fields |
|---|---|
| `loop_start` | `router_config` (the `[router]` values used); `verifier_root` (the output root the loop used, repo-relative when inside the repo; Sonika's PR #12 point 4); `variant` (null for the main arm, `"full_system"` for the D15 (5) variant, PR #92; replay rebuilds records with it, and a log without the field is read as the main arm). `AuditLog.write_record` refuses a record of another variant. |
| `attempt` | `attempt`, `run_record` (the full agent run record), `previous_run_id`, `feedback_in`, `saved_by` (`loop`, or `sweep` for a sweep-owned attempt 1; R5), `run_record_path` |
| `checks` | `attempt`, `checks` (every check result, in order) |
| `verdict` | `attempt`, `key` (R5 key), `record` (the full verdict record), `record_path` (original in `records/`) |
| `retry` | `next_attempt`, `feedback` (only when the attempt was sent back) |
| `loop_end` | `reason` (`final` / `no_diagnosis`), `n_records` |

An attempt with no diagnosis has no `checks` or `verdict` event and is followed by `loop_end`.
`parse_audit()` (and `read_audit()`, which returns its events) refuses a log with more than one
case or loop, gaps in `seq`, mixed config hashes, events out of order, or an unreadable line other
than the last.

**Crashed loops (Adhi's PR #12 review, point 4).** A log without `loop_end` is accepted and reported
as incomplete (`AuditRead.complete = False`, with a reason). If the crash cut the last line off,
that line is dropped and the reason says so. Replay rebuilds whatever verdicts the log holds.

**Store schema version (rule 7.6; Adhi's point 3).** `loop_start` stamps the code's
`ingest_config.SCHEMA_VERSION`, since no run has been read yet. Every attempt must carry the run
record's own `store_schema_version` (the version of the case actually read). A missing or different
value is refused before the run is saved (treated like the BARO filter does). From then on, the
events stamp the run's value.

**Run records are copied (Adhi's point 2).** `run_retry_loop` works on a deep copy of what
`diagnose` returns, so stamping `repeat` never changes the caller's dict. `runs/` is the one place a
retry attempt's run record is saved.

## Config archive (Sonika's PR #5 follow-up 2)

**`run_retry_loop` archives the config itself at loop start, with or without `audit=`** (Sonika's PR #12 point 1), so every record it writes stays valid and replayable after `configs/verifier.toml` changes (e.g. during tuning, task 2.9). `AuditLog.loop_start` archives the same file again, a no-op. Likewise the rule 7.6 store-version check runs in the loop for every attempt, audit or not.

`archive_config()` copies the exact bytes of the config to `configs/<config_hash>.toml` when a loop
starts. It never overwrites; an existing copy must still hash to its name. `archived_config(sha)`
refuses a missing or edited copy. Comment-only edits keep the hash (it's over the parsed TOML), so
the first file written for a hash is the one kept.

## Replay

```bash
python scripts/replay.py --audit data/verifier/audit/re2-tt-004/<loop_id>.jsonl
# options: --out <dir>  --originals <dir>  --root <dir>  --store <dir>
```

**Root and paths (Sonika's PR #12 points 4–5).** Without `--root`, replay uses the `verifier_root`
the audit log recorded. An explicit `--root` that differs from it is refused (exit 2), not reported
as a mismatch. Paths in the log (`verifier_root`, `run_record_path`) are stored relative to the repo
root when they are inside the repo, so a log survives moving the repo; paths outside it stay
absolute. An empty `OPSPILOT_VERIFIER_DIR` counts as unset (point 3), as in the harness.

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
5a. compares each attempt's `run_record` in the log with the saved `runs/<case_id>/<run_id>.json`
   (Adhi's point 5). A missing file or any difference counts as a mismatch. For a **sweep-owned
   attempt 1** (`saved_by = "sweep"`, R5), which isn't in `runs/`, it compares with the sweep's file
   at `run_record_path`. If the loop was given the sweep run as a dict (no path), the check is
   reported as skipped in that attempt's `notes`, never as a mismatch;
5b. compares the runs' `store_schema_version` with the store's current `cases.schema_version` for the
   case (Adhi's point 3). A difference counts as a mismatch; it's `skipped` if the case isn't ingested;
6. writes the replayed records to a directory that must not be, contain,
   or sit inside the originals' directory.

The report is written **beside** that directory as `<replay folder>.report.json` (e.g.
`replays/<replay_id>.report.json`), never inside it (Sonika's PR #12 point 2).

**No diagnosis, no records.** A complete log whose attempt 1 produced no diagnosis (`loop_end`
reason `no_diagnosis`, e.g. an `invalid_submission` run) has no verdict record to rebuild. The
replay still checks the saved run record, creates the (empty) replay folder and `replays/`, and
writes the report: exit `0` if everything matches. Before this fix it failed with exit `2`
(`FileNotFoundError` on the report), because nothing created `replays/` when the default
`out_dir` was used (found in the real-Ollama test of PR #58, 2026-11-22).

Exit codes (`scripts/replay.py`; also `ReplayReport.exit_code` and `exit_code` in the report):

| Code | Meaning |
|---|---|
| `0` | The log is complete and everything matches |
| `1` | A mismatch: a verdict record, a saved run record, unresolved evidence, or the store schema version. Wins over 3: an incomplete log with a mismatch is 1 |
| `2` | The replay could not run: broken log, missing or edited archived config, replay dir not separate, duplicate key |
| `3` | The log is incomplete (the loop crashed), but everything present matches |

**Duplicates (R5).** Records are keyed `(case_id, arm, variant, diagnosis.run_id, diagnosis.attempt)`,
absent variant = null. `write_records()` raises before writing if a key repeats in the batch or is
already in the output directory. So replaying twice into the same directory fails; use a new
`replay_id`. The file name is built from the key, so only the target files are checked, not the
whole directory (Adhi's point 6).

**Tests never write to the real `data/verifier/`** (Adhi's point 1): `tests/conftest.py` (a file
shared by all workstreams) points `OPSPILOT_VERIFIER_DIR` at a temporary directory for every test.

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
