"""Held-out mode of the main-arm driver (owner Rohit): opspilot.router.main_arm --held-out.

Fixture data only, with #104's `world` fixture (tests/test_verifier_held_out.py): dev and test split files in
tmp_path with made-up IDs ("fixture-heldout-…"), a faked committed M2 freeze record, a fake reserved list, a temp
verifier dir, and label loaders that fail the test if anything calls them. Adhi's real open_held_out and
assert_cases_allowed run on top. No real test case, no label, no store, no model.
"""
import hashlib
import json

import pytest

from opspilot.agent import config as acfg
from opspilot.agent import guards
from opspilot.agent.loop import run_seed
from opspilot.agent.models import Usage
from opspilot.router import main_arm as M
from opspilot.tools.interface import INTERFACE_VERSION
from opspilot.verifier import held_out as H
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, CheckResult, configured_checks

from .test_pilot import _ranking, _run
from .test_verifier_held_out import (  # noqa: F401  (world is a fixture)
    DEV_ID, MK, REC, TEST_IDS, _break_freeze, _claim_agent_sweep, _git, world)

CUR = acfg.AGENT_VERSION
SPEC = acfg.MODELS[MK]
FIRST = TEST_IDS[0]                     # rejected at attempt 1 by the fake check 1, then retried


def _ollama(cid, attempt):
    return {"digest": "d" * 64, "seed": run_seed("agent", cid, 1, attempt), "temperature": 1.0, "num_predict": 5000,
            "prompt_tokens": [[10, 0]]}


class HO:
    """A held-out world on top of #104's fixture: the agent's held-out sweep, fake checks, BARO and agent that run
    the real split guard with the pass they are handed, and record it."""

    def __init__(self, world, *, record=REC, held_out_sweep=True):  # noqa: F811
        tmp = world["tmp"]
        self.world, self.tmp = world, tmp
        self.sweep = tmp / "heldout-sweep"
        (self.sweep / MK).mkdir(parents=True)
        m = {"kind": "agent_sweep", "models": [{"key": MK}], "n_cases": len(TEST_IDS), "repeats": 1,
             "roster_frozen": True, "agent_version": CUR}
        if held_out_sweep:
            m["held_out"] = {"freeze_record_sha256": record, "started_at": "2026-12-03T00:00:00+00:00"}
        (self.sweep / "manifest.json").write_text(json.dumps(m))
        if held_out_sweep:
            _claim_agent_sweep(world["repo"], self.sweep.name, record)
        for c in TEST_IDS:
            (self.sweep / MK / f"{c}.json").write_text(json.dumps(
                _run(c, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION, ollama=_ollama(c, 1))))
        self.pilot = tmp / "pilot_cases.json"
        self.pilot.write_text(json.dumps([DEV_ID]))
        self.eval_cfg = tmp / "eval.toml"
        self.eval_cfg.write_text(f'[pilot]\nsha256 = "{hashlib.sha256(self.pilot.read_bytes()).hexdigest()}"\n')
        self.seen = {"checks": [], "baro": [], "agent": []}
        self.break_on = None

    def check(self, check_id):
        def fn(case_id, run, cfg_path, ctx):
            guards.assert_cases_allowed([case_id], ctx.held_out)       # the real split guard
            self.seen["checks"].append((check_id, case_id, ctx.held_out))
            bad = check_id == "check1" and case_id == FIRST and run["attempt"] == 1
            return CheckResult(check_id=check_id, status="fail" if bad else "pass", reason="fake",
                               evidence_ids_used=[], missing_evidence=[])
        return fn

    def baro(self, case_id, cfg, ctx):
        guards.assert_cases_allowed([case_id], ctx.held_out)
        self.seen["baro"].append((case_id, ctx.held_out))
        return _ranking(case_id, cfg)

    def factory(self, cid, spec, cost_log, held_out=None):
        def diagnose(attempt, feedback, prev):
            guards.assert_cases_allowed([cid], held_out)               # what run_agent does first (#101)
            self.seen["agent"].append((cid, attempt, held_out))
            if self.break_on == (cid, attempt):
                _break_freeze(self.world)
            run = _run(cid, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION,
                       ollama=_ollama(cid, attempt))
            run.update(run_id=f"retry-{cid}-a{attempt}", attempt=attempt)
            run.pop("repeat", None)
            cost_log.record(spec=spec, usage=Usage(), run_id=run["run_id"], case_id=cid, role="agent",
                            request_id=None, latency_s=0.0)
            return run
        return diagnose

    def go(self, **over):
        kw = {"model_key": MK, "sweep_dir": self.sweep, "held_out": True, "eval_config_path": self.eval_cfg,
              "pilot_path": self.pilot, "checks": {c: self.check(c) for c in configured_checks(CONFIG_PATH)["opspilot"]},
              "baro": self.baro, "store": P.StoreContext(tools=object()), "diagnose_factory": self.factory,
              "preflight": lambda spec: {"base_url": "fake"}, "spec": SPEC}
        kw.update(over)
        return M.run_main_arm(**kw)


