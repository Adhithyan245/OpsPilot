# Failure-mode coding of wrong sweep runs (task 1.8, rule G1c)

Owner: Sonika. Codebook version **1** (`CODEBOOK_VERSION = 1`, unchanged). Calibration changed only wording, and so did the
five follow-ups added during Sonika's primary coding (§4, "Follow-ups after calibration"). Four more notes were added
after Gate 1 (§4, "Follow-ups added after Gate 1"); the codebook version is still 1.
Status: **finalised after calibration, 2026-11-21**, for team sign-off together with decision D13 (agreement
threshold, adjudication). Rohit confirmed the mode → check mapping on #62 (re-checked against dev at 65197d9);
his corrections are applied in §1. Sizes marked `[TBD: team]` are not decided. Nothing in this file is a result,
and no counted run has been coded.

Code: `src/opspilot/eval/failure_modes.py` (stage 1: modes, eligible runs, selection, sheets) and
`scripts/failure_mode_sheet.py`; `src/opspilot/eval/failure_modes_g1c.py` (stage 2: counts, bootstrap CIs, rank
stability, cross-tab, residual, agreement, JSON summary) and `scripts/g1c_failure_modes.py`. Tests:
`tests/test_eval_failure_modes.py`, `tests/test_eval_failure_modes_g1c.py` (synthetic CSVs only). **Stage 2 is built
but has run on no real coding: no coded CSV exists yet.**

Sources: [PROJECT_PLAN.md](../PROJECT_PLAN.md) task 1.8 and G1c; [gate1_rules.md](gate1_rules.md) G1c;
[metrics.md](metrics.md) §2, §3, §12.2, §12.5; [split_spec.md](split_spec.md) §8 (D6);
[DIAGNOSIS_SCHEMA.md](../agent/DIAGNOSIS_SCHEMA.md); [CHECKS_2_3.md](../verifier/CHECKS_2_3.md),
[CHECK5.md](../verifier/CHECK5.md), [check_definitions_draft.md](../verifier/check_definitions_draft.md) (checks 1, 4, 7),
[VERDICT_RECORD.md](../verifier/VERDICT_RECORD.md).

## 0. What G1c needs from this

