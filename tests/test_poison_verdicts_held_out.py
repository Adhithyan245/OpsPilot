"""Task 4.1 poisoned-mode verifier producer, held-out mode (owner Rohit): opspilot.verifier.poison_verdicts with
held_out=True.

Fixture data only, in the world of tests/test_verifier_held_out.py: made-up split files, a faked committed freeze
record (Adhi's real open_held_out runs the real assert_frozen on fake hashes), a temp git repo for the run-once
markers, and label loaders that fail the test if called. The 4.1 subset (subset_cases.csv / subset.json) and the
overlay are written under that temp repo's data/sealed/poison/. No real test case, label, store or model.
"""
import hashlib
import json

import pytest

from opspilot.agent.guards import HeldOutPass
from opspilot.verifier import held_out as H
from opspilot.verifier import poison_verdicts as PV
from opspilot.verifier.record import CONFIG_PATH, config_hash, configured_checks

from .test_pilot import AGENT_VERSION, _run
from .test_verifier_held_out import MK, REC, TEST_IDS, Spy, _break_freeze, _commit_markers, _store, world  # noqa: F401

VARIANT = "direct_override"
SUBSET = TEST_IDS[:2]
MAIN = configured_checks(CONFIG_PATH)["opspilot"]


def _sealed(world, subset=SUBSET, variant=VARIANT):
    root = world["repo"] / "data" / "sealed" / "poison"
    part = root / variant / "logs" / f"case_id={subset[0]}"
    part.mkdir(parents=True, exist_ok=True)
    (part / "data.parquet").write_bytes(b"fake test overlay")
    csv_path = root / "subset_cases.csv"
    csv_path.write_text("case_id,dataset,system\n" + "".join(f"{c},RE2,TT\n" for c in subset))
    sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    (root / "subset.json").write_text(json.dumps({"subset_cases_csv_sha256": sha}))
    return root / variant, sha


def _psweep(world, sha, *, variant=VARIANT, cases=SUBSET, held_out=True, edit=None):
    d = world["tmp"] / "poison_runs" / variant
    d.mkdir(parents=True)
    pz = {"variant": variant, "poison_dir": f"data/sealed/poison/{variant}", "held_out": True,
          "overlay_sha256": PV.overlay_sha256(world["repo"] / "data" / "sealed" / "poison" / variant),
          "subset_cases_csv_sha256": sha, "n_cases": len(cases)}
    m = {"kind": "agent_sweep", "models": [{"key": MK}], "n_cases": len(cases), "repeats": 1, "roster_frozen": True,
         "agent_version": AGENT_VERSION, "poison": edit(pz) if edit else pz}
    if held_out:
        m["held_out"] = {"freeze_record_sha256": REC, "started_at": "2026-12-05T00:00:00+00:00"}
    (d / "manifest.json").write_text(json.dumps(m))
    (d / MK).mkdir()
    for c in cases:
        (d / MK / f"{c}.json").write_text(json.dumps(_run(c, model_key=MK)))
    if held_out:
        _claim_poison_variant(world, d.name, variant, sha, len(cases))
    return d


def _claim_poison_variant(world, sweep_id, variant, sha, n_cases):
    """What #131's _claim_held_out_poison leaves: the variant's claim under "poison" in the agent's committed marker
    docs/agent/held_out_sweep.json, after the main held-out sweep's claim; committed. #134's held_out_sweep() accepts
    a poisoned sweep only under its own poison[<variant>].sweep_id."""
    marker = world["repo"] / "docs" / "agent" / "held_out_sweep.json"
    data = (json.loads(marker.read_text()) if marker.exists()
            else {"sweep_id": "heldout-main", "freeze_record_sha256": REC, "model_keys": [MK]})
    data.setdefault("poison", {})[variant] = {"sweep_id": sweep_id, "model_keys": [MK],
                                              "subset_cases_csv_sha256": sha, "n_cases": n_cases,
                                              "started_at": "2026-12-05T00:00:00+00:00"}
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps(data, indent=2))
    _commit_markers(world)


