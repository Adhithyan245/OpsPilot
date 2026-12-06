# Handoff: verifier and router workstream (Rohit)

**2026-12-05: Held-out run interruptions** (summary of Rohit's manual interruption log,
`~/dev/heldout-interruptions-20261202.md`, kept outside the repo; cited by §9.4a item 3 of
[verifier_sections.md](../report/verifier_sections.md)). The Mac slept four times during task 3.1, all under
`caffeinate -dimsu`, which cannot stop a low-battery or lid-closed sleep on battery. Times are UTC.

| Step | Sleep window | Kind | Record in progress | What happened |
|---|---|---|---|---|
| Agent sweep | 2026-12-03 04:43:33 to 10:33:34 (about 5 h 51 min) | forced Low Power Sleep at 1% battery; woken by power attach | re2-ss-014, attempt 1 | the pending Ollama request completed with HTTP 200 after the wake; run submitted |
| Judge pass | 2026-12-03 21:25:17 to 22:18:02 (lid closed; brief DarkWakes in between) | Clamshell Sleep on battery | re2-tt-050, re2-tt-057, re3-ss-003 (judge records) | re2-tt-057 and re3-ss-003 submitted; re2-tt-050 api_error (Ollama HTTP 500 "error parsing tool call", the same kind as re2-tt-029, which was not near a sleep) |
| Judge pass | 2026-12-03 22:41:02 to 22:48:57 | Clamshell Sleep again | (same three records; about 55 min asleep across both judge sleeps) | as above |
| Main-arm driver | 2026-12-04 04:12:02 to 16:14:59 (about 12 h 03 min) | forced Low Power Sleep, then hibernate; woken by power attach | re2-tt-016, retry attempt 2 | the pending request returned 200 at 16:17:23; attempt 2 reject/sent_back, attempt 3 (after the wake) accept/final |

In every case **the same processes carried on** (sweep PID 4513, judge PID 19090, driver PID 23056, Ollama PID 3575
throughout): **nothing was restarted, no resume path ran, nothing was re-run, and nothing was abandoned.** End
states from the log: sweep 216/216, abandoned 0; judge 101 records, abandoned 0; driver done 216, resumed 0,
abandoned 0, no `abandoned/` folder. Step 4 (no model calls) and the 4.1 poisoned sweeps and verdicts had no sleeps.
Whether the judge api_error had anything to do with the sleep is not shown by the log; it is kept as recorded
(rule 7.5). For Sonika: the driver-side count for §9.13's abandonment PENDING is 0 (log, driver end state).

