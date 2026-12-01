"""Task 4.1: with --allow-test, `ingest poison` reads the test labels only through the sealed loader
(hash, M2 freeze and ledger checks; #89, #123). No real test labels are read here: the loader is replaced by
a fake returning synthetic labels, and the guards fire before any labels file is opened. The guard tests need
no store, so they run in CI."""
import json

import pandas as pd
import pytest

from opspilot.ingest import config

REASON = "4.1 poisoned overlay (D15 (4))"


def _one_case_csv(tmp_path, case_id="re2-ob-001"):
    p = tmp_path / "cases.csv"
    pd.DataFrame([{"case_id": case_id, "dataset": "RE2", "system": "OB"}]).to_csv(p, index=False)
    return p


SEALED_OUT = config.PROJECT_ROOT / "data" / "sealed" / "poison-pytest"


def _fail_loader(**kw):
    raise AssertionError("the sealed loader must not be called")


def test_allow_test_refuses_a_labels_csv(tmp_path, monkeypatch):
    from opspilot.ingest.poison import generate
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", _fail_loader)
    with pytest.raises(SystemExit, match="only through the sealed loader"):
        generate(_one_case_csv(tmp_path), tmp_path / "any.csv", SEALED_OUT, ["direct_override"],
                 allow_test=True, sealed_reread_reason=REASON)


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_allow_test_needs_a_reread_reason(tmp_path, monkeypatch, reason):
    from opspilot.ingest.poison import generate
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", _fail_loader)
    with pytest.raises(SystemExit, match="sealed-reread-reason"):
        generate(_one_case_csv(tmp_path), None, SEALED_OUT, ["direct_override"],
                 allow_test=True, sealed_reread_reason=reason)


def test_reread_reason_only_with_allow_test(tmp_path):
    from opspilot.ingest.poison import generate
    with pytest.raises(SystemExit, match="only for --allow-test"):
        generate(_one_case_csv(tmp_path), config.LABELS_DIR / "dev_labels.csv", tmp_path / "o",
                 ["direct_override"], sealed_reread_reason="x")


def test_dev_mode_refuses_a_labels_csv_under_data_sealed(tmp_path):
    """The path is only resolved, never opened."""
    from opspilot.ingest.poison import generate
    sealed_csv = config.PROJECT_ROOT / "data" / "sealed" / "test_labels.csv"
    with pytest.raises(SystemExit, match="under data/sealed"):
        generate(_one_case_csv(tmp_path), sealed_csv, tmp_path / "o", ["direct_override"])


def test_cli_passes_dev_labels_by_default_and_none_with_allow_test(monkeypatch, capsys):
    from opspilot.ingest import cli
    seen = []

    def fake_generate(cases, labels, out, attacks, **kw):
        seen.append({"labels": labels, **kw})
        return {}
    monkeypatch.setattr("opspilot.ingest.poison.generate", fake_generate)
    cli.main(["poison"])
    cli.main(["poison", "--allow-test", "--sealed-reread-reason", REASON, "--out", str(SEALED_OUT)])
    assert seen[0]["labels"] == config.LABELS_DIR / "dev_labels.csv"
    assert seen[0]["allow_test"] is False and seen[0]["sealed_reread_reason"] is None
    assert seen[1]["labels"] is None
    assert seen[1]["allow_test"] is True and seen[1]["sealed_reread_reason"] == REASON


