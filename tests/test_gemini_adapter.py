"""Gemini adapter tests (Adhi). Responses are built with the real google-genai types; the client is
a fake, so no API call is made and no key is needed."""
from __future__ import annotations

import json

import pytest
from google.genai import types

from opspilot.agent import config
from opspilot.agent.cost import CostLog, call_cost
from opspilot.agent.loop import SUBMIT_DIAGNOSIS_SPEC, run_agent
from opspilot.agent.models import GeminiSession, ToolResult, _inline_refs, open_session
from opspilot.tools.interface import TOOL_SPECS
from tests.test_agent import CID, FakeBackend, good_diag

SPEC = config.MODELS["gemini-4-carbon"]


def resp(parts=None, finish="STOP", prompt=1000, cached=0, out=50, thoughts=20, block=None, model="gemini-4-carbon"):
    cands = None if parts is None else [types.Candidate(content=types.Content(role="model", parts=parts),
                                                        finish_reason=finish)]
    return types.GenerateContentResponse(
        candidates=cands, model_version=model, response_id="r1",
        prompt_feedback=types.GenerateContentResponsePromptFeedback(block_reason=block) if block else None,
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt, cached_content_token_count=cached,
            candidates_token_count=out, thoughts_token_count=thoughts))


def call_part(name, args, fid=None, sig=None):
    return types.Part(function_call=types.FunctionCall(name=name, args=args, id=fid), thought_signature=sig)


class FakeClient:
    def __init__(self, responses):
        self.responses, self.requests = list(responses), []
        self.models = self

    def generate_content(self, *, model, contents, config):
        self.requests.append({"model": model, "contents": list(contents), "config": config})
        return self.responses.pop(0)


def session(responses):
    c = FakeClient(responses)
    return GeminiSession(SPEC, "sys", TOOL_SPECS + [SUBMIT_DIAGNOSIS_SPEC], 1000, client=c), c


def test_roster_entry_and_dispatch():
    assert SPEC.provider == "google" and SPEC.model_id == "gemini-4-carbon"
    assert None not in (SPEC.input_per_mtok, SPEC.output_per_mtok, SPEC.cache_read_per_mtok, SPEC.cache_write_per_mtok)
    from google import genai
    real_client = genai.Client
    try:   # open_session picks the Gemini adapter; Client() is stubbed so no key is needed
        genai.Client = lambda *a, **k: FakeClient([])
        assert isinstance(open_session(SPEC, "s", TOOL_SPECS, 10), GeminiSession)
    finally:
        genai.Client = real_client


def test_request_shape():
    s, c = session([resp([types.Part.from_text(text="hi")])])
    s.send(user_text="alert")
    cfg = c.requests[0]["config"]
    assert c.requests[0]["model"] == "gemini-4-carbon"
    assert cfg.system_instruction == "sys" and cfg.max_output_tokens == 1000
    assert cfg.automatic_function_calling.disable is True
    assert cfg.temperature is None and cfg.thinking_config is None   # effort unset in the roster
    names = [d.name for d in cfg.tools[0].function_declarations]
    assert names == [t["name"] for t in TOOL_SPECS] + ["submit_diagnosis"]
    submit = cfg.tools[0].function_declarations[-1].parameters_json_schema
    assert "$ref" not in json.dumps(submit) and "$defs" not in submit   # refs inlined


def test_inline_refs_keeps_meaning():
    s = {"$defs": {"x": {"type": "string", "minLength": 1}},
         "type": "object", "properties": {"a": {"$ref": "#/$defs/x", "description": "d"},
                                          "b": {"type": "array", "items": {"$ref": "#/$defs/x"}}}}
    out = _inline_refs(s)
    assert out == {"type": "object", "properties": {"a": {"type": "string", "minLength": 1, "description": "d"},
                                                    "b": {"type": "array", "items": {"type": "string", "minLength": 1}}}}


def test_function_calls_ids_results_and_history():
    s, c = session([
        resp([call_part("search_logs", {"query": "error"}, sig=b"sig1"), call_part("get_trace_path", {}, fid="gid7")],
             finish="STOP"),
        resp([types.Part.from_text(text="done")]),
    ])
    t = s.send(user_text="alert")
    assert t.stop_reason == "tool_use" and [x.name for x in t.tool_calls] == ["search_logs", "get_trace_path"]
    assert t.tool_calls[0].input == {"query": "error"}
    s.send(tool_results=[ToolResult(t.tool_calls[0].id, "ok"), ToolResult(t.tool_calls[1].id, "bad", True)])
    contents = c.requests[1]["contents"]
    assert contents[1].role == "model" and contents[1].parts[0].thought_signature == b"sig1"   # sent back unchanged
    frs = [p.function_response for p in contents[2].parts]
    assert (frs[0].name, frs[0].id, frs[0].response) == ("search_logs", None, {"result": "ok"})
    assert (frs[1].name, frs[1].id, frs[1].response) == ("get_trace_path", "gid7", {"error": "bad"})


