"""Synthetic builders for the eval-harness tests. Placeholder IDs and values only; not data from any
RCAEval case and not a result."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from opspilot.eval.io import Record
from opspilot.verifier.record import config_hash, configured_checks

ROOT = Path(__file__).resolve().parents[1]
JOINABLE = ROOT / "tests" / "fixtures" / "verifier" / "joinable" / "re2-tt-004"
HASH = config_hash()      # the committed configs/verifier.toml: records are validated against the config their hash names
OPSPILOT_CHECKS = configured_checks()["opspilot"]   # the committed config's opspilot list (rule 9), not hard-coded


def agent(case="c1", run_id=None, attempt=1, repeat=1, model_key="m1", status="submitted", conf=0.8,
          model_id="model-x", schema="1.0.0", source=None, with_repeat=True, service="svc", fault="cpu",
          candidates=None, refusal_category=None, cost=None, latency=None, store="1.3.0"):
    run_id = run_id or f"ar-{case}-{model_key}-r{repeat}-a{attempt}"
    d = {"record_type": "agent_run", "run_id": run_id, "case_id": case, "attempt": attempt,
         "model_key": model_key, "model_id": model_id, "status": status,
         "diagnosis_schema_version": schema, "store_schema_version": store,
         "diagnosis": ({"root_cause": {"service": service, "fault_type": fault, "confidence": conf},
                        "ranked_candidates": [{"service": s_, "fault_type": f_, "confidence": conf}
                                              for s_, f_ in (candidates or [(service, fault)])]}
                       if status == "submitted" else None)}
    if status == "refusal":
        d["refusal_category"] = refusal_category
    if with_repeat:
        d["repeat"] = repeat
    if cost is not None:
        d["cost_usd"] = cost
    if latency is not None:
        d["latency_s"] = latency
    return Record(source or f"{run_id}.json", d)


def judge(run: Record, judge_key="j1", status="submitted", verdict="accept", conf=0.7, source=None,
          cost=None, latency=None, store="1.3.0"):
    d = {"record_type": "judge_run", "run_id": f"jr-{run.data['run_id']}-{judge_key}", "case_id": run.data["case_id"],
         "judged_run_id": run.data["run_id"], "judged_model_id": run.data["model_id"],
         "judge_model_key": judge_key, "status": status, "store_schema_version": store,
         "verdict": ({"verdict": verdict, "confidence": conf, "reasons": ["r"]} if status == "submitted" else None)}
    if cost is not None:
        d["cost_usd"] = cost
    if latency is not None:
        d["latency_s"] = latency
    return Record(source or f"{d['run_id']}.json", d)


def verdict(run: Record, arm="opspilot", v="accept", checks=("pass", "pass", "abstain"), previous=None,
            action="final", variant=None, ver="0.1.0", sha=HASH, score=None, source=None, model_id=None,
            schema=None, rv="1.1.0", fill=True, check_ids=None, poison=None):
    """`checks` are the statuses of the first configured checks, in order (check1, check2, ...). `check_ids` is the
    opspilot check list of the config the record is meant for (the one `sha` names); default: the committed
    config's list. With fill=True (the default) the rest of that list is added as not-applicable abstains, which
    change neither the verdict nor the score, so a record is complete for its config whatever its length.
    fill=False keeps exactly len(checks) checks, e.g. a record for an older, shorter config or one missing a check."""
    if arm == "baro_filter" and check_ids is not None:
        raise ValueError("check_ids is for opspilot records; the BARO filter has one check")
    ids = ["baro_agreement"] if arm == "baro_filter" else list(OPSPILOT_CHECKS if check_ids is None else check_ids)
    if arm == "baro_filter":
        checks = checks[:1]
    if len(checks) > len(ids):
        raise ValueError(f"{len(checks)} statuses for {len(ids)} configured checks {ids}")
    if fill and arm != "baro_filter":
        checks = tuple(checks) + ("abstain",) * (len(ids) - len(checks))
    cr = [{"check_id": cid, "status": st, "reason": "r", "evidence_ids_used": [], "missing_evidence": []}
          for cid, st in zip(ids, checks)]
    a = run.data["attempt"]
    if score is None and rv != "1.1.0":      # D9 (c): passes / applicable, 0.0 when none applies (1.2.0, 1.3.0)
        napp = sum(not (c["status"] == "abstain" and not c["missing_evidence"]) for c in cr)
        score = sum(c["status"] == "pass" for c in cr) / napp if napp else 0.0
    d = {"schema_version": rv, "case_id": run.data["case_id"], "arm": arm, "variant": variant,
         "diagnosis": {"run_id": run.data["run_id"], "attempt": a, "model_id": model_id or run.data["model_id"],
                       "previous_run_id": previous},
         "verdict": v, "score": sum(c["status"] == "pass" for c in cr) if score is None else score,
         "checks": cr, "missing_evidence": [],
         "router": {"action": action, "feedback": "try again" if action == "sent_back" else None},
         "versions": {"verifier_version": ver, "verifier_config_sha256": sha, "store_schema_version": "1.0.0",
                      "diagnosis_schema_version": schema or run.data["diagnosis_schema_version"]},
         "produced_at": "2026-01-01T00:00:00+00:00"}
    if poison is not None:                   # 1.3.0 only (verdict-record rule 11): {variant, overlay_sha256}
        d["poison"] = poison
    return Record(source or f"v-{arm}-{run.data['run_id']}.json", d)


def ranker(case="c1", services=("a", "b", "c"), scores=(0.9, 0.5, 0.5), ranker_name="baro", status="ok",
           variant=None, run_id=None, source=None):
    ranked = [{"service": s, "score": sc} for s, sc in zip(services, scores)] if status == "ok" else []
    d = {"schema_version": "1.0.0", "case_id": case, "run_id": run_id or f"rk-{case}-{ranker_name}-{variant}",
         "ranker": ranker_name, "variant": variant,
         "implementation": {"package": "p", "version": "0", "function": "f"},
         "ranked": ranked, "onset_ts": None, "status": status,
         "versions": {"ranker_version": "0", "config_sha256": HASH, "store_schema_version": "1.0.0"},
         "produced_at": "2026-01-01T00:00:00+00:00"}
    if status == "error":
        d["error_reason"] = "boom"
    return Record(source or f"{d['run_id']}.json", d)


def archive_config(directory, text: str) -> str:
    """Archive `text` as a verifier config under `directory` as <hash>.toml (the layout of PR #12);
    returns the hash. The hash is taken from a uniquely named scratch file, so config_hash()'s
    path-and-mtime cache cannot return a stale value."""
    import uuid
    directory.mkdir(parents=True, exist_ok=True)
    scratch = directory.parent / f"scratch-{uuid.uuid4().hex}.toml"
    scratch.write_text(text, encoding="utf-8")
    h = config_hash(scratch)
    (directory / f"{h}.toml").write_text(text, encoding="utf-8")
    scratch.unlink()
    return h


DEL = object()   # clone(): remove the key (None sets null)


def clone(rec: Record, **changes) -> Record:
    """Deep copy with dotted-path changes, e.g. clone(r, **{'diagnosis.run_id': 'x'}); DEL deletes, None sets null."""
    d = copy.deepcopy(rec.data)
    for path, val in changes.items():
        parts = path.split("__")
        t = d
        for p in parts[:-1]:
            t = t[p]
        if val is DEL:
            t.pop(parts[-1], None)
        else:
            t[parts[-1]] = val
    return Record(rec.source + "'", d)


def load_joinable() -> dict[str, Record]:
    return {p.name: Record(str(p), json.loads(p.read_text())) for p in sorted(JOINABLE.glob("*.json"))}
