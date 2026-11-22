"""Gate 1 report, Stage 3: rules, rendering and the CLI, end to end on the synthetic sweep
(tests/gate1_helpers.py). Every expected number is worked out by hand in the comments."""
import hashlib
import json

import pytest

from .gate1_helpers import CASES, make_store, make_sweep, write_agent_toml, write_config, write_observed_services, write_verdicts
from opspilot.ingest import config as ingest_config
from opspilot.ingest.config import SCHEMA_VERSION
from opspilot.eval import io
from opspilot.eval.errors import RecordError, ReservedFileError, SealedAccessError
from opspilot.eval.gate1.inputs import SweepLayoutError
from opspilot.eval.gate1_report import OUT_FILES, main, run_report
from opspilot.eval.guards import SealedPaths

A = pytest.approx
NOW = "2026-01-01T00:00:00+00:00"


@pytest.fixture(autouse=True)
def dev(monkeypatch, tmp_path):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset(CASES) | {"r1", "r2"})   # r1, r2: reserved dev cases
    # the store's valid_services view (v1.3.0) reads fixture metadata, never docs/data/observed_services.json
    monkeypatch.setattr(ingest_config, "OBSERVED_SERVICES", write_observed_services(tmp_path / "observed_services.json"))


class Env:
    def __init__(self, root, **sweep_kw):
        self.root = root
        self.sw = make_sweep(root, **sweep_kw)
        self.store = make_store(root)
        self.agent_toml = write_agent_toml(root / "agent.toml", signed_off=True, date="2026-01-02")
        self.config = write_config(root / "eval.toml")
        self.n = 0

    def go(self, out=None, **kw):
        out = out or self.root / f"out{self.n}"
        self.n += 1
        args = dict(sweep=self.sw.sweep, out=out, cases_file=self.sw.cases_csv, labels_file=self.sw.labels_csv,
                    config_path=self.config, store=self.store, agent_toml=self.agent_toml,
                    sealed=SealedPaths(self.root), commit="test-commit", now=NOW,
                    reserved_file=getattr(self, "reserved", self.root / "no_reserved.json"))
        args.update(kw)
        code = run_report(**args)
        return code, out

    def report(self, out):
        return json.loads((out / "gate1_report.json").read_text())


def rule(rep, name):
    return next(r for r in rep["rules"] if r["rule"] == name)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ---------------------------------------------------------------- the report without any optional input

def test_report_on_a_valid_sweep_writes_three_files_and_computes_what_it_can(env):
    code, out = env.go()
    assert code == 0 and sorted(p.name for p in out.iterdir()) == sorted(OUT_FILES)
    rep = env.report(out)
    assert rep["valid_for_decisions"] is True
    # G1d: AC@1 m1 3/6, m2 4/6; delta 5 points: m1 is not within 5 points of m2, so no second model
    g1d = rule(rep, "G1d")
    assert g1d["status"] == "applies" and g1d["inputs"]["top"] == "m2" and g1d["inputs"]["second"] is None
    assert g1d["inputs"]["ac1"] == {"m1": A(.5), "m2": A(4 / 6)} and g1d["inputs"]["within_delta"] == []
    assert any("No other model is within delta" in n for n in g1d["notes"])
    assert rep["main_study_models"] == {"top": "m2", "second": None, "status": "applies"}
    # G1b: the best model is the G1d top model m2: 1 wrong-but-confident of 6 submitted = .1667, not below 10%
    g1b = rule(rep, "G1b")
    assert g1b["status"] == "does_not_hold" and g1b["inputs"]["best_model"] == "m2"
    assert g1b["inputs"]["rate_over_submitted"] == A(1 / 6) and g1b["inputs"]["rate_over_n"] == A(1 / 6)
    assert g1b["thresholds"]["rate_threshold"] == {"key": "gate1.g1b_rate_threshold", "value": 0.1, "note": None}
    # rules that need inputs that were not given say what is missing
    g1a = rule(rep, "G1a")
    assert g1a["status"] == "not_yet_computable" and any("pilot" in m for m in g1a["missing"])
    assert rule(rep, "G1c")["status"] == "not_yet_computable" and any("--g1c-summary" in m for m in rule(rep, "G1c")["missing"])
    g1f = rule(rep, "G1f")
    assert g1f["status"] == "not_yet_computable"
    assert g1f["thresholds"]["budget_usd"]["note"] == "threshold unset: gate1.g1f_budget_usd"
    g1e = rule(rep, "G1e")
    assert g1e["status"] == "not_yet_computable" and any("--sweep-verdicts" in m for m in g1e["missing"])
    # the lead question is provisional because G1a has not run
    lead = rep["lead_question"]
    assert lead["provisional"] is True and "G1a has not run" in lead["reason"]
    # the precedence order of the rules
    assert [r["rule"] for r in rep["rules"]] == ["Tier 0/1", "G1a", "G1b", "G1d", "G1f", "G1c", "G1e"]


def test_markdown_and_decision_record_use_the_rules_give_wording(env):
    _, out = env.go()
    md = (out / "gate1_report.md").read_text()
    for h in ("# Gate 1 report", "## 1. Validity", "## 2. Per-model results", "### G1a:", "### G1b:", "### G1d:",
              "### G1f:", "### G1c:", "### G1e:", "## 4. Lead research question", "## 5. Reserved cases"):
        assert h in md, h
    assert "(PROVISIONAL)" in md and "threshold unset: gate1.g1f_budget_usd" in md and "NOT VALID" not in md
    assert "| m2 | 6 | 6 | 1.000 | 0.667 [" in md                         # AC@1 with its interval
    rec = (out / "gate1_decision_record.draft.md").read_text()
    assert "The rules give: top model m2, no second model" in rec and "[PENDING]" in rec and "[EDIT" in rec
    assert "(PROVISIONAL)" in rec and "## 1. Main-study models (G1d)" in rec and "NOT VALID" not in rec
    assert "gate1.tau = 0.8" in rec and "bootstrap.seed = 1" in rec


