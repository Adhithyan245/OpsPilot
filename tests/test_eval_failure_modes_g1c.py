"""G1c, stage 2 (task 1.8; docs/eval/failure_modes.md section 5). Synthetic coded CSVs with placeholder IDs; the
expected numbers are worked out by hand in the comments. Nothing here is a result and no real case is touched."""
import json

import numpy as np
import pytest

from opspilot.eval import failure_modes as fm
from opspilot.eval import failure_modes_g1c as g
from opspilot.eval.bootstrap import draw_weights
from opspilot.eval.config import BootstrapSettings, EvalConfig
from opspilot.eval.errors import ConfigUnsetError, HarnessError, RecordError

BOOT = {"n_resamples": 400, "seed": 11, "percentile_interpolation": "linear", "max_undefined_fraction": 0.05,
        "min_groups_for_cluster_ci": 3}
SETTINGS = BootstrapSettings(400, 11, "linear", 0.05, 3)
RESERVED = frozenset({"c99"})
SPLIT = frozenset({f"c{i:02d}" for i in range(1, 12)})


def cfg(tau=0.8, boot=BOOT):
    data = {"failure_modes": {"second_coder_fraction": 0.25, "second_coder_min": 15}}
    if boot is not None:
        data["bootstrap"] = dict(boot)
    if tau is not None:
        data["gate1"] = {"tau": tau}
    return EvalConfig(data, "test-config")


def row(n, case, model, svc, mode, level="service", conf=0.9, alt=None, final="", p2="", **status):
    r = {c: "" for c in fm.FINAL_COLS}
    r.update(case_id=case, model_key=model, repeat="1", attempt="1", run_id=f"run{n:02d}",
             dataset="RE2", system="TT", root_cause_service=svc, fault_type="cpu", wrongness_level=level,
             primary_mode=mode, secondary_modes="", ambiguous="1" if alt else "0", alt_mode=alt or "",
             codable="1", coder="sonika", coded_at="2026-11-14T10:00:00Z", evidence_note="note", final_mode=final,
             primary_mode_2=p2, coder_2="pavani" if p2 else "",
             auto_confidence=repr(conf), auto_tool_calls_n="3", auto_unseen_n="0", auto_non_service="0",
             auto_missing_negative_n="0", auto_missing_negative_other_n="0", auto_missing_gap_n="0", auto_m6_candidate="0",
             codebook_version="1",
             verifier_config_sha256="h", store_schema_version="1.3.0")
    for k, v in status.items():
        r[f"auto_{k}_status"] = v
    return r


BP, FT, SS, UC, PN, SL, CN = ("broken_path", "fault_type_mismatch", "single_source_only", "unsupported_citation",
                              "plausible_neighbor", "scope_or_label_issue", "cause_not_anomalous")


def rows():
    """12 codable runs in 6 groups (svc1..svc6, sorted in that order) plus one uncodable run.
    Modes: M4 x3, M5 x3, M6 x2, M1, M7, M8, M2 x1.  Checks: c1=1 c2=1 c3=0 c4=3 c5=3 c7=2; residual 2 of 12."""
    return [
        row(1, "c01", "A", "svc1", BP, conf=0.9, check4="pass", p2=BP),
        row(2, "c02", "A", "svc1", BP, conf=0.5, check4="fail"),
        row(3, "c01", "B", "svc1", BP, conf=0.9, check4="pass"),
        row(4, "c03", "A", "svc2", FT, conf=0.9, p2=FT),
        row(5, "c04", "B", "svc3", FT, level="strict_only", conf=0.9),
        row(6, "c05", "B", "svc3", FT, level="strict_only", conf=0.2),
        row(7, "c06", "A", "svc4", SS, conf=0.9, check7="pass", p2=CN, final=SS),
        row(8, "c06", "B", "svc4", SS, conf=0.9, check7="fail"),
        row(9, "c07", "A", "svc5", UC, conf=0.9, check1="fail", p2=UC),
        row(10, "c08", "B", "svc5", PN, conf=0.1, p2=SL, final=PN),
        row(11, "c09", "A", "svc6", SL, conf=0.3),
        row(12, "c10", "B", "svc6", CN, conf=0.8, alt=BP),
        {**row(13, "c11", "A", "svc7", ""), "primary_mode": "", "codable": "0", "ambiguous": "0",
         "evidence_note": "store query returns nothing"},
    ]


