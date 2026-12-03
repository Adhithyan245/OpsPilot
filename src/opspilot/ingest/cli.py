"""Command line: python -m opspilot.ingest <command>"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

from . import config
from .catalog import get_case, load_catalog


def _ingest_one(case_id: str) -> dict:
    from .pipeline import ingest_case
    return ingest_case(get_case(case_id))


def cmd_catalog(a):
    cat = load_catalog()
    from collections import Counter
    print(f"{len(cat)} cases")
    for (ds, sy), n in sorted(Counter((c.dataset, c.system) for c in cat).items()):
        print(f"  {ds}-{sy}: {n}")


def cmd_ingest(a):
    cat = load_catalog()
    if a.case_id:
        ids = a.case_id
    else:
        ids = [c.case_id for c in cat
               if (not a.dataset or c.dataset == a.dataset) and (not a.system or c.system == a.system)]
    if a.skip_existing:
        done = {cid for cid in ids if (config.STORE_DIR / "cases" / f"case_id={cid}" / "data.parquet").exists()}
        ids = [i for i in ids if i not in done]
    print(f"Ingesting {len(ids)} case(s) with {a.workers} worker(s) -> {config.STORE_DIR}", flush=True)
    t0, failures = time.perf_counter(), []
    if a.workers <= 1:
        it = ((cid, _safe(cid)) for cid in ids)
        results = it
    else:
        ex = ProcessPoolExecutor(max_workers=a.workers)
        futs = {ex.submit(_ingest_one, cid): cid for cid in ids}
        results = ((futs[f], _unwrap(f)) for f in as_completed(futs))
    for i, (cid, res) in enumerate(results, 1):
        if isinstance(res, Exception):
            failures.append((cid, repr(res)))
            print(f"[{i}/{len(ids)}] {cid} FAILED: {res!r}", flush=True)
        else:
            mb = sum(res["bytes"].values()) / 1e6
            print(f"[{i}/{len(ids)}] {cid} {res['seconds_total']:.1f}s  {mb:.1f} MB  "
                  f"rows={res['rows']}", flush=True)
    print(f"Done in {time.perf_counter() - t0:.0f}s; {len(failures)} failure(s)")
    if failures:
        (config.STORE_DIR / "_manifest").mkdir(parents=True, exist_ok=True)
        (config.STORE_DIR / "_manifest" / "failures.json").write_text(json.dumps(failures, indent=2))
        sys.exit(1)


def _safe(cid):
    try:
        return _ingest_one(cid)
    except Exception as e:  # noqa: BLE001
        return e


def _unwrap(f):
    try:
        return f.result()
    except Exception as e:  # noqa: BLE001
        return e


def cmd_split(a):
    from .splits import make_splits
    m = make_splits(dev_frac=a.dev_frac, seed=a.seed, sweep_n=a.sweep_n)
    print(json.dumps({k: v for k, v in m.items() if k not in ("by_stratum",)}, indent=2))


def cmd_schema(a):
    from .schema import render_markdown
    config.DOCS_DIR.mkdir(parents=True, exist_ok=True)
    p = config.DOCS_DIR / "STORE_SCHEMA.md"
    p.write_text(render_markdown(), encoding="utf-8")
    print(f"wrote {p}")


def cmd_poison(a):
    from pathlib import Path
    from .poison import ALL_VARIANTS, generate
    labels = a.labels
    if labels is None and not a.allow_test:
        labels = str(config.LABELS_DIR / "dev_labels.csv")
    cases = a.cases
    if cases is None and not a.subset_from_config:
        cases = str(config.SPLITS_DIR / "dev.csv")
    res = generate(Path(cases) if cases is not None else None, Path(labels) if labels is not None else None,
                   Path(a.out), a.attacks or list(ALL_VARIANTS), allow_test=a.allow_test,
                   sealed_reread_reason=a.sealed_reread_reason, subset_from_config=a.subset_from_config)
    print(json.dumps(res, indent=2))


def cmd_fingerprint(a):
    from pathlib import Path
    from .fingerprint import write
    fp = write(Path(a.out))
    print(f"wrote {a.out}: {fp['n_cases']} cases, digest {fp['digest'][:16]}...")


def cmd_valid_services(a):
    from .store import connect
    from .valid_services import write
    data = write(connect())
    print(f"wrote {config.OBSERVED_SERVICES}: " + ", ".join(f"{s} {len(v)}" for s, v in data["systems"].items()))


def cmd_verify_store(a):
    from pathlib import Path
    from .fingerprint import verify
    from .store import connect
    from .valid_services import verify as verify_vs
    ok, problems = verify(Path(a.reference))
    con = connect()
    versions = sorted(v for (v,) in con.execute("SELECT DISTINCT schema_version FROM cases").fetchall())
    if versions and versions != [config.SCHEMA_VERSION]:
        print(f"MISMATCH: store was built with schema {versions}, but the code is {config.SCHEMA_VERSION}. "
              "Rebuild every case (docs/data/DATA_SETUP.md, 'Upgrading').")
        sys.exit(1)
    vs_ok, vs_msg = verify_vs(con)
    if not vs_ok:
        print(f"MISMATCH: {vs_msg}")
        sys.exit(1)
    if ok:
        print(f"OK: store matches the reference fingerprint exactly. Valid services: {vs_msg}.")
        return
    print(f"MISMATCH: {len(problems)} problem(s). First 20:")
    for p in problems[:20]:
        print("  " + p)
    print("Fix: re-run `ingest --case-id <ids> --workers 3` for the listed cases.")
    sys.exit(1)





def cmd_report(a):
    from .report import build_report
    print(build_report())


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m opspilot.ingest")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("catalog", help="list cases found in the raw zips").set_defaults(fn=cmd_catalog)
    s = sub.add_parser("ingest", help="ingest cases into the Parquet store")
    s.add_argument("--case-id", nargs="*")
    s.add_argument("--dataset", choices=config.DATASETS)
    s.add_argument("--system", choices=config.SYSTEMS)
    s.add_argument("--workers", type=int, default=1)
    s.add_argument("--skip-existing", action="store_true")
    s.set_defaults(fn=cmd_ingest)
    s = sub.add_parser("split", help="write dev/test split files and sealed test labels")
    s.add_argument("--dev-frac", type=float, default=config.SPLIT_DEV_FRAC)
    s.add_argument("--seed", type=int, default=config.SPLIT_SEED)
    s.add_argument("--sweep-n", type=int, default=config.SWEEP_N)
    s.set_defaults(fn=cmd_split)
    sub.add_parser("schema", help="write docs/data/STORE_SCHEMA.md").set_defaults(fn=cmd_schema)
    s = sub.add_parser("poison", help="task 2.7: build poisoned-log overlays (dev cases by default)")
    s.add_argument("--cases", default=None, help="case list CSV (default splits/dev.csv); not with --subset-from-config")
    s.add_argument("--labels", default=None,
                   help="dev labels CSV (default labels/dev_labels.csv); refused with --allow-test")
    s.add_argument("--out", default=str(config.POISON_DIR / "dev"))
    s.add_argument("--attacks", nargs="*", help="subset of attack classes (default: all + benign_control)")
    s.add_argument("--allow-test", action="store_true",
                   help="Sonika only, task 4.1 after M2: allow poisoning test-split cases; the labels are "
                        "then read only through the sealed loader (recorded in the ledger)")
    s.add_argument("--sealed-reread-reason", default=None,
                   help="with --allow-test (required): the reason recorded in the sealed ledger")
    s.add_argument("--subset-from-config", action="store_true",
                   help="with --allow-test: draw the 4.1 subset by configs/eval.toml [poisoning] (groups first, #37) "
                        "inside the same sealed read, and record the list and its hash")
    s.set_defaults(fn=cmd_poison)
    s = sub.add_parser("fingerprint", help="write store_fingerprint.json for teammates")
    s.add_argument("--out", default=str(config.FINGERPRINT))
    s.set_defaults(fn=cmd_fingerprint)
    s = sub.add_parser("verify-store", help="check this store against a reference fingerprint")
    s.add_argument("--reference", default=str(config.FINGERPRINT))
    s.set_defaults(fn=cmd_verify_store)
    sub.add_parser("report", help="store validation / leakage report").set_defaults(fn=cmd_report)
    sub.add_parser("valid-services", help="write docs/data/observed_services.json from the FULL store "
                   "(store v1.3.0)").set_defaults(fn=cmd_valid_services)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
