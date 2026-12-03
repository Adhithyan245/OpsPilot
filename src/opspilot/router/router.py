"""Verdict router and reject-and-retry loop (task 2.3, owner Rohit).

    from opspilot.router import decide_verdict, route, run_retry_loop

The router turns one attempt's check results into a verdict (accept / reject / not_sure), decides
whether the attempt goes back to the agent, and builds the verdict record for it (one record per
attempt, verdict record v1.2.0). Every rule is read from configs/verifier.toml [router]; all of
them are PROVISIONAL (Rohit's answers to Q8 and Q9, 2026-11-10, team to confirm). See
docs/verifier/ROUTER.md.

Rule order (first match wins):
  1. any check 'fail'                                 -> on_fail
  2. any check 'abstain' with missing_evidence        -> on_abstain_missing
  3. checks 'abstain' without missing_evidence        -> on_abstain_not_applicable
     ('neutral' = ignored, the remaining checks decide)
  4. otherwise                                        -> on_all_pass, except that with
     accept_requires_pass an accept needs at least one APPLICABLE check (none applies -> not_sure).
     Rule 4a used to read "no check passed"; once rules 1-3 have not matched, every applicable
     check passed, so the two readings give the same verdict on every input (D9 (c); tested).

The router never compares against `score` (passes over the applicable checks, D9 (c)); the score
only orders records inside a verdict tier, in the harness.

Only the opspilot arm is routed. The BARO-agreement filter has no router and no retry loop
(verdict record rule 8).

`run_retry_loop` handles ONE case. The agent and the checks are injected as callables, so this
module never calls a model itself. A multi-case driver must first call Sonika's
`load_reserved_case_ids()` (rule V4) and is not written yet.
"""
from __future__ import annotations

import copy
import json
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from opspilot.verifier.record import (
    CONFIG_PATH,
    POISON_SCHEMA_VERSION,
    CheckResult,
    Router,
    VerdictRecord,
    applicable_count,
    applicable_score,
    current_versions,
    union_missing_evidence,
    utc_now,
)

if TYPE_CHECKING:
    from opspilot.audit.log import AuditLog

VERDICTS: tuple[str, ...] = ("accept", "reject", "not_sure")
NEUTRAL = "neutral"
ROUTED_ARM = "opspilot"
_KEYS = ("max_retries", "send_back", "on_fail", "on_abstain_missing", "on_abstain_not_applicable",
         "on_all_pass", "accept_requires_pass")


@dataclass(frozen=True)
class RouterConfig:
    """configs/verifier.toml [router]. All values provisional (docs/verifier/ROUTER.md)."""
    max_retries: int
    send_back: tuple[str, ...]
    on_fail: str
    on_abstain_missing: str
    on_abstain_not_applicable: str
    on_all_pass: str
    accept_requires_pass: bool

    @property
    def max_attempts(self) -> int:
        return self.max_retries + 1