def write(tmp_path, rs, name="coding.csv"):
    p = tmp_path / name
    fm._write_csv(p, fm.FINAL_COLS, rs)
    return p


def run(tmp_path, rs=None, config=None, reserved=RESERVED, split=SPLIT):
    return g.g1c_summary(write(tmp_path, rows() if rs is None else rs), config or cfg(), reserved, split)


def counts(block, key):
    return {k: v["count"] for k, v in block[key].items()}


def ranks(order):
    return {c: o["rank"] for o in order for c in o["checks"]}


# ---------------------------------------------------------------------------------------------- counts

def test_counts_per_mode_per_check_and_residual(tmp_path):
    s = run(tmp_path)
    b = s["pooled"]["all_wrong_runs"]
    assert s["input"]["n_rows"] == 13 and s["input"]["n_codable"] == 12 and s["input"]["n_uncodable"] == 1
    assert b["n_runs"] == 12
    assert counts(b, "modes") == {"unsupported_citation": 1, "cause_not_anomalous": 1, "onset_after_symptom": 0,
                                  "broken_path": 3, "fault_type_mismatch": 3, "single_source_only": 2,
                                  "plausible_neighbor": 1, "scope_or_label_issue": 1}
    assert counts(b, "checks") == {"check1": 1, "check2": 1, "check3": 0, "check4": 3, "check5": 3, "check7": 2}
    assert b["residual"]["count"] == 2 and b["residual"]["share"] == pytest.approx(2 / 12)
    assert b["modes"]["broken_path"]["share"] == pytest.approx(3 / 12)


def test_final_mode_overrides_primary(tmp_path):
    rs = rows()
    rs[1]["final_mode"] = FT                       # run 2: primary broken_path, adjudicated to fault_type_mismatch
    b = run(tmp_path, rs)["pooled"]["all_wrong_runs"]
    assert counts(b, "checks")["check4"] == 2 and counts(b, "checks")["check5"] == 4


def test_distinct_cases_groups_models_per_mode(tmp_path):
    b = run(tmp_path)["pooled"]["all_wrong_runs"]
    bp = b["modes"]["broken_path"]       # runs 1,2,3: cases c01,c02,c01; one group; models A, A, B
    assert (bp["runs"], bp["distinct_cases"], bp["distinct_groups"], bp["distinct_models"]) == (3, 2, 1, 2)
    ss = b["modes"]["single_source_only"]   # runs 7, 8: the same case c06 under two models
    assert (ss["runs"], ss["distinct_cases"], ss["distinct_groups"], ss["distinct_models"]) == (2, 1, 1, 2)
    assert b["checks"]["check5"]["distinct_cases"] == 3 and b["checks"]["check5"]["distinct_groups"] == 2


def test_per_model_counts_and_without_strict_only(tmp_path):
    s = run(tmp_path)
    a, bm = s["per_model"]["A"], s["per_model"]["B"]
    assert a["n_runs"] == 6 and bm["n_runs"] == 6
    assert counts(a, "checks") == {"check1": 1, "check2": 0, "check3": 0, "check4": 2, "check5": 1, "check7": 1}
    assert counts(bm, "checks") == {"check1": 0, "check2": 1, "check3": 0, "check4": 1, "check5": 2, "check7": 1}
    svc = s["pooled"]["service_wrong_only"]               # runs 5 and 6 (strict_only) dropped
    assert svc["n_runs"] == 10
    assert counts(svc, "checks") == {"check1": 1, "check2": 1, "check3": 0, "check4": 3, "check5": 1, "check7": 2}
    assert [o["checks"] for o in svc["order_full"]] == [["check4"], ["check7"], ["check1", "check2", "check5"], ["check3"]]
    assert [o["rank"] for o in svc["order_full"]] == [1, 2, 3, 6]


# ---------------------------------------------------------------------------------------------- order, tie-break

