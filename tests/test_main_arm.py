"""Main-arm multi-case driver (owner Rohit): opspilot.router.main_arm.

Everything runs in tmp_path: a fake case list, a fake reserved file pinned in a fake eval config, a fake
sweep folder built from the hand-made re2-tt-004 run fixture (helpers from tests/test_pilot.py), synthetic
case IDs (the dev guard is patched to accept them), fake checks, a hand-built BARO ranking, a fake model
spec and a fake `diagnose` factory. No model call, no Ollama: the preflight is injected too.
"""
import hashlib
import json
from pathlib import Path

import pytest

from opspilot.agent import config as acfg
from opspilot.agent.config import ModelSpec
from opspilot.audit.log import parse_audit
from opspilot.audit.replay import replay_audit
from opspilot.eval import adapters as ad
from opspilot.eval import io as eval_io
from opspilot.eval.errors import ReservedFileError
from opspilot.router import main_arm as M
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, CheckResult, configured_checks

from .test_pilot import _ranking, _run

MK = "example"
A, B_, C_, R = "ma-alpha", "ma-bravo", "ma-charlie", "ma-reserved"     # synthetic, unit tests only
CASES = [A, B_, C_, R]
CUR = acfg.AGENT_VERSION
SPEC = ModelSpec(key=MK, provider="ollama", model_id="fake:1b", input_per_mtok=0.0, output_per_mtok=0.0,
                 cache_read_per_mtok=None, cache_write_per_mtok=None, effort=None)


@pytest.fixture(autouse=True)
def ma_dev_ids(monkeypatch):
    real = eval_io.dev_case_ids()
    monkeypatch.setattr(eval_io, "dev_case_ids", lambda: frozenset(real | set(CASES)))


def _check(cid):
    """check1 fails on attempt 1 of case A only (so A is rejected, then retried); everything else passes."""
    def fn(case_id, run, cfg_path, ctx):
        bad = cid == "check1" and case_id == A and run["attempt"] == 1
        return CheckResult(check_id=cid, status="fail" if bad else "pass", reason="fake", evidence_ids_used=[],
                           missing_evidence=[])
    return fn


CHECKS = {c: _check(c) for c in configured_checks(CONFIG_PATH)["opspilot"]}


class Env:
    def __init__(self, tmp_path, cases=CASES, reserved=(R,), sweep_agent=CUR):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.tmp = tmp_path
        self.cases = tmp_path / "cases.csv"
        self.cases.write_text("case_id\n" + "".join(f"{c}\n" for c in cases))
        self.reserved = tmp_path / "reserved_remeasure.json"
        self.reserved.write_text(json.dumps(sorted(reserved)))
        self.eval_cfg = tmp_path / "eval.toml"
        self.eval_cfg.write_text(f'[reserved]\nsha256 = "{hashlib.sha256(self.reserved.read_bytes()).hexdigest()}"\n')
        self.sweep = tmp_path / "sweep-x"
        (self.sweep / MK).mkdir(parents=True)
        (self.sweep / "manifest.json").write_text(json.dumps(
            {"kind": "agent_sweep", "models": [{"key": MK}], "n_cases": len(cases), "repeats": 1,
             "roster_frozen": True, "agent_version": sweep_agent}))
        for c in cases:
            self.add_run(_run(c, model_key=MK, agent_version=sweep_agent,
                              status="invalid_submission" if c == C_ else "submitted"))
        self.root = tmp_path / "verifier"
        self.baro_calls, self.diag_calls, self.preflights = [], [], 0
        self.agent_status = "submitted"
        self.agent_error = None
        self.crash_on = None

    def add_run(self, run):
        (self.sweep / MK / f"{run['case_id']}.json").write_text(json.dumps(run))

    def baro(self, case_id, cfg, ctx):
        self.baro_calls.append(case_id)
        return _ranking(case_id, cfg)

    def factory(self, cid, spec, cost_log):
        def diagnose(attempt, feedback, prev):
            self.diag_calls.append((cid, attempt))
            if self.crash_on == (cid, attempt):
                raise RuntimeError("simulated crash mid-case")
            run = _run(cid, model_key=MK, agent_version=CUR, status=self.agent_status)
            run.update(run_id=f"retry-{cid}-a{attempt}-{len(self.diag_calls)}", attempt=attempt, error=self.agent_error)
            run.pop("repeat", None)
            return run
        return diagnose

    def preflight(self, spec):
        self.preflights += 1
        return {"base_url": "fake", "model": spec.model_id, "digest": None}

    def go(self, **over):
        kw = dict(model_key=MK, sweep_dir=self.sweep, cases_path=self.cases, root=self.root, include_reserved=True,
                  eval_config_path=self.eval_cfg, reserved_path=self.reserved, checks=CHECKS, baro=self.baro,
                  store=P.StoreContext(tools=object()), diagnose_factory=self.factory, preflight=self.preflight,
                  spec=SPEC)
        kw.update(over)
        return M.run_main_arm(**kw)


