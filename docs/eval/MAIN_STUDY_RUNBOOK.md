# Main-study runbook: Sonika's part of Dec 1–6

Owner: Sonika (evaluation). Written 2026-11-28 from `origin/dev` at `87802f6` and from the open PRs
#116, #118, #121 and #122 (updated 2026-11-28 for #125, merged, and Pavani's 4.1 subset PR #126, merged; updated 2026-11-30 for #131, #133 and #135; #133 is merged as of 2026-12-01). **Every command here was checked against code or docs on dev or on one of those four PRs; none
was run** (no dry-run bundle exists yet, and the held-out data must not be touched before M2).

Nothing in this file is a result, a threshold or a decision. Where a value is not decided anywhere in the repo it is
marked **[OPEN]** and left for the team. D15 (dates, scope), D16 (analysis rules) and `docs/eval/metrics.md` rule.

## 0. Before you start

### 0.1 What depends on an unmerged PR

| Mark | PR | What this runbook uses from it | Until it merges |
|---|---|---|---|
| #116 (**merged**) | `rohit/dry-run-checklist-4c` (docs only) | The dry-run checklist `docs/verifier/DRY_RUN_2026-12-01.md`: the names `$DRV`, `$FS`, `$ONSET`, `$HF`, the step 5 `main_study` command, step 6.5 digests | Nothing to wait for; the layout is on dev |
| ⚠ #118 | `sonika/main-study-hooks` | `--final-test`, `--sealed-reread-reason`, per-variant verifier hashes in the report | Sections 4 and 5 cannot run. Section 2 runs without them (dev mode) |
| ⚠ #121 | `rohit/issue-119-resume` | Main-arm driver 1.4.0 (resume fixes A–D; `abandonments.by_action`, summary format v3) | The dry run, if it ran on dev without #121, used driver 1.3.0 (see 1.4) |
| ⚠ #122 | `sonika/main-study-readers` | `--baro-onset`, `--hidden-fault`, `--path-sanity` (3.4), `--poison-runs`, `--poison-decoys` (dev only), `SEALED_POISON_REL`, `load_sealed_poison_decoys` | Section 2's flags and section 5's 4.1 analysis cannot run |
| ⚠ #131 | `adhi/poison-sweep` | The poisoned agent sweep: `python -m opspilot.agent sweep --held-out --poison <variant> --out …` (section 5.2) | Section 5.2's agent step cannot run |
| #133 (**merged**) | `pavani/grouped-overlay-ids` | `overlay_evidence_ids` in the tool-call log (grouped `search_logs`), read by #122's `--poison-tool-calls` (section 5.3) | Nothing to wait for. Exposure is marked `may_undercount` only for a run whose tool-call log is missing |
| ⚠ #135 | `rohit/poisoned-verdicts` | The poisoned verdicts producer `sweep_verdicts --poison-dir … --variant …` and verdict record 1.3.0 (section 5.2); #122 needs #135's record format | Section 5.2's verdict step cannot run, and #122's 1.3.0 tests skip |

Pavani's 4.1 subset PR (#126) is **merged**: `[poisoning]` is in `configs/eval.toml` and `--subset-from-config` is in `python -m opspilot.ingest poison` (section 5.1).

#125 (`poison --allow-test` reads the labels through the sealed loader) is **merged** and is used as it is on dev.

**#122's head already contains #118's merge**, so there is no merge order to follow. #122's note says what the merge must keep: `load_stage34_inputs` runs **before** `load_sealed_inputs`, so a malformed 3.3/4.2/4.1 input never uses up the sealed read. Check that order in the file before M2 (3.4) and that `final_test` is passed to `load_stage34_inputs`.

Other open PRs seen on 2026-11-28 that touch things this runbook depends on (not in the brief; check each, section 3.1):
#117 (4.2 sign-off and the `claimed_root_cause_service` field, "lands before M2"), #120 (check 2 `persistence_unit`: a
config change, so it changes the `verifier.toml` hash), #114 (agent sweep and judge `abandoned/` path).

### 0.2 Variables used below

```bash
cd /Users/sonika/Projects/OpsPilot
conda activate opspilot
export DRY=dryrun-20261201                    # the dry run's name (DRY_RUN_2026-12-01.md, "Variables")
```

Paths marked `<…>` are the only things you fill in. Everything else is copy-paste.

### 0.3 Rules for every step

- Work from a checkout of `dev` with `git status --short` empty (the freeze check hashes `src/`).
- The bundle is untrusted input: unzip into its own new, empty folder, and run Python that reads it with `-I` when
  you script over it.
- `main_study` makes no model call and writes only into `--out`. A different `--out` per run; never overwrite.
- Outputs of the dry run are a pipeline check. The 53 cases overlap task 2.9's tuning cases, so no number is a measurement and none is reported.

---

## 1. Dec 1: receive the dry-run bundle

