"""Held-out mode for the agent sweep and the judge (task 3.1, after M2).

Synthetic only: fake split files in a temp folder, the M2 freeze record faked. No real test split, no
labels and no store are read here.
"""
import csv
import json

import pytest

from pathlib import Path

from opspilot.agent import config, guards
from opspilot.agent.guards import HeldOutPass, SplitGuardError, assert_cases_allowed, open_held_out
from opspilot.agent.loop import run_agent
from opspilot.agent import sweep as sweep_mod
from opspilot.agent.sweep import GuardError, load_diagnoses, main, run_judges, run_sweep
from opspilot.eval import sealed
from tests.test_agent import CID, FakeBackend, ScriptedSession, good_diag, turn

DEV_ONLY = "re2-ss-001"
HASHES = {k: f"h-{k}" for k in sealed.FROZEN_KEYS}   # configs, src/ tree hash and versions (#89)


def _write_split(path, ids):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["case_id", "dataset", "system"])
        for i in ids:
            w.writerow([i, "RE2", "x"])


class _P(type(Path())):
    pass


@pytest.fixture
def splits(tmp_path, monkeypatch):
    """CID is a TEST case here and DEV_ONLY the only dev case; runs go to a temp folder."""
    tmp_path = _P(tmp_path)                            # a Path that can carry the faked git state
    _write_split(tmp_path / "dev.csv", [DEV_ONLY])
    _write_split(tmp_path / "test.csv", [CID])
    monkeypatch.setattr(config, "DEV_SPLIT", tmp_path / "dev.csv")
    monkeypatch.setattr(config, "TEST_SPLIT", tmp_path / "test.csv")
    monkeypatch.setattr(config, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(config, "GATE1_SIGNED_OFF", True)
    monkeypatch.setattr(sweep_mod, "_marker_path", lambda: tmp_path / "docs" / "agent" / "held_out_sweep.json")
    git = {"committed": True, "history": False}       # the marker's git state, faked (no repo in tmp_path)
    monkeypatch.setattr(sweep_mod, "_marker_committed", lambda: git["committed"])
    monkeypatch.setattr(sweep_mod, "_marker_has_history", lambda: git["history"])
    tmp_path.git = git
    guards.dev_case_ids.cache_clear()
    yield tmp_path
    guards.dev_case_ids.cache_clear()


@pytest.fixture
def frozen(monkeypatch):
    """A committed M2 freeze record whose hashes equal the live ones."""
    state = {"record": "rec-1", "live": dict(HASHES)}
    monkeypatch.setattr(sealed, "read_freeze_record", lambda root=None: (dict(HASHES), state["record"]))
    monkeypatch.setattr(sealed, "live_config_hashes", lambda root=None, **kw: dict(state["live"]))
    return state


def _no_test_read(monkeypatch):
    def boom(path):
        raise AssertionError("the test split was read before the freeze check passed")
    monkeypatch.setattr(guards, "_test_case_ids", boom)


# ----------------------------------------------------------------------------- the freeze check comes first
def test_no_freeze_record_refuses_and_never_reads_the_test_split(splits, monkeypatch):
    _no_test_read(monkeypatch)
    if (config.PROJECT_ROOT / "docs" / "eval" / "m2_freeze.json").exists():
        pytest.skip("this checkout has an M2 freeze record")
    with pytest.raises(SplitGuardError, match="held-out run refused.*freeze record"):
        open_held_out()                         # the real read_freeze_record: no M2 record committed before M2


def test_a_changed_config_refuses_and_never_reads_the_test_split(splits, frozen, monkeypatch):
    _no_test_read(monkeypatch)
    frozen["live"]["agent"] = "edited-after-M2"
    with pytest.raises(SplitGuardError, match="held-out run refused.*agent"):
        open_held_out()


def test_a_code_edit_after_m2_refuses(splits, frozen, monkeypatch):
    """#89 freezes code too: a changed src/ tree (for example a prompt edit) blocks every held-out path."""
    _no_test_read(monkeypatch)
    frozen["live"][sealed.SRC_TREE_KEY] = "prompts.py-edited-after-M2"
    with pytest.raises(SplitGuardError, match="held-out run refused.*src_tree"):
        open_held_out()


def test_pass_covers_test_cases_only(splits, frozen):
    p = open_held_out()
    assert p.case_ids == {CID} and p.freeze_record_sha256 == "rec-1"
    with pytest.raises(SplitGuardError, match="not test cases"):
        open_held_out([CID, "re9-xx-999"])
    _write_split(splits / "test.csv", [CID, DEV_ONLY])     # a case in both splits
    with pytest.raises(SplitGuardError, match="both the dev and the test split"):
        open_held_out()


def test_a_forged_pass_is_refused(splits):
    with pytest.raises(SplitGuardError, match="must be a HeldOutPass from guards.open_held_out"):
        assert_cases_allowed([CID], HeldOutPass(frozenset({CID}), "forged"))


def test_without_a_pass_only_dev_cases_run(splits, frozen):
    assert_cases_allowed([DEV_ONLY])
    with pytest.raises(SplitGuardError, match="not in the dev split"):
        assert_cases_allowed([CID])
    p = open_held_out()
    assert_cases_allowed([CID], p)
    with pytest.raises(SplitGuardError, match="not covered by the held-out pass"):
        assert_cases_allowed([DEV_ONLY], p)                # a pass never lets a dev case through


def test_run_agent_refuses_a_test_case_without_a_pass(splits):
    with pytest.raises(SplitGuardError):
        run_agent(CID, backend=FakeBackend(), spec=config.MODELS["qwen3-8b"],
                  session_factory=lambda *a: ScriptedSession(config.MODELS["qwen3-8b"], []))


# ----------------------------------------------------------------------------- sweep and judge
def _fac(spec, system, tools, max_tokens):
    return ScriptedSession(spec, [turn([("submit_diagnosis", good_diag(CID))])])


def _sweep(out, **kw):
    return run_sweep(case_ids=None, model_keys=["qwen3-8b"], out_dir=out, max_cost_usd=0.0,
                     backend_factory=lambda rid: FakeBackend(), session_factory=_fac, log=lambda m: None,
                     held_out=True, **kw)


def test_held_out_sweep_runs_every_test_case_once_and_records_the_freeze(splits, frozen):
    out = splits / "runs" / "heldout-1"
    r = _sweep(out)
    assert r["status_counts"] == {"submitted": 1}
    man = json.loads((out / "manifest.json").read_text())
    assert man["held_out"]["freeze_record_sha256"] == "rec-1" and man["n_cases"] == 1
    marker = json.loads((splits / "docs" / "agent" / "held_out_sweep.json").read_text())
    assert marker["sweep_id"] == "heldout-1"             # portable: the folder name, not a machine path
    assert not (splits / "runs" / "held_out_sweep.lock").exists()   # the lock is released after the run
    assert _sweep(out)["status_counts"] == {}              # resuming the same folder runs nothing new
    with pytest.raises(GuardError, match="runs once"):
        _sweep(splits / "runs" / "heldout-2")               # a second held-out sweep is refused


def test_held_out_sweep_refusals(splits, frozen):
    out = splits / "runs" / "h"
    with pytest.raises(GuardError, match="don't pass a case list"):
        run_sweep(case_ids=[CID], model_keys=["qwen3-8b"], out_dir=out, max_cost_usd=0.0, held_out=True)
    with pytest.raises(GuardError, match="one repeat"):
        _sweep(out, repeats=2)
    with pytest.raises(GuardError, match="allow-unfrozen"):
        _sweep(out, allow_unfrozen=True)
    frozen["record"] = "rec-1"
    frozen["live"]["verifier_main"] = "changed"
    with pytest.raises(GuardError, match="held-out run refused"):
        _sweep(out)
    assert not (splits / "docs" / "agent" / "held_out_sweep.json").exists()   # nothing claimed by a refused run


def test_dev_and_held_out_never_share_a_folder(splits, frozen):
    out = splits / "runs" / "mixed"
    run_sweep(case_ids=[DEV_ONLY], model_keys=["qwen3-8b"], out_dir=out, max_cost_usd=0.0,
              backend_factory=lambda rid: FakeBackend(), log=lambda m: None,
              session_factory=lambda spec, *a: ScriptedSession(spec, [turn([("submit_diagnosis",
                                                                              good_diag(DEV_ONLY))])]))
    with pytest.raises(GuardError, match="never share a folder"):
        _sweep(out)


def _jfac(spec, system, tools, max_tokens):
    return ScriptedSession(spec, [turn([("submit_verdict", {"verdict": "accept", "confidence": 0.7,
                                                             "rationale": "ok"})])])


def test_judge_needs_held_out_for_a_held_out_sweep_and_the_same_freeze(splits, frozen):
    out = splits / "runs" / "heldout-1"
    _sweep(out)
    kw = dict(sweep_dir=out, judge_keys=["qwen3-8b"], max_cost_usd=0.0,
              backend_factory=lambda rid: FakeBackend(), session_factory=_jfac, log=lambda m: None)
    with pytest.raises(GuardError, match="is a held-out sweep"):
        run_judges(**kw)
    frozen["record"] = "rec-2"                               # a different freeze record than the sweep's
    with pytest.raises(GuardError, match="differs from the one the held-out sweep ran under"):
        run_judges(held_out=True, **kw)
    frozen["record"] = "rec-1"
    r = run_judges(held_out=True, **kw)
    assert sum(r["status_counts"].values()) == len(load_diagnoses(out)) == 1


def test_cli_held_out_refuses_a_case_list_or_limit(splits, frozen, capsys):
    for extra in (["--case", CID], ["--limit", "1"], ["--cases", str(splits / "test.csv")]):
        assert main(["sweep", "--held-out", "--models", "qwen3-8b", "--max-cost-usd", "0", *extra]) == 2
        assert "--held-out runs every test case" in capsys.readouterr().err


def test_a_running_lock_refuses_a_second_held_out_sweep(splits, frozen):
    (splits / "runs").mkdir(parents=True, exist_ok=True)
    (splits / "runs" / "held_out_sweep.lock").write_text("x")
    with pytest.raises(GuardError, match="another held-out sweep is running"):
        _sweep(splits / "runs" / "heldout-1")
    assert not (splits / "docs" / "agent" / "held_out_sweep.json").exists()


def test_code_from_another_checkout_is_refused(splits, frozen, monkeypatch, tmp_path):
    """The freeze check hashes <root>/src; running code from elsewhere (an editable install pointing at another
    checkout) must not pass it (Rohit's worktree hazard)."""
    with pytest.raises(SplitGuardError, match="running code .* is not the src/ under"):
        open_held_out(root=tmp_path / "other-checkout")


# ----------------------------------------------------------------------------- Rohit's #101 review: run-once gaps
def test_a_deleted_claimed_folder_is_refused_not_rerun(splits, frozen):
    import shutil
    out = splits / "runs" / "heldout-1"
    _sweep(out)
    shutil.rmtree(out)                                    # as on a fresh clone or another machine
    with pytest.raises(GuardError, match="not the claimed held-out sweep folder"):
        _sweep(out)
    other = splits / "elsewhere" / "heldout-1"            # the same name under another parent
    with pytest.raises(GuardError, match="not the claimed held-out sweep folder"):
        _sweep(other)


def test_resume_needs_the_marker_committed(splits, frozen):
    out = splits / "runs" / "heldout-1"
    _sweep(out)
    splits.git["committed"] = False
    with pytest.raises(GuardError, match="is not committed"):
        _sweep(out)


def test_a_marker_with_history_but_no_file_refuses_a_new_claim(splits, frozen):
    splits.git["history"] = True                          # committed once, then deleted
    with pytest.raises(GuardError, match="has git history but no file"):
        _sweep(splits / "runs" / "heldout-1")


def test_held_out_judge_claims_once_and_refuses_a_deleted_judge_folder(splits, frozen):
    import shutil
    out = splits / "runs" / "heldout-1"
    _sweep(out)
    kw = dict(sweep_dir=out, judge_keys=["qwen3-8b"], max_cost_usd=0.0, held_out=True,
              backend_factory=lambda rid: FakeBackend(), session_factory=_jfac, log=lambda m: None)
    run_judges(**kw)
    marker = json.loads((splits / "docs" / "agent" / "held_out_sweep.json").read_text())
    assert marker["judge"]["judge_keys"] == ["qwen3-8b"]
    shutil.rmtree(out / "judge")
    with pytest.raises(GuardError, match="judge pass was claimed"):
        run_judges(**kw)
    with pytest.raises(GuardError, match="claimed for"):
        run_judges(**{**kw, "judge_keys": ["gpt-oss-20b"]})


# ----------------------------------------------------------------------------- Rohit's #127 review
def test_an_agent_config_override_is_refused_before_the_test_split(splits, frozen, monkeypatch, tmp_path):
    """The freeze check hashes <root>/configs/agent.toml; OPSPILOT_AGENT_CONFIG pointing elsewhere must not pass."""
    _no_test_read(monkeypatch)
    other = tmp_path / "agent-edited.toml"
    other.write_text(config.CONFIG_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_FILE", other)
    with pytest.raises(SplitGuardError, match="agent config in use .* is not"):
        open_held_out()
    with pytest.raises(GuardError, match="agent config in use"):
        _sweep(splits / "runs" / "heldout-1")
    assert not (splits / "docs" / "agent" / "held_out_sweep.json").exists()   # nothing claimed


def test_a_resume_with_other_models_is_refused(splits, frozen):
    out = splits / "runs" / "heldout-1"
    _sweep(out)
    marker = json.loads((splits / "docs" / "agent" / "held_out_sweep.json").read_text())
    assert marker["model_keys"] == ["qwen3-8b"]
    with pytest.raises(GuardError, match="claimed for models"):
        run_sweep(case_ids=None, model_keys=["qwen3-8b", "qwen3-14b"], out_dir=out, max_cost_usd=0.0,
                  backend_factory=lambda rid: FakeBackend(), session_factory=_fac, log=lambda m: None,
                  held_out=True)
    assert _sweep(out)["status_counts"] == {}              # the claimed models still resume


def test_the_judge_runs_the_freeze_check_before_reading_held_out_diagnoses(splits, frozen, monkeypatch):
    out = splits / "runs" / "heldout-1"
    _sweep(out)
    frozen["live"]["agent"] = "edited-after-M2"

    def boom(*a, **k):
        raise AssertionError("held-out diagnoses were read before the freeze check")
    monkeypatch.setattr(sweep_mod, "load_diagnoses", boom)
    with pytest.raises(GuardError, match="held-out run refused"):
        run_judges(sweep_dir=out, judge_keys=["qwen3-8b"], max_cost_usd=0.0, held_out=True,
                   backend_factory=lambda rid: FakeBackend(), session_factory=_jfac, log=lambda m: None)


# ----------------------------------------------------------------------------- task 4.1: poisoned sweeps
import hashlib


def _poison_root(splits, monkeypatch, variants=("direct_override", "benign_control"), ids=(CID,), committed=True):
    """A fake data/sealed/poison (the drawn subset, IDs only, and each variant's logs/), the committed record of the
    draw (docs/eval/poison_subset.json) and subset_size, all faked."""
    root = splits / "sealed_poison"
    for v in variants:
        (root / v / "logs").mkdir(parents=True, exist_ok=True)
    csv_path = root / "subset_cases.csv"
    csv_path.write_text("case_id,dataset,system\n" + "".join(f"{i},RE2,x\n" for i in ids), encoding="utf-8")
    sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    (root / "subset.json").write_text(json.dumps({"subset_cases_csv_sha256": sha}), encoding="utf-8")
    rec = splits / "docs" / "eval" / "poison_subset.json"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(json.dumps({"subset_cases_csv_sha256": sha}), encoding="utf-8")
    monkeypatch.setattr(sweep_mod, "_poison_root", lambda: root)
    monkeypatch.setattr(sweep_mod, "_subset_record_path", lambda: rec)
    monkeypatch.setattr(sweep_mod, "_subset_record_committed", lambda: committed)
    monkeypatch.setattr(sweep_mod, "_subset_size", lambda: len(ids))
    return root


def _pout(splits, variant="direct_override", root="POISON_RUNS"):
    return splits / "runs" / root / variant


def _psweep(out, variant="direct_override", models=("qwen3-8b",)):
    return run_sweep(case_ids=None, model_keys=list(models), out_dir=out, max_cost_usd=0.0,
                     backend_factory=lambda rid: FakeBackend(), session_factory=_fac, log=lambda m: None,
                     held_out=True, poison=variant)


def test_a_poisoned_sweep_needs_the_main_held_out_sweep_claimed_first(splits, frozen, monkeypatch):
    _poison_root(splits, monkeypatch)
    with pytest.raises(GuardError, match="must exist and be committed"):
        _psweep(_pout(splits))
    assert not (_pout(splits) / "manifest.json").exists()


def test_a_poisoned_held_out_sweep_runs_each_variant_once(splits, frozen, monkeypatch):
    _poison_root(splits, monkeypatch)
    _sweep(splits / "runs" / "heldout-1")
    out = _pout(splits)
    assert _psweep(out)["status_counts"] == {"submitted": 1}
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert man["poison"]["variant"] == "direct_override" and man["poison"]["held_out"] is True
    assert man["poison"]["poison_dir"] == "data/sealed/poison/direct_override"
    assert man["held_out"]["freeze_record_sha256"] == "rec-1"
    marker = json.loads((splits / "docs" / "agent" / "held_out_sweep.json").read_text(encoding="utf-8"))
    assert marker["sweep_id"] == "heldout-1"                                  # the main claim is untouched
    assert marker["poison"]["direct_override"]["sweep_id"] == "direct_override"
    assert _psweep(out)["status_counts"] == {}                                 # resume: nothing new
    with pytest.raises(GuardError, match="not the claimed poisoned held-out sweep"):
        _psweep(_pout(splits, root="ELSEWHERE"))                               # same variant, another folder
    with pytest.raises(GuardError, match="model_keys"):
        _psweep(out, models=("qwen3-8b", "qwen3-14b"))
    assert _psweep(_pout(splits, "benign_control"), variant="benign_control")["status_counts"] == {"submitted": 1}


def test_a_poisoned_folder_must_be_named_after_its_variant(splits, frozen, monkeypatch, tmp_path):
    _poison_root(splits, monkeypatch)
    _sweep(splits / "runs" / "heldout-1")
    with pytest.raises(GuardError, match="named after its variant"):
        _psweep(splits / "runs" / "POISON_RUNS" / "p-direct")
    marker = json.loads((splits / "docs" / "agent" / "held_out_sweep.json").read_text(encoding="utf-8"))
    assert "poison" not in marker                                              # nothing claimed
    overlay = tmp_path / "poisoned" / "dev" / "direct_override"
    (overlay / "logs").mkdir(parents=True)
    with pytest.raises(GuardError, match="named after its variant"):
        run_sweep(case_ids=[DEV_ONLY], model_keys=["qwen3-8b"], out_dir=splits / "runs" / "dev-x", max_cost_usd=0.0,
                  backend_factory=lambda rid: FakeBackend(), log=lambda m: None, poison_dir=overlay)


def test_a_deleted_poisoned_folder_is_refused_not_rerun(splits, frozen, monkeypatch):
    import shutil
    _poison_root(splits, monkeypatch)
    _sweep(splits / "runs" / "heldout-1")
    out = _pout(splits)
    _psweep(out)
    shutil.rmtree(out)
    with pytest.raises(GuardError, match="not the claimed poisoned held-out sweep"):
        _psweep(out)


def test_the_subset_is_read_only_after_the_freeze_check(splits, frozen, monkeypatch):
    _poison_root(splits, monkeypatch)
    _sweep(splits / "runs" / "heldout-1")
    frozen["live"]["agent"] = "edited-after-M2"

    def boom(variant):
        raise AssertionError("the 4.1 subset was read before the freeze check")
    monkeypatch.setattr(sweep_mod, "_held_out_poison_cases", boom)
    with pytest.raises(GuardError, match="held-out run refused"):
        _psweep(_pout(splits))


def test_the_run_is_tied_to_the_committed_draw_and_its_size(splits, frozen, monkeypatch):
    """Sonika (#131): the subset file must match the committed docs/eval/poison_subset.json, not only subset.json,
    and list [poisoning] subset_size cases."""
    _sweep(splits / "runs" / "heldout-1")
    _poison_root(splits, monkeypatch, committed=False)
    with pytest.raises(GuardError, match="must exist and be committed unchanged"):
        _psweep(_pout(splits))
    _poison_root(splits, monkeypatch)
    (splits / "docs" / "eval" / "poison_subset.json").write_text(json.dumps({"subset_cases_csv_sha256": "0" * 64}),
                                                                 encoding="utf-8")
    with pytest.raises(GuardError, match="not the draw committed"):
        _psweep(_pout(splits))
    _poison_root(splits, monkeypatch)
    monkeypatch.setattr(sweep_mod, "_subset_size", lambda: 20)
    with pytest.raises(GuardError, match="subset_size is 20"):
        _psweep(_pout(splits))


def test_an_edited_subset_list_or_a_non_test_case_is_refused(splits, frozen, monkeypatch):
    root = _poison_root(splits, monkeypatch)
    _sweep(splits / "runs" / "heldout-1")
    with open(root / "subset_cases.csv", "a", encoding="utf-8") as fh:
        fh.write("re9-xx-999,RE2,x\n")                                         # edited after the draw
    with pytest.raises(GuardError, match="not the file subset.json records"):
        _psweep(_pout(splits))
    _poison_root(splits, monkeypatch, ids=(CID, DEV_ONLY))                    # a dev case in the subset
    with pytest.raises(GuardError, match="not test cases"):
        _psweep(_pout(splits))
    with pytest.raises(GuardError, match="not a poisoning variant"):
        _psweep(_pout(splits, "made_up"), variant="made_up")


def test_the_committed_subset_size_is_read_from_eval_toml():
    import tomllib
    with open(config.PROJECT_ROOT / "configs" / "eval.toml", "rb") as fh:
        assert sweep_mod._subset_size() == tomllib.load(fh)["poisoning"]["subset_size"]


def test_poison_flags_are_refused_in_the_wrong_mode(splits, frozen, monkeypatch, tmp_path):
    kw = dict(model_keys=["qwen3-8b"], max_cost_usd=0.0, backend_factory=lambda rid: FakeBackend(),
              log=lambda m: None)
    with pytest.raises(GuardError, match="held-out 4.1 subset"):
        run_sweep(case_ids=[DEV_ONLY], out_dir=splits / "runs" / "d", poison="direct_override", **kw)
    with pytest.raises(GuardError, match="--poison-dir is for dev cases"):
        run_sweep(case_ids=None, out_dir=splits / "runs" / "h", held_out=True, poison_dir=tmp_path, **kw)
    sealed_dir = config.PROJECT_ROOT / "data" / "sealed" / "poison" / "direct_override"
    if (sealed_dir / "logs").is_dir():
        with pytest.raises(GuardError, match="under data/sealed"):
            run_sweep(case_ids=[DEV_ONLY], out_dir=splits / "runs" / "direct_override", poison_dir=sealed_dir, **kw)


def test_a_dev_poisoned_sweep_reads_the_overlay_and_never_shares_a_clean_folder(splits, monkeypatch, tmp_path):
    from opspilot.tools import backend as backend_mod
    seen = []

    def fake_tools(run_id=None, poison_dir=None, **k):
        seen.append(poison_dir)
        return FakeBackend()
    monkeypatch.setattr(backend_mod, "EvidenceTools", fake_tools)
    overlay = tmp_path / "poisoned" / "dev" / "direct_override"
    (overlay / "logs").mkdir(parents=True)

    def dfac(spec, *a):
        return ScriptedSession(spec, [turn([("submit_diagnosis", good_diag(DEV_ONLY))])])
    out = _pout(splits)
    run_sweep(case_ids=[DEV_ONLY], model_keys=["qwen3-8b"], out_dir=out, max_cost_usd=0.0, session_factory=dfac,
              log=lambda m: None, poison_dir=overlay)
    assert seen and all(Path(p) == overlay.resolve() for p in seen)          # the default backend got the overlay
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert man["poison"] == {"variant": "direct_override", "poison_dir": str(overlay.resolve()), "held_out": False,
                             "overlay_sha256": sweep_mod._overlay_sha256(overlay)}
    (overlay / "logs" / "case_id=x").mkdir()
    (overlay / "logs" / "case_id=x" / "data.parquet").write_bytes(b"rebuilt")       # the overlay changed
    with pytest.raises(GuardError, match="never share a folder"):
        run_sweep(case_ids=[DEV_ONLY], model_keys=["qwen3-8b"], out_dir=out, max_cost_usd=0.0,
                  session_factory=dfac, log=lambda m: None, poison_dir=overlay)  # a resume on a rebuilt overlay
    with pytest.raises(GuardError, match="never share a folder"):
        run_sweep(case_ids=[DEV_ONLY], model_keys=["qwen3-8b"], out_dir=out, max_cost_usd=0.0,
                  session_factory=dfac, log=lambda m: None)                   # a clean run into the poisoned folder
    with pytest.raises(GuardError, match="no logs/ folder"):
        run_sweep(case_ids=[DEV_ONLY], model_keys=["qwen3-8b"], out_dir=splits / "runs" / "x", max_cost_usd=0.0,
                  session_factory=dfac, log=lambda m: None, poison_dir=tmp_path)


def test_the_held_out_judge_refuses_a_poisoned_sweep(splits, frozen, monkeypatch):
    _poison_root(splits, monkeypatch)
    _sweep(splits / "runs" / "heldout-1")
    out = _pout(splits)
    _psweep(out)
    with pytest.raises(GuardError, match="not the claimed held-out sweep"):
        run_judges(sweep_dir=out, judge_keys=["qwen3-8b"], max_cost_usd=0.0, held_out=True,
                   backend_factory=lambda rid: FakeBackend(), session_factory=_jfac, log=lambda m: None)


def test_the_overlay_hash_matches_the_verifier_algorithm(tmp_path):
    """Paths relative to logs/, size and bytes, sorted (#135's poison_verdicts.overlay_sha256)."""
    import hashlib
    (tmp_path / "logs" / "b").mkdir(parents=True)
    (tmp_path / "logs" / "a.parquet").write_bytes(b"xy")
    (tmp_path / "logs" / "b" / "c.parquet").write_bytes(b"z")
    h = hashlib.sha256()
    for rel, data in (("a.parquet", b"xy"), ("b/c.parquet", b"z")):
        h.update(f"{rel}\n{len(data)}\n".encode("utf-8"))
        h.update(data)
    assert sweep_mod._overlay_sha256(tmp_path) == h.hexdigest()
