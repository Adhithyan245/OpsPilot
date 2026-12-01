# data/

Not tracked by git. Download RCAEval RE2/RE3 here (see task 0.1).
Sealed test labels must never be placed in this repo.

## Sealed ledger (Sonika's machine only)

`data/sealed_ledger.json` records each read of the sealed test labels (timestamp, harness commit, config
hashes, M2 freeze record hash, labels SHA-256, re-read reason). It is written by
`opspilot.eval.sealed.load_sealed_test_labels`, is gitignored with the rest of `data/`, and a second read is
refused unless a reason is passed. Sealed labels themselves live in `data/sealed/` (never committed).

The loader is the only way to the sealed labels: the guard refuses `splits/test*` and `data/sealed/` in
`open_text`, `load_split`, `load_records` and `iter_json_files` even with `final_test=True`. The harness gets the
test case IDs as the keys the loader returns. The router's multi-case driver does not exist on dev yet; when it
is written it must get test labels only through `io.load_dev_labels(final_test=True)` (which calls the loader).

Because the ledger is local, the first read also writes `docs/eval/sealed_read.json`, a label-free marker
(timestamp, labels hash, harness commit, freeze record hash). **Commit it.** If the marker exists, a read is
refused without a reason even when the ledger is missing (fresh clone, another worktree, deleted file). A lock
file (`data/sealed_ledger.json.lock`) stops two processes from both passing the check; if a crash leaves it
behind, check and delete it by hand.

M2 freeze: at M2, run `python scripts/m2_freeze_record.py` and commit `docs/eval/m2_freeze.json`. The loader
reads the frozen hashes from that committed, unmodified file and computes the live hashes itself from
`configs/agent.toml` (agent and `[judge]` separately), `configs/verifier.toml`,
`configs/verifier_full_system.toml`, `configs/verifier_pilot.toml`, `configs/eval.toml` and `configs/ingest.toml`
(parsed, so comment-only edits keep the hash; `ingest.toml` is frozen because the 4.1 poisoned overlay is built
after M2 by `ingest poison --allow-test`, #127). `verifier_full_system.toml` arrives with
#92; until it is on the branch the freeze record cannot be written (it refuses, by design). Code is frozen too: the record also
holds a hash of every git-tracked file under `src/` (working-tree content, sorted by path). Untracked files
under `src/` are not ignored: the freeze check and the freeze-record script refuse if any exist, or if a
git-ignored file there has an importable name (`.py`), and name the paths; `__pycache__/` and `.pyc` do not
refuse and the agent, judge, verifier, ranker, interface, store-schema and harness versions, read from where
the code defines them (`opspilot.eval.sealed.VERSION_SOURCES`). Any difference refuses and names what changed.
Commit everything before running the freeze script, so the record's `harness_commit` is not `-dirty`.

**Scope:** the ledger and the marker gate reads of the sealed *labels*. They do not stop the 3.1 test-set runs
(the arms running on test cases) from being run twice; nothing in this module enforces that yet, so the
run operator must keep to rule 7.5 for the runs.

Preflight: `python scripts/sealed_preflight.py --final-test` (`opspilot.eval.sealed.preflight_hash_check`) hashes
the sealed file and compares it with the manifest, without parsing labels, returning content or writing a
ledger entry. Run it once on 2026-12-02, before the held-out analysis.
