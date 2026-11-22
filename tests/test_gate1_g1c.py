"""Gate 1 report: G1c from the coding summary (--g1c-summary), the G1c count without the runs no check can catch, the G1f
budget, the judge-pass row, the non-submitted breakdown and the stale notes. Synthetic data only: placeholder IDs, no real
case, no result, nothing under failure_modes/ or data/."""
import hashlib
import json

import pytest

from .gate1_helpers import write_config
from .test_eval_failure_modes_g1c import cfg, rows, run, row, BP, FT, UC
from .test_gate1_report import A, Env, dev, rule                    # noqa: F401  (dev: the autouse fixture)
from opspilot.eval import failure_modes_g1c as g
from opspilot.eval.errors import RecordError
from opspilot.eval.gate1.nonsubmitted import invalid_reasons

M3 = "onset_after_symptom"


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def summary_file(tmp_path, rs=None, name="g1c_summary.json", mutate=None):
    s = run(tmp_path, rs)
    if mutate:
        mutate(s)
    p = tmp_path / name
    g.write_summary(s, p, overwrite=True)
    return p, s


def check_kappa(s):
    return s["second_coder_agreement"]["levels"]["check"]["cohens_kappa"]


# ------------------------------------------------------------------ the uncatchable runs, in the summary

def uncatchable_rows():
    rs = rows()
    rs[4]["dataset"], rs[4]["fault_type"] = "RE3", "f1"           # run 5: check 5, strict_only, RE3 f1 -> uncatchable
    rs[3]["dataset"], rs[3]["fault_type"] = "RE3", "f2"           # run 4: check 5 but service-level wrong -> counted
    r14 = row(14, "c10", "A", "svc8", M3, conf=0.9)               # M3 on RE3 Train Ticket -> uncatchable
    r14["dataset"] = "RE3"
    r15 = row(15, "c10", "B", "svc8", M3, conf=0.9)               # M3 on RE2 -> counted
    return rs + [r14, r15]


def test_summary_counts_the_runs_no_check_can_catch_beside_the_main_count(tmp_path):
    s = run(tmp_path, uncatchable_rows())
    main = s["pooled"]["all_wrong_runs"]
    assert main["n_runs"] == 14 and main["checks"]["check5"]["count"] == 3 and main["checks"]["check3"]["count"] == 2
    u = s["uncatchable"]
    assert u["n_excluded"] == 2 and u["n_kept"] == 12
    assert u["n_excluded_by_rule"] == {"check5_re3_f_strict_only": 1, "check3_re3_train_ticket": 1}
    assert u["check_counts_main"]["check5"] == 3 and u["check_counts_excluding"]["check5"] == 2
    assert u["check_counts_main"]["check3"] == 2 and u["check_counts_excluding"]["check3"] == 1
    assert s["pooled"]["all_wrong_runs_excluding_uncatchable"]["n_runs"] == 12
    # the headline is the main count, unchanged
    assert s["headline"]["order_full"] == main["order_full"]
    assert s["summary_version"] == 2


def test_nothing_is_excluded_when_no_run_matches(tmp_path):
    u = run(tmp_path)["uncatchable"]
    assert u["n_excluded"] == 0 and u["check_counts_excluding"] == u["check_counts_main"]
    assert u["same_order_as_main_full"] is True


# ------------------------------------------------------------------ G1c in the report

def test_without_the_option_g1c_is_not_yet_computable_and_names_the_summary(env):
    _, out = env.go()
    r = rule(env.report(out), "G1c")
    assert r["status"] == "not_yet_computable" and any("--g1c-summary" in m and "g1c_failure_modes.py" in m for m in r["missing"])


def test_g1c_from_the_summary_when_kappa_meets_the_threshold(env, tmp_path):
    p, s = summary_file(tmp_path, uncatchable_rows())
    k = check_kappa(s)
    assert k is not None
    write_config(env.config, failure_modes={"agreement_kappa_min": k - 0.01})
    code, out = env.go(g1c_summary=p)
    assert code == 0
    rep = env.report(out)
    r = rule(rep, "G1c")
    assert r["status"] == "applies" and r["tainted"] is False and "build the checks in this order" in r["says"]
    # the summary's own orders, main and without the uncatchable runs
    assert [o["checks"] for o in r["inputs"]["order_full"]] == [o["checks"] for o in s["headline"]["order_full"]]
    assert r["inputs"]["residual_m7_m8"]["count"] == 2 and r["inputs"]["residual_m7_m8"]["of_runs"] == 14
    exc = r["inputs"]["excluding_uncatchable"]
    assert exc["n_excluded"] == 2 and exc["check_counts"]["check5"] == 2
    assert r["inputs"]["stability"]["alt_mode_n_ambiguous"] == 1
    assert r["thresholds"]["agreement_kappa_min"]["value"] == A(k - 0.01)
    # provenance: path and SHA-256 of the summary
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    assert rep["provenance"]["g1c_summary"]["sha256"] == sha and rep["provenance"]["input_files"]["g1c_summary"] == sha
    md = (out / "gate1_report.md").read_text()
    assert "Residual (M7 and M8, no check addresses these): 2 of 14 coded runs" in md
    assert "no check can catch" in md and "The main count decides" in md and "(every coded run; **decides**)" in md
    rec = (out / "gate1_decision_record.draft.md").read_text()
    assert "Residual (M7/M8, no check addresses these): 2 of 14" in rec and "The main count decides" in rec


