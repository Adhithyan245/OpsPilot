"""Per-source adapters (docs/eval/metrics.md §10): agent runs, judge runs, verdict records, ranker output.

Each adapter turns one source into run-table rows. Adapters are label-free, read only the fields
listed in §10, and stop on any input problem (duplicate key, failed join, broken chain, mixed
versions, missing record). Nothing is repaired, dropped or turned into an abstain.

Inputs are `Record`s from `io.load_records` (a dict plus the file it came from) or, for the agent
runs, the parsed `AgentRun`s of `parse_agent_runs`. The chance arm (adapter E) has no input file: it
is generated from the valid services and a seed.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from opspilot.verifier.record import CONFIG_PATH as VERIFIER_CONFIG, validate_verdict_record

from . import ranker as ranker_rules
from .errors import (ChainError, DuplicateKeyError, JoinError, MissingRecordError, MixedVersionError,
                     RecordError)
from .io import Record, schema_problems
from .table import MISSING, NO_MODEL, RUN_STATUSES, RunRow
from .verifier_config import resolve_verifier_config

VERIFIER_ARMS = ("opspilot", "baro_filter")


def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _need(rec: Record, field: str, kind: str = "str"):
    v = rec.data.get(field)
    ok = {"str": isinstance(v, str) and v != "", "int": _is_int(v) and v >= 1}[kind]
    if not ok:
        raise RecordError(f"{rec.source}: missing or invalid {field!r} ({v!r}).")
    return v


def _check_record_type(rec: Record, expected: str) -> None:
    rt = rec.data.get("record_type")
    if rt != expected:      # required: a record that does not say what it is is not guessed at
        raise RecordError(f"{rec.source}: record_type is {rt!r}, expected {expected!r}.")


def _check_cases(rows_cases: Iterable[tuple[str, str]], case_set: set[str]) -> None:
    for source, case_id in rows_cases:
        if case_id not in case_set:
            raise JoinError(f"{source}: case {case_id!r} is not in the split being evaluated.")


# ---------------------------------------------------------------------------------------------
# A. agent runs
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class AgentRun:
    """The fields of an agent_run record the harness reads."""

    source: str
    case_id: str
    run_id: str
    attempt: int
    repeat: int
    model_key: str
    model_id: str
    status: str
    agent_confidence: float | None      # root_cause.confidence; required when status is 'submitted'
    diagnosis_schema_version: str | None
    refusal_category: str | None = None   # only meaningful when status is 'refusal' (status counts, §3 rule 2)
    cost_usd: float | None = None         # priced cost of the whole run; None if absent or any call was unpriced
    latency_s: float | None = None        # wall-clock seconds of the whole run


def _refusal_category(rec: Record) -> str | None:
    v = rec.data.get("refusal_category")
    if v is not None and not (isinstance(v, str) and v):
        raise RecordError(f"{rec.source}: refusal_category must be null or a non-empty string ({v!r}).")
    return v


def _opt_number(rec: Record, field: str) -> float | None:
    v = rec.data.get(field)
    if v is None:
        return None
    if not _is_num(v) or v < 0:
        raise RecordError(f"{rec.source}: {field} must be null or a non-negative number ({v!r}).")
    return float(v)


def parse_agent_runs(records: Iterable[Record], *, assume_first_repeat: bool = False) -> list[AgentRun]:
    """Validate and parse agent_run records.

    `repeat` is written by the sweep only (src/opspilot/agent/sweep.py), so a record from a direct
    `run_agent` call has none. By default that is an error; `assume_first_repeat=True` reads it as 1.
    """
    runs: list[AgentRun] = []
    by_run_id: dict[str, AgentRun] = {}
    by_slot: dict[tuple, AgentRun] = {}
    for rec in records:
        _check_record_type(rec, "agent_run")
        d = rec.data
        status = d.get("status")
        if status not in RUN_STATUSES:
            raise RecordError(f"{rec.source}: unknown agent run status {status!r}.")
        if "repeat" in d:
            repeat = _need(rec, "repeat", "int")
        elif assume_first_repeat:
            repeat = 1
        else:
            raise RecordError(f"{rec.source}: no 'repeat' (only the sweep writes it); "
                              "pass assume_first_repeat=True to read it as 1.")
        conf = None
        if status == "submitted":
            diag = d.get("diagnosis")
            rc = diag.get("root_cause") if isinstance(diag, dict) else None
            conf = rc.get("confidence") if isinstance(rc, dict) else None
            if not _is_num(conf) or not 0 <= conf <= 1:
                raise RecordError(f"{rec.source}: submitted run without a diagnosis.root_cause.confidence "
                                  f"in [0, 1] (got {conf!r}).")
        run = AgentRun(rec.source, _need(rec, "case_id"), _need(rec, "run_id"), _need(rec, "attempt", "int"),
                       repeat, _need(rec, "model_key"), _need(rec, "model_id"), status,
                       float(conf) if conf is not None else None, d.get("diagnosis_schema_version"),
                       _refusal_category(rec), _opt_number(rec, "cost_usd"), _opt_number(rec, "latency_s"))
        if run.run_id in by_run_id:
            raise DuplicateKeyError(f"duplicate agent run_id {run.run_id!r}: "
                                    f"{by_run_id[run.run_id].source} and {run.source}.")
        slot = (run.case_id, run.model_key, run.repeat, run.attempt)
        if slot in by_slot:
            raise DuplicateKeyError(f"two agent runs for case/model_key/repeat/attempt {slot}: "
                                    f"{by_slot[slot].source} and {run.source}.")
        by_run_id[run.run_id] = by_slot[slot] = run
        runs.append(run)
    for r in runs:
        if r.attempt > 1 and (r.case_id, r.model_key, r.repeat, 1) not in by_slot:
            raise JoinError(f"{r.source}: attempt {r.attempt} run with no attempt-1 run for the same "
                            "case, model_key and repeat.")
    return runs


@dataclass(frozen=True)
class Answer:
    """What a submitted diagnosis says, for scoring (metrics.md §2). Kept apart from the run table
    (keyed by run_id), so the table stays label-free."""

    source: str
    service: str                                  # root_cause.service
    fault_type: str                               # root_cause.fault_type
    candidates: tuple[tuple[str, str], ...]       # ranked_candidates as (service, fault_type), 1-3 entries


def parse_agent_answers(records: Iterable[Record]) -> dict[str, Answer]:
    """`Answer` per submitted agent run, by run_id. Non-submitted runs have none. Checks only what
    scoring needs, plus diagnosis.v1's rule that the first candidate equals root_cause."""
    out: dict[str, Answer] = {}
    for rec in records:
        _check_record_type(rec, "agent_run")
        d = rec.data
        if d.get("status") != "submitted":
            continue
        run_id = _need(rec, "run_id")
        diag = d.get("diagnosis")
        if not isinstance(diag, dict):
            raise RecordError(f"{rec.source}: submitted run without a diagnosis.")

        def pair(x, where):
            ok = isinstance(x, dict) and all(isinstance(x.get(k), str) and x[k] for k in ("service", "fault_type"))
            if not ok:
                raise RecordError(f"{rec.source}: {where} needs non-empty string service and fault_type.")
            return x["service"], x["fault_type"]

        root = pair(diag.get("root_cause"), "diagnosis.root_cause")
        cands = diag.get("ranked_candidates")
        if not isinstance(cands, list) or not 1 <= len(cands) <= 3:
            raise RecordError(f"{rec.source}: diagnosis.ranked_candidates must hold 1 to 3 entries.")
        cands = tuple(pair(c, f"diagnosis.ranked_candidates[{i}]") for i, c in enumerate(cands))
        if cands[0] != root:
            raise RecordError(f"{rec.source}: the first ranked candidate {cands[0]} differs from "
                              f"root_cause {root} (diagnosis.v1 rule).")
        if run_id in out:
            raise DuplicateKeyError(f"duplicate agent run_id {run_id!r}: {out[run_id].source} and {rec.source}.")
        out[run_id] = Answer(rec.source, root[0], root[1], cands)
    return out


