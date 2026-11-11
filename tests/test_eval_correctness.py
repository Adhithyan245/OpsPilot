"""AC@1 / AC@3 (metrics.md §2, §10). Synthetic runs, labels and rankings; every expected value is
worked out by hand in the comments. Placeholder names only; not data from any case."""
import pytest

from .eval_helpers import agent, ranker
from opspilot.eval import adapters as ad
from opspilot.eval.correctness import accuracy, agent_credit
from opspilot.eval.errors import IncompleteTableError, JoinError
from opspilot.eval.io import Label
from opspilot.eval.table import RunTable

CASES = ["c1", "c2", "c3", "c4", "c5"]
VALID = {c: frozenset({"a", "b", "c"}) for c in CASES}
LABELS = {  # case -> (service, fault type)
    "c1": ("a", "cpu"), "c2": ("a", "mem"), "c3": ("b", "cpu"), "c4": ("a", "cpu"), "c5": ("a", "cpu")}
LABELS = {c: Label(c, "RE2", "OB", s, f) for c, (s, f) in LABELS.items()}


def build(records, cases=CASES):
    runs = ad.parse_agent_runs(records)
    return RunTable(ad.agent_alone_rows(runs, cases)), ad.parse_agent_answers(records)


def m1_records():
    return [
        # c1: root a/cpu = label a/cpu -> AC@1 1, AC@3 1, strict 1, 1
        agent("c1", service="a", fault="cpu", candidates=[("a", "cpu"), ("b", "mem"), ("c", "disk")]),
        # c2: label a/mem. root b/cpu -> AC@1 0; a is candidate 2 -> AC@3 1; strict1 0; (a, mem) is candidate 2 -> strict3 1
        agent("c2", service="b", fault="cpu", candidates=[("b", "cpu"), ("a", "mem"), ("c", "x")]),
        # c3: label b/cpu. Root loadgenerator is outside valid services -> AC@1 0, non-service answer.
        # b is candidate 2 -> AC@3 1, but with fault mem -> strict3 0
        agent("c3", service="loadgenerator", fault="cpu", candidates=[("loadgenerator", "cpu"), ("b", "mem")]),
        agent("c4", status="turn_limit"),          # non-submitted: 0 everywhere, stays in N
        # c5: no record at all -> 'missing', 0
    ]


def test_agent_accuracy_is_over_all_n_and_conditional_over_submitted():
    table, answers = build(m1_records())
    (acc,) = [a for a in accuracy(table, CASES, answers, LABELS, VALID) if a.arm == "agent_alone"]
    assert (acc.model_key, acc.n, acc.n_scored) == ("m1", 5, 3)
    assert acc.c_max == pytest.approx(3 / 5)
    assert acc.ac1 == pytest.approx(1 / 5)            # only c1
    assert acc.ac3 == pytest.approx(3 / 5)            # c1, c2, c3
    assert acc.ac1_strict == pytest.approx(1 / 5)     # only c1
    assert acc.ac3_strict == pytest.approx(2 / 5)     # c1, c2
    assert acc.cond_ac1 == pytest.approx(1 / 3)
    assert acc.cond_ac3 == pytest.approx(1.0)
    assert acc.cond_ac1_strict == pytest.approx(1 / 3)
    assert acc.cond_ac3_strict == pytest.approx(2 / 3)
    assert acc.non_service_answers == 1               # c3's loadgenerator
    assert acc.ac3 >= acc.ac1 and acc.ac3_strict >= acc.ac1_strict


def test_models_are_scored_separately():
    # m2 answers a/cpu in every case. Labels: c1 a/cpu hit; c2 a/mem (service hit, fault miss);
    # c3 b/cpu miss; c4 a/cpu hit; c5 a/cpu hit.
    recs = m1_records() + [agent(c, model_key="m2", service="a", fault="cpu") for c in CASES]
    table, answers = build(recs)
    by_model = {a.model_key: a for a in accuracy(table, CASES, answers, LABELS, VALID)}
    assert set(by_model) == {"m1", "m2"}
    assert by_model["m2"].ac1 == pytest.approx(4 / 5) and by_model["m2"].ac3 == pytest.approx(4 / 5)
    assert by_model["m2"].ac1_strict == pytest.approx(3 / 5)      # c2's fault differs
    assert by_model["m2"].c_max == 1.0 and by_model["m1"].ac1 == pytest.approx(1 / 5)


def test_credit_exact_string_match_and_unknown_never_matches():
    ans = ad.parse_agent_answers([agent("c1", service="a", fault="unknown")])["ar-c1-m1-r1-a1"]
    c = agent_credit(ans, Label("c1", "RE2", "OB", "a", "cpu"), frozenset({"a"}))
    assert (c.ac1, c.ac3, c.ac1_strict, c.ac3_strict, c.non_service) == (1.0, 1.0, 0.0, 0.0, False)
    c = agent_credit(ans, Label("c1", "RE2", "OB", "A", "cpu"), frozenset({"a"}))   # case-sensitive
    assert (c.ac1, c.ac3) == (0.0, 0.0)


