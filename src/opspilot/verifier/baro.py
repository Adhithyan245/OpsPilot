"""Single-source BARO ranking for one case (task 1.6, owner Rohit).

Plan: docs/verifier/baro_filter_plan.md. Every choice comes from configs/verifier.toml [baro],
[baro.valid_services] and [service_aliases]; all are PROVISIONAL (Q7 draft answers).

What it does, for ONE dev case:
1. reads the case's `simple_metrics` (kind K) from the evidence store and pivots it back to
   RCAEval's wide frame (one column per `<entity>_<metric>`, plus `time` in Unix seconds);
2. prepares it as RCAEval does before calling a method, keeps the standard window around the
   inject time (`cases.alert_ts`) and calls RCAEval's own `baro()` directly;
3. re-sorts the result by (score descending, column name ascending), so the ranking does not
   depend on column order (replay);
4. derives the service ranking (each entity's best column) and saves one complete,
   format-neutral ranking file. The BARO-agreement check (baro_filter.py) and the ranker output
   in Sonika's format (`to_ranker_output`) are both built from that file, never from a re-run.

Single case only. Multi-case runs wait for the D4 sign-off and Sonika's `load_reserved_case_ids()`
on dev (rule V4, docs/verifier/HANDOFF_verifier.md). Dev cases only (CLAUDE.md rule 7.1): the
agent's fail-closed dev allowlist is reused. BARO uses no labels and makes no paid calls.
"""
from __future__ import annotations

import json
import math
import tomllib
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .record import CONFIG_PATH, PROJECT_ROOT, config_hash, utc_now

# Version of this wrapper (the code that prepares BARO's input and writes the ranking and the
# ranker output). Not RCAEval's version, which is in the config. Bump on any behaviour change.
RANKER_VERSION = "0.6.1"   # 0.2.0: pinned D-7 valid services; 0.3.0: scores rounded before the sort;
                           # 0.4.0: ranker output run_id = {ranker}-{variant or "main"}-{case_id}-{hash12}
                           # 0.5.0: valid services = the store's valid_services view (v1.3.0) minus the
                           #        D-7 exclude (was cases.services minus it); paired with #28 and #34.
                           #        service_ranking's not_a_service = not a valid service (view or exclude)
                           # 0.6.0: the baro_onset variant (task 3.3, D9 (d)): onset from onset.py via
                           #        baro_onset.py instead of alert_ts. The main arm's output is unchanged
                           #        apart from this version string.
                           # 0.6.1: baro_onset case onset = earliest CLEAN symptom onset (a cut-off signal is
                           #        skipped, not an error); revised on PR #60 before 3.3 ran. Main arm unchanged.
RANKING_FORMAT_VERSION = "0.1.0"   # the format-neutral ranking file (plan §6)
RANKER_OUTPUT_SCHEMA_VERSION = "1.0.0"   # Sonika's schemas/ranker_output.v1.json (on dev, PR #14)
DEFAULT_OUT_ROOT = PROJECT_ROOT / "data" / "baro"
# Sonika's evaluation config (D-7 valid-services rule), on dev since PR #14. Read directly here; her
# helper opspilot.eval.config.EvalConfig.valid_services_exclusions is also on dev (switching to it is
# a separate change).
EVAL_CONFIG_PATH = PROJECT_ROOT / "configs" / "eval.toml"

# The values the code implements. Anything else in the config stops the run (fail closed).
_IMPLEMENTED = {
    "source_table": {"simple_metrics"},
    "package": {"RCAEval"},
    "implementation": {"RCAEval.e2e.baro.baro"},
    "inject_time_source": {"cases.alert_ts"},
    "tie_break": {"score_desc_name_asc"},
    "agreement_rule": {"top1_exact"},
    "top1_scope": {"valid_services"},
    "fold_db_containers": {False},
    "top_tie": {"abstain"},
}
# The store's `valid_services` view (v1.3.0, Pavani's PR #20), as the agent (#28) and the harness (#34) use.
_VALID_SERVICES_SOURCES = {"valid_services"}
_VERDICTS = {"accept", "reject", "not_sure"}


class BaroConfigError(ValueError):
    """configs/verifier.toml [baro] is missing a key, has an unimplemented value, or one of its
    pinned copies differs from the original (alias: configs/ingest.toml, D-6b; valid services:
    configs/eval.toml, D-7)."""


