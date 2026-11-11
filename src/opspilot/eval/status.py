"""Status counts per model, judge and ranker (docs/eval/metrics.md §3 rule 2, §10).

Every count covers all N split cases, so non-submitted runs and cases with no agent record
(`missing`) are visible, never dropped. Statuses of agents, judges and rankers are tabulated
separately. Label-free.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterable

from .adapters import AgentRun
from .table import MISSING, RANKER_STATUSES, RUN_STATUSES, RunTable

AGENT_STATUSES = tuple(sorted(RUN_STATUSES)) + (MISSING,)
RANKER_STATUS_ORDER = ("ok", "no_anomaly", "error")
UNRECORDED = "unrecorded"      # a refusal with no refusal_category in its record


@dataclass(frozen=True)
class ModelStatus:
    model_key: str
    n: int                                   # cases in the split
    counts: dict[str, int]                   # every status in AGENT_STATUSES, zeros included
    refusal_categories: dict[str, int]
    n_submitted: int
    c_max: float                             # n_submitted / n: the coverage ceiling
    missing_cases: tuple[str, ...]           # split cases with no repeat-1, attempt-1 agent record


def agent_status_counts(table: RunTable, case_ids: Iterable[str], runs: list[AgentRun]) -> list[ModelStatus]:
    cases = list(case_ids)
    table.check_primary_complete(cases)
    by_run = {r.run_id: r for r in runs}
    by_model: dict[str, list] = defaultdict(list)
    for row in table.primary():
        if row.arm == "agent_alone":
            by_model[row.model_key].append(row)
    out = []
    for model_key in sorted(by_model):
        rows = by_model[model_key]
        counts = Counter(r.status for r in rows)
        cats = Counter((by_run[r.run_id].refusal_category or UNRECORDED) for r in rows if r.status == "refusal")
        out.append(ModelStatus(
            model_key, len(rows), {s: counts.get(s, 0) for s in AGENT_STATUSES}, dict(sorted(cats.items())),
            counts.get("submitted", 0), counts.get("submitted", 0) / len(rows),
            tuple(sorted(r.case_id for r in rows if r.status == MISSING))))
    return out


@dataclass(frozen=True)
class JudgeStatus:
    model_key: str                           # the model that wrote the diagnosis
    judge_model_key: str
    counts: dict[str, int]                   # judge statuses, over submitted diagnoses only
    not_judged: int                          # diagnoses that were not submitted: nothing to judge (§3 rule 6)


def judge_status_counts(table: RunTable, case_ids: Iterable[str], runs: list[AgentRun]) -> list[JudgeStatus]:
    cases = list(case_ids)
    table.check_primary_complete(cases)
    submitted = {r.run_id for r in runs if r.status == "submitted"}
    groups: dict[tuple, list] = defaultdict(list)
    for row in table.primary():
        if row.arm == "llm_judge":
            groups[(row.model_key, row.judge_model_key)].append(row)
    out = []
    for (mk, jk), rows in sorted(groups.items()):
        judged = Counter(r.status for r in rows if r.run_id in submitted)
        out.append(JudgeStatus(mk, jk, {s: judged.get(s, 0) for s in sorted(RUN_STATUSES)},
                               sum(r.run_id not in submitted for r in rows)))
    return out


@dataclass(frozen=True)
class RankerStatus:
    arm: str
    variant: str | None
    n: int
    counts: dict[str, int]                   # ok / no_anomaly / error, zeros included


def ranker_status_counts(table: RunTable, case_ids: Iterable[str]) -> list[RankerStatus]:
    cases = list(case_ids)
    table.check_primary_complete(cases)
    groups: dict[tuple, list] = defaultdict(list)
    for row in table.primary():
        if row.arm in ("baro", "baro_multisource"):
            groups[(row.arm, row.variant)].append(row)
    out = []
    for (arm, variant), rows in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        c = Counter(r.status for r in rows)
        out.append(RankerStatus(arm, variant, len(rows), {s: c.get(s, 0) for s in RANKER_STATUS_ORDER}))
    return out


assert set(RANKER_STATUS_ORDER) == RANKER_STATUSES
