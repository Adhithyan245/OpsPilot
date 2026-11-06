"""Model clients behind one small interface, so the agent loop is provider-agnostic.

A `ModelSession` holds one conversation in the provider's own message format (Anthropic needs
the full response content, including thinking blocks, sent back unchanged). The loop only sees
normalised `Turn` objects.

Adapters:
- AnthropicSession: Claude via the official `anthropic` SDK (Messages API, manual tool loop).
- ScriptedSession: replays fixed turns. For tests and dry runs; never calls an API.
Other providers in the candidate roster (Google, OpenAI, open-weights, low-cost) are [NEEDS]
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


def open_session(spec: ModelSpec, system: str, tools: list[dict], max_tokens: int) -> ModelSession:
    if spec.provider == "anthropic":
        return AnthropicSession(spec, system, tools, max_tokens)
    raise NotImplementedError(
        f"No adapter for provider {spec.provider!r} yet. Adapters for the remaining roster "
        f"models are written at task 1.3, once the roster is frozen.")
