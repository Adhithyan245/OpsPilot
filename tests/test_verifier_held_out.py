"""Held-out mode for the verifier producers (owner Rohit): opspilot.verifier.held_out, the checks and BARO,
sweep_verdicts --held-out and the 3.3 / 3.4 / 4.2 runs
(opspilot.verifier.held_out_runs).

Fixture data only. The dev and test split files are written in tmp_path with made-up IDs
("fixture-heldout-…", "fixture-dev-…"; no RCAEval case), and the agent's split config points at them, as in
Adhi's tests/test_held_out_mode.py. The M2 freeze record is faked the same way (sealed.read_freeze_record and
sealed.live_config_hashes), so Adhi's real open_held_out runs the real assert_frozen on fake hashes. No real
test case, no label, no store and no model is used: the label loaders are patched to fail the test if called.
"""
import json
import subprocess
import types

import pytest

from opspilot.agent import config as agent_config
from opspilot.agent import guards
from opspilot.agent.guards import HeldOutPass, SplitGuardError, open_held_out
from opspilot.eval import io as eval_io
from opspilot.eval import sealed
from opspilot.verifier import held_out as H
from opspilot.verifier import held_out_runs as HR
from opspilot.verifier import hidden_fault as HF
from opspilot.verifier import pilot as P
from opspilot.verifier import sweep_verdicts as SV
from opspilot.verifier.record import CONFIG_PATH, CheckResult, config_hash

from .test_pilot import AGENT_VERSION, _ranking, _run

TEST_IDS = ["fixture-heldout-001", "fixture-heldout-002", "fixture-heldout-003"]
DEV_ID = "fixture-dev-001"
RESERVED = frozenset({"fixture-dev-reserved"})
HASHES = {k: f"h-{k}" for k in sealed.FROZEN_KEYS}       # configs, src/ tree and versions (#89)
REC = "freeze-rec-1"
MK = agent_config.FROZEN_KEYS[0]                        # a frozen roster key, so Adhi's guards pass
FULL = ["check1", "check2", "check3", "check4", "check5", "check7"]