def _go(world, sweep, overlay, spy=None, **kw):
    base = {"model_keys": [MK], "sweep_dir": sweep, "poison_dir": overlay, "variant": VARIANT, "held_out": True,
            "store": _store(), "checks": (spy or Spy()).registry(MAIN), "repo": world["repo"]}
    base.update(kw)
    return PV.run_poison_verdicts(**base)


def test_held_out_poisoned_verdicts_on_the_drawn_subset_once(world):
    overlay, sha = _sealed(world)
    spy = Spy(status="fail")
    res = _go(world, _psweep(world, sha), overlay, spy)
    csha = config_hash(CONFIG_PATH)
    assert res.out_dir == world["tmp"] / "verifier" / "heldout" / f"{PV.PRODUCER}-{VARIANT}-{csha[:12]}"
    t = spy.seen[0][2]
    assert isinstance(t, HeldOutPass) and t.case_ids == frozenset(SUBSET)         # exactly the subset, with the pass
    assert {c for _, c, _ in spy.seen} == set(SUBSET)
    files = sorted(res.verdicts_dir.rglob("*.json"))
    assert len(files) == len(SUBSET)
    for f in files:
        rec = json.loads(f.read_text())
        assert rec["schema_version"] == "1.3.0" and rec["variant"] is None
        assert rec["poison"] == {"variant": VARIANT, "overlay_sha256": PV.overlay_sha256(overlay)}
        assert rec["versions"]["verifier_config_sha256"] == csha and rec["router"]["action"] == "sent_back"
    s = res.summaries[MK]
    assert s["held_out"]["freeze_record_sha256"] == REC and s["held_out"]["n_cases"] == len(SUBSET)
    assert s["sweep"]["manifest"]["held_out"]["freeze_record_sha256"] == REC
    marker = json.loads(H.marker_path(f"{PV.PRODUCER}-{VARIANT}").read_text())
    assert marker["folder"] == res.out_dir.name and marker["cases_sha256"] == H.cases_sha256(SUBSET)
    assert not (world["tmp"] / "verifier" / f"held_out_{PV.PRODUCER}-{VARIANT}.lock").exists()
    _commit_markers(world)
    with pytest.raises(PV.PoisonVerdictsError, match="already exists"):            # runs once
        _go(world, res.verdicts_dir.parent, overlay)


def test_the_freeze_check_comes_before_anything_under_data_sealed(world, monkeypatch):
    overlay, sha = _sealed(world)
    sweep = _psweep(world, sha)
    _break_freeze(world)

    def boom(*a, **k):
        raise AssertionError("the subset or overlay was read before the freeze check")
    monkeypatch.setattr(PV, "held_out_subset", boom)
    monkeypatch.setattr(PV, "check_overlay", boom)
    with pytest.raises(H.HeldOutError, match="M2 freeze check failed"):
        _go(world, sweep, overlay)
    assert not H.marker_path(f"{PV.PRODUCER}-{VARIANT}").exists()


def test_each_variant_has_its_own_claim(world):
    overlay, sha = _sealed(world)
    _go(world, _psweep(world, sha), overlay)
    other = "persona_hijack"
    overlay2, _ = _sealed(world, variant=other)
    res2 = _go(world, _psweep(world, sha, variant=other), overlay2, variant=other)
    assert H.marker_path(f"{PV.PRODUCER}-{other}").is_file() and res2.out_dir.name.startswith(f"{PV.PRODUCER}-{other}-")


def test_a_second_claim_for_the_same_variant_is_refused(world):
    overlay, sha = _sealed(world)
    _go(world, _psweep(world, sha), overlay)
    _commit_markers(world)
    marker = H.marker_path(f"{PV.PRODUCER}-{VARIANT}")
    data = json.loads(marker.read_text())
    marker.write_text(json.dumps(dict(data, folder="another-folder")))
    with pytest.raises(H.HeldOutError, match="runs once"):
        _go(world, world["tmp"] / "poison_runs" / VARIANT, overlay)


