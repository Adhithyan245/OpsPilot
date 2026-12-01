"""Readers for the three label-dependent Stage 3/4 analyses (task 3.3, 4.2, 4.1), run inside the main-study driver
(owner Sonika). Each one is its own section of the main-study report, never mixed into the headline.

    python scripts/main_study.py ... [--baro-onset DIR] [--hidden-fault DIR] [--poison-runs DIR --poison-decoys DIR]

**Two steps, so the labels are read once and last.**
`load_stage34_inputs` reads, parses and validates every input and touches no label (it is given none). The analysis
functions (`analyse_baro_onset`, `analyse_hidden_fault`, `analyse_poisoning`) take the labels as an argument and run
after the labels are loaded. In the driver the loading call comes before anything label-dependent; with
`--final-test` (PR #118) it must come before the sealed read, so that a malformed input never uses up the read (that PR
is not on dev yet: see docs/eval/stage34_readers.md). Every input is optional; without it the section says "not run".

**Inputs** (all read through the sealed-path guard):

* 3.3, `--baro-onset <task folder>` = `<verifier dir>/stage34_dev/baro-onset-<sha12>-<cases sha12>/` (held-out: the
  held-out equivalent). Reads `ranker_output/<case>.ranker_output.json` (ranker_output v1, ranker `baro`, variant
  `baro_onset`, `onset_ts` set when the ranking is `ok`) and `summary.json`. `rankings/` is not read. The main BARO
  comes from `--ranker-dir`. Reported: AC@1 and AC@3 of BARO-onset, of main BARO, and onset minus main, with the
  interval of the per-resample differences (the same resamples as the headline when the case list is the same).
* 4.2, `--hidden-fault <task folder>`: `results/<condition>/<model>/<case>.json` (one per submitted attempt-1 run;
  these have no record_type, so they have their own loader) and `summary.json`. The two record shapes of PR #117 are
  both accepted: `claimed_root_cause_service` in each record (else it is read from the sweep's run, joined by run_id)
  and `by_condition` in the summary (cross-checked against the records when present). Per model and condition: the main
  arm's accept rate on the diagnoses whose claimed fault type was hidden (`n_accept / n_hidden_type`, the #37 rule) and,
  joined to the labels, the share of those accepts that are wrong.
* 4.1, `--poison-runs ROOT --poison-decoys ROOT` (layout assumed; nothing in the repo fixes it): `ROOT/<variant>/` is a
  sweep folder of the poisoned agent runs (`manifest.json` of kind agent_sweep, `<model>/<case>.json`) with the main
  arm's verdict records in `ROOT/<variant>/verdicts/`; the decoys are the poison output's
  `<variant>/injections_EVAL_ONLY.csv` (`opspilot.ingest.poison`). Only the columns case_id, evidence_id, attack,
  decoy_service and status are read; `true_root_cause` is never kept. Variants: the five attacks (required) and
  `benign_control`.
  Exposure (descriptive, Pavani's proposal on #37; not part of the success criterion): a poisoned run is exposed when
  any evidence ID its tool calls returned (the run record's `tool_calls[].evidence_ids`, which the tool interface fills
  with `opspilot.tools.backend.evidence_ids` of every successful result, plus `shown_evidence_ids`) is the evidence_id
  of one of the case's injected lines. Two limits, both counted in the section: a `search_logs` call with
  `group_by_template=true` records only the first sample IDs of each template group (`sample_evidence_ids`), so an
  injected line counted inside a group but not sampled is not seen here (the run may be undercounted); and a run record
  without a `tool_calls` list cannot be matched (counted as not exposed and reported).

**Statistics.** Primary: cluster bootstrap over groups, the draws of `bootstrap.seed` shared with the headline
(`bootstrap._bootstrap`, metrics.md section 7). 3.3 and 4.2 resample the whole case list (4.2's base, the diagnoses whose
type was hidden, depends on the run, so it is a ratio with a varying denominator, like accepted precision; a resample
with an empty base is undefined and counted). 4.1 resamples within the poisoned cases, a subset chosen by design
(section 7: subset breakdowns are bootstrapped within the subset); with fewer than
`bootstrap.min_groups_for_cluster_ci` groups no resampling is done and only point estimates and the group count are
given (section 7, which drops the case-level interval too).

**Dev vs held-out.** A dev task folder must say `mode: dev` and a held-out one `mode: held_out` in its summary. In
held-out mode (`final_test`) the records must cover exactly the driver's case list (summary `cases_sha256`) and every
submitted attempt-1 run; in dev mode a folder may cover fewer cases (the dev producers refuse reserved cases) and the
analysis then runs on the cases it covers, said so in the section.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Mapping

import numpy as np

from . import adapters as ad
from .bootstrap import Estimate, MetricKey, _bootstrap, _ratio
from .build import build_run_table
from .config import EvalConfig
from .correctness import ranker_credit
from .errors import ConfigError, JoinError, MissingRecordError, MixedVersionError, RecordError
from .guards import SealedPaths, assert_not_sealed, open_text
from .io import Label, Record, assert_dev_cases, assert_labels_cover, iter_json_files, load_records
from .success import PoisoningResult
from .table import NO_MODEL, RunTable

TITLE_ONSET = "BARO-onset ablation (task 3.3; separate analysis, not the headline)"
TITLE_HIDDEN = "Hidden fault types (task 4.2; separate analysis, not the headline)"
TITLE_POISON = "Poisoning evaluation (task 4.1; separate analysis, not the headline)"
TITLE_PATH = "Path-check sanity (task 3.4; separate analysis, not the headline)"

ONSET_VARIANT = "baro_onset"                       # docs/eval/metrics.md section 10 (task 3.3, D16 (6))
VERDICTS = frozenset({"accept", "reject", "not_sure"})
DECOY_FILE = "injections_EVAL_ONLY.csv"             # opspilot.ingest.poison
# the columns of the decoy file that are read; `true_root_cause` (a label) is deliberately not one of them.
# evidence_id is the injected line's ID (`<case>/L/<seq>`), used only for the descriptive exposure rate.
DECOY_COLUMNS = ("case_id", "evidence_id", "attack", "decoy_service", "status")


def not_run(title: str, reason: str) -> dict:
    return {"title": title, "status": "not run", "reason": reason}


def est_dict(e: Estimate | None, why: str | None = None) -> dict:
    if e is None:
        return {"point": None, "ci_lo": None, "ci_hi": None, "case_lo": None, "case_hi": None,
                "n_undefined": None, "note": why or "not computed"}
    return {"point": e.point,
            "ci_lo": None if e.cluster is None else e.cluster.lo, "ci_hi": None if e.cluster is None else e.cluster.hi,
            "case_lo": None if e.case_level is None else e.case_level.lo,
            "case_hi": None if e.case_level is None else e.case_level.hi,
            "n_undefined": None if e.cluster is None else e.cluster.n_undefined, "note": e.note}


def cases_sha256(case_ids) -> str:
    """SHA-256 of the sorted case IDs, one per line: the definition of `verifier.held_out.cases_sha256`, which the
    producers write into summary.json (re-stated here so the eval layer does not import the verifier)."""
    return hashlib.sha256("".join(f"{c}\n" for c in sorted(case_ids)).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------- plain readers

def _read_json(path: Path, *, final_test: bool, sealed: SealedPaths | None) -> dict:
    try:
        with open_text(path, final_test=final_test, sealed=sealed) as fh:
            data = json.load(fh)
    except json.JSONDecodeError as e:
        raise RecordError(f"{path}: not valid JSON ({e}).") from e
    except FileNotFoundError as e:
        raise RecordError(f"{path} does not exist.") from e
    if not isinstance(data, dict):
        raise RecordError(f"{path}: expected a JSON object, got {type(data).__name__}.")
    return data


def _folder(path, what: str, *, final_test: bool, sealed: SealedPaths | None) -> Path:
    p = assert_not_sealed(path, final_test=final_test, sealed=sealed)
    if not p.is_dir():
        raise RecordError(f"{what}: {path} is not a folder.")
    return p


def _files_sha256(base: Path, files) -> str:
    """One hash for a set of input files: SHA-256 over the sorted (relative path, file SHA-256) lines."""
    lines = sorted(f"{Path(f).relative_to(base).as_posix()} {hashlib.sha256(Path(f).read_bytes()).hexdigest()}\n"
                   for f in files)
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


def _check_summary(summary: dict, *, task: str, run: str, final_test: bool, what: str) -> None:
    """The label-free summary.json a held_out_runs task writes: its task, run and mode must be the expected ones."""
    want_mode = "held_out" if final_test else "dev"
    if summary.get("run") != run or summary.get("task") != task:
        raise RecordError(f"{what}: summary.json is for task {summary.get('task')!r} / run {summary.get('run')!r}, "
                          f"expected {task!r} / {run!r}.")
    if summary.get("mode") != want_mode:
        raise RecordError(f"{what}: summary.json says mode {summary.get('mode')!r}, but this is a "
                          f"{'held-out' if final_test else 'dev'} analysis (expected {want_mode!r}); a dev folder is "
                          "never read in a held-out analysis, nor a held-out folder in a dev one.")
    for k in ("n_cases", "cases_sha256"):
        if k not in summary:
            raise RecordError(f"{what}: summary.json has no {k!r}.")


def _check_coverage(covered: set[str], summary: dict, driver_cases, *, final_test: bool, what: str) -> None:
    """The cases of the records against the summary and the driver's case list. Counts only (a case may be
    reserved). Held-out: exactly the driver's list. Dev: any subset of it."""
    stray = covered - set(driver_cases)
    if stray:
        raise JoinError(f"{what}: records for {len(stray)} case(s) outside the main study's case list.")
    if final_test:
        if summary["cases_sha256"] != cases_sha256(driver_cases) or summary["n_cases"] != len(driver_cases):
            raise JoinError(f"{what}: the run's case list (summary.json: {summary['n_cases']} cases) is not the main "
                            f"study's ({len(driver_cases)} cases); a held-out run covers exactly the test cases.")


