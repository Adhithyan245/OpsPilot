"""Gate 1 report, Stage 1: inputs, guards and validity checks, on a synthetic sweep folder."""
import json

import pytest

from .gate1_helpers import CASES, make_sweep, write_agent_toml
from opspilot.ingest.config import SCHEMA_VERSION
from opspilot.eval import io
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import JoinError, NotARecordError, SealedAccessError
from opspilot.eval.gate1.inputs import SweepLayoutError, check_output_dir, load_sweep_inputs
from opspilot.eval.gate1.validity import build_sweep, run_validity
from opspilot.eval.guards import SealedPaths

CFG = EvalConfig({"store": {"schema_version": SCHEMA_VERSION}}, "test-config")


@pytest.fixture(autouse=True)
def dev(monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset(CASES))


@pytest.fixture
def sw(tmp_path):
    return make_sweep(tmp_path)


def load(sw, **kw):
    return load_sweep_inputs(sw.sweep, cases_file=sw.cases_csv, labels_file=sw.labels_csv,
                             sealed=SealedPaths(sw.root), **kw)


def validity(sw, tmp_path, **kw):
    inputs = load(sw, **kw)
    built = build_sweep(inputs, CFG)
    agent_toml = write_agent_toml(tmp_path / "agent.toml", signed_off=True, date="2026-01-02")
    return inputs, built, run_validity(inputs, built, CFG, agent_toml=agent_toml)


def by_id(v):
    return {c.id: c for c in v.checks}


def test_loads_the_layout_and_reads_records_per_model_folder(sw):
    inputs = load(sw)
    assert inputs.model_keys == ("m1", "m2") and inputs.judge_keys == ("j1",)
    assert inputs.cases == tuple(CASES) and len(inputs.labels) == 6
    assert len(inputs.agent_records) == 12 and len(inputs.judge_records) == 11     # m1's refusal is not judged
    assert len(inputs.agent_cost_entries) == 24 and len(inputs.judge_cost_entries) == 11
    assert inputs.summary == {"stopped": None, "status_counts": {}}


def test_a_valid_sweep_passes_every_hard_check(sw, tmp_path):
    inputs, built, v = validity(sw, tmp_path)
    c = by_id(v)
    assert v.valid_for_decisions and v.failed == ()
    assert [c[k].status for k in ("sweep_complete", "unpriced_calls", "cost_agrees")] == ["pass"] * 3
    assert built.judge_included and built.checks == ()
    # info and placeholders: the non-submitted share (m1: 1 of 6), the billing line, the sign-off state
    assert "m1: 5/6 submitted, c_max 0.833, non-submitted 0.167" in c["non_submitted"].detail
    assert "m2: 6/6 submitted, c_max 1.000" in c["non_submitted"].detail
    assert c["billing"].status == "placeholder" and "Adhi to fill" in c["billing"].detail
    assert c["sign_off"].status == "pass" and "2026-01-02" in c["sign_off"].detail
    assert not v.tainted("cost") and not v.tainted("judge")


def test_a_missing_case_fails_completeness_and_names_it(sw, tmp_path):
    (sw.sweep / "m2" / "c6.json").unlink()
    (sw.judge_dir / "j1" / sw.runs["m2", "c6"].data["run_id"]).with_suffix(".json").unlink()
    _, _, v = validity(sw, tmp_path)
    c = by_id(v)["sweep_complete"]
    assert c.status == "fail" and "m2: 1 missing (c6)" in c.detail and c.affects == ("all",)
    assert not v.valid_for_decisions and v.tainted("cost") and v.tainted("judge")      # 'all' taints everything


def test_a_stopped_sweep_says_the_resume_is_pending(sw, tmp_path):
    (sw.sweep / "m1" / "c1.json").unlink()
    (sw.sweep / "summary.json").write_text(json.dumps({"stopped": "budget reached: $1 >= $1"}))
    # the judge of m1's c1 diagnosis is now orphaned: drop it too, as a stopped sweep would not have it
    (sw.judge_dir / "j1" / sw.runs["m1", "c1"].data["run_id"]).with_suffix(".json").unlink()
    c = by_id(validity(sw, tmp_path)[2])["sweep_complete"]
    assert c.status == "fail" and "The sweep stopped (budget reached" in c.detail and "finish the resume" in c.detail


