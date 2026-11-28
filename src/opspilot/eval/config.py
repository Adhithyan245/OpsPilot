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
    "bootstrap.seed": "docs/eval/metrics.md section 7 signed off 2026-11-15 (#22)",
    "bootstrap.percentile_interpolation": "docs/eval/metrics.md section 7",
    "bootstrap.max_undefined_fraction": "docs/eval/metrics.md section 7 signed off 2026-11-15 (#22); sync_agenda.md item 17",
    "bootstrap.min_groups_for_cluster_ci": "docs/eval/metrics.md section 7 signed off 2026-11-15 (#22)",
    "reserved.seed": "docs/DECISIONS.md D6 (scripts/draw_reserved_groups.py)",
    "reserved.sha256": "docs/DECISIONS.md D6 (set: hash of splits/reserved_remeasure.json)",
    "pilot.seed": "docs/DECISIONS.md D6; PR #22 (scripts/draw_reserved_groups.py)",
    "pilot.min_cases": "docs/eval/gate1_rules.md G1a (the 30-case BARO-agreement pilot, plan task 1.7)",
    "pilot.sha256": "docs/DECISIONS.md D6 (set: hash of splits/pilot_cases.json)",
    "failure_modes.census_max": "docs/eval/failure_modes.md section 2 (proposal, team sign-off pending)",
    "failure_modes.sample_size": "docs/eval/failure_modes.md section 2 (proposal, team sign-off pending)",
    "failure_modes.seed": "docs/eval/failure_modes.md section 2 (proposal, team sign-off pending)",
    "failure_modes.second_coder_fraction": "docs/eval/failure_modes.md section 4 (proposal, team sign-off pending)",
    "failure_modes.second_coder_min": "docs/eval/failure_modes.md section 4 (proposal, team sign-off pending)",
    "failure_modes.agreement_kappa_min": "docs/DECISIONS.md D13 (a); docs/eval/failure_modes.md section 4 (team sign-off pending)",
    "gate1.tau": "docs/eval/gate1_rules.md section 1 (G1b); signed off 2026-11-15 (#22); [gate1] is in configs/eval.toml",
    "chance.seed":"docs/eval/metrics.md section 7 signed off 2026-11-15 (#22)",
    "coverage.target": "docs/eval/metrics.md section 6 signed off 2026-11-15 (#22) (plan section 1, [NEEDS])",
    "coverage.match_tolerance": "docs/eval/metrics.md section 6 signed off 2026-11-15 (#22)",
    "success.precision_margin_vs_judge_points": "docs/eval/gate1_rules.md section 5 signed off 2026-11-15 (#22); D16 (3)",
    "success.precision_margin_vs_filter_points": "docs/eval/gate1_rules.md section 5 signed off 2026-11-15 (#22); D16 (3)",
    "success.poisoning_rise_points": "docs/eval/gate1_rules.md section 5 signed off 2026-11-15 (#22) (D9 (a))",
    "main_study.model_key": "docs/DECISIONS.md D16 (6) (the main model, D13 (c)); configs/agent.toml [roster] frozen_keys",
    "main_study.judge_model_key": "docs/DECISIONS.md D16 (6) (the main judge, D14 (1)); configs/agent.toml [roster] frozen_keys",
}

JUDGE_ORDERS = ("confidence_only", "tier_first")
# numpy.percentile(method=...) names; the interpolation of the bootstrap percentile interval (metrics.md section 7)
PERCENTILE_METHODS = ("inverted_cdf", "averaged_inverted_cdf", "closest_observation",
                      "interpolated_inverted_cdf", "hazen", "weibull", "linear", "median_unbiased",
                      "normal_unbiased", "lower", "higher", "midpoint", "nearest")


