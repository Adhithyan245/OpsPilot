"""Tuning harness, prototype (plan task 2.9; owner Rohit). Doc: docs/verifier/TUNING.md.

Sweeps chosen provisional values from decision D5 over stored dev runs and reports, per setting,
accepted precision, coverage, false-rejection rate and not-sure rate, with Sonika's definitions
(docs/eval/metrics.md §4; correctness from opspilot.eval.correctness.agent_credit, AC@1).

Two modes, neither makes a model call:
  - router mode (v1, `tune`): re-decides each stored attempt-1 verdict from the check results already
    in its verdict record. Only [router] verdict rules can be swept.
  - re-check mode (v2, `recheck`; docs/verifier/TUNING_2_9_PLAN.md): re-runs the configured
    [checks].opspilot checks on each stored attempt-1 agent run, per setting, against the read-only
    store, then routes. It can also sweep the allow-listed check keys in RECHECK_SWEEPABLE
    (persistence_unit and persistence_duration_s of checks 2, 3 and 5; [check5] verify_claims). "unset"
    (key absent) is a value of its own. A combination that mixes a unit and T the detector would refuse
    (T without "samples_or_duration", or that unit without T) is skipped and counted, not run. Checks 4 and 7, [onset], [baro] and every other check key stay refused (D15 (5)).
  - in both, max_retries and send_back are refused: their effect needs new agent attempts.

Guards, before any file about a case is opened (CLAUDE.md §7.1; V4; D6, Sonika's PR #26 review):
  - case IDs come from paths only: verdict records from `records/<case_id>/` folder names
    (collect_record_files), agent runs from their file or folder names (collect_run_files);
  - every case passes Sonika's assert_dev_cases (splits/dev.csv), so no test case is ever read;
  - then Sonika's load_reserved_case_ids(EvalConfig); any reserved case is refused, and so is any
    error from the helper (it fails closed while the D6 reserved draw isn't recorded);
  - then load_pilot_case_ids(EvalConfig) (D6; Sonika's PR #33, matched by name and signature, not
    required to be on this checkout): it fails closed, and pilot cases are refused until the G1a
    result is recorded: configs/eval.toml [pilot] g1a_result (its path) and g1a_result_sha256, both
    set at Gate 1 (g1a_result_unlock; fails closed if either is unset, the file is missing or its hash
    differs); once allowed, the pilot cases and groups being tuned are counted in the report;
  - the real configs/verifier.toml is only read; each setting goes to a temporary copy, parsed by
    the real fail-closed loader, and the real file's SHA-256 is checked before and after.

Inputs (Adhi's PR #26 review):
  - agent runs are read from the real layouts, chosen by path before any file is opened, and only
    for the guarded cases: a sweep folder (`<sweep>/<model_key>/<case_id>.json`, `.rN.json` for
    repeat N; `manifest.json`, `summary.json` and `judge/` are not runs), one sweep model folder, or
    a verifier `runs/` folder (`<case_id>/<run_id>.json`). With first-pass sharing, attempt 1 lives
    only in the sweep (router.run_retry_loop(sweep_run=...)), so `--runs` takes several paths;
  - verdict records are schema-checked (verdict_record.v1.json) before anything is read from them;
  - results are per verifier_config_sha256 and model_key, on repeat 1 only unless all repeats are
    asked for (then also per repeat); attempt 1 only;
  - the current config's hash, and the hash each swept setting would give, are reported.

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

from .record import CONFIG_PATH, PROJECT_ROOT, config_hash

SWEEPABLE = {("router", k) for k in ("on_fail", "on_abstain_missing", "on_abstain_not_applicable",
                                       "on_all_pass", "accept_requires_pass")}
NEEDS_NEW_RUNS = {("router", "max_retries"), ("router", "send_back")}
# Re-check mode only (task 2.9 design, approved 2026-11-25): the main arm's check keys that are tuned.
RECHECK_SWEEPABLE = {("check2", "persistence_unit"), ("check3", "persistence_unit"),
                     ("check5", "persistence_unit"), ("check5", "verify_claims"),
                     # T of "samples_or_duration" (added 2026-11-26); its candidate values are [NEEDS]
                     ("check2", "persistence_duration_s"), ("check3", "persistence_duration_s"),
                     ("check5", "persistence_duration_s")}
# persistence_duration_s applies only with this persistence_unit (onset.parse_persistence refuses other mixes).
DURATION_UNIT, DURATION_KEY, UNIT_KEY = "samples_or_duration", "persistence_duration_s", "persistence_unit"
# One T shared by checks 2, 3 and 5 in the task 2.9 grid (Rohit, 2026-11-26: keeps the grid small with this little
# data). Swept as `shared.persistence_duration_s`: in each setting T is written to every one of these checks whose
# persistence_unit is "samples_or_duration", and left absent in the others.
SHARED_T_SPEC = f"shared.{DURATION_KEY}"
SHARED_T_TARGETS = ("check2", "check3", "check5")
ARM = "opspilot"
UNSET_LITERAL = "unset"     # --sweep value meaning "key absent" (re-check keys only)
UNSET_LABEL = "(unset)"     # how reports show it


class _Unset:
    """A swept value meaning "the key is absent from the config" (D5 rows recorded as unset)."""

    def __repr__(self) -> str:
        return UNSET_LABEL


UNSET = _Unset()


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
    targets: tuple = ()   # SHARED_T_SPEC only: the check sections the one T is written to

    @property
    def name(self) -> str:
        return f"{self.section}.{self.key}"


def parse_sweep(spec: str, literals: Iterable[str], d5_text: str, tree: dict, *, recheck: bool = False) -> Sweep:
    """`router.on_abstain_missing` with TOML literals such as '"not_sure"' '"reject"'. The key must be a
    D5 row that exists on this checkout and is sweepable in the chosen mode. With `recheck`, the keys in
    RECHECK_SWEEPABLE are also allowed, and for them the literal `unset` means "key absent"; such a key
    may be absent from this checkout only if its D5 row records it as unset."""
    section, _, key = spec.rpartition(".")
    if not section or not key:
        raise TuningError(f"--sweep needs section.key, got {spec!r}")
    parser = _d5_parser()
    rows = {(r.section, r.key): r for r in parser.parse_values(d5_text) if r.file == "verifier.toml"}
    if spec == SHARED_T_SPEC:
        if not recheck:
            raise TuningError(f"{spec} needs the re-check mode (--recheck)")
        for sec in SHARED_T_TARGETS:     # each target must be a sweepable D5 row on this checkout
            parse_sweep(f"{sec}.{DURATION_KEY}", ["unset"], d5_text, tree, recheck=True)
        one = parse_sweep(f"{SHARED_T_TARGETS[0]}.{DURATION_KEY}", literals, d5_text, tree, recheck=True)
        return Sweep("shared", DURATION_KEY, one.values, SHARED_T_TARGETS)
    if (section, key) not in rows:
        raise TuningError(f"{spec} is not a provisional value in D5 (docs/DECISIONS.md)")
    if (section, key) in NEEDS_NEW_RUNS:
        raise TuningError(f"{spec} can't be swept over stored runs: its effect needs new agent attempts")
    is_check_key = (section, key) in RECHECK_SWEEPABLE
    if is_check_key and not recheck:
        raise TuningError(f"{spec}: only [router] verdict rules are sweepable in router mode; this check key "
                          "needs the re-check mode (--recheck)")
    if not is_check_key and (section, key) not in SWEEPABLE:
        if recheck:
            raise TuningError(f"{spec}: not sweepable in the re-check mode (allowed: [router] verdict rules and "
                              f"{sorted(f'{a}.{b}' for a, b in RECHECK_SWEEPABLE)})")
        raise TuningError(f"{spec}: only [router] verdict rules are sweepable in router mode "
                          f"(no re-run hook for [{section}])")
    if key not in tree.get(section, {}) and not (is_check_key and rows[(section, key)].value is parser.UNSET):
        raise TuningError(f"{spec} is in D5 but not in this checkout's verifier.toml (its PR isn't merged)")
    vals = []
    for lit in literals:
        if lit == UNSET_LITERAL:
            if not is_check_key:
                raise TuningError(f"{spec}: 'unset' (key absent) is only a value for {sorted(RECHECK_SWEEPABLE)}")
            vals.append(UNSET)
            continue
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
    """verifier.toml text with `key = value` replaced inside its [section]. A key that is absent is
    inserted right after its section header; the value UNSET removes the key (a no-op when absent).
    Checked by parsing: only the overridden keys differ from the original."""
    out, section = [], None
    done = set()
    headers: dict[str, int] = {}
    for line in text.splitlines(keepends=True):
        m = re.match(r"^\s*\[([^\[\]]+)\]\s*$", line)
        if m:
            section = m.group(1).strip()
            headers.setdefault(section, len(out))
        else:
            k = re.match(r"^(\s*)([A-Za-z0-9_-]+)(\s*=\s*)", line)
            if k and (section, k.group(2)) in overrides:
                v = overrides[(section, k.group(2))]
                done.add((section, k.group(2)))
                if v is UNSET:
                    continue
                line = f"{k.group(1)}{k.group(2)}{k.group(3)}{_toml_literal(v)}\n"
        out.append(line)
    inserts = []
    for (sec, key), v in overrides.items():
        if (sec, key) in done or v is UNSET:
            continue
        if sec not in headers:
            raise TuningError(f"could not find [{sec}] in verifier.toml to add {key}")
        inserts.append((headers[sec], f"{key} = {_toml_literal(v)}\n"))
    for i, line in sorted(inserts, reverse=True):
        out.insert(i + 1, line)
    new = "".join(out)
    a, b = tomllib.loads(text), tomllib.loads(new)
    for (sec, key), v in overrides.items():
        if v is UNSET:
            if key in b.get(sec, {}):
                raise TuningError(f"override {sec}.{key} = unset didn't apply")
            a.get(sec, {}).pop(key, None)
            continue
        if b[sec][key] != v:
            raise TuningError(f"override {sec}.{key} didn't apply")
        a[sec][key] = v
    if a != b:
        raise TuningError("overriding changed other values (refusing)")
    return new


def persistence_mix_ok(overrides: Mapping[tuple[str, str], object], tree: dict) -> bool:
    """False if, for some check section, the setting's persistence_unit and persistence_duration_s don't
    fit together: T set without "samples_or_duration", or that unit without T. Values not overridden come
    from `tree` (the current config). Such a combination is skipped, not run (the loaders would refuse it)."""
    for sec in {sec for sec, _ in overrides}:
        cur = tree.get(sec, {})

        def eff(key, sec=sec, cur=cur):
            v = overrides.get((sec, key), cur.get(key, UNSET))
            return UNSET if v is UNSET else v

        unit, t = eff(UNIT_KEY), eff(DURATION_KEY)
        if (unit == DURATION_UNIT) != (t is not UNSET):
            return False
    return True


def expand_combo(sweeps: list[Sweep], combo: tuple, tree: dict) -> dict | None:
    """The config overrides of one combination, or None if it is skipped: a unit/T mix the detector would
    refuse (persistence_mix_ok), or a shared T set while none of its checks uses "samples_or_duration"
    (the same setting as T unset)."""
    overrides = {(s.section, s.key): v for s, v in zip(sweeps, combo, strict=True) if not s.targets}
    for s, v in zip(sweeps, combo, strict=True):
        if not s.targets:
            continue
        used = False
        for sec in s.targets:
            if (sec, DURATION_KEY) in overrides:
                raise TuningError(f"{SHARED_T_SPEC} and {sec}.{DURATION_KEY} can't be swept together")
            unit = overrides.get((sec, UNIT_KEY), tree.get(sec, {}).get(UNIT_KEY, UNSET))
            on = unit == DURATION_UNIT
            used |= on
            overrides[(sec, DURATION_KEY)] = v if (on and v is not UNSET) else UNSET
        if v is not UNSET and not used:
            return None
    return overrides if persistence_mix_ok(overrides, tree) else None


def _label(v):
    """A swept value as reports show it."""
    return UNSET_LABEL if v is UNSET else v


@dataclass
class SettingResult:
    group: dict        # {"verifier_config_sha256": ..., "model_key": ...} (+ "repeat" with all repeats)
    setting: dict
    config_sha256: str  # config_hash() of the setting's config (what freezing this setting would record)
    n: int
    accepted: int
    rejected: int
    not_sure: int
    correct: int
    accepted_correct: int
    rejected_correct: int
    verdict_changes: int  # records whose verdict differs from the one stored (re-check: from the reference setting's)
    not_sure_correct: int = 0       # re-check mode: correct diagnoses routed not_sure (lost, not rejected)
    check_statuses: dict = field(default_factory=dict)   # re-check mode: {check_id: {status: n}}
    changes_vs: str = "stored"      # what verdict_changes compares with: "stored" (router) or "reference"

    @property
    def wrong(self) -> int:
        return self.n - self.correct

    @property
    def accept_rate_correct(self) -> float | None:
        return self.accepted_correct / self.correct if self.correct else None

    @property
    def accept_rate_wrong(self) -> float | None:
        return (self.accepted - self.accepted_correct) / self.wrong if self.wrong else None

    @property
    def separation(self) -> float | None:
        """Accept rate on correct minus accept rate on wrong diagnoses (the 2.9 selection objective);
        undefined without both correct and wrong diagnoses."""
        a, b = self.accept_rate_correct, self.accept_rate_wrong
        return None if a is None or b is None else a - b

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
        return {"group": self.group, "setting": self.setting, "config_sha256": self.config_sha256,
                "n": self.n, "accepted": self.accepted, "rejected": self.rejected,
                "not_sure": self.not_sure, "correct": self.correct, "coverage": self.coverage,
                "accepted_precision": self.accepted_precision, "false_rejection_rate": self.false_rejection_rate,
                "not_sure_rate": self.not_sure_rate, f"verdict_changes_vs_{self.changes_vs}": self.verdict_changes,
                **({"wrong": self.wrong, "accepted_wrong": self.accepted - self.accepted_correct,
                    "rejected_correct": self.rejected_correct, "not_sure_correct": self.not_sure_correct,
                    "accept_rate_correct": self.accept_rate_correct, "accept_rate_wrong": self.accept_rate_wrong,
                    "separation": self.separation, "check_statuses": self.check_statuses}
                   if self.changes_vs == "reference" else {})}


@dataclass
class TuningReport:
    sweeps: list[str]
    cases: int
    records: int
    repeats: list[int] | None = None        # repeats included; None = all
    config_hashes: dict[str, int] = field(default_factory=dict)   # versions.verifier_config_sha256 -> records
    current_config_sha256: str | None = None   # config_hash() of the real configs/verifier.toml
    pilot: dict = field(default_factory=dict)  # G1a pilot cases among those tuned (D6)
    results: list[SettingResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    mode: str = "router"
    meta: dict = field(default_factory=dict)        # re-check mode: case list hash, checks, regression guard
    selection: dict = field(default_factory=dict)   # re-check mode: what the selection rule gives (decides nothing)

    def to_dict(self) -> dict:
        return {"mode": self.mode, "sweeps": self.sweeps, "cases": self.cases, "records": self.records,
                "repeats": self.repeats, "current_config_sha256": self.current_config_sha256,
                "config_hashes": self.config_hashes, "pilot": self.pilot, "meta": self.meta,
                "selection": self.selection, "results": [r.to_dict() for r in self.results], "notes": self.notes}


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


G1A_KEYS = ("pilot.g1a_result", "pilot.g1a_result_sha256")   # configs/eval.toml, both set at Gate 1
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


def g1a_result_unlock(config=None) -> dict:
    """The recorded G1a result that unlocks G1a pilot cases (D6; Sonika's PR #26 review). It is named by
    two keys in configs/eval.toml, both left unset until Gate 1: `[pilot] g1a_result` (the path of the
    recorded G1a result, Sonika's Gate 1 decision record; relative paths are from the repository root)
    and `[pilot] g1a_result_sha256` (its SHA-256). Fails closed: raises TuningError, so pilot cases stay
    locked, if the config can't be read, either key is unset, the file is missing or sealed, or its
    SHA-256 differs. Returns the path and hash for the report. `config`: an EvalConfig (default: the
    real configs/eval.toml)."""
    from opspilot.eval.config import EvalConfig
    from opspilot.eval.guards import PROJECT_ROOT as REPO_ROOT
    from opspilot.eval.guards import assert_not_sealed

    try:
        cfg = EvalConfig.load() if config is None else config
    except Exception as e:  # unreadable config: stay locked
        raise TuningError(f"configs/eval.toml could not be read ({e})") from e
    section = cfg.data.get("pilot")
    section = section if isinstance(section, dict) else {}

    def _set(key: str):
        v = section.get(key)
        return v if isinstance(v, str) and v.strip() and not v.lstrip().startswith("[TBD") else None

    path, want = _set("g1a_result"), _set("g1a_result_sha256")
    if path is None or want is None:
        unset = [k for k, v in zip(G1A_KEYS, (path, want), strict=True) if v is None]
        raise TuningError(f"{cfg.source}: {' and '.join(unset)} not set (both are set at Gate 1, when the "
                          "G1a result is recorded)")
    if not _SHA256_HEX.fullmatch(want):
        raise TuningError(f"{cfg.source}: pilot.g1a_result_sha256 is not a lowercase hex SHA-256")
    p = Path(path) if Path(path).is_absolute() else REPO_ROOT / path
    try:
        assert_not_sealed(p)
    except Exception as e:
        raise TuningError(f"pilot.g1a_result {path}: {e}") from e
    if not p.is_file():
        raise TuningError(f"pilot.g1a_result {path}: no such file")
    if (got := _sha(p)) != want:
        raise TuningError(f"pilot.g1a_result {path}: its SHA-256 differs from pilot.g1a_result_sha256")
    return {"g1a_result": path, "g1a_result_sha256": got}


def guard_cases(case_ids: Iterable[str], reserved_loader, pilot_loader=None, *,
                g1a_loader=None) -> frozenset[str]:
    """Dev cases only, then the reserved list, then the pilot list (both fail closed). Each loader
    returns case IDs; any error it raises stops the run. Pilot cases are refused unless `g1a_loader`
    (default g1a_result_unlock: the [pilot] g1a_result keys in configs/eval.toml) confirms the
    recorded G1a result. Returns the pilot cases among `case_ids`."""
    from opspilot.eval.io import assert_dev_cases

    if pilot_loader is None:
        pilot_loader = default_pilot_loader
    if g1a_loader is None:
        g1a_loader = g1a_result_unlock
    ids = sorted(set(case_ids))
    if not ids:
        raise TuningError("no cases to tune on")
    assert_dev_cases(ids)
    try:
        reserved = reserved_loader()
    except Exception as e:  # any failure of the helper stops the run (fail closed)
        raise TuningError(f"load_reserved_case_ids() failed, refusing to run: {e}") from e
    if hit := set(ids) & set(reserved):     # a count only: reserved case IDs are never printed (D6)
        raise TuningError(f"{len(hit)} case(s) are in the reserved re-measurement groups; refusing")
    try:
        pilot = pilot_loader()
    except Exception as e:  # fail closed, including when the helper isn't on this checkout
        raise TuningError(f"load_pilot_case_ids() failed, refusing to run: {e}") from e
    hits = frozenset(ids) & frozenset(pilot)
    if hits:
        try:
            g1a_loader()
        except Exception as e:  # fail closed: pilot cases stay locked
            raise TuningError(f"{len(hits)} case(s) are G1a pilot cases; refusing until the G1a result is "
                              f"recorded in configs/eval.toml [pilot] g1a_result and g1a_result_sha256: {e}") from e
    return hits


def default_reserved_loader(config=None, path=None):
    from opspilot.eval.config import EvalConfig
    from opspilot.eval.reserved import load_reserved_case_ids
    return load_reserved_case_ids(EvalConfig.load() if config is None else config, path)


def default_pilot_loader(config=None, path=None):
    """Sonika's load_pilot_case_ids(config, path=None) -> frozenset[str] (D6, PR #33), looked up by
    name so this module doesn't need it to import. If it isn't on this checkout, refuse (fail closed)."""
    from opspilot.eval import reserved
    from opspilot.eval.config import EvalConfig

    load = getattr(reserved, "load_pilot_case_ids", None)
    if load is None:
        raise TuningError("opspilot.eval.reserved.load_pilot_case_ids is not on this checkout "
                          "(Sonika's PR #33, decision D6)")
    return load(EvalConfig.load() if config is None else config, path)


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


def collect_record_files(paths: Iterable[Path | str]) -> list[tuple[Path, str]]:
    """Verdict-record files and their case IDs, taken from the path alone: nothing is opened (D6,
    Sonika's PR #26 point 1). Each path is a records folder as written by opspilot.audit.records
    (`<case_id>/<run_id>.a<attempt>.<arm>[.<variant>].json`) or one record file inside it, whose
    case is its folder's name. Guard the cases (guard_cases) before reading any of the files."""
    from opspilot.eval.guards import assert_not_sealed

    found: list[tuple[Path, str]] = []
    for raw in paths:
        p = assert_not_sealed(raw)
        if p.is_file():
            if p.suffix != ".json":
                raise TuningError(f"--records {p}: not a .json verdict record")
            found.append((p, p.parent.name))
        elif not p.is_dir():
            raise TuningError(f"--records {p}: does not exist")
        else:
            for child in sorted(p.iterdir()):
                if not child.is_dir():
                    raise TuningError(f"--records {p}: {child.name} is not a case folder (expected "
                                      "records/<case_id>/<record>.json); nothing was opened")
                found += [(f, child.name) for f in sorted(child.glob("*.json")) if f.is_file()]
    seen, unique = set(), []
    for f, case in found:
        if (key := f.resolve()) not in seen:
            seen.add(key)
            unique.append((f, case))
    if not unique:
        raise TuningError("--records: no verdict record files")
    return unique


def load_verdict_records(files: list[tuple[Path, str]]) -> list:
    """Read the files from collect_record_files (after guard_cases) with Sonika's loader; each record's
    case_id must match its folder."""
    from opspilot.eval.io import load_records

    records = load_records([f for f, _ in files])
    for rec, (f, case) in zip(records, files, strict=True):
        if rec.data.get("case_id") != case:
            raise TuningError(f"{f}: its case_id differs from its folder")   # never print it (D6)
    return records


def _run_file_slot(p: Path):
    """(case_id, model_key|None, repeat|None) of a run file, from its path alone: a sweep run file
    (`<sweep>/<model_key>/<case_id>[.rN].json`) or a verifier runs/ file (`<case_id>/<run_id>.json`)."""
    m = _SWEEP_FILE.match(p.name)
    if m and _is_sweep_root(p.parent.parent):
        return m["case"], p.parent.name, int(m["rep"]) if m["rep"] else 1
    return p.parent.name, None, None


def collect_run_files(paths: Iterable[Path | str], case_ids: Iterable[str]):
    """Agent-run files for `case_ids` only, picked by path so no other case's run is opened (V4).

    Each path is one of: a sweep folder (manifest.json kind agent_sweep; `judge/` and the side files
    are skipped), one model folder of a sweep, a verifier runs/ folder (`<case_id>/<run_id>.json`), or
    one run file in either layout, whose case is read from its path and checked before it is opened.
    Returns ([(path, case_id, model_key|None, repeat|None)], skipped)."""
    cases = frozenset(case_ids)
    found, skipped = [], set()
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            case, model_key, repeat = _run_file_slot(p)
            if case not in cases:
                raise TuningError(f"--runs {p}: its case (from the path) has no verdict record being tuned; "
                                  "not opened")
            found.append((p, case, model_key, repeat))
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
        if d.get("case_id") != case:
            raise TuningError(f"{f}: its case_id differs from its file name or folder")   # never print it (D6)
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
         pilot_loader=default_pilot_loader, g1a_loader=None,
         config_path: Path = CONFIG_PATH) -> TuningReport:
    """Sweep `sweeps` (every combination) over the stored attempt-1 opspilot verdict records, per
    verifier_config_sha256 and model_key (and per repeat when `repeats` is None = all repeats; default
    repeat 1 only). verdict_records / agent_records: Sonika's io.Record lists. labels:
    io.load_dev_labels(). valid: valid services per case (eval.services.valid_services_by_case).
    g1a_loader: confirms the recorded G1a result (default g1a_result_unlock, configs/eval.toml);
    without it, pilot cases are refused (D6)."""
    from opspilot.eval.adapters import parse_agent_answers, parse_agent_runs
    from opspilot.eval.bootstrap import case_groups
    from opspilot.eval.correctness import agent_credit
    from opspilot.router import decide_verdict, load_router_config

    recs = validate_verdict_records(verdict_records)
    if not recs:
        raise TuningError(f"no attempt-1 {ARM} verdict records to tune on")
    pilot_hits = guard_cases([r.data["case_id"] for r in recs], reserved_loader, pilot_loader,
                             g1a_loader=g1a_loader)   # before reading anything else about them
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

    def group_of(rec, key) -> tuple:
        run = runs[key[1]]
        h = rec.data["versions"]["verifier_config_sha256"]
        return (h, run.model_key) if wanted is not None else (h, run.model_key, run.repeat)

    groups: dict[tuple, list] = {}
    for r, k in used:
        groups.setdefault(group_of(r, k), []).append((r, k))

    config_path = Path(config_path)
    before, text = _sha(config_path), config_path.read_text(encoding="utf-8")
    current = config_hash(config_path)
    report = TuningReport([s.name for s in sweeps], len(cases), len(used),
                          None if wanted is None else sorted(wanted),
                          dict(sorted(Counter(r.data["versions"]["verifier_config_sha256"] for r, _ in used).items())),
                          current)
    pilot_used = sorted(pilot_hits & set(cases))
    report.pilot = {"cases": len(pilot_used),
                    "groups": len(set(case_groups(pilot_used, labels)[0].tolist())) if pilot_used else 0,
                    **((g1a_loader or g1a_result_unlock)() if pilot_used else {"g1a_result": None})}
    combos = list(itertools.product(*[s.values for s in sweeps])) if sweeps else [()]
    with tempfile.TemporaryDirectory(prefix="opspilot-tuning-") as d:
        cfgs = []
        for i, combo in enumerate([None, *combos]):     # None = the current config, as a reference
            overrides = {} if combo is None else {(s.section, s.key): v for s, v in zip(sweeps, combo, strict=True)}
            tmp = Path(d) / f"verifier.{i}.toml"
            tmp.write_text(config_with(text, overrides) if overrides else text, encoding="utf-8")
            cfgs.append(({"current config": True} if combo is None else
                         {f"{s}.{k}": _label(v) for (s, k), v in overrides.items()},
                         load_router_config(tmp), config_hash(tmp)))  # fail-closed parser; hash as frozen
        for g in sorted(groups):
            gname = {"verifier_config_sha256": g[0], "model_key": g[1], **({"repeat": g[2]} if len(g) == 3 else {})}
            for setting, cfg, cfg_sha in cfgs:
                res = SettingResult(gname, setting, cfg_sha, 0, 0, 0, 0, 0, 0, 0, 0)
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
        report.notes.append(f"{len(report.config_hashes)} distinct verifier_config_sha256 values in the input; "
                            "results are reported per hash, never pooled")
    if stale := sorted(h for h in report.config_hashes if h != current):
        report.notes.append(f"{len(stale)} input hash(es) differ from the current config ({current[:12]}…): "
                            "those records were made with another verifier config")
    if pilot_used:
        report.notes.append(f"{report.pilot['cases']} G1a pilot case(s) in {report.pilot['groups']} group(s) tuned on, "
                            f"allowed by the recorded G1a result {report.pilot['g1a_result']}")
    if wanted is not None and (left := len(recs) - len(used)):
        report.notes.append(f"{left} verdict record(s) for other repeats left out (repeat {sorted(wanted)} only)")
    report.notes.append("attempt-1 verdicts only; retries are not simulated (they need new agent runs)")
    return report


# ---------------------------------------------------------------- re-check mode (v2)

_CASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def load_case_list(path: Path | str) -> tuple[list[str], str]:
    """The fixed case list of a re-check run: one case ID per line; blank lines and `#` comments are
    skipped. Returns (case IDs in file order, the file's SHA-256), so the report names exactly which
    list was used. Case IDs only: nothing else about a case is read here."""
    from opspilot.eval.guards import assert_not_sealed

    p = assert_not_sealed(path)
    if not p.is_file():
        raise TuningError(f"--cases {path}: no such file")
    ids = []
    for n, raw in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if not _CASE_ID.fullmatch(line):
            raise TuningError(f"--cases {path}:{n}: not a case ID (one per line)")
        ids.append(line)
    if not ids:
        raise TuningError(f"--cases {path}: no case IDs")
    if len(ids) != len(set(ids)):
        raise TuningError(f"--cases {path}: a case ID is listed twice")
    return ids, _sha(p)


def selection_rule(results: list[SettingResult]) -> dict:
    """What the task 2.9 selection rule (docs/verifier/TUNING_2_9_PLAN.md section 2) gives on one
    group's results, the first of which is the reference (current config). It decides nothing: the
    chosen value is still written to verifier.toml and D5 by hand, in a reviewed PR.

    A setting can replace the reference only if (a) it rejects no more correct diagnoses than the
    reference, (b) its separation (accept rate on correct minus on wrong) is higher, and (c) it changes
    the verdict of at least two diagnoses from the reference's (a one-diagnosis difference is a tie,
    and ties keep the reference). Among those: highest separation, then fewest verdict changes, then
    sweep order."""
    ref, rest = results[0], results[1:]
    out = {"reference": ref.setting, "reference_separation": ref.separation,
           "reference_rejected_correct": ref.rejected_correct}
    if ref.separation is None:
        return {**out, "candidate": None,
                "why": "separation is undefined (no correct or no wrong diagnoses): the rule can't be applied"}
    ok = [r for r in rest if r.separation is not None and r.rejected_correct <= ref.rejected_correct
          and r.separation > ref.separation and r.verdict_changes >= 2]
    if not ok:
        return {**out, "candidate": None, "why": "no setting beats the reference under the rule: keep the reference"}
    best = max(ok, key=lambda r: (r.separation, -r.verdict_changes, -rest.index(r)))
    return {**out, "candidate": best.setting, "candidate_separation": best.separation,
            "candidate_rejected_correct": best.rejected_correct, "candidate_verdict_changes": best.verdict_changes,
            "why": "highest separation among settings that reject no more correct diagnoses and change >= 2 verdicts"}


ALL_MODELS = "(all models)"


def recheck(agent_records, labels, valid: Mapping[str, frozenset[str]], sweeps: list[Sweep], *,
            case_ids: Iterable[str], case_list_sha256: str | None = None, reference_records=None,
            repeats: Iterable[int] | None = (1,), reserved_loader=default_reserved_loader,
            pilot_loader=default_pilot_loader, g1a_loader=None, config_path: Path = CONFIG_PATH,
            checks=None, ctx=None) -> TuningReport:
    """Re-check mode: for each setting (the current config first, as the reference, then every
    combination of `sweeps`), run [checks].opspilot of that setting's temporary config on each stored
    attempt-1 submitted agent run, route the results, and report per model_key and pooled over models.

    agent_records: Sonika's io.Record list of agent runs (only for `case_ids`). labels: dev labels;
    valid: valid services per case. reference_records: the stored verdict records of the same runs
    (e.g. the a09b6f sweep verdicts); when given, the reference setting must reproduce their check
    statuses, or the run stops (regression guard). checks / ctx: the check registry and store context
    (default: opspilot.verifier.pilot.CHECKS and a read-only StoreContext); injectable for tests.
    Makes no model call and writes nothing."""
    from opspilot.eval.adapters import parse_agent_answers, parse_agent_runs
    from opspilot.eval.bootstrap import case_groups
    from opspilot.eval.correctness import agent_credit
    from opspilot.router import decide_verdict, load_router_config
    from opspilot.verifier import pilot as P
    from opspilot.verifier.record import configured_checks

    case_ids = sorted(set(case_ids))
    pilot_hits = guard_cases(case_ids, reserved_loader, pilot_loader, g1a_loader=g1a_loader)  # before anything else
    allowed = frozenset(case_ids)
    if stray := [r for r in agent_records if r.data.get("case_id") not in allowed]:
        raise TuningError(f"{len(stray)} agent run(s) are for cases outside the case list; refusing")
    checks = P.CHECKS if checks is None else checks
    ctx = P.StoreContext() if ctx is None else ctx

    runs = parse_agent_runs(agent_records)
    answers = parse_agent_answers(agent_records)
    data = {r.data["run_id"]: r.data for r in agent_records}
    wanted = None if repeats is None else frozenset(repeats)
    skipped = Counter()
    used = []
    for run in sorted(runs, key=lambda r: (r.case_id, r.model_key, r.repeat, r.run_id)):
        if run.attempt != 1:
            skipped["not attempt 1"] += 1
        elif wanted is not None and run.repeat not in wanted:
            skipped[f"repeat not in {sorted(wanted)}"] += 1
        elif run.status != "submitted" or run.run_id not in answers:
            skipped[f"status {run.status}"] += 1
        else:
            used.append(run)
    if not used:
        raise TuningError("no submitted attempt-1 agent runs to re-check")
    cases = sorted({r.case_id for r in used})
    if missing := sorted({c for c in cases if c not in labels or c not in valid}):
        raise TuningError(f"{len(missing)} case(s) have no label or valid services (e.g. {missing[:3]})")
    correct = {r.run_id: agent_credit(answers[r.run_id], labels[r.case_id], valid[r.case_id]).ac1 == 1.0
               for r in used}
    for r in used:
        try:
            P.check_store_version(data[r.run_id])          # rule 7.6, as the pilot does
        except ValueError as e:
            raise TuningError(str(e)) from e

    reference = {}
    if reference_records is not None:
        for rec in validate_verdict_records(reference_records):
            if rec.data["case_id"] not in allowed:
                raise TuningError("a reference verdict record is for a case outside the case list; refusing")
            reference[rec.data["diagnosis"]["run_id"]] = {c["check_id"]: c["status"] for c in rec.data["checks"]}

    config_path = Path(config_path)
    before, text = _sha(config_path), config_path.read_text(encoding="utf-8")
    current = config_hash(config_path)
    report = TuningReport([s.name for s in sweeps], len(cases), len(used),
                          None if wanted is None else sorted(wanted), {}, current, mode="recheck")
    pilot_used = sorted(pilot_hits & set(cases))
    report.pilot = {"cases": len(pilot_used),
                    "groups": len(set(case_groups(pilot_used, labels)[0].tolist())) if pilot_used else 0,
                    **((g1a_loader or g1a_result_unlock)() if pilot_used else {"g1a_result": None})}
    tree = tomllib.loads(Path(config_path).read_text(encoding="utf-8"))
    combos, mixed_out = [], 0
    for combo in (itertools.product(*[s.values for s in sweeps]) if sweeps else []):
        if (ov := expand_combo(sweeps, combo, tree)) is not None:
            combos.append((combo, ov))
        else:
            mixed_out += 1

    verdicts: list[dict[str, str]] = []          # per setting: run_id -> verdict
    statuses: list[dict[str, dict[str, str]]] = []   # per setting: run_id -> {check_id: status}
    settings = []
    with tempfile.TemporaryDirectory(prefix="opspilot-recheck-") as d:
        check_ids = None
        for i, combo in enumerate([None, *combos]):
            overrides = {} if combo is None else combo[1]
            tmp = Path(d) / f"verifier.{i}.toml"
            tmp.write_text(config_with(text, overrides) if overrides else text, encoding="utf-8")
            ids = configured_checks(tmp)[ARM]
            if not ids:
                raise TuningError(f"[checks].{ARM} is empty")
            if check_ids is None:
                check_ids = ids
                if unknown := [c for c in ids if c not in checks]:
                    raise TuningError(f"[checks].{ARM} lists {unknown}, which have no re-run hook")
            elif ids != check_ids:
                raise TuningError("a setting changed [checks]; refusing")
            rcfg = load_router_config(tmp)            # fail-closed parser
            settings.append(({"current config": True} if combo is None else
                             {s.name: _label(v) for s, v in zip(sweeps, combo[0], strict=True)}, config_hash(tmp)))
            v_i, s_i = {}, {}
            for r in used:
                results = [checks[c](r.case_id, data[r.run_id], tmp, ctx) for c in check_ids]
                s_i[r.run_id] = {res.check_id: res.status for res in results}
                v_i[r.run_id] = decide_verdict(results, rcfg)
            verdicts.append(v_i)
            statuses.append(s_i)
    if _sha(config_path) != before:
        raise TuningError(f"{config_path} changed during the run")

    # Regression guard: the reference setting must reproduce the stored check statuses.
    compared = mismatched = 0
    for run_id, stored in reference.items():
        if run_id not in statuses[0]:
            continue
        compared += 1
        common = set(stored) & set(statuses[0][run_id])
        if any(stored[c] != statuses[0][run_id][c] for c in common):
            mismatched += 1
    if mismatched:
        raise TuningError(f"regression guard: the current config gives other check statuses than the stored "
                          f"verdict records on {mismatched} of {compared} run(s); refusing")
    report.meta = {"case_list_sha256": case_list_sha256, "case_list_cases": len(case_ids),
                   "checks": check_ids, "skipped_runs": dict(sorted(skipped.items())),
                   "regression_guard": {"compared": compared, "mismatched": 0} if reference_records is not None
                   else None}

    groups: dict[tuple, list] = {}
    for r in used:
        g = (r.model_key,) if wanted is not None else (r.model_key, r.repeat)
        groups.setdefault(g, []).append(r)
    pooled = (ALL_MODELS,) if wanted is not None else None
    if pooled:
        groups[pooled] = list(used)
    for g in sorted(groups, key=lambda g: (g == pooled, g)):
        gname = {"model_key": g[0], **({"repeat": g[1]} if len(g) == 2 else {})}
        group_results = []
        for i, (setting, sha) in enumerate(settings):
            res = SettingResult(gname, setting, sha, 0, 0, 0, 0, 0, 0, 0, 0, changes_vs="reference")
            counts: dict[str, Counter] = {}
            for r in groups[g]:
                v, ok = verdicts[i][r.run_id], correct[r.run_id]
                res.n += 1
                res.correct += ok
                res.accepted += v == "accept"
                res.rejected += v == "reject"
                res.not_sure += v == "not_sure"
                res.accepted_correct += ok and v == "accept"
                res.rejected_correct += ok and v == "reject"
                res.not_sure_correct += ok and v == "not_sure"
                res.verdict_changes += v != verdicts[0][r.run_id]
                for c, st in statuses[i][r.run_id].items():
                    counts.setdefault(c, Counter())[st] += 1
            res.check_statuses = {c: dict(sorted(n.items())) for c, n in counts.items()}
            group_results.append(res)
            report.results.append(res)
        if g == pooled:
            report.selection = selection_rule(group_results)
    report.meta["combinations_skipped_unit_t_mix"] = mixed_out
    if mixed_out:
        report.notes.append(f"{mixed_out} combination(s) skipped: persistence_duration_s applies only with "
                            "persistence_unit 'samples_or_duration', which requires it (a shared T with no check on "
                            "that unit is the same setting as T unset)")
    if skipped:
        report.notes.append("runs not re-checked: " + ", ".join(f"{n} {why}" for why, n in sorted(skipped.items())))
    if pilot_used:
        report.notes.append(f"{report.pilot['cases']} G1a pilot case(s) in {report.pilot['groups']} group(s) tuned on, "
                            f"allowed by the recorded G1a result {report.pilot['g1a_result']}")
    report.notes.append("verdict changes are counted against the reference setting (the current config)")
    report.notes.append("attempt-1 verdicts only; retries are not simulated (they need new agent runs)")
    report.notes.append("the selection rule's output is a candidate only: values are chosen and frozen by hand (D5)")
    return report
