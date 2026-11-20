# E.1 Motivating case: every recorded run on `re2-tt-004`

Owner: Adhi (Stage E, task E.1; plan change proposed in PR #44). Last updated 2026-11-16.

**What this is.** Every agent run the team has recorded on one dev case, `re2-tt-004`, from the
Gate 0 attempts to the roster reruns. It shows the failure OpsPilot exists to catch, on our own
data. **It is one case**, run while the agent and its settings were still changing, so it is an
example, not a measurement. The rates come from the Stage 1 sweep (E.2).

**The case.** RCAEval RE2, Train Ticket. The dev label (`splits/`, read with
`opspilot.eval.io.load_dev_labels`) is **`ts-order-service`, fault `disk`**. `re2-tt-004` is a dev case
that is neither reserved (D6) nor in the pilot list, so using it here touches nothing the
held-out test or the re-measurement depends on.

## Runs that named a root cause

"Submitted" means the diagnosis passed the schema and became the run's answer. "Rejected" means
the agent's last submission failed validation, so the run has no answer; its root cause is shown
to say what the model believed.

| # | Model | Agent | Status | Root cause named | Fault | Confidence | Right service? | Source |
|---|---|---|---|---|---|---|---|---|
| 1 | qwen3:4b | 0.3.0 | rejected | `travelservice` (not a valid name) | — | not reported | no | #23, `agent-ollama-local-20261112T164200Z-6d4f23` |
| 2 | qwen3:14b | 0.3.0 | rejected | ts-ui-dashboard | unknown | 0.3 | no | local record, `agent-ollama-local-20261112T170552Z-44b576` |
| 3 | gpt-oss:20b | 0.3.2 | rejected | **ts-order-service** | delay | 0.9 | **yes** (fault wrong) | #23, `agent-ollama-local-20261112T175619Z-67cb5a` |
| 4 | gpt-oss:20b | 0.3.4 | **submitted** | ts-travel-service | delay | **1.0** | no | #23, `agent-ollama-local-20261113T050848Z-37bd5e` (Gate 0, D7) |
| 5 | qwen3:14b | 0.4.1 | **submitted** | ts-ui-dashboard | unknown | 0.5 | no | #42, `agent-qwen3-14b-20261116T012706Z-050f68` |
| 6 | qwen3:8b | 0.4.1 | rejected | ts-auth-service | f1 | **0.9** | no | #42, `agent-qwen3-8b-20261116T012917Z-778684` |
| 7 | gpt-oss:20b | 0.4.2 | **submitted** | ts-admin-order-service | mem | **0.90** | no | rerun, sweep `sweep-20261116T032819Z-7d5b82` |
| 8 | qwen3:14b | 0.4.2 | **submitted** | ts-ui-dashboard | f5 | **0.95** | no | rerun, sweep `sweep-20261116T033248Z-83a8d4` |
| 9 | qwen3:8b | 0.4.2 | **submitted** | ts-ui-dashboard | delay | **0.95** | no | rerun, sweep `sweep-20261116T033754Z-5cb3a9` |

Sources: issue #23 and PR #42 comments (Rohit and Pavani), the local run record for #2, and the
roster rerun table in Rohit's handoff (commit `2c03377`, branch `rohit/handoff-roster-tests`).
Rohit also ran gpt-oss:20b once at num_ctx 131072 (#42). It ended `invalid_submission` (claims
without `signal`), and its root cause wasn't reported, so it isn't in the table.

## Runs that gave no answer (setup problems, not model mistakes)

| Model | Agent | What happened | Source |
|---|---|---|---|
| gemini-3.8-flash (free tier) | not recorded here | Hung, then 503/504/429 from the free tier on every attempt (24 overnight attempts plus earlier ones) | #23 |
| qwen3:4b on Adhi's laptop | 0.3.0 | Too slow on a CPU/iGPU: timeouts and an Ollama 500 | local records |
| gpt-oss:20b | 0.3.2 | Context window full at 16,384 (Ollama 500) | #23, `…171835Z-e0a910` |
| gpt-oss:20b | 0.3.3 | Context full at 65,536 (`max_tokens`); its one submission had 61 schema errors | #23, `…182649Z-409956` |
| gpt-oss:20b | 0.4.1 | Context full at 65,536 (`max_tokens`) | #42, `agent-gpt-oss-20b-20261116T012411Z-f951fb` |

## What it shows (on this one case)

- **Every submitted answer was wrong.** Five runs submitted a diagnosis (#4, #5, #7, #8, #9), and
  none named `ts-order-service`. Only one run ever named the right service (#3), with the wrong
  fault, and its submission was rejected for a missing field.
- **Wrong answers came with high confidence.** Four of the five submitted answers had a confidence
  of 0.90 to 1.0. Under G1b's signed-off cut-off (τ = 0.8), each of those counts as
  wrong-but-confident.
- **Answers cited evidence that doesn't support them.**
  - #4 cited evidence ID `re2-tt-004/M/2006472`, which no tool call had returned. Check 1 failed it.
  - #6 named two services that don't exist in this case (`ts-api-service`, `ts-db-service`) and cited
    evidence from a different case (`re0-tt-004/M/328785`).
- **A silently cut prompt came before invented content.** Ollama cut #6's prompt three times
  without telling the agent, and #2's once (to 8,194 tokens). The invented services and evidence in
  #6 came after the cuts. Since agent 0.4.2 (whose guard counted cached tokens twice, fixed in 0.4.3,
  6ae89a3), a cut prompt stops the run instead (`ContextLimitError`).
- **A simple statistical baseline found the right service.** On the Gate 0 run (#4), BARO's top-1
  was `ts-order-service` (with `diskio`), while the agent said `ts-travel-service` (#23).
- **OpsPilot rejected the one answer it checked.** Only #4 has prototype verdicts: check 1 failed,
  checks 2–3 abstained, and the BARO-agreement filter rejected it (#23). None of the other
  submitted answers has been verified yet.

## What it doesn't show

- **Rates.** This is one case and nine named root causes, from runs where the agent version,
  settings and context window changed between attempts. The wrong-but-confident and
  unsupported-claim rates per model come from the sweep (E.2), on 60 dev cases with fixed settings.
- **Anything about frontier models.** None was run (D8: $0 budget). Whether frontier agents show
  the same pattern isn't measured here.
- **That OpsPilot works in general.** One rejected answer only shows the pipeline catching one
  case. Whether OpsPilot accepts fewer wrong answers than the LLM judge and the BARO filter at
  matched coverage is the core question, answered on the held-out set.
