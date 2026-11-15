# BARO-agreement filter (task 1.6): plan

**Owner:** Rohit. **Written:** 2026-11-09, on branch `rohit/baro-filter` (from `origin/dev` at `06089c1`).
**Status (2026-11-10): BUILT for one case, on `rohit/baro-filter-impl`.** The answers to Q7 below
are still a **DRAFT pending team confirmation**, proposed by Rohit on 2026-11-09. Nothing here is
decided until the team confirms it. Every choice is in `configs/verifier.toml` (`[baro]`,
`[baro.valid_services]`, `[service_aliases]`), so the team can change any of them with no code
change. See §0 for what was built and where it departs from the rest of this page.

## 0. What was built (2026-11-10)

| Piece | Where |
|---|---|
| Settings (all PROVISIONAL, each with its source) | `configs/verifier.toml [baro]`, `[baro.valid_services]`, `[service_aliases]` |
| BARO ranking for one case (§3), saved ranking (§6), ranker output in Sonika's format | `src/opspilot/verifier/baro.py` |
| `baro_agreement` check and the `baro_filter` verdict record (§5) | `src/opspilot/verifier/baro_filter.py` |
| CLI, one case per call | `python -m opspilot.verifier baro --case <dev case> [--run <agent run> \| --diagnosis <file> --run-id .. --model-id ..] [--eval-config <Sonika's eval.toml>]` |
| Tests | `tests/test_baro_filter.py` |
| Dependency | `pyproject.toml` extra `baro` (`RCAEval==1.12.0`, `scikit-learn`, `requests`, `tqdm`) |

**Run on `re2-tt-004` only** (dev; rule V4: nothing multi-case until D4 is signed off and Sonika's
`load_reserved_case_ids()` is on dev). The CLI takes exactly one `--case`, and `run_baro` refuses a
list. Outputs go to `data/baro/<config_sha256[:12]>/` (git-ignored). With the hand-made fixtures:
BARO's top-1 valid service is `ts-order-service` (`ts-order-service_diskio`, score ≈ 535,239),
so `re2-tt-004.correct.json` → `pass` / `accept` and `re2-tt-004.wrong_service.json`
(`ts-route-service`, BARO rank 22) → `fail` / `reject`. These come from hand-made diagnoses, not agent
output. 287 columns ranked, 600 + 600 window rows, 68 services, all 68 valid. A second run gives
identical output apart from `produced_at`. About 1.2 s end to end, including imports.

**Where the build departs from the rest of this page:**