def test_order_with_tie_break_tau_0_8(tmp_path):
    """tau = 0.8, confidence >= tau, service-level wrong only. Wrong-but-confident: check4 = runs 1, 3 = 2;
    check5 = run 4 = 1 (runs 5, 6 are strict_only); check7 = 2; check1 = 1; check2 = 1 (conf 0.8 counts)."""
    b = run(tmp_path)["pooled"]["all_wrong_runs"]
    assert {c: b["checks"][c]["wrong_but_confident"] for c in g.CHECK_IDS} == {
        "check1": 1, "check2": 1, "check3": 0, "check4": 2, "check5": 1, "check7": 2}
    assert ranks(b["order_full"]) == {"check4": 1, "check5": 2, "check7": 3, "check1": 4, "check2": 4, "check3": 6}
    tied = [o for o in b["order_full"] if o["tied"]]
    assert len(tied) == 1 and tied[0]["checks"] == ["check1", "check2"] and tied[0]["order_within_tie"] == "[TBD: team]"
    assert [o["checks"] for o in b["order_actionable"]] == [["check4"], ["check5"], ["check7"]]
    assert b["tie_break"]["applied"] is True and b["tie_break"]["tau"] == 0.8


def test_tie_break_not_applied_when_tau_unset(tmp_path):
    s = run(tmp_path, config=cfg(tau=None))
    b = s["pooled"]["all_wrong_runs"]
    assert b["tie_break"]["applied"] is False and "gate1.tau" in b["tie_break"]["reason_not_applied"]
    assert ranks(b["order_full"]) == {"check4": 1, "check5": 1, "check7": 3, "check1": 4, "check2": 4, "check3": 6}
    assert [o["checks"] for o in b["order_actionable"]] == [["check4", "check5"], ["check7"]]
    assert all(o["order_within_tie"] == "[TBD: team]" for o in b["order_full"] if o["tied"])
    assert all(v["wrong_but_confident"] is None for v in b["checks"].values())
    assert s["settings"]["gate1_tau"] is None


def test_tie_break_not_applied_when_a_confidence_is_missing(tmp_path):
    rs = rows()
    rs[0]["auto_confidence"] = ""
    b = run(tmp_path, rs)["pooled"]["all_wrong_runs"]
    assert b["tie_break"]["applied"] is False and "auto_confidence" in b["tie_break"]["reason_not_applied"]


def test_all_zero_counts_are_one_tied_group(tmp_path):
    rs = [row(1, "c01", "A", "svc1", PN), row(2, "c02", "A", "svc2", SL), row(3, "c03", "A", "svc3", PN)]
    b = run(tmp_path, rs, cfg(tau=None))["pooled"]["all_wrong_runs"]
    assert len(b["order_full"]) == 1 and b["order_full"][0]["tied"] and b["order_full"][0]["count"] == 0
    assert b["residual"]["share"] == 1.0


# ---------------------------------------------------------------------------------------------- bootstrap

def test_group_bootstrap_ci_matches_hand_aggregation(tmp_path):
    """Groups sort as svc1..svc6 = 0..5. Broken path (3 runs) is all in group 0, so its resampled count is 3 * w0."""
    s = run(tmp_path)
    b = s["pooled"]["all_wrong_runs"]
    W = draw_weights(SETTINGS, np.arange(6), 6)[0]            # one case per group index: weights by group
    lo, hi = np.percentile(3 * W[:, 0], [2.5, 97.5])
    ci = b["modes"]["broken_path"]["ci_count"]
    assert (ci["lo"], ci["hi"]) == (pytest.approx(lo), pytest.approx(hi)) and ci["n_resamples"] == 400
    # residual: svc5 holds run 10 (M7), svc6 holds run 11 (M8); share = (w4 + w5) / total drawn runs
    # runs per group: 3, 1, 2, 2, 2, 2
    size = np.array([3, 1, 2, 2, 2, 2])
    share = (W[:, 4] + W[:, 5]) / (W @ size)
    lo, hi = np.percentile(share, [2.5, 97.5])
    ci = b["residual"]["ci_share"]
    assert (ci["lo"], ci["hi"]) == (pytest.approx(lo), pytest.approx(hi))
    # per-model counts use the same draws: model A's broken_path runs are runs 1, 2 (group 0) = 2 * w0
    lo, hi = np.percentile(2 * W[:, 0], [2.5, 97.5])
    ci = s["per_model"]["A"]["modes"]["broken_path"]["ci_count"]
    assert (ci["lo"], ci["hi"]) == (pytest.approx(lo), pytest.approx(hi))


