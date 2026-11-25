"""Check 7: second source agrees (task 2.2, PRE-GATE-1 PROTOTYPE; owner Rohit).

Unit tests use small hand-built series; they test logic only and are not a stand-in for benchmark
data. Nothing is tuned on any case. Store tests skip unless dev case re2-tt-004 is ingested.
"""
import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from opspilot.agent.guards import SplitGuardError
from opspilot.eval.failure_modes import classify_missing
from opspilot.ingest import config as ingest_config
from opspilot.verifier.check7 import (
    Check7ConfigError,
    Profile,
    Series,
    check7,
    load_check7_config,
    metric_signals_for,
    rate_points,
    run_check7,
)
from opspilot.verifier.onset import Baseline, Point, Window, load_onset_config
from opspilot.verifier.record import CONFIG_PATH

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "verifier"
CASE = "re2-tt-004"
HAVE_CASE = (ingest_config.STORE_DIR / "cases" / f"case_id={CASE}").exists()
needs_case = pytest.mark.skipif(not HAVE_CASE, reason=f"{CASE} not ingested in the local store")
T0 = datetime(2024, 1, 1, 0, 0, tzinfo=UTC)
WIN = Window(T0, T0 + timedelta(seconds=600))
ALL = {"metrics": True, "spans": True, "logs": True}


@pytest.fixture(scope="module")
def cfg():
    return load_check7_config()


@pytest.fixture(scope="module")
def ocfg():
    return load_onset_config()


@pytest.fixture(scope="module")
def scfg(cfg):
    """TEST VALUES ONLY (logic tests), not a proposal: the committed specificity keys are "[NEEDS]" (off).
    Fractions of 1.0 make every ranked service specific, so outcome tests see the pre-specificity result."""
    return dataclasses.replace(cfg, specificity_rule="either", specificity_onset_fraction=1.0,
                               specificity_magnitude_fraction=1.0, not_specific="abstain")


PEER_NO = {"svc": 900, "a": 901, "b": 902, "c": 903}     # baseline evidence IDs per peer (test only)


def _bid(name):
    return f"{CASE}/B/{PEER_NO[name]}"


def _p(name, confirm_s=None, mag=0.0):
    return Profile(name, None if confirm_s is None else T0 + timedelta(seconds=confirm_s), mag, (_bid(name),))


def _peers(root=None, others=(), n=None):
    root = root or _p("svc", 30, 0.5)
    others = list(others)
    return lambda: (root, others, n if n is not None else len(others) + 1)


def _diag(root="svc", claims=()):
    return {"schema_version": "1.0.0", "case_id": CASE,
            "root_cause": {"service": root, "fault_type": "cpu", "confidence": 0.5}, "claims": list(claims)}


FAMILY_NO = {"metrics": 1, "spans": 2, "logs": 3}     # numeric evidence IDs per family (test only)


def _series(family, anomalous, signal=None, baseline=True, n=20, cut_off=False, problem=None):
    """anomalous: normal for the first 3 points, then anomalous (a real onset); cut_off: anomalous from
    the window's first point (onset.py's cut-off rule: missing evidence, not an onset)."""
    fam_no = FAMILY_NO[family]
    b = Baseline(f"{CASE}/B/{fam_no}", "svc", signal or family, 10.0, 1.0, 8.0, 12.0) if baseline else None
    def v(i):
        if cut_off:
            return 100.0
        return 100.0 if anomalous and i >= 3 else 10.0
    pts = tuple(Point(f"{CASE}/M/{fam_no * 1000 + i}", T0 + timedelta(seconds=10 * i), v(i)) for i in range(n))
    return Series(family, signal or family, b, pts, problem)


# ---------------------------------------------------------------- config


