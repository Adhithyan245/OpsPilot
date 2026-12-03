"""Failure-mode coding, stage 1 (task 1.8; docs/eval/failure_modes.md). Synthetic records and placeholder IDs
only; nothing here is a result or touches real cases."""
import csv
import importlib.util
import json
from pathlib import Path

import pytest

from .eval_helpers import agent
from opspilot.eval import adapters as ad
from opspilot.eval import failure_modes as fm
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import ConfigError, ConfigUnsetError, HarnessError, RecordError
from opspilot.eval.io import Label

VALID = {c: frozenset({"a", "b", "c"}) for c in ("c1", "c2", "c3", "c4", "c5", "c6")}
LABELS = {c: Label(c, "RE2", "TT", "a", "cpu") for c in VALID}


def cfg(**fmodes):
    return EvalConfig({"failure_modes": fmodes}, "test-config")


def elig_for(recs, valid=VALID, labels=LABELS):
    runs = ad.parse_agent_runs(recs)
    return fm.eligible_runs(runs, ad.parse_agent_answers(recs), labels, valid)


# ---------------------------------------------------------------------------------------------- eligibility

def test_eligible_wrong_strict_only_and_non_submitted_are_told_apart():
    recs = [agent("c1", service="a", fault="cpu"),                      # correct
            agent("c2", service="b", fault="cpu"),                      # wrong service
            agent("c3", service="a", fault="mem"),                      # right service, wrong fault type
            agent("c4", service="zzz", fault="cpu"),                    # non-service answer: wrong, flagged
            agent("c5", status="refusal"),                              # not a diagnosis
            agent("c6", service="b", fault="cpu", repeat=2),            # repeat 2: not first pass
            agent("c6", service="b", fault="cpu", run_id="x-a2", attempt=2)]  # attempt 2 (attempt 1 below)
    recs.append(agent("c6", service="a", fault="cpu"))                  # c6 attempt 1, correct
    e = elig_for(recs)
    got = {r.case_id: (r.wrongness_level, r.non_service) for r in e.eligible}
    assert got == {"c2": (fm.WRONG_SERVICE, False), "c3": (fm.WRONG_STRICT_ONLY, False),
                   "c4": (fm.WRONG_SERVICE, True)}
    assert e.not_submitted == {"refusal": 1}
    assert (e.n_first_pass, e.n_correct) == (6, 2)


# ---------------------------------------------------------------------------------------------- selection

def runs_for(n_by_model):
    out = []
    for m, n in n_by_model.items():
        for i in range(n):
            out.append(fm.EligibleRun(f"{m}-case{i:02d}", m, 1, 1, f"run-{m}-{i}", "RE2", "TT", "a", "cpu",
                                      fm.WRONG_SERVICE, False))
    return out


def test_census_when_at_most_census_max_and_no_seed_needed():
    rs = runs_for({"m1": 30, "m2": 30})
    chosen, mode = fm.select_runs(rs, cfg(census_max=60, sample_size=60))
    assert mode == "census" and chosen == rs


def test_sample_is_stratified_seeded_and_order_independent():
    rs = runs_for({"m1": 60, "m2": 30, "m3": 10})                       # 100 eligible, sample 60
    c = cfg(census_max=60, sample_size=60, seed=7)
    chosen, mode = fm.select_runs(rs, c)
    assert mode == "sample" and len(chosen) == 60
    by = {m: sum(r.model_key == m for r in chosen) for m in ("m1", "m2", "m3")}
    assert by == {"m1": 36, "m2": 18, "m3": 6}                          # 60 * (60, 30, 10) / 100
    assert fm.select_runs(list(reversed(rs)), c)[0] == chosen            # the input order does not matter
    other = fm.select_runs(rs, cfg(census_max=60, sample_size=60, seed=8))[0]
    assert other != chosen                                              # a different seed draws differently


def test_allocate_largest_remainder_and_cap():
    assert fm.allocate({"a": 5, "b": 5, "c": 5}, 10) == {"a": 4, "b": 3, "c": 3}   # ties by name
    assert fm.allocate({"a": 2, "b": 50}, 100) == {"a": 2, "b": 50}                # never above the stratum size
    assert sum(fm.allocate({"a": 7, "b": 13, "c": 1}, 9).values()) == 9


def test_seed_is_required_only_when_sampling():
    rs = runs_for({"m1": 61})
    with pytest.raises(ConfigUnsetError, match="failure_modes.seed"):
        fm.select_runs(rs, cfg(census_max=60, sample_size=60))
    with pytest.raises(ConfigUnsetError, match="census_max"):
        fm.select_runs(rs, cfg(sample_size=60))


# ---------------------------------------------------------------------------------------------- reading

def write_json(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data))


