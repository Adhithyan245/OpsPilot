"""Store fingerprint: lets a teammate prove their store matches the reference build.

The fingerprint records, per table and case, the row count and the min/max timestamp
(read from Parquet metadata, so it takes seconds), plus a digest of the whole thing.
Row counts and time ranges are independent of compression or library versions, so two
correct builds always match even if the file bytes differ.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

from . import config
from .schema import TABLES


def compute(store: Path | None = None) -> dict:
    store = Path(store or config.STORE_DIR)
    tables = {}
    for tbl in TABLES:
        per_case = {}
        for f in sorted((store / tbl).glob("case_id=*/data.parquet")):
            cid = f.parent.name.split("=", 1)[1]
            md = pq.ParquetFile(f).metadata
            entry = {"rows": md.num_rows}
            names = [md.schema.column(i).name for i in range(md.num_columns)]
            if "ts" in names:
                i = names.index("ts")
                mins, maxs = [], []
                for rg in range(md.num_row_groups):
                    st = md.row_group(rg).column(i).statistics
                    if st is not None and st.has_min_max:
                        mins.append(st.min); maxs.append(st.max)
                if mins:
                    entry["ts_min"], entry["ts_max"] = str(min(mins)), str(max(maxs))
            per_case[cid] = entry
        tables[tbl] = per_case
    body = json.dumps(tables, sort_keys=True)
    return {"schema_version": config.SCHEMA_VERSION,
            "n_cases": len(tables.get("cases", {})),
            "total_rows": {t: sum(e["rows"] for e in v.values()) for t, v in tables.items()},
            "digest": hashlib.sha256(body.encode()).hexdigest(),
            "tables": tables}


def write(path: Path, store: Path | None = None) -> dict:
    fp = compute(store)
    path.write_text(json.dumps(fp, indent=1, sort_keys=True))
    return fp


def verify(reference: Path, store: Path | None = None) -> tuple[bool, list[str]]:
    ref = json.loads(Path(reference).read_text())
    mine = compute(store)
    if ref["digest"] == mine["digest"]:
        return True, []
    problems = []
    for tbl, cases in ref["tables"].items():
        got = mine["tables"].get(tbl, {})
        for cid, e in cases.items():
            if cid not in got:
                problems.append(f"{tbl}/{cid}: missing")
            elif got[cid] != e:
                problems.append(f"{tbl}/{cid}: expected {e}, got {got[cid]}")
        for cid in set(got) - set(cases):
            problems.append(f"{tbl}/{cid}: extra case not in reference")
    return False, problems
