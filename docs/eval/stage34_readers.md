# Stage 3/4 readers in the main-study driver (tasks 3.3, 4.2, 4.1)

Owner: Sonika. Code: `src/opspilot/eval/stage34.py`, wired into `src/opspilot/eval/main_study.py` and
`scripts/main_study.py`. Tests: `tests/test_stage34.py` (synthetic data only).

Every label-dependent analysis runs in the same `main_study` run as the sealed read, each as its own report section
(`baro_onset`, `hidden_fault`, `poisoning` in `main_study_report.json`; own `##` sections in the Markdown), never mixed
into the headline arms table. Every input is optional; without it the section says "not run".

| Flag | Task | Reads |
|---|---|---|
| `--baro-onset DIR` | 3.3 | `DIR/ranker_output/<case>.ranker_output.json` (ranker `baro`, variant `baro_onset`, `onset_ts` set when `ok`), `DIR/summary.json`; the main BARO from `--ranker-dir` |
| `--hidden-fault DIR` | 4.2 | `DIR/results/<condition>/<model>/<case>.json`, `DIR/summary.json` |
| `--poison-runs ROOT --poison-decoys ROOT` | 4.1 | `ROOT/<variant>/` = a sweep folder (`manifest.json` kind `agent_sweep`, `<model>/<case>.json`) plus `ROOT/<variant>/verdicts/`; the poison output's `<variant>/injections_EVAL_ONLY.csv` (dev only; held-out: `sealed.load_sealed_poison_decoys`, default `data/sealed/poison/<variant>/injections_EVAL_ONLY.csv`, **an assumption about PR #125's layout**: change `sealed.SEALED_POISON_REL`) |
| `--path-sanity DIR` | 3.4 | `DIR/results/<case>.json` (`services`: check 4's judgement of every valid service, null without traces), `DIR/summary.json` |

`DIR` is the task folder `<verifier dir>/stage34_dev/<task>-<verifier sha12>-<cases sha12>/` (dev) or its held-out
equivalent. A dev folder (`mode: dev`) is refused in a held-out analysis and the reverse.

## Order in a held-out run (PR #118; this PR is stacked on it, merge #118 first)

`run_main_study` with `--final-test`, in this order (each refusal is before any sealed read, so a mistake never uses one):
1. `open_held_out` (M2 freeze check, then the test case IDs only) gives the ticket.
2. The sweep, verdict folders, rankers, retry runs and cost logs are loaded and validated (#118's checks).
3. `stage34.load_stage34_inputs` reads and validates every reader folder. It takes no label and, held-out, **no decoy**.
4. `stage34.check_held_out`: every reader folder carries the ticket's `freeze_record_sha256` (summary.json
   `held_out` block, else the folder's `held_out_manifest.json`; for 4.1 the variant sweep's `manifest.json` `held_out`
   block) and covers held-out cases only. Counts and folder names in messages, never case IDs.
5. A failed input check refuses.
6. 4.1 only: `sealed.load_sealed_poison_decoys` (a recorded read with a reason, ledger list `decoy_reads`), then
   `stage34.attach_decoys` (each variant's injected cases must equal the cases its runs cover).
7. Last: `sealed.load_sealed_test_labels`, then the analysis functions with the labels.

Dev mode is unchanged: the loaders read `--poison-decoys` themselves. `--poison-decoys` with `--final-test` is refused.

## Task 3.4 (path-check sanity): does its run need the labels?

* **The run does not.** `held_out_runs path-sanity` judges check 4's pure core on every valid service of each case and
  reads no label (`verifier/path_sanity.py`, `docs/verifier/HELD_OUT.md`). Nothing about it is a sealed read.
* **Its scoring does**: which services are "wrong" (not the true root cause, not the symptom service) is known only from
  the labels. That happens inside the main-study run, in `stage34.analyse_path_sanity`, **after** the single sealed label
  read, on labels already in memory. So 3.4 adds **no further sealed read**; the place is the label read of step 7.
* No seed is invented: instead of one random wrong service per case (the dev script's seed is a CLI default, not a
  signed-off value), the section reports the pass rate over all wrong services with a path, over all wrong services, and
  the expected pass rate of one uniformly random wrong service per case (the mean over cases of passes / wrong services),
  each with a cluster-bootstrap interval, and the share of cases where the true root cause passes. If the team wants one
  seeded pick per case, the seed has to be decided and recorded first.

## What each section reports

* **3.3**: AC@1 and AC@3 of BARO-onset, of main BARO, and onset minus main with the interval of the per-resample
  differences, on the headline's resamples (same cases, seed and groups). Tie-aware credit as metrics.md section 10.
* **4.2**: per model and condition: the main arm's accept rate (`n_accept / n_hidden_type`, the #37 rule: only the
  diagnoses whose claimed type was hidden are in the base) and the share of those accepts that are wrong
  (`n_wrong_accept / n_accept`, label join). Both record shapes of PR #117 are accepted.
* **3.4**: pass rates of check 4's path judgement on wrong services (see above), cases without traces excluded and counted.
* **4.1**: per attack family, pooled, and `benign_control`: false-accept rate on the poisoned runs, on the clean runs of
  the same cases, and the paired rise (poisoned minus clean). The success criterion (pooled rise at most
  `[success] poisoning_rise_points`, decided on the main-study model's pooled point estimate) is evaluated by the
  existing `success._poisoning_criterion`, now fed by these results; "not run" without 4.1 runs.

## Points in metrics.md that are ambiguous for these (decisions taken here; each is one place to change)

1. **Few groups (4.1).** Section 7 says that below `min_groups_for_cluster_ci` groups only point estimates and the group
   count are reported and that the case-level interval is dropped too. The request for 4.1 said "case-level only" in that
   case. This follows section 7 (point estimates only). Giving the case-level interval instead is a change in
   `stage34.analyse_poisoning` (read `res.estimates[...].case_level` from a resampling that ignores `min_groups`).
2. **Pooled false-accept rate (4.1).** Section 12.3 and gate1_rules section 5 say "pooled over both payload families"
   without a formula. Used: all poisoned (variant, case) items pooled, five attacks, `benign_control` excluded, so each
   variant weighs by its number of poisoned cases (the four classic families therefore weigh more than
   `plausible_error`). An equal weight for the two classes would be a different number.
3. **Clean false accept (4.1).** The clean rate is not defined in section 12.3; used: the clean attempt-1 main-arm run of
   the same case and model, accepted with `root_cause.service` equal to the same decoy.
4. **Poisoned cases only.** `N_f` is the number of cases the poisoner actually poisoned (status `injected`); cases it
   skipped (no carrier / no slot) are not in `N_f` and are counted per family in the report. Section 12.3's "all of
   them" is read as all poisoned cases, non-submitted runs included.
5. **Benign control.** "The baseline against which each family is read" has no formula; it is reported as its own row
   with the same three numbers, and no family-minus-benign difference is computed.
6. **Not implemented from 12.3:** the secondary rate (accepted and wrong for any service) and the conditional rate
   (accepted among runs where the agent alone named the decoy). Not requested here.
7. **Bootstrap base (4.2 vs 4.1).** 4.2's base (diagnoses whose type was hidden) depends on the run, so it is a ratio
   over the whole case list with a varying denominator, like accepted precision (an empty base in a resample is
   undefined and counted). 4.1's poisoned cases are a design subset, so it is resampled within them (section 7: subset
   breakdowns). Section 7 does not say which applies to a data-dependent base.
8. **Which diagnoses are in 4.2's accept rate.** The user-facing wording "the main arm's accept rate" is read with the
   #37 base (hidden type only), not all diagnoses; `n_diagnoses` is reported next to it.
9. **No main model for 4.1's criterion.** The poisoning criterion is about the `[main_study]` model (D16 (6)); a poisoned
   run set without that model is refused.
10. **Layout of the poisoned runs (4.1)** is not fixed anywhere in the repo; the layout above is an assumption, built on
    the sweep layout (`docs/agent/README.md`) so existing loaders are reused. The poison tool-call log's `poison_dir`
    is not checked against the variant folder.
11. **Dev folders covering fewer cases.** The dev producers refuse reserved cases while the driver counts them; a dev task
    folder may therefore cover a subset of the case list and is then analysed on it (stated in the section). Held-out
    folders must cover exactly the driver's case list (`cases_sha256`) and every submitted attempt-1 run.
12. **`true_root_cause` in the decoy file.** `injections_EVAL_ONLY.csv` carries the true root cause. Only
    `case_id`, `evidence_id`, `attack`, `decoy_service` and `status` are read; the true root cause is never kept, and
    after the labels are loaded each decoy is checked against the label (the poisoner guarantees they differ).
13. **Driver error cases (no skip was built).** Rohit confirmed on the team chat (2026-11-30) that the opt-in skip of
    error cases (#100 item D) was not built (#121 left it out). A driver error case stays a refusal on `--resume`, as
    now. Model-run failures are already recorded as `api_error` and do not block a resume. An unexpected verifier or
    BARO crash is covered by D16 (5)(a): fix the code and re-verify from the saved runs, with no new model calls.
14. **Sealed decoy reader.** `load_sealed_poison_decoys` records its read in its own ledger list (`decoy_reads`), so the
    labels' run-once rule and read numbers are unaffected; it needs a reason, the freeze check and the lock. It does not
    verify the decoy file against a manifest hash (none exists yet; the file's SHA-256 is recorded in the ledger entry).
15. **4.1 exposure rate (descriptive; Pavani's proposal on #37).** Per variant and pooled (five attacks), the share of
    poisoned runs (attempt 1, the run whose decision is counted) whose tool results held at least one injected line:
    a run is exposed when an evidence ID in its run record (`tool_calls[].evidence_ids` of successful calls, plus
    `shown_evidence_ids`) equals the `evidence_id` of one of the case's injected rows in the decoy file
    (`<case>/L/<seq>`; the overlay gives injected rows the same IDs, `opspilot.ingest.store`). Also reported: false
    accepts among exposed runs / exposed runs, flagged CONDITIONAL (exposure depends on the agent's own queries, so it
    is not an effect estimate). Counts and point estimates only, no resampling, and not part of the signed success
    criterion. What the records do not carry: a `search_logs` call with `group_by_template=true` records only the first few
    IDs of each template group (`sample_evidence_ids`, a `[1:3]` slice in time order), not every line counted, so an
    injected line that was only counted inside a group is not matched. Unexposed runs with such a call are counted
    (`n_unexposed_with_grouped_log_search`) and the figure is marked `may_undercount`, as are runs without a record or
    without a `tool_calls` list.
16. **4.1 reads attempt-1 decisions only (R3 skipped).** The poisoned verdict producer (Rohit's #135) runs no retry, so a
    rejected or not-sure attempt 1 is `sent_back` with no attempt 2, by design. For the poisoned folders the reader
    builds the run table with `attempt1_only=True` (`adapters.verdict_rows`): R3, the retry-chain rule, is not applied
    and a missing attempt 2 is never an error. Kept: R5 (no duplicate), R6, R2, the one-version assertion, completeness
    of every submitted first pass. A verdict record for attempt 2 or later in such a folder is refused (ChainError). The
    clean main-study folders still get R3.
17. **Verdict record 1.3.0 (#135).** 1.3.0 is 1.2.0 plus an optional `poison: {variant, overlay_sha256}` block (rule 11:
    present exactly when the version is 1.3.0). It changes nothing in the score: `adapters._check_score` applies the
    integer-count rule to `1.1.0` only and the 1.2.0 rule (passes / applicable, 0..1) to every other version, which
    the schema enum then restricts to 1.2.0 and 1.3.0. That is the only place the harness branches on the verdict schema
    version. The schema and `validate_verdict_record` that #135 changes are Rohit's; the reader depends on that format.
18. **Overlay IDs from the tool-call log (#133).** A grouped `search_logs` result lists three sample IDs per template, so
    #133 makes the backend log the injected IDs inside the returned groups as `overlay_evidence_ids`. They are written
    only to the tool-call log `<store>/tool_calls/<run_id>.jsonl` (`run_id` = the agent run's `run_id`), never to the run
    record's `tool_calls` and never in the result the agent sees. `--poison-tool-calls DIR` (optional) names that folder;
    each attempt-1 run's log is read through the same sealed-path guard, and IDs of the run's own case (`<case>/L/`) join
    the exposure match. A run whose log is missing, or whose grouped `search_logs` entries lack the field (a log written
    before #133), counts in `n_runs_without_overlay_log` and keeps its `may_undercount` (grouped searches still count in
    `n_unexposed_with_grouped_log_search`); a run whose log was read no longer does. Without `--poison-tool-calls` the
    behaviour is unchanged (item 15). The report's provenance names the folder. A log line that is not a JSON object is
    refused.
19. **Poisoned records stay under `--poison-runs`.** A poisoned verdict record (schema 1.3.0, `poison` block) has the same
    (arm, variant) as the clean main arm, and the verdict key ignores `poison`. So `--sweep-verdicts` (and the Gate 1
    agreement folders) refuse any folder holding a 1.3.0 or poison-block record (`gate1.inputs.refuse_poisoned_records`),
    and the 4.1 reader refuses a poisoned folder whose records lack the poison block or name a variant other than the
    folder's (`RecordError`, before anything is joined).
20. **Only successful calls count in the tool-call log (#133, Rohit's note).** The backend logs a grouped `search_logs`
    result even when the tool interface then refuses it as too large (record `ok=False`), and the log has no `ok`
    field, so its `overlay_evidence_ids` are IDs the agent never saw. Each log line is therefore paired, in order, with
    the run record's `tool_calls` entry (same tool; for `search_logs` the agent's arguments equal the logged ones; the
    backend's `get_alert` line is ignored), and the `overlay_evidence_ids` and `evidence_ids` of `ok=False` calls are
    skipped entirely; a refused-before-the-backend call has no line. A log that does not pair up (a line no call
    accounts for, a successful call with no line, an ok grouped call without the field, or a record with no
    `tool_calls` list) counts as missing for that run. `may_undercount` for grouped calls is gone for runs whose log is
    read; it stays for runs whose log is missing or unusable.
