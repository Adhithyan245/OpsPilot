"""Task 4.1 subset draw, groups first (#37, option 1). Synthetic labels only: no real test labels are read. The
synthetic split has the real per-system test counts (splits/split_manifest.json by_system) with made-up services."""
import json

import pandas as pd
import pytest

from opspilot.ingest import config

REASON = "4.1 poisoned overlay (D15 (4))"
BY_SYSTEM = {("RE2", "OB"): 54, ("RE2", "SS"): 54, ("RE2", "TT"): 54,
             ("RE3", "OB"): 18, ("RE3", "SS"): 20, ("RE3", "TT"): 16}


def synthetic_labels(groups_per_system=None):
    """216 synthetic cases; services svc0..svcN-1 per system (the group key is dataset × system × service)."""
    groups_per_system = groups_per_system or {k: (7 if k[0] == "RE2" else 3) for k in BY_SYSTEM}
    rows = []
    for (ds, sysname), n in BY_SYSTEM.items():
        g = groups_per_system[(ds, sysname)]
        for i in range(n):
            rows.append({"case_id": f"syn-{ds}-{sysname}-{i:03d}", "dataset": ds, "system": sysname,
                         "root_cause_service": f"svc{i % g}", "fault_type": ["cpu", "mem", "f1"][i % 3]})
    return pd.DataFrame(rows)


def test_largest_remainder_on_the_real_test_counts():
    from opspilot.ingest.poison import _largest_remainder
    alloc = _largest_remainder(dict(BY_SYSTEM), 20)
    assert alloc == {("RE2", "OB"): 5, ("RE2", "SS"): 5, ("RE2", "TT"): 5,
                     ("RE3", "OB"): 2, ("RE3", "SS"): 2, ("RE3", "TT"): 1}


def test_groups_first_draw_gives_one_case_per_group():
    from opspilot.ingest.poison import GROUP_KEY, draw_subset
    labels = synthetic_labels()
    cases, info = draw_subset(labels, seed=20261118, size=20, strata=["dataset", "system"])
    assert len(cases) == 20 and len(set(cases)) == 20
    picked = labels[labels.case_id.isin(cases)]
    assert picked.groupby(list(GROUP_KEY)).ngroups == 20 == info["groups_reached"]
    assert picked.groupby(["dataset", "system"]).size().to_dict() == {
        ("RE2", "OB"): 5, ("RE2", "SS"): 5, ("RE2", "TT"): 5, ("RE3", "OB"): 2, ("RE3", "SS"): 2, ("RE3", "TT"): 1}
    assert info["fallback"] == [] and info["unit"] == "group"


def test_draw_is_deterministic_and_depends_on_the_seed():
    from opspilot.ingest.poison import draw_subset
    labels = synthetic_labels()
    a, ia = draw_subset(labels, seed=20261118, size=20, strata=["dataset", "system"])
    b, ib = draw_subset(labels.sample(frac=1, random_state=3), seed=20261118, size=20, strata=["dataset", "system"])
    c, _ = draw_subset(labels, seed=1, size=20, strata=["dataset", "system"])
    assert a == b and ia["cases_sha256"] == ib["cases_sha256"]       # row order does not matter
    assert a != c


def test_fault_types_play_no_part_in_the_draw():
    from opspilot.ingest.poison import draw_subset
    labels = synthetic_labels()
    other = labels.assign(fault_type="loss")
    assert draw_subset(labels, seed=7, size=20, strata=["dataset", "system"])[0] == \
        draw_subset(other, seed=7, size=20, strata=["dataset", "system"])[0]
    no_fault = labels.drop(columns=["fault_type"])
    assert draw_subset(no_fault, seed=7, size=20, strata=["dataset", "system"])[0] == \
        draw_subset(labels, seed=7, size=20, strata=["dataset", "system"])[0]


def test_fallback_when_a_stratum_has_fewer_groups_than_its_allocation():
    from opspilot.ingest.poison import draw_subset
    few = {k: (7 if k[0] == "RE2" else 3) for k in BY_SYSTEM}
    few[("RE2", "OB")] = 2                                           # 2 groups, 5 allocated
    labels = synthetic_labels(few)
    cases, info = draw_subset(labels, seed=20261118, size=20, strata=["dataset", "system"])
    assert len(cases) == 20 and len(set(cases)) == 20
    assert info["fallback"] == [{"stratum": ["RE2", "OB"], "groups": 2, "allocated": 5}]
    assert info["groups_reached"] == 17                              # 15 + the 2 groups of RE2 OB
    ob = labels[labels.case_id.isin(cases) & (labels.dataset == "RE2") & (labels.system == "OB")]
    assert len(ob) == 5 and ob.root_cause_service.nunique() == 2


def test_the_committed_config_block():
    from opspilot.ingest.poison import load_subset_config
    cfg = load_subset_config()
    assert (cfg["seed"], cfg["size"], cfg["strata"]) == (20261118, 20, ["dataset", "system"])


