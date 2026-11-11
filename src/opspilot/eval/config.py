"""Loader for configs/eval.toml (CLAUDE.md rule 0.3: no hidden numbers).

Every tunable value the metrics layer reads comes from that file. A value that is still
[TBD: team] in docs/eval/metrics.md is left unset there, and asking for it raises
`ConfigUnsetError` naming the key and where the open question is written down. This module has no
defaults and never guesses.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from typing import Any

from .errors import ConfigError, ConfigUnsetError
from .guards import PROJECT_ROOT, open_text

EVAL_CONFIG = PROJECT_ROOT / "configs" / "eval.toml"

# Where each key's question is written down, so an unset key says where to look.
KEY_SOURCES = {
    "store.schema_version": "docs/data/STORE_SCHEMA.md",
    "valid_services.exclude": "docs/eval/deviations.md D-7",
    "ranking.judge_order": "docs/eval/metrics.md section 5 and sync_agenda.md item 20",
    "bootstrap.n_resamples": "docs/eval/metrics.md section 7",
    "bootstrap.seed": "docs/eval/metrics.md section 7 [TBD: team]",
    "bootstrap.percentile_interpolation": "docs/eval/metrics.md section 7",
    "bootstrap.max_undefined_resamples": "docs/eval/metrics.md section 7 [TBD: team]",
    "bootstrap.min_groups_for_cluster_ci": "docs/eval/metrics.md section 7 [TBD: team]",
    "chance.seed": "docs/eval/metrics.md section 7 [TBD: team]",
    "coverage.target": "docs/eval/metrics.md section 6 [TBD: team] (plan section 1, [NEEDS])",
    "coverage.match_tolerance": "docs/eval/metrics.md section 6 [TBD: team]",
}

JUDGE_ORDERS = ("confidence_only", "tier_first")


@dataclass(frozen=True)
class EvalConfig:
    data: dict
    source: str = "<memory>"

    @classmethod
    def load(cls, path=EVAL_CONFIG) -> "EvalConfig":
        with open_text(path) as fh:
            text = fh.read()
        try:
            return cls(tomllib.loads(text), str(path))
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: not valid TOML ({e}).") from e

    def require(self, key: str) -> Any:
        """The value at a dotted key (e.g. 'bootstrap.seed'), or ConfigUnsetError."""
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                node = _UNSET
                break
            node = node[part]
        if node is _UNSET or (isinstance(node, str) and node.lstrip().startswith("[TBD")):
            where = KEY_SOURCES.get(key, "no source recorded for this key")
            raise ConfigUnsetError(f"{self.source}: '{key}' is not set (see {where}). The harness does not "
                                   "guess a value; set it in the config once the team has decided.")
        return node

    def store_schema_version(self) -> str:
        v = self.require("store.schema_version")
        if not isinstance(v, str) or not v:
            raise ConfigError(f"{self.source}: store.schema_version must be a non-empty string.")
        return v

    def valid_services_exclusions(self, dataset: str) -> tuple[str, ...]:
        """Names removed from cases.services for this dataset (D-7)."""
        table = self.require("valid_services.exclude")
        if not isinstance(table, dict):
            raise ConfigError(f"{self.source}: valid_services.exclude must be a table keyed by dataset.")
        if dataset not in table:
            raise ConfigUnsetError(f"{self.source}: 'valid_services.exclude.{dataset}' is not set "
                                   f"(see {KEY_SOURCES['valid_services.exclude']}); use an empty list "
                                   "to exclude nothing.")
        names = table[dataset]
        if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
            raise ConfigError(f"{self.source}: valid_services.exclude.{dataset} must be a list of "
                              f"non-empty strings, got {names!r}.")
        return tuple(names)

    def chance_seed(self) -> int:
        v = self.require("chance.seed")
        if isinstance(v, bool) or not isinstance(v, int):
            raise ConfigError(f"{self.source}: chance.seed must be an integer, got {v!r}.")
        return v

    def coverage_target(self) -> float:
        """c*, the coverage target for matched precision (plan section 1); unset until the team decides."""
        v = self.require("coverage.target")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 1:
            raise ConfigError(f"{self.source}: coverage.target must be a number in (0, 1], got {v!r}.")
        return float(v)

    def judge_order(self) -> str:
        v = self.require("ranking.judge_order")
        if v not in JUDGE_ORDERS:
            raise ConfigError(f"{self.source}: ranking.judge_order must be one of {JUDGE_ORDERS}, got {v!r}.")
        return v


_UNSET = object()
