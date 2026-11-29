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
from opspilot.agent.loop import run_seed
from opspilot.agent.models import Usage
from opspilot.audit.log import parse_audit
from opspilot.audit.replay import replay_audit
from opspilot.eval import adapters as ad
from opspilot.eval import io as eval_io
from opspilot.eval.errors import ReservedFileError
from opspilot.router import main_arm as M
from opspilot.tools.interface import INTERFACE_VERSION
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, CheckResult, configured_checks

from .test_pilot import _ranking, _run

MK = "example"
A, B_, C_, R = "ma-alpha", "ma-bravo", "ma-charlie", "ma-reserved"     # synthetic, unit tests only
CASES = [A, B_, C_, R]
EXTRA = "ma-extra"                                                    # a dev case with no stored run
CUR = acfg.AGENT_VERSION
SPEC = ModelSpec(key=MK, provider="ollama", model_id="fake:1b", input_per_mtok=0.0, output_per_mtok=0.0,
                 cache_read_per_mtok=None, cache_write_per_mtok=None, effort=None)


@pytest.fixture(autouse=True)
def ma_dev_ids(monkeypatch):
    real = eval_io.dev_case_ids()
    monkeypatch.setattr(eval_io, "dev_case_ids", lambda: frozenset(real | set(CASES) | {EXTRA}))


def _check(cid):
    """check1 fails on attempt 1 of case A only (so A is rejected, then retried); everything else passes."""
    def fn(case_id, run, cfg_path, ctx):
        bad = cid == "check1" and case_id == A and run["attempt"] == 1
        return CheckResult(check_id=cid, status="fail" if bad else "pass", reason="fake", evidence_ids_used=[],
                           missing_evidence=[])
    return fn


CHECKS = {c: _check(c) for c in configured_checks(CONFIG_PATH)["opspilot"]}


def _ollama(cid, attempt, *, num_predict=True, n_req=1):
    o = {"digest": "d" * 64, "seed": run_seed("agent", cid, 1, attempt), "temperature": 1.0,
         "prompt_tokens": [[10, 0]] * n_req}
    if num_predict:
        o["num_predict"] = 5000
    return o


class Env:
    def __init__(self, tmp_path, cases=CASES, reserved=(R,), sweep_agent=CUR, pilot=(B_,)):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.tmp = tmp_path
        self.cases = tmp_path / "cases.csv"
        self.cases.write_text("case_id\n" + "".join(f"{c}\n" for c in cases))
        self.reserved = tmp_path / "reserved_remeasure.json"
        self.reserved.write_text(json.dumps(sorted(reserved)))
        self.eval_cfg = tmp_path / "eval.toml"
        self.pilot = tmp_path / "pilot_cases.json"
        self.pilot.write_text(json.dumps(sorted(pilot)))
        sha = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()
        self.eval_cfg.write_text(f'[reserved]\nsha256 = "{sha(self.reserved)}"\n[pilot]\nsha256 = "{sha(self.pilot)}"\n')
        self.sweep = tmp_path / "sweep-x"
        (self.sweep / MK).mkdir(parents=True)
        (self.sweep / "manifest.json").write_text(json.dumps(
            {"kind": "agent_sweep", "models": [{"key": MK}], "n_cases": len(cases), "repeats": 1,
             "roster_frozen": True, "agent_version": sweep_agent}))
        for c in cases:
            self.add_run(_run(c, model_key=MK, agent_version=sweep_agent, interface_version=INTERFACE_VERSION,
                              ollama=_ollama(c, 1, num_predict=sweep_agent == CUR),
                              status="invalid_submission" if c == C_ else "submitted"))
        self.root = tmp_path / "verifier"
        self.baro_calls, self.diag_calls, self.preflights = [], [], 0
        self.agent_status = "submitted"
        self.agent_error = None
        self.crash_on = None
        self.interrupt_on = None
        self.interrupt_with = KeyboardInterrupt
        self.retry_agent = CUR
        self.tamper = None          # a function(run) -> None applied to each retry run record
        self.cost_lines = 1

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
            if self.interrupt_on == (cid, attempt):
                raise self.interrupt_with("simulated interruption")
            run = _run(cid, model_key=MK, agent_version=self.retry_agent, status=self.agent_status,
                       interface_version=INTERFACE_VERSION, ollama=_ollama(cid, attempt))
            run.update(run_id=f"retry-{cid}-a{attempt}-{len(self.diag_calls)}", attempt=attempt, error=self.agent_error)
            run.pop("repeat", None)
            for _ in range(self.cost_lines):
                cost_log.record(spec=spec, usage=Usage(), run_id=run["run_id"], case_id=cid, role="agent",
                                request_id=None, latency_s=0.0)
            if self.tamper:
                self.tamper(run)
            return run
        return diagnose

    def preflight(self, spec):
        self.preflights += 1
        return {"base_url": "fake", "model": spec.model_id, "digest": None}

    def go(self, **over):
        kw = {"model_key": MK, "sweep_dir": self.sweep, "cases_path": self.cases, "root": self.root,
              "include_reserved": True, "eval_config_path": self.eval_cfg, "reserved_path": self.reserved,
              "pilot_path": self.pilot, "checks": CHECKS, "baro": self.baro, "store": P.StoreContext(tools=object()),
              "diagnose_factory": self.factory, "preflight": self.preflight, "spec": SPEC}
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
        # #119 (D): a ReplayReport is always truthy; assert what it found (Sonika)
        assert rep.matches and rep.complete, rep.to_dict()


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
    with pytest.raises(Exception, match="matches no agent run|sent_back"):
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
    env = Env(tmp_path, sweep_agent="0.7.1")
    env.retry_agent = "0.8.1"
    out = env.go(allow_agent_mismatch=True).out_dir
    m = json.loads((out / "driver_manifest.json").read_text())
    assert m["agent_mismatch"]["sweep_agent_version"] == "0.7.1"
    assert m["agent_mismatch"]["retry_agent_version"] == "0.8.1"
    assert m["flags"]["allow_agent_mismatch"] is True
    assert env.diag_calls == [(A, 2)]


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
    env.cases.write_text("case_id\n" + "".join(f"{c}\n" for c in [*CASES, EXTRA]))
    env.add_run(_run(EXTRA, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION,
                     ollama=_ollama(EXTRA, 1)))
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
    env.interrupt_on = (A, 2)
    with pytest.raises(KeyboardInterrupt):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    assert not (out / "cases" / f"{A}.json").exists() and (out / "audit" / A).is_dir()
    env.interrupt_on = None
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