def test_json_has_provenance_and_round_trips(env):
    _, out = env.go()
    text = (out / "gate1_report.json").read_text()
    rep = json.loads(text)
    from opspilot.eval.gate1.render import dumps_json
    assert dumps_json(rep) == text                                    # a stable round trip
    prov = rep["provenance"]
    assert prov["git_commit"] == "test-commit" and prov["store_schema_version"] == SCHEMA_VERSION
    assert prov["store_cases_schema_versions"] == [SCHEMA_VERSION]       # from the store actually opened
    assert prov["config"]["gate1"]["tau"] == 0.8 and prov["config"]["bootstrap"]["seed"] == 1
    assert prov["manifest"]["kind"] == "agent_sweep" and prov["n_cases"] == 6 and prov["models"] == ["m1", "m2"]
    hashes = prov["input_files"]
    want = hashlib.sha256((env.sw.sweep / "m1" / "c1.json").read_bytes()).hexdigest()
    assert hashes["sweep/m1/c1.json"] == want
    assert {"cases", "labels", "sweep/manifest.json", "sweep/cost_log.jsonl", "judge/cost_log.jsonl",
            "config/eval.toml"} <= set(hashes)
    assert rep["generated_at"] == NOW
    m1 = next(m for m in rep["metrics"]["models"] if m["model_key"] == "m1")
    assert m1["ac1"]["point"] == A(.5) and m1["cost"]["spend"]["main_usd"] == A(.55) and m1["cost"]["spend"]["total_usd"] == A(.55)
    assert m1["judges"]["j1"]["aurc"]["point"] == A(.16)                # as in the Stage 2 hand check


def test_rerun_gives_identical_output_except_generated_at(env):
    _, a = env.go(now="2026-01-01T00:00:00+00:00")
    _, b = env.go(now="2027-02-02T12:00:00+00:00")
    for name in ("gate1_report.md", "gate1_decision_record.draft.md"):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name
    ja, jb = env.report(a), env.report(b)
    assert ja.pop("generated_at") != jb.pop("generated_at") and ja == jb


# ---------------------------------------------------------------- not valid for decisions

def test_a_failed_validity_check_is_stated_everywhere_and_the_rest_still_computed(env):
    log = env.sw.sweep / "cost_log.jsonl"
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    lines[0]["price_missing"], lines[0]["cost_usd"] = True, None
    log.write_text("".join(json.dumps(x) + "\n" for x in lines))
    code, out = env.go()
    assert code == 1                                                   # written, but not valid
    md = (out / "gate1_report.md").read_text()
    assert md.startswith("# Gate 1 report\n\n> **NOT VALID FOR DECISIONS.**") and "Unpriced calls = 0" in md
    assert "### G1d: Main-study models" in md and "**[NOT VALID FOR DECISIONS]**" in md
    rep = env.report(out)
    assert rep["valid_for_decisions"] is False and rule(rep, "G1d")["tainted"] is True
    assert rule(rep, "G1b")["tainted"] is False                          # G1b does not use the cost log
    m2 = next(m for m in rep["metrics"]["models"] if m["model_key"] == "m2")
    assert m2["ac1"]["point"] == A(4 / 6)                                # accuracy is still computed
    assert "NOT VALID FOR DECISIONS" in (out / "gate1_decision_record.draft.md").read_text()


def test_a_missing_repeat1_run_makes_the_report_not_valid_and_time_per_case_not_computable(env):
    """D9 (e), settled at Pavani's question (2026-11-18): not 0, not dropped; the sweep must be rerun first."""
    gone = sorted(p for p in (env.sw.sweep / "m2").glob("*.json"))[0]
    gone.unlink()
    for j in (env.sw.sweep / "judge").rglob(f"*-{gone.stem}-m2-*.json"):     # judge records of the removed run
        j.unlink()
    code, out = env.go()
    rep = env.report(out)
    assert code == 1 and rep["valid_for_decisions"] is False
    m2 = next(m for m in rep["metrics"]["models"] if m["model_key"] == "m2")
    assert m2["cost"]["time_per_case"]["point"] is None


# ---------------------------------------------------------------- G1a with the pilot, and "persists"

