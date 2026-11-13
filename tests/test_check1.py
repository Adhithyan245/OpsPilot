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
    _ts,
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
    assert cfg.onset_tolerance_s == 15 and cfg.unseen_evidence == "fail"     # provisional, pending a team decision
    assert cfg.service_rule_claim_types == {"anomaly", "fault_signature"} and cfg.match_rule == "at_least_one"
    assert cfg.edge_service_rule == "at_least_one" and cfg.time_field["A"] == "alert_ts"
    assert "B" not in cfg.time_field and "E" not in cfg.time_field     # reference ranges, not observations
    assert cfg.config_sha256 == config_hash(CONFIG_PATH)


@pytest.mark.parametrize("old, new, fragment", [
    ('L = "service"', 'L = "message"', "untrusted field"),                  # untrusted never counts as proof
    ('B = "signal"', 'G = "template_key"', "untrusted field"),
    ('unseen_evidence = "fail"', 'unseen_evidence = "ignore"', "unseen_evidence"),
    ('edge_service_rule = "at_least_one"', 'edge_service_rule = "every"', "not implemented"),
    ('match_rule = "at_least_one"', 'match_rule = "every"', "not implemented"),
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
    assert r.status == "fail" and "service 'svc-a' is named by none of its cited records (svc-b)" in r.reason


def test_service_rule_needs_only_one_matching_record(cfg):
    (m1, r1), (m2, r2) = _m(1, entity="svc-b"), _m(2, entity="svc-a")
    r = check1(_diag({"service": "svc-a", "evidence_ids": [m1, m2]}), {m1: r1, m2: r2}, cfg)
    assert r.status == "pass"          # svc-b is context, not a contradiction (Adhi's point 3)


def test_alert_citation_is_context_not_a_contradiction(cfg):
    a = f"{CASE}/A/0"
    ar = {"case_id": CASE, "seq": 0, "evidence_id": a, "alert_ts": "2024-01-23T04:48:01+00:00",
          "symptom_service": "ts-ui-dashboard", "_table": "alerts"}
    m, mr = _m(1)
    r = check1(_diag({"service": "svc-a", "onset_ts": "2024-01-23T04:48:06Z", "evidence_ids": [a, m]}),
               {a: ar, m: mr}, cfg)
    assert r.status == "pass"


def test_path_claims_are_not_service_checked(cfg):
    (m1, r1), (e, er) = _m(1, entity="svc-b"), _e(2, "svc-c", "svc-b")
    r = check1(_diag({"service": "svc-a", "type": "propagation_path", "path": ["svc-a", "svc-b"],
                      "evidence_ids": [m1, e]}), {m1: r1, e: er}, cfg)
    assert r.status == "pass"          # downstream hops are check 4's job


def test_claim_naming_no_service_abstains(cfg):
    b, br = _b(1, entity="svc-a")
    br = dict(br)
    del br["entity"]                  # a record without the service field
    r = check1(_diag({"service": "svc-a", "evidence_ids": [b]}), {b: br}, cfg)
    assert r.status == "abstain" and r.missing_evidence == ["c1: a cited record naming service 'svc-a'"]


def test_signal_mismatch_fails(cfg):
    m, mr = _m(1, metric="mem")
    r = check1(_diag({"service": "svc-a", "signal": "cpu", "evidence_ids": [m]}), {m: mr}, cfg)
    assert r.status == "fail" and "signal 'cpu'" in r.reason


def test_signal_rule_needs_only_one_match(cfg):
    (m1, r1), (m2, r2) = _m(1, metric="cpu"), _m(2, metric="mem")
    r = check1(_diag({"service": "svc-a", "signal": "cpu", "evidence_ids": [m1, m2]}), {m1: r1, m2: r2}, cfg)
    assert r.status == "pass"          # cpu + mem cited for a cpu claim (Adhi's point 4)


def test_rate_baselines_are_not_signals(cfg):
    m, mr = _m(1, metric="cpu")
    b, br = _b(2, signal="all")
    br = dict(br, signal_type="log_rate")
    assert check1(_diag({"service": "svc-a", "signal": "cpu", "evidence_ids": [m, b]}), {m: mr, b: br}, cfg).status == "pass"
    only_b = check1(_diag({"service": "svc-a", "signal": "cpu", "evidence_ids": [b]}), {b: br}, cfg)
    assert only_b.status == "abstain" and "trusted signal field" in only_b.missing_evidence[0]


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
    assert r.status == "fail" and "named by none of its cited records (svc-b)" in r.reason


@pytest.mark.parametrize("edges, edge_type, status", [
    ([("svc-b", "svc-a"), ("svc-c", "svc-b")], "call", "pass"),        # at least one edge touches svc-a
    ([("svc-b", "svc-a")], "shared_host", "pass"),                    # any edge type counts here
    ([("svc-b", "svc-c"), ("svc-c", "svc-d")], "call", "fail"),        # none does
])
def test_edge_rule(cfg, edges, edge_type, status):
    recs = {}
    for i, (s_, d_) in enumerate(edges, 1):
        e, er = _e(i, s_, d_)
        recs[e] = dict(er, edge_type=edge_type)
    r = check1(_diag({"service": "svc-a", "type": "fault_signature", "evidence_ids": list(recs)}), recs, cfg)
    assert r.status == status


def test_fail_wins_over_abstain(cfg):
    (b, br), (m, mr) = _b(1), _m(2, entity="svc-z")
    r = check1(_diag({"service": "svc-a", "onset_ts": "2024-01-23T04:40:00Z", "evidence_ids": [b]},
                     {"service": "svc-a", "evidence_ids": [m]}), {b: br, m: mr}, cfg)
    assert r.status == "fail"
    # Sonika's point 3: what couldn't be confirmed is kept on fail too.
    assert r.missing_evidence == ["c1: a cited observation record (timestamped) for onset_ts 2024-01-23T04:40:00Z"]


def test_naive_stored_timestamp_raises():
    with pytest.raises(ValueError, match="no time zone"):
        _ts("2024-01-23T04:48:06")
    assert _ts("2024-01-23T04:48:06Z").utcoffset().total_seconds() == 0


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


# ---------------------------------------------------------------- a record built by run_agent (Adhi's point 1)


def test_check1_on_a_run_agent_record(cfg, tmp_path):
    """run_agent with a scripted session and Adhi's in-memory FakeBackend (tests/test_agent.py): the
    agent queries metrics and the trace path, then submits a diagnosis that also cites the alert. The alert was shown in
    the first message, so it isn't 'unseen', and check 1 passes on the run record."""
    from opspilot.agent.cost import CostLog
    from opspilot.agent.loop import run_agent
    from tests.test_agent import CID, SPEC, FakeBackend, good_diag, scripted, turn

    alert = f"{CID}/A/0"
    d = good_diag(ev=[alert, f"{CID}/M/1", f"{CID}/B/2"])
    factory, _ = scripted([turn([("query_metrics", {"service": "cartservice", "metric": "cpu"}),
                                 ("get_trace_path", {"source": "cartservice", "target": "frontend"})]),
                           turn([("submit_diagnosis", d)])])
    run = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    if "shown_evidence_ids" not in run:
        pytest.skip("needs Adhi's agent change 8c992ab (shown_evidence_ids), on dev; runs after dev is merged in")
    assert run["status"] == "submitted" and alert in run["shown_evidence_ids"]
    assert run["cited_but_unseen_evidence_ids"] == []
    records = {  # the stored rows FakeBackend's IDs stand for (logic test, not benchmark data)
        alert: {"case_id": CID, "evidence_id": alert, "alert_ts": "2024-01-01T00:10:00+00:00",
                "symptom_service": "frontend"},
        f"{CID}/M/1": {"case_id": CID, "evidence_id": f"{CID}/M/1", "ts": "2024-01-01T00:09:00+00:00",
                       "entity": "cartservice", "metric": "cpu"},
        f"{CID}/B/2": {"case_id": CID, "evidence_id": f"{CID}/B/2", "entity": "cartservice", "signal": "cpu"},
        f"{CID}/E/4": {"case_id": CID, "evidence_id": f"{CID}/E/4", "src": "frontend", "dst": "cartservice",
                       "edge_type": "call"},
    }
    r = check1(run["diagnosis"], records, cfg, run_record=run)
    assert r.status == "pass", r.reason
    # An ID the agent never saw still fails (the unseen rule is applied with the run record).
    d2 = good_diag(ev=[f"{CID}/M/1", f"{CID}/M/7"])
    factory2, _ = scripted([turn([("submit_diagnosis", d2)])])
    run2 = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c2"), session_factory=factory2)
    recs2 = {**records, f"{CID}/M/7": dict(records[f"{CID}/M/1"], evidence_id=f"{CID}/M/7")}
    r2 = check1(run2["diagnosis"], recs2, cfg, run_record=run2)
    assert r2.status == "fail" and "never returned" in r2.reason


def test_stripped_produced_by_is_refused_with_a_run_record(cfg):
    """Adhi's point 6: with a run record, the diagnosis must be the run record's own."""
    run = _load(f"joinable/{CASE}/agent_run.a2.json")
    stripped = copy.deepcopy(run["diagnosis"])
    stripped.pop("produced_by", None)
    run = dict(run, diagnosis=dict(run["diagnosis"], produced_by={"model_id": "example-model", "run_id": run["run_id"]}))
    with pytest.raises(ValueError, match="different diagnosis"):
        run_check1(CASE, stripped, run, tools=_NoStore(), cfg=cfg)