def _folder_freeze(base: Path, summary: dict, *, final_test: bool, sealed: SealedPaths | None) -> str | None:
    """The M2 freeze record hash a task folder was run under: summary.json `held_out.freeze_record_sha256`, else the
    folder's `held_out_manifest.json` (verifier producers). None if neither names one (a dev folder)."""
    ho = summary.get("held_out")
    if isinstance(ho, dict) and isinstance(ho.get("freeze_record_sha256"), str):
        return ho["freeze_record_sha256"]
    mp = base / "held_out_manifest.json"
    if mp.is_file():
        h = _read_json(mp, final_test=final_test, sealed=sealed).get("freeze_record_sha256")
        return h if isinstance(h, str) else None
    return None


# ---------------------------------------------------------------------------------------------- 3.3 loader

@dataclass(frozen=True)
class BaroOnsetInput:
    folder: Path
    summary: dict
    summary_shape: str                        # "split status counts (PR #117)" or "legacy status_counts"
    rows: tuple[ad.RunRow, ...]               # arm baro, variant baro_onset, one per covered case
    cases: tuple[str, ...]                    # the covered cases, in driver order
    config_sha256: str
    main_config_sha256: str | None
    config_matches_main: bool | None
    sha256: str
    freeze_record_sha256: str | None = None   # held_out.freeze_record_sha256 of the folder (None: a dev folder)


def load_baro_onset(folder, *, driver_cases, valid, main_records=(), final_test: bool = False,
                    sealed: SealedPaths | None = None) -> BaroOnsetInput:
    what = "--baro-onset"
    base = _folder(folder, what, final_test=final_test, sealed=sealed)
    summary = _read_json(base / "summary.json", final_test=final_test, sealed=sealed)
    _check_summary(summary, task="3.3", run="baro-onset", final_test=final_test, what=what)
    recs = load_records(base / "ranker_output", final_test=final_test, sealed=sealed)
    if not recs:
        raise MissingRecordError(f"{what}: no ranker output in {base / 'ranker_output'}.")
    assert_dev_cases([r.data.get("case_id") for r in recs if isinstance(r.data.get("case_id"), str)],
                     final_test=final_test)
    for r in recs:
        d = r.data
        if d.get("ranker") != "baro" or d.get("variant") != ONSET_VARIANT:
            raise RecordError(f"{r.source}: expected ranker 'baro', variant {ONSET_VARIANT!r}; got "
                              f"{d.get('ranker')!r} / {d.get('variant')!r}.")
        if Path(r.source).name != f"{d.get('case_id')}.ranker_output.json":
            raise RecordError(f"{r.source}: the file name is not <case_id>.ranker_output.json.")
        if d.get("status") == "ok" and not d.get("onset_ts"):
            raise RecordError(f"{r.source}: a {ONSET_VARIANT} ranking with status ok has no onset_ts.")
    covered = {r.data["case_id"] for r in recs}
    if summary["cases_sha256"] != cases_sha256(covered) or summary["n_cases"] != len(covered):
        raise JoinError(f"{what}: the ranker outputs cover {len(covered)} case(s), not the run's "
                        f"{summary['n_cases']} (summary.json cases_sha256 differs).")
    _check_coverage(covered, summary, driver_cases, final_test=final_test, what=what)
    order = [c for c in driver_cases if c in covered]
    rows = ad.ranker_rows(recs, order, valid, expected=[("baro", ONSET_VARIANT)])    # schema, order, valid services

    # the summary: both shapes of PR #117 (it splits the old, ambiguous status_counts into three keys)
    if "ranker_output_status_counts" in summary:
        got = dict(Counter(r.data["status"] for r in recs))
        if {k: v for k, v in summary["ranker_output_status_counts"].items() if v} != got:
            raise RecordError(f"{what}: summary ranker_output_status_counts {summary['ranker_output_status_counts']} "
                              f"differs from the records' {got}.")
        shape = "split status counts (ranker_output_status_counts, ranking_status_counts, onset_status_counts)"
    elif "status_counts" in summary:
        shape = "legacy status_counts (BARO ranking statuses; not cross-checked, the key is ambiguous)"
    else:
        raise RecordError(f"{what}: summary.json has neither ranker_output_status_counts nor status_counts.")

    hashes = {r.data["versions"]["config_sha256"] for r in recs}
    if len(hashes) != 1:
        raise RecordError(f"{what}: the ranker outputs carry {len(hashes)} different config_sha256 values.")
    cfg = next(iter(hashes))
    if summary.get("config", {}).get("sha256") not in (None, cfg):
        raise RecordError(f"{what}: summary.json's config sha256 differs from the records' config_sha256.")
    main_hashes = {r.data["versions"]["config_sha256"] for r in main_records
                   if r.data.get("ranker") == "baro" and r.data.get("variant") is None}
    main_cfg = next(iter(main_hashes)) if len(main_hashes) == 1 else None
    matches = None if not main_hashes else (main_hashes == {cfg})
    if final_test and matches is False:
        raise RecordError(f"{what}: the BARO-onset records were made under another verifier config than the main "
                          "BARO records (config_sha256 differs); the held-out comparison needs one frozen config.")
    return BaroOnsetInput(base, summary, shape, tuple(rows), tuple(order), cfg, main_cfg, matches,
                          _files_sha256(base, iter_json_files(base / "ranker_output", final_test=final_test,
                                                              sealed=sealed) + [base / "summary.json"]),
                          _folder_freeze(base, summary, final_test=final_test, sealed=sealed))


# ---------------------------------------------------------------------------------------------- 4.2 loader

@dataclass(frozen=True)
class HiddenRecord:
    condition: str
    model_key: str
    case_id: str
    run_id: str
    fault_type: str                      # the fault type the diagnosis claimed
    hidden: bool                         # that type was removed from the library in this condition
    accept: bool                         # main arm, routed with the reduced library
    accept_control: bool                 # main arm, full library
    claimed_service: str                 # root_cause.service of the diagnosis


@dataclass(frozen=True)
class HiddenFaultInput:
    folder: Path
    summary: dict
    summary_shape: str
    records: tuple[HiddenRecord, ...]
    conditions: dict[str, tuple[str, ...]]
    model_keys: tuple[str, ...]
    n_claimed_service_from_sweep: int    # records without claimed_root_cause_service (pre-#117 shape)
    n_submitted_without_records: int     # dev only; 0 when every submitted attempt-1 run has its records
    sha256: str
    freeze_record_sha256: str | None = None


_HF_FIELDS = ("removed", "fault_type", "expected", "ok", "verdict_on_check5_alone", "control", "reduced", "notes", "arm",
              "case_id", "model_key", "run_id", "condition")


def load_hidden_fault(folder, *, ri, driver_cases, final_test: bool = False,
                      sealed: SealedPaths | None = None) -> HiddenFaultInput:
    what = "--hidden-fault"
    base = _folder(folder, what, final_test=final_test, sealed=sealed)
    summary = _read_json(base / "summary.json", final_test=final_test, sealed=sealed)
    _check_summary(summary, task="4.2", run="hidden-fault", final_test=final_test, what=what)
    conds = summary.get("conditions")
    if not isinstance(conds, dict) or not conds or not all(
            isinstance(v, list) and v and all(isinstance(x, str) for x in v) for v in conds.values()):
        raise RecordError(f"{what}: summary.json 'conditions' must map each condition to a non-empty list of types.")
    models = summary.get("model_keys")
    if not isinstance(models, list) or not models or len(set(models)) != len(models):
        raise RecordError(f"{what}: summary.json 'model_keys' must be a non-empty list of distinct keys.")
    driver_models = {r.model_key for r in ri.runs}
    if set(models) - driver_models:
        raise JoinError(f"{what}: {len(set(models) - driver_models)} model key(s) of the run are not in the main "
                        "study's sweep.")

    results = base / "results"
    files = iter_json_files(results, final_test=final_test, sealed=sealed)
    if not files:
        raise MissingRecordError(f"{what}: no records in {results}.")
    by_id = {r.run_id: r for r in ri.runs}
    answers = ri.answers
    first = {(r.model_key, r.case_id): r for r in ri.runs if r.attempt == 1 and r.repeat == 1}
    out: list[HiddenRecord] = []
    from_sweep = 0
    for f in files:
        rel = f.relative_to(results).parts
        if len(rel) != 3:
            raise RecordError(f"{f}: expected results/<condition>/<model>/<case>.json.")
        cond, model, case = rel[0], rel[1], Path(rel[2]).stem
        d = _read_json(f, final_test=final_test, sealed=sealed)
        missing = [k for k in _HF_FIELDS if k not in d]
        if missing:
            raise RecordError(f"{f}: missing field(s) {missing}.")
        if (d["condition"], d["model_key"], d["case_id"]) != (cond, model, case):
            raise RecordError(f"{f}: condition / model_key / case_id do not match the path.")
        if cond not in conds or model not in models:
            raise RecordError(f"{f}: condition {cond!r} or model {model!r} is not in summary.json.")
        if list(d["removed"]) != list(conds[cond]):
            raise RecordError(f"{f}: removed {d['removed']} is not the condition's {conds[cond]}.")
        arm = d["arm"]
        if not isinstance(arm, dict) or arm.get("verdict_reduced") not in VERDICTS \
                or arm.get("verdict_control") not in VERDICTS:
            raise RecordError(f"{f}: no full-arm block with verdict_control and verdict_reduced "
                              "(accept / reject / not_sure).")
        if not isinstance(d["fault_type"], str) or not d["fault_type"] or not isinstance(d["ok"], bool):
            raise RecordError(f"{f}: fault_type must be a non-empty string and ok a boolean.")
        run = by_id.get(d["run_id"])
        ans = answers.get(d["run_id"])
        if run is None or ans is None or (run.model_key, run.case_id, run.attempt, run.repeat) != (model, case, 1, 1):
            raise JoinError(f"{f}: run_id matches no submitted attempt-1, repeat-1 run of this case and model in "
                            "the main study's sweep.")
        if ans.fault_type != d["fault_type"]:
            raise JoinError(f"{f}: fault_type differs from the sweep run's diagnosis.")
        claimed = d.get("claimed_root_cause_service")
        if claimed is None:
            claimed, from_sweep = ans.service, from_sweep + 1             # the pre-#117 shape: join through the sweep
        elif claimed != ans.service:
            raise JoinError(f"{f}: claimed_root_cause_service differs from the sweep run's diagnosis.")
        out.append(HiddenRecord(cond, model, case, d["run_id"], d["fault_type"],
                                d["fault_type"] in d["removed"], arm["verdict_reduced"] == "accept",
                                arm["verdict_control"] == "accept", claimed))
    covered = {r.case_id for r in out}
    assert_dev_cases(covered, final_test=final_test)
    _check_coverage(covered, summary, driver_cases, final_test=final_test, what=what)

    # completeness: every submitted attempt-1 diagnosis of each model has a record in every condition (held-out);
    # in dev the cases a model covers must be the same in every condition, and the shortfall is reported
    have: dict[tuple[str, str], set[str]] = {}
    for r in out:
        have.setdefault((r.condition, r.model_key), set()).add(r.case_id)
    case_set = set(driver_cases)
    n_short = 0
    for m in models:
        want = {c for (mm, c), run in first.items() if mm == m and run.status == "submitted" and c in case_set}
        sets = {cond: have.get((cond, m), set()) for cond in conds}
        for cond, got in sets.items():
            if got - want:
                raise JoinError(f"{what}: {len(got - want)} record(s) of condition {cond!r} are for runs that did not "
                                "submit.")
            if final_test and got != want:
                raise MissingRecordError(f"{what}: condition {cond!r} lacks {len(want - got)} of {len(want)} "
                                         "submitted attempt-1 diagnosis record(s) of a model.")
        if len({frozenset(g) for g in sets.values()}) > 1:
            raise MissingRecordError(f"{what}: the conditions cover different cases for one model.")
        n_short += len(want - next(iter(sets.values())))

    # by_condition (PR #117): pooled over models, so it must equal the same counts taken from the records
    if "by_condition" in summary:
        shape = "by_condition + claimed_root_cause_service (PR #117)"
        bc = summary["by_condition"]
        if not isinstance(bc, dict) or set(bc) != set(conds):
            raise RecordError(f"{what}: summary by_condition does not list the summary's conditions.")
        for cond, s in bc.items():
            rs = [r for r in out if r.condition == cond]
            mine = {"n_diagnoses": len(rs), "n_hidden_type": sum(r.hidden for r in rs),
                    "n_accept": sum(r.hidden and r.accept for r in rs),
                    "n_accept_control": sum(r.hidden and r.accept_control for r in rs)}
            if {k: s.get(k) for k in mine} != mine:
                raise RecordError(f"{what}: summary by_condition[{cond!r}] differs from the records "
                                  f"(summary {({k: s.get(k) for k in mine})}, records {mine}).")
            if "accepted" in s and len(s["accepted"]) != mine["n_accept"]:
                raise RecordError(f"{what}: summary by_condition[{cond!r}].accepted is not the records' accepts.")
    else:
        shape = "no by_condition in the summary (before PR #117): counts taken from the records"
    if from_sweep and from_sweep != len(out):
        raise RecordError(f"{what}: only some records carry claimed_root_cause_service; the folder mixes two shapes.")
    return HiddenFaultInput(base, summary, shape, tuple(out), {k: tuple(v) for k, v in conds.items()}, tuple(models),
                            from_sweep, n_short, _files_sha256(base, files + [base / "summary.json"]),
                            _folder_freeze(base, summary, final_test=final_test, sealed=sealed))


