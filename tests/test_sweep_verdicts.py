"""G1e sweep-verdicts runner (owner Rohit): opspilot.verifier.sweep_verdicts.

Everything runs in tmp_path: a fake case list (CSV), a fake reserved file pinned in a fake eval
config, and a fake sweep folder built from the hand-made re2-tt-004 run fixture (helpers shared with
tests/test_pilot.py). Synthetic case IDs (the dev guard is patched to accept them), fake checks and a
hand-built BARO ranking. The real reserved file is read only by the CLI refusal test, for case IDs.
No model calls anywhere; two tests make sure the runner cannot make one.
"""
import ast
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from opspilot.audit.log import parse_audit
from opspilot.audit.replay import replay_audit
from opspilot.eval import adapters as ad
from opspilot.eval import io as eval_io
from opspilot.eval.errors import ChainError
from opspilot.eval.io import Record
from opspilot.router.router import make_record
from opspilot.verifier import pilot as P
from opspilot.verifier import sweep_verdicts as SV
from opspilot.verifier.record import (
    CONFIG_PATH,
    CheckResult,
    config_hash,
    validate_verdict_record,
)

from .test_pilot import (
    AGENT_VERSION,
    CASE,
    FAKE_CHECKS,
    HAVE_CASE,
    HAVE_RCAEVAL,
    MK,
    _ranking,
    _run,
    _status_check,
)

ROOT = Path(__file__).resolve().parents[1]
A, B_, R, D, Z = "sv-alpha", "sv-bravo", "sv-reserved", "sv-delta", "sv-zulu"   # synthetic, unit tests only
CASES = [A, B_, R, D]
RES = R                                            # the reserved case in these tests
# Modules that call a model or run the retry loop. The runner must never import them.
FORBIDDEN = ("opspilot.agent.loop", "opspilot.agent.integration", "opspilot.agent.models",
             "opspilot.agent.judge", "opspilot.agent.sweep", "ollama", "openai", "anthropic")


class Env:
    def __init__(self, tmp_path, cases=CASES, reserved=(RES,), models=(MK,)):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.cases = tmp_path / "sweep_cases.csv"
        self.cases.write_text("case_id\n" + "".join(f"{c}\n" for c in cases))
        self.reserved = tmp_path / "reserved_remeasure.json"
        self.reserved.write_text(json.dumps(sorted(reserved)))
        self.eval_cfg = tmp_path / "eval.toml"
        self.eval_cfg.write_text(f'[reserved]\nsha256 = "{hashlib.sha256(self.reserved.read_bytes()).hexdigest()}"\n')
        self.sweep = tmp_path / "sweep-x"
        self.sweep.mkdir()
        (self.sweep / "manifest.json").write_text(json.dumps(
            {"kind": "agent_sweep", "models": [{"key": k} for k in models], "n_cases": len(cases), "repeats": 1,
             "roster_frozen": True, "agent_version": AGENT_VERSION}))
        for mk in models:
            (self.sweep / mk).mkdir()
        self.root = tmp_path / "verifier"
        self.baro_calls = []
        self.top = {}

    def add_run(self, run):
        (self.sweep / run["model_key"] / f"{run['case_id']}.json").write_text(json.dumps(run))

    def fill(self, models=(MK,), cases=CASES):
        for mk in models:
            for c in cases:
                self.add_run(_run(c, model_key=mk))

    def baro(self, case_id, cfg, ctx):
        self.baro_calls.append(case_id)
        return _ranking(case_id, cfg, self.top.get(case_id, "ts-order-service"))

    def kw(self, **over):
        k = {"cases_path": self.cases, "eval_config_path": self.eval_cfg, "reserved_path": self.reserved, "root": self.root,
             "checks": FAKE_CHECKS, "baro": self.baro, "store": P.StoreContext(tools=object())}
        k.update(over)
        return k

    def go(self, model_keys=(MK,), include_reserved=True, **over):
        return SV.run_sweep_verdicts(model_keys=list(model_keys), sweep_dir=self.sweep,
                                     include_reserved=include_reserved, **self.kw(**over))


@pytest.fixture(autouse=True)
def sv_dev_ids(monkeypatch):
    real = eval_io.dev_case_ids()
    monkeypatch.setattr(eval_io, "dev_case_ids", lambda: frozenset(real | {A, B_, R, D, Z}))


def _all_text(res) -> str:
    return "\n".join(p.read_text() for p in (res.out_dir / "summaries").glob("*.json"))


# ---------------------------------------------------------------- choice A: the config


def test_the_default_config_is_the_pilot_config():
    assert SV.CONFIG == P.PILOT_CONFIG
    P.check_pilot_config(SV.CONFIG)


def test_verifier_toml_itself_is_refused(tmp_path):
    env = Env(tmp_path)
    env.fill()
    with pytest.raises(P.PilotError, match="frozen at 0e7d95f3"):   # the pilot config is frozen (PR #78)
        env.go(config_path=CONFIG_PATH)
    assert env.baro_calls == [] and not env.root.exists()


