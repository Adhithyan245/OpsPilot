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

## Change (this PR, backend side)

`EvidenceTools.search_logs_hint(case_id, service)` and `EvidenceTools.trace_path_hint(case_id, source, target,
max_hops)` return a one-line hint for an **empty** result, for the interface to attach as `hint` next to
`_metric_hint` (Adhi wires it and bumps interface 1.1.0 → 1.2.0 and the agent version):

- search_logs: log line counts by level for the service asked about, in the whole case, with a note when lines
  have no level ("search them with `query` instead"), or "no log lines at all for this service".
- get_trace_path: "source and target are the same service", "this case has no trace data" (e.g. Sock Shop), "has no edges in this case's call graph", or "no
  path within N hops", with each service's edge count.

Conditions (Adhi and Rohit): names and counts only, from this case's store, about the service asked; **no
evidence IDs, no data values, no times, onsets or anomaly information**, so a hint can't be cited and check 1's
seen set is unchanged. The helpers are not tool calls (not logged). The tool functions themselves are unchanged,
so every result that has data is byte-identical. `tests/test_backend_hints.py` checks all four on dev cases
outside the reserved list.

## Measuring it (after Gate 1, before any main-study run)

On dev cases outside the reserved and pilot lists only (D6), run by the run operator on real Ollama (D10), and
compared on **tool-call behaviour only**: empty calls, repeated calls, turns used and run statuses, never accuracy,
so nothing touches the Gate 1 inputs or the labels.
