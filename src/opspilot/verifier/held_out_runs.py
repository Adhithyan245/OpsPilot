"""Stage 3 / 4 verifier runs: BARO-onset (3.3), path-check sanity (3.4), hidden-fault (4.2) (owner Rohit).
Doc: docs/verifier/HELD_OUT.md.

    python -m opspilot.verifier.held_out_runs baro-onset   (--held-out | --cases <dev csv>)
    python -m opspilot.verifier.held_out_runs path-sanity  (--held-out | --cases <dev csv>)
    python -m opspilot.verifier.held_out_runs hidden-fault (--held-out | --cases <dev csv>) --sweep-dir <dir> --model-key <k> ...

All three run under the frozen main config (configs/verifier.toml), make no model call, read the store only,
read NO label, and write everything once, at the end.

Held-out mode (--held-out; after M2), in this order (each refuses, exit 2):
  1. Adhi's `open_held_out` (#101): the M2 freeze check FIRST, then the test case IDs.
  2. The reserved list (rule V4); no held-out case may be in it.
  3. hidden-fault only: the sweep is the agent's held-out sweep under the same freeze record, and the
     conditions are signed off (`hidden_fault.CONDITIONS_SIGNED_OFF`).
  4. Run once: one held-out folder per task, `<verifier dir>/heldout/<task>-<config sha12>/`
     (`held_out.claim`: committed marker docs/verifier/held_out/<task>.json, resume only of the same folder,
     under an O_EXCL lock for the whole run); another folder, or a folder that already holds results, is refused.
  5. Every check and BARO get the pass; the freeze check runs again before anything is written.
Dev mode (--cases, dev cases only; to time each run on a few non-reserved dev cases): the reserved list
first, then `load_split` (dev only); output under `<verifier dir>/stage34_dev/<task>-<sha12>-<cases sha12>/`.

What each writes (label-free):
  baro-onset    rankings/<case>.ranking.json, ranker_output/<case>.ranker_output.json  (run_baro variant
                "baro_onset", D9 (d)). The summary counts statuses three ways, each named for its source:
                ranker_output_status_counts (ok / no_anomaly / error, as the records), ranking_status_counts (BARO's
                ok / no_anomaly / abstain) and onset_status_counts (ok / no_onset / cut_off / no_data).
  path-sanity   results/<case>.json: check 4's pure core on EVERY valid service of the case along its shortest
                directed call path (path_sanity.judge_services). The true root cause is dropped in Sonika's
                sealed read, so the "random wrong services" of plan task 3.4 are chosen there.
  hidden-fault  results/<condition>/<model_key>/<case>.json: the full main arm routed with the control and the
                reduced library (run_hidden_fault), per submitted attempt-1 diagnosis of the sweep. The summary's
                `by_condition` is the reporting rule (#37): per condition, the arm's accept rate on the diagnoses
                whose claimed fault type was hidden (`accepted` lists them by model key, case, run ID, claimed root-cause
                service and claimed fault type); every record carries `claimed_root_cause_service`; how many
                of those accepts are wrong comes from Sonika's sealed read, not from here.
  summary.json  counts and provenance.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from opspilot.audit.paths import to_portable, verifier_dir

from . import held_out as H
from . import pilot as P
from .record import CONFIG_PATH, config_hash

TASKS = {"baro-onset": "3.3", "path-sanity": "3.4", "hidden-fault": "4.2"}
DEV_DIR = "stage34_dev"
SUMMARY_FORMAT_VERSION = "1.0.0"


class RunError(P.PilotError):
    """The run cannot run as asked; nothing is written."""


@dataclass
class Prepared:
    task: str
    ticket: object | None
    cases: list[str]
    reserved: frozenset[str]
    out: Path
    sha: str
    entry: dict | None


def prepare(task: str, *, held_out: bool, cases_path=None, eval_config_path=None, reserved_path=None,
            root=None) -> Prepared:
    """The guards common to the three runs (module docstring, steps 1, 2 and 4)."""
    if task not in TASKS:
        raise RunError(f"unknown task {task!r}; one of {sorted(TASKS)}")
    if held_out is not True and held_out is not False:
        raise RunError(f"held_out must be True or False, got {held_out!r}")
    sha = config_hash(CONFIG_PATH)
    if held_out:
        if cases_path is not None:
            raise RunError("--held-out runs every test case; --cases is not allowed.")
        ticket = H.open_pass()                                             # 1. freeze check first
        reserved = H.check_not_reserved(ticket, eval_config_path, reserved_path)   # 2.
        cases = sorted(ticket.case_ids)
        out = H.held_out_root(root) / f"{task}-{sha[:12]}"
        return Prepared(task, ticket, cases, reserved, out, sha, None)
    if cases_path is None:
        raise RunError("dev mode needs --cases (a dev case list); the held-out run uses --held-out.")
    reserved = P.load_reserved(eval_config_path, reserved_path)          # rule V4 first
    from opspilot.eval.io import load_split
    cases = sorted(load_split(cases_path))                               # dev only
    if not cases:
        raise RunError(f"{cases_path}: the case list is empty; refusing.")
    if n := len(set(cases) & reserved):
        raise RunError(f"{n} of the {len(cases)} cases are reserved (D6); refusing.")
    out = verifier_dir(root) / DEV_DIR / f"{task}-{sha[:12]}-{H.cases_sha256(cases)[:12]}"
    return Prepared(task, None, cases, reserved, out, sha, None)


def claim(prep: Prepared, root=None) -> None:
    """Step 4: run once. A folder that holds results is refused; held-out: `held_out.claim` (the caller holds
    `held_out.held_out_lock`)."""
    if (prep.out / "summary.json").exists() or any(p.name != H.FOLDER_MANIFEST for p in
                                                    (prep.out.iterdir() if prep.out.exists() else [])):
        raise RunError(f"{prep.out} already holds results; each run is written once.")
    if prep.ticket is not None:
        prep.entry = H.claim(prep.task, prep.out, prep.ticket)


@contextmanager
def _locked(task: str, held_out: bool, root=None):
    """The held-out producer's lock for the whole run (none in dev mode)."""
    if held_out is True:
        with H.held_out_lock(task, root):
            yield
    else:
        yield