@dataclass(frozen=True)
class JudgeCost:
    """What a judge run cost, for cost and latency per arm (metrics.md §12.4). Kept apart from the run table."""

    source: str
    run_id: str                         # the judge run's own ID (the judge cost log's run_id)
    judged_run_id: str
    judge_model_key: str
    status: str
    cost_usd: float | None              # None: unpriced; the cost functions stop on it
    latency_s: float | None


def parse_judge_costs(records: Iterable[Record]) -> dict[tuple[str, str], JudgeCost]:
    """JudgeCost by (judged_run_id, judge_model_key). A duplicate key is an error."""
    out: dict[tuple[str, str], JudgeCost] = {}
    for rec in records:
        _check_record_type(rec, "judge_run")
        d = rec.data
        status = d.get("status")
        if status not in RUN_STATUSES:
            raise RecordError(f"{rec.source}: unknown judge run status {status!r}.")
        jc = JudgeCost(rec.source, _need(rec, "run_id"), _need(rec, "judged_run_id"), _need(rec, "judge_model_key"),
                       status, _opt_number(rec, "cost_usd"), _opt_number(rec, "latency_s"))
        k = (jc.judged_run_id, jc.judge_model_key)
        if k in out:
            raise DuplicateKeyError(f"duplicate judge run for (judged_run_id, judge_model_key) {k}: "
                                    f"{out[k].source} and {rec.source}.")
        out[k] = jc
    return out


def _model_keys(runs: list[AgentRun], model_keys) -> list[str]:
    seen = {r.model_key for r in runs}
    if model_keys is None:
        return sorted(seen)
    extra = sorted(seen - set(model_keys))
    if extra:
        raise JoinError(f"agent runs for model_key(s) {extra} that are not in the evaluation.")
    return sorted(set(model_keys))