class BaroEnvironmentError(RuntimeError):
    """The installed RCAEval does not match the config, or the store does not match the code."""


@dataclass(frozen=True)
class BaroConfig:
    source_table: str
    package: str
    rcaeval_version: str
    implementation: str
    window_minutes: int
    inject_time_source: str
    drop_column_suffixes: tuple[str, ...]
    rename_substrings: tuple[tuple[str, str], ...]
    tie_break: str
    score_significant_digits: int
    agreement_rule: str
    top1_scope: str
    fold_db_containers: bool
    top_tie: str
    verdict_map: tuple[tuple[str, str], ...]
    valid_services_source: str
    exclude: tuple[tuple[str, tuple[str, ...]], ...]
    service_aliases: tuple[tuple[str, tuple[tuple[str, str], ...]], ...]
    config_sha256: str

    @property
    def half_rows(self) -> int:
        return self.window_minutes * 60 // 2

    def verdict_for(self, status: str) -> str:
        return dict(self.verdict_map)[status]

    def excluded_for(self, dataset: str) -> frozenset[str]:
        ex = dict(self.exclude)
        if dataset not in ex:
            raise BaroConfigError(f"[baro.valid_services] exclude has no entry for dataset {dataset!r}")
        return frozenset(ex[dataset])

    @property
    def implementation_block(self) -> dict[str, str]:
        return {"package": self.package, "version": self.rcaeval_version, "function": self.implementation}


def _normalise_exclude(table) -> dict[str, list[str]] | None:
    if not isinstance(table, dict):
        return None
    out = {}
    for k, v in table.items():
        if not (isinstance(v, list) and all(isinstance(n, str) and n for n in v)):
            return None
        out[k] = sorted(v)
    return out


def eval_valid_services_exclude(eval_config_path: Path = EVAL_CONFIG_PATH) -> dict[str, list[str]]:
    """Sonika's `[valid_services] exclude` from configs/eval.toml, read directly.
    Her helper (opspilot.eval.config.EvalConfig.valid_services_exclusions) is on dev too; switching to
    it is a separate change."""
    p = Path(eval_config_path)
    if not p.is_file():
        raise BaroConfigError(
            f"{p} not found. The BARO wrapper checks its [baro.valid_services] copy against Sonika's "
            "configs/eval.toml [valid_services] (D-7); refusing to run without it. Pass --eval-config "
            "<path> to use a different copy.")
    with open(p, "rb") as fh:
        doc = tomllib.load(fh)
    ex = _normalise_exclude((doc.get("valid_services") or {}).get("exclude"))
    if ex is None:
        raise BaroConfigError(f"{p}: [valid_services] exclude is missing or not a table of name lists")
    return ex


