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
from tests.test_router import C5, JOIN, MISSING, F, FakeAgent, P, _c, _read

ROOT_DIR = Path(__file__).resolve().parents[1]
CASE = "re2-tt-004"


@pytest.fixture
def store(tmp_path):
    p = tmp_path / "empty_store"
    p.mkdir()
    return p


def _run(name: str, store_version: str | None = None) -> dict:
    """A hand-made joinable agent run with the store version the code expects (rule 7.6). The
    fixtures carry the version fixture_hashes last set; this keeps the audit tests on the code's
    value (ingest.config.SCHEMA_VERSION) if the store moves on."""
    from opspilot.ingest import config as ingest_config
    return dict(_read(JOIN / f"agent_run.{name}.json"),
                store_schema_version=store_version or ingest_config.SCHEMA_VERSION)


def _joinable_loop(root: Path, config_path: Path = CONFIG_PATH):
    a1, a2 = _run("a1"), _run("a2")
    checks = {a1["run_id"]: _read(JOIN / "verdict_record.opspilot.a1.json")["checks"],
              a2["run_id"]: _read(JOIN / "verdict_record.opspilot.a2.json")["checks"]}
    audit = AuditLog(CASE, root=root, config_path=config_path)
    recs = run_retry_loop(CASE, FakeAgent([a1, a2]), lambda run: checks[run["run_id"]],
                          config_path=config_path, audit=audit)
    return audit, recs


