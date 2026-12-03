"""The harness's internal run table (docs/eval/metrics.md §10).

One row per (case_id, model_key, repeat, arm, variant, judge_model_key, run_id, attempt). The table
holds no labels, so adapters can run before the labels are opened; correctness is joined later (§2).
No metric is computed here.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Iterator

from .errors import DuplicateKeyError, IncompleteTableError, RecordError

ARMS = ("agent_alone", "llm_judge", "opspilot", "baro_filter", "baro", "baro_multisource", "chance")
MODEL_INDEPENDENT_ARMS = frozenset({"baro", "baro_multisource", "chance"})
NO_MODEL = "none"
DECISIONS = ("accept", "reject", "not_sure", "abstain", "none")
# Run statuses of docs/agent/README.md, plus 'missing' (metrics.md §3 rule 4).
RUN_STATUSES = frozenset({"submitted", "invalid_submission", "no_submission", "refusal", "max_tokens",
                          "turn_limit", "api_error", "cost_limit"})
MISSING = "missing"
RANKER_STATUSES = frozenset({"ok", "no_anomaly", "error"})

KEY_FIELDS = ("case_id", "model_key", "repeat", "arm", "variant", "judge_model_key", "run_id", "attempt")


def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


@dataclass(frozen=True)
class RunRow:
    """A run-table row. The first eight fields are the key; `source` is the file the row came from
    and is not part of the key or of equality."""

    case_id: str
    model_key: str
    repeat: int
    arm: str
    variant: str | None
    judge_model_key: str | None
    run_id: str | None            # None only for a 'missing' row (no record, so no run ID)
    attempt: int
    status: str
    decision: str
    score: float | None = None
    agent_confidence: float | None = None
    # Additions beyond the metrics.md §10 column list (each needed by a later rule there):
    router_action: str | None = None            # verifier rows: 'final' / 'sent_back' (retry analysis, §10 notes)
    verifier_version: str | None = None         # verifier rows: single-version assertion (§8)
    verifier_config_sha256: str | None = None   # verifier rows: single-hash assertion (§8)
    ranked: tuple[tuple[str, float | None], ...] | None = None   # ranker rows, status ok: AC@k later (§10)
    n_unscored: int | None = None               # ranker rows, status ok (§10)
    source: str | None = field(default=None, compare=False)

    def __post_init__(self):
        def bad(msg):
            raise RecordError(f"run-table row {self.case_id!r}/{self.arm!r}: {msg}")

        if self.arm not in ARMS:
            bad(f"unknown arm {self.arm!r}")
        if self.decision not in DECISIONS:
            bad(f"unknown decision {self.decision!r}")
        if not isinstance(self.case_id, str) or not self.case_id:
            bad("empty case_id")
        if not isinstance(self.model_key, str) or not self.model_key:
            bad("empty model_key")
        if not (_is_int(self.repeat) and self.repeat >= 1 and _is_int(self.attempt) and self.attempt >= 1):
            bad("repeat and attempt must be integers >= 1")
        if self.variant is not None and (not isinstance(self.variant, str) or not self.variant):
            bad("variant must be null or a non-empty string")
        if (self.arm == "llm_judge") != (self.judge_model_key is not None):
            bad("judge_model_key is set exactly for llm_judge rows")
        if self.arm in MODEL_INDEPENDENT_ARMS:
            if self.model_key != NO_MODEL:
                bad("model-independent arms use model_key 'none'")
        elif self.model_key == NO_MODEL:
            bad("model_key 'none' is reserved for model-independent arms")
        independent = self.arm in MODEL_INDEPENDENT_ARMS
        if independent:
            # rankers and chance: 'ok' rows carry no verdict; no_anomaly / error rows abstain
            if self.status not in RANKER_STATUSES:
                bad(f"status must be one of {sorted(RANKER_STATUSES)} (no 'missing' row for a ranker)")
            if self.decision != ("none" if self.status == "ok" else "abstain"):
                bad(f"decision {self.decision!r} does not fit status {self.status!r}")
        elif self.decision == "none":
            bad("decision 'none' is only for rankers and chance")
        if self.decision == "abstain" and self.score is not None:
            bad("an abstain row has no score")
        if self.score is not None and (isinstance(self.score, bool) or not isinstance(self.score, (int, float))
                                       or not math.isfinite(self.score)):
            bad(f"score must be a finite number or null, got {self.score!r}")
        if self.status == MISSING:
            if self.decision != "abstain" or self.run_id is not None:
                bad("a 'missing' row abstains and has no run_id")
        elif not isinstance(self.run_id, str) or not self.run_id:
            bad("run_id is required unless status is 'missing'")
        if not independent and self.status != MISSING and self.status not in RUN_STATUSES:
            bad(f"unknown run status {self.status!r}")

    @property
    def key(self) -> tuple:
        return tuple(getattr(self, f) for f in KEY_FIELDS)


class RunTable:
    """Rows keyed by the full run-table key; a duplicate key is an error naming both sources."""

    def __init__(self, rows: Iterable[RunRow] = ()):
        self._rows: dict[tuple, RunRow] = {}
        self.extend(rows)

    def add(self, row: RunRow) -> None:
        old = self._rows.get(row.key)
        if old is not None:
            raise DuplicateKeyError(
                f"duplicate run-table key {dict(zip(KEY_FIELDS, row.key))}: "
                f"{old.source or '<generated>'} and {row.source or '<generated>'}.")
        self._rows[row.key] = row

    def extend(self, rows: Iterable[RunRow]) -> None:
        for r in rows:
            self.add(r)

    def __iter__(self) -> Iterator[RunRow]:
        return iter(self._rows.values())

    def __len__(self) -> int:
        return len(self._rows)

    def rows(self, **where) -> list[RunRow]:
        """Rows whose fields equal the given values, e.g. rows(arm='opspilot', variant=None)."""
        return [r for r in self if all(getattr(r, k) == v for k, v in where.items())]

    def verifier_provenance(self) -> dict[tuple[str, str | None], dict[str, str]]:
        """Row 5 of the harness audit: {(arm, variant): {"verifier_version", "verifier_config_sha256"}} for every
        verifier group in the table. One verifier version and one config hash per group, else MixedVersionError;
        groups (e.g. the main arm and the full-system variant) may differ from each other."""
        from .adapters import verifier_group_versions
        return {k: {"verifier_version": v, "verifier_config_sha256": h}
                for k, (v, h) in verifier_group_versions(self).items()}

    def restricted_to(self, case_ids: Iterable[str]) -> "RunTable":
        """The rows of the given cases only (a subset analysis, e.g. one system; metrics.md section 7)."""
        keep = set(case_ids)
        return RunTable(r for r in self if r.case_id in keep)

    def primary(self) -> list[RunRow]:
        """The primary-analysis selection: attempt 1 and repeat 1 (§1). A selection, not a metric."""
        return [r for r in self if r.attempt == 1 and r.repeat == 1]

    def check_primary_complete(self, case_ids: Iterable[str]) -> None:
        """Every (model_key, arm, variant, judge_model_key) series present has exactly one primary
        row for every case in the split, and no row for a case outside it (§10)."""
        cases = list(case_ids)
        case_set = set(cases)
        series: dict[tuple, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for r in self.primary():
            if r.case_id not in case_set:
                raise IncompleteTableError(f"row for {r.case_id!r} is outside the split ({r.source}).")
            series[(r.model_key, r.arm, r.variant, r.judge_model_key)][r.case_id] += 1
        for s, counts in series.items():
            names = dict(zip(("model_key", "arm", "variant", "judge_model_key"), s))
            absent = [c for c in cases if counts.get(c, 0) == 0]
            multi = sorted(c for c, n in counts.items() if n > 1)
            if absent or multi:
                raise IncompleteTableError(
                    f"{names}: {len(absent)} case(s) without a primary row (e.g. {absent[:3]}), "
                    f"{len(multi)} with more than one (e.g. {multi[:3]}).")