def load_baro_config(path: Path = CONFIG_PATH, *, ingest_aliases: dict | None = None,
                     eval_config_path: Path = EVAL_CONFIG_PATH,
                     eval_exclude: dict | None = None) -> BaroConfig:
    """Read and check the BARO settings. Two pinned copies are compared with their originals and
    the load refuses if either differs: `[service_aliases]` with what ingestion loads
    (opspilot.ingest.config.SERVICE_ALIASES; D-6b), and `[baro.valid_services] exclude` with
    Sonika's configs/eval.toml `[valid_services] exclude` (D-7). `eval_exclude` overrides reading
    eval.toml (tests only)."""
    with open(path, "rb") as fh:
        doc = tomllib.load(fh)
    b = doc.get("baro")
    if not isinstance(b, dict):
        raise BaroConfigError(f"{path}: missing [baro] table")
    errs: list[str] = []
    need = ["source_table", "package", "rcaeval_version", "implementation", "window_minutes",
            "inject_time_source", "drop_column_suffixes", "rename_substrings", "tie_break",
            "score_significant_digits",
            "agreement_rule", "top1_scope", "fold_db_containers", "top_tie", "verdict_map",
            "valid_services"]
    if missing := [k for k in need if k not in b]:
        raise BaroConfigError(f"{path}: [baro] is missing {missing}")
    for key, allowed in _IMPLEMENTED.items():
        if b[key] not in allowed or type(b[key]) is not type(next(iter(allowed))):
            errs.append(f"[baro].{key} = {b[key]!r} is not implemented (implemented: {sorted(map(str, allowed))})")
    wm = b["window_minutes"]
    if not (isinstance(wm, int) and not isinstance(wm, bool) and wm > 0 and wm % 2 == 0):
        errs.append(f"[baro].window_minutes must be a positive even integer, got {wm!r}")
    sd = b["score_significant_digits"]
    if not (isinstance(sd, int) and not isinstance(sd, bool) and 1 <= sd <= 17):
        errs.append(f"[baro].score_significant_digits must be an integer from 1 to 17, got {sd!r}")
    vm = b["verdict_map"]
    if not (isinstance(vm, dict) and set(vm) == {"pass", "fail", "abstain"} and set(vm.values()) <= _VERDICTS):
        errs.append(f"[baro].verdict_map must map pass/fail/abstain to {sorted(_VERDICTS)}, got {vm!r}")
    elif vm["fail"] == "accept":
        errs.append("[baro].verdict_map: a failed agreement can never be accepted")
    vs = b["valid_services"]
    if not (isinstance(vs, dict) and _normalise_exclude(vs.get("exclude")) is not None):
        errs.append("[baro.valid_services] needs `exclude` (a table of dataset -> list of names)")
    elif set(vs) != {"source", "exclude"}:
        errs.append(f"[baro.valid_services] must have exactly `source` and `exclude`, got {sorted(vs)}")
    elif vs["source"] not in _VALID_SERVICES_SOURCES:
        errs.append(f"[baro.valid_services] source = {vs['source']!r} is not implemented "
                    f"(implemented: {sorted(_VALID_SERVICES_SOURCES)})")
    if not isinstance(b["drop_column_suffixes"], list) or not isinstance(b["rename_substrings"], dict):
        errs.append("[baro].drop_column_suffixes must be a list and rename_substrings a table")
    aliases = doc.get("service_aliases")
    if not isinstance(aliases, dict):
        errs.append(f"{path}: missing [service_aliases] (copy of configs/ingest.toml, D-6b)")
    if errs:
        raise BaroConfigError(f"{path}: " + "; ".join(errs))

    if ingest_aliases is None:
        from opspilot.ingest import config as ingest_config
        ingest_aliases = ingest_config.SERVICE_ALIASES
    if {k: dict(v) for k, v in aliases.items()} != {k: dict(v) for k, v in ingest_aliases.items()}:
        raise BaroConfigError(
            f"{path}: [service_aliases] {aliases!r} differs from configs/ingest.toml "
            f"[systems.service_aliases] {ingest_aliases!r}. Update both files together and bump "
            f"RANKER_VERSION (decision D-6b); refusing to run.")
    theirs = eval_exclude if eval_exclude is not None else eval_valid_services_exclude(eval_config_path)
    if _normalise_exclude(vs["exclude"]) != _normalise_exclude(theirs):
        raise BaroConfigError(
            f"{path}: [baro.valid_services] exclude {vs['exclude']!r} differs from Sonika's configs/eval.toml "
            f"[valid_services] exclude {theirs!r}. Update both together and bump RANKER_VERSION "
            f"(decision D-7); refusing to run.")

    return BaroConfig(
        source_table=b["source_table"], package=b["package"], rcaeval_version=b["rcaeval_version"],
        implementation=b["implementation"], window_minutes=wm, inject_time_source=b["inject_time_source"],
        drop_column_suffixes=tuple(b["drop_column_suffixes"]),
        rename_substrings=tuple(sorted(b["rename_substrings"].items())),
        tie_break=b["tie_break"], score_significant_digits=sd, agreement_rule=b["agreement_rule"], top1_scope=b["top1_scope"],
        fold_db_containers=b["fold_db_containers"], top_tie=b["top_tie"],
        verdict_map=tuple(sorted(vm.items())),
        valid_services_source=vs["source"],
        exclude=tuple(sorted((k, tuple(v)) for k, v in vs["exclude"].items())),
        service_aliases=tuple(sorted((k, tuple(sorted(v.items()))) for k, v in aliases.items())),
        config_sha256=config_hash(path),
    )


