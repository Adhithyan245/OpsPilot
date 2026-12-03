# Multi-source BARO (`mmbaro`): what it reads, and what the store needs

**Author:** Rohit (verifier workstream, producer of the BARO ranker output). **For:** Pavani (store),
Sonika (ranker format, arms). **Date:** 2026-11-09, updated 2026-11-10 for store v1.1.0.
**Status:** findings from reading the code plus a one-case inspection. Pavani implemented the tables
from §4 in **store v1.1.0** (`b0a13c9`, on dev). I re-ingested re2-tt-004 with that code: the store
rebuilds all four `mmbaro` inputs exactly (§4).

Multi-source BARO is a Must-tier arm (CLAUDE.md §2; sync agenda item 43 on `sonika/week1`).

## 0. Short answers

| # | Question | Answer |
|---|---|---|
| 1 | Which raw files does `mmbaro` read? | `simple_metrics.csv` (as the metric input: RE2/RE3 have no `data.csv`), `logts.csv`, `tracets_err.csv`, `tracets_lat.csv` and `inject_time.txt`. It does **not** read `metrics.csv`, `logs.csv`, `traces.csv` or `cluster_info.json`. |
| 2 | Columns, units, resolution, preprocessing | §2. Metrics: 1-s wide table, `<service>_<indicator>`. Logs and traces: 15-s epoch-aligned bins of counts, `<service>_<template id>` and `<service>_<operation>`. RCAEval windows them to ±10 min around the inject time, samples the metrics every 15th second, fills NaNs and drops constant columns. |
| 3 | Do the files exist for all systems? | **RE2: yes**, except that Sock Shop has no trace files. **RE3: none of the 90 cases has `logts.csv`, `tracets_err.csv` or `tracets_lat.csv`**, in any system. Our zips are byte-identical to RCAEval's Zenodo release, so this is the public data. On RE2 Sock Shop `mmbaro` runs on metrics and logs only. On RE3, RCAEval's `main.py` crashes (it reads `logts.csv` without a fallback). §3. |
| 4 | Store tables | **Done in store v1.1.0:** `log_template_counts` (kind `G`, from `logts.csv`), `trace_op_series` (kind `O`, from both `tracets_*` files), `simple_metrics_columns` (raw column order) and the `cases.has_log_series` / `has_trace_series` flags. Metrics come from the existing `simple_metrics` table. For re2-tt-004 all four inputs rebuild exactly. §4. |
| 5 | Mapping to Sonika's ranker format | `mmbaro` returns only `{"ranks": [column names]}`. Map each name to a service with RCAEval's own rule and keep the first occurrence. Rank-only output can't mark the services `mmbaro` never ranked, so I recommend a wrapper that keeps the scores (§5, option A). |

Decisions needed from the team are in §6.

## 1. Sources and method

- **Code:** RCAEval **1.12.0**, wheel `rcaeval-1.12.0-py3-none-any.whl` from PyPI. It was downloaded and
  unpacked into a scratch folder and is **not installed in the project**. `mmbaro` lives in
  `RCAEval/e2e/baro.py`. The data loading that feeds it is in `main.py`, which is **not in the
  wheel**. I read it from GitHub at tag `1.12.0` (commit `90b63a4`, `phamquiluan/RCAEval`), where
  `RCAEval/e2e/baro.py` is byte-identical to the wheel's copy. Line numbers below refer to these files.
- **Data, one case only: `re2-tt-004`** (dev, Train Ticket). Its raw files were copied from
  `~/Downloads/RE2-TT.zip` into a scratch folder through Pavani's catalog
  (`opspilot.ingest.catalog.load_catalog`), and compared with the store built from the same zip.
- **Other cases:** for question 3 I read **only the zip directories** (file names and sizes) and
  counted them per dataset and system. No file contents and no folder names were read or printed
  (folder names encode the answer).
- **Zip provenance:** all six zips match the Zenodo record `14590730` that RCAEval downloads from, by
  size, and for RE2-TT, RE3-OB, RE3-SS and RE3-TT also by MD5 (checked 2026-11-09).
