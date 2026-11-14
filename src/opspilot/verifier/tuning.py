"""Tuning harness, prototype (plan task 2.9; owner Rohit). Doc: docs/verifier/TUNING.md.

Sweeps chosen provisional values from decision D5 over stored dev runs and reports, per setting,
accepted precision, coverage, false-rejection rate and not-sure rate, with Sonika's definitions
(docs/eval/metrics.md §4; correctness from opspilot.eval.correctness.agent_credit, AC@1).

v1 sweeps [router] keys only. It re-decides each stored attempt-1 verdict from the check results
already in its verdict record, so it makes no model calls and doesn't re-run checks:
  - max_retries and send_back are refused: their effect needs new agent attempts (paid runs);
  - check-level keys ([onset], [check1], ...) are refused until that check is on dev and has a
    re-run hook here.

Guards, before any work (CLAUDE.md §7.1; V4):
  - every case passes Sonika's assert_dev_cases (splits/dev.csv), so no test case is ever read;
  - then Sonika's load_reserved_case_ids(EvalConfig); any reserved case is refused, and so is any
    error from the helper (it fails closed while the D4 draw doesn't exist);
  - the real configs/verifier.toml is only read; each setting goes to a temporary copy, parsed by
    the real fail-closed loader, and the real file's SHA-256 is checked before and after.

Inputs (Adhi's PR #26 review):
  - agent runs are read from the real layouts, chosen by path before any file is opened, and only
    for the guarded cases: a sweep folder (`<sweep>/<model_key>/<case_id>.json`, `.rN.json` for
    repeat N; `manifest.json`, `summary.json` and `judge/` are not runs), one sweep model folder, or
    a verifier `runs/` folder (`<case_id>/<run_id>.json`). With first-pass sharing, attempt 1 lives
    only in the sweep (router.run_retry_loop(sweep_run=...)), so `--runs` takes several paths;
  - verdict records are schema-checked (verdict_record.v1.json) before anything is read from them;
  - results are per model_key, on repeat 1 only unless all repeats are asked for (then per
    model_key and repeat); attempt 1 only;
  - the distinct versions.verifier_config_sha256 values seen are reported.

It decides nothing: freezing values at M2 stays a manual, reviewed step.
"""
from __future__ import annotations

import hashlib
import importlib.util
import itertools
import json
import re
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .record import CONFIG_PATH, PROJECT_ROOT

SWEEPABLE = {("router", k) for k in ("on_fail", "on_abstain_missing", "on_abstain_not_applicable",
                                       "on_all_pass", "accept_requires_pass")}
NEEDS_NEW_RUNS = {("router", "max_retries"), ("router", "send_back")}
ARM = "opspilot"


class TuningError(ValueError):
    """Bad sweep, refused case, or a guard failed."""


def _d5_parser():
    """scripts/check_provisional_values.py's D5 parser (one parser for the table, not two)."""
    name = "check_provisional_values"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "scripts" / "check_provisional_values.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@dataclass(frozen=True)
class Sweep:
    section: str
    key: str
    values: tuple  # parsed TOML values

    @property
    def name(self) -> str:
        return f"{self.section}.{self.key}"


def parse_sweep(spec: str, literals: Iterable[str], d5_text: str, tree: dict) -> Sweep:
    """`router.on_abstain_missing` with TOML literals such as '"not_sure"' '"reject"'. The key must be a
    D5 row that exists on this checkout, and sweepable in v1."""
    section, _, key = spec.rpartition(".")
    if not section or not key:
        raise TuningError(f"--sweep needs section.key, got {spec!r}")
    rows = {(r.section, r.key): r for r in _d5_parser().parse_values(d5_text) if r.file == "verifier.toml"}
    if (section, key) not in rows:
        raise TuningError(f"{spec} is not a provisional value in D5 (docs/DECISIONS.md)")
    if (section, key) in NEEDS_NEW_RUNS:
        raise TuningError(f"{spec} can't be swept over stored runs: its effect needs new agent attempts")
    if (section, key) not in SWEEPABLE:
        raise TuningError(f"{spec}: only [router] verdict rules are sweepable in v1 (no re-run hook for [{section}])")
    if key not in tree.get(section, {}):
        raise TuningError(f"{spec} is in D5 but not in this checkout's verifier.toml (its PR isn't merged)")
    vals = []
    for lit in literals:
        try:
            vals.append(tomllib.loads("v = " + lit)["v"])
        except tomllib.TOMLDecodeError as e:
            raise TuningError(f"{spec}: {lit!r} is not a TOML literal ({e})") from e
    if not vals or len(vals) != len({repr(v) for v in vals}):
        raise TuningError(f"{spec}: give one or more distinct values")
    return Sweep(section, key, tuple(vals))