def check_rcaeval_version(cfg: BaroConfig) -> None:
    try:
        installed = metadata.version(cfg.package)
    except metadata.PackageNotFoundError as e:
        raise BaroEnvironmentError(
            f"{cfg.package} is not installed; install the extra: pip install -e \".[baro]\"") from e
    if installed != cfg.rcaeval_version:
        raise BaroEnvironmentError(f"installed {cfg.package} {installed} differs from configs/verifier.toml "
                                   f"rcaeval_version {cfg.rcaeval_version}; refusing to run.")


def _baro_function():
    from RCAEval.e2e.baro import baro  # imported late: optional extra, ~0.8 s
    return baro


# ---------------------------------------------------------------- pure steps (unit-tested)


def split_column(col: str) -> tuple[str, str]:
    """`<entity>_<metric>` split at the first `_`, as ingestion splits it."""
    entity, _, metric = col.partition("_")
    return entity, metric


def prepare_frame(wide: pd.DataFrame, cfg: BaroConfig) -> tuple[pd.DataFrame, list[str]]:
    """RCAEval/agent/toolkit.py `metrics`: drop suffix columns, +-inf -> NaN, ffill, fill 0,
    rename substrings. `wide` has a numeric `time` column. Returns (frame, dropped columns)."""
    dropped = sorted(c for c in wide.columns if c != "time" and c.endswith(cfg.drop_column_suffixes))
    df = wide.drop(columns=dropped).sort_values("time", kind="stable").reset_index(drop=True)
    df = df.replace([np.inf, -np.inf], np.nan).ffill().fillna(0)

    def rename(c: str) -> str:
        for old, new in cfg.rename_substrings:
            c = c.replace(old, new)
        return c
    df = df.rename(columns=rename)
    return df, dropped


def window(df: pd.DataFrame, inject_unix: int, cfg: BaroConfig) -> tuple[pd.DataFrame, int, int]:
    """RCAEval standard_metrics: last half_rows before inject, first half_rows at or after it."""
    before = df[df["time"] < inject_unix].tail(cfg.half_rows)
    after = df[df["time"] >= inject_unix].head(cfg.half_rows)
    return pd.concat([before, after], ignore_index=True), len(before), len(after)


def _finite(x: Any) -> float | None:
    return float(x) if x is not None and math.isfinite(float(x)) else None


def round_sig(x: float, digits: int) -> float:
    """`x` rounded to `digits` significant digits (decimal, via repr formatting)."""
    return float(f"{x:.{digits}g}")


def sort_columns(scores: dict[str, float], digits: int) -> list[dict]:
    """Tie-break 'score_desc_name_asc' on scores rounded to `digits` significant digits, so scores
    that differ only by float rounding tie and sort by name. `score` is the rounded score;
    `score_raw` is BARO's own. Non-finite scores sort last, by name, stored as null."""
    finite = sorted(((c, round_sig(float(s), digits), float(s)) for c, s in scores.items()
                     if _finite(s) is not None), key=lambda t: (-t[1], t[0]))
    other = sorted(c for c, s in scores.items() if _finite(s) is None)
    out = []
    for i, (c, s, raw) in enumerate([*finite, *((c, None, None) for c in other)], start=1):
        entity, metric = split_column(c)
        out.append({"rank": i, "column": c, "entity": entity, "metric": metric, "score": s,
                    "score_raw": raw, "nonfinite": s is None})
    return out


def tie_groups(column_ranking: list[dict]) -> list[dict]:
    groups: dict[float, list[str]] = {}
    for r in column_ranking:
        if r["score"] is not None:
            groups.setdefault(r["score"], []).append(r["column"])
    return [{"score": s, "columns": cols} for s, cols in groups.items() if len(cols) > 1]


def service_ranking(column_ranking: list[dict], valid: frozenset[str]) -> list[dict]:
    """Every entity once, at its best (first) column. Unfiltered: `valid` (the case's valid services)
    only sets the flag. not_a_service = the entity is not a valid service: the D-7 exclude
    (loadgenerator in RE2) or missing from the store's valid_services view (e.g. frontend-external
    on Online Boutique). `ranked` and the filter's top-1 use valid_services, never this flag."""
    seen: dict[str, dict] = {}
    for r in column_ranking:
        if r["entity"] not in seen:
            seen[r["entity"]] = {"service": r["entity"], "best_column": r["column"], "score": r["score"],
                                 "peak_ts": r.get("peak_ts"), "peak_evidence_id": None,
                                 "not_a_service": r["entity"] not in valid}
    return [{"rank": i, **v} for i, v in enumerate(seen.values(), start=1)]


