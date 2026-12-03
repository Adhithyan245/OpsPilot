# Main-arm driver (the retry loop over many cases)

Owner: Rohit. Code: `src/opspilot/router/main_arm.py`. Tests: `tests/test_main_arm.py`.
Agent side reviewed by Adhi. Tasks 2.3 (router and retry loop) and 2.6 (first-pass sharing), for the
2026-12-01 dev dry run (D15 (2)).

## What it does

For one model key and a case list, it runs the reject-and-retry loop (`router.run_retry_loop`) on every case:

- **Attempt 1** is the stored run from an attempt-1 sweep (first-pass sharing, D16 (1)). The sweep is made by
  the agent's own sweep command (`opspilot.agent.sweep`) in the usual `<sweep>/<model>/<case>.json` layout, so
  the judge pass and Sonika's `main_study` read it as it is. The driver only reads the sweep. It never writes
  into the sweep folder, not even its cost log.
- **Attempts 2 and up** are new agent runs on Ollama, made through Adhi's `agent.integration.make_diagnose`
  (used as is) with the verifier's feedback. There are up to `[router].max_retries` of them
  (`configs/verifier.toml`, 2, provisional).
- It also writes the **BARO-agreement filter** records and the **BARO ranker output** under the same config,
  so every main-variant output has one config hash (#90, `check_ranker_config_hashes`).

The main arm is checks 1, 2, 3 and 5 (D15 (5)). The full-system variant comes from
`sweep_verdicts --variant full_system` instead, which never retries.

```bash
PYTHONPATH=<worktree>/src python -m opspilot.router.main_arm \
    --sweep-dir data/runs/<attempt-1 sweep> --model-key gpt-oss-20b [--cases splits/dev_sweep60.csv | --case <id> ...] \
    [--root <verifier dir>] [--resume] [--include-reserved-for-measurement] [--allow-agent-mismatch]
```

Exit codes: 0 done, 2 refused (nothing run, or nothing more run), 3 Ollama unreachable (stopped; `--resume`
later), 130 interrupted (Ctrl-C / SIGTERM; `--resume` later).

## The dry-run case list: `splits/dryrun_cases.csv`

`splits/dev_sweep60.csv` minus the 7 reserved cases (`splits/reserved_remeasure.json`): **53 cases**, same columns
(`case_id,dataset,system`) and order. Pilot cases are included (32 of the 53). Committed for Sonika's #100 request.

- **SHA-256:** `e2f05d814ff1d7fe7e1aa9a91eb9e2e13f4a39c9c795128e8171f744e76ce812`
- **One list for the whole dry run:** the fresh attempt-1 sweep (Adhi's sweep command), the LLM-judge pass and
  this driver all use this same file, so every arm sees the same cases.
- **It overlaps task 2.9's tuning cases.** 2.9 tunes on stored attempt-1 records of non-reserved dev cases, and
  these sweep cases are where those records come from. The dry run therefore **checks the pipeline end to end,
  not performance**: its numbers are not a held-out measurement and must not be reported as one.

`tests/test_main_arm.py::test_committed_dryrun_case_list` checks the hash, the count, that no case is reserved and
that it is exactly `dev_sweep60.csv` minus the reserved cases.

## Order of checks

1. `load_reserved_case_ids()` (Sonika, rule V4) runs before anything else and fails closed. A reserved case in
   the list is refused unless `--include-reserved-for-measurement` is given. Even then, no per-case result of a
   reserved case is printed or listed in the summary: only counts. The driver raises; it never skips reserved
   cases quietly (Rohit, 2026-11-26, following the rule that every multi-case verifier script raises on a reserved
   case). **The 2026-12-01 dry run is a rehearsal, not a measurement:** it uses `splits/dryrun_cases.csv`
   (below), not `--include-reserved-for-measurement`.
2. The config must be `configs/verifier.toml` (same parsed hash). The pilot and full-system copies are refused.
3. Cases come from a dev split CSV (`load_split`) or `--case` IDs (the dev guard applies to both). The model key
   must be in the frozen roster and in the sweep manifest. The model folder must hold only `<case>.json` files:
   a repeat file is refused. Files of cases outside the list are allowed. The manifest records whether pilot
   cases (`splits/pilot_cases.json`, read with Sonika's loader) are in the list.
4. **Agent version.** The sweep's `agent_version` must equal the code's. `--allow-agent-mismatch` allows
   exactly one pair, 0.7.1 (sweep) + 0.8.1 (retries), and records it in the manifest. This is for the D10 test
   only (Rohit, 2026-11-25). The dry run and the held-out run use a fresh attempt-1 sweep on the frozen agent.
   Then every stored attempt-1 run in the list is checked: `interface_version`, plus the ollama block
   (`digest`, `seed`, `temperature`, and `num_predict` unless the 0.7.1 pair is allowed, since 0.7.1 didn't
   record it).
   **A case with no stored attempt-1 run is refused here**, before anything is written, and named (a reserved
   one only counted). It is never marked done, which would skip it for good (Adhi's #100 point C). Complete the
   sweep with the agent's sweep command, then run the driver again. A file that disappears after this check
   marks its case `error`.
5. **Output folder and manifest.** `driver_manifest.json` is written once. `--resume` continues the folder only
   if all of these are unchanged; otherwise it refuses:
   - agent: version, interface, diagnosis schema, model spec, caps, `[ollama]`, parsed `agent.toml` hash
   - verifier: version, verdict-record schema, config hash, checks, router rules, store schema
   - sweep manifest hash, the case list, the reserved and pilot file hashes, the flags
6. **Ollama preflight** (only if a case is left): the model must be listed by `GET /api/tags`.
7. **Per case**, in case-ID order:
   - The reserved list is reloaded and must not have changed.
   - A case with a done marker (`cases/<case>.json`, with every listed file's sha256 re-checked) is skipped
     and makes no model call.
   - BARO ranks the case, the loop runs, the `baro_filter` record is written (submitted attempt 1 only), and
     the done marker is written last.

### Agent-side requirements (Adhi, 2026-11-26)

Each retry run record is checked before the case's done marker is written. A failed check stops the run, and
the case is marked `error`:

- `agent_version` and `interface_version` equal the code's.
- `repeat` is written, and is 1 (`run_retry_loop` stamps it; the harness doesn't assume it; Sonika's #100 request 1).
- `previous_run_id` is written in the top-level run record and names the attempt before it (attempt 2 names the
  sweep's attempt-1 run, attempt 3 names attempt 2). `run_retry_loop` stamps it on every run it makes and refuses a
  conflicting value from `diagnose`; the sweep's attempt-1 file is left as the sweep wrote it. The saved
  `runs/<case>/<run_id>.json` must equal the audit log's copy (#100 review).
- The `ollama` block has `digest`, `seed`, `temperature` and `num_predict`.
- `seed == run_seed("agent", case, 1, attempt)` and differs from attempt 1's seed: `attempt=` is passed through
  `make_diagnose`, so attempt 2 never copies attempt 1.
- There is one line in `<out>/cost_log.jsonl` per model request (rule 7.3). `ollama.prompt_tokens` has one
  entry per request.

`max_cost_usd` is `None`: the budget is $0 on Ollama (D8). A cap of `0.0` would make `make_diagnose` raise
before attempt 2.

### Re-runs (D16 (5)): one path only

The only re-run is a case **interrupted by infrastructure**:

- A retry that ends in `api_error` from a connection failure (`ConnectError` / `ConnectTimeout`: Ollama down)
  **and made no model request**: no `ollama.prompt_tokens` and no cost-log line for its run ID (#119 (B)). A
  connection error after a real request is a recorded `api_error` (an outcome, `no_diagnosis`), so the request
  and its cost line are never discarded. The run stops with exit 3. The exception name is matched anywhere in the error message, as `<Name>:`, so
  the wrapped form also counts: with a pinned roster digest, Ollama down at the start of a retry ends the run
  as `RuntimeError: Could not read the digest ... (ConnectError: ...)` (Adhi's #100 blocker; tested through a
  real `OllamaSession` with a pinned digest).
- Ctrl-C (SIGINT) or SIGTERM (exit 130).
- A hard kill, which leaves no marker.

Each interruption is logged with its **cause**: `ollama_unreachable`, `sigint`, `sigterm` or `hard_kill` (no marker
found on `--resume`). The cause goes into `interrupted/<case>.json` and into the case's entry in
`abandoned/index.jsonl`. `summary.json` counts abandonments, in total, by cause and by action (`abandonments`,
summary format v3). This is
exception (b) of D16 (5) and the driver's only re-run path (Sonika's #100 request 2).

If a case cannot be resumed (it was stopped by an error, or its saved retry runs are not attempts 2, 3, ... in
order), the run stops with `[i/n] <case>: cannot resume this case. …` (`<reserved case>` for a reserved one),
having moved or deleted nothing of that case, and says to look at its partial outputs and `abandoned/index.jsonl`
and raise it with the team, not to delete them to force a re-run (Sonika, #121).

On `--resume` there are two actions (#119 (A)); D16 (5)(b) allows redoing only an attempt with no saved record:

- **`resumed`**: `runs/<case>/` holds readable saved retry runs (attempts 2, 3, ... in order). They stay where they
  are and are passed to `run_retry_loop(saved_runs=)`, which re-verifies and logs each one without calling the
  model (the saved file must equal the record) and continues at the next attempt. Only the partial `audit/` and
  `records/` of the case move to `abandoned/<case>/<stamp>/`, plus a last run that made no request (Ollama down)
  or an unreadable run file; that attempt is redone with the same seed. If re-verification does not reach a saved
  run (the route changed), the case is an `error`, never silently re-run. The done marker has `resumed_from` and
  `resumed_at_attempt`.
- **`rerun_from_attempt_1`**: no readable saved retry run. The case's partial outputs (`audit/`, `records/`,
  `runs/` for that case) move to `abandoned/<case>/<stamp>/` and are never read again. `abandoned/index.jsonl` records what moved, the retry
run IDs and their seeds. Its paths (`to`, `moved`, and the done marker's `rerun_of`) are relative to the run root
(the driver's output folder), so they hold no home folder and stay valid on another machine (#100 review). The case is then run from attempt 1 with the same seeds, and the driver checks that
the seeds match. The abandoned runs' cost-log lines stay in `cost_log.jsonl`, because that spend happened.

**A cut-off cost-log line (#119 (C)).** A kill mid-write can leave the last line of `cost_log.jsonl` without its
newline; the next append would be glued onto it and every later read would fail. On `--resume`, before anything
is appended, the bytes after the last newline are saved to `cost_log.cutoff-<stamp>.txt` and cut from the log
(complete lines are never touched), and `resumes.jsonl` gets `{"cost_log_fragment": {"bytes", "sha256",
"moved_to"}}`. That line is written (and flushed) **before** the cutoff file is saved or the log is cut (Sonika,
#121), so a crash in between can never leave an unlogged cutoff file. If the process dies after the line and before
the cut, the log still ends in the fragment and the next `--resume` logs and cuts it again (a logged `moved_to` with
no file means exactly that). Adhi's #114 makes `CostLog.entries()` skip a cut-off last line; that alone would not help here,
because the next append turns it into a middle line.

A case stopped by anything else (a bug, a failed check) is marked `interrupted/<case>.json` with kind
`error`, and `--resume` refuses it. Any other agent status (`api_error` from the server, e.g. a full context
window, `invalid_submission`, `turn_limit`, ...) is an outcome and is kept, as in the sweep.

Not infrastructure, so kept as an outcome: Ollama crashing or hanging **mid-reply** (`ReadError`,
`RemoteProtocolError`, the whole-response `TimeoutError` from `[ollama] timeout_s`), and a pinned-digest
**mismatch** (Ollama serves other weights). Only "could not connect" counts as an interruption (Adhi's #100 point
B, documented here).

**Open (Sonika, R5):** the abandon-and-rerun path needs her OK. The abandoned outputs sit outside every folder
the harness reads.

## Held-out mode (task 3.1, after M2)

`python -m opspilot.router.main_arm --held-out --sweep-dir <the agent's held-out sweep> --model-key <k>` follows
#104's pattern (`opspilot.verifier.held_out`, [HELD_OUT.md](HELD_OUT.md)). Dev mode is unchanged.

1. `ticket = held_out.open_pass()` runs **first**. This is Adhi's `open_held_out` (#101): the M2 freeze check, and
   only after it the test case IDs (IDs only). `--cases`, `--case`, `--include-reserved-for-measurement` and
   `--allow-agent-mismatch` are refused.
2. The reserved list is loaded next (`held_out.check_not_reserved`), and any overlap is refused. The per-case reload
   uses the same loader.
3. Attempt 1 must come from the agent's held-out sweep: its manifest's `held_out.freeze_record_sha256` must equal
   the ticket's, and the folder must be the one `docs/agent/held_out_sweep.json` names, committed unchanged
   (`held_out.held_out_sweep`, #127). A dev run refuses a held-out sweep.
4. **Run once (rule 7.5), with the driver's own claim.** `make_diagnose(held_out=...)` skips the agent sweep's
   run-once marker and lock (#101 puts them in `run_sweep` only), so the driver claims its own, as strongly as #101
   (#101/#103 review):
   - One folder per model key: `<verifier dir>/heldout/main_arm-<model_key>-<sha12>/`.
   - **A committed marker**, `docs/verifier/held_out/main_arm-<model_key>.json`, written once (exclusive create)
     right after the folder's manifest. It records the folder **name** only (portable), the freeze record, the
     case-set hash, the driver version and the start time. **Commit it as soon as the run starts** (the driver
     prints this), so a fresh clone cannot start a second run.
   - **Resume** only if: the marker names this folder, its freeze record is the ticket's, the folder's
     `driver_manifest.json` exists and is under the marker's freeze record, and the marker is committed in `HEAD`
     unchanged. A marker whose folder isn't on this machine is refused, never started again. A manifest with no
     marker (a crash between the two writes) is claimed on `--resume`.
   - **A deleted marker is not a fresh start (#127).** With no marker file, `git log --all` on its path must be
     empty; if the marker was ever committed, a new claim is refused, naming the commit that first added it. A git
     error fails closed. Only fetched history counts, so **commit and push** the marker at once.
   - **A lock**, `<verifier dir>/held_out_main_arm-<model_key>.lock` (exclusive create), held for the whole run
     and removed on exit, Ctrl-C, SIGTERM or a refusal. A hard kill leaves it: check no run is going, delete it by
     hand, then `--resume`.

   #104's uncommitted data-dir marker (`held_out.claim_folder`) is not used by the driver.
5. Retries use `make_diagnose(..., held_out=ticket)`. Every check and BARO get the ticket (`StoreContext.held_out`).
6. **The freeze is checked again before writing:** before claiming the folder, before each case, after each agent
   run returns (before the loop saves or logs it), before each attempt's checks and verdict record, before the case's
   done marker, and before the summary. If the check fails mid-case, that case is marked `error` and never re-run.
7. **No label is read** anywhere. The tests make the label loaders fail if called.

The manifest and `summary.json` carry `held_out` (freeze record, case-set hash, start time, the sweep's block).
Fixture tests only (`tests/test_main_arm_held_out.py`, on #104's fixture world); never real test cases.

## Output layout

```
<verifier dir>/main_arm/<sweep>-<model_key>-<config sha12>/
  driver_manifest.json  resumes.jsonl  summary.json
  cost_log.jsonl                               agent spend of attempts 2+ (the driver's own log)
  records/<case>/<run_id>.a<k>.{opspilot,baro_filter}.json     -> main_study --sweep-verdicts
  rankers/ranker_output/<case>.ranker_output.json               -> main_study --ranker-dir
  rankers/ranking/<case>.ranking.json                           BARO's full ranking (not a record)
  runs/<case>/<run_id>.json                    attempts 2+ (the sweep owns attempt 1, R5)
  audit/<case>/<loop_id>.jsonl  configs/<sha>.toml  cases/<case>.json  interrupted/  abandoned/
```

The config is also archived at `<verifier dir>/configs/<sha>.toml`, so `OPSPILOT_VERIFIER_DIR=<verifier dir>`
resolves every hash, as with the `sweep_verdicts` Stage 2 modes.

**Open (Sonika):** `main_study` reads agent runs only from `<sweep>/<model>/`. A `sent_back` attempt-1
record then has no successor, and R3 fails ("matches no agent run" / "sent_back but has no successor"). The
harness needs an input for `<out>/runs` and `<out>/cost_log.jsonl`
(`tests/test_main_arm.py::test_harness_chain_rule_accepts_the_output_with_retry_runs` shows that the chains
validate once those runs are loaded).

## D10 real-Ollama test

Cases (none reserved): `re2-tt-019`, `re2-ss-054` (both rejected at attempt 1 by checks 1–3 in a09b6f) and
`re2-ob-008` (attempt 1 not submitted: no model call). Sweep a09b6f (agent 0.7.1) with
`--allow-agent-mismatch`, root `data/verifier/d10_test/`. Results: see the PR and the handoff.