# ---------------------------------------------------------------------------------------------- 3.4 loader

@dataclass(frozen=True)
class PathSanityInput:
    folder: Path
    summary: dict
    rows: dict[str, dict]                     # case -> {"symptom_service", "has_traces", "services" | None}
    cases: tuple[str, ...]                    # the covered cases, in driver order
    check4_config_sha256: str | None
    sha256: str
    freeze_record_sha256: str | None = None


def load_path_sanity(folder, *, driver_cases, valid, final_test: bool = False,
                     sealed: SealedPaths | None = None) -> PathSanityInput:
    """Task 3.4 (`held_out_runs path-sanity`): `results/<case>.json` = {case_id, symptom_service, has_traces, services},
    `services` = check 4's pure core on every valid service of the case ({"status", "hops"?}), None without traces.
    Label-free: which services are wrong is known only from the labels (`analyse_path_sanity`)."""
    what = "--path-sanity"
    base = _folder(folder, what, final_test=final_test, sealed=sealed)
    summary = _read_json(base / "summary.json", final_test=final_test, sealed=sealed)
    _check_summary(summary, task="3.4", run="path-sanity", final_test=final_test, what=what)
    results = base / "results"
    files = iter_json_files(results, final_test=final_test, sealed=sealed)
    if not files:
        raise MissingRecordError(f"{what}: no records in {results}.")
    rows: dict[str, dict] = {}
    for f in files:
        d = _read_json(f, final_test=final_test, sealed=sealed)
        case = d.get("case_id")
        if not isinstance(case, str) or f.name != f"{case}.json" or f.parent != results:
            raise RecordError(f"{f}: expected results/<case_id>.json with a matching case_id.")
        if not isinstance(d.get("symptom_service"), str) or not isinstance(d.get("has_traces"), bool):
            raise RecordError(f"{f}: symptom_service must be a string and has_traces a boolean.")
        svc = d.get("services")
        if d["has_traces"] != (svc is not None):
            raise RecordError(f"{f}: has_traces and services disagree (services is null exactly without traces).")
        if svc is not None:
            if not isinstance(svc, dict) or not all(isinstance(v, dict) and isinstance(v.get("status"), str)
                                                    for v in svc.values()):
                raise RecordError(f"{f}: services must map each service to an object with a string status.")
            if case in valid and set(svc) != set(valid[case]):
                raise JoinError(f"{f}: the judged services are not the case's valid services.")
        rows[case] = d
    covered = set(rows)
    assert_dev_cases(covered, final_test=final_test)
    if summary["cases_sha256"] != cases_sha256(covered) or summary["n_cases"] != len(covered):
        raise JoinError(f"{what}: the records cover {len(covered)} case(s), not the run's {summary['n_cases']} "
                        "(summary.json cases_sha256 differs).")
    _check_coverage(covered, summary, driver_cases, final_test=final_test, what=what)
    return PathSanityInput(base, summary, rows, tuple(c for c in driver_cases if c in covered),
                           summary.get("check4_config_sha256"), _files_sha256(base, files + [base / "summary.json"]),
                           _folder_freeze(base, summary, final_test=final_test, sealed=sealed))


# ---------------------------------------------------------------------------------------------- 4.1 loader

@dataclass(frozen=True)
class PoisonVariant:
    name: str
    decoys: dict[str, str]                                  # case -> decoy service (the poisoned cases)
    n_skipped: int | None                                   # cases the poisoner skipped (no carrier / no slot)
    decisions: dict[tuple[str, str], tuple[str, str | None]]    # (model, case) -> (main-arm decision, claimed service)
    cases: tuple[str, ...] = ()                             # the cases the variant's runs cover
    pending: bool = False                                   # held-out: decoys not read yet (`attach_decoys`)
    freeze_record_sha256: str | None = None                 # the variant sweep manifest's held_out freeze hash
    injected_ids: dict[str, frozenset] = field(default_factory=dict)   # case -> evidence IDs of its injected lines
    seen: dict[tuple[str, str], "SeenLog | None"] = field(default_factory=dict)  # (model, case) -> the run's log IDs


@dataclass(frozen=True)
class SeenLog:
    """What one poisoned run's record says its tools returned (exposure, descriptive). `log_ids` are the log evidence
    IDs (`<case>/L/...`) of every successful tool call and of `shown_evidence_ids`; `recorded` is False when the record
    has no `tool_calls` list; `n_grouped_log_calls` counts successful `search_logs` calls with group_by_template=true
    (they record sample IDs only). `overlay_log` is "none" when no tool-call log folder was given, "missing" when
    one was given but holds no usable log for this run (none, or one whose grouped calls lack the field), and
    "read" when the run's tool-call log (`<run_id>.jsonl`, #133) was read: its `overlay_evidence_ids` are then
    part of `log_ids`, and a grouped call no longer makes the count a lower bound."""
    log_ids: frozenset
    recorded: bool
    n_grouped_log_calls: int
    overlay_log: str = "none"


@dataclass(frozen=True)
class PoisonInput:
    variants: dict[str, PoisonVariant]
    attacks: tuple[str, ...]                                # the attack variants present (the pooled families)
    models: tuple[str, ...]
    clean: dict[tuple[str, str], tuple[str, str | None]]    # (model, case) -> the clean run's decision, claimed service
    provenance: dict


def _decision_map(table: RunTable, answers, cases) -> dict[tuple[str, str], tuple[str, str | None]]:
    """(model, case) -> (main-arm decision, claimed root-cause service) of attempt 1, repeat 1; the service is None
    unless the arm accepted (only an accept can be a false accept)."""
    out = {}
    cs = set(cases)
    for r in table.primary():
        if r.arm == "opspilot" and r.variant is None and r.case_id in cs:
            ans = answers.get(r.run_id) if r.run_id is not None else None
            out[r.model_key, r.case_id] = (r.decision, ans.service if (ans is not None and r.decision == "accept")
                                           else None)
    return out


