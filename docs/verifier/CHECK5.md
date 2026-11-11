# Check 5: fault signature match (task 2.2, pre-Gate-1 prototype)

Owner: Rohit. Code: `src/opspilot/verifier/check5.py`. Library:
[configs/fault_signatures.toml](../../configs/fault_signatures.toml). Rules:
[configs/verifier.toml](../../configs/verifier.toml) `[check5]`. Onsets: the shared `[onset]` detector
([CHECKS_2_3.md](CHECKS_2_3.md)). Tests: `tests/test_check5.py`. Depends on PR #15 (`onset.py`).

> **DRAFT definition, PROVISIONAL library and values** (Rohit, 2026-11-11), for team confirmation.
> Confirmed or revised on dev at task 2.9, frozen at M2. Built before Gate 1, although G1c sets the
> check build order after Gate 1; nothing here is tuned.

> **Blocked on data:** the store has **no baselines for simple_metrics (K)** (checked on
> `re2-tt-004`, 2026-11-11). Until Pavani adds them, check 5 always abstains with missing evidence
> "no K baseline for <service> <metric>". The verifier never computes baselines itself. Rohit is
> asking Pavani for them; the proposed `baselines.signal_type` is `simple_metric` (`[check5]`).

## Rule

For the diagnosis's `root_cause` (`service`, `fault_type`):

| Status | When |
|---|---|
| pass | Some metric of the fault type's signature shows an onset on the root-cause service, **in the signature's direction** (`up`: the run lies above the baseline median; `down`: below) |
| fail | Every signature metric has a K baseline and points in the search window, and none shows an onset in its direction |
| abstain (missing evidence) | The fault type has no library entry (`unknown`, or one removed for the hidden-fault test, task 4.2), giving `fault signature for <type>`, so the router gives not_sure as the hidden-fault test expects; or a signature metric has no K baseline (`no K baseline for …`) or no points, and no other one shows an onset |

Onsets use `[onset]` unchanged (robust z / band / constant rules, 5 points, window
`[alert_ts − 15 s, alert_ts + 600 s]`). The only addition is the optional `direction` in
`detect_onset`/`scan_signals`, which checks 2 and 3 don't use.

## Library (DRAFT; simple_metrics names; written from what each fault physically does)

| Fault | Signature | Reason |
|---|---|---|
| cpu | `cpu` up | CPU stress |
| mem | `mem` up | memory stress or leak |
| disk | `diskio` up | disk I/O stress |
| socket | `socket` up | socket exhaustion (`src/opspilot/ingest/poison.py`) |
| delay | `latency-90` up | network latency (poison.py) |
| loss | `error` up | packet loss (poison.py) |
| f1–f5 | `error` up | code-level faults "usually show up as errors" (Adhi's agent prompt) |

K names are the same on every system (STORE_SCHEMA.md). The library uses at most two metrics per
entry and no case data. `[check5].library_sha256` pins the library's parsed-content hash, so a verdict
record's `verifier_config_sha256` also identifies the library version, and the loader refuses a
library edited without updating the pin.

## Observed on `re2-tt-004` (2026-11-11, read-only)

All three hand-made fixtures abstain with `no K baseline for <root cause> <metric>` (`correct` and
`nonexistent_evidence`: `ts-order-service diskio`; `wrong_service`: `ts-route-service cpu`). The K
series exist (all 8 metrics for `ts-order-service`); only the baselines are missing.

## Open points

1. **K baselines** (Pavani): needed before check 5 can pass or fail anywhere.
2. **f1–f5 share one signature** (`error` up), so check 5 cannot tell those fault types apart.
3. **K is BARO's input.** Check 2 avoids K to stay independent of BARO; check 5 reads the series BARO
   ranks. Relevant to Gate 1 rule G1a (agreement with the BARO filter).
4. **K `error` exists for only 16 of 68 entities in `re2-tt-004`**, so `loss` and f1–f5 will often
   abstain for missing data.
5. Whether `delay` should also list `latency-50`, and `loss` also `latency-90`: kept to one metric
   each for now (Rohit, 2026-11-11).
