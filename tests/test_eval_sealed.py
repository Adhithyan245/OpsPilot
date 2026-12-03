"""Sealed loader, run-once ledger and marker, M2 freeze check (src/opspilot/eval/sealed.py), and the guard's
refusal of sealed paths in every other entry point.

Fake labels, configs, manifests and git repos in temporary folders only; the real sealed files are never opened."""
import builtins
import hashlib
import json
import os
import pathlib
import subprocess

import pytest

from opspilot.eval import guards, io, sealed
from opspilot.eval.errors import SealedAccessError
from opspilot.eval.guards import SealedPaths

HEADER = "case_id,dataset,system,root_cause_service,fault_type\n"
DEV = HEADER + "d1,RE2,OB,svc-a,cpu\nd2,RE2,OB,svc-a,cpu\n"
TEST = HEADER + "t1,RE2,OB,svc-b,mem\nt2,RE2,TT,svc-c,disk\n"
CONFIGS = {
    "configs/agent.toml": '[agent]\nx = 1\nagent_version = "9.0.0"\n[judge]\nmax_turns = 20\njudge_version = "9.1.0"\n',
    "configs/verifier.toml": '[router]\nmax_retries = 2\n[checks]\nmain = ["c1", "c2", "c3", "c5"]\n',
    "configs/verifier_full_system.toml": '[router]\nmax_retries = 2\n[checks]\nmain = ["c1", "c2", "c3", "c4", "c5", "c7"]\n',
    "configs/verifier_pilot.toml": '[router]\nmax_retries = 0\n[checks]\nmain = ["c1", "c2", "c3", "c5"]\n',
    "configs/eval.toml": '[coverage]\ntarget = 0.5\n[bootstrap]\nseed = 1\n[chance]\nseed = 2\n',
    "configs/ingest.toml": '[split]\ndev_frac = 0.4\nseed = 11\n',
}
# A fake src/ tree: the files the versions are read from, plus one more (fake values, not the real ones).
SRC = {
    "src/opspilot/verifier/__init__.py": 'VERIFIER_VERSION = "9.2.0"\n',
    "src/opspilot/verifier/baro.py": 'RANKER_VERSION = "9.3.0"\n',
    "src/opspilot/tools/interface.py": 'INTERFACE_VERSION = "9.4.0"\n',
    "src/opspilot/ingest/config.py": 'SCHEMA_VERSION = "9.5.0"\n',
    "src/opspilot/eval/__init__.py": 'HARNESS_VERSION: str = "9.6.0"\n',
    "src/opspilot/agent/prompt.py": 'PROMPT = "investigate"\n',
}
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null",
       "-c", "commit.gpgsign=false"]


def _git(root, *args):
    subprocess.run([*GIT, "-C", str(root), *args], check=True, capture_output=True)


def _tree(root, git=True):
    """Fake configs and src/ under `root`; with git, a repo with them added to the index (tracked)."""
    for rel, text in {**CONFIGS, **SRC}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    if git:
        _git(root, "init", "-q")
        _git(root, "add", "configs", "src")


def _rewrite(path, text):
    """Rewrite and move the mtime on, so mtime-keyed hash caches can never serve the old value."""
    old = path.stat().st_mtime_ns
    path.write_text(text)
    os.utime(path, ns=(old + 10**9, old + 10**9))


def _make(tmp_path, test_csv=TEST, dev_csv=DEV, manifest_hash=None, n_test=2, freeze=True):
    root = tmp_path
    (root / "splits").mkdir(parents=True, exist_ok=True)
    _tree(root)
    labels = root / "data" / "sealed" / "test_labels.csv"
    labels.parent.mkdir(parents=True, exist_ok=True)
    labels.write_text(test_csv, newline="")
    dev = root / "labels" / "dev_labels.csv"
    dev.parent.mkdir(parents=True, exist_ok=True)
    dev.write_text(dev_csv, newline="")
    h = manifest_hash or hashlib.sha256(labels.read_bytes()).hexdigest()
    man = root / "splits" / "split_manifest.json"
    man.write_text(json.dumps({"sealed_test_labels_sha256": h, "n_test": n_test,
                               "group_key": ["dataset", "system", "root_cause_service", "fault_type"]}))
    if freeze:
        sealed.write_freeze_record(root, commit="freeze0")
        _git(root, "add", "configs", "src", "docs")
        _git(root, "commit", "-q", "-m", "m2 freeze")
    return dict(root=root, labels_path=labels, manifest_path=man, dev_labels_path=dev,
                ledger_path=root / "data" / "sealed_ledger.json", commit="abc123")


