"""Pilot runner (task 1.7, owner Rohit): opspilot.verifier.pilot.

Everything runs in tmp_path: a fake splits/pilot_cases.json, a fake reserved file with its hash in a
fake eval config, and a fake sweep folder built from the hand-made re2-tt-004 run fixture. The real
pilot list, reserved file and dev split are never drawn from (the runner never draws at all). The
unit tests use synthetic case IDs (the dev-case guard is patched to accept them), fake checks and a
hand-built BARO ranking. The end-to-end test with the real checks and real BARO skips unless
re2-tt-004 is ingested and RCAEval is installed. No model calls anywhere.
"""
import hashlib
import json
import tomllib
from pathlib import Path

import pytest

from opspilot.audit.config_archive import archived_config
from opspilot.eval import io as eval_io
from opspilot.eval.errors import ConfigUnsetError, ReservedFileError
from opspilot.ingest import config as ingest_config
from opspilot.verifier import baro as B
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, CheckResult, config_hash, validate_verdict_record

ROOT = Path(__file__).resolve().parents[1]
RUN_FIXTURE = ROOT / "tests" / "fixtures" / "verifier" / "joinable" / "re2-tt-004" / "agent_run.a1.json"
CASE = "re2-tt-004"
MK = "example"                       # the fixture's model_key
SYNTH = ["c1", "c2", "c3", "c4"]     # synthetic case IDs, unit tests only
HAVE_CASE = (ingest_config.STORE_DIR / "cases" / f"case_id={CASE}").exists()
try:
    import RCAEval  # noqa: F401
    HAVE_RCAEVAL = True
except ImportError:
    HAVE_RCAEVAL = False


# ---------------------------------------------------------------- helpers


@pytest.fixture(autouse=True)
def dev_ids(monkeypatch):
    real = eval_io.dev_case_ids()
    monkeypatch.setattr(eval_io, "dev_case_ids", lambda: frozenset(real | set(SYNTH)))


@pytest.fixture(scope="module")
def bcfg():
    return B.load_baro_config(P.PILOT_CONFIG)


def _run(case_id, *, model_key=MK, attempt=1, status="submitted", rc="ts-order-service"):
    with open(RUN_FIXTURE, encoding="utf-8") as fh:
        run = json.load(fh)
    run.update(case_id=case_id, run_id=f"run-{model_key}-{case_id}-a{attempt}", model_key=model_key,
               attempt=attempt, status=status)
    if status != "submitted":
        run["diagnosis"] = None
    else:
        run["diagnosis"]["case_id"] = case_id
        run["diagnosis"]["root_cause"]["service"] = rc
    return run


def _ranking(case_id, cfg, top="ts-order-service"):
    services = [top, "ts-route-service"] if top != "ts-route-service" else [top, "ts-order-service"]
    sr = [{"rank": i, "service": s, "best_column": f"{s}_cpu", "score": 10.0 / i,
           "peak_evidence_id": f"{case_id}/K/{100 + i}", "not_a_service": False}
          for i, s in enumerate(services, start=1)]
    return {"format_version": B.RANKING_FORMAT_VERSION, "case_id": case_id, "dataset": "RE2", "system": "TT",
            "implementation": cfg.implementation_block, "valid_services": sorted(services),
            "input": {}, "column_ranking": [], "service_ranking": sr, "ties": [], "status": "ok",
            "reason": None, "missing_evidence": [],
            "versions": {"ranker_version": B.RANKER_VERSION, "verifier_config_sha256": cfg.config_sha256,
                         "store_schema_version": ingest_config.SCHEMA_VERSION},
            "produced_at": "2026-11-12T00:00:00+00:00"}


def _passing(check_id):
    def fn(case_id, run, cfg_path, ctx):
        return CheckResult(check_id=check_id, status="pass", reason="fake", evidence_ids_used=[], missing_evidence=[])
    return fn


