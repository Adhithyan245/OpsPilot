"""D9 (e): G1d's tie-break is time per case (saved repeat-1 agent seconds / N), not cost. Stand-in models: only the
fields G1d reads. Placeholder numbers; not results."""
from types import SimpleNamespace as NS

from opspilot.eval.config import EvalConfig
from opspilot.eval.gate1.rules import _g1d


def mdl(key, ac1, seconds, cost=0.0):
    return NS(model_key=key, ac1=NS(point=ac1), cost=NS(time_per_case=NS(point=seconds), cost_per_case=NS(point=cost)))


def run_g1d(models):
    inputs = NS(manifest={"roster_frozen": True}, cases=list(range(60)))
    validity = NS(tainted=lambda _: False)
    res, _ = _g1d(tuple(models), EvalConfig({"gate1": {"delta_ac1_points": 5}}, "test"), inputs, validity)
    return res


def test_a_tie_on_ac1_goes_to_the_lower_time_per_case_even_when_every_cost_is_zero():
    res = run_g1d([mdl("a", .5, 90.0), mdl("b", .5, 60.0), mdl("c", .3, 10.0)])
    assert res.inputs["top"] == "b"
    assert res.inputs["time_per_case_s_g1d"] == {"a": 90.0, "b": 60.0, "c": 10.0}
    assert res.inputs["cost_per_case_g1d"] == {"a": 0.0, "b": 0.0, "c": 0.0}      # cost kept for provenance
    assert any("lower time per case" in n for n in res.notes)


def test_the_second_model_is_the_fastest_within_delta():
    res = run_g1d([mdl("top", .60, 50.0), mdl("slow", .58, 80.0), mdl("fast", .56, 20.0), mdl("far", .30, 1.0)])
    assert res.inputs["top"] == "top" and res.inputs["within_delta"] == ["fast", "slow"]
    assert res.inputs["second"] == "fast"


def test_a_tie_on_ac1_and_on_time_is_not_broken_silently():
    res = run_g1d([mdl("a", .5, 60.0), mdl("b", .5, 60.0)])
    assert res.inputs["top"] is None and any("a tie on AC@1 and on time" in m for m in res.missing)


def test_a_model_with_no_time_figure_cannot_break_a_tie():
    res = run_g1d([mdl("a", .5, None), mdl("b", .5, 60.0)])
    assert res.inputs["top"] is None and any("time per case" in m for m in res.missing)