def _write_split(path, ids):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("case_id\n" + "".join(f"{i}\n" for i in ids), encoding="utf-8")


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    """Fixture splits, a faked committed freeze record, a fake reserved list, a temp verifier dir, and label
    loaders that fail the test if anything calls them."""
    _write_split(tmp_path / "splits" / "dev.csv", [DEV_ID, *RESERVED])
    _write_split(tmp_path / "splits" / "test.csv", TEST_IDS)
    monkeypatch.setattr(agent_config, "DEV_SPLIT", tmp_path / "splits" / "dev.csv")
    monkeypatch.setattr(agent_config, "TEST_SPLIT", tmp_path / "splits" / "test.csv")
    monkeypatch.setattr(agent_config, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(agent_config, "GATE1_SIGNED_OFF", True)
    guards.dev_case_ids.cache_clear()
    real_dev = eval_io.dev_case_ids()
    monkeypatch.setattr(eval_io, "dev_case_ids", lambda: frozenset(real_dev | {DEV_ID, *RESERVED}))
    state = {"record": REC, "live": dict(HASHES), "freeze_calls": 0}

    def read_freeze_record(root=None):
        state["freeze_calls"] += 1
        return dict(HASHES), state["record"]

    monkeypatch.setattr(sealed, "read_freeze_record", read_freeze_record)
    monkeypatch.setattr(sealed, "live_config_hashes", lambda root=None, **kw: dict(state["live"]))
    monkeypatch.setattr(P, "load_reserved", lambda *a, **k: RESERVED)
    monkeypatch.setattr(H, "load_reserved", lambda *a, **k: RESERVED)
    monkeypatch.setenv("OPSPILOT_VERIFIER_DIR", str(tmp_path / "verifier"))
    repo = tmp_path / "repo"                       # the committed run-once markers live in a temp git repo
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "init")
    monkeypatch.setattr(H, "REPO_ROOT", repo)
    state["repo"] = repo

    def no_labels(*a, **k):
        raise AssertionError("a label loader was called")

    monkeypatch.setattr(sealed, "load_sealed_test_labels", no_labels)
    monkeypatch.setattr(eval_io, "load_dev_labels", no_labels)
    state["tmp"] = tmp_path
    yield state
    guards.dev_case_ids.cache_clear()


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _commit_markers(world):
    """What the operator does right after a held-out run starts: commit docs/verifier/held_out/."""
    _git(world["repo"], "add", "-A")
    _git(world["repo"], "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "claim")


def _break_freeze(world):
    world["live"]["verifier_main"] = "edited-after-M2"


def _no_test_read(monkeypatch):
    def boom(path):
        raise AssertionError("the test split was read before the freeze check passed")
    monkeypatch.setattr(guards, "_test_case_ids", boom)


def _sweep(tmp_path, *, held_out=True, record=REC, cases=TEST_IDS, models=(MK,), name="heldout-sweep", poison=None):
    d = tmp_path / name
    d.mkdir()
    m = {"kind": "agent_sweep", "models": [{"key": k} for k in models], "n_cases": len(cases), "repeats": 1,
         "roster_frozen": True, "agent_version": AGENT_VERSION}
    if held_out:
        m["held_out"] = {"freeze_record_sha256": record, "started_at": "2026-12-03T00:00:00+00:00"}
    if poison is not None:                         # #131's held-out poisoned sweep (task 4.1): manifest["poison"]
        m["poison"] = {"variant": poison, "poison_dir": f"data/sealed/poison/{poison}", "held_out": True}
    (d / "manifest.json").write_text(json.dumps(m))
    for mk in models:
        (d / mk).mkdir()
        for c in cases:
            (d / mk / f"{c}.json").write_text(json.dumps(_run(c, model_key=mk)))
    if held_out and poison is None and (tmp_path / "repo").is_dir():
        _claim_agent_sweep(tmp_path / "repo", name, record)
    return d


def _claim_agent_sweep(repo, sweep_id, record=REC, poison=None):
    """What the agent's held-out sweep leaves (#101): docs/agent/held_out_sweep.json naming the folder, committed.
    `poison` = {variant: sweep_id}: #131's poisoned claims, under "poison" in the same marker."""
    p = repo / "docs" / "agent" / "held_out_sweep.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"sweep_id": sweep_id, "freeze_record_sha256": record}
    if poison:
        data["poison"] = {v: {"sweep_id": sid, "model_keys": [MK], "subset_cases_csv_sha256": "fixture",
                              "n_cases": len(TEST_IDS), "started_at": "2026-12-05T00:00:00+00:00"}
                          for v, sid in poison.items()}
    p.write_text(json.dumps(data))
    _git(repo, "add", "docs/agent/held_out_sweep.json")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", f"sweep {sweep_id}")


class Spy:
    """Fake checks that record the pass they are handed and still run the real split guard."""

    def __init__(self, status="pass"):
        self.seen, self.status = [], status

    def check(self, check_id):
        def fn(case_id, run, cfg_path, ctx):
            guards.assert_cases_allowed([case_id], ctx.held_out)
            self.seen.append((check_id, case_id, ctx.held_out))
            return CheckResult(check_id=check_id, status=self.status, reason="fake", evidence_ids_used=[],
                               missing_evidence=[])
        return fn

    def registry(self, ids):
        return {c: self.check(c) for c in ids}


def _store():
    return P.StoreContext(tools=types.SimpleNamespace(con=None))


# ================================================================ held_out.py: the pass and the claim


def test_open_pass_runs_the_freeze_check_before_reading_the_test_split(world, monkeypatch):
    _break_freeze(world)
    _no_test_read(monkeypatch)
    with pytest.raises(H.HeldOutError, match="M2 freeze check failed"):
        H.open_pass()


def test_open_pass_gives_the_test_case_ids(world):
    t = H.open_pass()
    assert isinstance(t, HeldOutPass) and t.case_ids == frozenset(TEST_IDS) and t.freeze_record_sha256 == REC


def test_a_reserved_held_out_case_is_refused(world, monkeypatch):
    monkeypatch.setattr(H, "load_reserved", lambda *a, **k: frozenset({TEST_IDS[0]}))
    with pytest.raises(H.HeldOutError, match="1 held-out case"):
        H.check_not_reserved(H.open_pass())


def test_claim_writes_the_folder_manifest_then_a_portable_marker(world, tmp_path):
    t = H.open_pass()
    out = tmp_path / "v" / "heldout" / "prod-abc"
    entry = H.claim("prod", out, t, log=lambda m: None)
    marker = H.marker_path("prod")
    assert marker == world["repo"] / "docs" / "verifier" / "held_out" / "prod.json"
    m = json.loads(marker.read_text())
    assert m == entry and m["folder"] == "prod-abc" and m["freeze_record_sha256"] == REC
    assert not any(isinstance(v, str) and "/" in v for v in m.values())          # folder name only: portable
    assert json.loads((out / H.FOLDER_MANIFEST).read_text()) == entry


def test_a_resume_needs_the_marker_committed_unchanged(world, tmp_path):
    t = H.open_pass()
    out = tmp_path / "a"
    first = H.claim("prod", out, t, log=lambda m: None)
    with pytest.raises(H.HeldOutError, match="commit docs/verifier/held_out/prod.json"):
        H.claim("prod", out, t)
    _commit_markers(world)
    assert H.claim("prod", out, t) == first                                       # committed: the same folder resumes
    marker = H.marker_path("prod")
    marker.write_text(marker.read_text().replace("}", ', "x": 1}'))              # edited after the commit
    with pytest.raises(H.HeldOutError, match="commit"):
        H.claim("prod", out, t)


def test_another_folder_is_refused_and_each_producer_has_its_own_marker(world, tmp_path):
    t = H.open_pass()
    H.claim("prod", tmp_path / "a", t, log=lambda m: None)
    _commit_markers(world)
    with pytest.raises(H.HeldOutError, match="already exists"):
        H.claim("prod", tmp_path / "b", t)
    H.claim("other-prod", tmp_path / "b", t, log=lambda m: None)


def test_a_marker_whose_folder_is_missing_is_never_started_again(world, tmp_path):
    import shutil
    t = H.open_pass()
    out = tmp_path / "a"
    H.claim("prod", out, t, log=lambda m: None)
    _commit_markers(world)
    shutil.rmtree(out)                                       # deleted, or another machine, or another verifier dir
    with pytest.raises(H.HeldOutError, match="not started again"):
        H.claim("prod", out, t)
    with pytest.raises(H.HeldOutError, match="already exists"):
        H.claim("prod", tmp_path / "elsewhere" / "b", t)


def test_the_freeze_record_and_cases_must_match_the_marker_and_the_folder(world, tmp_path):
    out = tmp_path / "a"
    H.claim("prod", out, H.open_pass(), log=lambda m: None)
    _commit_markers(world)
    world["record"] = "freeze-rec-2"
    with pytest.raises(H.HeldOutError, match="freeze_record_sha256 differs"):
        H.claim("prod", out, H.open_pass())
    world["record"] = REC
    with pytest.raises(H.HeldOutError, match="cases_sha256 differs"):
        H.claim("prod", out, H.open_pass(TEST_IDS[:1]))
    m = json.loads((out / H.FOLDER_MANIFEST).read_text())
    (out / H.FOLDER_MANIFEST).write_text(json.dumps({**m, "freeze_record_sha256": "other"}))
    with pytest.raises(H.HeldOutError, match="not under the marker's freeze record"):
        H.claim("prod", out, H.open_pass())


def test_a_crash_between_manifest_and_marker_is_claimed_on_the_next_run(world, tmp_path):
    t = H.open_pass()
    out = tmp_path / "a"
    first = H.claim("prod", out, t, log=lambda m: None)
    H.marker_path("prod").unlink()                                          # the marker was never written
    assert H.claim("prod", out, t, log=lambda m: None) == first             # claimed from the folder's manifest
    with pytest.raises(H.HeldOutError, match="written by another held-out run"):
        H.marker_path("prod").unlink()
        world["record"] = "freeze-rec-2"
        H.claim("prod", out, H.open_pass())


def test_a_folder_with_files_but_no_manifest_is_refused(world, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "stray.json").write_text("{}")
    with pytest.raises(H.HeldOutError, match="no held-out manifest"):
        H.claim("prod", tmp_path / "a", H.open_pass())
    assert not H.marker_path("prod").exists()


def test_an_unreadable_marker_fails_closed(world, tmp_path):
    p = H.marker_path("prod")
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    with pytest.raises(H.HeldOutError, match="unreadable"):
        H.claim("prod", tmp_path / "a", H.open_pass())


def test_the_lock_allows_one_run_at_a_time(world):
    with H.held_out_lock("prod") as lock:
        assert lock.is_file()
        with pytest.raises(H.HeldOutError, match="another held-out prod run is going"), H.held_out_lock("prod"):
            pass
        with H.held_out_lock("other-prod"):
            pass
    assert not lock.exists()
    with pytest.raises(H.HeldOutError, match="bad producer"):
        H.marker_path("../x")


def test_held_out_sweep_must_name_the_same_freeze_record(world, tmp_path):
    t = H.open_pass()
    with pytest.raises(H.HeldOutError, match="freeze record differs"):
        H.held_out_sweep(_sweep(tmp_path, record="other", name="s1"), t)
    with pytest.raises(H.HeldOutError, match="not a held-out sweep"):
        H.held_out_sweep(_sweep(tmp_path, held_out=False, name="s2"), t)
    assert H.held_out_sweep(_sweep(tmp_path, name="s3"), t)["freeze_record_sha256"] == REC


# ================================================================ the checks and BARO


def _check_calls():
    from opspilot.verifier import baro, check1, check2, check3, check4, check5, check7
    d = {"case_id": TEST_IDS[0], "root_cause": {"service": "x"}, "claims": []}
    return {
        "check1": lambda ho: check1.run_check1(TEST_IDS[0], d, None, held_out=ho),
        "check2": lambda ho: check2.run_check2(TEST_IDS[0], d, held_out=ho),
        "check3": lambda ho: check3.run_check3(TEST_IDS[0], d, held_out=ho),
        "check4": lambda ho: check4.run_check4(TEST_IDS[0], d, held_out=ho),
        "check5": lambda ho: check5.run_check5(TEST_IDS[0], d, held_out=ho),
        "check7": lambda ho: check7.run_check7(TEST_IDS[0], d, held_out=ho),
        "baro": lambda ho: baro.run_baro(TEST_IDS[0], held_out=ho),
    }


@pytest.mark.parametrize("name", list(_check_calls()))
def test_every_check_and_baro_refuse_a_test_case_without_a_pass(world, name):
    with pytest.raises(SplitGuardError, match="not in the dev split"):
        _check_calls()[name](None)


@pytest.mark.parametrize("name", list(_check_calls()))
def test_a_forged_pass_or_one_for_other_cases_is_refused(world, name):
    with pytest.raises(SplitGuardError, match="must be a HeldOutPass"):
        _check_calls()[name](HeldOutPass(frozenset(TEST_IDS), REC))
    with pytest.raises(SplitGuardError, match="not covered by the held-out pass"):
        _check_calls()[name](open_held_out([TEST_IDS[1]]))


@pytest.mark.parametrize("name", list(_check_calls()))
def test_every_check_and_baro_hand_the_pass_to_adhis_guard(world, monkeypatch, name):
    seen = []

    def spy(ids, held_out=None):
        seen.append((list(ids), held_out))
        raise RuntimeError("stop after the guard")

    monkeypatch.setattr(guards, "assert_cases_allowed", spy)
    t = H.open_pass()
    with pytest.raises(RuntimeError, match="stop after the guard"):
        _check_calls()[name](t)
    assert seen == [([TEST_IDS[0]], t)]


def test_the_pilot_adapters_pass_the_contexts_pass_on(world, monkeypatch):
    seen = []

    def spy(ids, held_out=None):
        seen.append(held_out)
        raise RuntimeError("stop")

    monkeypatch.setattr(guards, "assert_cases_allowed", spy)
    t = H.open_pass()
    ctx = P.StoreContext(tools=types.SimpleNamespace(con=None), held_out=t)
    run = _run(TEST_IDS[0])
    for fn in P.CHECKS.values():
        with pytest.raises(RuntimeError):
            fn(TEST_IDS[0], run, CONFIG_PATH, ctx)
    with pytest.raises(RuntimeError):
        P._real_baro(TEST_IDS[0], None, ctx)
    assert seen == [t] * (len(P.CHECKS) + 1)
    assert P.StoreContext().held_out is None                              # dev default


# ================================================================ sweep_verdicts --held-out


def _sv(sweep, **kw):
    base = {"model_keys": [MK], "sweep_dir": sweep, "store": _store(), "held_out": True}
    base.update(kw)
    return SV.run_sweep_verdicts(**base)


def test_sweep_verdicts_full_system_held_out(world, tmp_path):
    spy = Spy()
    res = _sv(_sweep(tmp_path), variant="full_system", checks=spy.registry(FULL))
    sha = config_hash(P.FULL_SYSTEM_CONFIG)
    assert res.out_dir == tmp_path / "verifier" / "heldout" / f"sweep_verdicts-full_system-{sha[:12]}"
    t = spy.seen[0][2]
    assert isinstance(t, HeldOutPass) and {c for _, c, _ in spy.seen} == set(TEST_IDS)
    assert len(list(res.verdicts_dir.rglob("*.json"))) == len(TEST_IDS)
    s = res.summaries[MK]
    assert s["held_out"]["freeze_record_sha256"] == REC and s["held_out"]["n_cases"] == len(TEST_IDS)
    assert s["cases"] == {"path": None, "source": "opspilot.agent.guards.open_held_out",
                          "sha256": H.cases_sha256(TEST_IDS)}
    assert s["sweep"]["manifest"]["held_out"]["freeze_record_sha256"] == REC
    marker = json.loads(H.marker_path("sweep_verdicts-full_system").read_text())
    assert marker["folder"] == res.out_dir.name and marker["freeze_record_sha256"] == REC
    assert json.loads((res.out_dir / H.FOLDER_MANIFEST).read_text()) == marker
    assert not (tmp_path / "verifier" / "held_out_sweep_verdicts-full_system.lock").exists()   # released


def test_sweep_verdicts_baro_filter_held_out_ranks_every_test_case(world, tmp_path):
    ranked = []

    def baro(cid, cfg, ctx):
        guards.assert_cases_allowed([cid], ctx.held_out)
        ranked.append(cid)
        return _ranking(cid, cfg)

    res = _sv(_sweep(tmp_path), arms=["baro_filter"], baro=baro)
    assert sorted(ranked) == TEST_IDS
    assert len(list(res.ranker_output_dir.glob("*.json"))) == len(TEST_IDS)
    assert res.out_dir.parent == tmp_path / "verifier" / "heldout"


def test_sweep_verdicts_held_out_refuses_a_second_run(world, tmp_path):
    sweep = _sweep(tmp_path)
    _sv(sweep, variant="full_system", checks=Spy().registry(FULL))
    with pytest.raises(H.HeldOutError, match="commit docs/verifier/held_out/sweep_verdicts-full_system.json"):
        _sv(sweep, variant="full_system", checks=Spy().registry(FULL))
    _commit_markers(world)
    with pytest.raises(SV.SweepVerdictsError, match="already exists"):           # committed: outputs written once
        _sv(sweep, variant="full_system", checks=Spy().registry(FULL))


def test_sweep_verdicts_held_out_refuses_while_the_lock_is_held(world, tmp_path):
    spy = Spy()
    with H.held_out_lock("sweep_verdicts-full_system"), pytest.raises(H.HeldOutError, match="run is going"):
        _sv(_sweep(tmp_path), variant="full_system", checks=spy.registry(FULL))
    assert spy.seen == []


def test_sweep_verdicts_held_out_refuses_another_folder(world, tmp_path):
    p = H.marker_path("sweep_verdicts-full_system")
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"folder": "sweep_verdicts-full_system-elsewhere"}))
    spy = Spy()
    with pytest.raises(H.HeldOutError, match="already exists"):
        _sv(_sweep(tmp_path), variant="full_system", checks=spy.registry(FULL))
    assert spy.seen == []


