"""BARO-agreement pilot runner (task 1.7, owner Rohit). Doc: docs/verifier/PILOT.md.

    python -m opspilot.verifier.pilot --model-key <key> --sweep-dir <dir> [--model-key <key2> ...]

Judges the frontier sweep's STORED attempt-1, repeat-1 agent runs (task 1.4) of the pilot cases
with both arms, the BARO-agreement filter and OpsPilot, and writes the G1a agreement input. It
makes no model calls.

Order. Each step refuses (exit 2) if its input is missing or wrong:
  1. `load_reserved_case_ids()` (Sonika, rule V4 / D4) runs before anything else. Fails closed.
  2. The pilot case list `splits/pilot_cases.json` (Sonika, PR #33), read with her
     `load_pilot_case_ids()`. The runner never draws its own list. The file is a non-empty JSON
     array of distinct dev case IDs, and its SHA-256 must equal `[pilot] sha256` in
     configs/eval.toml (fails closed when that key is unset or differs).
     Every case is checked against the reserved IDs; any overlap -> refuse.
  3. The sweep's `manifest.json` must exist, be an agent sweep and list every requested model
     key. Its hash, agent_version and roster_frozen go into the summary.
  4. The pilot config `configs/verifier_pilot.toml` is frozen at config hash 0e7d95f3… (D12, PR #78):
     [router] max_retries = 0, so a rejected attempt 1 is final (R3), and [checks].opspilot = checks 1-3
     (the Stage 1 prototype). Any other hash -> refuse (`check_pilot_config`).
     It is archived with `archive_config`, and its hash is the one hash on every output of
     both arms.
  5. Per model key (a required parameter, never discovered) and per case, in case-ID order:
     - the reserved list is reloaded and the case checked again;
     - the run `<sweep_dir>/<model_key>/<case_id>.json` is read. A malformed run (wrong type,
       case, model key or agent_version; attempt or repeat missing or not 1; store version
       not the code's) -> refuse;
     - no stored run, or a run that didn't submit -> listed separately, not judged;
     - BARO ranks each case once, shared by all model keys; then the baro_filter record and
       the OpsPilot record (checks = [checks].opspilot of the pilot config, as configured).
  6. Outputs go under `<verifier dir>/pilot/<pilot sha[:12]>-<config sha[:12]>/` (git-ignored,
     never records/):
       rankers/                       BARO rankings + ranker outputs, shared by all models
       <model_key>/verdicts/          both arms' records for that model (write_records
                                      layout); this folder is the Gate 1 report's pilot input
       <model_key>/audit/, configs/   one audit log per case, so scripts/replay.py can replay
                                      the opspilot records
       <model_key>/summary.json       accept decisions per case and the agreement as found
     There is ONE folder per model, so one model's verdicts never meet another model's agent
     runs (Sonika's PR #30 blocker). No Gate 1 threshold is computed or applied here: G1a is
     applied by Sonika's decision record. Nothing is written until every case is done and every
     hash is checked. A model folder is written once (it must not exist yet); a ranker file that
     already exists must match the new one, apart from produced_at.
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
from opspilot.verifier.record import (
    CONFIG_PATH,
    CheckResult,
    config_hash,
    configured_checks,
)

ROOT = Path(__file__).resolve().parents[3]
PILOT_CASES = ROOT / "splits" / "pilot_cases.json"
PILOT_CONFIG = ROOT / "configs" / "verifier_pilot.toml"
# The one key the pilot config changes, and its value. Sonika's answer on PR #30
# (https://github.com/Adhithyan245/OpsPilot/pull/30#pullrequestreview-5884474702); D5 row.
PILOT_OVERRIDES = {("router", "max_retries"): 0}
# FROZEN pilot config (Sonika, 2026-11-25): Gate 1 records are validated against this config hash
# (record.config_hash, the parsed content), recorded in D12 and docs/eval/gate1_rules.md (G1e). The pilot config is
# no longer kept in step with verifier.toml; keeping in step applies only to the configs derived from verifier.toml
# (verifier_full_system.toml, check_full_system_config). New verifier.toml keys are optional (absent = unset = off /
# current behaviour), so this file still loads. Its [checks].opspilot is checks 1-3 (the G1e prototype); verifier.toml's
# main arm is checks 1, 2, 3 and 5 since D15 (5).
PILOT_CONFIG_SHA256 = "0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55"
# The full-system variant (D15 (5)): checks 1 to 5 and 7, no retries (the stored first pass only, no
# model calls). Records carry variant = FULL_SYSTEM. D5 row for max_retries.
FULL_SYSTEM = "full_system"
FULL_SYSTEM_CONFIG = ROOT / "configs" / "verifier_full_system.toml"
FULL_SYSTEM_OVERRIDES = {("router", "max_retries"): 0,
                         ("checks", "opspilot"): ["check1", "check2", "check3", "check4", "check5", "check7"]}
SUMMARY_FORMAT_VERSION = "2.0.0"
MARKER = "first pass, no retries"
# G1a's denominator as decided in docs/eval/gate1_rules.md (G1a row) and opspilot.eval.agreement.
DENOMINATOR = ("submitted attempt-1 diagnoses (repeat 1); non-submitted runs and pilot cases with no stored run "
               "are not in the rate and are counted separately (docs/eval/gate1_rules.md, G1a row)")


class PilotError(RuntimeError):
    """The pilot cannot run as asked; nothing further is done."""


# ---------------------------------------------------------------- inputs


def load_eval_config(eval_config_path=None):
    from opspilot.eval.config import EVAL_CONFIG, EvalConfig
    return EvalConfig.load(eval_config_path or EVAL_CONFIG)


def load_pilot_cases(path: Path | str = PILOT_CASES, eval_config=None) -> tuple[list[str], str]:
    """The pilot case IDs (sorted) and the file's SHA-256, read with Sonika's `load_pilot_case_ids()`
    (opspilot.eval.reserved, from PR #33), so there is one loader that can't drift. It checks the file
    against `[pilot] sha256` and fails closed (missing file, unset, malformed or different hash, bad
    content, a non-dev case). The runner adds one rule of its own: an empty list is refused."""
    from opspilot.eval.reserved import load_pilot_case_ids

    cfg = eval_config if eval_config is not None else load_eval_config()
    ids = load_pilot_case_ids(cfg, Path(path))
    if not ids:
        raise PilotError(f"{path}: the pilot list is empty; refusing.")
    return sorted(ids), cfg.require("pilot.sha256")     # the helper has checked the file against this hash


def load_reserved(eval_config_path=None, reserved_path=None) -> frozenset[str]:
    """Sonika's load_reserved_case_ids (opspilot.eval.reserved), with the eval config loaded."""
    from opspilot.eval.reserved import load_reserved_case_ids

    return load_reserved_case_ids(load_eval_config(eval_config_path), reserved_path)


def assert_not_reserved(case_ids, reserved: frozenset[str]) -> None:
    if hit := sorted(set(case_ids) & reserved):
        raise PilotError(f"{len(hit)} case(s) are in the reserved re-measurement groups (D4), e.g. {hit[:3]}. "
                         "Nothing is run, inspected or tuned on them; refusing.")


def load_sweep_manifest(sweep_dir: Path, model_keys: list[str]) -> dict:
    """The sweep's provenance (opspilot.agent.sweep manifest.json). Refuses a missing or foreign
    manifest, or a model key the sweep didn't run."""
    p = Path(sweep_dir) / "manifest.json"
    if not p.is_file():
        raise PilotError(f"{p} does not exist: not a sweep folder (opspilot.agent.sweep writes manifest.json); refusing")
    data = p.read_bytes()
    try:
        m = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PilotError(f"{p}: not valid JSON ({e})") from e
    if not isinstance(m, dict) or m.get("kind") != "agent_sweep" or not isinstance(m.get("models"), list):
        raise PilotError(f"{p} is not an agent sweep manifest (kind 'agent_sweep' with a models list)")
    keys = [x.get("key") for x in m["models"] if isinstance(x, dict)]
    if missing := [k for k in model_keys if k not in keys]:
        raise PilotError(f"model key(s) {missing} are not in the sweep manifest {p} (it ran {keys}); refusing")
    if not isinstance(m.get("agent_version"), str) or not m["agent_version"]:
        raise PilotError(f"{p} has no agent_version")
    return {"path": to_portable(p), "sha256": hashlib.sha256(data).hexdigest(),
            "agent_version": m["agent_version"], "roster_frozen": m.get("roster_frozen"),
            "started_at": m.get("started_at"), "resumed_at": m.get("resumed_at", [])}


def _parsed(path: Path) -> dict:
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def check_derived_config(path: Path | str, base_path: Path | str, overrides: dict[tuple[str, str], object], *,
                         what: str) -> None:
    """Refuse unless the config at `path` equals `base_path` except the `overrides` keys, each of which must
    be present and hold exactly its value (a pinned value, so an edit to it is refused too)."""
    derived, base = _parsed(Path(path)), _parsed(Path(base_path))
    errs = []
    for (sec, key), want in overrides.items():
        got = derived.get(sec, {}).get(key, "<missing>")
        if got != want or isinstance(got, bool):
            errs.append(f"[{sec}] {key} must be {want!r} in the {what} config, got {got!r}")
        if sec in derived and key in derived[sec] and key in base.get(sec, {}):
            derived = copy.deepcopy(derived)
            derived[sec][key] = base[sec][key]
    if derived != base:
        diff = sorted(k for k in set(derived) | set(base) if derived.get(k) != base.get(k))
        errs.append(f"sections differ from {base_path} beyond {sorted(f'{s}.{k}' for s, k in overrides)}: {diff}")
    if errs:
        sets = ", ".join(f"[{s}] {k} = {v!r}" for (s, k), v in overrides.items())
        raise PilotError(f"{path} is not a {what} copy of {base_path}: " + "; ".join(errs)
                         + f". Copy verifier.toml again and set {sets}.")


def check_pilot_config(pilot_path: Path | str = PILOT_CONFIG) -> None:
    """Refuse unless the pilot config is the frozen one: its config hash equals PILOT_CONFIG_SHA256 (and so
    max_retries = 0, PILOT_OVERRIDES). It is not compared with verifier.toml any more."""
    pilot_path = Path(pilot_path)
    got = config_hash(pilot_path)
    if got != PILOT_CONFIG_SHA256:
        raise PilotError(f"{pilot_path} has config hash {got}, but the pilot config is frozen at {PILOT_CONFIG_SHA256} "
                         "(Gate 1 records are validated against it; D12). Restore configs/verifier_pilot.toml from "
                         "dev; don't edit it.")
    pilot = _parsed(pilot_path)
    for (sec, key), want in PILOT_OVERRIDES.items():   # holds for the frozen file; kept as a readable guard
        got_v = pilot.get(sec, {}).get(key, "<missing>")
        if got_v != want or isinstance(got_v, bool):
            raise PilotError(f"[{sec}] {key} must be {want!r} in the pilot config, got {got_v!r}")


def check_full_system_config(path: Path | str = FULL_SYSTEM_CONFIG, base_path: Path | str = CONFIG_PATH) -> None:
    """Refuse unless the full-system config equals the verifier config except FULL_SYSTEM_OVERRIDES."""
    check_derived_config(path, base_path, FULL_SYSTEM_OVERRIDES, what="full-system")


# ---------------------------------------------------------------- checks


class StoreContext:
    """One read-only store connection for a whole pilot run, opened on first use. `held_out` is the
    HeldOutPass of a held-out run (opspilot.agent.guards.open_held_out, #101), passed to every check and
    to BARO; None (every dev run) keeps the dev-only guard."""

    def __init__(self, tools=None, held_out=None):
        self._tools = tools
        self.held_out = held_out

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
    return run_check1(case_id, run["diagnosis"], run, tools=ctx.tools, cfg=load_check1_config(cfg_path),
                      held_out=getattr(ctx, "held_out", None))


def _c2(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check2 import load_check2_config, run_check2
    return run_check2(case_id, run["diagnosis"], tools=ctx.tools, cfg=load_check2_config(cfg_path),
                      held_out=getattr(ctx, "held_out", None))


def _c3(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check3 import load_check3_config, run_check3
    return run_check3(case_id, run["diagnosis"], tools=ctx.tools, cfg=load_check3_config(cfg_path),
                      held_out=getattr(ctx, "held_out", None))


def _c4(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check4 import load_check4_config, run_check4
    from opspilot.verifier.onset import load_onset_config
    return run_check4(case_id, run["diagnosis"], con=ctx.con, cfg=load_check4_config(cfg_path),
                      onset_cfg=load_onset_config(cfg_path), held_out=getattr(ctx, "held_out", None))


def _c5(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check5 import load_check5_config, run_check5
    return run_check5(case_id, run["diagnosis"], tools=ctx.tools, cfg=load_check5_config(cfg_path),
                      held_out=getattr(ctx, "held_out", None))


def _c7(case_id, run, cfg_path, ctx):
    from opspilot.verifier.check7 import load_check7_config, run_check7
    from opspilot.verifier.onset import load_onset_config
    return run_check7(case_id, run["diagnosis"], con=ctx.con, cfg=load_check7_config(cfg_path),
                      onset_cfg=load_onset_config(cfg_path), held_out=getattr(ctx, "held_out", None))


# Every check on dev, each with its config read from the pilot config. Which ones run is
# [checks].opspilot of that config (checks 1-3 until Gate 1); check 6 is out of scope.
CHECKS: dict[str, CheckFn] = {"check1": _c1, "check2": _c2, "check3": _c3, "check4": _c4,
                              "check5": _c5, "check7": _c7}


def _real_baro(case_id, cfg, ctx):
    from opspilot.verifier.baro import run_baro
    return run_baro(case_id, con=ctx.con, cfg=cfg, held_out=getattr(ctx, "held_out", None))


# ---------------------------------------------------------------- run


@dataclass
class PilotResult:
    out_dir: Path
    summaries: dict[str, dict]                       # per model key
    written: list[Path] = field(default_factory=list)

    def model_dir(self, model_key: str) -> Path:
        return self.out_dir / model_key


def run_path(sweep_dir: Path, model_key: str, case_id: str) -> Path:
    """The sweep's attempt-1, repeat-1 file (opspilot.agent.sweep.run_sweep layout)."""
    return Path(sweep_dir) / model_key / f"{case_id}.json"


def _dump(obj: dict) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def _write_once(obj: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(_dump(obj))
    except FileExistsError:
        raise PilotError(f"{path} already exists; pilot outputs are written once. Move the old run away "
                         "by hand if it must be redone.") from None
    return path


def _same_ranker_file(path: Path, obj: dict) -> bool:
    with open(path, encoding="utf-8") as fh:
        old = json.load(fh)
    strip = lambda d: {k: v for k, v in d.items() if k != "produced_at"}
    return strip(old) == strip(obj)


def _check_run(run: object, p: Path, cid: str, mk: str, agent_version: str) -> dict:
    """Refuse a malformed or foreign run file (Adhi's and Sonika's PR #30 points)."""
    if not isinstance(run, dict) or run.get("record_type") != "agent_run":
        raise PilotError(f"{p} is not an agent run record")
    if run.get("case_id") != cid:
        raise PilotError(f"{p} holds a run for case {run.get('case_id')!r}, not {cid!r}; refusing")
    if run.get("model_key") != mk:
        raise PilotError(f"{p} holds a run for model_key {run.get('model_key')!r}, not {mk!r}; refusing")
    for k in ("attempt", "repeat"):
        v = run.get(k)
        if v is None:
            raise PilotError(f"{p} has no {k!r} field; a malformed run record is refused, not guessed")
        if v != 1 or isinstance(v, bool):
            raise PilotError(f"{p} has {k} = {v!r}; the pilot judges the sweep's attempt-1, repeat-1 runs only")
    if run.get("agent_version") != agent_version:
        raise PilotError(f"{p} has agent_version {run.get('agent_version')!r}, but the sweep manifest says "
                         f"{agent_version!r}; refusing")
    return run


class Judge:
    """Judges one stored attempt-1 run with both arms under one config. Shared by the pilot and the
    G1e sweep-verdicts runner (opspilot.verifier.sweep_verdicts), so both judge with the same code.
    BARO ranks each case once (cached here, shared by every model key). It makes no model call: it
    reads the run, runs the configured checks and BARO on the store, and builds the records."""

    def __init__(self, *, sha: str, bcfg, config_path: Path, registry: dict[str, CheckFn], check_ids: list[str],
                 ctx: StoreContext, baro_fn: Callable, rankers_dir: Path, what: str = "pilot"):
        self.sha, self.bcfg, self.config_path = sha, bcfg, Path(config_path)
        self.registry, self.check_ids, self.ctx, self.baro_fn = registry, check_ids, ctx, baro_fn
        self.rankers_dir, self.what = Path(rankers_dir), what
        self.rankings: dict[str, dict] = {}
        self.ranker_files: list[tuple[dict, Path]] = []

    def rank(self, cid: str) -> dict:
        from opspilot.verifier.baro import to_ranker_output
        if cid not in self.rankings:
            ranking = self.baro_fn(cid, self.bcfg, self.ctx)
            ro = to_ranker_output(ranking)
            for what, h in (("ranking", ranking["versions"]["verifier_config_sha256"]),
                            ("ranker output", ro["versions"]["config_sha256"])):
                if h != self.sha:
                    raise PilotError(f"BARO {what} for {cid} carries config {str(h)[:12]}, not the {self.what} "
                                     f"config {self.sha[:12]}; refusing")
            self.rankings[cid] = ranking
            self.ranker_files += [(ranking, self._ranking_path(cid)), (ro, self._ranker_output_path(cid))]
        return self.rankings[cid]

    def _ranking_path(self, cid: str) -> Path:
        return self.rankers_dir / f"{cid}.ranking.json"

    def _ranker_output_path(self, cid: str) -> Path:
        return self.rankers_dir / f"{cid}.ranker_output.json"

    def judge(self, cid: str, run: dict):
        """(baro_filter record dict, check results, opspilot VerdictRecord) for one submitted run.
        Every record must carry the config hash and be final (max_retries = 0, R3)."""
        bf = self.judge_baro_filter(cid, run)
        results, ops = self.judge_opspilot(cid, run)
        return bf, results, ops

    def judge_baro_filter(self, cid: str, run: dict) -> dict:
        """The baro_filter record (always final; it has no router) for one submitted run."""
        from opspilot.verifier.baro_filter import record_from_agent_run
        self._check_store(run)
        bf = record_from_agent_run(run, self.rank(cid), cfg=self.bcfg, config_path=self.config_path)
        self._check_record("baro_filter", cid, bf)
        return bf

    def judge_opspilot(self, cid: str, run: dict, variant: str | None = None):
        """(check results, opspilot VerdictRecord) for one submitted run, stamped with `variant`. It must be
        final, so the config must have max_retries = 0 (R3)."""
        from opspilot.router.router import make_record
        self._check_store(run)
        results = [self.registry[c](cid, run, self.config_path, self.ctx) for c in self.check_ids]
        ops = make_record(run, results, previous_run_id=None, config_path=self.config_path, variant=variant)
        self._check_record("opspilot", cid, ops.model_dump())
        return results, ops

    @staticmethod
    def _check_store(run: dict) -> None:
        try:
            check_store_version(run)                   # rule 7.6; the audit log refuses it too
        except ValueError as e:
            raise PilotError(str(e)) from e

    def _check_record(self, arm: str, cid: str, d: dict) -> None:
        if d["versions"]["verifier_config_sha256"] != self.sha:
            raise PilotError(f"{arm} record for {cid} carries another config hash; refusing")
        if d["router"]["action"] != "final":
            raise PilotError(f"{arm} record for {cid} is {d['router']['action']!r}, not final; "
                             f"the {self.what} config must have max_retries = 0 (R3)")

    def write_rankers(self) -> list[Path]:
        """Write the ranker files; one that already exists must match (apart from produced_at)."""
        new = []
        for obj, path in self.ranker_files:
            if path.exists():
                if not _same_ranker_file(path, obj):
                    raise PilotError(f"{path} exists and differs from this run's BARO output; refusing")
            else:
                new.append((obj, path))
        return [_write_once(obj, path) for obj, path in new]


def check_store_version(run: dict):
    from opspilot.audit.log import check_store_version as _csv
    return _csv(run)


def write_audit(run: dict, run_path: Path, results, rec, *, audit_root: Path, records_dir: Path, config_path: Path,
                router_cfg, sha: str, log_path: Path | None = None, variant: str | None = None) -> list[Path]:
    """One attempt-1 audit log (loop_start, attempt, checks, verdict, loop_end 'final') and the
    original opspilot record, so scripts/replay.py can replay it (rule 7.6). No retry is logged:
    the record is final. `log_path` moves the log file (the sweep runner groups logs by model). `variant` is
    logged at loop_start, so replay rebuilds the record with it; it must be the record's own."""
    from opspilot.audit.log import AuditLog
    from opspilot.audit.records import record_filename, record_key
    log = AuditLog(run["case_id"], root=audit_root, config_path=config_path, variant=variant)
    log.records_dir = Path(records_dir)          # originals go next to the other verdicts, never records/
    if log_path is not None:
        log.path = Path(log_path) / run["case_id"] / f"{log.loop_id}.jsonl"
    log.loop_start(router_cfg)
    if log.config_sha256 != sha:
        raise PilotError(f"the audit log archived config {log.config_sha256[:12]}, not {sha[:12]}")
    log.attempt(run, None, None, saved_by="sweep", run_record_path=to_portable(run_path))
    log.checks(1, results)
    path = log.write_record(rec)
    log.loop_end("final", 1)
    if Path(records_dir) / run["case_id"] / record_filename(rec) != path or record_key(rec)[4] != 1:
        raise PilotError(f"unexpected record path {path}")
    return [path, log.path]


def run_pilot(*, model_keys: list[str], sweep_dir: Path | str,
              pilot_cases_path: Path | str = PILOT_CASES, config_path: Path | str = PILOT_CONFIG,
              eval_config_path=None, reserved_path=None,
              root: Path | str | None = None, checks: dict[str, CheckFn] | None = None,
              baro: Callable | None = None, store: StoreContext | None = None,
              baro_config=None) -> PilotResult:
    """The whole pilot. `checks`, `baro`, `store` and `baro_config` are injectable for tests only."""
    from opspilot.audit.records import write_records
    from opspilot.router.router import load_router_config
    from opspilot.verifier.baro import load_baro_config

    # 1. Reserved groups first (rule V4). Fails closed.
    reserved = load_reserved(eval_config_path, reserved_path)

    # 2. The pilot case list, pinned by [pilot] sha256; none of its cases may be reserved.
    cases, pilot_sha = load_pilot_cases(pilot_cases_path, load_eval_config(eval_config_path))
    assert_not_reserved(cases, reserved)

    if not model_keys or not all(isinstance(k, str) and k for k in model_keys) or len(set(model_keys)) != len(model_keys):
        raise PilotError(f"model_keys must be a non-empty list of distinct model keys, got {model_keys!r}")
    sweep_dir = Path(sweep_dir)
    if not sweep_dir.is_dir():
        raise PilotError(f"sweep directory {sweep_dir} does not exist")

    # 3. The sweep's provenance.
    manifest = load_sweep_manifest(sweep_dir, model_keys)

    # 4. The pilot config: checked, archived once, one hash for both arms.
    config_path = Path(config_path)
    check_pilot_config(config_path)
    sha = archive_config(config_path, root)
    check_ids = configured_checks(config_path)["opspilot"]
    registry = CHECKS if checks is None else checks
    if missing := [c for c in check_ids if c not in registry]:
        raise PilotError(f"[checks].opspilot lists {missing}, which the runner has no code for; refusing.")
    bcfg = baro_config or load_baro_config(config_path)
    if bcfg.config_sha256 != sha:
        raise PilotError(f"the BARO config hash {bcfg.config_sha256[:12]} differs from the archived pilot config "
                         f"{sha[:12]}; refusing")
    router_cfg = load_router_config(config_path)

    out = verifier_dir(root) / "pilot" / f"{pilot_sha[:12]}-{sha[:12]}"
    rankers_dir = out / "rankers"
    if taken := [mk for mk in model_keys if (out / mk).exists()]:
        raise PilotError(f"{out / taken[0]} already exists; each model's pilot folder is written once.")
    judge = Judge(sha=sha, bcfg=bcfg, config_path=config_path, registry=registry, check_ids=check_ids,
                  ctx=store or StoreContext(), baro_fn=baro or _real_baro, rankers_dir=rankers_dir)

    def same_config(what: str) -> None:
        if (now := config_hash(config_path)) != sha:
            raise PilotError(f"{config_path} changed during the run ({sha[:12]} -> {now[:12]}) before {what}; "
                             "refusing to write anything")

    per_model: dict[str, dict] = {mk: {"rows": [], "not_submitted": [], "no_stored_run": [], "bf": [], "ops": []}
                                  for mk in model_keys}

    # 5. Per model key, per case (single-case functions in a loop). Nothing is written until all
    # cases are done and every output's config hash is checked.
    for mk in model_keys:
        acc = per_model[mk]
        for cid in cases:
            assert_not_reserved([cid], load_reserved(eval_config_path, reserved_path))
            p = run_path(sweep_dir, mk, cid)
            if not p.is_file():
                acc["no_stored_run"].append({"case_id": cid, "path": to_portable(p)})
                continue
            with open(p, encoding="utf-8") as fh:
                run = _check_run(json.load(fh), p, cid, mk, manifest["agent_version"])
            if run.get("status") != "submitted" or not run.get("diagnosis"):
                acc["not_submitted"].append({"case_id": cid, "run_id": run.get("run_id"), "status": run.get("status")})
                continue
            bf, results, ops = judge.judge(cid, run)
            acc["bf"].append(bf)
            acc["ops"].append((run, p, results, ops))
            b_acc, o_acc = bf["verdict"] == "accept", ops.verdict == "accept"
            acc["rows"].append({"case_id": cid, "run_id": run["run_id"], "model_id": run["model_id"],
                                "baro_filter_verdict": bf["verdict"], "opspilot_verdict": ops.verdict,
                                "baro_filter_accept": b_acc, "opspilot_accept": o_acc,
                                "same_accept_decision": b_acc == o_acc})

    summaries = {}
    for mk in model_keys:
        acc = per_model[mk]
        n, agree = len(acc["rows"]), sum(r["same_accept_decision"] for r in acc["rows"])
        summaries[mk] = {
            "format_version": SUMMARY_FORMAT_VERSION, "task": "1.7", "marker": MARKER, "model_key": mk,
            "note": "Agreement as found. No Gate 1 threshold is computed or applied here (G1a is applied by the "
                    "Gate 1 decision record).",
            "denominator": DENOMINATOR,
            "n_pilot_cases": len(cases), "n_judged": n, "n_same_accept_decision": agree,
            "agreement_rate": (agree / n) if n else None,
            "n_not_submitted": len(acc["not_submitted"]), "n_no_stored_run": len(acc["no_stored_run"]),
            "pilot_cases_sha256": pilot_sha, "reserved_checked": True,
            "config": {"path": to_portable(config_path), "sha256": sha},
            "checks": {"opspilot": check_ids, "baro_filter": configured_checks(config_path)["baro_filter"]},
            "sweep": {"dir": to_portable(sweep_dir), "manifest": manifest},
            "verdicts_dir": to_portable(out / mk / "verdicts"), "rankers_dir": to_portable(rankers_dir),
            "rows": acc["rows"], "not_submitted": acc["not_submitted"], "no_stored_run": acc["no_stored_run"],
        }

    # 6. Write: the config must not have changed, and no target may exist (ranker files may, if equal).
    same_config("writing the outputs")
    if taken := [mk for mk in model_keys if (out / mk).exists()]:
        raise PilotError(f"{out / taken[0]} already exists; each model's pilot folder is written once.")
    written = judge.write_rankers()
    for mk in model_keys:
        acc, mdir = per_model[mk], out / mk
        vdir = mdir / "verdicts"
        written += write_records(acc["bf"], vdir)
        for run, p, results, rec in acc["ops"]:
            written += write_audit(run, p, results, rec, audit_root=mdir, records_dir=vdir, config_path=config_path,
                                   router_cfg=router_cfg, sha=sha)
        written.append(_write_once(summaries[mk], mdir / "summary.json"))
    return PilotResult(out_dir=out, summaries=summaries, written=written)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier.pilot", description=__doc__.split("\n\n")[0])
    ap.add_argument("--model-key", action="append", required=True, dest="model_keys",
                    help="a sweep model key (required; repeat for an explicit list, one output folder each)")
    ap.add_argument("--sweep-dir", required=True, help="the frontier sweep's output folder (task 1.4)")
    ap.add_argument("--pilot-cases", default=str(PILOT_CASES))
    ap.add_argument("--config", default=str(PILOT_CONFIG))
    a = ap.parse_args(argv)
    from opspilot.eval.errors import HarnessError
    try:
        res = run_pilot(model_keys=a.model_keys, sweep_dir=a.sweep_dir,
                        pilot_cases_path=a.pilot_cases, config_path=a.config)
    except (PilotError, HarnessError, OSError, ValueError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    keys = ("n_pilot_cases", "n_judged", "n_same_accept_decision", "agreement_rate", "n_not_submitted",
            "n_no_stored_run", "verdicts_dir")
    print(json.dumps({"out_dir": to_portable(res.out_dir),
                      "by_model": {mk: {k: s[k] for k in keys} for mk, s in res.summaries.items()}}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