def _toml_literal(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, int | float):
        return repr(v)
    raise TuningError(f"value {v!r}: only strings, booleans and numbers can be swept in v1")


def config_with(text: str, overrides: Mapping[tuple[str, str], object]) -> str:
    """verifier.toml text with `key = value` replaced inside its [section]. Checked by parsing: only
    the overridden keys differ from the original."""
    out, section = [], None
    done = set()
    for line in text.splitlines(keepends=True):
        m = re.match(r"^\s*\[([^\[\]]+)\]\s*$", line)
        if m:
            section = m.group(1).strip()
        else:
            k = re.match(r"^(\s*)([A-Za-z0-9_-]+)(\s*=\s*)", line)
            if k and (section, k.group(2)) in overrides:
                line = f"{k.group(1)}{k.group(2)}{k.group(3)}{_toml_literal(overrides[(section, k.group(2))])}\n"
                done.add((section, k.group(2)))
        out.append(line)
    if missing := set(overrides) - done:
        raise TuningError(f"could not find {sorted(missing)} in verifier.toml")
    new = "".join(out)
    a, b = tomllib.loads(text), tomllib.loads(new)
    for (sec, key), v in overrides.items():
        if b[sec][key] != v:
            raise TuningError(f"override {sec}.{key} didn't apply")
        a[sec][key] = v
    if a != b:
        raise TuningError("overriding changed other values (refusing)")
    return new


@dataclass
class SettingResult:
    group: dict        # {"model_key": ...} or, with all repeats, {"model_key": ..., "repeat": ...}
    setting: dict
    n: int
    accepted: int
    rejected: int
    not_sure: int
    correct: int
    accepted_correct: int
    rejected_correct: int
    verdict_changes: int  # records whose verdict differs from the one stored

    @property
    def coverage(self) -> float | None:
        return self.accepted / self.n if self.n else None

    @property
    def accepted_precision(self) -> float | None:   # undefined (None, "n/a") when nothing is accepted
        return self.accepted_correct / self.accepted if self.accepted else None

    @property
    def false_rejection_rate(self) -> float | None:
        return self.rejected_correct / self.correct if self.correct else None

    @property
    def not_sure_rate(self) -> float | None:
        return self.not_sure / self.n if self.n else None

    def to_dict(self) -> dict:
        return {"group": self.group, "setting": self.setting, "n": self.n, "accepted": self.accepted, "rejected": self.rejected,
                "not_sure": self.not_sure, "correct": self.correct, "coverage": self.coverage,
                "accepted_precision": self.accepted_precision, "false_rejection_rate": self.false_rejection_rate,
                "not_sure_rate": self.not_sure_rate, "verdict_changes_vs_stored": self.verdict_changes}


@dataclass
class TuningReport:
    sweeps: list[str]
    cases: int
    records: int
    repeats: list[int] | None = None        # repeats included; None = all
    config_hashes: dict[str, int] = field(default_factory=dict)   # versions.verifier_config_sha256 -> records
    results: list[SettingResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"sweeps": self.sweeps, "cases": self.cases, "records": self.records, "repeats": self.repeats,
                "config_hashes": self.config_hashes,
                "results": [r.to_dict() for r in self.results], "notes": self.notes}


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def guard_cases(case_ids: Iterable[str], reserved_loader) -> None:
    """Dev cases only, then the reserved list (fail closed). reserved_loader() returns the reserved
    case IDs; any error it raises stops the run."""
    from opspilot.eval.io import assert_dev_cases

    ids = sorted(set(case_ids))
    if not ids:
        raise TuningError("no cases to tune on")
    assert_dev_cases(ids)
    try:
        reserved = reserved_loader()
    except Exception as e:  # any failure of the helper stops the run (fail closed)
        raise TuningError(f"load_reserved_case_ids() failed, refusing to run: {e}") from e
    if hit := sorted(set(ids) & set(reserved)):
        raise TuningError(f"{len(hit)} case(s) are in the reserved re-measurement groups (e.g. {hit[:3]}); refusing")


