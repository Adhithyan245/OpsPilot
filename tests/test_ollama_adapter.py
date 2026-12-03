"""Ollama adapter tests (Adhi). The HTTP client is a fake, so no Ollama server or model is needed."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from opspilot.agent import config
from opspilot.agent.cost import CostLog, call_cost
from opspilot.agent.loop import SUBMIT_DIAGNOSIS_SPEC, run_agent
from opspilot.agent.models import (
    ContextLimitError,
    OllamaSession,
    ToolResult,
    Usage,
    open_session,
)
from opspilot.tools.interface import TOOL_SPECS
from tests.test_agent import CID, FakeBackend, good_diag

SPEC = replace(config.MODELS["ollama-local"], model_id="test-model")


class FakeResp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeHTTP:
    """Answers /api/chat from `replies` (recorded in `requests`) and /api/show with `parameters` (the model's
    published Modelfile parameters; empty = the model publishes no temperature)."""
    def __init__(self, replies, parameters=""):
        self.replies, self.requests, self.parameters, self.shows = list(replies), [], parameters, []

    def post(self, url, json):
        if url.endswith("/api/show"):
            self.shows.append(json)
            return FakeResp({"parameters": self.parameters})
        self.requests.append({"url": url, "json": json})
        return FakeResp(self.replies.pop(0))


def reply(content="", calls=None, reason="stop", p=500, e=40):
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in calls]
    return {"model": "test-model", "message": msg, "done": True, "done_reason": reason,
            "prompt_eval_count": p, "eval_count": e}


def session(replies):
    h = FakeHTTP(replies)
    return OllamaSession(SPEC, "sys", TOOL_SPECS + [SUBMIT_DIAGNOSIS_SPEC], 1000, client=h,
                         base_url="http://x:11434"), h


def test_refuses_without_model_name():
    with pytest.raises(ValueError, match="no model_id"):
        open_session(config.MODELS["ollama-local"], "s", TOOL_SPECS, 10)


def test_request_shape():
    s, h = session([reply("hi")])
    s.send(user_text="alert")
    req = h.requests[0]
    assert req["url"] == "http://x:11434/api/chat"
    body = req["json"]
    assert body["model"] == "test-model" and body["stream"] is False
    assert body["options"] == {"num_predict": 1000, "num_ctx": config.OLLAMA["num_ctx"], "seed": config.OLLAMA["seed"]}
    assert "temperature" not in body["options"]          # unset: the model's own default
    assert body["think"] is config.OLLAMA["think"] is False   # no separate thinking phase on CPU
    assert body["messages"][:2] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "alert"}]
    assert [t["function"]["name"] for t in body["tools"]][-1] == "submit_diagnosis"
    assert all(t["type"] == "function" for t in body["tools"])
    assert "$ref" not in json.dumps(body["tools"])


def test_tool_calls_and_results_matched_by_name_in_order():
    s, h = session([reply(calls=[("search_logs", {"query": "e"}), ("get_trace_path", {})]), reply("ok")])
    t = s.send(user_text="a")
    assert t.stop_reason == "tool_use" and [c.name for c in t.tool_calls] == ["search_logs", "get_trace_path"]
    assert t.tool_calls[0].id != t.tool_calls[1].id
    s.send(tool_results=[ToolResult(t.tool_calls[0].id, "r1"), ToolResult(t.tool_calls[1].id, "bad", True)])
    msgs = h.requests[1]["json"]["messages"]
    assert msgs[2]["role"] == "assistant" and len(msgs[2]["tool_calls"]) == 2   # sent back as returned
    assert msgs[3] == {"role": "tool", "tool_name": "search_logs", "content": "r1"}
    assert msgs[4] == {"role": "tool", "tool_name": "get_trace_path", "content": "ERROR: bad"}


def test_usage_cost_and_stop_reasons():
    s, _ = session([reply("x", p=1234, e=56), reply("cut", reason="length", p=1300)])
    t = s.send(user_text="a")
    assert (t.usage.input_tokens, t.usage.output_tokens, t.stop_reason) == (1234, 56, "end_turn")
    assert call_cost(SPEC, t.usage) == 0.0   # local inference, no API cost
    assert s.send(user_text="b").stop_reason == "max_tokens"


def test_full_agent_run_through_ollama_adapter(tmp_path):
    h = FakeHTTP([reply(calls=[("query_metrics", {"service": "cartservice", "metric": "%cpu%"})]),
                  reply(calls=[("submit_diagnosis", good_diag())])])
    factory = lambda spec, system, tools, max_tokens: OllamaSession(spec, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "submitted" and rec["provider"] == "ollama" and rec["cost_usd"] == 0.0
    assert rec["diagnosis"]["produced_by"]["model_id"] == "test-model"


def test_free_gemini_entry_is_zero_priced_and_uses_gemini_adapter():
    s = config.MODELS["gemini-3.8-flash-free"]
    assert (s.provider, s.model_id) == ("google", "gemini-3.8-flash")
    assert (s.input_per_mtok, s.output_per_mtok, s.cache_read_per_mtok, s.cache_write_per_mtok) == (0, 0, 0, 0)


def test_model_name_from_environment(monkeypatch):
    import importlib
    monkeypatch.setenv("OPSPILOT_OLLAMA_MODEL", "some-local-model")
    cfg = importlib.reload(config)
    try:
        assert cfg.MODELS["ollama-local"].model_id == "some-local-model"
    finally:
        monkeypatch.delenv("OPSPILOT_OLLAMA_MODEL")
        importlib.reload(config)
    assert config.MODELS["ollama-local"].model_id == ""


def test_whole_response_has_a_hard_time_limit(tmp_path):
    """httpx only bounds gaps between bytes; a real request ran 3h17m. The adapter caps the total."""
    import time as _t

    class Slow(FakeHTTP):
        def post(self, url, json):
            if url.endswith("/api/chat"):     # only the chat request is slow
                _t.sleep(2)
            return super().post(url, json)
    h = Slow([reply("late")])
    s = OllamaSession(SPEC, "sys", TOOL_SPECS, 100, client=h, timeout_s=0.3)
    t0 = _t.perf_counter()
    with pytest.raises(TimeoutError, match="timeout_s"):
        s.send(user_text="a")
    assert _t.perf_counter() - t0 < 1.5
    # inside run_agent it becomes a normal api_error status
    factory = lambda spec, system, tools, max_tokens: OllamaSession(spec, system, tools, max_tokens,
                                                                  client=Slow([reply("x")]), timeout_s=0.3)
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "api_error" and "TimeoutError" in rec["error"]


def test_num_ctx_from_environment_and_recorded(monkeypatch, tmp_path):
    import importlib
    monkeypatch.setenv("OPSPILOT_OLLAMA_NUM_CTX", "65536")
    cfg = importlib.reload(config)
    try:
        assert cfg.OLLAMA["num_ctx"] == 65536
        h = FakeHTTP([reply(calls=[("submit_diagnosis", good_diag())])])
        factory = lambda spec, system, tools, max_tokens: OllamaSession(spec, system, tools, max_tokens, client=h)
        rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
        assert h.requests[0]["json"]["options"]["num_ctx"] == 65536
        assert {k: rec["ollama"][k] for k in ("num_ctx", "think", "digest")} == {"num_ctx": 65536, "think": False, "digest": None}
    finally:
        monkeypatch.delenv("OPSPILOT_OLLAMA_NUM_CTX")
        importlib.reload(config)
    assert config.OLLAMA["num_ctx"] == 16384


# ---------------------------------------------------------------- frozen roster (task 1.3)
class TagsHTTP(FakeHTTP):
    """FakeHTTP that also answers GET /api/tags with the given {name: digest}."""
    def __init__(self, replies, tags, parameters=""):
        super().__init__(replies, parameters)
        self.tags = tags

    def get(self, url):
        if url.endswith("/api/version"):
            return FakeResp({"version": "0.40.11"})
        assert url.endswith("/api/tags")
        return FakeResp({"models": [{"name": n, "model": n, "digest": d} for n, d in self.tags.items()]})


def test_frozen_roster_is_the_three_ollama_models():
    assert config.ROSTER_FROZEN and config.FROZEN_KEYS == ("gpt-oss-20b", "qwen3-14b", "qwen3-8b")
    ids = {k: config.MODELS[k].model_id for k in config.FROZEN_KEYS}
    assert ids == {"gpt-oss-20b": "gpt-oss:20b", "qwen3-14b": "qwen3:14b", "qwen3-8b": "qwen3:8b"}
    for k in config.FROZEN_KEYS:
        s = config.MODELS[k]
        assert s.provider == "ollama" and call_cost(s, Usage(10, 10)) == 0.0
    assert [config.MODELS[k].num_ctx for k in config.FROZEN_KEYS] == [131072, 32768, 40960]   # roster test, #42
    assert not config.in_frozen_roster("opus-5.5") and not config.in_frozen_roster("ollama-local")


def test_roster_entry_num_ctx_is_requested():
    spec = config.MODELS["gpt-oss-20b"]
    h = TagsHTTP([reply("x")], {"gpt-oss:20b": spec.digest})
    s = OllamaSession(spec, "sys", TOOL_SPECS, 100, client=h)
    s.send(user_text="a")
    assert h.requests[0]["json"]["options"]["num_ctx"] == 131072
    assert h.requests[0]["json"]["model"] == "gpt-oss:20b"


def test_served_digest_is_recorded(tmp_path):
    spec = config.MODELS["qwen3-8b"]
    h = TagsHTTP([reply(calls=[("submit_diagnosis", good_diag())])], {"qwen3:8b": spec.digest, "other:1b": "cd" * 32})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "submitted" and rec["ollama"]["digest"] == spec.digest
    assert rec["roster_frozen"] is True and rec["model_key"] == "qwen3-8b"


def test_pinned_digest_mismatch_ends_the_run(tmp_path):
    spec = replace(config.MODELS["qwen3-14b"], digest="11" * 32)
    h = TagsHTTP([reply("never sent")], {"qwen3:14b": "22" * 32})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "api_error" and "refusing other weights" in rec["error"]
    assert h.requests == []          # no chat request was made with the wrong weights
    ok = TagsHTTP([reply("x")], {"qwen3:14b": "11" * 32})
    OllamaSession(spec, "s", TOOL_SPECS, 10, client=ok).send(user_text="a")   # matching pin runs


def test_run_record_marks_models_outside_the_frozen_roster(tmp_path):
    h = FakeHTTP([reply(calls=[("submit_diagnosis", good_diag())])])
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["roster_frozen"] is False          # ollama-local smoke test, not a roster model


# ---------------------------------------------------------------- cut or full context (roster test, #42)
def cached_reply(new, cached, out=40, **kw):
    r = reply(**kw, p=new, e=out)
    r["prompt_eval_cached_count"] = cached
    return r


def _run(tmp_path, replies, spec=None):
    h = FakeHTTP(replies)
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    return run_agent(CID, backend=FakeBackend(), spec=spec or SPEC, cost_log=CostLog(tmp_path / "c"),
                     session_factory=factory)


def test_cached_prompt_growth_is_not_a_cut(tmp_path):
    """prompt_eval_count is the whole prompt (Ollama 0.40.11, #42); the cached count is part of it."""
    rec = _run(tmp_path, [cached_reply(2678, 0, calls=[("search_logs", {"query": "e"})]),
                          cached_reply(10900, 2678, calls=[("search_logs", {"query": "f"})]),
                          cached_reply(13400, 10900, calls=[("submit_diagnosis", good_diag())])])
    assert rec["status"] == "submitted"
    assert rec["ollama"]["prompt_tokens"] == [[2678, 0], [10900, 2678], [13400, 10900]]
    assert rec["ollama"]["peak_prompt_tokens"] == 13400          # not 13400 + 10900 (agent 0.4.2's bug)


def test_cached_tokens_are_not_counted_twice_near_the_window(tmp_path):
    """qwen3-8b on the rerun: ~16.8K real of 32K, but 0.4.2 counted ~32K and nearly stopped it."""
    rec = _run(tmp_path, [cached_reply(9000, 0, calls=[("search_logs", {"query": "e"})]),
                          cached_reply(16300, 15500, out=200, calls=[("submit_diagnosis", good_diag())])],
               spec=replace(SPEC, num_ctx=32768))
    assert rec["status"] == "submitted" and rec["ollama"]["peak_prompt_tokens"] == 16300


def test_a_shrinking_prompt_is_not_a_cut(tmp_path):
    """#49: the gpt-oss template hides earlier thinking after a user message, so the prompt shrinks
    with no cut. Agent 0.4.x stopped 35 such runs; the run must go on."""
    rec = _run(tmp_path, [cached_reply(5000, 0, calls=[("search_logs", {"query": "e"})]),
                          cached_reply(3700, 1500, calls=[("submit_diagnosis", good_diag())])],
               spec=replace(SPEC, num_ctx=131072))
    assert rec["status"] == "submitted"


def _session_after_first_reply(num_ctx, p=1000, out=100):
    h = FakeHTTP([reply(calls=[("search_logs", {"query": "e"})], p=p, e=out), reply("ok", p=p + 1, e=10)])
    s = OllamaSession(replace(SPEC, num_ctx=num_ctx), "sys", TOOL_SPECS, 100, client=h)
    t = s.send(user_text="alert")
    return s, h, t.tool_calls[0].id


def test_dense_new_content_is_stopped_before_it_is_sent():
    """#47 guard-test: the run averaged 3.85 chars/token, one result was ~1.9, and the average-based
    estimate let an 8,128-token prompt through an 8,192 window. New content now counts at 1.8 chars/token."""
    assert config.OLLAMA["guard_chars_per_token"] == 1.8 and config.OLLAMA["guard_reply_reserve_min"] == 2048
    s, h, cid = _session_after_first_reply(8192)
    dense = "7" * 9200                         # 9,200 chars: ~5,111 tokens at 1.8, ~2,390 at 3.85
    with pytest.raises(ContextLimitError, match="might not fit"):   # 1,000 + 100 + 5,111 + 2,048 >= 8,192
        s.send(tool_results=[ToolResult(cid, dense)])
    assert len(h.requests) == 1               # the request never reached Ollama


def test_a_prompt_with_room_for_the_reply_is_sent():
    s, h, cid = _session_after_first_reply(8192)
    s.send(tool_results=[ToolResult(cid, "7" * 5000)])    # 1,000 + 100 + 2,778 + 2,048 < 8,192
    assert len(h.requests) == 2


def test_reply_reserve_grows_with_the_largest_reply():
    """A run that has already written a 5,000-token reply keeps 5,000 tokens of room, not 2,048."""
    s, _h, cid = _session_after_first_reply(12000, p=1000, out=5000)
    with pytest.raises(ContextLimitError, match="5000 reserved"):   # 1,000 + 5,000 + 2,000 + 5,000 >= 12,000
        s.send(tool_results=[ToolResult(cid, "7" * 3600)])


def test_window_full_request_is_cost_logged(tmp_path):
    """#47 review: the request that hits the window-full stop had no cost-log line."""
    log = CostLog(tmp_path / "c.jsonl")
    h = FakeHTTP([cached_reply(16300, 300, out=100, calls=[("search_logs", {"query": "e"})])])
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=log, session_factory=factory)
    assert rec["status"] == "api_error" and "context window is full" in rec["error"]
    lines = log.entries()
    assert len(lines) == 1 and lines[0]["usage"]["output_tokens"] == 100


