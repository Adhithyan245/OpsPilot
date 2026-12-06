# 1. Introduction

Owner: Sonika. The motivating-case text is Adhi's (Stage E, task E.1; D15 (4) cuts all of Stage E; the motivating case is an example, not a measurement). Status: **outline.**

## Outline

1. **The problem.** LLM agents can investigate a microservice incident with read-only tools and produce a
   root-cause diagnosis; a wrong diagnosis that sounds confident is costly. Who checks it?
2. **Motivating case.** One dev case, `re2-tt-004`, with every recorded run, its diagnosis and confidence, and the
   dev label: [motivating_case.md](motivating_case.md).
   It is an example, not a measurement: one case, run while the agent and its settings were still
   changing. Rates come from the Stage 1 sweep (section 5).
3. **What OpsPilot is.** A deterministic, agent-agnostic verifier: it runs deterministic checks against stored
   evidence and returns Accept, Reject or Not sure (CLAUDE.md §1; section 3).
4. **Core question** (verbatim from PROJECT_PLAN §1): at matched coverage, does a deterministic verifier accept
   fewer wrong or unsupported diagnoses than an LLM-judge verifier and a BARO-agreement filter, on held-out
   RCAEval cases? RQ2 (poisoning) and RQ3 (cost) are named in the plan; their full wording is in the Revised
   Proposal, which is not in this repository and is not guessed here.
5. **What the study delivers** (the four success outcomes, PROJECT_PLAN §1): a tested reproducible package; a Stage
   1 comparison and a written Gate 1 decision; a held-out comparison with risk–coverage curves and 95% intervals;
   an honest answer, positive or negative.
6. **Scope in one paragraph**: the Must, Should, Could and Out tiers; the open-weights change (section 9.1).
7. **Headline result.** On the 216 held-out test cases, with one open-weights model (`gpt-oss-20b`), the answer to the
   core question is negative as measured: neither success criterion is met. At OpsPilot's own accept coverage
   (c_ops, 12.0%), OpsPilot's accepted-answer precision is −15.93 points [−36.36, +5.20] against the LLM judge and
   −17.52 points [−39.14, +4.97] against the BARO-agreement filter; the threshold was +5 (section 6). The matched
   target c* = 0.5 was not reachable for these arms. At c_ops the judge is scored on its most confident 12.0% of
   cases, not at its own operating point (34.7% accepted), which is why the gap is larger than the per-arm table's
   26.9% against 37.3%. Both intervals include 0, so OpsPilot is not shown to be worse either.
8. **Reader's guide** to the sections.

## Draws from

[PROJECT_PLAN.md](../PROJECT_PLAN.md) §1, §2, §9 · [CLAUDE.md](../../CLAUDE.md) §1–§2 · [motivating_case.md](motivating_case.md)
· [DECISIONS.md](../DECISIONS.md) D8.