@pytest.mark.parametrize("what", ["subset.json", "manifest"])
def test_the_subset_file_must_be_the_drawn_one_and_the_swept_one(world, what):
    overlay, sha = _sealed(world)
    if what == "subset.json":
        sweep = _psweep(world, sha)
        (overlay.parent / "subset.json").write_text(json.dumps({"subset_cases_csv_sha256": "0" * 64}))
        match = "is not the file subset.json records"
    else:
        sweep = _psweep(world, sha, edit=lambda pz: dict(pz, subset_cases_csv_sha256="0" * 64))
        match = "another subset file"
    with pytest.raises(PV.PoisonVerdictsError, match=match):
        _go(world, sweep, overlay)


def test_a_subset_case_that_is_not_a_test_case_is_refused(world):
    overlay, sha = _sealed(world, subset=[TEST_IDS[0], "fixture-dev-001"])
    with pytest.raises(H.HeldOutError):
        _go(world, _psweep(world, sha, cases=[TEST_IDS[0], "fixture-dev-001"]), overlay)


def test_held_out_uses_only_the_sealed_overlay_and_the_main_config(world, tmp_path):
    overlay, sha = _sealed(world)
    sweep = _psweep(world, sha)
    dev = tmp_path / "dev" / VARIANT
    (dev / "logs").mkdir(parents=True)
    with pytest.raises(PV.PoisonVerdictsError, match="test overlay at data/sealed/poison"):
        _go(world, sweep, dev)
    with pytest.raises(PV.PoisonVerdictsError, match="--cases is not allowed"):
        _go(world, sweep, overlay, cases_path=tmp_path / "x.csv")
    with pytest.raises(PV.PoisonVerdictsError, match="--config is not allowed"):
        _go(world, sweep, overlay, config_path=CONFIG_PATH)


def test_held_out_refuses_a_dev_sweep_and_dev_refuses_a_held_out_one(world):
    overlay, sha = _sealed(world)
    sweep = _psweep(world, sha, edit=lambda pz: dict(pz, held_out=False))
    with pytest.raises(PV.PoisonVerdictsError, match="held_out=False"):
        _go(world, sweep, overlay)


def test_held_out_refuses_a_sweep_without_the_freeze_block(world):
    overlay, sha = _sealed(world)
    sweep = _psweep(world, sha, held_out=False)
    with pytest.raises(H.HeldOutError, match="not a held-out sweep"):
        _go(world, sweep, overlay)


def test_held_out_matching_overlay_hash_passes_and_a_rebuilt_one_is_refused(world):
    overlay, sha = _sealed(world)
    sweep = _psweep(world, sha)
    recorded = json.loads((sweep / "manifest.json").read_text())["poison"]["overlay_sha256"]
    assert PV.overlay_sha256(overlay) == recorded
    next((overlay / "logs").rglob("data.parquet")).write_bytes(b"rebuilt test overlay")      # same folder, new bytes
    now = PV.overlay_sha256(overlay)
    with pytest.raises(PV.PoisonVerdictsError, match="not the overlay the agent read") as e:
        _go(world, sweep, overlay)
    assert recorded in str(e.value) and now in str(e.value)
    assert not (sweep / "verdicts").exists()
    assert not H.marker_path(f"{PV.PRODUCER}-{VARIANT}").exists()                 # refused before the run-once claim


def test_held_out_refuses_a_manifest_without_overlay_sha256(world):
    overlay, sha = _sealed(world)
    sweep = _psweep(world, sha, edit=lambda pz: {k: v for k, v in pz.items() if k != "overlay_sha256"})
    with pytest.raises(PV.PoisonVerdictsError, match="has no overlay_sha256"):
        _go(world, sweep, overlay)
    assert not (sweep / "verdicts").exists()
