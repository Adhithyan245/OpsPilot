"""Writing verdict records to disk, with the harness's uniqueness rule (Sonika's R5).

The harness de-duplicates on (case_id, arm, variant, diagnosis.run_id, diagnosis.attempt), with an
absent variant treated as null, and errors on duplicates. write_records() enforces the same rule
within one output directory, and assert_separate() keeps replays out of the originals' directory
(Sonika's R4), so a replay can never be picked up as a duplicate of its original.
"""
from __future__ import annotations

import json
from pathlib import Path

from opspilot.verifier.record import VerdictRecord

RecordKey = tuple[str, str, str | None, str, int]


def _as_dict(rec: VerdictRecord | dict) -> dict:
    return rec.model_dump() if isinstance(rec, VerdictRecord) else rec


def record_key(rec: VerdictRecord | dict) -> RecordKey:
    d = _as_dict(rec)
    return (d["case_id"], d["arm"], d.get("variant"), d["diagnosis"]["run_id"], d["diagnosis"]["attempt"])


def record_filename(rec: VerdictRecord | dict) -> str:
    _case_id, arm, variant, run_id, attempt = record_key(rec)
    return f"{run_id}.a{attempt}.{arm}" + (f".{variant}" if variant else "") + ".json"


def index_records(directory: Path | str) -> dict[RecordKey, Path]:
    """Every verdict record under directory, by key. Raises on a duplicate key."""
    out: dict[RecordKey, Path] = {}
    root = Path(directory)
    if not root.exists():
        return out
    for p in sorted(root.rglob("*.json")):
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        if not (isinstance(d, dict) and "schema_version" in d and "diagnosis" in d):
            continue  # not a verdict record (e.g. replay_report.json)
        k = record_key(d)
        if k in out:
            raise ValueError(f"duplicate verdict record key {k}: {out[k]} and {p}")
        out[k] = p
    return out


def write_records(records: list[VerdictRecord | dict], out_dir: Path | str) -> list[Path]:
    """Write each record to out_dir/<case_id>/<run_id>.a<attempt>.<arm>[.<variant>].json.
    Raises before writing anything if a key repeats within the batch or is already in out_dir.
    The file name is built from the key, so a record with the same key always lands on the same
    path: only the target files are checked, not the whole directory (Adhi's PR #12 point 6)."""
    out_dir = Path(out_dir)
    planned: dict[RecordKey, Path] = {}
    for rec in records:
        k = record_key(rec)
        dest = out_dir / k[0] / record_filename(rec)
        if dest.exists():
            raise ValueError(f"duplicate verdict record key {k}: {dest} already exists")
        if k in planned:
            raise ValueError(f"duplicate verdict record key {k} twice in one batch ({dest})")
        planned[k] = dest
    for rec, dest in zip(records, planned.values(), strict=True):
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "w", encoding="utf-8") as fh:
            json.dump(_as_dict(rec), fh, indent=2)
            fh.write("\n")
    return list(planned.values())


def assert_separate(replay_dir: Path | str, originals_dir: Path | str) -> None:
    """Replays go to a separate directory (R4): not the originals' directory, inside it, or around it."""
    a, b = Path(replay_dir).resolve(), Path(originals_dir).resolve()
    if a == b or b in a.parents or a in b.parents:
        raise ValueError(f"replay directory {a} must be separate from the originals directory {b} "
                         f"(not the same, inside it, or containing it)")
