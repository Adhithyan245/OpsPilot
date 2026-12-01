"""Main-study driver on the synthetic sweep (tests/gate1_helpers.py). Placeholder data, not results.
Expected values are worked out by hand in the comments (the same sweep as test_gate1_report.py)."""
import csv
import hashlib
import json
import shutil

import pytest

from .gate1_helpers import CASES, make_store, make_sweep, write_agent_toml, write_config, write_observed_services, write_verdicts
from opspilot.eval import io, main_study
from opspilot.eval.errors import ConfigError, HarnessError, JoinError, SealedAccessError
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


# ---------------------------------------------------------------------------------------------- held-out run
# Fake sealed files and a fake git repo in a temporary folder (tests/test_eval_sealed.py's helpers); the real
# splits/test*, data/sealed/ and data/*.zip are never touched. The freeze check is the real one, run on the fake
# repo (`open_held_out(root=repo)`); only the "running code is that src/" test is pointed at the fake src/.

def _held_out(env, monkeypatch, *, held_manifests=True):
    """A fake repo whose sealed test labels are the synthetic sweep's labels (so the sweep's records are the
    held-out run), whose test split lists the same cases (IDs only), and whose dev labels are other cases in other
    groups. The sweep manifest and the verdict folder are stamped as held-out under the repo's freeze record."""
    import opspilot
    from opspilot.agent import config as agent_config, guards
    from opspilot.eval import sealed
    from .test_eval_sealed import HEADER, _make
    body = env.sw.labels_csv.read_text()
    assert body.startswith(HEADER), "the synthetic labels use the loader's columns"
    dev = HEADER + "d1,RE9,ZZ,svc-none,none\n"
    paths = _make(env.root / "repo", test_csv=body, dev_csv=dev, n_test=len(CASES))
    repo = paths["root"]
    (repo / "splits" / "test.csv").write_text("case_id\n" + "".join(f"{c}\n" for c in CASES), encoding="utf-8")
    monkeypatch.setattr(opspilot, "__file__", str(repo / "src" / "opspilot" / "__init__.py"))
    monkeypatch.setattr(guards, "dev_case_ids", lambda: frozenset({"d1"}))
    # #129: open_held_out refuses unless the agent config in use is <root>/configs/agent.toml (the file the freeze
    # check hashes), so a real held-out run's config is the repo's own. Mirror that in the fake repo.
    agent_toml = repo / "configs" / "agent.toml"
    assert agent_toml.is_file(), "_make writes the fake repo's configs/agent.toml"
    monkeypatch.setattr(agent_config, "CONFIG_FILE", agent_toml)
    paths["freeze_sha"] = sealed.read_freeze_record(repo)[1]
    if held_manifests:
        stamp_sweep(env, paths["freeze_sha"])
        (env.root / "held_out_manifest.json").write_text(json.dumps({"freeze_record_sha256": paths["freeze_sha"]}))
    return paths