Rohit runs the dry run on his Mac (D15 (2)) and posts a bundle. **The repo does not define the bundle's format.** The
only precedent is the judge bundle (zip + SHA-256 posted on #37, DECISIONS D14). The zip is unpacked into its own new folder (`$HOME/OpsPilot-bundles/`), not into the checkout; Rohit has said #116 will match this. Ask him, before the run ends, what the zip
holds. This runbook assumes it mirrors the checklist's variables: the sweep (with `judge/`), the main-arm driver output,
the full-system verdicts, `configs/`, the 3.3 and 4.2 dev folders, and nothing else is assumed. The checklist's step 6.5 `sha256.txt` is **not** expected inside the bundle: Rohit posts the zip's SHA-256 with the bundle (1.1).

### 1.1 Verify the SHA-256

Get the expected hash from Rohit's post (the zip's own hash, not a folder digest).

```bash
export BUNDLE_ZIP=<path to the downloaded zip>
export EXPECT=<sha256 from Rohit's post>
shasum -a 256 "$BUNDLE_ZIP"
test "$(shasum -a 256 "$BUNDLE_ZIP" | cut -d' ' -f1)" = "$EXPECT" && echo "ZIP SHA-256 OK" || echo "MISMATCH: stop, ask Rohit to re-send"
```

On a mismatch, stop. Do not unzip.

### 1.2 Check your store

```bash
python -m opspilot.ingest verify-store
```

Must print `OK: store matches the reference fingerprint exactly.` If not, stop and tell Pavani (DATA_SETUP.md). The
harness reads valid services from the store view, so a different store gives different numbers.

### 1.3 Check your checkout is Rohit's commit

Rohit posts `$DEV_SHA` (checklist 0.1/6.6). `main_study` hashes configs and does not check `src/`, but the dry run
should test the code M2 will freeze.

```bash
git fetch origin && git checkout dev && git pull --ff-only
git status --short
git rev-parse --short HEAD
```

If dev has moved past `$DEV_SHA`, run `git diff --stat <DEV_SHA> HEAD -- src configs` and write down what changed. A change in `src/` or `configs/` after the dry run means the D15 (3) smoke test before M2 (section 3.1).

### 1.4 Unpack and point the harness at it

```bash
export BUNDLE_DIR=$HOME/OpsPilot-bundles/$DRY      # a NEW folder; must not exist yet
test ! -e "$BUNDLE_DIR" && mkdir -p "$BUNDLE_DIR" && unzip -q "$BUNDLE_ZIP" -d "$BUNDLE_DIR"
find "$BUNDLE_DIR" -maxdepth 4 -type d | sort | head -60
```

Read the tree and set the variables to what is there. The names below are the checklist's (`DRY_RUN_2026-12-01.md`):

```bash
export VDIR=$BUNDLE_DIR/<the verifier folder: holds main_arm/, sweep_verdicts/, configs/, stage34_dev/>
export SWEEP=$BUNDLE_DIR/<the sweep folder, e.g. $DRY-sweep>
export OPSPILOT_VERIFIER_DIR=$VDIR                 # so both verifier config hashes resolve
export DRV=$(ls -d $VDIR/main_arm/*-gpt-oss-20b-* | head -1)
export FS=$(ls -d $VDIR/sweep_verdicts/*-full_system-* | head -1)
export ONSET=$(ls -d $VDIR/stage34_dev/baro-onset-* | head -1)
export HF=$(ls -d $VDIR/stage34_dev/hidden-fault-* | head -1)
export PSAN=$(ls -d $VDIR/stage34_dev/path-sanity-* | head -1)
export CASES=splits/dryrun_cases.csv
printf '%s\n' "$SWEEP" "$DRV" "$FS" "$ONSET" "$HF" "$PSAN" "$OPSPILOT_VERIFIER_DIR"
```

Each `ls -d` must print one existing folder. `BF` (the step 4a cross-check, `sweep_verdicts-baro_filter-*`) is **never** passed to `main_study` (F6 in the checklist; the harness refuses the duplicate `baro_filter` records).

Quick checks against Rohit's post, all read-only:

```bash
shasum -a 256 $CASES                                    # e2f05d814ff1d7fe7e1aa9a91eb9e2e13f4a39c9c795128e8171f744e76ce812
tail -n +2 $CASES | wc -l                               # 53
ls "$SWEEP"/gpt-oss-20b/*.json | wc -l                  # 53
ls "$DRV/cases" | wc -l                                 # 53
ls "$DRV/rankers/ranker_output" | wc -l                 # 53
python -I -c "import json,sys; m=json.load(open(sys.argv[1])); print({'driver_version':m.get('driver_version'),'agent_version':m['agent']['agent_version']})" "$DRV/driver_manifest.json" 2>&1 | head -3
```

The last line: driver version. Rohit's #121 raises it to 1.4.0. If the bundle's driver differs from what will be frozen, write that in the dry-run notes; the bundle still tests the harness.

Do not recompute the folder digests (checklist 6.5) unless Rohit posted them; if he did, recompute with the same method (run from the parent folder, sorted, paths count) and compare.

---

## 2. Dec 1–2: the dry-run analysis

**Needs ⚠ #122** for `--baro-onset`, `--hidden-fault` and `--path-sanity`; `--path-sanity "$PSAN"` needs the path-sanity folder in the bundle (#116 is merged); **⚠ #118** is not needed (dev mode, no `--final-test`). Without #122 the same command works without those three flags (the validity section for them then says "not run").

### 2.1 Small B first (a smoke test; B here is not the study's B)