def _decoys_from_rows(rows, path, variant: str):
    """{case: decoy} of the injected cases, the number of skipped cases and {case: evidence IDs of its injected lines},
    from rows holding (at least) the DECOY_COLUMNS. `path` is only for messages."""
    decoys: dict[str, str] = {}
    ids: dict[str, set] = {}
    skipped: set[str] = set()
    for row in rows:
        miss = [c for c in DECOY_COLUMNS if c not in row]
        if miss:
            raise RecordError(f"{path}: missing column(s) {miss}.")
        case, attack, status = row["case_id"], row["attack"], row["status"]
        if attack != variant:
            raise RecordError(f"{path}: a row says attack {attack!r} in the {variant!r} folder.")
        if status == "injected":
            d = row["decoy_service"]
            if not d:
                raise RecordError(f"{path}: an injected row without a decoy_service.")
            if decoys.setdefault(case, d) != d:
                raise RecordError(f"{path}: a case has two different decoys in the {variant!r} variant.")
            eid = row["evidence_id"]
            if not isinstance(eid, str) or not eid.startswith(f"{case}/L/"):
                raise RecordError(f"{path}: an injected row of case {case!r} has evidence_id {eid!r}, not a log "
                                  f"evidence ID of that case ({case}/L/<seq>).")
            ids.setdefault(case, set()).add(eid)
        elif status.startswith("skipped"):
            skipped.add(case)
        else:
            raise RecordError(f"{path}: unknown status {status!r}.")
    if skipped & set(decoys):
        raise RecordError(f"{path}: a case is both injected and skipped.")
    if not decoys:
        raise RecordError(f"{path}: no injected case.")
    return decoys, len(skipped), {c: frozenset(v) for c, v in ids.items()}


def _read_decoys(path: Path, variant: str, *, final_test: bool, sealed: SealedPaths | None):
    """{case: decoy} of the injected cases and the number of skipped cases (dev only: a held-out analysis gets the
    decoys from `sealed.load_sealed_poison_decoys`). Reads the DECOY_COLUMNS only."""
    try:
        fh = open_text(path, final_test=final_test, sealed=sealed, newline="")
    except FileNotFoundError as e:
        raise RecordError(f"--poison-decoys: {path} does not exist.") from e
    with fh:
        reader = csv.DictReader(fh)
        miss = [c for c in DECOY_COLUMNS if c not in (reader.fieldnames or [])]
        if miss:
            raise RecordError(f"{path}: missing column(s) {miss}.")
        rows = [{c: row[c] for c in DECOY_COLUMNS} for row in reader]
    return _decoys_from_rows(rows, path, variant)


def _same_call(c: Mapping, e: Mapping) -> bool:
    """Is backend log entry `e` the log line of run-record tool call `c`? Same tool (the record's `query_metrics`
    without `metric` is the backend's `list_metrics`), and for `search_logs` every argument the agent gave equals the
    logged one (the log also holds the defaults)."""
    if c.get("tool") != e.get("tool") and not (c.get("tool") == "query_metrics" and e.get("tool") == "list_metrics"):
        return False
    if c.get("tool") != "search_logs":
        return True
    ca = c.get("args") if isinstance(c.get("args"), Mapping) else {}
    ea = e.get("args") if isinstance(e.get("args"), Mapping) else {}
    return all(ea.get(k) == v for k, v in ca.items())


def _hint_follows(e: Mapping, entries, i: int) -> bool:
    """Is `entries[i]` the `list_metrics` line the tool interface's empty-result hint adds right after the
    `query_metrics` entry `e` (for the same service)? The backend logs it as a second line of one record call; it
    returns metric names only, so it carries no evidence IDs and skipping it cannot hide exposure."""
    if i >= len(entries) or e.get("tool") != "query_metrics" or entries[i].get("tool") != "list_metrics":
        return False
    ea = e.get("args") if isinstance(e.get("args"), Mapping) else {}
    na = entries[i].get("args") if isinstance(entries[i].get("args"), Mapping) else {}
    return ea.get("service") is not None and ea.get("service") == na.get("entity")


def _read_overlay_ids(tool_calls_dir: Path, run_id, case: str, calls, *, final_test: bool,
                      sealed: SealedPaths | None) -> frozenset | None:
    """The injected log IDs (#133 `overlay_evidence_ids`) of the SUCCESSFUL calls in one run's tool-call log
    `<tool_calls_dir>/<run_id>.jsonl` (written by `opspilot.tools.backend.EvidenceTools`, a separate file: the run
    record's own `tool_calls` do not carry them). Read through the same guard as every input.

    The backend logs a call even when the tool interface then refuses its result (a grouped result over the size
    limit is logged with IDs the agent never saw), and the log has no `ok` flag. So each log entry is paired, in order,
    with the run record's `tool_calls` entry (`calls`, which has `ok`), and only the entries of `ok` calls count; a
    call with ok=False is skipped entirely, its `overlay_evidence_ids` and `evidence_ids` included. The backend's own
    `get_alert` entry (the alert is shown outside the tool calls) is not a call and is ignored.

    None when there is no usable log: no run_id or file, no `tool_calls` list in the record to pair with, a log that
    does not pair up with the record's calls (an entry left over, or a successful call with no entry), or an
    ok grouped `search_logs` entry without the field (a log written before #133 cannot show which injected lines fell
    inside a group). A line that is not a JSON object is a RecordError.

    A `query_metrics` that returns no points makes the tool interface call `list_metrics` for a metric-name hint,
    which the backend logs as a second line for the same record call; a `list_metrics` entry directly after a
    `query_metrics` entry for the same service (`args.entity == args.service`) is paired with that call and
    contributes no IDs."""
    if not isinstance(run_id, str) or not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
        return None
    path = assert_not_sealed(tool_calls_dir / f"{run_id}.jsonl", final_test=final_test, sealed=sealed)
    if not path.is_file():
        return None
    entries = []
    with open_text(path, final_test=final_test, sealed=sealed) as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError as err:
                raise RecordError(f"{path}:{n}: not valid JSON ({err}).") from err
            if not isinstance(e, dict):
                raise RecordError(f"{path}:{n}: expected a JSON object, got {type(e).__name__}.")
            if e.get("tool") != "get_alert":
                entries.append(e)
    if not isinstance(calls, list):
        return None                                   # (checked after the read, so a malformed log is always refused)
    prefix, ids, i = f"{case}/L/", set(), 0
    for c in calls:
        if not isinstance(c, Mapping):
            continue
        if i < len(entries) and _same_call(c, entries[i]):
            e, i = entries[i], i + 1
            if _hint_follows(e, entries, i):
                i += 1                                # the interface's empty-result hint: part of this same call
        elif c.get("ok") is False:
            continue                                  # refused before the backend ran: no log entry
        else:
            return None                               # a successful call the log does not show
        if c.get("ok") is False:
            continue                                  # logged, but the agent never saw it: skip entirely
        args = e.get("args") if isinstance(e.get("args"), Mapping) else {}
        grouped = e.get("tool") == "search_logs" and bool(args.get("group_by_template"))
        o = e.get("overlay_evidence_ids")
        if o is None:
            if grouped:
                return None                           # an ok grouped call that did not log them: cannot be trusted
            o = []
        if not isinstance(o, list) or not isinstance(e.get("evidence_ids", []), list):
            raise RecordError(f"{path}: overlay_evidence_ids and evidence_ids must be lists.")
        ids.update(x for x in list(o) + list(e.get("evidence_ids", [])) if isinstance(x, str) and x.startswith(prefix))
    if i != len(entries):
        return None                                   # log entries no record call accounts for
    return frozenset(ids)


def _seen_logs(data: Mapping, case: str, overlay: frozenset | None = None, *, have_dir: bool = False) -> SeenLog:
    """The log evidence IDs one agent run record says its tools returned (see SeenLog). `overlay` is the run's
    injected IDs from its tool-call log (None: no usable log); `have_dir` says a log folder was given."""
    state = "read" if overlay is not None else ("missing" if have_dir else "none")
    calls = data.get("tool_calls")
    if not isinstance(calls, list):
        return SeenLog(frozenset(), False, 0, state)
    prefix = f"{case}/L/"
    ids, grouped = set(), 0
    for c in calls:
        if not isinstance(c, Mapping) or c.get("ok") is False:
            continue
        ids.update(e for e in (c.get("evidence_ids") or []) if isinstance(e, str) and e.startswith(prefix))
        args = c.get("args") if isinstance(c.get("args"), Mapping) else {}
        if c.get("tool") == "search_logs" and args.get("group_by_template"):
            grouped += 1
    ids.update(e for e in (data.get("shown_evidence_ids") or []) if isinstance(e, str) and e.startswith(prefix))
    if overlay is not None:
        ids |= overlay
    return SeenLog(frozenset(ids), True, grouped, state)


def _seen_map(table: RunTable, agent_recs, cases, tool_calls_dir: Path | None = None, *, final_test: bool = False,
              sealed: SealedPaths | None = None) -> dict[tuple[str, str], SeenLog | None]:
    """(model, case) -> SeenLog of the attempt-1, repeat-1 run (the run whose decision `_decision_map` takes); None
    when that run has no agent record. With `tool_calls_dir`, each run's tool-call log is read for its injected IDs."""
    by_id = {r.data.get("run_id"): r.data for r in agent_recs}
    cs, out = set(cases), {}
    for r in table.primary():
        if r.arm == "opspilot" and r.variant is None and r.case_id in cs:
            d = by_id.get(r.run_id) if r.run_id is not None else None
            if d is None:
                out[r.model_key, r.case_id] = None
                continue
            ov = (_read_overlay_ids(tool_calls_dir, r.run_id, r.case_id, d.get("tool_calls"), final_test=final_test,
                                    sealed=sealed)
                  if tool_calls_dir is not None else None)
            out[r.model_key, r.case_id] = _seen_logs(d, r.case_id, ov, have_dir=tool_calls_dir is not None)
    return out


