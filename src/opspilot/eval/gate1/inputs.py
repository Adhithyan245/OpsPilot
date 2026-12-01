"""Load a sweep's output for the Gate 1 report (docs/agent/README.md has the layout).

    <sweep>/manifest.json, summary.json        sweep metadata (not run records)
    <sweep>/cost_log.jsonl                      agent spend
    <sweep>/<model_key>/<case_id>[.rN].json     agent_run records
    <judge>/cost_log.jsonl                      judge spend           (<judge> is <sweep>/judge by default)
    <judge>/<judge_key>/<run_id>.json           judge_run records

Records are read from each model and judge folder, never from the sweep root (the manifest is not a
record). Every path goes through the sealed-data guard and every case must be a dev case, so anything
outside dev is refused before a record is read. Inputs that cannot be read at all raise; a missing cost
log or judge folder is recorded and shows up as a validity failure instead, so the report can still print
what it can compute.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from ..config import EvalConfig
from ..cost import CostEntry, load_cost_log
from ..errors import ChainError, ConfigUnsetError, DuplicateKeyError, JoinError, RecordError, ReservedFileError
from ..guards import SealedPaths, assert_not_sealed, open_text
from ..io import Label, Record, assert_dev_cases, assert_labels_cover, load_dev_labels, load_records, load_split


class SweepLayoutError(RecordError):
    """The sweep folder is not laid out as docs/agent/README.md describes."""


@dataclass(frozen=True)
class SweepInputs:
    sweep_dir: Path
    judge_dir: Path | None
    manifest: dict
    summary: dict | None                       # summary.json, if the sweep wrote one
    model_keys: tuple[str, ...]
    judge_keys: tuple[str, ...]
    cases: tuple[str, ...]                      # the case list (the split file's order)
    labels: dict[str, Label]
    agent_records: tuple[Record, ...]
    judge_records: tuple[Record, ...]
    agent_cost_entries: tuple[CostEntry, ...] | None    # None: the cost log was not found
    judge_cost_entries: tuple[CostEntry, ...] | None    # None: no judge folder, or no judge cost log
    verdict_records: tuple[Record, ...] = ()            # optional: OpsPilot (and BARO-filter) records on the sweep cases
    ranker_records: tuple[Record, ...] = ()             # optional: BARO / multi-source BARO ranker output
    input_files: tuple[tuple[str, Path], ...] = ()      # (label, path) of every file read, for the provenance hashes
    retry_records: tuple[Record, ...] = ()              # optional: attempts 2+ of the main-arm driver (already in agent_records)
    input_folders: tuple[tuple[str, str], ...] = ()     # (label, sha256 of the folder's files) of several verdict folders / retry inputs


@dataclass(frozen=True)
class AgreementSetInputs:
    """A G1a set: the pilot, or the re-measurement set (gate1_rules.md §2)."""
    label: str
    cases: tuple[str, ...]
    verdict_records: tuple[Record, ...]
    input_files: tuple[tuple[str, Path], ...]


@dataclass(frozen=True)
class ReservedInfo:
    """Whether the D6 reserved groups could be identified (they may not be drawn yet)."""
    available: bool
    ids: frozenset[str]
    reason: str | None


def _rel(path, base: Path) -> str:
    try:
        return Path(path).relative_to(base).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _read_json(path: Path, sealed) -> dict:
    with open_text(path, sealed=sealed) as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as e:
            raise SweepLayoutError(f"{path}: not valid JSON ({e}).") from e
    if not isinstance(data, dict):
        raise SweepLayoutError(f"{path}: expected a JSON object.")
    return data


# ---------------------------------------------------------------------------------------------- several folders, retries

_ABANDONED = re.compile(r"(^|[/\\])abandoned([/\\]|$)")


def _as_list(x) -> list:
    if x is None:
        return []
    return [x] if isinstance(x, (str, Path)) else list(x)


def _refuse_abandoned(path, what: str) -> None:
    """The main-arm driver moves infrastructure-interrupted outputs to <out>/abandoned/ (D16 (5)); no harness input
    reads them. Refuse a path inside it, or a folder that contains one (a recursive read would reach it). Only folder
    names are listed: nothing under abandoned/ is opened."""
    p = Path(path)
    if "abandoned" in p.parts or "abandoned" in p.resolve().parts:
        raise SweepLayoutError(f"{what}: {p} is inside an abandoned/ folder, which is never read.")
    if p.is_dir():
        for _, dirs, _ in os.walk(p):
            if "abandoned" in dirs:
                raise SweepLayoutError(f"{what}: {p} contains an abandoned/ folder, which is never read; point the "
                                       "input at the folder of records (e.g. <out>/records), not at the driver's root.")


def _mentions_abandoned(value) -> bool:
    if isinstance(value, str):
        return bool(_ABANDONED.search(value))
    if isinstance(value, dict):
        return any(_mentions_abandoned(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_mentions_abandoned(v) for v in value)
    return False


def _folder_sha256(folder, records) -> str:
    """One hash for a folder: over its sorted (relative path, file sha256) pairs."""
    parts = sorted(f"{_rel(r.source, Path(folder))}\t{hashlib.sha256(Path(r.source).read_bytes()).hexdigest()}"
                   for r in records)
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _verdict_key(r: Record) -> tuple:
    d = r.data.get("diagnosis")
    d = d if isinstance(d, dict) else {}
    return (r.data.get("arm"), r.data.get("variant"), r.data.get("case_id"), d.get("model_id"), d.get("attempt"))


def refuse_poisoned_records(records, what: str) -> None:
    """A poisoned-overlay verdict record (schema 1.3.0 / a `poison` block, task 4.1) has the same (arm, variant) as the
    clean main arm and the verdict key ignores `poison`, so it would be mixed into the headline. Those records belong
    only under --poison-runs; refuse a clean verdicts folder that holds any (counts and first file only)."""
    bad = [r.source for r in records if r.data.get("schema_version") == "1.3.0" or "poison" in r.data]
    if bad:
        raise RecordError(f"{what}: {len(bad)} verdict record(s) are poisoned-overlay records (schema 1.3.0 / a poison "
                          f"block; first: {bad[0]}). They belong only under --poison-runs <root>/<variant>/verdicts/, "
                          "never in a clean verdicts folder.")


def load_verdict_folders(folders, *, sealed: SealedPaths | None = None, final_test: bool = False):
    """Verdict records of one or several folders, read together. Returns (records, files, folder_hashes).

    Each record keeps its own (arm, variant) and the harness groups by that, so coverage is checked across the
    folders as if they were one. A (arm, variant, case, model, attempt) in two folders is refused (counts only: a
    case ID may be reserved). A single folder is read exactly as before (labels `verdicts/<file>`, no folder hash)."""
    folders = _as_list(folders)
    for i, f in enumerate(folders):
        _refuse_abandoned(f, f"--sweep-verdicts #{i + 1}")
    multi = len(folders) > 1
    records: list[Record] = []
    files: list[tuple[str, Path]] = []
    hashes: list[tuple[str, str]] = []
    seen: dict[tuple, int] = {}
    n_dup, dup_folders = 0, set()
    for i, f in enumerate(folders):
        recs = load_records(assert_not_sealed(f, sealed=sealed), sealed=sealed)
        refuse_poisoned_records(recs, f"--sweep-verdicts #{i + 1}")
        assert_dev_cases([r.data["case_id"] for r in recs], final_test=final_test)
        label = f"verdicts[{i}]" if multi else "verdicts"
        files += [(f"{label}/{_rel(r.source, Path(f))}", Path(r.source)) for r in recs]
        if multi:
            hashes.append((label, _folder_sha256(f, recs)))
        for r in recs:
            k = _verdict_key(r)
            if k in seen and seen[k] != i:
                n_dup += 1
                dup_folders |= {seen[k], i}
            seen.setdefault(k, i)
        records += recs
    if n_dup:
        raise DuplicateKeyError(f"{n_dup} verdict record(s) repeat an (arm, variant, case, model, attempt) already "
                                f"present in another --sweep-verdicts folder (folders "
                                f"{sorted(x + 1 for x in dup_folders)}); each folder must hold different (arm, variant) "
                                "groups.")
    return records, files, hashes


def load_retry_inputs(runs_dirs, cost_logs, *, model_keys, sealed: SealedPaths | None = None):
    """The main-arm driver's retry output (docs/verifier/MAIN_ARM.md): `<out>/runs/<case>/<run_id>.json` (attempts 2+,
    agent_run records) and `<out>/cost_log.jsonl`, one pair per driver output. Attempt 1 stays the sweep's
    (`<sweep>/<model>/<case>.json`). `abandoned/` is never read.

    The driver's run records come from `run_agent` and carry no `repeat` (only the sweep writes it); the driver runs
    repeat 1 only, so a missing `repeat` is read as 1 (in memory; the file is untouched and hashed as it is).
    Returns (records, entries, files, folder_hashes)."""
    runs_dirs, cost_logs = _as_list(runs_dirs), _as_list(cost_logs)
    if len(runs_dirs) != len(cost_logs):
        raise SweepLayoutError(f"--retry-runs ({len(runs_dirs)}) and --retry-cost-log ({len(cost_logs)}) go in pairs, "
                               "one of each per main-arm driver output.")
    multi = len(runs_dirs) > 1
    records: list[Record] = []
    entries: list[CostEntry] = []
    files: list[tuple[str, Path]] = []
    hashes: list[tuple[str, str]] = []
    for i, (d, c) in enumerate(zip(runs_dirs, cost_logs)):
        _refuse_abandoned(d, f"--retry-runs #{i + 1}")
        _refuse_abandoned(c, f"--retry-cost-log #{i + 1}")
        run_dir = assert_not_sealed(d, sealed=sealed)
        if not run_dir.is_dir():
            raise SweepLayoutError(f"--retry-runs #{i + 1}: {run_dir} is not a folder.")
        log = assert_not_sealed(c, sealed=sealed)
        if not log.is_file():
            raise SweepLayoutError(f"--retry-cost-log #{i + 1}: {log} is not a file.")
        recs = load_records(run_dir, sealed=sealed)
        label = f"retry_runs[{i}]" if multi else "retry_runs"
        for r in recs:
            if r.data.get("record_type") != "agent_run":
                raise SweepLayoutError(f"--retry-runs #{i + 1}: {r.source} is not an agent_run record.")
        n_first = sum(r.data.get("attempt") == 1 for r in recs)
        n_model = sum(r.data.get("model_key") not in model_keys for r in recs)
        if n_first or n_model:
            raise SweepLayoutError(f"--retry-runs #{i + 1}: {n_first} record(s) are attempt 1 (the sweep owns attempt "
                                   f"1) and {n_model} are for a model not in the sweep manifest.")
        if any(_mentions_abandoned(r.data) for r in recs):
            raise ChainError(f"--retry-runs #{i + 1}: {sum(_mentions_abandoned(r.data) for r in recs)} record(s) "
                             "link into an abandoned/ folder, which is never read.")
        records += [r if "repeat" in r.data else Record(r.source, {**r.data, "repeat": 1}) for r in recs]
        files += [(f"{label}/{_rel(r.source, run_dir)}", Path(r.source)) for r in recs]
        files.append((f"retry_cost_log[{i}]" if multi else "retry_cost_log", log))
        entries += load_cost_log(log)
        hashes.append((label, _folder_sha256(run_dir, recs)))
    return records, entries, files, hashes


def check_retry_links(agent_records, verdict_records, retry_records) -> None:
    """With a retry input every chain must resolve inside the loaded records: each retry run's predecessor (attempt - 1,
    same case, model and repeat) is loaded, each `previous_run_id` names a loaded run, and nothing links into
    abandoned/. Counts only."""
    ids = {r.data.get("run_id") for r in agent_records}
    slots = {(r.data.get("case_id"), r.data.get("model_key"), r.data.get("repeat", 1), r.data.get("attempt"))
             for r in agent_records}
    gap = sum((r.data["case_id"], r.data["model_key"], r.data["repeat"], r.data["attempt"] - 1) not in slots
              for r in retry_records)
    if gap:
        raise ChainError(f"{gap} retry run(s) have no run for the previous attempt of the same case and model "
                         "(a chain linking into abandoned/, which is never read, ends up here).")
    dangling = 0
    for r in retry_records:
        p = r.data.get("previous_run_id")
        dangling += isinstance(p, str) and p not in ids
    for v in verdict_records:
        d = v.data.get("diagnosis")
        p = d.get("previous_run_id") if isinstance(d, dict) else None
        dangling += isinstance(p, str) and p not in ids
    if dangling:
        raise ChainError(f"{dangling} record(s) have a previous_run_id that matches no loaded run (a run under "
                         "abandoned/ is never read); the chain must run inside the sweep and --retry-runs.")
    n_ab = sum(_mentions_abandoned(v.data) for v in verdict_records)
    if n_ab:
        raise ChainError(f"{n_ab} verdict record(s) link into an abandoned/ folder, which is never read.")


def check_output_dir(out, sealed: SealedPaths | None = None) -> Path:
    """The report folder must not be sealed material and must not be an existing file."""
    p = assert_not_sealed(out, sealed=sealed)
    if p.exists() and not p.is_dir():
        raise SweepLayoutError(f"{p} exists and is not a folder.")
    return p


def load_sweep_inputs(sweep_dir, *, cases_file, labels_file, judge_dir=None, cost_log=None,
                      judge_cost_log=None, verdicts_dir=None, ranker_dir=None,
                      retry_runs=None, retry_cost_log=None, sealed: SealedPaths | None = None,
                      final_test: bool = False, held_out=None) -> SweepInputs:
    """`final_test=True` (the held-out run): `cases_file` and `labels_file` are not read and the dev-only content
    checks on the records are lifted (the path guard stays). `held_out` = (cases, labels), from
    `sealed.load_sealed_test_labels`, sets the case list and labels. Without `held_out` (labels pending) nothing needs
    the sealed labels: the case list is the cases of the agent and judge records, `labels` is empty, and the caller
    binds the real ones with `dataclasses.replace` once it has loaded them. Without `final_test` nothing changes."""
    if held_out is not None and final_test is not True:
        raise JoinError("load_sweep_inputs: held_out (cases, labels) goes with final_test=True, and only with it.")
    sweep = assert_not_sealed(sweep_dir, sealed=sealed)
    if not sweep.is_dir():
        raise SweepLayoutError(f"{sweep}: sweep folder not found.")
    judge = assert_not_sealed(judge_dir if judge_dir is not None else sweep / "judge", sealed=sealed)

    pending = final_test is True and held_out is None
    if pending:
        cases, labels = (), {}                                         # inferred from the records below
    elif held_out is not None:
        cases, labels = tuple(held_out[0]), held_out[1]
    else:
        cases = tuple(load_split(cases_file, sealed=sealed))           # dev-only, guarded
        labels = load_dev_labels(labels_file, sealed=sealed)           # dev-only, guarded
    assert_labels_cover(cases, labels)

    manifest = _read_json(sweep / "manifest.json", sealed) if (sweep / "manifest.json").is_file() else None
    if manifest is None:
        raise SweepLayoutError(f"{sweep / 'manifest.json'} not found: not a sweep folder.")
    if manifest.get("kind") != "agent_sweep" or not isinstance(manifest.get("models"), list):
        raise SweepLayoutError(f"{sweep / 'manifest.json'}: expected kind 'agent_sweep' with a models list.")
    model_keys = tuple(m["key"] for m in manifest["models"])
    summary = _read_json(sweep / "summary.json", sealed) if (sweep / "summary.json").is_file() else None

    judge_is_inside = judge.parent == sweep
    for d in sorted(p for p in sweep.iterdir() if p.is_dir()):
        if d.name in model_keys or (judge_is_inside and d == judge):
            continue
        if any(d.rglob("*.json")):
            raise SweepLayoutError(f"{d}: unexpected folder with JSON files in the sweep (models in the manifest: "
                                   f"{list(model_keys)}); not read.")

    agent_records: list[Record] = []
    for key in model_keys:
        folder = sweep / key
        if folder.is_dir():
            agent_records += load_records(folder, sealed=sealed)

    retry_records: list[Record] = []
    retry_entries: list[CostEntry] = []
    retry_files: list[tuple[str, Path]] = []
    folder_hashes: list[tuple[str, str]] = []
    if retry_runs is not None or retry_cost_log is not None:
        retry_records, retry_entries, retry_files, rh = load_retry_inputs(retry_runs, retry_cost_log,
                                                                          model_keys=model_keys, sealed=sealed)
        folder_hashes += rh
        agent_records += retry_records

    judge_keys: tuple[str, ...] = ()
    judge_records: list[Record] = []
    if judge.is_dir():
        judge_keys = tuple(sorted(d.name for d in judge.iterdir() if d.is_dir()))
        for key in judge_keys:
            judge_records += load_records(judge / key, sealed=sealed)

    seen = {r.data.get("case_id") for r in agent_records + judge_records}
    if pending:
        bad = [r.source for r in agent_records + judge_records if not isinstance(r.data.get("case_id"), str)]
        if bad:
            raise RecordError(f"{len(bad)} record(s) have no case_id (e.g. {bad[0]}).")
        cases = tuple(sorted(seen))
    case_set = set(cases)
    assert_dev_cases([c for c in seen if isinstance(c, str)], final_test=final_test)   # dev cases, unless held out
    stray = sorted(c for c in seen if c not in case_set)
    if stray:
        raise JoinError(f"{len(stray)} record(s) are for cases outside the sweep list (e.g. {stray[:3]}).")

    files: list[tuple[str, Path]] = [("sweep/manifest.json", sweep / "manifest.json")]
    if not final_test:                        # the sealed labels are reported by hash, never as a file path
        files = [("cases", Path(cases_file)), ("labels", Path(labels_file))] + files
    if summary is not None:
        files.append(("sweep/summary.json", sweep / "summary.json"))

    def entries(label, path, default):
        p = Path(path) if path is not None else default
        assert_not_sealed(p, sealed=sealed)
        if not p.is_file():
            return None
        files.append((label, p))
        return tuple(load_cost_log(p))

    agent_entries = entries("sweep/cost_log.jsonl", cost_log, sweep / "cost_log.jsonl")
    if retry_records or retry_entries:
        files += retry_files
        if agent_entries is not None:          # the driver's own log sits beside the sweep's (different run_ids)
            agent_entries = agent_entries + tuple(retry_entries)
    judge_entries = entries("judge/cost_log.jsonl", judge_cost_log, judge / "cost_log.jsonl") if judge.is_dir() else None
    retry_ids = {id(r) for r in retry_records}
    files += [(f"sweep/{_rel(r.source, sweep)}", Path(r.source)) for r in agent_records if id(r) not in retry_ids]
    files += [(f"judge/{_rel(r.source, judge)}", Path(r.source)) for r in judge_records]

    verdict_records: list[Record] = []
    if verdicts_dir is not None:
        verdict_records, vfiles, vhashes = load_verdict_folders(verdicts_dir, sealed=sealed, final_test=final_test)
        files += vfiles
        folder_hashes += vhashes
    if retry_records:
        check_retry_links(agent_records, verdict_records, retry_records)
    ranker_records: list[Record] = []
    if ranker_dir is not None:
        ranker_records = load_records(assert_not_sealed(ranker_dir, sealed=sealed), sealed=sealed)
        assert_dev_cases([r.data["case_id"] for r in ranker_records], final_test=final_test)
        files += [(f"rankers/{_rel(r.source, Path(ranker_dir))}", Path(r.source)) for r in ranker_records]

    return SweepInputs(sweep, judge if judge.is_dir() else None, manifest, summary, model_keys, judge_keys, cases,
                       labels, tuple(agent_records), tuple(judge_records), agent_entries, judge_entries,
                       tuple(verdict_records), tuple(ranker_records), tuple(sorted(files, key=lambda t: t[0])),
                       tuple(retry_records), tuple(folder_hashes))


def load_agreement_set(label: str, verdicts_dir, cases_file=None, *, sweep_cases, sealed: SealedPaths | None = None,
                       case_ids=None, cases_source=None) -> AgreementSetInputs:
    """A G1a set (pilot or re-measurement): its case list and the OpsPilot + BARO-filter verdict records.
    The case list is a CSV with a case_id column (`cases_file`), or `case_ids` already loaded and verified by the
    caller (the pilot: `reserved.load_pilot_case_ids`, hash-checked; `cases_source` is then the file to hash into the
    report's provenance). The cases must be dev cases and must all be sweep cases (the diagnoses come from the sweep)."""
    if case_ids is not None:
        cases, cases_file = tuple(sorted(case_ids)), cases_source
    else:
        cases = tuple(load_split(cases_file, sealed=sealed))
    outside = sorted(set(cases) - set(sweep_cases))
    if outside:
        raise JoinError(f"{label}: {len(outside)} case(s) are not in the sweep list, so there is no diagnosis to "
                        f"verify for them (e.g. {outside[:3]}).")
    records = load_records(assert_not_sealed(verdicts_dir, sealed=sealed), sealed=sealed)
    refuse_poisoned_records(records, f"{label} verdicts")
    no_case = [r.source for r in records if not isinstance(r.data.get("case_id"), str)]
    if no_case:
        raise RecordError(f"{label}: {len(no_case)} record(s) under {verdicts_dir} have no case_id (e.g. {no_case[0]}): "
                          "point --{label}-verdicts at the folder of one model's verdict records, not at a root with "
                          "other files.".replace("{label}", label))
    assert_dev_cases([r.data["case_id"] for r in records])
    files = [(f"{label}/cases", Path(cases_file))] + [
        (f"{label}/{_rel(r.source, Path(verdicts_dir))}", Path(r.source)) for r in records]
    return AgreementSetInputs(label, cases, tuple(records), tuple(sorted(files, key=lambda t: t[0])))


def load_reserved(config: EvalConfig, sweep_cases, path=None) -> ReservedInfo:
    """The D4 reserved case IDs, if the file exists and matches its recorded hash; else unavailable, with why.
    The report states which, because the reserved groups count normally in measurements (D6, D12) while
    Rohit's V4 guard keeps verifier runs off them."""
    from ..reserved import load_reserved_case_ids
    try:
        ids = load_reserved_case_ids(config, None if path is None else Path(path))
    except (ReservedFileError, ConfigUnsetError) as e:
        return ReservedInfo(False, frozenset(), str(e))
    return ReservedInfo(True, ids, None)