# ---------------------------------------------------------------- Adhi's agent-side requirements (2026-11-26)


def test_retry_seed_is_its_own_and_recorded(tmp_path):
    env = Env(tmp_path)
    out = env.go().out_dir
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    s1, s2 = (a["seed"] for a in m["attempts"])
    assert s2 == run_seed("agent", A, 1, 2) and s2 != s1


def test_retry_that_copies_attempt_1_seed_is_refused(tmp_path):
    env = Env(tmp_path)
    env.tamper = lambda r: r["ollama"].update(seed=run_seed("agent", A, 1, 1))
    with pytest.raises(M.MainArmError, match="seed"):
        env.go()


@pytest.mark.parametrize("field", M.OLLAMA_FIELDS)
def test_retry_without_an_ollama_field_is_refused(tmp_path, field):
    env = Env(tmp_path)
    env.tamper = lambda r: r["ollama"].pop(field)
    with pytest.raises(M.MainArmError, match=field):
        env.go()


def test_retry_with_another_interface_version_is_refused(tmp_path):
    env = Env(tmp_path)
    env.tamper = lambda r: r.update(interface_version="0.0.1")
    with pytest.raises(M.MainArmError, match="interface_version"):
        env.go()


def test_every_model_request_needs_a_cost_log_line(tmp_path):
    env = Env(tmp_path)
    env.cost_lines = 0
    with pytest.raises(M.MainArmError, match="cost-log"):
        env.go()


def test_attempt_1_without_ollama_facts_is_refused_before_any_output(tmp_path):
    env = Env(tmp_path)
    run = json.loads((env.sweep / MK / f"{A}.json").read_text())
    run["ollama"].pop("seed")
    env.add_run(run)
    with pytest.raises(M.MainArmError, match="seed"):
        env.go()
    assert not env.root.exists() and env.baro_calls == []


def test_pilot_cases_are_recorded_in_the_manifest(tmp_path):
    env = Env(tmp_path, pilot=(B_, EXTRA))
    m = json.loads((env.go().out_dir / "driver_manifest.json").read_text())
    assert m["pilot"]["included"] is True and m["pilot"]["n_in_cases"] == 1
    env2 = Env(tmp_path / "two", pilot=(EXTRA,))
    assert json.loads((env2.go().out_dir / "driver_manifest.json").read_text())["pilot"]["included"] is False


# ---------------------------------------------------------------- D16 (5): the only re-run path


def test_ctrl_c_mid_case_is_infrastructure_and_rerun_with_the_same_seed(tmp_path):
    env = Env(tmp_path)
    env.interrupt_on = (A, 2)
    with pytest.raises(KeyboardInterrupt):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    assert json.loads((out / "interrupted" / f"{A}.json").read_text())["kind"] == "infrastructure"
    env.interrupt_on = None
    res = env.go(resume=True)
    assert A in res.abandoned and not (out / "interrupted" / f"{A}.json").exists()
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert m["rerun_of"] and m["attempts"][1]["seed"] == run_seed("agent", A, 1, 2)


def test_ollama_down_is_infrastructure_and_rerun(tmp_path):
    # #119 (B): Ollama down means no model request was made: no prompt_tokens and no cost-log line
    env = Env(tmp_path)
    env.agent_status, env.agent_error = "api_error", "ConnectError: [Errno 61] Connection refused"
    env.cost_lines = 0
    env.tamper = lambda r: r["ollama"].update(prompt_tokens=[])
    with pytest.raises(M.OllamaUnreachable):
        env.go()
    env.agent_status, env.agent_error, env.cost_lines, env.tamper = "submitted", None, 1, None
    res = env.go(resume=True)
    assert A in res.abandoned and A in res.done_now


