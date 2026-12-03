"""Pilot runner (task 1.7, owner Rohit): opspilot.verifier.pilot.

Everything runs in tmp_path:
- a fake splits/pilot_cases.json, pinned by [pilot] sha256 in a fake eval config;
- a fake reserved file, pinned by [reserved] sha256 in the same config;
- a fake sweep folder (manifest.json plus runs) built from the hand-made re2-tt-004 run fixture.

The real pilot list, reserved file and dev split are never read for a draw; the runner never
draws at all. The unit tests use synthetic case IDs (the dev-case guard is patched to accept
them), fake checks and a hand-built BARO ranking. The end-to-end test with real checks and real
BARO skips unless re2-tt-004 is ingested and RCAEval is installed. No model calls anywhere.
"""
import hashlib
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from opspilot.audit.config_archive import archived_config
from opspilot.audit.log import parse_audit
from opspilot.audit.replay import replay_audit
from opspilot.eval import io as eval_io
from opspilot.eval.errors import ConfigUnsetError, RecordError, ReservedFileError, SealedAccessError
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
with open(RUN_FIXTURE, encoding="utf-8") as _fh:
    AGENT_VERSION = json.load(_fh)["agent_version"]


# ---------------------------------------------------------------- helpers


@pytest.fixture(autouse=True)
def dev_ids(monkeypatch):
    real = eval_io.dev_case_ids()
    monkeypatch.setattr(eval_io, "dev_case_ids", lambda: frozenset(real | set(SYNTH)))


def _run(case_id, *, model_key=MK, status="submitted", rc="ts-order-service", **over):
    with open(RUN_FIXTURE, encoding="utf-8") as fh:
        run = json.load(fh)
    run.update(case_id=case_id, run_id=f"run-{model_key}-{case_id}", model_key=model_key, attempt=1, repeat=1,
               status=status)
    if status != "submitted":
        run["diagnosis"] = None
    else:
        run["diagnosis"]["case_id"] = case_id
        run["diagnosis"]["root_cause"]["service"] = rc
    run.update(over)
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


def _status_check(check_id, status="pass"):
    def fn(case_id, run, cfg_path, ctx):
        return CheckResult(check_id=check_id, status=status, reason="fake", evidence_ids_used=[], missing_evidence=[])
    return fn


FAKE_CHECKS = {c: _status_check(c) for c in ("check1", "check2", "check3")}


class Env:
    """A tmp_path world: pilot list + reserved file pinned in an eval config, sweep folder, output root."""

    def __init__(self, tmp_path, cases, reserved=(), *, reserved_sha="match", pilot_sha="match",
                 models=(MK,), manifest=True):
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.pilot = tmp_path / "pilot_cases.json"
        self.pilot.write_text(json.dumps(list(cases)))
        self.reserved = tmp_path / "reserved_remeasure.json"
        self.reserved.write_text(json.dumps(sorted(reserved)))
        shas = {"reserved": hashlib.sha256(self.reserved.read_bytes()).hexdigest(),
                "pilot": hashlib.sha256(self.pilot.read_bytes()).hexdigest()}
        body = ""
        for sec, how in (("reserved", reserved_sha), ("pilot", pilot_sha)):
            if how != "unset":
                body += f'[{sec}]\nsha256 = "{shas[sec] if how == "match" else "0" * 64}"\n'
        self.eval_cfg = tmp_path / "eval.toml"
        self.eval_cfg.write_text(body)
        self.sweep = tmp_path / "sweep"
        self.sweep.mkdir()
        if manifest:
            (self.sweep / "manifest.json").write_text(json.dumps(
                {"kind": "agent_sweep", "models": [{"key": k} for k in models], "n_cases": len(cases),
                 "repeats": 1, "roster_frozen": False, "agent_version": AGENT_VERSION}))
        self.root = tmp_path / "verifier"
        self.baro_calls = []
        self.top = {}

    def add_run(self, run, *, model_key=None):
        d = self.sweep / (model_key or run["model_key"])
        d.mkdir(exist_ok=True)
        (d / f"{run['case_id']}.json").write_text(json.dumps(run))

    def baro(self, case_id, cfg, ctx):
        self.baro_calls.append(case_id)
        return _ranking(case_id, cfg, self.top.get(case_id, "ts-order-service"))

    def go(self, model_keys=(MK,), checks=None, **kw):
        args = dict(model_keys=list(model_keys), sweep_dir=self.sweep, pilot_cases_path=self.pilot,
                    eval_config_path=self.eval_cfg, reserved_path=self.reserved, root=self.root,
                    checks=checks or FAKE_CHECKS, baro=self.baro, store=P.StoreContext(tools=object()))
        args.update(kw)
        return P.run_pilot(**args)


