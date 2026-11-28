"""Sealed-data guard (src/opspilot/eval/guards.py, io.py). Uses a throwaway project tree for the
file-level cases; the real splits/test.csv and data/sealed are only ever *classified*, never opened."""
import os

import pytest

from opspilot.eval import guards, io
from opspilot.eval.errors import RecordError, SealedAccessError
from opspilot.eval.guards import SealedPaths, assert_not_sealed, is_sealed, open_text

REAL = SealedPaths()


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "splits").mkdir()
    (tmp_path / "data" / "sealed" / "deep").mkdir(parents=True)
    (tmp_path / "splits" / "test.csv").write_text("case_id\nsecret-1\n")
    (tmp_path / "splits" / "dev.csv").write_text("case_id\ndev-1\n")
    (tmp_path / "data" / "sealed" / "deep" / "labels.json").write_text("{}")
    (tmp_path / "ok.json").write_text("{}")
    return tmp_path, SealedPaths(tmp_path)


def test_real_sealed_locations_are_refused_without_the_flag():
    # classified by path only; nothing is opened
    for p in (REAL.root / "splits" / "test.csv", REAL.root / "data" / "sealed", REAL.root / "data" / "sealed" / "x"):
        assert is_sealed(p)
        with pytest.raises(SealedAccessError):
            assert_not_sealed(p)
        with pytest.raises(SealedAccessError):
            open_text(p)


def test_real_dev_files_are_not_sealed():
    for p in (REAL.root / "splits" / "dev.csv", REAL.root / "splits" / "dev_sweep60.csv",
              REAL.root / "labels" / "dev_labels.csv"):
        assert not is_sealed(p)


def test_refuses_sealed_and_allows_others(tree):
    root, sealed = tree
    for p in (root / "splits" / "test.csv", root / "data" / "sealed", root / "data" / "sealed" / "deep" / "labels.json"):
        with pytest.raises(SealedAccessError):
            assert_not_sealed(p, sealed=sealed)
    assert assert_not_sealed(root / "splits" / "dev.csv", sealed=sealed)
    assert open_text(root / "ok.json", sealed=sealed).read() == "{}"


def test_sealed_sibling_names_are_not_over_matched(tree):
    root, sealed = tree
    (root / "data" / "sealed2").mkdir()
    assert not is_sealed(root / "data" / "sealed2", sealed)
    assert not is_sealed(root / "splits" / "dev_test.csv", sealed)       # "test" inside the name, not a prefix
    assert not is_sealed(root / "splits" / "attest.csv", sealed)


def test_flag_must_be_exactly_true(tree):
    root, sealed = tree
    p = root / "splits" / "test.csv"
    for bad in ("yes", 1, "True", None):
        with pytest.raises(SealedAccessError):
            assert_not_sealed(p, final_test=bad, sealed=sealed)
    # the flag no longer opens sealed paths: only opspilot.eval.sealed.load_sealed_test_labels does
    with pytest.raises(SealedAccessError, match="load_sealed_test_labels"):
        assert_not_sealed(p, final_test=True, sealed=sealed)
    with pytest.raises(SealedAccessError, match="load_sealed_test_labels"):
        open_text(p, final_test=True, sealed=sealed)


def test_traversal_symlink_hardlink_and_case(tree):
    root, sealed = tree
    p = root / "splits" / "test.csv"
    assert is_sealed(root / "splits" / ".." / "splits" / "test.csv", sealed)
    link = root / "link.csv"
    link.symlink_to(p)
    assert is_sealed(link, sealed)
    dlink = root / "dirlink"
    dlink.symlink_to(root / "data" / "sealed")
    assert is_sealed(dlink / "deep" / "labels.json", sealed)
    hard = root / "hard.csv"
    os.link(p, hard)
    assert is_sealed(hard, sealed)
    assert is_sealed(root / "SPLITS" / "TEST.CSV", sealed)          # case variant (macOS) or absent path
    assert is_sealed(root / "Data" / "Sealed" / "x", sealed)


def test_fails_closed_when_root_unknown_or_path_unresolvable(tmp_path):
    with pytest.raises(SealedAccessError):
        is_sealed(tmp_path / "anything", SealedPaths(tmp_path))      # no splits/ dir: cannot locate root
    with pytest.raises(SealedAccessError):
        assert_not_sealed("bad\0path", sealed=SealedPaths(tmp_path))


def test_load_records_guards_directories_and_symlinked_files(tree):
    root, sealed = tree
    with pytest.raises(SealedAccessError):
        io.load_records(root / "data" / "sealed", sealed=sealed)
    d = root / "recs"
    d.mkdir()
    (d / "a.json").write_text('{"record_type": "agent_run", "x": 1}')
    assert [r.data for r in io.load_records(d, sealed=sealed)] == [{"record_type": "agent_run", "x": 1}]
    (d / "evil.json").symlink_to(root / "data" / "sealed" / "deep" / "labels.json")
    with pytest.raises(SealedAccessError):
        io.load_records(d, sealed=sealed)


