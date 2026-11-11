"""A synthetic sweep folder in the real layout (docs/agent/README.md) for the Gate 1 report tests.
Placeholder IDs and values only; not data from any RCAEval case and not a result."""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from .eval_helpers import agent, judge

CASES = ["c1", "c2", "c3", "c4", "c5", "c6"]
# groups (dataset, system, service, fault): {c1, c2} cpu, {c3, c4} mem, {c5, c6} disk; service a everywhere
FAULTS = {"c1": "cpu", "c2": "cpu", "c3": "mem", "c4": "mem", "c5": "disk", "c6": "disk"}

# model -> case -> (status, root-cause service, confidence, run cost in USD); service 'a' is correct
SCENARIO = {
    "m1": {"c1": ("submitted", "a", .9, .10), "c2": ("submitted", "a", .7, .10), "c3": ("submitted", "b", .9, .10),
           "c4": ("submitted", "b", .5, .10), "c5": ("refusal", None, None, .05), "c6": ("submitted", "a", .6, .10)},
    "m2": {"c1": ("submitted", "a", .8, .02), "c2": ("submitted", "b", .85, .02), "c3": ("submitted", "a", .6, .02),
           "c4": ("submitted", "a", .7, .02), "c5": ("submitted", "a", .9, .02), "c6": ("submitted", "b", .3, .02)},
}
JUDGE_KEY = "j1"
JUDGE_COST, JUDGE_LATENCY = .01, 1.0


@dataclass
class Sweep:
    root: Path                 # the throwaway project root (has splits/)
    sweep: Path
    judge_dir: Path
    cases_csv: Path
    labels_csv: Path
    runs: dict                 # (model, case) -> the agent Record
    judges: dict               # (model, case) -> the judge Record


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _log(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def make_sweep(root: Path, scenario=SCENARIO, cases=CASES, judge_key=JUDGE_KEY, with_judge=True) -> Sweep:
    (root / "splits").mkdir(parents=True, exist_ok=True)
    cases_csv, labels_csv = root / "splits" / "dev_sweep.csv", root / "labels.csv"
    cases_csv.write_text("case_id\n" + "".join(f"{c}\n" for c in cases), encoding="utf-8")
    with open(labels_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["case_id", "dataset", "system", "root_cause_service", "fault_type"])
        for c in cases:
            w.writerow([c, "RE2", "OB", "a", FAULTS[c]])

    sweep = root / "sweep"
    _write(sweep / "manifest.json", {"kind": "agent_sweep", "n_cases": len(cases), "repeats": 1,
                                     "models": [{"key": m, "model_id": f"{m}-id"} for m in scenario]})
    _write(sweep / "summary.json", {"stopped": None, "status_counts": {}})
    runs, agent_log = {}, []
    for m, per_case in scenario.items():
        for c in cases:
            if c not in per_case:
                continue
            status, service, conf, cost = per_case[c]
            rec = agent(c, model_key=m, status=status, service=service or "a", conf=conf or 0.0, cost=cost,
                        latency=10.0, refusal_category="x" if status == "refusal" else None)
            runs[m, c] = rec
            _write(sweep / m / f"{c}.json", rec.data)
            for _ in range(2):                                             # two requests per run, half the cost each
                agent_log.append({"run_id": rec.data["run_id"], "case_id": c, "role": "agent", "model_key": m,
                                  "cost_usd": cost / 2, "price_missing": False, "latency_s": 2.0})
    _log(sweep / "cost_log.jsonl", agent_log)

    judge_dir, judges = sweep / "judge", {}
    if with_judge:
        judge_log = []
        for (m, c), rec in runs.items():
            if rec.data["status"] != "submitted":
                continue
            right = rec.data["diagnosis"]["root_cause"]["service"] == "a"
            jr = judge(rec, judge_key=judge_key, verdict="accept" if right else "reject",
                       conf=.8 if right else .3, cost=JUDGE_COST, latency=JUDGE_LATENCY)
            judges[m, c] = jr
            _write(judge_dir / judge_key / f"{rec.data['run_id']}.json", jr.data)
            judge_log.append({"run_id": jr.data["run_id"], "case_id": c, "role": "judge", "model_key": judge_key,
                              "cost_usd": JUDGE_COST, "price_missing": False, "latency_s": .5})
        _log(judge_dir / "cost_log.jsonl", judge_log)
    return Sweep(root, sweep, judge_dir, cases_csv, labels_csv, runs, judges)