def test_why_choice_a_the_main_config_breaks_the_reports_chain_rule():
    # With max_retries = 2 a rejected attempt 1 is sent_back; with no attempt 2 in the sweep, the Gate 1
    # report's R3 check (Sonika's adapters._check_chains) raises. With the pilot config it is final.
    run = _run(A)
    fail = [CheckResult(check_id=c, status="fail" if c == "check1" else "pass", reason="fake", evidence_ids_used=[],
                        missing_evidence=[]) for c in ("check1", "check2", "check3")]
    runs = ad.parse_agent_runs([Record("run.json", run)])
    c5 = CheckResult(check_id="check5", status="abstain", reason="fake", evidence_ids_used=[], missing_evidence=[])
    main = make_record(run, [*fail, c5], previous_run_id=None, config_path=CONFIG_PATH).model_dump()   # D15: + check 5
    assert main["router"]["action"] == "sent_back"
    with pytest.raises(ChainError, match="sent_back but has no successor"):
        ad._check_chains([ad._parse_verdict(Record("v.json", main), current_config=CONFIG_PATH)],
                         {r.run_id: r for r in runs}, runs)
    pilot = make_record(run, fail, previous_run_id=None, config_path=P.PILOT_CONFIG).model_dump()
    assert pilot["router"] == {"action": "final", "feedback": None}


# ---------------------------------------------------------------- choice B: reserved cases


def test_reserved_cases_are_refused_without_the_flag(tmp_path):
    env = Env(tmp_path)
    env.fill()
    with pytest.raises(SV.SweepVerdictsError, match=r"1 of the 4 cases are in the reserved.*include-reserved") as ei:
        env.go(include_reserved=False)
    assert RES not in str(ei.value)
    assert env.baro_calls == [] and not env.root.exists()


def test_the_reserved_check_comes_first(tmp_path):
    env = Env(tmp_path)
    env.reserved.unlink()
    env.cases.unlink()
    with pytest.raises(Exception, match="does not exist"):
        env.go()
    assert not env.root.exists()


def test_no_reserved_case_without_the_flag_runs(tmp_path):
    env = Env(tmp_path, reserved=[Z])
    env.fill()
    res = env.go(include_reserved=False)
    assert res.summaries[MK]["reserved"] == {**res.summaries[MK]["reserved"], "included": False, "n_cases": 0}


def test_with_the_flag_reserved_cases_are_judged_but_only_counted(tmp_path):
    env = Env(tmp_path)
    env.fill(cases=[A, B_, R])                         # c4: no stored run
    res = env.go()
    s = res.summaries[MK]
    assert (s["n_cases"], s["n_judged"], s["n_no_stored_run"], s["n_not_submitted"]) == (4, 3, 1, 0)
    assert s["reserved"] == {"included": True, "n_cases": 1, "n_judged": 1, "n_not_submitted": 0,
                             "n_no_stored_run": 0, "note": s["reserved"]["note"]}
    assert [r["case_id"] for r in s["rows"]] == [A, B_]
    assert s["verdict_counts"]["opspilot"]["accept"] == 3       # the reserved case counts in the totals
    assert RES not in _all_text(res)
    # Its records are written: R5 needs a record for every submitted diagnosis.
    assert len(list((res.verdicts_dir / MK / RES).glob("*.json"))) == 2
    assert (res.ranker_output_dir / f"{RES}.ranker_output.json").is_file()


def test_reserved_not_submitted_and_missing_runs_are_only_counted(tmp_path):
    env = Env(tmp_path, reserved=[R, D])
    env.fill(cases=[A, B_])
    env.add_run(_run(R, status="turn_limit"))
    s = env.go().summaries[MK]
    assert s["n_not_submitted"] == 1 and s["n_no_stored_run"] == 1
    assert s["not_submitted"] == [] and s["no_stored_run"] == []
    assert (s["reserved"]["n_not_submitted"], s["reserved"]["n_no_stored_run"]) == (1, 1)


def test_an_error_on_a_reserved_case_does_not_name_it(tmp_path):
    env = Env(tmp_path)
    env.fill()
    env.add_run(_run(RES, attempt=2))
    with pytest.raises(SV.SweepVerdictsError, match=r"a reserved case \(case 4 of 4.*attempt = 2") as ei:
        env.go()
    assert RES not in str(ei.value) and ei.value.__cause__ is None and ei.value.__suppress_context__
    assert not env.root.exists()


def test_an_error_on_another_case_names_it(tmp_path):
    env = Env(tmp_path)
    env.fill()
    env.add_run(_run(B_, repeat=2))
    with pytest.raises(P.PilotError, match=f"{B_}.*repeat = 2"):
        env.go()


def test_the_reserved_list_changing_mid_run_refuses(tmp_path, monkeypatch):
    env = Env(tmp_path)
    env.fill()
    n, real = [], P.load_reserved

    def flaky(*a):
        n.append(1)
        return real(*a) if len(n) < 3 else frozenset({A})
    monkeypatch.setattr(P, "load_reserved", flaky)
    with pytest.raises(SV.SweepVerdictsError, match="reserved list changed"):
        env.go()
    assert not env.root.exists()