- **Valid services: Sonika's D-7 rule, pinned (not five hard-coded names).** §1 (a) and §5 say
  "remove `ts, front, session, queue, loadgenerator`". The build uses D-7 (Sonika, provisional,
  pending Pavani and team sign-off): **valid services = the case's rows in the store's
  `valid_services` view (store v1.3.0: `cases.services` restricted to entities observed as a pod,
  log source or span service in the system), minus `loadgenerator` for RE2 cases.** Since
  RANKER_VERSION 0.5.0 (2026-11-13), paired with the agent (#28) and the harness (#34); before, it was
  `cases.services` (store v1.1.0) minus the same exclude. A case with no view rows is refused. In
  `configs/verifier.toml`: `[baro.valid_services]` with `source = "valid_services"` and
  `exclude = { RE2 = ["loadgenerator"], RE3 = [] }`. It is a **pinned copy** of Sonika's
  `configs/eval.toml [valid_services]` rule, using the same pattern as the D-6b alias check: our config
  hash covers it, and the wrapper **refuses to run if the copy differs from her file**. Her helper
  (`opspilot.eval.config` / `services.valid_services_by_case`) isn't on dev, so the wrapper **reads
  `configs/eval.toml` directly** for now. Her file isn't on dev either, so until it lands the
  wrapper refuses unless given `--eval-config <copy of hers>`. **Switch to her helper once it is on
  dev.** No deny list: an earlier draft of this build also removed the five names. **`ranked` must
  equal the valid services exactly**, and `to_ranker_output` raises otherwise. The filter's top-1
  is the first BARO service among them (rank 1 of the ranker output). On `re2-tt-004` the 68 valid
  services equal what her `valid_services_by_case()` returns (`sonika/harness` `f032123`).
- **Ranker output in Sonika's format, unscored services as `score: null`.** Her
  `schemas/ranker_output.v1.json` (`sonika/week1` `1f5d2e3`, last changed `9aa4707`, PR #4, not on
  dev) requires every valid service in `ranked`, with unscored ones last in name order, and
  `additionalProperties: false` leaves no room for a separate list. A separate `unscored` list with
  `ranked` holding scored services only was discussed with Sonika; it is an **open point for her**.
  Switching would change only `to_ranker_output`, because the saved ranking keeps everything.
  The real output passes both of her schema versions and her `ranker_rows` adapter (checked from a
  read-only export of `sonika/harness`; her code isn't imported here).
- **No golden test against the raw zip.** §7 step 6 planned one. Finding the case's folder needs
  `ingest.catalog.load_catalog()`, which parses every folder name in the zip, test cases included,
  and folder names encode the root cause (CLAUDE.md rule 7.1). The equality was checked once on
  2026-11-09 (§3); the store-backed test checks the same numbers instead.
- **Scores rounded before the tie-break; tie groups.** BARO's scores are rounded to
  `[baro].score_significant_digits` (**10, provisional**, Rohit 2026-11-10) before the sort. Scores
  that differ only by float rounding (12 such pairs on `re2-tt-004`, e.g. `5.000000000001261` vs
  `4.999999999999685`) then tie and sort by name, so their order doesn't depend on the
  numpy/sklearn build. The rounded score is used everywhere (ranking, ties, top-1, ranker output);
  the raw score is kept as `score_raw` in the saved column ranking. With rounding, `re2-tt-004` has
  **13** tie groups (largest: 24 columns at 1.0); without it, 7 exact-equal groups. §3 below says
  10, which matches neither count; I haven't found what the 2026-11-09 count used. Limit: two scores
  on either side of a rounding boundary can still round apart. The top-1 is unaffected
  (`ts-order-service`, ≈ 535,238.7391).
- **Ranker-output `run_id`:** `{ranker}-{variant or "main"}-{case_id}-{config_sha256[:12]}`, built by
  `ranker_run_id()` from the record's own `ranker` and `variant` fields (not a hard-coded `baro`).
  So `baro` and `baro_multisource`, or the main version and the `baro_onset` variant (task 3.3), never
  share a run_id for the same case and config. `RANKER_VERSION` 0.4.0.
- **Non-submitted runs** get no record (`record_from_agent_run` refuses them). How the harness
  counts them is still open for Sonika.
- **Evidence IDs** are looked up when the ranking is made, not by the check: each service's peak
  reading in its best column (`peak_evidence_id`, null when that reading was a forward-filled gap).

What the plans say about the filter is collected in [verifier_interfaces.md §5](verifier_interfaces.md#5-definitions-from-the-plans):
it is a Must-tier arm (PP §2), compared against OpsPilot in the core question (PP §1), built in
task 1.6, piloted on 30 cases in task 1.7, and feeds Gate 1 rule G1a. The plans do not define
"agreement" or where BARO comes from (Q7). This page answers both in draft and plans the build.

---

## 1. Q7: DRAFT answers (pending team confirmation)

| Part | DRAFT answer | Basis |
|---|---|---|
| (a) What "agreement" means | BARO's **top-1 service** equals the diagnosis's `root_cause.service` (exact string match), after removing the network-only entities from BARO's ranking | Rohit's proposal, 2026-11-09. Network-only entities from docs/data/STORE_SCHEMA.md (I10) |
| (b) Which BARO | **Single-source BARO on `simple_metrics` (KIND `K`).** Multi-source BARO is a **separate arm** (PP §2 lists "BARO, multi-source BARO" separately), not the filter | Rohit's proposal; store marks `simple_metrics` "Used by BARO" (`src/opspilot/ingest/schema.py`) |
| (c) Which implementation | **`RCAEval.e2e.baro.baro` from the RCAEval package on PyPI, pinned to 1.12.0.** It runs offline on our store with no paid calls (checked, section 2) | Inspected and run 2026-11-09 (section 2) |

Sub-questions this raised (also for the team, all DRAFT):

| # | Question | Draft |
|---|---|---|
| Q7d | Database containers (`ts-order-mongo`, `ts-food-mysql`, ...) are separate entities in `simple_metrics`. RCAEval's own scorer folds only a `-db` suffix (`RCAEval/benchmark/scoring.py: to_service`), not `-mongo`/`-mysql`. If BARO's top-1 is `ts-order-mongo` and the diagnosis says `ts-order-service`, is that agreement? | **No folding**: exact match. None of the 144 dev labels has a DB container as root cause (`labels/dev_labels.csv`), but BARO could still rank one first |
| Q7e | The diagnosis names a network-only entity (e.g. `ts`). Diagnosis v1 allows it, since `ts` is in `cases.services` | `fail`: it can never equal a filtered BARO top-1 |
| Q7f | Two or more **different services** tie on BARO's top score | `abstain` (top-1 ambiguous). Doesn't happen on `re2-tt-004` |
| Q7g | BARO time window | RCAEval's standard window: inject time ± 10 min (`STANDARD_LENGTH = 20` minutes in `RCAEval/agent/export.py`; applied in `RCAEval/agent/toolkit.py: standard_metrics`). Goes in `configs/verifier.toml` with that source |
| Q7h | BARO is given the inject time (`cases.alert_ts`, I6), the same time the agent gets in its alert. The package's `baro()` has **no change-point detection**: it splits normal/anomalous at the time it is given | Accept as is for the filter. **Consequence for task 3.3 ("BARO-onset ablation for check 2"):** this BARO produces no onset, so the ablation needs another onset source. Raise with the team (ties to Q2) |

---

## 2. Where BARO comes from (checked 2026-11-09)

**Source.** `RCAEval` on PyPI, version 1.12.0 (latest on 2026-11-09), MIT licence, copyright Luan
Pham. `RCAEval/e2e/baro.py` defines:

- `baro(data, inject_time, dataset, ...)`: **single-source BARO.** Splits rows at `inject_time`,
  drops constant columns in each half (only when `dataset` is not `None`), fits sklearn's
  `RobustScaler` on each column's normal half, and scores the column as the **max robust z-score in
  the anomalous half**. Returns `{"node_names", "ranks", "scores"}`: every column ranked, with its
  score.
- `mmbaro(...)`: multi-source BARO (metrics + `logts` + `tracets_err` + `tracets_lat`). Returns
  `ranks` only, no scores. **For the multi-source arm, not the filter.**

**Offline, free.** `baro()` uses numpy, pandas and scikit-learn only. Importing it pulls in
`RCAEval/utility/__init__.py`, which imports `requests` and `tqdm`, but nothing calls the network.
Verified: the probe ran with `socket.connect`, `getaddrinfo` and `create_connection` patched to
raise, and finished normally.

**Dependencies.** The wheel's base install declares **no** dependencies (all are in extras such as
`default`, which pulls torch). So installing it means adding by hand: `RCAEval==1.12.0`,
`scikit-learn`, plus `requests` and `tqdm` (imported at import time). Probe used scikit-learn
1.9.1, numpy 2.5.4, pandas 3.1.1 on Python 3.14.6. **`pyproject.toml` is shared: flag it in the PR**
(as with `pydantic`). Proposal: an optional extra `opspilot[baro]`, so the base install stays light.

**Alternative (not recommended).** Copy the ~40 lines of `baro()` into `src/opspilot/verifier/`
with the MIT notice. Avoids four dependencies, but then "BARO" is our copy and could drift from what
the RCAEval paper evaluated. The standalone BARO and multi-source BARO arms want the canonical code
too, so one pinned package serves all three.

---

## 3. How to feed it one case from the store

The store keeps `simple_metrics` in long form (`ts, entity, metric, value`), split from RCAEval's
wide CSV columns `<entity>_<metric>` at the first `_` (`src/opspilot/ingest/pipeline.py:
_metrics_long`). BARO wants that wide frame back, plus a numeric `time` column in Unix seconds.

Steps (mirroring what RCAEval does before calling a method, `RCAEval/agent/toolkit.py: metrics,
standard_metrics`):

1. Read `cases.alert_ts` → `inject = int(alert_ts.timestamp())`.
2. `select epoch(ts)::BIGINT as time, entity || '_' || metric as col, value from simple_metrics where case_id = ?`
   and pivot to wide (index `time`, one column per `col`), sorted by time.
3. Drop columns ending `_latency-50`; replace ±inf with NaN; forward-fill, then fill 0; rename
   `_latency-90` → `_latency`.
4. Keep the standard window: the last 600 rows before `inject` and the first 600 at or after it
   (Q7g).
5. Call `baro(df, inject, dataset="<re2-tt|re2-ob|...>")`. **`dataset` must not be `None`**:
   otherwise constant columns are kept and the `time` column itself gets ranked. Its value has no
   other effect in `baro()`.
6. **Re-sort the result by (score descending, column name ascending).** See "Tie order" below.
7. Service ranking: map each column to its entity (the part before the first `_`), keep the first
   occurrence. Keep the **unfiltered** ranking. Network-only entities are removed only when
   computing agreement (section 5), so the saved output stays complete.

Do **not** use RCAEval's `rca` wrapper (`RCAEval/e2e/__init__.py`): when a method fails it quietly
returns the unranked column order. We call `baro()` directly and turn failures into `abstain`.

**Checked against the raw data.** On `re2-tt-004`, BARO on our store and BARO on that case's raw
`simple_metrics.csv` read straight from the zip give the same inject
time, the same 372 columns and 1,441 rows, the same 287 ranked columns and **identical scores (max
difference 0.0)**.

**Tie order.** The column order differed from rank 135 onward. Cause: Python's `sorted` is
stable, so tied scores keep the input column order, which differs between the raw CSV and our pivot.
`re2-tt-004` has 10 tied-score groups (the build finds 13 after rounding to 10 significant digits; see §0) (the largest has 24 columns at score 1.0). After step 6's
tie-break, the two rankings are identical. Step 6 makes the ranking independent of column order,
which replay (PP §8) needs.

**Dev only.** BARO uses no labels, but CLAUDE.md §7 rule 1 forbids running anything on the test
split before M2. The BARO step refuses any case not in `splits/dev.csv`, the same fail-closed
allowlist the agent runner uses.

---

## 4. How long it takes

Measured 2026-11-09 on Rohit's machine, `re2-tt-004` (Train Ticket, 68 entities, 343 input columns,
1,200 window rows), three runs:

| Step | Time |
|---|---|
| Import (numpy, pandas, sklearn, RCAEval) | 0.82–0.83 s, once per process |
| Load from DuckDB + pivot | 0.10–0.11 s |
| Prepare + `baro()` | 0.059–0.061 s |

So **about 0.2 s per case** after a one-time import. That's one Train Ticket case only; OB and SS
weren't measured, since only `re2-tt-004` is ingested here. Even at 10× slower, all 144 dev cases
take under 5 minutes. BARO is free: no API calls, nothing for the cost log. Ingestion, not BARO, is
the bottleneck (critical path, CLAUDE.md §5).

**BARO runs once per case, not once per diagnosis.** It doesn't read the diagnosis, so one saved
ranking serves every model, attempt and arm on that case (section 6).

---

## 5. Mapping to a `baro_agreement` check result

Against verdict record **v1.0.0** (on dev, PR #2, [VERDICT_RECORD.md](VERDICT_RECORD.md)). A
`baro_filter` record holds exactly one check, `baro_agreement` (validator rule 6).

Let `top1` = the first service in BARO's service ranking after removing `ts, front, session, queue,
loadgenerator`. **As built (§0):** the first service in BARO's ranking that is a valid service of the
case (`[baro.valid_services]`), i.e. rank 1 of the ranker output.

| Situation | `status` | `verdict` (DRAFT) | `missing_evidence` |
|---|---|---|---|
| `top1 == root_cause.service` | `pass` | `accept` | `[]` |
| `top1 != root_cause.service` (incl. Q7d, Q7e) | `fail` | `reject` | `[]` |
| No `simple_metrics` rows for the case | `abstain` | `not_sure` | `["simple_metrics (K) for <case_id>"]` |
| No rows on one side of the inject time in the window, or `baro()` raises | `abstain` | `not_sure` | `["simple_metrics (K) before/after alert_ts for <case_id>"]` |
| Nothing ranked after removing network-only entities | `abstain` | `not_sure` | `["BARO ranking with a real service for <case_id>"]` |
| Two or more different services tie on the top score (Q7f) | `abstain` | `not_sure` | `[]` (ambiguous, nothing missing) |

The status → verdict mapping follows the draft router convention in
[check_definitions_draft.md](check_definitions_draft.md) (any fail → reject, all pass → accept,
else not sure). With a single check it's unambiguous, but Q8 is still formally open, and the schema
doesn't enforce the mapping.

Other fields:

| Field | Value |
|---|---|
| `arm` | `baro_filter` |
| `variant` | `null` |
| `diagnosis` | `run_id`, `attempt`, `model_id` from the agent run record. Only `status == "submitted"` runs have a diagnosis. **Open (for Sonika):** whether a non-submitted run gets no record or the harness counts it some other way |
| `reason` | e.g. `"BARO top-1 service ts-order-service (column ts-order-service_diskio, score 535238.74); diagnosis root_cause.service ts-order-service"` |
| `evidence_ids_used` | **DRAFT:** the `K` evidence ID of the peak reading (the max-z row) of BARO's top column, plus the same for the diagnosed service's best column when that's a different service. Found by looking up `(entity, metric, ts)` in `simple_metrics`; `_latency` maps back to `latency-90`. Small, replayable, and in the case (rule 2). Listing every `K` row BARO read (~500k) isn't practical |
| `score` | v1.1.0 (on dev, PR #3): the pass count, so 1 for pass, 0 otherwise |
| `router` | v1.1.0: `{"action": "final", "feedback": null}`. The filter has no retry loop |
| `versions` | `current_versions(diagnosis_schema_version)`. See below for the BARO version |

**BARO's version in the record.** The verdict record has no field for the RCAEval version or the
window. Proposal, with no schema change: put them in `configs/verifier.toml [baro]`, so they're
covered by `verifier_config_sha256`, and have the BARO step **refuse to run** if the installed
`RCAEval` version differs from the config. Draft keys (all with source comments, per CLAUDE.md
rule 0.3): `implementation = "RCAEval.e2e.baro.baro"`, `rcaeval_version = "1.12.0"`,
`window_minutes = 20` (RCAEval `STANDARD_LENGTH`), `network_only_entities` (STORE_SCHEMA, I10),
`tie_break = "score_desc_column_asc"`. No tuned thresholds: the filter has none.

**Example (not a result, one dev case; confirmed by the build, §0).** On `re2-tt-004`, BARO's top-1 is `ts-order-service`
(column `ts-order-service_diskio`, score ≈ 535,239; next is `ts-contacts-service_latency` at
≈ 95.5). No network-only entity is in this case's `simple_metrics` at all. The hand-made fixture
`re2-tt-004.correct.json` would `pass` and `re2-tt-004.wrong_service.json` (`ts-route-service`)
would `fail`.

---

## 6. Save the full ranking per case (for Sonika's format)

Sonika will define a format for BARO's ranked output in her harness, and Rohit produces it (PR #2
review, item 6). Her format isn't available yet, so the BARO step writes **one complete,
format-neutral file per case**. A small adapter writes her format from it later, with no BARO re-run.

**Where:** `data/baro/<config_sha256[:12]>/<case_id>.json` (local, git-ignored, like `data/runs/`).
The config-hash folder keeps rankings from different BARO settings apart.

**Contents (draft):**

| Field | What |
|---|---|
| `case_id`, `dataset`, `system` | From `cases` |
| `implementation` | `{"package": "RCAEval", "version": "1.12.0", "function": "RCAEval.e2e.baro.baro"}` |
| `input` | `table: "simple_metrics"`, `inject_ts` (ISO UTC) and `inject_unix`, `window_start`/`window_end`, `n_rows_normal`, `n_rows_anomalous`, `n_columns_in`, `n_columns_ranked`, `dropped_columns` (constant / `latency-50`) |
| `column_ranking` | **Every** ranked column: `[{rank, column, entity, metric, score}]`, in tie-broken order. Scores as floats; any non-finite score stored as `null` with a flag |
| `service_ranking` | **Every** entity: `[{rank, service, best_column, score, network_only}]`. Unfiltered; `network_only` marks the I10 entities |
| `ties` | Groups of columns sharing a score, so the tie-break is visible |
| `status` | `ok` or `abstain` with a reason (section 5) |
| `versions` | `verifier_version`, `verifier_config_sha256`, `store_schema_version` |
| `produced_at` | UTC; excluded from replay comparisons, as in verdict records |

The `baro_agreement` check reads this file; it never calls BARO itself. So:
- the filter, the standalone **BARO arm** (scored on AC@1/AC@3 from `service_ranking`) and Sonika's
  format all come from the same ranking;
- replay (task 2.4) can recompute the ranking from the store and compare it with the saved file,
  ignoring `produced_at`.

For reference only: RCAEval's own predictions format is JSON lines
`{"case_id": ..., "ranks": [...]}` (`RCAEval/agent/export.py: ANSWER_FORMAT`). Sonika's format may
differ; we wait for hers.

---

## 7. Build plan (task 1.6; built 2026-11-10 with provisional Q7 answers, see §0)

1. `pyproject.toml`: optional extra `baro = ["RCAEval==1.12.0", "scikit-learn", "requests", "tqdm"]`
   (shared file: flag in the PR). CI installs the extra.
2. `configs/verifier.toml [baro]`: the keys in section 5, each with its source.
3. `src/opspilot/verifier/baro.py`: `load_simple_metrics_wide(con, case_id)`,
   `run_baro(case_id) -> BaroRanking` (dev allowlist, version check, steps 1–7 of section 3),
   `save_ranking(...)` / `load_ranking(...)`.
4. `src/opspilot/verifier/baro_filter.py`: `baro_agreement(diagnosis, ranking) -> CheckResult` and
   `baro_filter_record(run_record, ranking) -> VerdictRecord`, validated with
   `validate_verdict_record`.
5. CLI: `python -m opspilot.verifier baro --cases splits/dev.csv` (rankings) and
   `... baro-filter --runs data/runs/<sweep_id>` (verdict records).
6. Tests (no store needed in CI): a tiny synthetic wide frame **for unit tests only**, which isn't
   a benchmark stand-in (D1 concerns datasets): tie-break, network-only removal, every abstain path,
   the dev allowlist, the version check, the record validating, and the hand-made `re2-tt-004`
   fixtures giving pass/fail. With a local store: a golden test that store-fed BARO matches the
   raw zip CSV for `re2-tt-004` (skips when either is missing).
7. Pilot (task 1.7): run it on 30 dev cases once the sweep diagnoses exist (D3, Pavani's machine).
   The G1a comparison needs the checks 1–3 prototype too.

## 8. Not in this task, but found while planning

- **Multi-source BARO arm: its inputs are in the store since v1.1.0** (`b0a13c9`). `mmbaro` reads
  `logts.csv`, `tracets_lat.csv` and `tracets_err.csv` besides `simple_metrics.csv`. Store v1.1.0
  ingests them (`log_template_counts`, `trace_op_series`, plus `simple_metrics_columns` for the
  header order), and on `re2-tt-004` the store rebuilds all four inputs exactly (checked 2026-11-10;
  [mmbaro_inputs.md](mmbaro_inputs.md) §4). RE3 has none of the three series files (D-1 there).
- **BARO-onset ablation (task 3.3)** can't take an onset from this BARO (Q7h).
- **Local setup:** in Rohit's `.venv` (Python 3.14), `import opspilot` fails because macOS has set
  the `hidden` flag on `.venv/lib/python3.14/site-packages/__editable__.opspilot-0.0.1.pth`, and
  Python 3.14 skips hidden `.pth` files. Workaround: `PYTHONPATH=src`. Fix:
  `chflags nohidden .venv/lib/python3.14/site-packages/__editable__.opspilot-0.0.1.pth`.