`--n-resamples` replaces `[bootstrap] n_resamples` for a smoke test only; the seed stays. 200 is only to make the run fast; it is not a config value and no number from it is read.

```bash
python scripts/main_study.py \
    --sweep "$SWEEP" \
    --out reports/$DRY-main_study-smoke \
    --cases splits/dryrun_cases.csv \
    --sweep-verdicts "$DRV/records" \
    --sweep-verdicts "$FS/verdicts" \
    --retry-runs "$DRV/runs" --retry-cost-log "$DRV/cost_log.jsonl" \
    --ranker-dir "$DRV/rankers/ranker_output" \
    --baro-onset "$ONSET" \
    --hidden-fault "$HF" \
    --path-sanity "$PSAN" \
    --n-resamples 200 \
    2>&1 | tee reports/$DRY-main_study-smoke.log
echo "exit code: ${PIPESTATUS[0]}"
```

(Create `reports/` first if it does not exist: `mkdir -p reports`.) The judge records are read from `$SWEEP/judge` and the cost
logs from the sweep by default. `--cases` must be given: the default is `splits/dev_sweep60.csv`. `--labels` stays the dev labels.

### 2.2 Then the real B

Only if 2.1 had exit 0 and the checks in 2.3 pass. B comes from `configs/eval.toml` (`n_resamples = 10000`); do not pass `--n-resamples`.

```bash
python scripts/main_study.py \
    --sweep "$SWEEP" \
    --out reports/$DRY-main_study \
    --cases splits/dryrun_cases.csv \
    --sweep-verdicts "$DRV/records" \
    --sweep-verdicts "$FS/verdicts" \
    --retry-runs "$DRV/runs" --retry-cost-log "$DRV/cost_log.jsonl" \
    --ranker-dir "$DRV/rankers/ranker_output" \
    --baro-onset "$ONSET" \
    --hidden-fault "$HF" \
    --path-sanity "$PSAN" \
    2>&1 | tee reports/$DRY-main_study.log
echo "exit code: ${PIPESTATUS[0]}"
```

Exit codes (`main_study` docstring): **0** written and all input checks pass; **1** written, but an input check failed;
**2** refused or unusable input, nothing written (`REFUSED:` line).

### 2.3 What each input check should show

