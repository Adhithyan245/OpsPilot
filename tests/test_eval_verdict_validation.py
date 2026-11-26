"""Verdict records are validated with opspilot.verifier.record.validate_verdict_record against the config
their own hash names (metrics.md §8, §9). Synthetic records; configs are tiny files written to tmp_path."""
import re

import pytest

from .eval_helpers import HASH, OPSPILOT_CHECKS, agent, archive_config, verdict
from opspilot.eval import adapters as ad
from opspilot.eval.errors import RecordError, VerifierConfigError
from opspilot.eval.verifier_config import resolve_verifier_config
from opspilot.verifier.record import CONFIG_PATH, config_hash

CASES = ["c1"]
OLD_CONFIG = '[checks]\nopspilot = ["check1", "check2"]\nbaro_filter = ["baro_agreement"]\n'   # an older, shorter list


def setup(**kw):
    a = agent("c1")
    return a, ad.parse_agent_runs([a])


def test_valid_record_against_the_current_config_passes():
    a, runs = setup()
    (row,) = [r for r in ad.verdict_rows([verdict(a)], runs, CASES, arms=["opspilot"]) if r.attempt == 1]
    assert row.verifier_config_sha256 == HASH == config_hash(CONFIG_PATH)


def test_a_record_missing_a_configured_check_fails():
    a, runs = setup()
    # the current config lists more than two checks for opspilot; this record has only the first two (rule 9)
    missing = OPSPILOT_CHECKS[2:]
    assert missing
    with pytest.raises(RecordError, match=r"validate_verdict_record.*" + re.escape(f"missing {missing}")):
        ad.verdict_rows([verdict(a, checks=("pass", "pass"), fill=False)], runs, CASES, arms=["opspilot"])


def test_a_wrong_hash_fails_naming_the_hash(tmp_path):
    a, runs = setup()
    bad = "c" * 64
    with pytest.raises(VerifierConfigError, match=bad):
        ad.verdict_rows([verdict(a, sha=bad)], runs, CASES, arms=["opspilot"], config_archive_dir=tmp_path)


def test_an_older_record_validates_against_its_archived_config(tmp_path):
    a, runs = setup()
    old = archive_config(tmp_path / "configs", OLD_CONFIG)
    rec = verdict(a, checks=("pass", "pass"), sha=old, fill=False)              # two checks: right for the old config only
    rows = ad.verdict_rows([rec], runs, CASES, arms=["opspilot"], config_archive_dir=tmp_path / "configs")
    assert [(r.decision, r.score, r.verifier_config_sha256) for r in rows] == [("accept", 2.0, old)]
    # without the archive the hash cannot be resolved: an error, not a fall back to the current config
    with pytest.raises(VerifierConfigError, match=old):
        ad.verdict_rows([rec], runs, CASES, arms=["opspilot"], config_archive_dir=tmp_path / "empty")
    # and the old record does not pass against the current config's longer list
    cur = verdict(a, checks=("pass", "pass"), fill=False)
    with pytest.raises(RecordError, match="validate_verdict_record"):
        ad.verdict_rows([cur], runs, CASES, arms=["opspilot"], config_archive_dir=tmp_path / "configs")


def test_the_never_sent_back_rules_are_enforced():
    a, runs = setup()
    with pytest.raises(RecordError, match="never sent back"):           # an accept is never sent back
        ad.verdict_rows([verdict(a, v="accept", action="sent_back")], runs, CASES, arms=["opspilot"])


def test_resolution_order_archive_first_then_current_then_error(tmp_path):
    cur_hash = config_hash(CONFIG_PATH)
    assert resolve_verifier_config(cur_hash, archive=tmp_path / "none") == CONFIG_PATH      # current, same content
    archived = archive_config(tmp_path / "configs", CONFIG_PATH.read_text())
    assert archived == cur_hash
    assert resolve_verifier_config(cur_hash, archive=tmp_path / "configs") == tmp_path / "configs" / f"{cur_hash}.toml"
    other = "d" * 64
    with pytest.raises(VerifierConfigError, match=rf"{other}.*not archived at.*{cur_hash}"):
        resolve_verifier_config(other, archive=tmp_path / "configs")


def test_an_archived_file_must_hash_to_its_name(tmp_path):
    (tmp_path / "configs").mkdir()
    name = "e" * 64
    (tmp_path / "configs" / f"{name}.toml").write_text(OLD_CONFIG)
    with pytest.raises(VerifierConfigError, match="content hashes to"):
        resolve_verifier_config(name, archive=tmp_path / "configs")


def test_the_archive_directory_comes_from_opspilot_verifier_dir(tmp_path, monkeypatch):
    from opspilot.eval.verifier_config import DEFAULT_ARCHIVE_DIR, archive_dir
    monkeypatch.delenv("OPSPILOT_VERIFIER_DIR", raising=False)
    assert archive_dir() == DEFAULT_ARCHIVE_DIR and DEFAULT_ARCHIVE_DIR.parts[-3:] == ("data", "verifier", "configs")
    root = tmp_path / "verifier"                                     # the verifier data root, as in PR #12
    archive = root / "configs"
    old = archive_config(archive, OLD_CONFIG)
    monkeypatch.setenv("OPSPILOT_VERIFIER_DIR", str(root))
    assert archive_dir() == archive
    a, runs = setup()
    rec = verdict(a, checks=("pass", "pass"), sha=old, fill=False)
    # no explicit archive argument: the environment variable decides
    rows = ad.verdict_rows([rec], runs, CASES, arms=["opspilot"])
    assert [r.verifier_config_sha256 for r in rows] == [old]
    assert resolve_verifier_config(old) == archive / f"{old}.toml"
    # an explicit argument overrides it, and with the variable unset the old config is not found
    with pytest.raises(VerifierConfigError, match=old):
        ad.verdict_rows([rec], runs, CASES, arms=["opspilot"], config_archive_dir=tmp_path / "other")
    monkeypatch.delenv("OPSPILOT_VERIFIER_DIR")
    with pytest.raises(VerifierConfigError, match=old):
        ad.verdict_rows([rec], runs, CASES, arms=["opspilot"])
    monkeypatch.setenv("OPSPILOT_VERIFIER_DIR", "")                 # empty counts as unset
    assert archive_dir() == DEFAULT_ARCHIVE_DIR
    # the variable names the root, not the archive: configs placed directly in it are not found
    flat = tmp_path / "flat"
    old2 = archive_config(flat, OLD_CONFIG.replace("check2", "check2b").replace("check1", "check1b"))
    monkeypatch.setenv("OPSPILOT_VERIFIER_DIR", str(flat))
    assert archive_dir() == flat / "configs"
    with pytest.raises(VerifierConfigError, match=old2):
        resolve_verifier_config(old2)


def test_a_malformed_hash_is_refused_before_any_path_is_built(tmp_path):
    for bad in ("../../etc/passwd", "A" * 64, "abc", None):
        with pytest.raises(RecordError, match="64 lowercase hex"):
            resolve_verifier_config(bad, archive=tmp_path)
