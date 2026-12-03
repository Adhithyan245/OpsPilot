# Tool backend, round 2: what the sweep's tool calls show (Pavani)

Task: "optimize the tool query backends" (TEAM_PLAN, data workstream), second round, on the tool-call logs of
sweep `sweep-20261120T015320Z-a09b6f` (`data/store/tool_calls/<run_id>.jsonl`, D10 log path). The 159 logs are
the non-reserved runs only (Rohit's bundle already left out the 21 runs on the 7 reserved cases, D6). No label,
diagnosis or verdict was read; only the logged tool, arguments, latency and evidence counts.

## Speed is not the problem

2,249 tool calls spent **30.1 s** in the backend in total, against about 10.5 h of model time for the sweep.
Median latency by tool: query_metrics 9.9 ms, get_trace_path 9.3 ms, search_logs 7.1 ms, get_alert 7.1 ms,
list_metrics 2.4 ms. The slowest calls (230–370 ms) were get_trace_path asking for a path from a service to itself.
Making the backend faster would not change a run's time.

## Empty results are

| tool | calls | empty | main reason (counts from the logs and the store) |
|---|---:|---:|---|
| query_metrics | 990 | 264 (27%) | names that don't exist: `request_latency` 59, `response_time` 42, `error_rate` 24, `%http%` 21 |
| search_logs | 435 | 406 (93%) | a `level` filter on lines that have no level, or not that level (ERROR 249, INFO 53, WARN 47); a query that matched nothing 44; no logs for that service 13 |
| get_trace_path | 276 | 100 (36%) | source equals target 60; no path between the two services 31 |
| (any) | | 227 (10%) | exact repeats of a call already made in the same run |

25.7% of all log lines in the store (12.8 M of 49.9 M) have no level at all, so a `level` filter can never
match them. query_metrics already gets a hint when it matches nothing (`ToolInterface._metric_hint`, added
at Gate 0), and the 27% above happened with that hint: the models kept guessing names anyway. So the gain
from more hints is not known in advance; it is measured (below).

## What was tried (PR #75, closed, not merged)

[PR #75](https://github.com/Adhithyan245/OpsPilot/pull/75) added `EvidenceTools.search_logs_hint(case_id, service)`
and `EvidenceTools.trace_path_hint(case_id, source, target, max_hops)`: a one-line hint for an **empty** result,
attached by the interface as `hint` next to `_metric_hint`.

- search_logs: log line counts by level for the service asked about, in the whole case, with a note when lines
  have no level ("search them with `query` instead"), or "no log lines at all for this service".
- get_trace_path: "source and target are the same service", "this case has no trace data" (e.g. Sock Shop), "has
  no edges in this case's call graph", or "no path within N hops", with each service's edge count.

Conditions (Adhi and Rohit): names and counts only, from this case's store, about the service asked; **no
evidence IDs, no data values, no times, onsets or anomaly information**, so a hint can't be cited and check 1's
seen set is unchanged. The tool functions themselves were unchanged, so every result with data stayed
byte-identical.

## Result (after Gate 1, before any main-study run)

Rohit's real-Ollama test on #75 at `bf14c29`
([review](https://github.com/Adhithyan245/OpsPilot/pull/75#pullrequestreview-6051619647)): gpt-oss-20b, 6 dev
cases outside the reserved and pilot lists (D6), dev against dev + #75, same seed, compared on tool-call
behaviour only, never accuracy.

- The conditions held: 57 hints seen, none with an evidence ID, timestamp or value; all 79 data-returning calls
  byte-identical under both versions; check 1's seen set unchanged in all 6 runs; 242/242 Ollama requests 200.
- Behaviour, on 5 clean pairs (a sixth had a cold-cache first reply and is left out): empty search_logs went from
  19 of 21 to 19 of 24, and runs got a little longer (91 → 102 turns). The model sometimes acted on a hint and
  sometimes ignored it. With n = 5 and one seed this shows no direction, and no benefit.
- Rohit also noted that per-service WARN and ERROR counts would give the model a weak anomaly signal it cannot
  cite.

**Outcome (proposed by Pavani on #75, agreed by Adhi on #83 and in the team chat, 2026-11-25):** #75 is not merged for the main study. The tools stay as
they were at Gate 1 (interface 1.1.0), so the main study uses the same tools as the Stage 1 measurements. #75
was closed unmerged on 2026-11-28 (the branch `pavani/empty-result-hints` is kept). The report gives round 2 as a
finding: 93% of search_logs calls came back empty, a quarter of log lines have no level, and the hints didn't help.

**Future work.** Making empty results useful is left for after this term. A hint would need to say why a result is
empty (for example, that a level filter can't match lines with no level, or that a trace path from a service to
itself is not a path) without giving per-service counts the model can't cite, and it would need a larger test than
5 pairs before it could change the main study's tools.