def test_usage_mapping_and_cost():
    s, _ = session([resp([types.Part.from_text(text="x")], prompt=10_000, cached=4_000, out=300, thoughts=700)])
    t = s.send(user_text="a")
    assert (t.usage.input_tokens, t.usage.cache_read_input_tokens, t.usage.output_tokens) == (6_000, 4_000, 1_000)
    # 6000*2 + 4000*0.10 + 1000*10 per 1M
    assert call_cost(SPEC, t.usage) == pytest.approx((6000 * 2.0 + 4000 * 0.10 + 1000 * 10.0) / 1e6)


@pytest.mark.parametrize("r,stop,cat", [
    ({"parts": [types.Part.from_text(text="")], "finish": "SAFETY"}, "refusal", "SAFETY"),
    ({"parts": None, "block": "PROHIBITED_CONTENT"}, "refusal", "prompt_blocked:PROHIBITED_CONTENT"),
    ({"parts": [types.Part.from_text(text="cut")], "finish": "MAX_TOKENS"}, "max_tokens", None),
    ({"parts": [types.Part.from_text(text="oops")], "finish": "MALFORMED_FUNCTION_CALL"}, "end_turn", None),
])
def test_stop_reasons(r, stop, cat):
    s, _ = session([resp(**r)])
    t = s.send(user_text="a")
    assert t.stop_reason == stop and t.refusal_category == cat and t.tool_calls == []


def test_thought_text_is_not_returned_as_answer():
    s, _ = session([resp([types.Part(text="secret reasoning", thought=True), types.Part.from_text(text="answer")])])
    assert s.send(user_text="a").text == "answer"


def test_full_agent_run_through_gemini_adapter(tmp_path):
    """run_agent end to end with the Gemini adapter and a fake client: investigate, submit."""
    client = FakeClient([
        resp([call_part("query_metrics", {"service": "cartservice", "metric": "%cpu%"})]),
        resp([call_part("submit_diagnosis", good_diag())]),
    ])
    factory = lambda spec, system, tools, max_tokens: GeminiSession(spec, system, tools, max_tokens, client=client)
    log = CostLog(tmp_path / "c.jsonl")
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=log, session_factory=factory)
    assert rec["status"] == "submitted" and rec["provider"] == "google" and rec["tool_calls_used"] == 1
    assert rec["diagnosis"]["produced_by"]["model_id"] == "gemini-4-carbon"
    assert rec["served_models"] == ["gemini-4-carbon"]
    assert len(log.entries()) == 2 and rec["cost_usd"] == pytest.approx(2 * (1000 * 2.0 + 70 * 10.0) / 1e6)


def test_real_client_gets_timeout_and_retries(monkeypatch):
    """No timeout made a free-tier request hang 17 minutes (issue #23)."""
    from google import genai
    seen = {}

    def fake_client(**kw):
        seen.update(kw)
        return FakeClient([])
    monkeypatch.setattr(genai, "Client", fake_client)
    GeminiSession(SPEC, "s", TOOL_SPECS, 10)
    ho = seen["http_options"]
    assert ho.timeout == int(config.GEMINI["timeout_s"] * 1000)
    assert ho.retry_options.attempts == config.GEMINI["retry_attempts"]
    assert ho.retry_options.initial_delay == config.GEMINI["retry_initial_delay_s"]
    assert ho.retry_options.max_delay == config.GEMINI["retry_max_delay_s"]
    assert 429 not in ho.retry_options.http_status_codes   # free-tier daily cap: retrying only burns quota
    assert 503 in ho.retry_options.http_status_codes


@pytest.mark.parametrize("key,model", [("gemini-3.8-flash-free", "gemini-3.8-flash"),
                                       ("gemini-3.6-flash-free", "gemini-3.6-flash"),
                                       ("gemini-3.5-flash-lite-free", "gemini-3.5-flash-lite")])
def test_free_entries_are_zero_priced_gemini(key, model):
    s = config.MODELS[key]
    assert (s.provider, s.model_id) == ("google", model)
    assert (s.input_per_mtok, s.output_per_mtok, s.cache_read_per_mtok, s.cache_write_per_mtok) == (0, 0, 0, 0)


def test_timeout_ends_the_run_with_api_error(tmp_path):
    import httpx

    class Hangs(FakeClient):
        def generate_content(self, **kw):
            raise httpx.ReadTimeout("timed out")
    factory = lambda spec, system, tools, max_tokens: GeminiSession(spec, system, tools, max_tokens, client=Hangs([]))
    rec = run_agent(CID, backend=FakeBackend(), spec=SPEC, cost_log=CostLog(tmp_path / "c"), session_factory=factory)
    assert rec["status"] == "api_error" and "ReadTimeout" in rec["error"] and rec["cost_usd"] == 0.0
