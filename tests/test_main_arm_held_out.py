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
from .test_verifier_held_out import DEV_ID, MK, REC, TEST_IDS, _break_freeze, world  # noqa: F401  (fixture)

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
def ho(world):  # noqa: F811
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
    marker = json.loads(H.marker_path(f"main_arm-{MK}").read_text())
    assert marker["out_dir"] == str(out.resolve())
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
    H.marker_path(f"main_arm-{MK}").parent.mkdir(parents=True, exist_ok=True)
    H.marker_path(f"main_arm-{MK}").write_text(json.dumps({"out_dir": "/somewhere/else"}))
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
    assert not H.held_out_root().exists() and not H.marker_path(f"main_arm-{MK}").exists()
    assert ho.seen == {"checks": [], "baro": [], "agent": []}
