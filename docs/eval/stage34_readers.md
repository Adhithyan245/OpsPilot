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
| `--poison-runs ROOT --poison-decoys ROOT` | 4.1 | `ROOT/<variant>/` = a sweep folder (`manifest.json` kind `agent_sweep`, `<model>/<case>.json`) plus `ROOT/<variant>/verdicts/`; the poison output's `<variant>/injections_EVAL_ONLY.csv` |

`DIR` is the task folder `<verifier dir>/stage34_dev/<task>-<verifier sha12>-<cases sha12>/` (dev) or its held-out
equivalent. A dev folder (`mode: dev`) is refused in a held-out analysis and the reverse.

## Order, and the dependency on #118

`stage34.load_stage34_inputs` reads and validates every input and is given no label; the analysis functions take the
labels as an argument. In `run_main_study` the loading call sits right after the verifier-input checks and before
anything label-dependent. PR #118 (`sonika/main-study-hooks`, `--final-test` through the sealed loader) is **not on
dev yet**, so this branch has no `--final-test` path: the loaders already take `final_test` (strict coverage and mode
checks) and the driver passes `final_test=False`. When #118 merges, `final_test` is passed through, and the one
conflict to resolve is the call's position: keep `load_stage34_inputs` **before** `load_sealed_inputs`, so a malformed
input never uses up the read.

## What each section reports

* **3.3**: AC@1 and AC@3 of BARO-onset, of main BARO, and onset minus main with the interval of the per-resample
  differences, on the headline's resamples (same cases, seed and groups). Tie-aware credit as metrics.md section 10.
* **4.2**: per model and condition: the main arm's accept rate (`n_accept / n_hidden_type`, the #37 rule: only the
  diagnoses whose claimed type was hidden are in the base) and the share of those accepts that are wrong
  (`n_wrong_accept / n_accept`, label join). Both record shapes of PR #117 are accepted.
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
    `case_id`, `attack`, `decoy_service` and `status` are read; the true root cause is never kept, and after the labels
    are loaded each decoy is checked against the label (the poisoner guarantees they differ).
