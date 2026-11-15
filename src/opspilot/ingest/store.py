"""DuckDB access to the Parquet evidence store."""
from __future__ import annotations

import re
from pathlib import Path

import duckdb
import pandas as pd

from . import config
from .schema import TABLES, field_trust_rows

_DUCK_TYPES = {"TIMESTAMPTZ": "TIMESTAMPTZ", "VARCHAR[]": "VARCHAR[]"}


def _valid_services_view(con) -> None:
    """Store v1.3.0: `valid_services` (one row per case and service) = cases.services restricted to
    the per-system observed services in docs/data/observed_services.json (see valid_services.py).
    Empty (typed) if the file is missing, so queries never fail."""
    from .valid_services import load
    data = load()
    rows = [(s, svc) for s, svcs in (data or {}).get("systems", {}).items() for svc in svcs]
    con.register("_observed_df", pd.DataFrame(rows, columns=["system", "service"]))
    # `system` is quoted and aliased with AS: DuckDB 1.5.6 rejects a bare `system` as an implicit
    # alias (ParserException), while 2.0 accepts both. The quoted form works on every version.
    con.execute('CREATE TABLE observed_services AS SELECT CAST("system" AS VARCHAR) AS "system", '
                "CAST(service AS VARCHAR) AS service FROM _observed_df")
    con.unregister("_observed_df")
    con.execute("""CREATE VIEW valid_services AS
        SELECT c.case_id, c.dataset, c.system, c.service
        FROM (SELECT case_id, dataset, system, unnest(services) AS service FROM cases) c
        JOIN observed_services o USING (system, service)""")


_CASE_ID_SAFE = re.compile(r"^[A-Za-z0-9_-]+$")


def _view_sql(store: Path, tbl: str, part: str, overlay: Path | None) -> str | None:
    """SELECT for table `tbl` over the partition(s) `case_id=<part>` ('*' = every case), with the
    poisoned-log overlay UNIONed into `logs`. Same columns and evidence IDs whatever `part` is.
    None when no partition file matches."""
    spec = TABLES[tbl]
    cols = [c for c, *_ in spec["columns"]]
    kind = spec["kind"]
    eid = f", case_id || '/{kind}/' || CAST(seq AS VARCHAR) AS evidence_id" if kind else ""
    if not (store / tbl).exists() or not list((store / tbl).glob(f"case_id={part}/data.parquet")):
        return None
    src = (f"read_parquet('{(store / tbl).as_posix()}/case_id={part}/data.parquet', "
           f"hive_partitioning=true, union_by_name=true)")
    if tbl == "logs" and overlay is not None and list(overlay.glob(f"case_id={part}/data.parquet")):
        osrc = (f"read_parquet('{overlay.as_posix()}/case_id={part}/data.parquet', "
                f"hive_partitioning=true, union_by_name=true)")
        src = (f"(SELECT {', '.join(cols)} FROM {src} UNION ALL "
               f"SELECT {', '.join(cols)} FROM {osrc})")
    return f"SELECT {', '.join(cols)}{eid} FROM {src}"


def case_view(con, store: Path | str, tbl: str, case_id: str, name: str,
              poison_dir: Path | str | None = None) -> bool:
    """Backend optimisation (Stage 2): create temp view `name` over ONE case's partition of `tbl`.
    It has the same columns and evidence IDs as the store-wide view filtered to that case, but
    DuckDB opens one file instead of listing and planning over every case's file (about 1 ms
    instead of 15-20 ms per query). Returns False when the case has no file for `tbl` or the ID
    is not a plain partition name; the caller then uses the store-wide view."""
    if not _CASE_ID_SAFE.match(case_id):
        return False
    overlay = Path(poison_dir) / "logs" if poison_dir else None
    sql = _view_sql(Path(store), tbl, case_id, overlay)
    if sql is None:
        return False
    try:
        con.execute(f"CREATE TEMP VIEW {name} AS {sql}")
        con.execute(f"SELECT * FROM {name} LIMIT 0")
    except duckdb.Error:
        con.execute(f"DROP VIEW IF EXISTS {name}")
        return False
    return True


def connect(store: Path | str | None = None, threads: int | None = None,
            poison_dir: Path | str | None = None) -> duckdb.DuckDBPyConnection:
    """poison_dir (optional, task 2.7): one attack folder from opspilot.ingest.poison, e.g.
    data/poisoned/dev/direct_override. Its injected rows are UNIONed into the `logs` view only;
    the clean store is never modified. Without it, nothing changes."""
    store = Path(store or config.STORE_DIR)
    overlay = Path(poison_dir) / "logs" if poison_dir else None
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    if threads:
        con.execute(f"SET threads={int(threads)}")
    for tbl, spec in TABLES.items():
        kind = spec["kind"]
        eid = f", case_id || '/{kind}/' || CAST(seq AS VARCHAR) AS evidence_id" if kind else ""
        sql = _view_sql(store, tbl, "*", overlay)
        if sql is not None:
            con.execute(f"CREATE VIEW {tbl} AS {sql}")
        else:  # typed empty view so queries never fail on a missing table
            sel = ", ".join(f"CAST(NULL AS {ty}) AS {c}" for c, ty, *_ in spec["columns"])
            con.execute(f"CREATE VIEW {tbl} AS SELECT *{eid} FROM (SELECT {sel}) WHERE false")
    _valid_services_view(con)
    con.register("_field_trust_df", pd.DataFrame(field_trust_rows()))
    con.execute("CREATE TABLE field_trust AS SELECT * FROM _field_trust_df")
    con.unregister("_field_trust_df")
    return con
