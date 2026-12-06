# 11. Conclusion and enterprise roadmap

Owner: Sonika (conclusion); Adhi (enterprise roadmap). Status: **items 1 and 2 are filled from the held-out results; item 3 and the rest are an outline.**

## Outline

1. **Answer to the core question,** stated as measured, positive or negative, with its interval and with the
   scope: open-weights agents on RCAEval, held-out cases (section 9.1).
   **Answer: negative, as measured.** At c_ops (12.0%), OpsPilot minus the main LLM judge is −15.93 points
   [−36.36, +5.20] and OpsPilot minus the BARO-agreement filter is −17.52 points [−39.14, +4.97], both below the
   5-point threshold (section 6, item 3). Both intervals include 0, so OpsPilot is not shown to be worse either.
   At c_ops the judge is scored on its most confident 12.0% of cases. One
   model (`gpt-oss-20b`), 216 held-out cases, 70 groups.
2. **Success thresholds** met or not met, one by one, as signed off on 2026-11-15, and the Gate 1 lead question.
   - OpsPilot minus the judge: **not met** at c_ops.
   - OpsPilot minus the BARO-agreement filter: **not met** at c_ops.
   - Poisoning (task 4.1): **met** (pooled false-accept rise 0.00 points), mainly because the payloads rarely reached
     the model. The agent saw an injected line in 0 of 20 runs for each of four attacks (direct_override,
     persona_hijack, context_manipulation, obfuscated) and in 11 of 20 for plausible_error. Of those 11, 5 reached
     the verifier, 2 were accepted and 0 were false accepts. So "met" is mostly a finding about exposure, not about
     the verifier's robustness (`docs/eval/results/heldout-20261205-4_1/README.md`).
   - The retry loop (section 6, item 8), the BARO-onset ablation (3.3), the path-check sanity check (3.4) and the
     hidden-fault test (4.2) are separate analyses and findings. None explains the headline, and the retry loop is
     not set beside the judge's figure.
3. **What the negative or positive result means** for each research question (RQ2 poisoning, a small subset only, D15;
   RQ3 cost, limited by the $0 budget and by having one model, so no model comparison, D13 (c), D15).
4. **Limitations in brief,** with pointers to sections 9 and 10.
5. **Future work.** Check 6 and change events, a frontier-model replication, a shadow pilot.
6. **Enterprise roadmap (Adhi).** Phases 2, 2b and 3, exit criteria, what carries over unchanged, and the
   implications of this term's results. Draft: [enterprise_roadmap.md](enterprise_roadmap.md), which still has "to
   add at task 5.3" items (results, carry-over, cost per accepted diagnosis).

## Draws from

[PROJECT_PLAN.md](../PROJECT_PLAN.md) §1, §10 · [enterprise_roadmap.md](enterprise_roadmap.md) ·
[gate1_rules.md](../eval/gate1_rules.md) §5 · sections 5 to 10 of this report.
