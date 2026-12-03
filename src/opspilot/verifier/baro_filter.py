"""BARO-agreement filter arm (task 1.6, owner Rohit): one `baro_agreement` check -> verdict record.

Plan: docs/verifier/baro_filter_plan.md §5. Reads a saved BARO ranking (baro.py); never calls
BARO itself, so one ranking serves every model, attempt and arm on a case. Every rule comes from
configs/verifier.toml [baro] (PROVISIONAL, Q7 draft answers):

| Situation                                              | status  | missing_evidence            |
|--------------------------------------------------------|---------|-----------------------------|
| top-1 valid service == root_cause.service              | pass    | []                          |
| top-1 valid service != root_cause.service              | fail    | []                          |
| the ranking abstained (no rows, one side empty, error) | abstain | from the ranking            |
| BARO scored no valid service                           | abstain | BARO ranking with a real... |
| two or more services tie on the top score (Q7f)        | abstain | []                          |

The verdict comes from [baro].verdict_map (draft router convention; Q8 open).
"""
from __future__ import annotations

from pathlib import Path

from .baro import BaroConfig, load_baro_config
from .record import (
    CONFIG_PATH,
    SCHEMA_VERSION,
    CheckResult,
    applicable_score,
    current_versions,
    utc_now,
    validate_verdict_record,
)


class BaroFilterError(ValueError):
    """The inputs can't produce a record (wrong case, stale ranking, run without a diagnosis)."""


def _fmt(score: float) -> str:
    return f"{score:.6g}"


def baro_agreement(diagnosis: dict, ranking: dict, cfg: BaroConfig) -> CheckResult:
    case_id = ranking["case_id"]
    if diagnosis.get("case_id") != case_id:
        raise BaroFilterError(f"diagnosis is for {diagnosis.get('case_id')!r}, ranking for {case_id!r}")
    claimed = diagnosis["root_cause"]["service"]

    def result(status, reason, eids=(), missing=()):
        return CheckResult(check_id="baro_agreement", status=status, reason=reason,
                           evidence_ids_used=list(eids), missing_evidence=list(missing))

    if ranking["status"] != "ok":
        return result("abstain", f"BARO could not rank the case: {ranking['reason']}",
                      missing=ranking["missing_evidence"])

    valid = set(ranking["valid_services"])
    cands = [s for s in ranking["service_ranking"] if s["service"] in valid and s["score"] is not None]
    if not cands:
        return result("abstain", "BARO scored no valid service of the case",
                      missing=[f"BARO ranking with a real service for {case_id}"])
    top = cands[0]
    tied = sorted(s["service"] for s in cands if s["score"] == top["score"])
    if len(tied) > 1:
        return result("abstain", f"top-1 ambiguous: services {tied} tie on BARO's top score "
                                 f"{_fmt(top['score'])}; diagnosis root_cause.service {claimed}")

    by_name = {s["service"]: s for s in ranking["service_ranking"]}
    eids = [top["peak_evidence_id"]]
    mine = by_name.get(claimed)
    if claimed != top["service"] and mine is not None:
        eids.append(mine["peak_evidence_id"])
    eids = [e for e in dict.fromkeys(eids) if e]

    reason = (f"BARO top-1 service {top['service']} (column {top['best_column']}, score "
              f"{_fmt(top['score'])}); diagnosis root_cause.service {claimed}")
    if claimed == top["service"]:
        return result("pass", reason, eids)
    if mine is None or mine["score"] is None:
        why = "not scored by BARO"
    else:
        why = f"BARO rank {mine['rank']}, column {mine['best_column']}, score {_fmt(mine['score'])}"
    if claimed not in valid:
        why += "; not a valid service of the case"
    return result("fail", f"{reason} ({why})", eids)


