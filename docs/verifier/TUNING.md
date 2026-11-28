# Tuning harness (task 2.9, prototype)

Owner: Rohit. Code: `src/opspilot/verifier/tuning.py`, CLI `scripts/tune_provisional.py`.
Tests: `tests/test_tuning.py` (fixtures only). Reviewer: Sonika (it uses her guards and metrics).

> **Prototype, dev only.** Task 2.9 tunes thresholds on dev, tracks false rejection, and freezes all
> parameters at M2. This harness only **reports** results per setting. It never writes
> `configs/verifier.toml`; choosing and freezing values stays a manual, reviewed step (D5,
> condition 2). It runs on real data only when both of Sonika's list loaders succeed:
> `load_reserved_case_ids()` and `load_pilot_case_ids()` (decision D6, PR #33). Each fails closed
> (missing file, unset or different hash), and the harness also refuses while `load_pilot_case_ids`
> isn't on the checkout.

## What it sweeps (v1)

Only `[router]` verdict rules: `on_fail`, `on_abstain_missing`, `on_abstain_not_applicable`,
`on_all_pass`, `accept_requires_pass`. For each stored **attempt-1** `opspilot` verdict record, it
re-decides the verdict from the check results already in the record, with no model calls and no
check re-runs.

Refused:
- `max_retries` and `send_back`: their effect needs new agent attempts (paid runs);
- check-level keys (`[onset]`, `[check1]`…`[check7]`, `[baro]`): no re-run hook yet. They can be
  added as each check is on dev, by loading that check's config from a temporary copy and re-running
  it per case;
- any key that isn't a D5 row (read with the parser in `scripts/check_provisional_values.py`), or
  that isn't in this checkout's `verifier.toml`.

Each setting (every combination of the swept values) goes to a **temporary copy** of
`verifier.toml`, changing only those keys (checked by parsing). It is loaded with the real,
fail-closed `load_router_config`, so an invalid value is refused. The real file's SHA-256 is checked
before and after. The first result is always the current config, as a reference; it also counts
stored verdicts that differ from it (records made with another router config).

## Guards (before any file about a case is opened)

1. **Case IDs come from paths, not files** (Sonika's PR #26 point 1). `--records` is the records
   folder as `opspilot.audit.records` writes it (`<case_id>/<run_id>.a<attempt>.<arm>[.<variant>].json`)
   or record files inside it; each file's case is its folder's name. A file directly under the
   records folder is refused without being opened. A run file named directly in `--runs` gets its
   case from its path the same way (see below) and is refused, unopened, if that case isn't tuned.
2. Every case passes Sonika's `opspilot.eval.io.assert_dev_cases` (`splits/dev.csv`), so no test
   case is read (rule 7.1).
3. Then Sonika's `opspilot.eval.reserved.load_reserved_case_ids(EvalConfig.load())`. Any reserved
   case is refused, and so is any error from the helper (missing file, hash mismatch, unset hash).
   The refusal gives a count only, never reserved case IDs.
4. Then `load_pilot_case_ids(EvalConfig.load())`, Sonika's helper for `splits/pilot_cases.json`
   (D6). See "G1a pilot cases" below.
5. Only then are the verdict records opened. Each must match its folder (`case_id`) and pass
   `verdict_record.v1.json`, so a malformed record stops the run with exit 2 and names its file
   (Adhi's PR #26 point 3). After that come the agent runs, the dev labels (kept for those cases
   only) and valid services (`opspilot.eval.services.valid_services_by_case`). Agent-run files are
   picked **by path** for the guarded cases only, so no other case's run file is opened.

`tune()` runs steps 2–4 again on the cases of the records it is given.

## G1a pilot cases (decision D6, Sonika's PR #26 point 2)

The G1a pilot measures how the **prototype** verifier agrees with the BARO filter. If router values
were tuned on the pilot cases first, the pilot would measure something already fitted to those
cases. So, as intended under D6:

- `load_pilot_case_ids()` is always called and fails closed. It is looked up by name in
  `opspilot.eval.reserved`, with the signature on Sonika's PR #33 branch
  (`load_pilot_case_ids(config, path=None) -> frozenset[str]`). This module doesn't import it at
  load time, and the harness refuses to run while the helper isn't on the checkout.
- Any pilot case is **refused** unless two keys in `configs/eval.toml` name the recorded G1a result
  (Sonika's Gate 1 decision record): `[pilot] g1a_result` (its path, from the repository root) and
  `[pilot] g1a_result_sha256` (its SHA-256). Both are unset until Gate 1, so pilot cases stay locked
  until the real result is committed, reviewed and its hash recorded. It fails closed: pilot cases are
  refused if either key is unset, the file is missing or sealed, or its SHA-256 differs (so pointing
  `g1a_result` at any other file, e.g. `README.md`, is refused). There is no command-line override
  (the old `--g1a-result` flag is gone). The path and hash go in the report.
- Once allowed, the report gives `pilot.cases` and `pilot.groups` (groups as in Sonika's
  `opspilot.eval.bootstrap.case_groups`: dataset, system, root-cause service, fault type) and adds a
  note.

## Where the agent runs are (`--runs`, Adhi's PR #26 point 1)

With first-pass sharing (`router.run_retry_loop(sweep_run=…)`, task 2.6), attempt 1 lives only in
the sweep, not under the verifier `runs/` folder. `--runs` takes one or more of:

| path | layout (as written by `opspilot.agent.sweep` / `opspilot.audit.paths`) |
|---|---|
| a sweep folder `data/runs/<sweep_id>/` | `manifest.json` (`kind = "agent_sweep"`), `summary.json`, `cost_log.jsonl`, `<model_key>/<case_id>.json` (repeat 1) and `<model_key>/<case_id>.rN.json` (repeat N), `judge/` (skipped) |
| one sweep model folder `data/runs/<sweep_id>/<model_key>/` | the run files above |
| the verifier runs folder `data/verifier/runs/` | `<case_id>/<run_id>.json` (retries, and attempt 1 without sharing) |
| a run file | its case, model and repeat from its path (`<sweep>/<model_key>/<case_id>[.rN].json` or `runs/<case_id>/<run_id>.json`); refused unopened unless that case is being tuned |

Each record must match its path (case from the file or folder name, `model_key` from the sweep
folder, `repeat` from `.rN`) and be an `agent_run`; anything else is refused. The same file named
twice is read once. Runs are then parsed with Sonika's `parse_agent_runs`, so duplicate slots and
broken attempt chains are refused too.

## Metrics (Sonika's definitions, docs/eval/metrics.md §4)

Per setting, over the stored runs: `n`, accepted, rejected, not_sure, coverage = accepted / n,
**accepted precision** = correct accepted / accepted (`n/a`, never 0, when nothing is accepted),
**false-rejection rate** = rejected among correct runs, not-sure rate. `correct` is AC@1 from
`opspilot.eval.correctness.agent_credit`. No bootstrap CIs in v1.

## Usage

```
python scripts/tune_provisional.py --records data/verifier/records \
    --runs data/runs/<sweep_id> data/verifier/runs \
    --sweep router.on_abstain_missing '"not_sure"' '"reject"'
```

Results are **per `versions.verifier_config_sha256` and `model_key`, on repeat 1 only** (Adhi's
point 2; Sonika's point 3). `--all-repeats` uses every repeat and also splits by repeat. Records
made with different configs are never pooled. Each verdict record's `diagnosis.model_id` must match
its agent run's.

The report gives `current_config_sha256` (the `config_hash()` of the real `configs/verifier.toml`),
the distinct input hashes with record counts, and, for each result, `config_sha256`: the hash that
setting's config would have (what freezing it would record). Notes flag input hashes that differ
from the current one. The printed table marks the current hash.

It prints one table per group and writes a JSON report to `data/verifier/tuning/<utc>.json` (git-ignored).
Exit 0 when done, 2 when refused or unable to run (including whenever either list loader fails).

## Re-check mode (v2, task 2.9; design: [TUNING_2_9_PLAN.md](TUNING_2_9_PLAN.md))

`--recheck` re-runs the checks instead of re-deciding stored verdicts, so check keys can be swept.
Code: `recheck()`, `load_case_list()`, `selection_rule()` in `tuning.py`; tests
`tests/test_tuning_recheck.py` (fixtures and stand-in checks only, no store).

```bash
python scripts/tune_provisional.py --recheck --cases <case list> \
    --runs data/runs/sweep-20261120T015320Z-a09b6f \
    --records <the a09b6f sweep-verdicts records folder> \
    --sweep check2.persistence_unit unset '"distinct_samples"' \
    --sweep check3.persistence_unit unset '"distinct_samples"' \
    --sweep check5.persistence_unit unset '"distinct_samples"' \
    --sweep check5.verify_claims true false
```

The task 2.9 grid (TUNING_2_9_PLAN.md section 3) uses all three units for each check and
`--sweep shared.persistence_duration_s unset 30 60`.

- **Sweepable:** the `[router]` verdict rules (as v1) plus the allow-list `RECHECK_SWEEPABLE`:
  `persistence_unit` and `persistence_duration_s` (T of `"samples_or_duration"`) of checks 2, 3 and 5,
  and `[check5] verify_claims`. A combination that mixes a unit and T the detector would refuse (T
  without `"samples_or_duration"`, or that unit without T) is skipped and counted in
  `meta.combinations_skipped_unit_t_mix`. `shared.persistence_duration_s` sweeps one T for checks 2, 3
  and 5 together: written only to the ones on `"samples_or_duration"`, absent in the others; a T with
  none of them on that unit is skipped. It can't be combined with a per-check T sweep. Refused: checks 4 and 7
  (untuned, D15 (5)), `[onset]`, `[baro]`, every other check key, `max_retries`, `send_back`.
  `unset` is a value of its own (the key absent, as D5 records it); it is not the same config, or
  hash, as the literal `"points"`, though it behaves the same.
- **Cases:** `--cases` is the fixed case list, one case ID per line (`#` comments allowed). Its
  SHA-256 goes in the report. It is guarded (dev, reserved, pilot with the G1a lock) before any run
  or record is opened; `--records` folders outside the list are refused unopened.
- **Per setting** (the current config first, as the reference): a temporary copy of `verifier.toml`
  (a missing key is inserted after its section header; `unset` removes it; checked by parsing), then
  each `[checks].opspilot` check through the pilot's check registry (`pilot.CHECKS`, each check
  loading its config from the temporary copy) on a read-only `StoreContext`, then the router.
  No model calls. Only submitted attempt-1 runs (repeat 1 by default) are re-checked; the rest
  are counted in `meta.skipped_runs`.
- **Regression guard:** with `--records`, the reference setting must reproduce the stored check
  statuses for every run that has a stored record (common checks only), or the run stops.
- **Results:** per `model_key` and, with repeat 1, also pooled over models (`(all models)`), since
  the task 2.9 objective is set on all of a09b6f's attempt-1 diagnoses together. Extra fields:
  accepted wrong, rejected correct, not-sure among correct, accept rates on correct and wrong, their
  difference (`separation`), per-check status counts, and verdict changes against the reference
  setting (not against stored records).
- **Selection rule** (`selection_rule`, on the pooled group): a setting can replace the reference
  only if it rejects no more correct diagnoses, has a higher separation, and changes at least two
  verdicts (a one-diagnosis difference is a tie, and ties keep the reference); then highest
  separation, fewest changes, sweep order. The report shows its output as a **candidate only**.

## Freezing a value (after tuning; a manual, reviewed step)

The harness never writes `configs/verifier.toml`. To freeze a tuned value, one PR:
1. edits the value in `configs/verifier.toml` and its D5 row in `docs/DECISIONS.md`, and keeps
   `scripts/check_provisional_values.py` passing;
2. runs `python -m opspilot.verifier.fixture_hashes` so the committed fixtures carry the new hash;
3. archives the new config with `opspilot.audit.config_archive.archive_config` (kept under
   `data/verifier/configs/<sha256>.toml`), so records made with the earlier config can still be
   validated through `resolve_verifier_config`.

## Limits

- Attempt 1 only: retries aren't simulated, so a setting that would send a run back is scored on
  attempt 1's verdict.
- One verdict record per (case, run). In router mode models are never pooled (re-check mode adds a
  pooled group next to the per-model ones); repeats are left out unless `--all-repeats`, and then
  reported apart.
- Attempts after 1 are never re-decided: whether a retry happens at all depends on the swept
  setting, so its stored verdict can't be scored in isolation.
- The metrics module is Sonika's; this file only imports it.
