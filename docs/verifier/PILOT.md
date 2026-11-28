# BARO-agreement pilot runner (task 1.7)

Owner: Rohit. Code: `src/opspilot/verifier/pilot.py`. Tests: `tests/test_pilot.py`. PR
[Adhithyan245/OpsPilot#30](https://github.com/Adhithyan245/OpsPilot/pull/30).

**Status (2026-11-15):** Sonika's PR [Adhithyan245/OpsPilot#33](https://github.com/Adhithyan245/OpsPilot/pull/33)
is merged, so `splits/reserved_remeasure.json`, `splits/pilot_cases.json` and their pins
`[reserved] sha256` and `[pilot] sha256` in `configs/eval.toml` are on dev, and dev is merged into
#30. The runner reads the pilot list with Sonika's `load_pilot_case_ids()`. It is tested on
fixtures and on the real list and pin. It has **never judged a real pilot case**: that needs the
frontier sweep (task 1.4) and the team's choice of pilot model.

## Sonika's answers (rule 0.1: where each choice comes from)

Sonika (evaluation owner) answered in writing in her
[review on PR #30](https://github.com/Adhithyan245/OpsPilot/pull/30#pullrequestreview-5884474702),
submitted 2026-11-13 (UTC):

- **Pilot config.** `max_retries = 0`, one config for both arms (OpsPilot and BARO filter), and
  the config is archived. A rejected attempt 1 is then genuinely final, so R3 holds without a
  special case. The pilot also gets its own config hash, so its records can't mix with
  main-study records.
- **Pilot list.** `splits/pilot_cases.json`, published in #33: 32 cases in 22 non-reserved
  sweep groups. Its draw seed is `[pilot] seed` in `configs/eval.toml` on #33. Every pilot case
  is in the sweep.
- **Pin.** Use the existing key `[pilot] sha256` from #33 (not a new key) and fail closed if it
  is missing or different.
- **G1a denominator.** This is already decided in `docs/eval/gate1_rules.md` (G1a row) and
  `opspilot.eval.agreement` on dev. The rate counts only submitted attempt-1 diagnoses.
  Non-submitted runs are reported separately and never counted as agreeing. So
  `agree / n_judged` is right.
- **One output folder per model** (her blocker). The Gate 1 report raises a JoinError when one
  model's verdicts sit next to another model's agent runs.
- **Format.** #33's file is a plain JSON array of case IDs, the format the runner already reads.

## Running it

```bash
python -m opspilot.verifier.pilot --model-key <sweep model key> --sweep-dir <sweep output folder>
#   --model-key is required. Repeat it for an explicit list; each model gets its own folder.
#   There is no --repeat option: G1a reads repeat 1 only (Sonika's review).
```

Exit 0 prints the per-model counts and folders. Exit 2 prints `REFUSED: ...`.

**For the Gate 1 report** (`--pilot-verdicts` on `sonika/gate1-report`), pass one model's
**verdicts folder**, `<out>/<model_key>/verdicts/`. Don't pass `<out>/` or `<out>/<model_key>/`:
`summary.json`, the rankers and the audit logs aren't verdict records.

## Order and refusals

1. **Reserved groups first.** `load_reserved_case_ids()` runs before anything else. It fails
   closed if the file is missing, if `[reserved] sha256` is unset, or if the hash differs.
2. **Pilot list.** Read with Sonika's `load_pilot_case_ids()` (`opspilot.eval.reserved`, #33),
   so the runner and the Gate 1 report share one loader. `splits/pilot_cases.json` must hash to
   `[pilot] sha256` in `configs/eval.toml` (fails closed if the file is missing or the key is
   unset, malformed or different). It must be a JSON array of distinct dev case IDs; the runner
   also refuses an empty list. The runner never draws its own list. A reserved case means a
   refusal.
3. **Sweep provenance.** `<sweep_dir>/manifest.json` must exist, have `kind = "agent_sweep"`,
   and list every requested model key. Its SHA-256, `agent_version`, `roster_frozen` and
   start/resume times go into each summary, so a smoke sweep (`roster_frozen = false`) is
   visible. Every run must carry the manifest's `agent_version`.
4. **Pilot config.** `configs/verifier_pilot.toml` was `verifier.toml` with `[router]
   max_retries = 0`. **Frozen since 2026-11-25 (Sonika; PR #78):** the file is dev's version at config hash `0e7d95f3…`
   (D12), and `check_pilot_config` checks that hash; it is no longer kept in step with `verifier.toml`.
   New `verifier.toml` keys are optional (absent = unset = off / current behaviour), so every check still
   loads it. Its `[checks].opspilot` stays checks 1–3 (the G1e prototype), while `verifier.toml`'s main arm is
   checks 1, 2, 3 and 5 since D15 (5) (PR #92). (The file's own "KEEP IN SYNC" comment is left as it was, so the file stays byte-identical to dev.) `check_pilot_config` and a test refuse any other hash. The file is
   archived with `archive_config`, and its hash is the one hash on every record and ranker
   output of both arms. It's re-hashed before writing, so a change mid-run causes a refusal.
5. **Checks.** The OpsPilot arm runs `[checks].opspilot` as configured (checks 1–3 until Gate 1).
   Checks 1–5 and 7 are wired, each reading the pilot config. Check 1 always gets the run
   record.
6. **Per model, per case** (sorted case-ID order; the committed list is already sorted). The reserved list is reloaded and the case checked
   again. Then the runner reads `<sweep_dir>/<model_key>/<case_id>.json`.
   - It **refuses** a malformed or foreign run: not an agent run; wrong case or model key; a
     missing `attempt` or `repeat`; `attempt` or `repeat` other than 1; a different
     `agent_version`; or a store schema that isn't the code's.
   - A **pilot case with no stored run** goes in `no_stored_run`, not judged.
   - A run that **didn't submit** goes in `not_submitted`, not judged.
   - BARO ranks each case once, shared by all models.
7. **Write.** Nothing is written until every case is done and every hash is checked. A model
   folder that already exists causes a refusal. A ranker file that already exists (from an
   earlier model's run) must match the new one, apart from `produced_at`; otherwise the runner
   refuses.

   **After a partial run.** Every case is judged and checked before the first file is written,
   so a refusal in steps 1–6 leaves nothing behind. A failure *during* the write step (a disk
   error, say), when several `--model-key`s are given, can leave the earlier models' folders
   complete and the current model's folder partly written. A rerun with the same model keys is
   then refused, because those folders exist. To redo it, move `<out>/<model_key>/` away by hand
   for every model in the failed run (check its `summary.json`: a folder without one is
   incomplete), then rerun. The shared `rankers/` can stay; a rerun reuses them if they match.
   Never delete or edit a complete model folder whose records have already been handed on.

## Output layout

```
<verifier dir>/pilot/<pilot sha[:12]>-<config sha[:12]>/     (default data/verifier/, git-ignored, never records/)
  rankers/<case>.ranking.json, <case>.ranker_output.json      shared by all models
  <model_key>/verdicts/<case>/<run_id>.a1.{baro_filter,opspilot}.json   the G1a input for that model
  <model_key>/audit/<case>/<loop_id>.jsonl                    one audit log per judged case
  <model_key>/configs/<sha256>.toml                           the archived pilot config
  <model_key>/summary.json
```

`summary.json` (format 2.0.0) is marked "first pass, no retries". For one model it holds:
- `n_pilot_cases`, `n_judged` (the G1a denominator: submitted attempt-1 diagnoses),
  `n_same_accept_decision`, `agreement_rate` (as found), `n_not_submitted` and `n_no_stored_run`;
- `denominator`, which names the rule (`gate1_rules.md`, G1a row);
- the rows, plus the two separate lists;
- the pilot list hash, the config hash and checks, and the sweep manifest provenance.

**No Gate 1 threshold is computed or applied here**: G1a is applied in Sonika's decision record.

**Replay (rule 7.6).** The opspilot records are replayable from the audit log:

```bash
python scripts/replay.py --audit <out>/<model_key>/audit/<case>/<loop_id>.jsonl \
    --originals <out>/<model_key>/verdicts --out <a separate folder>
```

The `baro_filter` records aren't replayed yet; that's an existing limitation of
`scripts/replay.py`, listed in AUDIT_REPLAY.md. Their inputs are kept: the saved ranking in
`rankers/` and the archived config.

## Tests

`pytest -q tests/test_pilot.py` runs with no store. It covers:
- **Inputs:** a fake pilot list and reserved file, both pinned in a fake eval config, and a fake
  sweep folder with a manifest, built from the hand-made re2-tt-004 run fixture.
- **Fakes:** synthetic case IDs (the dev guard is patched to accept them), fake checks and a
  hand-built BARO ranking.
- **What they check:** every refusal above; one folder per model; reuse of the shared rankings;
  and a replay of the audit log that matches the original record.

The real pilot list, reserved file and dev split are never read for a draw.
`test_re2_tt_004_real_checks_and_baro` runs the real checks 1–3 and real BARO; it skips unless
re2-tt-004 is ingested and RCAEval is installed.

## Open points

- ~~`verifier_pilot.toml` must be re-copied whenever `verifier.toml` changes.~~ No longer: it is frozen at
  config hash `0e7d95f3…` (2026-11-25, PR #78).
- The pilot model is `[TBD: team]` (sync agenda item 33). The runner takes it as `--model-key`.