def valid_services(view_services: list[str], dataset: str, cfg: BaroConfig) -> list[str]:
    """D-7: the case's services in the store's `valid_services` view, minus [baro.valid_services]
    exclude[dataset] (the pinned copy of configs/eval.toml's; loadgenerator in RE2)."""
    return sorted(set(view_services) - cfg.excluded_for(dataset))


def rank_frame(wide: pd.DataFrame, inject_unix: int, baro_dataset: str, cfg: BaroConfig,
               baro_fn=None) -> dict:
    """Steps 3-6 of the plan on an already-pivoted frame. Returns the `input`, `column_ranking`,
    `ties`, `status` and `reason` parts of a ranking. Never raises for data problems: they become
    status 'abstain' with a reason and the missing evidence."""
    df, dropped = prepare_frame(wide, cfg)
    win, n_norm, n_anom = window(df, inject_unix, cfg)
    inp = {"n_rows_normal": n_norm, "n_rows_anomalous": n_anom,
           "n_columns_in": int(len(wide.columns) - 1), "dropped_columns": dropped,
           "window_start_unix": int(win["time"].min()) if len(win) else None,
           "window_end_unix": int(win["time"].max()) if len(win) else None}
    if n_norm == 0 or n_anom == 0:
        side = "before" if n_norm == 0 else "at or after"
        return {"input": inp, "column_ranking": [], "ties": [], "status": "abstain",
                "reason": f"no simple_metrics rows {side} the inject time in the window",
                "missing": "before/after"}
    try:
        out = (baro_fn or _baro_function())(win, inject_unix, dataset=baro_dataset)
    except Exception as e:   # noqa: BLE001 - any BARO failure is an abstain, with its reason
        return {"input": inp, "column_ranking": [], "ties": [], "status": "abstain",
                "reason": f"baro() raised {type(e).__name__}: {e}", "missing": "before/after"}
    scores = out["scores"]
    if "time" in scores:
        raise BaroEnvironmentError("baro() ranked the `time` column; `dataset` must not be None")
    ranking = sort_columns(scores, cfg.score_significant_digits)
    anom = win[win["time"] >= inject_unix]
    for r in ranking:   # the max robust z-score is at the max value (RobustScaler is increasing)
        col = anom[r["column"]]
        r["peak_ts_unix"] = int(anom["time"].iloc[int(np.argmax(col.to_numpy()))]) if len(col) else None
    inp["n_columns_ranked"] = len(ranking)
    if not ranking:
        return {"input": inp, "column_ranking": [], "ties": [], "status": "abstain",
                "reason": "baro() ranked no columns (all constant)", "missing": "before/after"}
    return {"input": inp, "column_ranking": ranking, "ties": tie_groups(ranking), "status": "ok",
            "reason": None, "missing": None}


# ---------------------------------------------------------------- store access


def load_case(con, case_id: str) -> dict:
    """The case row, plus its rows in the store's `valid_services` view (v1.3.0; read-only).
    cases.services is not read: the view is its observed subset (store v1.3.0)."""
    row = con.execute("SELECT dataset, system, alert_ts, schema_version FROM cases WHERE case_id = ?",
                      [case_id]).fetchone()
    if row is None:
        raise LookupError(f"case {case_id!r} is not in the evidence store")
    dataset, system, alert_ts, version = row
    view = [r[0] for r in con.execute("SELECT service FROM valid_services WHERE case_id = ? ORDER BY service",
                                      [case_id]).fetchall()]
    return {"dataset": dataset, "system": system, "alert_ts": alert_ts,
            "view_services": view, "store_schema_version": version}


def load_simple_metrics_wide(con, case_id: str) -> pd.DataFrame:
    """Plan §3 step 2: long simple_metrics -> wide frame, index-free, `time` in Unix seconds."""
    long = con.execute(
        "SELECT CAST(epoch(ts) AS BIGINT) AS time, entity || '_' || metric AS col, value "
        "FROM simple_metrics WHERE case_id = ?", [case_id]).df()
    if long.empty:
        return pd.DataFrame({"time": pd.Series(dtype="int64")})
    wide = long.pivot(index="time", columns="col", values="value")   # raises on duplicate (time, col)
    wide = wide.sort_index().reset_index()
    wide.columns.name = None
    return wide[["time", *sorted(c for c in wide.columns if c != "time")]]


