"""The verification service, without HTTP: one diagnosis in, one verdict out (docs/agent/REST_API_DESIGN.md).

A thin wrapper over the frozen verifier. It uses the same check functions (`opspilot.verifier.pilot.CHECKS`), the
same check list (`[checks].opspilot` of `configs/verifier.toml`) and the same record builder
(`opspilot.router.router.make_record`) as `pilot.Judge.judge_opspilot`, which every batch producer uses. So the same
run gets the same verdict here and there (the parity test). It adds no threshold or setting of its own.

Dev cases only: a case outside the dev split, or in a reserved (D6) group, is refused before anything is read, with
one message for both, so the API can't be used to learn the split. Every check also refuses a test case by itself
(`guards.assert_cases_allowed` without a HeldOutPass). No model is called.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from opspilot.agent import guards
from opspilot.agent.diagnosis import model_facing_schema, validate_diagnosis
from opspilot.ingest import config as ingest_config
from opspilot.router.router import load_router_config, make_record
from opspilot.verifier import VERIFIER_VERSION, pilot
from opspilot.verifier.record import CONFIG_PATH, config_hash, configured_checks

ARM = "opspilot"
REFUSED_CASE = "this case can't be verified here: only dev cases outside the reserved groups are served"


class VerifyError(Exception):
    """A refusal with an HTTP status. `errors` lists validation problems (422) when there are any."""

    def __init__(self, status: int, message: str, errors: list[str] | None = None):
        super().__init__(message)
        self.status, self.message, self.errors = status, message, errors or []


@dataclass
class _State:
    ctx: pilot.StoreContext
    reserved: frozenset[str]


class Verifier:
    """One read-only store connection for the process; requests are served one at a time (DuckDB connections aren't
    shared across threads). `tools` can be passed in (tests); by default it is EvidenceTools(log_calls=False)."""

    def __init__(self, *, tools=None, config_path: Path = CONFIG_PATH, reserved: frozenset[str] | None = None,
                 dev_cases: frozenset[str] | None = None, request_log: Path | None = None):
        self.config_path = Path(config_path)
        self._tools = tools
        self._reserved = reserved
        self._dev_cases = dev_cases
        self.request_log = Path(request_log) if request_log else None
        self._state: _State | None = None
        self._lock = threading.Lock()

    def _get_state(self) -> _State:
        if self._state is None:
            reserved = self._reserved if self._reserved is not None else pilot.load_reserved()
            self._state = _State(pilot.StoreContext(tools=self._tools), reserved)
        return self._state

    def _dev(self) -> frozenset[str]:
        return self._dev_cases if self._dev_cases is not None else guards.dev_case_ids()

    # ------------------------------------------------------------------ the endpoints' logic
    def verify(self, case_id, diagnosis, *, attempt=1, variant="main", run_context=None) -> dict:
        if not isinstance(case_id, str) or not case_id:
            raise VerifyError(422, "case_id must be a non-empty string")
        if variant != "main":
            raise VerifyError(422, "variant: only 'main' (checks 1, 2, 3 and 5, configs/verifier.toml) is served")
        if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
            raise VerifyError(422, "attempt must be an integer >= 1")
        if run_context is not None and not isinstance(run_context, dict):
            raise VerifyError(422, "run_context must be an object")
        rc = run_context or {}
        prev = rc.get("previous_run_id")
        if (attempt == 1) != (prev is None):                     # verdict-record rule 4
            raise VerifyError(422, "run_context.previous_run_id is required exactly when attempt > 1 (the run "
                                   "this attempt retries)")
        if prev is not None and (not isinstance(prev, str) or not prev):
            raise VerifyError(422, "run_context.previous_run_id must be a non-empty string")
        max_attempts = load_router_config(self.config_path).max_attempts
        if attempt > max_attempts:
            raise VerifyError(422, f"attempt {attempt} is over the router's cap of {max_attempts} attempts")
        with self._lock:
            state = self._get_state()
            # 1. Dev cases outside the reserved groups only; the same message for both, before any read.
            if case_id not in self._dev() or case_id in state.reserved:
                raise VerifyError(403, REFUSED_CASE)
            # 2. The case must be in the store, built by this code (rule 7.6).
            try:
                alert = state.ctx.tools.get_alert(case_id)
            except KeyError as e:
                raise VerifyError(404, f"case {case_id!r} is not in the evidence store") from e
            case = alert.get("case") or {}
            if case.get("schema_version") != ingest_config.SCHEMA_VERSION:
                raise VerifyError(409, f"the store's schema version ({case.get('schema_version')!r}) is not the "
                                       f"code's ({ingest_config.SCHEMA_VERSION!r}); rebuild the store")
            # 3. The diagnosis, with the same rules as the agent's submit step.
            if not isinstance(diagnosis, dict):
                raise VerifyError(422, "diagnosis must be an object", ["diagnosis must be an object"])
            errs = validate_diagnosis(diagnosis, case_id=case_id,
                                      known_services=list(case.get("services") or []) or None)
            if errs:
                raise VerifyError(422, "the diagnosis is not valid", errs)
            # 4. The minimal run record the checks and the record builder read.
            run = {"record_type": "agent_run", "case_id": case_id,
                   "run_id": str(rc.get("run_id") or "api-" + _digest({"case_id": case_id, "diagnosis": diagnosis,
                                                                       "attempt": attempt})[:12]),
                   "model_id": str(rc.get("model_id") or "external"), "attempt": attempt,
                   "diagnosis": diagnosis, "diagnosis_schema_version": diagnosis.get("schema_version"),
                   "store_schema_version": case.get("schema_version")}
            notes = []
            unseen = rc.get("cited_but_unseen_evidence_ids")
            if unseen is not None:
                if not isinstance(unseen, list) or not all(isinstance(e, str) for e in unseen):
                    raise VerifyError(422, "run_context.cited_but_unseen_evidence_ids must be a list of strings")
                run["cited_but_unseen_evidence_ids"] = list(unseen)
                check_run = run
            else:
                notes.append("run_context.cited_but_unseen_evidence_ids not given, so check 1's unseen-evidence "
                             "rule was not applied")
                check_run = None
            # 5. The configured checks, then the router and the verdict record (pilot.Judge.judge_opspilot's steps).
            results = [_run_check(c, case_id, run, check_run, self.config_path, state.ctx)
                       for c in configured_checks(self.config_path)[ARM]]
            rec = make_record(run, results, previous_run_id=prev, config_path=self.config_path).model_dump()
        out = {"verdict": rec["verdict"], "score": rec["score"], "checks": rec["checks"],
               "missing_evidence": rec["missing_evidence"], "router": rec["router"], "verdict_record": rec,
               "versions": rec["versions"], "frozen": frozen_status(), "notes": notes}
        self._log_request(case_id, diagnosis, attempt, rc, out)
        return out

    def evidence(self, case_id, evidence_ids, *, max_ids: int) -> dict:
        """Stored records for evidence IDs of one dev case, with every `_untrusted` field masked (the roadmap's
        Phase 2 "redaction of untrusted fields"): text an attacker could have written into a log never reaches the
        caller, only its length and SHA-256, so a person or an agent can tell two values apart without reading them."""
        if not isinstance(case_id, str) or not case_id:
            raise VerifyError(422, "case_id must be a non-empty string")
        if not isinstance(evidence_ids, list) or not evidence_ids or not all(isinstance(x, str) for x in evidence_ids):
            raise VerifyError(422, "ids must be a non-empty list of evidence IDs")
        if len(evidence_ids) > max_ids:
            raise VerifyError(422, f"at most {max_ids} evidence IDs per request")
        if any(not x.startswith(case_id + "/") for x in evidence_ids):
            raise VerifyError(422, f"every evidence ID must belong to case {case_id!r} ({case_id}/<kind>/<seq>)")
        with self._lock:
            state = self._get_state()
            if case_id not in self._dev() or case_id in state.reserved:
                raise VerifyError(403, REFUSED_CASE)
            try:
                state.ctx.tools.get_alert(case_id)
            except KeyError as e:
                raise VerifyError(404, f"case {case_id!r} is not in the evidence store") from e
            found = state.ctx.tools.get_evidence(list(dict.fromkeys(evidence_ids)))
        return {"case_id": case_id, "records": {k: mask_untrusted(v) for k, v in found.items()},
                "note": "fields listed in _untrusted are masked: their text is replaced by its length and SHA-256"}

    def health(self) -> dict:
        return {"verifier_version": VERIFIER_VERSION, "verifier_config_sha256": config_hash(self.config_path),
                "store_schema_version": ingest_config.SCHEMA_VERSION, "checks": configured_checks(self.config_path)[ARM],
                "frozen": frozen_status()}

    @staticmethod
    def diagnosis_schema() -> dict:
        return model_facing_schema()

    def _log_request(self, case_id, diagnosis, attempt, rc, out) -> None:
        if self.request_log is None:
            return
        self.request_log.parent.mkdir(parents=True, exist_ok=True)
        line = {"produced_at": out["verdict_record"]["produced_at"], "case_id": case_id, "attempt": attempt,
                "request_sha256": _digest({"case_id": case_id, "diagnosis": diagnosis, "attempt": attempt,
                                           "run_context": rc}),
                "verdict": out["verdict"], "versions": out["versions"]}
        with open(self.request_log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")


def _run_check(check_id: str, case_id: str, run: dict, check_run: dict | None, config_path: Path, ctx):
    """One configured check, through the same wrappers as the batch producers (`pilot.CHECKS`). The one exception:
    without the agent's `cited_but_unseen_evidence_ids`, check 1 runs with no run record (its own documented path:
    the unseen-evidence rule is then not applied), because `pilot._c1` always passes a run and check 1 refuses a run
    without that field."""
    if check_id == "check1" and check_run is None:
        from opspilot.verifier.check1 import load_check1_config, run_check1
        return run_check1(case_id, run["diagnosis"], None, tools=ctx.tools, cfg=load_check1_config(config_path),
                          held_out=None)
    return pilot.CHECKS[check_id](case_id, check_run if check_run is not None else run, config_path, ctx)



_NAIVE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$")


def utc(ts):
    """A timestamp string for the demo page, always with its UTC offset. The store's times are UTC (common UTC schema,
    STORE_SCHEMA.md); some reach the tools without an offset (nanosecond columns, read through pandas), and a browser
    would read those as local time. Non-strings and strings that already carry an offset pass through unchanged."""
    return ts + "+00:00" if isinstance(ts, str) and _NAIVE_ISO.match(ts) else ts

def mask_untrusted(rec: dict | None) -> dict | None:
    """A copy of a stored record with each `_untrusted` field replaced by {"masked": true, "chars", "sha256"}."""
    if rec is None:
        return None
    out = {k: v for k, v in rec.items() if k != "_table"}
    for k in rec.get("_untrusted") or []:
        v = rec.get(k)
        if v is None:
            continue
        txt = str(v)
        out[k] = {"masked": True, "chars": len(txt), "sha256": hashlib.sha256(txt.encode("utf-8")).hexdigest()}
    out["table"] = rec.get("_table")
    return out


def frozen_status() -> dict:
    """Whether the live configs, src/ tree and versions equal the committed M2 freeze record (read-only)."""
    from opspilot.eval import sealed
    try:
        frozen, sha = sealed.read_freeze_record()
        live = sealed.live_config_hashes()
    except (sealed.SealedAccessError, OSError, ValueError, KeyError) as e:   # no record, or unreadable: say so
        return {"matches_m2_record": False, "m2_freeze_record_sha256": None, "detail": type(e).__name__}
    diff = sorted(k for k in frozen if live.get(k) != frozen[k])
    return {"matches_m2_record": not diff, "m2_freeze_record_sha256": sha, "differs": diff}


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()