def test_sweep_verdicts_held_out_freeze_check_comes_first(world, tmp_path, monkeypatch):
    _break_freeze(world)
    _no_test_read(monkeypatch)
    spy = Spy()
    with pytest.raises(H.HeldOutError, match="M2 freeze check failed"):
        _sv(_sweep(tmp_path), variant="full_system", checks=spy.registry(FULL))
    assert spy.seen == [] and not (tmp_path / "verifier" / "heldout").exists()
    assert not H.marker_path("sweep_verdicts-full_system").exists()


@pytest.mark.parametrize("kw,match", [
    ({}, "G1e mode"),                                                   # both arms = G1e
    ({"variant": "full_system", "cases_path": "x.csv"}, "--cases"),
    ({"variant": "full_system", "include_reserved": True}, "--cases"),
    ({"variant": "full_system", "config_path": P.FULL_SYSTEM_CONFIG}, "--config"),
])
def test_sweep_verdicts_held_out_refuses_bad_arguments(world, tmp_path, kw, match):
    with pytest.raises(SV.SweepVerdictsError, match=match):
        _sv(_sweep(tmp_path), checks=Spy().registry(FULL), **kw)


def test_sweep_verdicts_held_out_refuses_a_dev_sweep_and_dev_refuses_a_held_out_sweep(world, tmp_path):
    with pytest.raises(H.HeldOutError, match="not a held-out sweep"):
        _sv(_sweep(tmp_path, held_out=False, name="dev-sweep"), variant="full_system", checks=Spy().registry(FULL))
    cases = tmp_path / "dev_cases.csv"
    _write_split(cases, [DEV_ID])
    with pytest.raises(SV.SweepVerdictsError, match="is a held-out sweep"):
        _sv(_sweep(tmp_path, cases=[DEV_ID], name="ho-sweep"), held_out=False, variant="full_system",
            cases_path=cases, checks=Spy().registry(FULL))