def test_committed_config(cfg):
    assert cfg.min_families == 2 and cfg.one_supporting == "abstain" and cfg.none_supporting == "fail"
    assert cfg.span_signals == ("span_latency_us", "span_error_rate") and cfg.log_signals == ("log_rate",)
    assert all("latency" in s or "error" in s for s in cfg.metric_signals) and cfg.root_cause_claimed_signals
    assert (cfg.specificity_rule, cfg.specificity_onset_fraction, cfg.specificity_magnitude_fraction,
            cfg.not_specific) == (None, None, None, None)       # all "[NEEDS]": specificity off


@pytest.mark.parametrize("old, new, fragment", [
    ('log_signals = ["log_rate"]', 'log_signals = ["log_rate", "log_error_rate"]', "untrusted"),
    ('span_signals = ["span_latency_us", "span_error_rate"]', 'span_signals = ["span_bytes"]', "not allowed"),
    ("min_families = 2", "min_families = 1", "min_families"),
    ('none_supporting = "fail"', 'none_supporting = "pass"', "none_supporting"),
])
def test_bad_config_is_refused(tmp_path, old, new, fragment):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "v.toml"
    p.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(Check7ConfigError, match=fragment):
        load_check7_config(p)


def test_metric_signals_add_root_cause_claims(cfg):
    d = _diag("svc", [{"claim_id": "c1", "type": "anomaly", "service": "svc", "signal": "disk", "statement": "s",
                       "evidence_ids": [f"{CASE}/M/1"]},
                      {"claim_id": "c2", "type": "anomaly", "service": "other", "signal": "cpu", "statement": "s",
                       "evidence_ids": [f"{CASE}/M/2"]}])
    assert metric_signals_for(d, cfg) == [*cfg.metric_signals, "disk"]
    assert metric_signals_for(d, dataclasses.replace(cfg, root_cause_claimed_signals=False)) == list(cfg.metric_signals)


# ---------------------------------------------------------------- outcomes


def test_two_families_pass(scfg, ocfg):
    r = check7(_diag(), [_series("metrics", True), _series("spans", True), _series("logs", False)], ALL, WIN, ocfg,
               scfg, _peers())
    assert r.status == "pass" and "2 families" in r.reason and r.evidence_ids_used
    assert "specific: specificity (either) among 1 valid services" in r.reason


def test_unset_specificity_is_off_and_passes_as_before(cfg, ocfg):
    # committed config: every specificity key is "[NEEDS]" = OFF, check 7's behaviour before specificity
    # (D5; same convention as persistence_unit). Peers are not read and the reason has no specificity part.
    assert not cfg.specificity_on and cfg.needed_specificity_keys() == []
    def boom():
        raise AssertionError("peers called")
    series = [_series("metrics", True), _series("spans", True), _series("logs", False)]
    r = check7(_diag(), series, ALL, WIN, ocfg, cfg, boom)
    assert r.status == "pass" and "specific" not in r.reason
    assert r == check7(_diag(), series, ALL, WIN, ocfg, cfg)          # identical without peers


def test_needed_keys_depend_on_the_rule(cfg):
    assert dataclasses.replace(cfg, specificity_rule="onset").needed_specificity_keys() == [
        "not_specific", "specificity_onset_fraction"]
    assert dataclasses.replace(cfg, specificity_rule="magnitude").needed_specificity_keys() == [
        "not_specific", "specificity_magnitude_fraction"]
    assert len(dataclasses.replace(cfg, specificity_rule="either").needed_specificity_keys()) == 3


def test_abstain_and_fail_run_without_specificity_keys(cfg, ocfg):
    # only a would-be pass needs them; peers are never asked for
    def boom():
        raise AssertionError("peers called")
    r1 = check7(_diag(), [_series("metrics", True), _series("spans", False)], ALL, WIN, ocfg, cfg, boom)
    r2 = check7(_diag(), [_series("metrics", False), _series("spans", False)], ALL, WIN, ocfg, cfg, boom)
    assert (r1.status, r2.status) == ("abstain", "fail")


NEG = "data present, no onset (negative finding)"


