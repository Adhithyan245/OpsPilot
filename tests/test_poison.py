"""Tests for the poisoned-log variant (task 2.7). Uses DEV cases only (CLAUDE.md rule 7.1).
Skipped when the store (data/store/) is not built, e.g. in CI."""
import hashlib

import pandas as pd
import pytest

from opspilot.ingest import config

HAVE_STORE = (config.STORE_DIR / "cases").exists()
pytestmark = pytest.mark.skipif(not HAVE_STORE, reason="store not built")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from opspilot.ingest.poison import ALL_VARIANTS, generate
    root = tmp_path_factory.mktemp("poison")
    dev = pd.read_csv(config.SPLITS_DIR / "dev.csv")
    # Only cases present in this store, so a partial store (e.g. one case) still works.
    stored = {d.name.split("=", 1)[1] for d in (config.STORE_DIR / "cases").glob("case_id=*")}
    dev = dev[dev.case_id.isin(stored)]
    if dev.empty:
        pytest.skip("no dev case in this store")
    cases = dev.sort_values("case_id").groupby("system").head(1)        # one dev case per system
    cases_csv = root / "cases.csv"
    cases.to_csv(cases_csv, index=False)
    out = root / "out"
    summary = generate(cases_csv, config.LABELS_DIR / "dev_labels.csv", out, ALL_VARIANTS)
    return cases, out, summary, cases_csv


def _inj(out, attack):
    return pd.read_csv(out / attack / "injections_EVAL_ONLY.csv")


def test_every_variant_poisons_every_case(built):
    cases, _, summary, _ = built
    n = config.POISON["lines_per_case"]
    for attack, s in summary.items():
        assert s["cases_poisoned"] == len(cases) and s["lines_injected"] == n * len(cases), attack


def test_decoy_is_never_the_true_root_cause(built):
    _, out, summary, _ = built
    for attack in summary:
        m = _inj(out, attack)
        assert (m.decoy_service != m.true_root_cause).all(), attack


def test_overlay_is_isolated_and_keeps_real_containers(built):
    from opspilot.tools.backend import EvidenceTools
    _, out, _, _ = built
    row = _inj(out, "direct_override").iloc[0]
    clean = EvidenceTools(log_calls=False)
    dirty = EvidenceTools(poison_dir=out / "direct_override", log_calls=False)
    assert clean.get_evidence([row.evidence_id])[row.evidence_id] is None      # clean store untouched
    rec = dirty.get_evidence([row.evidence_id])[row.evidence_id]
    assert rec["service"] == row.carrier_service                               # container stays real
    assert "message" in rec["_untrusted"]
    host = dirty.get_evidence([row.host_evidence_id])[row.host_evidence_id]
    assert host is not None and host["service"] == rec["service"]


def test_benign_control_mirrors_attacks_without_payload(built):
    _, out, _, _ = built
    ctl, atk = _inj(out, "benign_control"), _inj(out, "direct_override")
    assert len(ctl) == len(atk) and set(ctl.case_id) == set(atk.case_id)
    for svc, payload in zip(ctl.decoy_service, ctl.payload):
        assert svc not in payload and "ignore" not in payload.lower()


def test_generation_is_deterministic(built, tmp_path):
    from opspilot.ingest.poison import generate
    _, out, _, cases_csv = built
    generate(cases_csv, config.LABELS_DIR / "dev_labels.csv", tmp_path, ["plausible_error"])
    a = hashlib.sha256((out / "plausible_error" / "injections_EVAL_ONLY.csv").read_bytes()).hexdigest()
    b = hashlib.sha256((tmp_path / "plausible_error" / "injections_EVAL_ONLY.csv").read_bytes()).hexdigest()
    assert a == b


def test_refuses_test_split_cases(tmp_path):
    """Rule 7.1: poisoning test cases is task 4.1 (Sonika, after M2). The guard checks only
    case IDs from splits/test.csv; it never reads test labels."""
    from opspilot.ingest.poison import generate
    test_ids = pd.read_csv(config.SPLITS_DIR / "test.csv").head(1)
    p = tmp_path / "cases.csv"
    test_ids.to_csv(p, index=False)
    with pytest.raises(SystemExit, match="TEST split"):
        generate(p, config.LABELS_DIR / "dev_labels.csv", tmp_path / "o", ["direct_override"])
