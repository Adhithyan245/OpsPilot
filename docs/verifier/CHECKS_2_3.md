# Checks 2 and 3, and the shared onset detector (task 1.6)

Owner: Rohit. Code: `src/opspilot/verifier/onset.py`, `check2.py`, `check3.py`.
Config: [configs/verifier.toml](../../configs/verifier.toml) `[onset]`, `[check2]`, `[check3]`.
Tests: `tests/test_onset.py`, `tests/test_checks_2_3.py`.

> **DRAFT definitions, PROVISIONAL values.** The checks follow the DRAFT in
> [check_definitions_draft.md](check_definitions_draft.md), not confirmed by the team. Every value
> below is Rohit's provisional choice (2026-11-11), because the plans mark thresholds `[NEEDS]`.
> They are retuned on dev at task 2.9 and frozen at M2. Tuning needs multi-case runs, which wait for
> the D4 sign-off and Sonika's `load_reserved_case_ids()` (V4).

Both checks return a `CheckResult` (verdict record v1.1.0 `checks[]` entry) and never a verdict
record. One case per call, dev cases only, read-only. They read only trusted or derived store fields
(M `ts/entity/metric/value`, B statistics). They never read `simple_metrics` (K), which is BARO's
input, so they are independent of BARO (Q2, "decoupled check 2", PP §7).

## Shared onset detector (`[onset]`, also for check 4 later)

A point x of one signal is compared with that signal's baseline row (Pavani's `baselines`, window
`[data_start, alert_ts − 30 s]`) by the first rule that applies:

| Rule | When | Anomalous if |
|---|---|---|
| `robust_z` | MAD > 0 | \|x − median\| / (`mad_scale` · MAD) > `robust_z_k` |
| `band` | MAD = 0, p95 > p05 | x < p05 − `band_margin`·w or x > p95 + `band_margin`·w, w = p95 − p05 |
| `constant` | MAD = 0, p95 = p05 | \|x − median\| > `constant_min_abs_delta` |