def _tree_hash(d: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(d.rglob("*")):
        if f.is_file():
            h.update(f.relative_to(d).as_posix().encode() + f.read_bytes())
    return h.hexdigest()


# ---------------------------------------------------------------- the happy path


def test_one_pass_over_three_cases(tmp_path):
    env = Env(tmp_path)
    before = _tree_hash(env.sweep)
    res = env.go()
    out = res.out_dir
    assert out.parent.name == "main_arm" and out.name.startswith(f"sweep-x-{MK}-")
    # only case A (rejected at attempt 1) gets a retry; B accepts; C did not submit; R passes like B
    assert env.diag_calls == [(A, 2)]
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert [v["verdict"] for v in m["verdicts"]] == ["reject", "accept"]
    assert [v["router_action"] for v in m["verdicts"]] == ["sent_back", "final"]
    assert [a["saved_by"] for a in m["attempts"]] == ["sweep", "loop"]
    assert json.loads((out / "cases" / f"{C_}.json").read_text())["end_reason"] == "no_diagnosis"
    # retry runs only for attempts 2+; the sweep owns attempt 1 (R5)
    assert sorted(p.name for p in (out / "runs").rglob("*.json")) == [f"retry-{A}-a2-1.json"]
    # both arms' records in one folder; baro_filter only for submitted attempt-1 runs
    recs = sorted(p.name.split(".", 1)[1] for p in (out / "records").rglob("*.json"))
    assert recs.count("a1.baro_filter.json") == 3 and recs.count("a1.opspilot.json") == 3
    assert recs.count("a2.opspilot.json") == 1
    # BARO ranks every case once, including the one that did not submit
    assert sorted(env.baro_calls) == sorted(CASES)
    assert len(list((out / "rankers" / "ranker_output").glob("*.json"))) == 4
    # the sweep folder is never written
    assert _tree_hash(env.sweep) == before
    s = res.summary
    assert s["counts"]["attempt1_reject"] == 1 and s["counts"]["final_accept"] == 3
    assert s["counts"]["agent_runs_made"] == 1
    assert R not in json.dumps(s["rows"]) and s["reserved"]["n_done"] == 1


def test_every_record_carries_the_main_config_hash_and_replays(tmp_path):
    env = Env(tmp_path)
    out = env.go().out_dir
    sha = json.loads((out / "driver_manifest.json").read_text())["verifier"]["config_sha256"]
    for p in (out / "records").rglob("*.json"):
        assert json.loads(p.read_text())["versions"]["verifier_config_sha256"] == sha
    for p in (out / "rankers" / "ranker_output").glob("*.json"):
        assert json.loads(p.read_text())["versions"]["config_sha256"] == sha
    for log in (out / "audit").rglob("*.jsonl"):
        assert parse_audit(log).complete
        rep = replay_audit(log, root=out)
        assert rep["ok"] if isinstance(rep, dict) and "ok" in rep else rep


def test_harness_chain_rule_accepts_the_output_with_retry_runs(tmp_path):
    # What main_study needs (Sonika): the sweep's runs plus <out>/runs, and <out>/records. R3 holds.
    env = Env(tmp_path)
    out = env.go().out_dir
    agent = eval_io.load_records(env.sweep / MK) + eval_io.load_records(out / "runs")
    runs = ad.parse_agent_runs(agent, assume_first_repeat=True)
    rows = ad.verdict_rows(eval_io.load_records(out / "records"), runs, CASES, config_archive_dir=out / "configs",
                           verifier_config=CONFIG_PATH)
    assert rows
    # without the retry runs, R3 fails: the reason the harness needs a retry-runs input
    with pytest.raises(Exception, match="sent_back"):
        ad.verdict_rows(eval_io.load_records(out / "records"),
                        ad.parse_agent_runs(eval_io.load_records(env.sweep / MK)), CASES,
                        config_archive_dir=out / "configs", verifier_config=CONFIG_PATH)


# ---------------------------------------------------------------- refusals before anything runs


def test_reserved_loader_runs_first_and_fails_closed(tmp_path):
    env = Env(tmp_path)
    env.reserved.unlink()
    with pytest.raises(ReservedFileError):
        env.go(config_path=P.PILOT_CONFIG)            # would also be refused, but the reserved check is first
    assert env.baro_calls == [] and not env.root.exists()


def test_reserved_case_refused_without_the_flag(tmp_path):
    env = Env(tmp_path)
    with pytest.raises(M.MainArmError, match="reserved"):
        env.go(include_reserved=False)
    assert env.baro_calls == [] and env.diag_calls == [] and not env.root.exists()


@pytest.mark.parametrize("cfg", [P.PILOT_CONFIG, P.FULL_SYSTEM_CONFIG])
def test_only_verifier_toml_is_accepted(tmp_path, cfg):
    env = Env(tmp_path)
    with pytest.raises(M.MainArmError, match="main arm runs with"):
        env.go(config_path=cfg)
    assert not env.root.exists()


def test_model_key_must_be_in_the_frozen_roster(tmp_path):
    env = Env(tmp_path)
    with pytest.raises(M.MainArmError, match="frozen roster"):
        env.go(spec=None)


# ---------------------------------------------------------------- agent versions


def test_agent_mismatch_refused_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(acfg, "AGENT_VERSION", "0.8.1")
    env = Env(tmp_path, sweep_agent="0.7.1")
    with pytest.raises(M.MainArmError, match="different agents"):
        env.go()
    assert not env.root.exists()


def test_the_one_allowed_mismatch_is_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(acfg, "AGENT_VERSION", "0.8.1")
    global CUR
    env = Env(tmp_path, sweep_agent="0.7.1")
    monkeypatch.setattr(M, "CUR", "0.8.1", raising=False)
    env_cur = "0.8.1"

    def factory(cid, spec, cost_log):
        def diagnose(attempt, feedback, prev):
            run = _run(cid, model_key=MK, agent_version=env_cur)
            run.update(run_id=f"retry-{cid}-a{attempt}", attempt=attempt)
            run.pop("repeat", None)
            return run
        return diagnose
    out = env.go(allow_agent_mismatch=True, diagnose_factory=factory).out_dir
    m = json.loads((out / "driver_manifest.json").read_text())
    assert m["agent_mismatch"]["sweep_agent_version"] == "0.7.1"
    assert m["agent_mismatch"]["retry_agent_version"] == "0.8.1"
    assert m["flags"]["allow_agent_mismatch"] is True


@pytest.mark.parametrize("sweep,cur", [("0.6.0", "0.8.1"), ("0.7.1", "0.8.0"), ("0.8.1", "0.7.1")])
def test_any_other_mismatch_refused_even_with_the_flag(sweep, cur):
    with pytest.raises(M.MainArmError):
        M.check_agent_versions(sweep, cur, True)


def test_flag_with_equal_versions_is_refused():
    with pytest.raises(M.MainArmError, match="unneeded"):
        M.check_agent_versions("0.8.1", "0.8.1", True)
    assert M.check_agent_versions("0.8.1", "0.8.1", False) is None


# ---------------------------------------------------------------- resume


def test_existing_folder_needs_resume_and_resume_makes_no_calls(tmp_path):
    env = Env(tmp_path)
    env.go()
    with pytest.raises(M.MainArmError, match="--resume"):
        env.go()
    env.diag_calls.clear()
    env.preflights = 0
    res = env.go(resume=True)
    assert env.diag_calls == [] and env.preflights == 0       # all done: no model call, no preflight
    assert sorted(res.skipped) == sorted(CASES)


def test_resume_refuses_a_changed_agent_version(tmp_path, monkeypatch):
    env = Env(tmp_path)
    env.go()
    monkeypatch.setattr(acfg, "AGENT_VERSION", CUR + ".changed")
    with pytest.raises(M.MainArmError):
        env.go(resume=True, allow_agent_mismatch=False)


def test_resume_refuses_a_changed_verifier_version(tmp_path, monkeypatch):
    env = Env(tmp_path)
    env.go()
    import opspilot.verifier as V
    monkeypatch.setattr(V, "VERIFIER_VERSION", "9.9.9")
    with pytest.raises(M.MainArmError, match="verifier"):
        env.go(resume=True)


def test_resume_refuses_a_changed_case_list(tmp_path):
    env = Env(tmp_path)
    env.go()
    env.cases.write_text("case_id\n" + "".join(f"{c}\n" for c in CASES[:2]))
    with pytest.raises(M.MainArmError, match="cases"):
        env.go(resume=True)


def test_resume_refuses_a_tampered_finished_case(tmp_path):
    env = Env(tmp_path)
    out = env.go().out_dir
    rec = next((out / "records" / A).glob("*.a2.opspilot.json"))
    rec.write_text(rec.read_text().replace('"accept"', '"reject"'))
    with pytest.raises(M.MainArmError, match="missing or changed"):
        env.go(resume=True)


# ---------------------------------------------------------------- half-done cases


def test_half_done_case_is_abandoned_and_rerun(tmp_path):
    env = Env(tmp_path)
    env.crash_on = (A, 2)
    with pytest.raises(RuntimeError, match="simulated crash"):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    assert not (out / "cases" / f"{A}.json").exists() and (out / "audit" / A).is_dir()
    env.crash_on = None
    res = env.go(resume=True)
    assert A in res.abandoned and A in res.done_now
    idx = [json.loads(line) for line in (out / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert [e["case_id"] for e in idx] == [A]
    # exactly one chain in the harness-read tree; the abandoned outputs sit outside it
    assert len(list((out / "records" / A).glob("*.a1.opspilot.json"))) == 1
    assert list((out / "abandoned" / A).rglob("*.jsonl"))
    agent = eval_io.load_records(env.sweep / MK) + eval_io.load_records(out / "runs")
    ad.verdict_rows(eval_io.load_records(out / "records"), ad.parse_agent_runs(agent, assume_first_repeat=True),
                    CASES, config_archive_dir=out / "configs", verifier_config=CONFIG_PATH)


def test_ollama_down_stops_the_run_without_a_marker(tmp_path):
    env = Env(tmp_path)
    env.agent_status, env.agent_error = "api_error", "ConnectError: [Errno 61] Connection refused"
    with pytest.raises(M.OllamaUnreachable):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    assert not (out / "cases" / f"{A}.json").exists()


def test_other_api_errors_are_outcomes(tmp_path):
    env = Env(tmp_path)
    env.agent_status, env.agent_error = "api_error", "HTTPStatusError: 400 context window full"
    out = env.go().out_dir
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert m["end_reason"] == "no_diagnosis" and m["attempts"][1]["status"] == "api_error"


def test_the_driver_never_writes_the_sweep_cost_log(tmp_path):
    env = Env(tmp_path)
    seen = []
    def factory(cid, spec, cost_log):
        seen.append(Path(cost_log.path))
        return env.factory(cid, spec, cost_log)
    out = env.go(diagnose_factory=factory).out_dir
    assert seen and all(p == out / "cost_log.jsonl" for p in seen)
    assert not (env.sweep / "cost_log.jsonl").exists()