# ---------------------------------------------------------------- the pilot config


def test_pilot_config_hash_is_frozen():
    """Gate 1 records are validated against this exact hash (Sonika, 2026-11-25; D12, gate1_rules.md G1e).
    The literal is written out here on purpose: editing the pilot config or the pinned constant fails this test."""
    assert config_hash(P.PILOT_CONFIG) == "0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55"
    assert P.PILOT_CONFIG_SHA256 == "0e7d95f3458f14e67a853813929998647547cb6ced64796a7e268ef596b8aa55"


def test_committed_pilot_config_is_frozen_with_max_retries_0():
    P.check_pilot_config(P.PILOT_CONFIG)
    with open(P.PILOT_CONFIG, "rb") as fh:
        assert tomllib.load(fh)["router"]["max_retries"] == 0


def test_pilot_config_is_not_kept_in_step_with_verifier_toml():
    """verifier.toml may move on (new optional keys) while the pilot stays frozen. Every check the pilot runs, and
    checks 4 and 7, still load it. Check 5 doesn't: the pilot pins the pre-#37 library hash 3f720a5e... and the
    f1-f5 entries were removed (#37, 2026-11-27, D5 amendment); the pilot never runs check 5."""
    assert config_hash(CONFIG_PATH) != config_hash(P.PILOT_CONFIG)
    from opspilot.verifier.check2 import load_check2_config
    from opspilot.verifier.check3 import load_check3_config
    from opspilot.verifier.check4 import load_check4_config
    from opspilot.verifier.check5 import Check5ConfigError, load_check5_config
    from opspilot.verifier.check7 import load_check7_config

    assert "check5" not in {c for arm in tomllib.loads(P.PILOT_CONFIG.read_text())["checks"].values() for c in arm}
    with pytest.raises(Check5ConfigError, match="library_sha256 is 3f720a5e"):
        load_check5_config(P.PILOT_CONFIG)
    assert load_check2_config(P.PILOT_CONFIG).onset.persistence_unit == "points"
    assert load_check3_config(P.PILOT_CONFIG).persistence_unit == "points"
    assert load_check4_config(P.PILOT_CONFIG).persistence_unit == "points"
    assert load_check7_config(P.PILOT_CONFIG).persistence_unit == "points"


def test_a_changed_pilot_config_is_refused(tmp_path):
    text = P.PILOT_CONFIG.read_text()
    bad = tmp_path / "drift.toml"
    bad.write_text(text.replace("robust_z_k = 3.5", "robust_z_k = 4.0", 1))
    with pytest.raises(P.PilotError, match=r"frozen at 0e7d95f3"):
        P.check_pilot_config(bad)
    retries = tmp_path / "retries.toml"
    retries.write_text(text.replace("\nmax_retries = 0\n", "\nmax_retries = 2\n", 1))
    with pytest.raises(P.PilotError, match=r"frozen at 0e7d95f3"):
        P.check_pilot_config(retries)
    comments = tmp_path / "comments.toml"            # the hash is of the parsed content: comments don't matter
    comments.write_text("# a comment\n" + text)
    P.check_pilot_config(comments)
    with pytest.raises(P.PilotError, match=r"frozen"):
        P.check_pilot_config(CONFIG_PATH)            # verifier.toml itself is not the pilot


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
        Env(tmp_path / "a", ["c1"], reserved_sha="unset").go()
    with pytest.raises(ReservedFileError, match="SHA-256"):
        Env(tmp_path / "b", ["c1"], reserved_sha="wrong").go()


