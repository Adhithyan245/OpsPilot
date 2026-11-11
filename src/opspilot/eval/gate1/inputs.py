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

import json
from dataclasses import dataclass
from pathlib import Path

from ..cost import CostEntry, load_cost_log
from ..errors import JoinError, RecordError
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


def _read_json(path: Path, sealed) -> dict:
    with open_text(path, sealed=sealed) as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as e:
            raise SweepLayoutError(f"{path}: not valid JSON ({e}).") from e
    if not isinstance(data, dict):
        raise SweepLayoutError(f"{path}: expected a JSON object.")
    return data


def check_output_dir(out, sealed: SealedPaths | None = None) -> Path:
    """The report folder must not be sealed material and must not be an existing file."""
    p = assert_not_sealed(out, sealed=sealed)
    if p.exists() and not p.is_dir():
        raise SweepLayoutError(f"{p} exists and is not a folder.")
    return p


def load_sweep_inputs(sweep_dir, *, cases_file, labels_file, judge_dir=None, cost_log=None,
                      judge_cost_log=None, sealed: SealedPaths | None = None) -> SweepInputs:
    sweep = assert_not_sealed(sweep_dir, sealed=sealed)
    if not sweep.is_dir():
        raise SweepLayoutError(f"{sweep}: sweep folder not found.")
    judge = assert_not_sealed(judge_dir if judge_dir is not None else sweep / "judge", sealed=sealed)

    cases = tuple(load_split(cases_file, sealed=sealed))               # dev-only, guarded
    labels = load_dev_labels(labels_file, sealed=sealed)               # dev-only, guarded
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

    judge_keys: tuple[str, ...] = ()
    judge_records: list[Record] = []
    if judge.is_dir():
        judge_keys = tuple(sorted(d.name for d in judge.iterdir() if d.is_dir()))
        for key in judge_keys:
            judge_records += load_records(judge / key, sealed=sealed)

    case_set = set(cases)
    seen = {r.data.get("case_id") for r in agent_records + judge_records}
    assert_dev_cases([c for c in seen if isinstance(c, str)])           # every record case must be a dev case
    stray = sorted(c for c in seen if c not in case_set)
    if stray:
        raise JoinError(f"{len(stray)} record(s) are for cases outside the sweep list (e.g. {stray[:3]}).")

    def entries(path, default):
        p = Path(path) if path is not None else default
        assert_not_sealed(p, sealed=sealed)
        return tuple(load_cost_log(p)) if p.is_file() else None

    return SweepInputs(sweep, judge if judge.is_dir() else None, manifest, summary, model_keys, judge_keys, cases,
                       labels, tuple(agent_records), tuple(judge_records),
                       entries(cost_log, sweep / "cost_log.jsonl"),
                       entries(judge_cost_log, judge / "cost_log.jsonl") if judge.is_dir() else None)