def _write_all(prep: Prepared, files: list[tuple[dict, Path]], summary: dict) -> list[Path]:
    if config_hash(CONFIG_PATH) != prep.sha:
        raise RunError(f"{CONFIG_PATH} changed during the run; refusing to write anything")
    if prep.ticket is not None:
        if H.open_pass(prep.ticket.case_ids).freeze_record_sha256 != prep.ticket.freeze_record_sha256:
            raise RunError("the M2 freeze record changed during the held-out run; refusing to write anything")
        summary["held_out"] = H.provenance(prep.ticket, prep.entry)
    if taken := [p for _, p in files if p.exists()]:
        raise RunError(f"{taken[0]} already exists; refusing to write anything")
    written = [P._write_once(obj, path) for obj, path in files]
    written.append(P._write_once(summary, prep.out / "summary.json"))
    return written


def _summary(prep: Prepared, **extra) -> dict:
    return {"format_version": SUMMARY_FORMAT_VERSION, "task": TASKS[prep.task], "run": prep.task,
            "mode": "held_out" if prep.ticket is not None else "dev", "n_cases": len(prep.cases),
            "cases_sha256": H.cases_sha256(prep.cases), "config": {"path": to_portable(CONFIG_PATH), "sha256": prep.sha},
            "note": "No label was read. Results as found.", **extra}


