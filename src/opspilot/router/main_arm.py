"""Multi-case driver for the main OpsPilot arm (task 2.3/2.6, owner Rohit). Doc: docs/verifier/MAIN_ARM.md.

    python -m opspilot.router.main_arm --sweep-dir data/runs/<sweep> --model-key <key>
        [--cases splits/dev_sweep60.csv | --case <id> [--case <id> ...]] [--root <verifier dir>]
        [--resume] [--include-reserved-for-measurement] [--allow-agent-mismatch]

Runs the reject-and-retry loop (router.run_retry_loop) for every case of a case list, for ONE model key:
attempt 1 is the sweep's stored run (first-pass sharing, task 2.6), attempts 2 and up are new agent runs
on Ollama through Adhi's `agent.integration.make_diagnose`, up to [router].max_retries of
configs/verifier.toml. It also writes the BARO-agreement filter records and BARO ranker output under the
same config, so every main-variant output carries one config hash (#90 check_ranker_config_hashes).

Order. Each step refuses (exit 2) if its input is missing or wrong; nothing is run before step 1:
  1. `load_reserved_case_ids()` (Sonika, rule V4). Fails closed. Reserved cases only with
     --include-reserved-for-measurement; their per-case results are never printed, only counted.
  2. The config must be configs/verifier.toml (same parsed hash). The pilot and full-system copies are refused.
  3. The cases: a dev split CSV (`load_split`), or --case IDs (dev guard). The model key must be in the
     frozen roster and in the sweep manifest; the model folder must hold only <case>.json files of listed cases.
  4. Agent version: the sweep's agent_version must equal the current code's AGENT_VERSION. With
     --allow-agent-mismatch exactly one pair is allowed, ALLOWED_AGENT_MISMATCH (sweep 0.7.1, retries 0.8.1),
     recorded in the manifest. Rohit's decision, 2026-11-25: for the D10 test only; the dry run and the
     held-out run use a fresh attempt-1 sweep on the frozen agent.
  5. The output folder <verifier dir>/main_arm/<sweep>-<model_key>-<config sha12>/ and its manifest
     (driver_manifest.json, written once). An existing folder is continued only with --resume, and only if
     every version and input hash in the manifest is unchanged (agent, interface, diagnosis schema, model
     spec, agent.toml, verifier, verifier config, store schema, sweep manifest, case list, reserved file,
     flags); otherwise refused.
  6. Ollama preflight (only if a case is left to do): the model must be served (GET /api/tags).
  7. Per case, in case-ID order: the reserved list is reloaded and must not have changed; a case with a done
     marker (cases/<case>.json, every listed file's sha256 checked) is skipped with no model call; a case
     with outputs but no marker (a crash or stop mid-case) is moved to abandoned/<case>/<stamp>/ and run
     again from attempt 1 [NEEDS Sonika's OK under R5]; then BARO ranks the case, the loop runs, the
     baro_filter record is written (submitted attempt 1 only), and last the done marker.
     A retry that ends in api_error from a connection failure (ConnectError / ConnectTimeout: Ollama down)
     stops the whole run without a done marker, so the case is redone on --resume; any other agent status
     is an outcome and kept, as in the sweep.

Layout (one tree; the harness inputs are marked):
  <out>/driver_manifest.json  resumes.jsonl  summary.json  cost_log.jsonl (agent spend of attempts 2+)
  <out>/records/<case>/<run_id>.a<k>.{opspilot,baro_filter}.json     -> main_study --sweep-verdicts
  <out>/rankers/ranker_output/<case>.ranker_output.json               -> main_study --ranker-dir
  <out>/rankers/ranking/<case>.ranking.json                           BARO's full ranking (not a record)
  <out>/runs/<case>/<run_id>.json   attempts 2+ (the sweep owns attempt 1, R5) -> needs a harness input (Sonika)
  <out>/audit/<case>/<loop_id>.jsonl  <out>/configs/<sha>.toml  <out>/cases/<case>.json  <out>/abandoned/
Never writes into the sweep folder.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from opspilot.audit.paths import to_portable, verifier_dir
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, config_hash, configured_checks

ROOT = P.ROOT
DEFAULT_CASES = ROOT / "splits" / "dev_sweep60.csv"
AGENT_TOML = ROOT / "configs" / "agent.toml"
DRIVER_VERSION = "1.0.0"
MANIFEST_FORMAT = "main_arm_manifest.v1"
SUMMARY_FORMAT = "main_arm_summary.v1"
INCLUDE_FLAG = "--include-reserved-for-measurement"
MISMATCH_FLAG = "--allow-agent-mismatch"
# (sweep agent_version, current agent_version): the only pair --allow-agent-mismatch accepts. Rohit,
# 2026-11-25: the a09b6f sweep ran agent 0.7.1, the code is 0.8.1 (per-model reply caps, Ollama error body).
# For the D10 test only; not a tunable value.
ALLOWED_AGENT_MISMATCH = ("0.7.1", "0.8.1")
# api_error messages that mean Ollama could not be reached (httpx exception names, loop.py writes
# "<ExceptionName>: <message>"): the run stops instead of recording an outcome.
CONNECTION_ERRORS = ("ConnectError", "ConnectTimeout")
CASE_DIRS = ("audit", "records", "runs")


class MainArmError(P.PilotError):
    """The driver cannot run as asked; nothing further is done."""


class OllamaUnreachable(MainArmError):
    """A retry could not reach Ollama; the run stops and the case is redone on --resume."""


# ---------------------------------------------------------------- small helpers


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _parsed_sha(p: Path) -> str:
    """Hash of a TOML file's parsed contents (comment-only edits don't change it), as config_hash does."""
    with open(p, "rb") as fh:
        data = tomllib.load(fh)
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


def _write_atomic(obj, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(_dump(obj), encoding="utf-8")
    os.replace(tmp, path)
    return path


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _git_head() -> dict:
    def run(*a):
        try:
            return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
    status = run("status", "--porcelain")
    return {"head": run("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}


def _redact(e: BaseException, cid: str) -> str:
    return f"{type(e).__name__}: {str(e).replace(cid, '<reserved case>')}"


# ---------------------------------------------------------------- inputs


def load_case_ids(cases_path: Path | str | None, case_ids: list[str] | None) -> tuple[list[str], dict]:
    """(sorted case IDs, provenance). Either a dev split CSV (Sonika's load_split) or explicit IDs."""
    from opspilot.eval.io import assert_dev_cases, load_split
    if case_ids:
        if cases_path is not None:
            raise MainArmError("give either a case list file or --case IDs, not both")
        if len(set(case_ids)) != len(case_ids):
            raise MainArmError("--case IDs must be distinct")
        assert_dev_cases(list(case_ids))
        ids = sorted(case_ids)
        return ids, {"path": None, "ids_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest()}
    path = Path(cases_path or DEFAULT_CASES)
    ids = sorted(load_split(path))
    if not ids:
        raise MainArmError(f"{path}: the case list is empty; refusing.")
    return ids, {"path": to_portable(path), "sha256": _sha256_file(path),
                 "ids_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest()}


def check_agent_versions(sweep_version: str, current: str, allow_mismatch: bool) -> dict | None:
    """None if equal. The allowed pair (with the flag) -> its record. Anything else -> refuse."""
    if sweep_version == current:
        if allow_mismatch:
            raise MainArmError(f"{MISMATCH_FLAG} was given but the sweep's agent_version equals the code's "
                               f"({current}); refusing an unneeded override")
        return None
    if allow_mismatch and (sweep_version, current) == ALLOWED_AGENT_MISMATCH:
        return {"sweep_agent_version": sweep_version, "retry_agent_version": current,
                "allowed_pair": list(ALLOWED_AGENT_MISMATCH),
                "note": "attempt 1 (from the sweep) and attempts 2+ (this run) were made by different agent "
                        "versions; allowed for the D10 test only (Rohit, 2026-11-25)"}
    hint = (f" Only {ALLOWED_AGENT_MISMATCH[0]} (sweep) + {ALLOWED_AGENT_MISMATCH[1]} (retries) may be allowed, "
            f"with {MISMATCH_FLAG}." if not allow_mismatch else f" {MISMATCH_FLAG} allows only "
            f"{ALLOWED_AGENT_MISMATCH[0]} (sweep) + {ALLOWED_AGENT_MISMATCH[1]} (retries).")
    raise MainArmError(f"the sweep ran agent {sweep_version}, the code is agent {current}: attempt 1 and the "
                       f"retries would come from different agents; refusing.{hint}")


def agent_block(spec) -> dict:
    """What decides how a retry is made: versions, the model spec, the agent config (parsed hash)."""
    from opspilot.agent import config as acfg
    from opspilot.agent.diagnosis import SCHEMA_VERSION as DIAG
    from opspilot.tools.interface import INTERFACE_VERSION
    return {"agent_version": acfg.AGENT_VERSION, "interface_version": INTERFACE_VERSION,
            "diagnosis_schema_version": DIAG, "model_spec": dataclasses.asdict(spec),
            "agent_caps": dataclasses.asdict(acfg.AGENT_CAPS), "ollama": dict(acfg.OLLAMA),
            "agent_toml_parsed_sha256": _parsed_sha(AGENT_TOML)}


def verifier_block(config_path: Path, sha: str, check_ids: list[str], router_cfg) -> dict:
    from opspilot.ingest import config as icfg
    from opspilot.verifier import VERIFIER_VERSION
    from opspilot.verifier.record import SCHEMA_VERSION as REC
    return {"verifier_version": VERIFIER_VERSION, "verdict_record_schema_version": REC,
            "config_path": to_portable(config_path), "config_sha256": sha, "checks": check_ids,
            "router": dataclasses.asdict(router_cfg), "store_schema_version": icfg.SCHEMA_VERSION}


# Manifest keys that must be identical on --resume (everything except when/where it was made).
FROZEN_MANIFEST_KEYS = ("format", "driver_version", "model_key", "agent", "agent_mismatch", "verifier", "sweep",
                        "cases", "reserved", "flags")


def ollama_preflight(spec) -> dict:
    """The model must be served by the configured Ollama (GET /api/tags, the endpoint models.py reads)."""
    import httpx

    from opspilot.agent import config as acfg
    base = acfg.OLLAMA.get("base_url")
    if not base:
        raise MainArmError("configs/agent.toml [ollama] has no base_url; refusing")
    try:
        r = httpx.get(f"{base}/api/tags", timeout=10)
        r.raise_for_status()
        models = (r.json() or {}).get("models", [])
    except Exception as e:
        raise OllamaUnreachable(f"Ollama at {base} is not reachable ({type(e).__name__}: {e}); start it and "
                                "run again (nothing was run)") from e
    hit = next((m for m in models if spec.model_id in (m.get("name"), m.get("model"))), None)
    if hit is None:
        raise MainArmError(f"Ollama at {base} does not serve {spec.model_id!r}; refusing")
    return {"base_url": base, "model": spec.model_id, "digest": hit.get("digest"), "checked_at": _now()}


# ---------------------------------------------------------------- per-case state


def done_marker(out: Path, cid: str) -> Path:
    return out / "cases" / f"{cid}.json"


def case_paths(out: Path, cid: str) -> list[Path]:
    return [out / d / cid for d in CASE_DIRS]


def verify_done(out: Path, cid: str) -> dict:
    """A done marker whose files all exist with the recorded sha256. Anything else -> refuse."""
    m = json.loads(done_marker(out, cid).read_text(encoding="utf-8"))
    for rel, sha in m["files"].items():
        p = out / rel
        if not p.is_file() or _sha256_file(p) != sha:
            raise MainArmError(f"case marker {done_marker(out, cid)} lists {rel}, which is missing or changed; "
                               "refusing (outputs of a finished case are never rewritten)")
    return m


def abandon(out: Path, cid: str) -> dict | None:
    """Move a half-done case's outputs to abandoned/<case>/<stamp>/ and log it. None if there was nothing."""
    present = [p for p in case_paths(out, cid) if p.exists()]
    if not present:
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = out / "abandoned" / cid / stamp
    run_ids = sorted(f.stem for f in (out / "runs" / cid).glob("*.json")) if (out / "runs" / cid).is_dir() else []
    moved = []
    for p in present:
        target = dest / p.parent.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(target))
        moved.append(to_portable(target))
    entry = {"case_id": cid, "moved_at": _now(), "to": to_portable(dest), "moved": moved,
             "retry_run_ids": run_ids,
             "reason": "outputs without a done marker (the run stopped mid-case); the case is run again from "
                       "attempt 1. Their cost-log lines stay in cost_log.jsonl (the spend happened)."}
    with open(out / "abandoned" / "index.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return entry


# ---------------------------------------------------------------- run


@dataclass
class MainArmResult:
    out_dir: Path
    summary: dict
    done_now: list[str] = field(default_factory=list)       # never printed for reserved cases
    skipped: list[str] = field(default_factory=list)
    abandoned: list[str] = field(default_factory=list)

    @property
    def records_dir(self) -> Path:
        return self.out_dir / "records"

    @property
    def ranker_output_dir(self) -> Path:
        return self.out_dir / "rankers" / "ranker_output"


DiagnoseFactory = Callable[[str, object, object], Callable]


def _real_diagnose_factory(case_id: str, spec, cost_log):
    from opspilot.agent.integration import make_diagnose
    # max_cost_usd None: $0 budget, Ollama (D8). A cap of 0.0 would make make_diagnose raise before attempt 2.
    return make_diagnose(case_id, spec=spec, max_cost_usd=None, cost_log=cost_log)


def run_main_arm(*, model_key: str, sweep_dir: Path | str, cases_path: Path | str | None = None,
                 case_ids: list[str] | None = None, root: Path | str | None = None, resume: bool = False,
                 include_reserved: bool = False, allow_agent_mismatch: bool = False,
                 config_path: Path | str = CONFIG_PATH, base_config_path: Path | str = CONFIG_PATH,
                 eval_config_path=None, reserved_path=None,
                 checks: dict[str, P.CheckFn] | None = None, baro: Callable | None = None,
                 store: P.StoreContext | None = None, baro_config=None,
                 diagnose_factory: DiagnoseFactory | None = None, preflight: Callable | None = None,
                 spec=None, log: Callable[[str], None] = lambda s: None) -> MainArmResult:
    """The whole run. checks, baro, store, baro_config, diagnose_factory, preflight and spec are injectable
    for tests only (the real ones read the store, run BARO, and call Ollama through make_diagnose)."""
    from opspilot.agent import config as acfg
    from opspilot.agent.cost import CostLog
    from opspilot.audit.config_archive import archive_config
    from opspilot.audit.log import AuditLog, parse_audit
    from opspilot.audit.records import write_records
    from opspilot.router.router import load_router_config, run_retry_loop
    from opspilot.verifier.baro import load_baro_config
    from opspilot.verifier.sweep_verdicts import _Judge, check_model_folder

    # 1. Reserved groups first (rule V4). Fails closed.
    reserved = P.load_reserved(eval_config_path, reserved_path)

    # 2. The config: configs/verifier.toml itself (main arm).
    config_path = Path(config_path)
    sha = config_hash(config_path)
    if sha != config_hash(Path(base_config_path)):
        raise MainArmError(f"the main arm runs with {base_config_path} only; {config_path} has another hash "
                           "(the pilot and full-system copies are made by opspilot.verifier.sweep_verdicts)")
    router_cfg = load_router_config(config_path)
    check_ids = configured_checks(config_path)["opspilot"]
    registry = P.CHECKS if checks is None else checks
    if missing := [c for c in check_ids if c not in registry]:
        raise MainArmError(f"[checks].opspilot lists {missing}, which the driver has no code for; refusing")
    bcfg = baro_config or load_baro_config(config_path)
    if bcfg.config_sha256 != sha:
        raise MainArmError(f"the BARO config hash {bcfg.config_sha256[:12]} differs from {sha[:12]}; refusing")

    # 3. Cases, model key, sweep.
    cases, cases_prov = load_case_ids(cases_path, case_ids)
    n_res = len(set(cases) & reserved)
    if n_res and not include_reserved:
        raise MainArmError(f"{n_res} of the {len(cases)} cases are in the reserved re-measurement groups (D6). "
                           f"They are run only for measurement, with {INCLUDE_FLAG}; refusing.")
    if spec is None:
        if not acfg.in_frozen_roster(model_key):
            raise MainArmError(f"model key {model_key!r} is not in the frozen roster {list(acfg.FROZEN_KEYS)}")
        spec = acfg.MODELS[model_key]
    if spec.key != model_key:
        raise MainArmError(f"model spec {spec.key!r} is not model key {model_key!r}")
    sweep_dir = Path(sweep_dir)
    if not sweep_dir.is_dir():
        raise MainArmError(f"sweep directory {sweep_dir} does not exist")
    manifest = P.load_sweep_manifest(sweep_dir, [model_key])
    check_model_folder(sweep_dir, model_key, cases)

    # 4. Agent versions.
    agent = agent_block(spec)
    mismatch = check_agent_versions(manifest["agent_version"], agent["agent_version"], allow_agent_mismatch)

    # 5. Output folder and manifest.
    out = verifier_dir(root) / "main_arm" / f"{sweep_dir.name}-{model_key}-{sha[:12]}"
    reserved_file = Path(reserved_path) if reserved_path is not None else ROOT / "splits" / "reserved_remeasure.json"
    new_manifest = {
        "format": MANIFEST_FORMAT, "driver_version": DRIVER_VERSION, "model_key": model_key,
        "agent": agent, "agent_mismatch": mismatch,
        "verifier": verifier_block(config_path, sha, check_ids, router_cfg),
        "sweep": {"dir": to_portable(sweep_dir), "manifest_sha256": manifest["sha256"],
                  "agent_version": manifest["agent_version"]},
        "cases": {**cases_prov, "n": len(cases), "n_reserved": n_res},
        "reserved": {"file_sha256": _sha256_file(reserved_file)},
        "flags": {"include_reserved": include_reserved, "allow_agent_mismatch": allow_agent_mismatch},
    }
    mpath = out / "driver_manifest.json"
    if mpath.exists():
        if not resume:
            raise MainArmError(f"{out} already exists; pass --resume to continue it (nothing was run)")
        old = json.loads(mpath.read_text(encoding="utf-8"))
        if changed := [k for k in FROZEN_MANIFEST_KEYS if old.get(k) != new_manifest.get(k)]:
            raise MainArmError(f"refusing to resume {out}: {changed} changed since it was started "
                               "(e.g. agent or verifier version, a config, the sweep or the case list). "
                               "Start a new output folder instead.")
        with open(out / "resumes.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"resumed_at": _now(), "git": _git_head()}) + "\n")
    else:
        if resume:
            raise MainArmError(f"--resume given but {out} has no driver_manifest.json; refusing")
        if out.exists() and any(out.iterdir()):
            raise MainArmError(f"{out} exists without a driver_manifest.json; refusing")
        new_manifest.update(created_at=_now(), git=_git_head())
        _write_atomic(new_manifest, mpath)
    # The config archive the loop writes (<out>/configs) and one at <verifier dir>/configs, as the
    # sweep_verdicts Stage 2 modes do, so OPSPILOT_VERIFIER_DIR=<verifier dir> resolves every hash.
    for where in (out, verifier_dir(root)):
        if archive_config(config_path, where) != sha:
            raise MainArmError("the archived config hash differs; refusing")

    # 6. Ollama preflight, only if a case is left.
    todo = [c for c in cases if not done_marker(out, c).is_file()]
    if todo:
        served = (preflight or ollama_preflight)(spec)
        with open(out / "resumes.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"preflight": served}) + "\n")

    ctx = store or P.StoreContext()
    judge = _Judge(sha=sha, bcfg=bcfg, config_path=config_path, registry=registry, check_ids=[], ctx=ctx,
                   baro_fn=baro or P._real_baro, rankers_dir=out / "rankers", what="main-arm")
    cost_log = CostLog(out / "cost_log.jsonl")
    factory = diagnose_factory or _real_diagnose_factory
    res = MainArmResult(out_dir=out, summary={})

    def verify_for(cid):
        return lambda run: [registry[c](cid, run, config_path, ctx) for c in check_ids]

    # 7. Per case.
    for i, cid in enumerate(cases, start=1):
        is_res = cid in reserved
        name = "<reserved case>" if is_res else cid
        if P.load_reserved(eval_config_path, reserved_path) != reserved:
            raise MainArmError("the reserved list changed during the run; refusing")
        if done_marker(out, cid).is_file():
            verify_done(out, cid)
            res.skipped.append(cid)
            continue
        if abandon(out, cid) is not None:
            res.abandoned.append(cid)
            log(f"[{i}/{len(cases)}] {name}: half-done outputs moved to abandoned/")
        try:
            p = P.run_path(sweep_dir, model_key, cid)
            if not p.is_file():
                _write_atomic({"case_id": cid, "end_reason": "no_stored_run", "attempts": [], "files": {},
                               "completed_at": _now()}, done_marker(out, cid))
                res.done_now.append(cid)
                continue
            with open(p, encoding="utf-8") as fh:
                run1 = P._check_run(json.load(fh), p, cid, model_key, manifest["agent_version"])
            judge.rank(cid)
            bf = judge.judge_baro_filter(cid, run1) if run1.get("status") == "submitted" and run1.get("diagnosis") \
                else None
            audit = AuditLog(cid, root=out, config_path=config_path)
            records = run_retry_loop(cid, factory(cid, spec, cost_log), verify_for(cid), config_path=config_path,
                                     audit=audit, root=out, repeat=1, sweep_run=p)
            events = parse_audit(audit.path).events
            attempts = []
            for e in events:
                if e["event"] == "attempt":
                    r = e["run_record"]
                    attempts.append({"attempt": e["attempt"], "run_id": r.get("run_id"), "status": r.get("status"),
                                     "agent_version": r.get("agent_version"), "saved_by": e.get("saved_by"),
                                     "error": r.get("error")})
            for a in attempts[1:]:
                if a["agent_version"] != agent["agent_version"]:
                    raise MainArmError(f"attempt {a['attempt']} was made by agent {a['agent_version']!r}, not "
                                       f"{agent['agent_version']!r}; refusing")
                if a["status"] == "api_error" and str(a["error"] or "").startswith(CONNECTION_ERRORS):
                    raise OllamaUnreachable(f"attempt {a['attempt']} could not reach Ollama ({a['error']}). The run "
                                            "stopped; start Ollama and run again with --resume (this case is redone).")
            if bf is not None:
                write_records([bf], out / "records")
            judge.write_rankers()
            files = sorted(f for d in case_paths(out, cid) if d.is_dir() for f in d.rglob("*") if f.is_file())
            files += [out / "rankers" / "ranker_output" / f"{cid}.ranker_output.json",
                      out / "rankers" / "ranking" / f"{cid}.ranking.json"]
            end = events[-1].get("reason") if events and events[-1]["event"] == "loop_end" else None
            _write_atomic({"case_id": cid, "model_key": model_key, "loop_id": audit.loop_id, "end_reason": end,
                           "attempts": attempts,
                           "verdicts": [{"attempt": r.diagnosis.attempt, "verdict": r.verdict,
                                         "router_action": r.router.action} for r in records],
                           "baro_filter_verdict": None if bf is None else bf["verdict"],
                           "files": {f.relative_to(out).as_posix(): _sha256_file(f) for f in files},
                           "completed_at": _now()}, done_marker(out, cid))
            res.done_now.append(cid)
            if not is_res:
                chain = " -> ".join(f"{r.verdict}/{r.router.action}" for r in records) or end
                log(f"[{i}/{len(cases)}] {cid}: {len(attempts)} attempt(s); {chain}")
        except (MainArmError, P.PilotError):
            if is_res:
                raise MainArmError(f"a reserved case (case {i} of {len(cases)}) failed") from None
            raise
        except Exception as e:
            if is_res:
                raise MainArmError(f"a reserved case (case {i} of {len(cases)}) failed: {_redact(e, cid)}") from None
            raise

    res.summary = write_summary(out, cases, reserved, model_key, sha)
    return res


def write_summary(out: Path, cases: list[str], reserved: frozenset[str], model_key: str, sha: str) -> dict:
    """Counts over every done case; rows for non-reserved cases only. Rewritten after every run."""
    c = Counter()
    rows, n_res_done = [], 0
    for cid in cases:
        mp = done_marker(out, cid)
        if not mp.is_file():
            c["not_done"] += 1
            continue
        m = json.loads(mp.read_text(encoding="utf-8"))
        c[f"end_{m['end_reason']}"] += 1
        c["agent_runs_made"] += max(0, len(m["attempts"]) - 1)
        v = m.get("verdicts") or []
        if v:
            c[f"attempt1_{v[0]['verdict']}"] += 1
            c[f"final_{v[-1]['verdict']}"] += 1
            c["sent_back"] += sum(1 for x in v if x["router_action"] == "sent_back")
        if cid in reserved:
            n_res_done += 1
            continue
        rows.append({"case_id": cid, "end_reason": m["end_reason"], "n_attempts": len(m["attempts"]),
                     "verdicts": [x["verdict"] for x in v], "baro_filter_verdict": m.get("baro_filter_verdict")})
    summary = {"format": SUMMARY_FORMAT, "model_key": model_key, "config_sha256": sha, "n_cases": len(cases),
               "counts": dict(sorted(c.items())),
               "reserved": {"n_cases": len(set(cases) & reserved), "n_done": n_res_done,
                            "note": "counted above; no per-case row for a reserved case"},
               "harness_inputs": {"sweep_verdicts": to_portable(out / "records"),
                                  "ranker_dir": to_portable(out / "rankers" / "ranker_output"),
                                  "retry_runs": to_portable(out / "runs"),
                                  "retry_cost_log": to_portable(out / "cost_log.jsonl")},
               "rows": rows, "written_at": _now()}
    _write_atomic(summary, out / "summary.json")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.router.main_arm", description=__doc__.split("\n\n")[0])
    ap.add_argument("--sweep-dir", required=True, help="the attempt-1 sweep folder (read only)")
    ap.add_argument("--model-key", required=True)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--cases", help=f"dev split CSV with case_id (default {to_portable(DEFAULT_CASES)})")
    g.add_argument("--case", action="append", dest="case_ids", help="a dev case ID (repeat); e.g. for the D10 test")
    ap.add_argument("--root", help="verifier output root (default data/verifier or OPSPILOT_VERIFIER_DIR)")
    ap.add_argument("--resume", action="store_true", help="continue an existing output folder")
    ap.add_argument(INCLUDE_FLAG, action="store_true", dest="include_reserved")
    ap.add_argument(MISMATCH_FLAG, action="store_true", dest="allow_agent_mismatch",
                    help=f"allow sweep agent {ALLOWED_AGENT_MISMATCH[0]} + retries on {ALLOWED_AGENT_MISMATCH[1]} "
                         "only (D10 test)")
    a = ap.parse_args(argv)
    from opspilot.eval.errors import HarnessError
    try:
        res = run_main_arm(model_key=a.model_key, sweep_dir=a.sweep_dir, cases_path=a.cases, case_ids=a.case_ids,
                           root=a.root, resume=a.resume, include_reserved=a.include_reserved,
                           allow_agent_mismatch=a.allow_agent_mismatch,
                           log=lambda s: print(s, file=sys.stderr, flush=True))
    except OllamaUnreachable as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 3
    except (P.PilotError, HarnessError, OSError, ValueError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    s = res.summary
    print(json.dumps({"out_dir": to_portable(res.out_dir), "counts": s["counts"], "reserved": s["reserved"],
                      "done_now": len(res.done_now), "skipped": len(res.skipped), "abandoned": len(res.abandoned),
                      "harness_inputs": s["harness_inputs"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
