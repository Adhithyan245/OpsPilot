"""scripts/run_end_to_end.py: step order, refusals and failure handling, with a fake runner (no model call)."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_end_to_end", REPO / "scripts" / "run_end_to_end.py")
e2e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e2e)


def fake_runner(fail_at=None, calls=None):
    def run(argv, cwd=None):
        calls.append(argv)
        return SimpleNamespace(returncode=5 if fail_at and fail_at in " ".join(argv) else 0)
    return run


def _fake_outputs(argv, out, agent_status="submitted", judge_status="submitted"):
    """What the agent sweep and the judge would write, for a fake runner."""
    sweep = out / "sweep"
    if "sweep" in argv and "opspilot.agent" in argv:
        sweep.mkdir(parents=True, exist_ok=True)
        (sweep / "summary.json").write_text(json.dumps({"status_counts": {agent_status: 1}}))
    if "judge" in argv and "opspilot.agent" in argv and judge_status:
        (sweep / "judge" / "gpt-oss-20b").mkdir(parents=True, exist_ok=True)
        (sweep / "judge" / "gpt-oss-20b" / "j1.json").write_text(json.dumps({"status": judge_status}))


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(e2e, "REPO", tmp_path)
    monkeypatch.setattr(e2e, "store_dir", lambda: tmp_path / "store")
    (tmp_path / "store").mkdir()
    return tmp_path / "o"


def test_plan_order_and_flags(tmp_path):
    steps = e2e.plan(["re2-tt-004", "re2-ob-068"], "gpt-oss-20b", tmp_path, py="py")
    assert [n for n, _ in steps] == ["store", "agent", "verifier", "judge"]
    agent = steps[1][1]
    assert agent[:4] == ["py", "-m", "opspilot.agent", "sweep"]
    assert agent.count("--case") == 2 and "--held-out" not in agent
    assert agent[agent.index("--max-cost-usd") + 1] == "0"
    assert steps[2][1][steps[2][1].index("--sweep-dir") + 1] == str(tmp_path / "sweep")
    assert steps[2][1][steps[2][1].index("--root") + 1] == str(tmp_path / "verifier")
    assert all("--held-out" not in cmd for _, cmd in steps)


def test_replay_steps_one_per_audit_log(tmp_path):
    run = tmp_path / "main_arm" / "sweep-gpt-oss-20b-abc"
    for case in ("re2-tt-004", "re2-ob-068"):
        (run / "audit" / "gpt-oss-20b" / case).mkdir(parents=True)
        (run / "audit" / "gpt-oss-20b" / case / "loop1.jsonl").write_text("{}\n")
    steps = e2e.replay_steps(tmp_path, py="py")
    assert len(steps) == 2
    assert all(cmd[cmd.index("--root") + 1] == str(run) for _, cmd in steps)


def test_dry_run_runs_nothing(capsys):
    calls = []
    assert e2e.main(["--dry-run"], runner=fake_runner(calls=calls)) == 0
    assert calls == []
    assert "opspilot.router.main_arm" in capsys.readouterr().out


def test_refuses_existing_out(tmp_path):
    assert e2e.main(["--out", str(tmp_path)], runner=fake_runner(calls=[]), serves=lambda m: True) == 2


def test_refuses_when_ollama_not_serving(tmp_path, monkeypatch):
    monkeypatch.setattr(e2e, "REPO", tmp_path)
    monkeypatch.setattr(e2e, "store_dir", lambda: tmp_path / "store")
    (tmp_path / "store").mkdir()
    calls = []
    code = e2e.main(["--out", str(tmp_path / "o")], runner=fake_runner(calls=calls), serves=lambda m: False)
    assert code == 2 and calls == [] and not (tmp_path / "o").exists()


def test_refuses_unknown_model(tmp_path, monkeypatch):
    monkeypatch.setattr(e2e, "REPO", tmp_path)
    monkeypatch.setattr(e2e, "store_dir", lambda: tmp_path / "store")
    (tmp_path / "store").mkdir()
    assert e2e.main(["--out", str(tmp_path / "o"), "--model", "no-such-model"],
                    runner=fake_runner(calls=[]), serves=lambda m: True) == 2


def test_stops_at_first_failing_step(tmp_path, monkeypatch):
    monkeypatch.setattr(e2e, "REPO", tmp_path)
    monkeypatch.setattr(e2e, "store_dir", lambda: tmp_path / "store")
    (tmp_path / "store").mkdir()
    calls = []
    inner = fake_runner("opspilot.router.main_arm", calls)

    def runner(argv, cwd=None):
        _fake_outputs(argv, tmp_path / "o")
        return inner(argv, cwd)

    code = e2e.main(["--out", str(tmp_path / "o")], runner=runner, serves=lambda m: True)
    assert code == 1
    assert [c[2] for c in calls] == ["opspilot.ingest", "opspilot.agent", "opspilot.router.main_arm"]


def test_all_steps_pass_and_summarize(tmp_path, monkeypatch):
    monkeypatch.setattr(e2e, "REPO", tmp_path)
    monkeypatch.setattr(e2e, "store_dir", lambda: tmp_path / "store")
    (tmp_path / "store").mkdir()
    out = tmp_path / "o"
    calls = []

    def runner(argv, cwd=None):
        calls.append(argv)
        _fake_outputs(argv, out)
        if "opspilot.router.main_arm" in argv:   # what the driver would write
            run = out / "verifier" / "main_arm" / "s-gpt-oss-20b-abc"
            (run / "audit" / "m" / "re2-tt-004").mkdir(parents=True)
            (run / "audit" / "m" / "re2-tt-004" / "l.jsonl").write_text("{}\n")
            (run / "records").mkdir(parents=True)
            (run / "records" / "r.json").write_text(json.dumps({
                "case_id": "re2-tt-004", "arm": "opspilot", "verdict": "not_sure", "score": 0.75,
                "router": {"action": "final"}, "diagnosis": {"attempt": 1}}))
        return SimpleNamespace(returncode=0)

    assert e2e.main(["--out", str(out)], runner=runner, serves=lambda m: True) == 0
    assert any("replay.py" in " ".join(c) for c in calls)
    assert e2e.summarize(out / "verifier") == ["re2-tt-004: not_sure (score 0.75, attempt 1)"]


def test_store_check_honours_opspilot_store_dir(tmp_path, monkeypatch):
    import importlib

    from opspilot.ingest import config
    elsewhere = tmp_path / "my-store"
    elsewhere.mkdir()
    monkeypatch.setenv("OPSPILOT_STORE_DIR", str(elsewhere))
    try:
        importlib.reload(config)
        assert e2e.store_dir() == elsewhere
        calls = []
        code = e2e.main(["--out", str(tmp_path / "o")], runner=fake_runner(calls=calls), serves=lambda m: False)
        assert code == 2 and calls == []          # got past the store check, stopped at Ollama
    finally:
        monkeypatch.delenv("OPSPILOT_STORE_DIR")
        importlib.reload(config)


def test_refuses_missing_store(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(e2e, "store_dir", lambda: tmp_path / "nope")
    assert e2e.main(["--out", str(tmp_path / "o")], runner=fake_runner(calls=[]), serves=lambda m: True) == 2
    assert f"no evidence store at {tmp_path / 'nope'}" in capsys.readouterr().err


def test_agent_exit_0_without_a_diagnosis_fails(tmp_path, monkeypatch, capsys):
    """Rohit's run 1 on #155: the agent ended in api_error but exited 0. That must not pass."""
    out = _setup(tmp_path, monkeypatch)
    calls = []

    def runner(argv, cwd=None):
        calls.append(argv)
        _fake_outputs(argv, out, agent_status="api_error")
        return SimpleNamespace(returncode=0)

    assert e2e.main(["--out", str(out)], runner=runner, serves=lambda m: True) == 1
    assert [c[2] for c in calls] == ["opspilot.ingest", "opspilot.agent"]       # stopped before the verifier
    assert "step 'agent' did not submit a diagnosis" in capsys.readouterr().err


