# 8. Cost and latency (RQ3)

Owner: Adhi. Status: **outline; results pending.** Under D8 the budget is $0 and every roster model costs $0, so
cost per case and per accepted diagnosis are 0 for every model and arm. RQ3 and G1d's tie-break use time instead of cost (D9 (e) and (f), 2026-11-17; section 4.9). The RQ3 margin is **open:
to be decided**. This section must not invent a cost.

## Outline and placeholders

1. **What was spent.** The cost log under D8: every call priced at 0, with the model ID and tag in the cost log and the weights digest in each run record.
   [RESULT: total API spend and number of logged model calls; Table 8.1; Adhi, cost log]
2. **Latency per case and per accepted diagnosis,** per model and arm (agent latency; judge adds its own time;
   verifier time is not yet recorded in the verdict record, so only the agent part is reported and labelled so).
   [RESULT: latency per case in seconds with 95% CI, per model and arm; Table 8.2; Adhi and Sonika, task 3.2]
   [RESULT: latency per accepted diagnosis, per arm; Table 8.2; Adhi and Sonika, task 3.2]
3. **Time as a stand-in for cost (only if the team decides it).** A proposal, not a decision. If adopted, define it
   here exactly and give the RQ3 comparison; if not, say RQ3 cannot be assessed on cost.
   [RESULT: RQ3 outcome and margin, or a statement that it is not assessable; Table 8.3; Adhi, decision pending]
4. **Repeats and nondeterminism.** [RESULT: results on the repeated-run subset; Table 8.4; Adhi, repeat runs]

## Draws from

[metrics.md](../eval/metrics.md) §12.4 · [gate1_rules.md](../eval/gate1_rules.md) (roster note, §3 tier 3, §5) ·
[deviations.md](../eval/deviations.md) · [DECISIONS.md](../DECISIONS.md) D8 ·
[agent/README.md](../agent/README.md) and [RUNBOOK.md](../agent/RUNBOOK.md) (cost log, wall-clock time) ·
`configs/agent.toml`.