**Last updated:** 2026-12-05 (`rohit/report-verifier-results`, from `origin/dev` `ff1d2cf`; docs only; committed
locally, not pushed, no PR yet). Task 5.3: held-out verifier text drafted in
[docs/report/verifier_sections.md](../report/verifier_sections.md): 6.3a (main arm and full system against the judge
and the BARO filter, c\* and c_ops), 6.6a (3.3 BARO-onset), 6.6b (3.4 path sanity), 6.8a (retry loop), 7.4 (4.2
hidden fault, with the sealed-read wrong shares) and 9.4a (limitations: check 1 and injected evidence, promised on
#159; error case on resume; the Mac sleeping). Numbers come only from
`docs/eval/results/heldout-20261204/` (#152) and `docs/eval/results/heldout-20261205-4_1/README.md` (#159); no
case IDs; no model run; `data/sealed/` not opened.
Status: draft for Rohit's review. Nothing on dev changes. The parts move into Sonika's section files (6, 7, 9) when
she assembles the report.
Open: 9.13's abandonment count (driver side) is still a PENDING marker in Sonika's file (the log gives 0; see the
"Held-out run interruptions" entry above).
Message for Sonika: "My held-out verifier text is drafted in verifier_sections.md (6.3a, 6.6a, 6.6b, 6.8a, 7.4,
9.4a), numbers from #152 and #159 only. PR to follow; tell me if you want it written straight into 06/07/09 instead."
Next: Rohit reviews the draft; then push and open a docs PR into dev.

**Last updated:** 2026-12-01, later (`rohit/poison-overlay-hash`, from `origin/dev` `999be07`; PR into dev, reviewers
Sonika and Pavani; touches `src/`, so **must land before M2**). Task 4.1, Adhi's "Should do 1" in the #135 approval:
`poison_verdicts.check_sweep_poison` now refuses the run if the overlay's `overlay_sha256()` differs from the
poisoned sweep manifest's `poison.overlay_sha256` (written by #131, same algorithm), naming both full hashes, and
refuses a `poison` block that has no `overlay_sha256`. It runs in dev and held-out mode before any record, audit log
or run-once claim is written, so a rebuilt overlay in the same folder can't be judged as the one the agent read. The
records' `poison.overlay_sha256` is the manifest's value (checked equal). No interface change: the verdict record and
the manifest shape are unchanged. Doc: [POISON_VERDICTS.md](POISON_VERDICTS.md) checks list.
How to run: `PYTHONPATH=<worktree>/src python -m pytest -q tests/test_poison_verdicts.py tests/test_poison_verdicts_held_out.py`
(new: matching hashes pass, a rebuilt overlay is refused, a manifest without the hash is refused; dev and held-out).
Full suite on Rohit's Mac with the worktree's `src`: 2036 passed, 63 skipped, 1 xfailed (the known #122 `_check_score` xfail).
Unblocked: nobody new; it tightens #135. Message for Adhi: "Your #135 Should-do 1 is in <PR>: the verifier now
refuses if the overlay's hash differs from the sweep manifest's poison.overlay_sha256, or if the manifest has none."
Next: reviews from Sonika and Pavani; merge before M2. Any dev poisoned sweep made before #131's `4d80b11` has no
`overlay_sha256` and is now refused; re-run it with current dev.

**Last updated:** 2026-11-30, later (`rohit/poisoned-verdicts`, from `origin/dev` `efe844e`; PR into dev, reviewers
Sonika and Pavani; **must land before M2**, and **after #131**). Task 4.1, Sonika's blocker on #131: a **poisoned mode for
the verifier producer**, `sweep_verdicts --poison-dir <overlay> --variant <payload variant>` (code
`verifier/poison_verdicts.py`, doc [POISON_VERDICTS.md](POISON_VERDICTS.md)). It judges a poisoned sweep's attempt-1,
repeat-1 diagnoses with the main arm (`verifier.toml`, checks 1, 2, 3, 5), with every check reading the store
**through the agent's overlay**, so a cited injected line resolves (seen) and stays untrusted. Records go to
`ROOT/<variant>/verdicts/` (#122's layout). No model calls. A variant or overlay mismatch with the sweep manifest's
`poison` block is refused. Held-out mode: `open_held_out` first, then the 4.1 subset (hash-checked against `subset.json`
and the sweep manifest), then a per-variant run-once claim `sweep_verdicts-poison-<variant>`.
**Verdict record 1.3.0** (Rohit's decision, 2026-11-30): optional `poison: {variant, overlay_sha256}`, written only on
poisoned records; clean records stay 1.2.0 byte for byte. Rule 11 ties the block to 1.3.0. Audit log and replay carry
the block; replay resolves evidence through the logged overlay and refuses an overlay whose hash changed.
**Router (Rohit's decision):** records use `verifier.toml` unchanged, so a rejected attempt 1 is `sent_back` and not
retried (log reason `attempt_1_only`). The hash equals the clean main arm's, as #122 requires.
**Two harness changes needed (Sonika's files, raised on the PR):** (1) `eval/adapters.py` `_check_score` applies the
1.2.0 score rule only to `"1.2.0"`, so it refuses every 1.3.0 record; change the test to `!= "1.1.0"` (probe on dev:
with that change the records parse); (2) #122 should read 4.1 as attempt-1 decisions only and skip R3 for poisoned
folders (probe on dev: R3 raises `ChainError` on a sent_back attempt 1).
How to run: `PYTHONPATH=<worktree>/src python -m pytest -q tests/test_poison_verdicts.py tests/test_poison_verdicts_held_out.py`;
the CLI lines are in POISON_VERDICTS.md. Fixture tests only; not run on real data.
Unblocked: Sonika (4.1 reader input exists). Message for Sonika and Pavani: "PR for the poisoned verifier producer
(#131 blocker): main arm, attempt 1, checks read through the agent's overlay, records at ROOT/<variant>/verdicts/ as
verdict schema 1.3.0 with a poison block. Sonika, two changes on your side: _check_score must treat 1.3.0 like 1.2.0,
and #122 should skip R3 for poisoned folders (attempt-1 decisions only). Pavani, please check the overlay hash and
the overlay/subset paths. Must merge after #131 and before M2."
Next: reviews; merge after #131; dev dry run of one variant once Adhi's poisoned dev sweep exists.

**Last updated:** 2026-12-01 (#134 review fix, Sonika's blocker): `held_out_sweep()`'s marker check keys a held-out
poisoned sweep (manifest `poison.variant` = V, `poison.held_out` true) on V's own `poison[V].sweep_id` in Adhi's
marker (#131's format), not the top-level `sweep_id`; a poison claim does not admit an unpoisoned sweep or another
variant's folder. Tests: two variants claimed separately, each accepted; cross-variant and main/poison mix-ups
refused; uncommitted marker and other freeze record refused. Checked in a scratch merge of #135 + #131 + #134: #135's
3 held-out tests pass once its fixture claims its variant in the agent marker, as #131 does, so **#135 needs that
fixture change** (its `_psweep`) after #134 merges. Message for Sonika: "#134: held_out_sweep now accepts a
poisoned sweep under its own poison[<variant>].sweep_id, tested with two variants; re-requested."
Before that: 2026-11-30, later (`rohit/runonce-history`, from `origin/dev` `efe844e`; PR into dev, reviewers
Sonika and Adhi). **#127 item 2 (must fix before M2) and Rohit's should-fix.** Status: done, in review.
(1) The held-out run-once claim can no longer be reset by deleting both the committed marker and the claimed folder.
`held_out.marker_history` runs `git log --all` on the marker path; `held_out.refuse_if_claimed_before` refuses a
NEW claim if the marker was ever committed, naming the commit that first added it. It fails closed on a git error or
a marker outside the repo. Used by `held_out.claim` (every #104 producer, via `held_out_runs.claim`, and
`sweep_verdicts`) before both the fresh claim and the crash-between-manifest-and-marker re-claim, and by the
main-arm driver (`main_arm.refuse_if_claimed_before`) before a new claim. (2) `held_out.held_out_sweep()` now also
requires the sweep folder to be the one Adhi's committed marker `docs/agent/held_out_sweep.json` names (`sweep_id`),
under the same freeze record, committed unchanged in HEAD. This is my code (`verifier/held_out.py`); it only reads
Adhi's marker. Tests: real temp git repos, a deleted marker + folder refused with the deletion committed and not,
on another branch (`--all`), for `claim`, each `held_out_runs` task, `sweep_verdicts` and the driver; fail-closed
cases; the sweep-marker checks. One existing driver assertion changed: `H.marker_path("main_arm-<mk>")` is the
same file as the driver's marker once both are in one repo (they always were in production), so the end-to-end test
now checks that no `held_out_manifest.json` is written instead. Docs: HELD_OUT.md (rule 5 and 7), MAIN_ARM.md.
Touches `src/`, so must land before M2 (docs/eval/m2_freeze.json). Full suite: see the PR.
Operator step (Sonika's, #127): `git log --all` sees only fetched history, so commit **and push** each marker the
moment it is written; the docs say so.
Open: #127 items 1, 3, 4 and Adhi's should-fixes are not in this PR (Adhi's code or team decisions).
Message for Sonika and Adhi: "#127 item 2 and my should-fix: a deleted run-once marker with git history now refuses a
new held-out claim (driver and every verifier producer), and held_out_sweep() checks the folder named in
docs/agent/held_out_sweep.json. Please review; Adhi, it only reads your marker."
Next: reviews; then the main arm in the 2026-12-01 dry run from dev.

**2026-11-30, later ([#116](https://github.com/Adhithyan245/OpsPilot/pull/116), docs only, merged up to `origin/dev`
`efe844e`):** #121 (`13758b6`) and #132 (`efe844e`) are on dev, so F8 and F14 now say #121 is merged and F8 says
#132 recorded Sonika's R5 OK in `main_arm.py`. Her R5 condition holds for a dry run from dev at or after `13758b6`.
The handoff conflict with dev (#132's entry) was resolved by keeping both sides. Nothing on dev blocks the dry run
except Adhi's #114 (F7: manual interruption log if it isn't merged).
Message for Sonika: "Merged dev (#132) into #116 and updated F8/F14 now that #121 is on dev; the push dismissed
your approval. Could you re-approve? Docs only."

**2026-11-30, Sonika's 2026-11-29 review on [#116](https://github.com/Adhithyan245/OpsPilot/pull/116) (docs only,
on `origin/dev` `18689e0`):** F8 now names #121 (fixes A–C for #119 and the replay test asserting `rep.matches`) as
the condition of her R5 OK. Preflight 0.1's stop list is now #92 #100 #103 #104 #107 #111 #117 #120 #121, so the
dry run cannot start without #121's resume fixes or #117's 4.2 fields. Step 4c depends on #117 (merged 2026-11-30,
`CONDITIONS_SIGNED_OFF = True`); its "without #117" branch is gone. F12 (#117) and F13 (#120) are marked merged.
**Open:** #121 is not on dev yet (head `00d420d`; the D10 real-Ollama check was on `4c56e0e`), so the dry run waits
on it; `main_arm.py`'s R5 docstring changes in a separate PR once it lands.
Message for Sonika: "#116 addresses your 11-29 review: F8 names #121, 0.1 stops without #117/#120/#121, and step 4c
depends on #117 (now on dev). The day can't start until #121 merges; could you review it?"

**2026-11-29, merge-ready pass on [#116](https://github.com/Adhithyan245/OpsPilot/pull/116) (docs only, on
`origin/dev` `edd36e0`):** the checklist now names the open PRs it depends on: **F12** #117 (4.2 sign-off,
`by_condition`, 3.3 status-count keys), **F13** #120 (main config `685acb46…` if on dev, else `ca332ccb…`), **F14** #121
(driver 1.4.0 resume: saved retry runs kept). Preflight 0.1 records which of the three are on dev (none is a stop).
F8 now says #100's fixes A–C are in #121, not on dev. Step 4c's hidden-fault note is conditional on #117, and it
points to Sonika's readers in #122. Step 4d: the bundle unzips into a new, empty folder outside the checkout, as in
Sonika's runbook (#123); the 3.4 folder is `$VDIR/stage34_dev/path-sanity-*` (her `$PSAN`).
Message for Sonika: "#116 now matches your runbook's bundle step: unzip into a new empty $BUNDLE_DIR and point each
variable under it. The path-sanity folder is $VDIR/stage34_dev/path-sanity-<config sha12>-<cases sha12>/, so your
$PSAN OPEN can be closed."

**2026-11-28, from Rohit's review on #123 ([#116](https://github.com/Adhithyan245/OpsPilot/pull/116)):** step 4c also
runs 3.4 `path-sanity` in dev mode on the 53 cases (`$PS`, with its checks), and the step 4d bundle also carries the
driver's `driver_manifest.json` and `cases/` folder.

**2026-11-28, review fixes on [#116](https://github.com/Adhithyan245/OpsPilot/pull/116) (`rohit/dry-run-checklist-4c`,
docs only, merged up to `origin/dev` `edd36e0`):** Sonika's review (changes requested) and Adhi's comments are
addressed. Preflight 0.1 checks each PR's head commit on dev (#103 reached dev through #105). New **step 4d** bundles
the step 5 inputs into one zip with its SHA-256, and Sonika runs `verify-store` first. Step 5 lists the real
`input_checks` rows and names the refusals. The D15 (3) smoke test is in the go/no-go, the step 1/2 setup-failure
paths and 6.1. F7 points to Adhi's #114 (manual log unless it's on dev). F8 records Sonika's conditional R5 OK; once
she confirms #100's fixes A–C, `main_arm.py`'s docstring changes from `[NEEDS Sonika's OK under R5]` to record the OK
(separate PR). The dev-status table is updated: #92, #100, #103, #104, #107 and #111 are on dev, and so are #101 and #106.

**2026-11-27 (branch `claude/dec-1-dry-run-checklist-a50a1a` from `origin/dev` `1311c03`, docs only; pushed in #116):** [DRY_RUN_2026-12-01.md](DRY_RUN_2026-12-01.md), the step-by-step command checklist for the 2026-12-01 dev
dry run (preflight, gpt-oss-20b attempt-1 sweep on `splits/dryrun_cases.csv`, three-judge pass, main-arm driver,
`sweep_verdicts` BARO-filter and full-system modes, `main_study` validity, post-checks). Its first table lists what
is **not on dev yet** (#92, #100, #103, #107) and three gaps to settle before the day: the driver and
`sweep_verdicts --arms baro_filter` both write the same `baro_filter` records, which `main_study` refuses as
duplicates (F6; **decided 2026-11-27: step 4a is a cross-check only, never passed to the harness**); the agent sweep and judge have no `abandoned/` path for D16 (5)(b) (F7, Adhi); `main_study` has no
validity-only option (F5, Sonika). Same day: F9 confirmed (step 0.5 is the Ollama command used for the D10 test);
judge timing added from the Nov 22 judge pass (16,377 s over 261 calls, ~63 s per call; ~75 calls ≈ 1.3 h on the dry
run); total estimate about 6 h.

**2026-11-28 (branch `rohit/dry-run-checklist-4c` from the checklist branch above, docs only; PR #116):** new **step 4c**: 3.3 `baro-onset` and 4.2 `hidden-fault` in dev mode (`held_out_runs --cases`) on the 53
dry-run cases, commands from #104's spec (`HELD_OUT.md`), so Sonika can test her `main_study` readers on Dec 1.
Needs #104 (F10); #104 is already merged to dev (2026-11-28, `f3c1a1a`), and 0.1 now checks it. No model calls.
Message for Sonika: "The Dec 1 dry run now also writes 3.3 BARO-onset and 4.2 hidden-fault outputs in dev mode on the
53 cases (step 4c), under `$VDIR/stage34_dev/`. I'll send you both folder paths that day for your main_study readers."

Before that: 2026-11-30 (`rohit/r5-docstring`, from `origin/dev` `13758b6`; PR into dev, reviewer Sonika).
**#121 is merged** (`13758b6`, 2026-11-30), so #119 A-D are on dev (driver 1.4.0, summary format v3). This PR is docs
and comment only: `main_arm.py`'s module docstring now records Sonika's R5 OK in place of
`[NEEDS Sonika's OK under R5]` (#119; #116 F8, her 2026-11-28/29 reviews): abandon-and-rerun, the only re-run path
(D16 (5)(b)), is OK under R5 with #121's fixes A-C and the `rep.matches` replay test, on the condition that the dry
run uses a driver with #121 merged. It touches `src/`, so it must land before M2. Full suite: see the PR.
D10 for #121 (real-Ollama check, posted on #121 2026-11-29): Ollama 0.40.11, gpt-oss-20b (digest `f38aa0c53da5…`),
fresh dry-run sweep `sweep-20261128T223145Z-ce5b11` (agent 0.8.1, 53 cases), **no `--allow-agent-mismatch`** (also
Adhi's "short real run on a fresh 0.8.1 sweep", #100). On `4c56e0e` (`data/verifier/d10_119/head-4c56e0e/`,
`re2-tt-059`): SIGINT at attempt 3, resume kept the saved attempt 2 (file unchanged, no model call, cost lines
13/13), attempt 3 → reject/final, a second resume skipped it with no new line; cost log intact (22 lines); replay
matches and complete. Earlier on `ee801bd` (`data/verifier/d10_119/`, 4 cases): `re2-ss-084` and `re2-tt-059`
interrupted at attempt 3 and resumed the same way; 89 lines; all 4 logs replay. Not covered by a real run: a cut-off
cost-log line (C) and Ollama down (B); unit-tested. Scripts were scratch (a watcher sending SIGINT 15 s into
attempt 3; a read-only checker), not committed. #121 was later merged with dev (`00d420d`) with no change to its
own files; dev's #120 `[check2] persistence_unit = "distinct_samples"` means a run from dev may send back
different cases than the D10 run did (resume code unchanged).
Unblocked: Sonika and Adhi for the 2026-12-01 dry run (main arm from dev, #121 included). Message for Sonika: "#121
is on dev, so your R5 condition holds for the dry run if it uses dev at or after 13758b6. Small PR recording your
R5 OK in main_arm.py's docstring (comment only), please review."
Next: Sonika's review of this PR; run the main arm in the dry run from dev at or after `13758b6`.
Before that: 2026-11-29 UTC (#120 review fixes: per-model tables, before-run record, D5 amendment draft for sign-off, Windows test encoding; see item 0a). Before that: 2026-11-28 UTC (task 2.9 **re-run** on `rohit/tuning-2-9-rerun`, from dev `87802f6` with #107 and #111: same
grid, case list `a685cc7a…` and rule against the new main config `ca332ccb…`. Regression guard 75/75 on checks 1–3. **The result changed:**
the rule picks `[check2] persistence_unit = "distinct_samples"`, adopted as the pre-committed rule says (Rohit). Set in
`verifier.toml` and the full-system copy: new hashes main `685acb46…`, full system `8e2d267c…`; pilot unchanged `0e7d95f3…`.
D5 rows and [TUNING_2_9_RESULT.md](TUNING_2_9_RESULT.md) updated with both runs; fixtures regenerated; PR [#120](https://github.com/Adhithyan245/OpsPilot/pull/120) into dev.)
Before that: 2026-11-28, later (#121 review fixes, Sonika's approval of ee801bd): (1) the fail-closed
refusal in `abandon` is now re-raised inside the per-case loop as `[i/n] <case>: cannot resume this case. …`
(redacted for a reserved case), says nothing was moved, and says to look and raise it with the team; (2) (C) writes and
flushes the `resumes.jsonl` fragment line **before** the cutoff file is saved and the log is cut
(`cut_cost_log_fragment(before_cut=)`); (3) committed held-out-mode tests for A, B (both ways) and C on #104's
fixture (`tests/test_main_arm_held_out.py`, `test_held_out_119*`), plus dev tests for (1) and (2). Still open: the
real-Ollama D10 check, which Sonika wants **before merge** (scratch folder: a case sent back twice, Ctrl-C at
attempt 3, `--resume`, result posted on #121), and Adhi's review (where fragments are logged: `resumes.jsonl` vs
#114's `abandoned/index.jsonl`). Message for Sonika: "#121: your three code points are fixed (refusal names the case,
fragment logged before the move, held-out A–C tests committed). The D10 Ollama check is mine to run before merge."
Before that: 2026-11-28 (`rohit/issue-119-resume`, on `origin/dev` `87802f6`; **draft PR into dev, "Fixes #119",
reviewers Sonika and Adhi**). Sonika's #119: four D16 (5) bugs from her #100 review, unfixed on dev; blockers for the
2026-12-01 dry run and the held-out run. Driver 1.4.0, summary format v3. Her repros were added as tests first and
failed on dev, then:
(A) a case interrupted at attempt k >= 3 keeps its readable saved retry runs: `abandon` only moves the partial
`audit/` and `records/` (plus a last run that made no request, or an unreadable file), and
`run_retry_loop(saved_runs=)` re-verifies and logs them without calling diagnose, then continues at attempt k
(`diag_calls == [(A,2),(A,3),(A,3)]`). If re-verification does not reach a saved run, the case is an `error`. The
index entry, done marker and summary say `resumed` vs `rerun_from_attempt_1`.
(B) "Ollama unreachable" now also needs no `ollama.prompt_tokens` and no cost-log line for the run (`made_no_request`);
after a real request a `ConnectError` is a recorded `api_error` (`no_diagnosis`, not abandoned).
(C) on `--resume`, a cost-log tail with no newline is saved to `cost_log.cutoff-<stamp>.txt`, cut from the log and
logged as `{"cost_log_fragment": {bytes, sha256, moved_to}}` in `resumes.jsonl`. Compatible with Adhi's #114 (it
skips a cut-off last line; after the cut there is none).
(D) the replay test asserts `rep.matches and rep.complete` (plus a test that a diff fails it).
How to run: `PYTHONPATH=<worktree>/src python -m pytest -q tests/test_main_arm.py` (full suite 1902 passed,
59 skipped). A folder started under driver 1.3.0 is refused on `--resume` (driver version in the manifest); none
exists for the dry run yet. **Not yet done:** a real-Ollama check (D10) of an interruption at attempt 3 and a resume,
which belongs in the dry-run start. Sonika's R5 OK on the abandon path (F8 on #116) stands once A–C are on dev.
Message for Sonika and Adhi: "#119's fixes are in a draft PR (Fixes #119), suite green; point-by-point reply on
#119. Please review: Sonika for D16 (5)/R5, Adhi for the cost-log cut next to #114."
Before that: 2026-11-27, latest (`rohit/drop-f1-f5`, rebased on `origin/dev` `11f3a12` (#92, #93, #100, #101, #104, #106, #107 and #110 merged); **draft PR into dev, waiting on Adhi's #37
vote**: the RE3 f1–f5 entries are removed from `configs/fault_signatures.toml` (#37: Sonika and
Pavani agreed, Adhi pending), so they hit "no entry" and check 5 is not applicable for them. Reason cited in D5 and
CHECK5.md: #110's count (15 of 22 non-reserved RE3 f1–f5 dev cases have no K `error` series on the root cause) and the
strengthening run (check 5 abstained on 4 of 4 RE3 root causes). New hashes: library
`cf65d16d…` (was `3f720a5e…`), main `ca332ccb…`, full system `5b18d9b2…`; pilot unchanged `0e7d95f3…`. The pilot still
pins the old library hash, so its `[check5]` section no longer loads (hash mismatch); the pilot runs checks 1–3 and
`baro_agreement` only, so `check_pilot_config` and pilot runs are unaffected, and two tests now assert the refusal. D5
amendment (the five rows removed, the f1–f5 open choice closed), CHECK5.md, HIDDEN_FAULT.md, my report section, fixture
hashes. Task 4.2 (#93, merged): the proposed `f1-f5` condition is dropped from `hidden_fault.CONDITIONS` (6
conditions left, still not signed off) and its two group tests removed. Sonika's report section 9 (`09_deviations_limitations.md` lines 108–110) still lists the f1–f5 signal as open:
hers to update.)
Before that: 2026-11-27, later (#106: the held-out driver's own run-once claim, because
`make_diagnose(held_out=...)` skips the agent sweep's marker and lock: a committed marker
`docs/verifier/held_out/main_arm-<model_key>.json` naming the folder only, written right after the manifest
(**commit it as soon as the held-out run starts**); resume only if the marker is committed unchanged in HEAD and the
folder's manifest is under the marker's freeze record; a marker whose folder isn't on this machine is refused; an
O_EXCL lock `<verifier dir>/held_out_main_arm-<model_key>.lock` for the whole run (a hard kill leaves it: delete by
hand, then --resume). #100's 1.3.0 fixes merged into #106. Open: #104's other producers still use `claim_folder`
(uncommitted data-dir marker, absolute path, no lock), weaker than #101's final version.)
Before that: 2026-11-27 (#101/#103 review fixes on #100, driver 1.3.0: every retry run record carries
**Last updated:** 2026-11-29 (#117 merge-ready pass: `origin/dev` `edd36e0` (#125) merged in, no conflict; the 3.3 row no longer calls #60 open or the 3.3 run script unwritten, both done (#60, #104)). Before that: 2026-11-28, later (#117 review fixes, Sonika: each 4.2 per-diagnosis record also carries `claimed_fault_type` (same value as `fault_type`, which stays because #122's reader requires it), so the claimed type has one name in records and `accepted`; "Sonika's single sealed read" reworded in the `reporting_rule` string and the docs to allow recorded re-reads (her #37 correction; 4.2 is still read 1 on Dec 4); this entry no longer says #111 is unmerged). Before that: 2026-11-28 (`rohit/heldout-4-2-fields` from `origin/dev`, PR into dev; **must land before M2**, it is in `src/`). #104 was merged at `bd3fbba`, before the 4.2 sign-off commit `c5abad3`, so dev still had `CONDITIONS_SIGNED_OFF = False` and no `by_condition`. This branch cherry-picks `c5abad3` (six conditions signed off on #37, `by_condition` accept rates, the HIDDEN_FAULT.md sign-off text; conflicts with #111's merged text resolved) and adds two fixes for Sonika's readers: every 4.2 per-diagnosis record and each `by_condition` accept carry `claimed_root_cause_service`, and the accepts also carry `claimed_fault_type`. The 3.3 summary's ambiguous `status_counts` is replaced by `ranker_output_status_counts` (ok / no_anomaly / error), `ranking_status_counts` (BARO's abstain) and `onset_status_counts`. Spec comment on #104 updated. Earlier the same day (#104: 4.2's conditions signed off on issue #37 (Adhi, Pavani, Sonika, Rohit): six
single types (cpu, mem, disk, socket, delay, loss), no f1–f5 group since #111 drops those entries;
`CONDITIONS_SIGNED_OFF = True`. The hidden-fault summary now carries #37's reporting rule (`by_condition`: per
condition, the arm's accept rate on diagnoses whose claimed type was hidden, with the accepts listed for Sonika's
sealed read). `origin/dev` merged in (#89, #101 and #92 are on dev). #111 is now merged too (`87802f6`), so
dev's library has no f1–f5 entries; the constant doesn't depend on it. Before that: 2026-11-27 (#104, Adhi's change request: the run-once claim is now as strong as #101's final
version and #106's (e90df0b): `held_out.claim` writes the folder manifest, then the committed marker
`docs/verifier/held_out/<producer>.json` (folder name only), straight after it. A resume needs the marker
committed unchanged in HEAD, naming this folder, with the same freeze record as the pass and the folder manifest. A
marker whose folder is missing is refused, never restarted. `held_out.held_out_lock` (O_EXCL) is held for the
whole run. `sweep_verdicts --held-out` also refuses `--config`, and the held-out hidden-fault run refuses stray
sweep files. `adhi/held-out-mode` at fce14da is merged in (the src-path refusal). #89 and #101 are not on dev yet,
so #104 is not rebased; that is the next step once they land. **Operator: commit each marker as soon as its run
starts.** Before that: 2026-11-26 (task 3.1 held-out mode for the verifier producers, `rohit/verifier-held-out` from
`adhi/held-out-mode` (#101, on #89) with `rohit/stage3-runs` (#93, with #92) merged in; PR into `rohit/stage3-runs`;
**must land before M2**, because #89 freezes the `src/` tree. Each held-out run calls Adhi's `open_held_out`
(the M2 freeze check first, then the test case IDs), then the reserved list, and passes the `HeldOutPass` to every
check and BARO. It reads no label, and one held-out folder per producer is allowed. Covered:
`sweep_verdicts --held-out` (full_system, baro_filter) and the new `opspilot.verifier.held_out_runs` (3.3 baro-onset,
3.4 path-sanity, 4.2 hidden-fault). The main-arm driver's held-out mode is NOT here: the driver is PR #100, so its
held-out mode is a follow-up stacked on #100 and #101. Doc: [HELD_OUT.md](HELD_OUT.md)). Before that: 2026-11-25 (task 4.2, `rohit/stage3-runs` from `rohit/full-system-variant`, rebased on `f84d385` 2026-11-26, PR stacked on
**Last updated:** 2026-11-27 (#101/#103 review fixes on #100, driver 1.3.0: every retry run record carries
`previous_run_id` at the top level (attempt 2 → attempt 1's run, attempt 3 → attempt 2's), stamped by
`run_retry_loop`, checked by the driver on the saved file and the audit copy; `abandoned/index.jsonl` paths are
relative to the run root. Merged up into #106.)
Before that: 2026-11-26, latest (Adhi's #100 review, driver 1.2.0 on `rohit/main-arm-driver`: (blocker) Ollama
unreachable is now matched anywhere in the `api_error` message as `ConnectError:` / `ConnectTimeout:`, so the
pinned-digest form `RuntimeError: Could not read the digest … (ConnectError: …)` at the start of a retry stops the run
as an infrastructure interruption (cause `ollama_unreachable`, no done marker, `--resume` redoes the case with the same
seeds); tested through the real `make_diagnose` / `run_agent` / `OllamaSession` with a pinned digest and a refusing
HTTP client. (C) a case with no stored attempt-1 run is refused up front, before anything is written, never marked
done. (B) documented in MAIN_ARM.md: mid-reply crashes, hangs and a digest mismatch stay `api_error` outcomes.
Sonika's three requests were checked and are in (98c584d). Merged up into #106, which also has the held-out mode below.)
Before that: 2026-11-26, evening (task 3.1: the main-arm driver's held-out mode, `rohit/main-arm-held-out`,
PR [#106](https://github.com/Adhithyan245/OpsPilot/pull/106) on #100 with #104 merged in (so it holds #104, #101 and #89 until they reach dev); **must land before
M2**. `--held-out`: `held_out.open_pass()` first (the M2 freeze check, then test IDs), then the reserved list,
attempt 1 from the agent's held-out sweep under the same freeze record, one folder
`heldout/main_arm-<model_key>-<sha12>/` claimed once, `make_diagnose(..., held_out=ticket)`, every check and BARO
get the ticket, the freeze is checked again before every write, no label is read. Dev mode unchanged (it now refuses
a held-out sweep). Fixture tests only (`tests/test_main_arm_held_out.py`). Docs: MAIN_ARM.md "Held-out mode",
HELD_OUT.md producer row.)
Before that: 2026-11-26, later (Sonika's three requests on #100: retry run records must carry `repeat = 1`
(checked); every abandonment is logged with its cause, `ollama_unreachable` / `sigint` / `sigterm` / `hard_kill`,
and counted in `summary.json`, still the only re-run path (D16 (5) (b)); `splits/dryrun_cases.csv` committed, 53
cases = `dev_sweep60` minus the 7 reserved, pilot included (32), SHA-256 `e2f05d81…`, one list for the sweep, the
judge pass and the driver; it overlaps 2.9's tuning cases, so the dry run checks the pipeline, not performance.
Driver 1.1.0. **Adhi's review on #100 requests changes** (see Open issues).)
Before that: 2026-11-26 (main-arm multi-case driver, `rohit/main-arm-driver`, PR stacked on #92:
`python -m opspilot.router.main_arm` runs the retry loop over a case list for one model key. Attempt 1 is read from an
attempt-1 sweep (D16 (1)); retries go to Ollama through Adhi's `make_diagnose`, used as is; the BARO filter records
and rankers are written under the same hash. It has one manifest per output folder and refuses a changed version on
`--resume`. The only re-run path is an infrastructure interruption (D16 (5)). Adhi's agent-side requirements are
checked on every retry run record. **D10 real-Ollama test passed** on `re2-tt-019`, `re2-ss-054` and `re2-ob-008`
(section "Main-arm driver D10 test"). Doc: [MAIN_ARM.md](MAIN_ARM.md).)
Before that: 2026-11-26 (task 3.1 held-out mode for the verifier producers, `rohit/verifier-held-out` from
`adhi/held-out-mode` (#101, on #89) with `rohit/stage3-runs` (#93, with #92) merged in; PR into `rohit/stage3-runs`;
**must land before M2**, because #89 freezes the `src/` tree. Each held-out run calls Adhi's `open_held_out`
(the M2 freeze check first, then the test case IDs), then the reserved list, and passes the `HeldOutPass` to every
check and BARO. It reads no label, and one held-out folder per producer is allowed. Covered:
`sweep_verdicts --held-out` (full_system, baro_filter) and the new `opspilot.verifier.held_out_runs` (3.3 baro-onset,
3.4 path-sanity, 4.2 hidden-fault). The main-arm driver's held-out mode is NOT here: the driver is PR #100, so its
held-out mode is a follow-up stacked on #100 and #101. Doc: [HELD_OUT.md](HELD_OUT.md)). Before that: 2026-11-25 (task 4.2, `rohit/stage3-runs` from `rohit/full-system-variant`, rebased on `f84d385` 2026-11-26, PR stacked on
#92: the hidden-fault mechanism now routes the **full main-arm record** (checks 1, 2, 3, 5) with check 5's library
reduced, instead of check 5 alone; must land before M2. 2026-11-26, from Pavani's and Adhi's reviews: `run_hidden_fault` refuses a reserved case (reserved list loaded first, fail closed), and the f1–f5 grouping reason is corrected (identical signatures, so one condition instead of five; check 5 reads only the claimed type's entry). Later on 2026-11-26: tests for the run-record path (Adhi's point 3), and the M2 record location is agreed (`docs/eval/m2_freeze.json`, #89). Post-M2 run scripts for 3.3, 3.4 and 4.2 are designed and
agreed with Rohit, not written; see [Next step](#next-step)). Before that: 2026-11-25 (Stage 2 config for the 2026-12-01 dev dry run, PR
**Last updated:** 2026-11-27 UTC (task 2.9, PR [#107](https://github.com/Adhithyan245/OpsPilot/pull/107): latest
`rohit/full-system-variant` (#92 with dev and Sonika's test fix) merged into `rohit/tuning-2-9`. Conflicts in check 7
(my `persistence_duration_s` next to #76's specificity keys), D5 and this file, all resolved keeping both sides.
#107's diff is now only the 2.9 work. Result unchanged: **no candidate**, every tuned value confirmed unset (current
behaviour), D5 rows marked, [TUNING_2_9_RESULT.md](TUNING_2_9_RESULT.md).)
(current behaviour). D5 rows marked, [TUNING_2_9_RESULT.md](TUNING_2_9_RESULT.md) added, `rohit/tuning-2-9` pushed, PR
[#107](https://github.com/Adhithyan245/OpsPilot/pull/107) open, stacked on #92 (base `rohit/full-system-variant`), with Sonika and Adhi requested.
Before that, the Stage A run itself: `origin/dev` merged into `rohit/tuning-2-9` only for #99, guard 75/75 on checks 1–3.)
Before that: 2026-11-27 (#92 unblocked: #77 and #78 merged, so #92 now targets `dev`; `origin/dev` merged in
**Last updated:** 2026-11-28 (#93, `rohit/stage3-runs`, now based on `dev` after #92 merged: task 4.2 follows the
#37 rule. A removed fault type makes check 5 **not applicable** (abstain, no missing evidence), so the verdict
falls to checks 1–3 (`verdict_without_check5` in the report), and can be accept; with `no_signature = "abstain"`
the old rule (not_sure / reject, never accept) still applies. The `PENDING_93` strict-xfail markers are gone; the
CLI docstring and HIDDEN_FAULT.md are updated, with a new `re2-tt-004` table (all 5 conditions ok). See
[HIDDEN_FAULT.md](HIDDEN_FAULT.md).)
Before that: 2026-11-25 (task 4.2, `rohit/stage3-runs` from `rohit/full-system-variant`, rebased on `f84d385` 2026-11-26, PR stacked on
#92: the hidden-fault mechanism now routes the **full main-arm record** (checks 1, 2, 3, 5) with check 5's library
reduced, instead of check 5 alone; must land before M2. 2026-11-26, from Pavani's and Adhi's reviews: `run_hidden_fault` refuses a reserved case (reserved list loaded first, fail closed), and the f1–f5 grouping reason is corrected (identical signatures, so one condition instead of five; check 5 reads only the claimed type's entry). Later on 2026-11-26: tests for the run-record path (Adhi's point 3), and the M2 record location is agreed (`docs/eval/m2_freeze.json`, #89). Post-M2 run scripts for 3.3, 3.4 and 4.2 are designed and
agreed with Rohit, not written; see [Next step](#next-step)).
Before that: 2026-11-27, later (#92: check 5 `no_signature = "not_applicable"`, decided on #37 (Sonika's
option (b), agreed by Pavani, Adhi and Rohit): a fault type with no library entry is a not-applicable abstain, which the
router ignores. New hashes: main `7e8e1bf2…`, full system `5aee478a…`; pilot unchanged `0e7d95f3…` (keeps `"abstain"`).
D5 row and amendment. **Correction:** RE3 f1–f5 HAVE library entries, so this does not make them acceptable; they still
abstain with missing evidence (no K `error` baseline/points). The 4 hidden-fault (4.2) tests that expect the old
behaviour are strict xfail until #93 updates them.) Before that: 2026-11-27 (#92 unblocked: #77 and #78 merged, so #92 now targets `dev`; `origin/dev` merged in
(handoff conflict only; no config hash moves: main `0298a608…`, full system `c4ba1092…`, pilot `0e7d95f3…`
byte-identical to dev). Sonika's review on #92: her three #90 tests in `tests/test_eval_adapters.py` fixed with her OK
(`_second_config` builds from the live main config; `eval_helpers.verdict(check_ids=)` takes the record's own config's
list), `gate1_helpers.write_verdicts` docstring fixed. **Open for the team: check 5's "no library entry" (see Open
issues).**)
Before that: 2026-11-26, night (task 2.9 grid **fixed** before any run, `rohit/tuning-2-9` rebased onto
`rohit/full-system-variant` `f84d385`, local, not pushed: case list `configs/tuning_2_9_cases.txt` (53 cases, pilot
included, SHA-256 `a685cc7a…`), config hash `0298a608…`, 92 Stage A settings, no Stage B (router values confirmed),
selection rule; [TUNING_2_9_PLAN.md](TUNING_2_9_PLAN.md) section 5. The run waits for Rohit's go and for #99 (pilot
unlock, on dev) to reach the base).
Before that: 2026-11-26, later (task 2.9: shared T for checks 2, 3, 5 with candidates 30 s / 60 s in the
grid; D5 rows carry their sources and pr `TODO`). Earlier that day (task 2.9, `rohit/tuning-2-9`, local: third `persistence_unit` option
`"samples_or_duration"` in the shared `onset.py` (N distinct samples or T s continuously anomalous; T =
per-check `persistence_duration_s`, unset/[NEEDS]), wired into checks 2, 3, 4, 5, 7 (default still "points", no
config or hash change), D5 rows added, harness grid takes T for checks 2, 3, 5; T candidates still open).
Before that: 2026-11-25 (task 2.9, `rohit/tuning-2-9`, local, not pushed, cut from `rohit/full-system-variant`
`c3499eb`: design approved by Rohit, [TUNING_2_9_PLAN.md](TUNING_2_9_PLAN.md); tuning harness v2 **re-check mode** built,
fixture tests only, no real sweep run; see [TUNING.md](TUNING.md) "Re-check mode").
Before that: 2026-11-25 (Stage 2 config for the 2026-12-01 dev dry run, PR
[#92](https://github.com/Adhithyan245/OpsPilot/pull/92), `rohit/full-system-variant`, **stacked on #77** (which holds #78 and
#76), per Sonika's notes on #90 and D15 (5): `verifier.toml` main arm = checks 1, 2, 3, 5; new
`verifier_full_system.toml` (checks 1–5 and 7, `max_retries = 0`, held in step by `pilot.check_derived_config`);
`verifier_pilot.toml` stays at checks 1–3, frozen at `0e7d95f3…` by #78 (G1e prototype, D12; merged up through #77 as `96dfb02`); `sweep_verdicts --variant full_system` (opspilot only,
`variant = "full_system"`, no BARO) and `--arms baro_filter` (BARO rankers + baro_filter records under the main hash,
so #90's ranker check passes); `variant` in `make_record`, the audit log's `loop_start` and replay; D5 row and scope
for the new file. The main-arm multi-case driver (retry loop) is **not** built: who writes it is being agreed with
Adhi. See [SWEEP_VERDICTS.md](SWEEP_VERDICTS.md#stage-2-modes-pr-92-d15-5-for-the-2026-12-01-dev-dry-run)).
Before that: 2026-11-24 (check 5 strengthening, PR #78, `rohit/check5-strengthen` from `origin/dev` `d019334`, PR **held
open until G1a is recorded**: shared-detector `persistence_unit` (default "points"; checks 2, 3, 4, 5, 7 each
unset, i.e. absent = "points"), check 5's fault_signature claim rule (`verify_claims`, unset = off), docs stating that check 5 shares BARO's
input (K equals M point for point), f1–f5 and zero-baseline decisions, the guarded `scripts/check5_measure.py`;
D5 rows added; design note [CHECK5_STRENGTHEN.md](CHECK5_STRENGTHEN.md)). Follow-up the same day: `persistence_unit`
now uses the same "unset" convention as #76 and #77 (key absent from the config; D5 value `unset`; unset = off /
current behaviour, stated in D5's format note), #77's `unset` support in `scripts/check_provisional_values.py` taken
verbatim, and the ruff findings in `baro_onset.py` and `tests/test_check5_measure.py` fixed. 2026-11-25, Sonika's
requirement: `configs/verifier_pilot.toml` restored to dev's version and frozen at config hash `0e7d95f3…` (Gate 1
records are validated against it); `check_pilot_config` checks that hash instead of equality with `verifier.toml`;
`[check5] verify_claims` is optional too and left unset (absent = off), so neither config hash moves
(`verifier.toml` stays dev's `bc5ad633…`, fixtures identical to dev); test pins the pilot hash. Smaller review points:
claims about any service are judged (intended, documented, tested); the no-library abstain cites baseline_ids.
Before that: 2026-11-22 (PR #70, `rohit/replay-no-diagnosis` from `origin/dev` `bd5acc2`: `scripts/replay.py` now exits 0 on a
complete audit log whose attempt 1 produced no diagnosis (it used to exit 2 with `FileNotFoundError` on the report);
found in the real-Ollama test of PR #58. Approved by Adhi at `b3226e4`; `origin/dev` `24b8bdc` merged in after #58,
#55 and #68, handoff-only conflict; re-approval requested).
Before that: 2026-11-22 (`rohit/feedback-negative-findings`, #58: retry feedback lists negative
findings on their own line, Sonika's #41 NB3; verdicts and routing unchanged; approved by Adhi and Sonika
at `a2db140`; `origin/dev` `bd5acc2` merged in, after #60, #67 and #69, docs-only conflicts; real-Ollama test (D10)
passed and posted on #58; **merged 2026-11-22 as `24b8bdc`**).
Before that: 2026-11-22 (PR #60, `rohit/baro-onset`: the revised `baro_onset` case-onset rule (earliest
clean symptom onset, cut-off signals skipped) is **confirmed by Sonika** on #60, with Adhi and Pavani; D5 marked
confirmed; `origin/dev` `3fd98ba` (#69) merged in. Earlier the same day: the rule revised, `RANKER_VERSION`
0.6.1, `origin/dev` `bb3272a` merged in (#62, #63, #64, #66)).
Before that: 2026-11-22 UTC (`rohit/sweep-verdicts-rank-all`: the sweep-verdicts runner now ranks every listed
case. #64's first real run left 10 of 60 cases without ranker output; that output is kept as `…-incomplete-50rankers`
and a fresh run follows the merge; see [SWEEP_VERDICTS.md](SWEEP_VERDICTS.md)).
Before that: 2026-11-21 UTC (`rohit/g1e-sweep-verdicts`, #64: the G1e sweep-verdicts runner; merged, with D12 on dev).
Before that: 2026-11-20 (task 3.3 prep, `rohit/baro-onset` from `origin/dev` `a8fe883`: the `baro_onset` BARO
variant, D9 (d); `origin/dev` `cca42be` merged in after #56 and #59).
Before that: 2026-11-21 (`rohit/score-applicable-checks`, #57: D9 (c), the score counts only
applicable checks; verdict record 1.2.0, verifier 0.2.0; `origin/dev` `d7747b4` merged in, after Sonika's
harness change #61; strict xfail removed, joinable fixtures bumped to 1.2.0).
Before that: 2026-11-20 UTC (Stage 1 sweep log: guard tests, #45, #47, #52, #53, the set-aside sweep
`7812a7` (#49) and the rerun `a09b6f` with its post-sweep check; see
[Stage 1 sweep log](#stage-1-sweep-log-2026-11-16-to-2026-11-20)). Before that: 2026-11-16 UTC (roster rerun on `re2-tt-004` with Adhi's `1a3279b` and `2fcd970`;
see [Roster rerun](#roster-rerun-re2-tt-004-2026-11-16-utc)). Before that: 2026-11-15 (PR #41, `rohit/negative-findings`: Sonika's review points B1 and
non-blocking 1 and 2 addressed, `origin/dev` `aa3cd5c` merged in, after #24, #26, #30, #39 and #40).
Earlier the same day: #41 opened from `origin/dev` `264ac5d` (checks 2 and 7 list quiet signals as
negative findings; #33 and #36 merged).
Before that: 2026-11-15 (PR #26, `rohit/tuning-harness`: approved by Adhi and Sonika;
`origin/dev` `756516d` merged in, after #30 (pilot runner) merged). Earlier: 2026-11-14 docs pass (#36).

Read this first if you are picking up the verifier work. For what the pieces are and how they fit,
start with the overview in [README.md](README.md#verifier-overview). The technical map of
everything the verifier depends on is [verifier_interfaces.md](verifier_interfaces.md).

This file was rewritten on 2026-11-13 to match dev. The older per-PR notes and the archive of
messages already sent are in git history (`git log -p -- docs/verifier/HANDOFF_verifier.md`).

## Status

Everything below is **pre-Gate-1**. Every verifier, router and BARO-filter value is
**PROVISIONAL** under decision D5 (docs/DECISIONS.md) until it is tuned on dev at task 2.9 or
confirmed at M2. No check has run on more than one case. Checks 4, 5 and 7 are built early as
prototypes. Gate 1 (rule G1c) may change their build order or definitions.

| Task | What | State |
|---|---|---|
| 4.1 | Poisoned-mode verifier producer (`sweep_verdicts --poison-dir --variant`, main arm, attempt 1, checks read through the overlay; held-out mode with a per-variant claim); verdict record 1.3.0 `poison` block | **Open PR** (`rohit/poisoned-verdicts`; Sonika, Pavani). Merges after #131, before M2. Needs Sonika's `_check_score` fix and an R3 exemption in #122. [POISON_VERDICTS.md](POISON_VERDICTS.md) |
| 2.3 / 2.6 | Main-arm multi-case driver `router/main_arm.py` (retry loop over a case list, first-pass sharing, BARO filter + rankers, resume, D16 (5) re-run path) | **Open, #100** (`rohit/main-arm-driver`, stacked on #92). D10 real-Ollama test passed 2026-11-26. [MAIN_ARM.md](MAIN_ARM.md) |
| 0.4 | Verdict-record schema v1.1.0 | **On dev** (#2, #3; config-hash rule #5, #8). [VERDICT_RECORD.md](VERDICT_RECORD.md) |
| 0.4 / D9 (c) | Verdict record v1.2.0: `score` = passes over the applicable checks; router rule 4a "no check applies" | **Open, [#57](https://github.com/Adhithyan245/OpsPilot/pull/57)** (`rohit/score-applicable-checks`). Verdicts, router actions and feedback unchanged (exhaustive test); config hash unchanged (`bc5ad633…`). Sonika's harness side merged (#61); xfail removed, joinable fixtures 1.2.0; waiting for re-approval |
| 1.6 | Check 1: evidence exists | **On dev** (#13). Provisional `[check1]` |
| 1.6 | Checks 2 and 3, shared onset detector `onset.py` | **On dev** (#15). Provisional `[onset]`, `[check2]`, `[check3]`. [CHECKS_2_3.md](CHECKS_2_3.md) |
| 1.6 | BARO-agreement filter (single case) | **On dev** (#11). Provisional `[baro]`. [baro_filter_plan.md](baro_filter_plan.md) |
| 1.6 / D-7 | BARO wrapper reads the store's `valid_services` view | **On dev** (#35, `RANKER_VERSION` 0.5.0). The pair is complete: Sonika's harness (#34) and Adhi's agent (#28) read the same view |
| 2.1 (prototype) | Check 4: directed propagation path | **On dev** (#16; #29 moved it to the shared `onset.py` and deleted the stand-in `check4_onset_standin.py`) |
| 2.1 (strengthen, G1a) | Check 4 vacuous-path fix: rules A (onset order, ≥ 2 hops), B1 (root before off-path neighbours), C (specificity guard), all **off**, values **unset**; per D15 they stay off (unset) this term and check 4 runs untuned with the guards off in the full-system variant through M2; guarded script `scripts/check4_vacuous.py` | **On dev** (#77, merged 2026-11-27, after #78). [CHECK4_STRENGTHEN.md](CHECK4_STRENGTHEN.md). Measured on the 15 allowed traced dev cases: correct root passes 12/15, and 151 of 207 path-reachable wrong services pass too. RE3-TT keeps abstaining (option (a), documented). Not B2 (mirrors BARO). Reuses #78's `[check4] persistence_unit` (unset, key absent = points). With `distinct_samples`, wrong passes 151/207 → 115/181 but re2-tt-077's correct root fails (symptom loses its onset): input for 2.9. Check 4 is in the full-system `[checks]` only (#92) |
| 2.2 (prototype) | Check 5 and the DRAFT fault signature library | **On dev** (#17). [CHECK5.md](CHECK5.md) |
| 2.2 (prototype) | Check 7: second source | **On dev** (#18) |
| 1.6 / 2.2 | Checks 2 and 7 list quiet signals/families as `(negative finding)` items in `missing_evidence` (for #39's coding) | **Open, PR #41** (`rohit/negative-findings`). Adhi approved; Sonika's changes (B1, NB1, NB2) pushed 2026-11-15, re-review requested. Verdicts, router actions and retry feedback unchanged on `re2-tt-004` vs dev |
| 2.3 | Verdict router and retry loop | **On dev** (#10). Provisional `[router]`. [ROUTER.md](ROUTER.md) |
| 2.4 | Audit log, config archive, replay | **On dev** (#12). [AUDIT_REPLAY.md](AUDIT_REPLAY.md). `baro_filter` records are not replayed yet |
| — | D5 provisional-values table and its checker | **On dev** (#19). `python scripts/check_provisional_values.py` |
| — | Follow-ups (fixture `store_schema_version`, replay docstring, eval.toml text) | **On dev** (#27) |
| 1.7 | BARO-agreement pilot runner | **On dev** (#30, merged 2026-11-15). Tested on fixtures, the real pilot list and pin, and the real `re2-tt-004` checks and BARO. Has not judged a real pilot case (needs the sweep). [PILOT.md](PILOT.md) |
| 1.6 / G1e | Sweep-verdicts runner: both arms + BARO on all 60 sweep cases, 3 models, attempt 1 only, no model calls | **On dev** (#64), choices A and B settled by D12; C (one-tree layout) agreed by Sonika on #49. First real run (2026-11-22, `bb3272a`): verdict records pass the report's checks, but only 50 of 60 cases got ranker output (the 10 with no submitted diagnosis from any model, none reserved). **Fix in an open PR** (`rohit/sweep-verdicts-rank-all`): BARO ranks every listed case, and a run that leaves one unranked writes nothing. The incomplete output is kept, renamed `…-incomplete-50rankers`; rerun after the merge. Shares `pilot.Judge` / `pilot.write_audit` with the pilot. [SWEEP_VERDICTS.md](SWEEP_VERDICTS.md) |
| 2.2 / D15 (5) | Main arm checks 1, 2, 3, 5; full-system variant config and producer (`--variant full_system`); BARO mode under the main config (`--arms baro_filter`); `variant` through record, audit and replay | **Open PR [#92](https://github.com/Adhithyan245/OpsPilot/pull/92), ready for review** (Sonika, Adhi; `rohit/full-system-variant`, stacked on #77, so it merges after #78 and #77). Fixture tests only; not run on real data. Full suite green. [SWEEP_VERDICTS.md](SWEEP_VERDICTS.md) |
| 2.9 (prototype) | Tuning harness for D5 `[router]` rules (dev only) | **On dev** (#26, merged 2026-11-15, `aa3cd5c`). [TUNING.md](TUNING.md) |
| 2.9 (v2) | Re-check mode: re-runs the main arm's checks per setting on stored attempt-1 runs; sweeps `persistence_unit` (checks 2, 3, 5) and `[check5] verify_claims` besides the router rules; fixed case list, regression guard, pooled results, selection rule as a candidate only | **Open PR [#107](https://github.com/Adhithyan245/OpsPilot/pull/107)** (`rohit/tuning-2-9`, stacked on #92; Sonika, Adhi requested). Stage A run 2026-11-27 UTC on 53 cases (75 diagnoses): **no candidate**, so every value stays unset. [TUNING_2_9_PLAN.md](TUNING_2_9_PLAN.md), [TUNING_2_9_RESULT.md](TUNING_2_9_RESULT.md) |
| 4.2 | Hidden-fault test | Prototype **on dev** (#25). **Full main-arm routing: open PR #93, based on `dev`; #37 rule since 2026-11-28** (`rohit/stage3-runs`): checks 1, 2, 3 run once under the real config, the arm is routed with control and reduced check 5; expected `not_sure`, or `reject` when another check fails, never `accept`. Multi-case Stage 4 script designed, not written (7 conditions incl. f1–f5 as one group, **needs team sign-off**). [HIDDEN_FAULT.md](HIDDEN_FAULT.md) |
| 3.3 (prep) | BARO-onset ablation: the `baro_onset` ranker variant | **#60 merged** 2026-11-22 (`rohit/baro-onset`, builds on D9 (d), #48 merged). BARO splits at the **earliest clean onset** of check 3's symptom signals (shared `onset.py`; cut-off signals skipped) instead of `alert_ts`; `RANKER_VERSION` 0.6.1; main arm unchanged apart from the version string. Rule in D5 (revised 2026-11-22 before 3.3 ran; Sonika's confirmation pending). On `re2-tt-004` the variant ranks: split at `istio-latency-95`'s onset 04:49:42 (`istio-latency-99` cut off, skipped). The 3.3 run itself waits for 3.1. **Agreed 2026-11-25: rankers only** (no `baro_filter` verdict variant); run script built in #104 (merged; `python -m opspilot.verifier.held_out_runs baro-onset`, with a dev mode via `--cases`), summary status counts named by source in #117: `baro_onset` rankings on the held-out cases, main BARO rows taken from 3.1's folder (not re-run: a second main row would be a `DuplicateKeyError`); scored in Sonika's sealed read (recorded re-reads allowed, #37) |
| 3.4 | Path-check sanity (random wrong services) | Run script designed, not written (2026-11-25): `check4_vacuous.py`'s method, **label-free** on the held-out cases: check 4 on every valid service, plus a seeded service order; the first service in that order that isn't the true root is picked in Sonika's labelled pass. Frozen full-system config (`verifier_full`). Reported as exploratory |
| — | Multi-source BARO arm | Inputs written up ([mmbaro_inputs.md](mmbaro_inputs.md)); wrapper not built |

### Not on dev (rule: a shared interface is available only once it is on dev)

- `splits/reserved_remeasure.json` and `splits/pilot_cases.json`: Sonika's **PR #33**, **merged
  2026-11-15**, so both are on dev now.
- `docs/verifier/PILOT.md` and `configs/verifier_pilot.toml`: in PR #30.
- Sonika's `load_reserved_case_ids(config, path=None)` **is on dev** (`src/opspilot/eval/reserved.py`,
  from PR #14). It fails closed: with no `splits/reserved_remeasure.json` it raises, so no
  multi-case verifier or BARO run can start until #33 merges.
- **Now on dev (since #33, 2026-11-15):** `splits/reserved_remeasure.json`, `splits/pilot_cases.json`
  (32 cases), their pins `[reserved] sha256` and `[pilot] sha256` in `configs/eval.toml`, and
  Sonika's `load_reserved_case_ids(config, path=None)` and `load_pilot_case_ids(config, path=None)`
  in `src/opspilot/eval/reserved.py`. Both fail closed (missing file, unset or different hash).
- **Now on dev (since #30, 2026-11-15):** `docs/verifier/PILOT.md`, `configs/verifier_pilot.toml`,
  `src/opspilot/verifier/pilot.py`.

## Pull requests

| PR | Branch | Task | State (2026-11-15) |
|---|---|---|---|
| [#1](https://github.com/Adhithyan245/OpsPilot/pull/1) | `rohit/setup` | interface map, fixtures | Merged 2026-11-09 (no GitHub review; Adhi approved outside GitHub) |
| [#2](https://github.com/Adhithyan245/OpsPilot/pull/2) | `rohit/verdict-schema` | 0.4 | Merged 2026-11-09 |
| [#3](https://github.com/Adhithyan245/OpsPilot/pull/3) | `rohit/verdict-schema-v1.1` | 0.4 | Merged 2026-11-09, **before** Sonika's approval (she approved after) |
| [#5](https://github.com/Adhithyan245/OpsPilot/pull/5) | `rohit/verdict-config-hash` | 0.4 | Merged 2026-11-10 |
| [#6](https://github.com/Adhithyan245/OpsPilot/pull/6) | `rohit/baro-filter` | 1.6 plan | Closed, superseded by #11 |
| [#7](https://github.com/Adhithyan245/OpsPilot/pull/7) | `rohit/mmbaro-inputs` | 3.1 prep | Merged 2026-11-11 |
| [#8](https://github.com/Adhithyan245/OpsPilot/pull/8) | `rohit/config-hash-followups` | 0.4 | Merged 2026-11-11 |
| [#9](https://github.com/Adhithyan245/OpsPilot/pull/9) | `rohit/mmbaro-d6-notes` | 3.1 prep | Merged 2026-11-11 |
| [#10](https://github.com/Adhithyan245/OpsPilot/pull/10) | `rohit/router` | 2.3 | Merged 2026-11-11 |
| [#11](https://github.com/Adhithyan245/OpsPilot/pull/11) | `rohit/baro-filter-impl` | 1.6 | Merged 2026-11-11 |
| [#12](https://github.com/Adhithyan245/OpsPilot/pull/12) | `rohit/audit-replay` | 2.4 | Merged 2026-11-11 |
| [#13](https://github.com/Adhithyan245/OpsPilot/pull/13) | `rohit/check1` | 1.6 | Merged 2026-11-11 |
| [#15](https://github.com/Adhithyan245/OpsPilot/pull/15) | `rohit/check2-3` | 1.6 | Merged 2026-11-12 |
| [#16](https://github.com/Adhithyan245/OpsPilot/pull/16) | `rohit/check4` | 2.1 prototype | Merged 2026-11-11 |
| [#17](https://github.com/Adhithyan245/OpsPilot/pull/17) | `rohit/check5` | 2.2 prototype | Merged 2026-11-12 |
| [#18](https://github.com/Adhithyan245/OpsPilot/pull/18) | `rohit/check7` | 2.2 prototype | Merged 2026-11-12 |
| [#19](https://github.com/Adhithyan245/OpsPilot/pull/19) | `rohit/decision-provisional-values` | D5 | Merged 2026-11-11 (all four approved) |
| [#25](https://github.com/Adhithyan245/OpsPilot/pull/25) | `rohit/hidden-fault` | 4.2 prototype | Merged 2026-11-14 |
| [#26](https://github.com/Adhithyan245/OpsPilot/pull/26) | `rohit/tuning-harness` | 2.9 prototype | Merged 2026-11-15 (`aa3cd5c`) |
| [#27](https://github.com/Adhithyan245/OpsPilot/pull/27) | `rohit/followups` | 0.4, 2.4, 1.6 | Merged 2026-11-12 |
| [#29](https://github.com/Adhithyan245/OpsPilot/pull/29) | `rohit/check4-shared-onset` | 2.1 prototype | Merged 2026-11-15 (UTC) |
| [#30](https://github.com/Adhithyan245/OpsPilot/pull/30) | `rohit/pilot-runner` | 1.7 | Merged 2026-11-15 (2026-11-16 UTC) |
| [#35](https://github.com/Adhithyan245/OpsPilot/pull/35) | `rohit/baro-valid-services-view` | 1.6 / D-7 | Merged 2026-11-15 (UTC) |
| [#36](https://github.com/Adhithyan245/OpsPilot/pull/36) | `rohit/docs-pass` | docs | Merged 2026-11-15 (UTC) |
| [#41](https://github.com/Adhithyan245/OpsPilot/pull/41) | `rohit/negative-findings` | 1.6 / 2.2 | Merged (`9c1c515`). NB3 follow-up: [#58](https://github.com/Adhithyan245/OpsPilot/pull/58) **merged 2026-11-22 (`24b8bdc`)**, approved by Adhi and Sonika at `a2db140`; real-Ollama retry test (D10) passed, result posted on #58 |
| [#57](https://github.com/Adhithyan245/OpsPilot/pull/57) | `rohit/score-applicable-checks` | 0.4 / D9 (c) | Merged (`65197d9`), after Sonika's #61 |
| [#60](https://github.com/Adhithyan245/OpsPilot/pull/60) | `rohit/baro-onset` | 3.3 prep | Merged (`bd5acc2`), 2026-11-22 |
| [#58](https://github.com/Adhithyan245/OpsPilot/pull/58) | `rohit/feedback-negative-findings` | 2.3 | Merged 2026-11-22 (`24b8bdc`); real-Ollama test (D10) passed, result posted on #58 |
| [#92](https://github.com/Adhithyan245/OpsPilot/pull/92) | `rohit/full-system-variant` | 2.2 / D15 (5) | **Open**, base `dev` since 2026-11-27 (#77 merged). Adhi approved at `f84d385`; Sonika requested changes (her #90 tests after the dev merge: fixed; check 5 no-library-entry: team decision, below) |
| [#107](https://github.com/Adhithyan245/OpsPilot/pull/107) | `rohit/tuning-2-9` | 2.9 | **Open** 2026-11-27, base `rohit/full-system-variant` (#92); Sonika and Adhi requested. No candidate; D5 rows confirmed unset |
| [#100](https://github.com/Adhithyan245/OpsPilot/pull/100) | `rohit/main-arm-driver` | 2.3 / 2.6 | **Open** 2026-11-26, base `rohit/full-system-variant` (#92); D10 passed; reviewers Adhi (agent side), Sonika |
| [#70](https://github.com/Adhithyan245/OpsPilot/pull/70) | `rohit/replay-no-diagnosis` | 2.4 | **Open** 2026-11-22: replay of a no-diagnosis log; approved by Adhi at `b3226e4`; caught up with dev (handoff-only conflict), re-approval requested |
| [#76](https://github.com/Adhithyan245/OpsPilot/pull/76) | `rohit/check7-strengthen` | 2.2 | Open, **held until G1a is recorded** (do not merge); review requested from Sonika |

Paired PRs from others, now merged: Adhi's **#28** and Sonika's **#34** (valid-services view,
with #35). Sonika's **#33** (reserved groups and pilot list) merged 2026-11-15. Other people's open PRs
that the verifier waits on: **#22** (Gate 1 sign-off, still a
draft; approved by the other three), **#24** (Gate 1 report tool; changes requested by Adhi and
Rohit) and **#39** (failure-mode codebook, task 1.8; asks Rohit to confirm the mode → check
mapping).

## Gate 0 result (task 0.6, `re2-tt-004`)

All runs were free, on local Ollama on Rohit's Mac, against a store v1.3.0 copy of `re2-tt-004`
from Pavani. Run records stay local under `data/runs/` and are not committed (D3). Each run was a
different model or setting, not a re-run of the same setup for a better result (rule 0.6).

| Run ID | Model | Status | Notes |
|---|---|---|---|
| `agent-ollama-local-20261112T164200Z-6d4f23` | qwen3:4b | `invalid_submission` | All 3 submits named `travelservice`, not a service in this case (the store has `ts-travel-service`). 5 turns, 2 tool calls, 218 s |
| `agent-ollama-local-20261112T170552Z-44b576` | qwen3:14b (Adhi approved) | `invalid_submission` | Valid service (`ts-ui-dashboard`), but `ranked_candidates` repeated an entry on all 3 submits. 5 turns, 1 tool call, 99 s |
| `agent-ollama-local-20261112T171835Z-e0a910` | gpt-oss:20b | `api_error` | 18 turns, then Ollama 500 after filling the 16,384-token context. Adhi added `OPSPILOT_OLLAMA_NUM_CTX` in response (`402786c`, on dev) |
| `agent-ollama-local-20261112T175619Z-67cb5a` | gpt-oss:20b, `num_ctx` 65536 | `invalid_submission` | 30 turns, 25 tool calls; a claim missing `statement` on all 3 submits |
| `agent-ollama-local-20261112T182649Z-409956` | gpt-oss:20b, `num_ctx` 65536 | `max_tokens` | 21 turns, 19 tool calls; first submit had claim fields outside the schema |
| `agent-ollama-local-20261113T050848Z-37bd5e` | gpt-oss:20b, `num_ctx` 65536, agent 0.3.4 | **`submitted`** | 17 turns, 13 tool calls, 242 s, $0. Root cause `ts-travel-service`, fault `delay`, confidence 1. Cites one evidence ID that no tool call returned (`cited_but_unseen_evidence_ids`) |

**Verifier on the submitted run** (`agent-ollama-local-20261113T050848Z-37bd5e`, dev config hash
`04cbeb00…`, one case):

| Step | Result |
|---|---|
| Check 1 (with `--run`) | **fail**: cites `re2-tt-004/M/2006472`, which no tool call returned. The claim's text matches `M/2006467`, which was returned |
| Checks 2 and 3 | **abstain**: no anomaly claim with a signal on the root-cause service |
| Router (`opspilot` arm, checks 1–3) | **reject**, score 0, `sent_back`; the feedback names the unseen ID and the missing signal |
| BARO-agreement filter | **reject**: BARO's top-1 is `ts-order-service`; `ts-travel-service` ranks 11th. Output in local `data/baro/04cbeb00045f/` |
| Audit replay | **matches** the originals; exit code 3, because the loop was deliberately stopped before attempt 2 (no model call) |
| Outside the current arm (prototypes) | check 4 **abstain**, check 5 **fail**, check 7 **abstain** |

Whether the diagnosis is correct needs labels; that is the harness's job on dev labels, not
checked here.

**So Gate 0 is met in shape**: one case went from raw data to a submitted diagnosis to a real
verdict record. Ingestion time per case is known (`re2-tt-004`: 7.1 s on Rohit's machine).
The team recorded Gate 0 as met in **D7** (docs/DECISIONS.md, 2026-11-14, from issue #23); it
also notes the diagnosis is wrong against the dev label, which the verifier caught. Two notes for
whoever re-runs locally: the macOS `hidden` flag on the editable-install `.pth` makes Python 3.14
skip it (`PYTHONPATH=src` or `chflags nohidden <file>`), and the old store is kept as
`data/store_backup_v1.2.0`.

## Roster rerun (`re2-tt-004`, 2026-11-16 UTC)

Rohit's Mac, `origin/dev` at `38f6487`, which includes Adhi's `1a3279b` (agent 0.4.2: a cut or full
Ollama context stops the run as `api_error`; `num_ctx` 131072 for gpt-oss-20b, 32768 for both qwen) and
`2fcd970` (digests pinned). Ollama server 0.40.11. Run one at a time with
`python -m opspilot.agent sweep --models <key> --case re2-tt-004 --max-cost-usd 0`, one run per
model, $0, no context or model env overrides (only `PYTHONPATH=src` and `OPSPILOT_STORE_DIR` to
reach the code and store from a worktree). Run folders are local under `data/runs/`, not committed.

| Model | Sweep folder | Status | Root cause (service, fault, confidence) | `num_ctx` sent | Real peak prompt | Wall time |
|---|---|---|---|---|---|---|
| gpt-oss-20b | `sweep-20261116T032819Z-7d5b82` | `submitted` | ts-admin-order-service, `mem`, 0.90 | 131072 | 54,112 | 254 s |
| qwen3-14b | `sweep-20261116T033248Z-83a8d4` | `submitted` | ts-ui-dashboard, `f5`, 0.95 | 32768 | 14,810 | 289 s |
| qwen3-8b | `sweep-20261116T033754Z-5cb3a9` | `submitted` | ts-ui-dashboard, `delay`, 0.95 | 32768 | 16,296 | 95 s |

All three ran with the pinned digest, 100% on GPU (every layer offloaded) and with no memory errors, and
Ollama logged `truncated = 0` on every request (38 of 38). Correctness against dev labels was not checked.

- **Guard double-count bug (Adhi's area, reported, not fixed here).** `_check_context` takes prompt
  size as `prompt_eval_count + prompt_eval_cached_count`. On Ollama 0.40.11, `prompt_eval_count`
  is already the whole prompt (it equals llama-server's `task.n_tokens` on all 38 requests), so the
  recorded `peak_prompt_tokens` are about double the real ones (107,749 / 27,912 / 32,048 above) and
  the context-full stop fires at about half of `num_ctx`. qwen3-8b came within 249 tokens of a false
  `api_error` while really using about 16.8K of 32K.
- **Untested.** No request was cut and no window filled, so neither guard path (cut or full) has
  fired on real data. Every served digest matched its pin, so the digest-mismatch refusal is untested
  too.

## Stage 1 sweep log (2026-11-16 to 2026-11-20)

Short entries, newest last; details are on the linked PRs and issue. Everything ran on Rohit's Mac on
local Ollama 0.40.11, at $0. No labels were read and no diagnosis was judged for correctness. Run folders
and logs are local and not committed (D3). The hashes below are SHA-256. A folder digest is computed
from `data/runs/` (the paths in the listing count toward the digest, so run it from there):
`find <sweep-folder> -type f -print0 | sort -z | xargs -0 shasum -a 256 | shasum -a 256`.

- **Guard tests (2026-11-16, dev `6ae89a3`, agent 0.4.3, `re2-tt-004`).** gpt-oss-20b at `num_ctx` 8192
  stopped as `api_error` (ContextLimitError, cut detected). qwen3-8b at 32768 submitted with no false stop
  (peak 30,687). Recorded prompt tokens matched Ollama's `task.n_tokens`, so the double count above is
  fixed. Gap found: if Ollama cuts a prompt to about `num_ctx`/2 and the result is still larger than the
  previous prompt, the guard can't see it. #49 later found 8 such runs. #47 replaced cut detection with
  a pre-send check. Records: `data/runs/guard-tests/`.
- **[#45](https://github.com/Adhithyan245/OpsPilot/pull/45) (Adhi, agent 0.4.4):** qwen3-8b `num_ctx`
  32768 → 40960. Reviewed and tested on real Ollama (40960 matches `ollama show`; digest matches its pin).
  Approved; merged 2026-11-16 (`5f217c9`).
- **First sweep `sweep-20261117T013013Z-7812a7` (`5f217c9`, agent 0.4.4).** 180 runs: 54 submitted,
  14 invalid_submission, 109 api_error, 3 max_tokens; 18.2 h. The diagnosis is on
  [#49](https://github.com/Adhithyan245/OpsPilot/issues/49): most api_errors were setup failures, not
  model behaviour. **Set aside:** it isn't used for metrics (agreed on #49). The fixes went into #47 and
  the sweep was rerun as `a09b6f` below. The set-aside isn't in docs/DECISIONS.md yet: on #49, Adhi asked
  Sonika to record it. Hashes (the values recorded for D11):
  - folder (183 files): `104df42caf0817c31f47086a1cb6006ae162197fdf69b6d18d833cf17e2f6de0`
  - `ollama-sweep-20261116.log`: `b9b4fff31ed414c834fb018c79fa40ac92dc1105bf75f196174e3c9d9a6ca41d`
  - `sweep-run.log`: `b1cfc76f72de6a8171ce085cabe8b9b253291c9f061cc73e7c54229a096b9161`
- **[#47](https://github.com/Adhithyan245/OpsPilot/pull/47) (Adhi, agent 0.6.x: pre-send context guard,
  24,000-char result cap, 5 calls per turn, max_tokens on a cut-off reply, per-run seed).** Reviewed and
  tested `6ddbf78` with an 18-run batch (6 `dev_sweep60` cases × 3 models, none reserved). There were no
  cuts, but the estimate ran low on the request that brought a big result. Approved 2026-11-19 after the
  combined #52 test; merged `3509b7a`.
- **[#52](https://github.com/Adhithyan245/OpsPilot/pull/52) (Pavani, compact `query_metrics` text).**
  Reviewed from the verifier side: evidence IDs and stored results are unchanged, and the result cap now
  measures the compact text. Tested `bdfa867` (includes #47) with 18 dev runs, none reserved: no cuts,
  and every guard stop was needed. Finding: compact text is about 1.3 characters per token on qwen
  (about 2.0 on gpt-oss), so the guard's 1.8 was unsafe for qwen. Approved; merged `beab6f6`. Report:
  local `data/runs/pr52-review-20261118/`.
- **[#53](https://github.com/Adhithyan245/OpsPilot/pull/53) (Adhi, agent 0.7.1):** per-model guard rate,
  gpt-oss 1.8 and qwen 1.2. Reviewed by recomputing every pre-send estimate from the #52 batch. Approved;
  merged 2026-11-19 (`e4d38b7`).
- **Rerun `sweep-20261120T015320Z-a09b6f` (`e4d38b7`, agent 0.7.1).** 180 runs: 87 submitted,
  45 invalid_submission, 27 api_error, 19 max_tokens, 2 no_submission; 10.5 h (gpt-oss 3.1 h, qwen3-14b
  2.9 h, qwen3-8b 4.5 h). Post-sweep setup check (2026-11-20, read-only; `load_reserved_case_ids()` run
  first; the 7 reserved cases' statuses come from the console log only):
  - Ollama returned HTTP 200 for all 2,338 chat calls, with no warnings, errors or timeouts. No input was
    truncated ("truncating input messages": 0).
  - One `truncated = 1`: qwen3-14b `re2-tt-046`. The reply was context-shifted during generation
    (16,917 prompt + 16,000 output > 32,768). The after-response check stopped the run as `api_error`,
    so nothing from that reply was submitted.
  - All 27 api_errors are guard stops; about 20 hit a genuinely full window. Possible early stops: 1
    clear (qwen3-8b `re2-ss-063`, prompt at 16% of `num_ctx`) and 6 borderline (prompt at 65–70%).
  - invalid_submission, max_tokens and no_submission look like model behaviour. Two things to watch:
    13 runs put `path: []` on non-path claims, and the retry message doesn't tell the model to drop the
    field; and 15 of qwen3-8b's 18 non-reserved max_tokens runs ran away on turn 2.
  - Setup-affected, for the team decision: `re2-tt-046` (14b) and 1–7 possible early guard stops.
  - Hashes (2026-11-20, same command):
    - folder (183 files): `8b24f1817ff032dea987e4e861ee2371adcb09af9bec11686db191d71555880c`
    - `ollama-rerun-20261119.log`: `191e171bb7d87d599c1549f179eedea83c808e2204c1ab031a7162a35b4e8443`
    - `sweep-rerun.log`: `11972ee27c8767d0263f9c7989028f9b1d66556a3cc2a03eb43994acdd651cc7`

## Main-arm driver D10 test (2026-11-26, Rohit's Mac)

Ollama 0.40.11 (app binary, debug log `~/dev/ollama-d10-20261126.log`), gpt-oss-20b, digest `f38aa0c53da5…`. Code
`rohit/main-arm-driver` at `4d8c238` for run 1 and `07c6bd1` for runs 2–4 (the only change: SIGINT restored, see
below). Sweep a09b6f (agent 0.7.1) with `--allow-agent-mismatch` (retries on 0.8.1), root `data/verifier/d10_test/`,
cases `re2-ob-008`, `re2-ss-054`, `re2-tt-019` (none reserved; checked by the driver). $0, 74 cost-log lines.

| Run | What | Result |
|---|---|---|
| 0 | Ollama down | Every input check passed on the real data; stopped at the preflight, exit 3, nothing written |
| 1 | Fresh | `re2-ob-008`: attempt 1 `invalid_submission` → `no_diagnosis`, no model call. `re2-ss-054`: reject → sent_back. `kill -INT` during attempt 2 **did nothing**; `kill -TERM` then stopped it: exit 130, `interrupted/re2-ss-054.json` kind `infrastructure` |
| 2 | `--resume` | Run 1's partial outputs moved to `abandoned/`; case run again; SIGINT during attempt 2 worked (after the fix): exit 130, marker `infrastructure` |
| 3 | `--resume` | Moved to `abandoned/` again and run from attempt 1: reject → **accept** (attempt 2, 59 s). `re2-tt-019`: reject → reject → **reject/final** (304 s, 234 s). 10 min |
| 4 | `--resume` | All 3 skipped: 0 new cost-log lines, every output file unchanged (sha), no `done_now` |

Checks (a scratch script, read only; all OK):
- Each retry run: agent 0.8.1; ollama digest, seed, temperature 1.0, num_predict 5000.
- Each retry's seed equals `run_seed("agent", case, 1, attempt)` and differs from attempt 1's.
- Cost-log lines equal the requests: 12/12, 18/18, 29/29.
- All 3 audit logs are complete, and `replay_audit` matches on all 3.
- No abandoned file under `records/`.
- `adapters.verdict_rows` accepts the output once the retry runs are loaded (9 rows).
- Verify time is 0.1–0.3 s per attempt.

Two interrupted attempts left 15 cost-log lines (13 + 2), kept as spend.

Findings:
- **SIGINT was ignored** when the driver ran as a background job of a non-interactive shell, because the job
  inherits SIGINT as ignored. Fixed in `07c6bd1`: `main()` restores Python's handler
  (`test_main_restores_sigint_and_maps_sigterm`). A Ctrl-C in a terminal was never affected.
- **The same-seed check on a re-run had nothing to compare here.** Both interruptions hit attempt 2 before its run
  record was saved, so `abandoned/index.jsonl` has empty `retry_seeds`. The re-run's seeds are still checked
  against `run_seed(...)`, which is deterministic, so they are the seeds the interrupted attempt was given.
- **Estimate update.** Retry attempts took 59–304 s (the sweep's attempt 1 averaged 180 s) and verification is
  negligible. The dry-run range from the design (about 35 min to 1.9 h of agent time for gpt-oss-20b on the
  non-reserved sweep cases) still holds.

## How to run it

```bash
git config core.hooksPath .githooks
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,baro]"     # baro extra: RCAEval==1.12.0 + scikit-learn
OPSPILOT_STORE_DIR=$(mktemp -d) pytest -q   # empty store, as in CI (see "Tests" below)

# Check 5 design measurements (rohit/check5-strengthen; dev cases in the local store minus reserved and pilot;
# labels only for those cases; ~90 s on 22 cases). Doc: CHECK5_STRENGTHEN.md
python scripts/check5_measure.py --runs data/runs

# Ingest one dev case (free, ~10 s). Raw zips location is per machine.
OPSPILOT_RAW_DIR=~/Downloads python -m opspilot.ingest ingest --case-id re2-tt-004 --workers 1

# Each check on ONE dev case (free). --diagnosis takes a bare diagnosis; check 1 also takes --run.
python -m opspilot.verifier.check1 --case re2-tt-004 --run <agent_run.json>
python -m opspilot.verifier.check4 --case re2-tt-004 --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
python -m opspilot.verifier.check7 --case re2-tt-004 --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
#   (checks 2, 3, 5: same pattern, modules check2 / check3 / check5)

# BARO ranking + ranker output + baro_filter verdict record, ONE dev case (free, ~1 s)
python -m opspilot.verifier baro --case re2-tt-004 --run <agent_run.json>
# Task 3.3 variant (ranking + ranker output only; split at check 3's symptom onset, D9 (d)).
# Writes <case>.baro_onset.json and <case>.baro_onset.ranker_output.json next to the main files.
python -m opspilot.verifier baro --case re2-tt-004 --variant baro_onset
# Onset step of that variant on the local store's dev cases, minus reserved and pilot cases (counts only)
python scripts/onset_counts.py

# Tuning harness (PR #26): dev cases only; refuses reserved cases, and refuses
# G1a pilot cases until configs/eval.toml [pilot] g1a_result + g1a_result_sha256 are set at Gate 1
python scripts/tune_provisional.py --help

# Main-arm driver (retry loop over a case list; Ollama for attempts 2+). Doc: MAIN_ARM.md. Reserved cases make it
# refuse; the dry run uses a case list without them. --resume continues a folder (refused if any version changed).
PYTHONPATH=<worktree>/src OPSPILOT_STORE_DIR=<store> python -m opspilot.router.main_arm --sweep-dir data/runs/<attempt-1 sweep> \
    --model-key gpt-oss-20b --cases splits/dryrun_cases.csv [--resume]
# Replay one case from its audit log (no model calls)
python scripts/replay.py --help

# After editing configs/verifier.toml
python -m opspilot.verifier.fixture_hashes         # refresh fixture config hashes
python scripts/check_provisional_values.py         # D5 table still matches the configs
```

Every CLI takes exactly one `--case`. **Don't loop them over cases.** Multi-case runs go through
the pilot runner (#30), which calls `load_reserved_case_ids()` first (rule V4).

```bash
# Pilot runner (task 1.7, PR #30). No model calls. Needs the sweep folder (task 1.4) and the
# team's pilot model key ([TBD: team], sync agenda item 33). Doc: PILOT.md
python -m opspilot.verifier.pilot --model-key <sweep model key> --sweep-dir <sweep output folder>
pytest -q tests/test_pilot.py        # fakes, plus the real pilot list; the re2-tt-004 test needs the store

# G1e sweep verdicts (all sweep cases, both arms, BARO). No model calls. Run ONLY after the PR is approved.
# Doc: SWEEP_VERDICTS.md. Without the flag, the 7 reserved sweep cases make it refuse.
python -m opspilot.verifier.sweep_verdicts --sweep-dir data/runs/sweep-20261120T015320Z-a09b6f \
    --model-key gpt-oss-20b --model-key qwen3-14b --model-key qwen3-8b --include-reserved-for-measurement
pytest -q tests/test_sweep_verdicts.py
```
Use dev cases only. `re2-tt-001` is a **test** case: don't use it.

Held-out runs (task 3.1, after M2 only; doc [HELD_OUT.md](HELD_OUT.md)). Each runs the M2 freeze check first and
refuses a second held-out folder. Time them first on three non-reserved dev cases with `--cases`:
```bash
python -m opspilot.verifier.sweep_verdicts --held-out --variant full_system --sweep-dir <held-out sweep> --model-key <k>
python -m opspilot.verifier.sweep_verdicts --held-out --arms baro_filter --sweep-dir <held-out sweep> --model-key <k>
python -m opspilot.verifier.held_out_runs baro-onset --held-out       # 3.3   (dev timing: --cases <dev csv>)
python -m opspilot.verifier.held_out_runs path-sanity --held-out      # 3.4
python -m opspilot.verifier.held_out_runs hidden-fault --held-out --sweep-dir <held-out sweep> --model-key <k>   # 4.2
pytest -q tests/test_verifier_held_out.py     # fixture IDs only; no real test case, label, store or model
```
In a worktree, run with `PYTHONPATH=<worktree>/src` and check `python -c "import opspilot; print(opspilot.__file__)"`.

### Tests

CI runs with no store. Before a PR, build the full store (docs/data/DATA_SETUP.md) or point `OPSPILOT_STORE_DIR` at an empty folder.
CI installs `.[dev]` only, so tests that call RCAEval skip there.

Last full run (2026-11-28, #93 `rohit/stage3-runs` after merging dev and the #37 hidden-fault rule, `PYTHONPATH=<worktree>/src`): **1646 passed, 59 skipped, 0 failed, no xfail** (no store); with `OPSPILOT_STORE_DIR` = the main checkout's store (re2-tt-004 only, not reserved): hidden fault, check 5, checks 2/3, router, audit, sweep verdicts, pilot: 342 passed. `check_provisional_values.py` OK; `fixture_hashes --check` 0 stale (`7e8e1bf2…`); no new ruff findings in changed files.

Before that (2026-11-27, later, #92, after check 5 `no_signature = "not_applicable"`, `PYTHONPATH=<worktree>/src`): **1539 passed, 58 skipped, 3 xfailed, 0 failed** (no store); with `OPSPILOT_STORE_DIR` = the main checkout's store (re2-tt-004 only, not reserved): check 5, hidden fault, checks 2/3, router, audit, sweep verdicts, pilot: 308 passed, 6 xfailed. xfails = the 4 task-4.2 tests pending #93. `check_provisional_values.py` OK; `fixture_hashes --check` 0 stale (`7e8e1bf2…`).

Before that (2026-11-27, `rohit/full-system-variant`, #92, after merging `origin/dev` and fixing Sonika's #90 tests, `PYTHONPATH=<worktree>/src`): **1535 passed, 58 skipped, 0 failed**; `check_provisional_values.py` OK; `fixture_hashes --check` 0 stale (`0298a608…`); pilot hash `0e7d95f3…`; no new ruff findings in changed files.

Before that (2026-11-26, `rohit/full-system-variant`, #92, after Sonika's helper change, `PYTHONPATH=<worktree>/src`): **1446 passed, 58 skipped, 0 failed**; `check_provisional_values.py` OK; `fixture_hashes --check` 0 stale (`0298a608…`); pilot hash `0e7d95f3…`.

Before that (2026-11-22, `rohit/baro-onset` after merging `origin/dev` `3fd98ba` (#69); docs-only D5/handoff edits): empty store → 1275 passed, 57 skipped, 0 failed; `check_provisional_values.py` OK; `fixture_hashes --check` 0 stale.

Earlier (2026-11-22, `rohit/baro-onset` after merging `origin/dev` `bb3272a`, revised case-onset rule): empty store → 1272 passed, 57 skipped, 0 failed; `fixture_hashes --check` 0 stale (`bc5ad633…`); `check_provisional_values.py` OK. With the local store, `tests/test_baro_onset.py` and `tests/test_onset_counts.py`: 36 passed (real `re2-tt-004` included).

Earlier (2026-11-20, `rohit/baro-onset` after merging `origin/dev` `cca42be` (#56, #59)): empty store → 1167 passed (with tests/test_onset_counts.py),
56 skipped, 0 failed; `fixture_hashes --check` 0 stale (hash `bc5ad633…` unchanged: `verifier.toml` not edited);
`check_provisional_values.py` OK (71 rows). With the local store and RCAEval 1.12.0, `tests/test_baro_onset.py`
and `tests/test_baro_filter.py`: 81 passed (real `re2-tt-004` tests included).

Earlier full run (2026-11-15, `rohit/tuning-harness` after merging `origin/dev` `756516d`, which has #30):
empty store → 1062 passed, 52 skipped, 0 failed; `configs/verifier.toml` and
`configs/verifier_pilot.toml` parse, 15 sections each, none duplicated, and every check, BARO and
router loader accepts `verifier.toml`; `fixture_hashes --check` 0 stale (hash `bc5ad633…`, store
schema 1.3.0); `check_provisional_values.py` OK (71 rows). Earlier (`rohit/pilot-runner`): the
real `test_re2_tt_004_real_checks_and_baro` (local store, RCAEval 1.12.0) passed.

## Interfaces I own

| Interface | State | Used by |
|---|---|---|
| Verdict record v1.1.0 (`schemas/verdict_record.v1.json`, `opspilot.verifier.record`) | On dev. One record per attempt; `checks[]` lists every check configured for the arm (rule 9); `score` = pass count (V3); `versions.verifier_config_sha256` must match the config (rule 10). [VERDICT_RECORD.md](VERDICT_RECORD.md). **v1.2.0 in an open PR:** `score` = passes over the applicable checks (D9 (c)), a number in 0..1, 0.0 when none applies; 1.1.0 records still validate | Sonika |
| Verdict record **v1.3.0** (`poison: {variant, overlay_sha256}`, rule 11; only on poisoned-overlay records) and `make_record(..., poison=)`, `AuditLog(poison=)` | `rohit/poisoned-verdicts` (open PR). Clean records stay 1.2.0. Harness `_check_score` must accept 1.3.0 (Sonika) | Sonika |
| `configs/verifier.toml` | On dev. Sections `[checks]`, `[check1]`(+3 field tables), `[onset]`, `[check2]`, `[check3]`, `[check4]`, `[check5]`, `[check7]`, `[router]`, `[baro]`, `[baro.valid_services]`, `[service_aliases]`. Dev hash `bc5ad633…` since #35 (the Gate 0 run above used `04cbeb00…`). Every value PROVISIONAL (D5). `[checks].opspilot` is still `check1`–`check3` (checks 4, 5, 7 join after Gate 1) | Sonika (via the hash) |
| `configs/fault_signatures.toml` | On dev. DRAFT library, every entry `source = "hypothesis"`, hash pinned in `[check5]` | — |
| Detector `persistence_unit` (`onset.py`: `with_unit`, `parse_persistence_unit`) and the `persistence_unit` key in `[check2]`, `[check3]`, `[check4]`, `[check5]`, `[check7]`; `[check5] verify_claims` | `rohit/check5-strengthen` (#78; G1a recorded, #81 merged). `verify_claims` unset (off). All units unset (key absent) = `"points"`, so no verdict changes; D5 records them as `unset`, the same rule as #76 and #77 | Sonika (config hash) |
| BARO ranker output (format is Sonika's `ranker_output.v1.json`) | On dev, `opspilot.verifier.baro.to_ranker_output`. `RANKER_VERSION` 0.5.0 on dev (#35: valid services from the store's view); 0.6.1 on `rohit/baro-onset` (#60) adds `variant = "baro_onset"` records (run_id `baro-baro_onset-<case>-<hash12>`, `onset_ts` set when status ok, `no_anomaly` when no symptom onset). The main record's content is unchanged | Sonika |
| Router API `opspilot.router` | On dev. `run_retry_loop(case_id, diagnose, verify)`, one case. [ROUTER.md](ROUTER.md). #92 adds `make_record(..., variant=None)` (optional; the loop passes `None`) | Adhi (feedback), Sonika (records) |
| `configs/verifier_full_system.toml` and the sweep-verdicts modes `--variant full_system` / `--arms baro_filter` | #92 (open). One config hash per output folder; both modes also archive their config at `<verifier dir>/configs/<hash>.toml` | Sonika (harness, one hash per (arm, variant), #90) |
| Held-out mode `opspilot.verifier.held_out` (`open_pass`, `check_not_reserved`, `claim_folder`, `held_out_sweep`), `held_out=None` on `run_check1`–`7`, `run_baro`, `run_hidden_fault`, `StoreContext(held_out=)`; outputs under `<verifier dir>/heldout/`; markers `<verifier dir>/held_out_<producer>.json` | `rohit/verifier-held-out` (PR into `rohit/stage3-runs`; contains #89 and #101). Uses Adhi's `open_held_out` / `assert_cases_allowed` (#101) unchanged. [HELD_OUT.md](HELD_OUT.md) | Sonika (heldout outputs and summaries' `held_out` block), Adhi (same pass) |
| Audit/replay layout `data/verifier/{runs,records,audit,configs,replays}/` | On dev. The harness reads `records/` or one replay folder, never both. [AUDIT_REPLAY.md](AUDIT_REPLAY.md) | Sonika |

## Who's unblocked

- **Adhi, Sonika and Pavani (f1–f5 PR, once pushed), message:** "Draft PR from rohit/drop-f1-f5 removes the f1–f5 entries
  from fault_signatures.toml, as agreed on #37 (Sonika, Pavani; Adhi, please confirm). RE3 code-level diagnoses now
  hit 'no entry', so check 5 is not applicable and the other checks decide. Hashes: library cf65d16d…, main
  ca332ccb…, full system 5b18d9b2…; pilot unchanged at 0e7d95f3…. The pilot can no longer load check 5 (it pins the
  old library hash) but never runs it. D5 amendment added. Sonika: section 9 of the report (lines 108–110) still
  lists the f1–f5 signal as open."
- **Sonika and Adhi (2026-11-26, held-out verifier mode):** message: "My verifier held-out mode is up
  (`rohit/verifier-held-out`, PR into #93; it contains #89 and #101 until they're on dev). It uses Adhi's
  `open_held_out` unchanged: freeze check first, then test IDs, then the reserved list, and the pass goes to every
  check and BARO. No labels are read, and there's one held-out folder per producer (the same rule as #101).
  Outputs are under `data/verifier/heldout/`, and each summary carries a `held_out` block (freeze-record SHA, case
  count, case-list hash). Sonika: 3.4 now judges every valid service per test case, label-free, so please drop the
  true root and pick the 'random wrong services' in your sealed read. Team: the 4.2 run refuses until
  `hidden_fault.CONDITIONS_SIGNED_OFF` is set, and that has to happen before M2 (it's in `src/`). Adhi: my markers
  copy yours in `data/`. If you move yours to a committed file, I'll follow."

- **Sonika and Pavani (task 2.9 re-run, PR [#120](https://github.com/Adhithyan245/OpsPilot/pull/120)), message:** "The 2.9 re-run against the new main config (after #92 and #111) changed the result: the pre-committed rule now picks [check2] persistence_unit = distinct_samples (2 wrong qwen diagnoses that check 5's not_applicable rule lets through are rejected again; gpt-oss unchanged; margin 2). PR [#120](https://github.com/Adhithyan245/OpsPilot/pull/120) sets it in verifier.toml and the full-system copy (main hash 685acb46…, full system 8e2d267c…, pilot unchanged). Anything that pins the main hash (dry run, harness inputs) needs 685acb46… once it merges. It should land before the dry run's verifier steps. Details: docs/verifier/TUNING_2_9_RESULT.md."
- **Pavani and Adhi (#93 re-review, 2026-11-28), message:** "#93 is now based on dev (#92 merged) and follows #37:
  a hidden fault type makes check 5 not applicable, so the arm's verdict is checks 1–3's verdict
  (verdict_without_check5 in the report) and can be accept. With no_signature = "abstain" the old rule still applies
  (tested on a temp config). The strict-xfail markers are gone; HIDDEN_FAULT.md has the new rule and a new
  re2-tt-004 table (all 5 conditions ok; same arm verdicts as before on that case, since check 3 abstains with
  missing evidence there). Full suite 1646 passed, 59 skipped. One thing for the Stage 4 sign-off: ok no longer
  means 'not accepted', so I propose the 4.2 summary reports the accept rate per condition. Please re-review."
- **Sonika and Adhi (#92 re-review, check 5 decision), message:** "#92 now builds #37's option (b): [check5]
  no_signature = "not_applicable", so a fault type with no library entry is an abstain with no missing evidence and
  the router ignores it. D5 row and amendment added; main hash is now 7e8e1bf2…, full system 5aee478a…, pilot
  unchanged. One correction: f1–f5 have library entries (error up), so they're unchanged and still Not sure when K
  error has no baseline or points; it fixes unknown and unlisted types only. Four task-4.2 tests are strict xfail
  until #93 updates them. Please re-review."
- **Sonika (#92 re-review, 2026-11-27), message:** "#92 now targets dev with origin/dev merged in. Your three #90 tests
  pass: _second_config builds its list from the live main config (main list plus one check) and returns it, and
  verdict() takes check_ids= for the config the record is meant for (default: the main config). gate1_helpers'
  docstring no longer says 3 checks. Full suite 1535 passed, 58 skipped. The check 5 no-library-entry question I've
  left as is for the team; it's in the PR description and my handoff."
- **Sonika (2026-11-25):** message: "My post-M2 runs (3.3 BARO-onset ablation, 3.4 path-check sanity, 4.2
  hidden-fault) are designed to be label-free; each writes outputs your main-study driver scores in your one sealed
  read. So they must finish before you open the test labels. I need two things from you: #88/#89 on dev
  (I'll call `read_freeze_record` / `live_config_hashes` / `assert_frozen` against docs/eval/m2_freeze.json and take
  scoring hooks from the driver), and for the driver to accept `baro_onset` ranker rows, a 3.4 per-service table and a
  4.2 per-condition table. Details: docs/verifier/HIDDEN_FAULT.md and the 3.3/3.4 rows of my handoff."
- **Sonika (#90 / main study), message:** "#92 (stacked on #77) gives the dry run two producers besides the main-arm
  retry loop: `sweep_verdicts --variant full_system` (opspilot only, variant full_system, its own config and hash, no
  rankers) and `sweep_verdicts --arms baro_filter` (rankers + baro_filter records under verifier.toml's hash, so
  check_ranker_config_hashes passes). Both archive their config in <verifier dir>/configs, so
  OPSPILOT_VERIFIER_DIR=<verifier dir> resolves every hash. I checked the combined set against your #90 adapters
  (test_the_harness_reads_main_baro_filter_and_full_system_together). As agreed, tests/eval_helpers.py now reads
  configured_checks()['opspilot']: verdict() fills the configured checks beyond the given statuses with
  not-applicable abstains (verdict and score unchanged), and fill=False keeps a short record, used in
  test_eval_verdict_validation.py's rule-9 and old-config tests. Please check each test's intent on #92. Still open:
  main_study --sweep-verdicts takes one folder; the main arm's records, the baro_filter records and the full-system
  records are in three. Could it take the option more than once?"
- **Adhi, message:** "As agreed, #92 changes tests/test_agent.py::test_router_retry_loop_end_to_end to build its check
  results from configured_checks()['opspilot'] (commit db7eea1); nothing else in your file. Could you review it on #92?"
- **Adhi (main-arm driver PR, agent side), message:** "The main-arm driver is up for review (stacked on #92). It
  uses make_diagnose as is (max_cost_usd=None, $0 on Ollama; 0.0 would raise before attempt 2) and writes its own
  cost_log.jsonl, never into the sweep folder. Before a case is marked done, each retry run record is checked:
  agent 0.8.1 and the interface version, the ollama block (digest, seed, temperature, num_predict),
  seed == run_seed('agent', case, 1, attempt) and not attempt 1's, and one cost-log line per request. D10 on
  gpt-oss-20b passed all of these (seeds 1812448646 / 1010100197 / 116575944; 12/12, 18/18, 29/29 lines). For the dry
  run I need a fresh attempt-1 sweep on 0.8.1 from your sweep command, with the reserved cases removed from the case
  list. Could you run it, or tell me the command to use?"
- **Sonika (main-arm driver PR), message:** "The main-arm driver writes <out>/records (opspilot + baro_filter, one
  hash), <out>/rankers/ranker_output, <out>/runs (attempts 2+, as R5 needs) and <out>/cost_log.jsonl. main_study can't
  read it yet: with agent runs only from <sweep>/<model>/, a sent_back attempt-1 record has no successor and R3
  fails. Could main_study take the retry-runs folder and its cost log as inputs?
  test_harness_chain_rule_accepts_the_output_with_retry_runs and the D10 output (9 rows) show the chains validate
  once those runs are loaded. Second ask: your OK under R5 for the re-run path. Only an infrastructure-interrupted
  case is run again, from scratch with the same seeds, and its partial outputs move to abandoned/ and are never
  read."

- **Sonika and Pavani (review):** message: "PR `rohit/sweep-verdicts-rank-all` fixes the sweep-verdicts runner
  (#64): it now runs BARO on every case in the sweep list, not only on cases some model submitted for. The first real
  run wrote ranker output for 50 of 60 cases, so --ranker-dir would be refused. After it merges I keep that output
  as …-incomplete-50rankers, rerun into a fresh folder, and hand you the report inputs."
- **Sonika:** can read real `baro_filter` verdict records and ranker output, and run her harness
  reader on the joinable fixtures. Every check's `CheckResult` code is on dev.
  Since #35, BARO's `ranked` list and her harness's `valid_services_by_case()` read the same view
  (equal on `re2-tt-004`, 68 services).
- **Adhi:** the router's `diagnose` callable wraps his `run_agent(feedback=...)`. No change to his
  code is needed.
- **Pavani:** nothing waits on her from the verifier side right now.

Messages to send now:

- **To Sonika (`rohit/replay-no-diagnosis`):** "Small 2.4 fix: `scripts/replay.py` exited 2 on a complete audit
  log whose attempt 1 produced no diagnosis (loop_end `no_diagnosis`), because nothing created `replays/` before
  the report was written. It now creates the (empty) replay folder and writes the report: exit 0. Four new tests;
  the real #58 log (gpt-oss, `invalid_submission`) replays with exit 0. No change to records, exit codes or the
  report format."
- **To Sonika (NB3, #58; #58 merged 2026-11-22):** "NB3 from #41 is up: negative findings get their own feedback line,
  'checked, no supporting evidence found:', and 'could not run; missing evidence:' keeps only real
  gaps. Split on the same '(negative finding)' marker your coding reads (tested equal to
  failure_modes.NEGATIVE_MARK). Verdicts and routing unchanged on re2-tt-004 (empty and local store)."
- **To Adhi (FYI, #58; #58 merged 2026-11-22):** "The retry feedback text gains one line type: '- checkN checked, no
  supporting evidence found: ...' for negative findings. No change needed in run_agent."
- **To Pavani or Sonika (PR #60, posted there 2026-11-22):** a quick re-approval after the docs-only push
  (D5 marked confirmed with Sonika's reason; handoff A/B/C line removed). The push dismissed Pavani's approval.
- **To Sonika (D9 (c), #57):** "D9 (c) is up: verdict record 1.2.0, score = passes over the
  applicable checks (not applicable = abstain with no missing evidence; 0.0 if none applies). Your
  adapter needs a matching change so the two PRs merge together: adapters.py 357–362 (R1) and the
  `score: int` type, plus metrics.md §8 and §9 R1. Your ordering already uses float(score). The PR
  lists exactly what. Verdicts and router actions don't change; config hash is still bc5ad633."
- **To Adhi (D9 (c), #57):** "Review request: score change for D9 (c). No change to the agent or to
  retry feedback; verdicts and router actions identical (exhaustive test)."
- **To Adhi (roster rerun, not posted yet):** "Roster rerun on dev (1a3279b + 2fcd970), re2-tt-004,
  one run per model: all three submitted, num_ctx sent matches the roster, pinned digests served, 100%
  GPU, no truncation. Bug in `_check_context`: on Ollama 0.40.11 `prompt_eval_count` already includes
  the cached tokens (equals llama-server's `task.n_tokens` on all 38 requests), so adding
  `prompt_eval_cached_count` doubles the count and the full check fires at about half of num_ctx;
  qwen3-8b was 249 tokens from a false api_error at about 16.8K of 32K. Neither guard path nor the
  digest-mismatch refusal has fired on real data yet. Details in docs/verifier/HANDOFF_verifier.md."

- **To Sonika (PR #26, posted on the PR 2026-11-15):** the `--g1a-result` flag is gone. Pilot
  cases unlock only through `configs/eval.toml` `[pilot] g1a_result` and `g1a_result_sha256`,
  both unset until Gate 1. Fails closed on unset keys, a missing or sealed file, or a hash
  mismatch, so README.md or any other file is refused. Her two non-blocking points are also done.

- **To Adhi and Sonika (PR #36, after your approvals):** "Pushed to #36: Adhi's fix (402786c is
  on dev, not part of #27), origin/dev merged in (the handoff conflict was docs only), the handoff
  brought up to date (#25, #28, #29, #34, #35 merged; #26, #30 open), and D5's check 4 sentence
  updated now that #29 has replaced the stand-in. Docs only, no code or config. Not merged; a
  quick re-look would be welcome."
- **To Sonika (PR #41, after your review):** "Pushed to #41: B1 fixed (the `root-cause ` prefix
  only on a fail with nothing missing; check 2's abstain keeps quiet signals in `reason` only, check 7's
  unsure abstain writes them as `quiet families ...`, i.e. `negative_other`), check 7 writes one item
  for all quiet families (NB2), dev merged in, and tests/test_negative_findings_classify.py runs every
  outcome through `classify_missing` (NB1). NB3 (the feedback label) isn't changed: it would change
  retry feedback, and check 3 already sends a negative finding there on dev. Verdicts, router
  actions and feedback are unchanged on re2-tt-004. Could you re-review?"
- **To Sonika (PR #39):** the codebook asks Rohit to confirm the mode → check mapping (section 1).
  Not done yet.
- **To the team (Gate 0):** "Gate 0 on re2-tt-004 has a submitted diagnosis: local Ollama
  gpt-oss:20b with num_ctx 65536, run agent-ollama-local-20261113T050848Z-37bd5e, $0, 242 s. The
  BARO filter rejects it (BARO's top-1 is ts-order-service; ts-travel-service is 11th). Check 1
  fails it (it cites re2-tt-004/M/2006472, never returned by a tool), checks 2 and 3 abstain, and
  the router rejects it (score 0, sent back); replay matches. Five earlier local runs (qwen3:4b, qwen3:14b, three gpt-oss:20b
  settings) ended invalid_submission, api_error or max_tokens. Details in
  docs/verifier/HANDOFF_verifier.md."

- **To Sonika and Adhi (PR #30, after the dev merge):** "#33 is in, so I merged dev into #30
  (only the handoff conflicted, docs). Since your approvals: the runner reads the pilot list with
  load_pilot_case_ids(); check 4 in the pilot uses onset.py (the stand-in it imported is gone
  since #29); verifier_pilot.toml is re-copied from dev's verifier.toml (#35 changed [baro]);
  PILOT.md has a note on leftover folders after a partial run; your review date is fixed. Could
  you take a quick look before it merges?"

## Open issues

- **Held-out check runners: built** on `rohit/verifier-held-out` (checks, BARO, sweep_verdicts, 3.3/3.4/4.2).
  Still open: (a) the main-arm driver's held-out mode, on top of #100 and #101; (b) the 4.2 conditions'
  sign-off (`CONDITIONS_SIGNED_OFF`, before M2); (c) whether the held-out markers move from `data/` to committed
  files (follows Adhi's #101 decision); (d) the worktree/editable-install hazard (the imported `src/` may not be
  the hashed one), which Rohit is raising with Adhi and Sonika, so no separate check was added; (e) replay's
  re-run mode has no held-out pass.
- **DECIDED on #37, 2026-11-27: option (b), built on #92** (`[check5] no_signature = "not_applicable"`, D5 row). What
  follows is the original analysis; its "RE3 code-level faults (f1–f5)" is wrong: f1–f5 have library entries, so
  they are unchanged and still Not sure when K `error` has no baseline/points (CHECK5.md). **Still open:** whether the
  team wants anything for f1–f5 (e.g. a different signature), and task 4.2's expectations, updated on #93 (2026-11-28; markers removed).
  Original: **check 5 when the fault type has no library entry (raised by Adhi and Sonika on #92,
  2026-11-26; Sonika raises it on #37).** `check5.py:240–243` abstains with missing evidence
  (`fault signature for <type>`), and the router turns any abstain with missing evidence into `on_abstain_missing` =
  Not sure (`router.py:146`). With check 5 in the main arm (D15 (5)), the main arm can never accept a diagnosis whose
  fault type has no entry: the RE3 code-level faults (f1–f5) and `unknown`. With checks 1–3 alone it could. Options:
  (a) keep it and say so in the report (check 5 can't judge RE3 code-level faults, so OpsPilot never accepts them);
  (b) treat a missing entry as **not applicable** (abstain with no missing evidence, as check 4 does on Sock Shop),
  which is a design change and gets a D5 row (`[check5] no_signature`, today only `"abstain"` is implemented).
  To weigh: the hidden-fault test (task 4.2) removes fault types from the library and today expects exactly this
  Not sure (CHECK5.md); under (b) that test would measure something else. **Not decided; nothing changed on #92.**
- **Held-out check runners:** every `run_checkN` asserts a dev case (`assert_dev_cases`). 3.1 and the 4.2
  run need a held-out path gated on the M2 freeze check. Not built; needed before 2026-12-03.
- **M2 record location: agreed.** `docs/eval/m2_freeze.json` (agreed 2026-11-26, Sonika, #89): written once at M2 by `scripts/m2_freeze_record.py` and committed; checked with `opspilot.eval.sealed` (`read_freeze_record()`, `live_config_hashes()`, `assert_frozen()`). It holds five config hashes (agent, judge, verifier main,
  full system, pilot), the `src/` tree hash and versions. The 3.3/3.4/4.2 scripts check it first; #89 must be on
  dev before they can call it.
- **4.2 conditions** (7, f1–f5 as one group because their signatures are identical, so one condition covers
  every f-claim instead of five that test the same thing; `loss` stays separate): needs team sign-off.
- **Test helpers that hard-coded three opspilot checks (fixed on #92, 2026-11-26).** With agreement from both owners,
  Adhi's `tests/test_agent.py` (`db7eea1`) and Sonika's `tests/eval_helpers.py` and `tests/test_eval_verdict_validation.py`
  now read `configured_checks()["opspilot"]`. `eval_helpers.verdict()` fills the configured checks beyond the given
  statuses with not-applicable abstains (verdict and score unchanged); `fill=False` keeps a deliberately short record.
  Both owners review their files on #92. My own tests and fixtures are updated (check 5
  as a not-applicable abstain; fixture hashes regenerated).
- **#100: Adhi requested changes (2026-11-26, on `bdea33a`). Blocker, C and B fixed in driver 1.2.0 (see Last updated); still open: a short real run on a fresh 0.8.1 sweep, and D, E, F (H is done in #106).** His points as written: Blocking: with a pinned digest,
  Ollama down at the start of a retry raises `RuntimeError: Could not read the digest … (ConnectError: …)`, which
  doesn't *start with* `ConnectError`, so the case is marked `error` and `--resume` refuses. Fix: match the names
  anywhere in the message (or walk the chain), and test it through a real `OllamaSession` with a pinned digest.
  Before Dec 1: (C) a missing attempt-1 file is marked `no_stored_run` and skipped for good, so refuse or count it
  up front; a short real run on a fresh 0.8.1 sweep. Non-blocking: (B) write down that a mid-reply crash or a hang
  stays an `api_error` outcome; (D) no documented way past an `error` case; (E) a cut-off last cost-log line after
  a hard kill makes `CostLog.entries()` raise; (F) for Sonika: count cost per accepted diagnosis only over run IDs
  in `records/`; (H) pass `held_out=` through after #101 (Adhi offers to do it).
- **Main-arm driver (2026-11-26, `rohit/main-arm-driver`): three things need someone else.**
  (1) Sonika: `main_study` reads agent runs only from `<sweep>/<model>/`. A `sent_back` attempt-1 record then has
  no successor, and R3 fails. The harness needs an input for `<out>/runs` (attempts 2+) and `<out>/cost_log.jsonl`.
  (2) Sonika: OK under R5 for the abandon-and-rerun path (D16 (5)). The abandoned outputs sit outside every
  folder the harness reads.
  (3) The dry run needs a fresh attempt-1 sweep on the frozen agent (0.8.1; a09b6f is 0.7.1, so the driver
  refuses it without `--allow-agent-mismatch`, which is for D10 only), on `splits/dryrun_cases.csv` (committed).
- **Harness reads one `--sweep-verdicts` folder (#92 / #88).** Main-arm, baro_filter and full-system records are in
  three folders. Sonika's call.

- **Replay of a no-diagnosis log (2026-11-22, PR #70 `rohit/replay-no-diagnosis`, open).** With the default `out_dir`,
  `scripts/replay.py` exited 2 (`FileNotFoundError` on `replays/<id>.report.json`) on a complete log with no verdict
  record, because `write_records([])` creates nothing. Fixed by creating `out_dir` before writing; tests in
  `tests/test_audit_replay.py` (no-diagnosis section). Not merged yet: until it is, such logs need `--out` under an
  existing folder. Found in the PR #58 real-Ollama test: fresh gpt-oss attempt 1 on `re2-ss-090` ended
  `invalid_submission` (claims missing `signal`), so the rerun used the a09b6f sweep run as attempt 1.
- **`baro_onset` case-onset rule (task 3.3 prep, PR #60).** D9 (d) names `onset.py` but not how per-signal
  onsets become one case onset. **Rule since 2026-11-22:** the earliest clean onset among `[check3]
  symptom_signals` of the symptom service; a cut-off or missing signal is skipped; `no_anomaly` only when every
  signal has data and none shows an onset; any other case without a clean onset is `error`; never `alert_ts`.
  The first rule (any cut-off → error) was revised before 3.3 ran, on Pavani's 80-case count (non-reserved,
  non-pilot dev cases: 12 of 13 cut-off cases had another clean signal). Adhi agreed, Pavani no objection,
  **confirmed by Sonika on #60 (2026-11-22)**. Recorded in D5, marked confirmed.
  **Onset-step counts.** `python scripts/onset_counts.py` reads `load_reserved_case_ids()` and
  `load_pilot_case_ids()` first, drops reserved **and G1a pilot** cases before loading any data (pilot cases
  stay locked until G1a is recorded: Sonika's condition), then re-checks the list with `tuning.guard_cases`.
  Local store, 22 cases left (61 dev cases there): first rule 15 ok, 4 cut off, 3 no data; **new rule 19 ok
  (4 of them skipped a cut-off signal), 0 cut off, 0 no onset, 3 no data**. Pavani's full store (80 cases,
  first rule): 58 ok, 13 cut off, 2 no onset, 7 no data. A first version of the 2026-11-20 #60 comment
  included pilot cases; it was edited to exclude them, and the edit history is kept on purpose.
  **RE3 TT:** `ts-ui-dashboard` has no latency, error or span signals there (Pavani), so the variant returns
  `error` and check 3 abstains: a documented limitation, no proxy signal (agreed on #60).
  **re2-tt-004, both arms (label-free):** top-1 is ts-order-service in both; top-3 / top-5 / top-10 overlap
  2 / 3 / 4; Kendall tau over the 68 services 0.474. Not a result: one case, no labels used.
- **3.3 wording.** The plan says "BARO-onset ablation for check 2" and the verdict-record schema
  mentions `variant = "baro_onset"` for check 2. D9 (d) settles the onset source; whether 3.3 also
  needs a verdict-record side (check 2 or `baro_filter` built from the variant) is open. The PR
  builds the ranker side only, and `baro_filter_record` refuses a variant ranking.
- **G1e sweep verdicts: ranker coverage.** #64's runner ranked only cases with a submitted diagnosis (as the pilot
  does), so the first real run has ranker output for 50 of 60 cases. Fixed on `rohit/sweep-verdicts-rank-all`
  (open). Choices A and B of #64 are settled by D12 (reserved groups count in G1e; the single-pass config
  `verifier_pilot.toml`, hash `0e7d95f3…`), and Sonika agreed C (the one-tree layout) on #49 (her #60 comment, 2026-11-22). The `--include-reserved-for-measurement` flag is a deliberate exception
  to the verifier's V4 guard, for measurement only, under D12.

- **D9 (c) harness side is in (#61, merged 2026-11-21).** Sonika's adapter now reads verdict record
  1.2.0 (score = passes over the applicable checks). On `rohit/score-applicable-checks` (#57) the strict
  xfail on `tests/test_audit_replay.py::test_s6_...` is removed and the joinable `re2-tt-004` verdict-record
  fixtures are bumped to 1.2.0 (verifier 0.2.0). #57 waits for re-approval; it must be on dev before
  check 4 joins `[checks].opspilot`.
- **Ollama context guard (Adhi's).** The double count is fixed (agent 0.4.3), and the guard is now a
  pre-send check (#47, #53, agent 0.7.1). Still open from `a09b6f`: the reply reserve doesn't cover
  `max_tokens` on qwen3-14b (one context-shifted reply), and 1–7 guard stops may have fired early. Both
  are for the team's setup-failure decision. See
  [Stage 1 sweep log](#stage-1-sweep-log-2026-11-16-to-2026-11-20).

- **Vacuous-path finding (task 3.4).** On `re2-tt-004`, checks 4 and 7 both **pass the hand-made
  wrong-service diagnosis**: latency rises on many services during the fault. Recorded, not tuned
  on this case. The threshold for "path check vacuous" is `[NEEDS]` (D5 condition 1).
- **Check 3 cut-off on `re2-tt-004`.** Check 3 abstains on the correct fixture because the symptom's
  onset is cut off at the window start. The cut-off rule and `onset_search_start = "alert_ts - 15 s"`
  were both set after seeing this case, so it can't judge them. No more `[onset]` changes from this
  case (Rohit, 2026-11-11). Distinct-value persistence is open for task 2.9.
- **Check 4.** Since #29 it uses the shared `onset.py` (with its cut-off rule); the stand-in is
  deleted. Still open: is a path claim required (Adhi and Rohit to settle;
  today a missing full path abstains); Pavani's no-sidecar point (a hop with no
  `istio-error-total` series should abstain, not count as zero); `hop_signals` are Train Ticket
  names.
- **Check 5.** f1–f5 share one `error` signature; RCAEval §3.2 points to logs for those (task 2.9).
  K series with no data before the fault: zero or missing? Open behaviour choice in D5; check 5
  abstains today. Check 5 reads K, which is also BARO's input (G1a).
- **Negative findings across checks (#41).** Only a fail with every signal/family quiet and nothing
  missing is root-cause side (`classify_missing` -> `negative`): check 2 and check 3 share one text,
  so the record union holds it once; check 7 writes one item for all quiet families. Check 7's text
  differs from check 2's, so the same quiet metric signal can count once from each (if check 7 is
  ever in `[checks].opspilot`); Sonika treats the column as present/absent. **Retry-feedback label
  (Sonika's #41 NB3): fixed in [#58](https://github.com/Adhithyan245/OpsPilot/pull/58) (merged 2026-11-22, `24b8bdc`).** An abstain's items
  with `(negative finding)` now go on their own line, "checked, no supporting evidence found:",
  and "could not run; missing evidence:" lists only real gaps. On re2-tt-004 `wrong_service` (local
  store) check 3's quiet root cause moves to the new line; verdicts and router actions are unchanged.
  It changes the text the agent reads on a retry, so Adhi should know (no code change on his side).
- **Check 7.** Claimed signals count toward the metrics family (`root_cause_claimed_signals = true`,
  a D5 behaviour choice). Uses M only, no K.
- **Check 1.** Q1 (comparing cited values) needs a diagnosis schema v2. The pilot must pass the
  agent run record to check 1 so the unseen-ID rule applies (Sonika's PR #13 point 1).
- **Router.** V5 rules provisional; open: `accept_requires_pass`, neutral not-applicable abstains,
  no record for attempts without a diagnosis. ROUTER.md.
- **Replay** doesn't rebuild `baro_filter` records yet (AUDIT_REPLAY.md open point 1).
- **BARO filter.** Q7 answers provisional. Unscored services stay in `ranked` with `score: null`
  (Sonika's schema); a separate `unscored` list is her call. How the harness counts non-submitted
  runs (no `baro_filter` record) is hers too.
- **Multi-source BARO.** D-1 (RE3 has no series files), D-2, D-3, D-4, D-7 open in
  mmbaro_inputs.md §6. For Pavani: record the alias table in the store fingerprint so D-6b can
  check the store, not just config files.
- **`rfc3339-validator`** waits on Adhi's test fix; date-time format checking is off until then.
- **Raw folder name in old PR #6 commits:** gone from the branch, but GitHub keeps force-pushed
  commits reachable by SHA. Removing them for good needs GitHub Support.
- **Decision-ID clash.** The reserved-groups proposal is "D4" in docs/eval/sync_agenda.md, but
  docs/DECISIONS.md's D4 is "No branch rules on dev". The reserved-groups agreement (Adhi and Rohit
  on PR #22, Pavani on #33) isn't in docs/DECISIONS.md yet. Worth raising with Sonika.

The questions Q1–Q11 and findings I1–I12 are in
[verifier_interfaces.md §6](verifier_interfaces.md#6-missing-unclear-or-inconsistent).

## Decisions (verifier workstream)

| ID | Date | Decision | By |
|---|---|---|---|
| V1 (amended) | 2026-11-08 | PROJECT_PLAN.md and TEAM_PLAN.md are the source of truth wherever they define something. Where they are silent (checks 1, 2, 3, 5, 7), the proposal's wording is a DRAFT for the team to confirm: [check_definitions_draft.md](check_definitions_draft.md) | Rohit |
| V2 | 2026-11-08 | Verifier docs live in `docs/verifier/` | Rohit |
| V3 | 2026-11-09 | `score` = number of passing checks. Harness order: verdict, then score, then `root_cause.confidence` | Sonika, agreed by Rohit |
| V4 | 2026-11-09 | No BARO pilot before the reserved-groups sign-off. Never run, inspect or tune on reserved groups. Every multi-case script calls `load_reserved_case_ids()` first and raises on a reserved case | Rohit |
| V5 | 2026-11-10 | Provisional router rules: any fail → reject; abstain with missing evidence → not_sure; not-applicable abstain neutral; else accept, needing ≥ 1 pass; `max_retries = 2`; only reject is sent back | Rohit (provisional; now under D5) |
| D-6 / D-6b | 2026-11-10 | Multi-source BARO trace columns map through `trace_op_series.service`; the alias is pinned into our config hash | Rohit, Pavani confirmed |
| V6 | 2026-11-11 | Provisional shared onset detector and checks 2 and 3. [CHECKS_2_3.md](CHECKS_2_3.md) | Rohit (provisional; now under D5) |
| V7 | 2026-11-11 | Provisional check 5 and fault signature library. [CHECK5.md](CHECK5.md) | Rohit (provisional; now under D5) |
| V8 (D9 (c)) | 2026-11-20 | `score` = passes over the applicable checks (team decision D9 (c), 2026-11-17). Not applicable = abstain with empty `missing_evidence` (router rule 3's line); an abstain naming missing evidence applies and counts as not passed; 0.0 when no check applies (D5 behaviour rule). Rule 4a reworded to "no check applies" (same verdicts). Verdict record 1.2.0, verifier 0.2.0 | Team (D9 (c)); details Rohit |

Team-wide: **D5** (docs/DECISIONS.md, 2026-11-11) makes every provisional value above usable on
dev until M2, never sets a `[NEEDS]` value, and requires any PR that changes a provisional value
to update its table in the same PR.

## Next step

00000. **4.1 poisoned verifier producer (`rohit/poisoned-verdicts`, PR into dev; Sonika, Pavani):** merge after #131 and
   before M2. Sonika: `_check_score` must accept 1.3.0, and #122 must skip R3 for poisoned folders. Then one dev variant
   end to end on Adhi's poisoned dev sweep (check the folder against the reserved list first).

- **Dry run 2026-12-01:** follow [DRY_RUN_2026-12-01.md](DRY_RUN_2026-12-01.md) (PR #116). #92, #100, #103, #104,
  #107, #111, #117, #120 and #121 are on dev, and #132 recorded Sonika's R5 OK in `main_arm.py` (F8). Before the day:
  the real-Ollama D10 check of Adhi's #114 (F7).

0. **#119 (`rohit/issue-119-resume`, PR #121 into dev, draft):** Sonika approved the code (re-approval needed after
   the review-fix push). **Before merge** (Sonika): the D10 real-Ollama check in a scratch output folder (a case sent
   back twice, Ctrl-C at attempt 3, `--resume`; confirm the saved attempt-2 run is kept and no model call is made for
   it), result posted on #121; and Adhi's review. Merge before the 2026-12-01 dry run.

000. **`rohit/drop-f1-f5` (draft PR into `dev`, reviewers Sonika, Adhi, Pavani):** mark ready once Adhi's #37 vote is
   recorded. #93 was already merged, so this PR also drops the f1–f5 hidden-fault condition.


0000. **Main-arm held-out mode ([#106](https://github.com/Adhithyan245/OpsPilot/pull/106), `rohit/main-arm-held-out`, on #100 + #104):** review by Adhi (agent side:
   `make_diagnose(..., held_out=)`) and Sonika (freeze and run-once); land before M2 (2026-12-02), after #89, #101,
   #104 and #100. Adhi's blocking point on #100 (Ollama down under a pinned digest) is still open there.

000. **Main-arm driver PR (`rohit/main-arm-driver`, stacked on #92):** reviews from Adhi (agent side) and Sonika.
   Before the 2026-12-01 dry run: a fresh attempt-1 sweep on agent 0.8.1 (Adhi), a dev case list with the reserved
   cases removed, and Sonika's retry-runs input in `main_study`. Then run the driver on gpt-oss-20b.
000. **Held-out mode (`rohit/verifier-held-out`, PR into `rohit/stage3-runs`):** get it reviewed and land it before
   M2, after #89, #101, #92 and #93. Then (1) the main-arm driver's held-out mode on #100 (stacked on #100 + #101);
   (2) time each held-out run on three non-reserved dev cases (`--cases`) and record the runtimes; (3) team
   sign-off of the 4.2 conditions, then set `CONDITIONS_SIGNED_OFF = True` before M2.
000. **Held-out mode (#104, `rohit/verifier-held-out`, PR into `rohit/stage3-runs`):** Pavani approved at
   `825097e`; Adhi's change request was addressed on 2026-11-27 (committed markers, lock), so it needs his
   re-review. When #89 and #101 are on dev, rebase #104 onto dev (then `--force-with-lease`). Tell the #106
   session that `held_out.claim` / `held_out_lock` are now the shared helper. Adhi's merge-with-dev run found 3
   failures in #90's `test_eval_adapters.py`, which assumes the main arm is checks 1–3 while #92 makes it 1, 2,
   3, 5. That belongs between #90's tests and #92 and has to be settled before the stack reaches dev. Land #104
   before M2, after #89, #101, #92 and #93. Then (1) the main-arm driver's held-out mode on #100 (stacked on #100 + #101);
   (2) time each held-out run on three non-reserved dev cases (`--cases`) and record the runtimes; (3) team
   sign-off of the 4.2 conditions, then set `CONDITIONS_SIGNED_OFF = True` before M2.
000. **Main-arm driver PR (`rohit/main-arm-driver`, stacked on #92):** reviews from Adhi (agent side) and Sonika.
   Before the 2026-12-01 dry run: a fresh attempt-1 sweep on agent 0.8.1 (Adhi), a dev case list with the reserved
   cases removed, and Sonika's retry-runs input in `main_study`. Then run the driver on gpt-oss-20b.

00. **#92 (`rohit/full-system-variant`):** targets `dev`; check 5 `no_signature = "not_applicable"` built (#37);
   **merged into dev** (2026-11-28). #93 then updated task 4.2's expectations for it (below). The main-arm driver is in its own session/branch from #92. Dry run 2026-12-01 (D15).
00. **#92 (`rohit/full-system-variant`):** ready for review (Sonika, Adhi); full suite green. It merges after #78
   and #77. The main-arm driver is in its own session/branch from #92. Dry run 2026-12-01 (D15).
- **Post-M2 runs (agreed with Rohit 2026-11-25), in order:** (1) the 4.2 full-arm routing PR (stacked on #92;
  lands before M2). (2) After #88/#89 are on dev (M2 record agreed: `docs/eval/m2_freeze.json`): the three run scripts
  (shared preflight: reserved loader, then `read_freeze_record` + `assert_frozen`, then `load_split(test, final_test=True)`, never a
  label loader, output folder must not exist, write once at the end). (3) Time each on three non-reserved dev
  cases and report. Runtimes are not measured yet.

0a. **Task 2.9 tuning:** #107 (first run, no candidate) is merged. **Re-run, PR [#120](https://github.com/Adhithyan245/OpsPilot/pull/120)** (`rohit/tuning-2-9-rerun`, into dev;
   Sonika and Pavani requested): after #92 and #111 changed check 5 (`no_signature = "not_applicable"`, f1–f5 dropped),
   the re-run on config `ca332ccb…` (report `20261128T225931Z`, SHA-256 `53018857…`, copied into the main checkout's
   `data/verifier/tuning/`) picks check 2 on `distinct_samples`. The cause: 2 wrong qwen diagnoses now get through via
   check 5's not_applicable abstain, and check 2 on distinct_samples rejects them again. gpt-oss is unchanged, and the
   margin is 2 diagnoses. Known risk: a held step change (re2-tt-077). Main config `685acb46…`. Every other tuned key
   stays unset. Must land before M2, and before the dry run's verifier steps if possible.
   #107 post-merge review, fixed in #120: all 93 pooled rows of both runs are committed in
   [TUNING_2_9_TABLES.md](TUNING_2_9_TABLES.md) (Sonika), and the guard is stated as "75/75 on checks 1–3" (Adhi).
   #120 reviews (2026-11-29; Adhi and Sonika requested changes, Pavani commented), addressed on #120: `encoding="utf-8"`
   on the two `write_text` calls in `tests/test_tuning_recheck.py` (3 Windows failures); per-model rows of all 93 settings
   for both runs added to TUNING_2_9_TABLES.md; a "Before-run record" section in TUNING_2_9_RESULT.md (rule from
   `1c2a828`, config `ca332ccb…` from dev `87802f6` before the run, no separate before-run commit, plan section 5's
   hash refusal not enforced in code and superseded); plan section 5's result line updated; the D5 row cites
   `1c2a828`; a **D5 amendment entry, in force only once the team signs off on #120**; the TODO test back to exact
   equality; the `samples_or_duration` tie (rows 57–60) noted for the report. **Open:** team sign-off on the D5
   amendment, approvals on #120. After merge, Sonika's dry-run and harness pins need main hash `685acb46…`.
   Remove PROVISIONAL from these rows only at M2.
0. **Check 5 strengthening ([#78](https://github.com/Adhithyan245/OpsPilot/pull/78), `rohit/check5-strengthen`):** built; PR open (G1a is recorded, #81 merged; since 2026-11-25
   no config hash moves; see #78). Merged up through #77 into #92 (`96dfb02`). `verifier_pilot.toml` stays frozen at `0e7d95f3…`. Check 5 joins the main arm in
   #92 (D15 (5)). Needs one reviewer's approval. At task 2.9: choose `persistence_unit` for
   checks 2, 3, 4, 5, 7 together (all unset now, i.e. absent from the config, meaning "points"), and decide whether `baro_onset`
   follows. Team still to confirm the two D5 open choices as proposed (zero baselines → abstain; f1–f5 kept).
   Run the measurements: `python scripts/check5_measure.py --runs data/runs` (dev only; reserved and pilot
   cases excluded by its guards). Sonika's change request (2026-11-25) is answered point by point on #78: no
   config hash moves (verifier.toml stays `bc5ad633…`, the pilot `0e7d95f3…`), the PR body is current. Waiting
   on her re-review; then Rohit decides whether the G1a hold still applies.
0. **Check 7 strengthening (task 2.2, `rohit/check7-strengthen`, 2026-11-24): built; the PR into dev stays OPEN
   until G1a is recorded.** Design, measurements and decisions are in [CHECK7_STRENGTHEN.md](CHECK7_STRENGTHEN.md)
   (§8 has what was built).
   - **What changed:** the #41 follow-up (b), wording only, and a specificity condition. A would-be pass must be
     specific to the root cause by onset rank and/or metrics magnitude rank, each as a fraction of the case's valid
     services.
   - **New keys:** the four new `[check7]` keys are **unset** (absent; D5 value `unset`), the same convention as
     #77 and #78. **Unset = specificity off = current check 7 behaviour**; it stays off (unset) this term per D15; checks 4 and 7 run untuned with guards off in the secondary variant through M2.
   - **Based on #78** (`rohit/check5-strengthen` merged in, up to `336cdb3`; the PR targets it, so it merges after
     #78). It reuses `[check7] persistence_unit` (unset = "points") in check 7, its peer profiles and the script,
     with no persistence key of its own. No config hash moves: `verifier.toml` stays `bc5ad633…` (= dev) and `verifier_pilot.toml` is #78's,
     frozen at `0e7d95f3…`. Check 7 is not in `[checks]`.
   - **How to run:** `python scripts/check7_separation.py [--json out.json]` (reserved and pilot guards built in,
     counts only).
   - **Sonika:** flagged on the PR. The not-specific item counts as a gap, and `m6_candidate` would read that
     outcome as single-source, so her classifier needs a look before 2.9.
   - **Open team question (Q6):** whether istio latency and span latency count as one source.
   - **Nobody is blocked on this.**
0. **PR #70 (`rohit/replay-no-diagnosis`):** get Sonika's review and merge. **#58:** merged 2026-11-22 (`24b8bdc`).
0. **Task 3.3 prep PR #60 (`rohit/baro-onset`):** rule confirmed by Sonika (2026-11-22); Pavani approved
   4524f87. Needs one re-approval (Pavani or Sonika) after the docs push, then a reviewer merges. The 3.3 run itself comes after 3.1 (multi-case, so it
   must call `load_reserved_case_ids()` first).
- **First, G1e sweep verdicts:** get `rohit/sweep-verdicts-rank-all` approved and merged. Then rename
   `data/verifier/sweep_verdicts/sweep-20261120T015320Z-a09b6f-0e7d95f3458f` to `…-incomplete-50rankers` (keep it),
   run the command under "How to run it" into a fresh folder, run the Gate 1 report, and hand Sonika
   `<out>/verdicts` (`--sweep-verdicts`) and `<out>/rankers/ranker_output` (`--ranker-dir`).
   The report command must set `OPSPILOT_VERIFIER_DIR=<out>` so it finds the archived config in
   `<out>/configs/` (#63 review; command in SWEEP_VERDICTS.md, "Feeding the Gate 1 report").
0. **D9 (c), [#57](https://github.com/Adhithyan245/OpsPilot/pull/57):** merged (`65197d9`), with Sonika's harness change #61. It had to be on dev
   **before check 4 joins `[checks].opspilot`** (D9 (c)); it is.
1. **#41 NB3 (feedback label):** done. [#58](https://github.com/Adhithyan245/OpsPilot/pull/58) merged 2026-11-22
   (`24b8bdc`) after the real-Ollama retry test (D10): gpt-oss on `re2-ss-090`, attempt 1 from the a09b6f sweep,
   attempt 2 received the "checked, no supporting evidence found:" line, replay exit 0 (result posted on #58).
2. **D5 table:** #30 is merged, so switch D5's pilot row `pr` from `30` to `dev` in a reviewed
   docs PR (docs/ changes need team agreement).
3. **Pilot run (task 1.7):** once the sweep exists (D3: on Pavani's machine) and the team picks
   the pilot model (`[TBD: team]`), run `python -m opspilot.verifier.pilot` on the 32 cases of
   `splits/pilot_cases.json`. Hand Sonika `<out>/<model_key>/verdicts/` for the Gate 1 report.
   At Gate 1, whoever commits the G1a decision record sets `[pilot] g1a_result` and
   `g1a_result_sha256` in `configs/eval.toml` (Sonika's file) in a reviewed PR; until then the
   tuning harness (#26, merged) refuses every pilot case.
4. **#39:** confirm Sonika's mode → check mapping for G1c.
4a. **Check 4 strengthening** (`rohit/check4-strengthen`, PR #77 open; G1a recorded, #81 merged):
   after G1a and after #78, update, regenerate fixture hashes (`python -m opspilot.verifier.fixture_hashes`; the
   `baro_main_v0.5.0.synthetic.json` golden carries the hash too) and get review. `max_anomalous_share`,
   `neighbour_margin_s` and `onset_order_margin_s` are not tuned: per D15 they stays off (unset) this term per D15; runs untuned with guards off in the secondary variant through M2. #77 is based on #78: merge #78 first, then
   retarget #77 to dev (GitHub does this when #78's branch is deleted on merge), rebase if needed and
   regenerate fixture hashes. Sonika was asked on
   the PR about the hold and about B2/BARO (G1a).
5. At the Gate 1 meeting, take the vacuous-path finding, Q7 and the check-definition questions.
   After Gate 1, add checks 4, 5, 7 to `[checks].opspilot` in the G1c order.

## Report section draft (task 5.3, 2026-11-20)

- **Status:** draft of Rohit's report text in
  [docs/report/verifier_sections.md](../report/verifier_sections.md), on branch `rohit/report-verifier`
  (pushed, **no PR yet**: Rohit reads it first). Docs only, no code or config.
- **What's in it:** sections 3.4–3.9 (checks, router, verdict record, audit and replay, BARO filter and
  multi-source BARO, frozen config), 5.1a (Stage 1 setup findings: sweep `7812a7` set aside (#49), the five
  context-guard bugs, the compact format (#52), the rerun `a09b6f`), 5.3a (pilot runner), 7.4 (hidden-fault
  test), and 12.1/12.3/12.5 (setup, versions, replay). It follows Sonika's skeleton numbering on PR #46,
  which is not on dev yet; once #46 merges, each part moves into her section file and this file goes.
- **How to check it:** `python scripts/list_report_placeholders.py` (on #46's branch) lists its markers:
  7 `[RESULT]`, 11 `[PENDING]`, 0 malformed. No accuracy figure is claimed.
- **Who's unblocked:** Sonika, once Rohit opens the PR. Message: "My report text (sections 3.4–3.9, 5.1a,
  5.3a, 7.4 and the verifier parts of 12) is on #<PR>, numbered to fit your skeleton on #46. Results are
  [RESULT] markers in your format, open items [PENDING]. Could you check that the mapping table at the top
  matches where you want each part?"
- **Open:** this branch edits the end of this handoff, and PR #56 edits the same file elsewhere, so whichever
  merges second may need a small docs-only merge.
- **Next step:** Rohit reviews the draft, then opens a PR into dev (full `pytest -q` first).
