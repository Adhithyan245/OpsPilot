"""Agent / roster / cost settings, loaded from configs/agent.toml (owner: Adhi).

CLAUDE.md rule 0.3: every tunable value lives in the TOML file with its source."""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_FILE = Path(os.environ.get("OPSPILOT_AGENT_CONFIG", PROJECT_ROOT / "configs" / "agent.toml"))
SCHEMAS_DIR = PROJECT_ROOT / "schemas"
SPLITS_DIR = PROJECT_ROOT / "splits"
DEV_SPLIT = SPLITS_DIR / "dev.csv"
# Test case IDs (no labels). Read only by guards.open_held_out, and only after the M2 freeze check passes.
TEST_SPLIT = SPLITS_DIR / "test.csv"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    provider: str
    model_id: str
    input_per_mtok: float | None
    output_per_mtok: float | None
    cache_read_per_mtok: float | None
    cache_write_per_mtok: float | None
    effort: str | None
    num_ctx: int | None = None    # Ollama only: per-model context window (else [ollama] num_ctx)
    digest: str | None = None     # Ollama only: pinned weights digest (GET /api/tags); None = unpinned
    guard_chars_per_token: float | None = None   # Ollama only: per-model guard rate; None = [ollama] default
    max_tokens: int | None = None   # per-model reply cap (num_predict); None = the role's cap ([agent]/[judge])


@dataclass(frozen=True)
class Caps:
    max_tool_calls: int
    max_turns: int
    max_tokens: int


def load(path: Path | str | None = None) -> dict:
    with open(path or CONFIG_FILE, "rb") as fh:
        return tomllib.load(fh)


_CFG = load()

ROSTER_FREEZE_DATE: str = _CFG["roster"].get("freeze_date", "")
MODELS: dict[str, ModelSpec] = {
    m["key"]: ModelSpec(
        key=m["key"], provider=m["provider"], model_id=m["model_id"],
        input_per_mtok=m.get("input_per_mtok"), output_per_mtok=m.get("output_per_mtok"),
        cache_read_per_mtok=m.get("cache_read_per_mtok"),
        cache_write_per_mtok=m.get("cache_write_per_mtok"), effort=m.get("effort"),
        num_ctx=int(m["num_ctx"]) if m.get("num_ctx") else None, digest=m.get("digest") or None,
        guard_chars_per_token=float(m["guard_chars_per_token"]) if m.get("guard_chars_per_token") else None,
        max_tokens=int(m["max_tokens"]) if m.get("max_tokens") else None)
    for m in _CFG["roster"].get("models", [])
}
# Task 1.3. The roster counts as frozen only with frozen = true, a real YYYY-MM-DD freeze_date and a
# non-empty frozen_keys list naming existing entries; anything less fails closed (not frozen).
FROZEN_KEYS: tuple[str, ...] = tuple(_CFG["roster"].get("frozen_keys", []))
if _unknown := [k for k in FROZEN_KEYS if k not in MODELS]:
    raise ValueError(f"configs/agent.toml [roster] frozen_keys names unknown entries: {_unknown}")
ROSTER_FROZEN: bool = (bool(_CFG["roster"]["frozen"]) and bool(FROZEN_KEYS)
                       and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(ROSTER_FREEZE_DATE))))


def reply_cap(spec: ModelSpec, role_cap: int) -> int:
    """Tokens a reply may use: the role's cap ([agent] or [judge] max_tokens), lowered to the model's own cap
    if its roster entry has one (#49: the largest normal reply plus a little, measured on sweep a09b6f)."""
    return min(role_cap, spec.max_tokens) if spec.max_tokens else role_cap


def in_frozen_roster(key: str) -> bool:
    """True if `key` is a model of the frozen roster (and the roster is frozen)."""
    return ROSTER_FROZEN and key in FROZEN_KEYS

# Rule 7.2. Signed off only if signed_off = true AND signed_off_date is a real YYYY-MM-DD date:
# a placeholder such as "PENDING" keeps the Gate 1 guard closed, even on a draft branch.
GATE1_SIGNED_OFF: bool = bool(_CFG["gate1"]["signed_off"]) and bool(
    re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(_CFG["gate1"].get("signed_off_date", ""))))
GATE1_RECORD: str = _CFG["gate1"]["record"]

AGENT_CAPS = Caps(**{k: int(_CFG["agent"][k]) for k in ("max_tool_calls", "max_turns", "max_tokens")})
MAX_SUBMIT_ATTEMPTS: int = int(_CFG["agent"]["max_submit_attempts"])
MAX_TOOL_CALLS_PER_TURN: int = int(_CFG["agent"]["max_tool_calls_per_turn"])
AGENT_VERSION: str = _CFG["agent"]["agent_version"]

JUDGE_CAPS = Caps(**{k: int(_CFG["judge"][k]) for k in ("max_tool_calls", "max_turns", "max_tokens")})
JUDGE_VERSION: str = _CFG["judge"]["judge_version"]

TOOL_LIMITS: dict[str, int] = {k: int(v) for k, v in _CFG["tools"].items()}

FAULT_TYPES: tuple[str, ...] = tuple(_CFG["fault_types"]["allowed"])
# The local Ollama model can be chosen per machine without editing the shared config:
# OPSPILOT_OLLAMA_MODEL=<name from `ollama list`>. The run record stores the name used.
if os.environ.get("OPSPILOT_OLLAMA_MODEL") and "ollama-local" in MODELS:
    from dataclasses import replace as _replace
    MODELS["ollama-local"] = _replace(MODELS["ollama-local"], model_id=os.environ["OPSPILOT_OLLAMA_MODEL"])

GEMINI: dict = dict(_CFG.get("gemini", {}))
OLLAMA: dict = dict(_CFG.get("ollama", {}))
# Per-machine context window without editing the shared config: OPSPILOT_OLLAMA_NUM_CTX=65536.
# The shared default stays small enough for a 14 GB laptop; a bigger machine can raise it per run.
if os.environ.get("OPSPILOT_OLLAMA_NUM_CTX"):
    OLLAMA["num_ctx"] = int(os.environ["OPSPILOT_OLLAMA_NUM_CTX"])
if os.environ.get("OPSPILOT_OLLAMA_URL"):
    OLLAMA["base_url"] = os.environ["OPSPILOT_OLLAMA_URL"]
RUNS_DIR = PROJECT_ROOT / os.environ.get("OPSPILOT_RUNS_DIR", _CFG["paths"]["runs_dir"])
