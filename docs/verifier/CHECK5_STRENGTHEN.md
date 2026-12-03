# Check 5 strengthening: design note (task 2.2, pre-G1a)

Owner: Rohit. Branch: `rohit/check5-strengthen` (from `origin/dev`). Design 2026-11-24; built the same day after
Rohit's decisions (section 8).
**Status: built on the branch; the PR stays open, not merged, until G1a is recorded** (any `verifier.toml`
change alters the config hash). Check 5 is not in any `[checks]` arm.

Context: [CHECK5.md](CHECK5.md) (current check), [configs/fault_signatures.toml](../../configs/fault_signatures.toml),
D5 (provisional values; open behaviour choices for check 5), D6 (reserved and pilot lists).
Open issues this note answers: (a) K is BARO's input; (b) K series with no baseline; (c) f1–f5 share
one signature; (d) the agent's `fault_signature` claims aren't checked.

## 1. What was measured, and on what

- **Cases.** Dev cases in my local store (61, the sweep cases plus `re2-tt-004`), minus
  `load_reserved_case_ids()` and `load_pilot_case_ids()` (both called first; the script raises if any
  overlap remains): **22 cases**. 18 RE2, 4 RE3. OB 5, SS 7, TT 10.
  Fault types: cpu 5, mem 3, disk 1, socket 2, delay 3, loss 4, f1 3, f4 1. **No f2, f3 or f5.**
  Pavani's full store has about 80 such cases (D5, #60). These numbers are from 22.
- **Labels** only through `load_dev_labels(cases=<the 22>)`, used only to say which (service, fault
  type) is correct. No reserved or pilot case was opened, scored or looked at.
- **Detector.** The shared `[onset]` detector, unchanged (robust z / band / constant, 5 points,
  window `[alert_ts − 15 s, alert_ts + 600 s]`, cut-off rule), direction `up`, as check 5 runs today.
- **Three diagnosis kinds** per case, scored with check 5's rule (any onset → pass; else any missing
  baseline, missing points or cut-off → abstain; else fail):
  - *correct*: true root cause, true fault type (22);
  - *wrong fault type*: true root cause, each other fault type of the same dataset whose signature
    differs (90). Same-signature pairs are counted apart (f1–f5: 16);
  - *wrong service*: each other valid service of the case, true fault type (818 pairs; TT cases have
    67 other services each, so TT dominates the pooled count; per-case counts are in the scratch output).
- **Nothing was tuned.** No threshold was chosen from these numbers. The M alternative set (`M_ALT`,
  section 3) was written from metric names in the script before its first run.
- Script: `python scripts/check5_measure.py --runs data/runs` reproduces every number here (reserved and
  pilot guards built in, fail closed; guard tests in `tests/test_check5_measure.py`). It first ran as scratch
  scripts on 2026-11-23; the committed script gives the same numbers.

Caveats: 22 cases; `re2-tt-004` (the only disk case) was inspected before; wrong-service pairs within
a case aren't independent; the agent runs in section 6 repeat cases across models.

## 2. Finding 1: K is an exact copy of eight M series

On all 22 cases, **every K series equals one M series at every point** (same entity, same timestamps,
same values):

| K (`simple_metrics`) | M (`metrics`) it copies |
|---|---|
| `cpu` | `container-cpu-usage-seconds-total` |
| `mem` | `container-memory-usage-bytes` |
| `diskio` | `container-blkio-device-usage-total` |
| `socket` | `container-sockets` |
| `latency-50`, `latency-90` | `istio-latency-50`, `istio-latency-90` |
| `error` | `istio-error-total` |
| `workload` | `istio-request-total` |

(Some all-zero or constant M series also match by coincidence; the table lists the one that matches on
every series.) Check 5 run on these M names with M baselines gives **identical** pass/fail/abstain on
every diagnosis above. So **switching check 5 from K to M by name changes nothing**: BARO would still
rank the very numbers check 5 reads. Independence from BARO's input is only possible with *different*
M series, and those are physically related (e.g. `cpu-user-seconds` is part of `cpu-usage-seconds`).

## 3. Results: K vs M