def _load(paths, **kw):
    return io.load_dev_labels(final_test=True, **{k: v for k, v in paths.items()}, **kw)


def _marker(paths):
    return paths["root"] / sealed.READ_MARKER_REL


def test_correct_hash_passes_and_ledger_and_marker_record_the_read(tmp_path):
    paths = _make(tmp_path)
    labels = _load(paths)
    assert set(labels) == {"t1", "t2"} and labels["t1"].root_cause_service == "svc-b"
    (entry,) = json.loads(paths["ledger_path"].read_text())["reads"]
    frozen, freeze_sha = sealed.read_freeze_record(paths["root"])
    assert entry["harness_commit"] == "abc123" and entry["config_hashes"] == frozen
    assert set(frozen) == set(sealed.FROZEN_KEYS) and entry["m2_freeze_record_sha256"] == freeze_sha
    want = hashlib.sha256(paths["labels_path"].read_bytes()).hexdigest()
    assert entry["labels_sha256"] == want and entry["timestamp_utc"] and entry["reread_reason"] is None
    marker_text = _marker(paths).read_text()
    marker = json.loads(marker_text)
    assert marker["labels_sha256"] == want and marker["first_read_utc"] == entry["timestamp_utc"]
    for secret in ("t1", "t2", "svc-b", "svc-c"):                  # label-free
        assert secret not in marker_text
    assert not paths["ledger_path"].with_name("sealed_ledger.json.lock").exists()


def test_requires_the_final_test_flag(tmp_path):
    paths = _make(tmp_path)
    for flag in (False, "yes", 1):
        with pytest.raises(SealedAccessError):
            sealed.load_sealed_test_labels(final_test=flag, **paths)
    assert not paths["ledger_path"].exists() and not _marker(paths).exists()


def test_wrong_hash_refuses_and_nothing_is_recorded_or_parsed(tmp_path, monkeypatch):
    paths = _make(tmp_path, manifest_hash="0" * 64)
    parsed = []
    monkeypatch.setattr(io, "_read_labels", lambda *a, **k: parsed.append(1))
    with pytest.raises(sealed.HashMismatchError):
        _load(paths)
    assert not parsed and not paths["ledger_path"].exists() and not _marker(paths).exists()


def test_a_changed_labels_file_refuses(tmp_path):
    paths = _make(tmp_path)
    paths["labels_path"].write_text(TEST + "t3,RE2,SS,svc-z,net\n")
    with pytest.raises(sealed.HashMismatchError):
        _load(paths)


def test_dev_test_case_overlap_refuses(tmp_path):
    paths = _make(tmp_path, dev_csv=DEV + "t1,RE2,OB,svc-q,io\n")
    with pytest.raises(sealed.SplitOverlapError, match="case"):
        _load(paths)
    assert not paths["ledger_path"].exists() and not _marker(paths).exists()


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


def test_a_missing_ledger_does_not_reset_the_run_once_rule(tmp_path):
    paths = _make(tmp_path)
    _load(paths)
    paths["ledger_path"].unlink()                      # fresh clone / other worktree / deleted file
    with pytest.raises(sealed.AlreadyReadError, match="marker"):
        _load(paths)
    _load(paths, allow_reread_reason="ledger lost; re-render the same frozen results")
    (entry,) = json.loads(paths["ledger_path"].read_text())["reads"]
    assert entry["ledger_was_empty_but_marker_present"] is True


def test_corrupt_ledger_or_marker_refuses(tmp_path):
    paths = _make(tmp_path)
    paths["ledger_path"].write_text("{")
    with pytest.raises(sealed.AlreadyReadError):
        _load(paths)
    paths["ledger_path"].unlink()
    _marker(paths).write_text("{")
    with pytest.raises(sealed.AlreadyReadError):
        _load(paths)