- **Store v1.1.0 check (2026-11-10):** re2-tt-004 re-ingested with the code on dev
  (`ingest --case-id re2-tt-004`), then each new table pivoted back to wide and compared with the
  raw file from the zip (§4).
- **Not done:** I did **not run** `mmbaro`. Running the downloaded package was blocked in my session,
  so everything about its behaviour comes from reading the code. §7 lists what needs a run to confirm.

## 2. What `mmbaro` reads, and how RCAEval prepares it

`mmbaro(data, inject_time, dataset, ...)` (`baro.py:180`) is `mmnsigma` with
`scaler_function=RobustScaler` (`baro.py:73-177`). `data` is a dict with keys `metric`, `logts`,
`tracets_err` and `tracets_lat`, built by `main.py` `process()` (`main.py:216-332`). Defaults:
`--length 20` (minutes) and `--tdelta 0`.

**Inject time.** `inject_time.txt`: one integer, Unix seconds (`main.py:259-260`). For re2-tt-004 it
is `1705985281` (2024-01-23 04:48:01 UTC). It equals the store's `alerts.alert_ts` exactly.

**The `dataset` argument matters.** `mmnsigma` uses the trace series only if `dataset` is one of
`mm-ob`, `mm-tt`, `re2-ob`, `re2-tt`, `re3-ob` or `re3-tt` (`baro.py:65-70`). `preprocess` drops
constant columns and converts memory **only if `dataset` is not None** (`time_series.py:99-115`). A
wrapper must pass the RCAEval dataset name (e.g. `re2-tt`), or traces are silently ignored.

### 2.1 Metric input: `simple_metrics.csv`

`main.py` takes `**/data.csv` and falls back to `**/simple_metrics.csv` (`main.py:154-156`). **No RE2
or RE3 case has a `data.csv`** (§3), so the metric input is always `simple_metrics.csv`. Not
`metrics.csv`.

| Property | re2-tt-004 |
|---|---|
| Shape | 1,441 rows × 372 columns (`time` + 371) |
| `time` | int64, Unix seconds, **1-s steps** (1,440 steps of exactly 1 s), 04:36:01 to 05:00:01 UTC. Not aligned to 15 s |
| Columns | `<service>_<indicator>`. Indicators in this case: `cpu` 68, `mem` 68, `socket` 68, `diskio` 67, `workload` 28, `latency-50` 28, `latency-90` 28, `error` 16 |
| Services | 68 prefixes, all of them in this case's `valid_services` (also 68), including the `*-mongo` and `*-mysql` containers |
| Values | float64/int64; 2,414 empty (NaN) cells, no inf; 48 constant columns |
| Units | **Not documented in the RCAEval code I read.** The only unit-dependent step is `convert_mem_mb` dividing `*_mem` by 1e6. That suggests bytes, but I can't confirm it from the code. Other units don't affect the score: RobustScaler cancels any rescaling unless a column's IQR is zero (then the scale is 1; scikit-learn `_data.py:1743`) |

