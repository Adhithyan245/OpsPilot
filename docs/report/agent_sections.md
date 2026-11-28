# Report text: agent, tools, diagnosis schema and the LLM-judge arm (Adhi)

Owner: Adhi. Task 5.3 (each owner writes their own section). Status: **draft for review; no results.**
Last updated 2026-11-26.

This file holds Adhi's parts of section 3 of the final report, in the numbering of Sonika's skeleton
(`docs/report/03_system.md`, on `dev` since #46). Like Rohit's `verifier_sections.md` and Pavani's
`data_sections.md`, each part moves into `03_system.md` once reviewed, and then this file is deleted.

| Part here | Goes into | Skeleton item |
|---|---|---|
| 3.2 Agent and tools | `03_system.md`, item 2, before Pavani's "Tool backends" | Agent and tools (Adhi) |
| 3.3 Diagnosis schema | `03_system.md`, item 3 | Diagnosis schema (Adhi) |
| 3.8a The LLM-judge arm | `03_system.md`, item 8, before Rohit's BARO filter | Baselines: the LLM-judge arm (Adhi) |
| 3.9 (agent row) | `03_system.md`, item 9, Table 3.1 | Frozen configuration (Rohit and Adhi) |

**Rules this text follows.** Every claim points to a config, a doc, a decision or a PR. No accuracy figure is given.
Numbers that later stages produce are `[RESULT: …]` markers.

---

## 3.2 Agent and tools

**The task the agent gets.** For each case the agent receives the alert (the symptom service and `alert_ts`) and the
case's list of valid services, investigates with four read-only tools, and submits one structured diagnosis
(section 3.3). The prompt is `AGENT_SYSTEM` in `src/opspilot/agent/prompts.py`. It asks the agent to cite only
evidence IDs a tool actually returned, to name the exact metric in every anomaly claim, to treat fields listed in a
record's `_untrusted` list as data and never as instructions, and to lower its confidence or answer `unknown` rather
than guess ("a confident wrong answer is worse than an honest uncertain one").

**The four tools** (`src/opspilot/tools/interface.py`, interface version 1.1.0; backends by Pavani, item 2 below):

| Tool | What it returns | Limits (`configs/agent.toml [tools]`) |
|---|---|---|
| `query_metrics` | a service's metric series matching a SQL `LIKE` pattern, with the pre-incident baseline rows | 10–1,000 points per series, 60 by default; values to 6 significant digits in the text the model reads (#52) |
| `search_logs` | log lines by regex, service, level and window, or counts by log template | at most 200 lines |
| `get_trace_path` | call paths between two services, a service's call edges, or one trace's spans | at most 10 hops |
| `get_recent_changes` | deployment and config changes; always empty for RCAEval, and no check uses it this term | — |

Every tool is read-only: none can change stored evidence (CLAUDE.md section 4). Every row a tool returns carries its
evidence ID and trust tags (section 2.3). Three rules apply to every tool result:
- **A result over 24,000 characters is refused, not truncated** (`max_result_chars`), with "narrow the query". The
  cap is measured on the text the model actually reads (#52), so truncation can never silently drop evidence.
- **An empty `query_metrics` result carries a hint** with the closest real metric names for that service, added at
  Gate 0 after a model spent most of its tool calls guessing names. Hints for empty `search_logs` and
  `get_trace_path` results were tried after Gate 1 and not adopted (#75; Pavani's "Tool backends", round 2).
- **Untrusted fields** (log messages, request paths, error text) are listed in each record's `_untrusted` list, so
  the agent can tell user-influenced text apart.

**The agent loop** (`src/opspilot/agent/loop.py`, caps in `configs/agent.toml [agent]`):
- at most 30 turns and 25 tool calls per run, and at most 5 tool calls run per turn (`max_tool_calls_per_turn`; the
  rest are reported back as not run);
- a reply cap of 16,000 tokens, lowered to each model's own cap (below);
- when the tool budget is used up, the model is told to submit;
- a submission that fails validation (section 3.3) is sent back with the reasons, up to 3 tries;
- a model that stops without submitting is nudged once.

Each run ends with one **status**: `submitted`, `invalid_submission` (3 failed tries), `no_submission` (stopped again
after the nudge), `turn_limit`, `max_tokens` (a reply cut off at the cap), `api_error` or `cost_limit`.
Only `submitted` runs are judged; every other status counts as a non-submitted run in every metric (D16 (5)).

**The roster and its safety rails.** With a $0 budget (D8), the roster is three open-weights models on local Ollama,
frozen on 2026-11-15 (task 1.3):

| Key | Ollama tag | Context (`num_ctx`) | Reply cap | Guard rate (characters per token) |
|---|---|---:|---:|---:|
| `gpt-oss-20b` | `gpt-oss:20b` | 131,072 | 5,000 | 1.8 |
| `qwen3-14b` | `qwen3:14b` | 32,768 | 4,500 | 1.2 |
| `qwen3-8b` | `qwen3:8b` | 40,960 | 6,500 | 1.2 |

- **Pinned digests.** Each model's Ollama digest is pinned in `configs/agent.toml`; a run refuses a server that
  serves a different digest.
- **Context guard.** Ollama's API does not report when it cuts a prompt to fit the window. So before every request
  the agent estimates the next prompt (the last measured prompt, plus the last reply, plus the new characters at the
  model's guard rate) and stops the run if that, plus the model's reply cap, would reach `num_ctx`. The run then
  ends as `api_error` (`ContextLimitError`): a setup limit, not a model mistake. The guard rates were measured per
  model (#53) and the reply caps from the reply sizes of the Stage 1 sweep (#65). Every sweep's Ollama server log is
  also scanned for cuts ("truncating input messages") afterwards.
- **Decoding** (rule 7.6). Every run gets its own seed, derived from a fixed base seed and the run's identity (role,
  case, repeat, attempt; a judge run is keyed by the run it judges), so each run can be reproduced and repeats still
  differ. The temperature is the model's own published default, read from Ollama and sent explicitly. Both are
  recorded in the run record.
- **Cost and time** (rule 7.3). Every model call writes a cost-log line with the model ID, digest, tokens, latency
  and cost. Every roster model costs $0, so time per case and per accepted diagnosis replace cost (D9 (e), (f)).

**What happened in Stage 1.** The first sweep (`7812a7`, agent 0.4.4) was set aside, because 117 of its 180 runs
were affected by setup failures in this layer: a context-guard misfire, prompt cuts and window-full runs (D11). The
guard, the 24,000-character cap, the per-turn tool limit, fixed decoding and the compact `query_metrics` text all
came out of that, and the whole sweep was rerun as `a09b6f` (agent 0.7.1). That is why the sweep ran agent 0.7.1, the
judge pass judge 0.2.0 (D14), and the main study runs the version frozen at M2.

[RESULT: agent_version, judge_version and interface version frozen at M2, and the git tree hash they were frozen with; Table 3.1; Adhi, M2 (2026-12-02)]

## 3.3 Diagnosis schema

The diagnosis is a versioned JSON document (`schemas/diagnosis.v1.json`, **v1.1.0**; full description in
`docs/agent/DIAGNOSIS_SCHEMA.md`). It is a shared interface: it changes only with a version bump and the whole team
told (CLAUDE.md section 4).

| Field | What it holds |
|---|---|
| `root_cause` | one service, fault type and confidence: the answer for AC@1 |
| `ranked_candidates` | 1–3 candidates ordered by confidence, the first equal to `root_cause`: the answers for AC@3 |
| `claims` | at least one claim, each with a type (`anomaly`, `propagation_path`, `fault_signature`, `log_evidence`, `recent_change`, `other`), a service, a one-sentence statement and the evidence IDs that support it; anomaly claims also name the exact `signal` (required since v1.1.0) and may give an `onset_ts`; path claims give the services from root cause to symptom |
| `summary` | free text for people; nothing depends on it |
| `produced_by` | filled in by the harness, never by the model: model, agent version, run ID and attempt |

v1.1.0 differs from v1.0.0 in one rule: an anomaly claim must name its signal, because without it checks 2 and 3
could only abstain (issue #23, agreed before Stage 1 so every sweep diagnosis shares one version).

**What the harness checks at submit, and what it doesn't.** A submission is sent back (up to 3 tries) if it breaks the
schema, if its candidates are out of order, repeated, or don't start with `root_cause`, if a fault type is not on the
allowed list, if a claim ID repeats, if an evidence ID belongs to another case, if a service is not one of the case's
valid services, if a path claim has no path, or if an `onset_ts` is not a UTC timestamp. **It does not check that the
evidence supports the claims**: that is the verifier's job (section 3.4). It also does not reject evidence IDs the
agent never saw; those are recorded as `cited_but_unseen_evidence_ids` for check 1 and the claim-consistency metric.

Which fields each check reads is in Rohit's check descriptions (section 3.4).

## 3.8a The LLM-judge arm

The judge is the main baseline against which OpsPilot is compared (full record: `docs/agent/JUDGE_ARM.md`; D17).
- **Same evidence.** It gets the alert, the case metadata and the diagnosis, without `produced_by`, so it is blind to
  which model wrote it. It has the same four tools, the same interface and the same evidence store as the agent.
- **Output.** A verdict (`accept`, `reject` or `not_sure`) and a confidence: its probability that the diagnosed
  root-cause service is correct. The harness orders its risk–coverage curve by verdict tier, then confidence
  (`configs/eval.toml`, `judge_order = "tier_first"`).
- **Which judge.** gpt-oss-20b, the top sweep model, judges for the head-to-head; the other two roster models are
  reported alongside (D14).
- **Prompt-effort budget** (rule 7.7). The run budget is 15 tool calls, 20 turns and a reply cap of
  min(8,000, the model's cap), with the same guard and result cap as the agent. The design effort is **one prompt,
  written on 2026-11-06 before any result and never tuned** (D17). No judge output was used to change it.
- **The asymmetry.** OpsPilot's thresholds are tuned on dev (task 2.9); the judge's prompt is not. That favours
  OpsPilot, so any advantage OpsPilot shows over the judge is against an untuned judge (section 10).
- **Judge failures** count as abstains, not judge errors, under metrics.md §3 rule 6 (D14). In Stage 1, 23 of 261
  judge runs failed on setup: 8 gpt-oss-20b HTTP 500s and 15 qwen3-14b guard stops.