def _first_pass(runs: list[AgentRun], case_ids: list[str], model_keys: list[str]):
    """(first-pass lookup by (case, model_key, repeat=1), missing (case, model_key) pairs)."""
    by_slot = {(r.case_id, r.model_key, r.repeat, r.attempt): r for r in runs}
    missing = [(c, m) for m in model_keys for c in case_ids if (c, m, 1, 1) not in by_slot]
    return by_slot, missing


def agent_alone_rows(runs: list[AgentRun], case_ids: Iterable[str], *, model_keys=None) -> list[RunRow]:
    """Adapter A. One row per agent run; a split case with no attempt-1, repeat-1 run is a
    `missing` abstain row (metrics.md §3 rule 4)."""
    cases = list(case_ids)
    _check_cases(((r.source, r.case_id) for r in runs), set(cases))
    keys = _model_keys(runs, model_keys)
    rows = []
    for r in runs:
        ok = r.status == "submitted"
        rows.append(RunRow(r.case_id, r.model_key, r.repeat, "agent_alone", None, None, r.run_id, r.attempt,
                           r.status, "accept" if ok else "abstain",
                           r.agent_confidence if ok else None, r.agent_confidence if ok else None,
                           source=r.source))
    _, missing = _first_pass(runs, cases, keys)
    rows += [RunRow(c, m, 1, "agent_alone", None, None, None, 1, MISSING, "abstain") for c, m in missing]
    return rows


# ---------------------------------------------------------------------------------------------
# B. LLM judge
# ---------------------------------------------------------------------------------------------

def judge_rows(judge_records: Iterable[Record], runs: list[AgentRun], case_ids: Iterable[str], *,
               model_keys=None, judge_model_keys=None) -> list[RunRow]:
    """Adapter B. One row per judge run, plus an abstain row per judge model for every first-pass
    diagnosis that was not submitted. A submitted attempt-1, repeat-1 diagnosis with no judge run
    for a judge model in the evaluation is an error (call this once the judge pass is complete)."""
    cases = list(case_ids)
    case_set = set(cases)
    by_run_id = {r.run_id: r for r in runs}
    keys = _model_keys(runs, model_keys)
    _check_cases(((r.source, r.case_id) for r in runs), case_set)

    parsed: dict[tuple[str, str], RunRow] = {}
    for rec in judge_records:
        _check_record_type(rec, "judge_run")
        d = rec.data
        jid, jkey, jcase = _need(rec, "judged_run_id"), _need(rec, "judge_model_key"), _need(rec, "case_id")
        status = d.get("status")
        if status not in RUN_STATUSES:
            raise RecordError(f"{rec.source}: unknown judge run status {status!r}.")
        run = by_run_id.get(jid)
        if run is None:
            raise JoinError(f"{rec.source}: judged_run_id {jid!r} matches no agent run.")
        if jcase != run.case_id:
            raise JoinError(f"{rec.source}: case_id {jcase!r} differs from the judged run's {run.case_id!r} "
                            f"({run.source}).")
        if d.get("judged_model_id") not in (None, run.model_id):
            raise JoinError(f"{rec.source}: judged_model_id {d.get('judged_model_id')!r} differs from the "
                            f"agent run's model_id {run.model_id!r} ({run.source}).")
        if run.status != "submitted":
            raise JoinError(f"{rec.source}: judge run for an agent run that did not submit "
                            f"(status {run.status!r}, {run.source}).")
        if (jid, jkey) in parsed:
            raise DuplicateKeyError(f"duplicate judge run for (judged_run_id, judge_model_key) "
                                    f"({jid!r}, {jkey!r}): {parsed[(jid, jkey)].source} and {rec.source}.")
        if status == "submitted":
            problems = schema_problems("judge_verdict.v1.json", d.get("verdict"))
            if problems:
                raise RecordError(f"{rec.source}: verdict fails judge_verdict.v1.json: {problems}")
            v = d["verdict"]
            decision, score = v["verdict"], float(v["confidence"])
        else:
            decision, score = "abstain", None
        parsed[(jid, jkey)] = RunRow(run.case_id, run.model_key, run.repeat, "llm_judge", None, jkey, run.run_id,
                                     run.attempt, status, decision, score, run.agent_confidence,
                                     source=rec.source)

    judge_keys = sorted(set(judge_model_keys) if judge_model_keys is not None else {k for _, k in parsed})
    extra = sorted({k for _, k in parsed} - set(judge_keys))
    if extra:
        raise JoinError(f"judge runs for judge_model_key(s) {extra} that are not in the evaluation.")

    rows = list(parsed.values())
    by_slot, missing = _first_pass(runs, cases, keys)
    for jkey in judge_keys:
        for r in runs:
            if r.attempt == 1 and r.repeat == 1 and r.status == "submitted" and (r.run_id, jkey) not in parsed:
                raise MissingRecordError(f"no judge run by {jkey!r} for submitted diagnosis {r.run_id!r} "
                                         f"(case {r.case_id}, {r.source}).")
            if r.attempt == 1 and r.repeat == 1 and r.status != "submitted":
                rows.append(RunRow(r.case_id, r.model_key, 1, "llm_judge", None, jkey, r.run_id, 1, r.status,
                                   "abstain", source=r.source))
        rows += [RunRow(c, m, 1, "llm_judge", None, jkey, None, 1, MISSING, "abstain") for c, m in missing]
    return rows