def test_an_unpriced_call_fails_the_cost_validity_but_not_accuracy_inputs(sw, tmp_path):
    log = sw.sweep / "cost_log.jsonl"
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    lines[0]["price_missing"], lines[0]["cost_usd"] = True, None
    log.write_text("".join(json.dumps(x) + "\n" for x in lines))
    _, _, v = validity(sw, tmp_path)
    c = by_id(v)
    assert c["unpriced_calls"].status == "fail" and "{'m1': 1}" in c["unpriced_calls"].detail
    assert c["unpriced_calls"].affects == ("cost",) and "cost_agrees" not in c   # not tested while unpriced
    assert v.tainted("cost") and not v.tainted("judge") and not v.valid_for_decisions
    assert c["sweep_complete"].status == "pass"                                  # the other checks still run


def test_a_run_cost_that_disagrees_with_its_log_lines_fails(sw, tmp_path):
    rec = sw.runs["m1", "c1"]
    rec.data["cost_usd"] = 0.5                                                   # the log lines sum to 0.10
    (sw.sweep / "m1" / "c1.json").write_text(json.dumps(rec.data))
    c = by_id(validity(sw, tmp_path)[2])["cost_agrees"]
    assert c.status == "fail" and "sum to" in c.detail and c.affects == ("cost",)


def test_a_missing_cost_log_is_a_failed_check_not_a_crash(sw, tmp_path):
    (sw.sweep / "cost_log.jsonl").unlink()
    inputs, _, v = validity(sw, tmp_path)
    assert inputs.agent_cost_entries is None
    c = by_id(v)["cost_log"]
    assert c.status == "fail" and "no cost figure can be computed" in c.detail and v.tainted("cost")


def test_an_incomplete_judge_pass_leaves_the_judge_arm_out(sw, tmp_path):
    (sw.judge_dir / "j1" / sw.runs["m2", "c2"].data["run_id"]).with_suffix(".json").unlink()
    _, built, v = validity(sw, tmp_path)
    assert not built.judge_included
    c = by_id(v)["judge_complete"]
    assert c.status == "fail" and "left out" in c.detail and c.affects == ("judge",)
    assert v.tainted("judge") and not v.tainted("cost")


def test_no_judge_folder_is_fine(tmp_path):
    sw = make_sweep(tmp_path, with_judge=False)
    inputs, built, v = validity(sw, tmp_path)
    assert inputs.judge_dir is None and inputs.judge_keys == () and not built.judge_included
    assert v.valid_for_decisions


# ---------------------------------------------------------------- refusals

def test_the_sweep_root_is_not_read_as_records(sw):
    from opspilot.eval.io import load_records
    with pytest.raises(NotARecordError):
        load_records(sw.sweep)                                                   # manifest.json is not a record


def test_unexpected_folders_and_bad_manifests_are_refused(sw):
    stray = sw.sweep / "m3"
    stray.mkdir()
    (stray / "x.json").write_text("{}")
    with pytest.raises(SweepLayoutError, match="unexpected folder"):
        load(sw)
    (stray / "x.json").unlink()
    stray.rmdir()
    (sw.sweep / "manifest.json").write_text(json.dumps({"kind": "something_else"}))
    with pytest.raises(SweepLayoutError, match="agent_sweep"):
        load(sw)
    (sw.sweep / "manifest.json").unlink()
    with pytest.raises(SweepLayoutError, match="not a sweep folder"):
        load(sw)


def test_anything_outside_dev_is_refused_before_records_are_read(sw, monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset(CASES[:-1]))        # c6 is not a dev case here
    with pytest.raises(SealedAccessError, match="not in the dev split"):
        load(sw)
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset(CASES))
    rec = sw.runs["m1", "c1"]
    rec.data["case_id"] = "zz"                                                    # a record for a case outside the list
    (sw.sweep / "m1" / "c1.json").write_text(json.dumps(rec.data))
    with pytest.raises(SealedAccessError):
        load(sw)


