"""Store-derived valid services (metrics.md §2, D-7). Uses a tiny synthetic store written to tmp_path:
placeholder case IDs and service names, nothing from RCAEval."""
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from opspilot.eval import io, ranker
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import (ConfigUnsetError, JoinError, RecordError, SealedAccessError,
                                  StoreVersionError)
from opspilot.eval.io import Label
from opspilot.eval.services import assert_labels_valid, derive_valid_services, valid_services_by_case
from opspilot.ingest.schema import TABLES
from opspilot.ingest.store import connect

_ARROW = {"VARCHAR": pa.string(), "VARCHAR[]": pa.list_(pa.string()), "BOOLEAN": pa.bool_(),
          "BIGINT": pa.int64(), "INTEGER": pa.int32(), "DOUBLE": pa.float64(),
          "TIMESTAMPTZ": pa.timestamp("us", tz="UTC")}

CONFIG = EvalConfig({"store": {"schema_version": "1.1.0"},
                     "valid_services": {"exclude": {"RE2": ["loadgenerator"], "RE3": []}}}, "test-config")


def write(store: Path, table: str, case_id: str, rows: list[dict]):
    """One partition file of `table`; columns not given are NULL; case_id comes from the path."""
    cols = [(n, t) for n, t, *_ in TABLES[table]["columns"] if n != "case_id"]
    arrays = {n: pa.array([r.get(n) for r in rows], type=_ARROW[t]) for n, t in cols}
    d = store / table / f"case_id={case_id}"
    d.mkdir(parents=True)
    pq.write_table(pa.table(arrays), d / "data.parquet")


def case_row(dataset, services, version="1.1.0"):
    return {"dataset": dataset, "system": "OB", "schema_version": version, "services": services}


@pytest.fixture
def dev(monkeypatch):
    """Synthetic IDs are the 'dev split' for these tests."""
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset({"c1", "c2", "c3"}))


def store_with(tmp_path, cases, network=()):
    for cid, row in cases.items():
        write(tmp_path, "cases", cid, [row])
    for cid, entity in network:
        write(tmp_path, "metrics", cid, [{"seq": 1, "entity": entity, "entity_type": "network_group"}])
    return connect(tmp_path)


def test_derive_is_a_set_difference():
    assert derive_valid_services(["a", "b", "x"], ["x", "not-there"]) == frozenset({"a", "b"})


def test_valid_services_come_from_the_store_minus_the_config_list(tmp_path, dev):
    con = store_with(tmp_path, {
        # RE2: loadgenerator is still in cases.services and is excluded by D-7; frontend-external is
        # not on the list (D-7 open for it) so it stays.
        "c1": case_row("RE2", ["a", "b", "loadgenerator", "frontend-external"]),
        "c2": case_row("RE3", ["a", "b", "c"])},
        network=[("c1", "ts"), ("c2", "front")])   # network_group entities are not in services: fine
    out = valid_services_by_case(["c1", "c2"], config=CONFIG, con=con)
    assert out == {"c1": frozenset({"a", "b", "frontend-external"}), "c2": frozenset({"a", "b", "c"})}


def test_old_hard_coded_list_is_gone():
    assert not hasattr(ranker, "NON_SERVICE_ENTITIES") and not hasattr(ranker, "valid_services")


def test_a_network_group_entity_listed_as_a_service_stops_the_harness(tmp_path, dev):
    con = store_with(tmp_path, {"c1": case_row("RE2", ["a", "ts"])}, network=[("c1", "ts")])
    with pytest.raises(StoreVersionError, match="c1.*'ts'.*network_group"):
        valid_services_by_case(["c1"], config=CONFIG, con=con)


def test_wrong_store_version_stops_the_harness(tmp_path, dev):
    con = store_with(tmp_path, {"c1": case_row("RE2", ["a"], version="1.0.0")})
    with pytest.raises(StoreVersionError, match="'1.0.0'.*'1.1.0'"):
        valid_services_by_case(["c1"], config=CONFIG, con=con)


def test_case_missing_from_the_store_is_a_join_error(tmp_path, dev):
    con = store_with(tmp_path, {"c1": case_row("RE2", ["a"])})
    with pytest.raises(JoinError, match="not in the store"):
        valid_services_by_case(["c1", "c2"], config=CONFIG, con=con)


def test_unset_exclusion_for_a_dataset_fails_clearly(tmp_path, dev):
    con = store_with(tmp_path, {"c1": case_row("RE2", ["a"])})
    cfg = EvalConfig({"store": {"schema_version": "1.1.0"}, "valid_services": {"exclude": {"RE3": []}}})
    with pytest.raises(ConfigUnsetError, match=r"valid_services\.exclude\.RE2"):
        valid_services_by_case(["c1"], config=cfg, con=con)


def test_only_dev_cases_may_be_read_and_duplicates_are_refused(tmp_path, dev):
    con = store_with(tmp_path, {"c1": case_row("RE2", ["a"])})
    with pytest.raises(SealedAccessError, match="not in the dev split"):
        valid_services_by_case(["c1", "zz"], config=CONFIG, con=con)
    with pytest.raises(RecordError, match="duplicate case_id"):
        valid_services_by_case(["c1", "c1"], config=CONFIG, con=con)


def test_labels_must_be_valid_services():
    valid = {"c1": frozenset({"a", "b"}), "c2": frozenset({"a"})}
    ok = {"c1": Label("c1", "RE2", "OB", "a", "cpu"), "c2": Label("c2", "RE2", "OB", "a", "cpu")}
    assert_labels_valid(ok, valid)
    bad = dict(ok, c2=Label("c2", "RE2", "OB", "loadgenerator", "cpu"))
    with pytest.raises(JoinError, match=r"c2.*loadgenerator"):
        assert_labels_valid(bad, valid)