def test_an_existing_lock_refuses_and_a_failed_read_releases_its_own_lock(tmp_path):
    paths = _make(tmp_path)
    lock = paths["ledger_path"].with_name("sealed_ledger.json.lock")
    lock.write_text("123 other process\n")
    with pytest.raises(sealed.AlreadyReadError, match="lock"):
        _load(paths)
    assert lock.exists()                               # someone else's lock is left alone
    lock.unlink()
    paths["labels_path"].write_text("changed")
    with pytest.raises(sealed.HashMismatchError):
        _load(paths)
    assert not lock.exists()


# ---- M2 freeze check
@pytest.mark.parametrize("name,rel,text", [
    ("agent", "configs/agent.toml", '[agent]\nx = 2\nagent_version = "9.0.0"\n[judge]\nmax_turns = 20\njudge_version = "9.1.0"\n'),
    ("judge", "configs/agent.toml", '[agent]\nx = 1\nagent_version = "9.0.0"\n[judge]\nmax_turns = 21\njudge_version = "9.1.0"\n'),
    ("verifier_main", "configs/verifier.toml", '[router]\nmax_retries = 1\n'),
    ("verifier_full", "configs/verifier_full_system.toml", '[router]\nmax_retries = 1\n[checks]\nmain = ["c1"]\n'),
    ("verifier_pilot", "configs/verifier_pilot.toml", '[router]\nmax_retries = 0\n[checks]\nmain = ["c1"]\n'),
    ("eval", "configs/eval.toml", '[coverage]\ntarget = 0.5\n[bootstrap]\nseed = 99\n[chance]\nseed = 2\n'),
    ("ingest", "configs/ingest.toml", '[split]\ndev_frac = 0.4\nseed = 12\n'),
])
def test_a_changed_config_refuses(tmp_path, name, rel, text):
    paths = _make(tmp_path)
    _rewrite(paths["root"] / rel, text)
    with pytest.raises(sealed.FreezeError, match=name):
        _load(paths)
    assert not paths["ledger_path"].exists() and not _marker(paths).exists()


def test_comment_only_edits_keep_every_hash(tmp_path):
    paths = _make(tmp_path)
    for rel, text in CONFIGS.items():
        _rewrite(paths["root"] / rel, "# a comment\n" + text)
    assert set(_load(paths)) == {"t1", "t2"}


def test_missing_uncommitted_or_modified_freeze_record_refuses(tmp_path):
    paths = _make(tmp_path / "a", freeze=False)
    with pytest.raises(sealed.FreezeError, match="does not exist"):
        _load(paths)
    sealed.write_freeze_record(paths["root"])
    with pytest.raises(sealed.FreezeError, match="not tracked"):
        _load(paths)
    paths = _make(tmp_path / "b")
    rec = paths["root"] / sealed.FREEZE_RECORD_REL
    data = json.loads(rec.read_text())
    data["config_hashes"]["judge"] = "f" * 64
    rec.write_text(json.dumps(data))
    with pytest.raises(sealed.FreezeError, match="differs from the committed"):
        _load(paths)
    assert not paths["ledger_path"].exists()


def test_the_freeze_record_is_written_once(tmp_path):
    paths = _make(tmp_path)
    with pytest.raises(sealed.FreezeError, match="already exists"):
        sealed.write_freeze_record(paths["root"])


def test_missing_full_system_or_pilot_config_refuses(tmp_path):
    for rel in ("configs/verifier_full_system.toml", "configs/verifier_pilot.toml"):
        root = tmp_path / rel.replace("/", "_")
        for r, text in CONFIGS.items():
            (root / r).parent.mkdir(parents=True, exist_ok=True)
            (root / r).write_text(text)
        (root / rel).unlink()
        with pytest.raises(sealed.FreezeError, match="missing"):
            sealed.live_config_hashes(root=root)