def test_held_out_run_with_a_foreign_agent_config_is_refused(env, monkeypatch):
    from opspilot.agent import config as agent_config
    from opspilot.eval.errors import HarnessError
    paths = _held_out(env, monkeypatch)
    foreign = env.root / "foreign_agent.toml"
    foreign.write_text((paths["root"] / "configs" / "agent.toml").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(agent_config, "CONFIG_FILE", foreign)
    with pytest.raises(HarnessError, match="held-out analysis refused.*agent config in use"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists(), "refused before any label read"


def stamp_sweep(env, freeze_sha):
    mp = env.sw.sweep / "manifest.json"
    m = json.loads(mp.read_text())
    m["held_out"] = {"freeze_record_sha256": freeze_sha}
    mp.write_text(json.dumps(m))


NO_DEV = dict(cases_file="does-not-exist.csv", labels_file="does-not-exist.csv")   # --final-test must not read them
LOADER_KEYS = ("root", "labels_path", "manifest_path", "dev_labels_path", "ledger_path", "commit")


def go_final(env, paths, **kw):
    return env.go(final_test=True, sealed_loader_args={k: paths[k] for k in LOADER_KEYS}, **NO_DEV, **kw)


def test_held_out_run_reads_labels_through_the_loader_and_records_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    code, out = go_final(env, paths)
    assert code == 0
    rep = env.report(out)
    want = hashlib.sha256(paths["labels_path"].read_bytes()).hexdigest()
    (entry,) = json.loads(paths["ledger_path"].read_text())["reads"]          # the loader recorded the read
    assert entry["labels_sha256"] == want and entry["reread_reason"] is None
    assert entry["m2_freeze_record_sha256"] == paths["freeze_sha"]
    assert (paths["root"] / "docs" / "eval" / "sealed_read.json").is_file()
    assert rep["final_test"] is True and rep["inputs"]["cases"] == len(CASES)
    ho = rep["held_out"]
    assert ho["labels_sha256"] == want and ho["n_cases"] == len(CASES)
    assert ho["ledger_entry"]["read_number"] == 1 and ho["ledger_entry"]["reread_reason"] is None
    assert ho["ledger_entry"]["timestamp_utc"] == entry["timestamp_utc"]
    md = (out / "main_study_report.md").read_text()
    assert "held-out analysis" in md.lower() and want in md and "read number 1" in md and "Dev data only" not in md
    # the numbers are the same as on dev: the labels are the same rows
    assert arm(rep, "m2", "opspilot")["selective_precision"]["point"] == 1.0


def test_the_loader_returns_its_ledger_entry_and_the_labels_stay_a_dict(env, monkeypatch):
    from opspilot.eval import sealed
    paths = _held_out(env, monkeypatch)
    labels = sealed.load_sealed_test_labels(final_test=True, **{k: paths[k] for k in LOADER_KEYS})
    assert isinstance(labels, dict) and set(labels) == set(CASES)
    (entry,) = json.loads(paths["ledger_path"].read_text())["reads"]
    assert labels.ledger_entry == entry and labels.read_number == 1


def test_held_out_cases_are_sorted_whatever_the_label_order(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    lines = paths["labels_path"].read_text().splitlines(keepends=True)
    shuffled = lines[0] + "".join(reversed(lines[1:]))
    paths["labels_path"].write_text(shuffled, newline="")                                     # order only
    man = json.loads(paths["manifest_path"].read_text())
    man["sealed_test_labels_sha256"] = hashlib.sha256(paths["labels_path"].read_bytes()).hexdigest()
    paths["manifest_path"].write_text(json.dumps(man))
    assert main_study.load_sealed_inputs(loader_args={k: paths[k] for k in LOADER_KEYS}).cases == tuple(sorted(CASES))


def test_second_held_out_run_is_refused_without_a_reason_and_recorded_with_one(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    assert go_final(env, paths)[0] == 0
    from opspilot.eval.sealed import AlreadyReadError
    with pytest.raises(AlreadyReadError, match="already read"):
        go_final(env, paths)
    assert len(json.loads(paths["ledger_path"].read_text())["reads"]) == 1
    code, out = go_final(env, paths, sealed_reread_reason="re-render the frozen report")
    assert code == 0
    reads = json.loads(paths["ledger_path"].read_text())["reads"]
    assert len(reads) == 2 and reads[1]["reread_reason"] == "re-render the frozen report"
    e = env.report(out)["held_out"]["ledger_entry"]
    assert e["read_number"] == 2 and e["reread_reason"] == "re-render the frozen report"
    assert "re-render the frozen report" in (out / "main_study_report.md").read_text()


def test_held_out_run_refuses_when_the_freeze_check_fails_and_reads_nothing(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    (paths["root"] / "configs" / "eval.toml").write_text("[coverage]\ntarget = 0.9\n")   # drift after the freeze
    with pytest.raises(HarnessError, match="freeze"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists()


def test_the_freeze_check_comes_before_any_input_is_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    (paths["root"] / "configs" / "eval.toml").write_text("[coverage]\ntarget = 0.9\n")
    with pytest.raises(HarnessError, match="freeze"):                                        # not a layout error
        go_final(env, paths, sweep=env.root / "no-such-sweep")


def test_a_bad_input_fails_before_the_sealed_read_is_used(env, monkeypatch):
    from opspilot.eval.sealed import LEDGER_REL
    paths = _held_out(env, monkeypatch)
    marker = paths["root"] / "docs" / "eval" / "sealed_read.json"
    good = env.sw.sweep
    for kw in (dict(sweep=env.root / "no-such-sweep"),                               # a bad sweep folder
               dict(sweep_verdicts=env.root / "no-such-verdicts"),                   # a bad verdict folder
               dict(retry_runs=str(env.root / "no-such-runs"))):                     # a bad retry input
        with pytest.raises(HarnessError):
            go_final(env, paths, **kw)
        assert not paths["ledger_path"].exists() and not marker.exists()
    assert not (paths["root"] / LEDGER_REL).exists() and good.is_dir()
    assert go_final(env, paths)[0] == 0                                              # the read is still unused
    assert len(json.loads(paths["ledger_path"].read_text())["reads"]) == 1


def test_a_failed_input_check_refuses_before_the_read(env, monkeypatch):
    """An incomplete judge pass: every case is still there, one judge record is not (the dev run exits 1)."""
    paths = _held_out(env, monkeypatch)
    (env.sw.judge_dir / "j1" / f"{env.sw.runs['m2', 'c1'].data['run_id']}.json").unlink()
    code, _ = env.go()                                                                # same inputs as dev: exit 1
    assert code == 1
    marker = paths["root"] / "docs" / "eval" / "sealed_read.json"
    with pytest.raises(HarnessError, match="input check.*failed"):
        go_final(env, paths, out=env.root / "held-out-report")
    assert not paths["ledger_path"].exists() and not marker.exists()
    assert not (env.root / "held-out-report").exists()                                # nothing written


def test_a_sweep_that_is_not_held_out_is_refused_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    mp = env.sw.sweep / "manifest.json"
    m = json.loads(mp.read_text())
    del m["held_out"]                                                                 # a dev sweep
    mp.write_text(json.dumps(m))
    with pytest.raises(HarnessError, match="no 'held_out' block"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists()


def test_a_non_held_out_verdict_folder_is_refused_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    (env.root / "held_out_manifest.json").unlink()                                    # a dev verdict folder
    with pytest.raises(HarnessError, match=r"--sweep-verdicts #1 is not a held-out folder"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists()


def test_a_mismatched_freeze_hash_is_refused_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    marker = paths["root"] / "docs" / "eval" / "sealed_read.json"
    other = "0" * 64
    # the verdict folder under another freeze record
    (env.root / "held_out_manifest.json").write_text(json.dumps({"freeze_record_sha256": other}))
    with pytest.raises(HarnessError, match=r"--sweep-verdicts #1 .*another M2 freeze record"):
        go_final(env, paths)
    # a main-arm style folder (driver_manifest.json with a held_out block) under another record
    (env.root / "held_out_manifest.json").unlink()
    (env.root / "driver_manifest.json").write_text(json.dumps({"held_out": {"freeze_record_sha256": other}}))
    with pytest.raises(HarnessError, match=r"--sweep-verdicts #1 .*another M2 freeze record"):
        go_final(env, paths)
    # the sweep under another freeze record
    (env.root / "driver_manifest.json").write_text(json.dumps({"held_out": {"freeze_record_sha256": paths["freeze_sha"]}}))
    stamp_sweep(env, other)
    with pytest.raises(HarnessError, match="sweep ran under another M2 freeze record"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists() and not marker.exists()
    stamp_sweep(env, paths["freeze_sha"])
    assert go_final(env, paths)[0] == 0                                               # the read was never used


def test_a_missing_or_extra_case_is_refused_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    split = paths["root"] / "splits" / "test.csv"
    split.write_text(split.read_text() + "c7\n")                                     # the held-out list has one more
    with pytest.raises(JoinError, match=r"1 missing from the records, 0 not in the held-out list"):
        go_final(env, paths)
    split.write_text("case_id\n" + "".join(f"{c}\n" for c in CASES[:-1]))            # the records have one more
    with pytest.raises(JoinError, match=r"0 missing from the records, 1 not in the held-out list"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists()
    split.write_text("case_id\n" + "".join(f"{c}\n" for c in CASES))
    assert go_final(env, paths)[0] == 0


def test_labels_for_other_cases_than_the_records_are_refused_after_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    other = "case_id,dataset,system,root_cause_service,fault_type\nx1,RE2,OB,svc-b,mem\nx2,RE2,TT,svc-c,disk\n"
    paths["labels_path"].write_text(other, newline="")
    man = json.loads(paths["manifest_path"].read_text())
    man.update(sealed_test_labels_sha256=hashlib.sha256(paths["labels_path"].read_bytes()).hexdigest(), n_test=2)
    paths["manifest_path"].write_text(json.dumps(man))
    with pytest.raises(JoinError, match="already recorded"):
        go_final(env, paths)
    assert len(json.loads(paths["ledger_path"].read_text())["reads"]) == 1


def test_a_ledger_entry_under_another_freeze_record_is_refused_after_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    real = main_study.load_sealed_inputs

    def forged(**kw):
        held = real(**kw)
        return main_study.replace(held, ledger_entry={**held.ledger_entry, "m2_freeze_record_sha256": "f" * 64})
    monkeypatch.setattr(main_study, "load_sealed_inputs", forged)
    with pytest.raises(HarnessError, match="another M2 freeze record"):
        go_final(env, paths)


def test_a_ledger_entry_with_another_labels_hash_is_refused(env, monkeypatch):
    from opspilot.eval import sealed
    paths = _held_out(env, monkeypatch)
    real = sealed.load_sealed_test_labels

    def forged(**kw):
        labels = real(**kw)
        labels.ledger_entry = {**labels.ledger_entry, "labels_sha256": "e" * 64}
        return labels
    monkeypatch.setattr(sealed, "load_sealed_test_labels", forged)
    with pytest.raises(HarnessError, match="manifest's sealed_test_labels_sha256"):
        go_final(env, paths)


def test_rehearsal_of_the_whole_final_test_path(env, monkeypatch, tmp_path):
    """Held-out-shaped synthetic folders, fake sealed labels and a fake freeze record in a temp git repo, from the
    freeze check to the report. Layouts as the producers write them: a verifier folder
    `<out>/verdicts/<model>` + `<out>/held_out_manifest.json` (BARO filter), a main-arm driver folder
    `<out>/records` + `<out>/driver_manifest.json` (OpsPilot), and the agent's held-out sweep manifest."""
    import shutil
    import subprocess
    paths = _held_out(env, monkeypatch, held_manifests=False)
    repo, freeze = paths["root"], paths["freeze_sha"]
    assert subprocess.run(["git", "-C", str(repo), "rev-parse", "--is-inside-work-tree"], capture_output=True,
                          text=True).stdout.strip() == "true"
    stamp_sweep(env, freeze)
    verifier = env.root / "verifier_out"
    main_arm = env.root / "main_arm_out"
    (verifier / "verdicts" / "m2").mkdir(parents=True)
    (main_arm / "records").mkdir(parents=True)
    for f in env.verdicts.glob("*.json"):
        shutil.move(f, (main_arm / "records" if f.name.startswith("opspilot.") else verifier / "verdicts" / "m2") / f.name)
    (verifier / "held_out_manifest.json").write_text(json.dumps({"producer": "sweep_verdicts", "freeze_record_sha256": freeze}))
    (main_arm / "driver_manifest.json").write_text(json.dumps({"held_out": {"freeze_record_sha256": freeze}}))

    code, out = go_final(env, paths, sweep_verdicts=[verifier / "verdicts" / "m2", main_arm / "records"])
    assert code == 0
    assert sorted(p.name for p in out.iterdir()) == sorted(OUT_FILES)
    rep = env.report(out)
    (entry,) = json.loads(paths["ledger_path"].read_text())["reads"]
    assert entry["m2_freeze_record_sha256"] == freeze == rep["held_out"]["ledger_entry"]["m2_freeze_record_sha256"]
    assert rep["final_test"] is True and rep["inputs"]["cases"] == len(CASES) and rep["held_out"]["n_cases"] == len(CASES)
    assert {r["arm"] for r in rep["arms"]} >= {"agent_alone", "llm_judge", "opspilot", "baro_filter"}
    assert arm(rep, "m2", "opspilot")["selective_precision"]["point"] == 1.0
    md = (out / "main_study_report.md").read_text()
    assert "Held-out analysis" in md and "read number 1" in md and freeze in md
    for secret in ("svc-b", "svc-c"):                                                 # the report is label-free
        assert secret not in md
    assert (repo / "docs" / "eval" / "sealed_read.json").is_file()


def test_reread_reason_and_loader_args_need_final_test(env):
    with pytest.raises(ConfigError, match="--final-test"):
        env.go(sealed_reread_reason="why")


def test_dev_run_is_unchanged_without_final_test(env):
    code, out = env.go()
    rep = env.report(out)
    assert code == 0 and rep["final_test"] is False and "held_out" not in rep
    md = (out / "main_study_report.md").read_text()
    assert md.startswith("# Main-study driver report (dress rehearsal on dev data)")
    assert "Dev data only (`final_test` = False)" in md and "held-out" not in md.lower() and "SHA-256" not in md


def test_per_variant_verifier_hashes_are_in_the_report(env):
    _, out = env.go()
    rep = env.report(out)
    rows = rep["provenance"]["verifier_per_arm_variant"]
    assert rows and {r["arm"] for r in rows} <= {"opspilot", "baro_filter"}
    for r in rows:
        assert set(r) == {"arm", "variant", "verifier_version", "verifier_config_sha256"}
        assert r["verifier_version"] and len(r["verifier_config_sha256"]) == 64
    md = (out / "main_study_report.md").read_text()
    for r in rows:
        assert r["verifier_config_sha256"] in md and r["verifier_version"] in md


def test_config_hashes_per_arm_variant_uses_the_run_tables_provenance_and_sorts():
    class T:
        def verifier_provenance(self):
            return {("opspilot", "full_system"): {"verifier_version": "1", "verifier_config_sha256": "b"},
                    ("opspilot", None): {"verifier_version": "1", "verifier_config_sha256": "a"},
                    ("baro_filter", None): {"verifier_version": "2", "verifier_config_sha256": "c"}}
    assert main_study.config_hashes_per_arm_variant(T()) == [
        {"arm": "baro_filter", "variant": None, "verifier_version": "2", "verifier_config_sha256": "c"},
        {"arm": "opspilot", "variant": None, "verifier_version": "1", "verifier_config_sha256": "a"},
        {"arm": "opspilot", "variant": "full_system", "verifier_version": "1", "verifier_config_sha256": "b"}]
    class E:
        def verifier_provenance(self):
            return {}
    assert main_study.config_hashes_per_arm_variant(E()) == []


def test_cli_has_the_final_test_flags(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    out = capsys.readouterr().out
    assert "--final-test" in out and "--sealed-reread-reason" in out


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


# ----------------------------------------------------------------------------- the main judge check (synthetic data)

def _move_judge(env, new_key):
    """The judge pass is by another judge than the configured main one: folder renamed, records re-keyed."""
    old = env.sw.judge_dir / "j1"
    new = env.sw.judge_dir / new_key
    old.rename(new)
    for f in new.glob("*.json"):
        d = json.loads(f.read_text())
        d["judge_model_key"] = new_key
        f.write_text(json.dumps(d))


def _judge_check(rep):
    return [c for c in rep["input_checks"] if c["id"] == "judge_complete"]


def test_a_complete_main_judge_gets_a_visible_pass_row(env):
    code, out = env.go()
    (row,) = _judge_check(env.report(out))
    assert code == 0 and row["status"] == "pass"
    assert "every submitted attempt-1 diagnosis has a run by each of j1" in row["detail"]


def test_a_missing_main_judge_fails_on_dev(env):
    _move_judge(env, "j2")
    code, out = env.go()
    rows_ = _judge_check(env.report(out))
    assert code == 1 and len(rows_) == 1 and rows_[0]["status"] == "fail" and "main judge 'j1'" in rows_[0]["detail"]


def test_a_failed_judge_complete_from_build_sweep_is_not_duplicated(env):
    (env.sw.judge_dir / "j1" / f"{env.sw.runs['m2', 'c1'].data['run_id']}.json").unlink()
    code, out = env.go()
    (row,) = _judge_check(env.report(out))
    assert code == 1 and row["status"] == "fail" and "main judge" not in row["detail"]


def test_dev_without_any_judge_records_is_unchanged(tmp_path):
    env2 = Env(tmp_path, with_verdicts=False)
    shutil.rmtree(env2.sw.judge_dir)
    code, out = env2.go()
    assert code == 0 and not _judge_check(env2.report(out))


def test_held_out_refuses_a_missing_main_judge_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    _move_judge(env, "j2")
    with pytest.raises(HarnessError, match=r"input check.*judge_complete"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists()


def test_held_out_refuses_no_judge_records_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    shutil.rmtree(env.sw.judge_dir)
    with pytest.raises(HarnessError, match=r"input check.*judge_complete"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists()
    assert not (paths["root"] / "docs" / "eval" / "sealed_read.json").exists()


def test_held_out_with_a_complete_judge_shows_the_pass_row(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    code, out = go_final(env, paths)
    (row,) = _judge_check(env.report(out))
    assert code == 0 and row["status"] == "pass"


def test_held_out_refuses_a_judge_record_for_a_case_outside_the_list(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    f = next((env.sw.judge_dir / "j1").glob("*.json"))
    d = json.loads(f.read_text())
    d["case_id"] = "zz-not-held-out"
    f.write_text(json.dumps(d))
    with pytest.raises(JoinError, match=r"1 not in the held-out list"):
        go_final(env, paths)
    assert not paths["ledger_path"].exists()
