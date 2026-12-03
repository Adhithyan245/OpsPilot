# Check 5: fault signature match (task 2.2, pre-Gate-1 prototype)

Owner: Rohit. Code: `src/opspilot/verifier/check5.py`. Library:
[configs/fault_signatures.toml](../../configs/fault_signatures.toml). Rules:
[configs/verifier.toml](../../configs/verifier.toml) `[check5]`. Onsets: the shared `[onset]` detector
([CHECKS_2_3.md](CHECKS_2_3.md)). Tests: `tests/test_check5.py`. Uses the shared `onset.py` from PR #15 (merged); this PR adds only
the optional `direction` and the `simple_metrics` table to it.

> **DRAFT definition, PROVISIONAL library and values** (Rohit, 2026-11-11), for team confirmation.
> Confirmed or revised on dev at task 2.9, frozen at M2. Built before Gate 1, although G1c sets the
> check build order after Gate 1; nothing here is tuned.

> **K baselines:** in the store from **v1.2.0** (Pavani, `40c6406`; still there in v1.3.0): rows in `baselines` with
> `signal_type = 'simple_metric'`, matching `[check5].baseline_signal_type`, with the same window as
> the other baselines. **185 K series across the 360 cases have no baseline** (166 `error`, 17
> `diskio`, 2 `workload`), because they have no data in the baseline window. Check 5 abstains on
> those with `no K baseline for <service> <metric>`. The verifier never computes baselines itself.

**What check 5 reads:** `root_cause.fault_type` and `root_cause.service`. With the claim rule on
(`[check5] verify_claims = true`; built in the strengthening PR #78, **unset = off** until task 2.9), also the
`service` and `signal` of the diagnosis's `fault_signature` claims (claim rule below; Adhi's PR #17 review,
point 4).

> **Check 5 shares BARO's input (relevant for Gate 1 G1a).** Every K (`simple_metrics`) series is a
> point-for-point copy of one M series (`cpu` = `container-cpu-usage-seconds-total`, `mem` =
> `container-memory-usage-bytes`, `diskio` = `container-blkio-device-usage-total`, `socket` =
> `container-sockets`, `latency-50/90` = `istio-latency-50/90`, `error` = `istio-error-total`,
> `workload` = `istio-request-total`), measured on 22 allowed dev cases
> ([CHECK5_STRENGTHEN.md](CHECK5_STRENGTHEN.md) section 2). BARO ranks those same numbers, so check 5's
> signature evidence is not independent of the BARO-agreement filter, and renaming K to M would change
> nothing. Kept on K by decision (Rohit, 2026-11-24).

> **Strengthening (2026-11-24, PR #78; G1a is recorded, #81 merged):** design, measurements and
> decisions in [CHECK5_STRENGTHEN.md](CHECK5_STRENGTHEN.md). Check 5 is in the main arm (checks 1, 2, 3, 5; D15 (5),
> PR #92) and in the full-system variant; the frozen pilot config keeps checks 1–3.

## Rule

**Claim rule** (`verify_claims`, provisional D5 row; **unset = off**, the committed config leaves it out so no
config hash moves; switched on at task 2.9 at the earliest). When on, it is checked first and independent of the
library: a `fault_signature` claim that names a `signal` is judged on the claimed service's M series
(`metrics`, metric baseline), with the shared detector and no direction. If the series has a baseline
and points in the window and shows **no** onset, the claim is refuted and check 5 **fails**
(`fault_signature claim refuted: ...`). A claim that can't be judged (no baseline, no points, cut-off
onset) is added to `missing_evidence` but doesn't change the status by itself. Claims without a
`signal` are not judged. Claims about **any** service are judged, not only the root cause's (intended: a false
claim about stored evidence is wrong wherever it points; check 2, which tests the root cause's own anomaly,
limits its claims to the root cause). The hidden-fault test (task 4.2) expects a refuted-claim fail to be unchanged
when the fault type is removed.