def pilot_files(env, both_agree: bool, name="pilot"):
    """Pilot verdict records for m2's six diagnoses. both_agree=False: the arms differ on c5 and c6."""
    spec = {"c1": {"opspilot": ("accept", 3), "baro_filter": ("accept", 1)},
            "c2": {"opspilot": ("reject", 0), "baro_filter": ("reject", 0)},
            "c3": {"opspilot": ("accept", 3), "baro_filter": ("accept", 1)},
            "c4": {"opspilot": ("accept", 2), "baro_filter": ("accept", 1)},
            "c5": {"opspilot": ("accept", 3), "baro_filter": ("accept", 1) if both_agree else ("reject", 0)},
            "c6": {"opspilot": ("reject", 0), "baro_filter": ("reject", 0) if both_agree else ("accept", 1)}}
    folder = env.root / f"{name}_verdicts"
    runs = {c: env.sw.runs["m2", c] for c in CASES}
    write_verdicts(folder, runs, spec)
    if name == "pilot":      # the pilot list is a JSON array, hash-checked against [pilot] sha256 in the config (D6)
        cases = env.root / "pilot_cases.json"
        cases.write_text(json.dumps(list(CASES)))
        res = env.root / "reserved.json"
        res.write_text(json.dumps(["r1", "r2"]))
        env.reserved = res
        env.config = write_config(env.root / "eval.toml",
                                  pilot={"sha256": hashlib.sha256(cases.read_bytes()).hexdigest()},
                                  reserved={"sha256": hashlib.sha256(res.read_bytes()).hexdigest()})
        return folder, cases
    cases = env.root / f"{name}_cases.csv"
    cases.write_text("case_id\n" + "".join(f"{c}\n" for c in CASES))
    return folder, cases


def test_g1a_does_not_hold_so_g1b_decides_and_the_lead_is_not_provisional(env):
    folder, cases = pilot_files(env, both_agree=False)
    code, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")
    rep = env.report(out)
    g1a = rule(rep, "G1a")
    # both accept on c1, c3, c4 (3); both not accept on c2 (1); OpsPilot only on c5; the filter only on c6.
    # Agreement 4 of 6 submitted = .667, below 90%.
    ins = g1a["inputs"]
    assert g1a["status"] == "does_not_hold" and (ins["n_submitted"], ins["n_not_submitted"], ins["n_agree"]) == (6, 0, 4)
    assert (ins["n_both_accept"], ins["n_both_not_accept"], ins["n_opspilot_only"], ins["n_filter_only"]) == (3, 1, 1, 1)
    assert ins["rate"] == A(4 / 6) and g1a["thresholds"]["agreement_threshold"]["value"] == 0.9
    assert ins["persists"]["status"] == "not_applicable"
    # G1b (m2, rate 1/6, threshold 10%) does not hold either, so the rules change nothing: not provisional
    lead = rep["lead_question"]
    assert lead["provisional"] is False and lead["value"] == "no change from the rules"
    assert "pilot_size" in {c["id"] for c in rep["validity"]["checks"]}


def test_g1a_holds_but_persisting_is_not_yet_measured_so_the_lead_is_provisional(env):
    folder, cases = pilot_files(env, both_agree=True)
    _, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")
    rep = env.report(out)
    g1a = rule(rep, "G1a")
    assert g1a["status"] == "holds" and g1a["inputs"]["rate"] == 1.0 and "strengthen checks 4, 5 and 7" in g1a["says"]
    assert g1a["inputs"]["persists"]["status"] == "not_yet_computable" and any("re-measurement set" in m for m in g1a["missing"])
    lead = rep["lead_question"]
    assert lead["provisional"] is True and "'persists' has not been measured" in lead["reason"]
    assert (out / "gate1_report.md").read_text().count("(PROVISIONAL)") >= 1


def test_g1a_persists_gives_alternative_a(env):
    folder, cases = pilot_files(env, both_agree=True)
    rfolder, rcases = pilot_files(env, both_agree=True, name="remeasure")
    _, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2", remeasure_verdicts=rfolder,
                    remeasure_cases=rcases)
    rep = env.report(out)
    g1a = rule(rep, "G1a")
    assert g1a["inputs"]["persists"] == {"status": "holds", "rate": 1.0} and g1a["inputs"]["remeasure"]["n_cases"] == 6
    assert rep["lead_question"] == {"value": "Alternative A (the check-ablation study)", "provisional": False,
                                    "reason": rep["lead_question"]["reason"]}
    assert "G1b does not change the lead" in rep["lead_question"]["reason"]


def test_pilot_verdicts_that_do_not_cover_the_pilot_make_g1a_not_computable(env):
    folder, cases = pilot_files(env, both_agree=True)
    (folder / "opspilot.c6.json").unlink()
    _, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")
    g1a = rule(env.report(out), "G1a")
    assert g1a["status"] == "not_yet_computable" and "do not cover the pilot" in g1a["missing"][0]
    assert env.report(out)["lead_question"]["provisional"] is True


def test_the_pilot_model_must_be_named_and_a_sweep_model(env):
    folder, cases = pilot_files(env, both_agree=True)
    with pytest.raises(SweepLayoutError, match="needs --pilot-model"):
        env.go(pilot_verdicts=folder)
    with pytest.raises(SweepLayoutError, match="not a model of this sweep"):
        env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m9")
    with pytest.raises(SweepLayoutError, match="needs --remeasure-cases"):
        env.go(remeasure_verdicts=folder)


# ---------------------------------------------------------------- G1e, c_ops and the reserved cases

def sweep_verdicts(env):
    spec = {c: {"opspilot": v} for c, v in {"c1": ("accept", 3), "c2": ("reject", 0), "c3": ("accept", 3),
                                            "c4": ("accept", 2), "c5": ("accept", 3), "c6": ("reject", 0)}.items()}
    folder = env.root / "sweep_verdicts"
    write_verdicts(folder, {c: env.sw.runs["m2", c] for c in CASES}, spec)
    return folder