class Env:
    """A tmp_path world: pilot list, reserved file + eval config, sweep folder, output root."""

    def __init__(self, tmp_path, cases, reserved=(), *, eval_sha="match"):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.tmp = tmp_path
        self.pilot = tmp_path / "pilot_cases.json"
        self.pilot.write_text(json.dumps(list(cases)))
        self.reserved = tmp_path / "reserved_remeasure.json"
        self.reserved.write_text(json.dumps(sorted(reserved)))
        sha = hashlib.sha256(self.reserved.read_bytes()).hexdigest()
        self.eval_cfg = tmp_path / "eval.toml"
        body = {"match": f'[reserved]\nsha256 = "{sha}"\n', "unset": "", "wrong": f'[reserved]\nsha256 = "{"0" * 64}"\n'}
        self.eval_cfg.write_text(body[eval_sha])
        self.sweep = tmp_path / "sweep"
        self.sweep.mkdir()
        self.root = tmp_path / "verifier"
        self.baro_calls = []
        self.top = {}

    def add_run(self, run, *, model_key=None, name=None):
        d = self.sweep / (model_key or run["model_key"])
        d.mkdir(exist_ok=True)
        (d / (name or f"{run['case_id']}.json")).write_text(json.dumps(run))

    def baro(self, case_id, cfg, ctx):
        self.baro_calls.append(case_id)
        return _ranking(case_id, cfg, self.top.get(case_id, "ts-order-service"))

    def go(self, model_keys=(MK,), checks=None, **kw):
        args = dict(model_keys=list(model_keys), sweep_dir=self.sweep, pilot_cases_path=self.pilot,
                    eval_config_path=self.eval_cfg, reserved_path=self.reserved, root=self.root,
                    checks=checks or {c: _passing(c) for c in ("check1", "check2", "check3")},
                    baro=self.baro, store=P.StoreContext(tools=object()))
        args.update(kw)
        return P.run_pilot(**args)


# ---------------------------------------------------------------- the pilot config


def test_committed_pilot_config_is_verifier_toml_with_max_retries_0():
    P.check_pilot_config(P.PILOT_CONFIG, CONFIG_PATH)
    with open(P.PILOT_CONFIG, "rb") as fh:
        assert tomllib.load(fh)["router"]["max_retries"] == 0


def test_a_drifted_pilot_config_is_refused(tmp_path):
    text = P.PILOT_CONFIG.read_text()
    bad = tmp_path / "drift.toml"
    bad.write_text(text.replace("robust_z_k = 3.5", "robust_z_k = 4.0", 1))
    with pytest.raises(P.PilotError, match=r"sections differ.*'onset'"):
        P.check_pilot_config(bad, CONFIG_PATH)
    retries = tmp_path / "retries.toml"
    retries.write_text(text.replace("\nmax_retries = 0\n", "\nmax_retries = 2\n", 1))
    with pytest.raises(P.PilotError, match=r"max_retries must be 0"):
        P.check_pilot_config(retries, CONFIG_PATH)


# ---------------------------------------------------------------- refusals before anything runs