def default_reserved_loader():
    from opspilot.eval.config import EvalConfig
    from opspilot.eval.reserved import load_reserved_case_ids
    return load_reserved_case_ids(EvalConfig.load())


# ---------------------------------------------------------------- inputs


_SWEEP_FILE = re.compile(r"^(?P<case>[^/]+?)(?:\.r(?P<rep>[0-9]+))?\.json$")
_SWEEP_SIDE_FILES = {"manifest.json", "summary.json", "cost_log.jsonl"}


def _is_sweep_root(p: Path) -> bool:
    """A folder written by opspilot.agent.sweep.run_sweep: it has manifest.json with kind agent_sweep."""
    from opspilot.eval.guards import assert_not_sealed

    m = p / "manifest.json"
    if not m.is_file():
        return False
    assert_not_sealed(m)
    try:
        kind = json.loads(m.read_text(encoding="utf-8")).get("kind")
    except (OSError, ValueError, AttributeError) as e:
        raise TuningError(f"{m}: unreadable sweep manifest ({e})") from e
    if kind != "agent_sweep":
        raise TuningError(f"{m}: kind {kind!r}, expected 'agent_sweep'")
    return True


def _sweep_model_files(model_dir: Path, cases: frozenset[str], skipped: set[Path]):
    """(path, case_id, model_key, repeat) for one sweep model folder; other cases are not opened."""
    out = []
    for f in sorted(model_dir.iterdir()):
        m = _SWEEP_FILE.match(f.name) if f.is_file() else None
        if not m:
            raise TuningError(f"{f}: not a sweep run file (<case_id>.json or <case_id>.rN.json)")
        if m["case"] not in cases:
            skipped.add(f.resolve())
            continue
        out.append((f, m["case"], model_dir.name, int(m["rep"]) if m["rep"] else 1))
    return out


def collect_run_files(paths: Iterable[Path | str], case_ids: Iterable[str]):
    """Agent-run files for `case_ids` only, picked by path so no other case's run is opened (V4).

    Each path is one of: a sweep folder (manifest.json kind agent_sweep; `judge/` and the side files
    are skipped), one model folder of a sweep, a verifier runs/ folder (`<case_id>/<run_id>.json`), or
    a run file (read as given). Returns ([(path, case_id|None, model_key|None, repeat|None)], skipped)."""
    cases = frozenset(case_ids)
    found, skipped = [], set()
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            found.append((p, None, None, None))
        elif not p.is_dir():
            raise TuningError(f"--runs {p}: does not exist")
        elif _is_sweep_root(p):
            for child in sorted(p.iterdir()):
                if child.is_dir() and child.name != "judge":
                    found += _sweep_model_files(child, cases, skipped)
                elif child.is_file() and child.name not in _SWEEP_SIDE_FILES:
                    raise TuningError(f"{child}: unexpected file in a sweep folder")
        elif _is_sweep_root(p.parent):
            if p.name == "judge":
                raise TuningError(f"--runs {p}: judge runs are not agent runs")
            found += _sweep_model_files(p, cases, skipped)
        else:   # a verifier runs/ folder (opspilot.audit.paths.runs_dir): <case_id>/<run_id>.json
            for child in sorted(p.iterdir()):
                if not child.is_dir():
                    raise TuningError(f"--runs {p}: {child.name} is neither a case folder nor in a sweep folder "
                                      "(expected <sweep>/ with manifest.json, <sweep>/<model_key>/, or runs/<case_id>/)")
                if child.name not in cases:
                    skipped.update(f.resolve() for f in child.glob("*.json"))
                    continue
                found += [(f, child.name, None, None) for f in sorted(child.glob("*.json"))]
    seen, unique = set(), []
    for item in found:          # the same file named twice (e.g. a sweep and its model folder)
        if (key := item[0].resolve()) not in seen:
            seen.add(key)
            unique.append(item)
    return unique, len(skipped)


