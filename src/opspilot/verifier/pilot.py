"""BARO-agreement pilot runner (task 1.7, owner Rohit). Plan: docs/verifier/PILOT.md.

    python -m opspilot.verifier.pilot --model-key <key> --sweep-dir <dir> [--model-key <key2> ...]

Judges the frontier sweep's STORED attempt-1 agent runs (task 1.4) of the pilot cases with both
arms, the BARO-agreement filter and OpsPilot, and writes the G1a agreement input. No model calls.

Order (each step refuses, exit 2, if its input is missing or wrong):
  1. `load_reserved_case_ids()` (Sonika, rule V4 / D4), before anything else. Fails closed.
  2. The pilot case list, `splits/pilot_cases.json` (Sonika publishes it with the reserved groups;
     the runner never draws). A JSON array of distinct dev case IDs, nothing else. Missing ->
     refuse. Every case is checked against the reserved IDs; any overlap -> refuse.
  3. The pilot config, `configs/verifier_pilot.toml`: verifier.toml with [router] max_retries = 0,
     so a rejected attempt 1 is final (R3). Any other difference -> refuse. Archived once with
     `archive_config`; its hash is the one hash on every output of both arms.
  4. Per model key (a required parameter, never discovered) and per case, in the file's order:
     the reserved list is re-loaded and the case re-checked; the sweep's attempt-1 run
     `<sweep_dir>/<model_key>/<case_id>.json` (repeat r: `<case_id>.r<r>.json`) is read. A run for
     another model or case -> refuse. attempt != 1, no run, or not submitted -> skipped and listed.
     BARO ranks the case once (shared by all model keys); then the baro_filter record and the
     OpsPilot record (checks = [checks].opspilot of the pilot config, as configured).
  5. Outputs under `<verifier dir>/pilot/<pilot sha[:12]>-<config sha[:12]>/` (git-ignored, never
     records/): `verdicts/` (harness layout, `write_records`) and `rankers/` kept apart, plus
     `summary.json` (the per-(case, model) accept decisions of both arms and the agreement
     rate, as found). No Gate 1
     threshold is computed or applied here: G1a is applied by Sonika's decision record.
     Nothing is written until every case is done and every output's hash is checked; files are
     written once (an existing file -> refuse).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from opspilot.audit.config_archive import archive_config
from opspilot.audit.paths import to_portable, verifier_dir
from opspilot.verifier.record import CONFIG_PATH, CheckResult, config_hash, configured_checks

ROOT = Path(__file__).resolve().parents[3]
PILOT_CASES = ROOT / "splits" / "pilot_cases.json"
PILOT_CONFIG = ROOT / "configs" / "verifier_pilot.toml"
# The one key the pilot config changes, and its value (Sonika, 2026-11-12; D5 row).
PILOT_OVERRIDES = {("router", "max_retries"): 0}
SUMMARY_FORMAT_VERSION = "1.0.0"
MARKER = "first pass, no retries"


class PilotError(RuntimeError):
    """The pilot cannot run as asked; nothing further is done."""


# ---------------------------------------------------------------- inputs


def load_pilot_cases(path: Path | str = PILOT_CASES, *, sealed=None) -> tuple[list[str], str]:
    """The pilot case IDs (file order) and the file's SHA-256. A JSON array of distinct, non-empty
    dev case ID strings, nothing else (the reserved file's convention); anything else -> refuse."""
    from opspilot.eval.guards import assert_not_sealed
    from opspilot.eval.io import assert_dev_cases

    path = Path(path)
    assert_not_sealed(path, sealed=sealed)
    if not path.is_file():
        raise PilotError(f"{path} does not exist: Sonika publishes the pilot case list with the D4 reserved "
                         "groups. The runner never draws its own cases; refusing.")
    data = path.read_bytes()
    try:
        ids = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PilotError(f"{path}: not valid JSON ({e}).") from e
    if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids)
            or len(set(ids)) != len(ids)):
        raise PilotError(f"{path}: expected a non-empty JSON array of distinct, non-empty case ID strings.")
    assert_dev_cases(ids)
    return ids, hashlib.sha256(data).hexdigest()


def load_reserved(eval_config_path=None, reserved_path=None) -> frozenset[str]:
    """Sonika's load_reserved_case_ids (opspilot.eval.reserved), with the eval config loaded."""
    from opspilot.eval.config import EVAL_CONFIG, EvalConfig
    from opspilot.eval.reserved import load_reserved_case_ids

    return load_reserved_case_ids(EvalConfig.load(eval_config_path or EVAL_CONFIG), reserved_path)