def _raw_metric(metric: str, cfg: BaroConfig) -> str:
    for old, new in cfg.rename_substrings:   # undo the rename, e.g. latency -> latency-90
        old_m, new_m = old.lstrip("_"), new.lstrip("_")
        if metric == new_m:
            return old_m
    return metric


def peak_evidence_ids(con, case_id: str, rows: list[dict], cfg: BaroConfig) -> dict[str, str | None]:
    """K evidence ID of each column's peak reading, or None when that reading was a filled gap."""
    out: dict[str, str | None] = {r["column"]: None for r in rows}
    want = pd.DataFrame([{"column": r["column"], "entity": r["entity"], "metric": _raw_metric(r["metric"], cfg),
                          "t": r["peak_ts_unix"]} for r in rows if r.get("peak_ts_unix") is not None])
    if want.empty:
        return out
    con.register("_baro_peaks", want)
    try:
        hits = con.execute(
            "SELECT w.column, min_by(s.evidence_id, s.seq) FROM _baro_peaks w JOIN simple_metrics s "
            "ON s.case_id = ? AND s.entity = w.entity AND s.metric = w.metric "
            "AND CAST(epoch(s.ts) AS BIGINT) = w.t GROUP BY w.column", [case_id]).fetchall()
    finally:
        con.unregister("_baro_peaks")
    out.update(dict(hits))
    return out


def _iso(unix: int | None) -> str | None:
    return None if unix is None else pd.Timestamp(unix, unit="s", tz="UTC").isoformat()