def load_agent_runs(paths: Iterable[Path | str], case_ids: Iterable[str]) -> tuple[list, list[str]]:
    """Read the agent runs for `case_ids` from `paths` (see collect_run_files) with Sonika's loader, and
    check each record against where it was found. Returns (records, notes)."""
    from opspilot.eval.io import load_records

    cases = frozenset(case_ids)
    files, skipped = collect_run_files(paths, cases)
    if not files:
        raise TuningError("--runs: no agent run files for the tuned cases")
    records = load_records([f for f, *_ in files])
    for rec, (f, case, model_key, repeat) in zip(records, files, strict=True):
        d = rec.data
        if d.get("record_type") != "agent_run":
            raise TuningError(f"{f}: record_type {d.get('record_type')!r}, expected 'agent_run'")
        if case is None and d.get("case_id") not in cases:
            raise TuningError(f"{f}: case {d.get('case_id')!r} has no verdict record being tuned")
        if case is not None and d.get("case_id") != case:
            raise TuningError(f"{f}: case_id {d.get('case_id')!r} differs from its file name or folder ({case!r})")
        if model_key is not None and d.get("model_key") != model_key:
            raise TuningError(f"{f}: model_key {d.get('model_key')!r} differs from its sweep folder ({model_key!r})")
        if repeat is not None and d.get("repeat") != repeat:
            raise TuningError(f"{f}: repeat {d.get('repeat')!r} differs from its file name ({repeat})")
    notes = [f"{skipped} run file(s) for cases not being tuned were not opened"] if skipped else []
    return records, notes


def validate_verdict_records(records) -> list:
    """The opspilot attempt-1 verdict records, after checking every verdict record in the input
    against verdict_record.v1.json. Agent/judge runs and ranker outputs in the input are left out."""
    from opspilot.eval.io import schema_problems

    out = []
    for r in records:
        d = r.data
        if "record_type" in d or "ranker" in d:
            continue
        if problems := schema_problems("verdict_record.v1.json", d):
            raise TuningError(f"{r.source}: not a valid verdict record (verdict_record.v1.json): "
                              f"{'; '.join(problems[:3])}{' ...' if len(problems) > 3 else ''}")
        if d["arm"] == ARM and d["diagnosis"]["attempt"] == 1:
            out.append(r)
    return out


def tuned_case_ids(verdict_records) -> list[str]:
    """Cases of the opspilot attempt-1 verdict records (schema-checked first)."""
    return sorted({r.data["case_id"] for r in validate_verdict_records(verdict_records)})


