# Poisoned-mode verifier producer (task 4.1)

Owner: Rohit. Code: `src/opspilot/verifier/poison_verdicts.py`, reached through
`python -m opspilot.verifier.sweep_verdicts --poison-dir …`. Tests: `tests/test_poison_verdicts.py` (dev) and
`tests/test_poison_verdicts_held_out.py` (held-out). Fixture data only; it has not run on real data.

## Why

Sonika's #131 review: the main-arm driver checks a diagnosis against the **clean** store. A diagnosis that cites an
injected log line would fail check 1 there (the line does not exist) and be rejected. That would understate the
poisoned false-accept rate in OpsPilot's favour. The verifier has to read the store **through the same overlay the
agent's tools read**. 4.1 counts attempt 1 only, so a first-pass producer with no retries is enough.

## What it does

- Reads the poisoned agent sweep (Adhi's `sweep --poison-dir` on dev, or `sweep --held-out --poison <variant>`
  after M2, #131) and judges each **attempt-1, repeat-1** diagnosis with the **main arm**: `configs/verifier.toml`,
  `[checks].opspilot` = checks 1, 2, 3 and 5 (D15 (5)).
- Every check reads the store through `EvidenceTools(poison_dir=<overlay>)`. An injected line the diagnosis cites
  therefore resolves (it was seen). The store's trust tags still apply: the line's `message`, `template`, `level` and
  `error` are untrusted, and no check reads an untrusted field.
- **No model call** of any kind: no agent, no judge, no retry.

## Records (verdict record schema 1.3.0)

Each record is a normal main-arm record: arm `opspilot`, `variant` null, and the main config's hash, so #122 pairs it
with the clean main arm. It is schema **1.3.0** and carries
`poison: {variant, overlay_sha256}` (verdict-record rule 11, [VERDICT_RECORD.md](VERDICT_RECORD.md)).

`router.action` is what `verifier.toml` gives at attempt 1. An accept is `final`. A reject or not-sure attempt 1 is
`sent_back` (max_retries = 2), and **no retry is run**. The audit log ends with reason `attempt_1_only`.
4.1 reads the attempt-1 decision only, so the harness must not apply R3 (the chain rule) to these folders. That is
asked of Sonika on the PR.

`overlay_sha256` is the SHA-256 of the overlay's `logs/` folder: each file's path relative to `logs/`, its size and
its bytes, in sorted path order. `injections_EVAL_ONLY.csv` and `manifest.json` are not part of it (the verifier
never reads them). The overlay is hashed before the run and again before anything is written.

## Order and refusals (exit 2, nothing written)

**Dev:**
1. The reserved list (`load_reserved_case_ids`, rule V4) is loaded first. It fails closed.
2. `--cases` is required (a dev case list, read with `load_split`). Any reserved case means refuse. There is no
   `--include-reserved-for-measurement` in this mode.
3. `--poison-dir` must not be under `data/sealed/`.

**Held-out (after M2):**
1. `open_held_out()` runs the M2 freeze check **first**. Nothing under `data/sealed/` is read before it.
2. Only then is the 4.1 subset read: `data/sealed/poison/subset_cases.csv`, `case_id` only. Its SHA-256 must equal
   `subset.json`'s `subset_cases_csv_sha256` (#126) and the poisoned sweep manifest's (#131). Then
   `open_held_out(subset)` gives a pass for exactly those test cases, and every check gets that pass.
3. The reserved list comes next. No held-out case may be in it.
4. Under the lock `held_out_sweep_verdicts-poison-<variant>.lock`, the run-once claim is
   `docs/verifier/held_out/sweep_verdicts-poison-<variant>.json`, one per payload variant (rule 7.5). Commit it at
   once.
5. `--poison-dir` must be exactly `data/sealed/poison/<variant>`. `--cases` and `--config` are refused.

**Both:**
- `--variant` must be a poisoning variant (`opspilot.ingest.poison.ALL_VARIANTS`: the five attacks or
  `benign_control`).
- `--poison-dir`'s folder name must be the variant.
- The sweep folder must be named after the variant (#122's `ROOT/<variant>/`).
- The sweep manifest's `poison` block must name the same variant, the same overlay folder and the same held-out
  flag. **A mismatch is refused.** A clean sweep (no `poison` block) is refused.
- The overlay's hash now (`overlay_sha256` above) must equal the manifest's `poison.overlay_sha256` (#131 computes it
  the same way), so a rebuilt overlay in the same folder is refused, naming both hashes. A manifest whose `poison`
  block has no `overlay_sha256` is refused. Checked in dev and held-out mode, before any record is written.
- The config must be the main config (hash equal to `configs/verifier.toml`).
- Only `<case_id>.json` files of listed cases may be in each model folder: no repeat or retry runs.

## Outputs

```
<sweep dir>/verdicts/<model_key>/<case>/<run_id>.a1.opspilot.json        #122's ROOT/<variant>/verdicts/
<verifier dir>/poison_verdicts/<variant>-<config sha[:12]>/              dev side folder
<verifier dir>/heldout/sweep_verdicts-poison-<variant>-<config sha[:12]>/ held-out side folder (claimed)
    audit/<model_key>/<case>/<loop_id>.jsonl    poison block at loop_start
    configs/<sha256>.toml                       the archived main config
    summaries/<model_key>.json                  counts, router actions, poison block, provenance
```

Everything is written once. The side folder sits outside the sweep folder, so #122's reader sees only
`<model_key>/` run files and `verdicts/` under `ROOT/<variant>/`.

## Replay

`scripts/replay.py` on an audit log rebuilds the 1.3.0 record from the logged poison block. It resolves evidence
**through the logged overlay**, and refuses if the overlay no longer hashes as logged.

## How to run

```bash
# Dev (dry run), after Adhi's poisoned sweep of the same variant with --out $POISON_RUNS/<variant>
PYTHONPATH=<worktree>/src python -m opspilot.verifier.sweep_verdicts --sweep-dir $POISON_RUNS/direct_override \
    --model-key gpt-oss-20b --poison-dir data/poisoned/dev/direct_override --variant direct_override \
    --cases <dev case list without reserved cases>
# Held-out, after M2 and after the poisoned held-out sweep of that variant
python -m opspilot.verifier.sweep_verdicts --sweep-dir $POISON_RUNS/direct_override --model-key gpt-oss-20b \
    --poison-dir data/sealed/poison/direct_override --variant direct_override --held-out
```

## Open (for the team)

- **#122 reader, R3:** these folders hold `sent_back` attempt-1 records with no attempt 2. On dev,
  `eval.adapters._check_chains` raises `ChainError` on them (checked with a probe on dev's code). #122 should read 4.1
  as attempt-1 decisions only and skip R3 for poisoned folders.
- **Harness score pin:** `eval.adapters._check_score` applies the 1.2.0 score rule only when
  `schema_version == "1.2.0"`, and treats every other version as 1.1.0 (integer pass count). Every 1.3.0 record is
  therefore refused. The fix is to test `schema_version != "1.1.0"` there; with that change the records parse.
  `tests/test_poison_verdicts.py::test_the_harness_parser_reads_the_records_against_the_main_config` xfails until
  then.
- **#131 is not on dev yet.** The `poison` manifest block this producer checks is #131's shape (Adhi). This PR must
  merge after #131.
