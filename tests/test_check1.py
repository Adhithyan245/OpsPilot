"""Check 1: evidence exists (task 1.6, owner Rohit). Definition: DRAFT, provisional config.

Unit tests use small in-memory records shaped like EvidenceTools.get_evidence() output; they test
the check's logic and are not a stand-in for benchmark data. Store tests skip unless dev case
re2-tt-004 is ingested; no other case is used.
"""
import copy
import dataclasses
import json
from pathlib import Path

import pytest

from opspilot.agent.guards import SplitGuardError
from opspilot.ingest import config as ingest_config
from opspilot.verifier.check1 import (
    Check1ConfigError,
    check1,
    load_check1_config,
    run_check1,
)
from opspilot.verifier.record import CONFIG_PATH, config_hash

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "verifier"
CASE = "re2-tt-004"
HAVE_CASE = (ingest_config.STORE_DIR / "cases" / f"case_id={CASE}").exists()
needs_case = pytest.mark.skipif(not HAVE_CASE, reason=f"{CASE} not ingested in the local store")


@pytest.fixture(scope="module")
def cfg():
    return load_check1_config()


def _load(name):
    with open(FIX / name, encoding="utf-8") as fh:
        return json.load(fh)


def _m(seq, ts="2024-01-23T04:48:06+00:00", entity="svc-a", metric="cpu"):
    eid = f"{CASE}/M/{seq}"
    return eid, {"case_id": CASE, "seq": seq, "evidence_id": eid, "ts": ts, "entity": entity,
                 "entity_type": "service", "metric": metric, "value": 1.0, "_table": "metrics"}


def _b(seq, entity="svc-a", signal="cpu"):
    eid = f"{CASE}/B/{seq}"
    return eid, {"case_id": CASE, "seq": seq, "evidence_id": eid, "entity": entity, "signal_type": "metric",
                 "signal": signal, "window_start": "2024-01-23T04:36:01+00:00",
                 "window_end": "2024-01-23T04:47:31+00:00", "_table": "baselines"}


def _e(seq, src, dst):
    eid = f"{CASE}/E/{seq}"
    return eid, {"case_id": CASE, "seq": seq, "evidence_id": eid, "src": src, "dst": dst, "edge_type": "call",
                 "first_seen": "2024-01-23T04:36:00+00:00", "last_seen": "2024-01-23T05:00:00+00:00",
                 "_table": "call_graph"}


def _l(seq, service="svc-a", ts="2024-01-23T04:48:06+00:00"):
    eid = f"{CASE}/L/{seq}"
    return eid, {"case_id": CASE, "seq": seq, "evidence_id": eid, "ts": ts, "service": service,
                 "message": "cpu spike on svc-a", "template": "cpu spike on <*>", "_untrusted": ["message", "template"],
                 "_table": "logs"}


def _diag(*claims):
    return {"schema_version": "1.0.0", "case_id": CASE,
            "root_cause": {"service": "svc-a", "fault_type": "cpu", "confidence": 0.5},
            "claims": [{"claim_id": f"c{i}", "type": "anomaly", "statement": "s", **c} for i, c in enumerate(claims, 1)]}


def _run(diag, unseen):
    return {"record_type": "agent_run", "case_id": CASE, "status": "submitted", "diagnosis": diag,
            "cited_but_unseen_evidence_ids": unseen}


# ---------------------------------------------------------------- config


def test_committed_config(cfg):
    assert cfg.onset_tolerance_s == 15 and cfg.unseen_evidence == "fail"
    assert cfg.edge_service_rule == "at_least_one" and cfg.time_field["A"] == "alert_ts"
    assert "B" not in cfg.time_field and "E" not in cfg.time_field     # reference ranges, not observations
    assert cfg.config_sha256 == config_hash(CONFIG_PATH)


@pytest.mark.parametrize("old, new, fragment", [
    ('L = "service"', 'L = "message"', "untrusted field"),                  # untrusted never counts as proof
    ('B = "signal"', 'G = "template_key"', "untrusted field"),
    ('unseen_evidence = "fail"', 'unseen_evidence = "ignore"', "unseen_evidence"),
    ('edge_service_rule = "at_least_one"', 'edge_service_rule = "every"', "not implemented"),
    ("onset_tolerance_s = 15", "onset_tolerance_s = -1", "onset_tolerance_s"),
    ('A = "alert_ts"', 'A = "ts"', "no such kind/field"),
])
def test_bad_config_is_refused(tmp_path, old, new, fragment):
    text = CONFIG_PATH.read_text(encoding="utf-8")
    assert old in text
    p = tmp_path / "verifier.toml"
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(Check1ConfigError, match=fragment):
        load_check1_config(p)


