"""Retry-loop (final attempt) analysis, harness audit row 4 (docs/eval/metrics.md §1, §9 R3, §10 notes): a separate,
labelled analysis of the main OpsPilot arm, never mixed into the attempt-1 headline. Synthetic chains only
(placeholder IDs and values; not results).

The base is the sweep of tests/test_main_study.py plus the driver output of tests/test_main_study_inputs.py: m2 is
right at attempt 1 on c1 c3 c4 c5 (wrong on c2, c6) and OpsPilot accepts exactly those four; c2 is sent back and its
attempt 2 (service a, right) is accepted: a corrected diagnosis. Each test adds the chain it needs."""
import json

import pytest

from .eval_helpers import agent, verdict
from .test_main_study import A
from .test_main_study_inputs import RetryEnv, put, renv  # noqa: F401  (renv: the fixture)
from .test_main_study_inputs import dev  # noqa: F401  (autouse)

PASS, FAIL = ("pass", "pass", "pass"), ("fail", "abstain", "abstain")


def chain(env, case, steps):
    """Send `case`'s attempt-1 record back and append attempts 2.. . `steps`: (service, how), how = "reject" (sent back
    unless it is the last step), "accept" (final, right or wrong as the service says) or a non-submitted run status."""
    first = env.sw.runs["m2", case]
    rec = verdict(first, arm="opspilot", v="reject", checks=FAIL, action="sent_back")
    put(env.records / case / f"{first.data['run_id']}.a1.opspilot.json", rec)
    prev, log = first.data["run_id"], []
    for i, (service, how) in enumerate(steps):
        k, last = i + 2, i == len(steps) - 1
        submitted = how in ("accept", "reject")
        run = agent(case, run_id=f"retry-{case}-a{k}", attempt=k, with_repeat=False, model_key="m2", model_id="m2-id",
                    service=service, conf=.9, cost=.01, latency=5.0, status="submitted" if submitted else how)
        run.data["previous_run_id"] = prev
        put(env.out / "runs" / case / f"retry-{case}-a{k}.json", run)
        if submitted:
            put(env.records / case / f"retry-{case}-a{k}.a{k}.opspilot.json",
                verdict(run, arm="opspilot", v=how, checks=PASS if how == "accept" else FAIL, previous=prev,
                        action="final" if last else "sent_back", model_id="m2-id"))
        log += [{"run_id": run.data["run_id"], "case_id": case, "role": "agent", "model_key": "m2", "cost_usd": .005,
                 "price_missing": False, "latency_s": 2.5}] * 2
        prev = run.data["run_id"]
    with open(env.cost, "a", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(x) + "\n" for x in log))


def m2(env, out):
    (r,) = [m for m in env.report(out)["retry_loop"]["models"] if m["model_key"] == "m2"]
    return r


def test_a_corrected_diagnosis(renv):
    code, out = renv.go_retry()
    assert code == 0
    rl = renv.report(out)["retry_loop"]
    assert rl["status"] == "run" and rl["title"] == "Retry loop (separate analysis; not the headline)"
    r = m2(renv, out)
    # attempt 1: right on c1 c3 c4 c5 (4/6), accepted the same four. Final: c2's attempt 2 is right and accepted (5/6)
    assert r["attempt_1"]["ac1"]["point"] == A(4 / 6) and r["final"]["ac1"]["point"] == A(5 / 6)
    assert r["attempt_1"]["coverage"]["point"] == A(4 / 6) and r["final"]["coverage"]["point"] == A(5 / 6)
    assert r["final"]["selective_precision"]["point"] == 1.0
    # strict also needs the fault type: the synthetic agent always says cpu, right only on c1 (and c2 now: c2 is cpu)
    assert r["attempt_1"]["ac1_strict"]["point"] == A(1 / 6) and r["final"]["ac1_strict"]["point"] == A(2 / 6)
    assert r["moves"] == {"n_wrong_at_attempt_1": 2, "n_right_at_attempt_1": 4, "n_corrected": 1, "n_lost": 0,
                          "n_still_wrong": 1, "n_still_right": 4}
    assert r["change"]["ac1"]["point"] == A(1 / 6) and r["change"]["corrected_share"]["point"] == A(1 / 6)
    assert r["change"]["lost_share"]["point"] == 0.0
    assert r["change"]["coverage"]["point"] == A(1 / 6) and r["change"]["selective_precision"]["point"] == 0.0
    assert r["change"]["ac1"]["ci_lo"] is not None and r["final"]["ac1"]["ci_lo"] is not None
    # chains: five of one attempt, one of two; time summed over the chain: (5 x 10 + 10 + 5) / 6
    assert r["n_cases_retried"] == 1 and r["chain_length_distribution"] == {"1": 5, "2": 1}
    assert r["time_per_case_chain_s"] == A(65 / 6) and r["time_per_case_attempt_1_s"] == A(10.0)
    assert r["n_chains_ending_not_accepted"] == 0 and r["n_chains_ending_unsubmitted"] == 0
    # m1 has no main-arm verdict records: no row
    assert [m["model_key"] for m in renv.report(out)["retry_loop"]["models"]] == ["m2"]