def test_missing_pilot_list_refuses(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.pilot.unlink()
    with pytest.raises(ReservedFileError, match="pilot list is not drawn"):
        env.go()


def test_pilot_list_pin_unset_refuses(tmp_path):
    with pytest.raises(ConfigUnsetError, match=r"pilot\.sha256"):
        Env(tmp_path, ["c1"], pilot_sha="unset").go()


def test_pilot_list_pin_mismatch_refuses(tmp_path):
    with pytest.raises(ReservedFileError, match="changed after it was recorded"):
        Env(tmp_path / "a", ["c1"], pilot_sha="wrong").go()
    env = Env(tmp_path / "b", ["c1"])
    env.pilot.write_text(json.dumps(["c1", "c2"]))       # edited after its hash was recorded
    with pytest.raises(ReservedFileError, match="changed after it was recorded"):
        env.go()


def test_the_real_pilot_list_loads_through_sonikas_helper():
    # PR #33: splits/pilot_cases.json and its [pilot] sha256 pin are on dev. The runner reads them with
    # load_pilot_case_ids(), so this is the same list and hash the Gate 1 report sees.
    cfg = P.load_eval_config()
    ids, sha = P.load_pilot_cases(P.PILOT_CASES, cfg)
    assert sha == cfg.require("pilot.sha256") == hashlib.sha256(P.PILOT_CASES.read_bytes()).hexdigest()
    assert ids == sorted(json.loads(P.PILOT_CASES.read_text())) and len(ids) == len(set(ids))


@pytest.mark.parametrize("content, error, match", [
    ("[]", P.PilotError, "empty"),
    ('{"cases": ["c1"]}', RecordError, "JSON array"),
    ('["c1", "c1"]', RecordError, "JSON array"),
    ('["c1", ""]', RecordError, "JSON array"),
    ("not json", RecordError, "not valid JSON"),
])
def test_a_malformed_pilot_list_refuses(tmp_path, content, error, match):
    env = Env(tmp_path, ["c1"])
    env.pilot.write_text(content)
    env.eval_cfg.write_text(env.eval_cfg.read_text().replace(
        env.eval_cfg.read_text().split('[pilot]\nsha256 = "')[1][:64], hashlib.sha256(content.encode()).hexdigest()))
    with pytest.raises(error, match=match):
        env.go()


def test_a_non_dev_case_in_the_pilot_list_refuses(tmp_path):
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


def test_there_is_no_repeat_option():
    # G1a reads repeat 1 only (Sonika's PR #30 point); the CLI has no --repeat.
    with pytest.raises(SystemExit):
        P.main(["--model-key", MK, "--sweep-dir", ".", "--repeat", "2"])


def test_a_missing_sweep_manifest_refuses(tmp_path):
    env = Env(tmp_path, ["c1"], manifest=False)
    env.add_run(_run("c1"))
    with pytest.raises(P.PilotError, match="manifest.json does not exist"):
        env.go()


def test_a_model_key_not_in_the_manifest_refuses(tmp_path):
    env = Env(tmp_path, ["c1"], models=("other",))
    env.add_run(_run("c1"))
    with pytest.raises(P.PilotError, match=r"\['example'\] are not in the sweep manifest"):
        env.go()


def test_an_unknown_configured_check_refuses(tmp_path):
    env = Env(tmp_path, ["c1"])
    with pytest.raises(P.PilotError, match=r"lists \['check3'\].*no code for"):
        env.go(checks={"check1": FAKE_CHECKS["check1"], "check2": FAKE_CHECKS["check2"]})


def test_the_registry_covers_every_check_on_dev():
    assert set(P.CHECKS) == {"check1", "check2", "check3", "check4", "check5", "check7"}


# ---------------------------------------------------------------- malformed or foreign runs


@pytest.mark.parametrize("over, match", [
    ({"attempt": None}, "no 'attempt' field"),
    ({"attempt": 2}, "attempt = 2"),
    ({"repeat": None}, "no 'repeat' field"),
    ({"repeat": 2}, "repeat = 2"),
    ({"agent_version": "0.0.0"}, "agent_version"),
    ({"model_key": "other"}, "model_key 'other'"),
    ({"record_type": "judge_run"}, "not an agent run record"),
    ({"store_schema_version": "0.0.1"}, "store schema"),
])
def test_a_malformed_or_foreign_run_is_refused(tmp_path, over, match):
    env = Env(tmp_path, ["c1"])
    run = _run("c1")
    for k, v in over.items():
        if v is None:
            run.pop(k)
        else:
            run[k] = v
    env.add_run(run, model_key=MK)
    with pytest.raises(P.PilotError, match=match):
        env.go(checks={c: (lambda *a: pytest.fail("judged a refused run")) for c in FAKE_CHECKS})
    assert not (env.root / "pilot").exists()


# ---------------------------------------------------------------- the run


def test_end_to_end_with_fakes(tmp_path):
    env = Env(tmp_path, ["c1", "c2", "c3", "c4"])
    env.add_run(_run("c1"))                                    # both accept
    env.add_run(_run("c2"))
    env.top["c2"] = "ts-route-service"                         # BARO disagrees -> baro_filter reject
    env.add_run(_run("c3", status="turn_limit"))               # not submitted: counted apart
    # c4: no stored run: listed apart
    res = env.go()
    s = res.summaries[MK]
    sha = config_hash(P.PILOT_CONFIG)
    assert s["config"]["sha256"] == sha and archived_config(sha, env.root).exists()
    assert s["marker"] == "first pass, no retries" and s["checks"]["opspilot"] == ["check1", "check2", "check3"]
    rows = {r["case_id"]: r for r in s["rows"]}
    assert rows["c1"]["baro_filter_verdict"] == "accept" and rows["c1"]["opspilot_verdict"] == "accept"
    assert rows["c2"]["baro_filter_verdict"] == "reject" and not rows["c2"]["same_accept_decision"]
    assert {k: s[k] for k in ("n_pilot_cases", "n_judged", "n_same_accept_decision", "agreement_rate",
                              "n_not_submitted", "n_no_stored_run")} == {
        "n_pilot_cases": 4, "n_judged": 2, "n_same_accept_decision": 1, "agreement_rate": 0.5,
        "n_not_submitted": 1, "n_no_stored_run": 1}
    assert "gate1_rules.md" in s["denominator"]
    assert [x["case_id"] for x in s["not_submitted"]] == ["c3"] and [x["case_id"] for x in s["no_stored_run"]] == ["c4"]
    assert env.baro_calls == ["c1", "c2"]                      # only judged cases are ranked
    m = s["sweep"]["manifest"]
    assert m["agent_version"] == AGENT_VERSION and m["roster_frozen"] is False
    assert m["sha256"] == hashlib.sha256((env.sweep / "manifest.json").read_bytes()).hexdigest()

    # A2: verdicts and rankers apart; A3: one hash on everything; R3: every record final.
    verdicts, rankers = res.model_dir(MK) / "verdicts", res.out_dir / "rankers"
    vfiles, rfiles = sorted(verdicts.rglob("*.json")), sorted(rankers.rglob("*.json"))
    assert len(vfiles) == 4 and len(rfiles) == 4
    for f in vfiles:
        rec = json.loads(f.read_text())
        assert rec["versions"]["verifier_config_sha256"] == sha
        assert rec["router"]["action"] == "final" and rec["diagnosis"]["attempt"] == 1
        assert validate_verdict_record(rec, P.PILOT_CONFIG) == []
    for f in rfiles:
        r = json.loads(f.read_text())
        assert sha in (r["versions"].get("config_sha256"), r["versions"].get("verifier_config_sha256"))
    assert not (env.root / "records").exists()


def test_one_output_folder_per_model(tmp_path):
    # Sonika's PR #30 blocker: one model's verdicts never share a folder with another model's runs.
    env = Env(tmp_path, ["c1", "c2"], models=("m1", "m2"))
    for mk in ("m1", "m2"):
        for c in ("c1", "c2"):
            env.add_run(_run(c, model_key=mk))
    res = env.go(model_keys=["m1", "m2"])
    assert sorted(res.summaries) == ["m1", "m2"] and env.baro_calls == ["c1", "c2"]   # BARO once per case
    for mk in ("m1", "m2"):
        recs = [json.loads(f.read_text()) for f in (res.model_dir(mk) / "verdicts").rglob("*.json")]
        assert len(recs) == 4 and {r["diagnosis"]["run_id"] for r in recs} == {f"run-{mk}-c1", f"run-{mk}-c2"}
        assert json.loads((res.model_dir(mk) / "summary.json").read_text())["model_key"] == mk
    assert not (res.model_dir("m1") / "verdicts" / "summary.json").exists()   # the verdicts folder holds records only


def test_a_second_model_later_reuses_the_rankings(tmp_path):
    env = Env(tmp_path, ["c1"], models=("m1", "m2"))
    env.add_run(_run("c1", model_key="m1"))
    env.add_run(_run("c1", model_key="m2"))
    env.go(model_keys=["m1"])
    res = env.go(model_keys=["m2"])                            # same rankings (produced_at aside) -> reused
    assert res.model_dir("m2").is_dir()
    with pytest.raises(P.PilotError, match="already exists"):
        env.go(model_keys=["m1"])                              # a model folder is written once
    env.top["c1"] = "ts-route-service"
    env.add_run(_run("c1", model_key="m3"))
    manifest = json.loads((env.sweep / "manifest.json").read_text())
    manifest["models"].append({"key": "m3"})
    (env.sweep / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(P.PilotError, match="differs from this run's BARO output"):
        env.go(model_keys=["m3"])


def test_the_audit_log_replays_the_opspilot_records(tmp_path):
    # Sonika's PR #30 point: the pilot's opspilot records are replayable (rule 7.6).
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1"))
    res = env.go()
    mdir = res.model_dir(MK)
    (log,) = sorted((mdir / "audit").rglob("*.jsonl"))
    events = [e["event"] for e in parse_audit(log).events]
    assert events == ["loop_start", "attempt", "checks", "verdict", "loop_end"]
    rep = replay_audit(log, tmp_path / "replay", originals_dir=mdir / "verdicts", store=tmp_path / "no-store")
    (att,) = rep.attempts
    assert rep.complete and att.diffs == [] and att.original_path and att.replay_path, rep


def test_a_rejected_attempt_1_is_final(tmp_path):
    env = Env(tmp_path, ["c1"])
    env.add_run(_run("c1"))
    res = env.go(checks={**FAKE_CHECKS, "check1": _status_check("check1", "fail")})
    rec = next(json.loads(f.read_text()) for f in (res.model_dir(MK) / "verdicts").rglob("*.opspilot.json"))
    assert rec["verdict"] == "reject" and rec["router"] == {"action": "final", "feedback": None}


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
        Path(cfg_path).write_text(Path(cfg_path).read_text().replace("send_back = [\"reject\"]", "send_back = []", 1))
        return _status_check("check3")(case_id, run, cfg_path, ctx)
    # Caught at the first output whose hash differs (the record), or at the re-hash before writing.
    with pytest.raises(P.PilotError, match="another config hash|changed during the run"):
        env.go(config_path=cfg, baro_config=B.load_baro_config(cfg), checks={**FAKE_CHECKS, "check3": edit_config})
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


def test_cli_refuses_cleanly_without_the_pilot_pin(tmp_path):
    # The real CLI on this branch: reserved file / pins aren't on dev yet, so it exits 2 with REFUSED.
    p = subprocess.run([sys.executable, "-m", "opspilot.verifier.pilot", "--model-key", MK, "--sweep-dir",
                        str(tmp_path)], capture_output=True, text=True, cwd=ROOT,
                       env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert p.returncode == 2 and "REFUSED" in p.stderr


# ---------------------------------------------------------------- real checks and BARO on re2-tt-004


@pytest.mark.skipif(not (HAVE_CASE and HAVE_RCAEVAL), reason=f"needs {CASE} ingested and RCAEval installed")
def test_re2_tt_004_real_checks_and_baro(tmp_path):
    env = Env(tmp_path, [CASE])
    env.add_run(_run(CASE))
    res = P.run_pilot(model_keys=[MK], sweep_dir=env.sweep, pilot_cases_path=env.pilot,
                      eval_config_path=env.eval_cfg, reserved_path=env.reserved, root=env.root)
    (row,) = res.summaries[MK]["rows"]
    assert row["case_id"] == CASE and row["baro_filter_verdict"] in ("accept", "reject", "not_sure")
    for f in (res.model_dir(MK) / "verdicts").rglob("*.json"):
        assert validate_verdict_record(json.loads(f.read_text()), P.PILOT_CONFIG) == []