def _parse_router_config(section: object, path: Path) -> RouterConfig:
    if not isinstance(section, dict):
        raise ValueError(f"{path}: missing [router] table")  # noqa: TRY004  (config error, as in record.py)
    errs: list[str] = []
    if missing := [k for k in _KEYS if k not in section]:
        errs.append(f"[router] is missing {missing}")
    if extra := sorted(set(section) - set(_KEYS)):
        errs.append(f"[router] has unknown keys {extra}")
    if errs:
        raise ValueError(f"{path}: " + "; ".join(errs))

    mr = section["max_retries"]
    if not isinstance(mr, int) or isinstance(mr, bool) or mr < 0:
        errs.append(f"[router].max_retries must be an integer >= 0, got {mr!r}")
    sb = section["send_back"]
    if not (isinstance(sb, list) and all(isinstance(v, str) for v in sb)):
        errs.append(f"[router].send_back must be a list of verdicts, got {sb!r}")
    else:
        if bad := [v for v in sb if v not in VERDICTS]:
            errs.append(f"[router].send_back has unknown verdicts {bad}")
        if "accept" in sb:
            errs.append("[router].send_back must not hold 'accept' (an accept is always final, rule 8)")
        if len(sb) != len(set(sb)):
            errs.append("[router].send_back has duplicates")
    for key in ("on_fail", "on_abstain_missing", "on_all_pass"):
        if section[key] not in VERDICTS:
            errs.append(f"[router].{key} must be one of {list(VERDICTS)}, got {section[key]!r}")
    if section["on_abstain_not_applicable"] not in (*VERDICTS, NEUTRAL):
        errs.append(f"[router].on_abstain_not_applicable must be one of {[*VERDICTS, NEUTRAL]}, "
                    f"got {section['on_abstain_not_applicable']!r}")
    if not isinstance(section["accept_requires_pass"], bool):
        errs.append("[router].accept_requires_pass must be true or false")
    if errs:
        raise ValueError(f"{path}: " + "; ".join(errs))
    return RouterConfig(max_retries=mr, send_back=tuple(sb), on_fail=section["on_fail"],
                        on_abstain_missing=section["on_abstain_missing"],
                        on_abstain_not_applicable=section["on_abstain_not_applicable"],
                        on_all_pass=section["on_all_pass"],
                        accept_requires_pass=section["accept_requires_pass"])


@lru_cache(maxsize=8)
def _router_cached(path: str, mtime_ns: int) -> RouterConfig:
    with open(path, "rb") as fh:
        return _parse_router_config(tomllib.load(fh).get("router"), Path(path))


def load_router_config(config_path: Path = CONFIG_PATH) -> RouterConfig:
    """The [router] rules from configs/verifier.toml (cached by file modification time)."""
    p = Path(config_path).resolve()
    return _router_cached(str(p), p.stat().st_mtime_ns)


# ---------------------------------------------------------------- verdict


def _as_results(checks: list[CheckResult] | list[dict]) -> list[CheckResult]:
    return [c if isinstance(c, CheckResult) else CheckResult.model_validate(c) for c in checks]


def decide_verdict(checks: list[CheckResult] | list[dict], cfg: RouterConfig) -> str:
    """Verdict for one attempt from its check results (rule order in the module docstring)."""
    results = _as_results(checks)
    if not results:
        raise ValueError("decide_verdict needs at least one check result")
    if any(c.status == "fail" for c in results):
        return cfg.on_fail
    if any(c.status == "abstain" and c.missing_evidence for c in results):
        return cfg.on_abstain_missing
    if cfg.on_abstain_not_applicable != NEUTRAL and any(c.status == "abstain" for c in results):
        return cfg.on_abstain_not_applicable
    verdict = cfg.on_all_pass
    # Rule 4a: no check applies (D9 (c)). Equivalent to "no check passed" here, as every applicable
    # check passed once rules 1-3 have not matched.
    if verdict == "accept" and cfg.accept_requires_pass and applicable_count(results) == 0:
        return "not_sure"
    return verdict


# The marker checks 2, 3 and 7 put inside a missing_evidence item that is a negative finding (the data
# is present and shows no onset), not a data gap. Same string Sonika's failure-mode coding looks for
# (docs/eval/metrics.md section 12.5; opspilot.eval.failure_modes.NEGATIVE_MARK).
NEGATIVE_FINDING_MARK = "(negative finding)"


def is_negative_finding(item: str) -> bool:
    """True for a missing_evidence item that is a negative finding (marker anywhere in the item)."""
    return NEGATIVE_FINDING_MARK in item


