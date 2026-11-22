# Failure-mode coding of wrong sweep runs (task 1.8, rule G1c)

Owner: Sonika. Codebook version **1**. Status: **DRAFT for team sign-off.** The mode → check mapping is
Sonika's draft and **Rohit confirms it** (sync agenda item 9). Sizes and thresholds marked `[TBD: team]` are not
decided. Nothing in this file is a result, and no run has been coded.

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
Rohit confirms the mapping → joint calibration → coding → second coding → counting.

## 1. The modes

Eight modes. "Catches" is the check that could flag the mode **by its definition**; the checks 4, 5 and 7 are
provisional prototypes, and the verdict-record config lists only checks 1–3 today.

| Code | Mode (CSV value) | Definition | Example | Identified by | Catches |
|---|---|---|---|---|---|
| M1 | `unsupported_citation` | A claim cites evidence that does not exist, was never returned to the agent, or contradicts the claim's service or signal. | Cites an ID that is not in the store. | `agent_run.cited_but_unseen_evidence_ids ≠ []`; check 1 `fail`. | check 1 |
| M2 | `cause_not_anomalous` | The blamed service shows no onset on the claimed signals in the window. | Blames a service for CPU, but its CPU never leaves baseline. | check 2 `fail`. Not check 2 `abstain` with a data gap: that is missing data, not this mode. | check 2; check 7 in part |
| M3 | `onset_after_symptom` | The blamed service's onset is after the symptom service's onset: an effect, not a cause. | The blamed service reacts only after the frontend. | check 3 `fail`. | check 3 |
| M4 | `broken_path` | The claimed propagation path is not a directed call chain from symptom to cause, a hop is quiet, or its ends are wrong. | A path whose hop has no call edge in the claimed direction. | `claims[type=propagation_path].path` against `call_graph` (KIND `E`); check 4 prototype. | check 4 |
| M5 | `fault_type_mismatch` | The claimed fault type has no signature on the blamed service. Also covers the right service with the wrong fault type (`strict_only` runs). | Says `cpu`; the K `cpu` series on that service is flat. | `root_cause.fault_type` against the label and the signature library; check 5 prototype. | check 5 |
| M6 | `single_source_only` | The anomaly shows in one signal family (metrics, spans or logs) and the others are quiet. | Metrics move; spans and log rate are normal. | check 7 prototype. | check 7 |
| M7 | `plausible_neighbor` | The blamed service is really anomalous, in a plausible order, with a valid path and more than one source. Typically a victim or neighbour of the true cause. | Blames an intermediate service on the true propagation path. | Manual only; checks 1–5 and 7 are expected to pass. | **none** |
| M8 | `scope_or_label_issue` | The answer is outside `valid_services`, or the label is ambiguous (a service vs its sidecar or database; RE3 code-level faults). | Blames a network-group entity. | `auto_non_service = 1` flags candidates; the rest is manual. | none |

`M7` and `M8` are real categories with no mapped check. G1c reports them as the **residual**; they are not forced
onto a check.

### Caveats for the mapping (read before coding)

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
- **Order of evidence:** decide `M1`..`M8` from the data (diagnosis, store) and not from what a check says; the checks'
  outputs are compared with the coding afterwards (§5 cross-tab).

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
| `failure_modes/second_sheet_v1.csv` | The second coder's sheet: key, group, wrongness level, `primary_mode_2`, `coder_2`. | yes |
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
| Second coder | `primary_mode_2`, `coder_2` (blank if not second-coded) |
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
- **Calibration:** before the counted coding, Sonika and Pavani code about 8 runs together to settle the codebook. Calibration
  changes only the wording of codebook v1; the runs are then coded under the frozen wording like all others. These runs
  are marked `calibration = 1` in the sheet. Because both coders saw them together, they are **not independent second
  codings and are excluded from the agreement check**: `second-sheet` leaves them out of the seeded draw (the subset size
  rule is applied to the remaining coded rows, and the script prints how many calibration rows it left out), and the agreement
  (raw and κ, at the mode and the check level) is computed without them. The stage 2 summary reports the number excluded
  (`n_calibration_excluded`, and how many of those carried a second coding) and `calibration_run_ids_sha256`, the SHA-256 of
  the sorted calibration run IDs (joined by newlines), so the record shows the set was fixed before the agreement was
  computed. Calibration rows are chosen and marked before the second sheet is drawn; `calibrate` enforces this and refuses,
  writing nothing, once the second sheet file exists or any row has `primary_mode_2` or `coder_2` set. They stay in the G1c counts of §5 like any
  other coded row.
- **Agreement reported (stage 2):** raw agreement and Cohen's κ on the primary mode, and the same **at the check level**
  (the mapped check, with `none` for `M7`/`M8`) — the check level is what G1c uses. CIs by the group bootstrap.
  The **acceptance threshold is `[TBD: team]`**; no number is assumed here.
- **Disagreements:** adjudicated by discussion with a third person (Sonika or Pavani alone does not settle their own
  disagreement); the result goes in `final_mode`. Stage 2 stops if a second-coded row disagrees with the primary and
  has no `final_mode`.
- If check-level agreement fails the (future) threshold, fix the codebook **before** any count is looked at.

## 5. What G1c computes (stage 2)

From `coding_v1.csv`, rows with `codable = 1` and a saved effective mode:

1. **Count per mode** (the effective mode), pooled over models, then **per check**: the sum over the modes mapped to it;
   `M7`/`M8` are the **residual**, reported as a share. Per model, and by `wrongness_level`, shown beside.
2. **Distinct cases and groups per mode** (one hard case can appear under several models).
3. **Group-bootstrap 95% CIs** on the counts and shares, resampling by the group columns (metrics.md §7 settings).
4. **Rank stability** of the check order: how often the order survives the bootstrap, and whether it holds with every
   `ambiguous` run switched to `alt_mode`.
5. **Cross-tab** of mode × `auto_check*_status`. A mode whose mapped check mostly `pass`es on those runs means a weak
   mapping or a weak prototype; it is reported, not corrected.
6. **Order:** checks by descending count. Tie-break: the sync agenda (item 9) proposes the mode with more
   wrong-but-confident runs; if still tied it stays `[TBD: team]`. Checks 1–3 are already prototyped, so the actionable order is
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
  runs are not wrong in that sense). **τ = `gate1.tau`**, the one value G1b also uses (proposed as 0.8 on #22). It is **not set on this branch** until #22 adds `[gate1]` to
  `configs/eval.toml`, so no tie-break is applied and every tie is left `[TBD: team]` until then. Anything still tied after the tie-break stays `[TBD: team]`.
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
| Confirm the mode → check mapping (§1) | Rohit |
| `failure_modes.seed = 20261116`, `second_coder_fraction = 0.25`, `second_coder_min = 15` (proposals, set); the agreement threshold (still unset) | team |
| `census_max = 60` and `sample_size = 60` (proposals) | team |
| Pool across models for G1c, with per-model beside (decided by Sonika; team sign-off) | team |
| Tie-break between equal counts: sign-off, and `gate1.tau` (proposed 0.8 on #22; shared with G1b), unset here until #22 merges | team (item 9) |
| `[bootstrap]` settings in `configs/eval.toml` (stage 2 stops until they are set) | team (metrics.md section 7) |
| That the tool-call log's file name equals the run record's `run_id` | check on the first real sweep |