def test_sweep_verdicts_writes_nothing_if_the_freeze_breaks_during_the_run(world, tmp_path):
    spy = Spy()
    reg = spy.registry(FULL)

    def breaking(case_id, run, cfg_path, ctx):
        _break_freeze(world)
        return reg["check1"](case_id, run, cfg_path, ctx)

    with pytest.raises(H.HeldOutError, match="M2 freeze check failed"):
        _sv(_sweep(tmp_path), variant="full_system", checks={**reg, "check1": breaking})
    out = tmp_path / "verifier" / "heldout"
    assert {p.name for p in out.rglob("*") if p.is_file()} == {H.FOLDER_MANIFEST}   # the claim only; no output


def test_sweep_verdicts_cli_refuses_cases_with_held_out(world, capsys):
    assert SV.main(["--model-key", MK, "--sweep-dir", ".", "--variant", "full_system", "--held-out",
                    "--cases", "x.csv"]) == 2
    assert "--cases and" in capsys.readouterr().err


# ================================================================ 3.3 / 3.4 / 4.2


# The three outcomes of a BARO-onset case: ranked, no symptom onset (no_anomaly), no clean onset (abstain -> error).
ONSET = {TEST_IDS[0]: ("ok", "ok"), TEST_IDS[1]: ("no_onset", "no_anomaly"), TEST_IDS[2]: ("cut_off", "abstain")}