def tune(verdict_records, agent_records, labels, valid: Mapping[str, frozenset[str]], sweeps: list[Sweep], *,
         repeats: Iterable[int] | None = (1,), reserved_loader=default_reserved_loader,
         config_path: Path = CONFIG_PATH) -> TuningReport:
    """Sweep `sweeps` (every combination) over the stored attempt-1 opspilot verdict records, per
    model_key (and per repeat when `repeats` is None = all repeats; default repeat 1 only).
    verdict_records / agent_records: Sonika's io.Record lists. labels: io.load_dev_labels(). valid:
    valid services per case (eval.services.valid_services_by_case)."""
    from opspilot.eval.adapters import parse_agent_answers, parse_agent_runs
    from opspilot.eval.correctness import agent_credit
    from opspilot.router import decide_verdict, load_router_config

    recs = validate_verdict_records(verdict_records)
    if not recs:
        raise TuningError(f"no attempt-1 {ARM} verdict records to tune on")
    guard_cases([r.data["case_id"] for r in recs], reserved_loader)   # before reading anything else about them
    keys = [(r.data["case_id"], r.data["diagnosis"]["run_id"]) for r in recs]
    if len(set(keys)) != len(keys):
        raise TuningError("duplicate (case_id, run_id) among the verdict records")
    runs = {r.run_id: r for r in parse_agent_runs(agent_records)}
    answers = parse_agent_answers(agent_records)
    if missing := sorted(run for _, run in keys if run not in runs):
        raise TuningError(f"{len(missing)} verdict record(s) have no agent run (e.g. {missing[:3]}); with "
                          "first-pass sharing, attempt 1 is in the sweep folder: pass it to --runs")
    for r, (case, run_id) in zip(recs, keys, strict=True):
        run = runs[run_id]
        if (run.case_id, run.attempt, run.model_id) != (case, 1, r.data["diagnosis"]["model_id"]):
            raise TuningError(f"{r.source}: its agent run {run.source} differs in case_id, attempt or model_id")
        if run.status != "submitted" or run_id not in answers:
            raise TuningError(f"{r.source}: its agent run {run.source} is not a submitted run")

    wanted = None if repeats is None else frozenset(repeats)
    used = [(r, k) for r, k in zip(recs, keys, strict=True) if wanted is None or runs[k[1]].repeat in wanted]
    if not used:
        raise TuningError(f"no verdict records for repeat(s) {sorted(wanted)}")
    cases = sorted({k[0] for _, k in used})
    if missing := sorted({c for c in cases if c not in labels or c not in valid}):
        raise TuningError(f"{len(missing)} case(s) have no label or valid services (e.g. {missing[:3]})")
    correct = {(c, run): agent_credit(answers[run], labels[c], valid[c]).ac1 == 1.0 for _, (c, run) in used}

    def group_of(key) -> tuple:
        run = runs[key[1]]
        return (run.model_key,) if wanted is not None else (run.model_key, run.repeat)

    groups: dict[tuple, list] = {}
    for r, k in used:
        groups.setdefault(group_of(k), []).append((r, k))

    config_path = Path(config_path)
    before, text = _sha(config_path), config_path.read_text(encoding="utf-8")
    report = TuningReport([s.name for s in sweeps], len(cases), len(used),
                          None if wanted is None else sorted(wanted),
                          dict(sorted(Counter(r.data["versions"]["verifier_config_sha256"] for r, _ in used).items())))
    combos = list(itertools.product(*[s.values for s in sweeps])) if sweeps else [()]
    with tempfile.TemporaryDirectory(prefix="opspilot-tuning-") as d:
        cfgs = []
        for i, combo in enumerate([None, *combos]):     # None = the current config, as a reference
            overrides = {} if combo is None else {(s.section, s.key): v for s, v in zip(sweeps, combo, strict=True)}
            tmp = Path(d) / f"verifier.{i}.toml"
            tmp.write_text(config_with(text, overrides) if overrides else text, encoding="utf-8")
            cfgs.append(({"current config": True} if combo is None else
                         {f"{s}.{k}": v for (s, k), v in overrides.items()}, load_router_config(tmp)))  # fail-closed parser
        for g in sorted(groups):
            gname = {"model_key": g[0]} if len(g) == 1 else {"model_key": g[0], "repeat": g[1]}
            for setting, cfg in cfgs:
                res = SettingResult(gname, setting, 0, 0, 0, 0, 0, 0, 0, 0)
                for r, key in groups[g]:
                    v = decide_verdict(r.data["checks"], cfg)
                    ok = correct[key]
                    res.n += 1
                    res.correct += ok
                    res.accepted += v == "accept"
                    res.rejected += v == "reject"
                    res.not_sure += v == "not_sure"
                    res.accepted_correct += ok and v == "accept"
                    res.rejected_correct += ok and v == "reject"
                    res.verdict_changes += v != r.data["verdict"]
                report.results.append(res)
    if _sha(config_path) != before:
        raise TuningError(f"{config_path} changed during the run")
    for res in report.results:
        if res.setting == {"current config": True} and res.verdict_changes:
            report.notes.append(f"{res.group}: {res.verdict_changes} stored verdict(s) differ from the current "
                                "config's verdict: those records were made with another router config")
    if len(report.config_hashes) > 1:
        report.notes.append(f"{len(report.config_hashes)} distinct verifier_config_sha256 values in the input")
    if wanted is not None and (left := len(recs) - len(used)):
        report.notes.append(f"{left} verdict record(s) for other repeats left out (repeat {sorted(wanted)} only)")
    report.notes.append("attempt-1 verdicts only; retries are not simulated (they need new agent runs)")
    return report