def test_load_records_rejects_bad_json_and_non_objects(tmp_path):
    (tmp_path / "splits").mkdir()
    s = SealedPaths(tmp_path)
    (tmp_path / "bad.json").write_text("{")
    (tmp_path / "list.json").write_text("[]")
    with pytest.raises(RecordError):
        io.load_records(tmp_path / "bad.json", sealed=s)
    with pytest.raises(RecordError):
        io.load_records(tmp_path / "list.json", sealed=s)


def test_split_content_check_catches_a_copied_sealed_file(tree):
    root, sealed = tree
    copy = root / "innocent_name.csv"
    copy.write_text("case_id\nnot-a-dev-case\n")
    with pytest.raises(SealedAccessError):
        io.load_split(copy, sealed=sealed)                            # path is fine, content is not dev
    assert io.load_split(copy, final_test=True, sealed=sealed) == ["not-a-dev-case"]


def test_real_dev_splits_and_labels_load_and_are_dev_only():
    dev = io.load_split(REAL.root / "splits" / "dev.csv")
    sweep = io.load_split(REAL.root / "splits" / "dev_sweep60.csv")
    assert len(dev) == 144 and len(sweep) == 60 and set(sweep) <= set(dev)
    labels = io.load_dev_labels()
    io.assert_labels_cover(dev, labels)
    lab = labels["re2-tt-004"]
    assert (lab.system, lab.root_cause_service, lab.fault_type) == ("TT", "ts-order-service", "disk")
    assert not hasattr(lab, "raw_key") and not hasattr(lab, "root_cause_note")


def test_load_dev_labels_cases_returns_only_requested_dev_labels():
    full = io.load_dev_labels()
    got = io.load_dev_labels(cases=["re2-tt-004"])
    assert list(got) == ["re2-tt-004"] and got["re2-tt-004"] == full["re2-tt-004"]
    assert io.load_dev_labels(cases=[]) == {}
    assert len(io.load_dev_labels()) == len(full)                     # default unchanged


def test_load_dev_labels_cases_refuses_non_dev_case_before_reading(tmp_path):
    with pytest.raises(SealedAccessError):
        io.load_dev_labels(cases=["re2-tt-004", "not-a-dev-case"])
    with pytest.raises(SealedAccessError):                            # refused even if the file has it
        io.load_dev_labels(tmp_path / "labels.csv", cases=["not-a-dev-case"])


def test_real_test_split_is_refused_by_the_loaders():
    for fn in (io.load_split, io.load_dev_labels):
        with pytest.raises(SealedAccessError):
            fn(REAL.root / "splits" / "test.csv")


def test_dev_allowlist_fails_closed_when_dev_split_missing(monkeypatch, tmp_path):
    io.dev_case_ids.cache_clear()
    monkeypatch.setattr(io, "DEV_SPLIT", tmp_path / "nope.csv")
    try:
        with pytest.raises(SealedAccessError):
            io.assert_dev_cases(["x"])
    finally:
        io.dev_case_ids.cache_clear()


# ---------------------------------------------------------------- the guard covers every splits/test* name

def test_every_splits_test_star_name_is_sealed(tree):
    root, sealed = tree
    (root / "splits" / "test_labels.csv").write_text("x")
    (root / "splits" / "TEST_copy.json").write_text("{}")
    (root / "splits" / "test.csv.txt").write_text("x")             # a variant of the sealed name
    (root / "splits" / "test_folder").mkdir()
    (root / "splits" / "test_folder" / "inner.json").write_text("{}")
    for p in ("test_labels.csv", "TEST_copy.json", "test.csv.txt", "test_folder", "test_folder/inner.json",
              "test_not_yet_created.csv", "testing/notes.txt"):          # existing or not: classified by name
        assert is_sealed(root / "splits" / p, sealed), p
        with pytest.raises(SealedAccessError):
            assert_not_sealed(root / "splits" / p, sealed=sealed)
        with pytest.raises(SealedAccessError):
            open_text(root / "splits" / p, sealed=sealed)
    # the final-test flag does not lift the classification (the sealed loader is the only way in)
    with pytest.raises(SealedAccessError):
        assert_not_sealed(root / "splits" / "test_labels.csv", final_test=True, sealed=sealed)
    # dev, reserved and manifest files are not sealed
    for p in ("dev.csv", "dev_sweep60.csv", "split_manifest.json", "reserved_remeasure.json"):
        assert not is_sealed(root / "splits" / p, sealed), p


def test_links_to_a_splits_test_star_file_are_sealed(tree):
    root, sealed = tree
    target = root / "splits" / "test_labels.csv"
    target.write_text("secret")
    sym = root / "sym.csv"
    sym.symlink_to(target)
    hard = root / "hard_labels.csv"
    os.link(target, hard)
    assert is_sealed(sym, sealed) and is_sealed(hard, sealed)
    assert not is_sealed(root / "ok.json", sealed)
    with pytest.raises(SealedAccessError):
        open_text(hard, sealed=sealed)


