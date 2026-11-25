"""Checks 2, 3 and 7 wording vs Sonika's failure-mode classifier (Sonika's PR #41 review, non-blocking 1).

Every missing_evidence item each check writes, on every outcome, goes through
opspilot.eval.failure_modes.classify_missing, so the checks' wording and the classifier can't drift
apart. Only a fail with every signal/family quiet and nothing missing is root-cause side ("negative",
M2 evidence, docs/eval/failure_modes.md); a check 2 abstain with a data gap is not (B1).
Hand-built series only (logic tests, not a stand-in for benchmark data); no store needed.
"""
from __future__ import annotations

import dataclasses

import pytest

from opspilot.eval.failure_modes import classify_missing
from opspilot.verifier.check2 import check2
from opspilot.verifier.check3 import check3
from opspilot.verifier.check7 import check7, load_check7_config
from opspilot.verifier.onset import SignalData, load_onset_config
from tests.test_check7 import ALL, _p, _peers, _series
from tests.test_check7 import WIN as WIN7
from tests.test_check7 import _diag as _diag7
from tests.test_checks_2_3 import C2, C3, CUT, HOT, QUIET, _hand, _sym
from tests.test_onset import WIN, b, pts

QUIET2 = SignalData(b(signal="sig2"), tuple(pts([10] * 10)))
C7 = load_check7_config()
O7 = load_onset_config()
# TEST VALUES ONLY: the committed specificity keys are "[NEEDS]" (off); these turn specificity on (check7.py).
C7S = dataclasses.replace(C7, specificity_rule="either", specificity_onset_fraction=1.0,
                          specificity_magnitude_fraction=1.0, not_specific="abstain")
SRC2 = {"metrics": True, "spans": True, "logs": False}


def _classes(r) -> list[str]:
    return [classify_missing(m) for m in r.missing_evidence]


CHECK2 = [
    # (name, signals, data, status, classes)
    ("fail: every signal quiet", ("sig1",), {"sig1": QUIET}, "fail", ["negative"]),
    ("pass: onset + quiet", ("sig1", "sig2"), {"sig1": HOT, "sig2": QUIET2}, "pass", ["negative_other"]),
    ("pass: onset + no data", ("sig1", "sig2"), {"sig1": HOT}, "pass", ["gap"]),
    ("abstain: quiet + no data", ("sig1", "sig2"), {"sig1": QUIET}, "abstain", ["gap"]),
    ("abstain: quiet + cut off", ("sig1", "sig2"), {"sig1": CUT, "sig2": QUIET2}, "abstain", ["gap"]),
    ("abstain: cut off only", ("sig1",), {"sig1": CUT}, "abstain", ["gap"]),
]


@pytest.mark.parametrize("name,signals,data,status,classes", CHECK2, ids=[c[0] for c in CHECK2])
def test_check2_items_classify(name, signals, data, status, classes):
    r = check2(_hand(signals=signals), data, WIN, C2)
    assert r.status == status and _classes(r) == classes


def test_check2_abstain_without_a_claim_is_a_gap():
    d = _hand()
    d["claims"] = []
    r = check2(d, {}, WIN, C2)
    assert r.status == "abstain" and _classes(r) == ["gap"]


def test_check2_and_check3_agree_on_a_quiet_root_cause():
    c2 = check2(_hand(), {"sig1": QUIET}, WIN, C2)
    c3 = check3(_hand(), {"sig1": QUIET}, "svc-b", _sym(10), WIN, C3)
    assert classify_missing(c3.missing_evidence[0]) == "negative" == _classes(c2)[0]
    assert c2.missing_evidence[0] == c3.missing_evidence[0]


CHECK7 = [
    # (name, series, sources, status, classes)
    ("pass: quiet third family", [("metrics", True), ("spans", True), ("logs", False)], ALL, "pass",
     ["negative_other"]),
    ("one supporting: quiet others", [("metrics", True), ("spans", False), ("logs", False)], ALL, "abstain",
     ["negative_other"]),
    ("one supporting: cut off + quiet", [("metrics", True), ("spans", "cut"), ("logs", False)], ALL, "abstain",
     ["gap", "negative_other", "gap"]),
    ("none supporting, one cut off", [("metrics", False), ("spans", "cut")], SRC2, "abstain",
     ["gap", "negative_other", "gap"]),
    ("none supporting: fail", [("metrics", False), ("spans", False)], SRC2, "fail", ["negative"]),
    # #41 follow-up (b): logs is a source with no series for the service: a gap, so the fail is not M2 evidence
    ("none supporting: fail, a source without series", [("metrics", False), ("spans", False)], ALL, "fail",
     ["gap", "negative_other"]),
    ("one supporting: a source without series", [("metrics", True), ("spans", False)], ALL, "abstain",
     ["gap", "negative_other"]),
    ("too few families", [("metrics", False)], {"metrics": True, "spans": False, "logs": False}, "abstain", []),
]


def _mk(spec):
    return [_series(f, False, cut_off=True) if a == "cut" else _series(f, a) for f, a in spec]


@pytest.mark.parametrize("name,spec,sources,status,classes", CHECK7, ids=[c[0] for c in CHECK7])
def test_check7_items_classify(name, spec, sources, status, classes):
    r = check7(_diag7(), _mk(spec), sources, WIN7, O7, C7S, _peers())
    assert r.status == status and _classes(r) == classes, r.missing_evidence


def test_check7_not_specific_item_classifies_as_a_gap_today():
    """Specificity (CHECK7_STRENGTHEN.md): a would-be pass that is not specific gets one extra item, "an onset
    specific to X (...): not specific". Sonika's classifier counts it as a gap (no negative-finding mark), and
    m6_candidate would read the quiet-families "besides" item as single-source. Flagged to Sonika on the PR;
    recorded here so a change on either side shows up."""
    from opspilot.eval.failure_modes import m6_candidate
    cfg = dataclasses.replace(C7S, specificity_onset_fraction=0.5, specificity_magnitude_fraction=0.5)
    r = check7(_diag7(), _mk([("metrics", True), ("spans", True), ("logs", False)]), ALL, WIN7, O7, cfg,
               _peers(_p("svc", 50, 0.1), [_p("a", 10, 0.9)], 2))
    assert r.status == "abstain" and _classes(r) == ["negative_other", "gap"]
    assert m6_candidate(r.status, r.missing_evidence) is True


def test_check7_none_supporting_as_abstain_is_not_root_cause_side():
    r = check7(_diag7(), _mk([("metrics", False), ("spans", False)]), SRC2, WIN7, O7,
               dataclasses.replace(C7, none_supporting="abstain"))
    assert r.status == "abstain" and _classes(r) == ["negative_other"]


@pytest.mark.parametrize("spec,sources", [(c[1], c[2]) for c in CHECK7], ids=[c[0] for c in CHECK7])
def test_check7_writes_at_most_one_negative_item(spec, sources):
    # Sonika's #41 NB2: one item for all quiet families, not one per family
    r = check7(_diag7(), _mk(spec), sources, WIN7, O7, C7S, _peers())
    assert sum(c != "gap" for c in _classes(r)) <= 1