def test_rank_stability_pairwise_matches_hand_formula(tmp_path):
    """check4 count = 3 * w0, wrong-but-confident = 2 * w0 (runs 1, 3); check7 count = 2 * w3, confident = 2 * w3.
    check4 is ahead of check7 iff 3w0 > 2w3, or equal counts and 2w0 > 2w3."""
    st = run(tmp_path)["pooled"]["all_wrong_runs"]["rank_stability_bootstrap"]["full"]
    W = draw_weights(SETTINGS, np.arange(6), 6)[0]
    c4, c7 = 3 * W[:, 0], 2 * W[:, 3]
    ahead = (c4 > c7) | ((c4 == c7) & (2 * W[:, 0] > 2 * W[:, 3]))
    behind = (c7 > c4) | ((c4 == c7) & (2 * W[:, 3] > 2 * W[:, 0]))
    pair = next(p for p in st["pairwise"] if (p["a"], p["b"]) == ("check4", "check7"))
    assert pair["p_a_ahead"] == pytest.approx(ahead.mean()) and pair["p_b_ahead"] == pytest.approx(behind.mean())
    assert pair["p_a_ahead"] + pair["p_tied"] + pair["p_b_ahead"] == pytest.approx(1.0)
    assert 0.0 <= st["p_same_ranks_as_point"] <= 1.0
    assert set(st["p_first_or_tied_first"]) == set(g.CHECK_IDS)


def test_same_inputs_same_output(tmp_path):
    a = run(tmp_path)
    b = g.g1c_summary(tmp_path / "coding.csv", cfg(), RESERVED, SPLIT)
    assert json.dumps(a) == json.dumps(b)
    json.dumps(a)             # plain JSON types only


def test_too_few_groups_gives_point_estimates_only(tmp_path):
    s = run(tmp_path, config=cfg(boot={**BOOT, "min_groups_for_cluster_ci": 7}))     # 6 groups
    b = s["pooled"]["all_wrong_runs"]
    assert b["modes"]["broken_path"]["count"] == 3
    assert b["modes"]["broken_path"]["ci_count"]["lo"] is None and "fewer than 7" in b["modes"]["broken_path"]["ci_count"]["note"]
    assert "fewer than 7" in b["rank_stability_bootstrap"]["note"]


def test_unset_bootstrap_setting_stops_naming_the_key(tmp_path):
    with pytest.raises(ConfigUnsetError, match="bootstrap.n_resamples"):
        run(tmp_path, config=cfg(boot=None))


# ---------------------------------------------------------------------------------------------- alt_mode

def test_alt_mode_sensitivity(tmp_path):
    """Run 12 (cause_not_anomalous, ambiguous) takes broken_path: check2 3->... 1 -> 0, check4 3 -> 4.
    Full ranks change (check2 4 -> 5, check3 6 -> 5: both are now 0 and tied); the actionable ranks do not."""
    alt = run(tmp_path)["pooled"]["all_wrong_runs"]["alt_mode_sensitivity"]
    assert alt["n_ambiguous"] == 1
    a = alt["all_to_alt"]
    assert a["check_counts"] == {"check1": 1, "check2": 0, "check3": 0, "check4": 4, "check5": 3, "check7": 2}
    assert ranks(a["order_full"]) == {"check4": 1, "check5": 2, "check7": 3, "check1": 4, "check2": 5, "check3": 5}
    assert a["same_ranks_as_base_full"] is False and a["same_ranks_as_base_actionable"] is True
    assert alt["one_at_a_time"] == {"n_flips_changing_full_ranks": 1, "n_flips_changing_actionable_ranks": 0}


def test_alt_mode_is_taken_even_when_final_mode_is_set(tmp_path):
    rs = rows()
    rs[11]["final_mode"] = CN
    alt = run(tmp_path, rs)["pooled"]["all_wrong_runs"]["alt_mode_sensitivity"]
    assert alt["all_to_alt"]["check_counts"]["check4"] == 4


# ---------------------------------------------------------------------------------------------- cross-tab

def test_crosstab_mode_by_check_status(tmp_path):
    x = run(tmp_path)["crosstab_mode_by_auto_check_status"]
    assert x["by_check"]["check4"][BP] == {"pass": 2, "fail": 1, "abstain": 0, "(none)": 0}
    assert x["by_check"]["check5"][FT]["(none)"] == 3
    m = x["mapped_check_status"]
    assert m[BP]["check"] == "check4" and m[BP]["pass_share"] == pytest.approx(2 / 3)
    assert m[SS]["status_counts"]["pass"] == 1 and m[SS]["status_counts"]["fail"] == 1
    assert m[UC]["pass_share"] == 0.0
    assert m[PN] is None and m[SL] is None            # no mapped check
    assert m[CN]["runs"] == 1 and m[CN]["pass_share"] == 0.0


