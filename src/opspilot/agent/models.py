"""Model clients behind one small interface, so the agent loop is provider-agnostic.

A `ModelSession` holds one conversation in the provider's own message format (Anthropic needs
the full response content, including thinking blocks, sent back unchanged). The loop only sees
normalised `Turn` objects.

Adapters:
- AnthropicSession: Claude via the official `anthropic` SDK (Messages API, manual tool loop).
- GeminiSession: Gemini via the official `google-genai` SDK (manual function-calling loop).
- OllamaSession: a local open-weights model via Ollama's native /api/chat (no API cost).
- ScriptedSession: replays fixed turns. For tests and dry runs; never calls an API.
The remaining providers in the candidate roster (OpenAI, open-weights, low-cost) are [NEEDS]
in the plan. Their adapters are written once the roster is frozen (task 1.3), against each
SDK's real documentation (CLAUDE.md rule 0.5).

Notes on Anthropic behaviour that matter for the study (checked against Anthropic's API docs):
- Claude Opus 5.5 rejects temperature/top_p/top_k, and Sonnet 5.5 rejects non-default values,
  so decoding cannot be fixed
  (configs/agent.toml [decoding]). Thinking is always on for Opus 5.5; depth is set by `effort`.
- Forced tool_choice ("any"/"tool") returns 400 on these models, so the loop uses "auto" and
  asks for `submit_diagnosis` in the prompt.
- Server-side refusal fallbacks are deliberately NOT enabled: a fallback would let a different
  model answer under this model's name and corrupt the comparison. A refusal is recorded as
  stop_reason "refusal".
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol, Self

from .config import ModelSpec


@dataclass
class ToolCall:
    id: str
    name: str
    input: Any


class OllamaHTTPError(RuntimeError):
    """Ollama answered /api/chat with an HTTP error. The message keeps the status, the request's latency and
    the start of the response body, where Ollama puts its own error text, so the run record's `error` says
    why (#37: 8 judge runs ended on HTTP 500s whose cause was lost). The run still ends as api_error."""


class ContextLimitError(RuntimeError):
    """A local model's context window was cut or filled (Ollama). The run ends as api_error with this
    name in `error`, so it is a setup failure to fix before the sweep, not a model mistake. When it is
    raised after a response (window full), `usage`, `latency_s` and `model` describe that request, so
    the loop can still write its cost-log line (#47 review)."""

    def __init__(self, msg: str, *, usage: Usage | None = None, latency_s: float = 0.0, model: str | None = None):
        super().__init__(msg)
        self.usage, self.latency_s, self.model = usage, latency_s, model


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    def __iadd__(self, o: Usage) -> Self:
        self.input_tokens += o.input_tokens
        self.output_tokens += o.output_tokens
        self.cache_read_input_tokens += o.cache_read_input_tokens
        self.cache_creation_input_tokens += o.cache_creation_input_tokens
        return self

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Turn:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    usage: Usage
    model: str
    request_id: str | None = None
    latency_s: float = 0.0
    refusal_category: str | None = None


@dataclass
class ToolResult:
    tool_call_id: str
    content: str
    is_error: bool = False


class ModelSession(Protocol):
    spec: ModelSpec
    def send(self, user_text: str | None = None,
             tool_results: list[ToolResult] | None = None) -> Turn: ...


# --------------------------------------------------------------------------- Anthropic
class AnthropicSession:
    def __init__(self, spec: ModelSpec, system: str, tools: list[dict], max_tokens: int,
                 client: Any = None):
        import anthropic
        self.spec = spec
        self.system = system
        self.tools = tools
        self.max_tokens = max_tokens
        self.client = client or anthropic.Anthropic()
        self.messages: list[dict] = []

    def send(self, user_text: str | None = None,
             tool_results: list[ToolResult] | None = None) -> Turn:
        content: list[dict] = []
        for r in tool_results or []:
            content.append({"type": "tool_result", "tool_use_id": r.tool_call_id,
                            "content": r.content, "is_error": r.is_error})
        if user_text:
            content.append({"type": "text", "text": user_text})
        if not content:
            raise ValueError("send() needs user_text or tool_results")
        self.messages.append({"role": "user", "content": content})

        kwargs: dict[str, Any] = {
            "model": self.spec.model_id, "max_tokens": self.max_tokens, "system": self.system,
            "tools": self.tools, "messages": self.messages,
            "cache_control": {"type": "ephemeral"},   # system + tools + history are a stable prefix
        }
        if self.spec.effort:
            kwargs["output_config"] = {"effort": self.spec.effort}

        t0 = time.perf_counter()
        resp = self.client.messages.create(**kwargs)
        latency = time.perf_counter() - t0

        # Append the full content (thinking blocks included) so the next request is valid.
        self.messages.append({"role": "assistant", "content": resp.content})

        u = resp.usage
        usage = Usage(
            input_tokens=u.input_tokens or 0, output_tokens=u.output_tokens or 0,
            cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0)
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [ToolCall(b.id, b.name, b.input) for b in resp.content if b.type == "tool_use"]
        cat = None
        if resp.stop_reason == "refusal" and getattr(resp, "stop_details", None):
            cat = getattr(resp.stop_details, "category", None)
        return Turn(text=text, tool_calls=calls, stop_reason=resp.stop_reason, usage=usage,
                    model=resp.model, request_id=getattr(resp, "_request_id", None),
                    latency_s=round(latency, 3), refusal_category=cat)


# --------------------------------------------------------------------------- scripted (tests)
@dataclass
class ScriptedSession:
    """Replays pre-written turns. Records what the loop sent, for assertions."""
    spec: ModelSpec
    turns: list[Turn]
    sent: list[dict] = field(default_factory=list)

    def send(self, user_text: str | None = None,
             tool_results: list[ToolResult] | None = None) -> Turn:
        self.sent.append({"user_text": user_text, "tool_results": tool_results or []})
        if not self.turns:
            return Turn(text="", tool_calls=[], stop_reason="end_turn", usage=Usage(),
                        model=self.spec.model_id)
        return self.turns.pop(0)


# --------------------------------------------------------------------------- Google Gemini
# Checked against the installed google-genai 2.8.0 SDK (types and field descriptions) and Google's
# Gemini API pricing page (aistudio.google.com/docs/pricing, read 2026-11-11). Not yet run against
# the real API: no key was available when this was written.
#
# Token accounting (SDK field descriptions):
#   prompt_token_count includes cached tokens -> uncached input = prompt - cached
#   cached_content_token_count                -> cache reads
#   candidates_token_count + thoughts_token_count -> output (pricing: "including thinking tokens")
#   tool_use_prompt_token_count (server-side tool results fed back as input) -> counted as input
_GEMINI_REFUSAL = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY",
                   "IMAGE_PROHIBITED_CONTENT", "IMAGE_RECITATION", "LANGUAGE"}