def test_the_cli_prints_counts_only(tmp_path, monkeypatch, capsys):
    env = Env(tmp_path)
    env.fill()
    real = SV.run_sweep_verdicts
    monkeypatch.setattr(SV, "run_sweep_verdicts", lambda **k: real(**{**k, **env.kw(cases_path=k["cases_path"])}))
    assert SV.main(["--model-key", MK, "--sweep-dir", str(env.sweep), "--cases", str(env.cases), SV.INCLUDE_FLAG]) == 0
    out, err = capsys.readouterr()
    assert RES not in out + err and A not in out
    by = json.loads(out)["by_model"][MK]
    assert by["n_judged"] == 4 and by["reserved"]["n_judged"] == 1


def test_the_real_cli_refuses_the_real_sweep_list_without_the_flag(tmp_path):
    # Real reserved file and real dev_sweep60.csv (case IDs only): 7 of the 60 are reserved.
    p = subprocess.run([sys.executable, "-m", "opspilot.verifier.sweep_verdicts", "--model-key", MK, "--sweep-dir",
                        str(tmp_path)], check=False, capture_output=True, text=True, cwd=ROOT,
                       env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert p.returncode == 2 and "REFUSED" in p.stderr and "include-reserved-for-measurement" in p.stderr, p.stderr
    reserved = set(json.loads((ROOT / "splits" / "reserved_remeasure.json").read_text()))
    assert not any(c in p.stderr + p.stdout for c in reserved)


# ---------------------------------------------------------------- repeat 1, attempt 1 only


@pytest.mark.parametrize("over, match", [({"attempt": 2}, "attempt = 2"), ({"repeat": 2}, "repeat = 2"),
                                         ({"attempt": None}, "no 'attempt'"), ({"repeat": None}, "no 'repeat'"),
                                         ({"agent_version": "0.0.0"}, "agent_version")])
def test_a_run_that_is_not_repeat_1_attempt_1_is_refused(tmp_path, over, match):
    env = Env(tmp_path)
    env.fill()
    run = _run(A)
    for k, v in over.items():
        run.pop(k) if v is None else run.__setitem__(k, v)
    env.add_run(run)
    with pytest.raises(P.PilotError, match=match):
        env.go()
    assert not env.root.exists()


@pytest.mark.parametrize("name", [f"{A}.r2.json", f"{Z}.json", f"sub/{A}.json"])
def test_a_repeat_or_stray_file_in_a_model_folder_is_refused(tmp_path, name):
    env = Env(tmp_path)
    env.fill()
    f = env.sweep / MK / name
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(_run(A)))
    with pytest.raises(SV.SweepVerdictsError, match="not an attempt-1, repeat-1 run"):
        env.go()
    assert env.baro_calls == []


def test_there_is_no_repeat_or_attempt_option():
    for opt in ("--repeat", "--attempt"):
        with pytest.raises(SystemExit):
            SV.main(["--model-key", MK, "--sweep-dir", ".", opt, "2"])


# ---------------------------------------------------------------- no model call, no retry


def test_the_runner_imports_no_model_or_retry_code():
    for path in (Path(SV.__file__), Path(P.__file__)):
        names = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module:
                names |= {node.module} | {f"{node.module}.{a.name}" for a in node.names}
            elif isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
        assert not any(n == f or n.startswith(f + ".") for n in names for f in FORBIDDEN), (path, names)
        assert "run_retry_loop" not in path.read_text()


def test_a_run_makes_no_model_call_and_no_retry(tmp_path, monkeypatch):
    for m in FORBIDDEN:                                   # importing any of them now raises ImportError
        monkeypatch.setitem(sys.modules, m, None)

    def no_network(*a, **k):
        raise AssertionError("the sweep-verdicts runner opened a network connection")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    env = Env(tmp_path)
    env.fill()
    res = env.go(checks={**FAKE_CHECKS, "check1": _status_check("check1", "fail")})     # every opspilot -> reject
    for f in res.verdicts_dir.rglob("*.json"):
        rec = json.loads(f.read_text())
        assert rec["router"] == {"action": "final", "feedback": None} and rec["diagnosis"]["attempt"] == 1
    logs = sorted((res.out_dir / "audit" / MK).rglob("*.jsonl"))
    assert len(logs) == 4
    for log in logs:
        events = [e["event"] for e in parse_audit(log).events]
        assert events == ["loop_start", "attempt", "checks", "verdict", "loop_end"]      # no "retry"


# ---------------------------------------------------------------- outputs and the Gate 1 report


