# Decision log

Recorded team decisions. CLAUDE.md rule 0.1 treats these as a source of truth alongside the plans.
Newest first. Each entry says who decided, what, why, and what happens next.

---

## D17: The LLM-judge prompt is frozen as first written (task 2.5); its prompt-effort budget is recorded

- **Date:** 2026-11-26 (before M2 and before any held-out run)
- **Proposed by:** Adhi (owner of the LLM-judge arm). **Status: for team approval on this PR.**
- **Decision:**
  1. **The judge prompt is not tuned.** `JUDGE_SYSTEM` stays as first written on 2026-11-06 (commit `5f59d9b`,
     before any result), and the judge arm is frozen at M2 as it is: judge 0.2.1, the same tools, interface and
     evidence as the agent, blind to the diagnosing model, gpt-oss-20b as the G1e and main-study judge (D14).
  2. **The prompt-effort budget (rule 7.7)** is recorded in `docs/agent/JUDGE_ARM.md`: the run budget (15 tool
     calls, 20 turns, reply cap `min(8000, the model's cap)`, the same guard and result cap as the agent), and the
     design effort (one prompt version, never tuned, no judge output used to change it).
  3. **The report states the asymmetry.** OpsPilot's thresholds are tuned on dev (task 2.9); the judge's prompt is
     not. That favours OpsPilot. It goes in the threats to validity and the deviations as a departure from task
     2.5's "tuned prompt": any OpsPilot advantage over the judge is against an untuned judge.
- **Why:** with M2 on 2026-12-02 (D15), a tuning round would cost Mac time in the Stage 2 window and would tune on a
  small dev sample. A prompt written before any result, with its history recorded, is the more defensible baseline.