def _inline_refs(schema: dict) -> dict:
    """Return a copy of a JSON schema with local $refs ('#/$defs/x') inlined and $defs removed.
    Our schemas have no recursive refs. Done so the schema doesn't depend on whether a provider's
    tool-schema parser resolves $ref."""
    import copy
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                target = copy.deepcopy(defs[ref.split("/")[-1]])
                rest = {k: v for k, v in node.items() if k != "$ref"}
                return walk({**target, **rest})
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(copy.deepcopy(schema))


class GeminiSession:
    """Gemini via the official google-genai SDK, manual function-calling loop.

    Reads GOOGLE_API_KEY or GEMINI_API_KEY from the environment (the SDK's own rule). Automatic
    function calling is disabled: the agent loop runs every tool itself. The model's full response
    content (including thought signatures) is sent back unchanged on the next request."""

    def __init__(self, spec: ModelSpec, system: str, tools: list[dict], max_tokens: int,
                 client: Any = None):
        from google import genai
        from google.genai import types
        self.types = types
        self.spec = spec
        if client is None:
            from . import config as _cfg
            g = _cfg.GEMINI
            client = genai.Client(http_options=types.HttpOptions(
                timeout=int(float(g.get("timeout_s", 300)) * 1000),   # the SDK takes milliseconds
                retry_options=types.HttpRetryOptions(
                    attempts=int(g.get("retry_attempts", 3)),
                    initial_delay=float(g.get("retry_initial_delay_s", 1.0)),
                    max_delay=float(g.get("retry_max_delay_s", 60.0)),
                    http_status_codes=[int(c) for c in g.get("retry_status_codes", [408, 500, 502, 503, 504])])))
        self.client = client
        decls = [types.FunctionDeclaration(name=t["name"], description=t.get("description", ""),
                                           parameters_json_schema=_inline_refs(t["input_schema"]))
                 for t in tools]
        kwargs: dict[str, Any] = {
            "system_instruction": system, "tools": [types.Tool(function_declarations=decls)],
            "max_output_tokens": max_tokens,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True)}
        if spec.effort:   # Gemini's equivalent knob is thinking_level (MINIMAL/LOW/MEDIUM/HIGH)
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=spec.effort.upper())
        self.config = types.GenerateContentConfig(**kwargs)
        self.contents: list[Any] = []
        self._calls: dict[str, tuple[str, str | None]] = {}   # our id -> (function name, Gemini's id)
        self._n = 0

    def send(self, user_text: str | None = None,
             tool_results: list[ToolResult] | None = None) -> Turn:
        T = self.types
        parts = []
        for r in tool_results or []:
            name, real_id = self._calls[r.tool_call_id]
            payload = {"error": r.content} if r.is_error else {"result": r.content}
            parts.append(T.Part(function_response=T.FunctionResponse(id=real_id, name=name, response=payload)))
        if user_text:
            parts.append(T.Part.from_text(text=user_text))
        if not parts:
            raise ValueError("send() needs user_text or tool_results")
        self.contents.append(T.Content(role="user", parts=parts))

        t0 = time.perf_counter()
        resp = self.client.models.generate_content(model=self.spec.model_id, contents=self.contents,
                                                   config=self.config)
        latency = time.perf_counter() - t0

        um = resp.usage_metadata
        prompt = (getattr(um, "prompt_token_count", 0) or 0) if um else 0
        cached = (getattr(um, "cached_content_token_count", 0) or 0) if um else 0
        tool_in = (getattr(um, "tool_use_prompt_token_count", 0) or 0) if um else 0
        out = ((getattr(um, "candidates_token_count", 0) or 0) + (getattr(um, "thoughts_token_count", 0) or 0)) if um else 0
        usage = Usage(input_tokens=max(prompt - cached, 0) + tool_in, output_tokens=out,
                      cache_read_input_tokens=cached, cache_creation_input_tokens=0)
        served = getattr(resp, "model_version", None) or self.spec.model_id

        fb = getattr(resp, "prompt_feedback", None)
        if fb is not None and getattr(fb, "block_reason", None):
            reason = getattr(fb.block_reason, "name", str(fb.block_reason))
            return Turn(text="", tool_calls=[], stop_reason="refusal", usage=usage, model=served,
                        request_id=getattr(resp, "response_id", None), latency_s=round(latency, 3),
                        refusal_category=f"prompt_blocked:{reason}")
        cand = (resp.candidates or [None])[0]
        if cand is None or cand.content is None:
            reason = getattr(getattr(cand, "finish_reason", None), "name", None) if cand else None
            return Turn(text="", tool_calls=[], stop_reason="refusal" if reason in _GEMINI_REFUSAL else
                        ("max_tokens" if reason == "MAX_TOKENS" else "end_turn"), usage=usage, model=served,
                        request_id=getattr(resp, "response_id", None), latency_s=round(latency, 3),
                        refusal_category=reason if reason in _GEMINI_REFUSAL else None)

        self.contents.append(cand.content)   # unchanged, thought signatures included
        text, calls = "", []
        for p in cand.content.parts or []:
            if getattr(p, "function_call", None) is not None:
                self._n += 1
                our_id = f"g{self._n}"
                fc = p.function_call
                self._calls[our_id] = (fc.name, getattr(fc, "id", None))
                calls.append(ToolCall(our_id, fc.name, dict(fc.args or {})))
            elif getattr(p, "text", None) and not getattr(p, "thought", False):
                text += p.text
        reason = getattr(getattr(cand, "finish_reason", None), "name", None)
        if calls:
            stop = "tool_use"
        elif reason == "MAX_TOKENS":
            stop = "max_tokens"
        elif reason in _GEMINI_REFUSAL:
            stop = "refusal"
        else:
            stop = "end_turn"   # includes MALFORMED_FUNCTION_CALL: no call ran; the loop nudges once
        return Turn(text=text, tool_calls=calls, stop_reason=stop, usage=usage, model=served,
                    request_id=getattr(resp, "response_id", None), latency_s=round(latency, 3),
                    refusal_category=reason if stop == "refusal" else None)