def _fake_baro(seen):
    def run_baro(cid, con=None, cfg=None, baro_fn=None, *, variant=None, onset_cfg=None, held_out=None):
        guards.assert_cases_allowed([cid], held_out)
        seen.append((cid, variant, held_out))
        onset_status, status = ONSET[cid]
        return {**_ranking(cid, cfg), "variant": variant, "status": status,
                "reason": None if status == "ok" else f"fixture: onset {onset_status}",
                "onset": {"status": onset_status, "onset_ts": "2026-01-01T00:00:00+00:00" if status == "ok" else None,
                          "onset_unix": 1767225600 if status == "ok" else None}}
    return run_baro


def test_baro_onset_held_out(world, tmp_path, monkeypatch):
    from opspilot.verifier import baro
    seen = []
    monkeypatch.setattr(baro, "run_baro", _fake_baro(seen))
    written = HR.run_baro_onset(held_out=True, store=_store())
    out = tmp_path / "verifier" / "heldout" / f"baro-onset-{config_hash(CONFIG_PATH)[:12]}"
    assert sorted(c for c, _, _ in seen) == TEST_IDS and {v for _, v, _ in seen} == {"baro_onset"}
    assert all(isinstance(t, HeldOutPass) for *_, t in seen)
    assert len(list((out / "ranker_output").glob("*.json"))) == len(TEST_IDS) and out / "summary.json" in written
    s = json.loads((out / "summary.json").read_text())
    assert s["mode"] == "held_out" and s["held_out"]["freeze_record_sha256"] == REC and s["task"] == "3.3"
    # Each count is named for its source, so "abstain" (BARO's ranking) and "error" (the ranker output) can't be mixed up.
    assert "status_counts" not in s
    assert s["ranker_output_status_counts"] == {"ok": 1, "no_anomaly": 1, "error": 1}
    assert s["ranking_status_counts"] == {"ok": 1, "no_anomaly": 1, "abstain": 1}
    assert s["onset_status_counts"] == {"ok": 1, "no_onset": 1, "cut_off": 1}
    ros = {c: json.loads((out / "ranker_output" / f"{c}.ranker_output.json").read_text()) for c in TEST_IDS}
    assert {c: r["status"] for c, r in ros.items()} == {TEST_IDS[0]: "ok", TEST_IDS[1]: "no_anomaly",
                                                       TEST_IDS[2]: "error"}
    assert ros[TEST_IDS[2]]["error_reason"] == "fixture: onset cut_off" and ros[TEST_IDS[1]]["ranked"] == []
    assert ros[TEST_IDS[0]]["run_id"].startswith(f"baro-baro_onset-{TEST_IDS[0]}-")
    _commit_markers(world)
    with pytest.raises(HR.RunError, match="already holds results"):
        HR.run_baro_onset(held_out=True, store=_store())
    assert json.loads(H.marker_path("baro-onset").read_text())["folder"] == out.name


def test_path_sanity_held_out_judges_every_valid_service_with_no_label(world, tmp_path, monkeypatch):
    import duckdb

    from opspilot.eval import services
    from opspilot.verifier import path_sanity
    con = duckdb.connect()
    con.execute("CREATE TABLE cases (case_id VARCHAR, symptom_service VARCHAR, alert_ts BIGINT, has_traces BOOLEAN)")
    con.execute("CREATE TABLE call_graph (case_id VARCHAR, src VARCHAR, dst VARCHAR, edge_type VARCHAR, "
                "evidence_id VARCHAR)")
    for i, c in enumerate(TEST_IDS):
        con.execute("INSERT INTO cases VALUES (?, 'front', 0, ?)", [c, i != 2])     # the last case has no traces
    calls = {}
    monkeypatch.setattr(services, "valid_services_by_case",
                        lambda ids, *, config, con=None, final_test=False:
                        calls.setdefault("vs", (list(ids), final_test)) and {c: {"front", "a", "b"} for c in ids})
    judged = []
    monkeypatch.setattr(path_sanity, "judge_services",
                        lambda cid, symptom, valid, edges, hop, cfg: judged.append(cid) or {s: {"status": "no_path"}
                                                                                         for s in sorted(valid)})
    HR.run_path_sanity(held_out=True, con=con, eval_config=object())
    out = tmp_path / "verifier" / "heldout" / f"path-sanity-{config_hash(CONFIG_PATH)[:12]}"
    assert calls["vs"] == (TEST_IDS, True) and judged == TEST_IDS[:2]
    row = json.loads((out / "results" / f"{TEST_IDS[0]}.json").read_text())
    assert row["services"] == {"a": {"status": "no_path"}, "b": {"status": "no_path"}, "front": {"status": "no_path"}}
    assert "root_cause" not in json.dumps(row)                                        # label-free
    assert json.loads((out / "results" / f"{TEST_IDS[2]}.json").read_text())["services"] is None


def test_judge_services_is_label_free_and_judges_every_service():
    from opspilot.verifier.check4 import load_check4_config
    from opspilot.verifier.path_sanity import judge_services
    cfg = load_check4_config(CONFIG_PATH)
    out = judge_services("fixture-heldout-001", "front", {"front", "lonely"}, [], hop=None, cfg=cfg)
    assert out == {"front": {"status": "same_service"}, "lonely": {"status": "no_path"}}


def test_the_signed_off_conditions_are_the_six_single_types():
    # Signed off on #37 (Adhi, Pavani, Sonika, Rohit; 2026-11-28): one at a time, no f1-f5 group (#111).
    assert HF.CONDITIONS_SIGNED_OFF is True
    assert HF.CONDITIONS == {t: (t,) for t in ("cpu", "mem", "disk", "socket", "delay", "loss")}