def run_baro(case_id: str, con=None, cfg: BaroConfig | None = None, baro_fn=None, *,
             variant: str | None = None, onset_cfg=None, held_out=None) -> dict:
    """The complete format-neutral ranking for ONE dev case (plan §6).

    variant None: the main arm, split at cases.alert_ts (unchanged). variant "baro_onset" (task 3.3,
    D9 (d)): split at the case onset from baro_onset.load_case_onset (check 3's symptom onset through
    onset.py; the earliest clean onset, cut-off signals skipped), the window centred on it; no onset
    on full data -> status no_anomaly; no clean onset otherwise -> abstain; never alert_ts. onset_cfg: a Check3Config (tests); default [check3] of configs/verifier.toml."""
    from opspilot.agent.guards import assert_cases_allowed
    from opspilot.ingest import config as ingest_config

    from . import baro_onset

    if not isinstance(case_id, str):
        raise TypeError("run_baro takes one case_id; multi-case runs wait for D4 (rule V4)")
    if variant not in (None, baro_onset.VARIANT):
        raise ValueError(f"variant must be None (main) or {baro_onset.VARIANT!r}, got {variant!r}")
    assert_cases_allowed([case_id], held_out)   # a test case needs a HeldOutPass (open_held_out, #101)
    cfg = cfg or load_baro_config()
    if baro_fn is None:
        check_rcaeval_version(cfg)
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect()
    try:
        case = load_case(con, case_id)
        if case["store_schema_version"] != ingest_config.SCHEMA_VERSION:
            raise BaroEnvironmentError(
                f"case {case_id} has store schema {case['store_schema_version']}, the code expects "
                f"{ingest_config.SCHEMA_VERSION}; re-ingest it")
        if not case["view_services"]:
            # As the agent (#28) and the harness (#34): no view rows means a store or
            # docs/data/observed_services.json problem, never an empty answer list.
            raise BaroEnvironmentError(
                f"case {case_id} has no rows in the store's valid_services view; check "
                "docs/data/observed_services.json and run `python -m opspilot.ingest verify-store`")
        valid = valid_services(case["view_services"], case["dataset"], cfg)
        base = {
            "format_version": RANKING_FORMAT_VERSION, "case_id": case_id, "dataset": case["dataset"],
            "system": case["system"], "implementation": cfg.implementation_block,
            "valid_services": valid,
        }
        if variant is not None:
            base["variant"] = variant
        inject_unix = int(case["alert_ts"].timestamp()) if case["alert_ts"] is not None else None
        onset = baro_onset.load_case_onset(con, case_id, onset_cfg) if variant is not None else None
        # The time BARO splits at (and centres the window on): alert_ts (main) or the case onset (variant).
        split_unix = inject_unix if variant is None else onset["onset_unix"]
        wide = load_simple_metrics_wide(con, case_id) if inject_unix is not None else None
        if inject_unix is None:
            res = {"input": {}, "column_ranking": [], "ties": [], "status": "abstain",
                   "reason": "cases.alert_ts is null", "missing": "alert_ts"}
        elif variant is not None and onset["status"] != "ok":
            res = {"input": {}, "column_ranking": [], "ties": [],
                   "status": "no_anomaly" if onset["status"] == "no_onset" else "abstain",
                   "reason": onset["reason"], "missing": list(onset["missing_evidence"])}
        elif len(wide.columns) <= 1:
            res = {"input": {"n_columns_in": 0}, "column_ranking": [], "ties": [], "status": "abstain",
                   "reason": "no simple_metrics rows for the case", "missing": "none"}
        else:
            baro_dataset = f"{case['dataset']}-{case['system']}".lower()
            res = rank_frame(wide, split_unix, baro_dataset, cfg, baro_fn=baro_fn)
            if variant is not None and res["missing"] == "before/after":
                res["missing"] = "before/after onset"
                res["reason"] = res["reason"].replace("the inject time", "the detected onset")
        head = {"table": cfg.source_table, "inject_ts": _iso(inject_unix), "inject_unix": inject_unix}
        if variant is not None:
            head |= {"onset_ts": _iso(split_unix), "onset_unix": split_unix}
        res["input"] = {**head, **res["input"]}
        for k in ("window_start_unix", "window_end_unix"):
            if k in res["input"]:
                res["input"][k.replace("_unix", "_ts")] = _iso(res["input"][k])
        services = service_ranking(res["column_ranking"], frozenset(valid))
        best_rows = [r for r in res["column_ranking"] if r["column"] in {s["best_column"] for s in services}]
        eids = peak_evidence_ids(con, case_id, best_rows, cfg) if best_rows else {}
        for s in services:
            s["peak_evidence_id"] = eids.get(s["best_column"])
        for r in res["column_ranking"]:
            r["peak_ts"] = _iso(r.pop("peak_ts_unix", None))
        for s in services:
            s.pop("peak_ts", None)
    finally:
        if own:
            con.close()
    out = {
        **base, "input": res["input"], "column_ranking": res["column_ranking"], "service_ranking": services,
        "ties": res["ties"], "status": res["status"], "reason": res["reason"],
        "missing_evidence": _missing(case_id, res["missing"], cfg),
        "versions": {"ranker_version": RANKER_VERSION, "verifier_config_sha256": cfg.config_sha256,
                     "store_schema_version": case["store_schema_version"]},
        "produced_at": utc_now(),
    }
    if variant is not None:
        out["onset"] = onset   # the variant only: how the case onset was found (or why not)
    return out


def _missing(case_id: str, kind: str | list | None, cfg: BaroConfig) -> list[str]:
    if kind is None:
        return []
    if isinstance(kind, list):   # the baro_onset variant's own missing evidence (onset not usable)
        return list(dict.fromkeys(kind))
    return {"none": [f"{cfg.source_table} (K) for {case_id}"],
            "before/after": [f"{cfg.source_table} (K) before/after alert_ts for {case_id}"],
            "before/after onset": [f"{cfg.source_table} (K) before/after the detected onset for {case_id}"],
            "alert_ts": [f"cases.alert_ts for {case_id}"]}[kind]


# ---------------------------------------------------------------- files and Sonika's format


def out_dir(cfg: BaroConfig, root: Path = DEFAULT_OUT_ROOT) -> Path:
    return Path(root) / cfg.config_sha256[:12]


