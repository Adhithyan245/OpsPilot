"""Store build, fingerprint, report and CLI tests (task 5.1). Run: pytest -q tests/test_ingest_build.py

Each test rebuilds real RCAEval dev cases from the raw zips into a temporary store and checks the result
against the committed reference fingerprint (docs/data/store_fingerprint.json), so a build that drifts
from the reference fails here, not only in `verify-store`. Real data only (CLAUDE.md rule 4, D1): no
stand-in data is generated. Dev cases only (rule 7.1). Skipped when the zips or the store are absent
(e.g. in CI), like the store-backed tests in test_ingest.py.
"""
import copy
import json

import pandas as pd
import pytest

from opspilot.ingest import cli, config, fingerprint, report, valid_services
from opspilot.ingest.catalog import get_case, load_catalog
from opspilot.ingest.pipeline import ingest_case
from opspilot.ingest.schema import TABLES
from opspilot.ingest.store import connect

HAVE_RAW = any(config.RAW_DIR.glob("RE*-*.zip"))
HAVE_STORE = (config.STORE_DIR / "cases").exists()
pytestmark = pytest.mark.skipif(not (HAVE_RAW and HAVE_STORE), reason="needs the RCAEval zips and the built store")

REFERENCE = json.loads(config.FINGERPRINT.read_text()) if config.FINGERPRINT.exists() else {"tables": {}}


def _dev_cases() -> list[str]:
    """One dev case per (dataset, system) that is in the reference fingerprint, so every ingest branch
    (Train Ticket spans, Online Boutique, Sock Shop; RE2 and RE3 layouts) is exercised."""
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv")
    ref_cases = set(REFERENCE["tables"].get("cases", {}))
    dev = dev[dev.case_id.isin(ref_cases)]
    return sorted(dev.groupby(["dataset", "system"]).case_id.min())