def test_g1e_and_matched_precision_at_c_ops_with_sweep_verdicts(env):
    _, out = env.go(sweep_verdicts=sweep_verdicts(env))
    rep = env.report(out)
    m2 = next(m for m in rep["metrics"]["models"] if m["model_key"] == "m2")
    # OpsPilot accepts c1, c3, c4, c5 (all right): coverage 4/6 = c_ops, precision 1.0
    ops = m2["verifiers"]["opspilot"]
    assert ops["coverage"]["point"] == A(4 / 6) and ops["accepted_precision"]["point"] == 1.0
    assert ops["matched_precision_c_ops"]["point"] == 1.0 and ops["matched_coverage_c_ops"]["point"] == A(4 / 6)
    # the judge's accepts tie at coverage 4/6, all right: matched precision 1.0, so the gap is 0
    j = m2["judges"]["j1"]
    assert j["matched_precision_c_ops"]["point"] == 1.0 and j["gap_vs_opspilot_c_ops"]["point"] == A(0.0)
    g1e = rule(rep, "G1e")
    assert g1e["status"] == "applies" and "continue either way" in g1e["says"]
    (cmp_,) = g1e["inputs"]["comparisons"]
    assert (cmp_["model"], cmp_["judge"], cmp_["gap_points"], cmp_["matches"]) == ("m2", "j1", A(0.0), True)
    assert g1e["thresholds"]["margin_points"]["value"] == 5
    # m1 has no verdict records: only m2 is compared
    assert "m1" not in {m for m, v in [(x["model_key"], x["verifiers"]) for x in rep["metrics"]["models"]] if v}


def test_g1e_not_computable_when_the_verdict_records_do_not_cover_the_sweep(env):
    folder = sweep_verdicts(env)
    (folder / "opspilot.c6.json").unlink()
    code, out = env.go(sweep_verdicts=folder)
    rep = env.report(out)
    assert code == 1                                                     # the incomplete verdicts are a failed check
    g1e = rule(rep, "G1e")
    assert g1e["status"] == "not_yet_computable" and g1e["tainted"] is True
    assert any("verdicts_complete" in c["id"] and c["status"] == "fail" for c in rep["validity"]["checks"])


def test_reserved_cases_are_included_and_the_report_says_so(env):
    reserved = env.root / "reserved.json"
    reserved.write_text(json.dumps(["c2", "c3"]))
    sha = hashlib.sha256(reserved.read_bytes()).hexdigest()
    write_config(env.config, reserved={"sha256": sha})
    _, out = env.go(reserved_file=reserved)
    rep = env.report(out)
    assert rep["reserved"] == {"available": True, "reason": None, "n_ids": 2, "in_sweep": ["c2", "c3"]}
    note = next(n for n in rule(rep, "G1e")["notes"] if n.startswith("Reserved cases"))
    assert "2 of the 6 sweep cases are in the reserved groups" in note and "INCLUDED" in note and "D6" in note and "D12" in note
    assert "2 of the 6 sweep cases are in the reserved groups" in (out / "gate1_report.md").read_text()
    # the draft decision record carries the statement too
    assert "Reserved cases in G1e: Reserved cases (D6, extended to G1e by D12)" in (out / "gate1_decision_record.draft.md").read_text()


def test_without_the_reserved_file_the_report_says_it_cannot_tell(env):
    _, out = env.go()
    rep = env.report(out)
    assert rep["reserved"]["available"] is False
    note = next(n for n in rule(rep, "G1e")["notes"] if n.startswith("Reserved cases"))
    assert "not available" in note and "All sweep cases are used" in note


# ---------------------------------------------------------------- rule details

def test_thresholds_read_from_config_and_unset_ones_are_named(env):
    write_config(env.config, gate1={"tau": 0.8, "delta_ac1_points": 30, "g1a_agreement_threshold": 0.9})
    _, out = env.go()
    rep = env.report(out)
    # delta 30 points: m1 (AC@1 .5) is within 30 points of m2 (.667): second model m1, the only candidate
    g1d = rule(rep, "G1d")
    assert g1d["inputs"]["within_delta"] == ["m1"] and g1d["inputs"]["second"] == "m1"
    assert "second model m1" in g1d["says"]
    g1b = rule(rep, "G1b")
    assert g1b["status"] == "not_yet_computable" and g1b["thresholds"]["rate_threshold"]["note"] == \
        "threshold unset: gate1.g1b_rate_threshold"


def test_g1f_computes_a_projection_when_budget_and_plan_are_set(env):
    write_config(env.config, gate1={"tau": 0.8, "delta_ac1_points": 5, "g1f_budget_usd": 1.0, "g1f_planned_case_runs": 100})
    _, out = env.go()
    g1f = rule(env.report(out), "G1f")
    # G1d cost per case: m1 .55/6, m2 .02; times 100 case runs: 9.17 and 2.00, both above the 1.0 budget
    assert g1f["inputs"]["projection_usd"] == {"m1": A(100 * .55 / 6), "m2": A(2.0)}
    assert g1f["status"] == "holds" and "drop to two models" in g1f["says"]


# ---------------------------------------------------------------- refusals and the CLI

def test_sealed_output_and_inputs_are_refused_before_anything_is_written(env):
    sealed_out = env.root / "splits" / "test_report"
    with pytest.raises(SealedAccessError):
        env.go(out=sealed_out)
    assert not sealed_out.exists()
    with pytest.raises(SealedAccessError):
        env.go(sweep=env.root / "data" / "sealed" / "sweep")
    (env.root / "splits" / "test_cases.csv").write_text("case_id\nc1\n")
    with pytest.raises(SealedAccessError):
        env.go(cases_file=env.root / "splits" / "test_cases.csv")