def test_g1c_is_not_valid_when_kappa_is_below_the_threshold(env, tmp_path):
    p, s = summary_file(tmp_path)
    write_config(env.config, failure_modes={"agreement_kappa_min": check_kappa(s) + 0.01})
    _, out = env.go(g1c_summary=p)
    r = rule(env.report(out), "G1c")
    assert r["status"] == "not_valid" and r["tainted"] is True and "too low" in r["says"] and "failure_modes.agreement_kappa_min" in r["says"]
    md = (out / "gate1_report.md").read_text()
    assert "G1c is NOT VALID FOR DECISIONS" in md and "Residual (M7 and M8" in md     # the residual is still shown first


def test_g1c_is_not_valid_when_the_threshold_is_unset(env, tmp_path):
    p, _ = summary_file(tmp_path)
    _, out = env.go(g1c_summary=p)                                  # the test config has no [failure_modes] key
    r = rule(env.report(out), "G1c")
    assert r["status"] == "not_valid" and "threshold is unset" in r["says"]
    assert r["thresholds"]["agreement_kappa_min"]["note"] == "threshold unset: failure_modes.agreement_kappa_min"


def test_g1c_is_not_valid_when_kappa_is_undefined(env, tmp_path):
    def undefine(s):
        s["second_coder_agreement"]["levels"]["check"]["cohens_kappa"] = None
        s["second_coder_agreement"]["levels"]["check"]["kappa_note"] = "undefined: both coders used one category throughout"
    p, _ = summary_file(tmp_path, mutate=undefine)
    write_config(env.config, failure_modes={"agreement_kappa_min": 0.6})
    _, out = env.go(g1c_summary=p)
    r = rule(env.report(out), "G1c")
    assert r["status"] == "not_valid" and "undefined" in r["says"]


def test_g1c_from_a_version_1_summary_says_it_has_no_uncatchable_count(env, tmp_path):
    def old(s):
        s["summary_version"] = 1
        s.pop("uncatchable")
        s["pooled"].pop("all_wrong_runs_excluding_uncatchable")
    p, s = summary_file(tmp_path, mutate=old)
    write_config(env.config, failure_modes={"agreement_kappa_min": 0.0})
    _, out = env.go(g1c_summary=p)
    r = rule(env.report(out), "G1c")
    assert r["inputs"]["excluding_uncatchable"] is None and any("summary_version 1" in n for n in r["notes"])


@pytest.mark.parametrize("mutate,msg", [
    (lambda d: d.update(kind="other"), "not a G1c summary"),
    (lambda d: d.update(summary_version=99), "summary_version"),
    (lambda d: d.pop("headline"), "headline"),
    (lambda d: d["headline"].pop("order_full"), "order_full"),
])
def test_a_summary_that_is_not_a_g1c_summary_is_refused_and_nothing_is_written(env, tmp_path, mutate, msg):
    p, _ = summary_file(tmp_path, mutate=lambda s: mutate(s))
    out = tmp_path / "refused"
    with pytest.raises(RecordError, match=msg):
        env.go(out=out, g1c_summary=p)
    assert not out.exists()


def test_the_cli_takes_g1c_summary(env, tmp_path, capsys):
    from opspilot.eval.gate1_report import main
    p, _ = summary_file(tmp_path)
    out = tmp_path / "cli"
    code = main(["--sweep", str(env.sw.sweep), "--out", str(out), "--cases", str(env.sw.cases_csv), "--labels", str(env.sw.labels_csv),
                 "--config", str(env.config), "--store", str(env.store), "--agent-toml", str(env.agent_toml),
                 "--reserved-file", str(env.root / "no_reserved.json"), "--g1c-summary", str(p)])
    assert code == 0
    assert json.loads((out / "gate1_report.json").read_text())["provenance"]["g1c_summary"]["sha256"]


# ------------------------------------------------------------------ G1f, validity, stale notes

def test_g1f_budget_of_zero_is_read_and_the_planned_runs_stay_unset(env):
    write_config(env.config, gate1={"tau": 0.8, "delta_ac1_points": 5, "g1f_budget_usd": 0})
    _, out = env.go()
    r = rule(env.report(out), "G1f")
    assert r["status"] == "not_yet_computable"
    assert r["thresholds"]["budget_usd"] == {"key": "gate1.g1f_budget_usd", "value": 0, "note": None}
    assert r["thresholds"]["planned_case_runs"]["note"] == "threshold unset: gate1.g1f_planned_case_runs"
    assert not any("budget" in m and "unset" in m for m in r["missing"])


