"""Cost and latency (docs/eval/metrics.md §12.4; docs/eval/gate1_rules.md G1d, G1f).

Two things are computed here, from different sources:

* `arm_costs`: cost and latency per case and per accepted diagnosis, per arm and model, from the saved
  run records (`agent_run.cost_usd`, `latency_s`; the judge's own `cost_usd`, `latency_s`). Attempt 1,
  repeat 1 only. Per case = the mean over all N cases (non-submitted runs cost what they cost). A case
  with no saved record is **not computable** (D9 (e)): it is counted in `n_without_record` and the arm's
  cost and latency figures are None, never 0 and never dropped.
* `chain_time_per_case`: time per case summed over every attempt of a retry chain (D9 (e)/(f)), for the later
  retry analysis. With `attempts=1` (the default) it is the primary analysis's attempt-1 figure, which
  `agent_spend` uses. A missing attempt or a missing `latency_s` makes it not computable (None), never 0.
  Per accepted diagnosis = everything the arm spent over all N, divided by |A|; undefined if |A| = 0.
* `agent_spend` / `judge_spend`: the G1d/G1f figure, from the cost log. Cost per case = spend from log
  lines whose `run_id` has a saved run record with `repeat = 1`, divided by N (the number of cases in
  the list, not the number submitted). The spend is split four ways per model: *main* (attempt 1, repeat 1:
  the sweep's runs, the only part in the G1d/G1f figure), *repeats* (attempt 1, repeat > 1), *unsaved*
  (no saved record, chiefly sweep `cost_limit` runs, which the sweep does not save) and *retries* (saved
  retry-loop attempts, attempt > 1, whatever their repeat; `SpendReport.retry_usd`). The last three are
  reported separately and are never in the G1d/G1f figure. "No saved record at cost_limit" is true of
  **sweep runs only**, which are all that G1d and G1f use: the retry loop saves its attempts 2 and up even
  at cost_limit (R3(c) needs them), so their spend is in *retries*, not *unsaved*. When retry records are
  passed, load the cost log the retry loop wrote to (the sweep's own `<sweep>/cost_log.jsonl`), so retry
  spend sits next to its first pass.
  `CostLog.summary()["cost_per_case_usd"]` is never used.

The harness stops (CostError) on an unpriced call, on a saved run with no cost, and on a saved run
whose `cost_usd` disagrees with the sum of its cost-log lines. Nothing here reads a label.
"""
from __future__ import annotations

import dataclasses
import json
import math
import warnings
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping

from .adapters import AgentRun, JudgeCost
from .errors import CostError, JoinError, RecordError
from .guards import open_text
from .table import ARMS, MODEL_INDEPENDENT_ARMS, RunRow, RunTable

COST_ROLES = ("agent", "judge")
# Every cost-log line's cost_usd is rounded to 6 decimals (agent/cost.py), and a run's cost_usd is
# rounded to 6 decimals after each request (agent/loop.py). The sum of the lines and the run's figure
# can therefore differ by up to half a millionth of a dollar per request. Not a tunable.
ROUNDING_USD = 0.5e-6
# Latencies are rounded to 3 decimals (agent/models.py, agent/loop.py): half a millisecond per request.
LATENCY_ROUNDING_S = 0.5e-3
VERIFIER_ARMS = ("opspilot", "baro_filter")
VERIFIER_LATENCY_NOTE = ("agent part only: the verifier's own time is not recorded in verdict_record v1.1.0 "
                         "[TBD: Rohit] (metrics.md §12.4)")


# ---------------------------------------------------------------------------------------------
# cost log
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CostEntry:
    source: str                  # file:line
    run_id: str
    case_id: str
    role: str                    # agent | judge
    model_key: str
    cost_usd: float | None
    price_missing: bool
    latency_s: float | None      # model-call time of this request, not used in the run latency