def test_the_cli_writes_the_files_and_returns_the_exit_codes(env, capsys):
    argv = ["--sweep", str(env.sw.sweep), "--out", str(env.root / "cli_out"), "--cases", str(env.sw.cases_csv),
            "--labels", str(env.sw.labels_csv), "--config", str(env.config), "--store", str(env.store),
            "--agent-toml", str(env.agent_toml), "--reserved-file", str(env.root / "none.json")]
    assert main(argv) == 0
    assert sorted(p.name for p in (env.root / "cli_out").iterdir()) == sorted(OUT_FILES)
    assert "wrote gate1_report.md" in capsys.readouterr().out
    # a refusal returns 2 and writes nothing
    bad = list(argv)
    bad[bad.index("--out") + 1] = str(env.root / "splits" / "test_x")
    (env.root / "splits").mkdir(exist_ok=True)
    assert main(["--sweep", str(env.sw.sweep), "--out", str(__import__("opspilot.eval.guards", fromlist=["x"]).PROJECT_ROOT / "splits" / "test_x"),
                 "--cases", str(env.sw.cases_csv), "--labels", str(env.sw.labels_csv), "--config", str(env.config),
                 "--store", str(env.store)]) == 2
    assert "REFUSED: SealedAccessError" in capsys.readouterr().err


# ---------------------------------------------------------------- sign-off: proposals are not decisions (Adhi's point 2)

DECIDED = {"holds", "does_not_hold", "applies"}


@pytest.mark.parametrize("signed, date", [(False, ""), (True, "PENDING")])
def test_without_a_dated_sign_off_the_report_is_not_valid_and_rules_are_proposals(env, signed, date):
    folder = sweep_verdicts(env)
    toml = write_agent_toml(env.root / "unsigned.toml", signed_off=signed, date=date)
    code, out = env.go(agent_toml=toml, sweep_verdicts=folder)
    rep = env.report(out)
    assert code == 1 and rep["valid_for_decisions"] is False
    assert any(c["id"] == "sign_off" and c["status"] == "fail" for c in rep["validity"]["checks"])
    by = {r["rule"]: r for r in rep["rules"]}
    assert by["Tier 0/1"]["status"] == "does_not_hold" and "NOT VALID FOR DECISIONS" in by["Tier 0/1"]["says"]
    # every rule that used a proposal value says "proposal", with the would-be outcome kept apart
    assert by["G1d"]["status"] == "proposal" and by["G1d"]["proposal_outcome"] == "applies"
    assert by["G1b"]["status"] == "proposal" and by["G1b"]["proposal_outcome"] in DECIDED
    assert by["G1e"]["status"] == "proposal" and by["G1e"]["proposal_outcome"] == "applies"
    assert all(by[k]["tainted"] for k in ("G1b", "G1d", "G1e"))
    assert all(r["status"] not in DECIDED for r in rep["rules"] if r["rule"] != "Tier 0/1")
    assert rep["main_study_models"]["status"] == "proposal" and rep["lead_question"]["provisional"] is True
    assert "proposal, not a decision" in rep["lead_question"]["reason"]
    md = (out / "gate1_report.md").read_text()
    assert md.startswith("# Gate 1 report\n\n> **NOT VALID FOR DECISIONS.**") and "Gate 1 sign-off" in md
    assert "**proposal**" in md and "PROPOSAL, not a decision" in md and "**applies**" not in md


def test_a_dated_sign_off_leaves_the_rules_as_computed(env):
    code, out = env.go(sweep_verdicts=sweep_verdicts(env))
    rep = env.report(out)
    assert code == 0 and rep["valid_for_decisions"] is True
    by = {r["rule"]: r for r in rep["rules"]}
    assert by["G1d"]["status"] == "applies" and by["G1e"]["status"] == "applies"
    assert all(r["proposal_outcome"] is None for r in rep["rules"])


def test_a_rule_with_no_proposal_value_behind_it_is_not_relabelled(env):
    toml = write_agent_toml(env.root / "unsigned.toml")
    _, out = env.go(agent_toml=toml)                       # no verdicts: G1e needs them, G1c needs the coding scheme
    by = {r["rule"]: r for r in env.report(out)["rules"]}
    assert by["G1c"]["status"] == "not_yet_computable" and by["G1e"]["status"] == "not_yet_computable"


# ---------------------------------------------------------------- an unfrozen roster (Adhi's point 3)

def test_an_unfrozen_roster_makes_g1d_and_g1b_not_yet_computable(tmp_path):
    env = Env(tmp_path, roster_frozen=False)
    code, out = env.go()
    rep = env.report(out)
    by = {r["rule"]: r for r in rep["rules"]}
    g1d, g1b = by["G1d"], by["G1b"]
    assert code == 0 and g1d["status"] == "not_yet_computable" and "roster is not frozen" in g1d["says"]
    assert any("frozen roster" in m for m in g1d["missing"])
    # the would-be models are candidates only; nothing downstream may use them
    assert g1d["inputs"]["top"] is None and g1d["inputs"]["second"] is None
    assert g1d["inputs"]["candidate_top"] == "m2"
    assert g1b["status"] == "not_yet_computable" and any("frozen roster" in m for m in g1b["missing"])
    assert rep["main_study_models"] == {"top": None, "second": None, "status": "not_yet_computable"}
    md = (out / "gate1_report.md").read_text()
    assert "### G1d: Main-study models (top model + fastest model within delta): **not_yet_computable**" in md
    assert "### G1b: Wrong-but-confident rate of the best model: **not_yet_computable**" in md


