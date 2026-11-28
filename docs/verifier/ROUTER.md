# Verdict router and retry loop (task 2.3)

Owner: Rohit. Code: `src/opspilot/router/` (`opspilot.router`). Config: [configs/verifier.toml](../../configs/verifier.toml) `[router]`.
Tests: `tests/test_router.py` (hand-made fixtures only; no store, no model calls).

> **Every rule on this page is PROVISIONAL.** They are Rohit's answers to Q8 (how check results
> become a verdict) and Q9 (what "retry loop capped at 2" means), 2026-11-10, for the team to
> confirm (decision V5 in [HANDOFF_verifier.md](HANDOFF_verifier.md)). The plan says only "Router
> (Accept / Reject / Not sure); retry loop capped at 2" (docs/PROJECT_PLAN.md §3, task 2.3) and
> lists the "reject-and-retry loop" in the Should tier (§2). All values live in the config, so a
> change is a config edit (which changes `verifier_config_sha256`), not a code change.

## Verdict rules

Applied in this order to one attempt's `checks[]`; the first match wins:

| # | When | Verdict (config key, committed value) |
|---|---|---|
| 1 | Any check has status `fail` | `on_fail` = `reject` |
| 2 | Any check has status `abstain` **and a non-empty `missing_evidence`** (it couldn't run for missing data) | `on_abstain_missing` = `not_sure` |
| 3 | A check has status `abstain` with **empty** `missing_evidence` (the check doesn't apply, e.g. check 3 when the root cause is the symptom service) | `on_abstain_not_applicable` = `neutral`: ignored, the other checks decide. Set it to a verdict to make it decide instead |
| 4 | Otherwise (every check that isn't a neutral abstain passed) | `on_all_pass` = `accept` |
| 4a | …but **no check applies** (every check abstained as not applicable) and `accept_requires_pass` = `true` | `not_sure`: an accept needs at least one applicable check |

Rule 4a read "no check passed" until D9 (c) (2026-11-20, verifier 0.2.0). Once rules 1–3 have not
matched, no check failed and every abstain is a not-applicable one, so every applicable check
passed and the two readings give the same verdict. `tests/test_router.py` checks this
exhaustively (every list of 1–4 check results over every kind of result, every `[router]` verdict
value, every attempt) and on every committed fixture.

**The router never compares against `score`.** `score` (passes over the applicable checks, D9 (c);
[VERDICT_RECORD.md](VERDICT_RECORD.md)) only orders records inside a verdict tier, in the harness.
"Applicable" uses the same line as rule 3: an abstain with an empty `missing_evidence` does not
apply.

"Missing data" is read from the check result itself: an abstain that names missing evidence. A
check author who wants an abstain to count as missing data must fill `missing_evidence`.

## Retry loop

| Key | Committed | Meaning |
|---|---|---|
| `max_retries` | `2` | Retries after the first pass: at most **3 attempts** (Q9, provisional) |
| `send_back` | `["reject"]` | Verdicts sent back to the agent. `not_sure` and `accept` are final. `accept` is refused here (verdict-record rule 8) |

An attempt is `sent_back` when its verdict is in `send_back` **and** `attempt <= max_retries`.
The last attempt (3) is always `final`. Attempt numbers outside 1..3 raise.

The feedback sent with a retry is deterministic: a first line with the verdict, then one line per
failed check (`- check1 failed: <reason>`) and per check that couldn't run for missing evidence
(`- check3 could not run; missing evidence: <items>`). **Negative findings get their own line**
(Sonika's PR #41 NB3, 2026-11-20): an abstain's `missing_evidence` item that holds the marker
`(negative finding)` (checks 2, 3 and 7: the data is present and shows no onset) is not missing
data, so it is listed as `- check3 checked, no supporting evidence found: <items>`, after that
check's `could not run` line (which only appears if real gaps remain). Item order is kept within
each line. Text only: verdicts and router actions don't change (tested). A fail's
`missing_evidence` is still not printed. It goes to Adhi's
`run_agent(feedback=..., previous_diagnosis=..., attempt=...)` (`src/opspilot/agent/loop.py`),
which already supports it.

## API

```python
from opspilot.router import load_router_config, decide_verdict, route, make_record, run_retry_loop

cfg = load_router_config()                       # configs/verifier.toml [router], cached by mtime
decide_verdict(checks, cfg)                      # -> "accept" | "reject" | "not_sure"
route(checks, attempt, cfg)                      # -> RouteDecision(verdict, Router(action, feedback))
make_record(run_record, checks, previous_run_id=None, config_path=CONFIG_PATH)  # -> VerdictRecord v1.2.0
run_retry_loop(case_id, diagnose, verify, audit=None, root=None, repeat=1,
               sweep_run=None)                                                # -> [VerdictRecord, ...]
```

- `checks` are `CheckResult`s or plain dicts, one per configured check (rule 9 is checked when
  the record is built).
- `make_record` reads the router config **only from `config_path`**, the same file whose hash it
  stamps in `versions.verifier_config_sha256`, so the routing rules and the stamped hash can't
  differ (Sonika's PR #10 review, point 4; there is no separate `cfg` argument). `variant` is
  `None` for the main arm (the retry loop always passes `None`). `variant="full_system"` is set only by
  `sweep_verdicts --variant full_system` (D15 (5), PR #92), with its own config; `""` and `"main"` are refused.
- `make_record` builds the `opspilot` arm only; `arm="baro_filter"` raises. The BARO-agreement
  filter has no router (its records are always `final`).
- `run_retry_loop` handles **one case**. `diagnose(attempt, feedback, previous_diagnosis)` returns
  an agent run record; `verify(run_record)` returns that attempt's check results. Both are
  injected, so the router never calls a model itself. Attempt *n*'s record links to attempt
  *n − 1* through `diagnosis.previous_run_id`. A run without a diagnosis (status other than
  `submitted`) ends the loop with no verdict record for that attempt.
- **Every attempt's agent run record is saved** (Sonika's PR #10 review), whatever its status:
  `submitted`, `cost_limit`, `turn_limit`, `invalid_submission`, ... It is written to
  `<root>/runs/<case_id>/<run_id>.json` right after `diagnose` returns, before any check runs.
  The harness needs it: after a `sent_back` attempt *k*, a non-submitted attempt *k + 1* ends the
  chain as abstain (her amended R3(c)), and a missing run record stays a harness error.
- **The sweep owns attempt 1** (Sonika's R5, first-pass sharing, task 2.6). Two cases:
  - **Starting from a sweep run:** `run_retry_loop(..., sweep_run=<the sweep's attempt-1 run
    record, as a dict or the path of its file>)`. Attempt 1 *is* that run: `diagnose` isn't called
    for it, and its run record is **not** saved to `<root>/runs/` again, since a second attempt-1
    record for the same case, model and repeat would be a harness duplicate. It is still
    verified, logged and given a verdict record. Only attempts 2 and up are saved to `runs/`.
    `repeat` is not stamped on the sweep's record; if the record carries a `repeat`, it must
    match. A `sweep_run` whose `attempt` isn't 1 is refused.
  - **No sweep run:** the loop runs attempt 1 itself through `diagnose` and saves it to `runs/`
    like every other attempt.

  The audit log marks each attempt `saved_by` `"loop"` or `"sweep"` with its `run_record_path`. Passing
  the sweep run as a path lets replay compare against the sweep's file.
- **Written as they are made:** each verdict record goes to `<root>/records` as soon as it is
  built (through the audit log when there is one), so a crash on attempt 2 keeps attempt 1's
  run and verdict records (her point 3). `root` defaults to `data/verifier`
  (`$OPSPILOT_VERIFIER_DIR`); with `audit` it must be the audit log's root.
- **Config archive and store version, audit or not** (Sonika's PR #12 point 1): the loop archives
  `configs/verifier.toml` under its hash in `<root>/configs/` at loop start, and refuses any attempt
  whose run record's `store_schema_version` is missing or differs from the code's (rule 7.6), before
  the run is saved. Both used to happen only with `audit=`.
- **Guards** (her points 1-2): an attempt that reuses an earlier attempt's `run_id` raises
  (it would make `previous_run_id == run_id`); `model_key` must be the same on every attempt;
  `repeat` (the sweep repeat, loop argument) is stamped on every run record, since `run_agent`
  doesn't write it, and a run that already carries a different `repeat` raises.
- `audit=opspilot.audit.AuditLog(case_id)` logs every attempt, check result, verdict and retry,
  writes the original records and archives the config, so `scripts/replay.py` can rebuild them
  ([AUDIT_REPLAY.md](AUDIT_REPLAY.md), task 2.4, on `rohit/audit-replay`).
- There is **no CLI and no multi-case driver**. One that runs several cases must first call
  Sonika's `load_reserved_case_ids()` and raise on any reserved case (rule V4); it waits until
  her helper is on dev.

## Open points

1. **Team confirmation of all rules above** (Q8, Q9). Until then they are provisional.
2. **`accept_requires_pass = true`**: if every check abstains as not applicable (no check applies), the
   verdict is `not_sure`, not `accept`. Provisional (Rohit, 2026-11-10).
3. **Neutral not-applicable abstains:** an attempt can be accepted with fewer passing checks than
   configured (e.g. 2 of 3). Since D9 (c) (verifier 0.2.0) `score` is passes over the applicable
   checks, so such an accept scores 1.0, the same as a 3-of-3 accept (it used to rank below it).
4. **Runs without a diagnosis** (`invalid_submission`, `turn_limit`, `cost_limit`, ...) get no
   verdict record and are not retried. **Answered by Sonika (PR #10 review):** no record is needed;
   their run record is, and the loop now always saves it. Her harness amends R3(c) on her side.
5. **`variant`** is `None` from the retry loop; only the full-system runner sets one (PR #92). Sonika noted
   the original `None` as fine.
5. **Real checks don't exist yet** (checks 1–3, task 1.6). The router has only been run on
   hand-made check results.
