"""Validation + leakage report for the ingested store -> docs/INGESTION_REPORT.md"""
from __future__ import annotations

import json
import re
import time

import pandas as pd

from . import config
from .catalog import load_catalog
from .schema import TABLES
from .store import connect


def _md(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for r in df.itertuples(index=False):
        out.append("| " + " | ".join("" if pd.isna(v) else (f"{v:,.2f}" if isinstance(v, float) else str(v))
                                     for v in r) + " |")
    return "\n".join(out)


def build_report() -> str:
    con = connect()
    cat = load_catalog()
    checks: list[tuple[str, bool, str]] = []

    stored = set(con.execute("SELECT case_id FROM cases").df().case_id)
    expected = {c.case_id for c in cat}
    checks.append(("All catalogued cases ingested", stored == expected,
                   f"{len(stored)}/{len(expected)} (missing: {sorted(expected - stored)[:5]})"))

    cov = con.execute("""SELECT dataset, system, count(*) AS cases, sum(has_metrics::INT) AS metrics,
                     sum(has_logs::INT) AS logs, sum(has_traces::INT) AS traces
                     FROM cases GROUP BY ALL ORDER BY ALL""").df()

    bad_time = con.execute("""SELECT count(*) FROM cases WHERE NOT (data_start < alert_ts AND alert_ts < data_end
                          AND baseline_start < baseline_end)""").fetchone()[0]
    checks.append(("alert_ts inside data window; baseline window non-empty", bad_time == 0,
                   f"{bad_time} bad case(s)"))

    for tbl, spec in TABLES.items():
        if not spec["kind"] or tbl in ("changes",):
            continue
        # seq is assigned 0..n-1 per case, so uniqueness <=> count = max+1 and min = 0.
        dup = con.execute(f"""SELECT count(*) FROM (SELECT count(*) n, min(seq) mn, max(seq) mx
                              FROM {tbl} GROUP BY case_id) WHERE n <> mx + 1 OR mn <> 0""").fetchone()[0]
        checks.append((f"Evidence IDs unique in `{tbl}`", dup == 0, f"{dup} case(s) with gaps/duplicates"))

    label_cols = {"root_cause_service", "fault_type", "fault_label", "raw_key", "root_cause_note"}
    leaked_cols = [(t, c) for t, s in TABLES.items() for c, *_ in s["columns"] if c in label_cols]
    checks.append(("No label columns in any store table", not leaked_cols, str(leaked_cols)))

    names = {p.name for p in config.STORE_DIR.rglob("*") if p.is_file()}
    bad_files = names & {"root_cause.txt", "metrics_postprocess.log"}
    checks.append(("Leaky raw files not copied into store", not bad_files, str(bad_files)))

    # Label-free check (CLAUDE.md rule 7.1: never read test labels): every case ID has the
    # opaque form <dataset>-<system>-NNN, so it cannot contain a service or fault name.
    bad_ids = sorted(c for c in stored if not re.fullmatch(r"re[23]-(ob|ss|tt)-\d{3}", c))
    checks.append(("Case IDs are opaque (<dataset>-<system>-NNN)", not bad_ids, str(bad_ids[:3])))

    # Uses DEV labels only. Test labels are sealed and never read here.
    dev_labels = pd.read_csv(config.LABELS_DIR / "dev_labels.csv")
    svc = con.execute("SELECT case_id, services FROM cases").df().set_index("case_id")
    missing_rc = [cid for cid, rc in zip(dev_labels.case_id, dev_labels.root_cause_service)
                  if cid not in svc.index or rc not in list(svc.at[cid, "services"])]
    checks.append(("Root-cause service is observable in each DEV case (appears in some source)",
                   not missing_rc, f"{len(missing_rc)}/{len(dev_labels)} not observed: {missing_rc[:5]}"))

    # Store v1.1.0: network-only pseudo-entities are never listed as services.
    ng_in_svc = con.execute("""SELECT count(*) FROM (SELECT DISTINCT case_id, entity FROM metrics
                               WHERE entity_type = 'network_group') m JOIN cases c USING (case_id)
                               WHERE list_contains(c.services, m.entity)""").fetchone()[0]
    checks.append(("No `network_group` entity listed in `cases.services`", ng_in_svc == 0, f"{ng_in_svc} found"))
    flag_bad = con.execute("""SELECT count(*) FROM cases c
        WHERE has_log_series <> EXISTS (SELECT 1 FROM log_template_counts g WHERE g.case_id = c.case_id)
           OR has_trace_series <> EXISTS (SELECT 1 FROM trace_op_series o WHERE o.case_id = c.case_id)""").fetchone()[0]
    checks.append(("`has_log_series` / `has_trace_series` match the series tables", flag_bad == 0, f"{flag_bad} case(s)"))

    # Store v1.3.0: valid_services view.
    from .valid_services import verify as verify_vs
    vs_ok, vs_msg = verify_vs(con)
    checks.append(("`observed_services.json` matches the store", vs_ok, vs_msg))
    not_sub = con.execute("""SELECT count(*) FROM valid_services v JOIN cases c USING (case_id)
                             WHERE NOT list_contains(c.services, v.service)""").fetchone()[0]
    checks.append(("`valid_services` is a subset of `cases.services`", not_sub == 0, f"{not_sub} row(s)"))
    vs = con.execute("SELECT case_id, service FROM valid_services").df()
    vs_set = set(zip(vs.case_id, vs.service))
    missing_vs = [cid for cid, rc in zip(dev_labels.case_id, dev_labels.root_cause_service) if (cid, rc) not in vs_set]
    checks.append(("Root-cause service is in `valid_services` for each DEV case", not missing_vs,
                   f"{len(missing_vs)}/{len(dev_labels)} missing: {missing_vs[:5]}"))

    tz = con.execute("SELECT typeof(ts) FROM metrics LIMIT 1").fetchone()[0]
    checks.append(("Timestamps are TIMESTAMPTZ (UTC)", tz == "TIMESTAMP WITH TIME ZONE", tz))

    # --- timing / size
    log = [json.loads(l) for l in (config.STORE_DIR / "_manifest" / "ingest_log.jsonl").read_text(encoding="utf-8").splitlines()]
    lg = pd.DataFrame(log).drop_duplicates("case_id", keep="last")
    lg["stored_mb"] = lg["bytes"].map(lambda b: sum(b.values()) / 1e6)
    lg["raw_mb"] = lg["raw_bytes"] / 1e6
    timing = (lg.groupby(["dataset", "system"])
              .agg(cases=("case_id", "size"), sec_mean=("seconds_total", "mean"),
                   sec_max=("seconds_total", "max"), raw_mb=("raw_mb", "sum"), stored_mb=("stored_mb", "sum"))
              .reset_index())
    tot = lg[["seconds_total", "raw_mb", "stored_mb"]].sum()
    stage0 = lg[lg.case_id == "re2-tt-001"].iloc[0] if (lg.case_id == "re2-tt-001").any() else None

    rows = con.execute("""SELECT 'metrics' t, count(*) n FROM metrics UNION ALL SELECT 'simple_metrics', count(*) FROM simple_metrics
        UNION ALL SELECT 'logs', count(*) FROM logs UNION ALL SELECT 'spans', count(*) FROM spans
        UNION ALL SELECT 'call_graph', count(*) FROM call_graph UNION ALL SELECT 'hosts', count(*) FROM hosts
        UNION ALL SELECT 'baselines', count(*) FROM baselines
        UNION ALL SELECT 'log_template_counts', count(*) FROM log_template_counts
        UNION ALL SELECT 'trace_op_series', count(*) FROM trace_op_series""").df()

    # --- tool latency on a few cases
    from opspilot.tools.backend import EvidenceTools
    t = EvidenceTools(run_id="report-latency-bench", log_calls=False)
    lat = []
    dev_ids = sorted(pd.read_csv(config.SPLITS_DIR / "dev.csv").case_id)   # dev cases only (rule 7.1)
    for cid in dev_ids[::25][:6]:
        sym = t.get_alert(cid)["alert"]["symptom_service"]
        some = con.execute("SELECT entity FROM metrics WHERE case_id=? AND entity_type='service' AND metric LIKE '%cpu-usage%' LIMIT 1", [cid]).fetchone()[0]
        for name, fn in [("query_metrics", lambda: t.query_metrics(cid, some, "%cpu%")),
                         ("search_logs", lambda: t.search_logs(cid, "error", limit=50)),
                         ("search_logs(grouped)", lambda: t.search_logs(cid, group_by_template=True)),
                         ("get_trace_path", lambda: t.get_trace_path(cid, sym, some)),
                         ("get_evidence(3)", lambda: t.get_evidence([f"{cid}/M/0", f"{cid}/L/0", f"{cid}/E/0"]))]:
            s = time.perf_counter(); fn(); lat.append((name, (time.perf_counter() - s) * 1000))
    latdf = (pd.DataFrame(lat, columns=["tool", "ms"]).groupby("tool")["ms"]
             .agg(["median", "max"]).reset_index())

    ok = all(c[1] for c in checks)
    md = [f"# Ingestion report (schema v{config.SCHEMA_VERSION})", "",
          f"**Overall: {'PASS' if ok else 'ISSUES FOUND'}.** This file is generated by `python -m opspilot.ingest report`.", ""]
    if stage0 is not None:
        md += ["## Stage 0: one Train Ticket RE2 case, end-to-end", "",
               f"Case `re2-tt-001` went from the raw zip to the store in **{stage0.seconds_total:.1f} s** in this "
               f"build (3 workers in parallel, so slower than the 8.2 s measured alone for task 0.3): "
               f"{stage0.raw_mb:.0f} MB of raw CSV became {stage0.stored_mb:.1f} MB of Parquet.", "",
               "| Step | Seconds |", "|---|---|"]
        md += [f"| {k} | {v:.2f} |" for k, v in stage0.seconds_by_step.items()] + [""]
    md += ["## Checks", "", "| Check | Result | Detail |", "|---|---|---|"]
    md += [f"| {n} | {'PASS' if p else '**FAIL**'} | {d} |" for n, p, d in checks]
    md += ["", "## Coverage", "", _md(cov), "",
           "## Ingestion time and size", "", _md(timing), "",
           f"Totals: {len(lg)} cases. Sum of per-case time is {tot.seconds_total / 60:.1f} min (run with 3 workers in parallel). "
           f"{tot.raw_mb / 1e3:.1f} GB of raw CSV became {tot.stored_mb / 1e3:.2f} GB of Parquet.", "",
           "## Row counts", "", _md(rows), "",
           "## Tool backend latency (ms; warm DuckDB, sample of dev cases)", "", _md(latdf), ""]
    text = "\n".join(md)
    config.DOCS_DIR.mkdir(exist_ok=True)
    (config.DOCS_DIR / "INGESTION_REPORT.md").write_text(text, encoding="utf-8")
    return text