def test_reserved_files_are_not_opened_and_other_records_are_dropped(tmp_path):
    sweep = tmp_path / "sweep"
    write_json(sweep / "m1" / "c1.json", agent("c1").data)
    write_json(sweep / "m1" / "c2.json", "{ not json")                       # reserved: would raise if opened
    write_json(sweep / "m1" / "c2.r2.json", "{ not json")                    # also reserved, by stem
    write_json(sweep / "m1" / "other.json", agent("c2").data)                # misnamed, but its case is reserved
    write_json(sweep / "m1" / "c9.json", agent("c9").data)                   # not in the split
    write_json(sweep / "manifest.json", {"sweep_id": "s"})                   # not an agent run
    got = fm.load_non_reserved(sweep, frozenset({"c2"}), frozenset({"c1", "c2"}), want="agent_run")
    assert [r.data["case_id"] for r in got.records] == ["c1"]
    assert (got.skipped_reserved_files, got.skipped_reserved_records,
            got.skipped_not_in_split, got.skipped_not_agent) == (2, 1, 1, 1)


def test_redact_removes_reserved_ids_from_messages():
    msg = "boom: sweep/m1/case-0007.json and case-00071 failed"
    assert fm.redact(msg, ["case-0007", "case-00071"]) == "boom: sweep/m1/<reserved>.json and <reserved> failed"


# ---------------------------------------------------------------------------------------------- auto columns

def run_of(level=fm.WRONG_SERVICE, non_service=False):
    return fm.EligibleRun("c2", "m1", 1, 1, "r1", "RE2", "TT", "a", "cpu", level, non_service)


def verdict_rec(me, statuses):
    return {"arm": "opspilot", "variant": None, "diagnosis": {"run_id": "r1"}, "missing_evidence": me,
            "checks": [{"check_id": c, "status": s, "missing_evidence": ["dup"]} for c, s in statuses.items()],
            "versions": {"verifier_config_sha256": "h"}}


# the strings check 3 really writes (src/opspilot/verifier/check3.py, side_gap): the marker sits mid-string
RC_NEG = "root-cause onset for ts-a (signals ['cpu']) in W: data present, no onset (negative finding) for ['cpu']"
SYM_NEG = "symptom onset for ts-b (signals ['latency']) in W: data present, no onset (negative finding) for ['latency']"


def test_auto_values_count_missing_evidence_from_the_record_level_once():
    rec = {"diagnosis": {"root_cause": {"confidence": 0.9}}, "tool_calls_used": 4,
           "cited_but_unseen_evidence_ids": ["x/M/1", "x/M/2"]}
    v = verdict_rec(["no baseline for s m", RC_NEG],
                    {"check1": "fail", "check2": "abstain", "check3": "abstain"})
    a = fm.auto_values(run_of(non_service=True), rec, v)
    assert (a["auto_confidence"], a["auto_tool_calls_n"], a["auto_unseen_n"], a["auto_non_service"]) == \
        ("0.9", "4", "2", "1")
    assert (a["auto_check1_status"], a["auto_check2_status"], a["auto_check4_status"]) == ("fail", "abstain", "")
    # per-check lists each hold "dup" and are ignored: only the union (two items) is counted
    assert (a["auto_missing_negative_n"], a["auto_missing_negative_other_n"], a["auto_missing_gap_n"]) == \
        ("1", "0", "1")


def test_only_root_cause_side_negative_findings_count_for_m2():
    rec = {"diagnosis": {"root_cause": {"confidence": 0.9}}, "tool_calls_used": 1}
    a = fm.auto_values(run_of(), rec, verdict_rec([SYM_NEG, "no baseline for s m"], {}))
    # a quiet symptom says nothing about whether the blamed service was anomalous
    assert (a["auto_missing_negative_n"], a["auto_missing_negative_other_n"], a["auto_missing_gap_n"]) == \
        ("0", "1", "1")


def test_negative_findings_are_found_in_check3_s_real_output():
    """Not a made-up string: run check 3's own side_gap wording through the classifier."""
    import inspect
    from opspilot.verifier import check3
    src = inspect.getsource(check3)
    assert "data present, no onset (negative finding) for" in src and "(negative finding) for" in RC_NEG
    assert fm.classify_missing(RC_NEG) == "negative" and fm.classify_missing(SYM_NEG) == "negative_other"
    assert fm.classify_missing("no baseline for s m") == "gap"


def test_auto_values_without_a_verdict_record_leave_the_missing_counts_blank():
    a = fm.auto_values(run_of(), {"diagnosis": {"root_cause": {"confidence": 0.5}}, "tool_calls": [1, 2, 3]}, None)
    assert a["auto_tool_calls_n"] == "3" and a["auto_missing_negative_n"] == "" and a["auto_check1_status"] == ""