def test_hidden_fault_held_out_refuses_while_not_signed_off(world, tmp_path, monkeypatch):
    monkeypatch.setattr(HF, "CONDITIONS_SIGNED_OFF", False)
    with pytest.raises(HR.RunError, match="not signed off"):
        HR.run_hidden_fault_set(held_out=True, sweep_dir=_sweep(tmp_path), model_keys=[MK])
    assert not (tmp_path / "verifier" / "heldout").exists()


def test_hidden_fault_conditions_name_library_types():
    import tomllib
    lib = tomllib.loads(HF.LIBRARY_PATH.read_text())["signatures"]
    assert {t for ts in HF.CONDITIONS.values() for t in ts} <= set(lib)


CLAIMED = {TEST_IDS[0]: "cpu", TEST_IDS[1]: "cpu", TEST_IDS[2]: "mem"}    # the fake diagnoses' fault types


def test_hidden_fault_held_out_once_signed_off(world, tmp_path, monkeypatch):
    seen = []

    class Rep:
        ok = True

        def __init__(self, cid, remove):
            self.fault_type, self.removed = CLAIMED[cid], tuple(remove)
            hidden = self.fault_type in remove
            self.arm_verdict_control = "accept"
            self.arm_verdict_reduced = "accept" if (cid == TEST_IDS[0] or not hidden) else "reject"

        def to_dict(self):
            return {"removed": list(self.removed), "ok": True}

    def fake(cid, diagnosis, remove, *, tools=None, run_record=None, held_out=None):
        guards.assert_cases_allowed([cid], held_out)
        seen.append((cid, tuple(remove), held_out))
        return Rep(cid, remove)

    monkeypatch.setattr(HF, "run_hidden_fault", fake)
    sweep = _sweep(tmp_path)
    HR.run_hidden_fault_set(held_out=True, sweep_dir=sweep, model_keys=[MK])
    assert len(seen) == len(TEST_IDS) * len(HF.CONDITIONS) and all(isinstance(t, HeldOutPass) for *_, t in seen)
    out = tmp_path / "verifier" / "heldout" / f"hidden-fault-{config_hash(CONFIG_PATH)[:12]}"
    assert len(list((out / "results").rglob("*.json"))) == len(TEST_IDS) * len(HF.CONDITIONS)
    bc = json.loads((out / "summary.json").read_text())["by_condition"]          # the #37 reporting rule
    assert set(bc) == set(HF.CONDITIONS)
    assert {k: bc["cpu"][k] for k in ("n_diagnoses", "n_hidden_type", "n_accept", "n_accept_control", "accept_rate")} \
        == {"n_diagnoses": 3, "n_hidden_type": 2, "n_accept": 1, "n_accept_control": 2, "accept_rate": 0.5}
    assert bc["cpu"]["accepted"] == [{"model_key": MK, "case_id": TEST_IDS[0], "run_id": f"run-{MK}-{TEST_IDS[0]}",
                                      "claimed_root_cause_service": "ts-order-service", "claimed_fault_type": "cpu"}]
    rec = json.loads((out / "results" / "cpu" / MK / f"{TEST_IDS[1]}.json").read_text())
    assert (rec["case_id"], rec["model_key"], rec["run_id"], rec["condition"], rec["claimed_root_cause_service"]) == \
        (TEST_IDS[1], MK, f"run-{MK}-{TEST_IDS[1]}", "cpu", "ts-order-service")
    assert rec["claimed_fault_type"] == CLAIMED[TEST_IDS[1]]       # one name for the claimed type, as in `accepted`
    assert (bc["mem"]["n_hidden_type"], bc["mem"]["n_accept"], bc["mem"]["accept_rate"]) == (1, 0, 0.0)
    assert (bc["disk"]["n_hidden_type"], bc["disk"]["accept_rate"]) == (0, None)   # no diagnosis claimed disk
    _commit_markers(world)
    with pytest.raises(HR.RunError, match="already holds results"):
        HR.run_hidden_fault_set(held_out=True, sweep_dir=sweep, model_keys=[MK])
    with pytest.raises(HR.RunError, match="not signed off"):       # a caller may not swap the conditions
        HR.run_hidden_fault_set(held_out=True, sweep_dir=sweep, model_keys=[MK], conditions={"cpu": ("cpu",)})


@pytest.mark.parametrize("task", sorted(HR.TASKS))
def test_each_run_checks_the_freeze_first(world, tmp_path, monkeypatch, task):
    _break_freeze(world)
    _no_test_read(monkeypatch)
    with pytest.raises(H.HeldOutError, match="M2 freeze check failed"):
        HR.prepare(task, held_out=True)


@pytest.mark.parametrize("task", sorted(HR.TASKS))
def test_each_run_refuses_another_held_out_folder(world, tmp_path, task):
    p = H.marker_path(task)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"folder": f"{task}-elsewhere"}))
    prep = HR.prepare(task, held_out=True)
    with pytest.raises(H.HeldOutError, match="already exists"):
        HR.claim(prep)


def test_dev_mode_needs_dev_cases_and_refuses_reserved_ones(world, tmp_path):
    with pytest.raises(HR.RunError, match="needs --cases"):
        HR.prepare("baro-onset", held_out=False)
    with pytest.raises(HR.RunError, match="--cases is not allowed"):
        HR.prepare("baro-onset", held_out=True, cases_path="x.csv")
    bad = tmp_path / "c.csv"
    _write_split(bad, [DEV_ID, *RESERVED])
    with pytest.raises(HR.RunError, match="reserved"):
        HR.prepare("baro-onset", held_out=False, cases_path=bad)
    good = tmp_path / "g.csv"
    _write_split(good, [DEV_ID])
    prep = HR.prepare("baro-onset", held_out=False, cases_path=good)
    assert prep.ticket is None and prep.out.parent == tmp_path / "verifier" / HR.DEV_DIR