# ---------------------------------------------------------------------------------------------- second coder

def test_second_coder_agreement_raw_and_kappa(tmp_path):
    """5 second-coded runs (1, 4, 7, 9, 10).  Mode level: runs 1, 4, 9 agree = 3/5 = 0.6.
    Marginals are 0.2 per category; coder 1 and 2 share broken_path, fault_type, unsupported_citation:
    pe = 3 * 0.04 = 0.12; kappa = (0.6 - 0.12) / 0.88.
    Check level: run 7 (check7 vs check2) disagrees; run 10 (none vs none) now agrees: 4/5 = 0.8.
    Shared checks check4, check5, check1, none: pe = 4 * 0.04 = 0.16; kappa = (0.8 - 0.16) / 0.84."""
    a = run(tmp_path)["second_coder_agreement"]
    assert a["n_second_coded"] == 5 and a["acceptance_threshold"] == "[TBD: team]"
    assert a["n_expected_by_rule"] == 12 and a["complete"] is False        # min(12, max(15, ceil(0.25 * 12)))
    m, c = a["levels"]["mode"], a["levels"]["check"]
    assert m["n_agree"] == 3 and m["raw_agreement"] == pytest.approx(0.6)
    assert m["cohens_kappa"] == pytest.approx(0.48 / 0.88)
    assert c["n_agree"] == 4 and c["raw_agreement"] == pytest.approx(0.8)
    assert c["cohens_kappa"] == pytest.approx(0.64 / 0.84)
    assert m["disagreement_pairs"] == {f"{SS}|{CN}": 1, f"{PN}|{SL}": 1}
    assert c["disagreement_pairs"] == {"check7|check2": 1}
    assert m["raw_agreement_ci"]["n_resamples"] == 400 and c["cohens_kappa_ci"] is not None


def test_kappa_undefined_when_both_use_one_category(tmp_path):
    rs = [row(i, f"c{i:02d}", "A", f"svc{i}", BP, p2=BP) for i in (1, 2, 3, 4)]
    a = run(tmp_path, rs)["second_coder_agreement"]["levels"]["mode"]
    assert a["raw_agreement"] == 1.0 and a["cohens_kappa"] is None and "undefined" in a["kappa_note"]


def test_uncodable_second_value_is_a_disagreement_category(tmp_path):
    rs = rows()
    rs[0]["primary_mode_2"], rs[0]["final_mode"] = "uncodable", BP
    a = run(tmp_path, rs)["second_coder_agreement"]["levels"]
    assert a["mode"]["n_agree"] == 2 and "broken_path|uncodable" in a["mode"]["disagreement_pairs"]
    assert "check4|uncodable" in a["check"]["disagreement_pairs"]


def test_no_second_coding_is_reported_not_refused(tmp_path):
    rs = rows()
    for r in rs:
        r["primary_mode_2"] = r["coder_2"] = ""
    a = run(tmp_path, rs)["second_coder_agreement"]
    assert a["n_second_coded"] == 0 and a["note"] == "no second-coded rows"


# ---------------------------------------------------------------------------------------------- refusals

def test_refuses_uncoded_rows(tmp_path):
    rs = rows()
    rs[3].update(primary_mode="", codable="", coder="", coded_at="", evidence_note="", ambiguous="")
    with pytest.raises(RecordError, match=r"row numbers 5\) not coded yet"):
        run(tmp_path, rs)


def test_refuses_reserved_cases_without_naming_them(tmp_path):
    rs = rows()
    rs[2]["case_id"] = "c99"
    with pytest.raises(RecordError, match="reserved") as e:
        run(tmp_path, rs)
    assert "c99" not in str(e.value) and "row numbers 4" in str(e.value)


def test_refuses_cases_outside_the_sweep_split(tmp_path):
    rs = rows()
    rs[0]["case_id"] = "zz-other"
    with pytest.raises(RecordError, match="not in the sweep split") as e:
        run(tmp_path, rs)
    assert "zz-other" not in str(e.value)


