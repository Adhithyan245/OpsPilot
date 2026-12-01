"""D16 (5)(b): an interrupted run's partial output is set aside in abandoned/ and counted; atomic record saves; a
cut-off last cost-log line. Synthetic only (temp folders, fake backend and sessions)."""
import json

import pytest

from opspilot.agent import config
from opspilot.agent.cost import CostLog
from opspilot.agent.loop import save_record
from opspilot.agent.sweep import abandon_interrupted, read_case_ids, run_sweep
from opspilot.ingest import config as ingest_config
from tests.test_agent import SPEC, FakeBackend, make_factory_from


def _line(run_id, case="c1", cost=0.001, latency=2.0):
    return json.dumps({"run_id": run_id, "case_id": case, "role": "agent", "model_key": "fake",
                       "cost_usd": cost, "latency_s": latency}) + "\n"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(ingest_config, "STORE_DIR", tmp_path / "store")
    (tmp_path / "store" / "tool_calls").mkdir(parents=True)
    return tmp_path / "store"


def test_an_interrupted_run_is_set_aside_and_counted_once(tmp_path, store):
    log = tmp_path / "sweep" / "cost_log.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(_line("agent-done") + _line("agent-cut", cost=0.002, latency=3.5) + _line("agent-cut", latency=1.0))
    (store / "tool_calls" / "agent-cut.jsonl").write_text('{"tool": "query_metrics"}\n')
    n = abandon_interrupted(tmp_path / "sweep", CostLog(log), {"agent-done"}, log=lambda m: None)
    assert n == 1
    idx = [json.loads(x) for x in (tmp_path / "sweep" / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert [e["run_id"] for e in idx] == ["agent-cut"]
    assert idx[0]["n_model_calls"] == 2 and idx[0]["cost_usd"] == 0.003 and idx[0]["latency_s"] == 4.5
    assert not (store / "tool_calls" / "agent-cut.jsonl").exists()                     # moved, not copied
    assert (tmp_path / "sweep" / "abandoned" / "agent-cut" / "agent-cut.jsonl").exists()
    assert log.read_text().count("agent-cut") == 2                                       # the cost log is untouched
    assert abandon_interrupted(tmp_path / "sweep", CostLog(log), {"agent-done"}, log=lambda m: None) == 0


def test_a_cut_off_last_cost_line_is_moved_out_and_cut_but_a_corrupt_middle_line_raises(tmp_path, store):
    """#127: one rule with the main-arm driver (#121). The fragment is logged, saved byte for byte and cut, so the
    next append starts on a fresh line."""
    import hashlib
    log = tmp_path / "s" / "cost_log.jsonl"
    log.parent.mkdir(parents=True)
    frag = b'{"run_id": "agent-b", "cost_u'
    log.write_bytes(_line("agent-a").encode() + frag)                                  # killed mid-write
    c = CostLog(log)
    assert [e["run_id"] for e in c.entries()] == ["agent-a"] and c.cut_last_line()
    abandon_interrupted(tmp_path / "s", c, {"agent-a"}, log=lambda m: None)
    assert log.read_bytes() == _line("agent-a").encode()                                # complete lines kept
    entry = [json.loads(x) for x in (tmp_path / "s" / "abandoned" / "index.jsonl").read_text().splitlines()
             if "cut_cost_line" in x][0]
    assert entry["bytes"] == len(frag) and entry["sha256"] == hashlib.sha256(frag).hexdigest()
    assert (tmp_path / "s" / entry["moved_to"]).read_bytes() == frag
    abandon_interrupted(tmp_path / "s", c, {"agent-a"}, log=lambda m: None)            # nothing left to cut
    assert (tmp_path / "s" / "abandoned" / "index.jsonl").read_text().count("cut_cost_line") == 1
    with open(log, "a", encoding="utf-8") as fh:                                       # the next append is a line
        fh.write(_line("agent-c"))
    assert [e["run_id"] for e in c.entries()] == ["agent-a", "agent-c"]
    log.write_text('{"run_id": "agent-b", "cost_u\n' + _line("agent-a"))
    with pytest.raises(json.JSONDecodeError):
        CostLog(log).entries()


def test_save_record_is_atomic(tmp_path):
    p = tmp_path / "m" / "c1.json"
    save_record({"run_id": "r1"}, p)
    assert json.loads(p.read_text()) == {"run_id": "r1"} and not list(p.parent.glob("*.tmp"))


def test_a_resumed_sweep_sets_aside_the_interrupted_run(tmp_path, store, monkeypatch):
    """A budget stop leaves the second case's spend with no saved record; the resume abandons it, then redoes it."""
    monkeypatch.setattr(config, "GATE1_SIGNED_OFF", True)
    monkeypatch.setitem(config.MODELS, "fake", SPEC)
    dev = read_case_ids(config.SPLITS_DIR / "dev_sweep60.csv")[:2]
    out = tmp_path / "sweep"
    s1 = run_sweep(case_ids=dev, model_keys=["fake"], out_dir=out, max_cost_usd=0.002, allow_unfrozen=True,
                   backend_factory=lambda rid: FakeBackend(), session_factory=make_factory_from(dev, 0),
                   log=lambda m: None)
    assert s1["stopped"] and s1["abandoned_now"] == 0
    s2 = run_sweep(case_ids=dev, model_keys=["fake"], out_dir=out, max_cost_usd=1.0, allow_unfrozen=True,
                   backend_factory=lambda rid: FakeBackend(), session_factory=make_factory_from(dev, 1),
                   log=lambda m: None)
    assert s2["abandoned_now"] == 1 and s2["status_counts"] == {"submitted": 1}
    entry = json.loads((out / "abandoned" / "index.jsonl").read_text().splitlines()[0])
    assert entry["case_id"] == dev[1] and entry["model_key"] == "fake" and entry["n_model_calls"] == 1


def test_the_tool_log_moves_across_volumes(tmp_path, store, monkeypatch):
    """data/store is often a symlink to another volume; os.replace would fail there (Errno 18), shutil.move doesn't."""
    import os
    real_replace = os.replace

    def cross_device(src, dst, *a, **kw):
        if "tool_calls" in str(src):
            raise OSError(18, "Invalid cross-device link")
        return real_replace(src, dst, *a, **kw)
    monkeypatch.setattr(os, "replace", cross_device)
    monkeypatch.setattr(os, "rename", cross_device)
    log = tmp_path / "sweep" / "cost_log.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(_line("agent-x"))
    (store / "tool_calls" / "agent-x.jsonl").write_text("{}\n")
    assert abandon_interrupted(tmp_path / "sweep", CostLog(log), set(), log=lambda m: None) == 1
    assert (tmp_path / "sweep" / "abandoned" / "agent-x" / "agent-x.jsonl").exists()
    assert not (store / "tool_calls" / "agent-x.jsonl").exists()


def test_a_resume_with_other_models_keeps_the_first_models_finished_runs(tmp_path, store, monkeypatch):
    """Rohit (#114): --models A to completion, then --models B into the same folder. A's finished runs are saved
    records, not orphans, so nothing is set aside."""
    import dataclasses
    monkeypatch.setattr(config, "GATE1_SIGNED_OFF", True)
    monkeypatch.setitem(config.MODELS, "fake", SPEC)
    monkeypatch.setitem(config.MODELS, "fake2", dataclasses.replace(SPEC, key="fake2"))
    dev = read_case_ids(config.SPLITS_DIR / "dev_sweep60.csv")[:1]
    out = tmp_path / "sweep"
    kw = dict(case_ids=dev, out_dir=out, max_cost_usd=1.0, allow_unfrozen=True,
              backend_factory=lambda rid: FakeBackend(), log=lambda m: None)
    run_sweep(model_keys=["fake"], session_factory=make_factory_from(dev, 0), **kw)
    s2 = run_sweep(model_keys=["fake2"], session_factory=make_factory_from(dev, 0), **kw)
    assert s2["abandoned_now"] == 0 and not (out / "abandoned" / "index.jsonl").exists()


def test_a_cut_off_index_line_is_dropped_and_its_run_set_aside_again(tmp_path, store):
    """Rohit (#114): a kill during the index append. The cut entry is dropped, the run is set aside again (its
    tool-call log already in abandoned/), and the next append starts on a fresh line."""
    base = tmp_path / "s"
    log = base / "cost_log.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(_line("agent-cut"))
    (base / "abandoned" / "agent-cut").mkdir(parents=True)
    (base / "abandoned" / "agent-cut" / "agent-cut.jsonl").write_text('{"tool": "query_metrics"}\n')
    (base / "abandoned" / "index.jsonl").write_text('{"run_id": "agent-cut", "case')        # cut mid-append
    assert abandon_interrupted(base, CostLog(log), set(), log=lambda m: None) == 1
    idx = [json.loads(x) for x in (base / "abandoned" / "index.jsonl").read_text().splitlines()]
    assert [e["run_id"] for e in idx] == ["agent-cut"]
    assert idx[0]["tool_call_log"].endswith("agent-cut.jsonl")                              # found where it was moved
    assert abandon_interrupted(base, CostLog(log), set(), log=lambda m: None) == 0
