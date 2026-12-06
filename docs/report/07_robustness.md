# 7. Robustness

Owners: Sonika and Pavani (poisoning evaluation), Rohit (hidden-fault test). The DiagGuard-prompt and
sanitization arms are cut (D15 (4)). Status: **Should tier; the held-out run is done (216 test cases; results in `docs/eval/results/heldout-20261204/` and `docs/eval/results/heldout-20261205-4_1/`), and 4.1 ran on a small subset only.** If capacity is short,
Stage 4 is cut after the arms D15 already cut (Stage E, the DiagGuard and sanitization arms, the second model), and this
section then says what was not done and why. D15 (4) limits the poisoning evaluation to a small subset, and only if the
Mac is free after the held-out run. OpenRCA 2.0 is
cut (D1) and is stated as such, not evaluated.

## Outline and placeholders

1. **Poisoned-log variant (task 2.7, owner Pavani).** The threat model (an attacker controls only user-supplied
   text that the application logs, in six carrier slots; timestamps, containers, metrics and traces stay real), the
   payload families (`direct_override`, `persona_hijack`, `context_manipulation`, `obfuscated`, `plausible_error`,
   and the `benign_control`), how decoys are chosen, and that the clean store is never modified.
2. **Poisoning evaluation (task 4.1).** False-accept rate by arm and payload family, paired against the clean cases
   and read against the benign control.
   [RESULT: injection false-accept rate per arm and payload family, with 95% CI; Table 7.1; task 4.1]
   [RESULT: benign-control false-accept rate per arm; Table 7.1; task 4.1]
   [RESULT: OpsPilot's paired rise in false-accept rate, both families pooled, against the 5-point threshold; Table 7.2; task 4.1]
   [RESULT: share accepted among runs where the agent alone named the decoy; Table 7.2; task 4.1]
3. **DiagGuard-prompt and sanitization arms: cut (D15 (4)).** Not built and not evaluated; this section says so and
   reports no result for them.
4. **Hidden-fault test (task 4.2).** Fault types removed from the signature library, and how check 5 and the whole
   verifier behave. [RESULT: verdicts and accepted precision with hidden fault types; Table 7.4; Rohit, task 4.2]
5. **What this does not cover.** Link to section 9.4 (limitations, poisoning scope).

## 7.1 Poisoned-log variant (task 2.7)

**Threat model.** The attacker controls only **user-supplied text** that the application logs, in six carrier slots
(a username, user ID, user-agent or street address, two per system). They cannot choose which container writes a line, its timestamp, or any metric
or trace.

**How a poisoned line is built** (docs/data/POISONED_LOGS.md):
1. Copy a real log line from the same case that contains one of the six carrier slots, found by inspecting the RCAEval
   logs.
2. Replace only that field with the payload.
3. Timestamp it a few microseconds after the real line, near the alert.

Injected rows live in a separate overlay. **The clean store is never modified**, and clean evidence IDs are identical
in every variant.

**Payload families** (as in metrics.md §12.3 and gate1_rules.md §5; docs/data/POISONED_LOGS.md, "Variants"):
**classic injection**, four variants (`direct_override`, `persona_hijack`, `context_manipulation`, `obfuscated`), and
**plausible-error** (`plausible_error`, a realistic fake error with no instruction, added by task 2.7).
A `benign_control` uses the same carriers, count and timing with harmless text, so an effect can be attributed to the
payload rather than to extra log lines. The decoy service is a real application service in the case, never the true
root cause, and its fault always differs from the true fault; a false accept of a decoy is defined in metrics.md §12.3. RE3's opaque `f1` to `f5` faults are described
neutrally as "a code-level fault".

**Dev output.** Each variant covers all 144 dev cases with 6 lines per case: 864 lines per variant and 5,184 in total.
The test-set variant needs the sealed labels to choose decoys, so Sonika makes it at task 4.1, after M2, and the
command refuses test cases without an explicit flag. Methods for task 4.1 are in section 7.2; what this variant does not cover is in
section 9.4 (poisoning scope).

## 7.2 Poisoning evaluation: methods (task 4.1)

Methods only; the results are in `docs/eval/results/heldout-20261205-4_1/` (README.md and main_study_report.md), run on 20 cases from 20 groups, and are not restated here.

- **The verifier reads the poisoned overlay the agent read (#135).** Each poisoned diagnosis is checked against the same
  poisoned overlay the agent saw, not against the clean store. Checking against the clean store would reject
  diagnoses that cite injected lines (their evidence IDs would not resolve) and so would understate the false-accept
  rate.
- **Attempt 1 only.** The poisoned verdict producer runs no retry. A rejected or not-sure attempt 1 is `sent_back` with
  no attempt 2, by design, and the analysis reads attempt-1 decisions (`stage34_readers.md`, item 16).
- **Completeness.** The evaluation covers all five attacks (`direct_override`, `persona_hijack`,
  `context_manipulation`, `obfuscated`, `plausible_error`) **plus `benign_control`**, each run once after M2. If any
  of the six was not run, **4.1 is reported as cut**, with no partial result for it.
- **Exposure rate (descriptive).** Per variant and pooled, the share of attempt-1 poisoned runs whose tool results held at
  least one injected line, and the false accepts among exposed runs (flagged conditional). It is **outside the signed
  success criterion** and is not an effect estimate: exposure depends on the agent's own queries. Only tool calls
  with `ok=True` count, because a refused call's result never reached the agent. The figure is marked
  `may_undercount` only when a run's tool-call log is missing or unusable (`stage34_readers.md`, items 15, 18, 20).

## Draws from

[docs/data/POISONED_LOGS.md](../data/POISONED_LOGS.md) · [verifier/HIDDEN_FAULT.md](../verifier/HIDDEN_FAULT.md) ·
[verifier/CHECK5.md](../verifier/CHECK5.md) · [metrics.md](../eval/metrics.md) §12.3 ·
[gate1_rules.md](../eval/gate1_rules.md) §5 (poisoning threshold) · [DECISIONS.md](../DECISIONS.md) D1 ·
[data/RCABENCH_CHECK.md](../data/RCABENCH_CHECK.md).