G1c: "from the failure-mode coding of wrong sweep runs, count the wrong runs per coded failure mode, and map each
failure mode to the check that would catch it. Order the checks by descending count." The taxonomy is a judgement,
so it is **written down and signed off before any coded run is counted** (gate1_rules.md §2). Order of work:
Rohit confirms the mapping (done, #62) → joint calibration (done, §4) → coding → second coding → counting.

## 1. The modes

Eight modes. "Catches" is the check that could flag the mode **by its definition**; the checks 4, 5 and 7 are
provisional prototypes, and the verdict-record config lists only checks 1–3 today.

| Code | Mode (CSV value) | Definition | Example | Identified by | Catches |
|---|---|---|---|---|---|
| M1 | `unsupported_citation` | A claim cites evidence that does not exist, was never returned to the agent, or contradicts the claim's service or signal. | Cites an ID that is not in the store. | `agent_run.cited_but_unseen_evidence_ids ≠ []`; check 1 `fail`. | check 1 |
| M2 | `cause_not_anomalous` | The blamed service shows no onset on the claimed signals in the window. | Blames a service for CPU, but its CPU never leaves baseline. | check 2 `fail`. Not check 2 `abstain` with a data gap: that is missing data, not this mode. | check 2; check 7 in part |
| M3 | `onset_after_symptom` | The blamed service's onset is after the symptom service's onset: an effect, not a cause. | The blamed service reacts only after the frontend. | check 3 `fail`. | check 3 |
| M4 | `broken_path` | The claimed propagation path is not a directed call chain from symptom to cause: a call edge is missing, or a hop in the middle of the path is quiet (rule 11; a wrong start or end is not M4). | A path whose hop has no call edge in the claimed direction. | `claims[type=propagation_path].path` against `call_graph` (KIND `E`); check 4 prototype. | check 4 |
| M5 | `fault_type_mismatch` | The claimed fault type has no signature on the blamed service. Also covers the right service with the wrong fault type (`strict_only` runs). | Says `cpu`; the K `cpu` series on that service is flat. | `root_cause.fault_type` against the label and the signature library; check 5 prototype. | check 5 |
| M6 | `single_source_only` | The anomaly shows in one signal family (metrics, spans or logs) and the others are quiet. | Metrics move; spans and log rate are normal. | check 7 prototype. | check 7 |
| M7 | `plausible_neighbor` | The blamed service is really anomalous (on the claimed signal), in a plausible order, with a valid path and more than one source. Typically a victim or neighbour of the true cause. | Blames an intermediate service on the true propagation path. | Manual only; checks 1–5 and 7 are expected to pass. | **none** |
| M8 | `scope_or_label_issue` | The answer is outside `valid_services`, or the label is ambiguous (a service vs its sidecar or database; RE3 code-level faults). | Blames a network-group entity. | `auto_non_service = 1` flags candidates; the rest is manual. | none |

`M7` and `M8` are real categories with no mapped check. G1c reports them as the **residual**; they are not forced
onto a check.

### Caveats for the mapping (read before coding)

Rohit's sign-off on #62 (against dev at 65197d9) adds the per-mode limits first; the rest follow.

- **M1 / check 1.** A check 1 `fail` can also come from an `onset_ts` out of range, which is **not** M1. Numbers
  quoted in a claim's `statement` are not checked (Q1).
- **M3 / check 3.** Check 3 **always abstains on RE3 Train Ticket** (the symptom service `ts-ui-dashboard` has none of
  the five istio latency/error symptom signals, so there is missing evidence), so an M3 run on RE3 TT cannot be caught.
- **M4 / check 4.** A path with a wrong start or end is treated as context only, and with no full path check 4 abstains;
  it never fails on it, so that is not M4 and check 4 cannot catch it. Check 4 **abstains on all Sock Shop cases**
  (no traces) and **when the root cause is the symptom service**, and on **RE3 TT it cannot pass** (`ts-ui-dashboard`
  has none of the hop signals). It can still fail on a missing edge or a quiet hop in the middle of the path. A hop on a
  service without those signals also abstains. (Rohit's note: check 4 also fails when an **endpoint** of the path is
  quiet, not only a middle hop. So check 4 failures are expected on `M2` rows in the cross-tab; rule 11 stays as it is.)
- **M5 / check 5.** RE3 `f1`–`f5` share one signature ("error up"), so a right-service, wrong-f-type RE3 run **cannot be
  caught**. (Added after Gate 1, 2026-11-28: since #111, f1–f5 have **no check 5 library entry** at all; check 5 abstains
  on them rather than comparing against a shared signature. A claimed type of `unknown` has no entry either, on purpose.) `loss` and `f1`–`f5` also often abstain for missing data (K error is sparse; 166 series have no baseline).
- **M6 / check 7.** The #41 follow-up on check 7 is still open on dev: a family with a source but no baselined series
  is skipped without being listed as missing, so two quiet families can still produce a root-cause (M2) item. Rohit
  fixes it before check 7 joins `[checks].opspilot`.
- **Today only checks 1–3 run** (both configs), so `auto_check4/5/7` and `auto_m6_candidate` are blank and the
  M4–M6 cross-tab is empty. M4–M6 are mapped by definition, not measured.

- **Check 3 is narrow.** It compares the blamed service's onset with the *symptom's* onset, not with the true
  cause's. It abstains when the blamed service is the symptom service (neutral abstain; CHECKS_2_3 open point 7).
  An intermediate victim usually starts before the symptom, so check 3 passes it. Such a run is `M7`, not `M3`.
- **Check 4 and 7 may be vacuous.** On `re2-tt-004` latency rose across many services, so a wrong path and a second
  source both confirmed a wrong root cause (check_definitions_draft.md, "Vacuous-path finding"; task 3.4 measures
  it). Mapping `M4`/`M6` to those checks says what they *could* catch by definition, not that they do.
- **Negative finding vs data gap (metrics.md §12.5).** A `missing_evidence` item containing `(negative finding)`
  (check 3 writes it mid-string, not at the end) means the data was there and showed no onset. A **root-cause-side**
  one (it starts with `root-cause onset for`) is evidence for `M2`. A **symptom-side** one is not: a quiet symptom
  says nothing about whether the blamed service was anomalous, so it is counted apart and is neither `M2` evidence
  nor a data gap. Items naming absent evidence are data gaps and are not evidence for `M2`. Count items from the
  record's top-level union, once each, never by summing the per-check lists.
- **M2 evidence is present or absent, not a count.** Check 2's and check 7's items can repeat the same quiet
  metric, so `auto_missing_negative_n` is read as `> 0` (`m2_evidence_present`), never as "how many".
- **Which checks write an M2 item.** Checks 2 and 7 write a root-cause-side item only on a `fail`. Check 3's can
  come from an `abstain` too: its own root-cause signals are quiet and nothing is missing on that side (the
  other side may be the gap that makes it abstain). Such an abstain still carries M2 evidence.
- **M6 candidate (`auto_m6_candidate`, hidden while coding).** Check 7 writes one `quiet families [...] for X`
  item for all its quiet families. Read it together with check 7's status: only an **abstain** with one
  supporting family (the item says `besides the onset in [...]`) is a candidate. A `pass` with a quiet family
  (two or more families support) is not, and neither is an abstain with no supporting family or a `fail`.
- **Missing `signal` (pre-v1.1.0 runs only).** Diagnosis schema v1.1.0 (issue #23; on dev) requires a non-empty
  `signal` on anomaly claims, and the agent submits it, so checks 2–3 no longer abstain for a missing signal on new
  runs. A run made before v1.1.0 (schema 1.0.0 is still accepted) can have an anomaly claim with no `signal`, and
  checks 2–3 then abstain on it (the Gate 0 run `re2-tt-004` did). That abstain is a data gap, not evidence for `M2`
  or `M3`. Checks 2–3 can still abstain on new runs for other reasons: no anomaly claim at all, no usable baseline,
  or a cut-off onset.
- **Cut-off onsets.** A check that abstains because an onset is cut off at the window start says nothing about the mode.
- **Check 4 uses the shared onset detector** (PR #29, on dev), the same `[onset]` detector as checks 2, 3 and 7;
  its earlier stand-in detector is deleted. Per-hop anomalies and the cut-off rule therefore match the other checks.
  Check 4 is still a prototype (task 2.1).
- **Prototype checks 4, 5, 7** read the K series BARO also ranks (CHECK5.md open point 3); that is a G1a concern, not a
  coding concern.

### Flags, not modes

Stored per run, never a primary mode: `wrongness_level` (`service` or `strict_only`), the agent's raw `confidence`
(no threshold is applied here; τ for "wrong but confident" is still a pending proposal), `tool_calls_used`, the
`auto_*` counts of unseen citations, and the record-level negative-finding vs data-gap counts.

## 2. Procedure

### Method: coders read the raw series, not the onset detector

Coders judge each run from the **raw series read directly** (values against the pre-incident baseline), through
read-only store queries. They do **not** use the team onset detector (`onset.py`). Checks 2 and 3 run on that
detector, so coding with it would make the mode × check cross-tab agree partly by construction. The detector's
output stays out of the coding, as the `auto_*` columns do (§3).

### Decision rules (codebook v1)

Settled in calibration (§4). Rules 1–4 are the original draft; 5–11 came out of the calibration discussion.
Apply them in this order of precedence where they overlap (rule 1 first).

1. **Blamed service is the symptom service and genuinely anomalous on the claimed signal → M7.** This takes
   precedence over rule 4.
2. **No claim about the blamed service** (the diagnosis names no onset or signal for it): code from the data. M2 if the
   service shows no onset, M3 if it starts more than 15 s after the symptom's onset (as in rule 4), M7 otherwise. Write "no claim about the root cause" in
   `evidence_note`.
3. **RE3 `f1`–`f5`, strict-only → M5**, `ambiguous = 1` with M8 as `alt_mode` (the f-types share one signature, so the
   label itself may be the issue).
4. **M3 vs M7.** M3 only if the blamed service's onset is **more than 15 s** after the symptom's (check 3's
   `clock_skew_margin_s`). Rule 1 takes precedence. The blamed onset is the **earliest onset across the symptom
   signals** (the istio latency and error metrics), as check 3 computes it, not only the onset of the claimed signal
   (follow-up 2, §4).
5. **Blamed service affected, but not on the claimed signal → M2**, `ambiguous = 1` with M7 as `alt_mode`.
6. **Strict-only where the claimed fault type describes an effect of the true one, and the true type's own signal was
   available but not checked → M5.** For example, latency can come before the socket signal (follow-up 3, §4). This
   replaces the first wording ("a side effect of the true one: same onset, much smaller change").
7. **A claim that cites only the alert as evidence for another service's signal → M1.** Extended (follow-up 1, §4): a
   claim of a **rise** that cites only a baseline row (`B/...`) or only a call edge (`E/...`) is also M1, like an
   alert-only citation, because that evidence cannot show a rise. When **every** claim about the blamed service is
   unsupported in that way, M1 is the primary mode (as in `5deecc`). The data-based mode goes in `alt_mode` if the
   service was affected, or is listed as a secondary mode if it was not.
8. **"No real evidence" runs** (the agent gave up, or gathered nothing) are noted the same way in `evidence_note`,
   so they can be found; the mode follows from the other rules.
9. **What an onset is.** An onset is a **sustained shift**. A brief excursion within the normal range is not one. A
   series that moves to and stays at a level it had only briefly reached before **is** one.
10. **M5 only on strict-only runs**, never as a secondary mode on a wrong-service run.
11. **M4 only for a missing call edge, or a quiet hop in the middle of the claimed path.** A wrong start or end is not
    M4, and a quiet endpoint that is the blamed service is M2.

### Which runs are coded

A run is eligible iff all hold:

1. It is a **first-pass** run: `attempt = 1`, `repeat = 1` (metrics.md §1).
2. `status = submitted`. Other statuses (`refusal`, `invalid_submission`, `no_submission`, `max_tokens`,
   `turn_limit`, `api_error`) are not diagnoses: they are **counted by status, not coded**.
3. It is **wrong**: service-level AC@1 = 0 (metrics.md §2) — this includes a service outside `valid_services` — **or** the
   service is right and the fault type wrong (`wrongness_level = strict_only`). Counts are reported both ways, so
   check 5 does not get zero by construction.
4. Its case is in the sweep split (default `splits/dev_sweep60.csv`) and **not reserved** (D6: failure-mode coding skips the
   reserved groups; `splits/reserved_remeasure.json`, loaded fail-closed). A run file whose name starts with a reserved
   case ID, or that sits in a folder named for one (`<case_id>/<run_id>.a1.opspilot.json`), is **not opened**; a record that still names a reserved case is dropped after reading. The script prints
   counts only, and removes reserved case IDs from its error messages.

### How many are coded (proposal, team sign-off pending)

- At most `failure_modes.census_max = 60` eligible runs: **code all** (census).
- More: a **seeded sample of `failure_modes.sample_size = 60`, stratified by `model_key`** (proportional,
  largest-remainder; within a model, runs ranked by SHA-256 of `[seed, model_key, case_id]`, the rule of the D6 draw).
  `failure_modes.seed = 20261116` in `configs/eval.toml` was **fixed before the number of wrong runs is known**; the value is
  arbitrary; proposal pending sign-off. It is used only when sampling, and for the second coder's subset. The plan gives no size
  ("sample of wrong runs").
- The population is **pooled across models**; per-model counts are shown beside it (§5).

### How a coder decides

- **Sees:** the diagnosis and its claims, the run record, the dev label's `root_cause_service` and `fault_type` (never
  `raw_key`), and read-only store queries on that dev case. **Does not see** any `auto_*` column or verdict-record
  output until the row's coding is saved. The sheet has none; they are in a separate auto file (§3).
- **Primary mode:** the earliest step in the agent's reasoning, visible in its claims and tool calls, where the
  diagnosis went wrong. Exactly one. The coder names a one-line evidence note.
- **Secondary modes:** up to 2, other than the primary, from the list.
- **Ambiguous:** if two modes fit about equally, pick the better one as primary, set `ambiguous = 1` and name the
  runner-up in `alt_mode`. Stage 2 re-ranks the checks with every ambiguous run switched to its `alt_mode` to see
  whether the order is stable.
- **Uncodable:** if the evidence cannot be rebuilt, set `codable = 0` and say why in `evidence_note`. These are reported,
  never forced into a mode.
- **Order of evidence:** decide `M1`..`M8` from the raw series (diagnosis, store) under the rules above and not from
  what a check or the onset detector says; the checks' outputs are compared with the coding afterwards (§5 cross-tab).

### What the coder can see of what the agent saw

`agent_run.tool_calls` holds only `id`, `name` and `input` per call (metrics.md §12.2). The backend also logs every
call to `data/store/tool_calls/<run_id>.jsonl` (`src/opspilot/tools/backend.py`, `_log`). **Checked in the code: a log
line holds `run_id`, `ts`, `tool`, `args`, `poison_dir`, `latency_ms`, `n_evidence`, `evidence_ids` and `result_sha256`
— a SHA-256 of the full result, not the result.** So a coder can see which tool was called with which arguments and
which evidence IDs came back (what the agent saw), and can check that a re-run query returns an identical result
(same digest), but cannot read what the agent read; the content is re-derived by running the same query on the store.
Two limits: the folder is git-ignored and local, and none exists on this machine yet (no sweep has been run here); and
that the file name equals the run record's `run_id` follows from `src/opspilot/agent/sweep.py` passing the run's ID to
`EvidenceTools`, which is **not yet confirmed on real sweep output**.

## 3. Files and CSV format

| File | What | Committed |
|---|---|---|
| `failure_modes/coding_sheet_v1.csv` | The coder's sheet: key, group, wrongness level, `calibration`, manual columns. No auto column. | **yes, but only after the second coding is done** (see below) |
| `data/failure_modes/auto_v1.csv` | The auto columns, kept apart while coding. | no (`data/` is git-ignored) |
| `failure_modes/second_sheet_v1.csv` | The second coder's sheet: key, group, wrongness level, `primary_mode_2`, `coder_2`, `unblinded_excluded`, `replacement_for`. | yes |
| `failure_modes/coding_v1.csv` | The result: the sheet plus the second coder plus the auto columns, **auto columns filled only for rows whose manual coding is saved**. This is what G1c reads. | yes |

"Hidden" is a working rule, not a lock: the auto file is a separate file the coder does not open until the row is saved. `reveal`
fills the auto cells only for saved rows, so the result file can be rebuilt as coding goes on (`--overwrite`).
Existing sheets are never overwritten by `sheet` or `second-sheet`.

**The coded sheet is committed only after the second coding.** Until Pavani has coded the second subset, the
coding sheet stays out of every commit (it is a local file), so the second coding stays blind: her sheet is drawn from it
but she never sees a mode, and nothing in the repository history shows the first coder's modes before her coding is in.
The same holds for the auto file (git-ignored, closed until coding is done).

**Regenerating only the auto file.** `failure_mode_sheet.py auto --sweep ... --verdicts DIR [--overwrite]` rebuilds
`auto_v1.csv` alone, for example once verdict records exist. The sample is seeded, so it draws the same rows as before;
the script reads the coding sheet for its run keys only and **refuses (writes nothing) if the rows drawn are not exactly the
sheet's** (different sweep directory, split, seed or config). The coding sheet is never written by this command, and
an existing auto file is replaced only with `--overwrite`.

**`coding_v1.csv` columns (one row per coded run):**

| Group | Columns |
|---|---|
| Run key | `case_id, model_key, repeat, attempt, run_id` |
| Group (bootstrap unit) | `dataset, system, root_cause_service, fault_type` (from the dev label) |
| Wrongness | `wrongness_level` = `service` or `strict_only` |
| Calibration | `calibration` = `1` for a row coded jointly by both coders (§4); empty or `0` otherwise. Optional on read: a sheet without the column counts every row as not calibration. `failure_mode_sheet.py calibrate --run-id ID [ID ...]` sets it. |
| Manual | `primary_mode`, `secondary_modes` (`;`-separated, ≤ 2), `ambiguous` (0/1), `alt_mode`, `codable` (0/1), `coder`, `coded_at`, `evidence_note`, `final_mode` |
| Second coder | `primary_mode_2`, `coder_2` (blank if not second-coded), `unblinded_excluded` (a reason, blank = counted; §4) |
| Auto (records only) | `auto_confidence`, `auto_tool_calls_n`, `auto_unseen_n`, `auto_non_service`, `auto_check{1,2,3,4,5,7}_status` (blank if no verdict record lists it), `auto_missing_negative_n` (root-cause side), `auto_missing_negative_other_n` (symptom side or no side), `auto_missing_gap_n`, `auto_m6_candidate` (`1`/`0`; blank if no verdict record or no check 7 status) |
| Versions | `codebook_version`, `verifier_config_sha256`, `store_schema_version` |

Rules the script enforces on a saved row: `primary_mode` is one of the eight values (or empty with `codable = 0` and an
`evidence_note`); `secondary_modes` are distinct, at most 2, and not the primary; `ambiguous = 1` needs a different
`alt_mode`, and `alt_mode` is empty otherwise; `coder` and `coded_at` are set. A half-done or invalid row stops the
reveal and names the row number, not the case. `final_mode` is filled **only at adjudication** (§4). The effective mode
is `final_mode` if set, else `primary_mode`.

## 4. Second coder and agreement

- **Second coder: Pavani** (not Rohit, who owns the checks being ranked). Blind: the second sheet has no mode, note or auto column.
- **Subset (proposal, team sign-off pending):** a seeded random subset of the saved, codable rows, sized by a rule, not a fixed
  number: `ceil(second_coder_fraction × coded runs)`, at least `second_coder_min`, never more than were coded, with
  `failure_modes.second_coder_fraction = 0.25` and `failure_modes.second_coder_min = 15`. Examples: 10 coded → 10; 40 → 15; 60 → 15;
  61 → 16; 100 → 25. Seed: `failure_modes.seed`. The second coder codes every row of the subset.
- **Calibration (done 2026-11-21).** 8 runs, chosen by a seeded draw **stratified by model**, before either coder read them.
  Sonika and Pavani coded them **independently**. The primary mode agreed on **5 of 8** with the original codes, and on
  **7 of 8** once both read the series directly (the method in §2), so most of the disagreement came from the method,
  not the modes. The remaining differences were settled by discussion and produced decision rules 5–11. Calibration
  changed only the wording of codebook v1, so `CODEBOOK_VERSION` stays 1; no counted coding had started. The 8 calibration
  runs are `agent-gpt-oss-20b-20261120T042623Z-6b0183`, `agent-gpt-oss-20b-20261120T034152Z-2f09a7`,
  `agent-gpt-oss-20b-20261120T034417Z-48e4d4`, `agent-qwen3-14b-20261120T054226Z-2e9bbb`,
  `agent-qwen3-14b-20261120T055423Z-2a94fb`, `agent-qwen3-14b-20261120T072124Z-95e60f`,
  `agent-qwen3-8b-20261120T104558Z-330a1a` and `agent-qwen3-8b-20261120T091540Z-5deecc`, so they can be checked
  against `splits/reserved_remeasure.json` from the repo alone (none of their cases is reserved). These runs
  are marked `calibration = 1` in the sheet. Because both coders saw them together when settling the rules, they are **not independent second
  codings and are excluded from the agreement check**: `second-sheet` leaves them out of the seeded draw (the subset size
  rule is applied to the remaining coded rows, and the script prints how many calibration rows it left out), and the agreement
  (raw and κ, at the mode and the check level) is computed without them. The stage 2 summary reports the number excluded
  (`n_calibration_excluded`, and how many of those carried a second coding) and `calibration_run_ids_sha256`, the SHA-256 of
  the sorted calibration run IDs (joined by newlines), so the record shows the set was fixed before the agreement was
  computed. Calibration rows are chosen and marked **before** the second sheet is drawn; `calibrate` enforces this and refuses,
  writing nothing, once the second sheet file exists or any row has `primary_mode_2` or `coder_2` set. They stay in the G1c counts of §5 like any
  other coded row.
- **A second-coder row that is no longer blind is excluded and replaced.** If a row's first code was revealed to the
  second coder before the second coding, the row is not an independent second coding. `failure_mode_sheet.py replace
  --run-id ID --reason TEXT` (1) sets `unblinded_excluded` to the reason on that row of the second sheet (its cells are
  kept; the agreement check leaves it out) and (2) appends the next run from the same seeded second-coder order (the
  same `failure_modes.seed` and ranking as the original draw), skipping calibration rows and runs already in the second
  sheet, so the counted set stays at the size the rule gave. It refuses, writing nothing, if the run is not in the second
  sheet, if it was already excluded and replaced (the message says whether the replacement is already coded), if the
  reason is empty or contains the run ID, or if no run is left to draw. The appended row records the run it replaces
  in `replacement_for`. The excluded row stays in the G1c counts of §5 like any coded row (the first coding is unaffected).
  The stage 2 summary reports `n_unblinded_excluded`, `n_unblinded_excluded_with_second_coding` and
  `unblinded_excluded_reasons` (reason text → count; reasons carry no run IDs), and the excluded rows are left out of
  raw agreement, κ, `n_second_coded` and the disagreement-needs-`final_mode` check. **This happened once:** run
  `18365c`'s first code was given to the second coder as a worked example in chat on 2026-11-22, before she coded it, so
  it is excluded and replaced by the next seeded run.
- **Follow-ups after calibration (added 2026-11-21/22).** These five were added **during Sonika's primary coding
  (2026-11-21/22), after calibration**. Follow-ups 1 and 4 were agreed with Pavani in the team chat on 2026-11-22, during Sonika's primary
  coding; follow-ups 2, 3 and 5 were agreed with Pavani on the #67 review on 2026-11-22, before her second coding.
  They change wording only; `CODEBOOK_VERSION` stays 1.
  1. **Rule 7 extended** (§2): a claim of a rise citing only a baseline row (`B/...`) or only a call edge (`E/...`) is
     M1; when every claim about the blamed service is unsupported this way, M1 is primary, with the data-based mode in
     `alt_mode` (service affected) or as a secondary (not affected).
  2. **Rule 4 wording** (§2): the blamed onset is the earliest onset across the symptom signals (istio latency and error
     metrics), as check 3 computes it, not only the claimed signal.
  3. **Rule 6 wording** (§2): the claimed fault type describes an effect of the true one, and the true type's own
     signal was available but not checked. Rule 10 already limits M5 to strict-only runs, so the broadened rule 6
     explains a code rather than changing which runs are M5 (example: 97122c, where latency rose first and larger
     than the socket signal, so the old wording didn't fit, but the run is M5 either way).
  4. **Cross-tab note (Pavani).** Check 1 only reads cited-but-unseen IDs, so the baseline- or edge-only M1 rows (follow-up
     1) will show as check 1 **passes** in the mode × check cross-tab (§5). That is expected, not a coding issue.
  5. **Disclosure.** Both coders used AI assistance under the same written rules. Each code is the coder's own final
     judgement, and the agreement check measures consistency between the two coders' final judgements.
### Follow-ups added after Gate 1 (2026-11-28)

These record, in the codebook, what the Gate 1 decision record (`gate1_decision_record.md`, G1c, failure-mode process)
already describes. Each was added **after Gate 1**; none changes a mode, a rule's wording in §2 beyond what is quoted
here, or the independent codes and κ. `CODEBOOK_VERSION` stays 1 (see the end of this list).

1. **Rule A (consistency correction 1; agreed by the two coders in the team chat on 2026-11-23, after an audit listed
   the candidate runs and before any `final_mode` was changed; not posted on GitHub beforehand).** It sharpens rule 7:
   > M1 is primary only when no claim about the blamed service cites evidence from the claimed signal (never returned, another signal or service, or only alert/baseline/edge); if at least one does, even with normal values (as calibration 2e9bbb), the data-based mode stays primary, with M1 as a secondary.

   It moved four runs to M1 (`4740d5`, `a2a590`, `8d69ec`, `bcd558`).
2. **Operational rule 9 (consistency correction 2, 2026-11-24).** Rule 9's "sustained shift" has this operational form,
   agreed by Sonika, Pavani and Rohit and posted on #37 before it was applied. It is deliberately independent of check
   2's robust-z rule. As posted:
   > A **sustained shift** is a stretch of consecutive points **outside the baseline's [min, max]**, on one side (either direction), within **the injection to +10 min**, that **either** contains **at least 4 distinct values**, **or** stays outside the range **continuously for at least 60 s**; on a **claimed signal of the blamed service** (any of its signals if no claim names one, rule 2).

   Applied mechanically to the 19 runs whose effective code was M2: 9 changed (`4b250f` to M3; `2e9bbb`, `f5dca8`,
   `51b07b`, `6389e5`, `330a1a`, `146e4d`, `89515e`, `36349b` to M7), 10 stayed M2. **Sensitivity:** `36349b` and
   `6389e5` move only on 3 to 5 s CPU dips; with a 15 s minimum span they would stay M2, so a 15 s minimum changes two
   runs (residual 40% instead of 43%). The G1c conclusions are the same either way.
3. **Claimed fault type `unknown` in the uncatchable rule (Rohit, #68).** In `uncatchable_mask`
   (`src/opspilot/eval/failure_modes_g1c.py`), a claimed type of `unknown` counts like f1–f5 on the claimed side:
   check 5 cannot judge it (no library entry), so an RE3 f-labelled strict-only run claiming `unknown` is
   uncatchable. A claim with its own signature (e.g. `cpu`) still makes the run catchable. Test:
   `test_a_claimed_unknown_is_uncatchable_like_f1_to_f5_on_the_claimed_side`.
4. **f1–f5 have no check 5 library entry (since #111).** Removed on #37 before M2 (`configs/fault_signatures.toml`).
   This is why the uncatchable rule treats f1–f5 claims as unjudgeable; see the M5 caveat in §1.

`CODEBOOK_VERSION` stays 1: items 1, 2 and 4 are wording (the corrections were applied to `final_mode` and the
adjudication log, not to the independent codes), and item 3 changes how the G1c side count is computed, not any mode,
CSV column or the codebook's record format (the check in `failure_modes.py` that rejects a mismatched version is
untouched).

- **Agreement reported (stage 2):** raw agreement and Cohen's κ on the primary mode, and the same **at the check level**
  (the mapped check, with `none` for `M7`/`M8`) — the check level is what G1c uses. CIs by the group bootstrap.
  **Acceptance threshold (decision D13, for team sign-off): Cohen's κ ≥ 0.6 at the check level**, the level G1c uses
  (`failure_modes.agreement_kappa_min` in `configs/eval.toml`). Mode-level agreement (raw and κ) is reported alongside
  and does not decide. The threshold is fixed here **before the second coding**.
- **Disagreements (D13):** discussed first by the two coders; where they still differ, **Adhi makes the final call**
  (Rohit owns the checks G1c ranks, so he does not adjudicate). The result goes in `final_mode`. Stage 2 stops if a second-coded row disagrees with the primary and
  has no `final_mode`.
- If check-level κ is below 0.6, fix the codebook **before** any count is looked at.

## 5. What G1c computes (stage 2)

From `coding_v1.csv`, rows with `codable = 1` and a saved effective mode:

1. **Count per mode** (the effective mode), pooled over models, then **per check**: the sum over the modes mapped to it;
   `M7`/`M8` are the **residual**, reported as a share. Per model, and by `wrongness_level`, shown beside.
2. **Distinct cases and groups per mode** (one hard case can appear under several models).
3. **Group-bootstrap 95% CIs** on the counts and shares, resampling by the group columns (metrics.md §7 settings).
4. **Rank stability** of the check order: how often the order survives the bootstrap, and whether it holds with every
   `ambiguous` run switched to `alt_mode`.
5. **Cross-tab** of mode × `auto_check*_status`. A mode whose mapped check mostly `pass`es on those runs means a weak
   mapping or a weak prototype; it is reported, not corrected. **Expected exception (Pavani's note, §4 follow-up 4):**
   check 1 only reads cited-but-unseen IDs, so M1 rows coded under the extended rule 7 (baseline-only or edge-only
   citations) show as check 1 passes. That is not a coding issue.
6. **Order:** checks by descending count. Tie-break: the sync agenda (item 9) proposes the mode with more
   wrong-but-confident runs. **This rule is a proposal, pending the G1c sign-off** (with the taxonomy and the sample size), and
   gate1_rules.md lists G1c's tie-break as open. The code applies it now that τ is set, so its use is **provisional until G1c is
   signed off**. If still tied it stays `[TBD: team]`. The cut-off τ it uses is `gate1.tau = 0.8`, signed off 2026-11-15 (#22). Checks 1–3 are already prototyped, so the actionable order is
   among 4, 5 and 7; the six-way order is reported too.

The Gate 1 report (PR #24, branch `sonika/gate1-report`) has a `_g1c()` that returns "not computable". It would read the
stage 2 summary in its place; that change is made on that branch, not here.

**How stage 2 behaves** (`failure_modes_g1c.py`):

- **Refuses** (RecordError, row numbers only, never case IDs) a CSV with a row that fails the stage 1 validation, a row not coded
  yet, a reserved (D6) case, a case outside the sweep split, a duplicate run, a non-first-pass run, empty auto columns on a coded
  row, a second coder equal to the first, a second coding of an uncodable row, or a second-coded row that disagrees with the
  primary and has no `final_mode`. Stops with ConfigUnsetError while `[bootstrap]` in `configs/eval.toml` is unset.
- A check's count is the sum over the modes whose **primary** check it is; the `also` checks (M2 → check 7) are not counted.
- **Tie-break:** more wrong-but-confident runs first = service-level wrong runs with `auto_confidence ≥ τ` (G1b's definition; strict-only
  runs are not wrong in that sense). **τ = `gate1.tau = 0.8`**, the one value G1b also uses, **signed off 2026-11-15 (#22)** and set in
  `configs/eval.toml [gate1]`. The tie-break rule that uses it (more wrong-but-confident runs first) is **still a proposal, pending the G1c
  sign-off** (with the taxonomy and the sample size; gate1_rules.md lists G1c's tie-break as open). The code applies it now that τ is set, so
  its use is **provisional until G1c is signed off**. Anything still tied after the tie-break stays `[TBD: team]`.
- **Rank stability** is reported as the share of bootstrap resamples with the same ranks as the point order, the share where each
  check is first (ties included), and pairwise ahead / tied / behind. The alt_mode check switches every ambiguous run to its
  `alt_mode` (whatever `final_mode` says) and also one run at a time.
- Counts are of the coded runs; if the eligible runs were sampled they are not population counts. Groups with no coded run are not
  in the file, so the bootstrap is conditional on a group having at least one coded run.
- Output: `failure_modes/g1c_summary_v1.json` (no case or run IDs; the CSV's SHA-256 is recorded). Stage 2 **refuses**
  a CSV whose codable rows carry more than one `verifier_config_sha256` (one count, one frozen verifier config; rows
  with no verdict record have a blank hash and are not a second config).

## 6. Pre-filled automatically, and what stays manual

| Automatic (auto columns, shown after the manual coding is saved) | Manual |
|---|---|
| Eligibility, wrongness level, group key | The primary mode, secondary modes, ambiguity |
| `auto_confidence`, `auto_tool_calls_n` | `M7` (plausible neighbour) |
| `auto_unseen_n` (the `M1` evidence) | `M3` (needs the true cause's order, not only the blamed service's) |
| `auto_check1/2/3_status` and record-level missing-evidence counts (negative vs gap) from verdict records | `M4`: judging the path against the real call graph |
| `auto_non_service` (flags `M8` candidates) | `M5` for right-service/wrong-type runs |
| `auto_check4/5/7_status`, only if a verdict record lists them | `M8` label issues; every evidence note |

Nothing is run to produce check 4, 5 or 7 statuses: the script reads whatever a verdict record contains. They are informational and
never set a mode.

## 7. Open items

| Item | Who |
|---|---|
| ~~Confirm the mode → check mapping (§1)~~ Confirmed by Rohit on #62; corrections applied | Rohit |
| ~~The agreement threshold~~ Cohen's κ ≥ 0.6 at the check level, adjudication by Adhi: D13, for team sign-off (Adhi to confirm on the PR) | team |
| `failure_modes.seed = 20261116`, `second_coder_fraction = 0.25`, `second_coder_min = 15` (proposals, set) | team |
| `census_max = 60` and `sample_size = 60` (proposals) | team |
| Pool across models for G1c, with per-model beside (decided by Sonika; team sign-off) | team |
| Tie-break between equal counts: sign-off of the rule (more wrong-but-confident runs first), pending the G1c sign-off; the code applies it provisionally. `gate1.tau = 0.8` (shared with G1b) is signed off 2026-11-15 (#22) | team (item 9) |
| `[bootstrap]` settings in `configs/eval.toml` (stage 2 stops until they are set) | team (metrics.md section 7) |
| That the tool-call log's file name equals the run record's `run_id` | check on the first real sweep |
