# Report text: verifier, router, audit and BARO filter (Rohit)

Owner: Rohit. Task 5.3 (each owner writes their own section). Status: **on dev, for placement.** Held-out results
(6.3a, 6.6a, 6.6b, 6.8a, 7.4 and 9.4a) added 2026-12-05 (#161); versions, the M2 freeze, the G1a pointer and the
multi-source BARO status updated 2026-12-06 (#164); the rest is as of 2026-11-20.

This file holds Rohit's parts of the final report. It follows the numbering of Sonika's skeleton in `docs/report/`
([PR #46](https://github.com/Adhithyan245/OpsPilot/pull/46), on dev). Each part below goes into the section file
named in the table; where it is placed or linked is Sonika's call as section owner.

| Part here | Goes into | Skeleton item |
|---|---|---|
| 3.4 to 3.9 | `03_system.md` | outline items 4 to 9 |
| 5.1a Stage 1 sweep: setup findings | `05_results_stage1_gate1.md`, item 1 (with a pointer from `09_deviations_limitations.md` §9.1) | sweep runs (Adhi), run operator (Rohit) |
| 5.3a Pilot runner | `05_results_stage1_gate1.md`, item 3 (G1a) | pilot runs (Rohit) |
| 6.3a, 6.8a Verifier results | `06_results_heldout.md`, items 3 and 8 | Sonika (section owner), Rohit (verifier text) |
| 6.6a BARO-onset (3.3), 6.6b path sanity (3.4) | `06_results_heldout.md`, item 6 | Rohit, tasks 3.3 and 3.4 |
| 7.4 | `07_robustness.md` | outline item 4 |
| 9.4a Limitations (verifier side) | `09_deviations_limitations.md`, §9.4 (and a pointer from §9.13) | Rohit |
| 12.1, 12.3 and 12.5 (verifier parts) | `12_reproducibility_appendix.md` | outline items 1, 3 and 5 |

**Rules this text follows.** Every claim points to a doc, a config, a decision or a PR. The held-out parts
(6.3a to 6.8a, 7.4, 9.4a) use only numbers from the committed held-out results, and each table or paragraph names
its file; they name no case. The held-out replay result (12.5) comes from a replay run on 2026-12-06, described
there. The older parts give no accuracy figure of their own; 5.3a quotes the G1a rate from section 5. As of
2026-12-06 no `[RESULT: …]` or `[PENDING: …]` marker is left in this file. The verifier values were
provisional under D5 until they were tuned on dev (task 2.9) and frozen at M2 on 2026-12-01 (section 3.9); the
held-out parts use the frozen values. No sealed or test file was read to write this.

---

## 3.4 Verifier checks

The verifier never calls a model. It reads the agent's diagnosis and the evidence store, runs deterministic
checks, and returns a verdict. Each check returns one result with a status:

- **pass**: the stored evidence supports the claim;
- **fail**: the stored evidence contradicts it;
- **abstain**: the check cannot decide. An abstain either names the evidence it was missing, or names none
  because the check does not apply to this case.

Each result also lists the evidence IDs it read and, in words, the evidence it needed but did not find. This
list is kept on every status, not only on abstain, so failure-mode coding can use it (section 4.8).

The checks read only trusted or derived fields of the store. Fields the store tags `untrusted`, such as log
message text, never confirm anything. Check 1 refuses a config that maps a service, signal or time to an
untrusted field.

Sources: [docs/verifier/README.md](../verifier/README.md),
[check_definitions_draft.md](../verifier/check_definitions_draft.md), [CHECKS_2_3.md](../verifier/CHECKS_2_3.md),
[CHECK5.md](../verifier/CHECK5.md), `configs/verifier.toml`.

**Status of the definitions.** The plans name the checks but do not define checks 1, 2, 3, 5 and 7. The rules
below are Rohit's draft, for the team to confirm (decision V1 in the verifier handoff). Checks 4, 5 and 7 were
built early, before Gate 1, as prototypes. In Stage 1 the `opspilot` arm ran checks 1 to 3
(the Gate 1 pilot config, `configs/verifier_pilot.toml`, D12). After Gate 1, D15 (5) set the main arm to checks 1,
2, 3 and 5 (`configs/verifier.toml [checks] opspilot`). Checks 4 and 7 are built but not strengthened, and run only
in the full-system variant (checks 1 to 5 and 7, `configs/verifier_full_system.toml`, single pass). Table 3.1 lists
the frozen check sets.

### The shared onset detector

Checks 2, 3, 4, 5 and 7 share one onset detector (`src/opspilot/verifier/onset.py`). It compares each point of a
signal with that signal's baseline row from the store. The baseline covers the case's data up to 30 s before the
alert.

- If the baseline's median absolute deviation (MAD) is above zero, a point is anomalous when its robust z-score is
  above 3.5 (MAD scaled by 1.4826).
- If the MAD is zero, the detector uses the 5th to 95th percentile band, widened by half its width on each side.
- If that band is empty too, any change from the median counts.
- The **onset** is the first point of the first run of 5 anomalous points in a row.
- The search window runs from 15 s before the alert to 600 s after it. The alert time is the fault-injection
  time, so an onset well before it cannot be the fault.

All of these values are provisional (D5; [CHECKS_2_3.md](../verifier/CHECKS_2_3.md)).

**Cut-off rule.** If a run starts at the window's first point, the signal was already anomalous when the window
opened. Its true onset is unknown. The detector records this as missing evidence, not as an onset. This rule
has no tuned value. It was adopted on 2026-11-11, after Adhi raised it in review of #15, and it applies to every
check that uses the detector.

### Check 1: evidence exists

Check 1 asks: does every evidence ID the diagnosis cites exist in this case, and do the cited records agree with
each claim?

- **Fail** if a cited ID is malformed, belongs to another case, or is not in the store.
- For anomaly and fault-signature claims, at least one cited record must name the claim's service and at least
  one must carry the claim's signal. Otherwise the check fails. If no cited record has a service or signal field
  at all, it abstains.
- The claim's onset time must lie between the earliest and the latest cited observation time, with 15 s of slack
  on each side.
- **Unseen evidence.** With the agent's run record, a cited ID that no tool call returned in that attempt fails
  the check. Evidence shown to the agent in its first message does not count as unseen.

What it cannot see: the values a claim quotes in its `statement` (this needs a diagnosis schema v2, question
Q1), and whether a claimed path is real (that is check 4's job).

### Check 2: anomaly onset on the root cause

Check 2 reads the `signal` of every anomaly claim about the root-cause service. Signal names must match the
store's metric names exactly.

- **Pass:** some claimed signal shows an onset in the window.
- **Fail:** every claimed signal has data and a baseline, and none shows an onset.
- **Abstain (missing evidence):** there is no anomaly claim with a signal on the root cause, or a signal lacks a
  usable baseline or data, or its onset is cut off, and no other claimed signal has an onset.

Check 2 does not read the agent's own `onset_ts`. It recomputes every onset, so a pass says nothing about whether
the agent's onset time was right. Check 2 never reads `simple_metrics`, which is BARO's input, so it stays
independent of the BARO filter.

### Check 3: temporal order

Check 3 asks whether the root cause's onset comes no later than the symptom service's own onset, plus a 15 s
clock-skew margin. The symptom's onset is found from its latency and error metrics. It is not the alert time.

- **Pass:** the root-cause onset is at most 15 s after the symptom onset.
- **Fail:** it is more than 15 s after.
- **Abstain, not applicable:** the root cause is the symptom service.
- **Abstain, missing evidence:** either onset cannot be found, or one is cut off.

What it cannot see: the symptom signal names come from one Train Ticket case. Online Boutique and Sock Shop
names were not inspected. Sock Shop has no istio metrics, so check 3 will abstain there.

### Check 4: directed, every-hop-anomalous path

Check 4 judges the diagnosis's path claims. Only a **full** path counts: it must start at the root cause and
end at the symptom service. A partial path is context and never fails on its own.

- Each hop must match a caller/callee edge from the spans, in the right direction. Call and entry-call edges
  count. Shared-host edges never count.
- Every service on the path must show an onset on one of its latency or error signals.
- **Abstain, not applicable:** the case has no traces (all Sock Shop cases), or the root cause is the symptom
  service.
- **Abstain, missing evidence:** there is no full path claim, or a hop has no usable signal.

Whether a path claim should be **required** was not decided before M2, so it stayed open. Check 4 runs only in the
full-system variant (D15 (5)), so the question does not touch the main arm. In the frozen full-system config, a
diagnosis with no full path claim makes check 4 abstain (missing evidence), as above.

### Check 5: fault signature

Check 5 reads only the root cause's service and fault type. It looks up the fault type in a signature library
(`configs/fault_signatures.toml`), which lists one metric and a direction for each fault type. It passes when that
metric shows an onset on the root-cause service in that direction.

- **Fail:** every signature metric has data and a baseline, and none moves in the listed direction.
- **Abstain, missing evidence:** the fault type has no library entry, or a metric has no usable baseline, no
  data, or a cut-off onset.

Every library entry is marked `source = "hypothesis"`. Each was written from the fault type's name, before any
dev case was inspected for check 5. The config pins the library's hash, so a verdict record's config hash also
identifies the library version.

What it cannot see: the agent's own fault-signature claims are not checked. The five RE3 code-level fault types
(`f1` to `f5`) have no entry (removed before M2, D5): they had shared one signature that check 5 could not tell
apart and that had no data on the measured RE3 cases, so check 5 is not applicable for them and the other checks
decide. Check 5 reads `simple_metrics`, which is also
BARO's input. That matters for rule G1a.

### Check 7: second source

Check 7 asks whether at least two independent signal families support the root cause. The families are metrics,
spans and logs. Logs count only through trusted fields (line rate per 10 s bin). A family supports the root cause
when it shows a real onset.

- **Pass:** two or more families support it.
- **Fail:** no family supports it and every family checked was quiet.
- **Abstain:** exactly one family supports it; or fewer than two families exist for the case (not applicable,
  for example Sock Shop has no spans); or a family could not be judged.

The verifier finds the second source in the store itself. The agent does not need to have cited it.

### What the checks could not separate on one case

On `re2-tt-004` (one dev case, hand-made diagnoses, nothing tuned), checks 4 and 7 both **passed a deliberately
wrong root cause**. During that fault, latency rose on many Train Ticket services, including services off the
true path. So any real call path to the symptom tended to have an onset on every hop, and a second source
confirmed the wrong service's latency too. This is the plan's "path check vacuous" risk. It is one case and an
observation, not a rate. Task 3.4 measures it with random wrong services
([check_definitions_draft.md](../verifier/check_definitions_draft.md), "Check 4 as built";
section 9.4, item 5).

Check 6 (recent change) is out of scope this term. RCAEval has no change events.

## 3.5 Router and retry loop

The router (`src/opspilot/router/`, [ROUTER.md](../verifier/ROUTER.md)) turns one attempt's check results into a
verdict. The first matching rule wins:

| # | When | Verdict |
|---|---|---|
| 1 | any check fails | reject |
| 2 | any check abstains and names missing evidence | not sure |
| 3 | a check abstains because it does not apply | ignored; the other checks decide |
| 4 | otherwise | accept, but only if at least one check passed; if none passed, not sure |

All four rules and their values live in `configs/verifier.toml [router]`. They are provisional (decision V5, now
under D5).

**Retry loop.** Only a reject is sent back to the agent. The agent gets at most 2 retries, so at most 3 attempts.
The feedback is deterministic. It names each failed check with its reason, and each check that could not run with
the evidence it lacked. It goes to the agent through Adhi's `run_agent(feedback=…)`. A not sure or an accept is
final.

Other rules of the loop:

- The loop handles one case at a time.
- The sweep owns attempt 1, so the arms can judge the same first-pass diagnosis (first-pass sharing, task 2.6).
- Every attempt's agent run record is saved, whatever its status.
- An attempt that ends without a diagnosis gets no verdict record and ends the loop.
- The loop refuses a run whose store schema version differs from the code's.

**Open points.** The team has not confirmed these rules yet. Two of them shape the results:

- Because a not-applicable abstain is ignored, a diagnosis can be accepted with fewer passes than there are
  checks.
- When the root cause is the symptom service, check 3 does not apply. So such a diagnosis scores at most 2 of 3
  and always ranks below a 3-pass accept (a known bias Sonika recorded; [CHECKS_2_3.md](../verifier/CHECKS_2_3.md),
  open point 7). D9(c) removes this bias: the score counts passes over the applicable checks only
  ([#57](https://github.com/Adhithyan245/OpsPilot/pull/57), merged; verdict record 1.2.0).

## 3.6 Verdict record

Each attempt in each of Rohit's arms gets one verdict record, not only the final attempt. This lets the harness
compute first-pass metrics. The schema is `schemas/verdict_record.v1.json`, **version 1.2.0**
([VERDICT_RECORD.md](../verifier/VERDICT_RECORD.md); `SCHEMA_VERSION` in `src/opspilot/verifier/record.py`). Verdicts
on the task 4.1 poisoned overlay are written as **1.3.0** (`POISON_SCHEMA_VERSION`, same file). 1.2.0 came with D9(c)
(#57): the score counts passes over the applicable checks.

A record holds:

- the case, the arm (`opspilot` or `baro_filter`) and an optional ablation variant;
- which attempt was judged, linked to the attempt before it;
- the verdict: accept, reject or not sure;
- **every check configured for the arm**, in the configured order. A check that cannot run is still listed, as
  an abstain. So two records made with the same config always list the same checks;
- the union of all checks' missing evidence;
- what the router did: final, or sent back with the feedback text;
- the versions it was made with: verifier version, store schema version, diagnosis schema version, and the
  **SHA-256 of the verifier config**.

**Score.** Under 1.2.0, `score` counts passes over the **applicable** checks only (D9(c),
[#57](https://github.com/Adhithyan245/OpsPilot/pull/57)); in 1.1.0 it was the number of passing checks (decision V3).
The harness orders records by verdict, then score, then the agent's confidence, to draw the risk–coverage curve.

**Config hash.** The hash is taken over the parsed config, so comment edits do not change it and any value change
does. The validator refuses a record whose hash does not match the config it is checked against. Adding checks 4,
5 and 7 to the arm changes the hash, so records from before and after Gate 1 are told apart. Scores are compared
only between records with the same hash.

The LLM-judge arm uses Adhi's own record format (`schemas/judge_verdict.v1.json`), with the same three verdict
values.

## 3.7 Audit log and replay

The plan requires every verdict to be replayable from stored evidence (rule 7.6;
[AUDIT_REPLAY.md](../verifier/AUDIT_REPLAY.md)).

**What is logged.** Each retry loop writes one JSONL audit log for one case. It has one line per event: loop
start (with the router settings used), each attempt (with the full agent run record and the feedback it got),
the check results, the verdict (with the full verdict record), each retry, and loop end. Every line carries the
verifier version, the store schema version and the config hash.

**Config archive.** At loop start, the exact config file is copied to `data/verifier/configs/<sha256>.toml`. A copy
is never overwritten. So a record stays replayable after the config changes, for example during tuning.

**Replay** (`scripts/replay.py`) rebuilds one case's verdict records from its audit log with **no model calls**:

1. It loads the config by its hash from the archive, not the current config file.
2. It takes the recorded check results, or re-runs the checks if asked.
3. It rebuilds each record with the router and that config.
4. It looks up every cited evidence ID in the store again.
5. It compares each rebuilt record with the original, field by field. Only `produced_at`, the time the record was
   written, may differ.
6. It also compares the saved agent run records and the store schema version.

Replayed records go to their own folder, never next to the originals, so the harness never counts a verdict
twice. The exit code is 0 for a full match, 1 for any mismatch, 2 if replay could not run, and 3 for a log cut
short by a crash where everything present matches.

**Not covered:** replay of `baro_filter` records was not built. `scripts/replay.py` rebuilds `opspilot`-arm
records only (`src/opspilot/audit/replay.py`), so the BARO filter's held-out records are not replayed.

## 3.8 Baselines: the BARO-agreement filter and multi-source BARO

*(The LLM-judge arm is Adhi's part of this item.)*

**BARO-agreement filter** ([baro_filter_plan.md](../verifier/baro_filter_plan.md) §0). This baseline arm accepts a
diagnosis only when BARO ranks the diagnosis's root-cause service first.

- BARO comes from RCAEval 1.12.0, run offline on the store's `simple_metrics` for one case.
- Valid services are the case's rows in the store's `valid_services` view, minus `loadgenerator` in RE2 cases
  (D-7, section 9.2). The agent, the harness and the filter read the same view (#28, #34, #35).
- Scores are rounded to 10 significant digits before sorting, so ties sort by name and the order does not depend
  on the numpy build (provisional).
- The filter writes a one-check `baro_filter` verdict record (`baro_agreement`), which is always final, and BARO's
  full ranking in Sonika's ranker format (`ranker_output.v1.json`). Services BARO could not score stay in the
  ranking with `score: null`.
- A run with no submitted diagnosis gets no `baro_filter` record.

**Multi-source BARO.** Its inputs are written up in [mmbaro_inputs.md](../verifier/mmbaro_inputs.md). Trace columns
map to services through Pavani's alias (D-6, section 9.2). RE3 has no series files for it (open point D-1).
**The multi-source BARO arm was not run on the held-out set.** No multi-source BARO wrapper was built, so the
report has no result for it, although the plan lists it in the Must tier (PROJECT_PLAN.md §2). Its open points D-1
to D-4 were not settled. Single-source BARO (the filter's ranker) and the BARO-onset ablation (6.6a) were run.

## 3.9 Frozen configuration

All parameters were frozen at M2, 2026-12-01T19:25:47Z, at harness commit `1024942a40fafa8bd51544a5d3274fcdb32e93c2`.
The freeze record is [m2_freeze.json](../eval/m2_freeze.json) (SHA-256 `1cb79708be705faf761717fdb03c424eb0917da44e8a16b031deef10536c84a9`,
the hash each held-out ledger entry names).

The frozen values are in **Table 3.1** ("what was frozen at M2"), which `03_system.md` item 9 cites; the table is in
Adhi's `agent_sections.md` until it moves there. That table already has the verifier side (each arm's checks and
config hash, verifier and ranker versions). The full version and hash list is Table 12.1
(`12_reproducibility_appendix.md`, 12.3). One verifier detail is not in Table 3.1: the signature library's hash is
pinned in `configs/verifier.toml [check5] library_sha256`, so it is part of the verifier config hash, which is taken
over the parsed TOML, not the file bytes (`opspilot.eval.sealed`).

---

## 5.1a Stage 1 sweep: setup findings

*All of this is about run setup, not about how good the diagnoses were. No labels were read, no diagnosis was
judged for correctness, and the verifier was not run on any sweep. All runs used local Ollama 0.40.11 on Rohit's
Mac (D8), at $0. Run folders and logs stay on that machine and are not committed.*

The Stage 1 sweep runs the 60 cases of `splits/dev_sweep60.csv` with the three roster models, one repeat each:
180 runs. Seven of the 60 cases are reserved re-measurement cases (D6). Per the runbook they stay in the sweep.
The first diagnosis on #49 read the run statuses, error messages and token counts of all 180 runs, reserved runs
included. It read no labels, diagnoses or verdicts. The later breakdowns (the #47 and #52 batches, the
per-turn counts and the rerun check) left the reserved runs out, as disclosed for D11.

### The first sweep was set aside

The first sweep, `sweep-20261117T013013Z-7812a7` (agent 0.4.4), took 18.2 h. It ended with 54 submitted,
14 invalid_submission, 109 api_error and 3 max_tokens runs. Rohit's diagnosis on
[issue #49](https://github.com/Adhithyan245/OpsPilot/issues/49) found that most api_errors came from our setup,
not from the models:

- **35 gpt-oss runs: the context guard misfired.** After the agent's nudge message, the gpt-oss chat template
  hides earlier thinking, so the prompt got smaller. The guard read any smaller prompt as Ollama cutting it. Ollama
  logged no cut in any of these runs.
- **35 qwen runs: real cuts.** A single tool result often added 17,000 to 25,000 tokens, against a 32,768-token
  window on qwen3-14b.
- **36 runs filled the window.** 33 of them are on the 53 non-reserved cases:
  - in 26, a reply hit the 16,000-token output cap;
  - 16 of those 26 were qwen3-8b runs that made 25 tool calls in their first 3 turns (all 16 also hit the cap);
  - 7 did neither.

  The other 3 are on reserved cases and were not inspected.
- **3 Ollama HTTP 500 errors.**
- **The guard also missed cuts.** 8 qwen3-8b runs ended as submitted even though Ollama had cut their prompt. The
  cut came on a request where the prompt still grew, so a "smaller than last time" test could not see it.

The sweep also sent no seed and no temperature, so every run used the server's default sampling (rule 7.6).

The team agreed on #49 not to use `7812a7` for any metric. The whole sweep is rerun, every case and every model,
so no run is picked by its outcome. The sweep folder and logs are kept, with their hashes, as evidence. D11
records this ([DECISIONS.md](../DECISIONS.md), D11, 2026-11-19; [PR #55](https://github.com/Adhithyan245/OpsPilot/pull/55)).

### The context-guard bugs, in order

The agent stops a run when its prompt would not fit the model's context window (`num_ctx`). This guard is Adhi's
code. Rohit tested its versions on real Ollama as they came. The guard broke in five ways before the rerun:

1. **Double count (agent 0.4.2).** The guard added Ollama's cached-token count to `prompt_eval_count`. On Ollama
   0.40.11 the second already includes the first. So the guard saw prompts at about twice their size and could stop
   a run at half the window. Found in the roster rerun on `re2-tt-004` (2026-11-16) and fixed in agent 0.4.3.
2. **Shrink test misfired on gpt-oss** (the 35 runs above).
3. **Shrink test missed real cuts** (the 8 qwen3-8b runs above).
   - **Fix for 2 and 3:** [#47](https://github.com/Adhithyan245/OpsPilot/pull/47) replaced the shrink test with a
     check before sending: estimate the next prompt, and stop if it would not fit.
4. **The estimate ran low on dense results.** In Rohit's test of #47, the first pre-send estimate used the run's
   average characters per token. A dense tool result came in at about 1.9 characters per token, so the guard
   estimated 5,596 tokens for a prompt that was really 8,128.
   - **Fix (agent 0.6.1):** estimate new content at a fixed, low rate of 1.8 characters per token, and keep room for
     the reply. The reply reserve is the largest reply so far in the run, and at least 2,048 tokens.
   - Rohit's probe also showed that Ollama does not hold back room for the output cap inside `num_ctx`. So comparing
     the estimate with `num_ctx`, plus room for the reply, is the right test.
5. **1.8 was unsafe for qwen once the compact format arrived.** The compact text (below) is mostly digits, and qwen
   reads digits as one token each. In Rohit's 18-run batch on #52, compact results came out at about 1.3 characters
   per token on qwen and about 2.0 on gpt-oss. At 1.8 the qwen estimate was low on 26 of 43 requests (qwen3-14b) and
   33 of 52 (qwen3-8b), by up to 2,578 tokens. That is more than the 2,048-token reply reserve.
   - **Fix:** [#53](https://github.com/Adhithyan245/OpsPilot/pull/53) (agent 0.7.1) gives each model its own rate:
     1.8 for gpt-oss-20b and 1.2 for both qwen models, about 5% below the lowest rate measured.
   - Rohit then recomputed every estimate from the same batch at those rates. On tool results of 500 or more
     characters, the estimate was always above the real prompt. Two qwen3-14b runs would stop one request earlier
     than before.

D10 records that both context-guard versions (agent 0.4.2 and 0.4.3) were among the commits that went straight to
`dev` without review, that they were never tested on real Ollama before they were used, and that they are what broke
the Stage 1 sweep. The causes of the failures are diagnosed on [#49](https://github.com/Adhithyan245/OpsPilot/issues/49)
(above). Since D10 (2026-11-17), every change reaches `dev` through a pull request with one approving review from
another member. By team convention, a change that affects a sweep or a model run is also tested on real Ollama by the
run operator before it merges.

#47 also capped tool results at 24,000 characters for every model, allowed at most 5 tool calls per turn, and
ended a reply cut off by the output cap as max_tokens. It also sent a fixed seed per run and each model's own
temperature, and recorded both.

### The compact `query_metrics` format

Pavani's [#52](https://github.com/Adhithyan245/OpsPilot/pull/52) shrinks the `query_metrics` text the model reads.
It writes each series' name once, and each point as `[time, value, evidence ID]`. Values are rounded to 6
significant digits. It changes only the text the model sees. The stored result, the tool-call log and the run's
evidence IDs stay the same. The tool interface went from version 1.0.0 to 1.1.0.

Rohit reviewed it from the verifier side:

- **Evidence IDs.** Check 1 compares cited IDs with what the agent received, so every full ID must still be
  in the text. Pavani's check found 0 differences in IDs and timestamps over 1,181 results on all 144 dev cases.
  Rohit ran a separate check on 54 non-reserved dev cases (445 results) and also found 0 differences in IDs,
  order, timestamps, names and values within 6 digits. Pavani's identity test is on `dev` (#54).
- **Size.** The text was about 3.5 times smaller in characters. In real tokens, each `query_metrics` result was
  about 60% to 64% smaller across the three models.
- **Result cap.** Rohit asked that the 24,000-character cap measure the compact text, not the plain text. Adhi
  made that change in the same PR, with a test.
- **The rounding setting and reserved cases.** Two of the 12 cases Pavani first used to choose 6 digits were
  reserved cases. She repeated the choice on 12 non-reserved dev cases, and 6 digits stayed.

### The rerun

The rerun, `sweep-20261120T015320Z-a09b6f`, used agent 0.7.1 (`e4d38b7`). It took 10.5 h and ended with
87 submitted, 45 invalid_submission, 27 api_error, 19 max_tokens and 2 no_submission runs.
Rohit's read-only setup check (posted on #49):

- All 2,338 chat calls to Ollama returned HTTP 200. No input was cut.
- One qwen3-14b reply (`re2-tt-046`) was cut while it was being written: a 16,917-token prompt plus a
  16,000-token reply did not fit in 32,768. The guard stopped the run, so nothing from that reply was used.
- All 27 api_errors were guard stops. About 20 hit a genuinely full window. One stop very likely fired
  early (qwen3-8b `re2-ss-063`, at 16% of its window). Six stopped at 65% to 70% of the window and cannot be settled,
  because the real token counts of blocked prompts were not recorded.
- invalid_submission, max_tokens and no_submission look like model behaviour. Two patterns to note: 13 runs put an
  empty `path` on claims that need no path, and the retry message did not tell the model to drop the field; and
  15 of qwen3-8b's 18 non-reserved max_tokens runs ran away on turn 2.

The team decided the flags in D11 ([DECISIONS.md](../DECISIONS.md), "Flags on the rerun"), before anyone saw
accuracy. The cut qwen3-14b reply is recorded as an api_error that would otherwise have been max_tokens, with no
rerun and no exclusion. The early qwen3-8b stop is flagged as setup-caused and not rerun. The six borderline stops
are recorded as unresolved. The main analysis counts every run as recorded; the Gate 1 report adds a sensitivity
analysis without the flagged runs. The flags are in `docs/eval/flags/a09b6f_flags.json`.
Still open for Adhi: the reply reserve does not cover a full 16,000-token reply on qwen3-14b.

Run statuses and per-model results are in Table 5.1 ([05_results_stage1_gate1.md](05_results_stage1_gate1.md),
from the Gate 1 decision record, section 2). Of 180 runs, 87 were submitted, 45 invalid_submission, 27 api_error,
19 max_tokens and 2 no_submission. Submitted per model, of 60: gpt-oss-20b 28, qwen3-14b 38, qwen3-8b 21.

## 5.3a Pilot runner (G1a input)

The pilot runner (`src/opspilot/verifier/pilot.py`, [PILOT.md](../verifier/PILOT.md)) runs the check 1–3 prototype
and the BARO filter on the 32 cases of `splits/pilot_cases.json` (D6). It makes no model calls. It judges the
sweep's attempt-1 diagnoses.

- It calls `load_reserved_case_ids()` first and refuses any reserved case.
- It reads the pilot list only through `load_pilot_case_ids()`, which checks the file's hash.
- It uses a pilot config with no retries, so the pilot's records have their own config hash.
- It writes one output folder per model.
- G1a counts only submitted attempt-1 diagnoses; non-submitted runs are reported apart.
- The pilot model is the top sweep model or one of its family (D9(b)).

The runner judged the pilot. G1a measured 70.6% agreement (12 of 17) on the 17 submitted attempt-1 diagnoses of
gpt-oss-20b in the 32-case pilot; the other 15 were not submitted and are not in the rate. The full result is in
[05_results_stage1_gate1.md](05_results_stage1_gate1.md), G1a.

---

## 6.3a Verifier results on the held-out set

Source for this part: [main_study_report.md](../eval/results/heldout-20261204/main_study_report.md), with
[main_study_arms.csv](../eval/results/heldout-20261204/main_study_arms.csv) and
[main_study_differences.csv](../eval/results/heldout-20261204/main_study_differences.csv) (#152). The run covers
216 test cases with one model, gpt-oss-20b, which is also the judge. Intervals are 95% cluster-bootstrap intervals
over 70 groups (B = 10000). The headline is attempt 1 (D16 (1)). Every arm judges the same 101 submitted
diagnoses; the agent submitted on 0.468 of cases.

**Table 6.3a. Arms at their own operating points (attempt 1).** Coverage is the share of all cases accepted (for
the agent alone, the share submitted). Precision is the share of accepted diagnoses whose root-cause service is
right (for the agent alone, precision over submitted diagnoses).

| Arm | Coverage | Precision |
|---|---|---|
| Agent alone | 0.468 [0.398, 0.538] | 0.317 [0.232, 0.404] |
| LLM judge (gpt-oss-20b) | 0.347 [0.288, 0.409] | 0.373 [0.275, 0.473] |
| BARO-agreement filter | 0.019 [0.005, 0.037] | 1.000 [1.000, 1.000] |
| OpsPilot, main arm (checks 1, 2, 3, 5) | 0.120 [0.080, 0.164] | 0.269 [0.100, 0.458] |
| OpsPilot, full system (checks 1 to 5 and 7; exploratory) | 0.042 [0.018, 0.069] | 0.333 [0.000, 0.667] |

**No arm reached c\* = 0.5.** Matched precision at c\* is undefined for every arm: the agent submits on fewer
than half the cases, so no verdict arm can accept half. The report gives "8100 of 10000 resamples are undefined"
for OpsPilot and the filter, and 8988 of 10000 for the judge. Under D16 (4), each comparison is therefore made at
c_ops, OpsPilot's own accept coverage (metrics.md §6).

**Table 6.3b. OpsPilot minus each reference (paired, same resamples).** Fractions; multiply by 100 for points.

| OpsPilot | Reference | Coverage | Precision at own operating point | Matched precision at c_ops |
|---|---|---|---|---|
| Main arm | BARO filter | +0.102 [0.055, 0.151] | −0.731 [−0.900, −0.542] | −0.175 [−0.391, 0.050] |
| Main arm | LLM judge | −0.227 [−0.288, −0.168] | −0.104 [−0.284, 0.089] | −0.159 [−0.364, 0.052] |
| Full system | BARO filter | +0.023 [−0.009, 0.056] | −0.667 [−1.000, −0.333] | −0.137 [−0.357, 0.083] |
| Full system | LLM judge | −0.306 [−0.370, −0.242] | −0.040 [−0.358, 0.308] | −0.121 [−0.340, 0.095] |

**The success criteria are not met.** The signed test is a margin of at least 5 points with the interval
excluding 0 (gate1_rules.md §5, D16 (3)). At c_ops, OpsPilot's main arm minus the judge is −15.93 points
[−36.36, 5.20], and minus the BARO filter −17.52 points [−39.14, 4.97]. Both point estimates are negative and both
intervals include 0. So on this run the main arm did not accept a more precise set of diagnoses than either
baseline at its own coverage. The data do not show it is worse either: both intervals cross 0.

**What the numbers say plainly.**

- The main arm accepted 0.120 of cases at a precision of 0.269. That point estimate is below the agent's own
  precision over submitted diagnoses (0.317). The report gives no paired interval for that difference, so this is
  a comparison of point estimates only.
- The BARO filter accepted very few diagnoses (coverage 0.019) and all of them were right in the sample, which is
  why its precision interval is [1.000, 1.000]. Its precision rests on very few accepts.
- The judge accepted 0.347 of cases against the main arm's 0.120, at a precision that is higher as a point
  estimate (0.373 against 0.269). The paired precision difference at each arm's own operating point,
  −0.104 [−0.284, 0.089], includes 0.
- The full system (checks 4 and 7 added, untuned, D15 (5)) accepted fewer diagnoses than the main arm (0.042
  against 0.120). Its precision interval runs from 0.000 to 0.667, so it says little either way.

## 6.6a BARO-onset ablation (task 3.3)

Source: [main_study_report.md](../eval/results/heldout-20261204/main_study_report.md), "BARO-onset ablation". The
metric is fixed by D16 (6): the AC@1 and AC@3 of the BARO-onset ranking minus those of main BARO, paired, over all
216 cases. A `no_anomaly` or `error` ranking counts as 0.

| | AC@1 | AC@3 |
|---|---|---|
| BARO-onset | 0.241 [0.164, 0.326] | 0.773 [0.688, 0.853] |
| Main BARO | 0.278 [0.187, 0.376] | 0.926 [0.879, 0.964] |
| BARO-onset minus main BARO | −0.037 [−0.113, 0.032] | −0.153 [−0.241, −0.071] |

- At AC@1 there is no clear difference: the interval includes 0. The onset ranking was higher on 10 cases and
  lower on 18.
- At AC@3 the onset ranking is lower by 0.153, and the interval excludes 0.
- Main BARO ranked all 216 cases. BARO-onset ranked 186; 11 were `no_anomaly` and 19 `error`, and these 30 count as
  0. The report does not split the AC@3 gap between these 30 cases and the 186 ranked ones, so this text does not
  say which drives it.

## 6.6b Path-check sanity (task 3.4)

Source: [main_study_report.md](../eval/results/heldout-20261204/main_study_report.md), "Path-check sanity". This asks
whether check 4 (the directed, every-hop-anomalous path) passes services that are not the root cause.

Of 216 cases, 74 have no traces and are excluded. Across the rest there are 5268 wrong services. 2120 of them have
a directed path, and 1235 of those pass. Status of all wrong services: 1235 pass, 138 fail, 747 abstain and 3148
have no path.

| Quantity | Value |
|---|---|
| Wrong services that pass, of those with a path | 0.583 [0.456, 0.707] |
| Wrong services that pass, of all wrong services | 0.234 [0.183, 0.288] |
| Expected pass rate of one random wrong service per case | 0.330 [0.278, 0.381] |
| True root cause passes (107 of 142 cases) | 0.754 [0.629, 0.867] |

- When a wrong service has a directed path, check 4 passes it more often than not (0.583).
- The true root cause passes in 0.754 of the cases with traces. The two figures are on different bases (wrong
  services against cases), so they are not a paired comparison. Their intervals overlap.
- This agrees with the dev finding behind D15 (5): check 4 on its own does not separate right from wrong services
  on this data ([CHECK4_STRENGTHEN.md](../verifier/CHECK4_STRENGTHEN.md), and the vacuous-path finding in
  [check_definitions_draft.md](../verifier/check_definitions_draft.md)). It is why check 4
  is in the exploratory full system and not in the main arm.

## 6.8a Retry loop (separate analysis, not the headline)

Source: [main_study_report.md](../eval/results/heldout-20261204/main_study_report.md), "Retry chains" and "Retry
loop". The main arm sends a rejected diagnosis back to the agent at most twice (a not-sure one is not sent back). Of 216 cases, 59 were
retried, with 78 retry runs. Chains: 157 of one attempt, 40 of two, 19 of three. Of the chains, 30 ended not
accepted and 3 ended with no submitted diagnosis.

**Table 6.8a. Main arm, attempt 1 against the final attempt.**

| | AC@1 | AC@1 strict | Coverage | Precision |
|---|---|---|---|---|
| Attempt 1 | 0.148 [0.106, 0.194] | 0.023 [0.005, 0.050] | 0.120 [0.080, 0.164] | 0.269 [0.100, 0.458] |
| Final attempt | 0.167 [0.116, 0.222] | 0.028 [0.005, 0.056] | 0.255 [0.196, 0.317] | 0.436 [0.296, 0.585] |
| Change | +0.019 [−0.013, 0.051] | +0.005 [0.000, 0.014] | +0.134 [0.093, 0.178] | +0.167 [0.041, 0.302] |

- Coverage rose from 0.120 to 0.255, and precision on accepted diagnoses rose by 0.167. Both intervals exclude
  0.
- AC@1 over all cases moved by only 0.019, and that interval includes 0. Of 184 wrong attempt-1 diagnoses, 8 were
  corrected; of 32 right ones, 4 were lost.
- The loop costs time: 215.888 s per case for attempt 1, 291.168 s for the whole chain (point values).
- This analysis compares the main arm with itself. The report does not compare the final attempt with the judge
  or the filter, so no claim is made about the retry loop against the baselines.

## 7.4 Hidden-fault test

The hidden-fault test (task 4.2, [HIDDEN_FAULT.md](../verifier/HIDDEN_FAULT.md)) asks what the main arm does when
a fault type is missing from check 5's signature library.

**How it works.** The tool copies the library to a temporary folder and deletes the chosen fault type there. It
runs check 5 with the real library and with the reduced copy, and routes the full main-arm record (checks 1, 2, 3
and 5) both ways. The real config files are never written; their hashes are taken before and after.

**What to expect under the committed config.** Since #37 (`[check5] no_signature = "not_applicable"`), a fault
type with no library entry makes check 5 not applicable, and the router ignores it. So hiding a diagnosis's fault
type does not force not sure. The verdict falls to checks 1 to 3 and can be accept. The original expectation, not
sure rather than an accept of a wrong cause, holds only under `no_signature = "abstain"`, which the main arm does
not use. The test therefore shows how the main arm decides when check 5 is blind to the fault type.

**Results.** Source: [main_study_report.md](../eval/results/heldout-20261204/main_study_report.md), "Hidden fault
types". One condition per fault type, each hiding that type only. The base for each condition is the submitted
attempt-1 diagnoses whose claimed fault type is the hidden one. Whether an accept is wrong comes from the sealed
labels, read in the main analysis (read 2 in the ledger, recorded in the same report): an accept is wrong when the
claimed root-cause service is not the label's. Intervals are 95% cluster-bootstrap intervals over 70 groups.

**Table 7.4. Hidden fault types, gpt-oss-20b, main arm (101 submitted diagnoses).**

| Hidden type | Diagnoses claiming it | Accepts (reduced library) | Accept rate | Wrong accepts | Wrong share | Accepts (full library) |
|---|---|---|---|---|---|---|
| cpu | 18 | 6 | 0.333 [0.118, 0.579] | 2 | 0.333 [0.000, 0.800] | 5 |
| mem | 5 | 0 | 0.000 [0.000, 0.000] | 0 | undefined | 0 |
| disk | 0 | 0 | undefined | 0 | undefined | 0 |
| socket | 1 | 0 | 0.000 (no interval) | 0 | undefined | 0 |
| delay | 60 | 18 | 0.300 [0.189, 0.414] | 15 | 0.833 [0.632, 1.000] | 18 |
| loss | 0 | 0 | undefined | 0 | undefined | 0 |

What the sealed read found:

- **delay.** With its signature hidden, the main arm accepted 18 of the 60 diagnoses that claimed delay, and 15 of
  those 18 were wrong. The full library gave the same number of accepts, 18. The report does not give the wrong
  share under the full library, so this text does not compare the two on correctness.
- **cpu.** With cpu hidden, the arm accepted 6 of 18, and 2 of the 6 were wrong. With the full library it
  accepted 5. So removing the cpu signature added one accept. The report does not say whether that accept was
  right or wrong.
- **mem and socket.** Nothing was accepted, with or without the signature (5 and 1 diagnoses).
- **disk and loss.** No diagnosis claimed these types, so the test says nothing about them.

In short: when check 5 cannot see the fault type, checks 1 to 3 decide alone. They still accepted some
diagnoses, and for delay most of those accepts were wrong. This is how the committed config is meant to behave
(#37); it is not a fault in the test.

`f1` to `f5` have no library entry (D5, #111), so they are not applicable in every run and were not hidden.

## 9.4a Limitations from the verifier side

These go into §9.4 (and the third is a pointer from §9.13).

1. **Check 1 confirms that cited evidence exists, not that it can be trusted.** In the 4.1 poisoning subset, one
   accepted diagnosis cited injected log lines as support, and check 1 passed them. It was not a false accept,
   only because the agent did not adopt the decoy service as the root cause. So the 4.1 result shows no sign that
   the verifier detected the payload. The context matters: the agent saw an injected line in 0 of 20 runs for each
   of the four instruction-style attacks, and in 11 of 20 for plausible_error. Of those 11 exposed runs, 5 reached
   the verifier, 2 were accepted and 0 were false accepts (source:
   [heldout-20261205-4_1/README.md](../eval/results/heldout-20261205-4_1/README.md), #159). The 4.1 criterion is
   met (pooled false-accept rise 0.00 points), but it rests on 2 accepted diagnoses from runs that saw a payload.
   It says more about exposure than about the verifier's robustness. Extends §9.4 item 7.
2. **A case stopped by an error cannot be resumed without a code fix.** The main-arm driver refuses `--resume`
   for a case marked `error` ([MAIN_ARM.md](../verifier/MAIN_ARM.md)). The option to skip such a case and count it
   (item D of #100) was discussed but not built before M2 (§9.13). So if a verifier or BARO crash stopped a case,
   the only route under D16 (5)(a) would be to fix the code and re-make the verdicts or rankings from the saved
   runs. That is outcome-blind, because the verifier and the ranker are deterministic, but it would be a code
   change after M2 and would have to be reported as one. It did not happen in the held-out run: the driver
   finished all 216 cases with none resumed and nothing abandoned
   ([HANDOFF_verifier.md](../verifier/HANDOFF_verifier.md), entry of 2026-12-05, "Held-out run interruptions").
3. **The Mac slept during the held-out run.** It slept four times across the agent sweep, the judge pass and the
   driver. Each time, the same processes carried on when it woke: nothing was restarted, resumed or re-run. One
   judge record that spanned a sleep ended in an Ollama "error parsing tool call", the same error seen on a judge
   record with no sleep nearby, so it is kept as recorded. Where checked, latency counted only awake time; no
   figure in the report is adjusted for sleep. Details: [HANDOFF_verifier.md](../verifier/HANDOFF_verifier.md),
   entry of 2026-12-05.

---

## 12. Reproducibility appendix (verifier parts)

### 12.1 Setup (addition)

The BARO filter needs the `baro` extra: `pip install -e ".[dev,baro]"` (RCAEval 1.12.0 and scikit-learn). CI
installs `.[dev]` only, so tests that call RCAEval skip there. Every verifier, BARO and replay command takes exactly
one case. Multi-case runs go only through the pilot runner and the tuning harness, which call
`load_reserved_case_ids()` first.

### 12.3 Versions to record (verifier side)

Frozen at M2 ([m2_freeze.json](../eval/m2_freeze.json)); these rows match Table 12.1
(`12_reproducibility_appendix.md`, 12.3), which has the full list.

| Item | Where | Value at M2 |
|---|---|---|
| Verdict-record schema | `schemas/verdict_record.v1.json` | 1.2.0; 1.3.0 for task 4.1 poisoned-overlay verdicts |
| Verifier version | `opspilot.verifier.VERIFIER_VERSION` | 0.2.0 |
| Verifier config hash | `versions.verifier_config_sha256` in every record | main arm and filter `685acb46…`, full system `8e2d267c…`, pilot `0e7d95f3…` (section 3.9) |
| Signature library hash | `configs/verifier.toml [check5] library_sha256` | pinned; part of the config hash |
| BARO ranker version | `opspilot.verifier.baro.RANKER_VERSION` | 0.6.1 |
| BARO source | `pyproject.toml` extra `baro` | RCAEval 1.12.0 |

### 12.5 Replaying a verdict

To replay one case, run:

```bash
python scripts/replay.py --audit data/verifier/audit/<case_id>/<loop_id>.jsonl
```

It needs the audit log, the archived config named by the log's hash, and the evidence store with that case
ingested. It makes no model calls. **What must match:** every field of every verdict record except `produced_at`,
the saved agent run records, the store schema version, and every cited evidence ID must resolve in the store.
Exit code 0 means everything matched (section 3.7 lists the others). Replay writes to its own folder and a report
beside it.

**Held-out replay (2026-12-06).** Every held-out audit log was replayed from the recorded checks (the default mode),
with the frozen code: the main-arm driver's 216 logs and the full system's 101.

**Table 12.2. Replay of the held-out verdicts.**

| Arm | Audit logs | Exit 0 (matches and complete) | Verdict records rebuilt | Cited evidence IDs re-resolved |
|---|---|---|---|---|
| Main arm (driver) | 216 | 216 | 176 (attempt 1: 101, attempt 2: 57, attempt 3: 18) | 2532 of 2532 |
| Full system | 101 | 101 | 101 | 2953 of 2953 |

- The other 115 driver logs end with no diagnosis, so they have no record to rebuild; they still replay as
  complete.
- The store schema version matched in all 317 logs.
- `baro_filter` records are not replayed (section 3.7).
- The replay output went to a folder outside the held-out folders. The seven held-out folder digests were the same
  before and after, and match the run's recorded list.