# ---------------------------------------------------------------------------------------------
# C. verdict records (opspilot, baro_filter)
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Verdict:
    source: str
    case_id: str
    arm: str
    variant: str | None
    run_id: str
    attempt: int
    previous_run_id: str | None
    model_id: str
    verdict: str
    score: int | float      # 1.1.0: pass count; 1.2.0: passes / applicable, 0..1 (D9 (c))
    router_action: str
    diagnosis_schema_version: str
    verifier_version: str
    config_sha256: str


def _is_applicable(check: dict) -> bool:
    """False only for a check that abstains with an empty missing_evidence (D9 (c), verdict record
    1.2.0: it does not apply). Same line as opspilot.verifier.record.is_applicable and router rule 3;
    kept here so the harness does not depend on the verifier's code for its own consistency check."""
    return not (check.get("status") == "abstain" and not check.get("missing_evidence"))


def _check_score(source: str, d: dict) -> None:
    """R1 pre-check, before the schema, for a precise message. The score must agree with its parts:
    schema_version 1.1.0: the integer count of passed checks (decision V3);
    every later schema_version (1.2.0, and 1.3.0, which is 1.2.0 plus an optional `poison` block and changes
    nothing in the score): passes / applicable checks as a number in 0..1, exactly 0.0 when no check
    applies (D9 (c) and D5, as in verdict record 1.2.0). Only 1.1.0 keeps the integer rule; the schema
    enum refuses any unknown version right after this check. The record carries only the checks, so the
    counts are derived from them and the division is compared exactly: the same expression gives
    the same float, so no tolerance is needed."""
    checks = d.get("checks")
    if not (isinstance(checks, list) and all(isinstance(c, dict) for c in checks)):
        return                                      # the schema reports a malformed checks list
    passed = sum(c.get("status") == "pass" for c in checks)
    s = d.get("score")
    if d.get("schema_version") != "1.1.0":
        n = sum(_is_applicable(c) for c in checks)
        want = passed / n if n else 0.0
        if not _is_num(s) or not 0 <= s <= 1 or s != want:
            raise RecordError(f"{source}: score must be passes over applicable checks ({passed}/{n} = "
                              f"{want!r}; 0.0 when no check applies); got {s!r} (R1, D9 (c)).")
        return
    if not _is_int(s) or s < 0 or s != passed:
        raise RecordError(f"{source}: score must be an integer equal to the number of passed checks "
                          f"({passed}); got {s!r} (R1).")


def _parse_verdict(rec: Record, *, archive: Path | None = None, current_config: Path = VERIFIER_CONFIG
                   ) -> _Verdict:
    d = rec.data
    _check_score(rec.source, d)                                                  # R1, before the schema
    problems = schema_problems("verdict_record.v1.json", d)
    if problems:
        raise RecordError(f"{rec.source}: fails verdict_record.v1.json: {problems}")
    # The full validator (rules 9, 10 and the never-sent-back rules included), against the config the
    # record's own hash names: its archived copy, or configs/verifier.toml if that is the same content.
    config_path = resolve_verifier_config(d["versions"]["verifier_config_sha256"], archive=archive,
                                          current=current_config)
    errors = validate_verdict_record(d, config_path=config_path)
    if errors:
        raise RecordError(f"{rec.source}: fails validate_verdict_record against {config_path}: {errors}")
    diag, ver = d["diagnosis"], d["versions"]
    if (diag["attempt"] == 1) != (diag["previous_run_id"] is None):
        raise RecordError(f"{rec.source}: previous_run_id must be null exactly when attempt is 1.")
    return _Verdict(rec.source, d["case_id"], d["arm"], d.get("variant"), diag["run_id"], diag["attempt"],
                    diag["previous_run_id"], diag["model_id"], d["verdict"], d["score"], d["router"]["action"],
                    ver["diagnosis_schema_version"], ver["verifier_version"], ver["verifier_config_sha256"])