def test_a_case_stopped_by_an_error_is_never_rerun(tmp_path):
    env = Env(tmp_path)
    env.crash_on = (A, 2)
    with pytest.raises(RuntimeError):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    assert json.loads((out / "interrupted" / f"{A}.json").read_text())["kind"] == "error"
    env.crash_on = None
    n = len(env.diag_calls)
    with pytest.raises(M.MainArmError, match="not re-run"):
        env.go(resume=True)
    assert len(env.diag_calls) == n and (out / "audit" / A).is_dir()


def test_a_hard_kill_leaves_no_marker_and_counts_as_infrastructure(tmp_path):
    env = Env(tmp_path)
    env.interrupt_on = (A, 2)
    with pytest.raises(KeyboardInterrupt):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    (out / "interrupted" / f"{A}.json").unlink()        # as if the process had been killed
    env.interrupt_on = None
    res = env.go(resume=True)
    idx = json.loads((out / "abandoned" / "index.jsonl").read_text().splitlines()[0])
    assert A in res.abandoned and "killed" in idx["interruption"]["detail"]


def test_case_subset_ignores_other_cases_files_but_not_repeat_files(tmp_path):
    env = Env(tmp_path)
    res = env.go(cases_path=None, case_ids=[B_])
    assert res.done_now == [B_] and env.baro_calls == [B_]
    env2 = Env(tmp_path / "two")
    (env2.sweep / MK / f"{A}.r2.json").write_text("{}")
    with pytest.raises(M.MainArmError, match="not an attempt-1, repeat-1"):
        env2.go(cases_path=None, case_ids=[B_])


def test_ollama_preflight_failure_writes_nothing(tmp_path):
    env = Env(tmp_path)
    def down(spec):
        raise M.OllamaUnreachable("down")
    with pytest.raises(M.OllamaUnreachable):
        env.go(preflight=down)
    assert not env.root.exists()


def test_main_restores_sigint_and_maps_sigterm(monkeypatch):
    import signal
    seen = {}
    def fake(**kw):
        seen["int"] = signal.getsignal(signal.SIGINT)
        seen["term"] = signal.getsignal(signal.SIGTERM)
        raise KeyboardInterrupt
    old_int, old_term = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, signal.SIG_IGN)               # as inherited by a background job
    monkeypatch.setattr(M, "run_main_arm", fake)
    try:
        assert M.main(["--sweep-dir", "x", "--model-key", MK]) == 130
    finally:
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)
    assert seen["int"] is signal.default_int_handler and callable(seen["term"])
    with pytest.raises(M.Terminated):
        seen["term"](signal.SIGTERM, None)


# ---------------------------------------------------------------- Sonika's #100 requests


def test_retry_run_records_carry_repeat_1(tmp_path):
    env = Env(tmp_path)
    out = env.go().out_dir
    (f,) = (out / "runs" / A).glob("*.json")
    assert json.loads(f.read_text())["repeat"] == 1


@pytest.mark.parametrize("bad", [None, 2, True])
def test_a_retry_without_repeat_1_is_refused(bad):
    run = _run(A, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION, ollama=_ollama(A, 2))
    run.update(attempt=2, run_id="r2", previous_run_id="r1")
    if bad is None:
        run.pop("repeat")
    else:
        run["repeat"] = bad
    agent = {"agent_version": CUR, "interface_version": INTERFACE_VERSION}
    cost = [{"run_id": "r2"}]
    assert any("repeat" in e for e in M.check_retry_run(run, case_id=A, agent=agent, cost_lines=cost,
                                                          attempt1_seed=None, previous_run_id="r1"))
    run["repeat"] = 1
    assert M.check_retry_run(run, case_id=A, agent=agent, cost_lines=cost, attempt1_seed=None,
                             previous_run_id="r1") == []


@pytest.mark.parametrize("exc,cause", [(KeyboardInterrupt, "sigint"), (M.Terminated, "sigterm"),
                                       (M.OllamaUnreachable, "ollama_unreachable")])