def test_ranker_credit_is_tie_aware_and_no_anomaly_scores_zero():
    cases = ["r1", "r2", "r3", "r4"]
    valid = {"r1": frozenset("abcd"), "r2": frozenset("abcd"), "r3": frozenset("abcdef"), "r4": frozenset("abcd")}
    labels = {c: Label(c, "RE2", "OB", s, "cpu") for c, s in
              {"r1": "b", "r2": "a", "r3": "d", "r4": "a"}.items()}
    recs = [
        # scores .91 .40 .40 .05; label b is in the tied block at ranks 2-3: AC@1 0, AC@3 2/2 = 1
        ranker("r1", services="abcd", scores=(.91, .40, .40, .05)),
        # label a is rank 1 alone: AC@1 1, AC@3 1
        ranker("r2", services="abcd", scores=(.91, .40, .40, .05)),
        # six services, label d inside a block of 5 at ranks 2-6: AC@1 0, AC@3 2/5 = 0.4
        ranker("r3", services="abcdef", scores=(.9, .4, .4, .4, .4, .4)),
        ranker("r4", status="no_anomaly"),
    ]
    table = RunTable(ad.ranker_rows(recs, cases, valid))
    (acc,) = accuracy(table, cases, {}, labels, valid)
    assert (acc.arm, acc.model_key, acc.n, acc.n_scored) == ("baro", "none", 4, 3)
    assert acc.ac1 == pytest.approx(1 / 4)
    assert acc.ac3 == pytest.approx((1 + 1 + 0.4 + 0) / 4)        # 0.6
    assert acc.cond_ac1 == pytest.approx(1 / 3)
    assert acc.cond_ac3 == pytest.approx(2.4 / 3)                  # 0.8
    assert acc.c_max == pytest.approx(3 / 4)
    assert acc.ac1_strict is None and acc.ac3_strict is None       # rankers have no fault type
    assert acc.ac3 >= acc.ac1


@pytest.mark.parametrize("arm", ["baro", "baro_multisource"])
def test_baro_label_missing_from_the_ranking_raises_but_chance_scores_zero(arm):
    from opspilot.eval.table import RunRow
    valid = {"c1": frozenset("abc")}
    labels = {"c1": Label("c1", "RE2", "OB", "c", "cpu")}      # a valid service that this ranking omits
    ranked = (("a", 0.9), ("b", 0.1))
    baro = RunRow("c1", "none", 1, arm, None, None, "rk-1", 1, "ok", "none", 0.9, ranked=ranked)
    with pytest.raises(JoinError, match=f"not in the {arm} ranking"):
        accuracy(RunTable([baro]), ["c1"], {}, labels, valid)
    # chance lists only its draws, so a label it did not draw is an ordinary miss
    chance = RunRow("c1", "none", 1, "chance", None, None, "chance-c1", 1, "ok", "none", 0.5,
                    ranked=(("a", None), ("b", None)))
    (acc,) = accuracy(RunTable([chance]), ["c1"], {}, labels, valid)
    assert (acc.arm, acc.ac1, acc.ac3) == ("chance", 0.0, 0.0)


def test_label_outside_valid_services_stops():
    table, answers = build(m1_records())
    bad = dict(LABELS, c1=Label("c1", "RE2", "OB", "loadgenerator", "cpu"))
    with pytest.raises(JoinError, match="outside the case's valid services"):
        accuracy(table, CASES, answers, bad, VALID)


def test_missing_label_valid_set_or_answer_stops():
    table, answers = build(m1_records())
    with pytest.raises(JoinError, match="no label row"):
        accuracy(table, CASES, answers, {k: v for k, v in LABELS.items() if k != "c2"}, VALID)
    with pytest.raises(JoinError, match="no valid-service set"):
        accuracy(table, CASES, answers, LABELS, {k: v for k, v in VALID.items() if k != "c2"})
    with pytest.raises(JoinError, match="no parsed answer"):
        accuracy(table, CASES, {}, LABELS, VALID)


def test_incomplete_table_stops():
    table, answers = build(m1_records(), cases=CASES)
    with pytest.raises(IncompleteTableError):
        accuracy(table, CASES + ["c6"], answers, LABELS, VALID)


def test_answer_parsing_rules():
    # first candidate must equal root_cause (diagnosis.v1 rule)
    with pytest.raises(ad.RecordError, match="differs from root_cause"):
        ad.parse_agent_answers([agent("c1", service="a", fault="cpu", candidates=[("b", "cpu")])])
    # non-submitted runs have no answer
    assert ad.parse_agent_answers([agent("c1", status="refusal")]) == {}
    with pytest.raises(ad.DuplicateKeyError):
        ad.parse_agent_answers([agent("c1", run_id="x"), agent("c2", run_id="x")])
