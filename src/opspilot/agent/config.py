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


@dataclass(frozen=True)
class Caps:
    max_tool_calls: int
    max_turns: int
    max_tokens: int


def load(path: Path | str | None = None) -> dict:
    with open(path or CONFIG_FILE, "rb") as fh:
        return tomllib.load(fh)


_CFG = load()

ROSTER_FROZEN: bool = bool(_CFG["roster"]["frozen"])
ROSTER_FREEZE_DATE: str = _CFG["roster"].get("freeze_date", "")
MODELS: dict[str, ModelSpec] = {
    m["key"]: ModelSpec(
        key=m["key"], provider=m["provider"], model_id=m["model_id"],
        input_per_mtok=m.get("input_per_mtok"), output_per_mtok=m.get("output_per_mtok"),
        cache_read_per_mtok=m.get("cache_read_per_mtok"),
        cache_write_per_mtok=m.get("cache_write_per_mtok"), effort=m.get("effort"))
    for m in _CFG["roster"].get("models", [])
}

# Rule 7.2. Signed off only if signed_off = true AND signed_off_date is a real YYYY-MM-DD date:
# a placeholder such as "PENDING" keeps the Gate 1 guard closed, even on a draft branch.
GATE1_SIGNED_OFF: bool = bool(_CFG["gate1"]["signed_off"]) and bool(
    re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(_CFG["gate1"].get("signed_off_date", ""))))
GATE1_RECORD: str = _CFG["gate1"]["record"]

AGENT_CAPS = Caps(**{k: int(_CFG["agent"][k]) for k in ("max_tool_calls", "max_turns", "max_tokens")})
MAX_SUBMIT_ATTEMPTS: int = int(_CFG["agent"]["max_submit_attempts"])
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