def test_a_record_for_a_dev_case_outside_the_sweep_list_is_refused(tmp_path, monkeypatch):
    sw = make_sweep(tmp_path)
    sw.cases_csv.write_text("case_id\nc1\nc2\nc3\nc4\nc5\n")                       # the list drops c6; records still have it
    with pytest.raises(JoinError, match="outside the sweep list"):
        load(sw)


def test_sealed_paths_are_refused_for_every_input_and_for_the_output(sw):
    sealed = SealedPaths(sw.root)
    (sw.root / "splits" / "test_sweep").mkdir()
    for p in (sw.root / "splits" / "test_sweep", sw.root / "data" / "sealed" / "x"):
        with pytest.raises(SealedAccessError):
            load_sweep_inputs(p, cases_file=sw.cases_csv, labels_file=sw.labels_csv, sealed=sealed)
        with pytest.raises(SealedAccessError):
            check_output_dir(p, sealed)
    with pytest.raises(SealedAccessError):                                        # the cases file is a splits/test* file
        load_sweep_inputs(sw.sweep, cases_file=sw.root / "splits" / "test_cases.csv", labels_file=sw.labels_csv,
                          sealed=sealed)
    with pytest.raises(SealedAccessError):                                        # a cost log in sealed material
        load(sw, cost_log=sw.root / "data" / "sealed" / "cost_log.jsonl")
    assert check_output_dir(sw.root / "out", sealed) == sw.root / "out"
    (sw.root / "afile").write_text("x")
    with pytest.raises(SweepLayoutError, match="not a folder"):
        check_output_dir(sw.root / "afile", sealed)


# ---------------------------------------------------------------- sign-off is a Tier 0 validity check (Adhi's point 2)

@pytest.mark.parametrize("signed, date, why", [
    (False, "", "Not signed off"),
    (False, "2026-01-02", "Not signed off"),
    (True, "PENDING", "not a real YYYY-MM-DD date"),
    (True, "", "not a real YYYY-MM-DD date"),
    (True, "2026-13-45", "not a real YYYY-MM-DD date"),
    (True, "02/01/2026", "not a real YYYY-MM-DD date"),
])
def test_a_missing_or_undated_sign_off_fails_tier_0_and_taints_everything(sw, tmp_path, signed, date, why):
    inputs = load(sw)
    built = build_sweep(inputs, CFG)
    toml = write_agent_toml(tmp_path / "agent.toml", signed_off=signed, date=date)
    v = run_validity(inputs, built, CFG, agent_toml=toml)
    c = by_id(v)["sign_off"]
    assert c.status == "fail" and why in c.detail and c.affects == ("all",)
    assert not v.valid_for_decisions and not v.signed_off
    assert v.tainted("cost") and v.tainted("judge")


def test_a_real_dated_sign_off_passes_tier_0(sw, tmp_path):
    _, _, v = validity(sw, tmp_path)
    assert v.signed_off and v.valid_for_decisions


def test_no_full_system_records_is_information_not_a_failure(sw, tmp_path):
    import dataclasses
    from .eval_helpers import verdict
    inputs = load(sw)
    vs = tuple(verdict(r, "opspilot") for r in inputs.agent_records
               if r.data["status"] == "submitted" and r.data["model_key"] == "m1"
               and r.data.get("attempt", 1) == 1)
    inputs = dataclasses.replace(inputs, verdict_records=vs)
    built = build_sweep(inputs, CFG)
    agent_toml = write_agent_toml(tmp_path / "agent.toml", signed_off=True, date="2026-01-02")
    v = run_validity(inputs, built, CFG, agent_toml=agent_toml)
    c = by_id(v)["verdict_variants"]
    assert built.verdict_included and c.status == "info" and "variant absent" in c.detail
    assert "verdicts_complete" not in by_id(v)