def build_feedback(verdict: str, checks: list[CheckResult] | list[dict]) -> str:
    """Text sent to the agent with a retry (run_agent(feedback=...)). Deterministic: one line per
    failed check (its reason); for an abstain, one line for the evidence that is really missing
    ("could not run; missing evidence:") and one for its negative findings ("checked, no supporting
    evidence found:"; Sonika's PR #41 NB3), each only when it has items, in check order and item order.
    Text only: the verdict and the router action never depend on it."""
    lines = [f"Verifier verdict on your previous diagnosis: {verdict}."]
    for c in _as_results(checks):
        if c.status == "fail":
            lines.append(f"- {c.check_id} failed: {c.reason}")
        elif c.status == "abstain" and c.missing_evidence:
            gaps = [m for m in c.missing_evidence if not is_negative_finding(m)]
            negative = [m for m in c.missing_evidence if is_negative_finding(m)]
            if gaps:
                lines.append(f"- {c.check_id} could not run; missing evidence: {'; '.join(gaps)}")
            if negative:
                lines.append(f"- {c.check_id} checked, no supporting evidence found: {'; '.join(negative)}")
    return "\n".join(lines)


@dataclass(frozen=True)
class RouteDecision:
    verdict: str
    router: Router


def route(checks: list[CheckResult] | list[dict], attempt: int, cfg: RouterConfig) -> RouteDecision:
    """Verdict and router action for attempt `attempt` (1 = first pass). An attempt is sent back
    only if its verdict is in send_back and a retry is left (attempt <= max_retries)."""
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError(f"attempt must be an integer >= 1, got {attempt!r}")
    if attempt > cfg.max_attempts:
        raise ValueError(f"attempt {attempt} exceeds the cap of {cfg.max_attempts} attempts "
                         f"(max_retries = {cfg.max_retries})")
    verdict = decide_verdict(checks, cfg)
    if verdict in cfg.send_back and attempt <= cfg.max_retries:
        return RouteDecision(verdict, Router(action="sent_back", feedback=build_feedback(verdict, checks)))
    return RouteDecision(verdict, Router(action="final", feedback=None))


# ---------------------------------------------------------------- records


def make_record(run_record: dict, checks: list[CheckResult] | list[dict], *,
                previous_run_id: str | None, config_path: Path = CONFIG_PATH, arm: str = ROUTED_ARM,
                produced_at: str | None = None, variant: str | None = None,
                poison: dict | None = None) -> VerdictRecord:
    """Verdict record (v1.2.0) for one attempt of the opspilot arm, from the agent's run record
    and that attempt's check results. The router config is read from `config_path` only, the same
    file whose hash is stamped in versions.verifier_config_sha256, so the routing rules and the
    stamped hash can't differ (Sonika's PR #10 review, point 4). Validated against it (rules 1-10).
    `variant`: None for the main arm; a name for a variant made with its own config, e.g. "full_system"
    (checks 1-5 and 7, D15 (5); produced by opspilot.verifier.sweep_verdicts --variant full_system).
    `poison`: None on the clean store (a 1.2.0 record); {variant, overlay_sha256} when the checks read the store
    through a poisoned-log overlay (task 4.1): the record is then schema 1.3.0 (verdict-record rule 11)."""
    if variant is not None and (not isinstance(variant, str) or not variant or variant == "main"):
        raise ValueError(f"variant must be None (main) or a non-empty name other than 'main', got {variant!r}")
    if arm != ROUTED_ARM:
        raise ValueError(f"the router only handles arm {ROUTED_ARM!r}; arm {arm!r} has no router "
                         f"(the BARO-agreement filter is always final)")
    cfg = load_router_config(config_path)
    results = _as_results(checks)
    attempt = run_record["attempt"]
    decision = route(results, attempt, cfg)
    data = {
        "case_id": run_record["case_id"],
        "arm": arm,
        "variant": variant,
        "diagnosis": {"run_id": run_record["run_id"], "attempt": attempt,
                      "model_id": run_record["model_id"], "previous_run_id": previous_run_id},
        "verdict": decision.verdict,
        "score": applicable_score(results),
        "checks": [c.model_dump() for c in results],
        "missing_evidence": union_missing_evidence(results),
        "router": decision.router.model_dump(),
        "versions": current_versions(run_record["diagnosis_schema_version"], config_path).model_dump(),
        "produced_at": produced_at or utc_now(),
    }
    if poison is not None:
        data["schema_version"] = POISON_SCHEMA_VERSION
        data["poison"] = dict(poison)
    # Validated as plain data so every verdict-record rule runs against config_path.
    return VerdictRecord.model_validate(data, context={"config_path": config_path})