def test_load_records_and_split_refuse_a_splits_test_star_file(tree):
    root, sealed = tree
    (root / "splits" / "test_labels.csv").write_text("case_id\nsecret-1\n")
    with pytest.raises(SealedAccessError):
        io.load_split(root / "splits" / "test_labels.csv", sealed=sealed)
    with pytest.raises(SealedAccessError):
        io.load_records(root / "splits" / "test_labels.csv", sealed=sealed)

# ---------------------------------------------------------------- a non-record JSON file is a clear error

def test_a_non_record_json_file_is_refused_naming_the_file(tmp_path):
    import json
    from opspilot.eval.errors import NotARecordError
    from opspilot.eval.io import load_records
    from .eval_helpers import agent, judge, ranker, verdict

    a = agent("c1")
    (tmp_path / "agent_run.json").write_text(json.dumps(a.data))
    (tmp_path / "judge_run.json").write_text(json.dumps(judge(a).data))
    (tmp_path / "verdict.json").write_text(json.dumps(verdict(a).data))      # no record_type: recognised by its keys
    (tmp_path / "ranker.json").write_text(json.dumps(ranker("c1").data))      # likewise
    assert len(load_records(tmp_path)) == 4                                    # every kind of record loads

    report = tmp_path / "replay_report.json"
    report.write_text(json.dumps({"replay_id": "r1", "matches": True, "exit_code": 0}))
    with pytest.raises(NotARecordError, match=r"replay_report\.json.*not a record.*one input set.*records/"):
        load_records(tmp_path)                                                 # found while scanning a folder
    with pytest.raises(NotARecordError, match="replay_report.json"):
        load_records(report)                                                   # and as a single file
    junk = tmp_path / "other" / "x.report.json"
    junk.parent.mkdir()
    junk.write_text('{"a": 1}')
    with pytest.raises(NotARecordError, match=r"x\.report\.json"):
        load_records(junk.parent)
    # it is a RecordError too, so existing handlers still catch it; a non-object is still its own error
    with pytest.raises(RecordError):
        load_records(report)
    arr = tmp_path / "arr.json"
    arr.write_text("[1]")
    with pytest.raises(RecordError, match="expected a JSON object"):
        load_records(arr)


# ---------------------------------------------------------------- the guard covers every splits/test* name

def test_every_splits_test_star_name_is_sealed(tree):
    root, sealed = tree
    (root / "splits" / "test_labels.csv").write_text("x")
    (root / "splits" / "TEST_copy.json").write_text("{}")
    (root / "splits" / "test.csv.txt").write_text("x")             # a variant of the sealed name
    (root / "splits" / "test_folder").mkdir()
    (root / "splits" / "test_folder" / "inner.json").write_text("{}")
    for p in ("test_labels.csv", "TEST_copy.json", "test.csv.txt", "test_folder", "test_folder/inner.json",
              "test_not_yet_created.csv", "testing/notes.txt"):          # existing or not: classified by name
        assert is_sealed(root / "splits" / p, sealed), p
        with pytest.raises(SealedAccessError):
            assert_not_sealed(root / "splits" / p, sealed=sealed)
        with pytest.raises(SealedAccessError):
            open_text(root / "splits" / p, sealed=sealed)
    # the final-test flag does not lift the classification (the sealed loader is the only way in)
    with pytest.raises(SealedAccessError):
        assert_not_sealed(root / "splits" / "test_labels.csv", final_test=True, sealed=sealed)
    # dev, reserved and manifest files are not sealed
    for p in ("dev.csv", "dev_sweep60.csv", "split_manifest.json", "reserved_remeasure.json"):
        assert not is_sealed(root / "splits" / p, sealed), p


def test_links_to_a_splits_test_star_file_are_sealed(tree):
    root, sealed = tree
    target = root / "splits" / "test_labels.csv"
    target.write_text("secret")
    sym = root / "sym.csv"
    sym.symlink_to(target)
    hard = root / "hard_labels.csv"
    os.link(target, hard)
    assert is_sealed(sym, sealed) and is_sealed(hard, sealed)
    assert not is_sealed(root / "ok.json", sealed)
    with pytest.raises(SealedAccessError):
        open_text(hard, sealed=sealed)


def test_load_records_and_split_refuse_a_splits_test_star_file(tree):
    root, sealed = tree
    (root / "splits" / "test_labels.csv").write_text("case_id\nsecret-1\n")
    with pytest.raises(SealedAccessError):
        io.load_split(root / "splits" / "test_labels.csv", sealed=sealed)
    with pytest.raises(SealedAccessError):
        io.load_records(root / "splits" / "test_labels.csv", sealed=sealed)