def test_layout_one_config_hash_and_shared_rankers(tmp_path):
    env = Env(tmp_path, models=("m1", "m2", "m3"))
    env.fill(models=("m1", "m2", "m3"))
    env.top[B_] = "ts-route-service"
    res = env.go(model_keys=["m1", "m2", "m3"])
    sha = config_hash(P.PILOT_CONFIG)
    assert res.out_dir == env.root / "sweep_verdicts" / f"sweep-x-{sha[:12]}"
    assert env.baro_calls == sorted(CASES)                         # once per case, shared by the three models
    assert (res.out_dir / "configs" / f"{sha}.toml").is_file()
    assert sorted(p.name for p in (res.out_dir / "summaries").iterdir()) == ["m1.json", "m2.json", "m3.json"]
    assert len(list((res.out_dir / "rankers" / "ranking").glob("*.ranking.json"))) == 4
    ro = sorted(res.ranker_output_dir.glob("*.json"))
    assert [p.name for p in ro] == [f"{c}.ranker_output.json" for c in sorted(CASES)]
    vfiles = sorted(res.verdicts_dir.rglob("*.json"))
    assert len(vfiles) == 3 * 4 * 2
    for f in vfiles:
        rec = json.loads(f.read_text())
        assert rec["versions"]["verifier_config_sha256"] == sha
        assert validate_verdict_record(rec, P.PILOT_CONFIG) == []
    assert not (env.root / "records").exists() and not (res.out_dir / "verdicts" / "summary.json").exists()


def test_the_reports_adapters_accept_the_outputs(tmp_path):
    # The same adapters the Gate 1 report uses for --sweep-verdicts and --ranker-dir (R1, R3, R5, R6, §8,
    # schema and validator against the archived config; ranker schema and coverage).
    env = Env(tmp_path, models=("m1", "m2"))
    env.fill(models=("m1", "m2"), cases=[A, B_, D])
    env.add_run(_run(R, model_key="m1"))
    env.add_run(_run(R, model_key="m2", status="turn_limit"))
    env.top[B_] = "ts-route-service"
    res = env.go(model_keys=["m1", "m2"], checks={**FAKE_CHECKS, "check2": _status_check("check2", "fail")})
    runs = ad.parse_agent_runs([Record(str(p), json.loads(p.read_text()))
                                for mk in ("m1", "m2") for p in (env.sweep / mk).glob("*.json")])
    recs = [Record(str(p), json.loads(p.read_text())) for p in res.verdicts_dir.rglob("*.json")]
    rows = ad.verdict_rows(recs, runs, CASES, config_archive_dir=res.out_dir / "configs",
                           verifier_config=P.PILOT_CONFIG)
    assert {r.arm for r in rows} >= {"opspilot", "baro_filter"}
    rrecs = [Record(str(p), json.loads(p.read_text())) for p in res.ranker_output_dir.glob("*.json")]
    valid = {c: ["ts-order-service", "ts-route-service"] for c in CASES}
    assert len(ad.ranker_rows(rrecs, CASES, valid)) == 4


def test_outputs_are_written_once(tmp_path):
    env = Env(tmp_path, models=("m1", "m2"))
    env.fill(models=("m1", "m2"))
    env.go(model_keys=["m1"])
    with pytest.raises(SV.SweepVerdictsError, match="already exists"):
        env.go(model_keys=["m1"])
    env.go(model_keys=["m2"])                                  # rankers reused (equal apart from produced_at)
    env.top[A] = "ts-route-service"
    env.fill(models=("m1",))
    manifest = json.loads((env.sweep / "manifest.json").read_text())
    manifest["models"].append({"key": "m3"})
    (env.sweep / "manifest.json").write_text(json.dumps(manifest))
    (env.sweep / "m3").mkdir()
    env.fill(models=("m3",))
    with pytest.raises(P.PilotError, match="differs from this run's BARO output"):
        env.go(model_keys=["m3"])


def test_a_config_change_mid_run_refuses_before_writing(tmp_path):
    from opspilot.verifier import baro as B
    cfg = tmp_path / "pilot.toml"
    cfg.write_bytes(P.PILOT_CONFIG.read_bytes())
    env = Env(tmp_path)
    env.fill()

    def edit(case_id, run, cfg_path, ctx):
        Path(cfg_path).write_text(Path(cfg_path).read_text().replace("send_back = [\"reject\"]", "send_back = []", 1))
        return _status_check("check3")(case_id, run, cfg_path, ctx)
    with pytest.raises(P.PilotError, match="another config hash|changed during the run"):
        env.go(config_path=cfg, baro_config=B.load_baro_config(cfg), checks={**FAKE_CHECKS, "check3": edit})
    assert not env.root.exists()


def test_the_audit_log_replays_the_opspilot_record(tmp_path):
    env = Env(tmp_path, cases=[A], reserved=())
    env.fill(cases=[A])
    res = env.go()
    (log,) = sorted((res.out_dir / "audit" / MK).rglob("*.jsonl"))
    rep = replay_audit(log, tmp_path / "replay", originals_dir=res.verdicts_dir / MK, store=tmp_path / "no-store")
    (att,) = rep.attempts
    assert rep.complete and att.diffs == [] and att.original_path and att.replay_path, rep


