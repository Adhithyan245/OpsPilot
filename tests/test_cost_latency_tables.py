"""scripts/cost_latency_tables.py: section 8's tables. Synthetic sweep folders and a report shaped like the harness's
(main_study.arm_summaries / _est); no store, no labels, no model call."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("cost_latency_tables", ROOT / "scripts" / "cost_latency_tables.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)


def _line(run_id, model="gpt-oss-20b", cost=0.0, lat=2.5, role="agent"):
    return json.dumps({"run_id": run_id, "model_key": model, "role": role, "cost_usd": cost, "latency_s": lat}) + "\n"


def _est(point, lo=None, hi=None, note=None):
    return {"point": point, "ci_lo": lo, "ci_hi": hi, "case_lo": None, "case_hi": None, "n_undefined": 0, "note": note}


@pytest.fixture
def sweep(tmp_path):
    s = tmp_path / "heldout-x"
    (s / "abandoned").mkdir(parents=True)
    (s / "cost_log.jsonl").write_text(_line("a1") + _line("a1", lat=1.5) + _line("a2") + _line("cut1"), encoding="utf-8")
    (s / "abandoned" / "index.jsonl").write_text(
        json.dumps({"run_id": "cut1", "n_model_calls": 1}) + "\n" + json.dumps({"run_id": "cut_cost_line"}) + "\n",
        encoding="utf-8")
    (s / "cost_log.cutoff-20261203T010000000000Z.txt").write_bytes(b'{"run_id": "x", "co')
    (s / "judge").mkdir()
    (s / "judge" / "cost_log.jsonl").write_text(_line("j1", role="judge") + _line("j2", model="qwen3-8b", role="judge"),
                                                encoding="utf-8")
    return s


def _report(tmp_path):
    rep = {"final_test": True, "arms": [
        {"model_key": "gpt-oss-20b", "arm": "opspilot", "variant": None, "judge_model_key": None,
         "metrics": {"time_per_case_s": _est(120.0, 100.0, 140.0), "coverage": _est(0.4)}},
        {"model_key": "gpt-oss-20b", "arm": "llm_judge", "variant": None, "judge_model_key": "gpt-oss-20b",
         "metrics": {"time_per_case_s": _est(180.0, 150.0, 210.0), "coverage": _est(0.0)}},
        {"model_key": "gpt-oss-20b", "arm": "baro_filter", "variant": None, "judge_model_key": None,
         "metrics": {"time_per_case_s": _est(None, note="time not recorded for this arm"), "coverage": _est(0.5)}}]}
    p = tmp_path / "main_study_report.json"
    p.write_text(json.dumps(rep), encoding="utf-8")
    return p


def test_table_8_1_counts_calls_runs_abandonments_and_cut_lines(sweep):
    a, j = T.spend(sweep, "agent"), T.spend(sweep / "judge", "judge")
    assert (a["model_calls"], a["runs"], a["spend_usd"], a["model_call_time_s"]) == (4, 3, 0.0, 9.0)
    assert (a["abandoned_runs"], a["abandoned_model_calls"], a["cut_cost_lines"], a["cutoff_files"]) == (1, 1, 1, 1)
    assert j["by_model"] == {"gpt-oss-20b": 1, "qwen3-8b": 1} and j["abandoned_runs"] == 0


def test_an_unpriced_call_makes_the_spend_unknown_not_zero(tmp_path):
    s = tmp_path / "s"
    s.mkdir()
    (s / "cost_log.jsonl").write_text(_line("a") + json.dumps({"run_id": "b", "cost_usd": None}) + "\n",
                                      encoding="utf-8")
    r = T.spend(s, "agent")
    assert r["spend_usd"] is None and r["unpriced_calls"] == 1


def test_a_cut_off_last_line_is_skipped_but_a_corrupt_middle_line_raises(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text(_line("a") + '{"run_id": "b", "co', encoding="utf-8")
    assert [e["run_id"] for e in T.read_jsonl(p)] == ["a"]
    p.write_text('{"run_id": "b", "co\n' + _line("a"), encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        T.read_jsonl(p)


def test_tables_8_2_and_8_3_come_from_the_report(tmp_path):
    rows = {r["arm"]: r for r in T.arm_times(json.loads(_report(tmp_path).read_text(encoding="utf-8")))}
    assert rows["opspilot"]["time_per_case_s"] == 120.0 and rows["opspilot"]["ci_lo"] == 100.0
    assert rows["opspilot"]["time_per_accepted_s"] == pytest.approx(300.0)         # 120 / 0.4
    assert rows["llm_judge"]["time_per_accepted_s"] is None                        # accepted nothing: no value, not 0
    assert rows["llm_judge"]["per_accepted_note"] == "the arm accepted nothing"
    assert rows["baro_filter"]["time_per_accepted_s"] is None and rows["baro_filter"]["time_note"]


def test_the_cli_writes_all_three_tables(sweep, tmp_path, capsys):
    out = tmp_path / "s8.md"
    assert T.main(["--sweep", str(sweep), "--report", str(_report(tmp_path)), "--out", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    for h in ("Table 8.1", "Table 8.2", "Table 8.3", "held-out", "| agent | 4 | 3 | 0.00 |", "300.0", "n/a"):
        assert h in md, h
    assert T.main(["--sweep", str(tmp_path / "nothing")]) == 2


def test_a_cut_off_fragment_logged_twice_counts_once(tmp_path):
    """Sonika (#149): a crash between logging a fragment and cutting it logs the same fragment again on resume."""
    s = tmp_path / "s"
    (s / "abandoned").mkdir(parents=True)
    (s / "cost_log.jsonl").write_text(_line("a"), encoding="utf-8")
    cut = {"run_id": "cut_cost_line", "sha256": "f" * 64}
    (s / "abandoned" / "index.jsonl").write_text(
        "\n".join(json.dumps(e) for e in (cut, cut, {"run_id": "cut_cost_line", "sha256": "e" * 64})) + "\n",
        encoding="utf-8")
    assert T.spend(s, "agent")["cut_cost_lines"] == 2


def test_coverage_is_labelled_by_what_it_means_per_arm(tmp_path):
    rep = {"arms": [{"model_key": "m", "arm": a, "variant": None, "judge_model_key": None,
                     "metrics": {"time_per_case_s": _est(10.0), "coverage": _est(0.5)}}
                    for a in ("agent_alone", "opspilot", "chance")]}
    rows = {r["arm"]: r for r in T.arm_times(rep)}
    assert rows["agent_alone"]["coverage_means"] == "share submitted"
    assert rows["agent_alone"]["per_accepted_means"] == "time per submitted diagnosis"
    assert rows["chance"]["coverage_means"] == "share ranked"
    assert rows["opspilot"]["coverage_means"] == "coverage"


def test_the_notes_state_scope_sleep_and_no_exported_interval(sweep, tmp_path):
    md = T.render([T.spend(sweep, "agent")], T.arm_times(json.loads(_report(tmp_path).read_text(encoding="utf-8"))),
                  None, True)
    for s in ("every model call logged in the folder", "no tool time", "does not advance while the machine sleeps",
              "does not export it", "(coverage)"):
        assert s in md, s