@pytest.mark.parametrize("edit, match", [
    ({"primary_mode": "bogus"}, "primary_mode"),
    ({"ambiguous": "1", "alt_mode": ""}, "alt_mode"),
    ({"coder": ""}, "coder is empty"),
    ({"wrongness_level": "weird"}, "wrongness_level"),
    ({"attempt": "2"}, "first-pass"),
    ({"dataset": ""}, "group column"),
    ({"codebook_version": "2"}, "codebook_version"),
    ({"auto_non_service": ""}, "auto columns are empty"),
    ({"auto_check4_status": "maybe"}, "auto_check4_status"),
    ({"coder_2": "pavani"}, "coder_2 is set without"),
])
def test_refuses_invalid_rows(tmp_path, edit, match):
    rs = rows()
    rs[1].update(edit)
    with pytest.raises(RecordError, match=match):
        run(tmp_path, rs)


def test_refuses_duplicate_run(tmp_path):
    rs = rows()
    rs[1]["case_id"], rs[1]["model_key"], rs[1]["run_id"] = rs[0]["case_id"], rs[0]["model_key"], rs[0]["run_id"]
    with pytest.raises(RecordError, match="twice"):
        run(tmp_path, rs)


def test_refuses_second_coder_disagreement_without_final_mode(tmp_path):
    rs = rows()
    rs[6]["final_mode"] = ""                 # run 7: coder 1 single_source_only, coder 2 cause_not_anomalous
    with pytest.raises(RecordError, match="disagree and there is no final_mode"):
        run(tmp_path, rs)


def test_refuses_second_coder_equal_to_first(tmp_path):
    rs = rows()
    rs[0]["coder_2"] = "sonika"
    with pytest.raises(RecordError, match="same person"):
        run(tmp_path, rs)


def test_refuses_second_coding_of_an_uncodable_row(tmp_path):
    rs = rows()
    rs[12].update(primary_mode_2=BP, coder_2="pavani")
    with pytest.raises(RecordError, match="not codable"):
        run(tmp_path, rs)