def test_verdict_for_run_keeps_the_main_opspilot_record_and_refuses_duplicates():
    from opspilot.eval.io import Record
    main = Record("v1", verdict_rec([], {"check1": "pass"}))
    ablation = Record("v2", {**verdict_rec([], {"check1": "pass"}), "variant": "baro_onset"})
    baro = Record("v3", {**verdict_rec([], {"check1": "pass"}), "arm": "baro_filter"})
    assert list(fm.verdict_for_run([main, ablation, baro])) == ["r1"]
    with pytest.raises(RecordError, match="two opspilot"):
        fm.verdict_for_run([main, main])


# ---------------------------------------------------------------------------------------------- sheets

def read(p):
    with open(p, newline="") as fh:
        return list(csv.DictReader(fh))


def make_sheets(tmp_path, n=3):
    chosen = [fm.EligibleRun(f"c{i}", "m1", 1, 1, f"r{i}", "RE2", "TT", "a", "cpu", fm.WRONG_SERVICE, False)
              for i in range(1, n + 1)]
    recs = {r.run_id: {"diagnosis": {"root_cause": {"confidence": 0.8}}, "tool_calls_used": 2,
                       "cited_but_unseen_evidence_ids": [], "store_schema_version": "1.3.0"} for r in chosen}
    sheet, auto = tmp_path / "sheet.csv", tmp_path / "auto.csv"
    fm.write_sheets(chosen, recs, {}, sheet, auto)
    return sheet, auto


def test_the_coding_sheet_holds_no_auto_column_and_nothing_is_overwritten(tmp_path):
    sheet, auto = make_sheets(tmp_path)
    head = list(read(sheet)[0])
    assert head == list(fm.SHEET_COLS) and not any(c.startswith("auto_") for c in head)
    assert "auto_confidence" in read(auto)[0]
    with pytest.raises(HarnessError, match="refusing to overwrite"):
        make_sheets(tmp_path)


def code(rows, i, **kw):
    base = dict(primary_mode="broken_path", secondary_modes="", ambiguous="0", alt_mode="", codable="1",
                coder="sonika", coded_at="2026-11-13", evidence_note="n")
    rows[i].update({**base, **kw})


def save(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(fm.SHEET_COLS))
        w.writeheader()
        w.writerows(rows)


def test_reveal_fills_auto_columns_only_for_rows_with_saved_coding(tmp_path):
    sheet, auto = make_sheets(tmp_path)
    rows = read(sheet)
    code(rows, 0)
    code(rows, 1, primary_mode="", codable="0", evidence_note="evidence cannot be rebuilt")
    save(sheet, rows)                                                    # row 3 is still blank
    out = tmp_path / "coding_v1.csv"
    stats = fm.reveal(sheet, auto, out)
    assert stats == {"rows": 3, "saved": 2, "pending": 1}
    final = read(out)
    assert list(final[0]) == list(fm.FINAL_COLS)
    assert [r["auto_confidence"] for r in final] == ["0.8", "0.8", ""]
    assert final[0]["codebook_version"] == fm.CODEBOOK_VERSION and final[2]["codebook_version"] == ""
    with pytest.raises(HarnessError, match="refusing to overwrite"):
        fm.reveal(sheet, auto, out)
    assert fm.reveal(sheet, auto, out, overwrite=True)["saved"] == 2


@pytest.mark.parametrize("kw, msg", [
    (dict(primary_mode="nonsense"), "not one of"),
    (dict(secondary_modes="broken_path"), "secondary_modes"),
    (dict(secondary_modes="plausible_neighbor;scope_or_label_issue;single_source_only"), "secondary_modes"),
    (dict(ambiguous="1"), "alt_mode"),
    (dict(alt_mode="plausible_neighbor"), "ambiguous = 0"),
    (dict(codable=""), "codable"),
    (dict(coder=""), "coder"),
    (dict(coded_at=""), "coded_at"),
    (dict(final_mode="nonsense"), "final_mode"),
    (dict(primary_mode="", codable="0", evidence_note=""), "evidence_note"),
    (dict(codable="0"), "primary_mode is set"),
])
def test_half_done_or_invalid_rows_stop_the_reveal_without_naming_the_case(tmp_path, kw, msg):
    sheet, auto = make_sheets(tmp_path)
    rows = read(sheet)
    code(rows, 0, **kw)
    save(sheet, rows)
    with pytest.raises(RecordError, match=msg) as e:
        fm.reveal(sheet, auto, tmp_path / "o.csv")
    assert "c1" not in str(e.value) and "sheet row 2" in str(e.value)


