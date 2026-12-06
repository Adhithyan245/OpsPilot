# Report text: agent, tools, diagnosis schema and the LLM-judge arm (Adhi)

Owner: Adhi. Task 5.3 (each owner writes their own section). Status: **draft for review; no results.**
Last updated 2026-12-01 (held-out run, interrupted runs and poisoned sweeps: #101, #112, #114, #129, #131).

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
  differ. The temperature is the default each model's Ollama build declares, read from `/api/show` on the run's
  first request and sent explicitly; if a build declares none, none is sent, and `temperature_source` records which
  case applied (`src/opspilot/agent/models.py`). Seed and temperature are recorded in the run record. Fixed decoding
  is in place from agent 0.5.0 (#47).
- **Cost and time** (rule 7.3). Every model call writes a cost-log line with the model ID, digest, tokens, latency
  and cost. Every roster model costs $0, so time per case and per accepted diagnosis replace cost (D9 (e), (f)).

**What happened in Stage 1.** The first sweep (`7812a7`, agent 0.4.4) was set aside, because 117 of its 180 runs
were affected by setup failures in this layer: a context-guard misfire, prompt cuts and window-full runs (D11). The
guard, the 24,000-character cap, the per-turn tool limit, fixed decoding and the compact `query_metrics` text all
came out of that, and the whole sweep was rerun as `a09b6f` (agent 0.7.1). That is why the sweep ran agent 0.7.1, the
judge pass judge 0.2.0 (D14), and the main study runs the version frozen at M2.

**Interrupted runs** (D16 (5)(b), #114). A run cut short by a crash, a kill or a machine restart leaves cost-log lines
but no saved record. On resume, the sweep and the judge pass set such a run aside before redoing its case from
scratch with the same seed:
- its tool-call log moves to the sweep's `abandoned/<run_id>/`;
- one entry (case, model, model calls, time) goes into `abandoned/index.jsonl`, which no analysis reads;
- its cost-log lines stay where they are (rule 7.3).

Records are written atomically (a temporary file, then a rename), so a kill mid-write never leaves a half-written
record that a resume would take as done. A cost-log line cut off mid-write is logged, saved byte for byte to
`cost_log.cutoff-<stamp>.txt` and cut from the log, the same rule as the main-arm driver (#121, #127). Rohit's
real-Ollama check (a `kill -9` mid-case, then a resume) confirmed each step (#114, 2026-11-30).

**The held-out run** (task 3.1; #101, #112, #129). The agent sweep and the judge pass run on test cases only through
one entry point, `guards.open_held_out()`, in this order:
1. **The code and config in use must be the frozen ones.** The `opspilot` package must be imported from the
   checkout's own `src/`, and the agent config must be `configs/agent.toml`, not an `OPSPILOT_AGENT_CONFIG` override
   (#129). The freeze check hashes exactly those files.
2. **The M2 freeze check.** Every live config hash, the `src/` tree hash and the versions must equal the committed
   freeze record (rule 7.4).
3. **Only then are the test case IDs read** (`splits/test.csv`, IDs only; the labels stay sealed with Sonika, rule 7.1).

The pass this returns can't be built anywhere else, and every held-out model call needs one. The held-out set runs
once (rule 7.5):
- the first held-out sweep records its folder, freeze record and model keys in a committed marker
  (`docs/agent/held_out_sweep.json`);
- a resume needs the same folder, freeze record and models;
- a marker that git history shows was committed refuses a new claim, even if it was deleted;
- a lock stops a second sweep in the same checkout;
- the judge pass claims once in the same marker, and runs the freeze check before reading any held-out diagnosis.

The verifier producers check against the same marker (#134).

**Poisoned-log sweeps** (task 4.1, D15 (4); #131). For the poisoning evaluation the agent reads one payload variant
of Pavani's log overlay through the same tools (`EvidenceTools(poison_dir=...)`). It reads only the overlay's
`logs/`, never the file that names the injected lines.
- **On dev cases** (`--poison-dir`), for the dry run.
- **On test cases** (`--held-out --poison <variant>`), only once the main held-out sweep is claimed and its marker
  committed:
  - the freeze check runs first;
  - the drawn 20-case subset is then read (IDs only) and must match the draw's committed SHA-256 and
    `[poisoning] subset_size`;
  - each variant runs once, under its own claim in the same marker;
  - its folder is named after the variant (`--out $POISON_RUNS/<variant>`, the layout the 4.1 analysis reads).

All five attacks are run, plus `benign_control`, or 4.1 is reported as cut, never with fewer families (Sonika, #131).

Each poisoned sweep records the overlay's SHA-256 (the same algorithm as the verifier's), so the verdicts can be tied to the overlay the agent read; Rohit's #139 makes the verifier refuse a rebuilt overlay.
No judge pass is run on poisoned sweeps, because 4.1 compares the main arm's verdicts; on held-out the judge
refuses any folder that isn't the marker's main `sweep_id`.

**Table 3.1: what was frozen at M2** (`docs/eval/m2_freeze.json`, SHA-256 `1cb79708be705faf…`, written
2026-12-01 19:25 UTC at dev `1024942`; merged in #141). Every held-out run checked these before reading any test case.

| What | Frozen value |
|---|---|
| Agent version | 0.8.1 |
| Judge version | 0.2.1 |
| Tool interface version | 1.1.0 |
| Verifier version | 0.2.0 (ranker 0.6.1, harness 1.0.0, store schema 1.3.0) |
| Main arm's checks | 1, 2, 3 and 5, up to 2 retries (`configs/verifier.toml`; D15 (5)) |
| Verifier config, main arm | `685acb46aee6…` |
| Verifier config, full system (checks 1–5 and 7, single pass, no retries) | `8e2d267cd1a6…` |
| Verifier config, pilot (checks 1–3, frozen, D12) | `0e7d95f3458f…` |
| Settings chosen at task 2.9 | check 2 counts persistence in distinct samples (#120); check 5 treats a fault type with no signature as not applicable (#92), and RE3 f1–f5 have none (#111) |
| Agent config / judge section | `19c942f918f0…` / `ee86ed562226…` |
| Eval and ingest configs | `996c85d837ea…` / `4488b7069b54…` |
| `src/` tree (96 git-tracked files) | `6a1ed2374e05…` |

The held-out records carry the same values: the run-once markers (#146) name the freeze record `1cb79708…`, and the
held-out report's verifier provenance names `685acb46…` (main) and `8e2d267c…` (full system).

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
- **Which judge.** gpt-oss-20b, the top sweep model, judges for the head-to-head; on the Stage 1 dev
  cases the other two roster models are reported alongside (D14); the held-out judge is gpt-oss-20b only.
- **Prompt-effort budget** (rule 7.7). The run budget is 15 tool calls, 20 turns and a reply cap of
  min(8,000, the model's cap), with the same guard and result cap as the agent. The design effort is **one prompt,
  written on 2026-11-06 before any result and never tuned** (D17). No judge output was used to change it.
- **The asymmetry.** OpsPilot's thresholds are tuned on dev (task 2.9); the judge's prompt is not. That favours
  OpsPilot, so any advantage OpsPilot shows over the judge is against an untuned judge (section 10).
- **Held-out.** The judge runs on the held-out sweep only under the same freeze record that sweep ran under, after
  the freeze check and before reading any diagnosis, and only once (section 3.2, "The held-out run").
- **Judge failures** count as abstains, not judge errors, under metrics.md §3 rule 6 (D14). In Stage 1, 23 of 261
  judge runs failed on setup: 8 gpt-oss-20b HTTP 500s and 15 qwen3-14b guard stops.