Preparation, in order:
1. Drop a repeated `time.1` header; **drop every `*_latency-50` column** (`main.py:241-245`).
2. Only if the path contains `mm-tt` or `torai-TT` (it doesn't for `data/RE2/RE2-TT/...`): keep only
   `ts-*` columns (`main.py:247-250`).
3. inf → NaN, then **forward-fill, then fill the remaining NaNs with 0** (`main.py:253-257`).
4. **Window:** the last 600 rows before `inject_time` plus the first 600 rows at or after it
   (`main.py:262-263`; `length*60//2`).
5. Rename `*_latency-90` → `*_latency` (`main.py:279-285`).
6. In `mmnsigma`: **take every 15th row** of the window (`iloc[::15]`, `baro.py:88`). This samples; it
   does not average. That leaves 40 points before and 40 at or after the inject time.
7. Split at `inject_time`. **On each half separately:** drop `time`, drop constant columns, divide
   `*_mem` by 1e6 (`preprocess`, `time_series.py:99-115`). Keep only columns present in both halves
   (`baro.py:91-97`). A column that is flat before the inject time and moves after it is therefore
   **dropped**.

### 2.2 `logts.csv`: log-template counts

| Property | re2-tt-004 |
|---|---|
| Shape | 97 rows × 310 columns (`time` + 309) |
| `time` | int64, Unix seconds, **15-s bins aligned to the epoch** (`time % 15 == 0`), 04:36:00 to 05:00:00 UTC. The value is the **bin start** |
| Columns | `<container>_<cluster id>`, e.g. `ts-auth-service_1`. The suffix after the last `_` is always an integer. 309 columns over 20 services (`ts-consign-service` alone has 109). `cluster_info.json` maps each id to `{"template", "container"}`, but `mmbaro` doesn't read it |
| Values | int64 counts, 0 to 550; no NaN; no constant column over the whole file |
| Unit | Number of log lines of that template from that container in that 15-s bin. RCAEval's converter says so (`convert/derive.py:1-7`), and the integer values agree |

Preparation: **window** = the last 40 bins before `inject_time` plus the first 40 at or after it
(`main.py:312-315`; `length*4//2`). Drop constant columns over the window (`baro.py:100`), then split.
**No NaN fill** for `logts` in `main.py` or `mmnsigma`. RCAEval's agent toolkit does fill (`ffill`,
then 0), but `mmbaro` doesn't. re2-tt-004 has no NaNs, so it makes no difference there.

Bin boundary: `inject_time % 15 = 1` for re2-tt-004, so the bin labelled `1705985280` counts as
**before** the inject time even though 14 of its 15 seconds come after it. The store must keep
RCAEval's bin labels exactly, or the before/after split moves.

### 2.3 `tracets_err.csv` and `tracets_lat.csv`: per-operation trace series

The two files have the same layout and the same columns.

