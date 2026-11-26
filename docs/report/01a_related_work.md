# 1a. Related work

Owner: **team, to be assigned.** Status: **outline only.** No text is written, and no citation is made from
memory. Each item below is a topic to cover; sources are to be found, checked and cited by the owner
(CLAUDE.md §0.1, §0.5: do not state what cannot be traced).

## Outline

1. **Root-cause analysis for microservices.** Statistical and graph-based methods, including BARO (the baseline
   here) and its use in RCAEval; what these methods output and how they are scored (AC@k).
2. **Benchmarks.** RCAEval (RE2, RE3) and its data; other public RCA benchmarks considered and why they were not used
   (the OpenRCA 2.0 and RCABench findings are in [RCABENCH_CHECK.md](../data/RCABENCH_CHECK.md) and decision D1).
3. **LLM agents for incident investigation and RCA.** Tool-using agents over observability data; reported accuracy
   and failure behaviour.
4. **LLM-as-judge and verification of model outputs.** Judges as verifiers, their calibration and bias; deterministic
   or rule-based verification of model claims.
5. **Selective prediction and abstention.** Risk–coverage curves and accepted-answer precision at matched coverage.
6. **Prompt injection and untrusted telemetry.** Injection through logs and other tool outputs; defences such as
   prompt guards and sanitization (the DiagGuard-prompt and sanitization arms are defined in the Revised Proposal,
   which is not in the repository).
7. **Positioning.** What is new here: a deterministic, agent-agnostic verifier compared with a judge and a BARO filter
   at matched coverage on held-out data.

## Draws from

[PROJECT_PLAN.md](../PROJECT_PLAN.md) · [docs/data/RCABENCH_CHECK.md](../data/RCABENCH_CHECK.md) ·
[docs/verifier/baro_filter_plan.md](../verifier/baro_filter_plan.md) (where BARO comes from) ·
[docs/data/POISONED_LOGS.md](../data/POISONED_LOGS.md) (threat model). References to papers are to be added by
the section owner from the papers themselves.