Diagnose = Callable[[int, str | None, dict | None], dict]
Verify = Callable[[dict], list[CheckResult] | list[dict]]


def save_run_record(run: dict, root: Path | str | None = None) -> Path:
    """Write one agent run record to <root>/runs/<case_id>/<run_id>.json, whatever its status.
    Refuses to overwrite: a run_id is written once."""
    from opspilot.agent.loop import save_record
    from opspilot.audit.paths import runs_dir

    path = runs_dir(root) / run["case_id"] / f"{run['run_id']}.json"
    if path.exists():
        raise FileExistsError(f"run record {path} already exists (run_id reused?)")
    save_record(run, path)
    return path


def run_retry_loop(case_id: str, diagnose: Diagnose, verify: Verify, *,
                   config_path: Path = CONFIG_PATH, audit: AuditLog | None = None,
                   root: Path | str | None = None, repeat: int = 1,
                   sweep_run: dict | Path | str | None = None,
                   saved_runs: list[dict] | None = None) -> list[VerdictRecord]:
    """Reject-and-retry loop for ONE case. Returns one verdict record per verified attempt, in
    order, linked by diagnosis.previous_run_id; the last one is 'final'.

    diagnose(attempt, feedback, previous_diagnosis) -> agent run record (e.g. a wrapper around
        opspilot.agent.loop.run_agent(..., attempt=, feedback=, previous_diagnosis=)).
    verify(run_record) -> the attempt's check results, one per configured check.
    audit: optional opspilot.audit.AuditLog for this case. With it, every attempt, check result,
        verdict and retry is logged, each original record is written to <root>/records, and the
        config is archived under its hash, so scripts/replay.py can rebuild the records.

    root: verifier output root (default data/verifier, or OPSPILOT_VERIFIER_DIR; with `audit`, it
        must be the audit log's root). Outputs are written as they are made, so a crash on a later
        attempt loses nothing already done (Sonika's PR #10 review, point 3):
          - EVERY attempt's agent run record, whatever its status (submitted, cost_limit,
            turn_limit, invalid_submission, ...), right after diagnose returns, to
            <root>/runs/<case_id>/<run_id>.json. The harness needs the run record of every
            attempt, including a non-submitted attempt k+1 after a sent_back attempt k (R3(c)).
          - each verdict record right after it is made, to <root>/records (through the audit log
            when there is one).
    repeat: the sweep repeat this loop belongs to. It is stamped on every attempt's run record
        (run_agent doesn't write it); a run that already carries another repeat is refused.
    sweep_run: first-pass sharing (task 2.6). The sweep's attempt-1 run record (a dict, or the path
        of the sweep's saved file). With it, attempt 1 is that run: diagnose is not called for it,
        and its run record is NOT saved to <root>/runs/, because the sweep owns attempt 1 (Sonika's
        R5: a second attempt-1 record for the same case, model and repeat is a duplicate). Only
        attempts 2 and up are saved there. It is still verified, logged and given a verdict
        record. With a path, the audit log records it so replay compares against the sweep file.
        Without sweep_run, the loop runs attempt 1 itself and saves it like any attempt.
        repeat is not stamped on the sweep's run (it must already match, if present).
    saved_runs: resuming an interrupted loop (D16 (5), #119 (A)). Run records this loop already saved to
        <root>/runs/<case_id>/ in an earlier process, for the attempts right after attempt 1 (2, 3, ... with
        sweep_run; 1, 2, ... without), in order. Like sweep_run, diagnose is not called for them: each is
        re-verified, logged (saved_by 'loop', its existing file as run_record_path) and given a verdict record,
        and is not saved again; the saved file must exist and equal the record. Each must carry the loop's
        previous_run_id and repeat. The loop then continues at the first attempt with no saved run. A saved run
        the re-verified loop does not reach (it ended earlier) is refused: the route was not reproduced.

    Guards (Sonika's PR #10 review, points 1-2): an attempt may not reuse an earlier attempt's
    run_id, and model_key and repeat must be the same on every attempt.

    An attempt whose run record has no diagnosis (status other than 'submitted') ends the loop
    without a verdict record; its run record is still saved."""
    from opspilot.audit.records import write_records
    sweep_path: str | None = None
    if isinstance(sweep_run, str | Path):
        from opspilot.audit.paths import to_portable
        sweep_path = to_portable(sweep_run)  # repo-relative when inside the repo (Sonika's point 5)
        with open(sweep_run, encoding="utf-8") as fh:
            sweep_run = json.load(fh)
    if sweep_run is not None and not isinstance(sweep_run, dict):
        raise TypeError("sweep_run must be a run record (dict) or the path of one")
    if sweep_run is not None and sweep_run.get("attempt") != 1:
        raise ValueError(f"sweep_run must be an attempt-1 run record, got attempt {sweep_run.get('attempt')!r}")
    if not isinstance(case_id, str) or not case_id:
        raise ValueError("run_retry_loop handles exactly one case_id (a non-empty string)")
    if audit is not None:
        if audit.case_id != case_id:
            raise ValueError(f"audit log is for case {audit.case_id!r}, not {case_id!r}")
        if Path(audit.config_path).resolve() != Path(config_path).resolve():
            raise ValueError("audit log and loop must use the same verifier config file")
        from opspilot.audit.paths import verifier_dir
        if root is not None and verifier_dir(root).resolve() != verifier_dir(audit.root).resolve():
            raise ValueError("root must be the audit log's root")
        root = audit.root if root is None else root
    if not isinstance(repeat, int) or isinstance(repeat, bool) or repeat < 1:
        raise ValueError(f"repeat must be an integer >= 1, got {repeat!r}")
    first_saved = 2 if sweep_run is not None else 1
    saved: dict[int, dict] = {}
    for i, s in enumerate(saved_runs or []):
        if not isinstance(s, dict):
            raise TypeError("saved_runs must be run records (dicts)")
        if s.get("attempt") != first_saved + i:
            raise ValueError(f"saved_runs[{i}] is attempt {s.get('attempt')!r}, expected {first_saved + i} "
                             "(saved runs are the attempts right after the first, in order)")
        saved[first_saved + i] = s
    from opspilot.audit.paths import records_dir
    cfg = load_router_config(config_path)
    # Archive the config under its hash whenever records may be written, audit or not, so every
    # verdict record stays valid and replayable after configs/verifier.toml changes (Sonika's PR #12
    # point 1). Idempotent: AuditLog.loop_start archives the same file again as a no-op.
    from opspilot.audit.config_archive import archive_config
    from opspilot.audit.log import check_store_version
    archive_config(config_path, root)
    if audit is not None:
        audit.loop_start(cfg)
    records: list[VerdictRecord] = []
    feedback: str | None = None
    previous_diagnosis: dict | None = None
    previous_run_id: str | None = None
    end_reason = "final"
    seen_run_ids: list[str] = []
    model_key: str | None = None
    for attempt in range(1, cfg.max_attempts + 1):
        # Work on a copy: stamping repeat must not change the caller's dict (Adhi's PR #12 point 2).
        from_sweep = attempt == 1 and sweep_run is not None
        from_saved = attempt in saved
        if from_saved and "previous_run_id" not in saved[attempt]:
            raise ValueError(f"saved run for attempt {attempt} has no previous_run_id (not saved by this loop)")
        run = copy.deepcopy(sweep_run if from_sweep else saved[attempt] if from_saved
                            else diagnose(attempt, feedback, previous_diagnosis))
        if run.get("case_id") != case_id or run.get("attempt") != attempt:
            raise ValueError(f"diagnose returned case {run.get('case_id')!r} attempt {run.get('attempt')!r}, "
                             f"expected {case_id!r} attempt {attempt}")
        rid = run.get("run_id")
        if not isinstance(rid, str) or not rid:
            raise ValueError(f"attempt {attempt}: run record has no run_id")
        if rid in seen_run_ids:
            raise ValueError(f"attempt {attempt} reuses run_id {rid!r} from an earlier attempt "
                             f"(previous_run_id would equal run_id)")
        seen_run_ids.append(rid)
        if not isinstance(run.get("model_key"), str) or not run["model_key"]:
            raise ValueError(f"attempt {attempt}: run record has no model_key")
        if model_key is None:
            model_key = run["model_key"]
        elif run["model_key"] != model_key:
            raise ValueError(f"attempt {attempt}: model_key {run['model_key']!r} differs from attempt 1's "
                             f"{model_key!r}; every attempt of a loop uses the same model")
        if run.get("repeat", repeat) != repeat:
            raise ValueError(f"attempt {attempt}: run record has repeat {run['repeat']!r}, the loop is repeat {repeat}")
        if not from_sweep:
            run["repeat"] = repeat  # the sweep's own record is left exactly as the sweep wrote it
            # The chain in the run record itself, not only in the verdict records (#100 review): attempt k >= 2
            # names attempt k-1's run; attempt 1 carries null. A conflicting value from diagnose is refused.
            if run.get("previous_run_id", previous_run_id) != previous_run_id:
                raise ValueError(f"attempt {attempt}: run record has previous_run_id {run['previous_run_id']!r}, "
                                 f"the loop's previous run is {previous_run_id!r}")
            run["previous_run_id"] = previous_run_id
        check_store_version(run)  # rule 7.6, every attempt, with or without audit; before saving
        if audit is not None:
            audit.check_run(run)
        if from_sweep:
            saved_by, run_path = "sweep", sweep_path   # R5: the sweep owns attempt 1; not saved again
        elif from_saved:                               # saved by this loop before the interruption; not again
            from opspilot.audit.paths import runs_dir, to_portable
            p = runs_dir(root) / case_id / f"{rid}.json"
            try:
                on_disk = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as e:
                raise ValueError(f"saved run for attempt {attempt}: {p} is not readable ({e})") from None
            if on_disk != run:
                raise ValueError(f"saved run for attempt {attempt} differs from its file {p}")
            saved_by, run_path = "loop", to_portable(p)
        else:
            from opspilot.audit.paths import to_portable
            saved_by, run_path = "loop", to_portable(save_run_record(run, root))
        if audit is not None:
            audit.attempt(run, previous_run_id, feedback, saved_by=saved_by, run_record_path=run_path)
        if run.get("status") != "submitted" or run.get("diagnosis") is None:
            end_reason = "no_diagnosis"
            break
        checks = verify(run)
        if audit is not None:
            audit.checks(attempt, checks)
        rec = make_record(run, checks, previous_run_id=previous_run_id, config_path=config_path)
        records.append(rec)
        if audit is not None:
            audit.write_record(rec)
        else:
            write_records([rec], records_dir(root))
        if rec.router.action == "final":
            break
        feedback, previous_diagnosis, previous_run_id = rec.router.feedback, run["diagnosis"], run["run_id"]
        if audit is not None:
            audit.retry(attempt + 1, feedback)
    if unused := sorted(k for k in saved if k > attempt):
        # left without loop_end: the log is incomplete, as for any loop stopped by an error
        raise ValueError(f"saved run(s) for attempt(s) {unused}, but the re-verified loop ended at attempt {attempt} "
                         f"({end_reason}): the saved route was not reproduced; refusing")
    if audit is not None:
        audit.loop_end(end_reason, len(records))
    return records