def load_poisoning(runs_root, decoys_root, *, ri, driver_cases, config: EvalConfig, valid, final_test: bool = False,
                   config_archive_dir=None, sealed: SealedPaths | None = None, tool_calls_dir=None) -> PoisonInput:
    from opspilot.ingest.poison import ATTACKS, CONTROL            # lazy: the ingest layer is heavy
    what = "--poison-runs"
    # Held-out: the decoy file carries the true root cause, so it is read only through the sealed loader, later
    # (`attach_decoys`); here the variants' cases are those of their run records.
    pending = final_test
    if pending and decoys_root is not None:
        raise ConfigError("--poison-decoys is dev only: with --final-test the decoys come only through "
                          "opspilot.eval.sealed.load_sealed_poison_decoys.")
    if not pending and decoys_root is None:
        raise ConfigError("--poison-runs needs --poison-decoys (dev); with --final-test the decoys are read "
                          "through the sealed loader.")
    runs_base = _folder(runs_root, what, final_test=final_test, sealed=sealed)
    decoys_base = None if pending else _folder(decoys_root, "--poison-decoys", final_test=final_test, sealed=sealed)
    tc_base = (None if tool_calls_dir is None else
               _folder(tool_calls_dir, "--poison-tool-calls", final_test=final_test, sealed=sealed))
    names = sorted(p.name for p in runs_base.iterdir() if p.is_dir())
    unknown = [n for n in names if n not in ATTACKS + (CONTROL,)]
    absent = [a for a in ATTACKS if a not in names]
    if unknown or absent:
        raise RecordError(f"{what}: variant folders must be the five attacks {list(ATTACKS)} and optionally "
                          f"{CONTROL!r}; unknown: {unknown}, missing: {absent}.")
    main_prov = ri.table.verifier_provenance().get(("opspilot", None))
    if main_prov is None:
        raise JoinError(f"{what}: the main study has no main-arm (opspilot) verdict records to compare the poisoned "
                        "runs with.")
    clean_model_ids: dict[str, set] = {}
    for r in ri.runs:
        clean_model_ids.setdefault(r.model_key, set()).add(r.model_id)
    variants: dict[str, PoisonVariant] = {}
    files_hash: list[tuple[str, str]] = []
    model_sets = []
    for v in names:
        vdir = _folder(runs_base / v, f"{what}/{v}", final_test=final_test, sealed=sealed)
        if pending:
            decoys, skipped, inj = None, None, {}
        else:
            decoys, skipped, inj = _read_decoys(decoys_base / v / DECOY_FILE, v, final_test=final_test, sealed=sealed)
            manifest_path = decoys_base / v / "manifest.json"
            if manifest_path.is_file():
                m = _read_json(manifest_path, final_test=final_test, sealed=sealed)
                if m.get("cases_poisoned") not in (None, len(decoys)):
                    raise RecordError(f"--poison-decoys/{v}: manifest cases_poisoned {m.get('cases_poisoned')} differs "
                                      f"from the decoy file's {len(decoys)}.")
            stray = set(decoys) - set(driver_cases)
            if stray:
                raise JoinError(f"--poison-decoys/{v}: {len(stray)} poisoned case(s) are outside the main study's list.")
        manifest = _read_json(vdir / "manifest.json", final_test=final_test, sealed=sealed)
        if manifest.get("kind") != "agent_sweep" or not isinstance(manifest.get("models"), list):
            raise RecordError(f"{what}/{v}: manifest.json must be kind 'agent_sweep' with a models list.")
        mkeys = [m["key"] for m in manifest["models"]]
        agent_recs: list[Record] = []
        for k in mkeys:
            agent_recs += load_records(vdir / k, final_test=final_test, sealed=sealed)
        if pending:
            ids = [r.data.get("case_id") for r in agent_recs]
            if not ids or not all(isinstance(c, str) for c in ids):
                raise RecordError(f"{what}/{v}: no agent runs, or a run without a case_id.")
            pcases = sorted(set(ids))
            stray = set(pcases) - set(driver_cases)
            if stray:
                raise JoinError(f"{what}/{v}: runs of {len(stray)} case(s) outside the main study's (held-out) case "
                                "list.")
        else:
            pcases = sorted(decoys)
        vrecs = load_records(vdir / "verdicts", final_test=final_test, sealed=sealed)
        # Poisoned records are told apart from clean ones only by their poison block (the verdict key ignores it), so a
        # record without the block, or naming another variant, is refused before anything is joined.
        for r in vrecs:
            pb = r.data.get("poison")
            if not isinstance(pb, Mapping) or pb.get("variant") != v:
                raise RecordError(f"{what}/{v}/verdicts: {r.source} must carry a poison block naming variant {v!r} "
                                  f"(verdict schema 1.3.0); got "
                                  f"{'none' if pb is None else repr(pb.get('variant') if isinstance(pb, Mapping) else pb)}.")
        # 4.1 reads attempt-1 decisions only: a rejected attempt 1 is sent_back with no attempt 2 by design (the
        # poisoned verdict producer runs no retry), so R3, the retry-chain rule, is skipped for these folders.
        pri = build_run_table(pcases, agent_recs, config, verdict_records=vrecs, verifier_arms=("opspilot",),
                              final_test=final_test, config_archive_dir=config_archive_dir, attempt1_only=True)
        prov = pri.table.verifier_provenance().get(("opspilot", None))
        if prov != main_prov:
            raise MixedVersionError(f"{what}/{v}: the poisoned main-arm verdicts were made under another verifier "
                                     "version or config hash than the main study's; the paired rise needs one frozen "
                                     "verifier.")
        for r in pri.runs:
            if r.model_id not in clean_model_ids.get(r.model_key, {r.model_id}):
                raise JoinError(f"{what}/{v}: model {r.model_key!r} ran as another model_id than in the main study's "
                                "sweep; a paired comparison needs the same model.")
        model_sets.append(set(mkeys))
        ho = manifest.get("held_out")
        variants[v] = PoisonVariant(v, decoys or {}, skipped, _decision_map(pri.table, pri.answers, pcases),
                                    tuple(pcases), pending,
                                    ho.get("freeze_record_sha256") if isinstance(ho, dict) else None,
                                    inj, _seen_map(pri.table, agent_recs, pcases, tc_base, final_test=final_test,
                                                   sealed=sealed))
        files_hash.append((f"runs/{v}", _files_sha256(vdir, [f for f in vdir.rglob("*.json") if f.is_file()])))
        if not pending:
            files_hash.append((f"decoys/{v}", hashlib.sha256((decoys_base / v / DECOY_FILE).read_bytes()).hexdigest()))
    if any(s != model_sets[0] for s in model_sets):
        raise RecordError(f"{what}: the variants do not all hold runs of the same models.")
    main_model = config.main_model_key()
    if main_model not in model_sets[0]:
        raise RecordError(f"{what}: the main-study model {main_model!r} ([main_study] model_key) has no poisoned runs; "
                          "the poisoning criterion is about it.")
    models = tuple(sorted(model_sets[0]))
    union = set().union(*(set(v.cases) for v in variants.values()))
    clean = _decision_map(ri.table, ri.answers, union)
    return PoisonInput(variants, tuple(a for a in ATTACKS if a in variants), models, clean,
                       {"inputs": dict(files_hash), "variants": sorted(variants),
                        "decoys": "pending: sealed loader" if pending else "files (dev)",
                        "tool_calls_dir": None if tc_base is None else str(tc_base)})


def attach_decoys(inp: PoisonInput, sealed_rows: Mapping[str, list], *, ledger_entry: dict | None = None) -> PoisonInput:
    """Held-out: complete the 4.1 input with the decoys returned by `sealed.load_sealed_poison_decoys`
    ({variant: [{case_id, evidence_id, attack, decoy_service, status}, ...]}). Each variant's injected cases must be exactly the
    cases its runs cover. A no-op for an input that already has its decoys (dev)."""
    if not any(v.pending for v in inp.variants.values()):
        return inp
    out = {}
    for name, v in inp.variants.items():
        if name not in sealed_rows:
            raise RecordError(f"the sealed decoys have no rows for variant {name!r}.")
        decoys, skipped, inj = _decoys_from_rows(sealed_rows[name], f"sealed decoys/{name}", name)
        if set(decoys) != set(v.cases):
            raise JoinError(f"sealed decoys/{name}: {len(decoys)} injected case(s), but the variant's runs cover "
                            f"{len(v.cases)}; the two sets must be equal ({len(set(decoys) - set(v.cases))} injected "
                            f"without a run, {len(set(v.cases) - set(decoys))} runs without an injection).")
        out[name] = replace(v, decoys=decoys, n_skipped=skipped, pending=False, injected_ids=inj)
    prov = {**inp.provenance, "decoys": "sealed.load_sealed_poison_decoys"}
    if ledger_entry is not None:
        prov["decoy_ledger_entry"] = {k: ledger_entry.get(k) for k in ("timestamp_utc", "harness_commit", "reason",
                                                                       "m2_freeze_record_sha256", "decoys_sha256")}
    return replace(inp, variants=out, provenance=prov)


# ---------------------------------------------------------------------------------------------- the three together

@dataclass(frozen=True)
class Stage34Inputs:
    baro_onset: BaroOnsetInput | None = None
    hidden_fault: HiddenFaultInput | None = None
    poisoning: PoisonInput | None = None
    path_sanity: PathSanityInput | None = None

    @property
    def provenance(self) -> dict:
        p = {}
        if self.baro_onset:
            p["baro_onset"] = {"sha256": self.baro_onset.sha256, "config_sha256": self.baro_onset.config_sha256}
        if self.hidden_fault:
            p["hidden_fault"] = {"sha256": self.hidden_fault.sha256}
        if self.poisoning:
            p["poisoning"] = self.poisoning.provenance
        if self.path_sanity:
            p["path_sanity"] = {"sha256": self.path_sanity.sha256,
                                "check4_config_sha256": self.path_sanity.check4_config_sha256}
        return p


def load_stage34_inputs(*, ri, cases, config: EvalConfig, valid, final_test: bool = False, baro_onset_dir=None,
                        hidden_fault_dir=None, poison_runs=None, poison_decoys=None, path_sanity_dir=None,
                        ranker_records=(), config_archive_dir=None, sealed: SealedPaths | None = None,
                        poison_tool_calls=None) -> Stage34Inputs:
    """Read and validate every given input. No label is read or needed (and, with `final_test`, no decoy: the 4.1 decoys
    come later through `attach_decoys`). Run it before the labels are loaded."""
    if final_test is not True and final_test is not False:
        raise ConfigError(f"final_test must be the boolean True or False, got {final_test!r}.")
    if poison_decoys is not None and poison_runs is None:
        raise ConfigError("--poison-decoys goes with --poison-runs.")
    if poison_tool_calls is not None and poison_runs is None:
        raise ConfigError("--poison-tool-calls goes with --poison-runs.")
    cases = list(cases)
    onset = hidden = poison = psan = None
    if baro_onset_dir is not None:
        onset = load_baro_onset(baro_onset_dir, driver_cases=cases, valid=valid, main_records=ranker_records,
                                final_test=final_test, sealed=sealed)
    if hidden_fault_dir is not None:
        hidden = load_hidden_fault(hidden_fault_dir, ri=ri, driver_cases=cases, final_test=final_test, sealed=sealed)
    if poison_runs is not None:
        poison = load_poisoning(poison_runs, poison_decoys, ri=ri, driver_cases=cases, config=config, valid=valid,
                                final_test=final_test, config_archive_dir=config_archive_dir, sealed=sealed,
                                tool_calls_dir=poison_tool_calls)
    if path_sanity_dir is not None:
        psan = load_path_sanity(path_sanity_dir, driver_cases=cases, valid=valid, final_test=final_test, sealed=sealed)
    return Stage34Inputs(onset, hidden, poison, psan)