def test_one_family_supports_abstains(cfg, ocfg):
    # quiet families are a negative finding, in one item; metrics supports, so no "root-cause " prefix
    r = check7(_diag(), [_series("metrics", True), _series("spans", False), _series("logs", False)], ALL, WIN, ocfg, cfg)
    assert r.status == "abstain" and r.missing_evidence == [
        (f"quiet families ['spans', 'logs'] for svc (signals ['spans', 'logs']) in {WIN}, besides the onset in "
        f"['metrics']: {NEG} for ['spans', 'logs']")]
    assert classify_missing(r.missing_evidence[0]) == "negative_other"


def test_none_supporting_fails(cfg, ocfg):
    srcs = {"metrics": True, "spans": True, "logs": False}
    r = check7(_diag(), [_series("metrics", False), _series("spans", False)], srcs, WIN, ocfg, cfg)
    assert r.status == "fail"
    # Adhi's PR #18 point 3: the judged baselines are cited even on fail; missing evidence is kept.
    assert r.evidence_ids_used == [f"{CASE}/B/1", f"{CASE}/B/2"]
    # quiet families, nothing missing: ONE root-cause negative finding, not one per family (Sonika's #41 NB2)
    assert r.missing_evidence == [
        (f"root-cause onset for svc in ['metrics', 'spans'] (signals ['metrics', 'spans']) in {WIN}: "
        f"{NEG} for ['metrics', 'spans']")]
    assert classify_missing(r.missing_evidence[0]) == "negative"


def test_none_supporting_with_a_data_gap_is_not_root_cause_side(cfg, ocfg):
    # B1: a fail that still lists a data gap (here an unusable baseline in a family the case has no source
    # for) is not M2 evidence, so no "root-cause " prefix
    bad = _series("logs", True, baseline=False, problem="baseline row re2-tt-004/B/9 has NULL or non-finite ['mad']")
    srcs = {"metrics": True, "spans": True, "logs": False}
    r = check7(_diag(), [_series("metrics", False), _series("spans", False), bad], srcs, WIN, ocfg, cfg)
    assert r.status == "fail"
    assert [classify_missing(m) for m in r.missing_evidence] == ["gap", "negative_other"]


def test_none_supporting_as_abstain_is_not_root_cause_side(cfg, ocfg):
    # the root-cause prefix is for a fail only; [check7] none_supporting = "abstain" gets the plain wording
    srcs = {"metrics": True, "spans": True, "logs": False}
    r = check7(_diag(), [_series("metrics", False), _series("spans", False)], srcs, WIN, ocfg,
               dataclasses.replace(cfg, none_supporting="abstain"))
    assert r.status == "abstain" and [classify_missing(m) for m in r.missing_evidence] == ["negative_other"]


# ---------------------------------------------------------------- #41 follow-up (b): a source without a series


def test_fail_with_a_source_but_no_series_lists_the_gap_and_is_not_root_cause_side(cfg, ocfg):
    # Sonika's #41 follow-up: logs is a source but this service has no logs series. Status stays fail (two
    # families were judged and are quiet); the logs gap is listed and the M2 ("root-cause ") item is not.
    r = check7(_diag(), [_series("metrics", False), _series("spans", False), _series("logs", False, n=0)],
               ALL, WIN, ocfg, cfg)
    assert r.status == "fail"
    assert f"a baselined logs series for svc in {WIN}" in r.missing_evidence
    assert [classify_missing(m) for m in r.missing_evidence] == ["gap", "negative_other"]


def test_pass_and_one_supporting_list_a_source_without_series(scfg, ocfg):
    gap = f"a baselined logs series for svc in {WIN}"
    r = check7(_diag(), [_series("metrics", True), _series("spans", True)], ALL, WIN, ocfg, scfg, _peers())
    assert r.status == "pass" and gap in r.missing_evidence
    r = check7(_diag(), [_series("metrics", True), _series("spans", False)], ALL, WIN, ocfg, scfg)
    assert r.status == "abstain" and gap in r.missing_evidence