def load_cost_log(path) -> list[CostEntry]:
    """Read a cost_log.jsonl (agent/cost.py) behind the sealed-data guard."""
    out = []
    with open_text(path) as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            where = f"{path}:{n}"
            try:
                d = json.loads(line)
            except json.JSONDecodeError as e:
                raise RecordError(f"{where}: not valid JSON ({e}).") from e
            if not isinstance(d, dict):
                raise RecordError(f"{where}: expected a JSON object.")
            for f in ("run_id", "case_id", "role", "model_key"):
                if not isinstance(d.get(f), str) or not d[f]:
                    raise RecordError(f"{where}: missing or invalid {f!r}.")
            if d["role"] not in COST_ROLES:
                raise RecordError(f"{where}: role must be one of {COST_ROLES}, got {d['role']!r}.")
            cost, lat = d.get("cost_usd"), d.get("latency_s")
            for name, v in (("cost_usd", cost), ("latency_s", lat)):
                if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))
                                      or not math.isfinite(v) or v < 0):
                    raise RecordError(f"{where}: {name} must be null or a non-negative number ({v!r}).")
            if not isinstance(d.get("price_missing"), bool):
                raise RecordError(f"{where}: price_missing must be a boolean.")
            out.append(CostEntry(where, d["run_id"], d["case_id"], d["role"], d["model_key"],
                                 None if cost is None else float(cost), d["price_missing"],
                                 None if lat is None else float(lat)))
    return out


def _check_priced(entries: list[CostEntry]) -> None:
    bad = [e for e in entries if e.price_missing or e.cost_usd is None]
    if bad:
        by_model: dict[str, int] = defaultdict(int)
        for e in bad:
            by_model[e.model_key] += 1
        raise CostError(f"{len(bad)} unpriced call(s) in the cost log {dict(sorted(by_model.items()))} "
                        f"(first: {bad[0].source}); the harness stops until prices are set (G1d, Tier 1).")


def _check_agreement(entries: list[CostEntry], saved: Mapping[str, tuple[str, str | None, float | None]]) -> None:
    """For every saved run: its cost-log lines have its model_key (and case_id, where the record has
    one), and their sum is the run's cost_usd within rounding."""
    by_run: dict[str, list[CostEntry]] = defaultdict(list)
    for e in entries:
        by_run[e.run_id].append(e)
    for run_id, (model_key, case_id, cost) in saved.items():
        if cost is None:
            raise CostError(f"saved run {run_id!r} has no cost_usd (an unpriced call, or an old record).")
        lines = by_run.get(run_id, [])
        for e in lines:
            if e.model_key != model_key or (case_id is not None and e.case_id != case_id):
                raise JoinError(f"{e.source}: log line for run {run_id!r} has model_key/case_id "
                                f"({e.model_key!r}, {e.case_id!r}) but the saved run has ({model_key!r}, {case_id!r}).")
        total = math.fsum(e.cost_usd for e in lines)
        if abs(total - cost) > ROUNDING_USD * max(1, len(lines)):
            raise CostError(f"run {run_id!r}: cost_usd {cost} in its record but its {len(lines)} cost-log "
                            f"line(s) sum to {total}.")


@dataclass(frozen=True)
class SpendReport:
    role: str
    model_key: str                  # the model whose runs these are (the judge model for role 'judge')
    n_cases: int                    # N
    main_usd: float                 # lines joined to a saved record with attempt = 1 and repeat = 1 (the G1d figure)
    main_entries: int
    cost_per_case: float            # main_usd / N
    repeats_usd: float              # lines of saved attempt-1 records with repeat > 1
    repeats_entries: int
    unsaved_usd: float              # lines with no saved record (chiefly sweep cost_limit runs)
    unsaved_entries: int
    retry_usd: float = 0.0          # lines of saved retry-loop attempts (attempt > 1), whatever their repeat
    retry_entries: int = 0
    main_latency_s: float | None = None  # D9 (e): sum of `latency_s` of the N saved attempt-1, repeat-1 runs, whatever
    # their status. None ("not computable") if a case has no saved repeat-1 run (not counted as 0, not dropped: the
    # sweep is not valid and must be rerun) or a saved main run has no `latency_s`. Agent role only.

    @property
    def time_per_case(self) -> float | None:
        """D9 (e), G1d's tie-break: saved repeat-1 agent wall-clock seconds / N; None (not computable) if a repeat-1 run is missing."""
        return None if self.main_latency_s is None else self.main_latency_s / self.n_cases

    @property
    def total_usd(self) -> float:
        return self.main_usd + self.repeats_usd + self.unsaved_usd + self.retry_usd