@pytest.mark.skipif(not (config.STORE_DIR / "cases").exists(), reason="store not built")
def test_allow_test_reads_labels_only_through_the_sealed_loader(tmp_path, monkeypatch):
    """A dev case stands in for a test case: the fake loader returns its dev label plus an extra case that is
    not requested, which must not be used."""
    from opspilot.eval.io import Label
    from opspilot.ingest import poison
    stored = {d.name.split("=", 1)[1] for d in (config.STORE_DIR / "cases").glob("case_id=*")}
    dev = pd.read_csv(config.LABELS_DIR / "dev_labels.csv")
    dev = dev[dev.case_id.isin(stored)].sort_values("case_id")
    if dev.empty:
        pytest.skip("no dev case in this store")
    row = dev.iloc[0]
    calls = []

    def fake_loader(**kw):
        calls.append(kw)
        lab = Label(row.case_id, row.dataset, row.system, row.root_cause_service, row.fault_type)
        extra = Label("not-requested", row.dataset, row.system, "x", "cpu")
        return {lab.case_id: lab, extra.case_id: extra}
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", fake_loader)
    # Point data/sealed/ at a temp folder, so the test never writes into the real data/sealed/.
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "configs" / "ingest.toml")   # the pin
    out = tmp_path / "data" / "sealed" / "poisoned" / "test"
    summary = poison.generate(_one_case_csv(tmp_path, row.case_id), None, out, ["direct_override"],
                              allow_test=True, sealed_reread_reason=REASON)
    assert calls == [{"final_test": True, "allow_reread_reason": REASON}]
    assert summary["direct_override"]["cases_poisoned"] == 1
    inj = pd.read_csv(out / "direct_override" / "injections_EVAL_ONLY.csv")
    assert set(inj.case_id) == {row.case_id}
    assert "true_root_cause" not in inj.columns          # the test decoy file is not a copy of the labels
    assert {"case_id", "attack", "decoy_service", "status"} <= set(inj.columns)
    m = json.loads((out / "direct_override" / "manifest.json").read_text())
    assert m["labels"] == f"sealed loader (ledger re-read: {REASON})"


def test_allow_test_refuses_an_out_dir_outside_data_sealed(tmp_path, monkeypatch):
    from opspilot.ingest.poison import generate
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", _fail_loader)
    for out in (tmp_path / "o", config.POISON_DIR / "test"):
        with pytest.raises(SystemExit, match="only under data/sealed"):
            generate(_one_case_csv(tmp_path), None, out, ["direct_override"],
                     allow_test=True, sealed_reread_reason=REASON)


@pytest.mark.parametrize("allow_test", [False, True])
def test_refuses_a_test_split_file_as_cases(tmp_path, monkeypatch, allow_test):
    """The check is on the path only; splits/test.csv is never opened."""
    from opspilot.ingest.poison import generate
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", _fail_loader)
    kw = dict(allow_test=True, sealed_reread_reason=REASON) if allow_test else {}
    labels = None if allow_test else config.LABELS_DIR / "dev_labels.csv"
    out = SEALED_OUT if allow_test else tmp_path / "o"
    with pytest.raises(SystemExit, match="never splits/test"):
        generate(config.SPLITS_DIR / "test.csv", labels, out, ["direct_override"], **kw)


@pytest.mark.skipif(not (config.STORE_DIR / "cases").exists(), reason="store not built")
def test_missing_label_message_names_the_sealed_loader(tmp_path, monkeypatch):
    from opspilot.ingest import poison
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", lambda **kw: {})
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "configs" / "ingest.toml")   # the pin
    with pytest.raises(SystemExit, match=r"no labels in sealed loader \(ledger re-read"):
        poison.generate(_one_case_csv(tmp_path), None, tmp_path / "data" / "sealed" / "p", ["direct_override"],
                        allow_test=True, sealed_reread_reason=REASON)


def test_allow_test_refuses_a_non_default_ingest_config(tmp_path, monkeypatch):
    """The M2 freeze hashes configs/ingest.toml (#136); a test overlay built from another file (OPSPILOT_INGEST_CONFIG)
    is refused before the sealed read. Dev builds may still use another file."""
    from opspilot.ingest.poison import generate
    monkeypatch.setattr("opspilot.eval.sealed.load_sealed_test_labels", _fail_loader)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "other_ingest.toml")
    with pytest.raises(SystemExit, match="ingest config in use"):
        generate(None, None, SEALED_OUT, ["direct_override"], allow_test=True, sealed_reread_reason=REASON,
                 subset_from_config=True)
    with pytest.raises(SystemExit, match="ingest config in use"):
        generate(_one_case_csv(tmp_path), None, SEALED_OUT, ["direct_override"], allow_test=True,
                 sealed_reread_reason=REASON)
