"""Verifier CLI (owner Rohit).

    python -m opspilot.verifier baro --case re2-tt-004 --run path/to/agent_run.json
    python -m opspilot.verifier baro --case re2-tt-004 --diagnosis d.json --run-id ID --model-id M
    python -m opspilot.verifier baro --case re2-tt-004 --variant baro_onset     (task 3.3, ranking only)

One case per call, by design: multi-case BARO or verifier runs wait for the D4 sign-off and
Sonika's `load_reserved_case_ids()` on dev (rule V4). Dev cases only. Free: no API calls.

Writes, under data/baro/<config_sha256[:12]>/ (git-ignored):
  <case_id>.json                                   format-neutral ranking (plan §6)
  <case_id>.ranker_output.json                     Sonika's ranker_output v1.0.0
  <case_id>.verdict.<run_id>.a<attempt>.json       baro_filter verdict record (if a diagnosis is given)
  <case_id>.baro_onset.json, <case_id>.baro_onset.ranker_output.json   with --variant baro_onset
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .baro import (
    DEFAULT_OUT_ROOT,
    EVAL_CONFIG_PATH,
    load_baro_config,
    out_dir,
    run_baro,
    save_json,
    to_ranker_output,
)
from .baro_filter import baro_filter_record, record_from_agent_run


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def cmd_baro(a: argparse.Namespace) -> int:
    if (a.diagnosis is None) != (a.run_id is None) or (a.diagnosis is None) != (a.model_id is None):
        sys.exit("--diagnosis needs --run-id and --model-id (and they need --diagnosis)")
    if a.run and a.diagnosis:
        sys.exit("give --run or --diagnosis, not both")
    if a.variant and (a.run or a.diagnosis):
        sys.exit("--variant writes the ranking and ranker output only; the baro_filter arm uses the main ranking")
    cfg = load_baro_config(eval_config_path=Path(a.eval_config))
    ranking = run_baro(a.case, cfg=cfg, variant=a.variant)
    d = out_dir(cfg, Path(a.out_root))
    stem = a.case if a.variant is None else f"{a.case}.{a.variant}"
    p_rank = save_json(ranking, d / f"{stem}.json")
    p_out = save_json(to_ranker_output(ranking), d / f"{stem}.ranker_output.json")
    print(f"ranking: {p_rank}\nranker output: {p_out}")
    if a.variant is not None:
        o = ranking["onset"]
        print(f"onset ({o['status']}): {o['reason']}")
    top = next((s for s in ranking["service_ranking"]
                if s["service"] in ranking["valid_services"] and s["score"] is not None), None)
    print(f"status {ranking['status']}" + (f"; top-1 valid service {top['service']} "
                                           f"({top['best_column']}, {top['score']:.6g})" if top else ""))

    rec = None
    if a.run:
        run = _load(a.run)
        if run.get("case_id") != a.case:
            sys.exit(f"--run is for {run.get('case_id')!r}, not {a.case!r}")
        rec = record_from_agent_run(run, ranking, previous_run_id=a.previous_run_id, cfg=cfg)
    elif a.diagnosis:
        diag = _load(a.diagnosis)
        if a.attempt > 1 and not a.previous_run_id:
            sys.exit("--attempt > 1 needs --previous-run-id")
        rec = baro_filter_record(case_id=a.case, run_id=a.run_id, attempt=a.attempt, model_id=a.model_id,
                                 previous_run_id=a.previous_run_id if a.attempt > 1 else None,
                                 diagnosis_schema_version=diag["schema_version"], diagnosis=diag,
                                 ranking=ranking, cfg=cfg)
    if rec is not None:
        r = rec["diagnosis"]
        p = save_json(rec, d / f"{a.case}.verdict.{r['run_id']}.a{r['attempt']}.json")
        c = rec["checks"][0]
        print(f"verdict record: {p}\n  {rec['verdict']} ({c['status']}): {c['reason']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.verifier")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baro", help="BARO ranking + ranker output + BARO-agreement verdict, one dev case")
    b.add_argument("--case", required=True, help="one dev case_id (no lists: rule V4)")
    b.add_argument("--run", help="Adhi's agent run record (status submitted)")
    b.add_argument("--diagnosis", help="a bare diagnosis JSON (e.g. a hand-made fixture)")
    b.add_argument("--run-id")
    b.add_argument("--model-id")
    b.add_argument("--attempt", type=int, default=1)
    b.add_argument("--previous-run-id")
    b.add_argument("--out-root", default=str(DEFAULT_OUT_ROOT))
    b.add_argument("--variant", choices=["baro_onset"], default=None,
                   help="task 3.3: split at the shared detector's symptom onset instead of alert_ts (D9 (d))")
    b.add_argument("--eval-config", default=str(EVAL_CONFIG_PATH),
                   help="Sonika's configs/eval.toml, compared with [baro.valid_services] (D-7); "
                        "default: the committed configs/eval.toml")
    b.set_defaults(fn=cmd_baro)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
