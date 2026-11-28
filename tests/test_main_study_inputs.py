"""Main-study driver inputs: several `--sweep-verdicts` folders and the main-arm driver's retry output
(`--retry-runs`, `--retry-cost-log`), in the layout of PR #100 (docs/verifier/MAIN_ARM.md):

    <out>/records/<case>/<run_id>.a<k>.{opspilot,baro_filter}.json   verdict records  (--sweep-verdicts)
    <out>/runs/<case>/<run_id>.json                                  attempts 2+       (--retry-runs)
    <out>/cost_log.jsonl                                             the driver's log  (--retry-cost-log)
    <out>/abandoned/...                                              never read

Synthetic data in temp folders. Placeholder IDs and values only; not results."""
import json
import shutil

import pytest

from .eval_helpers import agent, verdict
from .gate1_helpers import CASES
from .test_main_study import A, Env, dev  # noqa: F401  (dev: the autouse fixture)
from opspilot.eval.errors import ChainError, DuplicateKeyError, HarnessError
from opspilot.eval.gate1.inputs import SweepLayoutError

C = "c2"          # the retried case: m2's attempt-1 diagnosis is wrong, so OpsPilot rejects and sends it back


def put(path, rec_or_dict):
    data = rec_or_dict.data if hasattr(rec_or_dict, "data") else rec_or_dict
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return path


def write_full_system(env, folder, skip=()):
    """The full-system variant: one OpsPilot record per submitted m2 first pass (accept all but c2, c6)."""
    spec = {"c1": "accept", "c2": "reject", "c3": "accept", "c4": "accept", "c5": "accept", "c6": "reject"}
    for c in CASES:
        if c in skip:
            continue
        v = spec[c]
        checks = ("pass", "pass", "pass") if v == "accept" else ("fail", "abstain", "abstain")
        put(folder / c / f"{env.sw.runs['m2', c].data['run_id']}.a1.opspilot.json",
            verdict(env.sw.runs["m2", c], arm="opspilot", v=v, checks=checks, variant="full_system"))


class RetryEnv(Env):
    """The plain env plus a main-arm driver output for m2: c2's attempt 1 is sent back, attempt 2 is accepted."""

    def __init__(self, root):
        super().__init__(root)
        self.out = root / "main_arm_out"
        first = self.sw.runs["m2", C]
        # the driver's own records/ folder: the same verdicts as the plain env (attempt 1), c2 sent back, plus attempt 2
        self.records = self.out / "records"
        for f in sorted(self.verdicts.glob("*.json")):
            d = json.loads(f.read_text())
            if d["case_id"] == C and d["arm"] == "opspilot":
                d["router"] = {"action": "sent_back", "feedback": "try again"}
            put(self.records / d["case_id"] / f"{d['diagnosis']['run_id']}.a1.{d['arm']}.json", d)
        self.retry = agent(C, run_id="retry-c2-a2", attempt=2, with_repeat=False, model_key="m2", model_id="m2-id",
                           service="a", conf=.9, cost=.01, latency=5.0)
        self.retry.data["previous_run_id"] = first.data["run_id"]
        put(self.out / "runs" / C / "retry-c2-a2.json", self.retry)
        put(self.records / C / "retry-c2-a2.a2.opspilot.json",
            verdict(self.retry, arm="opspilot", v="accept", checks=("pass", "pass", "pass"),
                    previous=first.data["run_id"], model_id="m2-id"))
        (self.out / "cost_log.jsonl").write_text("".join(json.dumps(x) + "\n" for x in [
            {"run_id": "retry-c2-a2", "case_id": C, "role": "agent", "model_key": "m2", "cost_usd": .005,
             "price_missing": False, "latency_s": 2.5},
            {"run_id": "retry-c2-a2", "case_id": C, "role": "agent", "model_key": "m2", "cost_usd": .005,
             "price_missing": False, "latency_s": 2.5}]), encoding="utf-8")
        self.verdicts = self.records
        self.cost = self.out / "cost_log.jsonl"

    def go_retry(self, **kw):
        return self.go(sweep_verdicts=kw.pop("sweep_verdicts", self.records), retry_runs=self.out / "runs",
                       retry_cost_log=self.cost, **kw)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def renv(tmp_path):
    return RetryEnv(tmp_path)


# ---------------------------------------------------------------------------------------------- several folders