# --------------------------------------------------------------------------- Ollama (local)
# Checked against Ollama's API docs (github.com/ollama/ollama docs/api.md, docs.ollama.com/api/chat,
# docs.ollama.com/capabilities/tool-calling, read 2026-11-11): native POST /api/chat with `tools`;
# tool calls carry no id (results are matched by `tool_name`); `function.arguments` is a JSON object;
# usage is `prompt_eval_count` / `eval_count`. The docs list only "stop" (and "unload") as
# done_reason values; "length" for a hit token cap is an assumption, so any other reason with no
# tool call is treated as a normal end of turn and the loop nudges once.
class OllamaSession:
    def __init__(self, spec: ModelSpec, system: str, tools: list[dict], max_tokens: int,
                 client: Any = None, base_url: str | None = None, num_ctx: int | None = None,
                 timeout_s: float | None = None):
        from . import config as _cfg
        if not spec.model_id:
            raise ValueError(f"Roster entry {spec.key!r} has no model_id: set it to a local Ollama "
                             "model name (see `ollama list`) in configs/agent.toml.")
        o = _cfg.OLLAMA
        self.spec = spec
        self.base_url = (base_url or o.get("base_url", "http://localhost:11434")).rstrip("/")
        if client is None:
            import httpx  # only for a real server; tests pass their own client
            client = httpx.Client(timeout=timeout_s or o.get("timeout_s", 900))
        self.client = client
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                        "parameters": _inline_refs(t["input_schema"])}}
                      for t in tools]
        # Context window: explicit argument, else the roster entry's own num_ctx, else [ollama] num_ctx.
        self.options = {"num_predict": max_tokens, "num_ctx": num_ctx or spec.num_ctx or o.get("num_ctx", 16384)}
        # Fixed decoding (rule 7.6). options.seed starts at the base seed; run_agent / run_judge replace it
        # with the run's own derived seed (loop.run_seed). Temperature: [ollama] temperature if set, else the
        # model's own published default, read on the first send() (_model_temperature).
        if o.get("seed") is not None:
            self.options["seed"] = int(o["seed"])
        self.temperature_source: str | None = None
        if o.get("temperature") is not None:
            self.options["temperature"] = o["temperature"]
            self.temperature_source = "config"
        self.server_version: str | None = None   # GET /api/version, read on the first send()
        self.digest: str | None = None   # weights digest actually served; set on the first send()
        # Prompt size per request, [prompt_eval_count, prompt_eval_cached_count], for the run record.
        self.prompt_tokens: list[list[int]] = []
        self.peak_prompt_tokens = 0
        # Pre-send overflow guard (sweeps 7812a7 #49, PR #47 guard-test): last measured prompt and reply,
        # the largest reply so far, and the configured conservative rate for new content.
        self._last_prompt: int | None = None
        self._last_out = 0
        self._max_out = 0
        # The model's own rate if its roster entry has one (tokenizers differ: qwen ~1.3, gpt-oss ~1.9 on the
        # compact text, #52), else the [ollama] default.
        self.guard_chars_per_token = float(spec.guard_chars_per_token or o.get("guard_chars_per_token", 1.8))
        self.guard_reply_reserve_min = int(o.get("guard_reply_reserve_min", 2048))
        self.think = o.get("think")   # None = key absent = the model's default
        self.timeout_s = float(timeout_s or o.get("timeout_s", 900))
        self.error_body_max_chars = int(o.get("error_body_max_chars", 2000))
        self.messages: list[dict] = [{"role": "system", "content": system}]
        self._calls: dict[str, str] = {}   # our id -> tool name
        self._n = 0

    def send(self, user_text: str | None = None,
             tool_results: list[ToolResult] | None = None) -> Turn:
        if not user_text and not tool_results:
            raise ValueError("send() needs user_text or tool_results")
        if self.digest is None:
            self.digest = self._served_digest()
            self.server_version = self._server_version()
            if "temperature" not in self.options:
                t = self._model_temperature()
                if t is not None:
                    self.options["temperature"] = t
                    self.temperature_source = "model default (api/show)"
                else:
                    self.temperature_source = "server default (model publishes none)"
        new_chars = 0
        for r in tool_results or []:   # one tool message per call, in call order
            content = ("ERROR: " + r.content) if r.is_error else r.content
            self.messages.append({"role": "tool", "tool_name": self._calls[r.tool_call_id], "content": content})
            new_chars += len(content)
        if user_text:
            self.messages.append({"role": "user", "content": user_text})
            new_chars += len(user_text)
        self._check_fits(new_chars)

        t0 = time.perf_counter()
        body = {"model": self.spec.model_id, "messages": self.messages, "tools": self.tools,
                "stream": False, "options": self.options, **({"think": self.think} if self.think is not None else {})}
        # Hard limit on the WHOLE response. httpx's timeout only bounds the gap between bytes, and
        # a Gate 0 request ran 3h17m past a 900 s setting. On timeout the run ends as api_error.
        import concurrent.futures as cf
        pool = cf.ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(self.client.post, f"{self.base_url}/api/chat", json=body)
        try:
            r = fut.result(timeout=self.timeout_s)
        except cf.TimeoutError:
            close = getattr(self.client, "close", None)
            if close:   # abort the in-flight request so the process doesn't wait for it at exit
                close()
            raise TimeoutError(f"Ollama gave no complete response within {self.timeout_s:.0f} s "
                               "([ollama] timeout_s)") from None
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        latency = time.perf_counter() - t0
        status = getattr(r, "status_code", 200)
        if isinstance(status, int) and status >= 400:
            # raise_for_status() would drop the body, and with it Ollama's reason ({"error": "..."}).
            try:
                text = r.text or ""
            except Exception:  # noqa: BLE001  the body itself could not be read; say so
                text = "<response body unreadable>"
            cut = len(text) > self.error_body_max_chars
            raise OllamaHTTPError(f"Ollama HTTP {status} on /api/chat after {latency:.1f} s; response body"
                                  f"{' (first ' + str(self.error_body_max_chars) + ' chars)' if cut else ''}: "
                                  f"{text[:self.error_body_max_chars]!r}")
        r.raise_for_status()
        data = r.json()

        msg = data.get("message") or {}
        self.messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls", "thinking")}
                             | {"role": "assistant"})
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            self._n += 1
            our_id = f"o{self._n}"
            self._calls[our_id] = fn.get("name", "")
            args = fn.get("arguments")
            calls.append(ToolCall(our_id, fn.get("name", ""), args))
        reason = data.get("done_reason")
        # A reply cut off by the output cap is max_tokens even if it holds tool calls (#49: qwen3-8b's
        # 16k-token replies with tool calls were run as tool use).
        stop = "max_tokens" if reason == "length" else ("tool_use" if calls else "end_turn")
        n_new = data.get("prompt_eval_count", 0) or 0
        n_cached = data.get("prompt_eval_cached_count", 0) or 0
        n_out = data.get("eval_count", 0) or 0
        # Same convention as the other adapters: input_tokens excludes the cache reads.
        usage = Usage(input_tokens=max(n_new - n_cached, 0), output_tokens=n_out, cache_read_input_tokens=n_cached)
        self._check_context(n_new, n_cached, n_out, usage=usage, latency_s=round(latency, 3),
                            model=data.get("model") or self.spec.model_id)
        return Turn(text=msg.get("content") or "", tool_calls=calls, stop_reason=stop, usage=usage,
                    model=data.get("model") or self.spec.model_id, request_id=None, latency_s=round(latency, 3))


    def _check_fits(self, new_chars: int) -> None:
        """Before a request: stop if the prompt might not fit num_ctx, so Ollama never cuts it.

        Ollama's /api/chat has no truncation flag or error-on-overflow option (docs/api.md,
        docs.ollama.com/api/chat), and a cut prompt made qwen3:8b invent services and evidence (#42).
        A cut only happens when the prompt exceeds num_ctx (Rohit's probe on #47: Ollama does not
        reserve num_predict), so the guard estimates the next prompt and stops before sending:

            next prompt <= last prompt_eval_count (the whole prompt, #42) + last reply's eval_count
                           + new characters / guard_chars_per_token

        New content (tool results, the nudge) is counted at a DENSE rate, not the run's average: on
        #47's guard-test the run averaged 3.85 characters per token but one result was ~1.9, and the
        average-based estimate let it through. The last reply counts in full even if the template
        later hides its thinking, so the estimate errs high. It stops when estimate + a reply reserve
        (a model with its own reply cap: that cap, which no reply can exceed; otherwise the largest reply so
        far in this run, at least guard_reply_reserve_min) reaches num_ctx; on
        #47 a reply that started at 99% of the window was context-shifted. Before the first response
        there is nothing measured; the first message is small. Erring high means some runs stop a
        little early (a setup failure, visible), never that the model works on a cut prompt."""
        if self._last_prompt is None:
            return
        est = self._last_prompt + self._last_out + new_chars / self.guard_chars_per_token
        # A model with its own reply cap reserves exactly that: a reply can never be longer than num_predict,
        # so it can never overflow the window (#49: a 16k runaway reply on a 16.9k prompt was context-shifted
        # on qwen3-14b). Without a model cap, the largest reply so far, at least guard_reply_reserve_min.
        reserve = (self.options["num_predict"] if self.spec.max_tokens
                   else max(self._max_out, self.guard_reply_reserve_min))
        ctx = self.options["num_ctx"]
        if est + reserve >= ctx:
            raise ContextLimitError(
                f"The next prompt might not fit: up to about {est:.0f} tokens (new content counted at "
                f"{self.guard_chars_per_token} characters per token) + {reserve} reserved for the reply >= "
                f"num_ctx {ctx}. The run stops before Ollama cuts it.")

    def _check_context(self, n_new: int, n_cached: int, n_out: int, *, usage: Usage | None = None,
                       latency_s: float = 0.0, model: str | None = None) -> None:
        """After a response: record the prompt and reply sizes, and stop if prompt + output reached num_ctx
        (the window is full; Ollama context-shifts or cuts). prompt_eval_count is the whole prompt on
        Ollama 0.40.11 (#42); the cached count is part of it."""
        self.prompt_tokens.append([n_new, n_cached])
        self.peak_prompt_tokens = max(self.peak_prompt_tokens, n_new)
        self._last_prompt, self._last_out = n_new, n_out
        self._max_out = max(self._max_out, n_out)
        ctx = self.options["num_ctx"]
        if n_new + n_out >= ctx:
            raise ContextLimitError(f"The context window is full: {n_new} prompt + {n_out} output tokens >= "
                                    f"num_ctx {ctx}. The run stops before the prompt is cut.",
                                    usage=usage, latency_s=latency_s, model=model)

    def _model_temperature(self) -> float | None:
        """The model's own default temperature: POST /api/show {"model": ...} returns `parameters`, the model's
        Modelfile parameters as text lines (Ollama API docs). None if it can't be read or sets none."""
        post = getattr(self.client, "post", None)
        try:
            r = post(f"{self.base_url}/api/show", json={"model": self.spec.model_id})
            r.raise_for_status()
            params = (r.json() or {}).get("parameters") or ""
        except Exception:  # noqa: BLE001  informational; the run then records "server default"
            return None
        for line in str(params).splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == "temperature":
                try:
                    return float(parts[1])
                except ValueError:
                    return None
        return None

    def _server_version(self) -> str | None:
        """Ollama server version (GET /api/version -> {"version": "..."}, Ollama API docs), for the run
        record (rule 7.6). None if it can't be read; never fatal."""
        get = getattr(self.client, "get", None)
        if get is None:
            return None
        try:
            r = get(f"{self.base_url}/api/version")
            r.raise_for_status()
            v = (r.json() or {}).get("version")
            return str(v) if v else None
        except Exception:  # noqa: BLE001  informational only; a missing version never stops a run
            return None

    def _served_digest(self) -> str | None:
        """Digest of the local weights for this tag (GET /api/tags, field `digest`, bare 64-hex per the
        Ollama API docs). With a pinned roster digest, a mismatch or an unreadable digest raises, so the
        run ends as api_error instead of running other weights. Unpinned: returns None if unreadable."""
        pinned = self.spec.digest
        get = getattr(self.client, "get", None)
        found = None
        if get is not None:
            try:
                r = get(f"{self.base_url}/api/tags")
                r.raise_for_status()
                for m in (r.json() or {}).get("models", []):
                    if self.spec.model_id in (m.get("name"), m.get("model")):
                        found = m.get("digest")
                        break
            except Exception as e:   # recorded, and fatal only when pinned
                if pinned:
                    raise RuntimeError(f"Could not read the digest of {self.spec.model_id!r} from Ollama "
                                       f"({type(e).__name__}: {e}); the roster pins {pinned[:12]}") from e
                return None
        if pinned and found != pinned:
            raise RuntimeError(f"Ollama serves {self.spec.model_id!r} with digest {str(found)[:12]}, but the "
                               f"frozen roster pins {pinned[:12]} (configs/agent.toml); refusing other weights.")
        return found


def open_session(spec: ModelSpec, system: str, tools: list[dict], max_tokens: int) -> ModelSession:
    if spec.provider == "anthropic":
        return AnthropicSession(spec, system, tools, max_tokens)
    if spec.provider == "google":
        return GeminiSession(spec, system, tools, max_tokens)
    if spec.provider == "ollama":
        return OllamaSession(spec, system, tools, max_tokens)
    raise NotImplementedError(
        f"No adapter for provider {spec.provider!r} yet. Adapters for the remaining roster "
        f"models are written at task 1.3, once the roster is frozen.")