def assert_not_reserved(case_ids, reserved: frozenset[str]) -> None:
    if hit := sorted(set(case_ids) & reserved):
        raise PilotError(f"{len(hit)} case(s) are in the reserved re-measurement groups (D4), e.g. {hit[:3]}. "
                         "Nothing is run, inspected or tuned on them; refusing.")


def _parsed(path: Path) -> dict:
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def check_pilot_config(pilot_path: Path | str = PILOT_CONFIG, base_path: Path | str = CONFIG_PATH) -> None:
    """Refuse unless the pilot config equals the verifier config except PILOT_OVERRIDES, which must
    hold exactly their pilot values."""
    pilot, base = _parsed(Path(pilot_path)), _parsed(Path(base_path))
    errs = []
    for (sec, key), want in PILOT_OVERRIDES.items():
        got = pilot.get(sec, {}).get(key, "<missing>")
        if got != want or isinstance(got, bool):
            errs.append(f"[{sec}] {key} must be {want!r} in the pilot config, got {got!r}")
        if sec in pilot and key in pilot[sec] and key in base.get(sec, {}):
            pilot = copy.deepcopy(pilot)
            pilot[sec][key] = base[sec][key]
    if pilot != base:
        diff = sorted(k for k in set(pilot) | set(base) if pilot.get(k) != base.get(k))
        errs.append(f"sections differ from {base_path} beyond {sorted(f'{s}.{k}' for s, k in PILOT_OVERRIDES)}: {diff}")
    if errs:
        raise PilotError(f"{pilot_path} is not a pilot copy of {base_path}: " + "; ".join(errs)
                         + ". Copy verifier.toml again and set max_retries = 0.")


# ---------------------------------------------------------------- checks


class StoreContext:
    """One read-only store connection for a whole pilot run, opened on first use."""

    def __init__(self, tools=None):
        self._tools = tools

    @property
    def tools(self):
        if self._tools is None:
            from opspilot.tools.backend import EvidenceTools
            self._tools = EvidenceTools(log_calls=False)
        return self._tools

    @property
    def con(self):
        return self.tools.con


CheckFn = Callable[[str, dict, Path, StoreContext], CheckResult]