def test_output_cap_hit_with_tool_calls_is_max_tokens(tmp_path):
    """#49: qwen3-8b's 16k-token replies with tool calls were run as tool use."""
    rec = _run(tmp_path, [reply(calls=[("search_logs", {"query": "e"})], reason="length")])
    assert rec["status"] == "max_tokens" and rec["tool_calls_used"] == 0


def test_at_most_n_tool_calls_run_per_turn(tmp_path):
    """#49: qwen3-8b burst 25 tool calls in its first 2-3 turns."""
    n = config.MAX_TOOL_CALLS_PER_TURN
    assert n == 5
    burst = [("search_logs", {"query": f"q{i}"}) for i in range(n + 3)]
    h = FakeHTTP([reply(calls=burst), reply(calls=[("submit_diagnosis", good_diag())])])
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "submitted" and rec["tool_calls_used"] == n and rec["tool_calls_not_run"] == 3
    tool_msgs = [m for m in h.requests[1]["json"]["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == n + 3
    assert sum("Not run: at most 5 tool calls per turn" in m["content"] for m in tool_msgs) == 3


def test_result_cap_is_the_same_smaller_limit_for_every_model():
    """#49: 60k-character results overflowed qwen's 32k window; one cap for all models (same evidence)."""
    assert config.TOOL_LIMITS["max_result_chars"] == 24000


def test_a_full_window_stops_the_run(tmp_path):
    """gpt-oss:20b at 64k on #42: the prompt reached 65,524 of 65,536."""
    rec = _run(tmp_path, [cached_reply(16300, 300, out=100, calls=[("search_logs", {"query": "e"})])])
    assert rec["status"] == "api_error" and "context window is full" in rec["error"]   # 16,400 >= 16,384


def test_roster_num_ctx_beats_the_environment_override(monkeypatch):
    import importlib
    monkeypatch.setenv("OPSPILOT_OLLAMA_NUM_CTX", "8192")
    cfg = importlib.reload(config)
    try:
        h = TagsHTTP([reply("x")], {"qwen3:8b": cfg.MODELS["qwen3-8b"].digest})
        OllamaSession(cfg.MODELS["qwen3-8b"], "s", TOOL_SPECS, 10, client=h).send(user_text="a")
        assert h.requests[0]["json"]["options"]["num_ctx"] == 40960      # frozen value wins
        assert cfg.OLLAMA["num_ctx"] == 8192                              # the default is overridden
    finally:
        monkeypatch.delenv("OPSPILOT_OLLAMA_NUM_CTX")
        importlib.reload(config)


def test_roster_digests_are_pinned():
    """Pinned from Rohit's roster test on #42; a different download of the tag is refused."""
    for k in config.FROZEN_KEYS:
        d = config.MODELS[k].digest
        assert d and len(d) == 64 and all(c in "0123456789abcdef" for c in d)
    with pytest.raises(RuntimeError, match="refusing other weights"):
        OllamaSession(config.MODELS["qwen3-14b"], "s", TOOL_SPECS, 10,
                      client=TagsHTTP([reply("x")], {"qwen3:14b": "0" * 64})).send(user_text="a")
    with pytest.raises(RuntimeError):     # a pinned model whose digest can't be read is refused too
        OllamaSession(config.MODELS["qwen3-14b"], "s", TOOL_SPECS, 10, client=FakeHTTP([reply("x")])).send(user_text="a")


# ---------------------------------------------------------------- judge records and latency (pending work)
def test_ollama_judge_record_has_version_and_context(tmp_path):
    """Rule 7.6: a local judge run records the weights it was served, like an agent run."""
    from opspilot.agent.judge import run_judge
    spec = config.MODELS["qwen3-14b"]
    h = TagsHTTP([reply(calls=[("submit_verdict", {"verdict": "reject", "confidence": 0.7, "reasons": ["x"]})])],
                 {"qwen3:14b": spec.digest})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    d = good_diag()
    d["produced_by"] = {"model_id": "gpt-oss:20b", "run_id": "agent-x", "attempt": 1}
    rec = run_judge(d, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "submitted" and rec["roster_frozen"] is True
    assert rec["ollama"]["digest"] == spec.digest and rec["ollama"]["num_ctx"] == 32768
    assert rec["ollama"]["prompt_tokens"] == [[500, 0]]


def test_latency_table_reports_time_per_model(tmp_path):
    import json as _json

    from opspilot.agent.sweep import latency_table

    def write(path, rec):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json.dumps(rec), encoding="utf-8")
    base = {"record_type": "agent_run", "model_key": "qwen3-8b", "repeat": 1}
    write(tmp_path / "qwen3-8b" / "a.json", base | {"status": "submitted", "latency_s": 100.0})
    write(tmp_path / "qwen3-8b" / "b.json", base | {"status": "invalid_submission", "latency_s": 300.0})
    write(tmp_path / "qwen3-8b" / "a.r2.json", base | {"repeat": 2, "status": "submitted", "latency_s": 999.0})
    write(tmp_path / "judge" / "gpt-oss-20b" / "j.json",
          {"record_type": "judge_run", "judge_model_key": "gpt-oss-20b", "latency_s": 50.0})
    (tmp_path / "manifest.json").write_text('{"n_cases": 4}', encoding="utf-8")
    t = latency_table(tmp_path)
    a = t["agent"]["qwen3-8b"]
    assert (a["runs"], a["total_s"], a["median_s"], a["max_s"]) == (2, 400.0, 200.0, 300.0)   # repeat 2 left out
    assert a["seconds_per_submitted"] == 400.0 and a["status_counts"] == {"submitted": 1, "invalid_submission": 1}
    assert t["judge"]["gpt-oss-20b"]["runs"] == 1 and "D9 (e)" in t["note"]
    # D9 (e), corrected on #48: two of N = 4 cases have no saved run -> not computable (never 0 s), counts beside it
    assert (a["d9_seconds_per_case"], a["cases_without_saved_run"], a["saved_runs_not_submitted"]) == (None, 2, 1)
    assert "not computable" in t["note"]
    (tmp_path / "manifest.json").write_text('{"n_cases": 2}', encoding="utf-8")   # every case has a saved run
    b = latency_table(tmp_path)["agent"]["qwen3-8b"]
    assert (b["d9_seconds_per_case"], b["cases_without_saved_run"]) == (200.0, 0)        # 400 s over N = 2


def test_guard_test_command_trips_the_guards(tmp_path):
    """`python -m opspilot.agent guard-test`: in-memory override only, record marked, saved apart."""
    from opspilot.agent.sweep import guard_test
    spec = config.MODELS["qwen3-8b"]
    big = TagsHTTP([cached_reply(9000, 0, calls=[("search_logs", {"query": "e"})])], {"qwen3:8b": spec.digest})
    fac = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=big)
    r = guard_test("qwen3-8b", CID, num_ctx=8192, out_dir=tmp_path, backend_factory=lambda rid: FakeBackend(),
                   session_factory=fac)
    assert r["status"] == "api_error" and "ContextLimitError" in r["error"] and r["num_ctx_sent"] == 8192
    assert config.MODELS["qwen3-8b"].num_ctx == 40960                   # roster entry untouched
    wrong = TagsHTTP([reply("never")], {"qwen3:8b": spec.digest})
    fac2 = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=wrong)
    r2 = guard_test("qwen3-8b", CID, wrong_digest=True, out_dir=tmp_path, backend_factory=lambda rid: FakeBackend(),
                    session_factory=fac2)
    assert r2["status"] == "api_error" and "refusing other weights" in r2["error"] and wrong.requests == []
    import json as _json
    saved = [_json.loads(p.read_text(encoding="utf-8")) for p in tmp_path.glob("guardtest-*.json")]
    assert len(saved) == 2 and all("guard_test" in s for s in saved)


