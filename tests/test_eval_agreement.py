"""G1a agreement (gate1_rules.md). Synthetic runs; counted by hand."""
import pytest

from .eval_helpers import agent, verdict
from opspilot.eval import adapters as ad
from opspilot.eval.agreement import g1a_agreement
from opspilot.eval.errors import JoinError
from opspilot.eval.table import RunTable

CASES = ["c1", "c2", "c3", "c4", "c5", "c6", "c7"]


def build(drop_filter_for=None):   # "all": no baro_filter records at all
    sub = ["c1", "c2", "c3", "c4", "c5"]
    recs = [agent(c) for c in sub] + [agent("c6", status="turn_limit")]            # c7: no agent record
    by = {r.data["case_id"]: r for r in recs}
    ok, no = ("pass", "pass", "abstain"), ("fail", "fail", "abstain")
    decisions = {  # case: (OpsPilot verdict, filter verdict)
        "c1": ("accept", "accept"),         # both accept: agree
        "c2": ("accept", "reject"),         # OpsPilot only
        "c3": ("reject", "accept"),         # filter only
        "c4": ("reject", "reject"),         # both not accept: agree
        "c5": ("not_sure", "reject")}       # both not accept: agree (not_sure and reject are alike)
    vs = []
    for c, (o, f) in decisions.items():
        vs.append(verdict(by[c], arm="opspilot", v=o, checks=ok if o == "accept" else no))
        if drop_filter_for != "all":
            vs.append(verdict(by[c], arm="baro_filter", v=f, checks=ok if f == "accept" else no))
    runs = ad.parse_agent_runs(recs)
    arms = ["opspilot"] if drop_filter_for == "all" else ["opspilot", "baro_filter"]
    return RunTable(ad.agent_alone_rows(runs, CASES) + ad.verdict_rows(vs, runs, CASES, arms=arms))


def test_agreement_is_over_submitted_attempt_1_diagnoses_only():
    (a,) = g1a_agreement(build(), CASES)
    # 7 cases: 5 submitted, c6 turn_limit (not submitted) and c7 with no stored run (reported apart, as in #30's
    # summary.json). Agree on c1, c4, c5 = 3 of 5.
    assert (a.model_key, a.n_cases, a.n_submitted, a.n_not_submitted, a.n_no_stored_run) == ("m1", 7, 5, 1, 1)
    assert (a.n_agree, a.n_both_accept, a.n_both_not_accept, a.n_opspilot_only, a.n_filter_only) == (3, 1, 2, 1, 1)
    assert a.rate == pytest.approx(3 / 5)
    # counting the two non-submitted cases as "both abstain, so they agree" would give 5/7 = .714: not used
    assert a.rate != pytest.approx(5 / 7)


def test_no_submitted_diagnosis_leaves_the_rate_undefined():
    recs = [agent("c1", status="turn_limit"), agent("c2", status="refusal")]
    runs = ad.parse_agent_runs(recs)
    t = RunTable(ad.agent_alone_rows(runs, ["c1", "c2"]) + ad.verdict_rows([], runs, ["c1", "c2"]))
    (a,) = g1a_agreement(t, ["c1", "c2"])
    assert (a.n_submitted, a.n_not_submitted, a.rate) == (0, 2, None)


def test_both_arms_are_required():
    with pytest.raises(JoinError, match="baro_filter"):
        g1a_agreement(build(drop_filter_for="all"), CASES)