def test_missing_reserved_file_refuses_first(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.reserved.unlink()
    env.pilot.unlink()                                   # the reserved check comes before the pilot list
    with pytest.raises(ReservedFileError, match="does not exist"):
        env.go()
    assert not env.root.exists()


def test_unset_or_wrong_reserved_hash_refuses(tmp_path):
    with pytest.raises(ConfigUnsetError, match=r"reserved\.sha256"):
        Env(tmp_path / "a", ["c1"], eval_sha="unset").go()
    with pytest.raises(ReservedFileError, match="SHA-256"):
        Env(tmp_path / "b", ["c1"], eval_sha="wrong").go()


def test_missing_pilot_list_refuses(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.pilot.unlink()
    with pytest.raises(P.PilotError, match="never draws"):
        env.go()


@pytest.mark.parametrize("content", ["[]", '{"cases": ["c1"]}', '["c1", "c1"]', '["c1", ""]', "not json"])
def test_a_malformed_pilot_list_refuses(tmp_path, content):
    env = Env(tmp_path, ["c1"])
    env.pilot.write_text(content)
    with pytest.raises(P.PilotError):
        env.go()


def test_a_non_dev_case_in_the_pilot_list_refuses(tmp_path):
    from opspilot.eval.errors import SealedAccessError
    env = Env(tmp_path, ["c1", "not-a-dev-case"])
    with pytest.raises(SealedAccessError, match="not in the dev split"):
        env.go()


def test_a_reserved_case_in_the_pilot_list_refuses(tmp_path):
    env = Env(tmp_path, ["c1", "c2"], reserved=["c2", "c3"])
    env.add_run(_run("c1"))
    with pytest.raises(P.PilotError, match="reserved re-measurement groups"):
        env.go()
    assert env.baro_calls == [] and not env.root.exists()


def test_model_key_is_required(tmp_path):
    env = Env(tmp_path, ["c1"])
    with pytest.raises(P.PilotError, match="model_keys"):
        env.go(model_keys=())
    with pytest.raises(SystemExit):
        P.main(["--sweep-dir", str(env.sweep)])          # argparse: --model-key is required


def test_an_unknown_configured_check_refuses(tmp_path):
    env = Env(tmp_path, ["c1"])
    with pytest.raises(P.PilotError, match=r"lists \['check3'\].*no code for"):
        env.go(checks={"check1": _passing("check1"), "check2": _passing("check2")})


def test_the_registry_covers_every_check_on_dev():
    assert set(P.CHECKS) == {"check1", "check2", "check3", "check4", "check5", "check7"}


# ---------------------------------------------------------------- the run


def test_end_to_end_with_fakes(tmp_path, bcfg):
    env = Env(tmp_path, ["c1", "c2", "c3", "c4"], reserved=[])
    env.add_run(_run("c1"))                                    # both accept
    env.add_run(_run("c2"))
    env.top["c2"] = "ts-route-service"                         # BARO disagrees -> baro_filter reject
    env.add_run(_run("c3", status="turn_limit"))               # skipped, listed
    # c4: no stored run -> skipped, listed
    res = env.go()
    s = res.summary
    sha = config_hash(P.PILOT_CONFIG)
    assert s["config"]["sha256"] == sha and archived_config(sha, env.root).exists()
    assert s["marker"] == "first pass, no retries" and s["checks"]["opspilot"] == ["check1", "check2", "check3"]
    rows = {r["case_id"]: r for r in s["rows"]}
    assert rows["c1"]["baro_filter_verdict"] == "accept" and rows["c1"]["opspilot_verdict"] == "accept"
    assert rows["c2"]["baro_filter_verdict"] == "reject" and not rows["c2"]["same_accept_decision"]
    assert s["by_model"][MK] == {"n_judged": 2, "n_same_accept_decision": 1, "agreement_rate": 0.5, "n_skipped": 2}
    assert {x["case_id"] for x in s["skipped"]} == {"c3", "c4"}
    assert env.baro_calls == ["c1", "c2"]                      # only judged cases are ranked

    # A2: verdicts and rankers apart; A3: one hash on everything; R3: every record final.
    verdicts, rankers = res.out_dir / "verdicts", res.out_dir / "rankers"
    vfiles, rfiles = sorted(verdicts.rglob("*.json")), sorted(rankers.rglob("*.json"))
    assert len(vfiles) == 4 and len(rfiles) == 4
    assert not set(vfiles) & set(rfiles)
    for f in vfiles:
        rec = json.loads(f.read_text())
        assert rec["versions"]["verifier_config_sha256"] == sha
        assert rec["router"]["action"] == "final" and rec["diagnosis"]["attempt"] == 1
        assert validate_verdict_record(rec, P.PILOT_CONFIG) == []
    for f in rfiles:
        r = json.loads(f.read_text())
        assert sha in (r["versions"].get("config_sha256"), r["versions"].get("verifier_config_sha256"))
    assert "records" not in {p.name for p in res.out_dir.parents}


def test_a_rejected_attempt_1_is_final(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1"))
    fail = lambda c, r, p, x: CheckResult(check_id="check1", status="fail", reason="fake", evidence_ids_used=[],  # noqa: E731
                                           missing_evidence=[])
    res = env.go(checks={"check1": fail, "check2": _passing("check2"), "check3": _passing("check3")})
    rec = next(json.loads(f.read_text()) for f in (res.out_dir / "verdicts").rglob("*.opspilot.json"))
    assert rec["verdict"] == "reject" and rec["router"] == {"action": "final", "feedback": None}


def test_attempt_2_is_listed_never_judged(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1", attempt=2))
    called = []
    res = env.go(checks={c: (lambda c=c: (lambda *a: called.append(c)))() for c in ("check1", "check2", "check3")})
    assert res.summary["rows"] == [] and called == [] and env.baro_calls == []
    assert "attempt 2" in res.summary["skipped"][0]["reason"]


def test_a_run_for_another_model_is_refused(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1", model_key="other"), model_key=MK)    # filed under MK, but is another model's
    with pytest.raises(P.PilotError, match="model_key 'other'"):
        env.go()


def test_only_the_named_model_keys_are_judged(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1", model_key="m1"))
    env.add_run(_run("c1", model_key="m2"))
    res = env.go(model_keys=["m2"])
    assert [r["model_key"] for r in res.summary["rows"]] == ["m2"]
    res2 = Env(tmp_path / "x", ["c1"])
    res2.add_run(_run("c1", model_key="m1"))
    res2.add_run(_run("c1", model_key="m2"))
    s = res2.go(model_keys=["m1", "m2"]).summary
    assert sorted(s["by_model"]) == ["m1", "m2"] and res2.baro_calls == ["c1"]   # BARO once per case


def test_reserved_list_is_checked_before_every_case(tmp_path, monkeypatch):
    env = Env(tmp_path, ["c1", "c2"])
    env.add_run(_run("c1"))
    env.add_run(_run("c2"))
    calls = []
    real = P.load_reserved
    monkeypatch.setattr(P, "load_reserved", lambda *a: calls.append(1) or real(*a))
    env.go()
    assert len(calls) == 1 + 2                                  # once up front, once per case


def test_a_case_reserved_mid_run_stops_before_writing(tmp_path, monkeypatch):
    env = Env(tmp_path, ["c1", "c2"])
    env.add_run(_run("c1"))
    env.add_run(_run("c2"))
    n = []

    def flaky(*a):
        n.append(1)
        return frozenset({"c2"}) if len(n) > 2 else frozenset()
    monkeypatch.setattr(P, "load_reserved", flaky)
    with pytest.raises(P.PilotError, match="reserved"):
        env.go()
    assert not (env.root / "pilot").exists()                    # nothing written


def test_a_config_change_mid_run_refuses_before_writing(tmp_path):
    cfg = tmp_path / "pilot.toml"
    cfg.write_bytes(P.PILOT_CONFIG.read_bytes())
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1"))

    def edit_config(case_id, run, cfg_path, ctx):
        # same content except one value: a different hash once the run reaches writing
        Path(cfg_path).write_text(Path(cfg_path).read_text().replace("send_back = [\"reject\"]", "send_back = []", 1))
        return _passing("check3")(case_id, run, cfg_path, ctx)
    bc = B.load_baro_config(cfg)
    # Caught at the first output whose hash differs (the record), or at the re-hash before writing.
    with pytest.raises(P.PilotError, match="another config hash|changed during the run"):
        env.go(config_path=cfg, baro_config=bc,
               checks={"check1": _passing("check1"), "check2": _passing("check2"), "check3": edit_config})
    assert not (env.root / "pilot").exists()


def test_a_ranking_with_another_config_hash_refuses(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1"))

    def other(case_id, cfg, ctx):
        r = _ranking(case_id, cfg)
        r["versions"]["verifier_config_sha256"] = "f" * 64
        return r
    with pytest.raises(P.PilotError, match="not the pilot config"):
        env.go(baro=other)


def test_outputs_are_written_once(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1"))
    env.go()
    with pytest.raises((P.PilotError, ValueError), match="already exists"):
        env.go()


# ---------------------------------------------------------------- real checks and BARO on re2-tt-004


@pytest.mark.skipif(not (HAVE_CASE and HAVE_RCAEVAL), reason=f"needs {CASE} ingested and RCAEval installed")
def test_re2_tt_004_real_checks_and_baro(tmp_path):
    env = Env(tmp_path, [CASE], reserved=[])
    with open(RUN_FIXTURE, encoding="utf-8") as fh:
        env.add_run(json.load(fh))
    res = P.run_pilot(model_keys=[MK], sweep_dir=env.sweep, pilot_cases_path=env.pilot,
                      eval_config_path=env.eval_cfg, reserved_path=env.reserved, root=env.root)
    (row,) = res.summary["rows"]
    assert row["case_id"] == CASE and row["baro_filter_verdict"] in ("accept", "reject", "not_sure")
    for f in (res.out_dir / "verdicts").rglob("*.json"):
        assert validate_verdict_record(json.loads(f.read_text()), P.PILOT_CONFIG) == []