`K` = today's library. `M_ALT` = M series that K does not copy:
cpu → `container-cpu-user-seconds-total`, `container-cpu-system-seconds-total`;
mem → `container-memory-working-set-bytes`, `container-memory-rss`;
disk → `container-fs-writes-bytes-total`, `container-fs-writes-total`;
delay → `istio-latency-95`, `istio-latency-99`;
loss → `container-network-transmit-packets-dropped-total`, `istio-latency-99`;
socket → none (no M series other than `container-sockets` names sockets);
f1–f5 → `span_error_rate` (S), `log_rate` (L), the trusted signals check 7 uses.
`dedup` = the same detector with `persistence_unit = "distinct_samples"`: repeated consecutive values
collapsed into one sample first (section 4).

| Variant | Correct P / F / A (n=22) | Wrong fault type P / F / A (n=90) | Wrong service P / F / A (n=818) |
|---|---|---|---|
| K | **15** / 2 / 5 | 53 / 19 / 18 | 78 / 332 / 408 |
| K, dedup | 14 / 3 / 5 | 42 / 31 / 17 | **43** / 372 / 403 |
| M_ALT | 16 / 4 / 2 | 48 / 16 / 26 | 112 / 231 / 475 |
| M_ALT, dedup | 16 / 4 / 2 | 48 / 18 / 24 | 92 / 256 / 470 |
| K + M_ALT (either) | 18 / 0 / 4 | 63 / 16 / 11 | 133 / 285 / 400 |

Correct diagnoses by fault type (P / F / A):

