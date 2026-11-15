"""load_reserved_case_ids (decision D6): fails closed. Synthetic files in tmp_path; the real
splits/reserved_remeasure.json is not created or read by these tests."""
import hashlib
import json

import pytest

from opspilot.eval import io, reserved
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import ConfigUnsetError, RecordError, ReservedFileError, SealedAccessError
from opspilot.eval.reserved import load_pilot_case_ids, load_reserved_case_ids


@pytest.fixture(autouse=True)
def dev(monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset({"c1", "c2", "c3"}))


def cfg(sha=None):
    return EvalConfig({"reserved": {"sha256": sha}} if sha else {}, "test-config")


def write(tmp_path, ids, raw=None):
    p = tmp_path / "reserved_remeasure.json"
    p.write_bytes(raw if raw is not None else json.dumps(ids).encode())
    return p, hashlib.sha256(p.read_bytes()).hexdigest()


def test_loads_when_the_hash_matches(tmp_path):
    p, sha = write(tmp_path, ["c1", "c3"])
    assert load_reserved_case_ids(cfg(sha), p) == frozenset({"c1", "c3"})


def test_a_missing_file_fails_closed(tmp_path):
    with pytest.raises(ReservedFileError, match="does not exist.*fail closed"):
        load_reserved_case_ids(cfg("a" * 64), tmp_path / "nope.json")


def test_the_default_file_is_not_there_yet(monkeypatch, tmp_path):
    # D6 is not signed off and nothing creates the file: the default path raises rather than returning an empty set
    monkeypatch.setattr(reserved, "RESERVED_FILE", tmp_path / "splits" / "reserved_remeasure.json")
    with pytest.raises(ReservedFileError, match="not drawn or not signed off"):
        load_reserved_case_ids(cfg("a" * 64))


def test_an_unset_recorded_hash_fails_when_the_file_exists(tmp_path):
    p, _ = write(tmp_path, ["c1"])
    with pytest.raises(ConfigUnsetError, match=r"reserved\.sha256"):
        load_reserved_case_ids(cfg(), p)


def test_a_changed_file_fails_the_hash_check(tmp_path):
    p, sha = write(tmp_path, ["c1"])
    p.write_text(json.dumps(["c1", "c2"]))                       # edited after the hash was recorded
    with pytest.raises(ReservedFileError, match="SHA-256"):
        load_reserved_case_ids(cfg(sha), p)
    with pytest.raises(ReservedFileError, match="64 lowercase hex"):
        load_reserved_case_ids(cfg("not-a-hash"), p)


@pytest.mark.parametrize("raw", [b'{"ids": ["c1"]}', b'["c1", "c1"]', b'["c1", ""]', b'[1]', b"not json"])
def test_bad_content_is_an_error(tmp_path, raw):
    p, sha = write(tmp_path, None, raw=raw)
    with pytest.raises(RecordError):
        load_reserved_case_ids(cfg(sha), p)


def test_only_dev_cases_may_be_reserved(tmp_path):
    p, sha = write(tmp_path, ["c1", "zz"])
    with pytest.raises(SealedAccessError, match="not in the dev split"):
        load_reserved_case_ids(cfg(sha), p)


# ---------------------------------------------------------------- the pilot list: the same fail-closed rules

def pcfg(sha=None):
    return EvalConfig({"pilot": {"sha256": sha}} if sha else {}, "test-config")


def test_pilot_loads_when_the_hash_matches(tmp_path):
    p, sha = write(tmp_path, ["c1", "c2"])
    assert load_pilot_case_ids(pcfg(sha), p) == frozenset({"c1", "c2"})


def test_pilot_checks_its_own_key_not_the_reserved_one(tmp_path):
    p, sha = write(tmp_path, ["c1"])
    with pytest.raises(ConfigUnsetError, match=r"pilot\.sha256"):
        load_pilot_case_ids(cfg(sha), p)                         # only reserved.sha256 is set


def test_pilot_missing_file_and_default_path_fail_closed(monkeypatch, tmp_path):
    with pytest.raises(ReservedFileError, match="does not exist.*fail closed"):
        load_pilot_case_ids(pcfg("a" * 64), tmp_path / "nope.json")
    monkeypatch.setattr(reserved, "PILOT_FILE", tmp_path / "splits" / "pilot_cases.json")
    with pytest.raises(ReservedFileError, match="pilot list is not drawn"):
        load_pilot_case_ids(pcfg("a" * 64))


def test_pilot_unset_or_malformed_hash_fails(tmp_path):
    p, _ = write(tmp_path, ["c1"])
    with pytest.raises(ConfigUnsetError, match=r"pilot\.sha256"):
        load_pilot_case_ids(pcfg(), p)
    with pytest.raises(ReservedFileError, match="64 lowercase hex"):
        load_pilot_case_ids(pcfg("not-a-hash"), p)


def test_pilot_changed_file_fails_the_hash_check(tmp_path):
    p, sha = write(tmp_path, ["c1"])
    p.write_text(json.dumps(["c1", "c2"]))
    with pytest.raises(ReservedFileError, match="SHA-256"):
        load_pilot_case_ids(pcfg(sha), p)


def test_pilot_bad_content_and_non_dev_ids_are_errors(tmp_path):
    p, sha = write(tmp_path, None, raw=b'["c1", "c1"]')
    with pytest.raises(RecordError):
        load_pilot_case_ids(pcfg(sha), p)
    p, sha = write(tmp_path, ["c1", "zz"])
    with pytest.raises(SealedAccessError, match="not in the dev split"):
        load_pilot_case_ids(pcfg(sha), p)