def test_run_hidden_fault_hands_the_pass_to_every_check(world, monkeypatch):
    real_guard = guards.assert_cases_allowed
    seen = []

    def spy(ids, held_out=None):
        seen.append((list(ids), held_out))
        raise RuntimeError("stop after the guard")

    monkeypatch.setattr(guards, "assert_cases_allowed", spy)
    t = H.open_pass()
    run = _run(TEST_IDS[0])
    with pytest.raises(RuntimeError, match="stop after the guard"):
        HF.run_hidden_fault(TEST_IDS[0], run["diagnosis"], ["disk"], tools=types.SimpleNamespace(con=None),
                            run_record=run, held_out=t)
    assert seen == [([TEST_IDS[0]], t)]
    monkeypatch.setattr(guards, "assert_cases_allowed", real_guard)
    with pytest.raises(SplitGuardError, match="not in the dev split"):     # dev (no pass): the dev guard, as before
        HF.run_hidden_fault(TEST_IDS[0], run["diagnosis"], ["disk"], tools=types.SimpleNamespace(con=None),
                            run_record=run)


@pytest.mark.parametrize("task", sorted(HR.TASKS))
def test_each_run_refuses_while_its_lock_is_held(world, tmp_path, task):
    run = {"baro-onset": lambda: HR.run_baro_onset(held_out=True, store=_store()),
           "path-sanity": lambda: HR.run_path_sanity(held_out=True, con=object(), eval_config=object()),
           "hidden-fault": lambda: HR.run_hidden_fault_set(held_out=True, sweep_dir=_sweep(tmp_path), model_keys=[MK])}
    with H.held_out_lock(task), pytest.raises(H.HeldOutError, match="run is going"):
        run[task]()
    assert not H.marker_path(task).exists()


def test_hidden_fault_refuses_stray_files_in_the_sweep(world, tmp_path):
    sweep = _sweep(tmp_path)
    (sweep / MK / f"{TEST_IDS[0]}.r2.json").write_text("{}")
    with pytest.raises(SV.SweepVerdictsError, match="not an attempt-1, repeat-1 run"):
        HR.run_hidden_fault_set(held_out=True, sweep_dir=sweep, model_keys=[MK])
    assert not H.marker_path("hidden-fault").exists()


# ---------------------------------------------------------------- #127: a deleted marker is not a fresh start
def _head(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], check=True, capture_output=True,
                          text=True).stdout.strip()


def _delete_claim(world, marker, out, *, commit_deletion):
    """The #127 bypass: delete both the committed marker and the claimed folder (optionally committing it)."""
    import shutil
    marker.unlink()
    shutil.rmtree(out)
    if commit_deletion:
        _commit_markers(world)


@pytest.mark.parametrize("commit_deletion", [False, True])
def test_claim_refuses_a_new_claim_after_the_marker_and_folder_are_deleted(world, tmp_path, commit_deletion):
    t = H.open_pass()
    out = tmp_path / "v" / "heldout" / "prod-abc"
    H.claim("prod", out, t, log=lambda m: None)
    _commit_markers(world)
    first = _head(world["repo"])
    _delete_claim(world, H.marker_path("prod"), out, commit_deletion=commit_deletion)
    for folder in ("prod-abc", "prod-new"):                     # the same name or a new one
        with pytest.raises(H.HeldOutError, match=rf"docs/verifier/held_out/prod.json is not here.*first in {first}"):
            H.claim("prod", tmp_path / "v" / "heldout" / folder, t, log=lambda m: None)
    assert not H.marker_path("prod").exists() and not any((tmp_path / "v" / "heldout").iterdir())   # nothing written
    H.claim("other", tmp_path / "v" / "heldout" / "other-1", t, log=lambda m: None)    # other producers unaffected


def test_a_leftover_folder_manifest_is_not_reclaimed_once_the_marker_has_history(world, tmp_path):
    t = H.open_pass()
    out = tmp_path / "v" / "heldout" / "prod-abc"
    H.claim("prod", out, t, log=lambda m: None)
    _commit_markers(world)
    H.marker_path("prod").unlink()                              # the marker only: the folder's manifest is left
    with pytest.raises(H.HeldOutError, match="git history shows it was committed"):
        H.claim("prod", out, t, log=lambda m: None)


def test_marker_history_names_the_first_commit_and_sees_every_ref(world):
    repo, marker = world["repo"], H.marker_path("prod")
    assert H.marker_history(marker) is None                     # never committed
    _git(repo, "checkout", "-q", "-b", "elsewhere")
    marker.parent.mkdir(parents=True)
    marker.write_text("{}\n")
    _commit_markers(world)
    first = _head(repo)
    marker.write_text('{"x": 1}\n')
    _commit_markers(world)
    _git(repo, "checkout", "-q", "-")                           # a branch that never had it: --all still sees it
    assert not marker.exists()
    assert H.marker_history(marker).split()[0] == first


def test_marker_history_fails_closed(world, tmp_path, monkeypatch):
    with pytest.raises(H.HeldOutError, match="not inside the repo"):
        H.marker_history(tmp_path / "outside.json")
    not_a_repo = tmp_path / "plain"
    (not_a_repo / "docs").mkdir(parents=True)
    with pytest.raises(H.HeldOutError, match="git log failed"):
        H.marker_history(not_a_repo / "docs" / "m.json", not_a_repo)
    monkeypatch.setattr(H.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("no git")))
    with pytest.raises(H.HeldOutError, match="cannot run git"):
        H.marker_history(H.marker_path("prod"))


@pytest.mark.parametrize("commit_deletion", [False, True])
@pytest.mark.parametrize("task", sorted(HR.TASKS))
def test_each_run_refuses_a_new_claim_after_its_marker_and_folder_are_deleted(world, tmp_path, task, commit_deletion):
    prep = HR.prepare(task, held_out=True)
    HR.claim(prep)
    _commit_markers(world)
    _delete_claim(world, H.marker_path(task), prep.out, commit_deletion=commit_deletion)
    prep = HR.prepare(task, held_out=True)
    with pytest.raises(H.HeldOutError, match="git history shows it was committed"):
        HR.claim(prep)
    assert not H.marker_path(task).exists()


