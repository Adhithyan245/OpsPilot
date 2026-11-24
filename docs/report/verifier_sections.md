# Report text: verifier, router, audit and BARO filter (Rohit)

Owner: Rohit. Task 5.3 (each owner writes their own section). Status: **draft for review; no results.**
Last updated 2026-11-24 (setup-failure flags settled from D11; RE3 Train Ticket limitation added to check 3; the G1e
and pilot runs described; version markers settled from #57 and #60).

This file holds Rohit's parts of the final report. It follows the numbering of Sonika's skeleton on
[PR #46](https://github.com/Adhithyan245/OpsPilot/pull/46) (`docs/report/`), which is not on `dev` yet. Once #46
merges, each part below moves into the section file named in its heading, and this file is deleted.

| Part here | Goes into | Skeleton item |
|---|---|---|
| 3.4 to 3.9 | `03_system.md` | outline items 4 to 9 |
| 5.1a Stage 1 sweep: setup findings | `05_results_stage1_gate1.md`, item 1 (with a pointer from `09_deviations_limitations.md` §9.1) | sweep runs (Adhi), run operator (Rohit) |
| 5.3a Pilot runner | `05_results_stage1_gate1.md`, item 3 (G1a) | pilot runs (Rohit) |
| 7.4 | `07_robustness.md` | outline item 4 |
| 12.1, 12.3 and 12.5 (verifier parts) | `12_reproducibility_appendix.md` | outline items 1, 3 and 5 |

**Rules this text follows.** Every claim points to a doc, a config, a decision or a PR. No accuracy figure is
given: no AC@k, precision or agreement rate. Numbers that Gate 1 or later stages produce are `[RESULT: …]`
markers, and open choices are `[PENDING: …]` markers, in the skeleton's format. Every verifier value below is
**provisional under D5** until it is tuned on dev (task 2.9) and frozen at M2. No sealed or test file was read
to write this.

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
built early, before Gate 1, as prototypes. In Stage 1 the `opspilot` arm runs checks 1 to 3 only
(`configs/verifier.toml [checks]`). Checks 4, 5 and 7 join the arm after Gate 1, in the order rule G1c sets.
[RESULT: check set in the opspilot arm after Gate 1, in G1c order; Table 3.1; Rohit, Gate 1 decision record]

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

**RE3 Train Ticket has no symptom signals.** In RE3 Train Ticket the symptom service, `ts-ui-dashboard`, has no
latency or error metrics (only 14 container metrics), no spans, and no log lines with a level or error field
(Pavani's check of the 7 non-reserved RE3 Train Ticket dev cases). So the symptom's onset cannot be found, and check 3
abstains with missing evidence on these cases (unless the root cause is the symptom service, where it does not
apply). The `baro_onset` variant for task 3.3 splits at the same symptom onset, so it returns `error` on these cases.
This is a documented limitation, with no proxy signal in its place (agreed on
[#60](https://github.com/Adhithyan245/OpsPilot/pull/60) by Rohit, Pavani and Adhi). Neighbouring services cannot be
confirmed as on the path without spans, and container metrics have the same generic-signal problem as checks 4
and 7 (section 3.4, "What the checks could not separate on one case").

### Check 4: directed, every-hop-anomalous path

Check 4 judges the diagnosis's path claims. Only a **full** path counts: it must start at the root cause and
end at the symptom service. A partial path is context and never fails on its own.

- Each hop must match a caller/callee edge from the spans, in the right direction. Call and entry-call edges
  count. Shared-host edges never count.
- Every service on the path must show an onset on one of its latency or error signals.
- **Abstain, not applicable:** the case has no traces (all Sock Shop cases), or the root cause is the symptom
  service.
- **Abstain, missing evidence:** there is no full path claim, or a hop has no usable signal.

Whether a path claim should be **required** is still open
[PENDING: is a path claim required for check 4; Adhi and Rohit].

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
(`f1` to `f5`) share one entry, so check 5 cannot tell them apart. Check 5 reads `simple_metrics`, which is also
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
  ([#57](https://github.com/Adhithyan245/OpsPilot/pull/57), merged as `65197d9`).

## 3.6 Verdict record

Each attempt in each of Rohit's arms gets one verdict record, not only the final attempt. This lets the harness
compute first-pass metrics. The schema is `schemas/verdict_record.v1.json`, **version 1.2.0** on `dev` since
[#57](https://github.com/Adhithyan245/OpsPilot/pull/57) ([VERDICT_RECORD.md](../verifier/VERDICT_RECORD.md)). Records
at 1.1.0 still validate, so stored records stay readable.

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

**Score.** Since verdict record 1.2.0 (verifier 0.2.0, [#57](https://github.com/Adhithyan245/OpsPilot/pull/57),
D9(c)), `score` is the passes over the **applicable** checks: a number from 0 to 1, and 0 when no check applies. A
check does not apply when it abstains and names no missing evidence. In 1.1.0 it was the number of passing checks
(decision V3). The harness orders records by verdict, then score, then the agent's confidence, to draw the
risk–coverage curve. The change landed before check 4 joins the arm, as D9(c) requires.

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

**Not covered yet:** replay does not rebuild `baro_filter` records.
[PENDING: replay of baro_filter records from the saved BARO ranking; Rohit, task 2.4 follow-up]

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
[PENDING: multi-source BARO wrapper built, and its open points D-1 to D-4 settled; Rohit]

## 3.9 Frozen configuration

[RESULT: frozen verifier config hash, check set in the opspilot arm, and agent version at M2; Table 3.1; Rohit and Adhi, task 2.9]

At the time of writing, nothing is frozen. Every value in `configs/verifier.toml` and `configs/fault_signatures.toml`
is provisional under D5. `python scripts/check_provisional_values.py` checks that D5's table still matches the
configs.

---

## 5.1a Stage 1 sweep: setup findings

*All of this is about run setup, not about how good the diagnoses were. No labels were read and no diagnosis was
judged for correctness. The verifier ran on the rerun `a09b6f` only, for Gate 1 inputs: the G1e sweep verdicts
(checks 1–3 and the BARO filter, single-pass config `configs/verifier_pilot.toml`, hash `0e7d95f3…`, D12) and the
G1a pilot (section 5.3a). Rohit read no labels for either. All runs used local Ollama 0.40.11 on Rohit's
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
records this ([PR #55](https://github.com/Adhithyan245/OpsPilot/pull/55), merged as `d9a941b`).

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

The team decided the flags on #49 before anyone had seen accuracy (Sonika's proposal, agreed by Adhi, Pavani and
Rohit), and D11 records them:

1. qwen3-14b `re2-tt-046` is recorded as an api_error that would otherwise have been max_tokens. A 16,000-token
   runaway reply does not submit with any window, so it is a non-submitted run either way. It is not rerun or
   excluded.
2. qwen3-8b `re2-ss-063` is flagged as setup-caused, because the guard stopped it at 16% of its window. It is not
   rerun: the same code and seed reproduce the stop, and a fixed guard would mix agent versions in one sweep.
3. The six borderline stops (qwen3-14b `re2-ss-040`, `re2-ss-059`, `re2-ss-084`, `re3-ss-021`; qwen3-8b
   `re2-tt-059`, `re2-tt-060`) are recorded as unresolved, because their real token counts were not recorded.

The main analysis counts every run as recorded (they are saved runs, so the sweep is valid under D9 (e)). The Gate 1
report adds two sensitivity views: (a) without `re2-ss-063`, and (b) without all 7 flagged stops. If either view
changes a Gate 1 outcome, the decision record says so.
Still open for Adhi: the reply reserve does not cover a full 16,000-token reply on qwen3-14b.

[RESULT: run status counts and coverage ceiling per model on sweep a09b6f, after the setup-failure decision; Table 5.1; Adhi runs (task 1.4), Sonika metrics (task 1.8)]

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

The runner judged the real pilot once, on gpt-oss-20b's attempt-1 runs from sweep `a09b6f`: 17 pilot cases judged
(submitted diagnoses) and 15 not submitted, with no case missing a stored run. The agreement rate is in Sonika's
Gate 1 report and the G1a decision record, not repeated here.
[RESULT: G1a agreement rate on the pilot, with the count of pilot cases not in the rate; Table 5.4; Rohit pilot (task 1.7), Sonika Gate 1 report]

---

## 7.4 Hidden-fault test

The hidden-fault test (task 4.2, [HIDDEN_FAULT.md](../verifier/HIDDEN_FAULT.md)) asks what the verifier does when
a fault type is missing from the signature library. The expected answer is not sure, not an accept of a wrong
cause.

**How it works.** The tool copies the library to a temporary folder and deletes the chosen fault types there. It
then runs check 5 twice, once with the real library (the control) and once with the reduced copy, and routes the
reduced result. The real config files are never written. Their hashes are taken before and after, and any change
is an error.

**Expected.** For a hidden fault type, check 5 abstains with "fault signature for <type>" as missing evidence, and
the router gives not sure (router rule 2). For any other fault type, check 5 gives the same result as the control.

**Prototype only.** The mechanism was run on one dev case, `re2-tt-004`, with hand-made diagnoses, and behaved as
expected in all four set-ups tried. Check 5 was routed alone, because it is not in the arm yet. In the full
verifier, any other check's fail decides first. The real test runs after M2 on the frozen verifier and many cases.
[PENDING: which fault types to hide, and how many, for the Stage 4 run; team]
[RESULT: verdicts and accepted precision with hidden fault types; Table 7.4; Rohit, task 4.2]

One known limit: `f1` to `f5` share one signature. Hiding one of them leaves the others' identical entries in place.

---

## 12. Reproducibility appendix (verifier parts)

### 12.1 Setup (addition)

The BARO filter needs the `baro` extra: `pip install -e ".[dev,baro]"` (RCAEval 1.12.0 and scikit-learn). CI
installs `.[dev]` only, so tests that call RCAEval skip there. Every verifier, BARO and replay command takes exactly
one case. Multi-case runs go only through the pilot runner, the G1e sweep-verdicts runner and the tuning harness, which call
`load_reserved_case_ids()` first. Only the sweep-verdicts runner may include reserved cases, behind an explicit
flag, for measurement only (D12).

### 12.3 Versions to record (verifier side)

At the time of writing (not frozen):

| Item | Where | Value now |
|---|---|---|
| Verdict-record schema | `schemas/verdict_record.v1.json` | 1.2.0 on dev (#57) |
| Verifier version | `opspilot.verifier.VERIFIER_VERSION` | 0.2.0 on dev (#57) |
| Verifier config hash | `versions.verifier_config_sha256` in every record | changes with any value change |
| Signature library hash | `configs/verifier.toml [check5] library_sha256` | pinned; part of the config hash |
| BARO ranker version | `opspilot.verifier.baro.RANKER_VERSION` | 0.6.1 on dev (#60; adds the `baro_onset` variant, main ranking unchanged) |
| BARO source | `pyproject.toml` extra `baro` | RCAEval 1.12.0 |

[RESULT: the full list of versions and hashes used in the held-out run; Table 12.1; Rohit and Adhi, Stage 3 run record]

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

[RESULT: replay match rate on the held-out verdicts; Table 12.2; Rohit, task 2.4 and 5.1]
