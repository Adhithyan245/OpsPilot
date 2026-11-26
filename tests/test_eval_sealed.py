"""Sealed loader, run-once ledger and M2 freeze check (src/opspilot/eval/sealed.py).

Fake labels and manifests in temporary folders only; the real sealed files are never opened."""
import hashlib
import json

import pytest

from opspilot.eval import io, sealed
from opspilot.eval.errors import SealedAccessError

HEADER = "case_id,dataset,system,root_cause_service,fault_type\n"
DEV = HEADER + "d1,RE2,OB,svc-a,cpu\nd2,RE2,OB,svc-a,cpu\n"
TEST = HEADER + "t1,RE2,OB,svc-b,mem\nt2,RE2,TT,svc-c,disk\n"
CFG = {k: k[0] * 64 for k in sealed.REQUIRED_CONFIGS}


def _make(tmp_path, test_csv=TEST, dev_csv=DEV, manifest_hash=None, n_test=2):
    labels = tmp_path / "sealed" / "test_labels.csv"
    labels.parent.mkdir(parents=True, exist_ok=True)
    labels.write_text(test_csv, newline="")
    dev = tmp_path / "dev_labels.csv"
    dev.write_text(dev_csv, newline="")
    h = manifest_hash or hashlib.sha256(labels.read_bytes()).hexdigest()
    man = tmp_path / "manifest.json"
    man.write_text(json.dumps({"sealed_test_labels_sha256": h, "n_test": n_test,
                               "group_key": ["dataset", "system", "root_cause_service", "fault_type"]}))
    return dict(labels_path=labels, manifest_path=man, dev_labels_path=dev,
                ledger_path=tmp_path / "ledger" / "sealed_ledger.json", commit="abc123")


def _load(paths, live=CFG, frozen=CFG, **kw):
    return io.load_dev_labels(final_test=True, frozen_config_hashes=frozen, live_config_hashes=live, **paths, **kw)


def test_correct_hash_passes_and_ledger_records_the_read(tmp_path):
    paths = _make(tmp_path)
    labels = _load(paths)
    assert set(labels) == {"t1", "t2"} and labels["t1"].root_cause_service == "svc-b"
    (entry,) = json.loads(paths["ledger_path"].read_text())["reads"]
    assert entry["harness_commit"] == "abc123" and entry["config_hashes"] == CFG
    assert entry["labels_sha256"] == hashlib.sha256(paths["labels_path"].read_bytes()).hexdigest()
    assert entry["timestamp_utc"] and entry["reread_reason"] is None


def test_requires_the_final_test_flag(tmp_path):
    paths = _make(tmp_path)
    for flag in (False, "yes", 1):
        with pytest.raises(SealedAccessError):
            sealed.load_sealed_test_labels(final_test=flag, frozen_config_hashes=CFG, live_config_hashes=CFG, **paths)
    assert not paths["ledger_path"].exists()


def test_wrong_hash_refuses_and_nothing_is_recorded_or_parsed(tmp_path, monkeypatch):
    paths = _make(tmp_path, manifest_hash="0" * 64)
    parsed = []
    monkeypatch.setattr(io, "_read_labels", lambda *a, **k: parsed.append(1))
    with pytest.raises(sealed.HashMismatchError):
        _load(paths)
    assert not parsed and not paths["ledger_path"].exists()


def test_a_changed_labels_file_refuses(tmp_path):
    paths = _make(tmp_path)
    paths["labels_path"].write_text(TEST + "t3,RE2,SS,svc-z,net\n")
    with pytest.raises(sealed.HashMismatchError):
        _load(paths)


def test_dev_test_case_overlap_refuses(tmp_path):
    paths = _make(tmp_path, dev_csv=DEV + "t1,RE2,OB,svc-q,io\n")
    with pytest.raises(sealed.SplitOverlapError, match="case"):
        _load(paths)
    assert not paths["ledger_path"].exists()


def test_dev_test_group_overlap_refuses(tmp_path):
    paths = _make(tmp_path, test_csv=TEST + "t3,RE2,OB,svc-a,cpu\n", n_test=3)    # same group as d1, new case id
    with pytest.raises(sealed.SplitOverlapError, match="group"):
        _load(paths)
    assert not paths["ledger_path"].exists()


def test_second_read_refuses_unless_a_reason_is_given(tmp_path):
    paths = _make(tmp_path)
    _load(paths)
    with pytest.raises(sealed.AlreadyReadError):
        _load(paths)
    with pytest.raises(sealed.AlreadyReadError):
        _load(paths, allow_reread_reason="  ")
    _load(paths, allow_reread_reason="re-render the same frozen results")
    reads = json.loads(paths["ledger_path"].read_text())["reads"]
    assert len(reads) == 2 and reads[1]["reread_reason"] == "re-render the same frozen results"