| Property | re2-tt-004 |
|---|---|
| Shape | 97 rows × 158 columns (`time` + 157), each file |
| `time` | Same 15-s epoch-aligned bins as `logts.csv` (bin start) |
| Columns | `<service>_<operation>`, e.g. `ts-auth-service_POST-users-login`, `ts-auth-service_UserRepository.findByUsername`. 27 services. The service is the text before the **first** `_` |
| Values | float64/int64. 300 NaN cells, in rows 0–3 and 93–96 (the file's edges, outside the ±40-bin window for this case), in 104 columns |
| `tracets_lat` unit | Count of "slow" spans in the bin. The converter defines slow as longer than mean + 3 sd of that operation's spans that ended before the failure. Values are integers 0–105 |
| `tracets_err` unit | For re2-tt-004, **every value is 0 or NaN.** The converter's docstring says the **released** files "summed status codes instead of counting error spans" (`derive.py:16-21`), so the unit may be a sum of status codes, not a count. This case can't confirm either |

Preparation (`baro.py:105-119`, `main.py:317-325`): the same ±40-bin window, then **forward-fill,
then fill with 0**, then drop constant columns over the window. For `tracets_err` only, the **last
2 bins before the inject time are left out of the baseline** (`[:-2]`, `baro.py:149`).

Consequence for re2-tt-004: after the fill, every `tracets_err` column is constant 0, so **trace errors
contribute nothing** for this case.

### 2.4 Scoring (all four sources)

For every surviving column (`baro.py:122-166`), `RobustScaler` is fit on the before-inject values
(median, 25–75 IQR; a zero IQR becomes 1). The score is the **maximum** scaled value after the inject
time. All columns from all sources go into one list, appended in this order: metrics, logs, trace
errors, trace latency. The list is sorted by score descending with Python's stable `sorted`, so **ties
keep that order and the raw column order**. Only the names are returned: `{"ranks": [...]}`
(`baro.py:168-177`). No scores, no `node_names`.

## 3. Which files exist, per system

Counts from the zip directories (all cases, names and sizes only):

| Dataset | Cases | `simple_metrics.csv` | `data.csv` | `logts.csv` | `tracets_err.csv` | `tracets_lat.csv` | `traces.csv` | `logs.csv` |
|---|---|---|---|---|---|---|---|---|
| RE2-OB | 90 | 90 | 0 | 90 | 90 | 90 | 90 | 90 |
| RE2-SS | 90 | 90 | 0 | 90 | **0** | **0** | 0 | 90 |
| RE2-TT | 90 | 90 | 0 | 90 | 90 | 90 | 90 | 90 |
| RE3-OB | 30 | 30 | 0 | **0** | **0** | **0** | 30 | 30 |
| RE3-SS | 30 | 30 | 0 | **0** | **0** | **0** | 13, all 116 bytes (header only) | 30 |
| RE3-TT | 30 | 30 | 0 | **0** | **0** | **0** | 30 | 30 |

(Inspecting the contents of these files for other cases, e.g. for empty `tracets_err`, wasn't done.)

**Sock Shop, RE2.** No trace files. `main.py` catches the `FileNotFoundError` and passes empty
frames (`main.py:305-309`). `mmnsigma` also skips traces because `re2-ss` isn't in its list
(`baro.py:70`). So on RE2-SS `mmbaro` ranks **metrics plus log templates**. This is RCAEval's
intended behaviour, not an error.

**All of RE3.** No `logts.csv`, `tracets_err.csv` or `tracets_lat.csv` in any system. `main.py` reads
`logts.csv` without a `try` (`main.py:301`), so `--method mmbaro --dataset re3-*` raises
`FileNotFoundError` on the first case. The read comes before the method's `try` block, so nothing
catches it and the whole run stops. So **RCAEval 1.12.0
cannot run `mmbaro` on RE3 from the published files**, even though its README says the RE2/RE3
datasets "include the required" files. The options (§6, D-1) are a team decision. The store can't fix
this by ingesting files that don't exist.

## 4. Store tables (store v1.1.0)

Pavani added these in store v1.1.0 (`b0a13c9`), based on the suggestion in the first version of this
doc. The column-by-column definitions are in `docs/data/STORE_SCHEMA.md`; this section only says what
`mmbaro` needs from them and what I checked.

| `mmbaro` input | Store source | Kind |
|---|---|---|
| `simple_metrics.csv` | `simple_metrics` (values, unchanged from v1.0.0) + `simple_metrics_columns` (raw column order) | `K` |
| `logts.csv` | `log_template_counts`: dense, zeros kept, `column_name` + `col_order`, `count` tagged `untrusted`, `source = rcaeval_released` | `G` |
| `tracets_err.csv`, `tracets_lat.csv` | `trace_op_series`: `series` = `err` / `lat`, dense, `value` NULL where the raw cell is empty | `O` |
| `inject_time.txt` | `alerts.alert_ts` | `A` |
| which series exist | `cases.has_log_series` (RE2 only), `cases.has_trace_series` (RE2 OB and TT only) | — |

**Check on re2-tt-004** (2026-11-10, store v1.1.0, re-ingested; compared with the raw files from the
zip):

| Table | Rows | Result |
|---|---|---|
| `simple_metrics` | 532,197 | Pivots back to `simple_metrics.csv` exactly (all values, NaN pattern, 1,441 timestamps) |
| `simple_metrics_columns` | 371 | `col_order` = the raw header order exactly |
| `log_template_counts` | 29,973 | Pivots back to `logts.csv` exactly: same columns in the same order, values and bin times. `service` + `_` + `template_key` = `column_name` on every row |
| `trace_op_series` | 30,458 | Each `series` pivots back to its file exactly, NaN cells included. For this TT case `service` equals the raw prefix on every row |
| `cases` | 1 | `has_log_series` and `has_trace_series` true; `schema_version` 1.1.0 |

So a wrapper can build `mmbaro`'s `data` dict from the store alone, and doesn't need the zips.

**Two differences from my suggestion, both fine:**
- **`trace_op_series.service` applies the `configs/ingest.toml` service aliases** (RE2-OB:
  `frontendservice` → `frontend`); `column_name` stays raw. `mmbaro`'s `ranks` contain the raw names,
  so RCAEval's own rule (§5 step 1) would map them to `frontendservice`, which isn't in `services`.
  **Decided (D-6):** the wrapper maps trace columns through `trace_op_series.service` (§5 step 3).

  **D-6 follow-ups (Sonika's questions, 2026-11-10).**

  1. **The trace alias never produces `front`** (checked by reading Pavani's ingest code on dev
     `79c45c3`; no other cases queried). The only alias is `configs/ingest.toml`
     `[systems.service_aliases]` `OB = { frontendservice = "frontend" }`, loaded as
     `opspilot.ingest.config.SERVICE_ALIASES`. It is applied in exactly two places, both per system
     (`SERVICE_ALIASES.get(system, {})`, so SS and TT get no mapping at all):
     `pipeline._ingest_spans` (span `service`) and `pipeline._trace_series` (`trace_op_series.service`).
     Both use pandas `Series.replace(dict)`, which replaces whole values only, not substrings. Nothing
     maps to `front`. SS's `front` is a `network_group` entity from **metrics** column names (pod name
     cut at the first hyphen, `[entities]` in `configs/ingest.toml`), and metrics, logs and log series
     get no alias. In `trace_op_series` the service is the column name before the first `_`, so
     a `front` there would need a raw trace column starting `front_`; SS's frontend is `front-end`
     (`entry_service`), but I haven't seen SS trace files, so their column names aren't checked. Caveat: this holds for the committed
     `configs/ingest.toml`; `OPSPILOT_INGEST_CONFIG` can point ingestion at another file.
  2. **Versioning rule for the wrapper (not built yet):**
     - `versions.ranker_version` in the ranker output (`schemas/ranker_output.v1.json`, now in
       Sonika's PR #14, `sonika/harness`) **must change whenever the alias rule changes**: the mapping itself, or how
       trace columns are matched to services.
     - **The alias mapping the wrapper uses goes in `configs/verifier.toml`**, so
       `versions.config_sha256` (the same hash as the verdict records' `verifier_config_sha256`)
       covers it. Not added yet; it goes in with the wrapper.
     - **Decided 2026-11-10 (Rohit): option (b).** D-6 as decided takes the service from
       `trace_op_series.service`, where the store has already applied **`configs/ingest.toml`'s**
       alias. The options were (a) the wrapper applies a `verifier.toml` mapping to the raw
       `column_name` itself, which would change how D-6 works, or (b) D-6 stays as it is. We chose
       (b):
       - **D-6 is unchanged.** The wrapper still maps trace columns through
         `trace_op_series.service`, so the store's alias is what produces the mapping.
       - **The `configs/verifier.toml` copy pins the alias into our config hash.** It's a copy of
         `ingest.toml`'s `[systems.service_aliases]` (today `OB = { frontendservice = "frontend" }`),
         so the ranker output's `config_sha256` and the verdict records' `verifier_config_sha256`
         change whenever it changes. The table name is chosen when the wrapper is built.
       - **The wrapper refuses to run if the copy differs from `ingest.toml`'s** (what
         `opspilot.ingest.config.SERVICE_ALIASES` loads), and doesn't write a ranker record. A changed
         alias means updating both files, bumping `ranker_version`, and regenerating the fixture
         hashes (`python -m opspilot.verifier.fixture_hashes`, PR #8).
       - **Limit:** the check compares the two config files, not the store. A store built with an
         older `ingest.toml` isn't caught by it: I found nothing in the store schema, the
         pipeline or `store_fingerprint.json` that records which alias table ingestion used.
       - Nothing is built yet: no `verifier.toml` table, no wrapper.
- Template text (`cluster_info.json`) is not stored. `mmbaro` doesn't need it.

**Poisoned variant (task 2.7) heads-up.** The released `logts.csv` was computed before any poisoning,
so a poisoned-log overlay won't change it. On poisoned cases `mmbaro` would then be immune by
construction. That decision (rebuild the counts for poisoned variants or not) belongs to Pavani and
Sonika (4.1).

**Reserved dev groups (D4).** Ingestion is Pavani's and isn't a verifier run, so rule V4 doesn't stop
it. The wrapper that runs `mmbaro` over many cases waits for Sonika's `load_reserved_case_ids()`
(HANDOFF V4).

## 5. Mapping `mmbaro`'s output to `schemas/ranker_output.v1.json`

The format is in Sonika's PR #14 (`sonika/harness`; PR #4 on `sonika/week1` is closed), not on dev yet; this follows its §10 rules. `mmbaro` returns
`{"ranks": [name, ...]}`: column names from all four sources, most anomalous first.

Steps common to both options:
1. **Name → service** with RCAEval's own rule, `to_service`: the text before the first `_`, with
   `-db` removed (`RCAEval/benchmark/scoring.py:17-20`). This works for all three name shapes
   (`ts-x_cpu`, `ts-x_12`, `ts-x_POST-...`). For TT, no name contains `-db`, and the `*-mongo` and
   `*-mysql` containers stay separate services, which matches `valid_services` for re2-tt-004. For SS,
   `carts-db`-style containers would **fold into their service**. Whether that matches SS's
   `valid_services` is unchecked (only re2-tt-004 inspected) and links to Q7d in
   `baro_filter_plan.md`.
2. **Deduplicate, keeping the first occurrence** (as RCAEval's `service_ranks` does). That gives the
   service order.
3. **Keep only `valid_services`.** Drop and count any other entity. Since store v1.1.0, `ts`, `front`,
   `session`, `queue` (and `loadgenerator` in RE3) are no longer in `cases.services`, so membership
   in `cases.services` removes them without a name list. Two caveats from STORE_SCHEMA.md "Known data
   quirks": `loadgenerator` **stays** in `services` for RE2 (it is a real pod there), and a few other
   non-service entities stay too (`frontend-external`, `istio-init`, ...). Both are a
   `valid_services` question for Sonika (D-7, now settled provisionally: see the D-7 row in §6). None of
   these appear in re2-tt-004's inputs.
   **Trace columns (decided, D-6):** step 1 does not apply to them. Match each trace name in `ranks`
   on `trace_op_series.column_name` (the raw name), then take the service from
   `trace_op_series.service`, which has the `configs/ingest.toml` alias applied (RE2-OB:
   `frontendservice` → `frontend`). Otherwise the frontend's trace evidence would be dropped as an
   unknown service. Metric and log columns still use step 1.
   **OB health and `traceservice` columns:** the OB trace series also contain columns whose service
   is `health` or `traceservice`. Per Pavani, neither is ever in `cases.services` (0 of 90 RE2-OB
   cases), so this step drops them like any other non-service entity. (Her count; I've only
   inspected re2-tt-004, so I haven't seen these columns myself.)
4. `implementation = {package: "RCAEval", version: "1.12.0", function: "RCAEval.e2e.baro.mmbaro"}`,
   `ranker = "baro_multisource"`, `onset_ts = null`. `mmbaro` has no "no anomaly" outcome, so
   `status` is `ok` or `error` (an exception, or missing inputs).

The problem: the format requires `ranked` to hold **exactly** `valid_services`. Services with no
surviving column (every column dropped as constant, §2.1 step 7) are absent from `ranks`.

- **Option B, rank-only** (what the schema allows today): all scores null, position = rank. Absent
  services have to be appended somewhere, and in rank-only mode **a position always counts**, so an
  appended service can be scored as a hit at AC@3. There is no way to say "`mmbaro` didn't rank this".
  This would need a rule from Sonika.
- **Option A, keep the scores (my recommendation):** our wrapper computes each column's score with the
  same steps as `mmnsigma` (§2.1–2.4). It **checks per case that sorting those scores gives exactly
  upstream `mmbaro`'s `ranks`**, and writes `status = error` if not. A service's score is its first
  (best) column's score, which is Sonika's "best column's score" rule. Then the record is an ordinary
  scored ranking: scored services sorted by score and then name, with unranked `valid_services` at the
  end as `score: null`, never a hit. This fits schema 1.0.0 unchanged, and gives the arm a
  risk–coverage curve, which a rank-only ranking can't have (metrics.md §5).

  Caveats: (a) the scores mix scales across sources, as `mmbaro` itself does. (b) Within an exact tie,
  the stored order (by name) differs from upstream's insertion order. The harness's tie-aware credit
  makes that irrelevant for AC@k, but to reproduce the upstream order in the check, the wrapper needs
  the raw column order. Store v1.1.0 has it for all three sources (`col_order`,
  `simple_metrics_columns`).

## 6. Decisions (open and decided)

| ID | Question | Who |
|---|---|---|
| D-1 | **RE3 has no multi-source series.** Options: (a) run `mmbaro` on RE2 only, and report RE3 as not covered; (b) give every RE3 case `status = error` (counts as 0 under metrics.md §10); (c) build RE3's series with `rcaeval-convert derive`. Its docstring lists four ways it differs from the released files, so RE2 and RE3 inputs would then come from different generators; (d) run `mmbaro` on RE3 with metrics only, which `main.py` can't do, so it needs our wrapper. None is my call alone; it changes what the arm measures | Sonika (arms, metrics), Pavani (data), with the team |
| D-2 | Option A (scored, verified against upstream) or option B (rank-only) for `baro_multisource` (§5) | Rohit proposes A; Sonika owns the format |
| D-3 | Fold `-db` containers into their service as RCAEval does, or not (SS); same question as Q7d | Rohit with Sonika (`valid_services`) |
| D-4 | Poisoned variants: rebuild `logts` for them or not (§4) | Pavani and Sonika |
| D-5 | ~~Accept, change or reject the tables in §4~~ **Done:** store v1.1.0 (kinds `G`, `O`) | Pavani |
| D-6 | **Decided 2026-11-10** (Pavani confirmed Rohit's proposal): match trace names in `ranks` on `trace_op_series.column_name` (raw), then map to the service through `trace_op_series.service` (alias applied: `frontendservice` → `frontend`). This departs from RCAEval's own scoring, which would treat `frontendservice` as a separate, invalid service (§5 step 3). Follow-ups (§4, "D-6 follow-ups"): the alias never maps to `front` (from the ingest code); `ranker_version` changes with any alias-rule change; the wrapper's alias mapping goes in `configs/verifier.toml`. **Option (b), decided 2026-11-10 (Rohit):** D-6 unchanged, the `verifier.toml` copy only pins the alias into our config hash, and the wrapper refuses to run if it differs from `ingest.toml`'s | Rohit, Pavani |
| D-7 | **Proposed by Sonika (PR #14, `sonika/harness`), pending Pavani and team sign-off:** valid services come from the store, `cases.services` (store v1.1.0 already leaves out `network_group` entities), minus the D-7 key in `configs/eval.toml` `[valid_services] exclude` (`RE2 = ["loadgenerator"]`, `RE3 = []`). The ranker schema's five-name deny list is **dropped**; the schema checks only for a non-empty name, and the harness checks `ranked` against `valid_services` exactly. Still open (her sync agenda item 50): `frontend-external`, `istio-init` and the cross-system containers | Sonika |

## 7. Not verified

- `mmbaro` was **not run**. The run order, the score-keeping copy's agreement with upstream and the
  exact column survivors after preprocessing need a run on re2-tt-004 (single case, no paid calls).
- Units of `simple_metrics` indicators and of `tracets_err` (count vs. status-code sum) aren't confirmed.
- Only re2-tt-004's file **contents** were inspected. Column patterns, NaN layout and the empty
  `tracets_err` may differ in other cases and systems (OB and SS contents not seen).
- That RCAEval's paper numbers for multi-source BARO used these exact files is an inference from the
  converter's docstring, not checked.