def test_the_real_sweep_case_list_loads():
    ids = SV.load_cases(SV.SWEEP_CASES)
    assert len(ids) == 60 and ids == sorted(set(ids))


@pytest.mark.skipif(not (HAVE_CASE and HAVE_RCAEVAL), reason=f"needs {CASE} ingested and RCAEval installed")
def test_re2_tt_004_real_checks_and_baro(tmp_path):
    # Real checks 1-3 and real BARO on the inspected, non-reserved re2-tt-004 (not a sweep case).
    env = Env(tmp_path, cases=[CASE], reserved=())
    env.add_run(_run(CASE))
    res = SV.run_sweep_verdicts(model_keys=[MK], sweep_dir=env.sweep, cases_path=env.cases,
                                eval_config_path=env.eval_cfg, reserved_path=env.reserved, root=env.root)
    assert res.summaries[MK]["n_judged"] == 1
    for f in res.verdicts_dir.rglob("*.json"):
        rec = json.loads(f.read_text())
        assert validate_verdict_record(rec, P.PILOT_CONFIG) == [] and rec["router"]["action"] == "final"
    assert (res.ranker_output_dir / f"{CASE}.ranker_output.json").is_file()


def test_the_report_finds_the_archived_config_through_OPSPILOT_VERIFIER_DIR(tmp_path, monkeypatch):
    # #63 review: the report resolves a record's config hash in $OPSPILOT_VERIFIER_DIR/configs (else
    # data/verifier/configs), never in <out>/configs. With OPSPILOT_VERIFIER_DIR=<out>, as SWEEP_VERDICTS.md
    # says, it finds the archived pilot config; data/verifier/configs is pointed at an empty folder, so no
    # copy there can mask a failure. config_archive_dir is not passed: the gate1_report CLI never passes it.
    from opspilot.eval import verifier_config as VC
    from opspilot.eval.errors import RecordError
    env = Env(tmp_path, models=("m1",))
    env.fill(models=("m1",))
    res = env.go(model_keys=["m1"])
    sha = config_hash(P.PILOT_CONFIG)
    assert (res.out_dir / "configs" / f"{sha}.toml").is_file()
    empty = tmp_path / "default-verifier-root"
    monkeypatch.setattr(VC, "DEFAULT_ROOT", empty)
    assert not (empty / "configs" / f"{sha}.toml").exists()
    assert config_hash(CONFIG_PATH) != sha                  # no fallback to configs/verifier.toml either
    runs = ad.parse_agent_runs([Record(str(p), json.loads(p.read_text())) for p in (env.sweep / "m1").glob("*.json")])
    recs = [Record(str(p), json.loads(p.read_text())) for p in res.verdicts_dir.rglob("*.json")]

    monkeypatch.delenv(VC.ARCHIVE_ENV, raising=False)
    with pytest.raises((RecordError, VC.VerifierConfigError), match=f"no verifier config for hash {sha}"):
        ad.verdict_rows(recs, runs, CASES)
    monkeypatch.setenv(VC.ARCHIVE_ENV, str(res.out_dir))
    assert VC.resolve_verifier_config(sha) == res.out_dir / "configs" / f"{sha}.toml"
    rows = ad.verdict_rows(recs, runs, CASES)
    assert {r.verifier_config_sha256 for r in rows if r.arm in ("opspilot", "baro_filter")} == {sha}


def test_every_listed_case_is_ranked_even_when_no_model_submits(tmp_path):
    # The first real run ranked only cases some model had submitted for, and left 10 of 60 unranked; the
    # report's --ranker-dir needs ranker output for every case (adapters.ranker_rows, MissingRecordError).
    env = Env(tmp_path, models=("m1", "m2"))
    env.fill(models=("m1", "m2"), cases=[A, R])
    env.add_run(_run(B_, model_key="m1", status="turn_limit"))     # B_: no model submits (one never stored)
    env.add_run(_run(D, model_key="m1", status="max_tokens"))      # D: no model submits
    env.add_run(_run(D, model_key="m2", status="api_error"))
    res = env.go(model_keys=["m1", "m2"])
    assert env.baro_calls == sorted(CASES)                         # once per case, B_ and D included
    assert sorted(p.name for p in res.ranker_output_dir.glob("*.json")) == [f"{c}.ranker_output.json" for c in sorted(CASES)]
    assert all(s["n_cases_ranked"] == 4 and s["n_judged"] == 2 for s in res.summaries.values())
    assert not list(res.verdicts_dir.rglob(f"{B_}/*.json")) and not list(res.verdicts_dir.rglob(f"{D}/*.json"))
    rrecs = [Record(str(p), json.loads(p.read_text())) for p in res.ranker_output_dir.glob("*.json")]
    valid = {c: ["ts-order-service", "ts-route-service"] for c in CASES}
    assert len(ad.ranker_rows(rrecs, CASES, valid)) == 4         # the report's coverage check passes


