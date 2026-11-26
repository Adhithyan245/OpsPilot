# 7. Robustness

Owners: Sonika and Pavani (poisoning evaluation), Rohit (hidden-fault test), Adhi (DiagGuard-prompt and
sanitization arms, if built). Status: **outline; Should tier, pending Stage 4 (after M2).** If capacity is short,
Stage 4 is the first part cut after Stage E, and this section then says what was not done and why. OpenRCA 2.0 is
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
3. **DiagGuard-prompt and sanitization arms (Should).** Definitions are in the Revised Proposal, which is not in the
   repository. [RESULT: whether these arms were built and their false-accept rates; Table 7.3; Adhi, task 2.6 and 4.1]
4. **Hidden-fault test (task 4.2).** Fault types removed from the signature library, and how check 5 and the whole
   verifier behave. [RESULT: verdicts and accepted precision with hidden fault types; Table 7.4; Rohit, task 4.2]
5. **What this does not cover.** Link to section 9.4 (limitations, poisoning scope).

## Draws from

[docs/data/POISONED_LOGS.md](../data/POISONED_LOGS.md) · [verifier/HIDDEN_FAULT.md](../verifier/HIDDEN_FAULT.md) ·
[verifier/CHECK5.md](../verifier/CHECK5.md) · [metrics.md](../eval/metrics.md) §12.3 ·
[gate1_rules.md](../eval/gate1_rules.md) §5 (poisoning threshold) · [DECISIONS.md](../DECISIONS.md) D1 ·
[data/RCABENCH_CHECK.md](../data/RCABENCH_CHECK.md).