def _c1(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check1 import load_check1_config, run_check1
    return run_check1(case_id, run["diagnosis"], run, tools=ctx.tools, cfg=load_check1_config(cfg_path))


def _c2(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check2 import load_check2_config, run_check2
    return run_check2(case_id, run["diagnosis"], tools=ctx.tools, cfg=load_check2_config(cfg_path))


def _c3(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check3 import load_check3_config, run_check3
    return run_check3(case_id, run["diagnosis"], tools=ctx.tools, cfg=load_check3_config(cfg_path))


def _c4(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check4 import load_check4_config, run_check4
    from opspilot.verifier.check4_onset_standin import load_onset_config
    return run_check4(case_id, run["diagnosis"], con=ctx.con, cfg=load_check4_config(cfg_path),
                      onset_cfg=load_onset_config(cfg_path))


def _c5(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check5 import load_check5_config, run_check5
    return run_check5(case_id, run["diagnosis"], tools=ctx.tools, cfg=load_check5_config(cfg_path))


def _c7(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check7 import load_check7_config, run_check7
    from opspilot.verifier.onset import load_onset_config
    return run_check7(case_id, run["diagnosis"], con=ctx.con, cfg=load_check7_config(cfg_path),
                      onset_cfg=load_onset_config(cfg_path))


# Every check on dev, each with its config read from the pilot config. Which ones run is
# [checks].opspilot of that config (checks 1-3 until Gate 1); check 6 is out of scope.
CHECKS: dict[str, CheckFn] = {"check1": _c1, "check2": _c2, "check3": _c3, "check4": _c4,
                              "check5": _c5, "check7": _c7}


def _real_baro(case_id, cfg, ctx):
    from opspilot.verifier.baro import run_baro
    return run_baro(case_id, con=ctx.con, cfg=cfg)


# ---------------------------------------------------------------- run


@dataclass
class PilotResult:
    out_dir: Path
    summary: dict
    written: list[Path] = field(default_factory=list)


def run_path(sweep_dir: Path, model_key: str, case_id: str, repeat: int) -> Path:
    """The sweep's layout (opspilot.agent.sweep.run_sweep)."""
    return Path(sweep_dir) / model_key / (f"{case_id}.json" if repeat == 1 else f"{case_id}.r{repeat}.json")


def _write_once(obj: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
    except FileExistsError:
        raise PilotError(f"{path} already exists; pilot outputs are written once. Move the old run away "
                         "by hand if it must be redone.") from None
    return path


def run_pilot(*, model_keys: list[str], sweep_dir: Path | str, repeat: int = 1,
              pilot_cases_path: Path | str = PILOT_CASES, config_path: Path | str = PILOT_CONFIG,
              base_config_path: Path | str = CONFIG_PATH, eval_config_path=None, reserved_path=None,
              root: Path | str | None = None, checks: dict[str, CheckFn] | None = None,
              baro: Callable | None = None, store: StoreContext | None = None,
              baro_config=None) -> PilotResult:
    """The whole pilot. `checks`, `baro`, `store` and `baro_config` are injectable for tests only."""
    from opspilot.audit.records import write_records
    from opspilot.router.router import make_record
    from opspilot.verifier.baro import load_baro_config, to_ranker_output
    from opspilot.verifier.baro_filter import record_from_agent_run

    # 1. Reserved groups first (rule V4). Fails closed.
    reserved = load_reserved(eval_config_path, reserved_path)

    # 2. The pilot case list; none of its cases may be reserved.
    cases, pilot_sha = load_pilot_cases(pilot_cases_path)
    assert_not_reserved(cases, reserved)

    if not model_keys or not all(isinstance(k, str) and k for k in model_keys) or len(set(model_keys)) != len(model_keys):
        raise PilotError(f"model_keys must be a non-empty list of distinct model keys, got {model_keys!r}")
    if not isinstance(repeat, int) or isinstance(repeat, bool) or repeat < 1:
        raise PilotError(f"repeat must be an integer >= 1, got {repeat!r}")
    sweep_dir = Path(sweep_dir)
    if not sweep_dir.is_dir():
        raise PilotError(f"sweep directory {sweep_dir} does not exist")

    # 3. The pilot config: checked, archived once, one hash for both arms.
    config_path = Path(config_path)
    check_pilot_config(config_path, base_config_path)
    sha = archive_config(config_path, root)
    check_ids = configured_checks(config_path)["opspilot"]
    registry = CHECKS if checks is None else checks
    if missing := [c for c in check_ids if c not in registry]:
        raise PilotError(f"[checks].opspilot lists {missing}, which the runner has no code for; refusing.")
    bcfg = baro_config or load_baro_config(config_path)
    if bcfg.config_sha256 != sha:
        raise PilotError(f"the BARO config hash {bcfg.config_sha256[:12]} differs from the archived pilot config "
                         f"{sha[:12]}; refusing")
    baro_fn = baro or _real_baro
    ctx = store or StoreContext()

    out = verifier_dir(root) / "pilot" / f"{pilot_sha[:12]}-{sha[:12]}"
    verdicts_dir, rankers_dir = out / "verdicts", out / "rankers"
    def same_config(what: str) -> None:
        if (now := config_hash(config_path)) != sha:
            raise PilotError(f"{config_path} changed during the run ({sha[:12]} -> {now[:12]}) before {what}; "
                             "refusing to write anything")

    rankings: dict[str, dict] = {}
    ranker_files: list[tuple[dict, Path]] = []
    records: list[dict] = []
    rows: list[dict] = []
    skipped: list[dict] = []

    # 4. Per model key, per case (single-case functions in a loop). Nothing is written until all
    # cases are done and every output's config hash is checked.
    for mk in model_keys:
        for cid in cases:
            assert_not_reserved([cid], load_reserved(eval_config_path, reserved_path))
            p = run_path(sweep_dir, mk, cid, repeat)
            if not p.is_file():
                skipped.append({"case_id": cid, "model_key": mk, "reason": "no stored run", "path": to_portable(p)})
                continue
            with open(p, encoding="utf-8") as fh:
                run = json.load(fh)
            if run.get("record_type") != "agent_run":
                raise PilotError(f"{p} is not an agent run record")
            if run.get("case_id") != cid:
                raise PilotError(f"{p} holds a run for case {run.get('case_id')!r}, not {cid!r}; refusing")
            if run.get("model_key") != mk:
                raise PilotError(f"{p} holds a run for model_key {run.get('model_key')!r}, not {mk!r}; refusing")
            if run.get("repeat", 1) != repeat:
                raise PilotError(f"{p} holds repeat {run.get('repeat')!r}, not {repeat}; refusing")
            if run.get("attempt") != 1:
                skipped.append({"case_id": cid, "model_key": mk, "run_id": run.get("run_id"),
                                "reason": f"attempt {run.get('attempt')!r} (the pilot judges attempt 1 only)"})
                continue
            if run.get("status") != "submitted" or not run.get("diagnosis"):
                skipped.append({"case_id": cid, "model_key": mk, "run_id": run.get("run_id"),
                                "reason": f"status {run.get('status')!r}, no diagnosis"})
                continue

            if cid not in rankings:          # BARO ranks each case once, for every model key
                ranking = baro_fn(cid, bcfg, ctx)
                ro = to_ranker_output(ranking)
                for what, h in (("ranking", ranking["versions"]["verifier_config_sha256"]),
                                ("ranker output", ro["versions"]["config_sha256"])):
                    if h != sha:
                        raise PilotError(f"BARO {what} for {cid} carries config {str(h)[:12]}, not the pilot "
                                         f"config {sha[:12]}; refusing")
                rankings[cid] = ranking
                ranker_files += [(ranking, rankers_dir / f"{cid}.ranking.json"),
                                 (ro, rankers_dir / f"{cid}.ranker_output.json")]

            bf = record_from_agent_run(run, rankings[cid], cfg=bcfg, config_path=config_path)
            results = [registry[c](cid, run, config_path, ctx) for c in check_ids]
            ops = make_record(run, results, previous_run_id=None, config_path=config_path).model_dump()
            for rec in (bf, ops):
                if rec["versions"]["verifier_config_sha256"] != sha:
                    raise PilotError(f"{rec['arm']} record for {cid} carries another config hash; refusing")
                if rec["router"]["action"] != "final":
                    raise PilotError(f"{rec['arm']} record for {cid} is {rec['router']['action']!r}, not final; "
                                     "the pilot config must have max_retries = 0 (R3)")
            records += [bf, ops]
            b_acc, o_acc = bf["verdict"] == "accept", ops["verdict"] == "accept"
            rows.append({"case_id": cid, "model_key": mk, "run_id": run["run_id"], "model_id": run["model_id"],
                         "baro_filter_verdict": bf["verdict"], "opspilot_verdict": ops["verdict"],
                         "baro_filter_accept": b_acc, "opspilot_accept": o_acc, "same_accept_decision": b_acc == o_acc})

    by_model = {}
    for mk in model_keys:
        r = [x for x in rows if x["model_key"] == mk]
        agree = sum(x["same_accept_decision"] for x in r)
        by_model[mk] = {"n_judged": len(r), "n_same_accept_decision": agree,
                        "agreement_rate": (agree / len(r)) if r else None,
                        "n_skipped": sum(1 for s in skipped if s["model_key"] == mk)}
    summary = {
        "format_version": SUMMARY_FORMAT_VERSION, "task": "1.7", "marker": MARKER,
        "note": "Agreement as found. No Gate 1 threshold is computed or applied here (G1a is applied by the "
                "Gate 1 decision record).",
        "pilot_cases_sha256": pilot_sha, "n_pilot_cases": len(cases), "reserved_checked": True,
        "config": {"path": to_portable(config_path), "sha256": sha},
        "checks": {"opspilot": check_ids, "baro_filter": configured_checks(config_path)["baro_filter"]},
        "model_keys": model_keys, "repeat": repeat, "sweep_dir": to_portable(sweep_dir),
        "verdicts_dir": to_portable(verdicts_dir), "rankers_dir": to_portable(rankers_dir),
        "by_model": by_model, "rows": rows, "skipped": skipped,
    }

    # 5. Write: the config must not have changed, and no target may exist.
    same_config("writing the outputs")
    targets = [path for _, path in ranker_files] + [out / "summary.json"]
    if clash := [t for t in targets if t.exists()]:
        raise PilotError(f"{clash[0]} already exists; pilot outputs are written once.")
    written = write_records(records, verdicts_dir)
    written += [_write_once(obj, path) for obj, path in ranker_files]
    written.append(_write_once(summary, out / "summary.json"))
    return PilotResult(out_dir=out, summary=summary, written=written)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier.pilot", description=__doc__.split("\n\n")[0])
    ap.add_argument("--model-key", action="append", required=True, dest="model_keys",
                    help="a sweep model key (required; repeat for an explicit list)")
    ap.add_argument("--sweep-dir", required=True, help="the frontier sweep's output folder (task 1.4)")
    ap.add_argument("--repeat", type=int, default=1, help="which sweep repeat to judge (default 1)")
    ap.add_argument("--pilot-cases", default=str(PILOT_CASES))
    ap.add_argument("--config", default=str(PILOT_CONFIG))
    a = ap.parse_args(argv)
    from opspilot.eval.errors import HarnessError
    try:
        res = run_pilot(model_keys=a.model_keys, sweep_dir=a.sweep_dir, repeat=a.repeat,
                        pilot_cases_path=a.pilot_cases, config_path=a.config)
    except (PilotError, HarnessError, OSError, ValueError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"out_dir": to_portable(res.out_dir), "by_model": res.summary["by_model"],
                      "n_skipped": len(res.summary["skipped"])}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