# ---------------------------------------------------------------- 3.3
def _run_baro_onset(*, held_out: bool, cases_path=None, root=None, store: P.StoreContext | None = None,
                   baro_fn: Callable | None = None, eval_config_path=None, reserved_path=None) -> list[Path]:
    from .baro import load_baro_config, run_baro, to_ranker_output
    from .baro_onset import VARIANT

    prep = prepare("baro-onset", held_out=held_out, cases_path=cases_path, eval_config_path=eval_config_path,
                   reserved_path=reserved_path, root=root)
    bcfg = load_baro_config(CONFIG_PATH)
    claim(prep, root)
    ctx = store or P.StoreContext()
    ctx.held_out = prep.ticket
    files = []
    ro_status, ranking_status, onset_status = Counter(), Counter(), Counter()
    for cid in prep.cases:
        ranking = run_baro(cid, con=ctx.con, cfg=bcfg, baro_fn=baro_fn, variant=VARIANT, held_out=prep.ticket)
        ro = to_ranker_output(ranking)
        if ranking["versions"]["verifier_config_sha256"] != prep.sha:
            raise RunError(f"the BARO-onset ranking of case {prep.cases.index(cid) + 1} carries another config hash")
        ro_status[ro["status"]] += 1                       # what the ranker output says: ok / no_anomaly / error
        ranking_status[ranking.get("status")] += 1         # BARO's ranking file: ok / no_anomaly / abstain
        onset_status[(ranking.get("onset") or {}).get("status")] += 1   # ok / no_onset / cut_off / no_data
        files += [(ranking, prep.out / "rankings" / f"{cid}.ranking.json"),
                  (ro, prep.out / "ranker_output" / f"{cid}.ranker_output.json")]
    return _write_all(prep, files, _summary(
        prep, variant=VARIANT, ranker_output_status_counts=dict(ro_status), ranking_status_counts=dict(ranking_status),
        onset_status_counts=dict(onset_status),
        status_note=("ranker_output_status_counts uses the ranker output's names (ok / no_anomaly / error), the ones "
                     "the records carry; ranking_status_counts uses BARO's ranking file (its 'abstain' is the "
                     "ranker output's 'error'); onset_status_counts is how the case onset was found.")))


# ---------------------------------------------------------------- 3.4
def _run_path_sanity(*, held_out: bool, cases_path=None, root=None, con=None, eval_config=None,
                    eval_config_path=None, reserved_path=None) -> list[Path]:
    from opspilot.eval.config import EvalConfig
    from opspilot.eval.services import valid_services_by_case

    from .check4 import hop_onset, load_check4_config
    from .onset import load_onset_config, with_unit
    from .path_sanity import judge_services

    prep = prepare("path-sanity", held_out=held_out, cases_path=cases_path, eval_config_path=eval_config_path,
                   reserved_path=reserved_path, root=root)
    cfg = load_check4_config(CONFIG_PATH)
    ocfg = with_unit(load_onset_config(CONFIG_PATH), cfg.persistence_unit)   # as run_check4 applies it
    ecfg = eval_config or EvalConfig.load()
    from opspilot.agent.guards import assert_cases_allowed
    assert_cases_allowed(prep.cases, prep.ticket)       # the same split guard the checks use
    claim(prep, root)
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect()
    files, status = [], Counter()
    try:
        valid = valid_services_by_case(prep.cases, config=ecfg, con=con, final_test=prep.ticket is not None)
        for cid in prep.cases:
            symptom, alert_ts, has_traces = con.execute(
                "SELECT symptom_service, alert_ts, has_traces FROM cases WHERE case_id = ?", [cid]).fetchone()
            row = {"case_id": cid, "symptom_service": symptom, "has_traces": bool(has_traces)}
            if has_traces:
                edges = [dict(zip(("src", "dst", "edge_type", "evidence_id"), r)) for r in con.execute(
                    "SELECT src, dst, edge_type, evidence_id FROM call_graph WHERE case_id = ?", [cid]).fetchall()]
                cache: dict[str, dict] = {}
                sig = list(cfg.hop_signals)

                def hop(s, cid=cid, alert_ts=alert_ts, cache=cache, sig=sig):
                    if s not in cache:
                        cache[s] = hop_onset(con, cid, s, sig, alert_ts, ocfg)
                    return cache[s]

                row["services"] = judge_services(cid, symptom, valid[cid], edges, hop, cfg)
                status.update(v["status"] for v in row["services"].values())
            else:
                row["services"] = None       # check 4 abstains on a case without traces
                status["case_without_traces"] += 1
            files.append((row, prep.out / "results" / f"{cid}.json"))
    finally:
        if own:
            con.close()
    return _write_all(prep, files, _summary(prep, check4_config_sha256=cfg.config_sha256,
                                            persistence_unit=ocfg.persistence_unit, status_counts=dict(status)))