def test_verifier_without_a_final_verdict_fails(tmp_path, monkeypatch, capsys):
    out = _setup(tmp_path, monkeypatch)

    def runner(argv, cwd=None):
        _fake_outputs(argv, out)
        return SimpleNamespace(returncode=0)                                    # main_arm writes no record

    assert e2e.main(["--out", str(out)], runner=runner, serves=lambda m: True) == 1
    assert "step 'verifier' produced no final verdict for ['re2-tt-004']" in capsys.readouterr().err


def test_judge_that_judged_nothing_fails(tmp_path, monkeypatch, capsys):
    out = _setup(tmp_path, monkeypatch)

    def runner(argv, cwd=None):
        _fake_outputs(argv, out, judge_status=None)
        if "opspilot.router.main_arm" in argv:
            run = out / "verifier" / "main_arm" / "s"
            (run / "records").mkdir(parents=True)
            (run / "records" / "r.json").write_text(json.dumps({
                "case_id": "re2-tt-004", "arm": "opspilot", "verdict": "reject", "score": 0.5,
                "router": {"action": "final"}, "diagnosis": {"attempt": 3}}))
        return SimpleNamespace(returncode=0)

    assert e2e.main(["--out", str(out)], runner=runner, serves=lambda m: True) == 1
    assert "step 'judge' did not judge every diagnosis" in capsys.readouterr().err