def save_json(obj: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_ranking(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def ranker_run_id(ranker: str, variant: str | None, case_id: str, config_sha256: str) -> str:
    """Ranker-output run_id: {ranker}-{variant or "main"}-{case_id}-{config_sha256[:12]}. Built from the
    record's own ranker and variant, so e.g. baro and baro_multisource, or the main version and the
    baro_onset variant, never share a run_id for the same case and config."""
    for name, v in (("ranker", ranker), ("case_id", case_id)):
        if not isinstance(v, str) or not v:
            raise ValueError(f"{name} must be a non-empty string, got {v!r}")
    if variant is not None and (not isinstance(variant, str) or not variant or variant == "main"):
        raise ValueError(f"variant must be None or a non-empty name other than 'main', got {variant!r}")
    return f"{ranker}-{variant or 'main'}-{case_id}-{config_sha256[:12]}"


def to_ranker_output(ranking: dict) -> dict:
    """Sonika's ranker_output v1.0.0 (schemas/ranker_output.v1.json, on dev since PR #14).

    `ranked` = exactly the case's valid services (D-7: the store's valid_services view minus [baro.valid_services]
    exclude), each once, checked before returning: scored services first by (score
    descending, name ascending); services BARO did not score after them, score null, by name.
    Her schema requires this (null scores in `ranked`); a separate `unscored` list was discussed
    and is an open point for her, not implemented. A ranking that abstained is status 'error'.
    """
    valid = set(ranking["valid_services"])
    scored = [(s["service"], s["score"]) for s in ranking["service_ranking"]
              if s["service"] in valid and s["score"] is not None]
    scored.sort(key=lambda x: (-x[1], x[0]))
    names = {n for n, _ in scored}
    ranked = [{"service": n, "score": s} for n, s in scored] + \
             [{"service": n, "score": None} for n in sorted(valid - names)]
    rec = {
        "schema_version": RANKER_OUTPUT_SCHEMA_VERSION,
        "case_id": ranking["case_id"],
        "run_id": None,                      # set below from the record's own ranker and variant
        "ranker": "baro", "variant": None,
        "implementation": dict(ranking["implementation"]),
        "ranked": ranked, "onset_ts": None, "status": "ok",
        "versions": {"ranker_version": ranking["versions"]["ranker_version"],
                     "config_sha256": ranking["versions"]["verifier_config_sha256"],
                     "store_schema_version": ranking["versions"]["store_schema_version"]},
        "produced_at": ranking["produced_at"],
    }
    if ranking.get("variant") is not None:   # baro_onset (task 3.3): the onset it split at, if any
        rec["variant"] = ranking["variant"]
        rec["onset_ts"] = ranking["onset"]["onset_ts"] if ranking["status"] == "ok" else None
    rec["run_id"] = ranker_run_id(rec["ranker"], rec["variant"], rec["case_id"], rec["versions"]["config_sha256"])
    if ranking["status"] == "no_anomaly":    # the variant only: the detector found no symptom onset
        rec.update(status="no_anomaly", ranked=[])
    elif ranking["status"] != "ok":
        rec.update(status="error", ranked=[], error_reason=ranking["reason"])
    elif not scored:
        rec.update(status="error", ranked=[], error_reason="BARO scored no valid service of the case")
    if rec["status"] == "ok":
        got = [e["service"] for e in rec["ranked"]]
        if len(got) != len(set(got)) or set(got) != valid or len(got) != len(ranking["valid_services"]):
            raise ValueError(f"ranked must equal the case's valid services exactly (D-7): ranked {sorted(got)}, "
                             f"valid {sorted(ranking['valid_services'])}")
    return rec


def ranked_order_problems(record: dict) -> list[str]:
    """Sonika's order rules (docs/eval/metrics.md §10), re-stated here so tests don't import from
    her unmerged branch: no duplicates; scored first by (-score, name); unscored after, by name."""
    ranked = record["ranked"]
    names = [e["service"] for e in ranked]
    problems = []
    if len(set(names)) != len(names):
        problems.append("duplicate service")
    scored = [e for e in ranked if e["score"] is not None]
    n = len(scored)
    if any(e["score"] is None for e in ranked[:n]):
        problems.append("unscored entry before a scored one")
    if [(-e["score"], e["service"]) for e in scored] != sorted((-e["score"], e["service"]) for e in scored):
        problems.append("not sorted by score descending, then service name")
    unscored = [e["service"] for e in ranked[n:]]
    if unscored != sorted(unscored):
        problems.append("unscored entries not in service-name order")
    return problems
