# Check 4 strengthening: design note (DRAFT, for Rohit's OK; no code yet)

Branch `rohit/check4-strengthen` (from origin/dev `627b5ab`). Task 2.1 follow-up; rule G1a says
"strengthen checks 4, 5 and 7 first" if the pilot agrees ≥ 90 %. G1a is **not recorded yet**, so
nothing here changes `configs/verifier.toml`, the `[checks]` arm, or any code. Written 2026-11-23.

## 1. Rules followed for the measurement

- Cases: `dev_case_ids()` minus `load_reserved_case_ids()` (32, D6) minus `load_pilot_case_ids()`
  (32), both hash-checked; 80 allowed. Asserted no overlap before reading anything.
- Only **22** of those 80 are in the store (the store holds the 61 sweep cases), and **15** have
  traces: RE2-TT 7, RE3-TT 3, RE2-OB 4, RE3-OB 1. Sock Shop (7) is not applicable (no traces).
  Full ingestion (1.1, Pavani) would give more; I did not ingest anything.
- Labels: `load_dev_labels(cases=<those 15>)`, used only to build the correct diagnosis and the
  wrong ones. No model calls. Store read-only. Script and raw output are in the session scratchpad,
  not committed (they are a one-off measurement, not a harness).
- Diagnoses: for the labelled root cause and for **every** other valid service
  (`valid_services_by_case`), one full `propagation_path` claim along the **shortest directed call
  path** to the symptom service (the path most favourable to the diagnosis). Judged with the pure
  `check4()` core and `hop_onset()`, exactly as `run_check4` does, with the current provisional
  `[check4]` and `[onset]` values. No claimed anomaly signals (so `root_cause_claimed_signals` adds
  nothing here).

**Caveat:** 15 cases, 5 systems×datasets, 12 judgeable. This is a description of the weakness, not
a rate for the study. Task 3.4 measures it on held-out data. These 15 cases have now been looked at
for these proposals; when task 2.9 tunes any new value with the #26 harness, that should be noted.

## 2. Measured weakness

| | Cases | Result |
|---|---|---|
| Correct root cause | 15 | **pass 12**, abstain 3 (all RE3-TT, see §3), fail 0 |
| Wrong services with a directed path to the symptom | 12 cases where the correct one passes | **151 / 207 pass (73 %)**; per case 46 %–100 % (OB 3–5 of 5; RE2-TT 12–23 of 26) |
| All wrong valid services (incl. those with no path: mongo DBs etc., which fail on the edge rule) | same 12 | 151 / 507 pass (30 %) |
| One seeded random wrong service per case | same 12 | 4 pass, 7 no path (fail), 1 fail |

**So in 12 / 12 judgeable cases, the correct root and at least 3 wrong services both pass.** Why:

1. **Every correct path is one hop** `[root, symptom]`. All 15 roots are called directly by the
   symptom service (TT: one of ts-ui-dashboard's 14–16 `entry_call` edges; OB: one of frontend's 4
   `call` edges). So the edge rule only asks "is the claimed root an entry service?", which 14–16 TT
   and 4 OB services are.
2. **Almost everything is anomalous.** Share of judged services (`anomalous` + `normal`) with an
   onset on latency/error: 0.83–1.00 in all 15 cases. "Every hop anomalous" is then nearly free.
3. **The root is rarely first.** Rank of the root's onset among anomalous services (0 = earliest),
   in the 12 pass cases: 1, 2, 0, 1, 9, 1, 14, 5, 7, 4, 3, 1.

## 3. RE3 Train Ticket and ts-ui-dashboard (question 3)

- `call_graph` **does** have caller edges from ts-ui-dashboard in RE3-TT: 14–15 `entry_call` edges
  with `src = ts-ui-dashboard` (trust `derived`), while it has 0 spans. So the last hop does **not**
  fail on the edge rule.
- But ts-ui-dashboard has **no istio metrics and no baseline rows** in RE3-TT (0 points for all five
  `hop_signals`). Its hop is `no_data`, so **every full path ending at it abstains**: correct 3/3
  abstain; wrong 75 abstain, 3 fail (a middle hop `normal` in re3-tt-030), 0 pass. Check 4 can never
  pass on RE3-TT today. This is Pavani's no-sidecar point, from the symptom side.
- Options (decision for you): (a) keep abstaining (honest, costs coverage on RE3-TT); (b) don't
  require an onset on the symptom endpoint (check 3 already judges the symptom), judging only the
  hops before it. (b) on its own would make RE3-TT behave like RE2-TT, i.e. vacuous, so it only makes
  sense together with a fix from §5.

## 4. The onset detector issue from check 2 (it applies here)

Check 4 uses the same detector (`hop_onset` → `onset.scan_signals`, `persistence_points = 5`). The
istio series are stored at 1 s; consecutive identical values run for a median of 1–6 points (p90
9–14) on the four cases inspected. Of the **245 hop onsets** found above, **141 (58 %)** are a run
of 5 identical values, i.e. one underlying sample; 79 have 2 distinct values. So check 4 is affected
as much as check 2. The fix belongs in `onset.py` (distinct-value persistence, open for 2.9) and would
change checks 2, 3, 4, 5 and 7 together, so I propose it as a separate change, not part of check 4.
It would make fewer services anomalous, which may help the vacuous-path problem a little; not measured.

