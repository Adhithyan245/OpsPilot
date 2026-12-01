"""Sweep verdicts: verdicts on a sweep's stored first pass, no model calls (owner Rohit).
Doc: docs/verifier/SWEEP_VERDICTS.md.

    python -m opspilot.verifier.sweep_verdicts --sweep-dir <dir> --model-key <key> [--model-key <key2> ...]
        [--include-reserved-for-measurement] [--variant full_system | --arms baro_filter] [--held-out]
    python -m opspilot.verifier.sweep_verdicts --sweep-dir $POISON_RUNS/<variant> --model-key <key>
        --poison-dir <overlay variant folder> --variant <payload variant> (--cases <dev list> | --held-out)
        task 4.1, the main arm on a poisoned sweep (opspilot.verifier.poison_verdicts, docs/verifier/POISON_VERDICTS.md)

Three modes (one config, so one config hash, per output folder; the harness reads one hash per (arm, variant),
PR #90):
  default             G1e (below): both arms, configs/verifier_pilot.toml.
  --variant full_system   Stage 2 dry run and later (D15 (5)): the opspilot arm only, with
                      configs/verifier_full_system.toml (checks 1-5 and 7, max_retries = 0); records carry
                      variant "full_system". No BARO ranking and no baro_filter records: BARO is the same for
                      both OpsPilot configurations, and baro_filter.py takes the main ranking only.
  --arms baro_filter  Stage 2 dry run and later: the BARO-agreement filter and BARO ranker output only, with
                      configs/verifier.toml, so they carry the main arm's hash (the harness's
                      check_ranker_config_hashes compares rankers with every main-variant group). The main
                      opspilot arm's records come from the router's retry loop, not from here.
  --held-out          (with --variant full_system or --arms baro_filter only; task 3.1, after M2) the same
                      mode on the agent's held-out sweep (#101): Adhi's open_held_out runs the M2 freeze check
                      FIRST, then gives the test case IDs (never labels); the reserved list is checked next;
                      every check and BARO get that pass; output under <verifier dir>/heldout/; one held-out
                      folder per mode (opspilot.verifier.held_out, docs/verifier/HELD_OUT.md).
  The two Stage 2 modes also archive their config at <verifier dir>/configs/<hash>.toml, where the retry
  loop archives verifier.toml, so OPSPILOT_VERIFIER_DIR=<verifier dir> resolves every hash for the harness.

G1e (the default mode):

Judges the frontier sweep's STORED attempt-1, repeat-1 agent runs (task 1.4) of every case in the
sweep's case list with both verifier arms, OpsPilot (checks [checks].opspilot) and the
BARO-agreement filter, and writes BARO ranker output for every case. The outputs are the Gate 1
report's `--sweep-verdicts` and `--ranker-dir` inputs (G1e, c_ops). It makes NO model call of any
kind: no agent, no judge, no retry. The router's action is computed and recorded but never executed,
and with the pilot config (max_retries = 0) it is always "final".

Choices for Sonika's OK (PR description; docs/verifier/SWEEP_VERDICTS.md):
  A. Config = configs/verifier_pilot.toml (verifier.toml with [router] max_retries = 0), not
     verifier.toml: with max_retries = 2 a rejected attempt 1 is `sent_back`, and the report's R3 chain
     check (adapters._check_chains) refuses a `sent_back` record with no attempt 2.
  B. Reserved cases (D6) are judged only with --include-reserved-for-measurement; without it the run
     is refused. They count in the measurement, but no per-case result of a reserved case is printed,
     put in a summary or named in an error: only counts. Their records are written (R5 needs them).
  C. Layout (one tree the report reads directly; not the pilot's per-model folders):
       <verifier dir>/sweep_verdicts/<sweep folder name>-<config sha[:12]>/
         verdicts/<model_key>/<case>/<run_id>.a1.{opspilot,baro_filter}.json   --sweep-verdicts .../verdicts
         rankers/ranker_output/<case>.ranker_output.json                       --ranker-dir .../rankers/ranker_output
         rankers/ranking/<case>.ranking.json                                   BARO's full ranking (not a record)
         audit/<model_key>/<case>/<loop_id>.jsonl                              one audit log per judged run
         configs/<sha256>.toml                                                 the archived config
         summaries/<model_key>.json                                            counts; rows for non-reserved cases only

Order. Each step refuses (exit 2) if its input is missing or wrong:
  1. `load_reserved_case_ids()` (Sonika, rule V4) runs before anything else. Fails closed.
  2. The config must be the frozen pilot config, hash 0e7d95f3… (`pilot.check_pilot_config`).
  3. The case list (default splits/dev_sweep60.csv) is read with Sonika's `load_split` (dev only).
     If any case is reserved and the flag is not given -> refuse, naming only the count.
  4. The sweep manifest must be an agent sweep listing every requested model key. Each model folder
     must hold only `<case_id>.json` files of listed cases: a repeat file (`.rN`) or any other JSON is
     refused (repeat 1, attempt 1 only). A listed case with no file is counted as "no stored run".
  5. BARO ranks every listed case once, shared by all models, whether or not any model submitted
     (the report needs ranker output for every case). Then, per model key and case: the reserved list is reloaded and must not have changed; the run is
     checked (`pilot._check_run`: attempt and repeat must be 1, case, model key, agent_version); a
     non-submitted run is counted, not judged; both arms
     judge it (`pilot.Judge`), and every record must carry the config hash and be "final".
  6. Nothing is written until every case is done and the config is re-hashed. Every model folder is
     written once; a ranker file that exists must match (apart from produced_at).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from opspilot.audit.paths import to_portable, verifier_dir
from opspilot.verifier import held_out as H
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, config_hash, configured_checks

ROOT = P.ROOT
SWEEP_CASES = ROOT / "splits" / "dev_sweep60.csv"
CONFIG = P.PILOT_CONFIG                     # choice A
SUMMARY_FORMAT_VERSION = "1.1.0"          # 1.1.0: variant and arms
MARKER = "G1e sweep verdicts: attempt 1, repeat 1, first pass, no retries, no model calls"
INCLUDE_FLAG = "--include-reserved-for-measurement"
BOTH = ("opspilot", "baro_filter")
FULL_SYSTEM = P.FULL_SYSTEM


@dataclass(frozen=True)
class Mode:
    """One of the three modes: which arms run, the variant stamped on opspilot records, and the config."""
    name: str                       # output folder tag ("" for G1e)
    arms: tuple[str, ...]
    variant: str | None
    default_config: Path
    marker: str
    archive_in_root: bool           # also archive the config at <verifier dir>/configs/<hash>.toml

    def check_config(self, config_path: Path, base_config_path: Path) -> None:
        if self.variant == FULL_SYSTEM:
            P.check_full_system_config(config_path, base_config_path)
        elif self.arms == BOTH:
            P.check_pilot_config(config_path)                  # choice A: the frozen pilot config (0e7d95f3…)
        elif config_hash(config_path) != config_hash(base_config_path):       # --arms baro_filter
            raise SweepVerdictsError(f"--arms baro_filter runs with the main config {base_config_path} only, so its "
                                     f"rankers and records carry the main arm's hash; {config_path} has another hash")


MODES = {
    (BOTH, None): Mode("", BOTH, None, CONFIG, MARKER, False),
    (("baro_filter",), None): Mode("baro_filter", ("baro_filter",), None, CONFIG_PATH,
                                   "BARO-agreement filter and BARO ranker output under the main config: attempt 1, "
                                   "repeat 1, first pass, no model calls", True),
    (("opspilot",), FULL_SYSTEM): Mode(FULL_SYSTEM, ("opspilot",), FULL_SYSTEM, P.FULL_SYSTEM_CONFIG,
                                       "full-system variant (D15 (5)): opspilot arm only, attempt 1, repeat 1, "
                                       "first pass, no retries, no model calls", True),
}


def resolve_mode(arms: tuple[str, ...] | list[str] | None, variant: str | None) -> Mode:
    """The mode for (arms, variant). arms None = both arms (G1e), or the opspilot arm alone with a variant."""
    if variant is not None and variant != FULL_SYSTEM:
        raise SweepVerdictsError(f"variant must be None or {FULL_SYSTEM!r}, got {variant!r}")
    if arms is None:
        arms = ("opspilot",) if variant == FULL_SYSTEM else BOTH
    arms = tuple(arms)
    if (arms, variant) not in MODES:
        raise SweepVerdictsError(
            f"arms {list(arms)} with variant {variant!r} is not a mode. The modes are: both arms with the pilot "
            f"config (G1e); --arms baro_filter with the main config; --variant {FULL_SYSTEM} (opspilot arm only). "
            "The main opspilot arm comes from the retry loop, not from this runner.")
    return MODES[(arms, variant)]


class SweepVerdictsError(P.PilotError):
    """The sweep-verdicts run cannot run as asked; nothing further is done."""


@dataclass
class SweepVerdictsResult:
    out_dir: Path
    summaries: dict[str, dict]                       # per model key
    written: list[Path] = field(default_factory=list)

    @property
    def verdicts_dir(self) -> Path:
        return self.out_dir / "verdicts"

    @property
    def ranker_output_dir(self) -> Path:
        return self.out_dir / "rankers" / "ranker_output"


class _Judge(P.Judge):
    """pilot.Judge with the two ranker files in separate folders, so --ranker-dir holds records only."""

    def _ranking_path(self, cid):
        return self.rankers_dir / "ranking" / f"{cid}.ranking.json"

    def _ranker_output_path(self, cid):
        return self.rankers_dir / "ranker_output" / f"{cid}.ranker_output.json"


def _redacted(e: BaseException, cid: str, i: int, n: int) -> SweepVerdictsError:
    """An error on a reserved case, with the case ID (and so its path) taken out of the message."""
    msg = str(e).replace(cid, "<reserved case>")
    return SweepVerdictsError(f"a reserved case (case {i} of {n} in list order) failed: {type(e).__name__}: {msg}")


def load_cases(path: Path | str) -> list[str]:
    from opspilot.eval.io import load_split
    ids = load_split(path)                          # dev-only, guarded, no duplicates
    if not ids:
        raise SweepVerdictsError(f"{path}: the case list is empty; refusing.")
    return sorted(ids)


def check_model_folder(sweep_dir: Path, model_key: str, cases: list[str]) -> None:
    """Only `<case_id>.json` of listed cases: anything else (a repeat file, a stray case) is refused.
    Unlisted file names are not printed if they could be reserved cases; only the count is."""
    folder = Path(sweep_dir) / model_key
    if not folder.is_dir():
        raise SweepVerdictsError(f"{folder} does not exist: the sweep has no folder for model key {model_key!r}")
    allowed = {f"{c}.json" for c in cases}
    other = sorted(f.name for f in folder.rglob("*.json") if f.parent != folder or f.name not in allowed)
    if other:
        reps = sum(1 for n in other if ".r" in n)
        raise SweepVerdictsError(f"{folder} holds {len(other)} JSON file(s) that are not an attempt-1, repeat-1 run "
                                 f"of a listed case ({reps} look like repeat files); only repeat 1 and attempt 1 "
                                 "are judged. Refusing.")


def run_sweep_verdicts(**kw) -> SweepVerdictsResult:
    """The whole run (keyword arguments of _run_sweep_verdicts). A held-out run holds the producer's lock
    (held_out.held_out_lock) for the whole run."""
    if kw.get("held_out") is True:
        mode = resolve_mode(kw.get("arms"), kw.get("variant"))
        with H.held_out_lock(f"sweep_verdicts-{mode.name}" if mode.name else "sweep_verdicts", kw.get("root")):
            return _run_sweep_verdicts(**kw)
    return _run_sweep_verdicts(**kw)


def _run_sweep_verdicts(*, model_keys: list[str], sweep_dir: Path | str, include_reserved: bool = False,
                       cases_path: Path | str | None = None, config_path: Path | str | None = None,
                       base_config_path: Path | str = CONFIG_PATH, eval_config_path=None, reserved_path=None,
                       root: Path | str | None = None, checks: dict[str, P.CheckFn] | None = None,
                       baro: Callable | None = None, store: P.StoreContext | None = None,
                       baro_config=None, arms: tuple[str, ...] | list[str] | None = None,
                       variant: str | None = None, held_out: bool = False) -> SweepVerdictsResult:
    """The whole run. `checks`, `baro`, `store` and `baro_config` are injectable for tests only.
    `arms` and `variant` pick the mode (module docstring); `config_path` defaults to the mode's config.
    `cases_path` defaults to splits/dev_sweep60.csv. `held_out=True`: the held-out mode (module docstring);
    `cases_path` and `include_reserved` are then refused."""
    from opspilot.audit.config_archive import archive_config
    from opspilot.audit.records import write_records
    from opspilot.router.router import load_router_config
    from opspilot.verifier.baro import load_baro_config

    ticket = None
    if held_out is not True and held_out is not False:
        raise SweepVerdictsError(f"held_out must be True or False, got {held_out!r}")
    if held_out:
        # 0. Held-out: the M2 freeze check comes first (Adhi's open_held_out, #101), then the test case IDs.
        mode = resolve_mode(arms, variant)
        if mode.arms == BOTH:
            raise SweepVerdictsError("--held-out runs with --variant full_system or --arms baro_filter only; the "
                                     "G1e mode is a Gate 1 input on dev.")
        if cases_path is not None or include_reserved:
            raise SweepVerdictsError("--held-out judges every test case: --cases and "
                                     f"{INCLUDE_FLAG} are not allowed.")
        if config_path is not None or Path(base_config_path) != Path(CONFIG_PATH):
            raise SweepVerdictsError("--held-out runs the frozen configs only: --config (and another base config) "
                                     "are not allowed.")
        ticket = H.open_pass()
        # 1. Reserved groups next (rule V4); no held-out case may be reserved.
        reserved = H.check_not_reserved(ticket, eval_config_path, reserved_path)
    else:
        # 1. Reserved groups first (rule V4). Fails closed.
        reserved = P.load_reserved(eval_config_path, reserved_path)

    # 2. The mode and its config: G1e's frozen pilot config (choice A), the full-system copy, or the main config.
    mode = resolve_mode(arms, variant)
    config_path = Path(config_path if config_path is not None else mode.default_config)
    mode.check_config(config_path, Path(base_config_path))
    sha = config_hash(config_path)
    do_bf, do_ops = "baro_filter" in mode.arms, "opspilot" in mode.arms

    # 3. The case list; reserved cases only behind the flag (choice B). Held-out: the pass's test cases.
    if ticket is None:
        cases_path = SWEEP_CASES if cases_path is None else cases_path
        cases = load_cases(cases_path)
    else:
        cases = sorted(ticket.case_ids)
    n_res = len(set(cases) & reserved)
    if n_res and not include_reserved:
        raise SweepVerdictsError(f"{n_res} of the {len(cases)} cases are in the reserved re-measurement groups (D6). "
                                 f"They are judged only for measurement, with {INCLUDE_FLAG}; refusing.")

    if not model_keys or not all(isinstance(k, str) and k for k in model_keys) or len(set(model_keys)) != len(model_keys):
        raise SweepVerdictsError(f"model_keys must be a non-empty list of distinct model keys, got {model_keys!r}")
    sweep_dir = Path(sweep_dir)
    if not sweep_dir.is_dir():
        raise SweepVerdictsError(f"sweep directory {sweep_dir} does not exist")

    # 4. The sweep's provenance and layout.
    manifest = P.load_sweep_manifest(sweep_dir, model_keys)
    if ticket is not None:
        manifest["held_out"] = H.held_out_sweep(sweep_dir, ticket)
    elif H.is_held_out_sweep(sweep_dir):
        raise SweepVerdictsError(f"{sweep_dir} is a held-out sweep; judge it with --held-out only (dev and held-out "
                                 "runs never mix).")
    for mk in model_keys:
        check_model_folder(sweep_dir, mk, cases)

    configured = configured_checks(config_path)
    check_ids = configured["opspilot"] if do_ops else []
    registry = P.CHECKS if checks is None else checks
    if missing := [c for c in check_ids if c not in registry]:
        raise SweepVerdictsError(f"[checks].opspilot lists {missing}, which the runner has no code for; refusing.")
    bcfg = None
    if do_bf:
        bcfg = baro_config or load_baro_config(config_path)
        if bcfg.config_sha256 != sha:
            raise SweepVerdictsError(f"the BARO config hash {bcfg.config_sha256[:12]} differs from the config "
                                     f"{sha[:12]}; refusing")
    router_cfg = load_router_config(config_path) if do_ops else None

    tag = f"-{mode.name}" if mode.name else ""
    if ticket is None:
        out = verifier_dir(root) / "sweep_verdicts" / f"{sweep_dir.name}{tag}-{sha[:12]}"
    else:   # derived, not chosen; the run-once claim names it
        out = H.held_out_root(root) / f"sweep_verdicts{tag}-{sha[:12]}"
        held_entry = H.claim(f"sweep_verdicts{tag}", out, ticket)     # run once (rule 7.5); under the lock

    def taken():
        return [p for mk in model_keys for p in (out / "verdicts" / mk, out / "audit" / mk,
                                                   out / "summaries" / f"{mk}.json") if p.exists()]
    if t := taken():
        raise SweepVerdictsError(f"{t[0]} already exists; each model's outputs are written once.")
    ctx = store or P.StoreContext()
    if ticket is not None:
        ctx.held_out = ticket             # every check and BARO accept the test cases with this pass only
    judge = _Judge(sha=sha, bcfg=bcfg, config_path=config_path, registry=registry, check_ids=check_ids,
                   ctx=ctx, baro_fn=baro or P._real_baro, rankers_dir=out / "rankers",
                   what=f"sweep-verdicts {mode.name or 'G1e'}")

    # 5a. BARO ranks EVERY listed case once, whether or not any model submitted a diagnosis for it:
    # the report's --ranker-dir needs ranker output for every case in the split (adapters.ranker_rows).
    # The pilot ranks only judged cases; the first real run here did too and left 10 cases unranked.
    # The full-system variant runs no BARO (no baro_filter records, no rankers).
    for i, cid in enumerate(cases if do_bf else [], start=1):
        try:
            judge.rank(cid)
        except Exception as e:
            if cid in reserved:
                raise _redacted(e, cid, i, len(cases)) from None
            raise

    per_model = {mk: {"rows": [], "not_submitted": [], "no_stored_run": [], "bf": [], "ops": [],
                      "counts": {arm: Counter() for arm in mode.arms},
                      "reserved": Counter()} for mk in model_keys}

    # 5. Per model key, per case. Nothing is written until all cases are done.
    for mk in model_keys:
        acc = per_model[mk]
        for i, cid in enumerate(cases, start=1):
            is_res = cid in reserved
            try:
                if P.load_reserved(eval_config_path, reserved_path) != reserved:
                    raise SweepVerdictsError("the reserved list changed during the run; refusing")
                p = P.run_path(sweep_dir, mk, cid)
                if not p.is_file():
                    (acc["reserved"].update(["no_stored_run"]) if is_res else
                     acc["no_stored_run"].append({"case_id": cid, "path": to_portable(p)}))
                    continue
                with open(p, encoding="utf-8") as fh:
                    run = P._check_run(json.load(fh), p, cid, mk, manifest["agent_version"])
                if run.get("status") != "submitted" or not run.get("diagnosis"):
                    (acc["reserved"].update(["not_submitted"]) if is_res else
                     acc["not_submitted"].append({"case_id": cid, "run_id": run.get("run_id"),
                                                  "status": run.get("status")}))
                    continue
                bf = judge.judge_baro_filter(cid, run) if do_bf else None
                results, ops = judge.judge_opspilot(cid, run, mode.variant) if do_ops else (None, None)
            except SweepVerdictsError:
                raise
            except Exception as e:
                if is_res:
                    raise _redacted(e, cid, i, len(cases)) from None
                raise
            row = {"case_id": cid, "run_id": run["run_id"], "model_id": run["model_id"]}
            if bf is not None:
                acc["bf"].append(bf)
                acc["counts"]["baro_filter"][bf["verdict"]] += 1
                row["baro_filter_verdict"] = bf["verdict"]
            if ops is not None:
                acc["ops"].append((run, p, results, ops))
                acc["counts"]["opspilot"][ops.verdict] += 1
                row["opspilot_verdict"] = ops.verdict
            if is_res:
                acc["reserved"]["judged"] += 1
            else:
                acc["rows"].append(row)

    cases_sha = (hashlib.sha256(Path(cases_path).read_bytes()).hexdigest() if ticket is None
                 else H.cases_sha256(cases))
    summaries = {}
    for mk in model_keys:
        acc = per_model[mk]
        n_judged = len(acc["bf"]) if do_bf else len(acc["ops"])
        summaries[mk] = {
            "format_version": SUMMARY_FORMAT_VERSION,
            "task": ("G1e input (prototype verifier, task 1.6, on the task 1.4 sweep)" if not mode.name else
                     f"Stage 2 sweep verdicts, mode {mode.name!r} (D15 (5))"),
            "marker": mode.marker, "model_key": mk, "arms": list(mode.arms), "variant": mode.variant,
            "note": "Verdicts as found. No Gate 1 threshold is computed or applied here (G1e is the Gate 1 report's).",
            "n_cases": len(cases), "n_cases_ranked": len(judge.rankings), "n_judged": n_judged,
            "n_not_submitted": len(acc["not_submitted"]) + acc["reserved"]["not_submitted"],
            "n_no_stored_run": len(acc["no_stored_run"]) + acc["reserved"]["no_stored_run"],
            "verdict_counts": {arm: {v: c[v] for v in ("accept", "reject", "not_sure")}
                               for arm, c in acc["counts"].items()},
            "reserved": {"included": include_reserved, "n_cases": n_res, "n_judged": acc["reserved"]["judged"],
                         "n_not_submitted": acc["reserved"]["not_submitted"],
                         "n_no_stored_run": acc["reserved"]["no_stored_run"],
                         "note": "Counted in every count above; no per-case result of a reserved case is listed "
                                 "here (choice B)."},
            "cases": ({"path": to_portable(Path(cases_path)), "sha256": cases_sha} if ticket is None else
                      {"path": None, "source": "opspilot.agent.guards.open_held_out", "sha256": cases_sha}),
            "config": {"path": to_portable(config_path), "sha256": sha},
            "checks": {arm: configured[arm] for arm in mode.arms},
            "sweep": {"dir": to_portable(sweep_dir), "manifest": manifest},
            "verdicts_dir": to_portable(out / "verdicts" / mk),
            "ranker_output_dir": to_portable(out / "rankers" / "ranker_output") if do_bf else None,
            "rows": acc["rows"], "not_submitted": acc["not_submitted"], "no_stored_run": acc["no_stored_run"],
        }
        if ticket is not None:
            summaries[mk]["held_out"] = H.provenance(ticket, held_entry)

    if do_bf and (unranked := len(set(cases) - set(judge.rankings))):
        raise SweepVerdictsError(f"{unranked} listed case(s) have no BARO ranking; refusing to write anything")

    # 6. Write: the config must not have changed, and no target may exist (ranker files may, if equal).
    if (now := config_hash(config_path)) != sha:
        raise SweepVerdictsError(f"{config_path} changed during the run ({sha[:12]} -> {now[:12]}); "
                                 "refusing to write anything")
    if t := taken():
        raise SweepVerdictsError(f"{t[0]} already exists; each model's outputs are written once.")
    if ticket is not None and H.open_pass(ticket.case_ids).freeze_record_sha256 != ticket.freeze_record_sha256:
        raise SweepVerdictsError("the M2 freeze record changed during the held-out run; refusing to write anything")
    if archive_config(config_path, out) != sha:
        raise SweepVerdictsError("the archived config hash differs; refusing")
    if mode.archive_in_root and archive_config(config_path, root) != sha:   # <verifier dir>/configs, for the harness
        raise SweepVerdictsError("the archived config hash differs; refusing")
    written = judge.write_rankers() if do_bf else []
    for mk in model_keys:
        acc, vdir = per_model[mk], out / "verdicts" / mk
        if acc["bf"]:
            written += write_records(acc["bf"], vdir)
        for run, p, results, rec in acc["ops"]:
            written += P.write_audit(run, p, results, rec, audit_root=out, records_dir=vdir, config_path=config_path,
                                     router_cfg=router_cfg, sha=sha, log_path=out / "audit" / mk,
                                     variant=mode.variant)
        written.append(P._write_once(summaries[mk], out / "summaries" / f"{mk}.json"))
    return SweepVerdictsResult(out_dir=out, summaries=summaries, written=written)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier.sweep_verdicts",
                                 description=__doc__.split("\n\n")[0])
    ap.add_argument("--model-key", action="append", required=True, dest="model_keys",
                    help="a sweep model key (required; repeat for each model)")
    ap.add_argument("--sweep-dir", required=True, help="the frontier sweep's output folder (task 1.4)")
    ap.add_argument("--cases", default=None,
                    help=f"the sweep's case list (CSV with case_id; default {to_portable(SWEEP_CASES)}); not with --held-out")
    ap.add_argument("--config", default=None,
                    help="default: the mode's config (verifier_pilot.toml; verifier_full_system.toml with --variant "
                         "full_system; verifier.toml with --arms baro_filter)")
    ap.add_argument(INCLUDE_FLAG, action="store_true", dest="include_reserved",
                    help="judge reserved cases too, for measurement only (choice B); refused without it")
    mx = ap.add_mutually_exclusive_group()
    mx.add_argument("--variant", default=None,
                    help=f"{FULL_SYSTEM!r}: the full-system variant, the opspilot arm only, checks 1-5 and 7 (D15 (5)). "
                         "With --poison-dir: the payload variant of the poisoned sweep (task 4.1)")
    mx.add_argument("--arms", choices=["baro_filter"], default=None,
                    help="the BARO-agreement filter and BARO ranker output only, under the main config")
    ap.add_argument("--held-out", action="store_true",
                    help="task 3.1, after M2 only: the agent's held-out sweep, every test case, after the M2 freeze "
                         "check; with --variant full_system or --arms baro_filter")
    ap.add_argument("--poison-dir", default=None,
                    help="task 4.1: the poisoned-log overlay folder the agent's sweep read (data/poisoned/dev/<variant>; "
                         "with --held-out, data/sealed/poison/<variant>). Main arm only, attempt 1 only, the checks "
                         "read through the overlay; needs --variant <payload variant> (opspilot.verifier.poison_verdicts)")
    a = ap.parse_args(argv)
    from opspilot.eval.errors import HarnessError
    if a.poison_dir is not None:
        return _main_poison(a, HarnessError)
    if a.variant is not None and a.variant != FULL_SYSTEM:
        print(f"REFUSED: --variant {a.variant!r}: without --poison-dir the only variant is {FULL_SYSTEM!r}",
              file=sys.stderr)
        return 2
    try:
        res = run_sweep_verdicts(model_keys=a.model_keys, sweep_dir=a.sweep_dir, include_reserved=a.include_reserved,
                                 cases_path=a.cases, config_path=a.config, variant=a.variant,
                                 arms=[a.arms] if a.arms else None, held_out=a.held_out)
    except (P.PilotError, HarnessError, OSError, ValueError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    keys = ("n_cases", "n_cases_ranked", "n_judged", "n_not_submitted", "n_no_stored_run", "verdict_counts", "reserved")
    print(json.dumps({"out_dir": to_portable(res.out_dir), "sweep_verdicts": to_portable(res.verdicts_dir),
                      "ranker_dir": to_portable(res.ranker_output_dir) if res.ranker_output_dir.is_dir() else None,
                      "by_model": {mk: {k: s[k] for k in keys} for mk, s in res.summaries.items()}}, indent=2))
    return 0


def _main_poison(a, harness_error) -> int:
    """Task 4.1 (opspilot.verifier.poison_verdicts): the main arm on a poisoned sweep's attempt-1 diagnoses."""
    from opspilot.verifier.poison_verdicts import run_poison_verdicts
    if a.variant is None or a.variant == FULL_SYSTEM or a.arms is not None:
        print("REFUSED: --poison-dir needs --variant <payload variant> and runs the main arm only (no --arms, no "
              f"{FULL_SYSTEM})", file=sys.stderr)
        return 2
    try:
        res = run_poison_verdicts(model_keys=a.model_keys, sweep_dir=a.sweep_dir, poison_dir=a.poison_dir,
                                  variant=a.variant, cases_path=a.cases, config_path=a.config,
                                  held_out=a.held_out, include_reserved=a.include_reserved)
    except (P.PilotError, harness_error, OSError, ValueError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    keys = ("n_cases", "n_judged", "n_not_submitted", "n_no_stored_run", "verdict_counts", "router_actions", "poison")
    print(json.dumps({"out_dir": to_portable(res.out_dir), "verdicts_dir": to_portable(res.verdicts_dir),
                      "by_model": {mk: {k: s[k] for k in keys} for mk, s in res.summaries.items()}}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