def test_pass_lists_a_quiet_third_family(scfg, ocfg):
    r = check7(_diag(), [_series("metrics", True), _series("spans", True), _series("logs", False)], ALL, WIN, ocfg,
               scfg, _peers())
    assert r.status == "pass" and r.missing_evidence == [
        (f"quiet families ['logs'] for svc (signals ['logs']) in {WIN}, besides the onset in ['metrics', 'spans']: "
        f"{NEG} for ['logs']")]


def test_one_supporting_keeps_the_gap_wording_for_an_unjudgeable_family(cfg, ocfg):
    r = check7(_diag(), [_series("metrics", True), _series("spans", False, cut_off=True), _series("logs", False)],
               ALL, WIN, ocfg, cfg)
    assert r.status == "abstain"
    assert "an onset in spans for svc" in r.missing_evidence                         # cut off: a data gap
    assert any(m.startswith("quiet families ['logs'] for svc") and NEG in m for m in r.missing_evidence)   # quiet


def test_unsure_family_stays_a_gap_and_quiet_one_is_negative(cfg, ocfg):
    # B1 (Sonika's #41 review): nothing supports, but spans is cut off, so the root cause may well have been
    # anomalous. The quiet family is still a negative finding, but not root-cause side (not M2 evidence).
    r = check7(_diag(), [_series("metrics", False), _series("spans", False, cut_off=True)], ALL, WIN, ocfg, cfg)
    assert r.status == "abstain"
    assert f"quiet families ['metrics'] for svc (signals ['metrics']) in {WIN}: {NEG} for ['metrics']" in r.missing_evidence
    assert "an onset in spans for svc" in r.missing_evidence
    assert not any(NEG in m for m in r.missing_evidence if "spans" in m)
    assert "negative" not in [classify_missing(m) for m in r.missing_evidence]


def test_too_few_families_lists_no_negative_finding(cfg, ocfg):
    # an item here could turn a neutral abstain (no missing evidence) into not_sure: routing must not change
    srcs = {"metrics": True, "spans": False, "logs": False}
    r = check7(_diag(), [_series("metrics", False)], srcs, WIN, ocfg, cfg)
    assert r.status == "abstain" and r.missing_evidence == []


def test_only_one_family_exists_is_not_applicable(cfg, ocfg):
    # Sock Shop: no traces; logs present but no data for this service
    srcs = {"metrics": True, "spans": False, "logs": True}
    r = check7(_diag(), [_series("metrics", True), _series("logs", False, n=0)], srcs, WIN, ocfg, cfg)
    assert r.status == "abstain" and "no spans in this case" in r.reason
    assert r.missing_evidence == [f"a baselined logs series for svc in {WIN}"]     # spans: not applicable, not missing


def test_family_without_baseline_does_not_exist(cfg, ocfg):
    r = check7(_diag(), [_series("metrics", True), _series("spans", True, baseline=False)], ALL, WIN, ocfg, cfg)
    assert r.status == "abstain" and "only 1 signal family" in r.reason


def test_series_outside_window_does_not_count(cfg, ocfg):
    late = Window(T0 + timedelta(days=1), T0 + timedelta(days=1, seconds=600))
    r = check7(_diag(), [_series("metrics", True), _series("spans", True)], ALL, late, ocfg, cfg)
    assert r.status == "abstain"


def test_any_signal_in_a_family_supports_it(scfg, ocfg):
    srcs = {"metrics": True, "spans": True, "logs": False}
    r = check7(_diag(), [_series("spans", False, "span_error_rate"), _series("spans", True, "span_latency_us"),
                         _series("metrics", True)], srcs, WIN, ocfg, scfg, _peers())
    assert r.status == "pass" and "span_latency_us" in r.reason


# ---------------------------------------------------------------- rate bins