def _spend_reports(role: str, entries: list[CostEntry], saved: Mapping[str, tuple[str, int, int]], n: int
                   ) -> list[SpendReport]:
    """Four-way split per model: *retries* (a saved attempt > 1, whatever its repeat), then *main*
    (attempt 1, repeat 1), *repeats* (attempt 1, repeat > 1), and *unsaved* (no saved record)."""
    parts: dict[str, dict[str, list[float]]] = defaultdict(
        lambda: {"main": [], "repeats": [], "unsaved": [], "retries": []})
    for model_key, _, _ in saved.values():
        parts[model_key]
    for e in entries:
        if e.run_id in saved:
            model_key, repeat, attempt = saved[e.run_id]
            kind = "retries" if attempt > 1 else ("main" if repeat == 1 else "repeats")
            parts[model_key][kind].append(e.cost_usd)
        else:
            parts[e.model_key]["unsaved"].append(e.cost_usd)
    out = []
    for model_key in sorted(parts):
        p = parts[model_key]
        main = math.fsum(p["main"])
        out.append(SpendReport(role, model_key, n, main, len(p["main"]), main / n,
                               math.fsum(p["repeats"]), len(p["repeats"]),
                               math.fsum(p["unsaved"]), len(p["unsaved"]),
                               math.fsum(p["retries"]), len(p["retries"])))
    return out


def agent_spend(entries: Iterable[CostEntry], runs: list[AgentRun], case_ids: Iterable[str]) -> list[SpendReport]:
    """The G1d/G1f spend per agent model_key from the agent cost log (role 'agent').

    `main_usd` counts only attempt-1, repeat-1 runs (the sweep's); spend on retry-loop attempts
    (attempt > 1) is reported separately as `retry_usd` and is never in `main_usd`, the G1d/G1f cost
    per case, or the repeats and unsaved parts."""
    cases = set(case_ids)
    log = [e for e in entries if e.role == "agent"]
    _check_priced(log)
    for r in runs:
        if r.case_id not in cases:
            raise JoinError(f"{r.source}: case {r.case_id!r} is not in the split being evaluated.")
    _check_agreement(log, {r.run_id: (r.model_key, r.case_id, r.cost_usd) for r in runs})
    reports = _spend_reports("agent", log, {r.run_id: (r.model_key, r.repeat, r.attempt) for r in runs},
                             len(cases))
    # D9 (e): time beside cost. Same population as `main_usd` (attempt 1, repeat 1, saved), any run status. A model
    # with a missing repeat-1 run (fewer than N cases covered) is not computable: not 0 (a crashing model would look
    # faster) and not dropped (the hard cases would be hidden). Taken from the run records, not the cost log.
    def total(model_key: str) -> float | None:
        t = chain_time_per_case(runs, cases, model_key, repeat=1, attempts=1)
        return None if t is None else t * len(cases)
    return [dataclasses.replace(rep, main_latency_s=total(rep.model_key)) for rep in reports]


def chain_latency_s(runs: Iterable[AgentRun], case_id: str, model_key: str, *, repeat: int = 1,
                    attempts: int = 1) -> float | None:
    """Wall-clock seconds of one chain: the sum of `latency_s` over attempts 1..`attempts` of (case, model, repeat).

    D9 (e)/(f): None ("not computable") if any of those attempts has no saved run or no `latency_s`; never 0 for a
    missing attempt (a crashing chain would look fast). `attempts=1` is the primary analysis (attempt 1 only)."""
    if attempts < 1:
        raise ValueError(f"attempts must be >= 1, got {attempts}.")
    slot = {r.attempt: r for r in runs if (r.case_id, r.model_key, r.repeat) == (case_id, model_key, repeat)}
    secs = []
    for a in range(1, attempts + 1):
        run = slot.get(a)
        if run is None or run.latency_s is None:
            return None
        secs.append(run.latency_s)
    return math.fsum(secs)


def chain_time_per_case(runs: Iterable[AgentRun], case_ids: Iterable[str], model_key: str, *, repeat: int = 1,
                        attempts: int | Mapping[str, int] = 1) -> float | None:
    """Time per case = the mean over all N cases of `chain_latency_s`, i.e. summed over every attempt of the chain.

    `attempts` is the number of attempts to sum for every case (1 = the primary analysis, unchanged), or a
    {case_id: number of attempts} mapping for the retry analysis (the length of each verdict chain, which the caller
    reads from the verdict records; a case missing from the mapping is not computable). None (not computable) if any
    case has a missing attempt or latency (D9 (e)/(f)): not 0, not dropped."""
    cases = list(dict.fromkeys(case_ids))
    runs = list(runs)
    secs = []
    for c in cases:
        k = attempts if isinstance(attempts, int) else attempts.get(c)
        t = None if k is None else chain_latency_s(runs, c, model_key, repeat=repeat, attempts=k)
        if t is None:
            return None
        secs.append(t)
    return math.fsum(secs) / len(cases) if cases else None