**Persistence unit:** `[check5] persistence_unit` is unset (key absent; not chosen; means the detector default
`"points"`, the behaviour since #15). `"distinct_samples"` would collapse consecutive equal values
first. Chosen at task 2.9 with checks 2, 3, 4 and 7 (provisional D5 rows).

Signature rule (unchanged):

For the diagnosis's `root_cause` (`service`, `fault_type`):

| Status | When |
|---|---|
| pass | Some metric of the fault type's signature shows an onset on the root-cause service, **in the signature's direction** (`up`: the run lies above the baseline median; `down`: below) |
| fail | Every signature metric has a K baseline and points in the search window, and none shows an onset in its direction |
| abstain (not applicable) | The fault type has no library entry (`unknown`, the RE3 code-level types f1–f5, or one removed for the hidden-fault test, task 4.2) and `[check5] no_signature = "not_applicable"` (the committed `verifier.toml` since #92): no missing evidence, so the router ignores check 5 (neutral) and it doesn't count as applicable (D9 (c)); the other checks decide. Claims it couldn't judge are named in the reason. Decided on #37, 2026-11-27, before M2 (D5 row): a library gap isn't missing evidence about the case. With `no_signature = "abstain"` (the frozen pilot config, D12) it is an abstain with missing evidence `fault signature for <type>` (not_sure) instead. Task 4.2's expectations are updated in #93 |
| abstain (missing evidence) | A signature metric has no usable K baseline (`no K baseline for …`), no points, or an onset cut off by the window start, and no other one shows an onset |

**RE3 f1–f5 are "no entry" cases** (#37, 2026-11-27, before M2; D5 amendment, agreed by Sonika and Pavani, Adhi's agreement pending). Their entries (all `error` up) were removed, so under `no_signature = "not_applicable"` check 5 is not applicable for them and the other checks decide. Reason: the five shared one signature, so check 5 couldn't tell them apart, and the data is mostly missing: on 15 of the 22 non-reserved RE3 f1–f5 dev cases the root-cause service has no K `error` series at all (Pavani's count, #110, [STORE_SCHEMA.md](../data/STORE_SCHEMA.md) "Most services have no K `error` series"), and in the strengthening run K `error` had no baseline or no points on all 4 RE3 root causes measured (f1 ×3, f4 ×1; no f2, f3 or f5 case), so check 5 abstained on 4 of 4 ([CHECK5_STRENGTHEN.md](CHECK5_STRENGTHEN.md) (c)). Trade-off: the main arm can now accept an RE3 diagnosis with no fault-type evidence from check 5. The frozen pilot config (D12) still pins the old library hash (`3f720a5e…`), so its `[check5]` section no longer loads; the pilot never runs check 5 (checks 1 to 3 and `baro_agreement` only).

Onsets use `[onset]` unchanged (robust z / band / constant rules, 5 points, window
`[alert_ts − 15 s, alert_ts + 600 s]`). The only addition is the optional `direction` in
`detect_onset`/`scan_signals`, which checks 2 and 3 don't use (with no direction, the detector
behaves exactly as on #15; their tests pass unchanged).

**Check 5 uses the cut-off rule, like checks 2 and 3** (from #15, Adhi's PR #15 review point 3).
An onset whose run starts at the window's first point (in the signature's direction) was
already under way when the window opened, so its true onset is unknown. It is recorded as
missing evidence (`onset for <svc> <metric>: cut off at window start ...`), not as an onset.
Points are read in `(ts, seq)` order from `simple_metrics` too, and a baseline row with a NULL
statistic is missing evidence, not a crash.

On entry, `run_check5` calls `validate_diagnosis(diag, case_id=...)` (via check 2's `_validate`,
as checks 2 and 3 do), and the CLI exits with code 2 on a run with no diagnosis.

## Library (DRAFT; simple_metrics names; every entry a hypothesis)

Every entry has `source = "hypothesis"`: written before any dev inspection, from the fault type's
name, not from a cited source. The loader accepts no other `source` value yet. The earlier citations
of `src/opspilot/ingest/poison.py` (Pavani's decoy payload strings, not descriptions of RCAEval's
faults) and of the agent prompt are removed (Adhi's PR #17 review, point 2). The entries are to be
validated on dev at task 2.9. **Signals and directions are unchanged**; changing them is a value
change that waits on the team decision on provisional values (D5, PR #19).

| Fault | Signature | Source |
|---|---|---|
| cpu | `cpu` up | hypothesis |
| mem | `mem` up | hypothesis |
| disk | `diskio` up | hypothesis |
| socket | `socket` up | hypothesis (what the K `socket` metric counts is not checked) |
| delay | `latency-90` up | hypothesis |
| loss | `error` up | hypothesis |

K names are the same on every system (STORE_SCHEMA.md). The library uses at most two metrics per
entry and no case data. `[check5].library_sha256` pins the library's parsed-content hash, so a verdict
record's `verifier_config_sha256` also identifies the library version, and the loader refuses a
library edited without updating the pin.

## Observed on `re2-tt-004` (2026-11-11, read-only; one dev case; not tuning)

These are **observations** with the provisional library and values, not expected outputs (rule 0.6).

**Run 1** (store v1.1.0, no K baselines): all three fixtures abstained with `no K baseline for
<root cause> <metric>`.

**Run 2** (store v1.2.0 with K baselines; #15's review fixes cherry-picked, so the cut-off rule and
`(ts, seq)` order apply; no library or config value changed):

| Fixture | Root cause, fault type | Check 5 |
|---|---|---|
| `correct` | ts-order-service, disk | **pass**: `diskio` up, onset 04:48:06 (robust_z), not cut off |
| `wrong_service` | ts-route-service, cpu | **fail**: no run of 5 anomalous `cpu` points above the median in the window |
| `nonexistent_evidence` | ts-order-service, disk | **pass** (same root cause as `correct`; check 5 doesn't read the claims) |

The window is `[04:47:46, 04:58:01]`. The `diskio` onset at 04:48:06 is at the same second as
check 2's `container-fs-writes-bytes-total` onset (M) on the same service. That is expected for a
disk fault, but it means checks 2 and 5 aren't independent evidence on this case. The disk entry
was written before this case was inspected under check 5, but `re2-tt-004` had been looked at
before (check 2, and the draft definitions' fs/block I/O note), so this one case isn't an
independent test of the library. That needs other dev cases (task 2.9).

**Run 3** (2026-11-12, store **v1.3.0**, after merging origin/dev with #15; no library or config
value changed): identical to run 2. `correct` **pass** (`diskio` up, onset 04:48:06, same evidence
IDs `re2-tt-004/B/1900`, `re2-tt-004/K/261651`, ...), `wrong_service` **fail**, `nonexistent_evidence`
**pass**. The case has 370 `simple_metric` baseline rows in v1.3.0, as in v1.2.0.

## Open points

1. **K baselines:** in store v1.2.0. A K series with no data before the fault has no baseline, so
   check 5 abstains. **Kept as abstain** (Rohit, 2026-11-24; proposed to the team in D5): on 22
   allowed dev cases every root-cause series without a baseline also had no points in the window, and
   counting a missing series as zero would turn 5 of 22 correct diagnoses into fails
   (CHECK5_STRENGTHEN.md section 5 (b)).
2. **f1–f5 have no entry** (removed on #37, 2026-11-27; see the box under the status table). They had shared one
   signature (`error` up), so check 5 couldn't tell those fault types apart, and it
   **can't tell them apart from trusted evidence at all**: on the allowed cases (f1 and f4 only; no f2,
   f3 or f5), K `error` is absent, trusted `span_error_rate` and `log_rate` show nothing, and cpu, mem,
   socket and latency move the same way for f1 and f4. The stack traces RCAEval points to are in
   `logs.message`, `template` and `error`, which the store tags **untrusted**. Kept on 2026-11-24 (Rohit);
   removed on #37, 2026-11-27 (D5 amendment), so they are not applicable instead of not_sure.
3. **K is BARO's input**, and K equals M point for point (box above). Check 2 avoids K to stay
   independent of BARO; check 5 reads the series BARO ranks. Relevant to Gate 1 rule G1a.
   Kept by decision (Rohit, 2026-11-24).
4. **K `error` exists for only 16 of 68 entities in `re2-tt-004`**, so `loss` will often
   abstain for missing data.
5. Whether `delay` should also list `latency-50`, and `loss` also `latency-90`: kept to one metric
   each for now (Rohit, 2026-11-11).
6. **Check 5 tells fault types apart poorly** (measured, CHECK5_STRENGTHEN.md section 3): with the K
   library it passes 53 of 90 wrong fault types on the right service (a cpu fault also lifts mem,
   socket and latency). Every library entry stays `source = "hypothesis"`.
7. **Repeated samples:** every mem and socket onset on the 22 cases is one held value. Hold times
   (Pavani's figures): medians 1–6 s, 90th percentiles 8–14 s, varying by system. `distinct_samples`
   addresses this; the choice is made at task 2.9.
8. **Open for task 2.9 (Adhi's PR #17 review):** RCAEval (arXiv 2412.17015, section 3.2) says the
   RE3 code-level root causes are found from stack traces in the service's logs. That points to
   logs, not the K `error` metric, so the f1–f5 entries may be the wrong kind of signal. Closed on
   #37, 2026-11-27: the f1–f5 entries are removed (point 2).