def test_the_second_sheet_is_a_seeded_subset_of_coded_rows_with_no_mode(tmp_path):
    sheet, _ = make_sheets(tmp_path, n=6)
    rows = read(sheet)
    for i in range(5):
        code(rows, i, primary_mode="plausible_neighbor", evidence_note="SECRET-NOTE")
    save(sheet, rows)                                                    # 5 coded, 1 blank
    with pytest.raises(ConfigUnsetError, match="second_coder_fraction"):
        fm.second_coder_rows(sheet, cfg(seed=1))
    with pytest.raises(ConfigUnsetError, match="failure_modes.seed"):
        fm.second_coder_rows(sheet, cfg(second_coder_fraction=0.25, second_coder_min=2))
    c = cfg(second_coder_fraction=0.25, second_coder_min=2, seed=1)
    picked = fm.second_coder_rows(sheet, c)                              # 5 coded: max(2, ceil(1.25)) = 2
    assert len(picked) == 2 and picked == fm.second_coder_rows(sheet, c)
    assert all(r["run_id"] != "r6" for r in picked)                      # a blank row is never picked
    assert all(r["primary_mode_2"] == "" for r in picked)
    assert not any("plausible_neighbor" in v or "SECRET" in v for r in picked for v in r.values())
    big_min = cfg(second_coder_fraction=0.25, second_coder_min=50, seed=1)
    assert len(fm.second_coder_rows(sheet, big_min)) == 5                # never more than were coded


def test_second_coder_size_rule():
    c = cfg(second_coder_fraction=0.25, second_coder_min=15, seed=1)
    assert [fm.second_coder_size(n, c) for n in (0, 10, 15, 40, 60, 61, 100)] == [0, 10, 15, 15, 15, 16, 25]
    with pytest.raises(ConfigError):
        fm.second_coder_size(10, cfg(second_coder_fraction=0, second_coder_min=15))
    with pytest.raises(ConfigError):
        fm.second_coder_size(10, cfg(second_coder_fraction=0.25, second_coder_min=0))


def test_reveal_merges_the_second_coder(tmp_path):
    sheet, auto = make_sheets(tmp_path, n=2)
    rows = read(sheet)
    code(rows, 0)
    save(sheet, rows)
    second = tmp_path / "second.csv"
    with open(second, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(fm.SECOND_SHEET_COLS))
        w.writeheader()
        w.writerow({**{c: rows[0][c] for c in fm.KEY_COLS + fm.GROUP_COLS + ("wrongness_level",)},
                    "primary_mode_2": "plausible_neighbor", "coder_2": "pavani"})
    fm.reveal(sheet, auto, tmp_path / "o.csv", second)
    final = read(tmp_path / "o.csv")
    assert (final[0]["primary_mode_2"], final[0]["coder_2"], final[1]["primary_mode_2"]) == \
        ("plausible_neighbor", "pavani", "")


# ---------------------------------------------------------------------------------------------- the mode table

def test_every_mode_maps_to_one_known_check_or_none():
    assert len(fm.MODES) == 8 and len({m.name for m in fm.MODES}) == 8
    assert [m.name for m in fm.MODES if m.check is None] == ["plausible_neighbor", "scope_or_label_issue"]
    assert all(m.check in fm.CHECK_IDS for m in fm.MODES if m.check)
    assert all(c in fm.CHECK_IDS for m in fm.MODES for c in m.also)


# ---------------------------------------------------------------------------------------------- the script

