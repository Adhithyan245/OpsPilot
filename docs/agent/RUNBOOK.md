# Runbook: agent runs on Pavani's machine (decision D3)

For Pavani, who runs the agent on the machine that has the full store. Owner of the agent code: Adhi.

## 0. One-time setup

```bash
git checkout dev
git pull
git config core.hooksPath .githooks
pip install -e ".[dev]"          # adds the anthropic SDK
pytest -q                        # should pass, with fewer skips than CI because your store exists
```

Set the API key **in your own terminal only**. Never put it in a file in the repo.

```bash
export ANTHROPIC_API_KEY=...     # PowerShell: $env:ANTHROPIC_API_KEY = "..."
```

Whose key, and the spend limit, are Adhi's call (D3, still open). Use only the key Adhi gives you.

## 1. Gate 0 run: one case

```bash
python -m opspilot.agent sweep --models opus-5.5 --case re2-tt-004 --max-cost-usd 1 --allow-unfrozen
```

- `--allow-unfrozen` is needed because the roster isn't frozen yet. The record says so (`roster_frozen: false`).
- Spend is checked after every model request, so the run can overshoot $1 by at most one request.
- The last lines printed are a JSON summary. Note the output folder: `data/runs/sweep-<timestamp>-<id>/`.

**Same run on Gemini 4 Carbon** (paid tier only, no free tier; key from Google AI Studio):

```bash
export GEMINI_API_KEY=...        # PowerShell: $env:GEMINI_API_KEY = "..."
python -m opspilot.agent sweep --models gemini-4-carbon --case re2-tt-004 --max-cost-usd 1 --allow-unfrozen
```

The Gemini adapter is unit-tested but has **not yet been run against the real API**. If the first
call fails (`status: api_error`), send the `error` field from the run record to Adhi; nothing else
needs changing. Gemini's prices double on 2026-12-01 (see `configs/agent.toml`).

**Free options for the Gate 0 pipeline check** (no API money; not roster candidates yet):

- **Gemini 3.8 Flash, free tier.** Use a key from a Google AI Studio project **without billing**,
  so nothing can be charged. Google may use free-tier prompts to improve its products; our prompts
  contain only public RCAEval data. Free-tier rate limits are not published.

  ```bash
  export GEMINI_API_KEY=...
  python -m opspilot.agent sweep --models gemini-3.8-flash-free --case re2-tt-004 --max-cost-usd 1 --allow-unfrozen
  ```

- **A local model with Ollama.** Pull a model that supports tools (see ollama.com/search?c=tool),
  put its name in `configs/agent.toml` under `key = "ollama-local"` as `model_id`, then run with
  `--models ollama-local`. Nothing leaves the machine. Check that `[ollama] num_ctx` fits the
  model and your RAM. On a CPU-only machine a case can take a long time (`[ollama] timeout_s` per
  response). Small models often fail at multi-step tool use; report the status as it is.

Both adapters are unit-tested but have **not yet been run against the real service**.

### Free Gate 0 routes, in order to try (2026-11-12)

1. **Ollama on Pavani's Mac.** If it is an Apple Silicon Mac, Ollama runs the model on its GPU,
   much faster than Adhi's CPU-only laptop (~4 tokens/s there, which timed out twice). She already
   has the full store. No cost, nothing leaves the machine, no dependence on Google's load.
   ```bash
   # install Ollama for macOS from ollama.com, then:
   ollama pull qwen3:4b                     # 2.5 GB, supports tools (ollama.com/library/qwen3)
   export OPSPILOT_OLLAMA_MODEL=qwen3:4b
   python -m opspilot.agent sweep --models ollama-local --case re2-tt-004 --max-cost-usd 1 --allow-unfrozen
   ```
   `[ollama]` in `configs/agent.toml` has num_ctx 16384, think = false and a 900 s limit per
   response, chosen for the slow laptop. Leave them for the first attempt.
2. **A less busy free Gemini model,** if 3.8 Flash keeps returning 503 "high demand":
   `--models gemini-3.6-flash-free` or `--models gemini-3.5-flash-lite-free` (same key, same command
   otherwise). Retries are now 6 attempts with 5 to 60 s waits.

Whatever finishes first with a status is the Gate 0 run. A run that ends `api_error` before the
model answers is not a model result, so trying the next route is not re-running for a better score.

### Ollama run on Adhi's machine (D3, amended)