def _check_chains(verdicts: list[_Verdict], by_run_id: dict[str, AgentRun], runs: list[AgentRun]
                  ) -> list[tuple[tuple, AgentRun]]:
    """R3: one chain per (case_id, arm, variant, model_key, repeat); model_key and repeat come from
    the joined agent run.

    A `sent_back` record is followed by a record for the next attempt (R3 b), or by an agent run
    record at attempt k+1 (same case_id, model_key, repeat) that did not submit, so there is no
    diagnosis to judge. The second kind of chain ends in an abstain: it is returned as
    (chain key, the non-submitted run) for `verdict_rows` to turn into a row. A `sent_back` record
    with neither, or with a submitted next run that has no verdict record, is a ChainError.
    """
    slots = {(r.case_id, r.model_key, r.repeat, r.attempt): r for r in runs}
    ended: list[tuple[tuple, AgentRun]] = []
    chains: dict[tuple, list[_Verdict]] = defaultdict(list)
    for v in verdicts:
        run = by_run_id[v.run_id]
        chains[(v.case_id, v.arm, v.variant, run.model_key, run.repeat)].append(v)
    for ck, recs in chains.items():
        label = f"chain {dict(zip(('case_id', 'arm', 'variant', 'model_key', 'repeat'), ck))}"
        recs = sorted(recs, key=lambda v: v.attempt)
        files = lambda rs: ", ".join(v.source for v in rs)   # noqa: E731
        firsts = [v for v in recs if v.attempt == 1]
        if len(firsts) != 1:                                                              # (a)
            raise ChainError(f"{label}: expected exactly one attempt-1 record, found {len(firsts)} "
                             f"({files(recs)}).")
        attempts = [v.attempt for v in recs]
        if len(set(attempts)) != len(attempts):                                           # fork
            raise ChainError(f"{label}: two records for the same attempt, a fork ({files(recs)}).")
        if attempts != list(range(1, len(recs) + 1)):                                     # gap
            raise ChainError(f"{label}: attempts {attempts} have a gap ({files(recs)}).")
        for prev, cur in zip(recs, recs[1:]):                                             # (b)
            if cur.previous_run_id != prev.run_id:
                raise ChainError(f"{label}: attempt {cur.attempt} has previous_run_id {cur.previous_run_id!r}, "
                                 f"expected {prev.run_id!r} ({prev.source}, {cur.source}).")
        for v in recs[:-1]:                                                               # (c)
            if v.router_action != "sent_back":
                raise ChainError(f"{label}: attempt {v.attempt} is {v.router_action!r} but a later attempt "
                                 f"exists ({v.source}).")
        last = recs[-1]
        if last.router_action != "final":     # (c) and (d): the schema allows only final / sent_back
            nxt = slots.get((ck[0], ck[3], ck[4], last.attempt + 1))
            if nxt is None:
                raise ChainError(f"{label}: attempt {last.attempt} was sent_back but has no successor: neither a "
                                 f"verdict record nor an agent run record at attempt {last.attempt + 1} "
                                 f"({last.source}); the last record of a chain must be 'final'.")
            if nxt.status == "submitted":
                raise ChainError(f"{label}: attempt {last.attempt} was sent_back but has no successor: the attempt "
                                 f"{nxt.attempt} agent run {nxt.run_id!r} was submitted and has no verdict record "
                                 f"({last.source}, {nxt.source}).")
            ended.append((ck, nxt))           # the retry did not submit: the chain ends as an abstain
    return ended