def test_a_frozen_roster_still_gives_the_g1d_models(env):
    by = {r["rule"]: r for r in env.report(env.go()[1])["rules"]}
    assert by["G1d"]["status"] == "applies" and by["G1d"]["inputs"]["top"] == "m2"
    assert by["G1b"]["status"] in ("holds", "does_not_hold")


# ---------------------------------------------------------------- the pilot list: JSON, hash-checked, fail closed

def test_the_pilot_list_is_read_through_the_hash_checked_loader(env):
    folder, cases = pilot_files(env, both_agree=True)
    cases.write_text(json.dumps(list(CASES)[:-1]))          # changed after its hash was recorded in the config
    with pytest.raises(ReservedFileError, match="changed after it was recorded"):
        env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")


def test_a_csv_is_not_accepted_as_the_pilot_list(env):
    folder, _ = pilot_files(env, both_agree=True)
    csv_list = env.root / "pilot.csv"
    csv_list.write_text("case_id\n" + "".join(f"{c}\n" for c in CASES))
    with pytest.raises(ReservedFileError):                  # its hash is not [pilot] sha256
        env.go(pilot_verdicts=folder, pilot_cases=csv_list, pilot_model="m2")


def test_the_pilot_list_defaults_to_splits_pilot_cases_json(env, monkeypatch):
    from opspilot.eval import gate1_report
    folder, cases = pilot_files(env, both_agree=True)
    monkeypatch.setattr(gate1_report, "PILOT_FILE", cases)
    code, out = env.go(pilot_verdicts=folder, pilot_model="m2")          # no pilot_cases given
    rep = env.report(out)
    assert code == 0 and rule(rep, "G1a")["inputs"]["pilot_cases"] == 6
    assert any(k.startswith("pilot/cases") for k in rep["provenance"]["input_files"])


def test_a_missing_pilot_file_fails_closed(env, monkeypatch):
    from opspilot.eval import gate1_report
    folder, _ = pilot_files(env, both_agree=True)
    monkeypatch.setattr(gate1_report, "PILOT_FILE", env.root / "nope.json")
    with pytest.raises(ReservedFileError, match="fail closed"):
        env.go(pilot_verdicts=folder, pilot_model="m2")


def test_the_g1a_set_keeps_only_the_pilot_models_verdicts(env):
    """A pilot folder holding another model's verdict records must not raise JoinError (Rohit's #30 note)."""
    folder, cases = pilot_files(env, both_agree=True)
    m1 = {c: r for (m, c), r in env.sw.runs.items() if m == "m1" and r.data["status"] == "submitted"}
    spec = {c: {"opspilot": ("reject", 0), "baro_filter": ("accept", 1)} for c in m1}   # would change G1a if counted
    write_verdicts(folder / "m1", m1, spec)
    code, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")
    ins = rule(env.report(out), "G1a")["inputs"]
    assert code == 0 and (ins["n_submitted"], ins["n_agree"], ins["rate"]) == (6, 6, 1.0)


def test_a_folder_that_is_not_verdict_records_is_refused_cleanly(env):
    folder, cases = pilot_files(env, both_agree=True)
    from .gate1_helpers import _write
    _write(folder / "stray.json", {"record_type": "agent_run", "model_key": "m2"})
    with pytest.raises(RecordError, match="no case_id"):
        env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")


# ---------------------------------------------------------------- Rohit's non-blocking points on #24

def test_pilot_cases_with_no_stored_run_are_reported_apart_from_not_submitted(env):
    """m1 has no stored run for c6 (missing) and one stored run that did not submit; m1 is the pilot model."""
    folder, cases = pilot_files(env, both_agree=True)
    import shutil
    shutil.rmtree(folder)
    m1 = env.sw.runs
    missing = [c for c in CASES if ("m1", c) not in m1]
    not_sub = [c for (m, c), r in m1.items() if m == "m1" and r.data["status"] != "submitted"]
    sub = {c: r for (m, c), r in m1.items() if m == "m1" and r.data["status"] == "submitted"}
    write_verdicts(folder, sub, {c: {"opspilot": ("accept", 3), "baro_filter": ("accept", 1)} for c in sub})
    # remove one m1 agent record: that case has no stored run at all
    gone = sorted(sub)[0]
    (env.sw.sweep / "m1" / f"{gone}.json").unlink()
    for j in (env.sw.sweep / "judge").rglob(f"*-{gone}-m1-*.json"):      # the judge record of the removed run
        j.unlink()
    for f in folder.glob(f"*.{gone}.json"):
        f.unlink()
    _, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m1")
    ins = rule(env.report(out), "G1a")["inputs"]
    assert ins["n_no_stored_run"] == len(missing) + 1
    assert ins["n_not_submitted"] == len(not_sub) and ins["n_submitted"] == len(sub) - 1
    assert ins["n_submitted"] + ins["n_not_submitted"] + ins["n_no_stored_run"] == 6


def test_the_pilot_config_hash_is_reported(env):
    folder, cases = pilot_files(env, both_agree=True)
    _, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")
    h = rule(env.report(out), "G1a")["inputs"]["verifier_config_sha256"]
    assert isinstance(h, str) and len(h) == 64
    assert h in (out / "gate1_report.md").read_text()


