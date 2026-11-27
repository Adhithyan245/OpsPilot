"""Main-study driver on the synthetic sweep (tests/gate1_helpers.py). Placeholder data, not results.
Expected values are worked out by hand in the comments (the same sweep as test_gate1_report.py)."""
import csv
import hashlib
import json

import pytest

from .gate1_helpers import CASES, make_store, make_sweep, write_agent_toml, write_config, write_observed_services, write_verdicts
from opspilot.eval import io, main_study
from opspilot.eval.errors import ConfigError, SealedAccessError
from opspilot.eval.guards import SealedPaths
from opspilot.eval.main_study import OUT_FILES, main, run_main_study
from opspilot.ingest import config as ingest_config

A = pytest.approx
NOW = "2026-01-01T00:00:00+00:00"


@pytest.fixture(autouse=True)
def dev(monkeypatch, tmp_path):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset(CASES) | {"r1", "r2"})
    monkeypatch.setattr(ingest_config, "OBSERVED_SERVICES", write_observed_services(tmp_path / "observed_services.json"))


class Env:
    def __init__(self, root, with_verdicts=True):
        self.root = root
        self.sw = make_sweep(root)
        self.store = make_store(root)
        self.agent_toml = write_agent_toml(root / "agent.toml")          # NOT signed off: irrelevant to the driver
        self.config = write_config(root / "eval.toml")
        self.verdicts = None
        if with_verdicts:
            # m2: OpsPilot accepts c1 c3 c4 c5 (all right, 4/6); the BARO filter accepts c1 c2 c3 c4 (c2 is wrong, 3/4)
            spec = {"c1": {"opspilot": ("accept", 3), "baro_filter": ("accept", 1)},
                    "c2": {"opspilot": ("reject", 0), "baro_filter": ("accept", 1)},
                    "c3": {"opspilot": ("accept", 3), "baro_filter": ("accept", 1)},
                    "c4": {"opspilot": ("accept", 2), "baro_filter": ("accept", 1)},
                    "c5": {"opspilot": ("accept", 3), "baro_filter": ("reject", 0)},
                    "c6": {"opspilot": ("reject", 0), "baro_filter": ("reject", 0)}}
            self.verdicts = root / "verdicts"
            write_verdicts(self.verdicts, {c: self.sw.runs["m2", c] for c in CASES}, spec)
        self.n = 0

    def go(self, out=None, **kw):
        out = out or self.root / f"out{self.n}"
        self.n += 1
        args = dict(sweep=self.sw.sweep, out=out, cases_file=self.sw.cases_csv, labels_file=self.sw.labels_csv,
                    config_path=self.config, store=self.store, agent_toml=self.agent_toml, sealed=SealedPaths(self.root),
                    commit="test-commit", now=NOW, sweep_verdicts=self.verdicts, n_resamples=50,
                    reserved_file=self.root / "no_reserved.json")
        args.update(kw)
        return run_main_study(**args), out

    @staticmethod
    def report(out):
        return json.loads((out / "main_study_report.json").read_text())


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def arm(rep, model, arm_name, variant=None, judge=None):
    return next(r for r in rep["arms"] if (r["model_key"], r["arm"], r["variant"], r["judge_model_key"])
                == (model, arm_name, variant, judge))["metrics"]