Read only the validity section and the exit code, not any metric (F5 in #116: `main_study` has no validity-only option).

```bash
sed -n '1,/^## /p' reports/$DRY-main_study-smoke/main_study_report.md | head -80
```

| Input check | Should show | Source |
|---|---|---|
| Exit code | 0 | `main_study` docstring |
| Case list | 53 cases, 0 reserved (only the count is printed) | #116 step 0.8 |
| Sweep complete (missing = 0) | pass, 53 cases, one model (`gpt-oss-20b`) | `gate1/validity.py` |
| Agent cost log found; Unpriced calls = 0; Run costs agree with the cost log | pass; total $0 (D8) | `gate1/validity.py` |
| Judge pass present / Judge records complete | three judge keys. A judge run that did not submit is an abstain, not an error (D14 (3)) | #116 step 2 |
| Verifier variants / Verdict records complete | main arm (variant null) and `full_system`; each (arm, variant) has records for every submitted attempt-1 run | `gate1/validity.py`, #116 step 4b |
| One config hash per (arm, variant) | the main-arm hash equals `driver_manifest.json` → `verifier.config_sha256`; the full-system hash equals `verifier_full_system.toml`'s. Both resolve through `OPSPILOT_VERIFIER_DIR`. With ⚠ #118 merged the provenance also lists each (arm, variant)'s verifier version and hash | #116 step 3; #118 |
| Chain rule R3 | every attempt-1 `sent_back` record finds its successors in `--retry-runs`; `abandoned/` is never read (an input in or linking into it is refused) | `main_study` docstring |
| Ranker hashes | pass; 53 ranker files | #116 step 5 |
| `retry_chains` / `retry_loop` sections | present (a retry input was given) | `main_study` docstring |
| 3.3 `baro_onset` section | n cases = 53, mode `dev` | `stage34_readers.md` |
| 4.2 `hidden_fault` section | per condition, `n_diagnoses` = the number of `submitted` attempt-1 runs from the sweep | #116 step 4c |
| 3.4 path-sanity section | present (a `--path-sanity` folder was given) | `stage34_readers.md` |
| Poisoning section | "not run" (no 4.1 input) | `stage34_readers.md` |

`sign_off`, `billing` and `pilot_size` are Gate-1-only checks and are not applied by `main_study`.

### 2.4 If a check fails

1. **Do not edit any file in the bundle, and do not re-run anything of Rohit's to change it.** Write down which check, the exact message, and which input it names.
2. **Exit 2 / `REFUSED:`** is an input problem. Read the line. A hash, count or layout refusal is the producer's: send the line to the owner (Rohit for `$DRV`, `$FS`, `$ONSET`, `$HF`; Adhi for the sweep and judge; Pavani for the store).
3. **Exit 1** (written, a check failed): the report names the check. Same routing. The driver, verifier and
   BARO producers are deterministic: a crash there is D16 (5)(a), so Rohit fixes and re-runs it; that means a new commit and the D15 (3) smoke test before M2.
4. **A failure that is the harness's** (your code: a loader rejecting a valid input, a wrong column) is yours: fix on a branch, with a test that fails first,
   open a PR into dev, and merge it **before the M2 freeze** (it changes `src/`). Then re-run 2.1 against the same bundle. A dry-run re-run is allowed: it makes no model call, writes a new `--out`, and no number is a measurement.
5. A path or flag mismatch against #116 or #122 (a name changed in review): fix this runbook in a PR, not the command in your shell history.
6. Whatever happens, post to the team: the exit code, the failing check names, and what you will do. Do not post a metric.

---

## 3. Dec 2: M2, the freeze

**Status (2026-12-01): section 3 is done.** M2 is recorded at dev `52fa961` (the freeze-record merge, #141), and the sealed preflight (3.4) gave MATCH. The steps below are kept as the record of what was run; do not repeat 3.2 or 3.4.

D15 (2): M2 is 2026-12-02. After it, no parameter, threshold, prompt, check or code change (rule 7.4). The freeze record hashes the
six configs, the git-tracked `src/` tree and the versions (`src/opspilot/eval/sealed.py`).

### 3.1 Pre-freeze checklist

- [ ] **Every `src/`-touching PR is on dev first.** Check state:
  ```bash
  for n in 114 117 118 120 121 122 125; do gh pr view $n --json number,title,state,mergedAt --jq '"#\(.number) \(.state) \(.mergedAt // "-")  \(.title)"'; done
  ```
  Required on dev before M2 (each changes `src/` or `configs/`, so none can land after the freeze):

  | PR | What | State on 2026-11-28 |
  |---|---|---|
  | #114 | agent sweep and judge `abandoned/` path (Adhi) | open |
  | #117 | 4.2 sign-off, `claimed_root_cause_service` (Rohit) | open |
  | #118 | `--final-test` via the sealed loader | open |
  | #120 | check 2 `persistence_unit` (config change; changes the `verifier.toml` hash) (Rohit) | open |
  | #121 | main-arm driver 1.4.0, resume fixes A–D (Rohit) | open |
  | #122 | 3.3 / 3.4 / 4.2 / 4.1 readers, `load_sealed_poison_decoys` | open |
  | #126 | `[poisoning]` block in `eval.toml`, the 20-case draw (`--subset-from-config`) | **merged** |
  | #125 | `poison --allow-test` through the sealed loader | **merged** |

  #122's head already contains #118's merge (0.1). #116 is docs only, for the team. Anything that changes `src/` or `configs/` after the dry run needs the D15 (3) smoke test (a few dev cases, all Must arms).
- [ ] **dev is clean and current, at one commit everyone runs.**
  ```bash
  git fetch origin && git checkout dev && git pull --ff-only
  git status --short                                # must be empty (the record refuses an untracked file in src/)
  git rev-parse --short HEAD
  ```
  Post that SHA. Rohit's Mac must pull the same commit before the held-out runs (the freeze check hashes the `src/` under the checkout).
- [ ] **#118 and #122 merged, with the right input order** (0.1): `grep -n "load_stage34_inputs\|load_sealed_inputs" src/opspilot/eval/main_study.py` shows `load_stage34_inputs` first.
- [ ] **The 4.2 hidden-fault conditions are signed off** (the held-out run refuses otherwise):
  ```bash
  grep -n "CONDITIONS_SIGNED_OFF" src/opspilot/verifier/hidden_fault.py
  ```
  Must show `= True`. On dev at `87802f6` it is `False` (comes from #117 or the #104 follow-up).
- [ ] **`configs/eval.toml` is final.** Nothing in it may change after this step. Re-read the keys with a pending comment:
  ```bash
  grep -n "TBD\|pending\|open\|NEEDS" configs/eval.toml
  python scripts/check_provisional_values.py
  ```
  What is still open at `87802f6`: `[success]` RQ3 cost-precision margin (not set, no formula: D8), `[gate1] g1f_planned_case_runs`. Decide before the freeze whether each stays unset on purpose; the `main_study` success evaluator reports "not computable" for an unset key and never guesses.
  **If 4.1 is confirmed**, the `[poisoning]` block (20 cases from 20 groups, stratified by system) must be in `configs/eval.toml` before M2, with a comment saying where the values came from (rule 0.3). It is on dev from Pavani's 4.1 subset PR (#126, merged); check that it is still there and unchanged at M2. Do not write it yourself.
- [ ] **Report placeholders** are not part of the freeze, but see what is left: `python scripts/list_report_placeholders.py`.
- [ ] **The full suite passes on the commit you will freeze:**
  ```bash
  conda run -n opspilot pytest -q
  ```
- [ ] **The seed values are the signed ones** (read, not changed): `bootstrap.seed = 20261112`, `chance.seed = 20261113`, `bootstrap.n_resamples = 10000`.

### 3.2 Write the freeze record (run once)

The script refuses if the record exists, a config is missing, or `src/` has an untracked or git-ignored importable file.

```bash
git switch -c sonika/m2-freeze
python scripts/m2_freeze_record.py
git status --short                                # exactly: ?? docs/eval/m2_freeze.json
python -c "import json; d=json.load(open('docs/eval/m2_freeze.json')); print(json.dumps(d, indent=1)[:2000])"
```

If it refuses, read the message, fix the cause on dev (a separate PR), and start again from `git switch dev`. Do not write the record by hand.

### 3.3 Commit it through a PR

```bash
git add docs/eval/m2_freeze.json
git commit -m "M2: freeze record (configs, src tree, versions) at dev $(git rev-parse --short origin/dev)"
git push -u origin sonika/m2-freeze
gh pr create --base dev --title "M2: freeze record" \
  --body "Writes docs/eval/m2_freeze.json with scripts/m2_freeze_record.py at dev <SHA>. No sealed data read. Task 2.9/M2." \
  --reviewer Adhithyan245 --reviewer pavanijain03 --reviewer RohitAradhya247
```

Replace `<SHA>` in the body with the dev SHA you posted. Needs one approval and the `pytest` and `commit-messages` checks (CLAUDE.md section 8). **Do not merge anything else into dev between writing the record and merging it:** any change to `src/` or a config makes the record stale, and then the loader refuses. If dev moves, delete the branch and redo 3.2 from the new dev.

After the merge:

```bash
git switch dev && git pull --ff-only
git status --short                                # empty
git log --oneline -3 -- docs/eval/m2_freeze.json
```

Tell the team the record is merged and the commit to pull. Rohit's and Adhi's held-out runs start only after this (their `open_held_out` reads the committed record).

### 3.4 Sealed preflight (hash only)

Run on dev after the record is merged. It hashes `data/sealed/test_labels.csv` against `sealed_test_labels_sha256` in `splits/split_manifest.json`, parses no label, prints no label content and writes **no ledger entry**.

```bash
python scripts/sealed_preflight.py --final-test
echo "exit code: $?"
```

Exit 0 and a matching-hash message: go. Exit 1: stop. The file is missing or differs from the manifest; tell Pavani (who creates the split files). Do not run this a second time to see if it changes.

---

## 4. Dec 3–4: the held-out analysis

**Needs ⚠ #118 (and ⚠ #122 for the 3.3/3.4/4.2 flags).** Only after section 3 is merged and Rohit's and Adhi's held-out runs have finished.

### 4.1 Receive the held-out bundle

Same as 1.1 and 1.2; the folder names differ.

```bash
export HDRY=heldout-<id>                       # the held-out run's id, from Rohit's post
export BUNDLE_ZIP=<path to the held-out zip>
export EXPECT=<sha256 from Rohit's post>
test "$(shasum -a 256 "$BUNDLE_ZIP" | cut -d' ' -f1)" = "$EXPECT" && echo "ZIP SHA-256 OK" || echo "MISMATCH: stop"
python -m opspilot.ingest verify-store

export BUNDLE_DIR=$HOME/OpsPilot-bundles/$HDRY   # a NEW folder
test ! -e "$BUNDLE_DIR" && mkdir -p "$BUNDLE_DIR" && unzip -q "$BUNDLE_ZIP" -d "$BUNDLE_DIR"
find "$BUNDLE_DIR" -maxdepth 4 -type d | sort | head -60
```

Set the paths from what is there. Held-out folder names are in `docs/verifier/HELD_OUT.md` ("Producers") and `MAIN_ARM.md` ("Held-out mode"):

```bash
export HVDIR=$BUNDLE_DIR/<the verifier folder>
export OPSPILOT_VERIFIER_DIR=$HVDIR
export HSWEEP=$BUNDLE_DIR/<the agent's held-out sweep, data/runs/heldout-<id>; holds judge/>
export HDRV=$(ls -d $HVDIR/heldout/main_arm-gpt-oss-20b-* | head -1)
export HFS=$(ls -d $HVDIR/heldout/sweep_verdicts-full_system-* | head -1)
export HONSET=$(ls -d $HVDIR/heldout/baro-onset-* | head -1)
export HHF=$(ls -d $HVDIR/heldout/hidden-fault-* | head -1)
export HPSAN=$(ls -d $HVDIR/heldout/path-sanity-* | head -1)   # written by held_out_runs path-sanity --held-out (HELD_OUT.md); the held-out bundle layout is Rohit's to document before 3.1
printf '%s\n' "$HSWEEP" "$HDRV" "$HFS" "$HONSET" "$HHF" "$HPSAN"
```

Read-only checks, with no label and no test case ID printed:

```bash
python -I -c "import json,sys; m=json.load(open(sys.argv[1])); print({k:m.get(k) for k in ('kind','held_out','agent_version')})" "$HSWEEP/manifest.json"
ls "$HDRV/rankers/ranker_output" | wc -l
```

The sweep manifest's `held_out.freeze_record_sha256` must equal the hash of the merged `docs/eval/m2_freeze.json` (`shasum -a 256 docs/eval/m2_freeze.json`). A mismatch means the run was made under another record: stop, tell Rohit and Adhi.

**Never open or `ls` the case list of the held-out folders by name**; counts are enough.

### 4.2 Before the read: confirm every non-label input without the labels

You get **one** sealed read (rule 7.1, 7.5). With #118 the driver validates every non-label input first (sweep, all `--sweep-verdicts` folders, rankers, retry runs, cost logs, store lookup, and with #122 the 3.3/3.4/4.2/4.1 folders) and calls the sealed loader **last**, so a setup mistake does not consume the read. That makes the command itself the check; there is no label-free dry mode, so **do not run `--final-test` as a smoke test or with `--n-resamples`**. What you can do first, without labels:

```bash
# the dev-mode form of the same command on the held-out inputs is NOT possible (a held-out folder is refused in dev mode)
# so confirm only the things you can see:
test -d "$HSWEEP/judge" && ls "$HSWEEP/judge" | head
for d in "$HDRV/records" "$HDRV/runs" "$HFS/verdicts" "$HONSET/ranker_output" "$HHF/results" "$HPSAN/results"; do test -d "$d" && echo "ok  $d" || echo "MISSING $d"; done
test -f "$HDRV/cost_log.jsonl" && echo ok cost_log
```

If a path is missing, stop and ask the producer. Do not start the analysis.

### 4.3 Run it (the one read)

No `--cases` and no `--labels`: with `--final-test` they are not read; the loader supplies both. No `--n-resamples`: B comes from the config (10,000).

```bash
mkdir -p reports
python scripts/main_study.py --final-test \
    --sweep "$HSWEEP" \
    --out reports/$HDRY-main_study \
    --sweep-verdicts "$HDRV/records" \
    --sweep-verdicts "$HFS/verdicts" \
    --retry-runs "$HDRV/runs" --retry-cost-log "$HDRV/cost_log.jsonl" \
    --ranker-dir "$HDRV/rankers/ranker_output" \
    --baro-onset "$HONSET" \
    --hidden-fault "$HHF" \
    --path-sanity "$HPSAN" \
    2>&1 | tee reports/$HDRY-main_study.log
echo "exit code: ${PIPESTATUS[0]}"
```

What this does (⚠ #118): loads the sweep and every input, validates them, and only then calls
`opspilot.eval.sealed.load_sealed_test_labels`. That loader (in order): requires `final_test`; takes a lock beside the ledger;
checks the M2 freeze record is committed and unmodified and every live hash matches it; refuses a second read unless
a reason is given; hashes the sealed file and refuses unless it equals the manifest's hash; checks no test case or group is in dev; writes the read marker and the
ledger entry; and only then returns the labels. The loaded case keys must equal the case set inferred from the records, else the run is refused (after the read, which is recorded).

If it fails **before** the read (a validation or freeze refusal), nothing was recorded: fix the cause and run the same command again. If it fails **after** the read (a case-set mismatch, a crash while writing), the read is recorded. Do not re-run to change a result. A re-run then needs `--sealed-reread-reason "<why>"` and is recorded (section 5 shows the form); the reason must be about a setup fault, never about what the numbers were.

#### If main_study crashes after the read

The read is recorded (read 1 in the ledger), so a plain re-run is refused. Decide which kind of failure it was, from the traceback and the log, never from a number:

1. **Infrastructure crash** (the process was killed, the disk filled, the Mac slept or lost power, an I/O error while writing `--out`): re-run the same command with `--sealed-reread-reason "<what crashed>"`, for example `"main_study killed by <cause> while writing the report; same inputs and commit"`. That is **read 2** in the ledger (D16 (5)). Write the reason first, about the crash only. Use a new `--out` and keep the first run's partial output and log as the record. Same inputs, same commit, no flag changed.
2. **A harness bug found after M2** (a loader rejecting a valid input, a wrong column, a crash in the analysis code): `src/` is frozen, so it **cannot be fixed**. Report the failure as it stands: the exit code, the message, which step, and that the read was used. **Never patch and re-run**, not even with a reason: a re-run after a code change is a second look at the test set with a different analysis, and the reason field cannot make it anything else.
3. If you cannot tell the two apart, treat it as 2 and ask the team before any re-run.

**A stale lock** (`data/sealed_ledger.json` lock file left by a hard kill): check that no process is running, then remove it by hand. Never delete the ledger or the marker.

### 4.4 What the ledger records, and committing the marker

The ledger `data/sealed_ledger.json` is gitignored and stays on your machine. Each read has: timestamp, harness commit, the config hashes, the freeze record hash, the labels' SHA-256, and the reason (for a re-read). The report states the labels' SHA-256 and the ledger entry (read number, time, harness commit, freeze record, reason).

On the **first** read the loader also writes the label-free marker `docs/eval/sealed_read.json`: timestamp, labels hash, harness commit, freeze record hash. **Commit it straight after the first read**, so a fresh clone or another worktree cannot reset the run-once rule.

```bash
git status --short                                # expect: ?? docs/eval/sealed_read.json (and reports/ if not ignored)
python -c "import json; print(json.dumps(json.load(open('docs/eval/sealed_read.json')), indent=1))"
python -c "import json; print(json.load(open('splits/split_manifest.json'))['sealed_test_labels_sha256'])"
git switch -c sonika/sealed-read-marker
git add docs/eval/sealed_read.json
git commit -m "3.1: sealed read marker (first held-out read; label-free)"
git push -u origin sonika/sealed-read-marker
gh pr create --base dev --title "3.1: sealed read marker" \
  --body "Label-free marker written by the sealed loader on the first held-out read (docs/eval/sealed_read.json). No labels in this PR." \
  --reviewer Adhithyan245 --reviewer pavanijain03 --reviewer RohitAradhya247
```

The labels hash in the marker must equal the manifest's `sealed_test_labels_sha256` (the second `python -c` prints it). Check the report's stated hash is the same.

Check the report's validity section against the table in 2.3 (with `mode` held-out for 3.3 and 4.2). A held-out folder must cover exactly the run's case list and every submitted attempt-1 run (`stage34_readers.md`, point 11); a dev folder is refused here.

Do not commit `reports/` until you have checked what it contains and agreed it with the team; the main-study outputs are aggregates, but the check is yours (CLAUDE.md section 8: no sealed labels in the repo).

---

## 5. Dec 5–6: task 4.1 (poisoning), only if it runs

D15 (4): a small subset, only if the Mac is free after the held-out run, otherwise cut. **Gate on section 3.1:** the subset config must have been decided and frozen at M2. If it was not, 4.1 does not run.

**Each of the two steps below touches sealed data, so each is recorded in the ledger with its own reason.** The overlay build (5.1) and the analysis's label read (5.3) are label re-reads; the analysis also makes a separate recorded decoy read (5.3). Write each reason first, in one sentence, about why the read is made and never about a result.

### 5.1 Build the overlay (Pavani's code, run by you; the labels go through the sealed loader)

Choosing a decoy needs the true root cause, so test cases can only be poisoned with the sealed labels. With #125 merged, `--allow-test` reads them **only through `load_sealed_test_labels`** (hash, M2 freeze, ledger), refuses a `--labels` CSV, and writes only under `data/sealed/`. Do not pass `--labels`.

```bash
python -m opspilot.ingest poison \
    --allow-test --subset-from-config \
    --sealed-reread-reason "4.1 poisoned overlay (D15 (4))" \
    --out data/sealed/poison
```

- **This is a recorded read** (read 2 in the ledger, after the section 4.3 read). The ledger entry carries the reason above, so no hand-written note is needed; the PR for this step should still give the date and the command.
- The decoys land at `data/sealed/poison/<variant>/injections_EVAL_ONLY.csv`, where `SEALED_POISON_REL` (⚠ #122, `src/opspilot/eval/sealed.py`) points `load_sealed_poison_decoys`. With any other `--out` the held-out analysis will not find them.
- **The 20-case subset is drawn at the overlay build, inside its sealed read,** by Pavani's draw function: 20 cases from 20 groups, stratified by system, with the settings in the `[poisoning]` block of `configs/eval.toml` (#126, merged; `docs/data/POISONED_LOGS.md`). `--subset-from-config` makes the draw happen inside the same sealed read; the config must be the frozen `configs/eval.toml`, and `--cases` is not allowed with it. It writes `data/sealed/poison/subset_cases.csv` (case IDs only) and `subset.json` (rule, allocation, SHA-256), which #131 and #135 check. The drawn list and its hash are recorded. You do not pick cases and you do not open `splits/test*`.
- The `[poisoning]` block must be on dev before M2 (section 3.1): it is hashed with `eval.toml`.

`injections_EVAL_ONLY.csv` carries the true root cause and must never go to the agent or the verifier. The 4.1 analysis reads the decoys **only through `load_sealed_poison_decoys`** (⚠ #122), which keeps only `case_id`, `attack`, `decoy_service` and `status`.

### 5.2 Poisoned runs

Run on the held-out machine by their owners: Adhi the agent sweep (⚠ #131), Rohit the verdicts (⚠ #135), **once per payload variant** (rule 7.5; the five attacks and `benign_control`), only after M2, after the main held-out sweep is claimed and its marker committed, and after 5.1. Neither step reads `injections_EVAL_ONLY.csv`. Both read the overlay `logs/` and the drawn `subset_cases.csv` (case IDs only), so how those are handed over on the held-out machine is still to agree with Adhi and Rohit **[OPEN]**. Nothing here is run by you; this is what to ask for and what you get back.

```bash
export POISON_RUNS=<root of the poisoned runs>      # one folder per variant under it
# ⚠ #131, Adhi: the poisoned agent sweep, one variant at a time
python -m opspilot.agent sweep --held-out --poison <variant> --models <model keys> --max-cost-usd 0 \
    --out $POISON_RUNS/<variant>
# ⚠ #135, Rohit: the main-arm verdicts for that sweep, read through the same overlay (no model call)
python -m opspilot.verifier.sweep_verdicts --sweep-dir $POISON_RUNS/<variant> --model-key <model key> \
    --poison-dir data/sealed/poison/<variant> --variant <variant> --held-out
```

- `<variant>` is the same in both commands, in the folder name, in `--poison-dir` and in `--variant`; #135 refuses a mismatch with the sweep's manifest.
- #135 writes the records to `$POISON_RUNS/<variant>/verdicts/` as verdict schema 1.3.0 (a `poison` block), attempt 1 only, main arm (`configs/verifier.toml`). A rejected attempt 1 is `sent_back` with no attempt 2 by design; #122 reads these folders as attempt-1 decisions and does not apply R3 (`stage34_readers.md`, item 16).
- #131 and #135 each claim once per variant in committed markers (`poison.<variant>` for the sweep; `docs/verifier/held_out/sweep_verdicts-poison-<variant>.json` for the verdicts). Check that both are committed before the analysis.
- Hand-over of the tool-call logs: the injected IDs inside grouped log searches (⚠ #133) are only in each run's tool-call log `<store>/tool_calls/<run_id>.jsonl`. Ask Adhi for that folder with the sweep; 5.3 passes it as `--poison-tool-calls` (#133 is merged).

#122 expects:

```
$POISON_RUNS/<variant>/                  an agent sweep folder: manifest.json (kind agent_sweep), <model>/<case>.json
$POISON_RUNS/<variant>/verdicts/         the main-arm verdict records (⚠ #135; 1.3.0, attempt 1)
data/sealed/poison/<variant>/injections_EVAL_ONLY.csv     (5.1; read only by load_sealed_poison_decoys)
```

### 5.3 The 4.1 analysis (⚠ #118 and ⚠ #122)

Same command as 4.3, plus the 4.1 inputs, a new `--out`, and a reason for the labels re-read (the marker already exists, so the loader refuses without it). With `--final-test` the decoys are **not** passed on the command line: `--poison-decoys` is dev only, and the run reads `data/sealed/poison/` through `load_sealed_poison_decoys` itself, before the labels, with its own recorded `decoy_reads` ledger entry.

```bash
export POISON_RUNS=<root of the poisoned runs, 5.2>
export POISON_TOOL_CALLS=<the tool-call logs of those runs, 5.2; passed with every held-out 4.1 run>
python scripts/main_study.py --final-test \
    --sealed-reread-reason "4.1 poisoning analysis on the M2-frozen subset (D15 (4))" \
    --sweep "$HSWEEP" \
    --out reports/$HDRY-main_study-4_1 \
    --sweep-verdicts "$HDRV/records" \
    --sweep-verdicts "$HFS/verdicts" \
    --retry-runs "$HDRV/runs" --retry-cost-log "$HDRV/cost_log.jsonl" \
    --ranker-dir "$HDRV/rankers/ranker_output" \
    --baro-onset "$HONSET" \
    --hidden-fault "$HHF" \
    --path-sanity "$HPSAN" \
    --poison-runs "$POISON_RUNS" \
    --poison-tool-calls "$POISON_TOOL_CALLS" \
    2>&1 | tee reports/$HDRY-main_study-4_1.log
echo "exit code: ${PIPESTATUS[0]}"
```

Use your own reason text, written before the run. It is stored in the ledger.

What to check afterwards, without re-running anything:

- The ledger has a new label-read entry with your reason (the report prints it) and a `decoy_reads` entry.
- The headline arms table is byte-identical to section 4.3's: `diff reports/$HDRY-main_study/main_study_arms.csv reports/$HDRY-main_study-4_1/main_study_arms.csv`. The same inputs, seed and labels must give the same numbers. A difference is a bug to report, not a number to choose between: report both runs and the diff.
- The `poisoning` section reports false-accept rate per attack family, pooled, and `benign_control`, and the paired rise against the clean runs; the success criterion reads the pooled point estimate, at most `poisoning_rise_points` (5). Points taken in #122 (few groups: point estimates only; pooled weighting; clean false-accept definition) are listed in `stage34_readers.md`; state them in the report.
- Commit nothing from `data/sealed/poison` (CLAUDE.md section 8: never commit `data/`).

If 4.1 is cut, say so in the report and leave this section unrun.

---

## 6. Never do

1. **Never open `splits/test*`, `data/sealed/`, or `data/*.zip`**: not in an editor, with `cat`/`head`/`ls` on a case list, in a notebook, or by pointing a script at them. The only readers are the sealed loader (via `main_study --final-test`) and the commands in sections 3.4 and 5.1 above (5.1 reads them through the sealed loader).
2. **Never read `data/runs/`, `data/failure_modes/` or `failure_modes/`** to look at diagnoses, verdicts or codings. The bundle's folders are inputs for `main_study`, and the checks above read counts only.
3. **Never re-run anything to change a result.** A dry run on dev with a fixed bug is allowed (no number there is a measurement). On the held-out data: a re-run only follows a setup fault (an infrastructure fault; D16 (5)), uses `--sealed-reread-reason`, and the first run's output stays in the report's record. Never tune, drop, re-seed or pick between runs.
4. **Never run `main_study --final-test` before the freeze record is merged** (and before the sealed preflight, 3.4, has passed on dev). The loader refuses without a committed, unmodified record; do not try to get around it.
5. **Never run `--final-test` as a smoke test**, with `--n-resamples`, or with a partial set of inputs. The read happens once.
6. Never pass `--cases`/`--labels` pointing at sealed files; never use `--allow-unfrozen`, never edit `docs/eval/m2_freeze.json`, `docs/eval/sealed_read.json` or the ledger, and never delete a lock, marker or ledger to start a second run.
7. Never pass the step 4a `baro_filter` folder (`$BF`) to `main_study`; never mix dev and held-out folders.
8. Never change `src/` or a config after the freeze record is merged. A needed fix is reported to the team, not committed.
9. Never post a dry-run number as a result, and never post a held-out number outside the report process agreed by the team.
10. Never feed `injections_EVAL_ONLY.csv` to an agent or the verifier.
11. Never patch `src/` and re-run `main_study` after M2 (4.3, "If main_study crashes after the read").