def test_mixed_config_hashes_within_the_pilot_set_are_refused(env):
    from opspilot.eval.errors import MixedVersionError
    folder, cases = pilot_files(env, both_agree=True)
    f = folder / "opspilot.c1.json"
    d = json.loads(f.read_text())
    d["versions"]["verifier_config_sha256"] = "0" * 64
    f.write_text(json.dumps(d))
    with pytest.raises(MixedVersionError, match="more than one verifier_config_sha256"):
        env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")


def test_a_pilot_case_in_a_reserved_group_is_refused_with_exit_2(env, capsys):
    folder, cases = pilot_files(env, both_agree=True)
    env.reserved.write_text(json.dumps(["r1", "c3"]))
    env.config = write_config(env.root / "eval.toml",
                              pilot={"sha256": hashlib.sha256(cases.read_bytes()).hexdigest()},
                              reserved={"sha256": hashlib.sha256(env.reserved.read_bytes()).hexdigest()})
    from opspilot.eval.errors import JoinError
    with pytest.raises(JoinError, match="reserved group"):
        env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2")
    code = main(["--sweep", str(env.sw.sweep), "--out", str(env.root / "cli_out"), "--cases", str(env.sw.cases_csv),
                 "--labels", str(env.sw.labels_csv), "--config", str(env.config), "--store", str(env.store),
                 "--agent-toml", str(env.agent_toml), "--reserved-file", str(env.reserved),
                 "--pilot-verdicts", str(folder), "--pilot-cases", str(cases), "--pilot-model", "m2"])
    assert code == 2 and "reserved group" in capsys.readouterr().err


def test_an_unavailable_reserved_file_also_refuses_the_pilot(env):
    folder, cases = pilot_files(env, both_agree=True)
    with pytest.raises(ReservedFileError):
        env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2", reserved_file=env.root / "gone.json")


# ---------------------------------------------------------------- sensitivity view: flagged runs excluded (synthetic flags)

def flags_file(env, sets, name="flags.json"):
    p = env.root / name
    p.write_text(json.dumps({"sets": {k: [{"case_id": c, "model_key": m} for c, m in v] for k, v in sets.items()}}))
    return p


TWO_SETS = {"clear_flag_only": [("c2", "m2")], "all_flagged": [("c2", "m2"), ("c1", "m1")]}


def test_without_the_option_the_report_has_no_sensitivity_section(env):
    _, out = env.go()
    rep = env.report(out)
    assert rep["sensitivity"] is None and rep["provenance"]["flagged_runs"] is None
    assert "Sensitivity" not in (out / "gate1_report.md").read_text()


def test_sensitivity_shows_main_and_each_set_side_by_side_and_main_decides(env):
    _, main_out = env.go()
    flags = flags_file(env, TWO_SETS)
    code, out = env.go(flagged_runs=flags)
    rep = env.report(out)
    assert code == 0 and rep["valid_for_decisions"] is True          # excluded runs are not missing runs
    main = env.report(main_out)
    assert rep["rules"] == main["rules"] and rep["metrics"] == main["metrics"]      # the main analysis is untouched
    s = rep["sensitivity"]
    assert s["main_analysis_decides"] is True and s["any_difference"] is True
    assert [x["name"] for x in s["sets"]] == ["all_flagged", "clear_flag_only"]
    # m2/c2 is m2's one wrong-but-confident run: without it G1b's rate is 0/5, below 10%
    by = {x["name"]: {c["rule"]: c for c in x["comparison"]} for x in s["sets"]}
    for name in ("clear_flag_only", "all_flagged"):
        g1b = by[name]["G1b"]
        assert g1b["main_status"] == "does_not_hold" and g1b["set_status"] == "holds" and g1b["differs"] is True
        assert by[name]["G1d"]["differs"] is False                      # m2 is still the top model
    clear = next(x for x in s["sets"] if x["name"] == "clear_flag_only")
    assert rule({"rules": clear["rules"]["results"]}, "G1b")["inputs"]["rate_over_submitted"] == 0.0
    m2 = next(m for m in clear["models"] if m["model_key"] == "m2")
    assert (m2["n_main"], m2["n_set"]) == (6, 5) and m2["ac1_main"] == A(4 / 6) and m2["ac1_set"] == A(4 / 5)
    m1 = next(m for m in next(x for x in s["sets"] if x["name"] == "all_flagged")["models"] if m["model_key"] == "m1")
    assert (m1["n_main"], m1["n_set"]) == (6, 5)
    assert next(m for m in clear["models"] if m["model_key"] == "m1")["n_set"] == 6      # m1 has no flagged run there


def test_a_difference_is_prominent_in_the_report_and_the_draft_decision_record(env):
    _, out = env.go(flagged_runs=flags_file(env, TWO_SETS))
    md = (out / "gate1_report.md").read_text()
    rec = (out / "gate1_decision_record.draft.md").read_text()
    banner = "> **SENSITIVITY: A RULE OUTCOME CHANGES WHEN FLAGGED RUNS ARE EXCLUDED.**"
    assert banner in md.split("## 1.")[0] and banner in rec.split("## 1.")[0]        # before any section
    assert "`clear_flag_only`: G1b" in md and "**DIFFERS**" in md and "main analysis" in md and "decides" in md
    assert "## 6. Sensitivity: flagged runs excluded" in md and "## 7. Sensitivity: flagged runs excluded" in rec
    assert "not a decision" in md and "NOT VALID" not in md