def load_script():
    spec = importlib.util.spec_from_file_location("failure_mode_sheet",
                                                  Path(__file__).resolve().parents[1] / "scripts" / "failure_mode_sheet.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_script_reveal_and_second_sheet_print_counts_only(tmp_path, capsys):
    mod = load_script()
    sheet, auto = make_sheets(tmp_path)
    rows = read(sheet)
    code(rows, 0)
    save(sheet, rows)
    assert mod.main(["reveal", "--sheet", str(sheet), "--auto", str(auto), "--out", str(tmp_path / "o.csv")]) == 0
    out = capsys.readouterr().out
    assert "3 rows" in out and "revealed for 1" in out and "c1" not in out
    assert mod.main(["second-sheet", "--sheet", str(sheet), "--out", str(tmp_path / "s2.csv")]) == 0
    out = capsys.readouterr().out
    assert "wrote 1 rows" in out and "c1" not in out                     # 1 coded row: min 15 is capped at 1


def test_the_config_holds_the_proposals():
    c = EvalConfig.load()
    s = fm.selection_settings(c)
    assert (s.census_max, s.sample_size) == (60, 60)
    assert c.require("failure_modes.seed") == 20261116
    assert (c.require("failure_modes.second_coder_fraction"), c.require("failure_modes.second_coder_min")) == (0.25, 15)


def test_reserved_case_folders_are_never_opened(tmp_path):
    verdicts = tmp_path / "verdicts"
    write_json(verdicts / "c1" / "run1.a1.opspilot.json", "{}")                      # not a verdict: counted, not raised
    write_json(verdicts / "c2" / "run2.a1.opspilot.json", "{ not json")              # reserved folder: would raise
    got = fm.load_non_reserved(verdicts, frozenset({"c2"}), frozenset({"c1", "c2"}), want="verdict")
    assert got.skipped_reserved_files == 1 and got.skipped_reserved_records == 0


# check 7's real wording (src/opspilot/verifier/check7.py, negative())
Q_ONE = "quiet families ['spans'] for ts-a (signals ['span_latency_us']) in W, besides the onset in ['metrics']: " \
        "data present, no onset (negative finding) for ['span_latency_us']"
Q_NONE_SUPPORT = "quiet families ['spans'] for ts-a (signals ['span_latency_us']) in W: " \
                 "data present, no onset (negative finding) for ['span_latency_us']"


def _m6(status, items):
    rec = {"diagnosis": {"root_cause": {"confidence": 0.5}}, "tool_calls_used": 1}
    v = verdict_rec(items, {"check7": status} if status else {})
    return fm.auto_values(run_of(), rec, v)["auto_m6_candidate"]


def test_m6_candidate_is_only_a_check7_abstain_with_one_supporting_family():
    assert "auto_m6_candidate" in fm.AUTO_COLS and "auto_m6_candidate" in fm.FINAL_COLS
    assert _m6("abstain", [Q_ONE]) == "1"
    assert _m6("pass", [Q_ONE]) == "0"                   # two families support, one is quiet: not single source
    assert _m6("fail", [RC_NEG]) == "0"
    assert _m6("abstain", [Q_NONE_SUPPORT]) == "0"       # nothing supports
    assert _m6("abstain", ["no baseline for s m"]) == "0"
    assert _m6("abstain", [Q_ONE, Q_ONE.replace("ts-a", "ts-b")]) == "0"   # not the single item check 7 writes
    assert _m6(None, [Q_ONE]) == ""                      # no check 7 status
    rec = {"diagnosis": {"root_cause": {"confidence": 0.5}}, "tool_calls_used": 1}
    assert fm.auto_values(run_of(), rec, None)["auto_m6_candidate"] == ""


def test_m6_wording_matches_check7_source():
    import inspect
    from opspilot.verifier import check7
    src = inspect.getsource(check7)
    assert f'f"{fm.QUIET_FAMILIES}' in src and fm.ONE_SUPPORTING.rstrip('[') in src   # the list is an f-string field


def test_check3_abstain_can_carry_m2_evidence_but_check2_and_7_write_it_only_on_a_fail():
    # check 3: abstains on its symptom side, root-cause side quiet with nothing missing -> still M2 evidence
    rec = {"diagnosis": {"root_cause": {"confidence": 0.5}}, "tool_calls_used": 1}
    a = fm.auto_values(run_of(), rec, verdict_rec([RC_NEG], {"check3": "abstain"}))
    assert a["auto_missing_negative_n"] == "1" and fm.m2_evidence_present(a) is True
    # check 2 / 7 pass and abstain items have no "root-cause " prefix, so they are not M2 evidence
    for item in (Q_ONE, Q_NONE_SUPPORT):
        a = fm.auto_values(run_of(), rec, verdict_rec([item], {"check7": "abstain"}))
        assert fm.m2_evidence_present(a) is False


def test_m2_evidence_is_present_or_absent_not_a_count():
    assert fm.m2_evidence_present({"auto_missing_negative_n": "0"}) is False
    assert fm.m2_evidence_present({"auto_missing_negative_n": "1"}) is True
    assert fm.m2_evidence_present({"auto_missing_negative_n": "2"}) is True   # same quiet metric twice: still one fact
    assert fm.m2_evidence_present({"auto_missing_negative_n": ""}) is None
    assert fm.m2_evidence_present({}) is None


# ---------------------------------------------------------------------------------------------- calibration rows

def chosen_and_recs(n=3):
    chosen = [fm.EligibleRun(f"c{i}", "m1", 1, 1, f"r{i}", "RE2", "TT", "a", "cpu", fm.WRONG_SERVICE, False)
              for i in range(1, n + 1)]
    recs = {r.run_id: {"diagnosis": {"root_cause": {"confidence": 0.8}}, "tool_calls_used": 2,
                       "cited_but_unseen_evidence_ids": [], "store_schema_version": "1.3.0"} for r in chosen}
    return chosen, recs


def test_mark_calibration_sets_the_column_and_keeps_every_other_cell(tmp_path):
    sheet, _ = make_sheets(tmp_path, n=4)
    rows = read(sheet)
    code(rows, 0, evidence_note="KEEP-ME")
    save(sheet, rows)
    assert fm.mark_calibration(sheet, ["r1", "r3"]) == 2
    after = read(sheet)
    assert [r["calibration"] for r in after] == ["1", "", "1", ""]
    assert after[0]["evidence_note"] == "KEEP-ME" and after[0]["primary_mode"] == "broken_path"
    before = sheet.read_bytes()
    with pytest.raises(HarnessError, match="1 of the 2") as e:
        fm.mark_calibration(sheet, ["r2", "nope"])
    assert "nope" not in str(e.value) and sheet.read_bytes() == before     # nothing written, no ID echoed


def test_a_sheet_without_the_calibration_column_still_reads_as_not_calibration(tmp_path):
    sheet, _ = make_sheets(tmp_path)
    legacy = tmp_path / "legacy.csv"
    cols = [c for c in fm.SHEET_COLS if c != "calibration"]
    with open(legacy, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows({c: r[c] for c in cols} for r in read(sheet))
    assert fm.count_calibration(legacy) == 0
    assert fm.mark_calibration(legacy, ["r2"]) == 1
    assert "calibration" in read(legacy)[0]
    bad = read(sheet)
    bad[0]["calibration"] = "yes"
    save(sheet, bad)
    with pytest.raises(RecordError, match="calibration must be"):
        fm.count_calibration(sheet)


def test_second_sheet_leaves_calibration_rows_out_of_the_draw_and_the_size_rule(tmp_path):
    sheet, _ = make_sheets(tmp_path, n=6)
    rows = read(sheet)
    for i in range(6):
        code(rows, i)
    save(sheet, rows)
    fm.mark_calibration(sheet, ["r1", "r2", "r3"])
    c = cfg(second_coder_fraction=0.25, second_coder_min=50, seed=1)
    picked = fm.second_coder_rows(sheet, c)                              # min 50 is capped at the 3 non-calibration rows
    assert sorted(r["run_id"] for r in picked) == ["r4", "r5", "r6"]
    for seed in range(20):                                               # whatever the seed, never a calibration row
        c2 = cfg(second_coder_fraction=0.25, second_coder_min=2, seed=seed)
        assert not {r["run_id"] for r in fm.second_coder_rows(sheet, c2)} & {"r1", "r2", "r3"}
    assert fm.count_calibration(sheet) == 3


def test_script_calibrate_and_second_sheet_report_counts_only(tmp_path, capsys):
    mod = load_script()
    sheet, _ = make_sheets(tmp_path, n=4)
    rows = read(sheet)
    for i in range(4):
        code(rows, i)
    save(sheet, rows)
    assert mod.main(["calibrate", "--sheet", str(sheet), "--run-id", "r1", "r2"]) == 0
    out = capsys.readouterr().out
    assert "2 calibration" in out and "r1" not in out
    assert mod.main(["second-sheet", "--sheet", str(sheet), "--out", str(tmp_path / "s2.csv")]) == 0
    out = capsys.readouterr().out
    assert "wrote 2 rows" in out and "2 calibration row(s)" in out
    assert mod.main(["calibrate", "--sheet", str(sheet), "--run-id", "zzz"]) == 2
    err = capsys.readouterr().err
    assert "zzz" not in err and "not in the sheet" in err


# ---------------------------------------------------------------------------------------------- auto file alone

def test_write_auto_only_regenerates_the_auto_file_for_the_same_rows_and_never_touches_the_sheet(tmp_path):
    sheet, auto = make_sheets(tmp_path)
    chosen, recs = chosen_and_recs()
    sheet_bytes, auto_bytes = sheet.read_bytes(), auto.read_bytes()
    with pytest.raises(HarnessError, match="already exists"):            # replacing needs overwrite
        fm.write_auto_only(chosen, recs, {}, sheet, auto)
    v = verdict_rec([], {"check1": "pass"})
    v["diagnosis"] = {"run_id": "r2"}
    v["versions"] = {"verifier_config_sha256": "abc"}
    assert fm.write_auto_only(chosen, recs, {"r2": v}, sheet, auto, overwrite=True) == 3
    assert sheet.read_bytes() == sheet_bytes and auto.read_bytes() != auto_bytes
    new = read(auto)
    assert [r["run_id"] for r in new] == ["r1", "r2", "r3"]
    assert new[1]["auto_check1_status"] == "pass" and new[1]["verifier_config_sha256"] == "abc"
    assert new[0]["auto_check1_status"] == ""


def test_write_auto_only_refuses_a_different_sample_and_writes_nothing(tmp_path):
    sheet, auto = make_sheets(tmp_path)
    sheet_bytes, auto_bytes = sheet.read_bytes(), auto.read_bytes()
    for n in (2, 4):                                                     # one run missing, one run extra
        chosen, recs = chosen_and_recs(n)
        with pytest.raises(HarnessError, match="not the sheet's") as e:
            fm.write_auto_only(chosen, recs, {}, sheet, auto, overwrite=True)
        assert "c1" not in str(e.value) and "r1" not in str(e.value)
        assert sheet.read_bytes() == sheet_bytes and auto.read_bytes() == auto_bytes
    other, recs = chosen_and_recs()
    other[0] = fm.EligibleRun("c1", "m2", 1, 1, "r1", "RE2", "TT", "a", "cpu", fm.WRONG_SERVICE, False)
    with pytest.raises(HarnessError):                                    # same count, a different key
        fm.write_auto_only(other, recs, {}, sheet, auto, overwrite=True)
    assert auto.read_bytes() == auto_bytes


def test_calibrate_after_the_second_sheet_is_drawn_raises_and_writes_nothing(tmp_path):
    import csv
    sheet, _ = make_sheets(tmp_path, n=4)
    before = sheet.read_bytes()
    second = tmp_path / "second_sheet_v1.csv"
    second.write_text("run_id\n")                                        # the second sheet file exists
    with pytest.raises(HarnessError, match="second coder's sheet has already been drawn"):
        fm.mark_calibration(sheet, ["r1"])
    assert sheet.read_bytes() == before
    second.unlink()
    for col in ("primary_mode_2", "coder_2"):                            # or a row carries a second coding
        with open(sheet, newline="") as fh:
            rd = csv.DictReader(fh)
            names, rs = list(rd.fieldnames) + [col], list(rd)
        rs[1][col] = "broken_path"
        with open(sheet, "w", newline="") as fh:
            w = csv.DictWriter(fh, names)
            w.writeheader()
            w.writerows({**r, col: r.get(col, "")} for r in rs)
        snapshot = sheet.read_bytes()
        with pytest.raises(HarnessError, match="already been drawn"):
            fm.mark_calibration(sheet, ["r1"])
        assert sheet.read_bytes() == snapshot


def test_calibrate_before_the_second_sheet_still_works(tmp_path):
    sheet, _ = make_sheets(tmp_path, n=2)
    assert fm.mark_calibration(sheet, ["r1"]) == 1


def test_calibration_ids_hash_is_stable_and_order_free():
    from opspilot.eval.failure_modes_g1c import calibration_ids_sha256
    import hashlib
    h = calibration_ids_sha256(["b", "a", "c"])
    assert h == calibration_ids_sha256(["c", "b", "a"]) == hashlib.sha256(b"a\nb\nc").hexdigest()
    assert h != calibration_ids_sha256(["a", "b"])


# ---------------------------------------------------------------------------------------------- replace (unblinded second-coder row)

def second_sheet_for(tmp_path, n=8, fraction=0.25, minimum=2, seed=1, calibration=()):
    """Synthetic coded sheet of n rows, its second sheet drawn (size max(minimum, ceil(fraction * n_noncal)))."""
    sheet, _ = make_sheets(tmp_path, n=n)
    rows = read(sheet)
    for i in range(n):
        code(rows, i)
    save(sheet, rows)
    if calibration:
        fm.mark_calibration(sheet, list(calibration))
    c = cfg(second_coder_fraction=fraction, second_coder_min=minimum, seed=seed)
    second = tmp_path / "second.csv"
    fm.write_second_sheet(sheet, second, c)
    return sheet, second, c


def test_replace_excludes_the_row_and_appends_the_next_seeded_run(tmp_path):
    sheet, second, c = second_sheet_for(tmp_path, n=8, calibration=("r1",))
    drawn = read(second)
    assert len(drawn) == 2                                               # max(2, ceil(0.25 * 7))
    victim = drawn[0]["run_id"]
    before = {r["run_id"]: r for r in drawn}
    st = fm.replace_second_coder_row(sheet, second, victim, "first code shown in chat", c)
    assert st == {"rows": 3, "excluded": 1, "counted": 2}                # the counted set keeps its size
    after = read(second)
    assert [r["run_id"] for r in after[:2]] == [r["run_id"] for r in drawn]
    ex = {r["run_id"]: r for r in after}[victim]
    assert ex["unblinded_excluded"] == "first code shown in chat"
    assert {k: v for k, v in ex.items() if k not in ("unblinded_excluded", "replacement_for")} == \
        {k: v for k, v in before[victim].items() if k not in ("unblinded_excluded", "replacement_for")}
    new = after[2]
    # the same seeded order as the original draw: the next run after the first two, never a calibration row
    saved, n = fm._second_coder_order(sheet, c)
    assert [r["run_id"] for r in saved[:3]] == [r["run_id"] for r in sorted(after, key=lambda r: [s["run_id"] for s in saved].index(r["run_id"]))]
    assert new["run_id"] == saved[2]["run_id"] and new["run_id"] != "r1"
    assert new["replacement_for"] == victim and new["primary_mode_2"] == "" and new["unblinded_excluded"] == ""
    assert not any("broken_path" in v for r in after for v in r.values())    # still blind: no first code in the file


def test_replace_skips_calibration_rows_and_every_run_already_drawn(tmp_path):
    sheet, second, c = second_sheet_for(tmp_path, n=6, minimum=2, fraction=0.25, calibration=("r1", "r2"))
    seen = {r["run_id"] for r in read(second)}
    for _ in range(2):                                                   # two successive replacements, 2 left to draw
        victim = next(r["run_id"] for r in read(second) if not r["unblinded_excluded"])
        fm.replace_second_coder_row(sheet, second, victim, "shown", c)
    rows = read(second)
    ids = [r["run_id"] for r in rows]
    assert len(ids) == len(set(ids)) == 4 and not {"r1", "r2"} & set(ids) and seen <= set(ids)
    with pytest.raises(HarnessError, match="no run is left"):            # all 4 non-calibration runs are drawn now
        fm.replace_second_coder_row(sheet, second, next(r["run_id"] for r in rows if not r["unblinded_excluded"]),
                                    "shown", c)


def test_replace_refuses_an_unknown_run_an_already_replaced_run_and_a_bad_reason_and_writes_nothing(tmp_path):
    sheet, second, c = second_sheet_for(tmp_path, n=8)
    victim = read(second)[0]["run_id"]
    other = next(r["run_id"] for r in read(sheet) if r["run_id"] not in {x["run_id"] for x in read(second)})
    before = second.read_bytes()
    for rid, why, pat in (("nope", "shown", "not in the second sheet"),
                          (other, "shown", "not in the second sheet"),   # coded, but not in the second sheet
                          (victim, "  ", "non-empty"),
                          (victim, f"shown {victim}", "must not contain")):
        with pytest.raises(HarnessError, match=pat) as e:
            fm.replace_second_coder_row(sheet, second, rid, why, c)
        assert "nope" not in str(e.value) and second.read_bytes() == before
    fm.replace_second_coder_row(sheet, second, victim, "shown", c)
    replacement = read(second)[-1]
    after_first = second.read_bytes()
    with pytest.raises(HarnessError, match="already excluded and replaced") as e:
        fm.replace_second_coder_row(sheet, second, victim, "shown again", c)
    assert "already been coded" not in str(e.value) and second.read_bytes() == after_first
    rows = read(second)                                                  # now the replacement has been coded
    rows[-1].update(primary_mode_2="broken_path", coder_2="pavani")
    with open(second, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(fm.SECOND_SHEET_COLS))
        w.writeheader()
        w.writerows(rows)
    assert replacement["run_id"] == rows[-1]["run_id"]
    with pytest.raises(HarnessError, match="replacement has already been coded"):
        fm.replace_second_coder_row(sheet, second, victim, "shown again", c)


def test_replace_reads_a_second_sheet_made_before_the_new_columns(tmp_path):
    sheet, second, c = second_sheet_for(tmp_path, n=8)
    old_cols = [col for col in fm.SECOND_SHEET_COLS if col not in ("unblinded_excluded", "replacement_for")]
    rows = read(second)
    rows[1].update(primary_mode_2="broken_path", coder_2="pavani")
    with open(second, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=old_cols)
        w.writeheader()
        w.writerows({k: r[k] for k in old_cols} for r in rows)
    fm.replace_second_coder_row(sheet, second, rows[0]["run_id"], "shown", c)
    after = read(second)
    assert list(after[0]) == list(fm.SECOND_SHEET_COLS) and after[1]["primary_mode_2"] == "broken_path"


def test_reveal_carries_the_exclusion_into_the_coded_file(tmp_path):
    sheet, second, c = second_sheet_for(tmp_path, n=4, minimum=2)
    _, auto = make_sheets(tmp_path / "x", n=4) if (tmp_path / "x").mkdir() is None else (None, None)
    victim = read(second)[0]["run_id"]
    fm.replace_second_coder_row(sheet, second, victim, "shown in chat", c)
    rows = read(second)
    rows[0].update(primary_mode_2="broken_path", coder_2="pavani")
    with open(second, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(fm.SECOND_SHEET_COLS))
        w.writeheader()
        w.writerows(rows)
    out = tmp_path / "coding_v1.csv"
    fm.reveal(sheet, auto, out, second)
    final = {r["run_id"]: r for r in read(out)}
    assert final[victim]["unblinded_excluded"] == "shown in chat" and final[victim]["primary_mode_2"] == "broken_path"
    assert all(r["unblinded_excluded"] == "" for k, r in final.items() if k != victim)


def test_script_replace_prints_counts_only(tmp_path, capsys):
    mod = load_script()
    sheet, second, c = second_sheet_for(tmp_path, n=8)
    victim = read(second)[0]["run_id"]
    cfgfile = mod.EvalConfig
    mod.EvalConfig = type("C", (), {"load": staticmethod(lambda: c)})        # synthetic config; no real seed or file
    mod.load_reserved_case_ids = lambda _cfg: frozenset()
    try:
        assert mod.main(["replace", "--sheet", str(sheet), "--second", str(second), "--run-id", victim,
                         "--reason", "shown"]) == 0
        out = capsys.readouterr().out
        assert "1 row excluded" in out and "3 rows, 2 counted, 1 excluded" in out and victim not in out
        assert mod.main(["replace", "--sheet", str(sheet), "--second", str(second), "--run-id", victim,
                         "--reason", "shown"]) == 2
        assert "already excluded" in capsys.readouterr().err
    finally:
        mod.EvalConfig = cfgfile