@pytest.fixture
def ho(world, monkeypatch):  # noqa: F811
    # the committed run-once marker goes to a temp "repo" folder; "committed" is faked here and tested for real below
    # (inside world's temp git repo, so the #127 git-history check runs for real)
    monkeypatch.setattr(M, "HELD_OUT_MARKER_DIR", world["repo"] / "docs" / "verifier" / "held_out")
    monkeypatch.setattr(M, "marker_committed", lambda path, repo=None: True)
    return HO(world)


def test_held_out_run_end_to_end(ho, world):  # noqa: F811
    res = ho.go()
    out = res.out_dir
    assert out.parent == H.held_out_root() and out.name.startswith(f"main_arm-{MK}-")
    # every check, BARO and the agent got the pass, and the real guard accepted the test cases with it
    tickets = {t for *_, t in ho.seen["checks"]} | {t for _, t in ho.seen["baro"]} | {t for *_, t in ho.seen["agent"]}
    assert len(tickets) == 1 and next(iter(tickets)).freeze_record_sha256 == REC
    assert sorted(c for c, _ in ho.seen["baro"]) == sorted(TEST_IDS)
    assert [(c, a) for c, a, _ in ho.seen["agent"]] == [(FIRST, 2)]
    m = json.loads((out / "driver_manifest.json").read_text())
    assert m["held_out"]["freeze_record_sha256"] == REC and m["held_out"]["sweep"]["freeze_record_sha256"] == REC
    assert m["cases"]["path"] is None and m["cases"]["ids_sha256"] == H.cases_sha256(TEST_IDS)
    assert m["flags"]["held_out"] is True and m["pilot"]["n_in_cases"] == 0
    marker = json.loads(M.held_out_marker(MK).read_text())
    assert marker["folder"] == out.name and marker["freeze_record_sha256"] == REC       # portable: the name only
    assert str(world["tmp"]) not in M.held_out_marker(MK).read_text()
    assert not (out / H.FOLDER_MANIFEST).exists()                  # the driver claims itself, not via #104's claim
    # (H.marker_path(f"main_arm-{MK}") is the same file as M.held_out_marker(MK) once both sit in the one repo)
    assert not list(world["tmp"].glob("verifier/*.lock"))          # the lock is released
    assert res.summary["held_out"]["freeze_record_sha256"] == REC
    rec = json.loads(next((out / "cases").glob(f"{FIRST}.json")).read_text())
    assert [v["verdict"] for v in rec["verdicts"]] == ["reject", "accept"]


def test_freeze_check_runs_before_the_test_ids_are_read(ho, world, monkeypatch):  # noqa: F811
    order = []
    real = guards._test_case_ids
    monkeypatch.setattr(guards, "_test_case_ids", lambda path: (order.append(world["freeze_calls"]), real(path))[1])
    ho.go()
    assert order and order[0] >= 1