CASES = _dev_cases()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A temporary store holding the dev cases, rebuilt from the zips. Returns (store, manifests)."""
    store = tmp_path_factory.mktemp("store")
    manifests = {cid: ingest_case(get_case(cid), store=store) for cid in CASES}
    return store, manifests


def _ref_case(cid: str) -> dict:
    return {t: cases[cid] for t, cases in REFERENCE["tables"].items() if cid in cases}


def test_cases_cover_every_dataset_and_system():
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv").set_index("case_id")
    assert {(dev.loc[c, "dataset"], dev.loc[c, "system"]) for c in CASES} == \
        {(d, s) for d in config.DATASETS for s in config.SYSTEMS} & set(zip(dev.dataset, dev.system))


def test_rebuild_matches_reference_fingerprint(built):
    store, _ = built
    mine = fingerprint.compute(store)
    assert mine["n_cases"] == len(CASES)
    for cid in CASES:
        got = {t: cases[cid] for t, cases in mine["tables"].items() if cid in cases}
        assert got == _ref_case(cid), cid


def test_manifest_and_ingest_log(built):
    store, manifests = built
    for cid, m in manifests.items():
        assert m["case_id"] == cid and m["schema_version"] == config.SCHEMA_VERSION
        assert m["raw_bytes"] > 0 and set(m["rows"]) <= set(TABLES)
        assert {t: n for t, n in m["rows"].items() if n} == {t: e["rows"] for t, e in _ref_case(cid).items() if e["rows"]}
        assert all(v >= 0 for v in m["seconds_by_step"].values())
    log = [json.loads(line) for line in (store / "_manifest" / "ingest_log.jsonl").read_text().splitlines()]
    assert [r["case_id"] for r in log] == CASES


def test_reingest_replaces_partitions_and_is_deterministic(tmp_path):
    cid = CASES[0]
    other = tmp_path / "store2"
    ingest_case(get_case(cid), store=other)
    ingest_case(get_case(cid), store=other)          # second build over the first: no duplicate rows
    a = {t: c[cid] for t, c in fingerprint.compute(other)["tables"].items() if cid in c}
    assert a == _ref_case(cid)
    for t in a:
        assert len(list((other / t / f"case_id={cid}").glob("*.parquet"))) == 1


def test_no_label_files_or_columns_in_built_store(built):
    store, _ = built
    names = {p.name for p in store.rglob("*") if p.is_file()}
    assert not names & {"root_cause.txt", "metrics_postprocess.log", "inject_time.txt"}
    label_cols = {"root_cause_service", "fault_type", "fault_label", "raw_key", "root_cause_note"}
    for t in TABLES:
        for f in (store / t).glob("case_id=*/data.parquet"):
            assert not set(pd.read_parquet(f).columns) & label_cols, (t, f)


def test_fingerprint_write_and_verify_roundtrip(built, tmp_path):
    store, _ = built
    out = tmp_path / "fp.json"
    fp = fingerprint.write(out, store=store)
    assert json.loads(out.read_text())["digest"] == fp["digest"]
    assert fingerprint.verify(out, store=store) == (True, [])


def test_fingerprint_verify_reports_each_problem(built, tmp_path):
    store, _ = built
    fp = fingerprint.compute(store)
    cid = CASES[0]
    bad = copy.deepcopy(fp)
    bad["digest"] = "0" * 64
    bad["tables"]["cases"][cid]["rows"] += 1                  # a changed case
    bad["tables"]["cases"]["re2-zz-999"] = {"rows": 1}        # a case this store lacks
    del bad["tables"]["alerts"][CASES[-1]]                    # a case the reference lacks
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad))
    ok, problems = fingerprint.verify(path, store=store)
    assert not ok
    assert any(p.startswith(f"cases/{cid}: expected") for p in problems)
    assert "cases/re2-zz-999: missing" in problems
    assert f"alerts/{CASES[-1]}: extra case not in reference" in problems


def test_full_store_matches_reference():
    assert fingerprint.verify(config.FINGERPRINT) == (True, [])


def test_valid_services_match_committed_file():
    con = connect()
    ok, msg = valid_services.verify(con)
    assert ok, msg
    assert valid_services.compute(con) == valid_services.load()


def test_report_passes_on_the_full_store():
    md = report.build_report()
    assert "**Overall: PASS.**" in md
    assert "| FAIL |" not in md


def test_cli_catalog_and_verify_store(capsys):
    cli.main(["catalog"])
    assert capsys.readouterr().out.startswith(f"{len(load_catalog())} cases")
    cli.main(["verify-store"])
    assert capsys.readouterr().out.startswith("OK: store matches the reference fingerprint exactly.")


def test_cli_verify_store_fails_on_mismatch(tmp_path, capsys):
    bad = copy.deepcopy(REFERENCE)
    bad["digest"] = "0" * 64
    cid = CASES[0]
    bad["tables"]["cases"][cid]["rows"] += 1
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(SystemExit) as e:
        cli.main(["verify-store", "--reference", str(path)])
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert out.startswith("MISMATCH: 1 problem(s).") and f"cases/{cid}" in out


def test_cli_fingerprint_writes_file(tmp_path, capsys):
    out = tmp_path / "fp.json"
    cli.main(["fingerprint", "--out", str(out)])
    assert json.loads(out.read_text())["digest"] == REFERENCE["digest"]
    assert "360 cases" in capsys.readouterr().out or str(len(REFERENCE["tables"]["cases"])) in out.read_text()


def test_cli_ingest_one_case_and_skip_existing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "STORE_DIR", tmp_path)
    cid = CASES[0]
    cli.main(["ingest", "--case-id", cid])
    first = capsys.readouterr().out
    assert f"Ingesting 1 case(s) with 1 worker(s) -> {tmp_path}" in first and "0 failure(s)" in first
    assert (tmp_path / "cases" / f"case_id={cid}" / "data.parquet").exists()
    cli.main(["ingest", "--case-id", cid, "--skip-existing"])
    assert "Ingesting 0 case(s)" in capsys.readouterr().out


def test_cli_ingest_records_failures(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "STORE_DIR", tmp_path)
    with pytest.raises(SystemExit) as e:
        cli.main(["ingest", "--case-id", "re2-zz-999"])
    assert e.value.code == 1
    failures = json.loads((tmp_path / "_manifest" / "failures.json").read_text())
    assert failures[0][0] == "re2-zz-999" and "KeyError" in failures[0][1]
