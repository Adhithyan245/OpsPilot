# Handoff: verifier and router workstream (Rohit)

**Last updated:** 2026-11-23 (`rohit/docs-batch`, docs only: D11 recorded on dev (#55); the pilot run, the G1e
sweep-verdicts run (#64, #69), the judge pass and its setup check, and the #72 review added to the log; #58's D10
test linked; the check 2 M2 note added; D5's pilot `max_retries` row `pr` 30 → dev; "Next step" rewritten; report
text: setup-failure flags settled from D11 and the RE3 Train Ticket limitation added).
Before that: 2026-11-22 (PR #70, `rohit/replay-no-diagnosis` from `origin/dev` `bd5acc2`: `scripts/replay.py` now exits 0 on a
complete audit log whose attempt 1 produced no diagnosis (it used to exit 2 with `FileNotFoundError` on the report);
found in the real-Ollama test of PR #58. Approved by Adhi at `b3226e4`; `origin/dev` `24b8bdc` merged in after #58,
#55 and #68, handoff-only conflict; re-approval requested).
Before that: 2026-11-22 (`rohit/feedback-negative-findings`, #58: retry feedback lists negative
findings on their own line, Sonika's #41 NB3; verdicts and routing unchanged; approved by Adhi and Sonika
at `a2db140`; `origin/dev` `bd5acc2` merged in, after #60, #67 and #69, docs-only conflicts; real-Ollama test (D10)
passed and posted on #58; **merged 2026-11-22 as `24b8bdc`**).
Before that: 2026-11-22 (PR #60, `rohit/baro-onset`: the revised `baro_onset` case-onset rule (earliest
clean symptom onset, cut-off signals skipped) is **confirmed by Sonika** on #60, with Adhi and Pavani; D5 marked
confirmed; `origin/dev` `3fd98ba` (#69) merged in. Earlier the same day: the rule revised, `RANKER_VERSION`
0.6.1, `origin/dev` `bb3272a` merged in (#62, #63, #64, #66)).
Before that: 2026-11-22 UTC (`rohit/sweep-verdicts-rank-all`: the sweep-verdicts runner now ranks every listed
case. #64's first real run left 10 of 60 cases without ranker output; that output is kept as `…-incomplete-50rankers`
and a fresh run follows the merge; see [SWEEP_VERDICTS.md](SWEEP_VERDICTS.md)).
Before that: 2026-11-21 UTC (`rohit/g1e-sweep-verdicts`, #64: the G1e sweep-verdicts runner; merged, with D12 on dev).
Before that: 2026-11-20 (task 3.3 prep, `rohit/baro-onset` from `origin/dev` `a8fe883`: the `baro_onset` BARO
variant, D9 (d); `origin/dev` `cca42be` merged in after #56 and #59).
Before that: 2026-11-21 (`rohit/score-applicable-checks`, #57: D9 (c), the score counts only
applicable checks; verdict record 1.2.0, verifier 0.2.0; `origin/dev` `d7747b4` merged in, after Sonika's
harness change #61; strict xfail removed, joinable fixtures bumped to 1.2.0).
Before that: 2026-11-20 UTC (Stage 1 sweep log: guard tests, #45, #47, #52, #53, the set-aside sweep
`7812a7` (#49) and the rerun `a09b6f` with its post-sweep check; see
[Stage 1 sweep log](#stage-1-sweep-log-2026-11-16-to-2026-11-20)). Before that: 2026-11-16 UTC (roster rerun on `re2-tt-004` with Adhi's `1a3279b` and `2fcd970`;
see [Roster rerun](#roster-rerun-re2-tt-004-2026-11-16-utc)). Before that: 2026-11-15 (PR #41, `rohit/negative-findings`: Sonika's review points B1 and
non-blocking 1 and 2 addressed, `origin/dev` `aa3cd5c` merged in, after #24, #26, #30, #39 and #40).
Earlier the same day: #41 opened from `origin/dev` `264ac5d` (checks 2 and 7 list quiet signals as
negative findings; #33 and #36 merged).
Before that: 2026-11-15 (PR #26, `rohit/tuning-harness`: approved by Adhi and Sonika;
`origin/dev` `756516d` merged in, after #30 (pilot runner) merged). Earlier: 2026-11-14 docs pass (#36).

Read this first if you are picking up the verifier work. For what the pieces are and how they fit,
start with the overview in [README.md](README.md#verifier-overview). The technical map of
everything the verifier depends on is [verifier_interfaces.md](verifier_interfaces.md).

This file was rewritten on 2026-11-13 to match dev. The older per-PR notes and the archive of
messages already sent are in git history (`git log -p -- docs/verifier/HANDOFF_verifier.md`).

## Status

Everything below is **pre-Gate-1**. Every verifier, router and BARO-filter value is
**PROVISIONAL** under decision D5 (docs/DECISIONS.md) until it is tuned on dev at task 2.9 or
confirmed at M2. No check has run on more than one case. Checks 4, 5 and 7 are built early as
prototypes. Gate 1 (rule G1c) may change their build order or definitions.

| Task | What | State |
|---|---|---|
| 0.4 | Verdict-record schema v1.1.0 | **On dev** (#2, #3; config-hash rule #5, #8). [VERDICT_RECORD.md](VERDICT_RECORD.md) |
| 0.4 / D9 (c) | Verdict record v1.2.0: `score` = passes over the applicable checks; router rule 4a "no check applies" | **On dev** ([#57](https://github.com/Adhithyan245/OpsPilot/pull/57), `65197d9`, with Sonika's #61). Verifier 0.2.0. Verdicts, router actions and feedback unchanged (exhaustive test); config hash unchanged (`bc5ad633…`) |
| 1.6 | Check 1: evidence exists | **On dev** (#13). Provisional `[check1]` |
| 1.6 | Checks 2 and 3, shared onset detector `onset.py` | **On dev** (#15). Provisional `[onset]`, `[check2]`, `[check3]`. [CHECKS_2_3.md](CHECKS_2_3.md) |
| 1.6 | BARO-agreement filter (single case) | **On dev** (#11). Provisional `[baro]`. [baro_filter_plan.md](baro_filter_plan.md) |
| 1.6 / D-7 | BARO wrapper reads the store's `valid_services` view | **On dev** (#35, `RANKER_VERSION` 0.5.0). The pair is complete: Sonika's harness (#34) and Adhi's agent (#28) read the same view |
| 2.1 (prototype) | Check 4: directed propagation path | **On dev** (#16; #29 moved it to the shared `onset.py` and deleted the stand-in `check4_onset_standin.py`) |
| 2.2 (prototype) | Check 5 and the DRAFT fault signature library | **On dev** (#17). [CHECK5.md](CHECK5.md) |
| 2.2 (prototype) | Check 7: second source | **On dev** (#18) |
| 1.6 / 2.2 | Checks 2 and 7 list quiet signals/families as `(negative finding)` items in `missing_evidence` (for #39's coding) | **On dev** (#41, `9c1c515`). The feedback label (NB3) followed in #58 (`24b8bdc`) |
| 2.3 | Verdict router and retry loop | **On dev** (#10). Provisional `[router]`. [ROUTER.md](ROUTER.md) |
| 2.4 | Audit log, config archive, replay | **On dev** (#12; #70, `627b5ab`: a complete log with no diagnosis replays with exit 0). [AUDIT_REPLAY.md](AUDIT_REPLAY.md). `baro_filter` records are not replayed yet |
| — | D5 provisional-values table and its checker | **On dev** (#19). `python scripts/check_provisional_values.py` |
| — | Follow-ups (fixture `store_schema_version`, replay docstring, eval.toml text) | **On dev** (#27) |
| 1.7 | BARO-agreement pilot runner | **On dev** (#30, merged 2026-11-15). **Run once** on the 32 pilot cases, gpt-oss-20b, sweep `a09b6f` (2026-11-21 UTC; see [Gate 1 inputs log](#gate-1-inputs-log-2026-11-21-to-2026-11-24-utc)). [PILOT.md](PILOT.md) |
| 1.6 / G1e | Sweep-verdicts runner: both arms + BARO on all 60 sweep cases, 3 models, attempt 1 only, no model calls | **On dev** (#64 `bb3272a`; fix #69 `3fd98ba`: BARO ranks every listed case, and a run that leaves one unranked writes nothing). Choices A and B settled by D12; C (one-tree layout) agreed by Sonika. **Run done** on `a09b6f` after #69: 60 of 60 cases ranked (see [Gate 1 inputs log](#gate-1-inputs-log-2026-11-21-to-2026-11-24-utc)); the first, 50-case output is kept as `…-incomplete-50rankers` and not used. Shares `pilot.Judge` / `pilot.write_audit` with the pilot. [SWEEP_VERDICTS.md](SWEEP_VERDICTS.md) |
| 2.9 (prototype) | Tuning harness for D5 `[router]` rules (dev only) | **On dev** (#26, merged 2026-11-15, `aa3cd5c`). [TUNING.md](TUNING.md) |
| 4.2 (prototype) | Hidden-fault test | **On dev** (#25). [HIDDEN_FAULT.md](HIDDEN_FAULT.md). The real test is Stage 4, after M2 |
| 3.3 (prep) | BARO-onset ablation: the `baro_onset` ranker variant | **On dev** (#60, `bd5acc2`, 2026-11-22; builds on D9 (d)). BARO splits at the **earliest clean onset** of check 3's symptom signals (shared `onset.py`; cut-off signals skipped) instead of `alert_ts`; `RANKER_VERSION` 0.6.1; main arm unchanged apart from the version string. Rule in D5 (revised 2026-11-22 before 3.3 ran; confirmed by Sonika on #60). RE3 Train Ticket: no symptom signals, so the variant returns `error` (documented limitation). On `re2-tt-004` the variant ranks: split at `istio-latency-95`'s onset 04:49:42 (`istio-latency-99` cut off, skipped). The 3.3 run itself waits for 3.1; its verdict side (router `variant`) is not built |
| 3.4 | Path-check sanity (random wrong services) | Not started. The vacuous-path finding below feeds it |
| — | Multi-source BARO arm | Inputs written up ([mmbaro_inputs.md](mmbaro_inputs.md)); wrapper not built |

### Not on dev (rule: a shared interface is available only once it is on dev)

- `splits/reserved_remeasure.json` and `splits/pilot_cases.json`: Sonika's **PR #33**, **merged
  2026-11-15**, so both are on dev now.
- `docs/verifier/PILOT.md` and `configs/verifier_pilot.toml`: in PR #30.
- Sonika's `load_reserved_case_ids(config, path=None)` **is on dev** (`src/opspilot/eval/reserved.py`,
  from PR #14). It fails closed: with no `splits/reserved_remeasure.json` it raises, so no
  multi-case verifier or BARO run can start until #33 merges.
- **Now on dev (since #33, 2026-11-15):** `splits/reserved_remeasure.json`, `splits/pilot_cases.json`
  (32 cases), their pins `[reserved] sha256` and `[pilot] sha256` in `configs/eval.toml`, and
  Sonika's `load_reserved_case_ids(config, path=None)` and `load_pilot_case_ids(config, path=None)`
  in `src/opspilot/eval/reserved.py`. Both fail closed (missing file, unset or different hash).
- **Now on dev (since #30, 2026-11-15):** `docs/verifier/PILOT.md`, `configs/verifier_pilot.toml`,
  `src/opspilot/verifier/pilot.py`.

## Pull requests

| PR | Branch | Task | State (2026-11-23) |
|---|---|---|---|
| [#1](https://github.com/Adhithyan245/OpsPilot/pull/1) | `rohit/setup` | interface map, fixtures | Merged 2026-11-09 (no GitHub review; Adhi approved outside GitHub) |
| [#2](https://github.com/Adhithyan245/OpsPilot/pull/2) | `rohit/verdict-schema` | 0.4 | Merged 2026-11-09 |
| [#3](https://github.com/Adhithyan245/OpsPilot/pull/3) | `rohit/verdict-schema-v1.1` | 0.4 | Merged 2026-11-09, **before** Sonika's approval (she approved after) |
| [#5](https://github.com/Adhithyan245/OpsPilot/pull/5) | `rohit/verdict-config-hash` | 0.4 | Merged 2026-11-10 |
| [#6](https://github.com/Adhithyan245/OpsPilot/pull/6) | `rohit/baro-filter` | 1.6 plan | Closed, superseded by #11 |
| [#7](https://github.com/Adhithyan245/OpsPilot/pull/7) | `rohit/mmbaro-inputs` | 3.1 prep | Merged 2026-11-11 |
| [#8](https://github.com/Adhithyan245/OpsPilot/pull/8) | `rohit/config-hash-followups` | 0.4 | Merged 2026-11-11 |
| [#9](https://github.com/Adhithyan245/OpsPilot/pull/9) | `rohit/mmbaro-d6-notes` | 3.1 prep | Merged 2026-11-11 |
| [#10](https://github.com/Adhithyan245/OpsPilot/pull/10) | `rohit/router` | 2.3 | Merged 2026-11-11 |
| [#11](https://github.com/Adhithyan245/OpsPilot/pull/11) | `rohit/baro-filter-impl` | 1.6 | Merged 2026-11-11 |
| [#12](https://github.com/Adhithyan245/OpsPilot/pull/12) | `rohit/audit-replay` | 2.4 | Merged 2026-11-11 |
| [#13](https://github.com/Adhithyan245/OpsPilot/pull/13) | `rohit/check1` | 1.6 | Merged 2026-11-11 |
| [#15](https://github.com/Adhithyan245/OpsPilot/pull/15) | `rohit/check2-3` | 1.6 | Merged 2026-11-12 |
| [#16](https://github.com/Adhithyan245/OpsPilot/pull/16) | `rohit/check4` | 2.1 prototype | Merged 2026-11-11 |
| [#17](https://github.com/Adhithyan245/OpsPilot/pull/17) | `rohit/check5` | 2.2 prototype | Merged 2026-11-12 |
| [#18](https://github.com/Adhithyan245/OpsPilot/pull/18) | `rohit/check7` | 2.2 prototype | Merged 2026-11-12 |
| [#19](https://github.com/Adhithyan245/OpsPilot/pull/19) | `rohit/decision-provisional-values` | D5 | Merged 2026-11-11 (all four approved) |
| [#25](https://github.com/Adhithyan245/OpsPilot/pull/25) | `rohit/hidden-fault` | 4.2 prototype | Merged 2026-11-14 |
| [#26](https://github.com/Adhithyan245/OpsPilot/pull/26) | `rohit/tuning-harness` | 2.9 prototype | Merged 2026-11-15 (`aa3cd5c`) |
| [#27](https://github.com/Adhithyan245/OpsPilot/pull/27) | `rohit/followups` | 0.4, 2.4, 1.6 | Merged 2026-11-12 |
| [#29](https://github.com/Adhithyan245/OpsPilot/pull/29) | `rohit/check4-shared-onset` | 2.1 prototype | Merged 2026-11-15 (UTC) |
| [#30](https://github.com/Adhithyan245/OpsPilot/pull/30) | `rohit/pilot-runner` | 1.7 | Merged 2026-11-15 (2026-11-16 UTC) |
| [#35](https://github.com/Adhithyan245/OpsPilot/pull/35) | `rohit/baro-valid-services-view` | 1.6 / D-7 | Merged 2026-11-15 (UTC) |
| [#36](https://github.com/Adhithyan245/OpsPilot/pull/36) | `rohit/docs-pass` | docs | Merged 2026-11-15 (UTC) |
| [#41](https://github.com/Adhithyan245/OpsPilot/pull/41) | `rohit/negative-findings` | 1.6 / 2.2 | Merged (`9c1c515`). NB3 follow-up: [#58](https://github.com/Adhithyan245/OpsPilot/pull/58) **merged 2026-11-22 (`24b8bdc`)**, approved by Adhi and Sonika at `a2db140`; real-Ollama retry test (D10) passed on `a2db140`: [Real-Ollama test as run operator (D10)](https://github.com/Adhithyan245/OpsPilot/pull/58#issuecomment-7083445171) |
| [#57](https://github.com/Adhithyan245/OpsPilot/pull/57) | `rohit/score-applicable-checks` | 0.4 / D9 (c) | Merged (`65197d9`), after Sonika's #61 |
| [#60](https://github.com/Adhithyan245/OpsPilot/pull/60) | `rohit/baro-onset` | 3.3 prep | Merged (`bd5acc2`), 2026-11-22 |
| [#64](https://github.com/Adhithyan245/OpsPilot/pull/64) | `rohit/g1e-sweep-verdicts` | 1.6 / G1e | Merged 2026-11-22 (`bb3272a`); approved by Pavani and Adhi |
| [#69](https://github.com/Adhithyan245/OpsPilot/pull/69) | `rohit/sweep-verdicts-rank-all` | 1.6 / G1e | Merged 2026-11-22 (`3fd98ba`); approved by Pavani, Sonika and Adhi at `f46df01` |
| [#58](https://github.com/Adhithyan245/OpsPilot/pull/58) | `rohit/feedback-negative-findings` | 2.3 | Merged 2026-11-22 (`24b8bdc`); real-Ollama test (D10) passed: [Real-Ollama test as run operator (D10)](https://github.com/Adhithyan245/OpsPilot/pull/58#issuecomment-7083445171) |
| [#70](https://github.com/Adhithyan245/OpsPilot/pull/70) | `rohit/replay-no-diagnosis` | 2.4 | Merged 2026-11-24 UTC (`627b5ab`); Adhi re-approved at `e4de00f` (code identical to `b3226e4`) |

Paired PRs from others, now merged: Adhi's **#28** and Sonika's **#34** (valid-services view,
with #35). Sonika's **#33** (reserved groups and pilot list) merged 2026-11-15. **#22** (Gate 1 sign-off),
**#24** (Gate 1 report tool) and **#39** (failure-mode codebook) all merged 2026-11-16. Adhi's **#55** (D11)
merged 2026-11-22 (`d9a941b`) and **#65** (per-model reply cap, agent 0.8.0, judge 0.2.0) merged 2026-11-22
(`45e1baf`).

Others' PRs I reviewed: Adhi's **[#72](https://github.com/Adhithyan245/OpsPilot/pull/72)** (Ollama's HTTP
error body kept in `error`; agent 0.8.1, judge 0.2.1). **Approved by Rohit at `ad66ff6`, merged 2026-11-24 UTC (`d019334`)**, with the
real-Ollama check (details in the [Gate 1 inputs log](#gate-1-inputs-log-2026-11-21-to-2026-11-24-utc)). Sonika's
**#46** (report skeleton) is still open. Pavani's **[#75](https://github.com/Adhithyan245/OpsPilot/pull/75)** (hints on empty
`search_logs` / `get_trace_path` results; interface 1.2.0, agent 0.9.0, judge 0.3.0): **approved by Rohit at `bf14c29`
(2026-11-25 UTC)**, not merged yet; details in the Gate 1 inputs log.

## Gate 0 result (task 0.6, `re2-tt-004`)

All runs were free, on local Ollama on Rohit's Mac, against a store v1.3.0 copy of `re2-tt-004`
from Pavani. Run records stay local under `data/runs/` and are not committed (D3). Each run was a
different model or setting, not a re-run of the same setup for a better result (rule 0.6).

| Run ID | Model | Status | Notes |
|---|---|---|---|
| `agent-ollama-local-20261112T164200Z-6d4f23` | qwen3:4b | `invalid_submission` | All 3 submits named `travelservice`, not a service in this case (the store has `ts-travel-service`). 5 turns, 2 tool calls, 218 s |
| `agent-ollama-local-20261112T170552Z-44b576` | qwen3:14b (Adhi approved) | `invalid_submission` | Valid service (`ts-ui-dashboard`), but `ranked_candidates` repeated an entry on all 3 submits. 5 turns, 1 tool call, 99 s |
| `agent-ollama-local-20261112T171835Z-e0a910` | gpt-oss:20b | `api_error` | 18 turns, then Ollama 500 after filling the 16,384-token context. Adhi added `OPSPILOT_OLLAMA_NUM_CTX` in response (`402786c`, on dev) |
| `agent-ollama-local-20261112T175619Z-67cb5a` | gpt-oss:20b, `num_ctx` 65536 | `invalid_submission` | 30 turns, 25 tool calls; a claim missing `statement` on all 3 submits |
| `agent-ollama-local-20261112T182649Z-409956` | gpt-oss:20b, `num_ctx` 65536 | `max_tokens` | 21 turns, 19 tool calls; first submit had claim fields outside the schema |
| `agent-ollama-local-20261113T050848Z-37bd5e` | gpt-oss:20b, `num_ctx` 65536, agent 0.3.4 | **`submitted`** | 17 turns, 13 tool calls, 242 s, $0. Root cause `ts-travel-service`, fault `delay`, confidence 1. Cites one evidence ID that no tool call returned (`cited_but_unseen_evidence_ids`) |

**Verifier on the submitted run** (`agent-ollama-local-20261113T050848Z-37bd5e`, dev config hash
`04cbeb00…`, one case):

| Step | Result |
|---|---|
| Check 1 (with `--run`) | **fail**: cites `re2-tt-004/M/2006472`, which no tool call returned. The claim's text matches `M/2006467`, which was returned |
| Checks 2 and 3 | **abstain**: no anomaly claim with a signal on the root-cause service |
| Router (`opspilot` arm, checks 1–3) | **reject**, score 0, `sent_back`; the feedback names the unseen ID and the missing signal |
| BARO-agreement filter | **reject**: BARO's top-1 is `ts-order-service`; `ts-travel-service` ranks 11th. Output in local `data/baro/04cbeb00045f/` |
| Audit replay | **matches** the originals; exit code 3, because the loop was deliberately stopped before attempt 2 (no model call) |
| Outside the current arm (prototypes) | check 4 **abstain**, check 5 **fail**, check 7 **abstain** |

Whether the diagnosis is correct needs labels; that is the harness's job on dev labels, not
checked here.

**So Gate 0 is met in shape**: one case went from raw data to a submitted diagnosis to a real
verdict record. Ingestion time per case is known (`re2-tt-004`: 7.1 s on Rohit's machine).
The team recorded Gate 0 as met in **D7** (docs/DECISIONS.md, 2026-11-14, from issue #23); it
also notes the diagnosis is wrong against the dev label, which the verifier caught. Two notes for
whoever re-runs locally: the macOS `hidden` flag on the editable-install `.pth` makes Python 3.14
skip it (`PYTHONPATH=src` or `chflags nohidden <file>`), and the old store is kept as
`data/store_backup_v1.2.0`.

## Roster rerun (`re2-tt-004`, 2026-11-16 UTC)

Rohit's Mac, `origin/dev` at `38f6487`, which includes Adhi's `1a3279b` (agent 0.4.2: a cut or full
Ollama context stops the run as `api_error`; `num_ctx` 131072 for gpt-oss-20b, 32768 for both qwen) and
`2fcd970` (digests pinned). Ollama server 0.40.11. Run one at a time with
`python -m opspilot.agent sweep --models <key> --case re2-tt-004 --max-cost-usd 0`, one run per
model, $0, no context or model env overrides (only `PYTHONPATH=src` and `OPSPILOT_STORE_DIR` to
reach the code and store from a worktree). Run folders are local under `data/runs/`, not committed.

| Model | Sweep folder | Status | Root cause (service, fault, confidence) | `num_ctx` sent | Real peak prompt | Wall time |
|---|---|---|---|---|---|---|
| gpt-oss-20b | `sweep-20261116T032819Z-7d5b82` | `submitted` | ts-admin-order-service, `mem`, 0.90 | 131072 | 54,112 | 254 s |
| qwen3-14b | `sweep-20261116T033248Z-83a8d4` | `submitted` | ts-ui-dashboard, `f5`, 0.95 | 32768 | 14,810 | 289 s |
| qwen3-8b | `sweep-20261116T033754Z-5cb3a9` | `submitted` | ts-ui-dashboard, `delay`, 0.95 | 32768 | 16,296 | 95 s |

All three ran with the pinned digest, 100% on GPU (every layer offloaded) and with no memory errors, and
Ollama logged `truncated = 0` on every request (38 of 38). Correctness against dev labels was not checked.

- **Guard double-count bug (Adhi's area, reported, not fixed here).** `_check_context` takes prompt
  size as `prompt_eval_count + prompt_eval_cached_count`. On Ollama 0.40.11, `prompt_eval_count`
  is already the whole prompt (it equals llama-server's `task.n_tokens` on all 38 requests), so the
  recorded `peak_prompt_tokens` are about double the real ones (107,749 / 27,912 / 32,048 above) and
  the context-full stop fires at about half of `num_ctx`. qwen3-8b came within 249 tokens of a false
  `api_error` while really using about 16.8K of 32K.
- **Untested.** No request was cut and no window filled, so neither guard path (cut or full) has
  fired on real data. Every served digest matched its pin, so the digest-mismatch refusal is untested
  too.

## Stage 1 sweep log (2026-11-16 to 2026-11-20)

Short entries, newest last; details are on the linked PRs and issue. Everything ran on Rohit's Mac on
local Ollama 0.40.11, at $0. No labels were read and no diagnosis was judged for correctness. Run folders
and logs are local and not committed (D3). The hashes below are SHA-256. A folder digest is
`find <folder> -type f -print0 | sort -z | xargs -0 shasum -a 256 | shasum -a 256`. The paths in the listing count
toward the digest, so each digest only reproduces from the working directory it was taken in:

| Digest | Run from | `<folder>` |
|---|---|---|
| 7812a7 sweep folder `104df42c…` | `data/runs/` | `sweep-20261117T013013Z-7812a7` |
| a09b6f judge folder `60b23540…82eb1` | `data/runs/sweep-20261120T015320Z-a09b6f/` | `judge` (paths read `judge/…`; 262 files, checked 2026-11-24) |

- **Guard tests (2026-11-16, dev `6ae89a3`, agent 0.4.3, `re2-tt-004`).** gpt-oss-20b at `num_ctx` 8192
  stopped as `api_error` (ContextLimitError, cut detected). qwen3-8b at 32768 submitted with no false stop
  (peak 30,687). Recorded prompt tokens matched Ollama's `task.n_tokens`, so the double count above is
  fixed. Gap found: if Ollama cuts a prompt to about `num_ctx`/2 and the result is still larger than the
  previous prompt, the guard can't see it. #49 later found 8 such runs. #47 replaced cut detection with
  a pre-send check. Records: `data/runs/guard-tests/`.
- **[#45](https://github.com/Adhithyan245/OpsPilot/pull/45) (Adhi, agent 0.4.4):** qwen3-8b `num_ctx`
  32768 → 40960. Reviewed and tested on real Ollama (40960 matches `ollama show`; digest matches its pin).
  Approved; merged 2026-11-16 (`5f217c9`).
- **First sweep `sweep-20261117T013013Z-7812a7` (`5f217c9`, agent 0.4.4).** 180 runs: 54 submitted,
  14 invalid_submission, 109 api_error, 3 max_tokens; 18.2 h. The diagnosis is on
  [#49](https://github.com/Adhithyan245/OpsPilot/issues/49): most api_errors were setup failures, not
  model behaviour. **Set aside:** it isn't used for metrics (agreed on #49). The fixes went into #47 and
  the sweep was rerun as `a09b6f` below. The set-aside is recorded as **D11** in docs/DECISIONS.md
  (#55, merged 2026-11-22, `d9a941b`), with the a09b6f outcome and the flags below. Hashes (the values recorded for D11):
  - folder (183 files): `104df42caf0817c31f47086a1cb6006ae162197fdf69b6d18d833cf17e2f6de0`
  - `ollama-sweep-20261116.log`: `b9b4fff31ed414c834fb018c79fa40ac92dc1105bf75f196174e3c9d9a6ca41d`
  - `sweep-run.log`: `b1cfc76f72de6a8171ce085cabe8b9b253291c9f061cc73e7c54229a096b9161`
- **[#47](https://github.com/Adhithyan245/OpsPilot/pull/47) (Adhi, agent 0.6.x: pre-send context guard,
  24,000-char result cap, 5 calls per turn, max_tokens on a cut-off reply, per-run seed).** Reviewed and
  tested `6ddbf78` with an 18-run batch (6 `dev_sweep60` cases × 3 models, none reserved). There were no
  cuts, but the estimate ran low on the request that brought a big result. Approved 2026-11-19 after the
  combined #52 test; merged `3509b7a`.
- **[#52](https://github.com/Adhithyan245/OpsPilot/pull/52) (Pavani, compact `query_metrics` text).**
  Reviewed from the verifier side: evidence IDs and stored results are unchanged, and the result cap now
  measures the compact text. Tested `bdfa867` (includes #47) with 18 dev runs, none reserved: no cuts,
  and every guard stop was needed. Finding: compact text is about 1.3 characters per token on qwen
  (about 2.0 on gpt-oss), so the guard's 1.8 was unsafe for qwen. Approved; merged `beab6f6`. Report:
  local `data/runs/pr52-review-20261118/`.
- **[#53](https://github.com/Adhithyan245/OpsPilot/pull/53) (Adhi, agent 0.7.1):** per-model guard rate,
  gpt-oss 1.8 and qwen 1.2. Reviewed by recomputing every pre-send estimate from the #52 batch. Approved;
  merged 2026-11-19 (`e4d38b7`).
- **Rerun `sweep-20261120T015320Z-a09b6f` (`e4d38b7`, agent 0.7.1).** 180 runs: 87 submitted,
  45 invalid_submission, 27 api_error, 19 max_tokens, 2 no_submission; 10.5 h (gpt-oss 3.1 h, qwen3-14b
  2.9 h, qwen3-8b 4.5 h). Post-sweep setup check (2026-11-20, read-only; `load_reserved_case_ids()` run
  first; the 7 reserved cases' statuses come from the console log only):
  - Ollama returned HTTP 200 for all 2,338 chat calls, with no warnings, errors or timeouts. No input was
    truncated ("truncating input messages": 0).
  - One `truncated = 1`: qwen3-14b `re2-tt-046`. The reply was context-shifted during generation
    (16,917 prompt + 16,000 output > 32,768). The after-response check stopped the run as `api_error`,
    so nothing from that reply was submitted.
  - All 27 api_errors are guard stops; about 20 hit a genuinely full window. Possible early stops: 1
    clear (qwen3-8b `re2-ss-063`, prompt at 16% of `num_ctx`) and 6 borderline (prompt at 65–70%).
  - invalid_submission, max_tokens and no_submission look like model behaviour. Two things to watch:
    13 runs put `path: []` on non-path claims, and the retry message doesn't tell the model to drop the
    field; and 15 of qwen3-8b's 18 non-reserved max_tokens runs ran away on turn 2.
  - Setup-affected, **decided in D11** (Sonika's proposal on #49, agreed by Adhi, Pavani and Rohit, before anyone
    saw accuracy): `re2-tt-046` (14b) recorded as "api_error that would otherwise have been max_tokens";
    `re2-ss-063` (8b) flagged setup-caused, not rerun; the 6 borderline stops recorded as unresolved. The main
    analysis counts every run; the Gate 1 report adds sensitivity views (a) without `re2-ss-063` and (b) without all 7.
  - Hashes (2026-11-20, same command):
    - folder (183 files): `8b24f1817ff032dea987e4e861ee2371adcb09af9bec11686db191d71555880c`
    - `ollama-rerun-20261119.log`: `191e171bb7d87d599c1549f179eedea83c808e2204c1ab031a7162a35b4e8443`
    - `sweep-rerun.log`: `11972ee27c8767d0263f9c7989028f9b1d66556a3cc2a03eb43994acdd651cc7`

## Gate 1 inputs log (2026-11-21 to 2026-11-24 UTC)

Short entries, newest last. All on Rohit's Mac, local Ollama 0.40.11, $0, no labels read. Outputs are local and not
committed (D3). The verifier runs below make no model calls.

- **Pilot run (task 1.7), 2026-11-21 UTC.** `python -m opspilot.verifier.pilot` on the 32 cases of
  `splits/pilot_cases.json` (pin `807e27c5…`), model `gpt-oss-20b`, sweep `a09b6f` (agent 0.7.1), single-pass config
  `configs/verifier_pilot.toml` (`0e7d95f3…`). `load_reserved_case_ids()` ran first (`reserved_checked = true`).
  17 cases judged (submitted attempt-1 diagnoses), 15 not submitted, 0 with no stored run. Output:
  `data/verifier/pilot/807e27c50b75-0e7d95f3458f/` (`gpt-oss-20b/summary.json`, `verdicts/`, shared `rankers/`). **This
  is the G1a pilot:** Sonika recorded G1a from it. The agreement figure is in her Gate 1 report and not repeated
  here. Bundle sent to Sonika on OneDrive with hashes.
- **G1e sweep-verdicts run, 2026-11-22 (after #69 merged).** The command under "How to run it", with
  `--include-reserved-for-measurement` (D12), into a fresh folder
  `data/verifier/sweep_verdicts/sweep-20261120T015320Z-a09b6f-0e7d95f3458f/`. Config `verifier_pilot.toml`
  (`0e7d95f3…`, archived in `<out>/configs/`). **`n_cases_ranked` = 60 of 60** for every model. Judged / not
  submitted / no stored run: gpt-oss-20b 28 / 32 / 0, qwen3-14b 38 / 22 / 0, qwen3-8b 21 / 39 / 0 (87 judged in all,
  matching the sweep's 87 submitted). Reserved cases are included as D12 allows (7 cases; counts only). The first
  run's output stays as `…-incomplete-50rankers`, unused. Bundle (verdicts, ranker output, archived config) sent to
  Sonika on OneDrive with hashes.
- **Reply-cap numbers for #65 (2026-11-22).** From a09b6f's per-request `eval_count`, non-reserved runs only: caps
  gpt-oss-20b 5,000, qwen3-14b 4,500, qwen3-8b 6,500 confirmed (no submitted run changes outcome; table on
  [#65](https://github.com/Adhithyan245/OpsPilot/pull/65#issuecomment-7082817617)). These include pilot cases
  (no labels), flagged for Sonika's D6 view. #65 merged as `45e1baf` (agent 0.8.0, judge 0.2.0).
- **Judge pass (task 1.5), 2026-11-23 UTC, dev `45e1baf`.** Smoke test first on the #65 test sweep: 9 calls
  (3 diagnoses × 3 judges), all submitted, judge 0.2.0, `num_predict` 5000/4500/6500, seed and temperature recorded,
  no truncation (67 requests, all HTTP 200). Then the full pass on a09b6f: 87 diagnoses × 3 judges = 261 calls, on one
  commit throughout ([#37](https://github.com/Adhithyan245/OpsPilot/issues/37#issuecomment-7090127624)).
- **Post-judge setup check, 2026-11-23** (read-only, no verdicts read, reserved cases counted only;
  [#37](https://github.com/Adhithyan245/OpsPilot/issues/37#issuecomment-7104212870)):
  - Status per judge (submitted / api_error / other): gpt-oss 77 / 8 / 2 invalid; qwen3-14b 70 / 15 / 1
    no_submission + 1 max_tokens; qwen3-8b 83 / 0 / 3 no_submission + 1 max_tokens.
  - Setup fields identical on all 261 records; digests match `agent.toml`. No truncation (0 "truncating input
    messages"; all 1,777 slot releases `truncated = 0`).
  - **23 setup failures:** gpt-oss's 8 api_errors are Ollama HTTP 500s after generation finished (cause unknown, the
    body was not kept: hence #72); qwen3-14b's 15 are early guard stops, none a misfire (2 stopped only on the 1.2
    margin).
  - Latency (mean/median/max s): gpt-oss 86.4/81.2/333.6, qwen3-14b 64.6/53.2/312.8, qwen3-8b 37.2/26.7/268.7.
  - SHA-256: `judge/` `60b23540…82eb1` (folder digest run from inside `data/runs/sweep-20261120T015320Z-a09b6f/`,
    over `judge`; see the table in the Stage 1 sweep log), Ollama log `935b13f2…d87f`, `judge-run.log` `a7b9a164…c7db71`.
  - **Team call (#37):** Adhi proposed following metrics.md §3 rule 6 (a judge that did not submit abstains; no
    rerun), recording all 23 as setup-caused, plus a G1e sensitivity view without the 8 gpt-oss 500s. Pavani and
    Rohit agreed. Items 4 (all three models as judges, gpt-oss-20b as the G1e judge) and 5 (G1f "not triggered"
    under D8) agreed by Pavani, Sonika and Rohit. Adhi writes these into docs/DECISIONS.md; Rohit reviews.
- **#72 review (Adhi's, 2026-11-24 UTC), approved at `ad66ff6`; merged as `d019334`.** Empty store: 1337 passed, 57 skipped. Real Ollama on
  `re2-tt-004` (not reserved, not pilot), qwen3-14b, base `42cc73c` vs the PR at the same seed: agent and judge
  records identical apart from version (and cache counts for the judge). A forced 500 (runner killed mid-reply) records
  Ollama's body in `error`, with no home path, username or key-like string. Two non-blocking notes on the PR.
- **#75 review (Pavani's, with Adhi's wiring), approved at `bf14c29` on 2026-11-25 UTC.** Suite: 1346 passed, 64 skipped
  on dev `3745430` + #75. The 8 store-dependent hint tests pass against the real store. Real Ollama 0.40.11, gpt-oss-20b, 6 dev cases
  (neither reserved nor pilot, checked with `load_reserved_case_ids` / `load_pilot_case_ids`): re2-ob-010, re3-ob-026,
  re2-ss-029, re2-ss-041, re2-tt-004, re3-tt-005; dev vs dev+#75 at the same seed. Hints are names and counts only (57 seen,
  no IDs, times or values). All 79 data-returning calls are byte-identical on replay. Check 1's seen set is unchanged in all 6
  runs. The Ollama log has `truncated = 0` on all 242 requests. Behaviour, on 5 clean pairs: empty search_logs 19/21 → 19/24,
  turns 91 → 102. The hints don't measurably help gpt-oss-20b yet. re2-ob-010's before run had a cold-cache first reply
  and is not a clean pair. Four non-blocking notes on the PR (search_logs counts cover the whole case and ignore query and
  window; WARN/ERROR counts can't be cited; unknown-service wording; interface.py spacing).

## How to run it

```bash
git config core.hooksPath .githooks
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,baro]"     # baro extra: RCAEval==1.12.0 + scikit-learn
OPSPILOT_STORE_DIR=$(mktemp -d) pytest -q   # empty store, as in CI (see "Tests" below)

# Ingest one dev case (free, ~10 s). Raw zips location is per machine.
OPSPILOT_RAW_DIR=~/Downloads python -m opspilot.ingest ingest --case-id re2-tt-004 --workers 1

# Each check on ONE dev case (free). --diagnosis takes a bare diagnosis; check 1 also takes --run.
python -m opspilot.verifier.check1 --case re2-tt-004 --run <agent_run.json>
python -m opspilot.verifier.check4 --case re2-tt-004 --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
python -m opspilot.verifier.check7 --case re2-tt-004 --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
#   (checks 2, 3, 5: same pattern, modules check2 / check3 / check5)

# BARO ranking + ranker output + baro_filter verdict record, ONE dev case (free, ~1 s)
python -m opspilot.verifier baro --case re2-tt-004 --run <agent_run.json>
# Task 3.3 variant (ranking + ranker output only; split at check 3's symptom onset, D9 (d)).
# Writes <case>.baro_onset.json and <case>.baro_onset.ranker_output.json next to the main files.
python -m opspilot.verifier baro --case re2-tt-004 --variant baro_onset
# Onset step of that variant on the local store's dev cases, minus reserved and pilot cases (counts only)
python scripts/onset_counts.py

# Tuning harness (PR #26): dev cases only; refuses reserved cases, and refuses
# G1a pilot cases until configs/eval.toml [pilot] g1a_result + g1a_result_sha256 are set at Gate 1
python scripts/tune_provisional.py --help

# Replay one case from its audit log (no model calls)
python scripts/replay.py --help

# After editing configs/verifier.toml
python -m opspilot.verifier.fixture_hashes         # refresh fixture config hashes
python scripts/check_provisional_values.py         # D5 table still matches the configs
```

Every CLI takes exactly one `--case`. **Don't loop them over cases.** Multi-case runs go through
the pilot runner (#30), which calls `load_reserved_case_ids()` first (rule V4).

```bash
# Pilot runner (task 1.7, PR #30). No model calls. Needs the sweep folder (task 1.4) and the
# team's pilot model key ([TBD: team], sync agenda item 33). Doc: PILOT.md
python -m opspilot.verifier.pilot --model-key <sweep model key> --sweep-dir <sweep output folder>
pytest -q tests/test_pilot.py        # fakes, plus the real pilot list; the re2-tt-004 test needs the store

# G1e sweep verdicts (all sweep cases, both arms, BARO). No model calls. Run ONLY after the PR is approved.
# Doc: SWEEP_VERDICTS.md. Without the flag, the 7 reserved sweep cases make it refuse.
python -m opspilot.verifier.sweep_verdicts --sweep-dir data/runs/sweep-20261120T015320Z-a09b6f \
    --model-key gpt-oss-20b --model-key qwen3-14b --model-key qwen3-8b --include-reserved-for-measurement
pytest -q tests/test_sweep_verdicts.py
```
Use dev cases only. `re2-tt-001` is a **test** case: don't use it.

### Tests

CI runs with no store. Before a PR, build the full store (docs/data/DATA_SETUP.md) or point `OPSPILOT_STORE_DIR` at an empty folder.
CI installs `.[dev]` only, so tests that call RCAEval skip there.

Last full run (2026-11-24, `rohit/docs-batch` rebased on `origin/dev` `d019334` (#72), docs only): empty store → 1341 passed, 57 skipped, 0 failed; `check_provisional_values.py` OK (71 rows); `fixture_hashes --check` 0 stale (`bc5ad633…`).

Earlier (2026-11-22, `rohit/baro-onset` after merging `origin/dev` `3fd98ba` (#69); docs-only D5/handoff edits): empty store → 1275 passed, 57 skipped, 0 failed; `check_provisional_values.py` OK; `fixture_hashes --check` 0 stale.

Earlier (2026-11-22, `rohit/baro-onset` after merging `origin/dev` `bb3272a`, revised case-onset rule): empty store → 1272 passed, 57 skipped, 0 failed; `fixture_hashes --check` 0 stale (`bc5ad633…`); `check_provisional_values.py` OK. With the local store, `tests/test_baro_onset.py` and `tests/test_onset_counts.py`: 36 passed (real `re2-tt-004` included).

Earlier (2026-11-20, `rohit/baro-onset` after merging `origin/dev` `cca42be` (#56, #59)): empty store → 1167 passed (with tests/test_onset_counts.py),
56 skipped, 0 failed; `fixture_hashes --check` 0 stale (hash `bc5ad633…` unchanged: `verifier.toml` not edited);
`check_provisional_values.py` OK (71 rows). With the local store and RCAEval 1.12.0, `tests/test_baro_onset.py`
and `tests/test_baro_filter.py`: 81 passed (real `re2-tt-004` tests included).

Earlier full run (2026-11-15, `rohit/tuning-harness` after merging `origin/dev` `756516d`, which has #30):
empty store → 1062 passed, 52 skipped, 0 failed; `configs/verifier.toml` and
`configs/verifier_pilot.toml` parse, 15 sections each, none duplicated, and every check, BARO and
router loader accepts `verifier.toml`; `fixture_hashes --check` 0 stale (hash `bc5ad633…`, store
schema 1.3.0); `check_provisional_values.py` OK (71 rows). Earlier (`rohit/pilot-runner`): the
real `test_re2_tt_004_real_checks_and_baro` (local store, RCAEval 1.12.0) passed.

## Interfaces I own

| Interface | State | Used by |
|---|---|---|
| Verdict record v1.1.0 (`schemas/verdict_record.v1.json`, `opspilot.verifier.record`) | On dev. One record per attempt; `checks[]` lists every check configured for the arm (rule 9); `score` = pass count (V3); `versions.verifier_config_sha256` must match the config (rule 10). [VERDICT_RECORD.md](VERDICT_RECORD.md). **v1.2.0 in an open PR:** `score` = passes over the applicable checks (D9 (c)), a number in 0..1, 0.0 when none applies; 1.1.0 records still validate | Sonika |
| `configs/verifier.toml` | On dev. Sections `[checks]`, `[check1]`(+3 field tables), `[onset]`, `[check2]`, `[check3]`, `[check4]`, `[check5]`, `[check7]`, `[router]`, `[baro]`, `[baro.valid_services]`, `[service_aliases]`. Dev hash `bc5ad633…` since #35 (the Gate 0 run above used `04cbeb00…`). Every value PROVISIONAL (D5). `[checks].opspilot` is still `check1`–`check3` (checks 4, 5, 7 join after Gate 1) | Sonika (via the hash) |
| `configs/fault_signatures.toml` | On dev. DRAFT library, every entry `source = "hypothesis"`, hash pinned in `[check5]` | — |
| BARO ranker output (format is Sonika's `ranker_output.v1.json`) | On dev, `opspilot.verifier.baro.to_ranker_output`. `RANKER_VERSION` 0.5.0 on dev (#35: valid services from the store's view); 0.6.1 on `rohit/baro-onset` (#60) adds `variant = "baro_onset"` records (run_id `baro-baro_onset-<case>-<hash12>`, `onset_ts` set when status ok, `no_anomaly` when no symptom onset). The main record's content is unchanged | Sonika |
| Router API `opspilot.router` | On dev. `run_retry_loop(case_id, diagnose, verify)`, one case. [ROUTER.md](ROUTER.md) | Adhi (feedback), Sonika (records) |
| Audit/replay layout `data/verifier/{runs,records,audit,configs,replays}/` | On dev. The harness reads `records/` or one replay folder, never both. [AUDIT_REPLAY.md](AUDIT_REPLAY.md) | Sonika |

## Who's unblocked

- **Sonika (review of `rohit/docs-batch`):** message: "Docs-only batch PR: the report's setup-failure flags marker
  is settled from D11 (as agreed on #49), and the RE3 TT limitation is added to check 3 (no symptom signals, so
  check 3 abstains and baro_onset errors, as agreed on #60). D5's verifier_pilot.toml max_retries row now reads pr
  dev (#30 merged). The handoff logs the pilot run, the G1e run (60 of 60 ranked), the judge pass and its setup
  check, and the #72 review. No code or config change."
- **Sonika (Gate 1 inputs):** the pilot and G1e bundles are sent (OneDrive). Message for the last one: "The judge
  bundle for a09b6f is on OneDrive: judge/ (261 records), the Ollama log and judge-run.log, with SHA-256 hashes
  (judge/ 60b23540…82eb1, taken from inside the sweep folder so the paths read judge/…; Ollama log 935b13f2…d87f, judge-run.log a7b9a164…c7db71). Setup check is on #37."
- **Sonika:** can read real `baro_filter` verdict records and ranker output, and run her harness
  reader on the joinable fixtures. Every check's `CheckResult` code is on dev.
  Since #35, BARO's `ranked` list and her harness's `valid_services_by_case()` read the same view
  (equal on `re2-tt-004`, 68 services).
- **Adhi:** the router's `diagnose` callable wraps his `run_agent(feedback=...)`. No change to his
  code is needed.
- **Pavani:** nothing waits on her from the verifier side right now.

Messages to send now:

- **To Sonika (`rohit/replay-no-diagnosis`):** "Small 2.4 fix: `scripts/replay.py` exited 2 on a complete audit
  log whose attempt 1 produced no diagnosis (loop_end `no_diagnosis`), because nothing created `replays/` before
  the report was written. It now creates the (empty) replay folder and writes the report: exit 0. Four new tests;
  the real #58 log (gpt-oss, `invalid_submission`) replays with exit 0. No change to records, exit codes or the
  report format."
- **To Sonika (NB3, #58; #58 merged 2026-11-22):** "NB3 from #41 is up: negative findings get their own feedback line,
  'checked, no supporting evidence found:', and 'could not run; missing evidence:' keeps only real
  gaps. Split on the same '(negative finding)' marker your coding reads (tested equal to
  failure_modes.NEGATIVE_MARK). Verdicts and routing unchanged on re2-tt-004 (empty and local store)."
- **To Adhi (FYI, #58; #58 merged 2026-11-22):** "The retry feedback text gains one line type: '- checkN checked, no
  supporting evidence found: ...' for negative findings. No change needed in run_agent."
- **To Pavani or Sonika (PR #60, posted there 2026-11-22):** a quick re-approval after the docs-only push
  (D5 marked confirmed with Sonika's reason; handoff A/B/C line removed). The push dismissed Pavani's approval.
- **To Sonika (D9 (c), #57):** "D9 (c) is up: verdict record 1.2.0, score = passes over the
  applicable checks (not applicable = abstain with no missing evidence; 0.0 if none applies). Your
  adapter needs a matching change so the two PRs merge together: adapters.py 357–362 (R1) and the
  `score: int` type, plus metrics.md §8 and §9 R1. Your ordering already uses float(score). The PR
  lists exactly what. Verdicts and router actions don't change; config hash is still bc5ad633."
- **To Adhi (D9 (c), #57):** "Review request: score change for D9 (c). No change to the agent or to
  retry feedback; verdicts and router actions identical (exhaustive test)."
- **To Adhi (roster rerun, not posted yet):** "Roster rerun on dev (1a3279b + 2fcd970), re2-tt-004,
  one run per model: all three submitted, num_ctx sent matches the roster, pinned digests served, 100%
  GPU, no truncation. Bug in `_check_context`: on Ollama 0.40.11 `prompt_eval_count` already includes
  the cached tokens (equals llama-server's `task.n_tokens` on all 38 requests), so adding
  `prompt_eval_cached_count` doubles the count and the full check fires at about half of num_ctx;
  qwen3-8b was 249 tokens from a false api_error at about 16.8K of 32K. Neither guard path nor the
  digest-mismatch refusal has fired on real data yet. Details in docs/verifier/HANDOFF_verifier.md."

- **To Sonika (PR #26, posted on the PR 2026-11-15):** the `--g1a-result` flag is gone. Pilot
  cases unlock only through `configs/eval.toml` `[pilot] g1a_result` and `g1a_result_sha256`,
  both unset until Gate 1. Fails closed on unset keys, a missing or sealed file, or a hash
  mismatch, so README.md or any other file is refused. Her two non-blocking points are also done.

- **To Adhi and Sonika (PR #36, after your approvals):** "Pushed to #36: Adhi's fix (402786c is
  on dev, not part of #27), origin/dev merged in (the handoff conflict was docs only), the handoff
  brought up to date (#25, #28, #29, #34, #35 merged; #26, #30 open), and D5's check 4 sentence
  updated now that #29 has replaced the stand-in. Docs only, no code or config. Not merged; a
  quick re-look would be welcome."
- **To Sonika (PR #41, after your review):** "Pushed to #41: B1 fixed (the `root-cause ` prefix
  only on a fail with nothing missing; check 2's abstain keeps quiet signals in `reason` only, check 7's
  unsure abstain writes them as `quiet families ...`, i.e. `negative_other`), check 7 writes one item
  for all quiet families (NB2), dev merged in, and tests/test_negative_findings_classify.py runs every
  outcome through `classify_missing` (NB1). NB3 (the feedback label) isn't changed: it would change
  retry feedback, and check 3 already sends a negative finding there on dev. Verdicts, router
  actions and feedback are unchanged on re2-tt-004. Could you re-review?"
- **To Sonika (PR #39):** the codebook asks Rohit to confirm the mode → check mapping (section 1).
  Not done yet.
- **To the team (Gate 0):** "Gate 0 on re2-tt-004 has a submitted diagnosis: local Ollama
  gpt-oss:20b with num_ctx 65536, run agent-ollama-local-20261113T050848Z-37bd5e, $0, 242 s. The
  BARO filter rejects it (BARO's top-1 is ts-order-service; ts-travel-service is 11th). Check 1
  fails it (it cites re2-tt-004/M/2006472, never returned by a tool), checks 2 and 3 abstain, and
  the router rejects it (score 0, sent back); replay matches. Five earlier local runs (qwen3:4b, qwen3:14b, three gpt-oss:20b
  settings) ended invalid_submission, api_error or max_tokens. Details in
  docs/verifier/HANDOFF_verifier.md."

- **To Sonika and Adhi (PR #30, after the dev merge):** "#33 is in, so I merged dev into #30
  (only the handoff conflicted, docs). Since your approvals: the runner reads the pilot list with
  load_pilot_case_ids(); check 4 in the pilot uses onset.py (the stand-in it imported is gone
  since #29); verifier_pilot.toml is re-copied from dev's verifier.toml (#35 changed [baro]);
  PILOT.md has a note on leftover folders after a partial run; your review date is fixed. Could
  you take a quick look before it merges?"

## Open issues

- **Check 2 passes on M2-coded runs (2026-11-23, read-only diagnosis, no code change).** Sonika's G1c cross-tab
  lists 13 runs from sweep a09b6f where both coders coded M2 but check 2 passed. Replayed check 2 on each one: the
  results match the stored verdicts. None of the 13 is in a reserved case, but **9 are on G1a pilot cases**
  (G1a is not recorded yet), so no threshold may be taken from them. The causes overlap:
  (c) brief or small excursions, 10 runs (in 4 of them the run of 5 is one underlying sample, because the series are
  1 s points that change in steps of about 15 s);
  (e) the robust-z bound falls inside the baseline's own p05–p95, or there's a zero baseline with
  `constant_min_abs_delta = 0`, 6 runs;
  (a) the claim asserts no anomaly or a "fluctuation", 2–3 runs;
  (f) most claimed signals were quiet, 3 runs;
  (b) wrong direction, 1 run; (d) a late onset, 1 run.
  In 4 runs (c85ba9, 89515e, 36349b, 2e9bbb) the detector found a sustained shift on the symptom service, so the M2
  coding is worth a second look under rules 1 and 9.
  Candidate fixes: count persistence in samples or seconds; also require the point to be outside the baseline
  band; a direction or polarity field on anomaly claims (Adhi's schema). All values are `[NEEDS]`, to be tuned on
  dev without the reserved and pilot cases. Pavani: confirm the ingest resampling.
- **Replay of a no-diagnosis log (2026-11-22, PR #70, merged 2026-11-24 UTC as `627b5ab`).** With the default `out_dir`,
  `scripts/replay.py` exited 2 (`FileNotFoundError` on `replays/<id>.report.json`) on a complete log with no verdict
  record, because `write_records([])` creates nothing. Fixed by creating `out_dir` before writing; tests in
  `tests/test_audit_replay.py` (no-diagnosis section). Found in the PR #58 real-Ollama test: fresh gpt-oss attempt 1 on `re2-ss-090` ended
  `invalid_submission` (claims missing `signal`), so the rerun used the a09b6f sweep run as attempt 1.
- **`baro_onset` case-onset rule (task 3.3 prep, PR #60).** D9 (d) names `onset.py` but not how per-signal
  onsets become one case onset. **Rule since 2026-11-22:** the earliest clean onset among `[check3]
  symptom_signals` of the symptom service; a cut-off or missing signal is skipped; `no_anomaly` only when every
  signal has data and none shows an onset; any other case without a clean onset is `error`; never `alert_ts`.
  The first rule (any cut-off → error) was revised before 3.3 ran, on Pavani's 80-case count (non-reserved,
  non-pilot dev cases: 12 of 13 cut-off cases had another clean signal). Adhi agreed, Pavani no objection,
  **confirmed by Sonika on #60 (2026-11-22)**. Recorded in D5, marked confirmed.
  **Onset-step counts.** `python scripts/onset_counts.py` reads `load_reserved_case_ids()` and
  `load_pilot_case_ids()` first, drops reserved **and G1a pilot** cases before loading any data (pilot cases
  stay locked until G1a is recorded: Sonika's condition), then re-checks the list with `tuning.guard_cases`.
  Local store, 22 cases left (61 dev cases there): first rule 15 ok, 4 cut off, 3 no data; **new rule 19 ok
  (4 of them skipped a cut-off signal), 0 cut off, 0 no onset, 3 no data**. Pavani's full store (80 cases,
  first rule): 58 ok, 13 cut off, 2 no onset, 7 no data. A first version of the 2026-11-20 #60 comment
  included pilot cases; it was edited to exclude them, and the edit history is kept on purpose.
  **RE3 TT:** `ts-ui-dashboard` has no latency, error or span signals there (Pavani), so the variant returns
  `error` and check 3 abstains: a documented limitation, no proxy signal (agreed on #60).
  **re2-tt-004, both arms (label-free):** top-1 is ts-order-service in both; top-3 / top-5 / top-10 overlap
  2 / 3 / 4; Kendall tau over the 68 services 0.474. Not a result: one case, no labels used.
- **3.3 wording.** The plan says "BARO-onset ablation for check 2" and the verdict-record schema
  mentions `variant = "baro_onset"` for check 2. D9 (d) settles the onset source; whether 3.3 also
  needs a verdict-record side (check 2 or `baro_filter` built from the variant) is open. The PR
  builds the ranker side only, and `baro_filter_record` refuses a variant ranking.
- **G1e sweep verdicts: ranker coverage (fixed).** #64's runner ranked only cases with a submitted diagnosis (as the
  pilot does), so the first real run had ranker output for 50 of 60 cases. Fixed in #69 (`3fd98ba`); the rerun
  ranked 60 of 60. Choices A and B of #64 are settled by D12 (reserved groups count in G1e; the single-pass config
  `verifier_pilot.toml`, hash `0e7d95f3…`), and Sonika agreed C (the one-tree layout) on #49 (her #60 comment, 2026-11-22). The `--include-reserved-for-measurement` flag is a deliberate exception
  to the verifier's V4 guard, for measurement only, under D12.

- **D9 (c) harness side is in (#61, merged 2026-11-21).** Sonika's adapter now reads verdict record
  1.2.0 (score = passes over the applicable checks). On `rohit/score-applicable-checks` (#57) the strict
  xfail on `tests/test_audit_replay.py::test_s6_...` is removed and the joinable `re2-tt-004` verdict-record
  fixtures are bumped to 1.2.0 (verifier 0.2.0). #57 waits for re-approval; it must be on dev before
  check 4 joins `[checks].opspilot`.
- **Ollama context guard (Adhi's).** The double count is fixed (agent 0.4.3), and the guard is now a
  pre-send check (#47, #53, agent 0.7.1). From `a09b6f`: the reply reserve is now the per-model output cap
  (#65, agent 0.8.0), so a reply can no longer overflow the window; the a09b6f flags are decided in D11.
- **Judge-pass setup failures (23).** Agreed on #37 to follow metrics.md §3 rule 6 (judge abstains, no rerun), with
  a G1e sensitivity view without the 8 gpt-oss 500s. Not in docs/DECISIONS.md yet (Adhi to write it up). See
  [Stage 1 sweep log](#stage-1-sweep-log-2026-11-16-to-2026-11-20).

- **Vacuous-path finding (task 3.4).** On `re2-tt-004`, checks 4 and 7 both **pass the hand-made
  wrong-service diagnosis**: latency rises on many services during the fault. Recorded, not tuned
  on this case. The threshold for "path check vacuous" is `[NEEDS]` (D5 condition 1).
- **Check 3 cut-off on `re2-tt-004`.** Check 3 abstains on the correct fixture because the symptom's
  onset is cut off at the window start. The cut-off rule and `onset_search_start = "alert_ts - 15 s"`
  were both set after seeing this case, so it can't judge them. No more `[onset]` changes from this
  case (Rohit, 2026-11-11). Distinct-value persistence is open for task 2.9.
- **Check 4.** Since #29 it uses the shared `onset.py` (with its cut-off rule); the stand-in is
  deleted. Still open: is a path claim required (Adhi and Rohit to settle;
  today a missing full path abstains); Pavani's no-sidecar point (a hop with no
  `istio-error-total` series should abstain, not count as zero); `hop_signals` are Train Ticket
  names.
- **Check 5.** f1–f5 share one `error` signature; RCAEval §3.2 points to logs for those (task 2.9).
  K series with no data before the fault: zero or missing? Open behaviour choice in D5; check 5
  abstains today. Check 5 reads K, which is also BARO's input (G1a).
- **Negative findings across checks (#41).** Only a fail with every signal/family quiet and nothing
  missing is root-cause side (`classify_missing` -> `negative`): check 2 and check 3 share one text,
  so the record union holds it once; check 7 writes one item for all quiet families. Check 7's text
  differs from check 2's, so the same quiet metric signal can count once from each (if check 7 is
  ever in `[checks].opspilot`); Sonika treats the column as present/absent. **Retry-feedback label
  (Sonika's #41 NB3): fixed in [#58](https://github.com/Adhithyan245/OpsPilot/pull/58) (merged 2026-11-22, `24b8bdc`).** An abstain's items
  with `(negative finding)` now go on their own line, "checked, no supporting evidence found:",
  and "could not run; missing evidence:" lists only real gaps. On re2-tt-004 `wrong_service` (local
  store) check 3's quiet root cause moves to the new line; verdicts and router actions are unchanged.
  It changes the text the agent reads on a retry, so Adhi should know (no code change on his side).
- **Check 7.** Claimed signals count toward the metrics family (`root_cause_claimed_signals = true`,
  a D5 behaviour choice). Uses M only, no K.
- **Check 1.** Q1 (comparing cited values) needs a diagnosis schema v2. The pilot must pass the
  agent run record to check 1 so the unseen-ID rule applies (Sonika's PR #13 point 1).
- **Router.** V5 rules provisional; open: `accept_requires_pass`, neutral not-applicable abstains,
  no record for attempts without a diagnosis. ROUTER.md.
- **Replay** doesn't rebuild `baro_filter` records yet (AUDIT_REPLAY.md open point 1).
- **BARO filter.** Q7 answers provisional. Unscored services stay in `ranked` with `score: null`
  (Sonika's schema); a separate `unscored` list is her call. How the harness counts non-submitted
  runs (no `baro_filter` record) is hers too.
- **Multi-source BARO.** D-1 (RE3 has no series files), D-2, D-3, D-4, D-7 open in
  mmbaro_inputs.md §6. For Pavani: record the alias table in the store fingerprint so D-6b can
  check the store, not just config files.
- **`rfc3339-validator`** waits on Adhi's test fix; date-time format checking is off until then.
- **Raw folder name in old PR #6 commits:** gone from the branch, but GitHub keeps force-pushed
  commits reachable by SHA. Removing them for good needs GitHub Support.
- **Decision-ID clash.** The reserved-groups proposal is "D4" in docs/eval/sync_agenda.md, but
  docs/DECISIONS.md's D4 is "No branch rules on dev". The reserved-groups agreement (Adhi and Rohit
  on PR #22, Pavani on #33) isn't in docs/DECISIONS.md yet. Worth raising with Sonika.

The questions Q1–Q11 and findings I1–I12 are in
[verifier_interfaces.md §6](verifier_interfaces.md#6-missing-unclear-or-inconsistent).

## Decisions (verifier workstream)

| ID | Date | Decision | By |
|---|---|---|---|
| V1 (amended) | 2026-11-08 | PROJECT_PLAN.md and TEAM_PLAN.md are the source of truth wherever they define something. Where they are silent (checks 1, 2, 3, 5, 7), the proposal's wording is a DRAFT for the team to confirm: [check_definitions_draft.md](check_definitions_draft.md) | Rohit |
| V2 | 2026-11-08 | Verifier docs live in `docs/verifier/` | Rohit |
| V3 | 2026-11-09 | `score` = number of passing checks. Harness order: verdict, then score, then `root_cause.confidence` | Sonika, agreed by Rohit |
| V4 | 2026-11-09 | No BARO pilot before the reserved-groups sign-off. Never run, inspect or tune on reserved groups. Every multi-case script calls `load_reserved_case_ids()` first and raises on a reserved case | Rohit |
| V5 | 2026-11-10 | Provisional router rules: any fail → reject; abstain with missing evidence → not_sure; not-applicable abstain neutral; else accept, needing ≥ 1 pass; `max_retries = 2`; only reject is sent back | Rohit (provisional; now under D5) |
| D-6 / D-6b | 2026-11-10 | Multi-source BARO trace columns map through `trace_op_series.service`; the alias is pinned into our config hash | Rohit, Pavani confirmed |
| V6 | 2026-11-11 | Provisional shared onset detector and checks 2 and 3. [CHECKS_2_3.md](CHECKS_2_3.md) | Rohit (provisional; now under D5) |
| V7 | 2026-11-11 | Provisional check 5 and fault signature library. [CHECK5.md](CHECK5.md) | Rohit (provisional; now under D5) |
| V8 (D9 (c)) | 2026-11-20 | `score` = passes over the applicable checks (team decision D9 (c), 2026-11-17). Not applicable = abstain with empty `missing_evidence` (router rule 3's line); an abstain naming missing evidence applies and counts as not passed; 0.0 when no check applies (D5 behaviour rule). Rule 4a reworded to "no check applies" (same verdicts). Verdict record 1.2.0, verifier 0.2.0 | Team (D9 (c)); details Rohit |

Team-wide: **D5** (docs/DECISIONS.md, 2026-11-11) makes every provisional value above usable on
dev until M2, never sets a `[NEEDS]` value, and requires any PR that changes a provisional value
to update its table in the same PR.

## Next step

1. **This PR (`rohit/docs-batch`, docs only):** Sonika's review, then merge.
2. **Send Sonika the judge bundle** (still to do): the a09b6f `judge/` folder, the Ollama log and `judge-run.log`,
   with the SHA-256 hashes in the [Gate 1 inputs log](#gate-1-inputs-log-2026-11-21-to-2026-11-24-utc), on OneDrive
   as for the others. The pilot and G1e bundles are already sent (OneDrive, with hashes).
3. **Review Adhi's DECISIONS.md entry** for the 23 judge setup failures and #37 items 4 and 5, when he opens it.
4. **#72:** merged (`d019334`; agent 0.8.1, judge 0.2.1). If the team reruns any judge 500s, the PR's note on mixing judge 0.2.0 and 0.2.1
   applies.
5. **Gate 1 meeting:** take the vacuous-path finding, Q7, the check-definition questions and the check 2 M2 note
   (Open issues). After Gate 1, add checks 4, 5, 7 to `[checks].opspilot` in the G1c order; whoever commits the G1a
   decision record sets `[pilot] g1a_result` and `g1a_result_sha256` in `configs/eval.toml` (Sonika's file), which
   unlocks the pilot cases for the tuning harness.
6. **Task 3.3:** the run itself waits for 3.1 (multi-case, so `load_reserved_case_ids()` first); its verdict side
   (router `variant`) is still open (Open issues, "3.3 wording").
7. **#39:** confirm Sonika's mode → check mapping for G1c, if still needed.

Done since the last update: #58, #60, #64, #69 and #70 merged; D11 recorded (#55); D5's pilot `max_retries` row
now `pr dev` (this PR); the pilot run (the G1a pilot, recorded by Sonika), the G1e run and the judge pass are done;
the pilot and G1e bundles are sent.

## Report section draft (task 5.3, 2026-11-20)

- **Status:** Rohit's report text is on dev in
  [docs/report/verifier_sections.md](../report/verifier_sections.md) (#59, `cca42be`). `rohit/docs-batch` settles
  the setup-failure flags marker from D11 and the D11 marker (#55 merged), and adds the RE3 Train Ticket limitation
  to check 3, the G1e and pilot runs, and the #57/#60 versions. Docs only, no code or config.
- **What's in it:** sections 3.4–3.9 (checks, router, verdict record, audit and replay, BARO filter and
  multi-source BARO, frozen config), 5.1a (Stage 1 setup findings: sweep `7812a7` set aside (#49), the five
  context-guard bugs, the compact format (#52), the rerun `a09b6f`), 5.3a (pilot runner), 7.4 (hidden-fault
  test), and 12.1/12.3/12.5 (setup, versions, replay). It follows Sonika's skeleton numbering on PR #46,
  which is not on dev yet; once #46 merges, each part moves into her section file and this file goes.
- **How to check it:** `python scripts/list_report_placeholders.py` (on #46's branch) lists its markers:
  8 `[RESULT]` and 5 `[PENDING]` markers as of 2026-11-24 (counted with grep; the lister is on #46). No accuracy figure is claimed.
- **Who's unblocked:** Sonika, once Rohit opens the PR. Message: "My report text (sections 3.4–3.9, 5.1a,
  5.3a, 7.4 and the verifier parts of 12) is on #<PR>, numbered to fit your skeleton on #46. Results are
  [RESULT] markers in your format, open items [PENDING]. Could you check that the mapping table at the top
  matches where you want each part?"
- **Open:** this branch edits the end of this handoff, and PR #56 edits the same file elsewhere, so whichever
  merges second may need a small docs-only merge.
- **Next step:** move each part into Sonika's section files once #46 merges. 5.1a's opening note now describes the G1e
  and pilot runs, 5.3a gives the pilot counts (17 judged, 15 not submitted; no agreement figure), and the version
  markers are settled (verdict record 1.2.0 and verifier 0.2.0 from #57, `RANKER_VERSION` 0.6.1 from #60).
