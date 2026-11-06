"""DuckDB access to the Parquet evidence store."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from . import config
from .schema import TABLES, field_trust_rows

_DUCK_TYPES = {"TIMESTAMPTZ": "TIMESTAMPTZ", "VARCHAR[]": "VARCHAR[]"}


def connect(store: Path | str | None = None, threads: int | None = None) -> duckdb.DuckDBPyConnection:
    store = Path(store or config.STORE_DIR)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    if threads:
        con.execute(f"SET threads={int(threads)}")
    for tbl, spec in TABLES.items():
        files = list((store / tbl).glob("case_id=*/data.parquet")) if (store / tbl).exists() else []
        cols = [c for c, *_ in spec["columns"]]
        kind = spec["kind"]
        eid = f", case_id || '/{kind}/' || CAST(seq AS VARCHAR) AS evidence_id" if kind else ""
        if files:
            src = (f"read_parquet('{(store / tbl).as_posix()}/case_id=*/data.parquet', "
                   f"hive_partitioning=true, union_by_name=true)")
            con.execute(f"CREATE VIEW {tbl} AS SELECT {', '.join(cols)}{eid} FROM {src}")
        else:  # typed empty view so queries never fail on a missing table
            sel = ", ".join(f"CAST(NULL AS {ty}) AS {c}" for c, ty, *_ in spec["columns"])
            con.execute(f"CREATE VIEW {tbl} AS SELECT *{eid} FROM (SELECT {sel}) WHERE false")
    con.register("_field_trust_df", pd.DataFrame(field_trust_rows()))
    con.execute("CREATE TABLE field_trust AS SELECT * FROM _field_trust_df")
    con.unregister("_field_trust_df")
    return con