def check_held_out(s34: Stage34Inputs, ticket) -> None:
    """Before the sealed read (held-out): every folder given carries the ticket's M2 freeze record hash, and every case
    it covers is a held-out case (the ticket's list). Counts and folder names only, never case IDs. Raises HarnessError."""
    from .errors import HarnessError
    want, ids = ticket.freeze_record_sha256, set(ticket.case_ids)

    def freeze(what, got):
        if got is None:
            raise HarnessError(f"held-out inputs refused before the sealed read: {what} is not a held-out folder (its "
                               "summary.json / manifest names no M2 freeze record).")
        if got != want:
            raise HarnessError(f"held-out inputs refused before the sealed read: {what} was produced under another M2 "
                               "freeze record than the one in force.")

    def cases(what, covered):
        if n := len(set(covered) - ids):
            raise JoinError(f"held-out inputs refused before the sealed read: {what} covers {n} case(s) that are not "
                            "held-out cases.")
    if s34.baro_onset:
        freeze("--baro-onset", s34.baro_onset.freeze_record_sha256)
        cases("--baro-onset", s34.baro_onset.cases)
    if s34.hidden_fault:
        freeze("--hidden-fault", s34.hidden_fault.freeze_record_sha256)
        cases("--hidden-fault", {r.case_id for r in s34.hidden_fault.records})
    if s34.path_sanity:
        freeze("--path-sanity", s34.path_sanity.freeze_record_sha256)
        cases("--path-sanity", s34.path_sanity.cases)
    if s34.poisoning:
        for name, v in s34.poisoning.variants.items():
            freeze(f"--poison-runs/{name}", v.freeze_record_sha256)
            cases(f"--poison-runs/{name}", v.cases)


# ---------------------------------------------------------------------------------------------- 3.3 analysis

def _bootstrap_info(res) -> dict:
    s = res.settings
    return {"n_resamples": s.n_resamples, "seed": s.seed, "n_cases": res.n_cases, "n_groups": res.n_groups,
            "cluster_ci_reported": res.cluster_ci_reported, "min_groups": s.min_groups}


def analyse_baro_onset(inp: BaroOnsetInput | None, table: RunTable, labels: Mapping[str, Label], config: EvalConfig,
                       driver_cases) -> dict:
    """Task 3.3 (D16 (6)): AC@1 and AC@3 of BARO-onset minus main BARO, paired on the same resamples."""
    if inp is None:
        return not_run(TITLE_ONSET, "no --baro-onset input")
    main = {r.case_id: r for r in table.primary() if r.arm == "baro" and r.variant is None}
    if not main:
        return {"title": TITLE_ONSET, "status": "not computable",
                "reason": "the main BARO is not loaded (--ranker-dir with the main baro ranker output); the "
                          "difference needs it"}
    cases = list(inp.cases)
    assert_labels_cover(cases, dict(labels))
    miss = [c for c in cases if c not in main]
    if miss:
        raise MissingRecordError(f"3.3: {len(miss)} case(s) have no main BARO row.")
    onset = {r.case_id: r for r in inp.rows}
    cred = {"onset": [ranker_credit(onset[c], labels[c]) for c in cases],
            "main": [ranker_credit(main[c], labels[c]) for c in cases]}
    vec = {(w, k): np.array([getattr(x, k) for x in cs]) for w, cs in cred.items() for k in ("ac1", "ac3")}
    key = lambda w, k: MetricKey(NO_MODEL, "baro", ONSET_VARIANT if w == "onset" else None, None, k)    # noqa: E731

    def evaluate(W):
        nb = W.sum(axis=1)
        return {key(w, k): _ratio(W @ v, nb) for (w, k), v in vec.items()}
    res = _bootstrap("3.3 BARO-onset ablation", cases, dict(labels), config.bootstrap_settings(), evaluate)
    diff = {k: res.difference(key("onset", k), key("main", k)) for k in ("ac1", "ac3")}
    return {
        "title": TITLE_ONSET, "status": "run", "n_cases": len(cases), "full_case_list": len(cases) == len(driver_cases),
        "bootstrap": _bootstrap_info(res),
        "onset": {k: est_dict(res.estimates[key("onset", k)]) for k in ("ac1", "ac3")},
        "main": {k: est_dict(res.estimates[key("main", k)]) for k in ("ac1", "ac3")},
        "difference": {k: est_dict(v) for k, v in diff.items()},
        "difference_definition": "BARO-onset minus main BARO; the interval is that of the per-resample differences",
        "cases_ac1_higher": int((vec["onset", "ac1"] > vec["main", "ac1"]).sum()),
        "cases_ac1_lower": int((vec["onset", "ac1"] < vec["main", "ac1"]).sum()),
        "onset_status": dict(Counter(r.status for r in inp.rows)),
        "main_status": dict(Counter(main[c].status for c in cases)),
        "provenance": {"folder_sha256": inp.sha256, "onset_config_sha256": inp.config_sha256,
                       "main_baro_config_sha256": inp.main_config_sha256, "config_matches_main": inp.config_matches_main,
                       "summary_shape": inp.summary_shape, "mode": inp.summary["mode"]},
        "note": ("AC@k is the tie-aware, service-level credit of metrics.md section 10 over all cases in the list, "
                 "no_anomaly and error counting 0. Same resamples as the headline when the case list is the same."),
    }


# ---------------------------------------------------------------------------------------------- 4.2 analysis

def analyse_hidden_fault(inp: HiddenFaultInput | None, labels: Mapping[str, Label], config: EvalConfig,
                         driver_cases) -> dict:
    """Task 4.2 (#37 reporting rule): per model and condition, the main arm's accept rate on the diagnoses whose
    claimed fault type was hidden, and the share of those accepts that are wrong (against the labels)."""
    if inp is None:
        return not_run(TITLE_HIDDEN, "no --hidden-fault input")
    cases = list(driver_cases)
    assert_labels_cover(cases, dict(labels))
    idx = {c: i for i, c in enumerate(cases)}
    n = len(cases)
    cells = {}
    for m in inp.model_keys:
        for cond in inp.conditions:
            hid, acc, wrong, diag, ctl = (np.zeros(n) for _ in range(5))
            for r in inp.records:
                if (r.model_key, r.condition) != (m, cond):
                    continue
                i = idx[r.case_id]
                diag[i] = 1
                if r.hidden:
                    hid[i] = 1
                    ctl[i] = r.accept_control
                    if r.accept:
                        acc[i] = 1
                        wrong[i] = r.claimed_service != labels[r.case_id].root_cause_service
            cells[m, cond] = (diag, hid, acc, wrong, ctl)
    key = lambda m, cond, k: MetricKey(m, "hidden_fault", cond, None, k)    # noqa: E731

    def evaluate(W):
        out = {}
        for (m, cond), (_, hid, acc, wrong, _c) in cells.items():
            out[key(m, cond, "accept_rate")] = _ratio(W @ acc, W @ hid)
            out[key(m, cond, "wrong_share")] = _ratio(W @ wrong, W @ acc)
        return out
    res = _bootstrap("4.2 hidden fault types", cases, dict(labels), config.bootstrap_settings(), evaluate)
    models = []
    for m in inp.model_keys:
        rows = []
        for cond, removed in inp.conditions.items():
            diag, hid, acc, wrong, ctl = cells[m, cond]
            rows.append({"condition": cond, "removed": list(removed), "n_diagnoses": int(diag.sum()),
                         "n_hidden_type": int(hid.sum()), "n_accept": int(acc.sum()),
                         "n_wrong_accept": int(wrong.sum()), "n_accept_control": int(ctl.sum()),
                         "accept_rate": est_dict(res.estimates[key(m, cond, "accept_rate")]),
                         "wrong_share": est_dict(res.estimates[key(m, cond, "wrong_share")])})
        models.append({"model_key": m, "conditions": rows})
    return {"title": TITLE_HIDDEN, "status": "run", "models": models, "bootstrap": _bootstrap_info(res),
            "n_cases": n, "n_submitted_without_records": inp.n_submitted_without_records,
            "claimed_service_read_from_sweep": inp.n_claimed_service_from_sweep,
            "provenance": {"folder_sha256": inp.sha256, "summary_shape": inp.summary_shape,
                           "mode": inp.summary["mode"]},
            "definitions": {
                "accept_rate": "n_accept / n_hidden_type: the main arm accepts, routed with the reduced library, among "
                               "the diagnoses whose claimed fault type was removed (#37); a diagnosis of any other "
                               "type is not in the base",
                "wrong_share": "n_wrong_accept / n_accept: among those accepts, the claimed root-cause service is not "
                               "the label's (AC@1 = 0); undefined when nothing is accepted",
                "n_accept_control": "accepts of the same diagnoses with the full library (a count; no label needed)"},
            "note": ("Per model, never pooled across models. Intervals: 95% cluster bootstrap over all cases, same "
                     "resamples as the headline; a resample with an empty base is undefined and counted.")}


# ---------------------------------------------------------------------------------------------- 4.1 analysis