# ---------------------------------------------------------------- existence and case


def test_pass_when_everything_matches(cfg):
    (m, mr), (b, br) = _m(1), _b(2)
    r = check1(_diag({"service": "svc-a", "signal": "cpu", "onset_ts": "2024-01-23T04:48:06Z", "evidence_ids": [m, b]}),
               {m: mr, b: br}, cfg)
    assert r.status == "pass" and r.evidence_ids_used == [m, b] and r.missing_evidence == []
    assert "no run record given" in r.reason


def test_nonexistent_id_fails(cfg):
    m, mr = _m(1)
    ghost = f"{CASE}/M/9999999"
    r = check1(_diag({"service": "svc-a", "evidence_ids": [m, ghost]}), {m: mr, ghost: None}, cfg)
    assert r.status == "fail" and "does not exist" in r.reason and r.evidence_ids_used == [m]


def test_other_case_id_fails(cfg):
    other = "re2-tt-999/M/1"
    r = check1(_diag({"service": "svc-a", "evidence_ids": [other]}), {}, cfg)
    assert r.status == "fail" and "another case" in r.reason and r.evidence_ids_used == []


def test_malformed_id_fails(cfg):
    r = check1(_diag({"service": "svc-a", "evidence_ids": [f"{CASE}/m/x"]}), {}, cfg)
    assert r.status == "fail" and "not a valid evidence ID" in r.reason


# ---------------------------------------------------------------- structured fields


def test_service_mismatch_fails(cfg):
    m, mr = _m(1, entity="svc-b")
    r = check1(_diag({"service": "svc-a", "evidence_ids": [m]}), {m: mr}, cfg)
    assert r.status == "fail" and "entity='svc-b'" in r.reason


def test_signal_mismatch_fails(cfg):
    m, mr = _m(1, metric="mem")
    r = check1(_diag({"service": "svc-a", "signal": "cpu", "evidence_ids": [m]}), {m: mr}, cfg)
    assert r.status == "fail" and "signal 'cpu'" in r.reason


@pytest.mark.parametrize("onset, status", [
    ("2024-01-23T04:48:06Z", "pass"),
    ("2024-01-23T04:47:51Z", "pass"),      # 15 s before the earliest: inside the tolerance
    ("2024-01-23T04:48:21Z", "pass"),      # 15 s after the latest
    ("2024-01-23T04:47:50Z", "fail"),      # 16 s before
    ("2024-01-23T04:48:22Z", "fail"),
])
def test_onset_tolerance(cfg, onset, status):
    m, mr = _m(1)
    r = check1(_diag({"service": "svc-a", "onset_ts": onset, "evidence_ids": [m]}), {m: mr}, cfg)
    assert r.status == status


def test_onset_range_spans_all_cited_observations(cfg):
    (m1, r1), (m2, r2) = _m(1, ts="2024-01-23T04:50:00+00:00"), _m(2, ts="2024-01-23T04:55:00+00:00")
    r = check1(_diag({"service": "svc-a", "onset_ts": "2024-01-23T04:52:00Z", "evidence_ids": [m1, m2]}),
               {m1: r1, m2: r2}, cfg)
    assert r.status == "pass"


def test_baseline_window_is_not_an_observation(cfg):
    b, br = _b(1)    # window 04:36:01-04:47:31; the onset inside it must not count
    r = check1(_diag({"service": "svc-a", "onset_ts": "2024-01-23T04:40:00Z", "evidence_ids": [b]}), {b: br}, cfg)
    assert r.status == "abstain"
    assert r.missing_evidence == ["c1: a cited observation record (timestamped) for onset_ts 2024-01-23T04:40:00Z"]


def test_signal_without_trusted_signal_field_abstains(cfg):
    lg, lr = _l(1)    # a log has no trusted signal field: its message/template are untrusted
    r = check1(_diag({"service": "svc-a", "signal": "cpu", "evidence_ids": [lg]}), {lg: lr}, cfg)
    assert r.status == "abstain" and "trusted signal field" in r.missing_evidence[0]


