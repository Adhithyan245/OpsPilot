# Checks 2 and 3, and the shared onset detector (task 1.6)

Owner: Rohit. Code: `src/opspilot/verifier/onset.py`, `check2.py`, `check3.py`.
Config: [configs/verifier.toml](../../configs/verifier.toml) `[onset]`, `[check2]`, `[check3]`.
Tests: `tests/test_onset.py`, `tests/test_checks_2_3.py`.

> **DRAFT definitions, PROVISIONAL values.** The checks follow the DRAFT in
> [check_definitions_draft.md](check_definitions_draft.md), not confirmed by the team. Every value
> below is Rohit's provisional choice (2026-11-11, decision V6), pending team confirmation. The
> plans don't set these values: tuning thresholds on dev is task 2.9, and every parameter freezes
> at M2. (Corrected wording, Adhi's PR #15 review point 6; the values themselves and V6 wait for the
> team decision.) Tuning needs multi-case runs, which wait for
> the D4 sign-off and Sonika's `load_reserved_case_ids()` (V4).

Both checks return a `CheckResult` (verdict record v1.1.0 `checks[]` entry) and never a verdict
record. One case per call, dev cases only, read-only. They read only trusted or derived store fields
(M `ts/entity/metric/value`, B statistics). They never read `simple_metrics` (K), which is BARO's
input, so they are independent of BARO (Q2, "decoupled check 2", PP §7).

### What the checks read from the diagnosis, and what they don't verify

