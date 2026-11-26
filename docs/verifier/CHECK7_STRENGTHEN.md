# Check 7 strengthening: design note (task 2.2)

**Status:** design approved by Rohit on 2026-11-24 with the choices in §8, and built on
`rohit/check7-strengthen`. The PR into dev **stays open until G1a is recorded**. Check 7 is **not** in
`[checks]`. Sections 1–7 are the design note as written on 2026-11-23, before the OK.
**Rules this work follows:** dev cases only. `load_reserved_case_ids()` and `load_pilot_case_ids()`
are called first, and both sets are excluded until G1a is recorded. Labels are read only with
`load_dev_labels(cases=allowed)`, and only to see whether the check separates right from wrong root
causes. Every new or changed value is a provisional D5 row, to be tuned on dev with the #26 harness
at task 2.9 and frozen at M2. Check 7 does not join `[checks]`. The PR stays open (not merged) until
G1a is recorded, because any `verifier.toml` change alters the config hash. Sonika is to be told.

## 1. The weakness

On `re2-tt-004`, check 7 passes the `wrong_service` fixture (`ts-route-service`). Its metrics family
shows an `istio-latency-50` onset and its spans family a `span_latency_us` onset, because during the
fault latency rises on many services. Check 7 asks only whether at least 2 families show an onset on
the named service. It never asks whether the onset belongs to *this* service more than to others.

## 2. Measurement

**Method (read-only, free, no model calls).** I took every dev case in the local store, then removed
the reserved and pilot cases (helpers first, then `tuning.guard_cases`). That left **22 of 61 dev
cases**: RE2-OB 4, RE2-SS 7, RE2-TT 7, RE3-OB 1, RE3-TT 3. For each case I ran check 7's pure core
(`check7()`, with the current `[onset]`/`[check7]`) for **every valid service**
(`valid_services_by_case`): 22 correct and 818 wrong (case, service) pairs. The diagnosis was
claim-free (`root_cause.service` only), so `root_cause_claimed_signals` adds nothing here (limitation,
§6). "Random wrong valid service" is averaged exactly over all wrong services of each case, then over
cases. That needs no seed. The scratch scripts are not committed (see §7).

**Result, current check 7:**

| | correct root cause | wrong valid service |
|---|---|---|
| pass (2+ families support) | **11 / 22 (50%)** | **64 / 818**; random-wrong pass rate **10.9%** (mean per case); a wrong service passes in 13 of 22 cases |
| abstain | 11 | 705 |
| fail | 0 | 49 |

By system: TT 9/10 correct pass, random-wrong 7%. OB 2/5 correct, random-wrong **34%** (11 services,
so the frontend and its callers move together). SS 0/7: no spans and logs quiet, so check 7 always
abstains on Sock Shop roots. "2+ families support" and "pass" give the same numbers here
(no unknown family changed a status).

**What the families are.** In 10 of 11 correct passes and 52 of 64 wrong passes, the two families are
an **istio latency metric plus `span_latency_us`**. Both come from the same requests (istio's sidecar
latency and the span durations), so in practice the "second source" is the same signal measured twice.
The logs family supports the correct root cause in 1 of 22 cases.

**The detector's persistence issue (check 2's finding) affects check 7 too**, since check 7 uses the
same `[onset]` detector (`persistence_points = 5`):
- metrics: every one of the 292 supporting runs spans **4 s**. In **167** of them all 5 points carry
  **one** value and in 98 two, so a "run of 5" is one or two real istio samples, as check 2 found.
- spans: each span is a point. In **67 of 80** supporting runs, the 5 anomalous spans fall within
  **< 1 s**, which is likely one slow request's spans. This is the same issue in a different form.
- logs: 10 s rate bins (`RATE_BIN_S`), so 5 points are at least 40 s. Most supporting runs are
  zero-count bins (the service stopped logging).

## 3. The #41 follow-up (Sonika, non-blocking)

A family whose source the case has (`cases.has_*`) but which has no baselined series for the service
in the window (`no_data` in `check7()`) is listed as missing only on the "fewer than `min_families`"
abstain. On pass, `one_supporting` abstain and fail it is skipped silently. So a fail with two quiet
families gets the `root-cause onset ...` (M2) item although a third family had no data.

Measured: **15 of the 49 fails** (all on wrong services) have such a family. So do 26 passes and 69
one-family abstains.

- **(b) Recommended:** list `a baselined <family> series for X in W` as missing on every status.
  The existing rule (the root-cause prefix only on a fail with nothing missing) then drops the M2
  prefix on those 15 fails automatically. **No status changes**: they stay fail (two families really
  were judged and quiet). Only `missing_evidence` text changes. Routing is unchanged, because the
  router reads missing evidence only on abstain, and one-family abstains already list items.
- (a) Alternative: also turn those fails into abstain. This costs **15 of 49 correct rejections** of
  wrong services and gains nothing on correct root causes (no correct root cause ever fails).
  Not recommended.

## 4. Candidate fixes and expected effect (only stored evidence; values illustrative, not chosen)