def test_a_baro_error_on_a_reserved_case_does_not_name_it(tmp_path):
    env = Env(tmp_path)
    env.fill()

    def boom(case_id, cfg, ctx):
        if case_id == R:
            raise RuntimeError(f"BARO failed on {case_id} at /store/case_id={case_id}")
        return env.baro(case_id, cfg, ctx)
    with pytest.raises(SV.SweepVerdictsError, match=r"a reserved case \(case 4 of 4.*BARO failed") as ei:
        env.go(baro=boom)
    assert R not in str(ei.value) and not env.root.exists()


def test_an_unranked_case_means_nothing_is_written(tmp_path, monkeypatch):
    # Guard behind the fix: if any listed case ends up without a BARO ranking, nothing is written.
    env = Env(tmp_path)
    env.fill(cases=[B_, R, D])
    env.add_run(_run(A, status="turn_limit"))                     # A is never judged, so only step 5a ranks it
    real = SV._Judge.rank
    monkeypatch.setattr(SV._Judge, "rank", lambda self, cid: None if cid == A else real(self, cid))
    with pytest.raises(SV.SweepVerdictsError, match="1 listed case.*no BARO ranking"):
        env.go()
    assert not env.root.exists()


# ---------------------------------------------------------------- Stage 2 modes (D15 (5)): full_system, baro_filter

from opspilot.verifier.record import configured_checks

FULL = ["check1", "check2", "check3", "check4", "check5", "check7"]
FULL_CHECKS = {c: _status_check(c) for c in FULL}


def test_committed_configs_list_the_d15_checks():
    assert configured_checks(CONFIG_PATH)["opspilot"] == ["check1", "check2", "check3", "check5"]   # main arm
    assert configured_checks(P.FULL_SYSTEM_CONFIG)["opspilot"] == FULL                             # full system
    assert configured_checks(P.PILOT_CONFIG)["opspilot"] == ["check1", "check2", "check3"]         # G1e prototype (D12)
    assert {configured_checks(p)["baro_filter"][0] for p in (CONFIG_PATH, P.FULL_SYSTEM_CONFIG, P.PILOT_CONFIG)} == \
        {"baro_agreement"}


def test_committed_full_system_config_is_verifier_toml_with_two_changes():
    import tomllib
    P.check_full_system_config(P.FULL_SYSTEM_CONFIG, CONFIG_PATH)
    with open(P.FULL_SYSTEM_CONFIG, "rb") as fh:
        full = tomllib.load(fh)
    with open(CONFIG_PATH, "rb") as fh:
        main = tomllib.load(fh)
    assert full["router"]["max_retries"] == 0 and main["router"]["max_retries"] == 2
    assert config_hash(P.FULL_SYSTEM_CONFIG) not in (config_hash(CONFIG_PATH), config_hash(P.PILOT_CONFIG))


@pytest.mark.parametrize("old, new, match", [
    ("robust_z_k = 3.5", "robust_z_k = 4.0", r"sections differ.*'onset'"),
    ("\nmax_retries = 0\n", "\nmax_retries = 2\n", r"max_retries must be 0"),
    ('"check4", "check5", "check7"]', '"check5", "check7"]', r"opspilot must be"),
])
def test_a_drifted_full_system_config_is_refused(tmp_path, old, new, match):
    text = P.FULL_SYSTEM_CONFIG.read_text()
    assert old in text
    bad = tmp_path / "full.toml"
    bad.write_text(text.replace(old, new, 1))
    with pytest.raises(P.PilotError, match=match):
        P.check_full_system_config(bad, CONFIG_PATH)


def test_the_pilot_stays_frozen_at_0e7d95f3_with_checks_1_3(tmp_path):
    # The pilot (G1e prototype, D12) is frozen at this exact hash (PR #78), whatever verifier.toml's main arm lists.
    assert config_hash(P.PILOT_CONFIG) == "0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55"
    assert config_hash(P.PILOT_CONFIG) not in (config_hash(CONFIG_PATH), config_hash(P.FULL_SYSTEM_CONFIG))
    text = P.PILOT_CONFIG.read_text()
    four = tmp_path / "pilot4.toml"
    four.write_text(text.replace('opspilot = ["check1", "check2", "check3"]',
                                 'opspilot = ["check1", "check2", "check3", "check5"]', 1))
    with pytest.raises(P.PilotError, match=r"frozen at 0e7d95f3"):
        P.check_pilot_config(four)


@pytest.mark.parametrize("arms, variant, match", [
    (["opspilot"], None, "not a mode"),
    (["baro_filter"], "full_system", "not a mode"),
    (["opspilot", "baro_filter"], "full_system", "not a mode"),
    (None, "baro_onset", "variant must be"),
])
def test_only_the_three_modes_exist(arms, variant, match):
    with pytest.raises(SV.SweepVerdictsError, match=match):
        SV.resolve_mode(arms, variant)


def test_variant_and_arms_are_exclusive_on_the_cli():
    with pytest.raises(SystemExit):
        SV.main(["--model-key", MK, "--sweep-dir", ".", "--variant", "full_system", "--arms", "baro_filter"])