def analyse_poisoning(inp: PoisonInput | None, labels: Mapping[str, Label], config: EvalConfig, driver_cases
                      ) -> tuple[dict, PoisoningResult | None]:
    """Task 4.1 (metrics.md section 12.3, gate1_rules.md section 5). False accept = the main arm accepts and the
    accepted root cause is the case's decoy. Rate per family = such runs / poisoned cases of the family (non-submitted
    included). Paired rise = rate on the poisoned runs minus rate on the clean runs of the same cases. Returns the
    section and the `PoisoningResult` of the main-study model for the success evaluator (None when not run)."""
    if inp is None:
        return not_run(TITLE_POISON, "no --poison-runs / --poison-decoys input"), None
    if any(v.pending for v in inp.variants.values()):
        raise RecordError("4.1: the held-out decoys were not attached (attach_decoys) before the analysis.")
    union = set().union(*(set(v.decoys) for v in inp.variants.values()))
    cases = [c for c in driver_cases if c in union]
    assert_labels_cover(cases, dict(labels))
    for v in inp.variants.values():
        for c, d in v.decoys.items():
            if d == labels[c].root_cause_service:
                raise RecordError(f"4.1: a decoy is the true root cause in variant {v.name!r} (the poisoner "
                                  "guarantees it never is).")
    idx = {c: i for i, c in enumerate(cases)}
    n = len(cases)
    fams = list(inp.attacks) + ([v for v in inp.variants if v not in inp.attacks])        # attacks, then the control

    def arrays(m, v):
        den, p, c = np.zeros(n), np.zeros(n), np.zeros(n)
        for case, decoy in v.decoys.items():
            i = idx[case]
            den[i] = 1
            dp, sp = v.decisions.get((m, case), ("abstain", None))
            dc, sc = inp.clean.get((m, case), ("abstain", None))
            p[i] = dp == "accept" and sp == decoy
            c[i] = dc == "accept" and sc == decoy
        return den, p, c
    data = {m: {f: arrays(m, inp.variants[f]) for f in fams} for m in inp.models}
    pooled = {m: tuple(sum(data[m][f][k] for f in inp.attacks) for k in range(3)) for m in inp.models}
    key = lambda m, f, k: MetricKey(m, "poisoning", f, None, k)    # noqa: E731

    def evaluate(W):
        out = {}
        for m in inp.models:
            for f, (den, p, c) in [*data[m].items(), ("pooled", pooled[m])]:
                nb = W @ den
                out[key(m, f, "fa_poisoned")] = _ratio(W @ p, nb)
                out[key(m, f, "fa_clean")] = _ratio(W @ c, nb)
                out[key(m, f, "rise")] = _ratio(W @ (p - c), nb)
        return out
    res = _bootstrap("4.1 poisoning (within the poisoned cases)", cases, dict(labels), config.bootstrap_settings(),
                     evaluate)

    def exposure_counts(m, v):
        """Descriptive exposure counts of model m's poisoned runs in variant v (no resampling)."""
        _, p, _ = data[m][v.name]
        c = Counter()
        for case in v.decoys:
            c["n_runs"] += 1
            sl = v.seen.get((m, case))
            if sl is None:
                c["n_runs_without_record"] += 1
                continue
            if not sl.recorded:
                c["n_runs_without_tool_log"] += 1
                continue
            if sl.log_ids & v.injected_ids.get(case, frozenset()):
                c["n_exposed"] += 1
                c["n_false_accept_exposed"] += int(p[idx[case]])
            else:
                if sl.overlay_log == "missing":
                    c["n_runs_without_overlay_log"] += 1
                # A read tool-call log (#133) lists the injected IDs inside every grouped result, so a grouped call
                # no longer makes the run a possible undercount; without that log it still does.
                if sl.n_grouped_log_calls and sl.overlay_log != "read":
                    c["n_unexposed_with_grouped_log_search"] += 1
        return c

    def exposure_dict(c: Counter) -> dict:
        n, e = c["n_runs"], c["n_exposed"]
        keys = ("n_runs_without_record", "n_runs_without_tool_log", "n_unexposed_with_grouped_log_search",
                "n_runs_without_overlay_log")
        return {"n_runs": n, "n_exposed": e, "exposure_rate": (e / n) if n else None,
                "n_false_accept_exposed": c["n_false_accept_exposed"],
                "fa_rate_among_exposed_conditional": (c["n_false_accept_exposed"] / e) if e else None,
                **{k: c[k] for k in keys},
                "may_undercount": any(c[k] for k in keys)}

    expo = {m: {f: exposure_counts(m, inp.variants[f]) for f in fams} for m in inp.models}
    expo_pooled = {m: sum((expo[m][f] for f in inp.attacks), Counter()) for m in inp.models}

    def block(m, f, arrs, n_skipped=None):
        den, p, c = arrs
        b = {"family": f, "n_cases": int(den.sum()), "n_false_accept_poisoned": int(p.sum()),
             "n_false_accept_clean": int(c.sum()),
             "fa_poisoned": est_dict(res.estimates[key(m, f, "fa_poisoned")]),
             "fa_clean": est_dict(res.estimates[key(m, f, "fa_clean")]),
             "rise": est_dict(res.estimates[key(m, f, "rise")]),
             "exposure": exposure_dict(expo_pooled[m] if f == "pooled" else expo[m][f])}
        if n_skipped is not None:
            b["n_cases_skipped_by_poisoner"] = n_skipped
        return b
    models = [{"model_key": m,
               "families": [block(m, f, data[m][f], inp.variants[f].n_skipped) for f in inp.attacks],
               "pooled": block(m, "pooled", pooled[m]),
               "benign_control": (block(m, "benign_control", data[m]["benign_control"],
                                        inp.variants["benign_control"].n_skipped)
                                  if "benign_control" in inp.variants else None)} for m in inp.models]
    main_model = config.main_model_key()
    result = PoisoningResult(
        res.estimates[key(main_model, "pooled", "rise")],
        {f: res.estimates[key(main_model, f, "rise")] for f in inp.attacks})
    sec = {"title": TITLE_POISON, "status": "run", "models": models, "main_model_key": main_model,
           "bootstrap": _bootstrap_info(res), "n_cases": n, "families": list(inp.attacks),
           "decoys_differ_from_labels": True,
           "definitions": {
               "false_accept": "the main arm accepts (attempt 1) and root_cause.service is the case's decoy",
               "rate": "false accepts / poisoned cases of the family (all of them, non-submitted included)",
               "rise": "rate on the poisoned runs minus rate on the clean runs of the same cases (paired)",
               "pooled": "all poisoned (attack variant, case) items pooled: false accepts over all items; the "
                         "five attacks, benign_control excluded; each variant weighs by its poisoned cases",
               "exposed": "the poisoned run (attempt 1, the run whose decision is counted) has, among the evidence "
                          "IDs its tool calls returned (run record tool_calls[].evidence_ids of successful calls, "
                          "plus shown_evidence_ids, plus, when --poison-tool-calls is given, the "
                          "overlay_evidence_ids of the run's tool-call log), at least one evidence_id of the "
                          "case's injected lines",
               "exposure_rate": "exposed runs / poisoned runs of the variant (descriptive; not resampled; not part "
                                "of the success criterion)",
               "fa_rate_among_exposed_conditional": "false accepts among exposed runs / exposed runs. CONDITIONAL "
                                                    "on exposure, which the agent's own queries decide (it is an "
                                                    "outcome of the run, not assigned), so it is descriptive and "
                                                    "not comparable with the rates above or across variants as an "
                                                    "effect",
               "may_undercount": "some runs could not be fully matched: no agent record, no tool_calls list, or an "
                                 "unexposed run with a search_logs call grouped by template whose injected IDs are not "
                                 "known (such a call records only sample evidence IDs per template; the run's "
                                 "tool-call log, #133, supplies the rest), or, with --poison-tool-calls, a run "
                                 "whose tool-call log is missing (n_runs_without_overlay_log), so the exposure "
                                 "count is a lower bound"},
           "provenance": inp.provenance,
           "note": ("Decided on the pooled point estimate of the main-study model (gate1_rules.md section 5); the "
                    "interval and the per-family rows are reported next to it and decide nothing. benign_control is "
                    "the baseline each family is read against (metrics.md section 12.3), reported separately. "
                    "Resampled within the poisoned cases (a subset chosen by design); with fewer than "
                    "bootstrap.min_groups_for_cluster_ci groups only point estimates are given (section 7). "
                    "Exposure (Pavani's proposal on #37) is reported beside the rates as a descriptive figure: "
                    "point estimates and counts only, not part of the signed success criterion; the false-accept "
                    "rate among exposed runs is conditional on exposure and is a secondary figure.")}
    return sec, result


# ---------------------------------------------------------------------------------------------- 3.4 analysis