def test_each_abandonment_is_logged_with_its_cause(tmp_path, exc, cause):
    env = Env(tmp_path)
    env.interrupt_on, env.interrupt_with = (A, 2), exc
    with pytest.raises(exc):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    assert json.loads((out / "interrupted" / f"{A}.json").read_text())["cause"] == cause
    env.interrupt_on = None
    res = env.go(resume=True)
    (entry,) = [json.loads(line) for line in (out / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert entry["cause"] == cause
    ab = res.summary["abandonments"]
    assert ab["total"] == 1 and ab["by_cause"][cause] == 1 and sum(ab["by_cause"].values()) == 1


def test_hard_kill_cause_and_counts_add_up_over_several_abandonments(tmp_path):
    env = Env(tmp_path)
    env.interrupt_on = (A, 2)
    with pytest.raises(KeyboardInterrupt):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    (out / "interrupted" / f"{A}.json").unlink()                  # as if killed: no marker
    env.interrupt_with = M.Terminated
    with pytest.raises(M.Terminated):
        env.go(resume=True)                                         # abandons (hard_kill), then SIGTERM again
    env.interrupt_on = None
    res = env.go(resume=True)                                       # abandons (sigterm), then completes
    causes = [json.loads(line)["cause"] for line in (out / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert causes == ["hard_kill", "sigterm"]
    assert res.summary["abandonments"]["by_cause"] == {"ollama_unreachable": 0, "sigint": 0, "sigterm": 1,
                                                       "hard_kill": 1}
    assert res.summary["abandonments"]["n_cases"] == 1


def test_an_error_is_never_an_abandonment(tmp_path):
    env = Env(tmp_path)
    env.crash_on = (A, 2)
    with pytest.raises(RuntimeError):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    m = json.loads((out / "interrupted" / f"{A}.json").read_text())
    assert m["kind"] == "error" and m["cause"] is None
    with pytest.raises(M.MainArmError, match="not re-run"):
        env.go(resume=True)
    assert not (out / "abandoned").exists()


def test_interruption_cause_rejects_other_exceptions():
    with pytest.raises(TypeError):
        M.interruption_cause(RuntimeError("bug"))


DRYRUN = Path(__file__).resolve().parents[1] / "splits" / "dryrun_cases.csv"
DRYRUN_SHA256 = "e2f05d814ff1d7fe7e1aa9a91eb9e2e13f4a39c9c795128e8171f744e76ce812"   # docs/verifier/MAIN_ARM.md


def test_committed_dryrun_case_list():
    # the real reserved file is read for case IDs only (no labels in it)
    assert hashlib.sha256(DRYRUN.read_bytes()).hexdigest() == DRYRUN_SHA256
    ids = eval_io.load_split(DRYRUN)
    reserved = P.load_reserved()
    sweep = set(eval_io.load_split(DRYRUN.parent / "dev_sweep60.csv"))
    assert len(ids) == 53 and not set(ids) & reserved
    assert set(ids) == sweep - reserved


# ---------------------------------------------------------------- Adhi's #100 review: blocker and point C


class _DownHTTP:
    """Ollama is not running: every request raises httpx.ConnectError, as a real httpx.Client does."""
    def __init__(self):
        self.calls = []

    def get(self, url, **kw):
        import httpx
        self.calls.append(("GET", url))
        raise httpx.ConnectError("[Errno 61] Connection refused")

    def post(self, url, **kw):
        import httpx
        self.calls.append(("POST", url))
        raise httpx.ConnectError("[Errno 61] Connection refused")


def test_ollama_down_under_a_pinned_digest_is_infrastructure_through_a_real_session(tmp_path, monkeypatch):
    """Adhi's blocker: with a pinned roster digest, Ollama down at the start of a retry ends the run as
    "RuntimeError: Could not read the digest ... (ConnectError: ...)". Through the real make_diagnose, run_agent and
    OllamaSession (only the HTTP client and the evidence backend are fakes), it must stop the run as an
    infrastructure interruption, not mark the case error, and --resume must redo it with the same seeds."""
    from dataclasses import replace

    from opspilot.agent import guards
    from opspilot.agent.integration import make_diagnose
    from opspilot.agent.models import OllamaSession

    from .test_agent import FakeBackend
    monkeypatch.setattr(guards, "dev_case_ids", eval_io.dev_case_ids)    # run_agent's own dev guard, same ids
    pinned = replace(SPEC, digest="ab" * 32)
    env = Env(tmp_path)
    http = _DownHTTP()
    errors = []

    def real_factory(cid, spec, cost_log):
        d = make_diagnose(cid, spec=spec, max_cost_usd=None, cost_log=cost_log,
                          backend_factory=lambda rid: FakeBackend(),
                          session_factory=lambda sp, system, tools, mt: OllamaSession(sp, system, tools, mt,
                                                                                      client=http))

        def diagnose(attempt, feedback, prev):
            rec = d(attempt, feedback, prev)
            errors.append(rec.get("error"))
            return rec
        return diagnose
    with pytest.raises(M.OllamaUnreachable):
        env.go(spec=pinned, diagnose_factory=real_factory)
    # the real error is the wrapped one, and it is not at the start of the message
    assert errors and errors[0].startswith("RuntimeError: Could not read the digest") and "ConnectError:" in errors[0]
    assert http.calls and all(u.endswith("/api/tags") for _, u in http.calls)      # no chat request was made
    out = next((env.root / "main_arm").iterdir())
    mark = json.loads((out / "interrupted" / f"{A}.json").read_text())
    assert mark["kind"] == "infrastructure" and mark["cause"] == "ollama_unreachable"
    assert not (out / "cases" / f"{A}.json").exists()                               # no done marker
    # Ollama back: --resume abandons the partial case and completes it from attempt 1 with the same seeds
    res = env.go(spec=pinned, resume=True)
    assert A in res.abandoned and A in res.done_now
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert m["attempts"][1]["seed"] == run_seed("agent", A, 1, 2)
    idx = json.loads((out / "abandoned" / "index.jsonl").read_text().splitlines()[0])
    assert idx["cause"] == "ollama_unreachable" and res.summary["abandonments"]["by_cause"]["ollama_unreachable"] == 1


@pytest.mark.parametrize("error, down", [
    ("ConnectError: [Errno 61] Connection refused", True),
    ("ConnectTimeout: timed out", True),
    (("RuntimeError: Could not read the digest of 'gpt-oss:20b' from Ollama (ConnectError: [Errno 61] Connection "
      "refused); the roster pins f38aa0c53da5"), True),
    ("RuntimeError: Could not read the digest of 'x' from Ollama (ConnectTimeout: timed out); the roster pins ab", True),
    ("ContextLimitError: the prompt fills the context window", False),
    ("ReadError: connection reset mid-reply", False),            # mid-reply: an outcome (Adhi's point B)
    ("RuntimeError: Ollama serves 'x' with digest 000000000000, but the frozen roster pins ab", False),
    ("HTTPStatusError: 500 MyConnectError: x", False),
    (None, False),
])
def test_connection_error_is_matched_anywhere_in_the_message(error, down):
    assert M.is_connection_error(error) is down


def test_a_missing_attempt_1_run_is_refused_up_front_and_never_marked_done(tmp_path):
    """Adhi's point C: a case with no stored attempt-1 run must not get a done marker (it would be skipped for
    good). The driver refuses before writing anything and names the case."""
    env = Env(tmp_path)
    (env.sweep / MK / f"{B_}.json").unlink()
    with pytest.raises(M.MainArmError, match=rf"no stored attempt-1 run.*{B_}.*Complete the sweep"):
        env.go()
    assert not env.root.exists() and env.baro_calls == [] and env.preflights == 0
    # once the sweep is complete the run goes through, and B is a normal case
    env.add_run(_run(B_, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION,
                     ollama=_ollama(B_, 1)))
    res = env.go()
    assert B_ in res.done_now
    assert json.loads((res.out_dir / "cases" / f"{B_}.json").read_text())["end_reason"] != "no_stored_run"


def test_a_missing_reserved_attempt_1_run_is_refused_without_its_name(tmp_path):
    env = Env(tmp_path)
    (env.sweep / MK / f"{R}.json").unlink()
    with pytest.raises(M.MainArmError, match="1 reserved, not named") as e:
        env.go()
    assert R not in str(e.value) and not env.root.exists()


def test_a_run_that_disappears_mid_run_is_an_error_not_done(tmp_path):
    env = Env(tmp_path)
    real = env.baro

    def baro(case_id, cfg, ctx):              # B's file goes away after the up-front check
        if case_id == A:
            (env.sweep / MK / f"{B_}.json").unlink()
        return real(case_id, cfg, ctx)
    with pytest.raises(M.MainArmError, match="disappeared"):
        env.go(baro=baro)
    out = next((env.root / "main_arm").iterdir())
    assert not (out / "cases" / f"{B_}.json").exists()
    assert json.loads((out / "interrupted" / f"{B_}.json").read_text())["kind"] == "error"


# ---------------------------------------------------------------- #101/#103 review: run-record chain, portable paths


def _crash_free_two_retries(env):
    """Case A rejected at attempts 1 and 2 (check1 fails while attempt < 3), accepted at attempt 3."""
    def check(cid):
        def fn(case_id, run, cfg_path, ctx):
            bad = cid == "check1" and case_id == A and run["attempt"] < 3
            return CheckResult(check_id=cid, status="fail" if bad else "pass", reason="fake", evidence_ids_used=[],
                               missing_evidence=[])
        return fn
    return {c: check(c) for c in configured_checks(CONFIG_PATH)["opspilot"]}


def test_retry_run_records_carry_previous_run_id_at_attempts_2_and_3(tmp_path):
    env = Env(tmp_path)
    res = env.go(checks=_crash_free_two_retries(env))
    out = res.out_dir
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    ids = [a["run_id"] for a in m["attempts"]]
    assert len(ids) == 3 and [v["verdict"] for v in m["verdicts"]] == ["reject", "reject", "accept"]
    saved = {json.loads(f.read_text())["attempt"]: json.loads(f.read_text()) for f in (out / "runs" / A).glob("*.json")}
    assert sorted(saved) == [2, 3]
    assert saved[2]["previous_run_id"] == ids[0] and saved[3]["previous_run_id"] == ids[1]
    # the same chain in the audit log's run records and in the verdict records
    ev = [e for e in parse_audit(next((out / "audit" / A).glob("*.jsonl"))).events if e["event"] == "attempt"]
    assert [e["run_record"].get("previous_run_id") for e in ev[1:]] == ids[:2]
    recs = {json.loads(f.read_text())["diagnosis"]["attempt"]: json.loads(f.read_text())
            for f in (out / "records" / A).glob("*.opspilot.json")}
    assert [recs[k]["diagnosis"]["previous_run_id"] for k in (2, 3)] == ids[:2]
    # the sweep's attempt-1 file is left exactly as the sweep wrote it
    assert "previous_run_id" not in json.loads((env.sweep / MK / f"{A}.json").read_text())


def test_a_conflicting_previous_run_id_from_diagnose_is_refused(tmp_path):
    env = Env(tmp_path)
    env.tamper = lambda run: run.update(previous_run_id="someone-else")
    with pytest.raises(ValueError, match="previous_run_id"):
        env.go()


def test_a_retry_without_previous_run_id_is_refused_by_the_driver_check():
    run = _run(A, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION, ollama=_ollama(A, 2))
    run.update(attempt=2, run_id="r2", repeat=1)
    agent = {"agent_version": CUR, "interface_version": INTERFACE_VERSION}
    kw = {"case_id": A, "agent": agent, "cost_lines": [{"run_id": "r2"}], "attempt1_seed": None}
    assert any("previous_run_id" in e for e in M.check_retry_run(run, previous_run_id="r1", **kw))
    run["previous_run_id"] = "r0"
    assert any("previous_run_id" in e for e in M.check_retry_run(run, previous_run_id="r1", **kw))
    run["previous_run_id"] = "r1"
    assert M.check_retry_run(run, previous_run_id="r1", **kw) == []


def test_abandoned_index_paths_are_relative_to_the_run_root(tmp_path):
    env = Env(tmp_path)
    env.interrupt_on = (A, 2)
    with pytest.raises(KeyboardInterrupt):
        env.go()
    env.interrupt_on = None
    res = env.go(resume=True)
    out = res.out_dir
    raw = (out / "abandoned" / "index.jsonl").read_text()
    assert str(tmp_path) not in raw and str(Path.home()) not in raw
    e = json.loads(raw.splitlines()[0])
    for p in [e["to"], *e["moved"]]:
        assert not Path(p).is_absolute() and p.startswith(f"abandoned/{A}/") and (out / p).exists()
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert m["rerun_of"] == e["to"]


# ---------------------------------------------------------------- #119 (Sonika): D16 (5) resume bugs from the #100 review


def _abandoned_files(out: Path) -> list[str]:
    d = out / "abandoned"
    return sorted(f.relative_to(d).as_posix() for f in d.rglob("*") if f.is_file()) if d.is_dir() else []


def test_119a_interrupted_at_attempt_3_keeps_the_saved_attempt_2(tmp_path):
    """(A) check1 fails attempts 1 and 2 (max_retries = 2); interrupted at (A,3). --resume must re-verify and log
    the saved attempt-2 run without calling diagnose for it, then continue at attempt 3."""
    env = Env(tmp_path)
    checks = _crash_free_two_retries(env)
    env.interrupt_on = (A, 3)
    with pytest.raises(KeyboardInterrupt):
        env.go(checks=checks)
    out = next((env.root / "main_arm").iterdir())
    (saved,) = (out / "runs" / A).glob("*.json")
    saved_bytes = saved.read_bytes()
    env.interrupt_on = None
    res = env.go(checks=checks, resume=True)
    assert env.diag_calls == [(A, 2), (A, 3), (A, 3)]
    assert A in res.done_now and A in res.resumed and A not in res.abandoned
    # nothing from runs/ in abandoned/; the saved attempt-2 file is the one the done marker lists, unchanged
    assert not [f for f in _abandoned_files(out) if f.count("/") >= 3 and f.split("/")[2] == "runs"]
    assert {f.split("/")[2] for f in _abandoned_files(out) if f.count("/") >= 3} == {"audit", "records"}
    assert saved.read_bytes() == saved_bytes
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert [a["attempt"] for a in m["attempts"]] == [1, 2, 3]
    assert m["attempts"][1]["run_id"] == saved.stem and m["resumed_at_attempt"] == 3
    assert [v["verdict"] for v in m["verdicts"]] == ["reject", "reject", "accept"]
    assert saved.relative_to(out).as_posix() in m["files"]
    # the harness reads one chain; the new audit log replays and is complete
    agent = eval_io.load_records(env.sweep / MK) + eval_io.load_records(out / "runs")
    ad.verdict_rows(eval_io.load_records(out / "records"), ad.parse_agent_runs(agent, assume_first_repeat=True),
                    CASES, config_archive_dir=out / "configs", verifier_config=CONFIG_PATH)
    (log,) = (out / "audit" / A).glob("*.jsonl")
    rep = replay_audit(log, root=out)
    assert rep.matches and rep.complete, rep.to_dict()
    # the interruption is still logged with its cause, as a resume, not a re-run from attempt 1
    (e,) = [json.loads(line) for line in (out / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert e["cause"] == "sigint" and e["action"] == "resumed" and e["kept_run_ids"] == [saved.stem]
    ab = res.summary["abandonments"]
    assert ab["by_action"] == {"rerun_from_attempt_1": 0, "resumed": 1} and ab["by_cause"]["sigint"] == 1


def test_119a_a_saved_run_the_loop_would_not_reach_is_refused(tmp_path):
    """Re-verification must reproduce the original route: a saved attempt-2 run after an attempt 1 that now
    verifies as final means the checks changed; the case is an error, never silently re-run."""
    env = Env(tmp_path)
    env.interrupt_on = (A, 3)
    with pytest.raises(KeyboardInterrupt):
        env.go(checks=_crash_free_two_retries(env))
    env.interrupt_on = None
    def passing(cid):
        def fn(case_id, run, cfg_path, ctx):
            return CheckResult(check_id=cid, status="pass", reason="fake", evidence_ids_used=[], missing_evidence=[])
        return fn
    all_pass = {c: passing(c) for c in CHECKS}
    with pytest.raises(ValueError, match="saved run"):
        env.go(checks=all_pass, resume=True)               # attempt 1 is now accepted: the saved attempt 2 is unused
    out = next((env.root / "main_arm").iterdir())
    assert json.loads((out / "interrupted" / f"{A}.json").read_text())["kind"] == "error"
    assert len(list((out / "runs" / A).glob("*.json"))) == 1


def test_119b_connect_error_after_a_model_request_is_an_outcome(tmp_path):
    """(B) a ConnectError after one real request (prompt_tokens and a cost-log line) is a recorded api_error:
    the case ends as no_diagnosis and is not abandoned."""
    env = Env(tmp_path)
    env.agent_status, env.agent_error = "api_error", "ConnectError: dropped mid-stream"
    res = env.go()                                         # prompt_tokens [[10, 0]] and one cost line (defaults)
    out = res.out_dir
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert A in res.done_now and m["end_reason"] == "no_diagnosis" and m["attempts"][1]["status"] == "api_error"
    assert not (out / "abandoned").exists() and not (out / "interrupted" / f"{A}.json").exists()
    assert res.summary["abandonments"]["total"] == 0
    env.diag_calls.clear()
    assert env.go(resume=True).abandoned == [] and env.diag_calls == []


@pytest.mark.parametrize("prompt_tokens, cost_lines", [([[10, 0]], 0), ([], 1)])
def test_119b_either_sign_of_a_request_keeps_the_run(tmp_path, prompt_tokens, cost_lines):
    # only prompt_tokens or only a cost line: a request was made, so it is not "unreachable". The driver's
    # one-line-per-request check then refuses the mismatch (rule 7.3); the run is never discarded.
    env = Env(tmp_path)
    env.agent_status, env.agent_error = "api_error", "ConnectError: dropped mid-stream"
    env.cost_lines = cost_lines
    env.tamper = lambda r: r["ollama"].update(prompt_tokens=prompt_tokens)
    with pytest.raises(M.MainArmError, match="cost-log"):
        env.go()


def test_119c_a_cut_off_cost_log_line_is_set_aside_and_the_resume_completes(tmp_path):
    """(C) a kill mid-write leaves a last cost-log line with no newline. --resume cuts it off, keeps its bytes in
    cost_log.cutoff-<stamp>.txt, logs it in resumes.jsonl and completes the case."""
    env = Env(tmp_path)
    env.interrupt_on = (A, 2)
    with pytest.raises(KeyboardInterrupt):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    log = out / "cost_log.jsonl"
    good = b'{"ts": "x", "run_id": "earlier", "case_id": "ma-other", "cost_usd": 0.0, "price_missing": false}\n'
    frag = b'{"ts": "2026-11-28T10:00:00+00:00", "run_id": "retry-ma-al'
    log.write_bytes(good + frag)
    env.interrupt_on = None
    res = env.go(resume=True)
    assert A in res.done_now
    from opspilot.agent.cost import CostLog
    entries = CostLog(log).entries()                    # every line parses again
    assert entries[0]["run_id"] == "earlier" and log.read_bytes().startswith(good)
    (e,) = [json.loads(line)["cost_log_fragment"] for line in (out / "resumes.jsonl").read_text().splitlines()
            if "cost_log_fragment" in line]
    assert e["bytes"] == len(frag) and e["sha256"] == hashlib.sha256(frag).hexdigest()
    assert e["moved_to"].startswith("cost_log.cutoff-") and (out / e["moved_to"]).read_bytes() == frag
    # a clean log is left alone on the next resume
    env.go(resume=True)
    assert sum("cost_log_fragment" in line for line in (out / "resumes.jsonl").read_text().splitlines()) == 1


def test_119ab_ollama_down_at_attempt_3_keeps_attempt_2_and_redoes_3_with_its_seed(tmp_path):
    # A + B together: attempt 3 made no request (Ollama down); on --resume it is set aside (the only run file
    # that moves), the saved attempt 2 is kept, and attempt 3 is redone with the same seed.
    env = Env(tmp_path)
    checks = _crash_free_two_retries(env)
    def down_at_3(run):
        if run["attempt"] == 3:
            run.update(status="api_error", error="ConnectError: [Errno 61] Connection refused")
            run["ollama"]["prompt_tokens"] = []
    env.tamper = down_at_3
    lines = env.cost_lines
    def factory(cid, spec, cost_log):
        inner = env.factory(cid, spec, cost_log)
        def diagnose(attempt, feedback, prev):
            env.cost_lines = 0 if attempt == 3 and env.tamper else lines
            return inner(attempt, feedback, prev)
        return diagnose
    with pytest.raises(M.OllamaUnreachable):
        env.go(checks=checks, diagnose_factory=factory)
    out = next((env.root / "main_arm").iterdir())
    a3 = next(f.stem for f in (out / "runs" / A).glob("*.json") if json.loads(f.read_text())["attempt"] == 3)
    env.tamper = None
    res = env.go(checks=checks, diagnose_factory=factory, resume=True)
    assert env.diag_calls == [(A, 2), (A, 3), (A, 3)] and A in res.resumed
    (e,) = [json.loads(line) for line in (out / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert e["cause"] == "ollama_unreachable" and e["resumed_at_attempt"] == 3 and len(e["kept_run_ids"]) == 1
    assert [f for f in _abandoned_files(out) if f.count("/") >= 3 and f.split("/")[2] == "runs"] == \
        [f"{A}/{Path(e['to']).name}/runs/{a3}.json"]
    m = json.loads((out / "cases" / f"{A}.json").read_text())
    assert m["attempts"][2]["seed"] == run_seed("agent", A, 1, 3) and m["attempts"][2]["status"] == "submitted"


def test_119a_router_saved_runs_must_follow_attempt_1_in_order(tmp_path):
    from opspilot.router.router import run_retry_loop
    run1 = _run(A, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION, ollama=_ollama(A, 1))
    a3 = {**run1, "attempt": 3, "run_id": "r3", "previous_run_id": "r2"}
    with pytest.raises(ValueError, match="expected 2"):
        run_retry_loop(A, lambda *a: pytest.fail("diagnose called"), lambda r: [], root=tmp_path, sweep_run=run1,
                       saved_runs=[a3])


def test_119d_the_replay_assertion_fails_on_a_diff(tmp_path):
    # the assertion D asks for is not vacuous: a changed original record makes rep.matches False
    env = Env(tmp_path)
    out = env.go().out_dir
    rec = next((out / "records" / A).glob("*.a2.opspilot.json"))
    rec.write_text(rec.read_text().replace('"accept"', '"reject"'))
    (log,) = (out / "audit" / A).glob("*.jsonl")
    rep = replay_audit(log, root=out)
    assert bool(rep) and not rep.matches                # truthy either way: why the old assertion never failed


def test_119_a_refused_resume_names_the_case_and_moves_nothing(tmp_path):
    """Sonika (#121): abandon()'s fail-closed refusal names the case (by position and ID) and says what to do;
    nothing of the case is moved."""
    env = Env(tmp_path)
    env.crash_on = (A, 2)
    with pytest.raises(RuntimeError):
        env.go()                                           # an error, not infrastructure: never re-run
    out = next((env.root / "main_arm").iterdir())
    before = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.parent != out)
    with pytest.raises(M.MainArmError, match=rf"\[\d+/{len(CASES)}\] {A}: cannot resume this case\..*not by "
                                             r"infrastructure.*Do not delete them"):
        env.go(resume=True)
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.parent != out) == before
    assert not (out / "abandoned").exists()


def test_119c_the_fragment_is_logged_before_it_is_moved(tmp_path, monkeypatch):
    """Sonika (#121): resumes.jsonl records the fragment before the cutoff file is written, so a crash in between
    cannot leave an unlogged cutoff file; the next --resume logs and cuts it again."""
    env = Env(tmp_path)
    env.interrupt_on = (A, 2)
    with pytest.raises(KeyboardInterrupt):
        env.go()
    out = next((env.root / "main_arm").iterdir())
    log = out / "cost_log.jsonl"
    good = b'{"ts": "x", "run_id": "earlier", "case_id": "ma-other", "cost_usd": 0.0, "price_missing": false}\n'
    frag = b'{"ts": "2026-11-28T10:00:00+00:00", "run_id": "retry-ma-al'
    log.write_bytes(good + frag)
    env.interrupt_on = None
    real_open = open

    def crash_on_cutoff(file, mode="r", *a, **k):          # dies writing the cutoff file
        if "cost_log.cutoff-" in str(file) and "x" in mode:
            raise KeyboardInterrupt("killed between the log line and the cut")
        return real_open(file, mode, *a, **k)
    monkeypatch.setattr("builtins.open", crash_on_cutoff)
    with pytest.raises(KeyboardInterrupt):
        env.go(resume=True)
    monkeypatch.setattr("builtins.open", real_open)
    lines = [json.loads(x) for x in (out / "resumes.jsonl").read_text().splitlines() if "cost_log_fragment" in x]
    assert len(lines) == 1 and not list(out.glob("cost_log.cutoff-*")) and log.read_bytes().endswith(frag)
    res = env.go(resume=True)                               # logged and cut again, then the case completes
    assert A in res.done_now
    lines = [json.loads(x)["cost_log_fragment"] for x in (out / "resumes.jsonl").read_text().splitlines()
             if "cost_log_fragment" in x]
    assert len(lines) == 2 and (out / lines[1]["moved_to"]).read_bytes() == frag
    assert not log.read_bytes().endswith(frag)