def test_second_read_is_refused_before_the_sealed_file_is_touched(tmp_path):
    paths = _make(tmp_path)
    _load(paths)
    paths["labels_path"].unlink()                      # a read attempt would now raise FileNotFoundError
    with pytest.raises(sealed.AlreadyReadError):
        _load(paths)


def test_corrupt_ledger_refuses(tmp_path):
    paths = _make(tmp_path)
    paths["ledger_path"].parent.mkdir()
    paths["ledger_path"].write_text("{")
    with pytest.raises(sealed.AlreadyReadError):
        _load(paths)


@pytest.mark.parametrize("name", sealed.REQUIRED_CONFIGS)
def test_a_changed_config_refuses(tmp_path, name):
    paths = _make(tmp_path)
    with pytest.raises(sealed.FreezeError, match=name):
        _load(paths, live={**CFG, name: "f" * 64})
    assert not paths["ledger_path"].exists()


def test_missing_or_extra_config_key_refuses():
    live = dict(CFG)
    live.pop("judge")
    with pytest.raises(sealed.FreezeError):
        sealed.assert_frozen(CFG, live)
    with pytest.raises(sealed.FreezeError):
        sealed.assert_frozen({**CFG, "extra": "e" * 64}, {**CFG, "extra": "e" * 64})
    sealed.assert_frozen(CFG, dict(CFG))


def test_live_config_hashes_ignore_comments_and_track_values(tmp_path):
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "agent.toml").write_text('[agent]\nx = 1\n[judge]\nmax_turns = 20\n')
    (tmp_path / "configs" / "verifier.toml").write_text('[a]\nb = 1\n')
    full = tmp_path / "full.toml"
    full.write_text('[a]\nb = 2\n')
    h1 = sealed.live_config_hashes(verifier_full=full, root=tmp_path)
    assert set(h1) == set(sealed.REQUIRED_CONFIGS)
    (tmp_path / "configs" / "agent.toml").write_text('# note\n[agent]\nx = 1\n[judge]\nmax_turns = 20\n')
    assert sealed.live_config_hashes(verifier_full=full, root=tmp_path) == h1
    (tmp_path / "configs" / "agent.toml").write_text('[agent]\nx = 1\n[judge]\nmax_turns = 21\n')
    h2 = sealed.live_config_hashes(verifier_full=full, root=tmp_path)
    assert h2["judge"] != h1["judge"] and h2["agent"] == h1["agent"] and h2["verifier_main"] == h1["verifier_main"]


def test_load_dev_labels_without_the_flag_still_refuses_sealed_args_and_the_real_file():
    with pytest.raises(TypeError):
        io.load_dev_labels(frozen_config_hashes=CFG)
    with pytest.raises(SealedAccessError):
        io.load_dev_labels(sealed.PROJECT_ROOT / "splits" / "test.csv")        # classified only, never opened


# ---- preflight
def _preflight(paths, **kw):
    return sealed.preflight_hash_check(final_test=True, labels_path=paths["labels_path"],
                                       manifest_path=paths["manifest_path"], **kw)


def test_preflight_match_reports_hashes_only_and_writes_no_ledger(tmp_path, monkeypatch):
    paths = _make(tmp_path)
    monkeypatch.setattr(io, "_read_labels", lambda *a, **k: pytest.fail("preflight must not parse labels"))
    res = _preflight(paths)
    assert res.ok and res.path_exists and res.manifest_readable and res.actual_sha256 == res.expected_sha256
    assert "svc-b" not in res.message and "t1" not in res.message
    assert not paths["ledger_path"].exists()


def test_preflight_does_not_use_up_the_once_only_read(tmp_path):
    paths = _make(tmp_path)
    _preflight(paths)
    _preflight(paths)
    assert set(_load(paths)) == {"t1", "t2"}


def test_preflight_mismatch_missing_file_and_bad_manifest_are_reported(tmp_path):
    res = _preflight(_make(tmp_path, manifest_hash="0" * 64))
    assert not res.ok and "MISMATCH" in res.message
    paths = _make(tmp_path / "b")
    paths["labels_path"].unlink()
    res = _preflight(paths)
    assert not res.ok and not res.path_exists
    paths = _make(tmp_path / "c")
    paths["manifest_path"].write_text("{")
    res = _preflight(paths)
    assert not res.ok and not res.manifest_readable


def test_preflight_requires_final_test():
    for flag in (False, "yes"):
        with pytest.raises(SealedAccessError):
            sealed.preflight_hash_check(final_test=flag)


def test_preflight_script_needs_the_flag_and_exit_codes(tmp_path, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("sealed_preflight", sealed.PROJECT_ROOT / "scripts" / "sealed_preflight.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    paths = _make(tmp_path)
    args = ["--labels", str(paths["labels_path"]), "--manifest", str(paths["manifest_path"])]
    with pytest.raises(SystemExit):
        mod.main(args)
    assert mod.main(args + ["--final-test"]) == 0
    paths["labels_path"].write_text("changed")
    assert mod.main(args + ["--final-test"]) == 1