1. **Case data from Pavani.** She zips these folders from her store **at the current store version** (the value of
   `SCHEMA_VERSION` in `src/opspilot/ingest/config.py` on dev) and sends them:
   `data/store/<table>/case_id=re2-tt-004/` for every table: `alerts`, `baselines`,
   `call_graph`, `cases`, `changes`, `hosts`, `log_template_counts`, `logs`, `metrics`,
   `simple_metrics`, `simple_metrics_columns`, `spans`, `trace_op_series`. Some may not exist for
   this case; skip those. Unzip into the same paths under `D:/OpsPilot/data/store/`. Dev case
   only, no labels (rule 7.1).
2. **Check it loads:** `python -c "from opspilot.tools.backend import EvidenceTools; print(EvidenceTools(log_calls=False).get_alert('re2-tt-004')['case']['schema_version'])"`
   should print the same version as `python -c "from opspilot.ingest import config; print(config.SCHEMA_VERSION)"`.
   If they differ, the runner refuses the case before any model call: get a fresh copy.
3. **Pick and pull a model** that supports tools (ollama.com/search?c=tool). This machine has
   14 GB RAM and no NVIDIA GPU, so choose a small one. Ollama's own tool-calling examples use
   `llama3.2` and `qwen3`. Then `ollama pull <name>`.
