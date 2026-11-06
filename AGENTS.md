# AGENTS.md

All rules for AI agents and humans in this repo live in [CLAUDE.md](CLAUDE.md).
Read it in full before doing anything. It is binding; do not deviate from it.

The short version:
- Never invent facts, numbers, model IDs or dataset details. `[NEEDS]` values are undecided: ask, don't guess.
- Stay in your user's workstream (CLAUDE.md section 3). Don't change shared interfaces alone.
- Never touch sealed test labels or the test split. All tuning on dev.
- Never push to `main`. Work on `dev`.
- Never add an AI co-author or "Generated with" line to commits or PRs.
- Never synthesise a stand-in for a benchmark dataset.