def test_full_system_config_identical_to_main_refuses(tmp_path):
    for r, text in CONFIGS.items():
        (tmp_path / r).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / r).write_text(text)
    (tmp_path / "configs" / "verifier_full_system.toml").write_text("# same settings\n" + CONFIGS["configs/verifier.toml"])
    with pytest.raises(sealed.FreezeError, match="same hash"):
        sealed.live_config_hashes(root=tmp_path)
    with pytest.raises(sealed.FreezeError, match="same hash"):        # passing verifier.toml for both
        sealed.live_config_hashes(root=tmp_path, verifier_full=tmp_path / "configs" / "verifier.toml")


def test_verifier_files_use_the_verifier_config_hash_each_separately(tmp_path):
    from opspilot.verifier.record import config_hash
    _tree(tmp_path)
    h = sealed.live_config_hashes(root=tmp_path)
    assert set(h) == set(sealed.FROZEN_KEYS)
    assert set(sealed.REQUIRED_CONFIGS) == {"agent", "judge", "verifier_main", "verifier_full", "verifier_pilot", "eval",
                                         "ingest"}
    for key, rel in (("verifier_main", "verifier.toml"), ("verifier_full", "verifier_full_system.toml"),
                     ("verifier_pilot", "verifier_pilot.toml")):
        assert h[key] == config_hash(tmp_path / "configs" / rel)
    assert len({h["verifier_main"], h["verifier_full"], h["verifier_pilot"]}) == 3


def test_default_full_system_path_is_verifier_full_system_toml():
    assert sealed.CONFIG_FILES["verifier_full"].as_posix() == "configs/verifier_full_system.toml"
    assert sealed.CONFIG_FILES["verifier_pilot"].as_posix() == "configs/verifier_pilot.toml"


def test_missing_or_extra_config_key_refuses():
    cfg = {k: k[0] * 64 for k in sealed.FROZEN_KEYS}
    live = dict(cfg)
    live.pop("verifier_pilot")
    with pytest.raises(sealed.FreezeError):
        sealed.assert_frozen(cfg, live)
    with pytest.raises(sealed.FreezeError):
        sealed.assert_frozen({**cfg, "extra": "e" * 64}, {**cfg, "extra": "e" * 64})
    sealed.assert_frozen(cfg, dict(cfg))