def test_rate_points_bins_zero_fill_and_full_bins_only():
    w = Window(T0 + timedelta(seconds=5), T0 + timedelta(seconds=45))
    rows = [(T0 + timedelta(seconds=s), f"{CASE}/L/{s}") for s in (11, 12, 31, 44, 46)]
    pts = rate_points(rows, w, 10)
    assert [p.ts for p in pts] == [T0 + timedelta(seconds=s) for s in (10, 20, 30)]   # 0-10 and 40-50 aren't full
    assert [p.value for p in pts] == [2.0, 0.0, 1.0]
    assert [p.evidence_id for p in pts] == [f"{CASE}/L/11", "", f"{CASE}/L/31"]


# ---------------------------------------------------------------- guards and the real case


def test_non_dev_case_is_refused(cfg):
    with pytest.raises(SplitGuardError):
        run_check7("zz-made-up-case", {"case_id": "zz-made-up-case"}, cfg=cfg)


def _load(name):
    with open(FIX / f"{CASE}.{name}.json", encoding="utf-8") as fh:
        return json.load(fh)


@needs_case
def test_correct_fixture_passes_with_specificity_off(cfg):
    # committed config: specificity "[NEEDS]" = off, so the pass is the one recorded before specificity
    r = run_check7(CASE, _load("correct"), cfg=cfg)
    assert r.status == "pass" and "metrics:" in r.reason and "spans:" in r.reason and "specific" not in r.reason


@needs_case
def test_correct_fixture_passes_on_metrics_and_spans(scfg):
    r = run_check7(CASE, _load("correct"), cfg=scfg)
    assert r.status == "pass", r.reason
    assert "metrics:" in r.reason and "spans:" in r.reason and all(e.startswith(f"{CASE}/") for e in r.evidence_ids_used)
    assert "valid services" in r.reason


@needs_case
def test_wrong_service_fixture_observed(scfg):
    """Observed 2026-11-11: pass (ts-route-service istio-latency-50 and span latency onsets): latency rises
    on many services during the fault, as found for check 4. Reported, not asserted; nothing tuned."""
    r = run_check7(CASE, _load("wrong_service"), cfg=scfg)
    assert r.status in {"pass", "abstain", "fail"} and "ts-route-service" in r.reason


# ---------------------------------------------------------------- onset.py's PR #15 rules, Adhi's PR #18 points


def test_cut_off_onset_is_not_support(cfg, ocfg):
    r = check7(_diag(), [_series("metrics", True), _series("spans", False, cut_off=True)], ALL, WIN, ocfg, cfg)
    assert r.status == "abstain" and "can't be judged (cut-off onset" in r.reason
    assert any("cut off at window start" in m for m in r.missing_evidence)


def test_cut_off_only_families_abstain_instead_of_failing(cfg, ocfg):
    r = check7(_diag(), [_series("metrics", False), _series("spans", False, cut_off=True)], ALL, WIN, ocfg, cfg)
    assert r.status == "abstain" and "no family shows a real onset" in r.reason


def test_null_baseline_statistic_is_missing_evidence(cfg, ocfg):
    bad = _series("spans", True, baseline=False, problem="baseline row re2-tt-004/B/9 has NULL or non-finite ['mad']")
    r = check7(_diag(), [_series("metrics", True), bad], ALL, WIN, ocfg, cfg)
    assert r.status == "abstain"
    assert "usable baseline for svc spans spans (baseline row re2-tt-004/B/9 has NULL or non-finite ['mad'])" in r.missing_evidence


def test_pass_cites_every_judged_baseline(scfg, ocfg):
    r = check7(_diag(), [_series("metrics", True), _series("spans", True), _series("logs", False)], ALL, WIN, ocfg,
               scfg, _peers())
    assert r.status == "pass"
    assert {f"{CASE}/B/1", f"{CASE}/B/2", f"{CASE}/B/3"} <= set(r.evidence_ids_used)