- **What changes:** no code or config value. `docs/agent/JUDGE_ARM.md` is added; the comment on `[judge]` in
  `configs/agent.toml` points to it (comment only, so the config hash doesn't change).

---

## D16: Main-study analysis rules, fixed before the held-out run

- **Date:** 2026-11-25 (before M2 and before any held-out run)
- **Proposed by:** Sonika (#37, 2026-11-25, comment 7181365542). **Agreed by Pavani on #37.** **Pending:** Adhi's and
  Rohit's approval of this PR. Recorded by Sonika.
- **Decision:**
  1. **Headline = attempt 1** (metrics.md §1, as signed). Every arm (OpsPilot with checks 1, 2, 3 and 5; the LLM
     judge; the BARO filter) judges the **same diagnoses** with the **same denominators**. The retry loop is a
     **separate, labelled analysis** of the full system, not part of the headline.
  2. **Full-system variant.** The full system (checks 1 to 5 and 7, D15 (5)) is a **second verifier config** with
     `max_retries = 0`, its own config hash, **frozen at M2**, and reported as **exploratory** (D15). The harness
     accepts **one config hash per (arm, variant)**.
  3. **Success criteria stay as signed** in gate1_rules.md §5 (2026-11-15, before any results): a precision margin of
     **at least 5 points with the 95% interval excluding 0**, against the judge and against the BARO-agreement filter.
     D15's "point estimates decide" covers **Gate 1's rules only**, not these criteria.
  4. **An arm that cannot reach `c* = 0.5`** is reported as **"not matched at c\*"**, and matched precision is
     compared at **`c_ops`** instead. Evidence from the dress rehearsal (#88): gpt-oss-20b submits on 46.7% of cases,
     so matched precision at `c*` was undefined in most resamples.
     An arm ‘cannot reach c*’ if its matched precision at c* is undefined on the original sample, or undefined in
     more than the configured max_undefined_fraction (5%) of the bootstrap resamples, the same rule the CIs use;
     implemented in src/opspilot/eval/success.py (#94).
     ‘Not matched at c*’ also covers an arm that reaches c* but whose realised coverage is outside the match tolerance (coverage.match_tolerance, 5 points) of the other arm’s there; such a comparison also falls back to c_ops, where the tolerance applies again, and is ‘not computable’ only if it fails there too (#94).
     When an arm cannot reach `c* = 0.5`, the §5 success test (a margin of at least 5 points with the 95% CI excluding 0) is applied at `c_ops` instead, and the report says so ("not matched at c\*"); it is not reported as "not evaluable".
  5. **The test runs once.** No agent or judge run is re-run. Every run counts as recorded: `api_error` and guard
     stops as non-submitted, judge failures as abstains (D14), and the report flags them. There are **two
     exceptions** to "no re-runs", both outcome-blind: (a) a **crash of a deterministic component**, the verifier
     or the ranker (BARO), is fixed and re-run, since it gives the same verdict or ranking for the same evidence
     (metrics.md §9 R5, §10); a ranker `error` record (the ranker ran but could not rank the case) counts as recorded; (b) a case with
     no saved run record, because the process was interrupted by an infrastructure fault (a crash, a kill, a machine restart), is completed from scratch with the same seed: completing an unfinished case is not re-running a recorded one. The trigger must be infrastructure only, never anything about the case's content or result. The interrupted partial output is moved to `abandoned/`, kept and never read by any analysis, and every abandonment is counted and reported.
  6. **Main model and judge.** gpt-oss-20b is the main model (D13 (c)) and the main judge (D14), **named by a config
     key** (`gpt-oss-20b`, `configs/agent.toml`), not by position or by result. **Task 3.3's metric** is the AC@1 and
     AC@3 of the BARO-onset ranking **minus** those of main BARO, with **paired cluster-bootstrap CIs**.
- **Why:** these rules are written before the held-out run so that none is chosen after seeing it (CLAUDE.md rules
  7.2, 7.4, 7.5). Point 3 keeps D15's after-the-results choice from loosening the thresholds signed before Stage 1.
  Point 4 comes from the rehearsal showing that a fixed `c*` is undefined for an arm that submits on fewer than half
  the cases. Point 5 separates agent and judge runs, which are not deterministic and not re-run, from the verifier,
  which is.
- **What changes:** metrics.md (§3 rule 5, §6, §9 R5, §10, §11) and gate1_rules.md (§4, §5) are updated in this PR to
  cite D16. No threshold value changes.

---

## D15: Deadline Dec 8; scope cuts; checks 4 and 7 in a secondary variant; Gate 1 signed off in writing

- **Date:** 2026-11-25
- **Proposed by:** Adhi (team chat and #81, 2026-11-24), with changes from Pavani, Rohit and Sonika. **Agreed by all
  four:** Sonika and Pavani on #81 (2026-11-24/25), Rohit in the team chat (2026-11-25). Recorded by Adhi.
- **Decision:**
  1. **Deadline.** All work is done by **2026-12-08**; the presentation is on **2026-12-09**; submission is by
     **2026-12-10**. This closes the plan's `[NEEDS: deadline]` (CLAUDE.md section 10, PROJECT_PLAN.md, TEAM_PLAN.md).
     The start date and hours per person stay open.
  2. **Schedule** (a plan, not a gate; dates can move inside the deadline):
     - Gate 1 signed off by 2026-11-26.
     - Stage 2 build and tuning on dev, 2026-11-26 to 11-30: check 5, the shared detector's persistence fix (counting
       distinct samples, tuned with checks 2, 5 and 7; Rohit), the LLM-judge arm (2.5) and diagnosis sharing across
       arms (2.6; Adhi), thresholds (2.9).
     - Dev dry run of all Must arms on 2026-12-01 (Rohit's Mac). Sonika runs the full metrics pipeline on its output
       on 2026-12-01/02, so the harness is tested end to end before the held-out run.
     - **M2 on 2026-12-02**: every parameter, threshold, prompt and check frozen (rule 7.4).
     - Held-out test run **once** on 2026-12-03/04 (rule 7.5), then metrics, curves and CIs (Sonika), the BARO-onset
       ablation (3.3) and the sanity checks (3.4).
     - Report, package, README and replay check, finished by 2026-12-08.
     Rohit's Mac stays otherwise idle on the dry-run and held-out days. Sonika is available in the evenings this week,
     so her steps are planned around that.
  3. **Dry-run fallback.** If the dev dry run hits a setup failure, it is fixed and a short smoke test (a few dev cases,
     all Must arms) is run before M2. The held-out run is never started straight after a fix, because it runs once.
  4. **Scope cuts**, in the plan's cut order:
     - Stage E (showing the gap): cut.
     - The DiagGuard-prompt and sanitization arms: cut.
     - The second main-study model and the RQ3 model comparison: not run, since G1d gives gpt-oss-20b alone (D13 (c)).
     - The poisoning evaluation (Should, task 4.1): a small subset only, and only if the Mac is free after the held-out
       run; otherwise cut.
     - The Must tier is not cut.
  5. **Checks 4 and 7** (Must tier) are built and reported, but not strengthened: Rohit's dev measurements show they
     cannot separate right from wrong diagnoses on this data (CHECK4_STRENGTHEN.md, CHECK7_STRENGTHEN.md; #76, #77).
     Two configurations are fixed now and frozen at M2, before any held-out run:
     - **Main OpsPilot arm:** checks 1, 2, 3 and 5. The results report this arm. On dev today
       `[checks].opspilot` is still checks 1, 2 and 3; Rohit adds check 5 when it lands in Stage 2, before M2.
     - **Secondary variant:** the full system (checks 1 to 5 and 7, with 4 and 7 untuned and their guards off; the
       guard flags are on #76 and #77, whose hold ended when the Gate 1 record with G1a merged, #81), run on the same diagnoses. It makes no model calls and is reported as exploratory, next to the negative findings.
  6. **Gate 1 is signed off in writing**, by each member's approval of #81 (the Gate 1 decision record), instead of
     in a meeting. This is a deviation from the plan's shared duty to attend the Gate 1 meeting, and the report's
     deviations section says so. The record also states the team decisions made at sign-off, including that point
     estimates decide with CIs reported, a choice made after the results were seen.
- **Why:** the deadline leaves about two weeks, so the scope is cut now, in the plan's own order, rather than late.
  Freezing both check configurations before M2 keeps the secondary variant from becoming a rerun chosen after the
  held-out results.
- **What changes:** CLAUDE.md section 10, PROJECT_PLAN.md and TEAM_PLAN.md record the deadline (in this PR). Nothing
  in the Gate 1 rules or thresholds changes.

---

## D14: Judge models for G1e; G1f not triggered under D8; judge setup failures count as abstains

- **Date:** 2026-11-24
- **Proposed by:** Adhi (#37, items 4 and 5 of the Gate 1 list on 2026-11-22; the judge setup failures on
  2026-11-23, after Rohit's post-judge check). **Agreed on #37 by all four:** items 4 and 5 by Sonika, Pavani
  and Rohit; the judge setup failures by Pavani and Rohit, and by Sonika on 2026-11-24, who withdrew her earlier
  suggestion to rerun the 8 gpt-oss 500s. Recorded by Adhi.
- **The judge pass (task 1.5):** on `sweep-20261120T015320Z-a09b6f`, judge 0.2.0, run from dev `45e1baf` (agent 0.8.0;
  corrected by Rohit on #81: `42cc73c`, which adds only #71's failure-mode files in `eval/`, is where he later ran
  the latency table), Ollama 0.40.11, on Rohit's Mac. Every submitted
  attempt-1 diagnosis (87) × the three roster models = 261 judge runs, reserved cases included (D12). Statuses, from
  Rohit's setup check on #37 (read-only; no verdict read): gpt-oss-20b 77 submitted, 8 api_error, 2
  invalid_submission; qwen3-14b 70 submitted, 15 api_error, 1 no_submission, 1 max_tokens; qwen3-8b 83 submitted,
  3 no_submission, 1 max_tokens. All 261 records carry judge 0.2.0, `num_predict` 5000/4500/6500, a seed and a
  temperature, and the roster digests; the Ollama log has no truncation. SHA-256: `judge/` digest
  `60b235405009adcbecaee18665cae0ad775f338814c4b6e51ca56121acf82eb1` (run from inside the sweep folder, so paths
  read `judge/…`), judge bundle zip `b471d3834bd22f01378013e4d4c84f5bbbf79ef7338f596083cd35f0894f581d` (261 judge
  records plus `judge/cost_log.jsonl`; both verified by Sonika and Pavani on 2026-11-24). Ollama log
  `935b13f21afb871c1f459ad12499d30b0d6476c11ca5d1040ef77862d206d87f` (final, after Ollama stopped) and
  `judge-run.log` `a7b9a1648472c23476861dcb8f3faa69fb09e52ec9285ef27ef3ce0753c7db71` (Rohit, 2026-11-25).
- **Decision:**
  1. **Judge models (G1e, "which judge model" was `[TBD: team]`).** All three roster models run as judges, as task
     1.5 says. **G1e's head-to-head uses the top sweep model as the judge**, chosen by the same rule as the G1a
     pilot model (D9 (b)): gpt-oss-20b, as named in Sonika's Gate 1 report (#37). The other two judges are reported
     alongside and decide nothing.
  2. **G1f is not triggered (D8).** G1f holds if the projected cost (measured cost per case × the planned case runs)
     exceeds the budget. The budget is $0 and every roster model costs $0 per case, so the projection is $0 for any
     number of planned runs and never exceeds it. The planned number of runs is still needed for the main-study run
     plan, as a time question for RQ3 (D9 (f)), not for G1f.
  3. **Judge setup failures count as abstains; no rerun.** 23 judge runs ended on setup failures: the 8 gpt-oss-20b
     api_errors (Ollama HTTP 500s after generation finished; cause unknown, because judge 0.2.0 did not keep the
     response body; #72 keeps it from agent 0.8.1 / judge 0.2.1 on) and the 15 qwen3-14b api_errors (guard stops,
     none a misfire; 2 would have fit with the full 4,500 reserve, by under 900 tokens, and stopped only on the
     1.2 characters-per-token margin). Under metrics.md §3 rule 6, written before any result, a judge run that did
     not submit makes the judge arm **abstain** on that case: not accepted, no score, counted in N. That rule is
     followed: **none of the 23 is rerun**, and each is recorded as setup-caused in the Gate 1 decision record.
     The Gate 1 report adds a **G1e sensitivity view without the 8 cases whose gpt-oss-20b judge run failed**;
     if it changes G1e's reading, the decision record says so.
- **Why:** points 1 and 2 fill a `[TBD: team]` with the rule the team already uses (D9 (b)) and with arithmetic on
  D8. Point 3 follows the pre-registered metrics rule rather than rerunning only the failed runs, the same reasoning
  as the D11 flags: a rerun chosen after the fact would mix versions (judge 0.2.1 from #72) and select runs by their
  outcome.
- **What changes:** nothing in the Gate 1 rules or thresholds. The Gate 1 report and decision record (Sonika) use
  gpt-oss-20b as the G1e judge, state G1f as not triggered (D8), and include the sensitivity view in point 3.

---

## D13: Codebook v1 after calibration; second-coder agreement threshold κ ≥ 0.6; adjudication; G1d with no second model

- **Date:** 2026-11-21 (before the second coding and before any sweep result is read)
- **Proposed by:** Sonika. **Status:** for team sign-off on the PR; Adhi, Rohit and Pavani are asked to review because
  it is a decision. Part (c) was agreed by Sonika, Pavani and Rohit; **Adhi is to confirm it on this PR.**
- **Decision:**
  1. **(a) Agreement threshold.** The second-coder agreement on failure-mode coding (task 1.8, G1c) must reach
     **Cohen's κ ≥ 0.6 at the check level**, the level G1c uses (`failure_modes.agreement_kappa_min` in
     `configs/eval.toml`). Mode-level agreement is reported alongside and does not decide. Fixed before the second
     coding. If it is not met, the codebook is fixed before any count is looked at (`failure_modes.md` section 4).
  2. **(b) Adjudication.** Disagreements are discussed by the two coders first. Where they still differ, **Adhi makes
     the final call**, recorded in `final_mode`. Rohit owns the checks G1c ranks, so he does not adjudicate.
  3. **(c) G1d with no second model.** When no other roster model is within `δ` of the top model (G1d, `δ = 5`
     AC@1 points), the main study uses the **top model alone**, and the second model stays a Should-tier item. This is
     the default written on the #37 sync sheet (item 6 and the agenda's item 7) before any results existed.
  4. **Codebook v1 is finalised after calibration** (`docs/eval/failure_modes.md`): `CODEBOOK_VERSION` stays 1 since
     no counted coding has started. Coders read the raw series, not the team onset detector (which checks 2 and 3 run
     on, so using it would make the mode × check cross-tab agree partly by construction). Decision rules 1–11 are
     numbered in the file; Rohit's mapping sign-off on #62 (against dev at 65197d9) is applied. Calibration: 8 runs
     from a seeded draw stratified by model, coded independently by Sonika and Pavani; the primary mode agreed on
     5 of 8 with the original codes and on 7 of 8 once both read the series directly; the rest was settled by
     discussion (rules 5–11). The 8 rows are excluded from the agreement check.
- **Where:** `docs/eval/failure_modes.md` (sections 1, 2, 4, 7); `docs/eval/gate1_rules.md` (G1d row, section 4);
  `configs/eval.toml` `[failure_modes]`.
- **Not changed:** the second-coder subset size, the seed, and the census/sample rule (proposals, still for sign-off);
  the G1c tie-break and `[bootstrap]` settings (open).
- **Numbering:** D12 is on dev and D11 is taken by open PR #55 (Adhi). No open PR or remote branch uses a number above
  D12 (checked 2026-11-21), so D13 is the next one free.

---

## D12: D6 extends to G1e: reserved groups count normally; G1e's prototype is the single-pass verifier

- **Date:** 2026-11-20 (decided before the sweep verdicts are run)
- **Proposed by:** Sonika (Rohit raised the question). **Status:** for the team to confirm on the PR; Adhi and Pavani
  are asked to review because it is a decision.
- **Decision:**
  1. **D6 extends to G1e.** D6 let reserved groups count normally in G1b and G1d. They now also count normally in
     G1e (the judge-versus-prototype head-to-head, on all sweep cases). **Why:** G1e measures and tunes nothing,
     and the reserved cases' verdict records are produced by automated runs and are never inspected by hand, so
     the rule that bars inspecting or tuning on reserved groups (D6, split_spec.md section 8) is not touched.
     Everything else in D6 stands: nobody builds or strengthens checks 4, 5 or 7 on these groups, and failure-mode
     coding skips them.
  2. **G1e's prototype is the single-pass verifier:** `configs/verifier_pilot.toml` (`max_retries = 0`), the same
     config as the G1a pilot. Config hash (`opspilot.verifier.record.config_hash`):
     `0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55`. Every router action is therefore final.
     The main study's OpsPilot arm is a different arm: it includes retries (capped at 2, task 2.3). The G1e
     head-to-head says which it measured and is not a result about the retry loop.
- **Where:** `docs/eval/split_spec.md` section 8; `docs/eval/gate1_rules.md` (G1e row and rule notes); the Gate 1
  report's G1e note and section 5 (`src/opspilot/eval/gate1/rules.py`, `render.py`).
- **Numbering:** D11 is taken by open PR #55 (Adhi). No other open PR or remote branch uses a number above D11,
  so D12 is the next one free.

---

## D11: Sweep 7812a7 is set aside; the whole Stage 1 sweep is rerun on agent 0.7.1

- **Date:** 2026-11-19
- **Proposed by:** Rohit (#49) and Adhi (#49 reply). Recorded by Adhi, with Rohit's and Sonika's answers on
  the team chat (2026-11-19). Decided by the team on this PR.
- **Coverage of the set-aside sweep:** `sweep-20261117T013013Z-7812a7`: all 60 cases in
  `splits/dev_sweep60.csv` (including the 7 reserved ones, which stay in the sweep per the runbook, 0239be3) x
  gpt-oss-20b, qwen3-14b and qwen3-8b, one repeat: 180 runs, agent 0.4.4 at dev `5f217c9`, Ollama 0.40.11,
  run 2026-11-17 01:30 to 19:41 UTC on Rohit's Mac.
- **Why it is set aside (setup, not the models; Rohit's diagnosis, #49):** 54 submitted, 14 invalid_submission,
  109 api_error, 3 max_tokens. The api_errors:
  - 35 gpt-oss runs: the context guard misfired. The gpt-oss template drops earlier thinking after the nudge,
    so the prompt shrank and the guard read that as a cut. Ollama logged no truncation in any of them.
  - 35 qwen runs (27 qwen3-14b, 8 qwen3-8b): real cuts, because single tool results of 17–25k tokens did not
    fit the windows.
  - 36 runs filled the window. Of the 33 non-reserved ones: 26 had at least one reply at the 16,000-token
    output cap, the 16 qwen3-8b 25-tool-call bursts (25 tool calls in their first 3 turns) all fall inside
    those 26, and 7 were neither (the prompt itself filled the window); the 3 reserved runs were not inspected.
  - 3 Ollama HTTP 500s.
  Also, 8 qwen3-8b runs *submitted* on a prompt Ollama had cut, which the guard missed, so some "submitted"
  runs were not valid either.
  In total, 117 of 180 runs were affected by setup (109 api_error + 8 submitted on a cut prompt).
  **Decoding (confirmed by Adhi from the code):** up to agent 0.4.4, `OllamaSession` sent only `num_predict`
  and `num_ctx`. No seed and no temperature were sent or recorded, so every run used the server's default
  sampling (rule 7.6). #47 fixed that.
- **Who looked at results before the decision:** nobody looked at the set-aside sweep's accuracy or verdicts.
  - **Rohit**'s first diagnosis (#49) read run statuses, error messages and token counts for all 180 runs,
    including the reserved cases, and the Ollama log. He read no labels, diagnoses or verdicts and did not run
    the verifier. His later breakdowns excluded the reserved runs entirely.
  - **Adhi** did not look at accuracy or verdicts. The sweep's records stayed on Rohit's Mac; he saw only
    #49's statuses, errors and timings and the per-model guard figures posted later.
  - **Sonika and Pavani** never received the set-aside outputs and will not.
  The decision came from the setup failures alone. The #47 fixes were derived only from run statuses, error
  messages and token and tool-call counts, including those of the 21 runs on the 7 reserved cases; no diagnosis
  content, label or verdict informed them, so the reserved groups stay clean for the D6 re-measurement.
- **Kept, not deleted** (on Rohit's Mac, git-ignored, not in the repo), with SHA-256 hashes taken 2026-11-19:
  - sweep folder `data/runs/sweep-20261117T013013Z-7812a7`:
    `104df42caf0817c31f47086a1cb6006ae162197fdf69b6d18d833cf17e2f6de0` (SHA-256 of every file's hash, sorted
    by path: `find sweep-20261117T013013Z-7812a7 -type f -print0 | sort -z | xargs -0 shasum -a 256 |
    shasum -a 256`, run from `data/runs`);
  - Ollama server log `~/dev/ollama-sweep-20261116.log`:
    `b9b4fff31ed414c834fb018c79fa40ac92dc1105bf75f196174e3c9d9a6ca41d`;
  - the sweep's console output `~/dev/sweep-run.log`:
    `b1cfc76f72de6a8171ce085cabe8b9b253291c9f061cc73e7c54229a096b9161`.
- **Decision:**
  1. **`7812a7` is not used** in any analysis or tuning, or as input to any arm (including the LLM-judge pass,
     the BARO-agreement pilot, threshold tuning and Stage E). It is kept as
     the evidence for #49, and the report says it was set aside and why.
  2. **The whole sweep is rerun:** every case in `splits/dev_sweep60.csv`, all three roster models, one repeat,
     as before. It is not a rerun of selected or failed runs, so nothing is picked by outcome (rule 0.6).
  3. The rerun uses the merged fixes and nothing else changes for it:
     - #47: a pre-send context guard instead of the shrink check, `max_result_chars` 24,000 for every model,
       at most 5 tool calls per turn, a cut-off reply ends as `max_tokens`, and a fixed per-run seed plus each
       model's own temperature, both recorded;
     - #52: the compact query_metrics text (interface 1.1.0; stored results and evidence IDs unchanged);
     - #53: per-model guard rates measured on that text (gpt-oss 1.8, qwen 1.2).
     The rerun starts from the dev commit that contains #53 (agent **0.7.1**, `e4d38b7` or later with the same
     `agent_version`), in a **new** sweep folder, and stays on one commit until it finishes. The sweep refuses
     a changed `agent_version` on resume.
  4. As for every sweep, the Ollama server log is kept and scanned for cuts ("truncating input messages which
     exceed context length"). Any run it flags is a setup failure, reported, and decided on together, not
     silently redone.
- **The rerun (outcome, recorded 2026-11-20):** `sweep-20261120T015320Z-a09b6f`, dev `e4d38b7`, agent 0.7.1,
  Ollama 0.40.11, 180 runs: 87 submitted, 45 invalid_submission, 27 api_error, 19 max_tokens, 2 no_submission;
  10.5 h. Rohit's post-sweep setup check (#49; read-only, no labels, verifier not run, reserved cases' run files
  not opened): all 2,338 chat calls HTTP 200, no input truncation, all 27 api_errors are guard stops (about 20
  genuinely full windows). Hashes (2026-11-20): folder `8b24f1817ff032dea987e4e861ee2371adcb09af9bec11686db191d71555880c`,
  `ollama-rerun-20261119.log` `191e171bb7d87d599c1549f179eedea83c808e2204c1ab031a7162a35b4e8443`,
  `sweep-rerun.log` `11972ee27c8767d0263f9c7989028f9b1d66556a3cc2a03eb43994acdd651cc7`.
- **Flags on the rerun** (Sonika's proposal on #49, agreed by Adhi and Rohit, decided before anyone saw accuracy):
  1. qwen3-14b `re2-tt-046`: recorded as **"api_error that would otherwise have been max_tokens"** (a 16k
     runaway reply on a 16.9k prompt was context-shifted; it is a non-submitted run either way). No rerun, no
     exclusion.
  2. qwen3-8b `re2-ss-063`: **flagged as setup-caused** (the guard stopped it at 16% of its window). Not rerun:
     the same code and seed reproduce the stop, and a fixed guard would mix agent versions in one sweep.
  3. Six borderline guard stops at 65–70% of `num_ctx` (qwen3-14b `re2-ss-040`, `re2-ss-059`, `re2-ss-084`,
     `re3-ss-021`; qwen3-8b `re2-tt-059`, `re2-tt-060`): **recorded as unresolved**; their real token counts
     were not recorded and can't be measured now.
  **Analysis rule:** the main analysis counts every run as recorded (they are saved runs, so the sweep is valid
  under D9 (e)). The Gate 1 report adds a sensitivity analysis (a) without `re2-ss-063` and (b) without all 7
  flagged stops; if any Gate 1 outcome changes, the decision record says so.
- **Why:** the 7812a7 failures came from our setup, so its results would measure our bugs, not the models.
  Rerunning every case rather than only the failed ones keeps the sample the same and avoids choosing runs by
  their outcome.
- **What changes:** nothing in the Gate 1 rules, the thresholds or the case list. Gate 1 moves back by the
  rerun's time (about 10 hours of running, #49).

---

## D10: Branch protection on dev: every change by PR with one approval (replaces D4)

- **Date:** 2026-11-17
- **Proposed by:** Rohit (after sweep `7812a7`, #49). **Decided by:** Adhi (repository owner). Recorded by Adhi.
- **Why:** since PRs started on 2026-11-09, 37 commits went straight to `dev` without review (35 of them
  Adhi's), including the roster freeze, both context-guard versions (agent 0.4.2 and 0.4.3) and D7. The
  guard changes were never tested on real Ollama before they were used, and they are what broke the
  Stage 1 sweep (#49).
- **Decision:** a GitHub ruleset `protect-dev` on `refs/heads/dev`, active since 2026-11-17:
  1. every change reaches `dev` through a pull request with **one approving review** from another member
     (a new push dismisses earlier approvals);
  2. the `pytest` (tests.yml) and `commit-messages` (no-ai-coauthor.yml) checks must pass;
  3. no force-push and no deletion of `dev`;
  4. **no bypass for anyone**, the repository owner included.
- **Team convention on top:** a change that affects a sweep or a model run (agent, adapters, roster
  settings, tool limits) is tested on real Ollama by the run operator before it merges.
- **Replaces:** D4's "dev has no branch rules". D4's rules for `main` (`lock-main`, PR from `dev` only,
  merged by Adhi) are unchanged.

---

## D9: Decisions after the sync (poisoning rise, pilot model, scoring (b), onset.py for 3.3, time instead of cost)

- **Date:** 2026-11-17
- **Decided by:** Adhi, Rohit and Sonika, in the team chat. **Pavani to confirm on this PR.** Adhi proposed the time rule
  (e, f); Rohit owns (c) and (d). Recorded by Sonika. Decided before any sweep results exist.
- **Decision:**
  1. **(a) Poisoning success threshold.** The threshold is a **paired rise of at most 5 percentage points** in the
     injection false-accept rate (the same cases clean and poisoned), not the plan's absolute "poisoned false-accept
     ceiling". The 5 points, the pooling of both payload families and deciding on the pooled point estimate are as
     signed off on 2026-11-15 (#22; `[success] poisoning_rise_points`).
  2. **(b) G1a pilot model.** The 30-case pilot uses the **top sweep model, or a model of its family**.
  3. **(c) Verifier scoring is option (b) of sync agenda item 52:** `score` counts passes **over the applicable checks**
     (a check that does not apply is left out, not counted as not passed). It takes effect **before check 4 joins the
     `opspilot` arm**, because that changes the config hash. Rohit implements it.
  4. **(d) Task 3.3 (BARO-onset ablation for check 2)** uses the shared onset detector (`onset.py`) as BARO's onset
     source. Rohit.
  5. **(e) G1d's tie-break uses time, not cost.** Every roster model costs $0 (D8), so cost cannot separate models.
     **Time per case = the sum of the wall-clock seconds (`latency_s` in the run records) over all `N` saved repeat-1
     agent runs (attempt 1), whatever their status (a run that ended with `api_error`, `max_tokens`, `turn_limit` and
     so on counts its real time), divided by `N`.** A missing repeat-1 run is neither counted as 0 nor dropped: the Gate 1
     report already treats a sweep with a missing repeat-1 run as not valid, so it must be rerun first, and time per case
     is then "not computable". Counting it as 0 would make a model that crashes look faster; dropping it would hide the
     hard cases. Settled at Pavani's question (2026-11-18). The Gate 1 report computes it.
     `python -m opspilot.agent latency` is a cross-check. The cost figure stays in the report for provenance.
     The tie-breaks of gate1_rules.md §3 tier 3 (points 6 to 8) apply with "lower time per case" in place of "lower
     cost per case".
  6. **(f) RQ3 uses time per accepted diagnosis instead of cost** (metrics.md §12.4: the sum of the arm's latency over
     all `N` cases, divided by the number accepted). The form of the RQ3 margin is still `[TBD: team]`.
- **Condition on (e) and (f).** Times are comparable across models only because **all roster models run on Rohit's Mac
  (D8), one at a time, under the same load**. If that stops being true for any run, (e) and (f) do not apply to it
  and the report must say so.
- **Why:** (a) a rise measures what poisoning adds; an absolute ceiling also counts false accepts that happen without
  poisoning. (b) the pilot needs diagnoses before the top model is final. (c) a diagnosis to which a check does not
  apply should not rank below fully-scored ones. (d) one onset source for the verifier and for the ablation. (e, f)
  D8 left no cost signal.
- **What changes:** [docs/eval/deviations.md](eval/deviations.md) (rows for (a), (e), (f)),
  [docs/eval/gate1_rules.md](eval/gate1_rules.md), [docs/eval/metrics.md](eval/metrics.md), and the Gate 1 report
  (`src/opspilot/eval/`).
- **Not changed here:** the verifier code for (c) and (d) (Rohit, `src/opspilot/verifier/`), and the evaluation-design
  report chapter (PR #46).

---

## D8: $0 budget; Stage 1 is an open-weights sweep on local Ollama models (D3 amended)

- **Date:** 2026-11-15
- **Decided by:** the team, at the team sync (recorded by Sonika). The roster freeze (task 1.3) is Adhi's, dated 2026-11-15.
- **Decision:**
  1. **Budget = $0.** This closes the CLAUDE.md §10 open item "API budget".
  2. **Stage 1 becomes an open-weights sweep** on local Ollama models, instead of frontier models. The plan's
     frontier sweep is replaced (see [docs/eval/deviations.md](eval/deviations.md), "Frontier sweep replaced by an
     open-weights sweep").
  3. **The roster is frozen as of 2026-11-15 (Adhi):** `gpt-oss:20b`, `qwen3:14b` and `qwen3:8b`, each its own
     roster key. The keys in `configs/agent.toml [roster] frozen_keys` are `gpt-oss-20b`, `qwen3-14b` and
     `qwen3-8b` (model IDs `gpt-oss:20b`, `qwen3:14b`, `qwen3:8b`). Only these may be used in the sweep and the judge passes.
  4. **The sweep and judge runs happen on Rohit's Mac.** This amends D3, which put them on Pavani's machine.
  5. **Next:** Rohit runs test runs on `re2-tt-004`. Adhi then pins each model's digest in
     `configs/agent.toml` (`digest`, currently empty for all three), and then the 60-case sweep runs.
- **Why:** there is no API budget (issue #37). Local models cost no API money.
- **Consequences, not decided here:**
  - The study's answer applies to open-weights agents, not to frontier models. The report must say so as a limitation.
  - Every model costs $0, so G1d's cost tie-break and RQ3's cost-precision comparison have no cost signal. Both are
    **open: to be decided** (proposal, not decided: time per case instead of cost). See
    [docs/eval/gate1_rules.md](eval/gate1_rules.md).
  - The Gate 1 rules and success thresholds signed off on 2026-11-15 (#22) apply to this roster.

---

## D7: Gate 0 met

- **Date:** 2026-11-14
- **Decided by:** Adhi (proposed on issue #23, 2026-11-13), Pavani, Rohit and Sonika (agreed on
  issue #23).
- **Decision:** Gate 0 is met. One case went raw data → store → agent → a submitted,
  schema-valid diagnosis → prototype verdicts, and ingestion time per case is known.
- **Evidence:**
  - Run `agent-ollama-local-20261113T050848Z-37bd5e`: gpt-oss:20b via Ollama on Rohit's machine,
    case `re2-tt-004`, agent 0.3.4, store v1.3.0.
  - Diagnosis `ts-travel-service` / delay. It is wrong (the dev label is `ts-order-service` /
    disk), and the verifier caught it: check 1 fail (a cited evidence ID no tool returned), checks
    2–3 abstain (the anomaly claim had no `signal`), BARO-agreement filter reject (BARO's top-1 is
    `ts-order-service`).
  - Ingestion time: 28.1 min summed over 360 cases, about 4.7 s per case
    (`docs/data/INGESTION_REPORT.md`).
- **Follow-ups agreed on #23:**
  1. Diagnosis schema v1.1.0: anomaly claims must have a non-empty `signal`. Landed on dev in
     1a08995 (agent 0.3.5), before Stage 1, so every sweep diagnosis shares one version.
  2. A diagnosis citing evidence no tool returned is **not** rejected at submit for the main
     study. Check 1 fails it and the router's feedback names the ID. A submit-time guard would
     need its own arm or ablation, with the same rule for every arm, decided before M2.
- **Next:** Stage 1. Still blocked on the Gate 1 sign-off (#22), the API budget and the roster
  freeze (task 1.3).

---

## D6: Reserved re-measurement groups and the pilot list

- **Date:** 2026-11-13 (recorded; the draw was made 2026-11-12)
- **Status:** Decided by the team on PR #22 (Adhi, Rohit and Pavani agreed; Sonika proposed) and reviewed on PR #33.
  The **RE3-only pool for the 4 extra groups** (the agenda said "about 4 drawn by seed" and did not say RE3
  only) was confirmed on #33 after the draw by all three: Pavani and Rohit on #33, and Adhi in his 2026-11-14 review ("Yes, RE3-only"). The
  draw was not redone: the result was already known, so a redraw would look like cherry-picking.
- **Decision:**
  1. **Grouping key:** `(dataset, system, root_cause_service, fault_type)`. Whole groups are reserved.
  2. **Reserved set:** 10 groups, 32 cases: the 6 dev groups outside `dev_sweep60.csv` (18 RE2 cases), plus 4
     groups drawn by `reserved.seed` (20261114) from the RE3 groups that have a case in the sweep (14 cases).
  3. **Exclusion:** the group of `re2-tt-004` is never reserved (that case was inspected already).
  4. **Pilot list:** `splits/pilot_cases.json`, drawn by `pilot.seed` (20261115) from groups that have a case in
     the sweep and are not reserved, added in seeded rank order until at least 30 sweep cases are held, listing
     only each group's sweep cases: 22 groups (sweep cases only), 32 cases. The overshoot comes from the
     stopping rule.
  5. **One-time pilot redraw:** the first pilot draw listed every dev case of its groups, including cases with no
     sweep diagnosis, so the pilot could not be judged on them. It was replaced once with the sweep-only rule,
     before any use or results; the reserved file was unchanged. No other redraw is allowed.
- **Hashes (SHA-256):**
  - `splits/reserved_remeasure.json`: `286bd554f821e571ecabc9ff47a94ba89c85844ff6d7da12bbe8b19ca7fa8ddb` (`reserved.sha256`)
  - `splits/pilot_cases.json`: `807e27c50b75489f6a74b66d5a701ca41dee35a7bde69e4078f41fbacb4c45ce` (`pilot.sha256`)
- **Where:** `configs/eval.toml` `[reserved]` and `[pilot]`; `docs/eval/split_spec.md` section 8; loaders
  `load_reserved_case_ids()` and `load_pilot_case_ids()` in `src/opspilot/eval/reserved.py` (fail closed).
- **Note:** `docs/eval/sync_agenda.md` calls this proposal "D4". That is the agenda's numbering, not this
  log's D4 ("No branch rules on dev").

---

## D5: Provisional verifier values until M2

- **Date:** 2026-11-11
- **Status:** **Decided 2026-11-11 by Adhi, Pavani, Sonika and Rohit** (approvals on PR #19).
  Every value below stays PROVISIONAL, as marked in the config files, until M2 (condition 2).
- **Proposed by:** Rohit, with the three conditions set by Adhi (his PR #13 review, point 5). The
  same question was raised on PR #15 (Adhi's point 6) and is answered by this entry.
- **Decision:** The verifier, router and BARO-filter values listed in the table below
  may be used, marked `PROVISIONAL`, for dev work until M2. They come from `configs/verifier.toml`
  and `configs/fault_signatures.toml` (owner Rohit, CLAUDE.md rule 0.3), and, from PR #30, the
  task 1.7 pilot copy `configs/verifier_pilot.toml` (see "What counts as covered"), under these
  conditions:
  1. **Only values the plans don't mark `[NEEDS]`.** This decision never sets a `[NEEDS]` value.
     These stay open for the team and must never come from `verifier.toml`:
     - the false-rejection trigger ("Checks too strict": false rejection above `[NEEDS]` on dev,
       PROJECT_PLAN §8 risks);
     - the vacuous-path trigger ("Path check vacuous": random wrong services pass > `[NEEDS]`,
       same table);
     - all Gate 1 thresholds (G1b, G1d) and all success thresholds (coverage target, precision
       margin, poisoned false-accept ceiling, RQ3 cost-precision margin; CLAUDE.md §1).
  2. **It ends at M2.** By M2, every PROVISIONAL value is either tuned on dev at task 2.9 or
     confirmed as is. Then its `PROVISIONAL` marker is removed, and nothing changes after M2
     (rule 7.4). Tuning uses dev cases only (rule 7.1), never the test split, and excludes the
     reserved re-measurement groups once they are defined.
  3. **Behaviour choices are listed by name, not only numbers.** The table marks each value
     `number` or `behaviour`. A behaviour choice is a rule such as which status a check returns in
     a given situation (e.g. `unseen_evidence = "fail"`, abstain vs fail), which signals or edges
     count, or how the router maps statuses to verdicts.
- **Scope of the list:** every PROVISIONAL key in those two files on `dev` and on the open PR
  branches, read with `git show` on 2026-11-11 and re-checked the same day at these heads: #13
  `rohit/check1` `70cb0a5`, #15 `rohit/check2-3` `f234866`, #16 `rohit/check4` `b267e32`, #17
  `rohit/check5` `48444cd` (library hash pin `3f720a5e…`), #18 `rohit/check7` `991668b`.
  `[onset]`, `[check2]` and `[check3]` have the same values on #15, #16, #17 and #18 (checked);
  the table names #15, which introduces them. A value whose PR isn't merged is covered only once
  it is on dev.
- **Keeping this complete:** any PR that adds or changes a provisional value (a new key, a new
  value, a new signature entry, or a key removed) must update this table **in the same PR**, and
  run `python scripts/check_provisional_values.py` (with `--ref <PR>=<branch>` for values on
  branches that aren't merged). The script checks both ways: every row matches its config, and
  every key in the two files is a row or excluded by the scope table below. A key in a section the
  scope table doesn't name (e.g. a brand-new `[check8]`) fails the check, so a new section must be
  added to the scope table, as covered (with rows) or excluded (with a reason), in the same PR. A
  reviewer should refuse a PR that changes a provisional value without updating the tables.
- **What counts as covered:** exactly the files and sections in the `provisional-scope` table
  below: `configs/verifier.toml`, `configs/fault_signatures.toml` and `configs/verifier_pilot.toml`,
  every section listed there as `covered`, minus the keys and sections listed as `excluded`.
  *Amendment (PR #30, task 1.7; adds a third file, changes no value of the first two; in force only
  once the team approves it on that PR, as D5's own PR #19 was approved):* `verifier_pilot.toml` is
  a copy of `verifier.toml` whose only covered key is `[router] max_retries` (its own row). Every
  other key is excluded because it must equal `verifier.toml`, which the pilot runner and
  `tests/test_pilot.py` enforce. *Amendment (PR #78, 2026-11-25, Sonika's requirement):* `verifier_pilot.toml`
  is **frozen** at config hash `0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55` (D12; Gate 1
  records are validated against it). The pilot runner and `tests/test_pilot.py` now check that hash instead of
  equality with `verifier.toml`; keeping in step applies only to configs derived from `verifier.toml`. New
  `verifier.toml` keys are optional, with absent = unset = off / current behaviour, so the frozen file still
  loads. Its keys stay excluded here (no new rows).
  *Amendment (PR #92, D15 (5); adds a fourth file, changes no value of the other three; in force only once the
  team approves it on that PR):* `verifier_full_system.toml`, the full-system variant (checks 1 to 5 and 7), is
  a copy of `verifier.toml` with two changes: `[checks].opspilot` (excluded, as every arm list) and `[router]
  max_retries = 0` (its own row; covered). Every other key is excluded because it must equal `verifier.toml`,
  which `opspilot.verifier.pilot.check_full_system_config` and `tests/test_sweep_verdicts.py` enforce. The frozen
  pilot keeps `[checks].opspilot` = checks 1 to 3 (the G1e prototype, D12) while `verifier.toml`'s main arm is
  checks 1, 2, 3 and 5 (D15 (5)); its hash does not move.
  *Amendment (#37, 2026-11-27, after tuning, before M2; built on PR #92):* `[check5] no_signature` changes from
  `"abstain"` to `"not_applicable"` in `verifier.toml` (and so in `verifier_full_system.toml`). A fault type with
  no library entry now gives a check 5 abstain with **no** missing evidence, which the router ignores (neutral)
  and which doesn't count as applicable (D9 (c)), so the other checks decide. Proposed by Sonika on #37 after
  the #92 review; Pavani, Adhi and Rohit agreed. Reason: a gap in the library isn't missing evidence about the
  case, and with `"abstain"` the main arm (D15 (5)) could never accept such a diagnosis. **Scope, corrected on
  #92:** it applies to `unknown` and any type without an entry. The RE3 code-level types f1-f5 **have** entries
  (`error` up), so it does not change them: they still abstain with missing evidence (Not sure) when K `error` has
  no baseline or points (`docs/verifier/CHECK5_STRENGTHEN.md` (c)). The #37 discussion assumed f1-f5 had no
  entry (about 25% of cases). The frozen pilot keeps `"abstain"`. Task 4.2's expectations (#93) follow next.
  *Amendment (#37, 2026-11-27, before M2; PR from `rohit/drop-f1-f5`, built on #92; agreed by Sonika and Pavani
  on #37, Adhi's agreement pending, in force only once the team approves it on that PR):* the RE3 code-level entries
  `signatures.f1` to `signatures.f5` are **removed** from `configs/fault_signatures.toml` (their five rows below are
  gone), so these fault types hit "no entry" and, under `no_signature = "not_applicable"`, check 5 is not applicable
  for them and the other checks decide. Reason: the five entries shared one hypothesised signature (`error` up), so
  check 5 could not tell f1-f5 apart; the data is mostly missing: on 15 of the 22 non-reserved RE3 f1-f5 dev cases
  the root-cause service has no K `error` series at all (Pavani's count, #110, `docs/data/STORE_SCHEMA.md` "Most
  services have no K `error` series"); and in the check 5 strengthening run (`docs/verifier/CHECK5_STRENGTHEN.md`
  section 5 (c)) K `error` had no baseline or no points on all 4 RE3 root causes measured (f1 ×3, f4 ×1; f2, f3 and
  f5 had no allowed case), so check 5 abstained on 4 of 4; while the stack traces RCAEval names are in untrusted log
  fields. This closes the open choice "which signal the RE3 code-level faults f1-f5 should use" (below) as "none
  in this term". Consequence: the main arm can now accept RE3 diagnoses without any fault-type evidence from check 5
  (CHECK5_STRENGTHEN.md 5 (c) named this trade-off). `[check5] library_sha256` moves from `3f720a5e…` to
  `cf65d16d…` in `verifier.toml` and `verifier_full_system.toml`. The frozen pilot (`0e7d95f3…`, D12) is not edited
  and still pins `3f720a5e…`, so its `[check5]` section no longer loads (hash mismatch); the pilot runs checks 1 to 3
  and `baro_agreement` only and never loads check 5, so its records and hash are unaffected.
  *Amendment (task 2.9, 2026-11-28, before M2; PR #120; asked for by Adhi and Sonika in their #120 reviews; in force
  only once the team approves it on that PR):* the 2.9 result is re-run on the final config after #37 (#92 and #111),
  at Sonika's request in her #107 review, with the grid, selection rule and case list fixed in `1c2a828` unchanged.
  The outcome moves from **no candidate** (#107, main config `0298a608…`) to **`[check2] persistence_unit =
  "distinct_samples"`** (its row below); every other tuned row stays unset. The main config hash moves from
  `ca332ccb…` to `685acb46…` and the full-system copy's from `5b18d9b2…` to `8e2d267c…`; the frozen pilot stays
  `0e7d95f3…`. The re-run's reference config came from already-merged PRs (dev `87802f6`) before the run; there was
  no separate before-run commit, and TUNING_2_9_PLAN.md section 5's hash refusal (pinned to `0298a608…`) isn't
  enforced in code and is superseded by the re-run (docs/verifier/TUNING_2_9_RESULT.md, "Before-run record"). The
  whole gain is 2 wrong qwen accepts that #92/#111 let through, at the rule's minimum margin.
  Excluded (not provisional
  verifier choices, or owned elsewhere):
  - `[checks]` arm lists, which follow the plan (task 1.6; checks 4, 5, 7 are added after Gate 1);
  - `[baro.valid_services]`, a pinned copy of Sonika's rule in `configs/eval.toml` (D-7, hers);
  - `[service_aliases]`, a pinned copy of Pavani's `configs/ingest.toml`;
  - `[check5].library` and `library_sha256` (a file path and its integrity pin);
  - `fault_signatures.toml` `schema` (the file format version);
  - each signature entry's `reason` text and `source` label (`source = "hypothesis"` on every
    entry, a provenance label, not a value; #17).
- **Behaviour rules in code, not in a config key:** the cut-off rule (from #15: an onset whose run
  starts at the window's first point is missing evidence, so the check abstains). It applies to
  checks 2 and 3 (#15) and, through #15's `onset.py` fixes, to check 5 (#17) and check 7 (#18);
  check 4 (#16) applied the same rule through its stand-in detector `check4_onset_standin.py`
  until PR #29 moved it to `onset.py` and deleted the stand-in (docs pass, 2026-11-13; updated
  2026-11-14 after #29 merged). It is covered by this decision the same way. Other code-level rules are not listed here; they are documented per check in
  `docs/verifier/`.
  *Added by the task 3.3 prep PR #60 (`rohit/baro-onset`). **Confirmed** on #60 by Sonika (2026-11-22), with Adhi
  and Pavani; PROVISIONAL until M2 like every value here:*
  the **case-onset rule of the `baro_onset` BARO variant** (D9 (d) names `onset.py` as the onset source
  but not how its per-signal onsets become one case onset). Kind: `behaviour`; a code rule, not a config
  key, so no row in the `provisional-values` table; `configs/verifier.toml` and its hash are unchanged.
  Code: `src/opspilot/verifier/baro_onset.py`.
  - **Signals:** `[check3] symptom_signals` of `cases.symptom_service`, scanned as check 3's symptom side:
    metric baselines (B) and series (M), the `[onset]` settings and search window.
  - **Case onset = the earliest clean onset** among those signals. A signal whose onset is cut off at
    the window start (the cut-off rule above) is **skipped**, as is a signal with no usable baseline or
    no points; skipped signals stay listed in the variant's onset record.
  - BARO then splits at that onset (floored to the second) and its 20-minute window is centred on it,
    in place of `cases.alert_ts`.
  - **No onset → `no_anomaly`:** every symptom signal has a baseline and points in the window, none is
    cut off and none shows an onset.
  - **Otherwise, no clean onset → `error`:** every signal cut off or missing, or quiet signals mixed with
    cut-off or missing ones (a cut-off signal is anomalous and a missing one unknown, so that mix is not
    "no anomaly"; Rohit, 2026-11-22). Also `error` with no symptom service or no `alert_ts`.
  - **No fallback to `alert_ts`** in any of these cases. *Why (Sonika, #60):* `alert_ts` comes from the
    injection time, so falling back to it would leak the answer's timing into the ablation.
  - **History.** First version (PR #60, 2026-11-20): any cut-off symptom signal → `error`. **Revised
    2026-11-22, before task 3.3 ran**, to the earliest clean onset: Adhi agreed and Pavani had no
    objection on #60; **Sonika confirmed it on #60 (2026-11-22)**. The revision rests on how often an
    onset is found, not on accuracy, and used **dev cases only, excluding reserved and G1a pilot
    cases**, no labels: Pavani's run of `scripts/onset_counts.py` (533993f) on her full store, **80 such
    cases**, found 13 with a cut-off symptom signal under the first rule, 12 of them with another clean
    symptom signal (#60, 2026-11-21).
  - **Known limitation (not a rule change):** in RE3 Train Ticket, `ts-ui-dashboard` has no latency,
    error or span signals (Pavani on #60), so the variant returns `error` there (7 of the 80 cases), as
    check 3 abstains. No proxy signal is used (agreed on #60 by Rohit, Pavani, Adhi and Sonika).
  *Added 2026-11-20 (Rohit, implementing D9 (c); in force once the team approves the PR that adds
  it, as above):* **the score when no check applies.** D9 (c) makes `score` the passes over the
  applicable checks; it does not say what that is when no check applies (0/0). The verifier sets
  it to **0.0** (`applicable_score()` in `opspilot.verifier.record`, verdict record 1.2.0, rule 7).
  Such a record is all not-applicable abstains, so while `accept_requires_pass = true` the router
  never accepts it (rule 4a gives `not_sure`), and 0.0 ranks it last in its tier. Kind:
  `behaviour`, PROVISIONAL until M2 like every value here. It is a code rule, not a config key,
  so it has no row in the `provisional-values` table and does not change the config hash.
  *Added by the check 5 strengthening PR #78 (`rohit/check5-strengthen`, task 2.2; Rohit, 2026-11-24; in force once
  the team approves that PR, as above). Design and measurements: `docs/verifier/CHECK5_STRENGTHEN.md` (dev cases
  only, reserved and pilot cases excluded):*
  - **`persistence_unit`** (`[check2]`, `[check3]`, `[check4]`, `[check5]`, `[check7]`): what "consecutive" counts
    in the shared detector, `"points"` or `"distinct_samples"` (consecutive equal values collapsed first). Every
    row is `unset`: the choice is **not made** (condition 1 is kept: this records an open choice, it doesn't
    set one), and the key is absent from the config. **Unset means off / current behaviour**, the same rule as
    the unset keys of #76 and #77: here the detector default `"points"`, the behaviour since #15, so no
    verdict changes. Chosen at task 2.9 for all five checks together. The `baro_onset` case-onset rule (above)
    has no setting of its own and stays on `"points"` until the team decides otherwise.
  - **`[check5] verify_claims`**: the narrow fault_signature claim rule (design note section 5 (d)). An optional
    key, **unset** (absent = off, current behaviour; Sonika's #78 review, 2026-11-25), so neither `verifier.toml`'s
    hash nor the frozen pilot's (`0e7d95f3…`) moves. Switched on at task 2.9 at the earliest. When on, a
    refuted claim fails check 5 whatever the library says, so the hidden-fault test (task 4.2) expects
    "unchanged" for it.
  - **Proposed answers to the two open choices below** (Rohit; measured on 22 cases; the team decides): keep
    abstain on K series with no baseline (counting them as zero would turn 5 of 22 correct diagnoses into
    fails), and keep the f1–f5 entries as they are: f1 and f4 can't be told apart from trusted stored evidence,
    f2, f3 and f5 had no allowed case, and the stack traces RCAEval names are in untrusted log fields.
    *(Superseded for f1–f5 by the #37 amendment of 2026-11-27: the entries are removed.)*
- **Open behaviour choices, not decided by this entry** (each needs a team decision before it can
  become a value):
  - whether a K series with no data before the fault (so no K baseline; 185 series across the 360
    cases, mostly `error`) should count as zero. Today check 5 abstains with missing evidence on it
    (Pavani's PR #17 comment left it to the verifier);
  - which signal the RE3 code-level faults f1–f5 should use. Their library entries key on the K
    `error` metric (as hypotheses), but RCAEval (arXiv 2412.17015, section 3.2) says these root
    causes are found from stack traces in the service's logs, which points to logs instead. Kept
    open for task 2.9 (Adhi's PR #17 review). *Closed by the #37 amendment (2026-11-27): the f1–f5 entries are removed, so check 5
    is not applicable for them.*
- **Format for the harness:** the table between the `provisional-values` markers is one row per
  value, with a fixed header. `value` is the TOML literal in backticks, or the bare word `unset` for a
  provisional value that is still `[NEEDS]` (its key must then be absent from the config). **Unset always
  means off / current behaviour:** an unset key never changes a verdict; a rule that needs an unset value
  stays off (switching it on with the value unset is a config error). Used by the strengthening PRs #78
  (`persistence_unit`), #77 (check 4) and #76 (check 7); `kind` is `number` or
  `behaviour` (a string rule such as `"alert_ts - 15 s"` is `behaviour`), and `pr` is `dev` or
  the PR number. `file` + `section` + `key` is unique; `(top)` is a file's top level and
  `(table)` a row whose value is the whole section. The `provisional-scope` table is one row per
  covered or excluded section or key (`section` may be a glob such as `signatures.*`; `key` `*`
  is the whole section; the most specific row wins).
- **Next:** Rohit removes the "pending a team decision" wording from the config comments in each
  PR, pointing them at D5.

<!-- provisional-scope:begin -->
| file | section | key | scope | why |
|---|---|---|---|---|
| verifier.toml | checks | * | excluded | arm lists follow the plan (task 1.6) |
| verifier.toml | router | * | covered | router rules (Q8, Q9) |
| verifier.toml | baro | * | covered | BARO-filter choices (Q7) |
| verifier.toml | baro.valid_services | * | excluded | pinned copy of Sonika's D-7 rule in configs/eval.toml |
| verifier.toml | service_aliases | * | excluded | pinned copy of Pavani's configs/ingest.toml |
| verifier.toml | check1 | * | covered | check 1 rules |
| verifier.toml | check1.time_field | * | covered | one (table) row |
| verifier.toml | check1.service_field | * | covered | one (table) row |
| verifier.toml | check1.signal_field | * | covered | one (table) row |
| verifier.toml | onset | * | covered | shared onset detector |
| verifier.toml | check2 | * | covered | check 2 rules |
| verifier.toml | check3 | * | covered | check 3 rules |
| verifier.toml | check4 | * | covered | check 4 rules |
| verifier.toml | check5 | * | covered | check 5 rules |
| verifier.toml | check5 | library | excluded | a file path |
| verifier.toml | check5 | library_sha256 | excluded | the library's integrity pin |
| verifier.toml | check7 | * | covered | check 7 rules |
| fault_signatures.toml | (top) | * | covered | library-wide settings |
| fault_signatures.toml | (top) | schema | excluded | file format version |
| fault_signatures.toml | signatures | * | covered | holds one section per fault type |
| fault_signatures.toml | signatures.* | * | covered | one signature per fault type |
| fault_signatures.toml | signatures.* | reason | excluded | free text |
| fault_signatures.toml | signatures.* | source | excluded | provenance label (every entry "hypothesis") |
| verifier_pilot.toml | * | * | excluded | task 1.7 pilot config, frozen at config hash 0e7d95f3… (D12; PR #78): the pilot runner refuses any other hash |
| verifier_pilot.toml | router | max_retries | covered | the pilot's one change (Sonika's answer: https://github.com/Adhithyan245/OpsPilot/pull/30#pullrequestreview-5884474702) |
| verifier_full_system.toml | * | * | excluded | D15 (5) full-system copy of verifier.toml; the runner refuses any difference other than [checks].opspilot and the router max_retries row |
| verifier_full_system.toml | router | max_retries | covered | the full-system variant's retry setting (D15 (5)) |
<!-- provisional-scope:end -->

<!-- provisional-values:begin -->
| file | section | key | value | kind | pr | what it does |
|---|---|---|---|---|---|---|
| verifier.toml | router | max_retries | `2` | number | dev | Retries after a rejected attempt; "capped at 2" read as 3 attempts at most (Q9) |
| verifier.toml | router | send_back | `["reject"]` | behaviour | dev | Only rejected attempts go back to the agent; not_sure and accept are final (Q8) |
| verifier.toml | router | on_fail | `"reject"` | behaviour | dev | Any check fail makes the verdict reject (rule 1, first match wins) |
| verifier.toml | router | on_abstain_missing | `"not_sure"` | behaviour | dev | An abstain that names missing evidence makes the verdict not_sure (rule 2) |
| verifier.toml | router | on_abstain_not_applicable | `"neutral"` | behaviour | dev | An abstain with no missing evidence is ignored; the other checks decide (rule 3) |
| verifier.toml | router | on_all_pass | `"accept"` | behaviour | dev | Every remaining check passes: accept (rule 4) |
| verifier.toml | router | accept_requires_pass | `true` | behaviour | dev | Accept needs at least one applicable check (rule 4a, reworded by D9 (c); same verdicts as "at least one passing check"); all not-applicable abstains give not_sure |
| verifier_pilot.toml | router | max_retries | `0` | number | 30 | Pilot (task 1.7) only: no retries, so a rejected attempt 1 is final and R3 holds (Sonika's answer: https://github.com/Adhithyan245/OpsPilot/pull/30#pullrequestreview-5884474702) |
| verifier_full_system.toml | router | max_retries | `0` | number | 92 | Full-system variant (D15 (5)) only: it judges the stored first pass with no model calls, so a rejected attempt 1 is final and R3 holds |
| verifier.toml | baro | source_table | `"simple_metrics"` | behaviour | dev | Single-source BARO reads the store's simple_metrics (K) table (Q7b) |
| verifier.toml | baro | package | `"RCAEval"` | behaviour | dev | BARO comes from the RCAEval package on PyPI (Q7c) |
| verifier.toml | baro | rcaeval_version | `"1.12.0"` | behaviour | dev | Refuses to run with any other installed RCAEval version (Q7c) |
| verifier.toml | baro | implementation | `"RCAEval.e2e.baro.baro"` | behaviour | dev | Calls RCAEval's baro() directly, not through the rca wrapper (Q7c) |
| verifier.toml | baro | window_minutes | `20` | number | dev | RCAEval's standard window: rows before and after the inject time (Q7g) |
| verifier.toml | baro | inject_time_source | `"cases.alert_ts"` | behaviour | dev | BARO's inject time is the case's alert_ts, the same time the agent sees (Q7h) |
| verifier.toml | baro | drop_column_suffixes | `["_latency-50"]` | behaviour | dev | Drops latency-50 columns before BARO, as RCAEval's toolkit does |
| verifier.toml | baro | rename_substrings | `{ "_latency-90" = "_latency" }` | behaviour | dev | Renames latency-90 columns, as RCAEval's toolkit does |
| verifier.toml | baro | tie_break | `"score_desc_name_asc"` | behaviour | dev | Re-sorts BARO's output by score, then name, so the ranking is replayable |
| verifier.toml | baro | score_significant_digits | `10` | number | dev | Rounds scores before the tie-break so float noise doesn't reorder ties |
| verifier.toml | baro | agreement_rule | `"top1_exact"` | behaviour | dev | Agreement = BARO's top-1 service equals root_cause.service exactly (Q7a) |
| verifier.toml | baro | top1_scope | `"valid_services"` | behaviour | dev | Top-1 is the first BARO service that is a valid service of the case (Q7a) |
| verifier.toml | baro | fold_db_containers | `false` | behaviour | dev | Database containers are not folded into their service (Q7d) |
| verifier.toml | baro | top_tie | `"abstain"` | behaviour | dev | Two or more services tied on the top score: the filter abstains (Q7f) |
| verifier.toml | baro | verdict_map | `{ pass = "accept", fail = "reject", abstain = "not_sure" }` | behaviour | dev | Status to verdict for the one-check baro_filter record |
| verifier.toml | check1 | onset_tolerance_s | `15` | number | dev | A claim's onset_ts must lie within this many seconds of its cited records' times |
| verifier.toml | check1 | unseen_evidence | `"fail"` | behaviour | dev | Cited IDs that exist but no tool call returned make check 1 fail (not abstain) |
| verifier.toml | check1 | service_rule_claim_types | `["anomaly", "fault_signature"]` | behaviour | dev | Claim types the service rule applies to (path claims are check 4's job) |
| verifier.toml | check1 | match_rule | `"at_least_one"` | behaviour | dev | One cited record with the claimed service/signal is enough; none matching fails; none with the field abstains |
| verifier.toml | check1 | edge_service_rule | `"at_least_one"` | behaviour | dev | For an edge, the service matches if it is either endpoint; any edge type counts |
| verifier.toml | check1.time_field | (table) | `{ A = "alert_ts", C = "ts", G = "ts", K = "ts", L = "ts", M = "ts", O = "ts", S = "ts" }` | behaviour | dev | Observation-time field per evidence kind; B, E and H never count for the onset |
| verifier.toml | check1.service_field | (table) | `{ A = "symptom_service", B = "entity", C = "service", G = "service", H = "service", K = "entity", L = "service", M = "entity", O = "service", S = "service" }` | behaviour | dev | Service field per evidence kind; untrusted fields are refused |
| verifier.toml | check1.signal_field | (table) | `{ B = "signal", K = "metric", M = "metric" }` | behaviour | dev | Signal field per kind; other kinds can't confirm a signal (abstain) |
| verifier.toml | onset | mad_scale | `1.4826` | number | dev | Scales MAD to a standard deviation in the robust z rule |
| verifier.toml | onset | robust_z_k | `3.5` | number | dev | A point is anomalous when its robust z exceeds this (MAD > 0) |
| verifier.toml | onset | band_margin | `0.5` | number | dev | MAD = 0: anomalous outside p05–p95 widened by this fraction of its width |
| verifier.toml | onset | constant_min_abs_delta | `0.0` | number | dev | Constant baseline: any change larger than this counts (0 = any change) |
| verifier.toml | onset | persistence_points | `5` | number | dev | Consecutive anomalous points needed for an onset |
| verifier.toml | onset | onset_search_start | `"alert_ts - 15 s"` | behaviour | dev | Where the onset search starts, relative to the injection time |
| verifier.toml | onset | search_end_after_alert_s | `600` | number | dev | Where the onset search ends, seconds after alert_ts |
| verifier.toml | check2 | signals | `"claimed"` | behaviour | dev | Check 2 scans only the signals named in anomaly claims about the root cause |
| verifier.toml | check2 | signal_type | `"metric"` | behaviour | dev | Metric baselines and series only, never simple_metrics (BARO's input) |
| verifier.toml | check2 | persistence_unit | `"distinct_samples"` | behaviour | 120 | **Chosen at task 2.9 by the pre-committed selection rule** (TUNING_2_9_PLAN.md section 5, fixed in `1c2a828`; the rule's candidate on the re-run 2026-11-28 UTC with the same grid, case list (`a685cc7a…`) and rule against the main config after #92 and #111 (check 5 `no_signature = "not_applicable"`, f1–f5 dropped), config hash `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72`, report `20261128T225931Z` SHA-256 `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4`; docs/verifier/TUNING_2_9_RESULT.md). Context: the candidate arose because check 5's not_applicable rule (#92/#111) let 2 wrong qwen diagnoses through (one qwen3-14b, one qwen3-8b; pooled wrong accepted 8 → 10, separation 0.377 → 0.346), which check 2 on distinct_samples rejects again (wrong accepted 10 → 8, separation 0.346 → 0.377, correct rejected unchanged at 3). gpt-oss-20b is unchanged on this data. Margin: 2 diagnoses (the rule's minimum). Known risk: distinct_samples can miss a series that steps to a level and holds it (re2-tt-077, #78). Main config hash with this value `685acb46aee631cd0bc327ce4a7b24dce83ca40ac8ecfb09eae0f2a11f21517c`. Still PROVISIONAL until M2. History: first run 2026-11-27 UTC against config `0298a608…` (report `20261127T021726Z`): no candidate, all unset. Persistence unit of the shared detector for this check ("points", "distinct_samples" or "samples_or_duration", the last added 2026-11-26 for task 2.9: N distinct samples or T s continuously anomalous). Before task 2.9 the key was absent (unset), so the detector default "points" applied (behaviour since #15) |
| verifier.toml | check2 | persistence_duration_s | unset | number | 107 | **Confirmed unset (current behaviour) at task 2.9: no setting beat the reference under the pre-committed rule** on the first run, and on the re-run 2026-11-28 UTC with the same grid, case list (`a685cc7a…`) and rule against the main config after #92 and #111 (check 5 `no_signature = "not_applicable"`, f1–f5 dropped), config hash `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72`, report `20261128T225931Z` SHA-256 `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4`; docs/verifier/TUNING_2_9_RESULT.md the rule's candidate changed only check 2's persistence_unit, so this key stays unset. Still PROVISIONAL until M2. History: first run 2026-11-27 UTC against config `0298a608…` (report `20261127T021726Z`): no candidate, all unset. T in seconds for persistence_unit "samples_or_duration" (a run also qualifies once it stays anomalous this long); [NEEDS]: key absent, and refused unless persistence_unit is "samples_or_duration" (which then requires it). Added 2026-11-26 (Rohit, task 2.9, from a #78 finding); chosen at task 2.9 for checks 2, 3, 5; checks 4 and 7 untuned (D15 (5)). Grid candidates (Rohit, 2026-11-26, chosen before any tuning run): one T shared by checks 2, 3 and 5, unset, `30` or `60` s. 60 s = the failure-mode coding criterion's "continuously outside for at least 60 s" (rule 9, consistency correction 2 in docs/eval/gate1_decision_record.md; Sonika and Pavani, agreed before applying it); 30 s = about twice the istio-latency series' 90th-percentile step length (8–14 s by system, Pavani's measurements on #79, docs/data/STORE_SCHEMA.md "Metric series repeat values in steps") |
| verifier.toml | check3 | symptom_signals | `["istio-latency-50", "istio-latency-90", "istio-latency-95", "istio-latency-99", "istio-error-total"]` | behaviour | dev | Symptom onset = earliest onset over these metrics of the symptom service |
| verifier.toml | check3 | clock_skew_margin_s | `15` | number | dev | Pass if the root-cause onset is no later than the symptom onset plus this |
| verifier.toml | check3 | same_service | `"abstain"` | behaviour | dev | Root cause = symptom service: not applicable (abstain, no missing evidence) |
| verifier.toml | check3 | persistence_unit | unset | behaviour | 78 | **Confirmed unset (current behaviour) at task 2.9: no setting beat the reference under the pre-committed rule** on the first run, and on the re-run 2026-11-28 UTC with the same grid, case list (`a685cc7a…`) and rule against the main config after #92 and #111 (check 5 `no_signature = "not_applicable"`, f1–f5 dropped), config hash `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72`, report `20261128T225931Z` SHA-256 `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4`; docs/verifier/TUNING_2_9_RESULT.md the rule's candidate changed only check 2's persistence_unit, so this key stays unset. Still PROVISIONAL until M2. History: first run 2026-11-27 UTC against config `0298a608…` (report `20261127T021726Z`): no candidate, all unset. Persistence unit of the shared detector for this check ("points", "distinct_samples" or "samples_or_duration", the last added 2026-11-26 for task 2.9: N distinct samples or T s continuously anomalous); unset ([NEEDS]): key absent, so the detector default "points" applies (current behaviour, no change from #15). Chosen at task 2.9 with checks 2, 3, 4, 5, 7 (both sides of check 3) |
| verifier.toml | check3 | persistence_duration_s | unset | number | 107 | **Confirmed unset (current behaviour) at task 2.9: no setting beat the reference under the pre-committed rule** on the first run, and on the re-run 2026-11-28 UTC with the same grid, case list (`a685cc7a…`) and rule against the main config after #92 and #111 (check 5 `no_signature = "not_applicable"`, f1–f5 dropped), config hash `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72`, report `20261128T225931Z` SHA-256 `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4`; docs/verifier/TUNING_2_9_RESULT.md the rule's candidate changed only check 2's persistence_unit, so this key stays unset. Still PROVISIONAL until M2. History: first run 2026-11-27 UTC against config `0298a608…` (report `20261127T021726Z`): no candidate, all unset. T in seconds for persistence_unit "samples_or_duration" (a run also qualifies once it stays anomalous this long); [NEEDS]: key absent, and refused unless persistence_unit is "samples_or_duration" (which then requires it). Added 2026-11-26 (Rohit, task 2.9, from a #78 finding); chosen at task 2.9 for checks 2, 3, 5; checks 4 and 7 untuned (D15 (5)). Grid candidates (Rohit, 2026-11-26, chosen before any tuning run): one T shared by checks 2, 3 and 5, unset, `30` or `60` s. 60 s = the failure-mode coding criterion's "continuously outside for at least 60 s" (rule 9, consistency correction 2 in docs/eval/gate1_decision_record.md; Sonika and Pavani, agreed before applying it); 30 s = about twice the istio-latency series' 90th-percentile step length (8–14 s by system, Pavani's measurements on #79, docs/data/STORE_SCHEMA.md "Metric series repeat values in steps") |
| verifier.toml | check4 | edge_types | `["call", "entry_call"]` | behaviour | dev | Edge types that count for a hop; shared_host never counts |
| verifier.toml | check4 | direction | `"dst_to_src"` | behaviour | dev | Path runs root cause to symptom, so hop (a, b) needs an edge from b to a |
| verifier.toml | check4 | require_endpoints | `true` | behaviour | dev | The path must start at the root cause and end at the symptom service |
| verifier.toml | check4 | hop_signals | `["istio-latency-50", "istio-latency-90", "istio-latency-95", "istio-latency-99", "istio-error-total"]` | behaviour | dev | A hop is anomalous if one of these metrics shows an onset |
| verifier.toml | check4 | root_cause_claimed_signals | `true` | behaviour | dev | The root-cause hop may also use the signals in its anomaly claims |
| verifier.toml | check4 | no_traces | `"abstain"` | behaviour | dev | Cases without traces (Sock Shop): not applicable |
| verifier.toml | check4 | same_service | `"abstain"` | behaviour | dev | Root cause = symptom service: not applicable, as check 3 |
| verifier.toml | check4 | persistence_unit | unset | behaviour | 78 | Persistence unit of the shared detector for this check ("points", "distinct_samples" or "samples_or_duration", the last added 2026-11-26 for task 2.9: N distinct samples or T s continuously anomalous); unset ([NEEDS]): key absent, so the detector default "points" applies (current behaviour, no change from #15). Chosen at task 2.9 with checks 2, 3, 4, 5, 7 |
| verifier.toml | check4 | persistence_duration_s | unset | number | 107 | T in seconds for persistence_unit "samples_or_duration" (a run also qualifies once it stays anomalous this long); [NEEDS]: key absent, and refused unless persistence_unit is "samples_or_duration" (which then requires it). Added 2026-11-26 (Rohit, task 2.9, from a #78 finding); chosen at task 2.9 for checks 2, 3, 5; checks 4 and 7 untuned (D15 (5)) |
| verifier.toml | check4 | specificity_guard | `false` | behaviour | 77 | Rule C (CHECK4_STRENGTHEN.md): off. When on, a would-be pass is a not-applicable abstain if more than max_anomalous_share of the judged call-graph services (on a call/entry_call edge, normal or anomalous) show an onset |
| verifier.toml | check4 | max_anomalous_share | unset | number | 77 | Rule C's share, [NEEDS]: stays off (unset) this term per D15; runs untuned with guards off in the secondary variant through M2 |
| verifier.toml | check4 | root_before_neighbours | `false` | behaviour | 77 | Rule B1: off. When on, fail if the root's onset is later than an anomalous off-path call-graph neighbour's by more than neighbour_margin_s; a cut-off neighbour is missing evidence |
| verifier.toml | check4 | neighbour_margin_s | unset | number | 77 | Rule B1's margin in seconds, [NEEDS]: stays off (unset) this term per D15; runs untuned with guards off in the secondary variant through M2 |
| verifier.toml | check4 | onset_order | `false` | behaviour | 77 | Rule A: off. When on, on full paths of at least onset_order_min_hops hops, each onset must be no later than the next service's (towards the symptom) + onset_order_margin_s |
| verifier.toml | check4 | onset_order_min_hops | `2` | behaviour | 77 | Rule A starts at 2 hops: a 1-hop path is exactly check 2's comparison (logic choice, not tuned) |
| verifier.toml | check4 | onset_order_margin_s | unset | number | 77 | Rule A's margin in seconds, [NEEDS]: stays off (unset) this term per D15; runs untuned with guards off in the secondary variant through M2 |
| verifier.toml | check5 | baseline_signal_type | `"simple_metric"` | behaviour | dev | The baselines.signal_type of K baselines; matches Pavani's rows in store v1.2.0 |
| verifier.toml | check5 | no_signature | `"not_applicable"` | behaviour | 92 | A fault type with no library entry (unknown, or removed for task 4.2): abstain with no missing evidence (not applicable; the router ignores it). Was `"abstain"` (missing evidence, not_sure). Decided on #37, 2026-11-27, after tuning, before M2: a library gap isn't missing evidence about the case, and otherwise such diagnoses could never be accepted. From the later #37 amendment (2026-11-27) RE3 f1-f5 have no entry either, so they are not applicable too (D5 amendment above) |
| verifier.toml | check5 | persistence_unit | unset | behaviour | 78 | **Confirmed unset (current behaviour) at task 2.9: no setting beat the reference under the pre-committed rule** on the first run, and on the re-run 2026-11-28 UTC with the same grid, case list (`a685cc7a…`) and rule against the main config after #92 and #111 (check 5 `no_signature = "not_applicable"`, f1–f5 dropped), config hash `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72`, report `20261128T225931Z` SHA-256 `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4`; docs/verifier/TUNING_2_9_RESULT.md the rule's candidate changed only check 2's persistence_unit, so this key stays unset. Still PROVISIONAL until M2. History: first run 2026-11-27 UTC against config `0298a608…` (report `20261127T021726Z`): no candidate, all unset. Persistence unit of the shared detector for this check ("points", "distinct_samples" or "samples_or_duration", the last added 2026-11-26 for task 2.9: N distinct samples or T s continuously anomalous); unset ([NEEDS]): key absent, so the detector default "points" applies (current behaviour, no change from #15). Chosen at task 2.9 with checks 2, 3, 4, 5, 7 (signature and claim rule) |
| verifier.toml | check5 | persistence_duration_s | unset | number | 107 | **Confirmed unset (current behaviour) at task 2.9: no setting beat the reference under the pre-committed rule** on the first run, and on the re-run 2026-11-28 UTC with the same grid, case list (`a685cc7a…`) and rule against the main config after #92 and #111 (check 5 `no_signature = "not_applicable"`, f1–f5 dropped), config hash `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72`, report `20261128T225931Z` SHA-256 `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4`; docs/verifier/TUNING_2_9_RESULT.md the rule's candidate changed only check 2's persistence_unit, so this key stays unset. Still PROVISIONAL until M2. History: first run 2026-11-27 UTC against config `0298a608…` (report `20261127T021726Z`): no candidate, all unset. T in seconds for persistence_unit "samples_or_duration" (a run also qualifies once it stays anomalous this long); [NEEDS]: key absent, and refused unless persistence_unit is "samples_or_duration" (which then requires it). Added 2026-11-26 (Rohit, task 2.9, from a #78 finding); chosen at task 2.9 for checks 2, 3, 5; checks 4 and 7 untuned (D15 (5)). Grid candidates (Rohit, 2026-11-26, chosen before any tuning run): one T shared by checks 2, 3 and 5, unset, `30` or `60` s. 60 s = the failure-mode coding criterion's "continuously outside for at least 60 s" (rule 9, consistency correction 2 in docs/eval/gate1_decision_record.md; Sonika and Pavani, agreed before applying it); 30 s = about twice the istio-latency series' 90th-percentile step length (8–14 s by system, Pavani's measurements on #79, docs/data/STORE_SCHEMA.md "Metric series repeat values in steps") |
| verifier.toml | check5 | verify_claims | unset | behaviour | 78 | **Confirmed unset (current behaviour) at task 2.9: no setting beat the reference under the pre-committed rule** on the first run, and on the re-run 2026-11-28 UTC with the same grid, case list (`a685cc7a…`) and rule against the main config after #92 and #111 (check 5 `no_signature = "not_applicable"`, f1–f5 dropped), config hash `ca332ccb4c86e2b25b5d80795b88c24c3ef020ea39bada213cabdf6128609e72`, report `20261128T225931Z` SHA-256 `530188573cf3346dfcde42be3c6f0e3fdcbfc12a0d273e883035774ee72d7bb4`; docs/verifier/TUNING_2_9_RESULT.md the rule's candidate changed only check 2's persistence_unit, so this key stays unset. Still PROVISIONAL until M2. History: first run 2026-11-27 UTC against config `0298a608…` (report `20261127T021726Z`): no candidate, all unset. Claim rule (off while unset: claims not read, current behaviour). When on, a fault_signature claim naming a signal fails check 5 when that M signal has a baseline and points on the claimed service and no onset; unjudgeable claims are missing evidence only. [NEEDS], decided at task 2.9 |
| fault_signatures.toml | (top) | table | `"simple_metrics"` | behaviour | dev | Signatures are read from simple_metrics (K), the same series BARO ranks |
| fault_signatures.toml | signatures.cpu | metrics | `[{ signal = "cpu", direction = "up" }]` | behaviour | dev | cpu fault: CPU usage up on the root cause |
| fault_signatures.toml | signatures.mem | metrics | `[{ signal = "mem", direction = "up" }]` | behaviour | dev | mem fault: memory up on the root cause |
| fault_signatures.toml | signatures.disk | metrics | `[{ signal = "diskio", direction = "up" }]` | behaviour | dev | disk fault: disk I/O up on the root cause |
| fault_signatures.toml | signatures.socket | metrics | `[{ signal = "socket", direction = "up" }]` | behaviour | dev | socket fault: socket count up on the root cause |
| fault_signatures.toml | signatures.delay | metrics | `[{ signal = "latency-90", direction = "up" }]` | behaviour | dev | delay fault: latency-90 up on the root cause |
| fault_signatures.toml | signatures.loss | metrics | `[{ signal = "error", direction = "up" }]` | behaviour | dev | loss fault: errors up on the root cause |
| verifier.toml | check7 | metric_signals | `["istio-latency-50", "istio-latency-90", "istio-latency-95", "istio-latency-99", "istio-error-total"]` | behaviour | dev | Metrics family: these root-cause metrics can support the diagnosis |
| verifier.toml | check7 | root_cause_claimed_signals | `true` | behaviour | dev | The metrics family also uses the signals in the root cause's anomaly claims |
| verifier.toml | check7 | span_signals | `["span_latency_us", "span_error_rate"]` | behaviour | dev | Spans family: span duration and error-span rate |
| verifier.toml | check7 | log_signals | `["log_rate"]` | behaviour | dev | Logs family: log line rate from trusted fields only |
| verifier.toml | check7 | min_families | `2` | number | dev | Families that must support the root cause for a pass |
| verifier.toml | check7 | one_supporting | `"abstain"` | behaviour | dev | Only one family supports: abstain, not fail |
| verifier.toml | check7 | none_supporting | `"fail"` | behaviour | dev | Enough families exist but none supports: fail |
| verifier.toml | check7 | persistence_unit | unset | behaviour | 78 | Persistence unit of the shared detector for this check ("points", "distinct_samples" or "samples_or_duration", the last added 2026-11-26 for task 2.9: N distinct samples or T s continuously anomalous); unset ([NEEDS]): key absent, so the detector default "points" applies (current behaviour, no change from #15). Chosen at task 2.9 with checks 2, 3, 4, 5, 7 |
| verifier.toml | check7 | persistence_duration_s | unset | number | 107 | T in seconds for persistence_unit "samples_or_duration" (a run also qualifies once it stays anomalous this long); [NEEDS]: key absent, and refused unless persistence_unit is "samples_or_duration" (which then requires it). Added 2026-11-26 (Rohit, task 2.9, from a #78 finding); chosen at task 2.9 for checks 2, 3, 5; checks 4 and 7 untuned (D15 (5)) |
| verifier.toml | check7 | specificity_rule | unset | behaviour | 76 | How onset and magnitude specificity combine for a pass ("either", "both", "onset", "magnitude"). Unset ([NEEDS], key absent) = specificity OFF = current check 7 behaviour. It stays off (unset) this term per D15; checks 4 and 7 run untuned with guards off in the secondary variant through M2 |
| verifier.toml | check7 | specificity_onset_fraction | unset | number | 76 | Onset rank must be at most ceil(fraction x valid services). Unset ([NEEDS]) = not used: specificity off, current behaviour. It stays off (unset) this term per D15; checks 4 and 7 run untuned with guards off in the secondary variant through M2 |
| verifier.toml | check7 | specificity_magnitude_fraction | unset | number | 76 | Metrics magnitude rank must be at most ceil(fraction x valid services). Unset ([NEEDS]) = not used: specificity off, current behaviour. It stays off (unset) this term per D15; checks 4 and 7 run untuned with guards off in the secondary variant through M2 |
| verifier.toml | check7 | not_specific | unset | behaviour | 76 | A would-be pass that is not specific: "abstain" or "fail". Unset ([NEEDS]) = not used: specificity off, current behaviour. It stays off (unset) this term per D15; checks 4 and 7 run untuned with guards off in the secondary variant through M2 |
<!-- provisional-values:end -->

---

## D4: No branch rules on dev; main stays locked

**Superseded for `dev` by D10 (2026-11-17).** The `main` part still holds.

- **Date:** 2026-11-11
- **Decided by:** Adhi
- **Decision:** `dev` has no GitHub branch rules: every collaborator can push to it. The
  `protect-dev` ruleset (which blocked force-pushes and deleting `dev`) is removed. `main` is
  unchanged: no direct pushes, no force-push or deletion, changes only by a PR from `dev` that Adhi
  approves and merges (`lock-main` ruleset, CODEOWNERS, `main-from-dev-only` check).
- **Still expected (team convention, not enforced):** don't force-push or delete `dev`, and run
  `pytest -q` before pushing (CLAUDE.md section 8). The CI checks still run on every push to
  `dev`; they report, they don't block.

---

## D3: Agent runs happen on Pavani's machine

- **Date:** 2026-11-09
- **Decided by:** Adhi
- **Decision:** The Gate 0 run (re2-tt-004) and the Stage 1 sweep (task 1.4) and judge runs (1.5)
  run on Pavani's machine, which has the full evidence store.
- **Why:** The store is built only there. Pavani's backend writes the tool-call logs she needs
  for backend optimisation to `data/store/tool_calls/<run_id>.jsonl` on the machine that runs the
  agent, so running there gives her the logs directly.
- **How:** [docs/agent/RUNBOOK.md](agent/RUNBOOK.md). Run records and logs stay under `data/`,
  which is git-ignored (CLAUDE.md section 8). They are not committed. Pavani shares the run ID and
  `summary.json` with the team.
- **Amended 2026-11-11 (Adhi):** the Gate 0 pipeline check runs twice, on free options. Pavani
  runs Gemini 3.8 Flash on the free tier with a key from Adhi. Adhi runs a local Ollama model on
  his own machine, using a copy of the re2-tt-004 case from Pavani's store (store v1.2.0). Paid
  runs (the Claude Gate 0 run and the sweep) still happen on Pavani's machine.
- **Still open:** whose Anthropic API key is used, and the API budget (`[NEEDS]`). The full sweep
  also still needs the roster frozen (task 1.3) and the Gate 1 rules signed off (rule 7.2).

---

## D2: No AI co-author lines in commits or PRs

- **Date:** 2026-11-06
- **Decided by:** Adhi
- **Decision:** Commits and pull requests in this repo must not name an AI tool as co-author
  (no `Co-Authored-By: Claude …`, no "Generated with Claude Code" line).
- **Enforced by:**
  - `.claude/settings.json` turns off Claude Code's commit and PR attribution for everyone using
    Claude Code in this repo.
  - `.githooks/commit-msg` strips those lines locally. Enable it once per clone:
    `git config core.hooksPath .githooks`
  - The `no-ai-coauthor` CI check fails any push or PR into `dev` or `main` that contains them.
- **History:** two earlier commits on `dev` (Pavani's 0.2–1.2 data layer and 2.7 poisoned logs)
  carried the line. Adhi rewrites them (message only; code, authors and dates unchanged).

## D1: OpenRCA 2.0 data will not be synthesised

- **Date:** 2026-11-06
- **Decided by:** Adhi, on Pavani's recommendation
- **Decision:** We do not generate synthetic OpenRCA 2.0 data.
- **Why:** OpenRCA 2.0 matters for task 4.3 because its propagation paths were verified on real
  fault injections. If we synthesise the data, we write the propagation paths ourselves, and the
  path check (check 4) would only confirm our own generator's assumptions. That is not a valid test,
  and it breaks CLAUDE.md rule 0.4.
- **Next:**
  1. Pavani checks whether RCABench is available and usable (access, format, whether it has
     verified propagation paths). Pavani reports that RCABench is the fallback named in the Revised
     Proposal; the proposal is not in this repo yet.
  2. If RCABench is usable, the team decides whether it replaces OpenRCA 2.0 for task 4.3, and the
     plans and CLAUDE.md are updated in the same PR.
  3. If it is not usable, OpenRCA 2.0 is cut. It is first in the scope-cut order and is a Should
     item, so the Must tier is unaffected.
- **Outcome (2026-11-06):** Pavani's check (`docs/data/RCABENCH_CHECK.md`) found that RCABench
  (FSE'26, Zenodo 17105974) is open but has root-cause labels only, with no propagation paths.
  Adhi accepted the recommendation: **OpenRCA 2.0 is cut** (step 3). Task 4.3 and the OpenRCA 2.0
  adapter are dropped. The decision can be revisited if OpenRCA 2.0 is released with its data.
