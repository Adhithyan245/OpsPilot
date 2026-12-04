# 8. Cost and latency (RQ3)

Owner: Adhi. Status: **text drafted; results pending.** Under D8 the budget is $0 and every roster model costs $0, so
cost per case and per accepted diagnosis are 0 for every model and arm. Time takes the place of cost: G1d's tie-break
uses time per case (D9 (e)), and RQ3's measure is time per accepted diagnosis (D9 (f), metrics.md §12.4). This section
must not invent a cost.

## 8.1 What was spent

Every model call writes one cost-log line (rule 7.3): the model ID and Ollama tag, the digest, the token counts, the
latency and the cost (`src/opspilot/agent/cost.py`). Every roster model is priced at 0 (`configs/agent.toml [roster]`),
so the API spend is $0 by construction; the line count is the number of model calls actually made.

Calls from interrupted runs are kept in the cost log, never deleted (rule 7.3). The run itself is set aside in the
sweep's `abandoned/` folder, with its model calls and time counted in `abandoned/index.jsonl` (D16 (5)(b), #114). A
cost-log line cut off by a kill mid-write is moved out byte for byte to `cost_log.cutoff-<stamp>.txt` and logged, so
every later line still parses (#121, #114; one rule agreed on #127).

[RESULT: total API spend ($0) and number of logged model calls, agent and judge, including the calls of abandoned runs; Table 8.1; Adhi, from the held-out sweep's cost logs]
[RESULT: number of abandoned runs (D16 (5)(b)), agent and judge, from abandoned/index.jsonl; Table 8.1; Adhi, held-out sweep]

## 8.2 Latency per case and per accepted diagnosis

Measured per model and arm, as wall-clock seconds:
- **Time per case** = the sum of `latency_s` over all `N` saved repeat-1 runs (attempt 1), whatever their status,
  divided by `N` (D9 (e)). A missing repeat-1 run makes it **not computable**, never 0: the sweep isn't valid and is
  completed first.
- **Time per accepted diagnosis** = the arm's total time over all `N` cases divided by the number it accepted
  (D9 (f), metrics.md §12.4). An arm that accepts nothing has no value, not 0.
- **What is timed.** The agent's time per run, and the judge's own time for the judge arm. The verifier's time is not
  recorded in the verdict record, so OpsPilot's figure is the agent's time alone and is labelled so. Times are
  `latency_s`, measured with `time.perf_counter()`, which on macOS does not advance while the machine sleeps, so any
  sleep of Rohit's Mac during the runs is excluded from the measured times.
- **When the times compare.** Only because all roster models run on Rohit's Mac, one at a time, under the same load
  (D8; the condition on D9 (e) and (f)). A run made otherwise is reported apart.

[RESULT: time per case in seconds with 95% CI, per model and arm; Table 8.2; Adhi and Sonika, task 3.2]

## 8.3 What RQ3 can say

RQ3 as planned compares cost against precision across the main-study models. **The cross-model comparison is not
run:** G1d gave a single main-study model, gpt-oss-20b (D13 (c)), and D15 (4) cut the second main-study model and the
RQ3 model comparison. So RQ3 is limited to time per accepted diagnosis of that one model's arms (agent alone, LLM
judge, BARO filter, OpsPilot), on one machine (section 9, item 15). The form of the RQ3 margin is undecided (D9 (f),
`[TBD: team]`), so section 8.2's times are reported as measured, with no margin test.

Table 8.3 gives **point estimates only**: the harness computes an interval for time per accepted diagnosis, but the
frozen report does not export it, and exporting it would change `src/` after M2. For the agent-alone arm the
denominator is the submitted diagnoses; for BARO and chance, the ranked cases.

[RESULT: time per accepted diagnosis by arm for gpt-oss-20b, point estimates; Table 8.3; Adhi, scripts/cost_latency_tables.py]

## 8.4 Repeats and nondeterminism

- **No repeats in the main study.** The held-out sweep runs one repeat per case; `sweep --held-out` refuses any other
  (`src/opspilot/agent/sweep.py`), and the primary analysis uses repeat 1 and attempt 1 for every arm (metrics.md §1).
  How repeats would be summarised was left `[TBD: team]`, and the plan's repeated-run subset was cut before the
  held-out run (agreed by all four on #37, 2026-12-01/02, for lack of Mac time), so there is no repeat-based result to
  report. The cut is recorded in [deviations.md](../eval/deviations.md), "The repeated-run subset is cut (#37)".
- **Decoding is fixed but not bit-reproducible.** Every run sends a seed derived from a fixed base seed and the run's
  identity, and the temperature its Ollama build declares (none if it declares none), both recorded (rule 7.6;
  section 3.2; from agent 0.5.0, #47). Ollama still does not reproduce
  runs exactly. With the same seed and the same first prompt (gpt-oss-20b, Ollama 0.40.11, agent 0.8.1):
  - Rohit's #114 check: the output-token counts matched on the first two calls (100, 82), then differed on the
    third (109 vs 90);
  - his #131 check: the first call gave 190 output tokens in one run and 106 in the other (posted on #37, 2026-12-02).

  The likely cause is Ollama's prompt cache, not this code (section 10.5). So a rerun of a case gives a comparable
  run, not the identical one. The variation is described from these two checks, not measured. That is why the
  held-out set runs once and every verdict is replayed from stored evidence, not by re-calling the model.

## Draws from

[metrics.md](../eval/metrics.md) §1, §12.4 · [gate1_rules.md](../eval/gate1_rules.md) (roster note, §3 tier 3, §5) ·
[deviations.md](../eval/deviations.md) · [DECISIONS.md](../DECISIONS.md) D8, D9, D13, D15, D16 ·
[agent/README.md](../agent/README.md) and [RUNBOOK.md](../agent/RUNBOOK.md) (cost log, wall-clock time, §2a) ·
`configs/agent.toml`.