def test_broken_freeze_refuses_before_anything(ho, world, monkeypatch):  # noqa: F811
    _break_freeze(world)

    def boom(path):
        raise AssertionError("the test split was read before the freeze check passed")
    monkeypatch.setattr(guards, "_test_case_ids", boom)
    with pytest.raises(H.HeldOutError):
        ho.go()
    assert not H.held_out_root().exists() and ho.seen == {"checks": [], "baro": [], "agent": []}


def test_reserved_list_is_loaded_after_the_freeze_check(ho, world, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(H, "load_reserved", lambda *a, **k: (calls.append(world["freeze_calls"]), frozenset())[1])
    ho.go()
    assert calls and calls[0] >= 1


def test_a_reserved_test_case_is_refused(ho, monkeypatch):
    monkeypatch.setattr(H, "load_reserved", lambda *a, **k: frozenset({FIRST}))
    with pytest.raises(H.HeldOutError, match="reserved"):
        ho.go()


def test_attempt_1_must_be_the_held_out_sweep_under_the_same_freeze_record(world):  # noqa: F811
    with pytest.raises(H.HeldOutError, match="not a held-out sweep"):
        HO(world, held_out_sweep=False).go()


def test_held_out_sweep_under_another_freeze_record_is_refused(world, tmp_path):  # noqa: F811
    world["tmp"] = tmp_path / "other"
    world["tmp"].mkdir()
    with pytest.raises(H.HeldOutError, match="freeze record differs"):
        HO(world, record="another-record").go()


def test_dev_mode_refuses_a_held_out_sweep(ho):
    with pytest.raises(M.MainArmError, match="held-out sweep"):
        ho.go(held_out=False, case_ids=[DEV_ID])


@pytest.mark.parametrize("over", [{"cases_path": "x.csv"}, {"case_ids": [TEST_IDS[0]]},
                                  {"include_reserved": True}, {"allow_agent_mismatch": True}])
def test_held_out_refuses_case_lists_and_flags(ho, over):
    with pytest.raises(M.MainArmError):
        ho.go(**over)
    assert not H.held_out_root().exists()


def test_runs_once_another_folder_is_refused(ho):
    M.held_out_marker(MK).parent.mkdir(parents=True, exist_ok=True)
    M.held_out_marker(MK).write_text(json.dumps({"folder": "main_arm-other-000000000000", "freeze_record_sha256": REC}))
    with pytest.raises(H.HeldOutError, match="runs once"):
        ho.go()


def test_the_same_folder_resumes(ho):
    ho.go()
    n = len(ho.seen["agent"])
    res = ho.go(resume=True)
    assert len(ho.seen["agent"]) == n and sorted(res.skipped) == sorted(TEST_IDS)


def test_freeze_broken_mid_run_writes_no_record_or_marker(ho):
    ho.break_on = (FIRST, 2)
    with pytest.raises(H.HeldOutError, match="freeze"):
        ho.go()
    out = next(p for p in H.held_out_root().iterdir() if p.is_dir())
    assert not (out / "cases" / f"{FIRST}.json").exists()
    assert not list((out / "records").rglob("*.baro_filter.json"))
    # the attempt-2 run came back after the freeze broke: not saved, not logged, no record for it
    assert not (out / "runs").exists() or not list((out / "runs").rglob("*.json"))
    assert not list((out / "records").rglob("*.a2.*.json"))
    log = next((out / "audit" / FIRST).glob("*.jsonl")).read_text()
    assert '"attempt": 2' not in log
    assert json.loads((out / "interrupted" / f"{FIRST}.json").read_text())["kind"] == "error"


def test_no_label_is_read(ho):
    # world patches every label loader to fail the test; a full run must not touch one
    ho.go()


def test_a_missing_held_out_attempt_1_run_is_refused_before_the_folder_is_claimed(ho):
    """Adhi's #100 point C in held-out mode: refused up front, never marked done, and the run-once folder is not
    claimed, so the completed sweep can still be run."""
    (ho.sweep / MK / f"{FIRST}.json").unlink()
    with pytest.raises(M.MainArmError, match="no stored attempt-1 run"):
        ho.go()
    assert not H.held_out_root().exists() and not M.held_out_marker(MK).exists()
    assert ho.seen == {"checks": [], "baro": [], "agent": []}


# ---------------------------------------------------------------- run once without Adhi's sweep marker (#101/#103 review)


def test_a_fresh_clone_with_the_committed_marker_cannot_start_again(ho):
    """The marker is in the repo; the folder is on another machine. The same derived folder name must not start
    a second held-out run."""
    out = ho.go().out_dir
    import shutil
    shutil.rmtree(out)
    with pytest.raises(H.HeldOutError, match="runs once"):
        ho.go()
    with pytest.raises(H.HeldOutError, match="runs once"):
        ho.go(resume=True)


def test_resume_needs_the_marker_committed(ho, monkeypatch):
    ho.go()
    monkeypatch.setattr(M, "marker_committed", lambda path, repo=None: False)
    with pytest.raises(H.HeldOutError, match="commit"):
        ho.go(resume=True)


def test_resume_needs_the_folder_manifest_under_the_marker_freeze_record(ho):
    out = ho.go().out_dir
    m = json.loads((out / "driver_manifest.json").read_text())
    m["held_out"]["freeze_record_sha256"] = "another-record"
    (out / "driver_manifest.json").write_text(json.dumps(m))
    with pytest.raises(H.HeldOutError, match="manifest is not under the marker's freeze record"):
        ho.go(resume=True)


def test_marker_under_another_freeze_record_is_refused(ho):
    out = ho.go().out_dir
    mk = M.held_out_marker(MK)
    e = json.loads(mk.read_text())
    e["freeze_record_sha256"] = "another-record"
    mk.write_text(json.dumps(e))
    with pytest.raises(H.HeldOutError, match="freeze record changed"):
        ho.go(resume=True)
    assert out.is_dir()


def test_a_crash_between_manifest_and_marker_is_claimed_on_resume(ho):
    out = ho.go().out_dir
    started = json.loads(M.held_out_marker(MK).read_text())["started_at"]
    M.held_out_marker(MK).unlink()
    ho.go(resume=True)
    e = json.loads(M.held_out_marker(MK).read_text())
    assert e["folder"] == out.name and e["started_at"] == started


def test_the_lock_allows_one_run_at_a_time_and_is_released(ho, world):  # noqa: F811
    lock = world["tmp"] / "verifier" / f"held_out_main_arm-{MK}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("{}")                          # another run is going (or a killed one left it)
    with pytest.raises(M.MainArmError, match="another held-out main-arm run"):
        ho.go()
    assert not M.held_out_marker(MK).exists() and ho.seen["agent"] == []
    lock.unlink()                                  # removed by hand
    ho.go()
    assert not lock.exists()
    # released on a refusal too
    with pytest.raises(M.MainArmError):
        ho.go()                                    # exists, no --resume
    assert not lock.exists()


def test_the_lock_is_released_after_an_interruption(ho, world):  # noqa: F811
    real = ho.factory

    def factory(cid, spec, cost_log, held_out=None):
        d = real(cid, spec, cost_log, held_out=held_out)

        def diagnose(attempt, feedback, prev):
            raise KeyboardInterrupt
        return diagnose if cid == FIRST else d
    with pytest.raises(KeyboardInterrupt):
        ho.go(diagnose_factory=factory)
    assert not list((world["tmp"] / "verifier").glob("*.lock"))
    ho.go(resume=True)                             # the D16 (5) re-run of the same folder


def test_marker_committed_reads_git_head(tmp_path):
    import subprocess
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    run("init", "-q")
    run("config", "user.email", "t@example.invalid")
    run("config", "user.name", "t")
    mk = repo / "docs" / "m.json"
    mk.write_text("{}\n")
    assert not M.marker_committed(mk, repo)                  # not committed (no HEAD yet)
    run("add", "docs/m.json")
    assert not M.marker_committed(mk, repo)                  # staged is not committed
    run("commit", "-q", "-m", "m")
    assert M.marker_committed(mk, repo)
    mk.write_text('{"edited": 1}\n')
    assert not M.marker_committed(mk, repo)                  # changed since the commit
    assert not M.marker_committed(tmp_path / "outside.json", repo)


# ---------------------------------------------------------------- #119 A-C in held-out mode (Sonika, #121 review)
from pathlib import Path  # noqa: E402

from opspilot.audit.replay import replay_audit  # noqa: E402


def _checks(ho, fail_until=2):
    """check1 fails FIRST while attempt <= fail_until (so it reaches attempt fail_until + 1); everything else as ho."""
    def check(check_id):
        inner = ho.check(check_id)

        def fn(case_id, run, cfg_path, ctx):
            r = inner(case_id, run, cfg_path, ctx)
            bad = check_id == "check1" and case_id == FIRST and run["attempt"] <= fail_until
            return r.model_copy(update={"status": "fail"}) if bad else r
        return fn
    return {c: check(c) for c in configured_checks(CONFIG_PATH)["opspilot"]}


def _factory(ho, *, interrupt_at=None, down_at=None, dropped_at=None):
    """ho's agent, plus: a KeyboardInterrupt once at interrupt_at; Ollama down once at down_at (no request: no
    prompt_tokens, no cost-log line); a ConnectError after one real request at dropped_at."""
    state = {"interrupt": interrupt_at, "down": down_at}

    def factory(cid, spec, cost_log, held_out=None):
        inner = ho.factory(cid, spec, cost_log, held_out=held_out)

        def diagnose(attempt, feedback, prev):
            if state["interrupt"] == (cid, attempt):
                state["interrupt"] = None
                raise KeyboardInterrupt("simulated interruption")
            if state["down"] == (cid, attempt):
                state["down"] = None
                guards.assert_cases_allowed([cid], held_out)
                run = _run(cid, model_key=MK, agent_version=CUR, interface_version=INTERFACE_VERSION,
                           ollama={**_ollama(cid, attempt), "prompt_tokens": []})
                run.update(run_id=f"retry-{cid}-a{attempt}-down", attempt=attempt, status="api_error",
                           error="ConnectError: [Errno 61] Connection refused")
                run.pop("repeat", None)
                return run
            run = inner(attempt, feedback, prev)
            if dropped_at == (cid, attempt):
                run.update(status="api_error", error="ConnectError: dropped mid-stream", diagnosis=None)
            return run
        return diagnose
    return factory


def _out():
    return next(p for p in H.held_out_root().iterdir() if p.is_dir())


def test_held_out_119a_resume_keeps_the_saved_attempt_2(ho):
    checks = _checks(ho)
    with pytest.raises(KeyboardInterrupt):
        ho.go(checks=checks, diagnose_factory=_factory(ho, interrupt_at=(FIRST, 3)))
    out = _out()
    (saved,) = (out / "runs" / FIRST).glob("*.json")
    saved_bytes = saved.read_bytes()
    res = ho.go(checks=checks, diagnose_factory=_factory(ho), resume=True)
    assert [(c, a) for c, a, _ in ho.seen["agent"]] == [(FIRST, 2), (FIRST, 3)]   # attempt 2 not asked again
    assert FIRST in res.resumed and FIRST not in res.abandoned and saved.read_bytes() == saved_bytes
    m = json.loads((out / "cases" / f"{FIRST}.json").read_text())
    assert [a["attempt"] for a in m["attempts"]] == [1, 2, 3] and m["resumed_at_attempt"] == 3
    assert [v["verdict"] for v in m["verdicts"]] == ["reject", "reject", "accept"]
    (e,) = [json.loads(x) for x in (out / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert e["action"] == "resumed" and e["cause"] == "sigint" and e["kept_run_ids"] == [saved.stem]
    assert not [f for f in (out / "abandoned").rglob("*.json") if f.parent.name == "runs"]
    (log,) = (out / "audit" / FIRST).glob("*.jsonl")
    rep = replay_audit(log, root=out)
    assert rep.matches and rep.complete, rep.to_dict()


def test_held_out_119b_a_dropped_connection_after_a_request_is_an_outcome(ho):
    res = ho.go(diagnose_factory=_factory(ho, dropped_at=(FIRST, 2)))
    out = res.out_dir
    m = json.loads((out / "cases" / f"{FIRST}.json").read_text())
    assert FIRST in res.done_now and m["end_reason"] == "no_diagnosis" and m["attempts"][1]["status"] == "api_error"
    assert not (out / "abandoned").exists() and not (out / "interrupted" / f"{FIRST}.json").exists()


def test_held_out_119b_ollama_down_is_redone_with_the_same_seed(ho):
    with pytest.raises(M.OllamaUnreachable):
        ho.go(diagnose_factory=_factory(ho, down_at=(FIRST, 2)))
    out = _out()
    res = ho.go(diagnose_factory=_factory(ho), resume=True)
    (e,) = [json.loads(x) for x in (out / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert e["cause"] == "ollama_unreachable" and FIRST in res.abandoned
    assert [Path(f).name for f in e["moved"] if "/runs/" in f or f.endswith("runs")]   # the no-request run moved
    m = json.loads((out / "cases" / f"{FIRST}.json").read_text())
    assert m["attempts"][1]["seed"] == run_seed("agent", FIRST, 1, 2) and m["attempts"][1]["status"] == "submitted"


def test_held_out_119c_a_cut_off_cost_log_line_is_set_aside(ho):
    with pytest.raises(KeyboardInterrupt):
        ho.go(diagnose_factory=_factory(ho, interrupt_at=(FIRST, 2)))
    out = _out()
    log = out / "cost_log.jsonl"
    frag = b'{"ts": "2026-12-04T10:00:00+00:00", "run_id": "retry-fix'
    log.write_bytes((log.read_bytes() if log.exists() else b"") + frag)
    res = ho.go(diagnose_factory=_factory(ho), resume=True)
    assert FIRST in res.done_now and not log.read_bytes().endswith(frag)
    from opspilot.agent.cost import CostLog
    CostLog(log).entries()                                   # every line parses again
    (e,) = [json.loads(x)["cost_log_fragment"] for x in (out / "resumes.jsonl").read_text().splitlines()
            if "cost_log_fragment" in x]
    assert e["sha256"] == hashlib.sha256(frag).hexdigest() and (out / e["moved_to"]).read_bytes() == frag


# ---------------------------------------------------------------- #127: a deleted marker is not a fresh start
def _commit_all(repo, msg):
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", msg)


@pytest.mark.parametrize("commit_deletion", [False, True])
def test_deleted_marker_and_folder_refuse_a_new_claim(ho, world, commit_deletion):  # noqa: F811
    import shutil
    out = ho.go().out_dir
    marker = M.held_out_marker(MK)
    _commit_all(world["repo"], "claim main arm")                # the operator commits the marker
    claim_commit = _git_out(world["repo"], "rev-parse", "--short", "HEAD")
    marker.unlink()                                             # the bypass: delete the marker and the folder
    shutil.rmtree(out)
    if commit_deletion:
        _commit_all(world["repo"], "drop marker")
    with pytest.raises(H.HeldOutError, match=rf"git history shows it was committed \(first in {claim_commit}"):
        ho.go()
    assert not marker.exists() and not out.exists()             # nothing claimed, nothing written
    assert not list((world["tmp"] / "verifier").glob("*.lock"))


def test_deleted_marker_only_on_another_branch_still_refuses(ho, world):  # noqa: F811
    import shutil
    out = ho.go().out_dir
    repo = world["repo"]
    _git(repo, "checkout", "-q", "-b", "run")
    _commit_all(repo, "claim main arm")
    _git(repo, "checkout", "-q", "-")                           # back to a branch that never had the marker
    shutil.rmtree(out)
    assert not M.held_out_marker(MK).exists()
    with pytest.raises(H.HeldOutError, match="git history shows it was committed"):   # git log --all
        ho.go()


def test_never_committed_marker_claims_normally(ho, world):  # noqa: F811
    assert H.marker_history(M.held_out_marker(MK)) is None
    ho.go()
    assert M.held_out_marker(MK).is_file()


def _git_out(repo, *args):
    import subprocess
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()