def _go_full(env, **kw):
    return env.go(variant="full_system", **{"checks": FULL_CHECKS, **kw})


def test_full_system_stamps_the_variant_in_its_own_folder_with_no_baro(tmp_path):
    env = Env(tmp_path, models=("m1", "m2"))
    env.fill(models=("m1", "m2"))
    res = _go_full(env, model_keys=["m1", "m2"])
    sha = config_hash(P.FULL_SYSTEM_CONFIG)
    assert res.out_dir == env.root / "sweep_verdicts" / f"sweep-x-full_system-{sha[:12]}"
    assert env.baro_calls == [] and not (res.out_dir / "rankers").exists()          # no BARO at all
    files = sorted(res.verdicts_dir.rglob("*.json"))
    assert len(files) == 2 * 4 and all(f.name.endswith(".a1.opspilot.full_system.json") for f in files)
    for f in files:
        rec = json.loads(f.read_text())
        assert rec["arm"] == "opspilot" and rec["variant"] == "full_system"
        assert [c["check_id"] for c in rec["checks"]] == FULL
        assert rec["versions"]["verifier_config_sha256"] == sha and rec["router"] == {"action": "final", "feedback": None}
        assert validate_verdict_record(rec, P.FULL_SYSTEM_CONFIG) == []
    # Archived beside the outputs and in <verifier dir>/configs, where the retry loop archives verifier.toml.
    assert (res.out_dir / "configs" / f"{sha}.toml").is_file() and (env.root / "configs" / f"{sha}.toml").is_file()
    s = res.summaries["m1"]
    assert (s["variant"], s["arms"], s["n_cases_ranked"], s["ranker_output_dir"]) == ("full_system", ["opspilot"], 0, None)
    assert list(s["verdict_counts"]) == ["opspilot"] and s["checks"] == {"opspilot": FULL}


def test_full_system_rejected_is_final_not_sent_back(tmp_path):
    env = Env(tmp_path)
    env.fill()
    res = _go_full(env, checks={**FULL_CHECKS, "check4": _status_check("check4", "fail")})
    recs = [json.loads(f.read_text()) for f in res.verdicts_dir.rglob("*.json")]
    assert {r["verdict"] for r in recs} == {"reject"} and {r["router"]["action"] for r in recs} == {"final"}


@pytest.mark.parametrize("cfg", ["pilot", "main"])
def test_full_system_refuses_another_config(tmp_path, cfg):
    env = Env(tmp_path)
    env.fill()
    with pytest.raises(P.PilotError, match="not a full-system copy"):
        _go_full(env, config_path=P.PILOT_CONFIG if cfg == "pilot" else CONFIG_PATH)
    assert not env.root.exists()


def test_full_system_still_checks_reserved_cases_first(tmp_path):
    env = Env(tmp_path)
    env.fill()
    with pytest.raises(SV.SweepVerdictsError, match="reserved re-measurement groups"):
        _go_full(env, include_reserved=False)
    assert not env.root.exists()


def test_full_system_audit_log_replays_with_the_variant(tmp_path):
    env = Env(tmp_path, cases=[A], reserved=())
    env.fill(cases=[A])
    res = _go_full(env)
    (log,) = sorted((res.out_dir / "audit" / MK).rglob("*.jsonl"))
    assert parse_audit(log).events[0]["variant"] == "full_system"
    rep = replay_audit(log, tmp_path / "replay", originals_dir=res.verdicts_dir / MK, store=tmp_path / "no-store")
    (att,) = rep.attempts
    assert rep.complete and att.diffs == [] and att.replay_path.endswith(".opspilot.full_system.json"), rep
    assert json.loads(Path(att.replay_path).read_text())["variant"] == "full_system"


def test_the_audit_log_refuses_a_record_of_another_variant(tmp_path):
    from opspilot.audit.log import AuditLog
    from opspilot.router.router import load_router_config
    run = _run(A)
    checks = [CheckResult(check_id=c, status="pass", reason="fake", evidence_ids_used=[], missing_evidence=[]) for c in FULL]
    rec = make_record(run, checks, previous_run_id=None, config_path=P.FULL_SYSTEM_CONFIG, variant="full_system")
    log = AuditLog(A, root=tmp_path, config_path=P.FULL_SYSTEM_CONFIG)              # variant None = main
    log.loop_start(load_router_config(P.FULL_SYSTEM_CONFIG))
    with pytest.raises(ValueError, match="variant None got a record for variant 'full_system'"):
        log.write_record(rec)


@pytest.mark.parametrize("bad", ["", "main", 3])
def test_make_record_refuses_a_bad_variant(bad):
    checks = [CheckResult(check_id=c, status="pass", reason="fake", evidence_ids_used=[], missing_evidence=[]) for c in FULL]
    with pytest.raises(ValueError, match="variant must be None"):
        make_record(_run(A), checks, previous_run_id=None, config_path=P.FULL_SYSTEM_CONFIG, variant=bad)


