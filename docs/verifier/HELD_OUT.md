# Held-out mode for the verifier producers (task 3.1; Stage 3/4 runs)

Owner: Rohit. Code: `src/opspilot/verifier/held_out.py` (shared), `sweep_verdicts.py --held-out`,
`src/opspilot/verifier/held_out_runs.py` (3.3, 3.4, 4.2). The main-arm driver is PR #100
(`opspilot.router.main_arm`); its held-out mode uses this module and is not in this PR (see the end).
Tests: `tests/test_verifier_held_out.py` (fixture IDs only; no real test case, label, store or model).

**This code is in `src/`, so it must be on dev before the M2 freeze record is written.** #89 freezes the
`src/` tree hash, so any change after M2 fails the freeze check.

## The rule (same as the agent's, #101)

Every held-out run:

1. **Freeze check first.** Adhi's `opspilot.agent.guards.open_held_out` (#101) calls Sonika's
   `sealed.read_freeze_record` and `sealed.assert_frozen(frozen, sealed.live_config_hashes(root))` (#89),
   against the committed `docs/eval/m2_freeze.json`. The live side covers the five configs, the `src/` tree
   and the versions, all computed by `live_config_hashes`. Only after it passes are the test case IDs read
   (IDs only). It returns a `HeldOutPass`. The verifier never opens the freeze record or the test split itself.
2. **Reserved list next** (rule V4): no held-out case may be in it (counts only in errors).
3. **Test cases only with the pass.** Every check (`run_check1`–`7`), BARO (`run_baro`) and
   `hidden_fault.run_hidden_fault` take `held_out=None`. With `None` they call Adhi's dev guard, as before.
   With a pass, they accept only the test cases it covers. A pass made any other way is refused.
4. **No labels.** No held-out producer reads a label. The tests make both label loaders fail if called.
5. **Run once** (rule 7.5; `held_out.held_out_lock` and `held_out.claim`, as strong as #101's final version and
   the driver's claim in #106, and one helper for every verifier producer):
   - **Lock:** an O_EXCL lock, `<verifier dir>/held_out_<producer>.lock`, is held for the whole run. A hard kill
     leaves it behind; delete it by hand after checking that no run is going.
   - **Claim:** the folder's own manifest, `<folder>/held_out_manifest.json` (producer, freeze record, cases,
     verifier version, start time), is written first. Straight after it comes the committed marker
     `docs/verifier/held_out/<producer>.json`, written once. The marker holds the folder **name** only, so it
     is portable. **Commit the marker as soon as the run starts**, so that no clone, other machine or changed
     `OPSPILOT_VERIFIER_DIR` can start a second run.
   - **Resume:** when a marker exists, only the same folder may be resumed, and only if all of these hold:
     the marker is committed unchanged in HEAD, it names this folder, and it shares the freeze record (and
     the case set) with the pass and with the folder's manifest. Any other folder is refused.
   - **Missing folder:** a marker whose folder (manifest) is missing is refused, so the run is never
     started again.
   - **Deleted marker (#127):** with no marker file, a new claim first runs `git log --all` on the marker
     path (`held_out.marker_history`). If the marker was ever committed, the claim is refused and the error
     names the commit that first added it, so deleting both the marker and the folder does not reset the run.
     A git error, or a marker path outside the repo, fails closed. `git log --all` sees only fetched history,
     so **commit and push** the marker the moment it is written.
   - **Interrupted claim:** a folder manifest with no marker (a crash between the two writes) is claimed on
     the next run. A folder with files but no manifest is refused.
   - The write-once producers then refuse by themselves if their outputs already exist.
6. **Freeze check again before writing.** A change during the run writes nothing.
7. **Dev and held-out never mix.** A held-out run accepts only the agent's held-out sweep, under the same
   freeze record (`manifest.held_out`, #101), and only the folder the agent's committed marker
   `docs/agent/held_out_sweep.json` names (same freeze record, committed unchanged in HEAD; #127): its top-level
   `sweep_id`, or, for a held-out poisoned sweep (task 4.1, #131; its manifest's `poison.variant`), that variant's
   own `poison[<variant>].sweep_id`. Another variant's folder, or the main sweep, is refused.
   A dev run refuses a held-out sweep.

Dev mode is unchanged: every new parameter defaults to `None` or `False`, and the dev paths, configs and
outputs are as before (the existing fixture hashes and tests are unchanged).

## Producers

| Producer | Held-out command | Output (`<verifier dir>` = `data/verifier` or `OPSPILOT_VERIFIER_DIR`) |
|---|---|---|
| Sweep verdicts, full-system variant | `python -m opspilot.verifier.sweep_verdicts --held-out --variant full_system --sweep-dir <held-out sweep> --model-key <k>` | `heldout/sweep_verdicts-full_system-<sha12>/` |
| Sweep verdicts, BARO filter + rankers | `... --held-out --arms baro_filter ...` (BARO ranks every test case) | `heldout/sweep_verdicts-baro_filter-<sha12>/` |
| 3.3 BARO-onset | `python -m opspilot.verifier.held_out_runs baro-onset --held-out` | `heldout/baro-onset-<sha12>/` |
| 3.4 path-check sanity | `python -m opspilot.verifier.held_out_runs path-sanity --held-out` | `heldout/path-sanity-<sha12>/` |
| 4.2 hidden-fault | `python -m opspilot.verifier.held_out_runs hidden-fault --held-out --sweep-dir <held-out sweep> --model-key <k>` | `heldout/hidden-fault-<sha12>/` |
| Main-arm driver (opspilot main arm with retries, BARO filter, rankers) | `python -m opspilot.router.main_arm --held-out --sweep-dir <held-out sweep> --model-key <k>` (PR on #100 + #104; [MAIN_ARM.md](MAIN_ARM.md#held-out-mode-task-31-after-m2)) | `heldout/main_arm-<model_key>-<sha12>/` |

`<sha12>` is the config hash of the mode's config (`verifier.toml`; `verifier_full_system.toml` for the
full-system variant). G1e (`sweep_verdicts` with both arms and the pilot config) has no held-out mode: it
is a Gate 1 input on dev.

Each `held_out_runs` task also has a dev mode, to time it on a few non-reserved dev cases (the agreed step
before the held-out runs): `--cases <dev csv>`. Dev output goes to `stage34_dev/`. No marker is written in dev
mode.

### 3.4: label-free

Check 4's pure core runs on **every valid service** of each test case, along the shortest directed call path
to the symptom service (the same judgement as the dev measurement `scripts/check4_vacuous.py`; the helpers
moved unchanged to `opspilot.verifier.path_sanity`). The true root cause and the plan's "random wrong
services" are picked in Sonika's sealed read (recorded re-reads allowed, per her #37 correction), so there is no seed or sample size to decide here.
Cases without traces are recorded with `services: null`.

### 3.3: status counts

`summary.json` counts each case three ways, each named for its source:
- `ranker_output_status_counts`: `ok`, `no_anomaly` or `error`, the names the ranker-output records carry.
- `ranking_status_counts`: BARO's ranking file, `ok`, `no_anomaly` or `abstain`. Its `abstain` is the ranker
  output's `error`.
- `onset_status_counts`: how the case onset was found, `ok`, `no_onset`, `cut_off` or `no_data`.

There is no unqualified `status_counts` key.

### 4.2: conditions

`hidden_fault.CONDITIONS` holds the six conditions the team signed off on issue #37 (Adhi, Pavani, Sonika and
Rohit, 2026-11-28): `cpu`, `mem`, `disk`, `socket`, `delay` and `loss`, one at a time. There is no f1–f5
condition: #111 drops those entries from the library. `CONDITIONS_SIGNED_OFF = True`; the held-out run would
refuse if it were `False`. Both live in `src/`, so the `src/` tree hash freezes them. A caller cannot pass other
conditions in held-out mode. The summary's `by_condition` follows #37's reporting rule: per condition, the arm's
accept rate on the diagnoses whose claimed type was hidden, with the accepts listed for Sonika's sealed read,
which decides how many are wrong.

## Not covered here

- ~~The main-arm driver's held-out mode.~~ Now covered (`rohit/main-arm-held-out`, a PR on #100 with this PR merged
  in): the producer is `main_arm-<model_key>` (table above). Its run-once claim is its own, not
  `claim_folder`: a committed marker `docs/verifier/held_out/main_arm-<model_key>.json` plus a lock, as strong as
  #101's (MAIN_ARM.md, held-out mode, item 4).
  Follow-up (from dev's version of this note): once #106 is on dev, the driver can call `held_out.claim` and
  `held_out.held_out_lock` instead of its own copy, so there is one claim helper.
- `scripts/replay.py` replays held-out audit logs from the recorded checks (default mode). Its re-run mode
  takes an injected `verify` and has no held-out pass yet.
- The worktree / editable-install hazard is handled by #101 (fce14da): `open_held_out` refuses when the
  running `opspilot` is not the `src/` under the hashed root, and every producer here goes through it.