def test_fault_signature_signals_count(cfg):
    """Adhi's point 1: fault_signature claims carry `signal` too."""
    d = _diag("svc", [{"claim_id": "c1", "type": "fault_signature", "service": "svc", "signal": "disk", "statement": "s",
                       "evidence_ids": [f"{CASE}/M/1"]}])
    assert metric_signals_for(d, cfg)[-1] == "disk"


def test_case_missing_from_store_abstains(cfg):
    import duckdb
    con = duckdb.connect()
    con.execute("CREATE TABLE cases (case_id VARCHAR, alert_ts TIMESTAMPTZ, has_metrics BOOLEAN, has_traces BOOLEAN, "
                "has_logs BOOLEAN)")
    r = run_check7(CASE, _load("correct"), con=con, cfg=cfg)
    assert r.status == "abstain" and r.missing_evidence == [f"case {CASE} in the evidence store"]


def test_invalid_diagnosis_is_refused(cfg):
    d = _load("correct")
    del d["root_cause"]
    with pytest.raises(ValueError, match="invalid diagnosis"):
        run_check7(CASE, d, cfg=cfg)


def test_cli_refuses_a_run_without_diagnosis(tmp_path, capsys):
    from opspilot.verifier.check7 import main
    run = tmp_path / "run.json"
    run.write_text(json.dumps({"record_type": "agent_run", "run_id": "r1", "status": "cost_limit", "diagnosis": None}))
    assert main(["--case", CASE, "--diagnosis", str(run)]) == 2
    assert "no diagnosis; nothing to check" in capsys.readouterr().err


# ---------------------------------------------------------------- specificity (logic; test values only)


def _spec_cfg(cfg, rule, onset=1.0, mag=1.0, not_specific="abstain"):
    return dataclasses.replace(cfg, specificity_rule=rule, specificity_onset_fraction=onset,
                               specificity_magnitude_fraction=mag, not_specific=not_specific)


TWO = [_series("metrics", True), _series("spans", True)]
SRC2 = {"metrics": True, "spans": True, "logs": False}


def test_ranks_ties_share_the_better_rank_and_zero_magnitude_is_unranked():
    from opspilot.verifier.check7 import ranks
    root = _p("svc", 30, 0.4)
    assert ranks(root, [_p("a", 10, 0.9), _p("b", 30, 0.4), _p("c", None, 0.1)]) == (2, 2)
    assert ranks(_p("svc", None, 0.0), [_p("a", 10, 0.9)]) == (None, None)


def test_rank_limit_scales_with_the_number_of_valid_services():
    from opspilot.verifier.check7 import rank_limit
    assert [rank_limit(0.1, n) for n in (11, 30, 68)] == [2, 3, 7]
    assert rank_limit(0.01, 5) == 1 and rank_limit(1.0, 11) == 11


@pytest.mark.parametrize("rule, onset_rank_ok, mag_rank_ok, specific", [
    ("either", True, False, True), ("either", False, True, True), ("either", False, False, False),
    ("both", True, False, False), ("both", True, True, True),
    ("onset", True, False, True), ("magnitude", True, False, False),
])
def test_specificity_rules(cfg, ocfg, rule, onset_rank_ok, mag_rank_ok, specific):
    # 4 valid services, fraction 0.25 -> each rank must be 1
    root = _p("svc", 10 if onset_rank_ok else 50, 0.9 if mag_rank_ok else 0.2)
    others = [_p("a", 20, 0.5), _p("b", 30, 0.4), _p("c", None, 0.1)]
    r = check7(_diag(), TWO, SRC2, WIN, ocfg, _spec_cfg(cfg, rule, 0.25, 0.25), _peers(root, others, 4))
    assert r.status == ("pass" if specific else "abstain"), r.reason
    if not specific:
        assert "not specific to svc" in r.reason and any(m.endswith(": not specific") for m in r.missing_evidence)


