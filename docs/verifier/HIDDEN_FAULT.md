# Hidden-fault test (task 4.2)

Owner: Rohit. Code: `src/opspilot/verifier/hidden_fault.py`, CLI `scripts/hidden_fault.py`.
Tests: `tests/test_hidden_fault.py`. Uses check 5 (PR #17, merged).

> **Mechanism, one case per call.** The plan's hidden-fault test (task 4.2, Stage 4) runs after M2 on the
> frozen verifier. Since 2026-11-25 (`rohit/stage3-runs`, stacked on #92) it routes the **full main-arm
> record** (checks 1, 2, 3 and 5, D15 (5)) with check 5's library reduced, so the Stage 4 run tests what the
> main arm would say. The multi-case run script is designed but not written: it waits for Sonika's #88/#89
> on dev; the M2 record is `docs/eval/m2_freeze.json` (agreed 2026-11-26; see [Stage 4 run](#stage-4-run-designed-not-written)).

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

**Expected** (the proposal: the hidden-fault test checks "that OpsPilot answers Not sure rather
than accepting a wrong cause"):

| Diagnosis's fault type | Expected (full main arm) |
|---|---|
| removed, no other arm check fails | check 5 abstains with missing evidence `fault signature for <type>`; arm verdict `not_sure` (router rule 2) |
| removed, another arm check fails | check 5 abstains as above; arm verdict `reject` (router rule 1, any fail, decides before rule 2) |
| removed, check 5 failed on a refuted `fault_signature` claim | unchanged: the claim rule doesn't read the library |
| not removed | check 5's result and the arm verdict equal the control |

In every "removed" row the arm verdict is never `accept`, which is what task 4.2 tests.
`hidden_fault(..., others=None)` (no other check results) keeps the prototype's check-5-alone routing for
the pure unit tests; `run_hidden_fault` and the CLI always route the full arm, and refuse a config whose
`[checks].opspilot` has no check 5.

## Usage

```
python scripts/hidden_fault.py --case re2-tt-004 --remove disk \
    --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
```

It prints a JSON report (control, reduced, the verdict on check 5 alone, an `arm` block with the arm's
checks, the other checks' results and the control and reduced arm verdicts, expected, ok). `--diagnosis`
may be an agent run record; check 1 then reads its tool-call log.

**Reserved cases (D6).** `run_hidden_fault` (and so the CLI) loads the reserved list first, with Sonika's
`load_reserved_case_ids()` (via `pilot.load_reserved`), before any case data. A reserved case is refused
(exit 2, no data read); a missing or changed reserved file stops the run (fail closed). Added 2026-11-26
from Adhi's and Pavani's reviews on #93. Exit codes:
0 the expectation holds, 1 it doesn't, 2 it could not run (unknown type, a run without a diagnosis).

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

## Stage 4 run (designed, not written)

Agreed with Rohit 2026-11-25; written after Sonika's #88/#89 are on dev. The M2 record is `docs/eval/m2_freeze.json` (agreed 2026-11-26, Sonika, #89): written once at M2 by `scripts/m2_freeze_record.py` and committed; checked with `opspilot.eval.sealed` (`read_freeze_record()`, `live_config_hashes()`, `assert_frozen()`).

- **Inputs:** the held-out (3.1) submitted attempt-1 diagnoses. Label-free: the expectation uses the
  diagnosis's own fault type. Whether a run "accepted a wrong cause when its true fault was hidden" is
  scored in Sonika's single sealed read, so the run must finish before she opens the labels.
- **Conditions (proposed, needs team sign-off):** 7, each hidden on its own: `cpu`, `mem`, `disk`,
  `socket`, `delay`, `loss`, and **`f1`–`f5` together as one group**. Why the group: f1–f5 have one
  identical signature (the same metric entry, `error` up; only the `reason` text differs), so hiding them
  one at a time would give five conditions that test the same thing; one grouped condition covers every
  f-claim at once. Hiding one f type alone *would* hide it: check 5 reads only the claimed fault type's
  entry (`cfg.signatures.get(ft)`), so the others' entries play no part. For the same reason `loss`,
  whose entry is also `error` up, stays its own condition: hiding `loss` doesn't touch an f-claim, and the
  f1–f5 group doesn't touch a `loss` claim.
- **Config:** the frozen main arm, `configs/verifier.toml` (`verifier_main` hash), checked against the M2
  record (`docs/eval/m2_freeze.json`, via `read_freeze_record()` and `assert_frozen()`) before any case is
  read; the reserved list is loaded first and any reserved case refuses the run
  (`run_hidden_fault` already refuses a reserved case for one-case runs; see Usage).
- **Built (rohit/verifier-held-out):** `python -m opspilot.verifier.held_out_runs hidden-fault --held-out
  --sweep-dir <held-out sweep> --model-key <k>`. The freeze check comes first (Adhi's `open_held_out`, #101), then
  the reserved list. Every check gets the held-out pass. Output:
  `data/verifier/heldout/hidden-fault-<sha12>/results/<condition>/<model_key>/<case>.json` plus `summary.json`
  (label-free). It refuses until `hidden_fault.CONDITIONS_SIGNED_OFF` is set (before M2). Doc:
  [HELD_OUT.md](HELD_OUT.md). Runtime: not measured yet; to be timed on three non-reserved dev cases
  (`--cases`).

## Open points

1. The real test is Stage 4, after M2 (plan task 4.2), on many cases; the mechanism runs one.
2. Which fault types to hide isn't decided by the plan. Proposed: the 7 conditions above, with f1–f5 as
   one group. **Needs team sign-off.**
3. Hiding one f type alone hides only that type, because check 5 reads only the claimed type's entry (a
   test checks it: hiding `f2` makes an f2 claim abstain and leaves an f3 claim unchanged). The f1–f5
   group is chosen because their entries are identical, so one grouped condition replaces five that would
   test the same thing (tests check every f type abstains under the group and other types are unchanged).
   Corrected 2026-11-26 after Pavani's review on #93: an earlier version of this page gave the wrong reason
   ("hiding one leaves the others in place").