4. **Run:**
   ```powershell
   $env:OPSPILOT_OLLAMA_MODEL = "<name>"
   python -m opspilot.agent sweep --models ollama-local --case re2-tt-004 --max-cost-usd 1 --allow-unfrozen
   ```
   If it runs out of memory or is very slow, lower `[ollama] num_ctx` in `configs/agent.toml`
   (for this run only; don't commit it).

**Check the result:**

```bash
python -m opspilot.agent costs
```

Then open `data/runs/<sweep_id>/opus-5.5/re2-tt-004.json`:

| Field | What to look for |
|---|---|
| `status` | `submitted` means a valid diagnosis. Anything else is a failure mode: see the table in [README.md](README.md). Report it as it is; don't re-run to get a better one (rule 0.6). |
| `diagnosis` | The diagnosis Rohit's checks will read |
| `run_id` | Send this to the team |
| `cost_usd`, `turns`, `tool_calls_used` | For the cost table |
| `cited_but_unseen_evidence_ids` | Should be empty. If not, the model cited IDs no tool returned |

The tool-call log for that run is `data/store/tool_calls/<run_id>.jsonl`.

## 2. Full Stage 1 sweep (not yet)

**The roster is frozen** (2026-11-15, `configs/agent.toml [roster] frozen_keys`): three local
Ollama models, $0.

| Key | Ollama tag | `num_ctx` | Guard rate (chars/token) | Reply cap (`max_tokens`) |
|---|---|---|---|---|
| `gpt-oss-20b` | `gpt-oss:20b` | 131072 (65536 filled up in the roster test on #42) | 1.8 | 5000 |
| `qwen3-14b` | `qwen3:14b` | 32768 (peaked at 13,462 of 16,384 on #42) | 1.2 | 4500 |
| `qwen3-8b` | `qwen3:8b` | 40960, the model's own context length (Ollama cut its prompt at 16,384 on #42) | 1.2 | 6500 |

Guard rates are from Rohit's #52 batch on the compact query_metrics text (agent 0.7.1, #53). Reply caps are from
his reply sizes on sweep a09b6f, non-reserved runs only (agent 0.8.0, #65): each is just above the model's largest
normal reply, so no normal reply is cut and only runaway replies end early, as `max_tokens`. Agent and judge both
send `min([agent] or [judge] max_tokens, the model's max_tokens)` as `num_predict`.

Decoding (rule 7.6, agent 0.5.0): every run gets its own seed, derived from `[ollama] seed` and the
run's identity (role, case, repeat, attempt; a judge run is keyed by the run it judges), so each run
can be reproduced and repeats still differ. Temperature is each model's own published default, read
from Ollama (`/api/show`) at the start of every run and sent explicitly, unless `[ollama] temperature`
is set. Runs before agent 0.5.0 sent no seed and no temperature. Each run record's `ollama` block
records `seed`, `seed_base`, `temperature`, `temperature_source`, the digest and the Ollama server
version (`GET /api/version`); every cost-log line records the digest.

These are fixed in `configs/agent.toml`. `OPSPILOT_OLLAMA_NUM_CTX` does **not** change them; it only
changes the default for models without their own `num_ctx` (such as `ollama-local`).

Ollama's chat API doesn't report when it cuts a prompt to fit `num_ctx`, so the agent stops the run
*before* that can happen (agent 0.6.1; #49, #47). Before each request it estimates the prompt as the
last measured prompt + the last reply + the new characters at the model's guard rate (the table above;
`[ollama] guard_chars_per_token` = 1.8 for models without their own), so the estimate errs high. It stops
if that, plus room for the reply, reaches `num_ctx`. The room for the reply is the model's reply cap
(agent 0.8.0, #65): a reply can never be longer than `num_predict`, so it can never overflow the window
(on a09b6f a 16k runaway reply on a 16.9k prompt was context-shifted on qwen3-14b, `re2-tt-046`). A
model without its own cap reserves the largest reply so far in the run, at least
`[ollama] guard_reply_reserve_min` = 2048. It also stops when prompt plus output reached `num_ctx`. Either way the run ends as
`api_error` with `ContextLimitError`: a setup problem to look at, not a model mistake. Erring high
means some runs may stop a little early; it never lets the model work on a cut prompt. The 0.4.x rule
("a prompt smaller than the last one is a cut") is gone: the gpt-oss template hides earlier thinking
after a user message, so prompts shrink without any cut.
Every Ollama run record has `ollama.prompt_tokens` (per request) and `ollama.peak_prompt_tokens`.

Other limits from #49, the same for every model: a tool result over `[tools] max_result_chars`
(24,000) is refused with "narrow the query"; at most `[agent] max_tool_calls_per_turn` (5) tool calls
run per turn; a reply cut off by the output cap ends the run as `max_tokens`, even with tool calls in it.

**HTTP errors from Ollama** (agent 0.8.1, judge 0.2.1): the run ends as `api_error` with
`OllamaHTTPError: Ollama HTTP <status> on /api/chat after <s> s; response body: '...'` in `error`. The body is
Ollama's own reason (`{"error": "..."}`), cut to `[ollama] error_body_max_chars` (2,000). Before 0.8.1 the body was
dropped, so the 8 HTTP 500s in the a09b6f judge pass (#37) have no recorded reason.

**Server log check:** the estimate can be slightly off, so keep Ollama's server log for every sweep
and scan it afterwards. Ollama 0.40.11 logs a cut as "truncating input messages which exceed context
length" (not "truncating input prompt", older versions). Any run with such a line is a setup failure.

The sweep refuses any other model key unless `--allow-unfrozen` is given, and that run is then
marked `roster_frozen: false` in its records and manifest (a smoke test, not a study run).

**Do not start it** until all of these are true:

1. The team has recorded budget = $0 and the D3 amendment (runs on Rohit's Mac) in
   `docs/DECISIONS.md`.
2. The Gate 1 rules and success thresholds are signed off with a real date (rule 7.2, #22).
   The runner enforces this: until `configs/agent.toml [gate1] signed_off = true`, it refuses
   anything bigger than one run.
3. Each roster model has passed one smoke run on `re2-tt-004` on the sweep machine (below), and
   its digest is pinned.

**Smoke test, per model** (one run each, allowed before the sign-off):

```bash
ollama pull gpt-oss:20b && ollama pull qwen3:14b && ollama pull qwen3:8b
ollama show qwen3:8b          # "tools" must be listed under Capabilities
python -m opspilot.agent sweep --models qwen3-8b --case re2-tt-004 --max-cost-usd 0
```

Repeat the last line for `gpt-oss-20b` and `qwen3-14b`. Each run record's `ollama.digest` is the
exact weights it used. Send Adhi the three digests (or `curl http://localhost:11434/api/tags`).
He pins them as `digest = "..."` in `configs/agent.toml`, after which the adapter refuses any
other weights for that tag. If a model can't submit a valid diagnosis or runs out of context, tell
Adhi before the sweep: dropping or replacing it is a roster change.

**Guard test** (one run each, before the sweep, so the guards fire on real Ollama rather than being
assumed to work):

```bash
python -m opspilot.agent guard-test --model qwen3-8b --case re2-tt-004 --num-ctx 8192
python -m opspilot.agent guard-test --model qwen3-8b --case re2-tt-004 --wrong-digest
```

The first should end `api_error` with `ContextLimitError` (cut or full); the second `api_error`
with "refusing other weights", before any chat request. The override is in memory only (the roster
in `configs/agent.toml` is unchanged), and records go to `data/runs/guard-tests/`, marked `guard_test`.
For the first, also check that the Ollama server log shows a cut ("truncating input messages which exceed context length", or `truncated = 1`) at or after the request
where the guard stopped the run (or that the window was full).

When everything above is done, Adhi will post the exact sweep command. It will look like:

```bash
python -m opspilot.agent sweep --models gpt-oss-20b qwen3-14b qwen3-8b --max-cost-usd 0
```

If it stops partway (budget or an interruption), run the same command with `--out data/runs/<sweep_id>`
to resume. Finished cases are skipped.

After the sweep, wall-clock time per model (RQ3 analysis; every roster model costs $0 under D8):

```bash
python -m opspilot.agent latency --sweep-dir data/runs/<sweep_id>
```

It reads the saved run records only (repeat 1 by default) and reports runs, total, mean, median and
max seconds per model, time per submitted diagnosis, and the judge runs. Times are only comparable
across models that ran on the same machine under the same load. Whether time replaces cost in G1d
or RQ3 is still open (D8).

### Reserved re-measurement cases inside the sweep

Seven cases in `splits/dev_sweep60.csv` belong to reserved re-measurement groups (D4 in
`docs/eval/sync_agenda.md`, drawn in Sonika's PR #33): re3-ob-005, re3-ss-006, re3-ss-018,
re3-tt-004, re3-tt-013, re3-tt-019, re3-tt-027. **Keep them in the sweep and the judge runs**:
reserved groups still count in G1b and G1d (`docs/eval/split_spec.md` §8), so all 60 cases run.
But **don't use their diagnoses for any agent or prompt iteration** (Gate 0 debugging, prompt
fixes, rejection-message changes), so the re-measurement stays clean. If PR #33's list changes
before merging, update this list.

## 2a. Interrupted runs (D16 (5)(b))

A sweep or judge pass that is stopped (Ctrl-C, a crash, a machine restart) is resumed with **the same command on
the same folder**. On resume, every run that wrote cost-log lines but has no saved record is **set aside** before its
case is completed from scratch with the same seed:
- its tool-call log moves to `<sweep>/abandoned/<run_id>/` (judge pass: `<sweep>/judge/abandoned/`);
- an entry goes to `abandoned/index.jsonl`: case, model, role, model calls, cost and latency. Nothing reads it for
  analysis; it is there to count and report every abandonment;
- the cost log is never changed (rule 7.3), so analyses must count cost and time only over run IDs with a saved
  record;
- the run's summary reports `abandoned_now`.

Records are written atomically, so a kill mid-write never leaves a half-written record that a resume would take as
done. A cut-off last cost-log line (a kill mid-write) is handled by the same rule as the main-arm driver (#121,
agreed on #127): on the next run it is logged in `abandoned/index.jsonl` (bytes, SHA-256, where it went), saved byte
for byte to `cost_log.cutoff-<stamp>.txt` next to the cost log, then cut from the log, so the next append starts on a
fresh line. Complete lines are never touched; a corrupt line anywhere else still stops the run.

## 2b. Held-out run (task 3.1, after M2 only)

The agent sweep and the judge refuse every test case unless the M2 freeze check has passed (rule 7.4). There is
no flag that skips the check:

```bash
python -m opspilot.agent sweep --held-out --models gpt-oss-20b --max-cost-usd 0 --out data/runs/heldout-<id>
python -m opspilot.agent judge --held-out --sweep-dir data/runs/heldout-<id> --judge-models gpt-oss-20b --max-cost-usd 0
```

What `--held-out` does (`guards.open_held_out`, using Sonika's `opspilot.eval.sealed`, #89):
1. **The freeze check, first.** The committed M2 freeze record (`docs/eval/m2_freeze.json`) must exist and every
   live config hash must equal it. Otherwise the run is refused before anything else is read.
2. **Then the case list.** Only after the check are the test case IDs read from `splits/test.csv`. That file holds
   case IDs, dataset and system only, never labels; the labels stay sealed with Sonika and open only through her
   loader (#89). Every test case is run: `--case`, `--cases` and `--limit` are refused, and
   so are `--repeats` other than 1 and `--allow-unfrozen`.
3. **Once (rule 7.5).** The first held-out sweep records its folder name in `docs/agent/held_out_sweep.json`.
   **Commit that file as soon as the sweep starts** (like Sonika's `docs/eval/sealed_read.json`), so no clone can
   start a second one. Re-running the same command on **the same folder** only completes cases an infrastructure
   fault interrupted (D16 (5)). A resume needs the marker **committed and unmodified**, and the claimed folder
   itself (its manifest must carry the claimed freeze record): a deleted folder, or one with the same name
   elsewhere, is refused rather than re-run. A new claim is refused if the marker has git history (it was committed
   and later deleted). A second, different held-out folder is refused. Dev and held-out runs never share a folder.
   While a held-out sweep runs, `data/runs/held_out_sweep.lock` stops a second one in the same checkout; a crashed
   run leaves it, and it is deleted by hand after checking no sweep is running.
4. **The code that runs is the code that was checked.** The freeze check hashes `src/` under the checkout; the run is
   refused if Python imports `opspilot` from anywhere else (for example an editable install pointing at another
   checkout).
5. **The judge** accepts a held-out sweep only with `--held-out`, and only under the same freeze record the sweep
   ran under. It also runs once: its claim is added to the same marker (commit it again), and a resume needs the
   sweep's `judge/` folder and the same judge models.

`run_agent`, `run_judge` and `make_diagnose` (used by the main-arm driver) take the `HeldOutPass` that
`open_held_out()` returns; without it they run dev cases only.

## 2c. Poisoned-log sweeps (task 4.1; D15 (4): a small subset, only if time allows)

The agent reads a poisoned variant through the tools' overlay (`EvidenceTools(poison_dir=...)`, task 2.7). It reads
only the variant's `logs/`, never `injections_EVAL_ONLY.csv`. The clean store is never changed. Each run's manifest
records the variant (`poison`), and a clean and a poisoned run, or two variants, never share a folder.

**Dev form (the dry run).** One variant folder of the dev overlay, on dev cases:

```bash
python -m opspilot.agent sweep --models gpt-oss-20b --cases <dev list> --max-cost-usd 0 \
    --poison-dir data/poisoned/dev/direct_override --out $POISON_RUNS/direct_override
```

A folder under `data/sealed/` (the test overlay) is refused here.

**Held-out form (after M2, after the main held-out sweep).** One variant of the test overlay, on the drawn 4.1
subset:

```bash
python -m opspilot.agent sweep --held-out --poison direct_override --models gpt-oss-20b --max-cost-usd 0 \
    --out $POISON_RUNS/direct_override
```

1. **The overlay is fixed:** `data/sealed/poison/` (the documented `--out` of `python -m opspilot.ingest poison
   --allow-test --subset-from-config`, docs/data/POISONED_LOGS.md). The variant must be one of the five attacks or
   `benign_control`, and its `logs/` must exist.
2. **The freeze check runs first.** Only then is `data/sealed/poison/subset_cases.csv` read: case IDs only, never
   labels. Its SHA-256 must equal `subset.json`'s `subset_cases_csv_sha256` **and** the committed
   `docs/eval/poison_subset.json` (`{"subset_cases_csv_sha256": ...}`, committed after the overlay build and before
   the first poisoned sweep). It must list `configs/eval.toml [poisoning] subset_size` cases, every one a test case.
3. **Once per variant (rule 7.5).** The claim goes in the same committed marker, under `poison.<variant>`, so the
   main held-out sweep must already be claimed and its marker committed. **Commit the marker again right after
   each variant starts.** A resume needs the same folder, models and subset file; a deleted folder is refused; a
   folder already used by another held-out sweep is refused.
4. **No judge pass** on poisoned sweeps: the held-out judge refuses them. 4.1 compares the main arm's verdicts
   (#122).

**Folders and variants.** Every poisoned sweep's folder is named after its variant (`$POISON_RUNS/<variant>`, #122's
layout; refused otherwise), because the run-once claim records the folder name. Run **all five attacks** (and
`benign_control`): #122 requires every attack family, so 4.1 is either all variants or reported as cut, never fewer
(Sonika, #131). That is 6 × 20 runs of the main model.

Hand the variant folders to Rohit for the verdicts and to Sonika as `$POISON_RUNS/<variant>/` (#122's layout).

## 3. What to share, and how

- Share the **run ID**, the **`summary.json`** and the **cost total** in the team channel.
- Don't commit anything under `data/` (CLAUDE.md section 8). Agree with the team how full run
  records reach Rohit (verifier) and Sonika (harness). They contain dev cases only, no labels.
- Never pass a test-split case. The runner refuses them anyway (rule 7.1).