def verifier_group_versions(items: Iterable) -> dict[tuple[str, str | None], tuple[str, str]]:
    """§8, row 5 of the harness audit: one verifier version and one config hash per (arm, variant).

    `items` are parsed verdicts or run-table rows (anything with `arm`, `variant`, `verifier_version` and the config
    hash). Returns {(arm, variant): (verifier_version, config_sha256)}. A group with more than one value of either
    raises MixedVersionError naming the group. Different groups may carry different hashes: the main OpsPilot arm
    and the full-system variant are produced with different `[checks]`, so with different configs."""
    found: dict[tuple, tuple[set, set]] = defaultdict(lambda: (set(), set()))
    for it in items:
        ver = getattr(it, "verifier_version", None)
        sha = getattr(it, "config_sha256", None) or getattr(it, "verifier_config_sha256", None)
        if ver is None and sha is None:
            continue                                   # an abstain row with no verdict record
        vs, hs = found[(it.arm, it.variant)]
        vs.add(ver)
        hs.add(sha)
    out = {}
    for (arm, variant), (vs, hs) in sorted(found.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        for name, values in (("verifier_version", vs), ("verifier_config_sha256", hs)):
            if len(values) > 1:
                raise MixedVersionError(f"more than one {name} among the verifier records of arm {arm!r}, variant "
                                        f"{variant!r}: {sorted(map(str, values))}.")
        out[(arm, variant)] = (next(iter(vs)), next(iter(hs)))
    return out


def verdict_rows(verdict_records: Iterable[Record], runs: list[AgentRun], case_ids: Iterable[str], *,
                 arms: Iterable[str] = VERIFIER_ARMS, model_keys=None, config_archive_dir: Path | None = None,
                 verifier_config: Path = VERIFIER_CONFIG, attempt1_only: bool = False) -> list[RunRow]:
    """Adapter C: R1, R2, R3, R5, R6 and the single-version assertion of §8 (one verifier version and one config
    hash per (arm, variant), `verifier_group_versions`).

    `arms` are the verifier arms required for the main variant: every submitted attempt-1 agent
    diagnosis needs a record for each, else MissingRecordError. A non-submitted first pass, or a
    case with no first-pass run at all, gets an `abstain` row per required arm.

    `attempt1_only` (task 4.1, poisoned folders): the records are attempt-1 decisions and nothing else. A rejected
    or not-sure attempt 1 is `sent_back` with no attempt 2 BY DESIGN (the producer runs no retry), so R3 (the chain
    rule) is not applied and a missing attempt 2 is never an error. What stays: R5 (no duplicate record), R6, R2,
    the version assertion, and completeness of every submitted first pass. A record for attempt 2 or later in such
    a folder is refused (ChainError): the producer never writes one."""
    cases = list(case_ids)
    case_set = set(cases)
    arms = tuple(arms)
    keys = _model_keys(runs, model_keys)
    by_run_id = {r.run_id: r for r in runs}
    _check_cases(((r.source, r.case_id) for r in runs), case_set)

    verdicts = [_parse_verdict(rec, archive=config_archive_dir, current_config=verifier_config)
                for rec in verdict_records]

    seen: dict[tuple, _Verdict] = {}
    for v in verdicts:                                                                    # R5
        k = (v.case_id, v.arm, v.variant, v.run_id, v.attempt)
        if k in seen:
            raise DuplicateKeyError(f"duplicate verdict record {k}: {seen[k].source} and {v.source}.")
        seen[k] = v

    for v in verdicts:                                                                    # R6, R2
        run = by_run_id.get(v.run_id)
        if run is None:
            raise JoinError(f"{v.source}: diagnosis.run_id {v.run_id!r} matches no agent run.")
        if run.attempt != v.attempt:
            raise JoinError(f"{v.source}: attempt {v.attempt} differs from agent run attempt {run.attempt} "
                            f"({run.source}).")
        if run.case_id != v.case_id:
            raise JoinError(f"{v.source}: case_id {v.case_id!r} differs from the agent run's {run.case_id!r} "
                            f"({run.source}).")
        if run.model_id != v.model_id:
            raise JoinError(f"{v.source}: diagnosis.model_id {v.model_id!r} differs from the agent run's "
                            f"{run.model_id!r} ({run.source}).")
        if run.diagnosis_schema_version != v.diagnosis_schema_version:
            raise JoinError(f"{v.source}: diagnosis_schema_version {v.diagnosis_schema_version!r} differs from "
                            f"the agent run's {run.diagnosis_schema_version!r} ({run.source}).")
        if run.status != "submitted":
            raise JoinError(f"{v.source}: verdict record for an agent run that did not submit "
                            f"(status {run.status!r}, {run.source}).")
        if run.agent_confidence is None:
            raise JoinError(f"{v.source}: joined agent run has no root_cause.confidence (R2, {run.source}).")

    verifier_group_versions(verdicts)                                                     # §8, per (arm, variant)

    if attempt1_only:                                                          # 4.1: no R3, no retry chains
        later = [v for v in verdicts if v.attempt != 1]
        if later:
            raise ChainError(f"attempt-1-only verdict folder: {len(later)} record(s) for attempt 2 or later "
                             f"(first: {later[0].source}); a poisoned folder holds attempt-1 decisions only.")
        ended = []
    else:
        ended = _check_chains(verdicts, by_run_id, runs)                                  # R3

    have = {(v.arm, v.run_id, v.attempt) for v in verdicts if v.variant is None}
    for r in runs:                                                                        # R5 completeness
        if r.attempt == 1 and r.repeat == 1 and r.status == "submitted":    # the main analysis only
            for arm in arms:
                if (arm, r.run_id, 1) not in have:
                    raise MissingRecordError(f"no {arm!r} verdict record for submitted diagnosis {r.run_id!r} "
                                             f"(case {r.case_id}, {r.source}); a verifier crash is fixed and "
                                             "re-run, never an abstain.")

    # Variants present in the input (e.g. full_system) and the arms each carries. Same diagnoses for every arm and
    # variant (D16 (1)): every submitted first pass that has a main-arm verdict needs one in each variant that is
    # present. The message gives counts only (a reserved case is never named).
    variant_arms: dict[str, set[str]] = defaultdict(set)
    for v in verdicts:
        if v.variant is not None:
            variant_arms[v.variant].add(v.arm)
    have_v = {(v.arm, v.variant, v.run_id, v.attempt) for v in verdicts}
    for variant, varms in sorted(variant_arms.items()):
        n_main = n_miss = 0
        for r in runs:
            if r.attempt == 1 and r.repeat == 1 and r.status == "submitted":
                for arm in varms:
                    if (arm, r.run_id, 1) in have:
                        n_main += 1
                        n_miss += (arm, variant, r.run_id, 1) not in have_v
        if n_miss:
            raise MissingRecordError(f"{n_miss} of {n_main} submitted first-pass diagnosis(es) with a main-variant "
                                     f"verdict record have no verdict record in variant {variant!r} (verdict "
                                     "record for every diagnosis of every variant present).")

    rows = []
    for v in verdicts:
        run = by_run_id[v.run_id]
        rows.append(RunRow(v.case_id, run.model_key, run.repeat, v.arm, v.variant, None, v.run_id, v.attempt,
                           run.status, v.verdict, float(v.score), run.agent_confidence, v.router_action,
                           v.verifier_version, v.config_sha256, source=v.source))
    by_slot, missing = _first_pass(runs, cases, keys)
    series = [(arm, None) for arm in arms] + [(a, v) for v, va in sorted(variant_arms.items()) for a in sorted(va)]
    for r in runs:                      # every (arm, variant) gets the same abstain rows, so one row per case and model
        if r.attempt == 1 and r.status != "submitted":
            rows += [RunRow(r.case_id, r.model_key, r.repeat, arm, variant, None, r.run_id, 1, r.status, "abstain",
                            source=r.source) for arm, variant in series]
    for c, m in missing:
        rows += [RunRow(c, m, 1, arm, variant, None, None, 1, MISSING, "abstain") for arm, variant in series]
    for (case, arm, variant, model_key, repeat), nxt in ended:
        # a sent_back record whose retry did not submit: the chain ends as an abstain carrying the agent's
        # status. router_action 'final' marks it as the row of record for the retry-loop analysis (§10 notes).
        rows.append(RunRow(case, model_key, repeat, arm, variant, None, nxt.run_id, nxt.attempt, nxt.status,
                           "abstain", router_action="final", source=nxt.source))
    return rows


# ---------------------------------------------------------------------------------------------
# D. ranker output (baro, baro_multisource)
# ---------------------------------------------------------------------------------------------

def check_store_versions(records: Iterable[Record], expected: str) -> None:
    """Every agent and judge record's `store_schema_version` equals `expected` (the config's
    `[store] schema_version`), as one single value; a record with none counts as a different value.
    Raises MixedVersionError listing what was found (metrics.md §8)."""
    found: dict[str, str] = {}
    for rec in records:
        v = rec.data.get("store_schema_version")
        found.setdefault("<missing>" if v is None else str(v), rec.source)
    if set(found) != {expected}:
        raise MixedVersionError(
            f"agent and judge records carry store_schema_version {sorted(found)} (first file for each: "
            f"{[found[k] for k in sorted(found)]}), but the harness needs the single value {expected!r} "
            "(configs/eval.toml [store] schema_version).")


def check_ranker_config_hashes(ranker_records: Iterable[Record], verdict_rows: Iterable[RunRow]) -> None:
    """Applied per variant (so per (arm, variant) group of verdict rows): the ranker records of a variant carry one
    `versions.config_sha256`, and it equals the `verifier_config_sha256` of every verdict group with that same
    variant (metrics.md §8, §10). Both are the hash of the verifier config the records were built from, so records
    from the same config carry the same value. A verdict group whose variant has no ranker records (the full-system
    variant, made with its own config) is not compared. Stops (MixedVersionError) otherwise."""
    by_variant: dict[str | None, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for rec in ranker_records:
        sha = (rec.data.get("versions") or {}).get("config_sha256")
        if not isinstance(sha, str) or not sha:
            raise RecordError(f"{rec.source}: no versions.config_sha256.")
        by_variant[rec.data.get("variant")][sha].append(rec.source)
    groups = verifier_group_versions(r for r in verdict_rows if r.verifier_config_sha256)
    for variant, hashes in by_variant.items():
        for (arm, gvariant), (_, vsha) in groups.items():
            if gvariant != variant:
                continue
            if set(hashes) != {vsha}:
                raise MixedVersionError(
                    f"ranker records (variant {variant!r}) carry config_sha256 {sorted(hashes)} but the verdict "
                    f"records of arm {arm!r}, variant {gvariant!r} carry verifier_config_sha256 {[vsha]}; they must "
                    f"be the same single value (first ranker file for each: "
                    f"{[v[0] for _, v in sorted(hashes.items())]}).")
        if len(hashes) > 1:          # one config_sha256 per ranker variant, also with no verdict group (review #90)
            raise MixedVersionError(
                f"ranker records of variant {variant!r} carry more than one config_sha256 {sorted(hashes)} (first "
                f"ranker file for each: {[v[0] for _, v in sorted(hashes.items())]}); a variant's records are "
                "made from one verifier config (metrics.md §10).")


def ranker_rows(ranker_records: Iterable[Record], case_ids: Iterable[str],
                valid_services: Mapping[str, Iterable[str]], *, expected=None) -> list[RunRow]:
    """Adapter D.

    `valid_services[case_id]` is the case's valid-service set (`services.valid_services_by_case`,
    read from the store). `expected` is an optional iterable of (ranker, variant) pairs that must be
    present for every case; by default the pairs seen in the input."""
    cases = list(case_ids)
    case_set = set(cases)
    seen: dict[tuple, Record] = {}
    run_ids: dict[str, Record] = {}
    rows: list[RunRow] = []
    for rec in ranker_records:
        problems = schema_problems("ranker_output.v1.json", rec.data)
        if problems:
            raise RecordError(f"{rec.source}: fails ranker_output.v1.json: {problems}")
        d = rec.data
        case, ranker, variant = d["case_id"], d["ranker"], d.get("variant")
        if case not in case_set:
            raise JoinError(f"{rec.source}: case {case!r} is not in the split being evaluated.")
        k = (case, ranker, variant)
        if k in seen:
            raise DuplicateKeyError(f"duplicate ranker output for (case_id, ranker, variant) {k}: "
                                    f"{seen[k].source} and {rec.source}.")
        seen[k] = rec
        rid = d["run_id"]
        if rid in run_ids:                  # run_id is unique per (case_id, ranker, variant) in one input set
            raise DuplicateKeyError(f"duplicate ranker run_id {rid!r}: {run_ids[rid].source} and {rec.source}.")
        run_ids[rid] = rec
        status, ranked = d["status"], d["ranked"]
        if status == "ok":
            if case not in valid_services:
                raise JoinError(f"{rec.source}: no valid-service list for case {case!r}.")
            want, got = set(valid_services[case]), [e["service"] for e in ranked]
            if len(set(got)) != len(got) or set(got) != want:
                raise RecordError(f"{rec.source}: ranked must list exactly the case's valid services; "
                                  f"missing {sorted(want - set(got))}, extra {sorted(set(got) - want)}, "
                                  f"repeated {sorted({s for s in got if got.count(s) > 1})}.")
            order = ranker_rules.ranked_order_problems(d)
            if order:
                raise RecordError(f"{rec.source}: ranked order broken: {order}.")
            if ranker != "baro_multisource" and ranked[0]["score"] is None:   # schema also enforces; kept explicit
                raise RecordError(f"{rec.source}: a {ranker} ranking needs a scored entry.")
            rows.append(RunRow(case, NO_MODEL, 1, ranker, variant, None, d["run_id"], 1, "ok", "none",
                               ranked[0]["score"], None,
                               ranked=tuple((e["service"], e["score"]) for e in ranked),
                               n_unscored=ranker_rules.n_unscored(d), source=rec.source))
        else:   # no_anomaly / error: abstain, never ranked, still in N (its `ranked` is ignored)
            rows.append(RunRow(case, NO_MODEL, 1, ranker, variant, None, d["run_id"], 1, status, "abstain",
                               source=rec.source))
    series = set(expected) if expected is not None else {(r, v) for _, r, v in seen}
    for ranker, variant in sorted(series, key=lambda s: (s[0], s[1] or "")):
        absent = [c for c in cases if (c, ranker, variant) not in seen]
        if absent:
            raise MissingRecordError(f"{len(absent)} split case(s) have no {ranker!r} (variant {variant!r}) "
                                     f"output (e.g. {absent[:3]}).")
    return rows


# ---------------------------------------------------------------------------------------------
# E. chance
# ---------------------------------------------------------------------------------------------

CHANCE_LIST_LEN = 3     # metrics.md section 10, adapter E: a draw of 3 distinct services (AC@3)


def _sha256_int(*parts) -> int:
    """SHA-256 of the JSON encoding of `parts` as an integer. SHA-256 and JSON are fixed by their
    specifications, so the result does not depend on the Python or numpy version."""
    return int.from_bytes(hashlib.sha256(json.dumps(list(parts), ensure_ascii=True).encode("ascii")).digest(), "big")


def chance_rows(case_ids: Iterable[str], valid_services: Mapping[str, Iterable[str]], *, seed: int) -> list[RunRow]:
    """Adapter E. One row per case.

    The draw: rank the case's valid services by SHA-256 of (seed, case_id, service), smallest first
    (ties, which would need a hash collision, by service name), and take the first up to 3. The first
    is the answer. The score is SHA-256 of (seed, case_id) mapped to [0, 1) using its top 53 bits.
    Nothing depends on the Python version, the order of the cases or the other cases drawn.
    A case with no valid services is an error."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise RecordError(f"chance seed must be an integer, got {seed!r}.")
    rows = []
    for case in case_ids:
        if case not in valid_services:
            raise JoinError(f"no valid-service set for case {case!r}.")
        names = sorted(set(valid_services[case]))
        if not names:
            raise RecordError(f"case {case!r} has no valid services; chance cannot draw.")
        drawn = sorted(names, key=lambda svc: (_sha256_int(seed, case, svc), svc))[:CHANCE_LIST_LEN]
        score = (_sha256_int(seed, case) >> (256 - 53)) / 2.0 ** 53
        rows.append(RunRow(case, NO_MODEL, 1, "chance", None, None, f"chance-{case}", 1, "ok", "none",
                           score, None, ranked=tuple((s, None) for s in drawn)))
    return rows