def test_the_committed_config_sets_the_g1f_budget_to_zero_and_leaves_the_plan_unset():
    from opspilot.eval.config import EvalConfig
    c = EvalConfig.load()
    assert c.get("gate1.g1f_budget_usd") == 0 and c.get("gate1.g1f_planned_case_runs") is None


def test_a_missing_judge_pass_is_an_info_row_not_a_failure(tmp_path):
    e = Env(tmp_path, with_judge=False)
    code, out = e.go()
    rep = e.report(out)
    row_ = next(c for c in rep["validity"]["checks"] if c["id"] == "judge_pass")
    assert row_["status"] == "info" and "G1e cannot be computed" in row_["detail"]
    assert code == 0 and rep["valid_for_decisions"] is True


def test_with_a_judge_pass_there_is_no_judge_row(env):
    _, out = env.go()
    assert not any(c["id"] == "judge_pass" for c in env.report(out)["validity"]["checks"])


def test_stale_notes_are_replaced(env):
    _, out = env.go()
    rep = env.report(out)
    assert not any("[TBD: team]" in n and "pilot model" in n for n in rule(rep, "G1a")["notes"])
    assert any("D9 (b)" in n for n in rule(rep, "G1a")["notes"])
    assert any("D13 (c)" in n and "top model alone" in n for n in rule(rep, "G1d")["notes"])
    assert not any("is [TBD: team]" in n and "behaviour" in n for n in rule(rep, "G1d")["notes"])
    assert any("single-pass verifier (D12)" in n for n in rule(rep, "G1e")["notes"])


# ------------------------------------------------------------------ non-submitted runs

@pytest.mark.parametrize("errors,expected", [
    (["claims/1/path: ['a'] is too short"], {"path too short"}),
    (["claims/1/path: [] should be non-empty"], {"path too short"}),
    (["claim c1: propagation_path claims need a path"], {"path too short"}),
    (["claims/0 is missing the required field 'signal' (what was observed). Add it and submit again."], {"missing signal"}),
    (["claims/2: 'signal' is a required property"], {"missing signal"}),
    (["claims/0: Additional properties are not allowed ('x' was unexpected)"], {"extra fields"}),
    (["ranked_candidates must be ordered by confidence, highest first"], {"other"}),
    (["submission must be a JSON object", "claims/1/path: ['a'] is too short"], {"other", "path too short"}),
    ([], {"other"}), (None, {"other"}),
])
def test_invalid_submission_reasons(errors, expected):
    assert invalid_reasons(errors) == expected


def test_the_report_tallies_invalid_submission_reasons_and_splits_api_error(tmp_path):
    env = Env(tmp_path, with_judge=False)                           # a judge run needs a submitted diagnosis
    def edit(model, case, **fields):
        path = env.sw.sweep / model / f"{case}.json"
        d = json.loads(path.read_text())
        d.update(fields)
        path.write_text(json.dumps(d))
    edit("m1", "c1", status="invalid_submission", diagnosis=None,
         validation_errors=["claims/1/path: ['a'] is too short", "claims/0: Additional properties are not allowed ('x' was unexpected)"])
    edit("m1", "c2", status="invalid_submission", diagnosis=None, validation_errors=["claims/0 is missing the required field 'signal'"])
    edit("m1", "c3", status="api_error", diagnosis=None, error="ContextLimitError: the context window is full")
    edit("m2", "c1", status="api_error", diagnosis=None, error="ReadTimeout: timed out")
    edit("m2", "c2", status="api_error", diagnosis=None, error=None)
    _, out = env.go()
    rep = env.report(out)
    by = {m["model_key"]: m for m in rep["metrics"]["non_submitted"]}
    assert by["m1"]["invalid_submission"] == 2
    assert by["m1"]["invalid_reasons"] == {"path too short": 1, "missing signal": 1, "extra fields": 1, "other": 0}
    assert (by["m1"]["api_error"], by["m1"]["api_error_context_limit"], by["m1"]["api_error_other"]) == (1, 1, 0)
    assert (by["m2"]["api_error"], by["m2"]["api_error_context_limit"], by["m2"]["api_error_other"]) == (2, 0, 2)
    assert by["m2"]["invalid_submission"] == 0
    md = (out / "gate1_report.md").read_text()
    assert "### Why runs did not submit" in md and "context limit" in md and "path too short" in md


def test_no_breakdown_tables_when_every_run_submitted_or_refused(env):
    _, out = env.go()
    assert "Why runs did not submit" not in (out / "gate1_report.md").read_text()