def _reject_loop(root: Path):
    audit = AuditLog(CASE, root=root)
    recs = run_retry_loop(CASE, FakeAgent([_run("a1")]),
                          lambda run: [_c("check1", F), _c("check2", P), _c("check3", "abstain", MISSING), C5],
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
    assert [c["status"] for c in events[2]["checks"]] == ["fail", "pass", "abstain", "abstain"]   # check 5 not applicable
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
    failed = dict(_run("a1"), status="turn_limit", diagnosis=None)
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
    assert json.loads((tmp_path / "replays" / "r1.report.json").read_text())["matches"] is True
    # The replay folder holds only verdict records (the harness can read it as an input set, R4).
    assert sorted(p.name for p in out.rglob("*.json")) == sorted(Path(p).name for p in replayed.values())
    assert not (out / "replay_report.json").exists()


def test_compare_ignores_only_produced_at():
    rec = _read(JOIN / "verdict_record.opspilot.a1.json")
    other = json.loads(json.dumps(rec))
    other["produced_at"] = "2030-01-01T00:00:00+00:00"
    assert compare_records(rec, other) == []
    other["score"] = 2
    other["checks"][0]["reason"] = "changed"
    assert compare_records(rec, other) == [("checks.0.reason: original 'Illustrative: re2-tt-004/M/9999999 "
                                           "does not resolve to a stored record.', replay 'changed'"),
                                           f"score: original {rec['score']!r}, replay 2"]
    assert rec["score"] == 1 / 3          # the joinable a1 fixture is v1.2.0 (D9 (c))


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


# ---------------------------------------------------------------- Adhi's PR #12 review


def test_point1_tests_never_write_to_the_real_data_dir():
    from opspilot.audit.paths import verifier_dir
    from opspilot.verifier.record import PROJECT_ROOT
    assert verifier_dir().resolve() != (PROJECT_ROOT / "data" / "verifier").resolve()  # conftest autouse


def test_point2_caller_run_record_is_not_changed(tmp_path):
    a1 = _run("a1")
    before = json.dumps(a1, sort_keys=True)
    run_retry_loop(CASE, lambda attempt, fb, prev: a1, lambda run: [_c("check1", P), _c("check2", P), _c("check3", P), C5],
                   audit=AuditLog(CASE, root=tmp_path), repeat=2)
    assert json.dumps(a1, sort_keys=True) == before and "repeat" not in a1
    saved = json.loads((tmp_path / "runs" / CASE / f"{a1['run_id']}.json").read_text())
    assert saved["repeat"] == 2


@pytest.mark.parametrize("version", [None, "0.9.0"])
def test_point3_run_with_missing_or_other_store_version_is_refused(tmp_path, version):
    run = _run("a1")
    run["store_schema_version"] = version
    with pytest.raises(ValueError, match="rule 7.6"):
        run_retry_loop(CASE, FakeAgent([run]), lambda r: [], audit=AuditLog(CASE, root=tmp_path))
    assert not (tmp_path / "runs").exists()  # refused before anything was saved


def test_point3_events_stamp_the_runs_store_version_and_replay_reports_it(tmp_path, store):
    from opspilot.ingest import config as ingest_config
    audit, _ = _joinable_loop(tmp_path)
    assert {e["versions"]["store_schema_version"] for e in read_audit(audit.path)} == {ingest_config.SCHEMA_VERSION}
    sv = replay_audit(audit.path, root=tmp_path, store=store).store_version
    assert sv["status"] == "skipped" and "not in the evidence store" in sv["reason"]
    assert sv["runs"] == [ingest_config.SCHEMA_VERSION]


def _crash(audit_path: Path, keep: int, cut_last: bool = False) -> None:
    lines = audit_path.read_text().splitlines()[:keep]
    if cut_last:
        lines.append(lines.pop()[:25])  # a write cut off mid-line
    audit_path.write_text("\n".join(lines) + "\n")


@pytest.mark.parametrize("keep, cut_last", [(8, False), (5, False), (8, True)])
def test_point4_incomplete_log_is_read_and_replayed(tmp_path, store, keep, cut_last):
    from opspilot.audit.log import parse_audit
    audit, _ = _joinable_loop(tmp_path)
    _crash(audit.path, keep, cut_last)
    parsed = parse_audit(audit.path)
    assert not parsed.complete and "no loop_end" in parsed.incomplete_reason
    assert ("cut off" in parsed.incomplete_reason) == cut_last
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert report.matches and not report.complete and report.exit_code == 3


def test_point4_incomplete_and_mismatch_is_exit_1(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    lines = audit.path.read_text().splitlines()
    ev = json.loads(lines[2])
    ev["checks"][0]["status"] = "pass"
    lines[2] = json.dumps(ev)
    audit.path.write_text("\n".join(lines[:5]) + "\n")
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert not report.matches and not report.complete and report.exit_code == 1


def test_point4_broken_line_in_the_middle_is_still_refused(tmp_path):
    from opspilot.audit.log import parse_audit
    audit, _ = _joinable_loop(tmp_path)
    lines = audit.path.read_text().splitlines()
    lines[3] = lines[3][:20]
    audit.path.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="not valid JSON"):
        parse_audit(audit.path)


def test_point5_saved_run_records_are_compared(tmp_path, store):
    audit, recs = _joinable_loop(tmp_path)
    saved = tmp_path / "runs" / CASE / f"{recs[0].diagnosis.run_id}.json"
    run = json.loads(saved.read_text())
    run["cost_usd"] = 999
    saved.write_text(json.dumps(run))
    (tmp_path / "runs" / CASE / f"{recs[1].diagnosis.run_id}.json").unlink()
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert not report.matches and report.exit_code == 1
    d1, d2 = report.attempts[0].diffs, report.attempts[1].diffs
    assert any(x.startswith("saved run record differs from the audit log: cost_usd") for x in d1), d1
    assert any(x.startswith("no saved run record") for x in d2), d2


def test_point6_write_records_checks_only_target_files(tmp_path):
    _, recs = _reject_loop(tmp_path)
    out = tmp_path / "w"
    (out / CASE).mkdir(parents=True)
    (out / CASE / "unrelated.json").write_text("{not json")  # not read any more
    write_records([recs[0]], out)
    with pytest.raises(ValueError, match="already exists"):
        write_records([recs[0]], out)


def test_script_exit_code_3_for_an_incomplete_log(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    _crash(audit.path, 8)
    r = _script("--audit", str(audit.path), "--root", str(tmp_path), "--out", str(tmp_path / "rp3"), env_store=store)
    assert r.returncode == 3, r.stderr
    out = json.loads(r.stdout)
    assert out["matches"] is True and out["complete"] is False and out["exit_code"] == 3


# ---------------------------------------------------------------- no diagnosis: zero verdict records


def _no_diagnosis_loop(root: Path):
    """A complete loop whose attempt 1 produced no diagnosis (like a real invalid_submission run):
    loop_start, attempt, loop_end(no_diagnosis), and no verdict record at all."""
    failed = dict(_run("a1"), status="invalid_submission", diagnosis=None)
    audit = AuditLog(CASE, root=root)
    assert run_retry_loop(CASE, FakeAgent([failed]), lambda run: [], audit=audit) == []
    events = read_audit(audit.path)
    assert [e["event"] for e in events] == ["loop_start", "attempt", "loop_end"]
    assert events[-1]["reason"] == "no_diagnosis" and events[-1]["n_records"] == 0
    return audit


def test_replay_no_diagnosis_log_default_out_dir(tmp_path, store):
    # The default out_dir is <root>/replays/<replay_id>; nothing has created replays/ yet. With no
    # verdict records to write, the report used to fail with FileNotFoundError (exit 2).
    audit = _no_diagnosis_loop(tmp_path)
    assert not (tmp_path / "replays").exists() and not (tmp_path / "records").exists()
    report = replay_audit(audit.path, store=store, replay_id="nodiag")
    assert report.complete and report.matches and report.exit_code == 0
    assert [(a.attempt, a.diffs, a.key) for a in report.attempts] == [(1, [], None)]  # run record checked
    out = tmp_path / "replays" / "nodiag"
    assert out.is_dir() and list(out.iterdir()) == []  # an empty replay folder: no records
    saved = json.loads((tmp_path / "replays" / "nodiag.report.json").read_text())
    assert saved["exit_code"] == 0 and saved["complete"] is True and saved["out_dir"] == str(out)
    assert report.evidence["status"] == "skipped"


def test_replay_no_diagnosis_log_still_catches_a_changed_run_record(tmp_path, store):
    audit = _no_diagnosis_loop(tmp_path)
    run_id = read_audit(audit.path)[1]["run_record"]["run_id"]
    saved = tmp_path / "runs" / CASE / f"{run_id}.json"
    saved.write_text(json.dumps(dict(json.loads(saved.read_text()), status="submitted")))
    report = replay_audit(audit.path, store=store)
    assert not report.matches and report.exit_code == 1
    assert any("saved run record differs" in d for d in report.attempts[0].diffs)


def test_script_exit_0_for_a_no_diagnosis_log(tmp_path, store):
    audit = _no_diagnosis_loop(tmp_path)
    r = _script("--audit", str(audit.path), env_store=store)  # root from the log, default out_dir
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["matches"] is True and out["complete"] is True and out["exit_code"] == 0
    assert Path(out["report"]).is_file() and Path(out["out_dir"]).is_dir()


def test_replay_no_diagnosis_on_attempt_2_default_out_dir(tmp_path, store):
    # Attempt 1 rejected and sent back, attempt 2 no diagnosis: one record, default out_dir.
    failed = dict(_run("a2"), status="turn_limit", diagnosis=None)
    audit = AuditLog(CASE, root=tmp_path)
    recs = run_retry_loop(CASE, FakeAgent([_run("a1"), failed]),
                          lambda run: [_c("check1", F), _c("check2", P), _c("check3", "abstain", MISSING), C5],
                          audit=audit)
    assert len(recs) == 1 and read_audit(audit.path)[-1]["reason"] == "no_diagnosis"
    report = replay_audit(audit.path, store=store)
    assert report.complete and report.matches and report.exit_code == 0
    assert [a.attempt for a in report.attempts] == [1, 2] and report.attempts[1].key is None


# ---------------------------------------------------------------- R5: the sweep owns attempt 1


def _checks_by_run():
    a1, a2 = _run("a1"), _run("a2")
    return a1, a2, {a1["run_id"]: _read(JOIN / "verdict_record.opspilot.a1.json")["checks"],
                    a2["run_id"]: _read(JOIN / "verdict_record.opspilot.a2.json")["checks"]}


def test_without_sweep_run_the_loop_saves_attempt_1(tmp_path):
    a1, a2, checks = _checks_by_run()
    agent = FakeAgent([a1, a2])
    run_retry_loop(CASE, agent, lambda r: checks[r["run_id"]], audit=AuditLog(CASE, root=tmp_path))
    assert [c[0] for c in agent.calls] == [1, 2]  # diagnose ran attempt 1 itself
    assert sorted(p.name for p in (tmp_path / "runs" / CASE).iterdir()) == sorted(
        [f"{a1['run_id']}.json", f"{a2['run_id']}.json"])


def test_with_sweep_run_attempt_1_is_not_saved_again(tmp_path, store):
    a1, a2, checks = _checks_by_run()
    agent = FakeAgent([a1, a2])
    audit = AuditLog(CASE, root=tmp_path)
    recs = run_retry_loop(CASE, agent, lambda r: checks[r["run_id"]], audit=audit, sweep_run=a1)
    assert [c[0] for c in agent.calls] == [2]                     # attempt 1 came from the sweep
    assert [r.diagnosis.attempt for r in recs] == [1, 2]          # but it was still verified
    assert [p.name for p in (tmp_path / "runs" / CASE).iterdir()] == [f"{a2['run_id']}.json"]
    att1 = next(e for e in read_audit(audit.path) if e["event"] == "attempt")
    assert att1["saved_by"] == "sweep" and att1["run_record_path"] is None and "repeat" not in att1["run_record"]
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert report.matches and report.exit_code == 0
    assert report.attempts[0].notes and report.attempts[1].notes == []


def test_sweep_run_file_is_what_replay_compares_against(tmp_path, store):
    a1, a2, checks = _checks_by_run()
    sweep_file = tmp_path / "sweep" / "example" / f"{CASE}.json"
    sweep_file.parent.mkdir(parents=True)
    sweep_file.write_text(json.dumps(a1))
    audit = AuditLog(CASE, root=tmp_path)
    run_retry_loop(CASE, FakeAgent([a1, a2]), lambda r: checks[r["run_id"]], audit=audit, sweep_run=sweep_file)
    assert replay_audit(audit.path, root=tmp_path, store=store).exit_code == 0
    tampered = dict(a1, cost_usd=123.0)
    sweep_file.write_text(json.dumps(tampered))
    report = replay_audit(audit.path, root=tmp_path, store=store)
    assert report.exit_code == 1
    assert any("saved run record differs from the audit log: cost_usd" in d for d in report.attempts[0].diffs)


def test_sweep_run_must_be_attempt_1(tmp_path):
    with pytest.raises(ValueError, match="attempt-1 run record"):
        run_retry_loop(CASE, FakeAgent([]), lambda r: [], audit=AuditLog(CASE, root=tmp_path),
                       sweep_run=dict(_run("a2")))


# ---------------------------------------------------------------- Sonika's PR #12 review


def test_s1_without_audit_the_loop_archives_the_config(tmp_path):
    from opspilot.audit import archived_config
    a1, a2, checks = _checks_by_run()
    run_retry_loop(CASE, FakeAgent([a1, a2]), lambda r: checks[r["run_id"]], root=tmp_path)
    assert archived_config(config_hash(CONFIG_PATH), tmp_path).read_bytes() == CONFIG_PATH.read_bytes()


@pytest.mark.parametrize("version", [None, "0.9.0"])
def test_s1_without_audit_the_store_version_is_still_checked(tmp_path, version):
    run = dict(_run("a1"), store_schema_version=version)
    with pytest.raises(ValueError, match="rule 7.6"):
        run_retry_loop(CASE, FakeAgent([run]), lambda r: [], root=tmp_path)
    assert not (tmp_path / "runs").exists() and not (tmp_path / "records").exists()


def test_s3_empty_env_counts_as_unset(monkeypatch):
    from opspilot.audit.paths import verifier_dir
    from opspilot.verifier.record import PROJECT_ROOT
    monkeypatch.setenv("OPSPILOT_VERIFIER_DIR", "")
    assert verifier_dir() == PROJECT_ROOT / "data" / "verifier"


def test_s4_replay_uses_the_logged_root_and_refuses_another(tmp_path, store):
    audit, _ = _joinable_loop(tmp_path)
    start = read_audit(audit.path)[0]
    assert Path(start["verifier_root"]).resolve() == tmp_path.resolve()
    assert replay_audit(audit.path, store=store).exit_code == 0          # no root given: uses the log's
    with pytest.raises(ValueError, match="differs from the root the loop used"):
        replay_audit(audit.path, root=tmp_path / "elsewhere", store=store)
    r = _script("--audit", str(audit.path), "--root", str(tmp_path / "elsewhere"), env_store=store)
    assert r.returncode == 2 and "differs from the root" in r.stderr


def test_s5_paths_inside_the_repo_are_stored_relative(tmp_path):
    from opspilot.audit.paths import from_portable, to_portable
    from opspilot.verifier.record import PROJECT_ROOT
    inside = PROJECT_ROOT / "data" / "runs" / "sweep-x" / "example" / f"{CASE}.json"  # not created
    assert to_portable(inside) == f"data/runs/sweep-x/example/{CASE}.json"
    assert from_portable(to_portable(inside)) == inside
    assert to_portable(tmp_path / "x.json") == str((tmp_path / "x.json").resolve())   # outside: absolute


def test_s6_harness_reads_sweep_file_runs_and_records_without_duplicates(tmp_path, monkeypatch):
    """Sonika's point 6: the loop's output, fed through her readers, makes one consistent run table."""
    from opspilot.eval import io
    from opspilot.eval.build import build_run_table
    from opspilot.eval.config import EvalConfig
    from opspilot.ingest import config as ingest_config

    a1, a2, checks = _checks_by_run()
    sweep_file = tmp_path / "sweep" / "example" / f"{CASE}.json"
    sweep_file.parent.mkdir(parents=True)
    sweep_file.write_text(json.dumps(a1))
    run_retry_loop(CASE, FakeAgent([a1, a2]), lambda r: checks[r["run_id"]],
                   audit=AuditLog(CASE, root=tmp_path), sweep_run=sweep_file)

    agents = io.load_records([sweep_file, tmp_path / "runs"])
    verdicts = io.load_records([tmp_path / "records"])
    assert sorted(r.data["attempt"] for r in agents) == [1, 2]        # attempt 1 once: from the sweep
    cfg = EvalConfig({"store": {"schema_version": ingest_config.SCHEMA_VERSION}}, "test-config")
    out = build_run_table([CASE], agents, cfg, verdict_records=verdicts, verifier_arms=("opspilot",),
                          assume_first_repeat=True, config_archive_dir=tmp_path / "configs")
    assert sorted((r.attempt, r.run_id) for r in out.runs) == [(1, a1["run_id"]), (2, a2["run_id"])]
    op = sorted((row.attempt, row.run_id, row.decision, row.router_action) for row in out.table.rows(arm="opspilot"))
    assert op == [(1, a1["run_id"], "reject", "sent_back"), (2, a2["run_id"], "accept", "final")]


def test_replay_report_sits_beside_the_folder_as_documented(tmp_path):
    """paths.py documents <root>/replays/<replay_id>.report.json, beside the folder (not inside)."""
    from opspilot.audit import paths
    from opspilot.audit.replay import report_path_for
    out = paths.replays_dir(tmp_path) / "r1"
    assert report_path_for(out) == paths.replays_dir(tmp_path) / "r1.report.json"
    assert "<replay_id>.report.json" in paths.__doc__ and "replay_report.json" not in paths.__doc__
