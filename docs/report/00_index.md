# OpsPilot final report (task 5.3): index and status

**Report status: DRAFT. Gate 1 results are in (section 5), and the main study has run once on the 216 test cases.**
Its results are in `docs/eval/results/heldout-20261204/` (main study) and `docs/eval/results/heldout-20261205-4_1/`
(task 4.1, with its README.md). Scope was cut by D15 (Stage E, the DiagGuard-prompt and sanitization arms, the
second main-study model). Last updated 2026-12-06.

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
| 1 | [01_introduction.md](01_introduction.md) | Sonika (motivating case: Adhi) | outline; links the motivating case |
| 1a | [01a_related_work.md](01a_related_work.md) | team, **to be assigned** | outline only |
| 2 | [02_problem_and_data.md](02_problem_and_data.md) | Pavani | **written** (no held-out results) |
| 3 | [03_system.md](03_system.md) | Adhi (agent), Rohit (verifier, router, audit), Pavani (store) | outline with pointers |
| 4 | [04_evaluation_design.md](04_evaluation_design.md) | Sonika | **written** (no results; open items marked) |
| 5 | [05_results_stage1_gate1.md](05_results_stage1_gate1.md) | Sonika (sweep runs: Adhi) | **written** from the Gate 1 decision record (dev only) |
| 6 | [06_results_heldout.md](06_results_heldout.md) | Sonika | held-out results from the single run on 216 test cases (see the file for what is still open) |
| 7 | [07_robustness.md](07_robustness.md) | Sonika and Pavani (poisoning), Rohit (hidden fault); DiagGuard arms cut (D15) | Should tier; 4.1 and 4.2 results from the held-out run, a small subset only for 4.1 (D15) |
| 8 | [08_cost_and_latency.md](08_cost_and_latency.md) | Adhi | outline; cost is $0 (D8); one model only (D15), so RQ3 has no model comparison |
| 9 | [09_deviations_limitations.md](09_deviations_limitations.md) | Sonika | **written**, updated for everything since Gate 1 sign-off (9.5 to 9.12) |
| 10 | [10_threats_to_validity.md](10_threats_to_validity.md) | Sonika | **written** |
| 11 | [11_conclusion.md](11_conclusion.md) | Sonika; roadmap: Adhi | items 1–2 filled from the held-out results, the rest an outline; roadmap draft in [enterprise_roadmap.md](enterprise_roadmap.md) |
| 12 | [12_reproducibility_appendix.md](12_reproducibility_appendix.md) | Rohit and Pavani | outline with pointers |

## Decisions the report depends on that are still open

Reported as open wherever they matter; none is filled in with a guess (CLAUDE.md §0.2):

- the RQ3 cost-precision margin (its form; with one model there is no model comparison, D15);
- G1c's tie-break for equal counts (checks 4 and 7 tie at 0).

Closed since the skeleton: G1d's tie-break and RQ3's quantity (D9 (e), (f)), G1f (not triggered, D14), G1c's taxonomy
and agreement threshold (D13), and point estimates versus bounds (point estimates decide, chosen after the results were
seen, D15 (6)).

Everything else Gate 1 and the success thresholds set was signed off on 2026-11-15 (#22) or decided since (D9 to D18); see
[section 4.10](04_evaluation_design.md#410-status-of-each-definition).

## Rules every writer follows

- Never read, open, print or copy `splits/test*`, `data/sealed/` or `data/*.zip`. Held-out numbers come only from
  Stage 3's single run (CLAUDE.md §7.1, §7.5).
- Every claim must trace to a plan, a decision, a repo document or a run record. No invented numbers, thresholds,
  model IDs or prices (CLAUDE.md §0).
- Report negative results as found; never re-run or tune to improve a number.
- Say "the study's answer applies to open-weights agents" wherever a conclusion is stated (section 9.1).
- The Revised Proposal is not in the repository; do not guess its contents.