@dataclass(frozen=True)
class BootstrapSettings:
    n_resamples: int                # B
    seed: int
    interpolation: str              # numpy.percentile method
    max_undefined_fraction: float   # share of resamples that may be undefined before no CI is reported
    min_groups: int                 # fewer groups than this: no cluster CI, only the point estimate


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

    def get(self, key: str) -> Any:
        """The value at a dotted key, or None if it is unset (or still a `[TBD` placeholder). For optional
        keys only; a value the harness needs goes through `require`."""
        try:
            return self.require(key)
        except ConfigUnsetError:
            return None

    def store_schema_version(self) -> str:
        v = self.require("store.schema_version")
        if not isinstance(v, str) or not v:
            raise ConfigError(f"{self.source}: store.schema_version must be a non-empty string.")
        return v

    def valid_services_exclusions(self, dataset: str) -> tuple[str, ...]:
        """Names removed, for this dataset, from the store's `valid_services` view (D-7). Valid
        services are that view minus this exclusion; they no longer come from `cases.services`."""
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

    def bootstrap_settings(self) -> BootstrapSettings:
        """B, seed, interpolation, undefined-resample cut-off and minimum group count (metrics.md
        section 7). Any that is unset raises ConfigUnsetError naming it."""
        def is_int(v):
            return isinstance(v, int) and not isinstance(v, bool)

        b = self.require("bootstrap.n_resamples")
        seed = self.require("bootstrap.seed")
        interp = self.require("bootstrap.percentile_interpolation")
        frac = self.require("bootstrap.max_undefined_fraction")
        ming = self.require("bootstrap.min_groups_for_cluster_ci")
        problems = []
        if not is_int(b) or b < 1:
            problems.append(f"n_resamples must be an integer >= 1, got {b!r}")
        if not is_int(seed) or seed < 0:
            problems.append(f"seed must be a non-negative integer, got {seed!r}")
        if interp not in PERCENTILE_METHODS:
            problems.append(f"percentile_interpolation must be one of {PERCENTILE_METHODS}, got {interp!r}")
        if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not 0 <= frac <= 1:
            problems.append(f"max_undefined_fraction must be a number in [0, 1], got {frac!r}")
        if not is_int(ming) or ming < 1:
            problems.append(f"min_groups_for_cluster_ci must be an integer >= 1, got {ming!r}")
        if problems:
            raise ConfigError(f"{self.source}: [bootstrap] " + "; ".join(problems) + ".")
        return BootstrapSettings(b, seed, interp, float(frac), ming)

    def reserved_seed(self) -> int:
        """The seed of the D6 draw of the extra reserved groups (scripts/draw_reserved_groups.py)."""
        v = self.require("reserved.seed")
        if isinstance(v, bool) or not isinstance(v, int):
            raise ConfigError(f"{self.source}: reserved.seed must be an integer, got {v!r}.")
        return v

    def pilot_seed(self) -> int:
        """The seed of the draw of the pilot groups (scripts/draw_reserved_groups.py)."""
        v = self.require("pilot.seed")
        if isinstance(v, bool) or not isinstance(v, int):
            raise ConfigError(f"{self.source}: pilot.seed must be an integer, got {v!r}.")
        return v

    def pilot_min_cases(self) -> int:
        """The least number of cases the pilot holds (whole groups are added until it is reached)."""
        v = self.require("pilot.min_cases")
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ConfigError(f"{self.source}: pilot.min_cases must be an integer >= 1, got {v!r}.")
        return v

    def gate1_tau(self) -> float:
        """tau for 'wrong but confident' (confidence >= tau): the one `gate1.tau` shared by G1b and the G1c tie-break.
        Unset until PR #22 (which adds [gate1]) merges and the team signs it off."""
        v = self.require("gate1.tau")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
            raise ConfigError(f"{self.source}: gate1.tau must be a number in [0, 1], got {v!r}.")
        return float(v)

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

    def match_tolerance(self) -> float:
        """How far apart (in coverage, a fraction of N) two arms' realised coverages may be for the
        comparison to count as matched (metrics.md section 6); unset until the team decides."""
        v = self.require("coverage.match_tolerance")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
            raise ConfigError(f"{self.source}: coverage.match_tolerance must be a number in [0, 1], got {v!r}.")
        return float(v)

    def main_model_key(self) -> str:
        """The main-study model (D16 (6)): named by this key, never chosen by position or by result."""
        return self._model_key("main_study.model_key")

    def main_judge_model_key(self) -> str:
        """The main-study LLM judge (D16 (6))."""
        return self._model_key("main_study.judge_model_key")

    def _model_key(self, key: str) -> str:
        v = self.require(key)
        if not isinstance(v, str) or not v.strip():
            raise ConfigError(f"{self.source}: {key} must be a non-empty model key, got {v!r}.")
        return v

    def success_points(self, name: str) -> float:
        """A [success] threshold in percentage points (gate1_rules.md section 5)."""
        key = f"success.{name}"
        v = self.require(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
            raise ConfigError(f"{self.source}: {key} must be a number of percentage points in [0, 100], got {v!r}.")
        return float(v)

    def judge_order(self) -> str:
        v = self.require("ranking.judge_order")
        if v not in JUDGE_ORDERS:
            raise ConfigError(f"{self.source}: ranking.judge_order must be one of {JUDGE_ORDERS}, got {v!r}.")
        return v


_UNSET = object()