def judge_spend(entries: Iterable[CostEntry], judge_costs: Mapping[tuple[str, str], JudgeCost],
                runs: list[AgentRun], case_ids: Iterable[str]) -> list[SpendReport]:
    """Judge spend per judge model_key from the judge cost log (role 'judge'), for RQ3. Not part of
    G1d or G1f. A judge run counts as 'repeat 1' when the diagnosis it judged is repeat 1, and as a
    retry (`retry_usd`) when that diagnosis is a retry-loop attempt (attempt > 1)."""
    by_run = {r.run_id: r for r in runs}
    log = [e for e in entries if e.role == "judge"]
    _check_priced(log)
    saved = {}
    for jc in judge_costs.values():
        judged = by_run.get(jc.judged_run_id)
        if judged is None:
            raise JoinError(f"{jc.source}: judged_run_id {jc.judged_run_id!r} matches no agent run.")
        saved[jc.run_id] = (jc.judge_model_key, judged.repeat, judged.attempt)
    _check_agreement(log, {jc.run_id: (jc.judge_model_key, None, jc.cost_usd) for jc in judge_costs.values()})
    return _spend_reports("judge", log, saved, len(set(case_ids)))


# ---------------------------------------------------------------------------------------------
# cost and latency per arm
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ArmCost:
    arm: str
    model_key: str                          # 'none' for BARO, multi-source BARO and chance
    variant: str | None
    judge_model_key: str | None
    n: int
    n_accepted: int | None                  # |A|; None for arms with no verdict (rankers, chance)
    n_without_record: int                   # cases with no saved run; if > 0 the cost and latency figures are None
    total_cost: float | None                # None = not computable (a case has no saved run): not 0, not dropped
    cost_per_case: float | None
    cost_per_accepted: float | None         # None if |A| = 0 or the arm has no verdict
    total_latency_s: float | None           # None where latency is not recorded
    latency_per_case: float | None
    latency_per_accepted: float | None
    latency_note: str | None
    case_costs: tuple[float, ...] | None    # None when not computable; per case, in the order of the case list (for a bootstrap)
    case_latencies: tuple[float, ...] | None
    case_accepted: tuple[bool, ...] | None  # per case: the arm accepted it (None for rankers and chance)


def _run_cost(run: AgentRun) -> tuple[float, float]:
    if run.cost_usd is None or run.latency_s is None:
        raise CostError(f"{run.source}: run {run.run_id!r} has no cost_usd or latency_s.")
    return run.cost_usd, run.latency_s


