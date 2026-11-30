# Sweep verdicts (G1e, and the Stage 2 full-system and BARO modes)

Owner: Rohit. Code: `src/opspilot/verifier/sweep_verdicts.py`. Tests: `tests/test_sweep_verdicts.py`.

Task 4.1's poisoned mode (`--poison-dir <overlay> --variant <payload variant>`: main arm, attempt 1, checks read
through the agent's overlay) is a separate producer behind the same CLI: [POISON_VERDICTS.md](POISON_VERDICTS.md).

## Stage 2 modes (PR #92, D15 (5); for the 2026-12-01 dev dry run)

The runner has three modes. Each output folder holds one config, so one config hash, which is what the harness
needs: one hash per (arm, variant) (#90, `adapters.verifier_group_versions`).

| Mode | Arms | Config (default) | Records | Output folder |
|---|---|---|---|---|
| default (G1e, below) | opspilot + baro_filter | `verifier_pilot.toml` (frozen at `0e7d95f3…`: checks 1–3, `max_retries = 0`) | both arms, `variant` null | `<sweep>-<sha12>/` |
| `--variant full_system` | opspilot only | `verifier_full_system.toml` (checks 1–5 and 7, `max_retries = 0`) | opspilot, `variant = "full_system"`, always final | `<sweep>-full_system-<sha12>/` |
| `--arms baro_filter` | baro_filter only, plus BARO ranker output | `verifier.toml` only (the main config; any other is refused) | baro_filter, `variant` null | `<sweep>-baro_filter-<sha12>/` |

- **Why `--arms baro_filter`.** The main OpsPilot arm (checks 1, 2, 3, 5; `max_retries = 2`) is made by the
  retry loop with `configs/verifier.toml`. #90's `check_ranker_config_hashes` requires the ranker output to carry
  the same hash as every main-variant group, so `baro_filter` records and rankers must be made with
  `verifier.toml` too, not with the pilot config. A `baro_filter` record is always final, so `max_retries = 2`
  doesn't matter for it.
- **Why the full-system variant has no BARO.** BARO is the same for both OpsPilot configurations, and
  `baro_filter.py` takes the main ranking only. The full-system group has no rankers, so #90 does not compare it.
- **Config archive.** The two Stage 2 modes archive their config in the output folder and also at
  `<verifier dir>/configs/<hash>.toml`, where the retry loop archives `verifier.toml`. So the harness resolves
  every hash with `OPSPILOT_VERIFIER_DIR=<verifier dir>`.
- **In step.** `verifier_full_system.toml` must equal `verifier.toml` except `[checks].opspilot` and `[router]
  max_retries`, both pinned (`pilot.check_derived_config`, `check_full_system_config`). After any edit to
  `verifier.toml`, copy it again and set the two keys. The pilot config is not kept in step: it is frozen at
  config hash `0e7d95f3…` (D12, PR #78; `check_pilot_config` checks the hash), with checks 1–3.
- Everything else is as for G1e below: the reserved list first, reserved cases only behind
  `--include-reserved-for-measurement`, stored attempt-1 repeat-1 runs only, no model calls (tests block the
  agent modules and the network), each model's outputs written once, and audit logs that replay
  (`scripts/replay.py`). The full-system logs record the variant, so replay rebuilds the same records.

```bash
python -m opspilot.verifier.sweep_verdicts --sweep-dir <dry-run sweep> --cases <dev case list> \
    --model-key gpt-oss-20b --variant full_system [--include-reserved-for-measurement]
python -m opspilot.verifier.sweep_verdicts --sweep-dir <dry-run sweep> --cases <dev case list> \
    --model-key gpt-oss-20b --arms baro_filter [--include-reserved-for-measurement]
```

**Not here:** the multi-case driver that runs the main arm through the retry loop (`router.run_retry_loop` with
Adhi's `agent.integration.make_diagnose`, `sweep_run=` for first-pass sharing). Who writes it is being agreed with
Adhi. **Open for Sonika:** `main_study --sweep-verdicts` reads one folder, and the main arm's records, the
`baro_filter` mode's records and the full-system records are in three folders.

## Held-out mode (`--held-out`, after M2)

With `--variant full_system` or `--arms baro_filter` only. The M2 freeze check runs first (Adhi's
`open_held_out`, #101), then the reserved list. The sweep must be the agent's held-out sweep under the same
freeze record. Every test case is judged (BARO ranks all of them), and the output goes to
`<verifier dir>/heldout/sweep_verdicts-<mode>-<sha12>/`, with one held-out folder per mode. `--cases` and the
reserved flag are refused. Details: [HELD_OUT.md](HELD_OUT.md).

## G1e (the default mode)

**Status (2026-11-21):** built and tested on fixtures, plus the real checks 1–3 and real BARO on
`re2-tt-004`. **Not run on the sweep yet.** Choices A, B and C below are waiting for Sonika's OK on the PR.

## What it does

It judges the frontier sweep's stored attempt-1, repeat-1 agent runs (task 1.4) of **every case in the
sweep's case list** with both verifier arms: OpsPilot (`[checks].opspilot`, checks 1–3 until Gate 1) and
the BARO-agreement filter. It also writes BARO ranker output for **every case in the list**, whether or not any
model submitted a diagnosis for it (the report's `--ranker-dir` needs all of them). These are the Gate 1
report's `--sweep-verdicts` and `--ranker-dir` inputs (G1e; matched precision at `c_ops`).

**It makes no model call of any kind:** no agent, no judge, no retry. The router's action is computed
and recorded but never executed. The module imports nothing that calls a model or runs the retry loop. A
test checks that statically, and another runs the whole pipeline with those modules and the network
blocked.

The per-case judging is the pilot's own code (`pilot.Judge`, `pilot.write_audit`), so the pilot (task 1.7)
and this runner judge the same way.

## Choices that need Sonika's OK

- **A. The config is `configs/verifier_pilot.toml`, not `configs/verifier.toml`.** When chosen, the two
  files differed only in `[router] max_retries = 0`; since 2026-11-25 (PR #78) the pilot config is frozen at
  config hash `0e7d95f3…` and `pilot.check_pilot_config` checks that hash, not equality with `verifier.toml`. With `verifier.toml`
  (`max_retries = 2`), a rejected or Not sure attempt 1 is recorded as `router.action = "sent_back"`. The
  sweep has no attempt 2, so the report's R3 chain check (`adapters._check_chains`) raises `ChainError`.
  `build_sweep` does not catch that error, so the whole report would fail. Recording `"final"` under
  `verifier.toml` would be false, and the validator refuses it. With `max_retries = 0` every attempt 1 is
  genuinely final, as in the pilot (Sonika's PR #30 answer).

  Consequence: the sweep verdicts carry the **pilot's config hash**, so the pilot and sweep records are
  comparable. The test `test_why_choice_a_the_main_config_breaks_the_reports_chain_rule` shows the failure.
- **B. Reserved cases only behind `--include-reserved-for-measurement`.** Without the flag, a case list
  that holds any reserved case (D6) is refused. The refusal names only the count (7 of the 60 sweep cases
  on dev). With the flag:
  - reserved cases are judged and count in every count, for measurement only;
  - their records and ranker output are written, because R5 needs a record for every submitted diagnosis;
  - **no per-case result of a reserved case is printed, put in a summary or named in an error.** The
    summaries hold reserved counts only, and an error on a reserved case has its case ID (and so its path)
    removed;
  - the audit logs and records on disk do hold reserved case IDs: they are the records the report and
    replay need, not printed output.

  Basis: Sonika's spec and the Gate 1 report's G1e note ("They are INCLUDED in this measurement").
  `docs/eval/split_spec.md` §8 names only G1b and G1d as measurements where reserved groups count
  normally. **Adding G1e there (or recording it in DECISIONS.md) is Sonika's call.**
- **C. Layout:** one tree the report reads directly, instead of the pilot's per-model folders. That way
  `--sweep-verdicts` can cover all three models at once, and `--ranker-dir` holds ranker-output records
  only (the report's loader rejects a BARO `.ranking.json` or a `summary.json` in its input folder).

```
<verifier dir>/sweep_verdicts/<sweep folder name>-<config sha[:12]>/      (default data/verifier/, git-ignored)
  verdicts/<model_key>/<case>/<run_id>.a1.{opspilot,baro_filter}.json   --sweep-verdicts .../verdicts
  rankers/ranker_output/<case>.ranker_output.json                       --ranker-dir .../rankers/ranker_output
  rankers/ranking/<case>.ranking.json                                   BARO's full ranking (not a record)
  audit/<model_key>/<case>/<loop_id>.jsonl                              one audit log per judged run
  configs/<sha256>.toml                                                 the archived config
  summaries/<model_key>.json                                            counts; rows for non-reserved cases only
```

## Running it (only after the PR is approved)

```bash
python -m opspilot.verifier.sweep_verdicts --sweep-dir data/runs/sweep-20261120T015320Z-a09b6f \
    --model-key gpt-oss-20b --model-key qwen3-14b --model-key qwen3-8b \
    --include-reserved-for-measurement
```

- `--cases` defaults to `splits/dev_sweep60.csv`, read with Sonika's `load_split` (dev only) and judged
  in case-ID order. `--config` defaults to `configs/verifier_pilot.toml`.
- There is no `--repeat` or `--attempt` option.
- Exit 0 prints the per-model counts and the two report folders. Exit 2 prints `REFUSED: ...`.

**Fixed 2026-11-22 (PR from `rohit/sweep-verdicts-rank-all`).** The first real run (#64's code) ranked a case only
when some model had submitted a diagnosis for it, like the pilot does. It wrote ranker output for 50 of the 60 cases;
the 10 missing ones are the cases with no submitted diagnosis from any model, and none of them is reserved. That
output is kept, renamed `…-incomplete-50rankers`, and is not used.

## Feeding the Gate 1 report

The report checks every verdict record against the config its hash names
(`opspilot.eval.verifier_config.resolve_verifier_config`). It looks for that config in
`$OPSPILOT_VERIFIER_DIR/configs/<hash>.toml`, or in `data/verifier/configs/` when the variable is unset.
After that it falls back only to `configs/verifier.toml`, which has a different hash (choice A).
It does **not** look in `<out>/configs/`, and `gate1_report` has no option for it (found in the #63 review).
So **set `OPSPILOT_VERIFIER_DIR=<out>` for the report command**, so the report reads the config archived
with these verdicts:

```bash
OUT=data/verifier/sweep_verdicts/sweep-20261120T015320Z-a09b6f-<config sha[:12]>   # printed as out_dir
OPSPILOT_VERIFIER_DIR="$OUT" python -m opspilot.eval.gate1_report \
    --sweep data/runs/sweep-20261120T015320Z-a09b6f --out reports/gate1 \
    --sweep-verdicts "$OUT/verdicts" --ranker-dir "$OUT/rankers/ranker_output"
#   plus the report's other options (--pilot-verdicts, --pilot-model, ...) as needed
```

Without the variable, the report only works if a copy of the config happens to be in
`data/verifier/configs/`. The pilot run leaves one there, with the same hash, but don't rely on it.
`test_the_report_finds_the_archived_config_through_OPSPILOT_VERIFIER_DIR` checks that the report finds the
config this way with no copy in `data/verifier/configs/`, and that it refuses without the variable.

Replay one opspilot record (rule 7.6):

```bash
python scripts/replay.py --audit <out>/audit/<model_key>/<case>/<loop_id>.jsonl \
    --originals <out>/verdicts/<model_key> --out <a separate folder>
```

## Order and refusals

1. `load_reserved_case_ids()` runs first and fails closed.
2. The config must be the frozen pilot config, config hash `0e7d95f3…` (choice A; PR #78).
3. Case list: a list holding reserved cases without the flag is refused (choice B, count only).
4. The sweep `manifest.json` must be an agent sweep listing every requested model key. Each model folder
   may hold only `<case_id>.json` files for listed cases. A repeat file (`.rN`), a subfolder or an
   unlisted case is refused. A listed case with no file is counted as "no stored run".
5. BARO ranks every listed case once, shared by all models, before any judging, including cases where no model
   submitted. The summaries record `n_cases_ranked`; a run that leaves a case unranked writes nothing.
   Then, per model and per case:
   - the reserved list is reloaded and must not have changed;
   - the run must be attempt 1, repeat 1, with the right case, model key and `agent_version`, and the
     code's store schema;
   - a non-submitted run is counted, not judged;
   - every record must carry the config hash and `router.action = "final"`.
6. Nothing is written until every case is judged and the config is re-hashed. Each model's verdicts,
   audit logs and summary are written once. A ranker file that already exists must match the new one,
   apart from `produced_at`.