def test_two_verdict_folders_are_read_together(env, tmp_path):
    full = tmp_path / "full_system_records"
    write_full_system(env, full)
    _, plain = env.go()
    code, out = env.go(sweep_verdicts=[env.verdicts, full])
    assert code == 0
    rep, base = env.report(out), env.report(plain)
    keys = {(a["model_key"], a["arm"], a["variant"]) for a in rep["arms"]}
    assert ("m2", "opspilot", "full_system") in keys and ("m2", "opspilot", None) in keys
    # the main arm is untouched by the second folder
    main = lambda r: [a for a in r["arms"] if a["variant"] is None]   # noqa: E731
    assert main(rep) == main(base)
    # full system accepts c1 c3 c4 c5 (4/6), all right
    fs = next(a for a in rep["arms"] if a["arm"] == "opspilot" and a["variant"] == "full_system")["metrics"]
    assert fs["coverage"]["point"] == A(4 / 6) and fs["selective_precision"]["point"] == 1.0
    # provenance lists each folder's hash, and the files under per-folder labels
    folders = rep["provenance"]["input_folders"]
    assert sorted(folders) == ["verdicts[0]", "verdicts[1]"] and len(set(folders.values())) == 2
    assert any(k.startswith("verdicts[1]/") for k in rep["provenance"]["input_files"])


def test_folder_hash_changes_when_a_record_changes(env, tmp_path):
    full = tmp_path / "full_system_records"
    write_full_system(env, full)
    _, o1 = env.go(sweep_verdicts=[env.verdicts, full])
    f = sorted(full.rglob("*.json"))[0]
    d = json.loads(f.read_text())
    d["produced_at"] = "2026-02-02T00:00:00+00:00"
    f.write_text(json.dumps(d))
    _, o2 = env.go(sweep_verdicts=[env.verdicts, full])
    h1, h2 = (env.report(o)["provenance"]["input_folders"] for o in (o1, o2))
    assert h1["verdicts[0]"] == h2["verdicts[0]"] and h1["verdicts[1]"] != h2["verdicts[1]"]


def test_a_single_folder_works_as_before(env):
    _, out = env.go()
    _, out_list = env.go(sweep_verdicts=[env.verdicts])
    a, b = env.report(out), env.report(out_list)
    assert a["arms"] == b["arms"] and "input_folders" not in a["provenance"] and "retry_chains" not in a
    assert a["provenance"]["input_files"] == b["provenance"]["input_files"]


def test_a_duplicate_across_folders_is_refused_with_counts_only(env, tmp_path):
    other = tmp_path / "other_records"
    for f in sorted(env.verdicts.glob("opspilot.c[12].json")):
        other.mkdir(exist_ok=True)
        shutil.copy(f, other / f.name)
    with pytest.raises(DuplicateKeyError) as e:
        env.go(sweep_verdicts=[env.verdicts, other])
    msg = str(e.value)
    assert "2 verdict record(s)" in msg and "folders [1, 2]" in msg
    assert "c1" not in msg and "c2" not in msg and "opspilot.c" not in msg      # a case ID may be reserved
    assert not (tmp_path / "out0").exists()


def test_coverage_is_checked_across_folders(env, tmp_path):
    full = tmp_path / "full_system_records"
    write_full_system(env, full, skip=("c3",))               # one first pass has no full-system verdict
    code, out = env.go(sweep_verdicts=[env.verdicts, full])
    rep = env.report(out)
    assert code == 1
    bad = [c for c in rep["input_checks"] if c["id"] == "verdicts_complete"]
    assert bad and bad[0]["status"] == "fail" and "variant 'full_system'" in bad[0]["detail"]
    assert "c3" not in bad[0]["detail"]


# ---------------------------------------------------------------------------------------------- retry input

def test_without_the_retry_input_the_chain_fails_r3(renv):
    with pytest.raises(HarnessError, match="matches no agent run|sent_back"):
        renv.go(sweep_verdicts=renv.records)


def test_a_retry_chain_is_read_and_linked(renv):
    code, out = renv.go_retry()
    assert code == 0
    rep = renv.report(out)
    (m2,) = [r for r in rep["retry_chains"] if r["model_key"] == "m2"]
    # c2's chain is attempt 1 (10 s) + attempt 2 (5 s); the other five cases take 10 s: (50 + 15) / 6
    assert m2["n_retry_runs_loaded"] == 1 and m2["n_cases_retried"] == 1
    assert m2["time_per_case_attempt_1_s"] == A(10.0) and m2["time_per_case_chain_s"] == A(65 / 6)
    m1 = next(r for r in rep["retry_chains"] if r["model_key"] == "m1")
    assert m1["n_cases_retried"] == 0 and m1["time_per_case_chain_s"] == A(10.0)
    # the retry input is in the provenance, with the driver's cost log
    prov = rep["provenance"]
    assert "retry_runs" in prov["input_folders"]
    assert "retry_cost_log" in prov["input_files"] and any(k.startswith("retry_runs/") for k in prov["input_files"])
    assert "Retry chains" in (out / "main_study_report.md").read_text()


def test_the_retry_cost_log_agrees_with_the_retry_run(renv):
    _, out = renv.go_retry()
    checks = {c["id"]: c["status"] for c in renv.report(out)["input_checks"]}
    assert checks["cost_agrees"] == "pass" and checks["unpriced_calls"] == "pass"