def test_untrusted_text_never_confirms_a_service(cfg):
    lg, lr = _l(1, service="svc-b")    # the untrusted message names svc-a; the trusted service is svc-b
    r = check1(_diag({"service": "svc-a", "evidence_ids": [lg]}), {lg: lr}, cfg)
    assert r.status == "fail" and "service='svc-b'" in r.reason


@pytest.mark.parametrize("edges, status", [
    ([("svc-b", "svc-a"), ("svc-c", "svc-b")], "pass"),     # at least one edge touches svc-a
    ([("svc-b", "svc-c"), ("svc-c", "svc-d")], "fail"),     # none does
])
def test_edge_rule(cfg, edges, status):
    recs = dict(_e(i, s, d) for i, (s, d) in enumerate(edges, 1))
    r = check1(_diag({"service": "svc-a", "type": "propagation_path", "path": ["svc-a", "svc-b"],
                          "evidence_ids": list(recs)}), recs, cfg)
    assert r.status == status


def test_fail_wins_over_abstain(cfg):
    (b, br), (m, mr) = _b(1), _m(2, entity="svc-z")
    r = check1(_diag({"service": "svc-a", "onset_ts": "2024-01-23T04:40:00Z", "evidence_ids": [b]},
                     {"service": "svc-a", "evidence_ids": [m]}), {b: br, m: mr}, cfg)
    assert r.status == "fail" and r.missing_evidence == []


# ---------------------------------------------------------------- unseen evidence (run record)


def test_unseen_fails_by_default(cfg):
    m, mr = _m(1)
    d = _diag({"service": "svc-a", "evidence_ids": [m]})
    r = check1(d, {m: mr}, cfg, run_record=_run(d, [m]))
    assert r.status == "fail" and "never returned" in r.reason and "no run record" not in r.reason


def test_unseen_abstains_when_configured(cfg):
    m, mr = _m(1)
    d = _diag({"service": "svc-a", "evidence_ids": [m]})
    r = check1(d, {m: mr}, dataclasses.replace(cfg, unseen_evidence="abstain"), run_record=_run(d, [m]))
    assert r.status == "abstain" and r.missing_evidence == [f"tool-call results containing {m}"]


def test_seen_evidence_passes_with_run_record(cfg):
    m, mr = _m(1)
    d = _diag({"service": "svc-a", "evidence_ids": [m]})
    assert check1(d, {m: mr}, cfg, run_record=_run(d, [])).status == "pass"


# ---------------------------------------------------------------- guards


class _NoStore:
    def get_evidence(self, ids):
        raise AssertionError("must not read the store")


def test_non_dev_case_is_refused(cfg):
    d = _diag({"service": "svc-a", "evidence_ids": [f"{CASE}/M/1"]})
    d["case_id"] = "zz-made-up-case"
    with pytest.raises(SplitGuardError):
        run_check1("zz-made-up-case", d, tools=_NoStore(), cfg=cfg)


def test_one_case_only(cfg):
    with pytest.raises(TypeError):
        run_check1([CASE], {}, tools=_NoStore(), cfg=cfg)


def test_run_record_must_carry_the_same_diagnosis(cfg):
    d = _load(f"{CASE}.correct.json")
    other = copy.deepcopy(d)
    other["root_cause"]["service"] = "ts-route-service"
    with pytest.raises(ValueError, match="different diagnosis"):
        run_check1(CASE, d, _run(other, []), tools=_NoStore(), cfg=cfg)


# ---------------------------------------------------------------- hand-made fixtures, real store


@needs_case
@pytest.mark.parametrize("name, status", [("correct", "pass"), ("nonexistent_evidence", "fail"),
                                          ("wrong_service", "pass")])
def test_fixtures_on_the_store(cfg, name, status):
    r = run_check1(CASE, _load(f"{CASE}.{name}.json"), cfg=cfg)
    assert r.status == status, r.reason
    if name == "nonexistent_evidence":
        assert f"{CASE}/M/9999999: does not exist" in r.reason


@needs_case
@pytest.mark.parametrize("attempt, status", [("a1", "fail"), ("a2", "pass")])
def test_joinable_runs_on_the_store(cfg, attempt, status):
    run = _load(f"joinable/{CASE}/agent_run.{attempt}.json")
    assert run_check1(CASE, run["diagnosis"], run, cfg=cfg).status == status