- **`claims[].signal` must be an exact metric name.** The checks match it exactly against the
  store's `metric` column; there is no pattern matching. `query_metrics` takes LIKE patterns, so
  this relies on the agent copying the exact name from a `query_metrics` result, which the prompt
  asks for from agent v0.3.0 (on dev; Adhi's PR #15 review, point 1). A run from an older agent
  that wrote a pattern or a paraphrase gets "no baseline" for that signal (missing evidence).
- **The agent's `claims[].onset_ts` is not read or verified.** Both checks recompute every onset
  with the shared detector. A pass says nothing about whether the agent's `onset_ts` is right, so
  claim-consistency metrics must not count it as verified (Adhi's point 2).
- On entry, `run_check2` / `run_check3` call Adhi's `validate_diagnosis(diag, case_id=...)` and
  refuse an invalid diagnosis or one for another case (`ValueError`). The CLIs exit with code 2 and
  a message on a run with no diagnosis (status other than submitted; Adhi's point 5).

### `missing_evidence` on every status (Sonika's PR #15 review, points 1, 3, 4)

`missing_evidence` is kept on pass and fail too, as in check 1 (PR #13), so failure-mode coding can
rely on it. This is safe for routing: the router checks for any fail first and reads missing
evidence only on abstain. What goes in it:

- data that is absent or unusable: no baseline row, a baseline row with a NULL or non-finite
  statistic (named, not a crash; Adhi's point 5), no points in the window;
- an onset cut off by the window start (below);
- for check 3, a side with no onset at all. When every signal on that side had data but none showed
  an onset, the item says `data present, no onset (negative finding)`, so it doesn't read as a
  data gap. It stays in `missing_evidence` because removing it would turn the abstain into a
  neutral one and change routing.

Signals with data but no onset ("quiet") are a negative finding, not missing data. Since
`rohit/negative-findings` (2026-11-15) check 2 lists them in `missing_evidence` as one item marked
`(negative finding)`, as check 3 does, so failure-mode coding (docs/eval/metrics.md §12.5, Sonika's
#39) counts them apart from data gaps instead of not at all:

| Check 2 outcome | Item |
|---|---|
| fail (every claimed signal quiet, none missing) | `root-cause onset for X (signals [...]) in W: data present, no onset (negative finding) for [...]`, the same text as check 3's, so the record-level union holds it once. The only root-cause-side item (`classify_missing` → `negative`, M2 evidence) |
| pass (another claimed signal has an onset) | `claimed signal(s) on X besides the onset in S (W): data present, no onset (negative finding) for [...]`. No `root-cause ` prefix: the root cause did show an onset, so #39 counts it as `negative_other`, not as M2 evidence |
| abstain (a quiet signal next to a data gap or a cut-off onset) | none: quiet signals are named in `reason` only, and `missing_evidence` holds the data gaps exactly as before. The root cause may well have been anomalous, so this is not M2 evidence (failure_modes.md: "not check 2 abstain with a data gap"; Sonika's #41 review, B1). Check 3 says "not found" in the same situation |

Data gaps keep their wording. Routing and retry feedback are unchanged: the router reads
`missing_evidence` only on abstain, and check 2's abstain items are the same as before. On
`re2-tt-004` the only change is on the `wrong_service` fixture (check 2 fail now lists the quiet
CPU signal, the same text check 3 already lists); every verdict, router action and retry feedback
text is the same. `tests/test_negative_findings_classify.py` runs every check 2, 3 and 7 outcome
through `classify_missing`, so the wording and the classifier can't drift apart.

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

**Cut-off onsets (logic rule, not a value; Adhi's PR #15 review, point 3).** If the first run starts
at the window's first point, the series was already anomalous when the window opened, so its true
onset may be earlier and is unknown. That signal is recorded as missing evidence (`onset for <svc>
<signal>: cut off at window start ...`), not as an onset. For check 2 it can't produce a pass; for
check 3, a cut-off signal on either side makes that side's earliest onset unknown, so check 3
abstains. Points before the window don't change this: only the window's first point matters.

**Ties at one timestamp** are read in `(ts, seq)` order, as the tool backend does, so the result is
deterministic (rule 7.6; Adhi's point 4).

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
| abstain (missing) | No anomaly claim with a signal on the root cause; or a claimed signal lacks a usable baseline or points, or its onset is cut off, and no other claimed signal shows an onset |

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
| abstain (missing) | either onset can't be found, or a signal on either side has a cut-off onset; each missing item is named |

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

**Run 3** (2026-11-11, after the PR #15 review fixes; same window as run 2; no value changed):

| Fixture | Check 2 | Check 3 |
|---|---|---|
| `correct` | **pass** (unchanged) | **abstain** (was fail): the symptom's `istio-latency-99` onset is cut off at window start |
| `wrong_service` | **fail** (unchanged) | **abstain** (unchanged): root cause `data present, no onset (negative finding)`, and the symptom onset is cut off |
| `nonexistent_evidence` | pass (unchanged) | abstain (same as `correct`) |

**How this change came about, stated plainly.** The cut-off rule is candidate fix (a) of the two
noted after re2-tt-004 (open point 2 below). It is adopted now, before task 2.9, because Adhi raised
the same logic independently in his PR #15 review (point 3): a run that is already under way when
the window opens is not an observed onset. It is a logic rule with no tuned value, and it turns check 3
on the correct `re2-tt-004` diagnosis from fail into abstain. Since the problem was first seen on
this case, the result on it is not an independent test of the rule; that needs other dev cases
(task 2.9). Candidate (b), distinct-value persistence, is **implemented as an option but not chosen**
(2026-11-24, check 5 strengthening PR): `persistence_unit = "points" | "distinct_samples"` in the shared
detector; `[check2]` and `[check3]` (like checks 4, 5 and 7) leave `persistence_unit` unset (key absent), which means
the detector default `"points"`, so nothing changes until task 2.9 chooses (D5 rows). General hold times
across the store (Pavani's figures): medians 1–6 s, 90th percentiles 8–14 s, varying by system; the 5–6 s
above is what re2-tt-004's istio latency series showed.

## Open points

1. All definitions are DRAFT and all values provisional (team confirmation; task 2.9 tuning on dev).
2. **Check 3 fails the correct `re2-tt-004` diagnosis**, because the symptom's `istio-latency-99` is
   already elevated when the search window opens (see above; also after the `alert_ts - 15 s` start).
   **Frozen for this case (Rohit, 2026-11-11):** no more changes to `[onset]` or check 3 based on
   `re2-tt-004`. Candidate fixes: (a) ignore runs that start on the window's first point,
   **adopted 2026-11-11 as the cut-off rule** because Adhi raised it independently in review (see
   run 3 above; check 3 on this case is now abstain, not fail); (b) distinct-value persistence
   (count distinct values, not repeated samples), **still open, to be evaluated on dev at task 2.9**.
3. **Claimed signals only:** a correct diagnosis with no anomaly claim makes check 2 abstain.
4. **Symptom signal names** come from one Train Ticket case. Online Boutique and Sock Shop names were
   not inspected, and Sock Shop has no istio metrics at all (no traces); there, check 3 would abstain.
5. One case only. Multi-case runs wait for D4 and `load_reserved_case_ids()` (V4).
6. Check 4 uses this detector (`onset.load_signal` + `scan_signals`) for its every-hop-anomalous
   test, so all checks treat a run that is under way at the window start the same way (cut-off
   rule). Its earlier stand-in detector (PR #16) is deleted.
7. **Known bias (Sonika's review, point 2):** when the root cause is the symptom service, check 3 is
   not applicable (neutral abstain), so such a diagnosis can score at most 2 of 3 and always ranks
   below a 3-pass accept. Sonika is documenting it and taking it to the team.
8. **Known effect of the cut-off rule:** a case whose symptom is already elevated when the window
   opens can't get a check 3 pass or fail; it abstains (not_sure). How often this happens on dev
   is measured at task 2.9.
