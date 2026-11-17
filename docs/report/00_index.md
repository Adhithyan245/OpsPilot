# OpsPilot final report (task 5.3): index and status

**Report status: SKELETON. No results are in it.** The held-out test set is sealed and has not been run
(Stage 3 has not started), the Stage 1 sweep and the Gate 1 decision record are not written, and every number
that depends on them is a marked placeholder. Last updated 2026-11-16.

Assembly: Sonika (task 5.3). Everyone writes their own section (TEAM_PLAN). Section files are Markdown, one per
section, in this folder. Section numbers are stable: other sections refer to them (for example "section 4.9").

## How placeholders work

Every result that is not known yet is written as `[RESULT: <metric>; <table or figure>; <source task or owner>]`
(shown here in code so this page is not counted). No number is ever written in its place until the task that
produces it has run. Two more markers exist: `[PENDING: <what is open, and who>]` for an undecided setting or
decision, and `[DATE: <who fills it>]` for a date still to be written. List what is left, grouped by kind, with:

```bash
python scripts/list_report_placeholders.py
```

`--fail-if-any` exits 1 while any RESULT, PENDING or DATE marker remains, so it can gate the final submission
(task 5.4). A marker that does not follow its form is reported as malformed (exit 2).

## Sections

| # | File | Owner | State |
|---|---|---|---|
| 1 | [01_introduction.md](01_introduction.md) | Sonika (motivating case: Adhi) | outline; links the motivating case, which arrives with PR #44 |
| 1a | [01a_related_work.md](01a_related_work.md) | team, **to be assigned** | outline only |
| 2 | [02_problem_and_data.md](02_problem_and_data.md) | Pavani | outline with pointers |
| 3 | [03_system.md](03_system.md) | Adhi (agent), Rohit (verifier, router, audit), Pavani (store) | outline with pointers |
| 4 | [04_evaluation_design.md](04_evaluation_design.md) | Sonika | **written** (no results; open items marked) |
| 5 | [05_results_stage1_gate1.md](05_results_stage1_gate1.md) | Sonika (sweep runs: Adhi) | outline; results pending task 1.4 to 1.8 and Gate 1 |
| 6 | [06_results_heldout.md](06_results_heldout.md) | Sonika | outline; results pending Stage 3 (M2 first) |
| 7 | [07_robustness.md](07_robustness.md) | Sonika and Pavani (poisoning), Rohit (hidden fault), Adhi (DiagGuard arms) | outline; Should tier, pending Stage 4 |
| 8 | [08_cost_and_latency.md](08_cost_and_latency.md) | Adhi | outline; cost is $0 (D8), so RQ3 is open |
| 9 | [09_deviations_limitations.md](09_deviations_limitations.md) | Sonika | **written** |
| 10 | [10_threats_to_validity.md](10_threats_to_validity.md) | Sonika | **written** |
| 11 | [11_conclusion.md](11_conclusion.md) | Sonika; roadmap: Adhi | outline; roadmap draft in [enterprise_roadmap.md](enterprise_roadmap.md) |
| 12 | [12_reproducibility_appendix.md](12_reproducibility_appendix.md) | Rohit and Pavani | outline with pointers |

## Decisions the report depends on that are still open

Reported as open wherever they matter; none is filled in with a guess (CLAUDE.md §0.2):

- the RQ3 cost-precision margin;
- G1d's tie-break under the $0 budget (time per case is a proposal only);
- G1f's planned runs, repeats and reduced repeats;
- G1c's failure-mode taxonomy, sample size, tie-break and agreement threshold;
- Gate 1 §0: whether rules compare point estimates or interval bounds.

Everything else Gate 1 and the success thresholds set was signed off on 2026-11-15 (#22); see
[section 4.10](04_evaluation_design.md#410-status-of-each-definition).

## Rules every writer follows

- Never read, open, print or copy `splits/test*`, `data/sealed/` or `data/*.zip`. Held-out numbers come only from
  Stage 3's single run (CLAUDE.md §7.1, §7.5).
- Every claim must trace to a plan, a decision, a repo document or a run record. No invented numbers, thresholds,
  model IDs or prices (CLAUDE.md §0).
- Report negative results as found; never re-run or tune to improve a number.
- Say "the study's answer applies to open-weights agents" wherever a conclusion is stated (section 9.1).
- The Revised Proposal is not in the repository; do not guess its contents.