def test_a_lost_diagnosis(renv):
    chain(renv, "c1", [("b", "accept")])                 # a right attempt 1 sent back; the retry is wrong (and accepted)
    code, out = renv.go_retry()
    assert code == 0
    r = m2(renv, out)
    # c1 lost, c2 corrected: the net change is 0, and both counts are reported
    assert r["moves"]["n_corrected"] == 1 and r["moves"]["n_lost"] == 1
    assert r["final"]["ac1"]["point"] == A(4 / 6) and r["change"]["ac1"]["point"] == 0.0
    assert r["change"]["lost_share"]["point"] == A(1 / 6) and r["change"]["corrected_share"]["point"] == A(1 / 6)
    # c1's wrong retry is accepted: coverage stays 5/6, accepted precision falls to 4/5
    assert r["final"]["coverage"]["point"] == A(5 / 6) and r["final"]["selective_precision"]["point"] == A(4 / 5)
    assert r["change"]["selective_precision"]["point"] == A(4 / 5 - 1.0)
    assert r["chain_length_distribution"] == {"1": 4, "2": 2}
    assert r["time_per_case_chain_s"] == A(70 / 6)


def test_a_chain_that_exhausts_its_retries(renv):
    chain(renv, "c6", [("b", "reject"), ("b", "reject")])      # sent back twice, the last attempt stands (not accepted)
    code, out = renv.go_retry()
    assert code == 0
    r = m2(renv, out)
    assert r["chain_length_distribution"] == {"1": 4, "2": 1, "3": 1} and r["n_cases_retried"] == 2
    assert r["n_chains_ending_not_accepted"] == 1 and r["n_chains_ending_unsubmitted"] == 0
    # c6's final attempt is a wrong diagnosis the router rejected: nothing corrected or lost there
    assert r["moves"]["n_corrected"] == 1 and r["moves"]["n_lost"] == 0
    assert r["final"]["coverage"]["point"] == A(5 / 6) and r["final"]["selective_precision"]["point"] == 1.0
    assert r["time_per_case_chain_s"] == A((4 * 10 + 15 + 20) / 6)    # c2: 10 + 5; c6: 10 + 5 + 5; four of 10 s


def test_a_retry_that_does_not_submit_is_no_diagnosis(renv):
    # metrics.md §10 notes: the row of record is the abstain row carrying the agent's status. c1 was right at attempt 1
    # and was sent back, so it counts as lost (metrics.md §10: the sent-back diagnosis does not stand)
    chain(renv, "c1", [("a", "turn_limit")])
    code, out = renv.go_retry()
    assert code == 0
    r = m2(renv, out)
    assert r["n_chains_ending_unsubmitted"] == 1 and r["n_chains_ending_not_accepted"] == 1
    assert r["moves"]["n_lost"] == 1 and r["moves"]["n_corrected"] == 1
    assert r["final"]["ac1"]["point"] == A(4 / 6) and r["final"]["coverage"]["point"] == A(4 / 6)
    assert r["chain_length_distribution"] == {"1": 4, "2": 2}


def test_no_retry_input_says_not_run(renv):
    from .test_main_study_inputs import Env
    plain = Env(renv.root / "plain")
    code, out = plain.go()
    rep = plain.report(out)
    assert rep["retry_loop"]["status"] == "not run" and rep["retry_loop"]["models"] == []
    md = (out / "main_study_report.md").read_text()
    assert "## Retry loop (separate analysis; not the headline)" in md and "Not run:" in md


def test_the_section_is_separate_and_the_headline_is_attempt_1(renv):
    code, out = renv.go_retry()
    md = (out / "main_study_report.md").read_text()
    assert md.index("## Per arm and variant") < md.index("## Retry loop (separate analysis; not the headline)")
    assert "final attempt" in md.split("## Retry loop")[1] and "corrected" in md.split("## Retry loop")[1]
    ops = next(a for a in renv.report(out)["arms"] if a["model_key"] == "m2" and a["arm"] == "opspilot")["metrics"]
    assert ops["coverage"]["point"] == A(4 / 6)          # the headline still reads attempt 1 only


def test_a_chain_whose_last_record_is_not_final_is_an_error(renv):
    from opspilot.eval import main_study
    from opspilot.eval.errors import ChainError
    from opspilot.eval.table import RunRow, RunTable
    row = RunRow("c1", "m2", 1, "opspilot", None, None, "r", 2, "submitted", "reject", router_action="sent_back")

    class RI:
        table = RunTable([row])

    class Inputs:
        retry_records, model_keys, labels = [object()], ["m2"], {}
    with pytest.raises(ChainError, match="not 'final'"):
        main_study.retry_analysis(RI, Inputs, ["c1"], {}, None, None)