def baro_filter_record(*, case_id: str, run_id: str, attempt: int, model_id: str,
                       previous_run_id: str | None, diagnosis_schema_version: str, diagnosis: dict,
                       ranking: dict, cfg: BaroConfig | None = None,
                       config_path: Path = CONFIG_PATH) -> dict:
    """One verdict record (v1.2.0, arm baro_filter) for one diagnosis attempt. Validated before it
    is returned; raises if it isn't valid."""
    cfg = cfg or load_baro_config(config_path)
    if ranking["case_id"] != case_id:
        raise BaroFilterError(f"ranking is for {ranking['case_id']!r}, not {case_id!r}")
    if ranking.get("variant") is not None:
        raise BaroFilterError(f"the baro_filter arm takes the main BARO ranking, not variant "
                              f"{ranking['variant']!r} (task 3.3's verdict side is not built)")
    if ranking["versions"]["verifier_config_sha256"] != cfg.config_sha256:
        raise BaroFilterError("the ranking was made with another verifier config "
                              f"({ranking['versions']['verifier_config_sha256'][:12]} != "
                              f"{cfg.config_sha256[:12]}); re-run BARO with the current config")
    check = baro_agreement(diagnosis, ranking, cfg)
    versions = current_versions(diagnosis_schema_version, config_path).model_dump()
    if versions["store_schema_version"] != ranking["versions"]["store_schema_version"]:
        raise BaroFilterError("the ranking's store schema differs from the code's; re-run BARO")
    rec = {
        "schema_version": SCHEMA_VERSION, "case_id": case_id, "arm": "baro_filter", "variant": None,
        "diagnosis": {"run_id": run_id, "attempt": attempt, "model_id": model_id,
                      "previous_run_id": previous_run_id},
        "verdict": cfg.verdict_for(check.status),
        "score": applicable_score([check]),
        "checks": [check.model_dump()],
        "missing_evidence": list(check.missing_evidence),
        "router": {"action": "final", "feedback": None},
        "versions": versions,
        "produced_at": utc_now(),
    }
    if errs := validate_verdict_record(rec, config_path):
        raise BaroFilterError("verdict record failed validation: " + "; ".join(errs))
    return rec


def record_from_agent_run(run: dict, ranking: dict, *, previous_run_id: str | None = None,
                          cfg: BaroConfig | None = None, config_path: Path = CONFIG_PATH) -> dict:
    """From Adhi's agent run record. Only status 'submitted' runs carry a diagnosis; how the harness
    counts other runs is open (for Sonika), so they are refused here rather than guessed."""
    if run.get("record_type") != "agent_run":
        raise BaroFilterError("not an agent run record (record_type != 'agent_run')")
    if run.get("status") != "submitted" or not run.get("diagnosis"):
        raise BaroFilterError(f"run {run.get('run_id')} has status {run.get('status')!r} and no diagnosis; "
                              "no verdict record is written (open question for Sonika)")
    if run["attempt"] > 1 and not previous_run_id:
        raise BaroFilterError("attempt > 1 needs previous_run_id (the run record doesn't carry it)")
    # Adhi's PR #11 review, point 2: the agent and BARO must have read the same store version.
    # Agent run records carry store_schema_version (cases.schema_version of the case read); a
    # record without it can't be compared, so it is refused too (fail closed).
    run_store, rank_store = run.get("store_schema_version"), ranking["versions"]["store_schema_version"]
    if not run_store:
        raise BaroFilterError(f"run {run.get('run_id')} has no store_schema_version, so it can't be matched with "
                              f"the ranking's store {rank_store!r}")
    if run_store != rank_store:
        raise BaroFilterError(f"run {run.get('run_id')} read store {run_store!r}, but the ranking was made on store "
                              f"{rank_store!r}; re-run one of them on the same store")
    return baro_filter_record(
        case_id=run["case_id"], run_id=run["run_id"], attempt=run["attempt"], model_id=run["model_id"],
        previous_run_id=previous_run_id if run["attempt"] > 1 else None,
        diagnosis_schema_version=run["diagnosis_schema_version"], diagnosis=run["diagnosis"],
        ranking=ranking, cfg=cfg, config_path=config_path)