def test_baro_filter_mode_writes_rankers_and_records_under_the_main_hash(tmp_path):
    env = Env(tmp_path, models=("m1", "m2"))
    env.fill(models=("m1", "m2"))
    env.top[B_] = "ts-route-service"
    res = env.go(model_keys=["m1", "m2"], arms=["baro_filter"], checks={})
    sha = config_hash(CONFIG_PATH)
    assert res.out_dir == env.root / "sweep_verdicts" / f"sweep-x-baro_filter-{sha[:12]}"
    assert env.baro_calls == sorted(CASES)
    recs = [json.loads(f.read_text()) for f in res.verdicts_dir.rglob("*.json")]
    assert len(recs) == 2 * 4 and {r["arm"] for r in recs} == {"baro_filter"} and {r["variant"] for r in recs} == {None}
    assert {r["versions"]["verifier_config_sha256"] for r in recs} == {sha}
    ro = [json.loads(p.read_text()) for p in res.ranker_output_dir.glob("*.json")]
    assert len(ro) == 4 and {r["versions"]["config_sha256"] for r in ro} == {sha}
    assert not list(res.out_dir.rglob("*.opspilot*.json")) and not (res.out_dir / "audit").exists()
    assert (env.root / "configs" / f"{sha}.toml").is_file()
    assert res.summaries["m1"]["arms"] == ["baro_filter"] and list(res.summaries["m1"]["verdict_counts"]) == ["baro_filter"]


def test_baro_filter_mode_refuses_any_config_but_the_main_one(tmp_path):
    env = Env(tmp_path)
    env.fill()
    with pytest.raises(SV.SweepVerdictsError, match="main config"):
        env.go(arms=["baro_filter"], config_path=P.PILOT_CONFIG)
    assert env.baro_calls == [] and not env.root.exists()


def test_the_stage2_modes_make_no_model_call(tmp_path, monkeypatch):
    for m in FORBIDDEN:
        monkeypatch.setitem(sys.modules, m, None)

    def no_network(*a, **k):
        raise AssertionError("the sweep-verdicts runner opened a network connection")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    env = Env(tmp_path)
    env.fill()
    _go_full(env, checks={**FULL_CHECKS, "check1": _status_check("check1", "fail")})
    env.go(arms=["baro_filter"], checks={})
    logs = sorted(env.root.rglob("*.jsonl"))
    assert len(logs) == 4
    assert all([e["event"] for e in parse_audit(log).events] == ["loop_start", "attempt", "checks", "verdict", "loop_end"]
               for log in logs)


@pytest.mark.skipif(not hasattr(ad, "verifier_group_versions"),
                    reason="needs Sonika's per-(arm, variant) hash check (#90) on this branch")
def test_the_harness_reads_main_baro_filter_and_full_system_together(tmp_path, monkeypatch):
    # #90: one hash per (arm, variant). Main opspilot (as the retry loop makes it, verifier.toml), baro_filter and
    # rankers (--arms baro_filter, verifier.toml) and the full-system variant (its own config) in one record set.
    from opspilot.eval import verifier_config as VC
    env = Env(tmp_path, cases=[A, B_], reserved=())
    env.fill(cases=[A, B_])
    bf = env.go(arms=["baro_filter"], checks={})
    full = _go_full(env)
    main_recs = []
    for c in (A, B_):
        run = _run(c)
        checks = [CheckResult(check_id=i, status="pass", reason="fake", evidence_ids_used=[], missing_evidence=[])
                  for i in configured_checks(CONFIG_PATH)["opspilot"]]
        rec = make_record(run, checks, previous_run_id=None, config_path=CONFIG_PATH).model_dump()
        assert rec["router"]["action"] == "final"                         # accept is final under max_retries = 2
        main_recs.append(Record(f"main-{c}.json", rec))
    monkeypatch.setenv(VC.ARCHIVE_ENV, str(env.root))                    # <verifier dir>: every hash archived there
    runs = ad.parse_agent_runs([Record(str(p), json.loads(p.read_text())) for p in (env.sweep / MK).glob("*.json")])
    recs = main_recs + [Record(str(p), json.loads(p.read_text()))
                        for p in (*bf.verdicts_dir.rglob("*.json"), *full.verdicts_dir.rglob("*.json"))]
    rows = ad.verdict_rows(recs, runs, [A, B_])
    groups = ad.verifier_group_versions(rows)
    assert {k: v[1] for k, v in groups.items()} == {("baro_filter", None): config_hash(CONFIG_PATH),
                                                     ("opspilot", None): config_hash(CONFIG_PATH),
                                                     ("opspilot", "full_system"): config_hash(P.FULL_SYSTEM_CONFIG)}
    rrecs = [Record(str(p), json.loads(p.read_text())) for p in bf.ranker_output_dir.glob("*.json")]
    ad.check_ranker_config_hashes(rrecs, rows)                            # no MixedVersionError