| Fault (n) | K | K, dedup | M_ALT |
|---|---|---|---|
| cpu (5) | 5/0/0 | 5/0/0 | 5/0/0 |
| mem (3) | 3/0/0 | 3/0/0 | 3/0/0 |
| disk (1) | 1/0/0 | 1/0/0 | 1/0/0 |
| socket (2) | 2/0/0 | 2/0/0 | 0/0/2 (no signal) |
| delay (3) | 3/0/0 | 3/0/0 | 3/0/0 |
| loss (4) | 1/2/1 | 0/3/1 | 4/0/0 (all via `istio-latency-99`, delay's signal too) |
| f1 (3) | 0/0/3 | 0/0/3 | 0/3/0 |
| f4 (1) | 0/0/1 | 0/0/1 | 0/1/0 |

By system (K): OB 4/0/1, SS 7/0/0, TT 4/2/4 correct. TT holds all four loss-and-RE3 problems.

**Wrong fault type, K, true root cause (rows: true type; columns: claimed type):**

| true \ claimed | cpu | mem | disk | socket | delay | loss |
|---|---|---|---|---|---|---|
| cpu (5) | – | P5 | P1 F1 A3 | P5 | P5 | A5 |
| mem (3) | P3 | – | F2 A1 | P3 | P3 | P1 A2 |
| disk (1) | P1 | P1 | – | F1 | P1 | F1 |
| socket (2) | P2 | P2 | P1 F1 | – | P2 | F1 A1 |
| delay (3) | P2 F1 | P2 F1 | F3 | P2 F1 | – | A3 |
| loss (4) | P1 F3 | P2 F1 A1 | P2 F1 A1 | P2 F1 A1 | P4 | – |

**What this says, plainly:** check 5 passes **about half or more of wrong fault types on the right
service in every variant** (42–63 of 90). A cpu fault also lifts mem, socket and latency on that
service, so claiming mem, socket or delay there passes. Check 5 today is mostly "this service shows
an anomaly in some resource metric", which is close to what check 2 already tests. Its fault-type
discrimination comes mainly from loss and disk, which often fail or abstain.

## 4. The repeated-sample effect (asked: same detector? affected?)

**Yes, same detector (`[onset]` through `scan_signals`), and check 5 is affected more than check 2.**
All series are stored at 1 s points, but a value is held for several seconds. **Hold times (Pavani's
figures): medians 1–6 s, 90th percentiles 8–14 s, varying by system.** (An earlier draft of this note
quoted "~15 s" and my own mean run lengths; both are replaced by Pavani's figures.) So a run of 5
one-second points can be a single real sample, and some series (sockets, errors, some disk) change
only rarely.

Distinct values inside the 5-point onset run, all onsets on all services (K):

| K metric | onsets | from one held value | share |
|---|---|---|---|
| mem | 354 | 354 | 100% |
| socket | 100 | 100 | 100% |
| cpu | 191 | 154 | 81% |
| diskio | 43 | 32 | 74% |
| latency-90 | 152 | 89 | 59% |
| error | 11 | 9 | 82% |

So for mem and socket, **one changed sample is an onset**. Collapsing repeats before counting
persistence (the `dedup` rows) cuts wrong-service passes from 78 to 43 (socket 16 → 0, mem 21 → 12,
cpu 13 → 7) and wrong-fault-type passes from 53 to 42, and loses one correct pass (`re2-ss-063`,
loss via `error`, a single held value). Correct mem cases still pass after dedup: their elevation is
real over several samples.

## 5. Proposals

### (a) K or M

**Recommendation: keep the K series (option B), add distinct-sample persistence for check 5, and
state in CHECK5.md that check 5 is not independent of BARO's input.**

- Renaming to M does nothing (section 2). Moving to BARO-disjoint M series (option A, `M_ALT`) buys
  independence in name only: the series are components or close relatives of K's, and it separates
  worse (wrong-service passes 112 vs 78; 92 vs 43 with dedup), has no socket signal, and makes loss
  pass only through a delay signal.
- What G1a needs is a verifier whose *decisions* differ usefully from the BARO filter. That will be
  measured on the reserved groups, not argued from inputs. I'd record the shared input as a known
  limitation rather than switch series.
- If you prefer A for the independence argument, the table above is its cost.

### Persistence (new behaviour choice)

*Proposed:* a check-5-only `persistence_unit`. *Decided by Rohit (section 8):* in the **shared detector**
instead. `persistence_unit = "points" | "distinct_samples"` in `onset.py`; detector default `"points"`.
*Added 2026-11-26 (task 2.9):* a third unit, `"samples_or_duration"` (N distinct samples, or continuously anomalous
for T = the check's `persistence_duration_s` seconds), for series that jump to a level and hold it; see
[TUNING_2_9_PLAN.md](TUNING_2_9_PLAN.md) section 3. T is unset (`[NEEDS]`) in every check.
Every check that uses the detector (2, 3, 4, 5, 7) has its own optional `persistence_unit`, all unset (key absent; D5 value `unset`)
(not chosen), which means the default `"points"`: no verdict changes today. Chosen at task 2.9 for the
checks together; provisional D5 rows. The `baro_onset` rule (D5) has no setting and stays on `"points"`.

### (b) K series with no baseline: count as zero?

**Recommendation: no; keep abstain.** On the 22 cases, every root-cause K series without a baseline
(K `error` on `re2-tt-077`, `re3-ob-026`, `re3-tt-005`, `re3-tt-030`) also has **no points in the
window**. So "missing baseline = 0" changes no correct diagnosis (they still abstain for no points)
and moves 8 of 818 wrong-service pairs from abstain to fail. The stronger "missing series = zero"
would turn **5 of 22 correct diagnoses** (those four plus `re3-tt-008`, which has a baseline but no
points) from abstain into **fail**: false rejections. I'd close the D5 open choice as "abstain".

### (c) Can f1–f5 be told apart from stored evidence?

**No, not from what I could measure.** Only f1 (3) and f4 (1) are in the allowed set; f2, f3 and f5
can't be measured here at all. On all four RE3 root causes: K `error` has no baseline or no points
(abstain); trusted `span_error_rate` and `log_rate` show no onset; and cpu, mem, socket and istio
latency (50/90/95/99) all show onsets, **the same pattern for f1 and f4**. The stack traces RCAEval
points to are in `logs.message`, `template` and `error`, which the store tags **untrusted**, so a
signature on them would be a poisoning surface and isn't allowed by the trust rules.

Consequences: check 5 can verify neither "which f" nor "code-level vs resource" (an agent claiming
cpu, mem or delay on these RE3 root causes passes). Proposal: keep the f1–f5 entries as they are
(they abstain, so the router gives not_sure), and say in CHECK5.md that check 5 can't verify RE3
code-level fault types. Changing them to not-applicable (neutral) would raise coverage but needs a
team decision, since it lets the other checks accept RE3 diagnoses without any fault-type evidence.

### (d) Check the agent's `fault_signature` claims?

On the 22 cases there are 58 agent runs with a diagnosis (3 local models, repeated cases); 32 carry
34 `fault_signature` claims, 27 of them naming a `signal`. **None of the 27 comes from a diagnosis
with the right root cause and fault type.** Checking the named signal on the named service with the
same detector: 19 show an onset (17 of them on wrong-root-cause diagnoses), 5 are quiet (all on
wrong-root-cause diagnoses), 3 lack a baseline or data. 12 of 27 name a signal that is in neither the claimed fault type's K
signature (as its M name) nor its M_ALT set (e.g. "high CPU indicates a delay"). *(An earlier draft
said 18; the measurement gives 12.)*

**Recommendation: yes, a narrow sub-rule.** A `fault_signature` claim with a `signal` fails check 5
when that signal has a baseline and data on the claimed service and shows **no** onset (a false
claim about stored evidence); a claim that can't be judged is listed as missing evidence without
changing the status by itself (so a pass stays a pass); claims without `signal` are not judged. On these runs it would reject 5 claims, all on wrong diagnoses. Behaviour key
`[check5] verify_claims = true`, a provisional D5 row. I would **not** add a coherence rule ("the
signal must belong to the claimed type's signature"): section 3 shows the library is too weak to
judge that. Overlap: check 2 already reads anomaly claims' signals; this covers the other claim type.
No schema change is needed (`signal` is already optional on `fault_signature` claims).

### Library entries

**Every entry stays `source = "hypothesis"`.** cpu, mem, delay and socket pass all their correct
cases (n = 5, 3, 3, 2) but don't separate fault types (section 3), and 22 cases are too few to call
any entry validated. loss (`error`) passes 1 of 4 correct cases and f1–f5 0 of 4; the measurement
argues against them as signatures rather than for them. No entry is changed in this step.

## 6. What the PR contains

1. `onset.py`: `persistence_unit` (shared detector, default `"points"`); checks 2, 3, 4, 5, 7 each read
   their own optional setting, all unset (absent = "points"). `check5.py`: the claim rule (`verify_claims`). Hidden-fault test
   (task 4.2): a refuted claim is expected to be unchanged when its type is removed. Tests:
   `tests/test_persistence_unit.py`, `tests/test_check5.py`, `tests/test_hidden_fault.py`.
2. `configs/verifier.toml` only. `configs/verifier_pilot.toml` stays exactly dev's version, frozen at config
   hash `0e7d95f3…` (Sonika, 2026-11-25; the pilot check now verifies that hash); every new key is optional
   (absent = off / current behaviour), so it still loads. `verifier.toml` too gets no new key (all unset, so its
   hash stays dev's `bc5ad633…`): the five `persistence_unit`
   keys and `[check5] verify_claims = true`; D5 rows in the same PR; `python
   scripts/check_provisional_values.py` passes. Fixture config hashes regenerated.
3. CHECK5.md: K = M mapping, BARO-shared input stated as a limitation, f1–f5 limitation, zero-baseline
   answer, claim rule.
4. Not added to the `[checks]` arm. **The PR stays open, not merged, until G1a is recorded**, because
   any `verifier.toml` change alters the config hash. The PR says so, and I flag it to Sonika.
5. `scripts/check5_measure.py`, guarded (reserved and pilot loaders first, `guard_cases`, labels only for
   the run list).

## 7. Questions for Rohit (answered in section 8)

1. Option B (keep K, add distinct-sample persistence) or option A (BARO-disjoint M series)?
2. Close the zero-baseline choice as "abstain" (proposal to the team for D5)?
3. f1–f5: keep abstaining (my default), or propose not-applicable to the team?
4. Add the claim sub-rule (`verify_claims`)?
5. Commit the measurement scripts?

## 8. Decisions (Rohit, 2026-11-24)

- **(a)** Keep the K series. Check 5 shares BARO's input (K equals M point for point), stated in CHECK5.md and
  `check5.py`; relevant for G1a. `persistence_unit` goes in the **shared** detector, default `"points"`;
  each check's setting stays unset, i.e. absent from the config (provisional D5 rows, value `unset`; unset = current behaviour, the same rule as #76 and #77), chosen with checks 2 and 7 at task 2.9.
- **(b)** Keep abstain on zero or missing baselines.
- **(c)** Keep the f1–f5 entries; document that check 5 can't tell them apart from trusted evidence (the
  stack traces are in untrusted fields).
- **(d)** Add the narrow fault_signature claim rule, `[check5] verify_claims`, a provisional D5 row. *Changed
  2026-11-25 (Sonika's #78 review):* the key is optional and **unset** (absent = off), like `persistence_unit`, so
  neither `verifier.toml`'s hash (`bc5ad633…`, dev's) nor the frozen pilot's (`0e7d95f3…`) moves.
- Library entries stay `source = "hypothesis"`. The measurement scripts are committed as one guarded script.
- Hold times: Pavani's figures (section 4), not "~15 s".
- Check 5 joins the main arm (checks 1, 2, 3, 5) under D15 (5), in PR #92; G1a is recorded (#81 merged), so the PR is no longer held.
