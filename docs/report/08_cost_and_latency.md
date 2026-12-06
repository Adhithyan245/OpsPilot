# 8. Cost and latency (RQ3)

Owner: Adhi. Status: **held-out results in; Table 8.1's call counts pending.** Under D8 the budget is $0 and every roster model costs $0, so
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

**Table 8.1: model calls and spend, held-out, gpt-oss-20b** (one cost-log line per model call; from Rohit's read-only count of the held-out run records on his Mac (cost logs, summary and manifest files, run log; #164, 2026-12-06))

| Step | Runs | Logged model calls | Spend |
|---|---:|---:|---:|
| Agent sweep, attempt 1 (216 cases) | 216 | 4,247 | $0 |
| LLM judge (one per submitted diagnosis) | 101 | 1,207 | $0 |
| Main-arm driver, retry attempts 2 and 3 (59 cases retried) | 78 | 1,275 | $0 |
| **Main study, total** | **395** | **6,729** | **$0** |
| 4.1 poisoning sweeps (benign control and five payload families, 20 cases each) | 120 | 2,374 | $0 |

Every line parses, has `cost_usd` 0 and `price_missing` false, and names the same model digest (Table 12.1). The
counts include the calls of runs that ended in `api_error` or `turn_limit`: those runs are results, not abandoned runs.
**Abandoned runs (D16 (5)(b)): 0 in every step**: `abandoned_now` is 0 for the agent sweep, the judge and each of the
six 4.1 sweeps, and the driver's `abandonments.n_cases` is 0 (none resumed, none rerun from attempt 1), so no
abandoned-run calls are added to the totals.

## 8.2 Latency per case and per accepted diagnosis

Measured per model and arm, as wall-clock seconds:
- **Time per case** = the sum of `latency_s` over all `N` saved repeat-1 runs (attempt 1), whatever their status,
  divided by `N` (D9 (e)). A missing repeat-1 run makes it **not computable**, never 0: the sweep isn't valid and is
  completed first.
- **Time per accepted diagnosis** = the arm's total time over all `N` cases divided by the number it accepted
  (D9 (f), metrics.md §12.4). An arm that accepts nothing has no value, not 0.
- **What is timed.** The agent's time per run, and the judge's own time for the judge arm. The verifier's time is not
  recorded in the verdict record, so OpsPilot's figure is the agent's time alone and is labelled so. Times are
  `latency_s`, measured with `time.perf_counter()`, which on macOS does not advance while the machine sleeps. Where
  checked (a few runs that spanned a sleep of Rohit's Mac, not every run), latency counted only awake time; no figure
  is adjusted for sleep (verifier section 9.4a).
- **When the times compare.** Only because all roster models run on Rohit's Mac, one at a time, under the same load
  (D8; the condition on D9 (e) and (f)). A run made otherwise is reported apart.

**Table 8.2: time per case (s), held-out, gpt-oss-20b, attempt 1** (from `docs/eval/results/heldout-20261204/` (#152); 216 cases; 95% cluster-bootstrap
intervals over 70 groups, B = 10,000)

| Arm | Time per case | 95% CI | What is timed |
|---|---:|---|---|
| Agent alone | 215.9 | [202.5, 230.9] | the agent's runs |
| OpsPilot, main arm | 215.9 | [202.5, 230.9] | the agent's runs (the verifier's time isn't recorded) |
| OpsPilot, full system | 215.9 | [202.5, 230.9] | the same |
| BARO-agreement filter | 215.9 | [202.5, 230.9] | the same |
| LLM judge (gpt-oss-20b) | 256.9 | [241.6, 273.8] | the agent's runs plus the judge's own |
| BARO, chance | n/a | | not recorded for these arms |

The four arms built on the agent's diagnoses share its time, because the verifier's own time isn't recorded, so they
differ only in what they accept. The judge adds about 41 s per case. With the retry loop (a separate analysis), the
main arm's time per case summed over each case's whole chain is 291.2 s (59 of 216 cases retried, 78 retry runs).

## 8.3 What RQ3 can say

RQ3 as planned compares cost against precision across the main-study models. **The cross-model comparison is not
run:** G1d gave a single main-study model, gpt-oss-20b (D13 (c)), and D15 (4) cut the second main-study model and the
RQ3 model comparison. So RQ3 is limited to time per accepted diagnosis of that one model's arms (agent alone, LLM
judge, BARO filter, OpsPilot), on one machine (section 9, item 15). The form of the RQ3 margin is undecided (D9 (f),
`[TBD: team]`), so section 8.2's times are reported as measured, with no margin test.

Table 8.3 gives **point estimates only**: the harness computes an interval for time per accepted diagnosis, but the
frozen report does not export it, and exporting it would change `src/` after M2. For the agent-alone arm the
denominator is the submitted diagnoses; for BARO and chance, the ranked cases.

**Table 8.3: time per accepted diagnosis (s), held-out, gpt-oss-20b, attempt 1, point estimates** (time per case
÷ coverage, from `docs/eval/results/heldout-20261204/` (#152); computed with `scripts/cost_latency_tables.py`'s method)

| Arm | Coverage (accepted of 216) | Time per accepted |
|---|---:|---:|
| Agent alone | 46.8% submitted (101) | 461.7 per submitted diagnosis |
| LLM judge (gpt-oss-20b) | 34.7% (75) | 739.9 |
| OpsPilot, main arm | 12.0% (26) | 1,793.5 |
| OpsPilot, full system | 4.2% (9) | 5,181.3 |
| BARO-agreement filter | 1.9% (4) | 11,658.0 |

All of an arm's time counts against what it accepts, so the more an arm withholds, the more each accepted diagnosis
costs. On this measure the judge is the cheapest verifier arm per accepted diagnosis, about 2.4 times cheaper than
OpsPilot's main arm. Read with section 6: the judge's point estimate of precision was also higher (37.3% against
26.9%; the difference's interval, −10.4 points [−28.4, +8.9], includes zero), so on these held-out cases OpsPilot was
neither cheaper per accepted diagnosis nor shown to be more precise. These are point estimates: the frozen report doesn't export the interval.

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