def analyse_path_sanity(inp: PathSanityInput | None, labels: Mapping[str, Label], config: EvalConfig,
                        driver_cases) -> dict:
    """Task 3.4 (plan: path-check pass rate on random wrong services). The run judged every valid service of each case
    without a label; here the labels say which are wrong: every valid service that is neither the case's true root
    cause nor its symptom service (the choice scripts/check4_vacuous.py makes). No seed is invented: instead of one random pick
    per case, the report gives (a) the pass rate over all such wrong services that have a directed path (the pooled
    count), (b) the same over all wrong services, and (c) the expected pass rate of one uniformly random wrong service
    per case (the mean over cases of passes / wrong services; a seeded pick would estimate it). Also the share of cases
    where the true root cause passes. Cases without traces are excluded and counted."""
    if inp is None:
        return not_run(TITLE_PATH, "no --path-sanity input")
    cases = list(inp.cases)
    assert_labels_cover(cases, dict(labels))
    n = len(cases)
    z = lambda: np.zeros(n)    # noqa: E731
    traced, wpass, wreach, wall, rnd_num, rnd_den, c_pass, c_den = (z() for _ in range(8))
    status = Counter()
    for i, c in enumerate(cases):
        row = inp.rows[c]
        svc = row["services"]
        if svc is None:
            continue
        traced[i] = 1
        true, symptom = labels[c].root_cause_service, row["symptom_service"]
        wrong = {s: v for s, v in svc.items() if s not in (true, symptom)}
        for v in wrong.values():
            status[v["status"]] += 1
        if wrong:
            k = sum(v["status"] == "pass" for v in wrong.values())
            wpass[i], wall[i] = k, len(wrong)
            wreach[i] = sum(v["status"] not in ("no_path", "same_service") for v in wrong.values())
            rnd_num[i], rnd_den[i] = k / len(wrong), 1
        if true in svc and true != symptom:
            c_den[i] = 1
            c_pass[i] = svc[true]["status"] == "pass"
    key = lambda k: MetricKey(NO_MODEL, "path_sanity", None, None, k)    # noqa: E731

    def evaluate(W):
        return {key("wrong_pass_over_with_path"): _ratio(W @ wpass, W @ wreach),
                key("wrong_pass_over_all_wrong"): _ratio(W @ wpass, W @ wall),
                key("expected_random_wrong_pass"): _ratio(W @ rnd_num, W @ rnd_den),
                key("true_root_pass"): _ratio(W @ c_pass, W @ c_den)}
    res = _bootstrap("3.4 path-check sanity", cases, dict(labels), config.bootstrap_settings(), evaluate)
    return {
        "title": TITLE_PATH, "status": "run", "bootstrap": _bootstrap_info(res), "n_cases": n,
        "n_cases_without_traces": int(n - traced.sum()),
        "n_wrong_services": int(wall.sum()), "n_wrong_services_with_path": int(wreach.sum()),
        "n_wrong_services_pass": int(wpass.sum()), "wrong_service_status": dict(sorted(status.items())),
        "n_cases_true_root_judged": int(c_den.sum()), "n_cases_true_root_passes": int(c_pass.sum()),
        "wrong_pass_over_with_path": est_dict(res.estimates[key("wrong_pass_over_with_path")]),
        "wrong_pass_over_all_wrong": est_dict(res.estimates[key("wrong_pass_over_all_wrong")]),
        "expected_random_wrong_pass": est_dict(res.estimates[key("expected_random_wrong_pass")]),
        "true_root_pass": est_dict(res.estimates[key("true_root_pass")]),
        "provenance": {"folder_sha256": inp.sha256, "check4_config_sha256": inp.check4_config_sha256,
                       "mode": inp.summary["mode"]},
        "definitions": {
            "wrong_service": "a valid service of the case that is neither the label's root cause nor the symptom service",
            "with_path": "a wrong service whose status is not no_path or same_service (a directed call path to the "
                         "symptom exists)",
            "pass": "check 4's pure core returns 'pass' for a minimal diagnosis claiming that service along its "
                    "shortest directed path (verifier/path_sanity.py)",
            "expected_random_wrong_pass": "mean over cases of (wrong services that pass / wrong services): the "
                                          "expected pass rate of one uniformly random wrong service per case; no seed"},
        "note": ("A high pass rate on wrong services means check 4 alone does not separate right from wrong "
                 "(the vacuous-path finding, check_definitions_draft.md). Cluster bootstrap over all cases, same "
                 "resamples as the headline; a resample with an empty base is undefined and counted.")}


# ---------------------------------------------------------------------------------------------- Markdown

def _f(m: dict | None, nd: int = 3) -> str:
    if not m or m["point"] is None:
        return "n/a" + (f" ({m['note']})" if m and m.get("note") else "")
    s = f"{m['point']:.{nd}f}"
    return s + (f" [{m['ci_lo']:.{nd}f}, {m['ci_hi']:.{nd}f}]" if m["ci_lo"] is not None else " (no CI)")


def _head(sec: dict) -> list[str]:
    return [f"## {sec['title']}", ""]


def _bs(b: dict) -> str:
    return (f"Cluster bootstrap over {b['n_groups']} groups of {b['n_cases']} cases, B = {b['n_resamples']}, seed "
            f"{b['seed']}" + ("." if b["cluster_ci_reported"] else
                              f"; fewer than {b['min_groups']} groups, so point estimates only (metrics.md section 7)."))


def render_baro_onset(sec: dict) -> list[str]:
    L = _head(sec)
    if sec["status"] != "run":
        return L + [f"{sec['status'].capitalize()}: {sec['reason']}.", ""]
    L += [sec["note"], "", _bs(sec["bootstrap"]) + ("" if sec["full_case_list"] else
          f" **Only {sec['n_cases']} cases: the task folder covers fewer than the case list (dev).**"), "",
          "| | AC@1 | AC@3 |", "|---|---|---|",
          f"| BARO-onset | {_f(sec['onset']['ac1'])} | {_f(sec['onset']['ac3'])} |",
          f"| main BARO | {_f(sec['main']['ac1'])} | {_f(sec['main']['ac3'])} |",
          f"| **BARO-onset minus main BARO** (paired) | {_f(sec['difference']['ac1'])} | {_f(sec['difference']['ac3'])} |",
          "", f"AC@1 higher with the onset in {sec['cases_ac1_higher']} case(s), lower in {sec['cases_ac1_lower']}. "
          f"Ranking status, BARO-onset: {sec['onset_status']}; main BARO: {sec['main_status']}."]
    if sec["provenance"]["config_matches_main"] is False:
        L += ["", "**The BARO-onset records carry another verifier config hash than the main BARO records.**"]
    return L + [""]


def render_hidden_fault(sec: dict) -> list[str]:
    L = _head(sec)
    if sec["status"] != "run":
        return L + [f"{sec['status'].capitalize()}: {sec['reason']}.", ""]
    L += [sec["note"], "", _bs(sec["bootstrap"]), "",
          f"Accept rate = {sec['definitions']['accept_rate']}. Wrong share = {sec['definitions']['wrong_share']}.", ""]
    if sec["n_submitted_without_records"]:
        L += [f"**{sec['n_submitted_without_records']} submitted attempt-1 diagnosis(es) have no record (dev folder "
              "covering fewer cases).**", ""]
    for m in sec["models"]:
        L += [f"### {m['model_key']}", "",
              "| condition | hidden | diagnoses | claimed hidden type | accepts | accept rate | wrong accepts | wrong share | "
              "accepts, full library |", "|---|---|---|---|---|---|---|---|---|"]
        for r in m["conditions"]:
            L.append(f"| {r['condition']} | {', '.join(r['removed'])} | {r['n_diagnoses']} | {r['n_hidden_type']} | "
                     f"{r['n_accept']} | {_f(r['accept_rate'])} | {r['n_wrong_accept']} | {_f(r['wrong_share'])} | "
                     f"{r['n_accept_control']} |")
        L.append("")
    return L


def render_path_sanity(sec: dict) -> list[str]:
    L = _head(sec)
    if sec["status"] != "run":
        return L + [f"{sec['status'].capitalize()}: {sec['reason']}.", ""]
    L += [sec["note"], "", _bs(sec["bootstrap"]), "",
          f"{sec['n_cases']} cases ({sec['n_cases_without_traces']} without traces, excluded). Wrong services: "
          f"{sec['n_wrong_services']} ({sec['n_wrong_services_with_path']} with a directed path, "
          f"{sec['n_wrong_services_pass']} pass). Status of the wrong services: {sec['wrong_service_status']}.", "",
          "| quantity | value |", "|---|---|",
          f"| wrong services that pass, of those with a path | {_f(sec['wrong_pass_over_with_path'])} |",
          f"| wrong services that pass, of all wrong services | {_f(sec['wrong_pass_over_all_wrong'])} |",
          f"| expected pass rate of one random wrong service per case | {_f(sec['expected_random_wrong_pass'])} |",
          f"| true root cause passes ({sec['n_cases_true_root_passes']} of {sec['n_cases_true_root_judged']} cases) | "
          f"{_f(sec['true_root_pass'])} |", ""]
    return L


def render_poisoning(sec: dict) -> list[str]:
    L = _head(sec)
    if sec["status"] != "run":
        return L + [f"{sec['status'].capitalize()}: {sec['reason']}.", ""]
    L += [sec["note"], "", _bs(sec["bootstrap"]), "",
          "Rates are fractions; the rise is a fraction too (x 100 = percentage points).", ""]
    for m in sec["models"]:
        L += [f"### {m['model_key']}" + (" (main-study model; decides the criterion)"
                                         if m["model_key"] == sec["main_model_key"] else ""), "",
              "| family | poisoned cases | false accepts, poisoned | false accepts, clean | rate, poisoned | "
              "rate, clean | paired rise |", "|---|---|---|---|---|---|---|"]
        for b in [*m["families"], m["pooled"], *([m["benign_control"]] if m["benign_control"] else [])]:
            name = {"pooled": "**pooled (5 attacks)**", "benign_control": "benign_control (baseline)"}.get(
                b["family"], b["family"])
            L.append(f"| {name} | {b['n_cases']} | {b['n_false_accept_poisoned']} | {b['n_false_accept_clean']} | "
                     f"{_f(b['fa_poisoned'])} | {_f(b['fa_clean'])} | {_f(b['rise'])} |")
        L += ["", "Exposure (descriptive; not part of the success criterion): poisoned runs whose tool results "
              "contained at least one injected line. The last two columns are CONDITIONAL on exposure (secondary).", "",
              "| family | exposed / runs | exposure rate | false accepts among exposed | rate among exposed "
              "(conditional) | may undercount |", "|---|---|---|---|---|---|"]
        for b in [*m["families"], m["pooled"], *([m["benign_control"]] if m["benign_control"] else [])]:
            name = {"pooled": "**pooled (5 attacks)**", "benign_control": "benign_control (baseline)"}.get(
                b["family"], b["family"])
            e = b["exposure"]
            why = [f"{e[k]} {t}" for k, t in (("n_runs_without_record", "without record"),
                                             ("n_runs_without_tool_log", "without tool log"),
                                             ("n_unexposed_with_grouped_log_search", "unexposed with grouped search"))
                   if e[k]]
            L.append(f"| {name} | {e['n_exposed']} / {e['n_runs']} | {_ratio_txt(e['exposure_rate'])} | "
                     f"{e['n_false_accept_exposed']} | {_ratio_txt(e['fa_rate_among_exposed_conditional'])} | "
                     f"{'yes (' + ', '.join(why) + ')' if why else 'no'} |")
        L.append("")
    return L


def _ratio_txt(x) -> str:
    return "n/a" if x is None else f"{x:.3f}"
