# 1. Introduction

Owner: Sonika. The motivating-case text is Adhi's (Stage E, task E.1). Status: **outline.**

## Outline

1. **The problem.** LLM agents can investigate a microservice incident with read-only tools and produce a
   root-cause diagnosis; a wrong diagnosis that sounds confident is costly. Who checks it?
2. **Motivating case.** One dev case, `re2-tt-004`, with every recorded run, its diagnosis and confidence, and the
   dev label: [motivating_case.md](motivating_case.md).
   > **Note: this file arrives with PR #44** (Adhi's Stage E branch). Until that PR merges, the link is dead on
   > this branch. It is an example, not a measurement: one case, run while the agent and its settings were still
   > changing. Rates come from the Stage 1 sweep (section 5).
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
7. **Headline result.** [RESULT: one-sentence answer to the core question with the matched-coverage precision difference and its 95% interval; Table 6.2; Sonika, task 3.2]
8. **Reader's guide** to the sections.

## Draws from

[PROJECT_PLAN.md](../PROJECT_PLAN.md) §1, §2, §9 · [CLAUDE.md](../../CLAUDE.md) §1–§2 · [motivating_case.md](motivating_case.md)
(PR #44) · [DECISIONS.md](../DECISIONS.md) D8.