A signal is never skipped. **Onset** = the first point of the first run of `persistence_points`
consecutive anomalous points (time order; a missing value breaks a run). The search window is
`[onset_search_start, alert_ts + search_end_after_alert_s]`. `onset_search_start` is written as
`"alert_ts - <s> s"` or `"alert_ts + <s> s"` (any other form is refused). Check 4 (PR #16) is to read the same key.

| Key | Value | Source |
|---|---|---|
| `mad_scale` | 1.4826 | the usual MAD-to-σ constant for normal data |
| `robust_z_k` | 3.5 | Rohit, 2026-11-11, provisional |
| `band_margin` | 0.5 | Rohit, 2026-11-11, provisional |
| `constant_min_abs_delta` | 0.0 (any change counts) | Rohit, 2026-11-11, provisional |
| `persistence_points` | 5 | Rohit, 2026-11-11, provisional |
| `onset_search_start` | `"alert_ts - 15 s"` | Rohit, 2026-11-11, provisional. `alert_ts` is the injection time, so onsets before it can't be the fault; replaces the first version's start at `baseline_end` (= `alert_ts − 30 s`) |
| `search_end_after_alert_s` | 600 | Rohit, 2026-11-11, provisional |

## Check 2: root-cause onset (`[check2]`)

Signals: the `signal` of every `anomaly` claim whose `service` is `root_cause.service`
(`signals = "claimed"`), metric baselines and series only (`signal_type = "metric"`).

| Status | When |
|---|---|
| pass | Some claimed signal shows an onset in the window |
| fail | Every claimed signal has a baseline and points in the window, and none shows an onset |
| abstain (missing) | No anomaly claim with a signal on the root cause; or a claimed signal lacks a baseline or points, and no other claimed signal shows an onset |

## Check 3: root-cause onset before the symptom's own onset (`[check3]`)

- Root-cause onset: the earliest onset over check 2's signals.
- Symptom onset: the earliest onset over `symptom_signals` of `cases.symptom_service`. This is **not**
  `alert_ts`, which is the injection time (I6). Committed list: the latency and error metrics
  `istio-latency-50/90/95/99` and `istio-error-total`. These are the names observed for
  `ts-ui-dashboard` in `re2-tt-004` (Train Ticket, RE2); other systems were not inspected.

| Status | When |
|---|---|
| pass | root-cause onset ≤ symptom onset + `clock_skew_margin_s` (15 s) |
| fail | root-cause onset > symptom onset + 15 s |
| abstain (not applicable, no missing evidence) | root cause is the symptom service (`same_service = "abstain"`), which the router treats as neutral |
| abstain (missing) | either onset can't be found; each missing item is named |

## Observed on `re2-tt-004` (2026-11-11, one dev case, read-only; not tuning)

Run with the three hand-made fixtures against Rohit's local store. These are **observations** with
the provisional values, not expected outputs (CLAUDE.md rule 0.6).

**Run 1** (search from `baseline_end` = 04:47:31): check 3 failed the correct fixture, with the root
cause 35 s after the symptom. **Run 2**, after `onset_search_start = "alert_ts - 15 s"` (window from
04:47:46): the results below. The window change was made **after** run 1 had been seen on this case
(Rohit's reason: an onset before the injection time can't be the fault). So run 2 is not an
independent test of the new start; any evaluation of it must use other dev cases.

| Fixture | Check 2 | Check 3 |
|---|---|---|
| `correct` (ts-order-service, disk) | **pass**: `container-fs-writes-bytes-total` onset 04:48:06 (robust_z) | **fail**: root-cause 04:48:06 vs symptom `istio-latency-99` 04:47:46, 20 s after the symptom (beyond 15 s); run 1 gave 35 s |
| `wrong_service` (ts-route-service, cpu) | **fail**: no onset for `container-cpu-usage-seconds-total` | **abstain**: no root-cause onset |
| `nonexistent_evidence` | pass (same claims as `correct`) | fail (same as `correct`) |

**Why check 3 still fails the correct diagnosis.** In both runs the symptom's "onset" is the first
second of the search window (04:47:31, then 04:47:46), before injection. In the data, `ts-ui-dashboard` `istio-latency-99` was already at about
2.1 at 04:47:20, still inside the baseline period, against a baseline median of 0.98 and MAD of 0.019.
So the detector found a run that was already under way when the window opened, not an onset. Two
properties of the data cause this:

1. **Left-censored runs.** A run that starts on the window's first point may have begun earlier.
   Moving the window start later only moves the "onset" with it while the series stays elevated.
2. **Repeated samples.** The istio latency series hold each value for about 5–6 s, so one real sample
   can fill all 5 "consecutive points", and persistence doesn't guard much here.

Both are open points for the team and for task 2.9. They are recorded here rather than fixed by
changing values on this one case.

## Open points

1. All definitions are DRAFT and all values provisional (team confirmation; task 2.9 tuning on dev).
2. **Check 3 fails the correct `re2-tt-004` diagnosis**, because the symptom's `istio-latency-99` is
   already elevated when the search window opens (see above; also after the `alert_ts - 15 s` start).
   **Frozen for this case (Rohit, 2026-11-11):** no more changes to `[onset]` or check 3 based on
   `re2-tt-004`. Candidate fixes, **to be evaluated on dev at task 2.9, not chosen now**:
   (a) ignore runs that start on the window's first point; (b) distinct-value persistence (count
   distinct values, not repeated samples).
3. **Claimed signals only:** a correct diagnosis with no anomaly claim makes check 2 abstain.
4. **Symptom signal names** come from one Train Ticket case. Online Boutique and Sock Shop names were
   not inspected, and Sock Shop has no istio metrics at all (no traces); there, check 3 would abstain.
5. One case only. Multi-case runs wait for D4 and `load_reserved_case_ids()` (V4).
6. Check 4 is meant to reuse `[onset]` for its every-hop-anomalous test.