# ---------------------------------------------------------------- fixed decoding and provenance (agent 0.5.0)
def test_seed_is_sent_and_recorded_with_server_version_and_digest(tmp_path):
    spec = config.MODELS["qwen3-8b"]
    h = TagsHTTP([reply(calls=[("submit_diagnosis", good_diag())])], {"qwen3:8b": spec.digest})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    log = CostLog(tmp_path / "c.jsonl")
    rec = run_agent(CID, backend=FakeBackend(), spec=spec, cost_log=log, session_factory=factory)
    from opspilot.agent.loop import run_seed
    assert config.OLLAMA["seed"] == 20261117
    expected = run_seed("agent", CID, 1, 1)
    assert h.requests[0]["json"]["options"]["seed"] == expected != 20261117      # derived, not the base
    o = rec["ollama"]
    assert (o["seed"], o["seed_base"], o["server_version"]) == (expected, 20261117, "0.40.11")
    assert (o["temperature"], o["temperature_source"]) == (None, "server default (model publishes none)")
    assert [e["digest"] for e in log.entries()] == [spec.digest]        # rule 7.3: version in the cost log


def test_temperature_is_sent_only_when_configured(monkeypatch):
    monkeypatch.setitem(config.OLLAMA, "temperature", 0)
    h = FakeHTTP([reply("x")])
    OllamaSession(SPEC, "s", TOOL_SPECS, 10, client=h).send(user_text="a")
    assert h.requests[0]["json"]["options"]["temperature"] == 0