def test_not_specific_can_fail_and_cites_the_services_ranked_ahead(cfg, ocfg):
    root, others = _p("svc", 50, 0.2), [_p("a", 20, 0.5), _p("b", 60, 0.1)]
    r = check7(_diag(), TWO, SRC2, WIN, ocfg, _spec_cfg(cfg, "both", 0.33, 0.33, "fail"), _peers(root, others, 3))
    assert r.status == "fail"
    assert _bid("a") in r.evidence_ids_used and _bid("b") not in r.evidence_ids_used
    assert _bid("svc") in r.evidence_ids_used


def test_profile_confirmation_and_magnitude(cfg, ocfg):
    from opspilot.verifier.check7 import profile
    series = [_series("metrics", True), _series("spans", True), _series("logs", False)]
    p = profile("svc", series, ALL, WIN, T0, ocfg, cfg)
    assert p.confirmation == T0 + timedelta(seconds=30)        # both families' onsets at point 3
    assert p.magnitude == pytest.approx(17 / 20)               # metrics: 17 of 20 points anomalous after alert_ts
    assert profile("svc", series[:1], ALL, WIN, T0, ocfg, cfg).confirmation is None
    assert profile("svc", series, {**ALL, "metrics": False}, WIN, T0, ocfg, cfg).magnitude == 0.0


def _with(tmp_path, **values):
    """The committed config with some [check7] specificity keys set (TEST VALUES ONLY)."""
    text = CONFIG_PATH.read_text(encoding="utf-8")
    for k, v in values.items():
        old = f'{k} = "[NEEDS]"'
        assert text.count(old) == 1, k
        text = text.replace(old, f"{k} = {v}")
    p = tmp_path / "v.toml"
    p.write_text(text, encoding="utf-8")
    return p


@pytest.mark.parametrize("key, value, fragment", [
    ("specificity_rule", '"any"', "specificity_rule"),
    ("not_specific", '"pass"', "not_specific"),
    ("specificity_onset_fraction", "0", "fraction"),
    ("specificity_magnitude_fraction", "1.5", "fraction"),
    ("specificity_onset_fraction", "true", "fraction"),
])
def test_bad_specificity_value_is_refused(tmp_path, key, value, fragment):
    with pytest.raises(Check7ConfigError, match=fragment):
        load_check7_config(_with(tmp_path, **{key: value}))


def test_set_specificity_values_load(tmp_path):
    c = load_check7_config(_with(tmp_path, specificity_rule='"either"', specificity_onset_fraction="0.5",
                                 specificity_magnitude_fraction="1", not_specific='"abstain"'))
    assert (c.specificity_rule, c.specificity_onset_fraction, c.specificity_magnitude_fraction, c.not_specific) == (
        "either", 0.5, 1.0, "abstain") and c.specificity_on


def test_half_set_specificity_is_refused(tmp_path):
    # a rule without the keys it needs, or values without a rule: refused at load, never a silent default
    with pytest.raises(Check7ConfigError, match="needs"):
        load_check7_config(_with(tmp_path, specificity_rule='"onset"', not_specific='"abstain"'))
    with pytest.raises(Check7ConfigError, match="off"):
        load_check7_config(_with(tmp_path, specificity_onset_fraction="0.5"))
    c = load_check7_config(_with(tmp_path, specificity_rule='"onset"', specificity_onset_fraction="0.5",
                                 not_specific='"fail"'))     # magnitude fraction may stay "[NEEDS]"
    assert c.specificity_magnitude_fraction is None


def test_missing_specificity_key_is_refused(tmp_path):
    text = CONFIG_PATH.read_text(encoding="utf-8").replace('not_specific = "[NEEDS]"\n', "")
    p = tmp_path / "v.toml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(Check7ConfigError, match="must have exactly"):
        load_check7_config(p)


def test_unknown_check7_key_is_refused(tmp_path):
    text = CONFIG_PATH.read_text(encoding="utf-8").replace('none_supporting = "fail"',
                                                           'none_supporting = "fail"\nspecificity = "on"')
    p = tmp_path / "v.toml"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(Check7ConfigError, match="must have exactly"):
        load_check7_config(p)
