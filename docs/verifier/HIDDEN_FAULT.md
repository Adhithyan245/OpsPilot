# Hidden-fault test (task 4.2, prototype)

Owner: Rohit. Code: `src/opspilot/verifier/hidden_fault.py`, CLI `scripts/hidden_fault.py`.
Tests: `tests/test_hidden_fault.py`. Uses check 5 (PR #17, merged).

> **Prototype only.** The plan's hidden-fault test (task 4.2, Stage 4) runs after M2 on the frozen
> verifier. This is the mechanism, run on one dev case (`re2-tt-004`). It runs one case per call;
> a multi-case run would also need Sonika's `load_reserved_case_ids()` first (V4) and waits for Stage 4.

## What it does

1. Copies `configs/fault_signatures.toml` to a temporary directory and deletes the chosen
   `[signatures.<type>]` tables there. It refuses a type the library doesn't have, and checks by
   parsing that nothing else in the library changed.
2. Writes a temporary copy of `configs/verifier.toml` whose `[check5]` points at that copy (a
   literal-string POSIX path and the matching `library_sha256`), and loads check 5's config from it.
3. Runs check 5 with the real library (the **control**) and with the reduced one.
4. Routes the reduced check 5 result **alone** with the real `[router]` rules.

The real config files are never written. Their SHA-256 is taken before and after the run, and a
change is an error (the tests check this too).

**Expected** (the proposal: the hidden-fault test checks "that OpsPilot answers Not sure rather
than accepting a wrong cause"):

| Diagnosis's fault type | Expected |
|---|---|
| removed | check 5 abstains with missing evidence `fault signature for <type>`, and the router gives `not_sure` (router rule 2) |
| not removed | check 5's result equals the control |

**Check 5 is routed alone** because `[checks].opspilot` is still `check1`–`check3`: check 5 joins
the arm after Gate 1 (rule G1c). In a full record, any other check's fail would decide first
(router rule 1: any fail → reject). That interaction is for the Stage 4 run.

## Usage

```
python scripts/hidden_fault.py --case re2-tt-004 --remove disk \
    --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
```

It prints a JSON report (control, reduced, the verdict on check 5 alone, expected, ok). Exit codes:
0 the expectation holds, 1 it doesn't, 2 it could not run (unknown type, a run without a diagnosis).

## Observed on `re2-tt-004` (one dev case, read-only; store v1.2.0 on 2026-11-11, rerun on v1.3.0 on 2026-11-12 with the same result)

| Fixture (fault type) | Removed | Control | Reduced | Verdict | ok |
|---|---|---|---|---|---|
| `correct` (disk) | disk | pass | abstain (`fault signature for disk`) | not_sure | yes |
| `wrong_service` (cpu) | cpu | fail | abstain (`fault signature for cpu`) | not_sure | yes |
| `nonexistent_evidence` (disk) | disk, cpu | pass | abstain (`fault signature for disk`) | not_sure | yes |
| `correct` (disk) | cpu | pass | pass (unchanged) | accept | yes |

## Open points

1. The real test is Stage 4, after M2 (plan task 4.2), on many cases; this prototype runs one.
2. Which fault types to hide, and how many, isn't decided by the plan; it's a team choice for
   Stage 4.
3. f1–f5 share one signature, so hiding one leaves the others' identical entries in place. That's
   intended (each type is hidden on its own), and a test checks it.