def test_the_primary_analysis_is_the_same_with_and_without_the_retry_input(tmp_path):
    (tmp_path / "plain").mkdir()
    (tmp_path / "retry").mkdir()
    env, renv = Env(tmp_path / "plain"), RetryEnv(tmp_path / "retry")
    _, plain = env.go()
    _, with_retry = renv.go_retry()
    a, b = env.report(plain), renv.report(with_retry)
    # c2 is rejected at attempt 1 in both (sent back vs final): attempt 1 only is analysed
    for key in ("arms", "paired_differences", "bootstrap"):
        assert a[key] == b[key]
    assert rowsof(plain, "arms") == rowsof(with_retry, "arms")


def rowsof(out, name):
    return (out / f"main_study_{name}.csv").read_text()


def test_no_retry_input_means_no_retry_section(env):
    _, out = env.go()
    assert "retry_chains" not in env.report(out) and "Retry chains" not in (out / "main_study_report.md").read_text()


def test_retry_runs_and_cost_log_go_in_pairs(renv):
    with pytest.raises(SweepLayoutError, match="in pairs"):
        renv.go(sweep_verdicts=renv.records, retry_runs=renv.out / "runs")


def test_an_attempt_1_record_in_the_retry_folder_is_refused(renv):
    first = renv.sw.runs["m2", "c3"]
    put(renv.out / "runs" / "c3" / "again.json", first)
    with pytest.raises(SweepLayoutError, match="1 record\\(s\\) are attempt 1"):
        renv.go_retry()


# ---------------------------------------------------------------------------------------------- abandoned/

def _abandon(renv):
    """A half-done earlier try of c2: files in the driver's abandoned/ tree, one of them not even valid JSON."""
    ab = renv.out / "abandoned" / C / "20261126T000000"
    put(ab / "runs" / C / "old-retry-a2.json", agent(C, run_id="old-retry-a2", attempt=2, with_repeat=False,
                                                    model_key="m2", model_id="m2-id", cost=.01, latency=7.0))
    (ab / "records").mkdir(parents=True)
    (ab / "records" / "broken.json").write_text("{ not json", encoding="utf-8")      # reading it would raise
    (renv.out / "abandoned" / "index.jsonl").write_text('{"case": "c2"}\n', encoding="utf-8")
    return ab


def test_abandoned_is_never_read(renv):
    _abandon(renv)
    code, out = renv.go_retry()                   # the broken file under abandoned/ would raise if it were opened
    assert code == 0
    rep = renv.report(out)
    assert not any("abandoned" in k for k in rep["provenance"]["input_files"])
    assert next(r for r in rep["retry_chains"] if r["model_key"] == "m2")["n_retry_runs_loaded"] == 1


@pytest.mark.parametrize("where", ["root", "inside_runs", "inside_abandoned", "records_root"])
def test_an_input_that_reaches_abandoned_is_refused(renv, where):
    ab = _abandon(renv)
    if where == "root":                                   # the driver's root holds abandoned/
        kw = dict(retry_runs=renv.out)
    elif where == "inside_abandoned":
        kw = dict(retry_runs=ab / "runs")
    elif where == "inside_runs":                          # an abandoned/ folder nested under the runs folder
        (renv.out / "runs" / "abandoned").mkdir()
        kw = dict(retry_runs=renv.out / "runs")
    else:
        kw = dict(sweep_verdicts=renv.out)
    args = dict(sweep_verdicts=renv.records, retry_runs=renv.out / "runs", retry_cost_log=renv.cost)
    args.update(kw)
    with pytest.raises(SweepLayoutError, match="abandoned"):
        renv.go(**args)


def test_a_chain_linking_into_abandoned_is_refused(renv):
    # attempt 2's verdict names a previous run that exists only under abandoned/ (never loaded)
    _abandon(renv)
    f = renv.records / C / "retry-c2-a2.a2.opspilot.json"
    d = json.loads(f.read_text())
    d["diagnosis"]["previous_run_id"] = "old-retry-a2"
    f.write_text(json.dumps(d))
    with pytest.raises(ChainError, match="matches no loaded run"):
        renv.go_retry()


def test_a_retry_run_that_names_an_abandoned_path_is_refused(renv):
    f = renv.out / "runs" / C / "retry-c2-a2.json"
    d = json.loads(f.read_text())
    d["notes"] = "continues main_arm_out/abandoned/c2/20261126T000000/runs/c2/old.json"
    f.write_text(json.dumps(d))
    with pytest.raises(ChainError, match="abandoned"):
        renv.go_retry()


def test_a_retry_run_with_no_previous_attempt_is_refused(renv):
    f = renv.out / "runs" / C / "retry-c2-a2.json"
    d = json.loads(f.read_text())
    d["attempt"] = 3                                        # attempt 2 is missing: it sits in abandoned/, not loaded
    f.write_text(json.dumps(d))
    with pytest.raises(ChainError, match="no run for the previous attempt"):
        renv.go_retry()