Each rule is applied on top of the current pass. The numbers show separation only, at a few
example values; **none of these values is proposed as the setting**. Any chosen value becomes a
provisional D5 row tuned at 2.9. n = 22 cases and 11 correct passes, so every difference here is
within a wide interval.

| Rule | correct pass /22 | wrong passes | random-wrong rate | re2-tt-004: root / wrong fixture |
|---|---:|---:|---:|---|
| **R0** current | 11 | 64 | 10.9% | pass / pass |
| **R1** temporal coherence: the 2 families' onsets within Δ (Δ = 15 / 30 / 60 s) | 2 / 5 / 6 | 12 / 22 / 31 | 2.4 / 5.4 / 7.5% | pass / pass (Δ 30) |
| **R2** no onset before alert_ts counts (approximate: an upper bound on removals) | 11 | 48 | 7.5% | pass / pass |
| **R3** first supporting onset no later than the symptom service's | 8 | 33 | 4.6% | pass / pass |
| **R4a** families agree on signal kind (latency, error, volume) | 11 | 56 | 8.4% | pass / pass |
| **R4b** independence: istio latency + span latency count as **one** source | **1** | 14 | 3.7% | fail / fail |
| **R5** onset specificity: rank of the service's 2nd-family onset among the case's passing services ≤ k (k = 1 / 2 / 3) | 2 / 8 / 10 | 15 / 21 / 30 | 3.7 / 4.9 / 7.1% | k=2: **not pass / pass** |
| **R6** magnitude specificity: rank of the metrics family's anomalous fraction after alert_ts among all valid services ≤ k (k = 1 / 3 / 5) | 3 / 6 / 9 | 7 / 15 / 26 | 2.4 / 4.9 / 7.6% | k=3: **pass / not pass** (rank 2 vs 18) |
| R6b same, spans family (k = 1 / 3 / 5) | 3 / 5 / 9 | 7 / 14 / 19 | 2.4 / 5.6 / 6.3% | k=3: not pass / not pass (5 vs 22) |
| **R7** persistence on real samples (metrics: repeated values collapsed; spans: 5 distinct traces) | 6 | 32 | 8.7% | not pass / not pass |
| R3 + R5 (k=2) | 6 | 15 | 3.0% | not pass / pass |
| **R5 (k=2) or R6 (k=3)** | **11** | 27 | **6.5%** | pass / pass (R5 lets the wrong fixture through) |

Reading:
- **Specificity works best (R5, R6).** "R5 or R6" keeps all 11 correct passes and cuts the
  random-wrong pass rate from 10.9% to 6.5%. R6 alone is the only rule that separates the
  `re2-tt-004` pair. On Sock Shop the root cause has the top metrics magnitude in 5 of 7 cases, but
  check 7 abstains there anyway (no spans). Ranks depend on the service count (TT 68, OB 11, SS 15),
  so k might better be a fraction of the case's valid services. That's for you to decide.
- **R1 (time closeness)** lowers correct and wrong passes about equally. It's not worth it alone.
- **R3 (before the symptom)** has a good ratio on TT but costs 3 correct passes. The OB symptom
  service (frontend) often has an onset in the −15 s margin, before the injection, which looks like
  noise. RE3-TT symptom services show no onset at all.
- **R4a** changes almost nothing, since nearly every pass is latency + latency. **R4b** is the honest
  form of "independent second source" (Q6). On this data it leaves check 7 nearly unable to pass
  (1/22). If the team holds to independence, that's a negative finding about check 7 on RCAEval,
  not a tuning problem.
- **R7**, fixing persistence in check 7 alone, *lowers* separation: it removes more correct passes
  (11 → 6) than wrong ones (10.9% → 8.7%). The issue is real, but it lives in the shared `[onset]`
  detector (checks 2, 3, 4, 7, `baro_onset`). It should be fixed once there, with check 2's decision
  at task 2.9, not inside check 7.

## 5. Proposal (for your OK)

1. **#41 follow-up, option (b).** Code and tests in `check7.py` only, wording only, no status change.
   Sonika reviews the wording again.