def test_unreadable_server_version_is_not_fatal(tmp_path):
    class NoVersion(TagsHTTP):
        def get(self, url):
            if url.endswith("/api/version"):
                raise RuntimeError("no such endpoint")
            return super().get(url)
    spec = config.MODELS["qwen3-8b"]
    h = NoVersion([reply(calls=[("submit_diagnosis", good_diag())])], {"qwen3:8b": spec.digest})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "submitted" and rec["ollama"]["server_version"] is None



def test_run_seeds_are_reproducible_and_differ_across_repeats_attempts_and_roles():
    """Sonika's design (#46): each run reproducible from its record, repeats still differ."""
    from opspilot.agent.loop import run_seed
    a1 = run_seed("agent", "re2-tt-004", 1, 1)
    assert a1 == run_seed("agent", "re2-tt-004", 1, 1) and 0 <= a1 < 2**31
    others = {run_seed("agent", "re2-tt-004", 2, 1), run_seed("agent", "re2-tt-004", 1, 2),
              run_seed("agent", "re2-tt-005", 1, 1), run_seed("judge", "re2-tt-004", "agent-x")}
    assert a1 not in others and len(others) == 4


def test_sweep_repeats_get_their_own_seeds(tmp_path, monkeypatch):
    from opspilot.agent.loop import run_seed
    from opspilot.agent.sweep import run_sweep
    monkeypatch.setattr(config, "GATE1_SIGNED_OFF", True)
    spec = config.MODELS["qwen3-8b"]
    seen = []

    def factory(sp, system, tools, max_tokens):
        h = TagsHTTP([reply(calls=[("submit_diagnosis", good_diag())])], {"qwen3:8b": spec.digest})
        seen.append(h)
        return OllamaSession(sp, system, tools, max_tokens, client=h)
    run_sweep(case_ids=[CID], model_keys=["qwen3-8b"], out_dir=tmp_path, max_cost_usd=0.0, repeats=2,
              backend_factory=lambda rid: FakeBackend(), session_factory=factory, log=lambda m: None)
    sent = [h.requests[0]["json"]["options"]["seed"] for h in seen]
    assert sent == [run_seed("agent", CID, 1, 1), run_seed("agent", CID, 2, 1)] and sent[0] != sent[1]