def test_refuses_missing_columns_and_empty_file(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("case_id,model_key\nc01,A\n", encoding="utf-8")
    with pytest.raises(RecordError, match="missing column"):
        g.g1c_summary(p, cfg(), RESERVED, SPLIT)
    p2 = write(tmp_path, [], "empty.csv")
    with pytest.raises(RecordError, match="no rows"):
        g.g1c_summary(p2, cfg(), RESERVED, SPLIT)


def test_refuses_a_missing_file(tmp_path):
    with pytest.raises(RecordError, match="does not exist"):
        g.g1c_summary(tmp_path / "nope.csv", cfg(), RESERVED, SPLIT)


def test_refuses_a_file_with_only_uncodable_rows(tmp_path):
    rs = [rows()[12]]
    with pytest.raises(RecordError, match="no codable rows"):
        run(tmp_path, rs)


# ---------------------------------------------------------------------------------------------- output

def test_write_summary_does_not_overwrite(tmp_path):
    s = run(tmp_path)
    out = g.write_summary(s, tmp_path / "out" / "g1c.json")
    assert json.loads(out.read_text(encoding="utf-8"))["headline"]["order_full"][0]["checks"] == ["check4"]
    with pytest.raises(HarnessError, match="already exists"):
        g.write_summary(s, out)
    g.write_summary(s, out, overwrite=True)


def test_summary_holds_no_case_or_run_ids(tmp_path):
    s = run(tmp_path)
    s["input"].pop("csv_sha256")                 # a hex digest could contain any short string by chance
    text = json.dumps(s)
    for needle in ("c01", "c06", "run01", "run07"):
        assert needle not in text


def test_mixed_verifier_config_hashes_are_refused(tmp_path):
    rs = rows()
    rs[1]["verifier_config_sha256"] = "other"
    with pytest.raises(RecordError, match="different verifier configs"):
        run(tmp_path, rs)


def test_blank_hash_rows_do_not_count_as_a_second_config(tmp_path):
    rs = rows()
    rs[1]["verifier_config_sha256"] = ""            # a run with no verdict record lists no config
    assert run(tmp_path, rs)["input"]["verifier_config_sha256"] == ["", "h"]


def test_calibration_rows_are_left_out_of_the_agreement_and_counted(tmp_path):
    """rows() has 5 second-coded runs (1, 4, 7, 9, 10). Marking 1 (agrees) and 7 (disagrees at the check level)
    as calibration leaves 4, 9, 10: mode 2 of 3 agree (10 differs), check level 3 of 3 (10 is none vs none)."""
    rs = rows()
    for r in rs:
        if r["run_id"] in ("run01", "run07"):
            r["calibration"] = "1"
    s = run(tmp_path, rs)
    a = s["second_coder_agreement"]
    assert a["n_calibration_excluded"] == 2 and a["n_calibration_excluded_with_second_coding"] == 2
    assert a["n_second_coded"] == 3 and a["n_expected_by_rule"] == 10        # size rule over 12 - 2 coded rows
    m, c = a["levels"]["mode"], a["levels"]["check"]
    assert (m["n_agree"], m["raw_agreement"]) == (2, pytest.approx(2 / 3))
    assert (c["n_agree"], c["raw_agreement"]) == (3, pytest.approx(1.0))
    assert m["disagreement_pairs"] == {f"{PN}|{SL}": 1}
    assert s["input"]["n_codable"] == 12                                     # still counted by G1c like any coded row


def test_a_calibration_row_without_second_coding_is_excluded_and_counted(tmp_path):
    rs = rows()
    rs[1]["calibration"] = "1"                                               # run02: coded, no second coding
    a = run(tmp_path, rs)["second_coder_agreement"]
    assert a["n_calibration_excluded"] == 1 and a["n_calibration_excluded_with_second_coding"] == 0
    assert a["n_second_coded"] == 5 and a["n_expected_by_rule"] == 11
    (tmp_path / "plain").mkdir()
    assert run(tmp_path / "plain")["second_coder_agreement"]["n_calibration_excluded"] == 0


def test_an_invalid_calibration_value_is_refused(tmp_path):
    rs = rows()
    rs[0]["calibration"] = "maybe"
    with pytest.raises(RecordError, match="calibration must be"):
        run(tmp_path, rs)


def test_the_summary_records_the_hash_of_the_calibration_run_ids(tmp_path):
    from opspilot.eval.failure_modes_g1c import calibration_ids_sha256
    rs = rows()
    for r in rs:
        if r["run_id"] in ("run07", "run01"):
            r["calibration"] = "1"
    a = run(tmp_path, rs)["second_coder_agreement"]
    assert a["calibration_run_ids_sha256"] == calibration_ids_sha256(["run01", "run07"])
    (tmp_path / "plain").mkdir()
    assert run(tmp_path / "plain")["second_coder_agreement"]["calibration_run_ids_sha256"] == calibration_ids_sha256([])


# ---------------------------------------------------------------------------------------------- unblinded second-coder rows

def test_unblinded_rows_are_left_out_of_the_agreement_and_reported_with_reasons(tmp_path):
    """rows() has 5 second-coded runs (1, 4, 7, 9, 10). Marking run 10 (disagrees, adjudicated) and run 7 (disagrees at
    the check level) as unblinded leaves 1, 4, 9: all three agree at both levels."""
    rs = rows()
    for r in rs:
        if r["run_id"] in ("run07", "run10"):
            r["unblinded_excluded"] = "first code shown in chat"
    s = run(tmp_path, rs)
    a = s["second_coder_agreement"]
    assert a["n_unblinded_excluded"] == 2 and a["n_unblinded_excluded_with_second_coding"] == 2
    assert a["unblinded_excluded_reasons"] == {"first code shown in chat": 2}
    assert a["n_second_coded"] == 3 and a["n_calibration_excluded"] == 0
    assert a["n_expected_by_rule"] == 12                                  # the set keeps its size: replacements fill in
    assert a["levels"]["mode"]["raw_agreement"] == 1.0 and a["levels"]["check"]["raw_agreement"] == 1.0
    assert s["input"]["n_codable"] == 12                                  # still counted by G1c like any coded row


def test_an_excluded_row_that_disagrees_needs_no_final_mode_but_a_counted_one_does(tmp_path):
    rs = rows()
    bad = next(r for r in rs if r["run_id"] == "run02")
    bad.update(primary_mode_2=SL, coder_2="pavani")                       # disagrees with broken_path, no final_mode
    with pytest.raises(RecordError, match="disagree and there is no final_mode"):
        run(tmp_path, rs)
    bad["unblinded_excluded"] = "first code shown in chat"
    a = run(tmp_path / "ok" if (tmp_path / "ok").mkdir() is None else tmp_path, rs)["second_coder_agreement"]
    assert a["n_unblinded_excluded"] == 1 and a["n_second_coded"] == 5


def test_no_unblinded_rows_reports_zero(tmp_path):
    a = run(tmp_path)["second_coder_agreement"]
    assert a["n_unblinded_excluded"] == 0 and a["unblinded_excluded_reasons"] == {}
    assert a["n_second_coded"] == 5