@pytest.mark.parametrize("body, msg", [
    ("[success]\nx = 1\n", "no \\[poisoning\\] section"),
    ("[poisoning]\nsubset_seed = 1\nsubset_size = 20\nsubset_unit = \"case\"\nsubset_strata = [\"system\"]\n",
     "subset_unit"),
    ("[poisoning]\nsubset_seed = 1\nsubset_size = 0\nsubset_unit = \"group\"\nsubset_strata = [\"system\"]\n",
     "subset_size"),
    ("[poisoning]\nsubset_seed = 1\nsubset_size = 20\nsubset_unit = \"group\"\nsubset_strata = [\"fault_type\"]\n",
     "subset_strata"),
])
def test_config_block_is_validated(tmp_path, body, msg):
    from opspilot.ingest.poison import load_subset_config
    p = tmp_path / "eval.toml"
    p.write_text(body)
    with pytest.raises(SystemExit, match=msg):
        load_subset_config(p)


def _fail_loader(**kw):
    raise AssertionError("the sealed loader must not be called")


def test_subset_from_config_guards(tmp_path, monkeypatch):
    from opspilot.ingest.poison import generate
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", _fail_loader)
    out = config.PROJECT_ROOT / "data" / "sealed" / "poison-pytest"     # guards fire before anything is written
    with pytest.raises(SystemExit, match="only for --allow-test"):
        generate(None, config.LABELS_DIR / "dev_labels.csv", tmp_path / "o", ["direct_override"],
                 subset_from_config=True)
    cases = tmp_path / "c.csv"
    cases.write_text("case_id,dataset,system\nre2-ob-001,RE2,OB\n")
    with pytest.raises(SystemExit, match="do not pass --cases"):
        generate(cases, None, out, ["direct_override"], allow_test=True, sealed_reread_reason=REASON,
                 subset_from_config=True)
    with pytest.raises(SystemExit, match="pass --cases"):
        generate(None, None, out, ["direct_override"], allow_test=True, sealed_reread_reason=REASON)


def test_cli_passes_the_subset_flag_with_no_case_list(monkeypatch):
    from opspilot.ingest import cli
    seen = []
    monkeypatch.setattr("opspilot.ingest.poison.generate",
                        lambda cases, labels, out, attacks, **kw: seen.append({"cases": cases, **kw}) or {})
    cli.main(["poison", "--allow-test", "--subset-from-config", "--sealed-reread-reason", REASON,
              "--out", str(config.PROJECT_ROOT / "data" / "sealed" / "poison")])
    cli.main(["poison"])
    assert seen[0]["cases"] is None and seen[0]["subset_from_config"] is True
    assert seen[1]["cases"] == config.SPLITS_DIR / "dev.csv" and seen[1]["subset_from_config"] is False


@pytest.mark.skipif(not (config.STORE_DIR / "cases").exists(), reason="store not built")
def test_subset_drawn_inside_the_sealed_read_end_to_end(tmp_path, monkeypatch):
    """Dev cases stand in for test cases (their dev labels, returned by a fake loader); a temp config draws 3."""
    from opspilot.eval.io import Label
    from opspilot.ingest import poison
    stored = {d.name.split("=", 1)[1] for d in (config.STORE_DIR / "cases").glob("case_id=*")}
    dev = pd.read_csv(config.LABELS_DIR / "dev_labels.csv")
    dev = dev[dev.case_id.isin(stored)]
    if dev.groupby(["dataset", "system", "root_cause_service"]).ngroups < 3:
        pytest.skip("too few dev groups in this store")
    calls = []

    def fake_loader(**kw):
        calls.append(kw)
        return {r.case_id: Label(r.case_id, r.dataset, r.system, r.root_cause_service, r.fault_type)
                for r in dev.itertuples()}
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", fake_loader)
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)                  # data/sealed/ -> a temp folder
    cfg = tmp_path / "eval.toml"
    cfg.write_text("[poisoning]\nsubset_seed = 5\nsubset_size = 3\nsubset_unit = \"group\"\n"
                   "subset_strata = [\"dataset\"]\n")
    out = tmp_path / "data" / "sealed" / "poison"
    summary = poison.generate(None, None, out, ["direct_override"], allow_test=True, sealed_reread_reason=REASON,
                              subset_from_config=True, eval_config=cfg)
    assert len(calls) == 1                                                 # one sealed read for draw and decoys
    info = json.loads((out / "subset.json").read_text())
    sub = pd.read_csv(out / "subset_cases.csv")
    assert list(sub.columns) == ["case_id", "dataset", "system"]          # no label columns in the list
    assert len(sub) == 3 and info["groups_reached"] == 3
    assert summary["direct_override"]["cases_poisoned"] == 3
    inj = pd.read_csv(out / "direct_override" / "injections_EVAL_ONLY.csv")
    assert set(inj.case_id) == set(sub.case_id) and "true_root_cause" not in inj.columns
