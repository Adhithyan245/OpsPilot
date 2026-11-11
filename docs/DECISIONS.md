# Decision log

Recorded team decisions. CLAUDE.md rule 0.1 treats these as a source of truth alongside the plans.
Newest first. Each entry says who decided, what, why, and what happens next.

---

## D4: No branch rules on dev; main stays locked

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
