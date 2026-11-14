# Tuning harness (task 2.9, prototype)

Owner: Rohit. Code: `src/opspilot/verifier/tuning.py`, CLI `scripts/tune_provisional.py`.
Tests: `tests/test_tuning.py` (fixtures only). Reviewer: Sonika (it uses her guards and metrics).

> **Prototype, dev only.** Task 2.9 tunes thresholds on dev, tracks false rejection, and freezes all
> parameters at M2. This harness only **reports** results per setting. It never writes
> `configs/verifier.toml`; choosing and freezing values stays a manual, reviewed step (D5,
> condition 2). It can't run on real data yet: Sonika's `load_reserved_case_ids()` fails closed until
> the D4 reserved groups are drawn and their hash is recorded in `configs/eval.toml [reserved]`.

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

## Guards (before anything else is read)

1. Every verdict record in `--records` is checked against `verdict_record.v1.json` first, so a
   malformed record stops the run with exit 2 and names its file (Adhi's PR #26 point 3).
2. Every case passes Sonika's `opspilot.eval.io.assert_dev_cases` (`splits/dev.csv`), so no test
   case is read (rule 7.1).
3. Then Sonika's `opspilot.eval.reserved.load_reserved_case_ids(EvalConfig.load())`. Any reserved
   case is refused, and so is any error from the helper (missing file, hash mismatch, unset hash).
4. Only after that does the CLI read agent runs, the dev labels (kept for those cases only) and valid
   services (`opspilot.eval.services.valid_services_by_case`). Agent-run files are picked **by path**
   for the guarded cases only, so no other case's run file is opened (see below).

## Where the agent runs are (`--runs`, Adhi's PR #26 point 1)

With first-pass sharing (`router.run_retry_loop(sweep_run=…)`, task 2.6), attempt 1 lives only in
the sweep, not under the verifier `runs/` folder. `--runs` takes one or more of:

| path | layout (as written by `opspilot.agent.sweep` / `opspilot.audit.paths`) |
|---|---|
| a sweep folder `data/runs/<sweep_id>/` | `manifest.json` (`kind = "agent_sweep"`), `summary.json`, `cost_log.jsonl`, `<model_key>/<case_id>.json` (repeat 1) and `<model_key>/<case_id>.rN.json` (repeat N), `judge/` (skipped) |
| one sweep model folder `data/runs/<sweep_id>/<model_key>/` | the run files above |
| the verifier runs folder `data/verifier/runs/` | `<case_id>/<run_id>.json` (retries, and attempt 1 without sharing) |
| a run file | read as given; its case must be one being tuned |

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

Results are **per `model_key`, on repeat 1 only** (Adhi's point 2). `--all-repeats` uses every
repeat and reports per `model_key` and repeat. Each verdict record's `diagnosis.model_id` must match
its agent run's. The report also lists the distinct `versions.verifier_config_sha256` values seen,
with record counts (point 4), and notes when there is more than one.

It prints one table per group and writes a JSON report to `data/verifier/tuning/<utc>.json` (git-ignored).
Exit 0 when done, 2 when refused or unable to run. Today it exits 2 on real data (no reserved list).

## Limits

- Attempt 1 only: retries aren't simulated, so a setting that would send a run back is scored on
  attempt 1's verdict.
- One verdict record per (case, run). Models are never pooled; repeats are left out unless
  `--all-repeats`, and then reported apart.
- Attempts after 1 are never re-decided: whether a retry happens at all depends on the swept
  setting, so its stored verdict can't be scored in isolation.
- The metrics module is Sonika's; this file only imports it.