PARAMS = 'repeat_penalty 1\nstop "<|im_end|>"\ntemperature 0.6\ntop_k 20'


def test_model_default_temperature_is_read_sent_and_recorded(tmp_path):
    spec = config.MODELS["qwen3-14b"]
    h = TagsHTTP([reply(calls=[("submit_diagnosis", good_diag())])], {"qwen3:14b": spec.digest},
                 parameters=PARAMS)
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert h.shows == [{"model": "qwen3:14b"}]
    assert h.requests[0]["json"]["options"]["temperature"] == 0.6
    assert (rec["ollama"]["temperature"], rec["ollama"]["temperature_source"]) == (0.6, "model default (api/show)")


def test_judge_seed_is_keyed_by_the_judged_run(tmp_path):
    from opspilot.agent.judge import run_judge
    from opspilot.agent.loop import run_seed
    spec = config.MODELS["gpt-oss-20b"]
    h = TagsHTTP([reply(calls=[("submit_verdict", {"verdict": "reject", "confidence": 0.7, "reasons": ["x"]})])],
                 {"gpt-oss:20b": spec.digest})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    d = good_diag()
    d["produced_by"] = {"model_id": "qwen3:8b", "run_id": "agent-y", "attempt": 1}
    rec = run_judge(d, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["ollama"]["seed"] == run_seed("judge", CID, "agent-y") == h.requests[0]["json"]["options"]["seed"]


# ---------------------------------------------------------------- per-model guard rate (#52 batch, agent 0.7.1)
def test_guard_rate_is_per_model_from_the_roster():
    """Rohit's #52 batch on the compact text: qwen ~1.3 chars/token (min 1.293), gpt-oss ~1.9 (min 1.887).
    One shared 1.8 let qwen estimates run up to 2,578 tokens low."""
    rates = {k: config.MODELS[k].guard_chars_per_token for k in config.FROZEN_KEYS}
    assert rates == {"gpt-oss-20b": 1.8, "qwen3-14b": 1.2, "qwen3-8b": 1.2}
    for k, measured_min in (("gpt-oss-20b", 1.887), ("qwen3-14b", 1.293), ("qwen3-8b", 1.315)):
        assert rates[k] < measured_min                       # the estimate errs high for every model
    assert config.MODELS["ollama-local"].guard_chars_per_token is None
    assert OllamaSession(SPEC, "s", TOOL_SPECS, 10, client=FakeHTTP([])).guard_chars_per_token == 1.8   # default


def test_qwen_rate_stops_what_the_shared_rate_let_through():
    """At 1.8 a qwen prompt could be estimated low; at qwen's own 1.2 the same content is stopped."""
    # max_tokens=None: this test is about the rate, with the 2,048 reserve floor (the reply cap has its own test)
    spec = replace(config.MODELS["qwen3-14b"], num_ctx=32768, digest=None, max_tokens=None)
    h = FakeHTTP([reply(calls=[("search_logs", {"query": "e"})], p=20000, e=100)])
    s = OllamaSession(spec, "s", TOOL_SPECS, 100, client=h)
    t = s.send(user_text="alert")
    content = "1" * 13000                     # ~10,000 tokens at qwen's real ~1.3; 7,222 at 1.8; 10,833 at 1.2
    # at 1.8: 20,000 + 100 + 7,222 + 2,048 = 29,370 < 32,768 -> would be sent although the real prompt
    # (~30,100 + reply) leaves no room; at 1.2: 20,000 + 100 + 10,833 + 2,048 = 32,981 >= 32,768 -> stopped
    with pytest.raises(ContextLimitError, match="1.2 characters per token"):
        s.send(tool_results=[ToolResult(t.tool_calls[0].id, content)])


def test_run_record_states_the_guard_rate(tmp_path):
    spec = config.MODELS["qwen3-8b"]
    h = TagsHTTP([reply(calls=[("submit_diagnosis", good_diag())])], {"qwen3:8b": spec.digest})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["ollama"]["guard_chars_per_token"] == 1.2


# ---------------------------------------------------------------- per-model reply cap (#49, agent 0.8.0)
def test_reply_cap_is_per_model_and_reserved_by_the_guard():
    """Rohit's a09b6f reply sizes (#49): caps just above each model's largest normal reply."""
    caps = {k: config.MODELS[k].max_tokens for k in config.FROZEN_KEYS}
    assert caps == {"gpt-oss-20b": 5000, "qwen3-14b": 4500, "qwen3-8b": 6500}
    for k, largest_normal in (("gpt-oss-20b", 4834), ("qwen3-14b", 4067), ("qwen3-8b", 6369)):
        assert caps[k] > largest_normal
        assert config.reply_cap(config.MODELS[k], config.AGENT_CAPS.max_tokens) == caps[k]
        assert config.reply_cap(config.MODELS[k], config.JUDGE_CAPS.max_tokens) == min(caps[k], config.JUDGE_CAPS.max_tokens)
    assert config.reply_cap(SPEC, 16000) == 16000                    # no model cap: the role's cap


def test_capped_model_reserves_its_whole_cap():
    """re2-tt-046 on a09b6f: a 16k runaway reply on a 16.9k prompt overflowed 32,768. With the reserve equal to
    the cap sent, a prompt that leaves less room than the cap is stopped before sending."""
    spec = replace(config.MODELS["qwen3-14b"], digest=None)        # num_ctx 32768, max_tokens 4500
    h = FakeHTTP([reply(calls=[("search_logs", {"query": "e"})], p=26000, e=300)])
    s = OllamaSession(spec, "s", TOOL_SPECS, config.reply_cap(spec, 16000), client=h)
    assert s.options["num_predict"] == 4500
    t = s.send(user_text="alert")
    # 26,000 + 300 + 2,500/1.2 (2,084) + 4,500 = 32,884 >= 32,768 -> stopped; the 2,048 floor would have let it go
    with pytest.raises(ContextLimitError, match="4500 reserved"):
        s.send(tool_results=[ToolResult(t.tool_calls[0].id, "x" * 2500)])


def test_run_record_states_the_reply_cap(tmp_path):
    spec = config.MODELS["gpt-oss-20b"]
    h = TagsHTTP([reply(calls=[("submit_diagnosis", good_diag())])], {"gpt-oss:20b": spec.digest})
    factory = lambda sp, system, tools, max_tokens: OllamaSession(sp, system, tools, max_tokens, client=h)
    rec = run_agent(CID, backend=FakeBackend(), spec=spec, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["ollama"]["num_predict"] == 5000 == h.requests[0]["json"]["options"]["num_predict"]


# ---------------------------------------------------------------- HTTP errors keep Ollama's reason (#37)

class _ErrResp:
    def __init__(self, status, text):
        self.status_code, self.text = status, text

    def raise_for_status(self):
        raise AssertionError("the adapter must report the body before raise_for_status drops it")

    def json(self):
        raise ValueError("not JSON")


class _ErrHTTP(FakeHTTP):
    def __init__(self, resp):
        super().__init__([])
        self.resp = resp

    def post(self, url, json):
        if url.endswith("/api/show"):
            return FakeResp({"parameters": ""})
        self.requests.append({"url": url, "json": json})
        return self.resp


def _err_session(resp):
    from opspilot.agent.models import OllamaSession as S
    return S(SPEC, "sys", TOOL_SPECS + [SUBMIT_DIAGNOSIS_SPEC], 1000, client=_ErrHTTP(resp), base_url="http://x:11434")


def test_http_500_keeps_ollamas_error_body():
    from opspilot.agent.models import OllamaHTTPError
    s = _err_session(_ErrResp(500, '{"error":"failed to parse tool call"}'))
    with pytest.raises(OllamaHTTPError) as ei:
        s.send("hi")
    msg = str(ei.value)
    assert msg.startswith("Ollama HTTP 500 on /api/chat after ") and "failed to parse tool call" in msg


def test_http_error_body_is_capped():
    from opspilot.agent.models import OllamaHTTPError
    s = _err_session(_ErrResp(502, "x" * 5000))
    s.error_body_max_chars = 100
    with pytest.raises(OllamaHTTPError) as ei:
        s.send("hi")
    msg = str(ei.value)
    assert "(first 100 chars)" in msg and "x" * 100 in msg and "x" * 101 not in msg


def test_http_error_ends_the_run_as_api_error_with_the_body(tmp_path):
    resp = _ErrResp(500, '{"error":"model runner has unexpectedly stopped"}')
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"),
                    session_factory=lambda spec, system, tools, max_tokens: _err_session(resp))
    assert rec["status"] == "api_error"
    assert rec["error"].startswith("OllamaHTTPError: Ollama HTTP 500") and "unexpectedly stopped" in rec["error"]
