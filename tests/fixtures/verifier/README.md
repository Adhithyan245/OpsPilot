# Verifier fixtures (hand-made)

**These are hand-written diagnoses, not agent output.** Rohit wrote them on 2026-11-08 so the
verifier can be built and tested before any paid agent run. Replace them with real run records
once Adhi has run the agent on a dev case (task 0.6). See `docs/verifier/HANDOFF_verifier.md`.

All three are for dev case `re2-tt-004` (RE2, Train Ticket). They validate against diagnosis
schema v1.0.0 (`schemas/diagnosis.v1.json`), including the semantic rules. `produced_by` is left
out on purpose because no model produced them. Confidence values are arbitrary, picked by hand.

Dev label (`labels/dev_labels.csv`): root cause `ts-order-service`, fault `disk`.
Alert: `ts-ui-dashboard` at 2024-01-23T04:48:01Z.

| File | What it is | What is true in the store |
|---|---|---|
| `re2-tt-004.correct.json` | Matches the dev label: `ts-order-service` / `disk` | Every cited ID exists. `container-fs-writes-bytes-total` first exceeds its baseline p95 (≈2.24e5) at 04:48:06 (`M/1159008`, ≈1.04e7). Block I/O peaks at ≈1.6e10 (`M/1151024`) against a p95 of ≈2.24e7 (`B/888`). `E/64` is a real `entry_call` edge `ts-ui-dashboard → ts-order-service`. |
| `re2-tt-004.wrong_service.json` | Wrong root cause: `ts-route-service` / `cpu` | Every cited ID exists, but the claim overstates them: post-alert mean CPU is ≈4.73 against a baseline mean of ≈4.65 (`B/1161`, about 0.15 std above); the peak (`M/1540958`, ≈5.51) is only just above p95 (≈5.38). The path `ts-route-service → ts-travel-service → ts-ui-dashboard` is real (`E/46`, `E/67`). |
| `re2-tt-004.nonexistent_evidence.json` | Same as `correct`, except claim `c1` cites `re2-tt-004/M/9999999` instead of `M/1159008` | That ID matches the evidence-ID pattern and the case, but no such row exists (max metrics `seq` in this case is 2264977). It is the only unresolved ID. |

No expected verdicts are given here: the plans don't define checks 1, 2, 3, 5 and 7 yet
(questions Q1–Q7 in `docs/verifier/verifier_interfaces.md`). The router mapping is provisional
(`docs/verifier/ROUTER.md`); `tests/test_router.py` feeds it hand-made check results.

`tests/test_verifier_fixtures.py` checks all of the above. Its store-dependent tests skip unless
`re2-tt-004` is ingested locally.

## Verdict-record examples

`verdict_record.valid.json` and `verdict_record.invalid.json` are hand-made examples of the
verdict-record schema v1 (`schemas/verdict_record.v1.json`, doc `docs/verifier/VERDICT_RECORD.md`).
They are **shape-only**: run IDs and model ID are placeholders, and the check results, verdict and
router action are made up, not expected outputs of any check. Schema version 1.1.0, kept on purpose as the older-format example (1.1.0 still validates under its pass-count rule; the router writes 1.2.0 since D9 (c), whose score is passes over the applicable checks). `tests/test_verdict_record.py` derives its 1.2.0 cases from `valid`. The joinable set under `joinable/re2-tt-004/` is 1.2.0 (bumped 2026-11-21, after Sonika's harness change #61). Each record lists every check configured for its arm in `configs/verifier.toml` (`check1`–`check3` for `opspilot`, `baro_agreement` for `baro_filter`), with `abstain` where a check couldn't run, and carries that config's hash. The invalid one has three schema errors:
`arm` is missing, `verdict` is `accepted`, and `check_id` is `check6`.
`tests/test_verdict_record.py` checks both.

### When `configs/verifier.toml` changes: regenerate the config hashes

Every verdict-record fixture here (the two above and the three in `joinable/re2-tt-004/`) carries
`versions.verifier_config_sha256` = `config_hash(configs/verifier.toml)`, and validator rule 10
fails them once the config's parsed content changes. Comment-only edits keep the hash. **Run this
after any other edit to `configs/verifier.toml`, then commit the fixtures with the config change:**

```bash
python -m opspilot.verifier.fixture_hashes          # rewrite stale hashes and store_schema_version in place
python -m opspilot.verifier.fixture_hashes --check  # list stale files only; exit 1 if any
```

It replaces only the hash value, so formatting is kept. It does not fix anything else the change
needs: if `[checks]` changed, edit each record's `checks[]` (and `score`, `missing_evidence`) by
hand to match rule 9. `tests/test_verdict_record.py::test_committed_fixtures_are_not_stale` fails
until the hashes are regenerated. The truncated example hash in `docs/verifier/VERDICT_RECORD.md`
is illustrative and not updated by the script.

`joinable/re2-tt-004/` holds a hand-made, mutually consistent agent run + judge run + verdict records
set for testing the evaluation harness end to end; see its README.