# ---------------------------------------------------------------- 4.2
def _run_hidden_fault_set(*, held_out: bool, sweep_dir, model_keys: list[str], cases_path=None, root=None,
                         tools=None, conditions: dict[str, tuple[str, ...]] | None = None,
                         eval_config_path=None, reserved_path=None) -> list[Path]:
    from . import hidden_fault as HF

    prep = prepare("hidden-fault", held_out=held_out, cases_path=cases_path, eval_config_path=eval_config_path,
                   reserved_path=reserved_path, root=root)
    if not model_keys or len(set(model_keys)) != len(model_keys):
        raise RunError(f"model_keys must be a non-empty list of distinct keys, got {model_keys!r}")
    sweep_dir = Path(sweep_dir)
    manifest = P.load_sweep_manifest(sweep_dir, model_keys)
    if prep.ticket is not None:
        manifest["held_out"] = H.held_out_sweep(sweep_dir, prep.ticket)
        if not HF.CONDITIONS_SIGNED_OFF or conditions is not None:
            raise RunError("the hidden-fault conditions are not signed off (hidden_fault.CONDITIONS_SIGNED_OFF); the "
                           "held-out run uses the signed-off CONDITIONS only. Refusing.")
    elif H.is_held_out_sweep(sweep_dir):
        raise RunError(f"{sweep_dir} is a held-out sweep; run it with --held-out only.")
    conditions = HF.CONDITIONS if conditions is None else conditions
    from .sweep_verdicts import check_model_folder
    for mk in model_keys:                     # only <case>.json of listed cases (as sweep_verdicts); Adhi's #104 note
        check_model_folder(sweep_dir, mk, prep.cases)
    claim(prep, root)
    files, counts = [], Counter()
    by_cond = {name: {"n_diagnoses": 0, "n_hidden_type": 0, "n_accept": 0, "n_accept_control": 0, "accepted": []}
               for name in conditions}
    for mk in model_keys:
        for cid in prep.cases:
            p = P.run_path(sweep_dir, mk, cid)
            if not p.is_file():
                counts["no_stored_run"] += 1
                continue
            with open(p, encoding="utf-8") as fh:
                run = P._check_run(json.load(fh), p, cid, mk, manifest["agent_version"])
            if run.get("status") != "submitted" or not run.get("diagnosis"):
                counts["not_submitted"] += 1
                continue
            for name, remove in conditions.items():
                rep = HF.run_hidden_fault(cid, run["diagnosis"], list(remove), tools=tools, run_record=run,
                                          held_out=prep.ticket)
                d = rep.to_dict()
                claimed = run["diagnosis"]["root_cause"]["service"]   # so an accept can be judged without the sweep
                d.update({"case_id": cid, "model_key": mk, "run_id": run["run_id"], "condition": name,
                          "claimed_root_cause_service": claimed,
                          # same value as `fault_type` (kept for existing readers), under the name `accepted` uses
                          "claimed_fault_type": rep.fault_type})
                counts[f"{name}:{'ok' if rep.ok else 'not_ok'}"] += 1
                bc = by_cond[name]
                bc["n_diagnoses"] += 1
                if rep.fault_type in remove:          # check 5 could not judge this diagnosis (its type was hidden)
                    bc["n_hidden_type"] += 1
                    bc["n_accept_control"] += rep.arm_verdict_control == "accept"
                    if rep.arm_verdict_reduced == "accept":
                        bc["n_accept"] += 1
                        bc["accepted"].append({"model_key": mk, "case_id": cid, "run_id": run["run_id"],
                                               "claimed_root_cause_service": claimed,
                                               "claimed_fault_type": rep.fault_type})
                files.append((d, prep.out / "results" / name / mk / f"{cid}.json"))
    for bc in by_cond.values():
        bc["accept_rate"] = bc["n_accept"] / bc["n_hidden_type"] if bc["n_hidden_type"] else None
    sweep = {"dir": to_portable(sweep_dir), "manifest": manifest}
    return _write_all(prep, files, _summary(prep, model_keys=model_keys, sweep=sweep, conditions={
        k: list(v) for k, v in conditions.items()}, conditions_signed_off=HF.CONDITIONS_SIGNED_OFF,
        counts=dict(counts), by_condition=by_cond,
        reporting_rule=("#37: per condition, the arm's accept rate = n_accept / n_hidden_type (diagnoses whose claimed "
                        "fault type was hidden, routed with the reduced library). Which accepts are wrong comes from "
                        "Sonika's sealed read (load_sealed_test_labels; read 1 for 4.2, any re-read recorded), "
                        "joined on `accepted`.")))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier.held_out_runs", description=__doc__.split("\n\n")[0])
    ap.add_argument("task", choices=sorted(TASKS))
    mx = ap.add_mutually_exclusive_group(required=True)
    mx.add_argument("--held-out", action="store_true", help="after M2 only: every test case, after the freeze check")
    mx.add_argument("--cases", help="dev mode: a dev case list (CSV with case_id), e.g. to time the run")
    ap.add_argument("--sweep-dir", help="hidden-fault: the agent sweep (the held-out sweep with --held-out)")
    ap.add_argument("--model-key", action="append", dest="model_keys", help="hidden-fault: a sweep model key")
    a = ap.parse_args(argv)
    from opspilot.eval.errors import HarnessError
    try:
        if a.task == "baro-onset":
            written = run_baro_onset(held_out=a.held_out, cases_path=a.cases)
        elif a.task == "path-sanity":
            written = run_path_sanity(held_out=a.held_out, cases_path=a.cases)
        else:
            if not a.sweep_dir or not a.model_keys:
                raise RunError("hidden-fault needs --sweep-dir and at least one --model-key")
            written = run_hidden_fault_set(held_out=a.held_out, cases_path=a.cases, sweep_dir=a.sweep_dir,
                                           model_keys=a.model_keys)
    except (P.PilotError, HarnessError, OSError, ValueError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    summary = next(p for p in written if p.name == "summary.json")
    print(json.dumps({"summary": to_portable(summary), "n_files": len(written)}, indent=2))
    return 0


def run_baro_onset(**kw) -> list[Path]:
    """baro-onset (keyword arguments of _run_baro_onset); a held-out run holds the lock for the whole run."""
    with _locked("baro-onset", kw.get("held_out"), kw.get("root")):
        return _run_baro_onset(**kw)


def run_path_sanity(**kw) -> list[Path]:
    """path-sanity (keyword arguments of _run_path_sanity); a held-out run holds the lock for the whole run."""
    with _locked("path-sanity", kw.get("held_out"), kw.get("root")):
        return _run_path_sanity(**kw)


def run_hidden_fault_set(**kw) -> list[Path]:
    """hidden-fault (keyword arguments of _run_hidden_fault_set); a held-out run holds the lock for the whole run."""
    with _locked("hidden-fault", kw.get("held_out"), kw.get("root")):
        return _run_hidden_fault_set(**kw)


if __name__ == "__main__":
    raise SystemExit(main())