2. **Add a specificity condition to pass:** at least `min_families` families support **and** the
   service is specific. Specific means its 2nd-family onset is among the earliest in the case (R5)
   **or** its metrics anomalous fraction is among the largest (R6). This is computed by running the
   same family scan on every valid service of the case (store only, deterministic, replayable;
   `evidence_ids_used` cites the compared baseline rows). New `[check7]` keys, each a provisional D5
   row: `specificity` (behaviour: `"off"`, `"onset_rank"`, `"magnitude_rank"`, `"either"`), the two
   ranks or fractions (numbers; you pick the starting values, or they stay unset until 2.9), and
   `not_specific` (behaviour: `"abstain"` recommended, since a non-specific pass is "no
   confirmation", not a contradiction). Expected on these 22 cases: correct passes about unchanged,
   random-wrong passes down by about 40%, and `re2-tt-004` separated only if R6 is on.
3. **Not proposed:** R1, R3 and R4a (no gain, or a cost on correct passes). R7 goes to the shared
   detector at 2.9.
4. **Raise with the team (Q6):** R4b, i.e. whether istio latency and span latency are one source.

## 6. Limitations

- **22 cases, 11 correct passes.** These are separation signs, not estimates. No CIs are computed,
  and the #26 harness does that at 2.9.
- The diagnoses are claim-free. Real agent diagnoses add claimed signals to the metrics family,
  which can raise passes for both right and wrong root causes.
- R2 is approximate: only each family's first onset was recorded.
- The R6 fraction is measured on points from alert_ts to window end, for the most-anomalous signal
  per family. That's one possible definition among several.
- Reserved and pilot cases are excluded (39 of the 61 dev cases in the store), so the measured set is
  small and differs in mix from the full dev split.

## 7. Next, after your OK

A committed `scripts/check7_separation.py` built like `scripts/onset_counts.py` (both loaders first,
`guard_cases`, counts only), the code for items 1 and 2 with tests, D5 rows, a PR into dev **marked
do-not-merge until G1a is recorded**, and a note to Sonika about the config-hash change.

## 8. Decisions (Rohit, 2026-11-24) and what was built

| Decision | As built |
|---|---|
| #41 follow-up, option (b) | `judge_families()` lists `a baselined <family> series for X in W` on every status. No status changes. A fail that lists it is no longer root-cause side (M2), since the M2 item needs nothing missing. |
| Specificity, scaled by the case's valid services | A would-be pass must be specific to X. X's onset rank (when its `min_families`-th family confirms) and/or its metrics magnitude rank (largest anomalous share from `alert_ts` to the window end) must be at most `ceil(fraction × n_valid)`. Valid services come from the store's `valid_services` view minus `[baro.valid_services] exclude` (the pinned D-7 rule). Every service, X included, is profiled claim-free on the same signals. Code: `profile()`, `ranks()`, `rank_limit()`, `specificity()`, `case_peers()` in `check7.py`. |
| All new values unset (`[NEEDS]`): **unset = off, current behaviour** (Rohit, 2026-11-24, revised) | `specificity_rule`, `specificity_onset_fraction`, `specificity_magnitude_fraction` and `not_specific` are **absent** from `[check7]` (written as comments), the same convention as #78's `persistence_unit` and #77's check 4 keys. **Unset means the condition is OFF:** check 7 passes exactly as it did before specificity existed (same status, reason, evidence and missing evidence), and peers are not read. Specificity stays off (unset) this term per D15; checks 4 and 7 run untuned with guards off in the secondary variant through M2. A half-set configuration (a rule without the keys it needs, or values without a rule) is refused at load. Each key is a D5 row with the value `unset`, recorded as "unset ([NEEDS]) = specificity off = current behaviour". *Superseded first version (2026-11-24):* an unset key made a would-be pass raise `Check7ConfigError`. |
| Persistence not changed in check 7 | It belongs in the shared `[onset]` detector, decided with check 2 at task 2.9 (§2, §4 R7). **Update 2026-11-24:** #78 (`rohit/check5-strengthen`) adds that shared setting, `persistence_unit`, to `onset.py` and to `[check2]`–`[check7]` (all unset, meaning the detector default `"points"`). This branch is based on #78 and reuses `[check7] persistence_unit` in `check7()`, in the peer profiles (`profile()`) and in the script. It adds no persistence key of its own. With `"points"`, the measured numbers are unchanged. |
| Measurement script committed | `scripts/check7_separation.py`: reserved and pilot loaders first, `guard_cases`, labels via `load_dev_labels(cases=...)` after all store reads, counts only. It reproduces §2 and §3 exactly (11/22, 10.9%, 15 of 49 fails, same persistence shape) and prints specificity ranks as fractions of valid services for 2.9. |
| Not in `[checks]`; PR held until G1a; Sonika told | As stated in the PR. |

**Config hash.** The specificity keys are absent, so this branch's parsed `verifier.toml` and its hash
equal #78's and dev's (`bc5ad633…`, #78 at `336cdb3`). `verifier_pilot.toml` is #78's file unchanged, frozen
at `0e7d95f3…` (the hash D12 and the Gate 1 record cite), and no fixture is stale. No config hash moves on
this branch. The hash changes only when the values are set. While they're unset, check 7's outcomes are
the same as before (the #41 (b) wording aside). Check 7 isn't in any `[checks]` arm, so no verdict changes.

**One unset convention:** like #78's `persistence_unit` and #77's check 4 keys, an unset key is absent,
its D5 row says `unset`, and unset means the no-change default. For specificity, that default is "off".

**For Sonika (failure-mode coding):**
- A not-specific outcome adds one item, `an onset specific to X (...): not specific`. It has no
  negative-finding mark, so `classify_missing` counts it as a gap.
- The quiet-families item on that outcome still says `besides the onset in [...]`, so `m6_candidate`
  would read it as single-source.

Both are recorded in `tests/test_negative_findings_classify.py`. Neither can happen while specificity is
off (unset). It stays off (unset) this term per D15; checks 4 and 7 run untuned with guards off in the
secondary variant through M2.

**Open for the team (Q6):** whether istio latency and span latency count as one source (§4 R4b).
