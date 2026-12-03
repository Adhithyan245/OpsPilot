"""Enumerate RCAEval cases inside the raw zips and assign opaque case IDs.

Ground-truth labels are derived from raw folder names here and are never
written into the evidence store.
"""
from __future__ import annotations

import hashlib
import re
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import config

_CASE_DIR = re.compile(r"^(RE[23])-(OB|SS|TT)/([^/]+)/(\d+)/$")
_FAULT = re.compile(r"^(.*?)_(cpu|mem|disk|delay|loss|socket|f\d+(?:_\d+)?)$")


@dataclass(frozen=True)
class CaseRef:
    case_id: str
    dataset: str          # RE2 | RE3
    system: str           # OB | SS | TT
    raw_key: str          # e.g. RE2-XX/<service>_<fault>/<rep>  (LEAKS LABEL - private)
    zip_path: Path
    prefix: str           # folder prefix inside the zip
    files: tuple = field(default_factory=tuple)  # file names present in the case folder
    # --- labels (private) ---
    root_cause_service: str = ""
    fault_type: str = ""     # cpu/mem/disk/delay/loss/socket or f1..f5
    fault_label: str = ""    # raw suffix, e.g. f3_1
    repetition: int = 0

    def has(self, name: str) -> bool:
        return name in self.files


def _order_key(raw_key: str) -> str:
    return hashlib.sha256(f"{config.CASE_ID_SALT}|{raw_key}".encode()).hexdigest()


@lru_cache(maxsize=None)
def load_catalog(raw_dir: str | None = None) -> tuple[CaseRef, ...]:
    raw = Path(raw_dir) if raw_dir else config.RAW_DIR
    found: list[dict] = []
    for zpath in sorted(raw.glob("RE*-*.zip")):
        with zipfile.ZipFile(zpath) as zf:
            names = zf.namelist()
        files_by_dir: dict[str, set] = {}
        for n in names:
            if n.endswith("/"):
                continue
            d, _, fname = n.rpartition("/")
            files_by_dir.setdefault(d + "/", set()).add(fname)
        for d, files in files_by_dir.items():
            m = _CASE_DIR.match(d)
            if not m:
                continue  # e.g. a stray non-case folder such as <system>/<service>_<fault>/multi-source-data/
            dataset, system, folder, rep = m.groups()
            fm = _FAULT.match(folder)
            if not fm:
                raise ValueError(f"Unrecognised case folder {d}")
            service, fault_label = fm.groups()
            fault_type = fault_label.split("_")[0]
            found.append(dict(
                dataset=dataset, system=system, raw_key=d.rstrip("/"), zip_path=zpath,
                prefix=d, files=tuple(sorted(files)), root_cause_service=service,
                fault_type=fault_type, fault_label=fault_label, repetition=int(rep),
            ))
    # Assign IDs per (dataset, system) in salted-hash order.
    out: list[CaseRef] = []
    groups: dict[tuple, list] = {}
    for c in found:
        groups.setdefault((c["dataset"], c["system"]), []).append(c)
    for (ds, sysm), items in sorted(groups.items()):
        items.sort(key=lambda c: _order_key(c["raw_key"]))
        for i, c in enumerate(items, start=1):
            out.append(CaseRef(case_id=f"{ds}-{sysm}-{i:03d}".lower(), **c))
    return tuple(sorted(out, key=lambda c: c.case_id))


def get_case(case_id: str) -> CaseRef:
    for c in load_catalog():
        if c.case_id == case_id:
            return c
    raise KeyError(case_id)