def test_no_banner_when_no_outcome_differs(env):
    # m1/c5 is a refusal of the lower model: no rule outcome changes
    _, out = env.go(flagged_runs=flags_file(env, {"clear_flag_only": [("c5", "m1")]}))
    rep = env.report(out)
    assert rep["sensitivity"]["any_difference"] is False
    md = (out / "gate1_report.md").read_text()
    rec = (out / "gate1_decision_record.draft.md").read_text()
    assert "SENSITIVITY: A RULE OUTCOME" not in md and "SENSITIVITY: A RULE OUTCOME" not in rec
    assert "same as in the main analysis" in rec and "## 6. Sensitivity" in md


def test_provenance_records_the_flag_file_path_and_sha256(env):
    flags = flags_file(env, TWO_SETS)
    _, out = env.go(flagged_runs=flags)
    prov = env.report(out)["provenance"]
    want = hashlib.sha256(flags.read_bytes()).hexdigest()
    assert prov["flagged_runs"]["sha256"] == want and prov["flagged_runs"]["sets"] == {"all_flagged": 2, "clear_flag_only": 1}
    assert prov["flagged_runs"]["path"].endswith("flags.json") and prov["input_files"]["flagged_runs"] == want
    assert want in (out / "gate1_report.md").read_text()
    other = flags_file(env, {"clear_flag_only": [("c2", "m2")]}, name="other.json")
    _, out2 = env.go(flagged_runs=other)
    assert env.report(out2)["provenance"]["flagged_runs"]["sha256"] != want


def test_excluding_a_run_is_not_the_same_as_a_missing_run(env):
    (env.sw.sweep / "m2" / "c2.json").unlink()                        # a genuinely missing run
    for j in (env.sw.sweep / "judge").rglob("*-c2-m2-*.json"):        # and its judge record
        j.unlink()
    code, out = env.go(flagged_runs=flags_file(env, {"clear_flag_only": [("c3", "m2")]}))
    assert code == 1 and env.report(out)["valid_for_decisions"] is False
    # ... and the same sweep with the run present and flagged stays valid (previous test); the failure is the missing run
    assert "Sweep complete" in (out / "gate1_report.md").read_text()


def test_g1a_sensitivity_drops_flagged_pilot_runs_of_the_pilot_model(env):
    folder, cases = pilot_files(env, both_agree=False)               # the arms differ on c5 and c6: 4 of 6 agree
    code, out = env.go(pilot_verdicts=folder, pilot_cases=cases, pilot_model="m2",
                       flagged_runs=flags_file(env, {"all_flagged": [("c5", "m2"), ("c6", "m2")]}))
    rep = env.report(out)
    assert rule(rep, "G1a")["status"] == "does_not_hold" and code == 0
    g1a = next(c for c in rep["sensitivity"]["sets"][0]["comparison"] if c["rule"] == "G1a")
    assert g1a["set_status"] == "holds" and g1a["differs"] is True       # 4 of 4 agree once the two are excluded
    assert rep["sensitivity"]["sets"][0]["lead_main"] != rep["sensitivity"]["sets"][0]["lead_set"]


@pytest.mark.parametrize("body, msg", [
    ({"sets": {"s": [{"case_id": "zzz", "model_key": "m1"}]}}, "not a case of this sweep"),
    ({"sets": {"s": [{"case_id": "c1", "model_key": "zzz"}]}}, "not a model of this sweep"),
    ({"sets": {"s": [{"case_id": "c1", "model_key": "m1"}, {"case_id": "c1", "model_key": "m1"}]}}, "listed twice"),
    ({"sets": {"s": [{"case_id": "c1"}]}}, "exactly"),
    ({"sets": {}}, "non-empty"),
    ({"runs": []}, "exactly one key 'sets'"),
    ({"sets": {"clear_flag_only": [{"case_id": "c1", "model_key": "m1"}], "all_flagged": [{"case_id": "c2", "model_key": "m1"}]}},
     "must be a subset"),
    ({"sets": {"s": [{"case_id": c, "model_key": "m1"} for c in CASES]}}, "nothing is left"),
])
def test_a_bad_flag_file_is_refused_and_nothing_is_written(env, body, msg):
    p = env.root / "bad.json"
    p.write_text(json.dumps(body))
    out = env.root / "bad_out"
    with pytest.raises(RecordError, match=msg):
        env.go(out=out, flagged_runs=p)
    assert not out.exists()


def test_a_sealed_flag_file_and_a_missing_one_are_refused(env):
    (env.root / "splits").mkdir(exist_ok=True)
    p = env.root / "splits" / "test_flags.json"
    p.write_text(json.dumps({"sets": {"s": [{"case_id": "c1", "model_key": "m1"}]}}))
    with pytest.raises(SealedAccessError):
        env.go(flagged_runs=p)
    with pytest.raises(RecordError, match="not found"):
        env.go(flagged_runs=env.root / "nope.json")


def test_the_cli_takes_flagged_runs(env, capsys):
    flags = flags_file(env, TWO_SETS)
    argv = ["--sweep", str(env.sw.sweep), "--out", str(env.root / "cli_out"), "--cases", str(env.sw.cases_csv),
            "--labels", str(env.sw.labels_csv), "--config", str(env.config), "--store", str(env.store),
            "--agent-toml", str(env.agent_toml), "--reserved-file", str(env.root / "none.json"), "--flagged-runs", str(flags)]
    assert main(argv) == 0
    assert json.loads((env.root / "cli_out" / "gate1_report.json").read_text())["sensitivity"]["any_difference"] is True
    argv[-1] = str(env.root / "missing.json")
    assert main(argv) == 2 and "REFUSED" in capsys.readouterr().err