## 5. Proposed fixes (stored evidence only) and their measured effect

Measured on the 12 judgeable cases, on the currently passing diagnoses (12 correct, 151 wrong). The
margin is shown at 0 s and at 15 s (check 2's existing provisional `clock_skew_margin_s`) only as a
sensitivity; **no value is chosen here**. Any new value becomes a provisional D5 row, tuned with the
#26 harness on dev, frozen at M2.

| Fix | Rule | Correct still pass | Wrong still pass |
|---|---|---|---|
| **A. Onset order along the path** | root onset ≤ each later hop's onset + margin | 15 s: 12/12; 0 s: 8/12 | 15 s: 70/151; 0 s: 54/151 |
| **B1. Root before off-path neighbours** | root onset ≤ every anomalous call-graph neighbour of the root not on the path + margin | 15 s: 10/12; 0 s: 7/12 | 15 s: 80/151; 0 s: 66/151 |
| **B2. Root first overall** | root onset ≤ every anomalous off-path service + margin | 15 s: 7/12; 0 s: 4/12 | 15 s: 31/151; 0 s: 8/151 |
| B3. Root before the median off-path onset | root onset ≤ median off-path onset + margin | 11/12 both | 15 s: 89/151; 0 s: 78/151 |
| **C. Specificity: abstain when most services are anomalous** | abstain if the share of judged services anomalous > X | X < 0.83 abstains on all 15; nothing to separate | same |

Notes on each:

- **A** is, on these cases, **the same rule as check 2** (every path is `[root, symptom]`, and check
  2 compares the root's onset with the symptom's on the same signals and margin). It adds nothing
  here and only acts on paths of ≥ 3 hops, which no correct path in this sample has. Cheap to add for
  longer paths; it would not fix the vacuous finding.
- **B1** (your suggestion) removes about half the wrong passes but also 2–5 of 12 correct ones. In 26
  wrong and 2 correct passes the root has no anomalous off-path neighbour, so B1 is itself vacuous there.
- **B2** separates best (wrong passes 151 → 31 or 8) but costs 5–8 of 12 correct passes. It is
  essentially "the root's onset ranks first", which is close to what BARO does. **Risk for G1a:** it
  makes check 4 more BARO-like, which could raise OpsPilot–BARO agreement, the opposite of what
  strengthening is for. Flag to Sonika.
- **C** on its own turns check 4 into an abstain on every case we have (shares 0.83–1.00). Honest
  ("path check vacuous here") but gives no separation. Useful as a guard: abstain rather than pass
  when the path test can't discriminate, using an evidence-only share, not a label.
- **D. Edge-level hop anomaly (not measured).** Judge hop (a, b) on the **spans of that edge**
  (b calling a: latency/error onset on b→a spans) instead of b's whole-service latency. A service
  slowed by some other callee would not make this edge anomalous, so it is the most specific of the
  options and fits the plan's "every-hop-anomalous path, using caller/callee direction from spans".
  Costs: needs a per-edge span series loader (S table, Pavani's schema; read-only, no interface
  change if the columns are there; I'd confirm first), has no baselines today (would need
  baselines from the pre-alert window, computed in check 4 or asked from Pavani), and does not work
  for `entry_call` hops (ts-ui-dashboard has no spans), which is every TT hop here. So on this
  sample it would fall back to service level on the only hop there is.

## 6. Recommendation (for your OK)

1. **C as a guard + B1, behind config flags, both default off** in a PR that stays open until G1a is
   recorded: C keeps check 4 from **passing** when the evidence can't discriminate (pass → abstain,
   so the router says Not sure instead of Accept); B1 adds a direction-of-spread test that doesn't
   collapse into BARO's global ranking. Both use only stored evidence. New values (C's share
   threshold, B1's margin) become provisional D5 rows.
2. **A** included for ≥ 3-hop paths (no new value: reuse a margin key in `[check4]`, D5 row), noting
   it overlaps check 2 for 1-hop paths.
3. **Not B2** for now (G1a/BARO overlap), unless the team prefers separation over independence.
4. **D** as a follow-up only if Pavani confirms per-edge span data and the sample shows multi-hop
   paths with span-backed hops (RE2-OB has `call` edges, so it could be tested there).
5. RE3-TT symptom hop: decide (a) or (b) in §3.
6. Distinct-value persistence in `onset.py`: separate PR, all checks.

Open questions: is a path claim **required** (today: no full path → abstain; with C/B1, an agent
can still skip the path and get abstain, not fail); does Sonika agree check 4 changes go to the G1a
record as "strengthened", given the config-hash change.

## 7. What the PR will say (when coding is OK'd)

Not added to `[checks].opspilot`. Not to be merged until G1a is recorded: any `verifier.toml` change
alters the config hash that pilot and sweep verdict records carry. Flag to Sonika on the PR.