@pytest.mark.parametrize("commit_deletion", [False, True])
def test_sweep_verdicts_refuses_a_new_claim_after_its_marker_and_folder_are_deleted(world, tmp_path, commit_deletion):
    sweep = _sweep(tmp_path)
    res = _sv(sweep, variant="full_system", checks=Spy().registry(FULL))
    _commit_markers(world)
    _delete_claim(world, H.marker_path("sweep_verdicts-full_system"), res.out_dir, commit_deletion=commit_deletion)
    spy = Spy()
    with pytest.raises(H.HeldOutError, match="git history shows it was committed"):
        _sv(sweep, variant="full_system", checks=spy.registry(FULL))
    assert spy.seen == [] and not res.out_dir.exists()


def test_held_out_sweep_must_be_the_folder_the_agent_marker_claims(world, tmp_path):
    t = H.open_pass()
    sweep = _sweep(tmp_path, name="claimed")
    assert H.held_out_sweep(sweep, t)["freeze_record_sha256"] == REC
    copy = _sweep(tmp_path, name="copy")
    _claim_agent_sweep(world["repo"], "claimed")                # the marker still names the first folder
    with pytest.raises(H.HeldOutError, match=r"copy is not the claimed held-out sweep \('claimed'"):
        H.held_out_sweep(copy, t)
    _claim_agent_sweep(world["repo"], "claimed", record="other")
    with pytest.raises(H.HeldOutError, match="under another M2 freeze record"):
        H.held_out_sweep(sweep, t)
    _claim_agent_sweep(world["repo"], "claimed")
    H.agent_sweep_marker().write_text(json.dumps({"sweep_id": "claimed", "freeze_record_sha256": REC, "x": 1}))
    with pytest.raises(H.HeldOutError, match="not committed unchanged"):
        H.held_out_sweep(sweep, t)
    H.agent_sweep_marker().unlink()
    with pytest.raises(H.HeldOutError, match="no held-out sweep was claimed"):
        H.held_out_sweep(sweep, t)


# ---------------------------------------------------------------- 4.1 poisoned sweeps: each variant's own claim
# (Sonika, #134 review: #131 records each held-out poisoned sweep under poison[<variant>].sweep_id). Variant names are
# fixture labels; held_out_sweep does not interpret them.
def test_two_poison_variants_claimed_separately_are_each_accepted(world, tmp_path):
    t, repo = H.open_pass(), world["repo"]
    main = _sweep(tmp_path, name="ho-main")
    pa = _sweep(tmp_path, name="ho-poison-a", poison="variant_a")
    pb = _sweep(tmp_path, name="ho-poison-b", poison="variant_b")
    _claim_agent_sweep(repo, "ho-main", poison={"variant_a": "ho-poison-a"})          # variant a claimed first
    assert H.held_out_sweep(main, t)["freeze_record_sha256"] == REC
    assert H.held_out_sweep(pa, t)["freeze_record_sha256"] == REC
    with pytest.raises(H.HeldOutError, match=r"has no poison\['variant_b'\] claim"):   # b is not claimed yet
        H.held_out_sweep(pb, t)
    _claim_agent_sweep(repo, "ho-main", poison={"variant_a": "ho-poison-a", "variant_b": "ho-poison-b"})   # then b
    for d in (main, pa, pb):
        assert H.held_out_sweep(d, t)["freeze_record_sha256"] == REC


def test_a_poisoned_sweep_is_checked_against_its_own_variant_only(world, tmp_path):
    t, repo = H.open_pass(), world["repo"]
    _sweep(tmp_path, name="ho-poison-a", poison="variant_a")
    _sweep(tmp_path, name="ho-poison-b", poison="variant_b")
    wrong_variant = _sweep(tmp_path, name="ho-poison-a2", poison="variant_b")       # b's manifest, a's-like folder
    as_main = _sweep(tmp_path, name="ho-main-p", poison="variant_a")                # poisoned, named as the main sweep
    _claim_agent_sweep(repo, "ho-main-p", poison={"variant_a": "ho-poison-a", "variant_b": "ho-poison-b"})
    with pytest.raises(H.HeldOutError, match=r"ho-poison-a2 is not the claimed poisoned held-out sweep for "
                                             r"'variant_b' \('ho-poison-b'"):
        H.held_out_sweep(wrong_variant, t)
    with pytest.raises(H.HeldOutError, match="not the claimed poisoned held-out sweep for 'variant_a'"):
        H.held_out_sweep(as_main, t)                         # the top-level sweep_id does not admit a poisoned sweep
    main_named_as_poison = _sweep(tmp_path, name="ho-poison-b2")                    # an unpoisoned held-out sweep
    _claim_agent_sweep(repo, "ho-main-p", poison={"variant_b": "ho-poison-b2"})
    with pytest.raises(H.HeldOutError, match=r"ho-poison-b2 is not the claimed held-out sweep \('ho-main-p'"):
        H.held_out_sweep(main_named_as_poison, t)            # a poison claim does not admit an unpoisoned sweep


def test_a_poison_claim_needs_the_marker_committed_and_the_same_freeze_record(world, tmp_path):
    t, repo = H.open_pass(), world["repo"]
    pa = _sweep(tmp_path, name="ho-poison-a", poison="variant_a")
    _claim_agent_sweep(repo, "ho-main", record="other", poison={"variant_a": "ho-poison-a"})
    with pytest.raises(H.HeldOutError, match="under another M2 freeze record"):
        H.held_out_sweep(pa, t)
    _claim_agent_sweep(repo, "ho-main", poison={"variant_a": "ho-poison-a"})
    marker = H.agent_sweep_marker()
    data = json.loads(marker.read_text())
    data["poison"]["variant_b"] = {"sweep_id": "ho-poison-b"}                       # claimed, not yet committed
    marker.write_text(json.dumps(data))
    with pytest.raises(H.HeldOutError, match="not committed unchanged"):
        H.held_out_sweep(pa, t)