def rows(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_writes_every_file_and_the_numbers_match_the_hand_check(env):
    code, out = env.go()
    assert code == 0 and sorted(p.name for p in out.iterdir()) == sorted(OUT_FILES)
    rep = env.report(out)
    assert rep["final_test"] is False and rep["analysis"].startswith("primary: attempt 1, repeat 1")
    # agent alone m2: 4 of 6 right (c1 c3 c4 c5), all six submitted. Strict also needs the fault type: the synthetic
    # agent always says "cpu", which matches the label only on c1 (c1, c2 are cpu; c3, c4 mem; c5, c6 disk): 1/6
    m2 = arm(rep, "m2", "agent_alone")
    assert m2["ac1"]["point"] == A(4 / 6) and m2["ac1_strict"]["point"] == A(1 / 6) and m2["coverage"]["point"] == 1.0
    assert m2["precision_over_submitted"]["point"] == A(4 / 6)
    # m1: c5 refused: coverage 5/6; right on c1 c2 c6 -> AC@1 3/6; strict: c1 and c2 are cpu -> 2/6
    m1 = arm(rep, "m1", "agent_alone")
    assert m1["ac1"]["point"] == A(.5) and m1["ac1_strict"]["point"] == A(2 / 6) and m1["coverage"]["point"] == A(5 / 6)
    # OpsPilot: accepts 4 of 6, all right
    ops = arm(rep, "m2", "opspilot")
    assert ops["coverage"]["point"] == A(4 / 6) and ops["selective_precision"]["point"] == 1.0
    # BARO filter: accepts c1 c2 c3 c4 -> coverage 4/6, 3 right -> precision 0.75
    f = arm(rep, "m2", "baro_filter")
    assert f["coverage"]["point"] == A(4 / 6) and f["selective_precision"]["point"] == A(.75)
    # the judge accepts exactly the right answers (4 of 6): precision 1
    j = arm(rep, "m2", "llm_judge", judge="j1")
    assert j["coverage"]["point"] == A(4 / 6) and j["selective_precision"]["point"] == 1.0
    # time per case: m2's saved agent runs take 10 s each
    assert m2["time_per_case_s"]["point"] == A(10.0)
    # the intervals come from the 3 groups (min_groups_for_cluster_ci = 3 in the test config) and the override B
    assert rep["bootstrap"]["n_resamples"] == 50 and rep["bootstrap"]["n_resamples_overridden"] is True
    assert ops["coverage"]["ci_lo"] is not None


def test_paired_differences_are_against_the_judge_and_the_baro_filter(env):
    _, out = env.go()
    rep = env.report(out)
    d = {(x["reference_arm"], x["reference_judge_model_key"]): x for x in rep["paired_differences"]
         if x["model_key"] == "m2" and x["opspilot_variant"] is None}
    assert set(d) == {("llm_judge", "j1"), ("baro_filter", None)}
    # OpsPilot minus judge: same coverage and precision -> 0
    assert d["llm_judge", "j1"]["metrics"]["selective_precision"]["point"] == A(0.0)
    # OpsPilot minus filter: precision 1.0 - 0.75, coverage 0
    assert d["baro_filter", None]["metrics"]["selective_precision"]["point"] == A(.25)
    assert d["baro_filter", None]["metrics"]["coverage"]["point"] == A(0.0)
    assert d["baro_filter", None]["difference"] == "opspilot minus reference"
    # a model without verdict records has no OpsPilot series and so no difference
    assert not [x for x in rep["paired_differences"] if x["model_key"] == "m1"]


def test_csv_outputs(env):
    _, out = env.go()
    arms = rows(out / "main_study_arms.csv")
    ops = next(r for r in arms if (r["model_key"], r["arm"]) == ("m2", "opspilot"))
    assert float(ops["coverage.point"]) == A(4 / 6) and ops["coverage.ci_lo"] != ""
    diffs = rows(out / "main_study_differences.csv")
    assert {r["reference_arm"] for r in diffs} == {"llm_judge", "baro_filter"}
    curve = [r for r in rows(out / "main_study_curves.csv") if (r["model_key"], r["arm"]) == ("m2", "opspilot")]
    # OpsPilot ranks by (tier, score, confidence): accepts first, then rejects; the curve ends at c_max = 1 (all submitted)
    assert curve and float(curve[-1]["coverage"]) == A(1.0)
    first = curve[0]
    assert float(first["precision"]) <= 1.0 and float(first["n_accepted"]) >= 1


def test_without_verdict_records_only_agent_and_judge_arms(env):
    env2 = Env(env.root / "plain", with_verdicts=False)
    code, out = env2.go()
    rep = env2.report(out)
    assert code == 0 and rep["paired_differences"] == []
    assert not [r for r in rep["arms"] if r["arm"] == "opspilot"]
    assert arm(rep, "m2", "agent_alone")["ac1"]["point"] == A(4 / 6)


def test_a_failed_input_check_is_reported_with_exit_1(tmp_path):
    env = Env(tmp_path, with_verdicts=False)
    gone = sorted((env.sw.sweep / "m2").glob("*.json"))[0]
    gone.unlink()
    for j in (env.sw.sweep / "judge").rglob(f"*-{gone.stem}-m2-*.json"):      # the judge records of the removed run
        j.unlink()
    for j in (env.sw.sweep / "judge").rglob(f"{gone.stem}.json"):
        j.unlink()
    code, out = env.go()
    assert code == 1 and any(c["status"] == "fail" for c in env.report(out)["input_checks"])


def test_gate1_only_checks_are_left_out(env):
    _, out = env.go()
    ids = {c["id"] for c in env.report(out)["input_checks"]}
    assert not ids & main_study.GATE1_ONLY_CHECKS and "sweep_complete" in ids


def test_provenance_hashes_the_inputs_and_records_the_commit(env):
    _, out = env.go()
    prov = env.report(out)["provenance"]
    assert prov["git_commit"] == "test-commit" and prov["tool"] == "python scripts/main_study.py"
    assert prov["input_files"]["sweep/m1/c1.json"] == hashlib.sha256((env.sw.sweep / "m1" / "c1.json").read_bytes()).hexdigest()
    assert {"cases", "labels", "sweep/manifest.json", "config/eval.toml"} <= set(prov["input_files"])
    assert any(k.startswith("verdicts/") for k in prov["input_files"])


def test_rerun_is_identical_except_generated_at(env):
    _, a = env.go(now="2026-01-01T00:00:00+00:00")
    _, b = env.go(now="2027-02-02T00:00:00+00:00")
    for name in OUT_FILES:
        if name != "main_study_report.json":
            assert (a / name).read_bytes() == (b / name).read_bytes(), name
    ja, jb = env.report(a), env.report(b)
    assert ja.pop("generated_at") != jb.pop("generated_at") and ja == jb


def test_reserved_cases_are_counted_never_listed(env):
    reserved = env.root / "reserved.json"
    reserved.write_text(json.dumps(["c2", "c3"]))
    write_config(env.config, reserved={"sha256": hashlib.sha256(reserved.read_bytes()).hexdigest()})
    _, out = env.go(reserved_file=reserved)
    rep = env.report(out)
    assert rep["reserved"]["available"] is True and rep["reserved"]["n_reserved_cases_in_analysis"] == 2
    # they count normally: the numbers are unchanged (agent alone m2 still 4/6)
    assert arm(rep, "m2", "agent_alone")["ac1"]["point"] == A(4 / 6)
    # the reserved cases' record files are folded into one provenance entry, not named
    hashes = rep["provenance"]["input_files"]
    assert "sweep/m2/c2.json" not in hashes and "sweep/m2/c3.json" not in hashes and "sweep/m2/c1.json" in hashes
    assert hashes["reserved_case_files"]["n_files"] > 0
    # no output file names a reserved case anywhere (CSV rows, report, Markdown)
    for name in OUT_FILES:
        text = (out / name).read_text()
        assert "c2.json" not in text and "c3.json" not in text, name
    assert "verdicts/baro_filter.c2.json" not in hashes


def test_the_sealed_split_is_refused(env):
    sealed_cases = env.root / "splits" / "test_cases.csv"
    sealed_cases.write_text("case_id\nc1\n")
    with pytest.raises(SealedAccessError):
        env.go(cases_file=sealed_cases)


def test_n_resamples_must_be_a_positive_integer(env):
    with pytest.raises(ConfigError):
        env.go(n_resamples=0)


def test_default_b_is_the_signed_off_value(env):
    _, out = env.go(n_resamples=None)
    b = env.report(out)["bootstrap"]
    assert b["n_resamples"] == 200 and b["n_resamples_overridden"] is False          # the test config's B


@pytest.mark.parametrize("hook, text", [
    (main_study.load_sealed_inputs, "sealed test loader"),
    (main_study.config_hashes_per_arm_variant, "config hashes"),
    (main_study.retry_analysis, "retry analysis"),
])
def test_hooks_raise_not_implemented_yet(hook, text):
    with pytest.raises(NotImplementedError, match="not implemented yet") as e:
        hook()
    assert text in str(e.value)


def test_final_test_true_goes_to_the_sealed_hook_and_reads_nothing(env):
    with pytest.raises(NotImplementedError, match="not implemented yet"):
        env.go(final_test=True)
    assert not (env.root / "out0").exists()


def test_cli_exit_codes(env, capsys):
    argv = ["--sweep", str(env.sw.sweep), "--out", str(env.root / "cli"), "--cases", str(env.sw.cases_csv),
            "--labels", str(env.sw.labels_csv), "--config", str(env.config), "--store", str(env.store),
            "--sweep-verdicts", str(env.verdicts), "--n-resamples", "20", "--agent-toml", str(env.agent_toml),
            "--reserved-file", str(env.root / "none.json")]
    assert main(argv) == 0 and (env.root / "cli" / "main_study_report.md").is_file()
    assert main(["--sweep", str(env.root / "nope"), "--out", str(env.root / "cli2")] + argv[4:]) == 2
    assert "REFUSED" in capsys.readouterr().err


def test_report_carries_the_success_verdicts(env):
    _, out = env.go()
    s = env.report(out)["success"]
    # the test config names m2 and j1 as the main model and judge ([main_study]); one verdict per criterion
    assert (s["main_model_key"], s["main_judge_model_key"]) == ("m2", "j1")
    assert [c["id"] for c in s["criteria"]] == ["vs_judge", "vs_filter", "poisoning"]
    assert all(c["verdict"] in ("met", "not_met", "not_computable", "not_run") for c in s["criteria"])
    assert next(c for c in s["criteria"] if c["id"] == "poisoning")["verdict"] == "not_run"
    md = (out / "main_study_report.md").read_text()
    assert "## Success criteria" in md and "not run" in md and "no overall pass/fail" in md