def test_freeze_record_script(tmp_path, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("m2_freeze_record", sealed.PROJECT_ROOT / "scripts" / "m2_freeze_record.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _tree(tmp_path)
    assert mod.main(["--root", str(tmp_path)]) == 0
    rec = json.loads((tmp_path / sealed.FREEZE_RECORD_REL).read_text())
    assert set(rec["config_hashes"]) == set(sealed.REQUIRED_CONFIGS)
    assert rec["versions"] == {"agent": "9.0.0", "judge": "9.1.0", "verifier": "9.2.0", "ranker": "9.3.0",
                               "interface": "9.4.0", "store_schema": "9.5.0", "harness": "9.6.0"}
    assert len(rec["src_tree_sha256"]) == 64 and rec["src_tree_files"] == len(SRC)
    with pytest.raises(sealed.FreezeError):
        mod.main(["--root", str(tmp_path)])


def test_load_dev_labels_without_the_flag_still_refuses_sealed_args_and_the_real_file():
    with pytest.raises(TypeError):
        io.load_dev_labels(allow_reread_reason="x")
    with pytest.raises(SealedAccessError):
        io.load_dev_labels(sealed.PROJECT_ROOT / "splits" / "test.csv")        # classified only, never opened


# ---- no bypass: every other entry point refuses a (fake) sealed file, even with final_test=True
SECRET = "SECRET-LABEL-ROW"


@pytest.fixture
def fake_tree(tmp_path, monkeypatch):
    root = tmp_path
    (root / "splits").mkdir()
    (root / "data" / "sealed").mkdir(parents=True)
    (root / "splits" / "test.csv").write_text(f"case_id\n{SECRET}\n")
    (root / "splits" / "test_records.json").write_text(json.dumps({"record_type": "agent_run", "x": SECRET}))
    (root / "data" / "sealed" / "test_labels.csv").write_text(HEADER + f"{SECRET},RE2,OB,svc-b,mem\n")
    (root / "data" / "sealed" / "rec.json").write_text(json.dumps({"record_type": "agent_run", "x": SECRET}))
    opened = []
    real_open = builtins.open

    def spy(file, *a, **k):
        opened.append(os.path.realpath(os.fspath(file)) if isinstance(file, (str, os.PathLike)) else file)
        return real_open(file, *a, **k)
    monkeypatch.setattr(builtins, "open", spy)
    real_read_bytes = pathlib.Path.read_bytes

    def spy_bytes(self):
        opened.append(os.path.realpath(self))
        return real_read_bytes(self)
    monkeypatch.setattr(pathlib.Path, "read_bytes", spy_bytes)
    return root, SealedPaths(root), opened


def _sealed_targets(root):
    return [root / "splits" / "test.csv", root / "data" / "sealed" / "test_labels.csv"]


def _nothing_sealed_opened(root, opened):
    bad = {os.path.realpath(p) for p in (*_sealed_targets(root), root / "splits" / "test_records.json",
                                         root / "data" / "sealed" / "rec.json")}
    assert not bad & set(opened), "a sealed file was opened"


def test_open_text_and_assert_not_sealed_refuse_sealed_paths_even_with_final_test(fake_tree):
    root, sp, opened = fake_tree
    for p in _sealed_targets(root):
        with pytest.raises(SealedAccessError, match="load_sealed_test_labels"):
            guards.assert_not_sealed(p, final_test=True, sealed=sp)
        with pytest.raises(SealedAccessError, match="load_sealed_test_labels"):
            guards.open_text(p, final_test=True, sealed=sp)
    _nothing_sealed_opened(root, opened)


def test_load_split_refuses_sealed_paths_even_with_final_test(fake_tree):
    root, sp, opened = fake_tree
    for p in _sealed_targets(root):
        with pytest.raises(SealedAccessError, match="load_sealed_test_labels"):
            io.load_split(p, final_test=True, sealed=sp)
    _nothing_sealed_opened(root, opened)


def test_load_records_refuses_sealed_paths_even_with_final_test(fake_tree):
    root, sp, opened = fake_tree
    for p in (root / "splits" / "test_records.json", root / "data" / "sealed" / "rec.json", root / "data" / "sealed"):
        with pytest.raises(SealedAccessError, match="load_sealed_test_labels"):
            io.load_records(p, final_test=True, sealed=sp)
    _nothing_sealed_opened(root, opened)


def test_iter_json_files_refuses_sealed_paths_even_with_final_test(fake_tree):
    root, sp, opened = fake_tree
    for p in (root / "splits" / "test_records.json", root / "data" / "sealed"):
        with pytest.raises(SealedAccessError, match="load_sealed_test_labels"):
            io.iter_json_files(p, final_test=True, sealed=sp)
    d = root / "recs"                                  # a sealed file linked into an ordinary folder
    d.mkdir()
    (d / "ok.json").symlink_to(root / "data" / "sealed" / "rec.json")
    with pytest.raises(SealedAccessError):
        io.iter_json_files(d, final_test=True, sealed=sp)
    _nothing_sealed_opened(root, opened)


def test_load_dev_labels_cannot_read_sealed_labels_without_the_loader(fake_tree):
    root, sp, opened = fake_tree
    p = root / "data" / "sealed" / "test_labels.csv"
    with pytest.raises(SealedAccessError):                      # without the flag: the guard
        io.load_dev_labels(p, sealed=sp)
    # with the flag: only the loader, which refuses here (no committed freeze record) before the file is read
    with pytest.raises(sealed.FreezeError):
        io.load_dev_labels(p, final_test=True, sealed=sp, root=root, ledger_path=root / "data" / "ledger.json")
    _nothing_sealed_opened(root, opened)
    assert not (root / "data" / "ledger.json").exists()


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


# ---------------------------------------------------------------- code freeze (src/ tree and versions)
def _check(root):
    frozen, _ = sealed.read_freeze_record(root)
    sealed.assert_frozen(frozen, sealed.live_config_hashes(root=root))


def test_unchanged_checkout_passes_the_code_freeze(tmp_path):
    paths = _make(tmp_path)
    _check(paths["root"])
    assert set(_load(paths)) == {"t1", "t2"}


def test_a_changed_src_file_refuses_committed_or_not(tmp_path):
    paths = _make(tmp_path)
    root = paths["root"]
    _rewrite(root / "src/opspilot/agent/prompt.py", 'PROMPT = "investigate carefully"\n')
    with pytest.raises(sealed.FreezeError, match=r"differs from the frozen one for src_tree\."):
        _check(root)
    _git(root, "commit", "-qam", "edit after M2")          # committing the edit does not help
    with pytest.raises(sealed.FreezeError, match="src_tree"):
        _load(paths)
    assert not paths["ledger_path"].exists() and not _marker(paths).exists()


def test_a_deleted_or_newly_tracked_src_file_refuses(tmp_path):
    root = _make(tmp_path / "a")["root"]
    (root / "src/opspilot/agent/prompt.py").unlink()
    with pytest.raises(sealed.FreezeError, match="src_tree"):
        _check(root)
    root = _make(tmp_path / "b")["root"]
    (root / "src/opspilot/agent/extra.py").write_text("X = 1\n")
    _git(root, "add", "src")
    with pytest.raises(sealed.FreezeError, match="src_tree"):
        _check(root)


def test_a_changed_version_refuses_and_is_named(tmp_path):
    root = _make(tmp_path / "a")["root"]
    _rewrite(root / "src/opspilot/verifier/baro.py", 'RANKER_VERSION = "9.3.1"\n')
    with pytest.raises(sealed.FreezeError, match=r"version\.ranker \(frozen '9\.3\.0', live '9\.3\.1'\)"):
        _check(root)
    root = _make(tmp_path / "b")["root"]                    # a config-defined version (agent.toml)
    _rewrite(root / "configs/agent.toml", CONFIGS["configs/agent.toml"].replace("9.1.0", "9.1.1"))
    with pytest.raises(sealed.FreezeError, match=r"version\.judge \(frozen '9\.1\.0', live '9\.1\.1'\)"):
        _check(root)


def test_a_changed_version_alone_refuses_even_if_the_tree_hash_matched(tmp_path):
    frozen = {k: k[0] * 64 for k in sealed.FROZEN_KEYS}
    with pytest.raises(sealed.FreezeError, match=r"for version\.harness \(") as e:
        sealed.assert_frozen(frozen, {**frozen, "version.harness": "other"})
    assert "src_tree" not in str(e.value)


def test_comment_only_eval_edit_keeps_the_freeze(tmp_path):
    root = _make(tmp_path)["root"]
    _rewrite(root / "configs/eval.toml", "# a comment\n" + CONFIGS["configs/eval.toml"])
    _check(root)


def test_changed_bootstrap_seed_after_the_freeze_refuses(tmp_path):
    paths = _make(tmp_path)
    _rewrite(paths["root"] / "configs/eval.toml", CONFIGS["configs/eval.toml"].replace("seed = 1", "seed = 7"))
    with pytest.raises(sealed.FreezeError, match="eval"):
        _load(paths)
    assert not paths["ledger_path"].exists() and not _marker(paths).exists()


def test_ingest_config_is_frozen_and_hashed_after_parsing(tmp_path):
    """#127: the 4.1 overlay is built after M2 by `ingest poison --allow-test`, so configs/ingest.toml is frozen.
    A changed value after the freeze record refuses (and is named); a comment-only edit does not."""
    assert sealed.CONFIG_FILES["ingest"].as_posix() == "configs/ingest.toml"
    assert "ingest" in sealed.REQUIRED_CONFIGS and "ingest" in sealed.FROZEN_KEYS
    paths = _make(tmp_path / "a")
    root = paths["root"]
    _rewrite(root / "configs/ingest.toml", "# a comment\n" + CONFIGS["configs/ingest.toml"] + "# trailing\n")
    _check(root)
    assert set(_load(paths)) == {"t1", "t2"}
    paths = _make(tmp_path / "b")
    _rewrite(paths["root"] / "configs/ingest.toml", CONFIGS["configs/ingest.toml"].replace("seed = 11", "seed = 13"))
    with pytest.raises(sealed.FreezeError, match=r"\bingest\b"):
        _check(paths["root"])
    with pytest.raises(sealed.FreezeError, match=r"\bingest\b"):
        _load(paths)
    assert not paths["ledger_path"].exists() and not _marker(paths).exists()


def test_missing_ingest_config_refuses(tmp_path):
    _tree(tmp_path, git=False)
    (tmp_path / "configs" / "ingest.toml").unlink()
    with pytest.raises(sealed.FreezeError, match="missing"):
        sealed.live_config_hashes(root=tmp_path)


def test_untracked_shadowing_package_refuses_and_is_named(tmp_path):
    paths = _make(tmp_path)
    root = paths["root"]
    (root / "src/opspilot/verifier/check5").mkdir()
    (root / "src/opspilot/verifier/check5/__init__.py").write_text("")
    with pytest.raises(sealed.FreezeError, match=r"check5/__init__\.py"):
        _check(root)
    with pytest.raises(sealed.FreezeError, match=r"check5/__init__\.py"):
        _load(paths)
    with pytest.raises(sealed.FreezeError, match=r"check5/__init__\.py"):
        sealed.live_config_hashes(root=root)


def test_untracked_file_refuses_the_freeze_record_script_path(tmp_path):
    _tree(tmp_path)
    (tmp_path / "src/opspilot/agent/scratch.py").write_text("NOTES = 1\n")
    with pytest.raises(sealed.FreezeError, match="scratch.py"):
        sealed.write_freeze_record(tmp_path, commit="c")
    assert not (tmp_path / sealed.FREEZE_RECORD_REL).exists()


def test_an_ignored_py_file_refuses_and_is_named(tmp_path):
    paths = _make(tmp_path)
    root = paths["root"]
    (root / ".git/info/exclude").write_text("ignored_mod.py\n")
    (root / "src/opspilot/ignored_mod.py").write_text("X = 1\n")
    with pytest.raises(sealed.FreezeError, match=r"ignored_mod\.py"):
        _check(root)


def test_caches_do_not_refuse(tmp_path):
    paths = _make(tmp_path)
    root = paths["root"]
    (root / ".gitignore").write_text("__pycache__/\n*.py[cod]\n")
    _git(root, "add", ".gitignore")                       # outside src/, so the src tree hash is unchanged
    cache = root / "src/opspilot/verifier/__pycache__"
    cache.mkdir()
    (cache / "baro.cpython-311.pyc").write_bytes(b"\0")
    (root / "src/opspilot/stray.pyc").write_bytes(b"\0")
    _check(root)
    assert set(_load(paths)) == {"t1", "t2"}


def test_missing_version_or_no_git_refuses(tmp_path):
    _tree(tmp_path / "a")
    (tmp_path / "a/src/opspilot/eval/__init__.py").write_text('"""no version here"""\n')
    with pytest.raises(sealed.FreezeError, match="version 'harness'"):
        sealed.live_config_hashes(root=tmp_path / "a")
    _tree(tmp_path / "b", git=False)
    with pytest.raises(sealed.FreezeError, match="git ls-files failed|src/ tree"):
        sealed.live_config_hashes(root=tmp_path / "b")


def test_a_freeze_record_without_the_code_fields_refuses(tmp_path):
    paths = _make(tmp_path)
    root = paths["root"]
    rec = root / sealed.FREEZE_RECORD_REL
    data = json.loads(rec.read_text())
    del data["src_tree_sha256"], data["versions"]
    rec.write_text(json.dumps(data))
    _git(root, "commit", "-qam", "old-format record")
    with pytest.raises(sealed.FreezeError, match="src_tree_sha256"):
        sealed.read_freeze_record(root)


def test_the_real_checkout_defines_every_frozen_version():
    """The VERSION_SOURCES point at constants that exist in this checkout (read only, no git needed)."""
    for name in sealed.VERSION_SOURCES:
        assert sealed._read_version(sealed.PROJECT_ROOT, name)
