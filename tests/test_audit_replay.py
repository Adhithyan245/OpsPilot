"""Audit log and replay (task 2.4). Hand-made fixtures only, one case (re2-tt-004), everything
under tmp_path, an empty evidence store, no model calls."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from opspilot.audit import (
    AuditLog,
    archive_config,
    archived_config,
    assert_separate,
    index_records,
    read_audit,
    record_key,
    write_records,
)
from opspilot.audit.replay import compare_records, replay_audit
from opspilot.router import run_retry_loop
from opspilot.verifier.record import CONFIG_PATH, config_hash, validate_verdict_record
from tests.test_router import JOIN, MISSING, F, FakeAgent, P, _c, _read

ROOT_DIR = Path(__file__).resolve().parents[1]
CASE = "re2-tt-004"


@pytest.fixture
def store(tmp_path):
    p = tmp_path / "empty_store"
    p.mkdir()
    return p


def _joinable_loop(root: Path, config_path: Path = CONFIG_PATH):
    a1, a2 = _read(JOIN / "agent_run.a1.json"), _read(JOIN / "agent_run.a2.json")
    checks = {a1["run_id"]: _read(JOIN / "verdict_record.opspilot.a1.json")["checks"],
              a2["run_id"]: _read(JOIN / "verdict_record.opspilot.a2.json")["checks"]}
    audit = AuditLog(CASE, root=root, config_path=config_path)
    recs = run_retry_loop(CASE, FakeAgent([a1, a2]), lambda run: checks[run["run_id"]],
                          config_path=config_path, audit=audit)
    return audit, recs


def _reject_loop(root: Path):
    audit = AuditLog(CASE, root=root)
    recs = run_retry_loop(CASE, FakeAgent([_read(JOIN / "agent_run.a1.json")]),
                          lambda run: [_c("check1", F), _c("check2", P), _c("check3", "abstain", MISSING)],
                          audit=audit)
    return audit, recs


# ---------------------------------------------------------------- audit log


def test_audit_log_records_every_step(tmp_path):
    audit, recs = _joinable_loop(tmp_path)
    events = read_audit(audit.path)
    assert [e["event"] for e in events] == ["loop_start", "attempt", "checks", "verdict", "retry",
                                            "attempt", "checks", "verdict", "loop_end"]
    sha = config_hash(CONFIG_PATH)
    for e in events:
        assert e["case_id"] == CASE and e["loop_id"] == audit.loop_id
        assert e["ts"].endswith("+00:00")
        assert e["versions"]["verifier_config_sha256"] == sha
        assert e["versions"]["verifier_version"] and e["versions"]["store_schema_version"]
    assert events[0]["router_config"]["max_retries"] == 2
    assert events[4]["next_attempt"] == 2 and events[4]["feedback"] == recs[0].router.feedback
    assert events[5]["feedback_in"] == recs[0].router.feedback
    assert events[5]["previous_run_id"] == recs[0].diagnosis.run_id
    assert [c["status"] for c in events[2]["checks"]] == ["fail", "pass", "abstain"]
    assert events[-1]["reason"] == "final" and events[-1]["n_records"] == 2
    # Originals on disk, valid, and the same as the in-memory records.
    idx = index_records(tmp_path / "records")
    assert set(idx) == {record_key(r) for r in recs}
    for r in recs:
        on_disk = json.loads(idx[record_key(r)].read_text())
        assert on_disk == r.model_dump() and validate_verdict_record(on_disk) == []
    # The config is archived under its hash, byte for byte.
    assert archived_config(sha, tmp_path).read_bytes() == CONFIG_PATH.read_bytes()


def test_audit_log_no_diagnosis_attempt(tmp_path):
    failed = dict(_read(JOIN / "agent_run.a1.json"), status="turn_limit", diagnosis=None)
    audit = AuditLog(CASE, root=tmp_path)
    assert run_retry_loop(CASE, FakeAgent([failed]), lambda run: [], audit=audit) == []
    events = read_audit(audit.path)
    assert [e["event"] for e in events] == ["loop_start", "attempt", "loop_end"]
    assert events[-1]["reason"] == "no_diagnosis"


def test_audit_log_refuses_another_case(tmp_path):
    with pytest.raises(ValueError, match="audit log is for case"):
        run_retry_loop(CASE, FakeAgent([]), lambda run: [], audit=AuditLog("re2-tt-005", root=tmp_path))
    with pytest.raises(ValueError, match="exactly one case_id"):
        AuditLog(["re2-tt-004"], root=tmp_path)  # type: ignore[arg-type]


def test_read_audit_refuses_two_cases_and_broken_order(tmp_path):
    audit, _ = _joinable_loop(tmp_path)
    lines = audit.path.read_text().splitlines()
    two = json.loads(lines[1])
    two["case_id"] = "re2-tt-005"
    p = tmp_path / "two_cases.jsonl"
    p.write_text("\n".join([lines[0], json.dumps(two), *lines[2:]]) + "\n")
    with pytest.raises(ValueError, match="exactly one case"):
        read_audit(p)
    p.write_text("\n".join([lines[0], *lines[2:]]) + "\n")  # an event dropped
    with pytest.raises(ValueError, match="seq"):
        read_audit(p)


# ---------------------------------------------------------------- config archive


def test_config_archive(tmp_path):
    sha = archive_config(CONFIG_PATH, tmp_path)
    assert archive_config(CONFIG_PATH, tmp_path) == sha  # idempotent
    path = archived_config(sha, tmp_path)
    path.write_text(path.read_text().replace("max_retries = 2", "max_retries = 1"))
    with pytest.raises(ValueError, match="edited"):
        archived_config(sha, tmp_path)
    with pytest.raises(FileNotFoundError):
        archived_config("0" * 64, tmp_path)


# ---------------------------------------------------------------- replay


def test_replay_matches_original_exactly_ignoring_produced_at(tmp_path, store):
    audit, recs = _joinable_loop(tmp_path)
    report = replay_audit(audit.path, root=tmp_path, store=store, replay_id="r1")
    assert report.matches, [a.diffs for a in report.attempts]
    assert report.mode == "recorded_checks"
    out = tmp_path / "replays" / "r1"
    replayed = index_records(out)
    assert set(replayed) == {record_key(r) for r in recs}
    for r in recs:
        orig = r.model_dump()
        rep = json.loads(replayed[record_key(r)].read_text())
        assert {k: v for k, v in rep.items() if k != "produced_at"} == \
            {k: v for k, v in orig.items() if k != "produced_at"}
        assert validate_verdict_record(rep) == []
        assert rep["produced_at"] != orig["produced_at"]  # a fresh timestamp, ignored
    assert json.loads((out / "replay_report.json").read_text())["matches"] is True


def test_compare_ignores_only_produced_at():
    rec = _read(JOIN / "verdict_record.opspilot.a1.json")
    other = json.loads(json.dumps(rec))
    other["produced_at"] = "2030-01-01T00:00:00+00:00"
    assert compare_records(rec, other) == []
    other["score"] = 2
    other["checks"][0]["reason"] = "changed"
    assert compare_records(rec, other) == [("checks.0.reason: original 'Illustrative: re2-tt-004/M/9999999 "
                                           "does not resolve to a stored record.', replay 'changed'"),
                                           "score: original 1, replay 2"]


def test_replay_three_attempt_reject_loop(tmp_path, store):
    audit, recs = _reject_loop(tmp_path)
    assert len(recs) == 3
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert report.matches and len(report.attempts) == 3


def test_replay_evidence_skipped_with_empty_store(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    ev = replay_audit(audit.path, root=tmp_path, store=store).evidence
    assert ev["status"] == "skipped" and "not in the evidence store" in ev["reason"]


def test_tampered_audit_is_a_mismatch(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    lines = audit.path.read_text().splitlines()
    ev = json.loads(lines[6])  # attempt 2's checks
    assert ev["event"] == "checks"
    ev["checks"][2]["status"] = "abstain"
    ev["checks"][2]["missing_evidence"] = ["symptom onset"]
    lines[6] = json.dumps(ev)
    audit.path.write_text("\n".join(lines) + "\n")
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert not report.matches
    diffs = report.attempts[1].diffs
    assert any(d.startswith("verdict: original 'accept', replay 'not_sure'") for d in diffs), diffs


def test_replay_uses_the_archived_config_after_a_change(tmp_path, store):
    cfg = tmp_path / "verifier.toml"
    cfg.write_bytes(CONFIG_PATH.read_bytes())
    audit, _ = _joinable_loop(tmp_path, config_path=cfg)
    cfg.write_text(cfg.read_text().replace("max_retries = 2", "max_retries = 0"))  # changed later
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert report.matches and report.archived_config.endswith(f"{config_hash(CONFIG_PATH)}.toml")


def test_replay_refuses_an_edited_archive(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    p = archived_config(config_hash(CONFIG_PATH), tmp_path)
    p.write_text(p.read_text().replace('send_back = ["reject"]', "send_back = []"))
    with pytest.raises(ValueError, match="edited"):
        replay_audit(audit.path, root=tmp_path, store=store)


@pytest.mark.parametrize("sub", ["records", "records/re2-tt-004", "."])
def test_replay_must_be_separate_from_originals(tmp_path, store, sub):
    audit, _ = _joinable_loop(tmp_path)
    with pytest.raises(ValueError, match="separate"):
        replay_audit(audit.path, tmp_path / sub, root=tmp_path, store=store)


def test_duplicate_keys_are_an_error(tmp_path, store):
    audit, recs = _joinable_loop(tmp_path)
    replay_audit(audit.path, tmp_path / "replays" / "same", root=tmp_path, store=store)
    with pytest.raises(ValueError, match="duplicate verdict record key"):
        replay_audit(audit.path, tmp_path / "replays" / "same", root=tmp_path, store=store)
    with pytest.raises(ValueError, match="twice in one batch"):
        write_records([recs[0], recs[0]], tmp_path / "x")
    assert_separate(tmp_path / "replays", tmp_path / "records")  # siblings are fine


def test_replay_with_verify_hook(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    recorded = {e["attempt"]: e["checks"] for e in read_audit(audit.path) if e["event"] == "checks"}
    report = replay_audit(audit.path, root=tmp_path, store=store, verify=lambda run: recorded[run["attempt"]])
    assert report.matches and report.mode == "rerun_checks"


# ---------------------------------------------------------------- scripts/replay.py


def _script(*args, env_store: Path) -> subprocess.CompletedProcess:
    import os
    env = {**os.environ, "OPSPILOT_STORE_DIR": str(env_store), "PYTHONPATH": str(ROOT_DIR / "src")}
    return subprocess.run([sys.executable, str(ROOT_DIR / "scripts" / "replay.py"), *args],
                          capture_output=True, text=True, env=env, cwd=ROOT_DIR, check=False)


def test_script_exit_codes(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    ok = _script("--audit", str(audit.path), "--root", str(tmp_path), "--out", str(tmp_path / "rp1"),
                 env_store=store)
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout)["matches"] is True

    lines = audit.path.read_text().splitlines()
    ev = json.loads(lines[2])
    ev["checks"][0]["status"] = "pass"  # attempt 1 no longer fails
    lines[2] = json.dumps(ev)
    audit.path.write_text("\n".join(lines) + "\n")
    bad = _script("--audit", str(audit.path), "--root", str(tmp_path), "--out", str(tmp_path / "rp2"),
                  env_store=store)
    assert bad.returncode == 1 and json.loads(bad.stdout)["matches"] is False

    refused = _script("--audit", str(audit.path), "--root", str(tmp_path),
                      "--out", str(tmp_path / "records"), env_store=store)
    assert refused.returncode == 2 and "separate" in refused.stderr
