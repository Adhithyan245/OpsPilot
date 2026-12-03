# Hidden-fault test (task 4.2)

Owner: Rohit. Code: `src/opspilot/verifier/hidden_fault.py`, CLI `scripts/hidden_fault.py`.
Tests: `tests/test_hidden_fault.py`. Uses check 5 (PR #17, merged).

> **Mechanism, one case per call.** The plan's hidden-fault test (task 4.2, Stage 4) runs after M2 on the
> frozen verifier. Since 2026-11-25 (`rohit/stage3-runs`, stacked on #92) it routes the **full main-arm
> record** (checks 1, 2, 3 and 5, D15 (5)) with check 5's library reduced, so the Stage 4 run tests what the
> main arm would say. The multi-case run script is designed but not written: it waits for Sonika's #88/#89
> on dev; the M2 record is `docs/eval/m2_freeze.json` (agreed 2026-11-26; see [Stage 4 run](#stage-4-run-designed-not-written)).
>
> **Since 2026-11-28 (#93, after #92 merged): the #37 rule.** `[check5] no_signature = "not_applicable"` (#37,
> 2026-11-27, D5 row): a fault type with no library entry makes check 5 **not applicable** (abstain, no missing
> evidence), which the router ignores. So hiding the diagnosis's fault type no longer forces Not sure: the arm's
> verdict **falls to checks 1–3**, and can be `accept`. What 4.2 now shows is how the main arm decides when
> check 5 is blind to the fault type, not that it says Not sure.

## What it does

1. Copies `configs/fault_signatures.toml` to a temporary directory and deletes the chosen
   `[signatures.<type>]` tables there. It refuses a type the library doesn't have, and checks by
   parsing that nothing else in the library changed.
2. Writes a temporary copy of `configs/verifier.toml` whose `[check5]` points at that copy (a
   literal-string POSIX path and the matching `library_sha256`), and loads check 5's config from it.
3. Runs check 5 with the real library (the **control**) and with the reduced one.
4. Runs the other main-arm checks (`[checks].opspilot` minus check 5: checks 1, 2, 3) **once**, under the
   real config (none of them reads the library), the same way the pilot and sweep-verdicts runners call
   them (`pilot.CHECKS`; check 1 gets the agent run record when the input is one).
5. Routes the full main-arm record with the real `[router]` rules twice: with the control check 5 and with
   the reduced one. The reduced check 5 is also routed alone and reported (`verdict_on_check5_alone`), as
   the prototype did.

The real config files are never written. Their SHA-256 is taken before and after the run, and a
change is an error (the tests check this too).

**Expected** (the pass rule, `ok`). It follows the config's `[check5] no_signature`:

| Diagnosis's fault type | `"not_applicable"` (committed main config, since #37) | `"abstain"` (e.g. the frozen pilot config) |
|---|---|---|
| removed | check 5 abstains with **no** missing evidence (not applicable); the arm verdict equals the other arm checks' verdict routed without check 5 (`verdict_without_check5`): accept, reject or not_sure, as checks 1–3 decide | check 5 abstains with missing evidence `fault signature for <type>`; arm `not_sure` (router rule 2), or `reject` if another arm check fails (rule 1). Never accept |
| removed, check 5 failed on a refuted `fault_signature` claim | unchanged: the claim rule doesn't read the library | same |
| not removed | check 5's result and the arm verdict equal the control | same |

Routed alone (prototype mode, `others=None`), a not-applicable check 5 gives `not_sure`, because nothing
applies (D9 (c)); `ok` then checks only that check 5 is not applicable. The original proposal said the test
checks "that OpsPilot answers Not sure rather than accepting a wrong cause"; under #37 that holds only with
`no_signature = "abstain"`.
`hidden_fault(..., others=None)` (no other check results) keeps the prototype's check-5-alone routing for
the pure unit tests; `run_hidden_fault` and the CLI always route the full arm, and refuse a config whose
`[checks].opspilot` has no check 5.

## Usage

```
python scripts/hidden_fault.py --case re2-tt-004 --remove disk \
    --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
```

It prints a JSON report (control, reduced, the verdict on check 5 alone, an `arm` block with the arm's
checks, the other checks' results, the control and reduced arm verdicts and `verdict_without_check5`,
expected, ok). `--diagnosis`
may be an agent run record; check 1 then reads its tool-call log.

**Reserved cases (D6).** `run_hidden_fault` (and so the CLI) loads the reserved list first, with Sonika's
`load_reserved_case_ids()` (via `pilot.load_reserved`), before any case data. A reserved case is refused
(exit 2, no data read); a missing or changed reserved file stops the run (fail closed). Added 2026-11-26
from Adhi's and Pavani's reviews on #93. Exit codes:
0 the expectation holds, 1 it doesn't, 2 it could not run (unknown type, a run without a diagnosis).

## Observed on `re2-tt-004`, full main arm, #37 rule (2026-11-28, store v1.3.0, read-only)

`rohit/stage3-runs` after merging dev (#92), `PYTHONPATH=<worktree>/src`, the main checkout's store.
"(m)" = with missing evidence.

| Fixture | Removed | Check 5 control | Check 5 reduced | Arm control | Arm reduced | Checks 1–3 alone | Other checks | Expected | ok |
|---|---|---|---|---|---|---|---|---|---|
| `correct` | disk | pass | abstain (not applicable) | not_sure | not_sure | not_sure | 1 pass, 2 pass, 3 abstain (m) | not applicable + not_sure | yes |
| `wrong_service` | cpu | fail | abstain (not applicable) | reject | reject | reject | 1 pass, 2 fail (m), 3 abstain (m) | not applicable + reject | yes |
| `nonexistent_evidence` | disk, cpu | pass | abstain (not applicable) | reject | reject | reject | 1 fail (m), 2 pass, 3 abstain (m) | not applicable + reject | yes |
| `correct` | cpu | pass | pass | not_sure | not_sure | not_sure | as row 1 | unchanged | yes |
| `correct` | f1–f5 | pass | pass | not_sure | not_sure | not_sure | as row 1 | unchanged | yes |

Same arm verdicts as before #37 on this case, because check 3 abstains with missing evidence (Not sure) and
checks 1/2 fail in rows 2–3; this case can't show an `accept`. The unit tests show the #37 behaviour
(e.g. checks 1–3 pass → the arm accepts with the fault type hidden) on hand-written data. One case, not a
result. The `f1–f5` row predates the removal of the f1–f5 entries (#37, 2026-11-27, D5 amendment): with today's
library that condition can't be run. The two tables below are from before #37 (`no_signature = "abstain"`), kept as
a record.

## Observed on `re2-tt-004` (one dev case, read-only; store v1.2.0 on 2026-11-11, rerun on v1.3.0 on 2026-11-12 with the same result)

| Fixture (fault type) | Removed | Control | Reduced | Verdict | ok |
|---|---|---|---|---|---|
| `correct` (disk) | disk | pass | abstain (`fault signature for disk`) | not_sure | yes |
| `wrong_service` (cpu) | cpu | fail | abstain (`fault signature for cpu`) | not_sure | yes |
| `nonexistent_evidence` (disk) | disk, cpu | pass | abstain (`fault signature for disk`) | not_sure | yes |
| `correct` (disk) | cpu | pass | pass (unchanged) | accept | yes |

## Observed on `re2-tt-004`, full main arm (2026-11-25, store v1.3.0, read-only)

`rohit/stage3-runs` on #92's tip (`a6abc62`; rechecked on `f84d385` 2026-11-26, same results), `PYTHONPATH=<worktree>/src`.

| Fixture | Removed | Check 5 control | Check 5 reduced | Check 5 alone | Arm control | Arm reduced | Other checks | Expected | ok |
|---|---|---|---|---|---|---|---|---|---|
| `correct` | disk | pass | abstain | not_sure | not_sure | not_sure | 1 pass, 2 pass, 3 abstain | abstain + not_sure | yes |
| `wrong_service` | cpu | fail | abstain | not_sure | reject | reject | 1 pass, 2 fail, 3 abstain | abstain + reject (another check fails) | yes |
| `nonexistent_evidence` | disk, cpu | pass | abstain | not_sure | reject | reject | 1 fail, 2 pass, 3 abstain | abstain + reject (another check fails) | yes |
| `correct` | cpu | pass | pass | accept | not_sure | not_sure | 1 pass, 2 pass, 3 abstain | unchanged | yes |
| `correct` | f1–f5 | pass | pass | accept | not_sure | not_sure | 1 pass, 2 pass, 3 abstain | unchanged | yes |

On this case check 3 already abstains with missing evidence, so the arm says `not_sure` even with the real
library: this case cannot show an `accept` turning into `not_sure`. The unit tests show it on hand-written
data. One case, not a result.

## Stage 4 run (built; conditions signed off on #37)

Agreed with Rohit 2026-11-25; written after Sonika's #88/#89 are on dev. The M2 record is `docs/eval/m2_freeze.json` (agreed 2026-11-26, Sonika, #89): written once at M2 by `scripts/m2_freeze_record.py` and committed; checked with `opspilot.eval.sealed` (`read_freeze_record()`, `live_config_hashes()`, `assert_frozen()`).

- **Inputs:** the held-out (3.1) submitted attempt-1 diagnoses. Label-free: the expectation uses the
  diagnosis's own fault type. Whether a run "accepted a wrong cause when its true fault was hidden" is
  scored in Sonika's sealed read (read 1 for 4.2 on Dec 4; any re-read is recorded, per her #37 correction), so the run must finish before she opens the labels.
- **Conditions (signed off on issue #37 by Adhi, Pavani, Sonika and Rohit, 2026-11-28):** six, each hidden on
  its own: `cpu`, `mem`, `disk`, `socket`, `delay`, `loss` (`hidden_fault.CONDITIONS`,
  `CONDITIONS_SIGNED_OFF = True`). There is **no f1–f5 condition**: on #37 the team also agreed to drop the
  f1–f5 entries from the library (PR #111, merged), so an f1–f5 diagnosis already has no entry (check 5 not
  applicable) and there is nothing left to hide. The earlier proposal (seven conditions, f1–f5 as one group)
  is superseded.
- **Reporting rule (#37):** per condition, the arm's **accept rate** on the diagnoses whose claimed fault type was
  hidden: `n_accept / n_hidden_type`, routed with the reduced library (`summary.json` → `by_condition`, beside
  `n_accept_control` from the full library). `accepted` lists those accepts by model key, case, run ID, claimed root-cause service and claimed fault type, and every per-diagnosis record carries `claimed_root_cause_service` and `claimed_fault_type` (the same value as its `fault_type`, which stays for existing readers), so an accept can be judged against the label without opening the sweep's run file. **How
  many of those accepts are wrong comes from Sonika's sealed read (read 1 for 4.2 on Dec 4; any re-read is recorded, per her #37 correction)** (`load_sealed_test_labels`), joined on
  `accepted`. The run itself reads no label.
- **Config:** the frozen main arm, `configs/verifier.toml` (`verifier_main` hash), checked against the M2
  record (`docs/eval/m2_freeze.json`, via `read_freeze_record()` and `assert_frozen()`) before any case is
  read; the reserved list is loaded first and any reserved case refuses the run
  (`run_hidden_fault` already refuses a reserved case for one-case runs; see Usage).
- **Built (rohit/verifier-held-out):** `python -m opspilot.verifier.held_out_runs hidden-fault --held-out
  --sweep-dir <held-out sweep> --model-key <k>`. The freeze check comes first (Adhi's `open_held_out`, #101), then
  the reserved list. Every check gets the held-out pass. Output:
  `data/verifier/heldout/hidden-fault-<sha12>/results/<condition>/<model_key>/<case>.json` plus `summary.json`
  (label-free). The conditions and the flag are in `src/`, so the M2 freeze's `src/` tree hash covers them. Doc:
  [HELD_OUT.md](HELD_OUT.md). Runtime: not measured yet; to be timed on three non-reserved dev cases
  (`--cases`).

## Open points

0. **What 4.2 reports under #37: decided** (see the reporting rule above). Under `no_signature = "not_applicable"`,
   `ok` no longer means "not accepted": the arm follows checks 1–3 when check 5 is blind.

1. The real test is Stage 4, after M2 (plan task 4.2), on many cases; the mechanism runs one.
2. Which fault types to hide: **decided on #37 (2026-11-28)**, the six single types above. The plan doesn't name them.
3. f1–f5 have no library entry since #111 (merged; agreed on #37), so they can't be hidden: an f1–f5
   diagnosis is already "no entry" (not applicable) in the control run. The f1–f5 group proposed in #93 is
   dropped from `CONDITIONS`.
