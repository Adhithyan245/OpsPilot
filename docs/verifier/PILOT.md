# BARO-agreement pilot runner (task 1.7)

Owner: Rohit. Code: `src/opspilot/verifier/pilot.py`. Tests: `tests/test_pilot.py`.
Status (2026-11-12): **built and tested on fixtures only. Never run on real pilot cases.** It can't
run for real until D4 is signed off and Sonika publishes `splits/reserved_remeasure.json` (with
`reserved.sha256` in `configs/eval.toml`) and `splits/pilot_cases.json`.

## What it does

The runner judges the frontier sweep's **stored attempt-1** agent runs (task 1.4) of the pilot
cases with both verifier arms, `baro_filter` and `opspilot`, and writes the input for Gate 1 rule
G1a: whether each arm accepts the diagnosis. It makes **no model calls** and **never draws cases**.

```bash
python -m opspilot.verifier.pilot --model-key <sweep model key> --sweep-dir <sweep output folder>
#   --model-key is required; repeat it for an explicit list (no model is discovered implicitly)
#   --repeat N judges the sweep's repeat N (default 1); --pilot-cases / --config override the defaults
```

Exit 0 prints the output folder and the per-model agreement counts. Exit 2 prints `REFUSED: ...`.

## Order and refusals

1. **Reserved groups first.** `opspilot.eval.reserved.load_reserved_case_ids(EvalConfig.load())`
   (Sonika's helper) runs before anything else. It fails closed if the file is missing, if
   `reserved.sha256` is unset, or if the hash doesn't match.
2. **Pilot case list.** `splits/pilot_cases.json`, published by Sonika with the reserved groups
   (`pilot.seed = 20261115` is hers; the runner doesn't read it). **Assumed format, to be confirmed
   by Sonika:** a non-empty JSON array of distinct dev case ID strings and nothing else (the
   reserved file's convention). Anything else is refused. If the file is missing, the runner
   refuses: it never draws. A non-dev case, or any case in the reserved list, is refused.
3. **Pilot config.** The pilot config is `configs/verifier_pilot.toml`: a copy of
   `configs/verifier.toml` with `[router] max_retries = 0` (Sonika, 2026-11-12). A rejected attempt
   1 is therefore final (`router.action = "final"`), so R3 (docs/eval/metrics.md §9) holds.
   `check_pilot_config` refuses any other difference from verifier.toml, and so does a test. It is
   archived once with `archive_config`. **Both arms use this file and carry its hash.** Every
   record and ranker output is checked against that hash, and the file is re-hashed before
   anything is written. A change mid-run causes a refusal.
4. **Checks.** The OpsPilot arm runs `[checks].opspilot` of the pilot config, as configured
   (checks 1–3 until Gate 1). Every check on dev (1, 2, 3, 4, 5, 7) is wired, each reading its
   settings from the pilot config. A configured check with no code is refused. Check 1 always
   gets the run record, so the unseen-evidence rule applies.
5. **Per model key, per case**, in file order, using single-case functions:
   - The reserved list is reloaded and the case is checked again.
   - The run file is `<sweep_dir>/<model_key>/<case_id>.json`, or `<case_id>.r<N>.json` for
     repeat N (`opspilot.agent.sweep` layout).
   - A run for another model key, case or repeat is **refused**.
   - Runs with `attempt != 1`, missing runs and non-submitted runs are **skipped and listed**,
     never judged.
   - BARO ranks each case once, and all model keys share that ranking.
6. **Outputs**, written only after every case is done. Each output is written once; an existing
   target is refused. They live under `<verifier dir>/pilot/<pilot sha[:12]>-<config sha[:12]>/`
   (default `data/verifier/`, git-ignored, never `records/`):
   - `verdicts/`: `baro_filter` and `opspilot` records in the harness layout (`write_records`:
     `<case_id>/<run_id>.a1.<arm>.json`).
   - `rankers/`: `<case_id>.ranking.json` (format-neutral) and `<case_id>.ranker_output.json`
     (Sonika's ranker_output v1.0.0), kept apart from the verdicts.
   - `summary.json`: one row per (case, model) with both verdicts and accept decisions, the
     skipped runs with reasons, and per model `n_judged`, `n_same_accept_decision` and
     `agreement_rate`, **as found**. It is marked "first pass, no retries". **No Gate 1 threshold
     is computed or applied here:** G1a's rule is applied in Sonika's decision record.

## Tests

`pytest -q tests/test_pilot.py` runs with no store. It uses a fake pilot list, a fake reserved file
and eval config, and a fake sweep folder built from the hand-made re2-tt-004 run fixture, all in
`tmp_path`. It also uses synthetic case IDs (the dev guard is patched), fake checks and a hand-built
BARO ranking. The real pilot list, reserved file and dev split are never read for a draw.
`test_re2_tt_004_real_checks_and_baro` runs real checks 1–3 and real BARO. It skips unless
re2-tt-004 is ingested and RCAEval is installed.

## Open points

- Sonika needs to confirm the `pilot_cases.json` format (above). If hers differs, only
  `load_pilot_cases` changes.
- The real end-to-end test couldn't run on 2026-11-12. With the local store, `connect()` in
  `src/opspilot/ingest/store.py` (Pavani's; store v1.3.0 `valid_services` view) fails on
  duckdb 1.5.6 with `ParserException: syntax error at or near "system"`. The same error fails 23
  tests on clean `origin/dev` (test_audit_replay, test_eval_services) and the store tests of
  test_check1 and test_baro_filter. It's for Pavani; nothing was changed here.
- `verifier_pilot.toml` must be re-copied whenever verifier.toml changes. The test fails until it
  is.