def arm_costs(table: RunTable, case_ids: Iterable[str], runs: list[AgentRun],
              judge_costs: Mapping[tuple[str, str], JudgeCost]) -> list[ArmCost]:
    """Cost and latency per case and per accepted diagnosis, for every arm and model (attempt 1, repeat 1)."""
    cases = list(case_ids)
    table.check_primary_complete(cases)
    pos = {c: i for i, c in enumerate(cases)}
    by_run = {r.run_id: r for r in runs}
    groups: dict[tuple, list[RunRow]] = defaultdict(list)
    for row in table.primary():
        groups[(row.arm, row.model_key, row.variant, row.judge_model_key)].append(row)

    order = {a: i for i, a in enumerate(ARMS)}
    out = []
    for (arm, model_key, variant, jkey), rows in sorted(
            groups.items(), key=lambda kv: (order[kv[0][0]], kv[0][1], kv[0][2] or "", kv[0][3] or "")):
        n = len(cases)
        cost = [0.0] * n
        lat: list[float] | None = None if arm in MODEL_INDEPENDENT_ARMS else [0.0] * n
        without = 0
        for row in rows:
            i = pos[row.case_id]
            if arm in MODEL_INDEPENDENT_ARMS:
                continue                       # no model call: cost 0; latency not recorded
            run = by_run.get(row.run_id) if row.run_id is not None else None
            if run is None:
                without += 1                   # a 'missing' case
                continue
            cost[i], lat[i] = _run_cost(run)
            if arm == "llm_judge":
                jc = judge_costs.get((row.run_id, jkey))
                if jc is not None:             # no judge run exists for a diagnosis that was not submitted
                    if jc.cost_usd is None or jc.latency_s is None:
                        raise CostError(f"{jc.source}: judge run {jc.run_id!r} has no cost_usd or latency_s.")
                    cost[i] += jc.cost_usd
                    lat[i] += jc.latency_s
        accepted = None if arm in MODEL_INDEPENDENT_ARMS else sum(r.decision == "accept" for r in rows)
        acc_vec = None
        if accepted is not None:
            flags = [False] * n
            for row in rows:
                flags[pos[row.case_id]] = row.decision == "accept"
            acc_vec = tuple(flags)
        note = (VERIFIER_LATENCY_NOTE if arm in VERIFIER_ARMS else
                "not recorded in the ranker schema [TBD: Rohit] (metrics.md §12.4)" if lat is None else None)
        if without:
            # D9 (e) applied to the per-arm figures (metrics.md §12.4): a missing case is neither counted as 0 (a
            # model that crashes would look cheaper and faster) nor dropped (the hard cases would be hidden).
            # The figure is not computable until the run table is complete.
            note = (f"not computable: {without} case(s) have no saved run; rerun the sweep first (D9 (e))"
                    + (f". {note}" if note else ""))
            out.append(ArmCost(arm, model_key, variant, jkey, n, accepted, without, None, None, None,
                               None, None, None, note, None, None, acc_vec))
            continue
        tc = math.fsum(cost)
        tl = None if lat is None else math.fsum(lat)
        out.append(ArmCost(
            arm, model_key, variant, jkey, n, accepted, without, tc, tc / n,
            tc / accepted if accepted else None,
            tl, None if tl is None else tl / n, tl / accepted if (tl is not None and accepted) else None,
            note, tuple(cost), None if lat is None else tuple(lat), acc_vec))
    return out


# ---------------------------------------------------------------------------------------------
# latency cross-check (warning only)
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LatencyWarning:
    role: str
    run_id: str
    model_key: str
    n_lines: int
    logged_s: float          # sum of the cost-log lines' model-call latency
    run_latency_s: float     # the run record's wall-clock latency, tool execution included
    excess_s: float


def latency_cross_check(entries: Iterable[CostEntry], runs: list[AgentRun],
                        judge_costs: Mapping[tuple[str, str], JudgeCost] | None = None, *,
                        warn: bool = True) -> list[LatencyWarning]:
    """Cross-check each saved run's latency against its cost-log lines (metrics.md §12.4).

    The lines hold model-call time only, so their sum cannot exceed the run's wall-clock latency
    (tool execution is on top), apart from rounding. A run where it does is returned, and a single
    `UserWarning` summarises them if `warn` is true. This never raises and never changes a figure:
    the run's own `latency_s` is what the cost and latency per arm use. Runs with no log lines,
    lines with no latency, and log lines with no saved run are skipped.
    """
    saved: dict[tuple[str, str], tuple[str, float | None]] = {}
    for r in runs:
        saved[("agent", r.run_id)] = (r.model_key, r.latency_s)
    for jc in (judge_costs or {}).values():
        saved[("judge", jc.run_id)] = (jc.judge_model_key, jc.latency_s)
    lines: dict[tuple[str, str], list[float]] = defaultdict(list)
    for e in entries:
        if e.latency_s is not None and (e.role, e.run_id) in saved:
            lines[(e.role, e.run_id)].append(e.latency_s)
    out = []
    for (role, run_id), lats in sorted(lines.items()):
        model_key, run_latency = saved[(role, run_id)]
        if run_latency is None:
            continue
        logged = math.fsum(lats)
        slack = LATENCY_ROUNDING_S * (len(lats) + 1)
        if logged > run_latency + slack:
            out.append(LatencyWarning(role, run_id, model_key, len(lats), logged, run_latency, logged - run_latency))
    if out and warn:
        worst = max(out, key=lambda w: w.excess_s)
        warnings.warn(f"{len(out)} run(s) have more model-call time in the cost log than their own latency_s "
                      f"(worst: {worst.run_id!r}, {worst.logged_s:.3f} s logged vs {worst.run_latency_s:.3f} s); "
                      "the run records' latency is used as it is.", UserWarning, stacklevel=2)
    return out
