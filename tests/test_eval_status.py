"""Status counts (metrics.md §3 rule 2). Synthetic runs; expected values are counted by hand."""
from .eval_helpers import agent, judge, ranker
from opspilot.eval import adapters as ad
from opspilot.eval.status import agent_status_counts, judge_status_counts, ranker_status_counts
from opspilot.eval.table import RunTable

CASES = ["c1", "c2", "c3", "c4", "c5", "c6"]
VALID = {c: frozenset("abc") for c in CASES}


def build():
    m1 = [agent("c1"), agent("c2", status="refusal", refusal_category="safety"),
          agent("c3", status="refusal"),                      # refusal with no recorded category
          agent("c4", status="turn_limit"),
          # c5: no record -> missing
          agent("c6")]
    m2 = [agent(c, model_key="m2") for c in CASES]
    recs = m1 + m2
    runs = ad.parse_agent_runs(recs)
    by_id = {r.data["run_id"]: r for r in recs}
    judges = [judge(by_id["ar-c1-m1-r1-a1"]), judge(by_id["ar-c6-m1-r1-a1"], status="api_error")]
    judges += [judge(by_id[f"ar-{c}-m2-r1-a1"]) for c in CASES]
    rankers = [ranker(c, services="abc") for c in ("c1", "c2", "c3")] + \
              [ranker(c, status="no_anomaly") for c in ("c4", "c5")] + [ranker("c6", status="error")]
    rows = ad.agent_alone_rows(runs, CASES) + ad.judge_rows(judges, runs, CASES) + \
        ad.ranker_rows(rankers, CASES, VALID)
    return RunTable(rows), runs


def test_agent_status_counts_per_model_including_missing():
    table, runs = build()
    m1, m2 = agent_status_counts(table, CASES, runs)
    assert (m1.model_key, m1.n, m1.n_submitted) == ("m1", 6, 2)
    # m1: c1 and c6 submitted, c2 and c3 refusal, c4 turn_limit, c5 missing
    assert m1.counts == {"api_error": 0, "cost_limit": 0, "invalid_submission": 0, "max_tokens": 0,
                         "no_submission": 0, "refusal": 2, "submitted": 2, "turn_limit": 1, "missing": 1}
    assert m1.refusal_categories == {"safety": 1, "unrecorded": 1}
    assert m1.c_max == 2 / 6 and m1.missing_cases == ("c5",)
    assert (m2.model_key, m2.n_submitted, m2.c_max, m2.missing_cases) == ("m2", 6, 1.0, ())
    assert m2.counts["submitted"] == 6 and sum(m2.counts.values()) == 6


def test_judge_statuses_are_separate_from_agent_statuses():
    table, runs = build()
    j_m1, j_m2 = judge_status_counts(table, CASES, runs)
    assert (j_m1.model_key, j_m1.judge_model_key) == ("m1", "j1")
    # judged diagnoses of m1: c1 (judge submitted) and c6 (judge api_error)
    assert j_m1.counts["submitted"] == 1 and j_m1.counts["api_error"] == 1
    assert sum(j_m1.counts.values()) == 2
    assert j_m1.not_judged == 4          # c2, c3, c4 not submitted, and c5 missing
    assert j_m2.counts["submitted"] == 6 and j_m2.not_judged == 0


def test_ranker_status_counts():
    table, runs = build()
    (r,) = ranker_status_counts(table, CASES)
    assert (r.arm, r.variant, r.n) == ("baro", None, 6)
    assert r.counts == {"ok": 3, "no_anomaly": 2, "error": 1}
