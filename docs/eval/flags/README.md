# Flagged-runs files for the Gate 1 report (`--flagged-runs`)

Format: `docs/eval/gate1_rules.md`, "Sensitivity view: flagged runs excluded". The report's loader is
`load_flag_file` in `src/opspilot/eval/gate1/sensitivity.py`.

## `a09b6f_flags.json`

Flags on the rerun `sweep-20261120T015320Z-a09b6f` (agent 0.7.1), as agreed in
[D11](../../DECISIONS.md) ("Flags on the rerun"; Sonika's proposal on #49, agreed by Adhi and Rohit before anyone saw
accuracy). The JSON has no comments, so the reasons are here.

| Set | Runs | Source in D11 |
|---|---|---|
| `clear_flag_only` | qwen3-8b on `re2-ss-063` | D11 flag 2: setup-caused (guard stopped it at 16% of its window) |
| `all_flagged` | the run above, plus qwen3-14b on `re2-ss-040`, `re2-ss-059`, `re2-ss-084`, `re3-ss-021` and qwen3-8b on `re2-tt-059`, `re2-tt-060` | D11 flags 2 and 3 (the six borderline guard stops at 65–70% of `num_ctx`, recorded as unresolved) |

**Not in either set:** qwen3-14b `re2-tt-046`. D11 flag 1 records it as a status mislabel ("api_error that would
otherwise have been max_tokens"); it is a non-submitted run either way and is counted as recorded, not excluded.

`clear_flag_only` is a subset of `all_flagged`, as the loader requires. The sensitivity view never decides anything:
the main analysis counts every run as recorded (D11).
