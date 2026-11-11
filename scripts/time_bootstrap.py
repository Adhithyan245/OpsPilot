"""Time the full bootstrap on a synthetic run table the size of the Stage 1 sweep.

Not part of the test suite, and not a result. Everything here is invented to get the size right:
60 cases in about 41 groups, 4 agent models, every arm (agent alone, LLM judge by each of the 4 models,
OpsPilot, BARO filter, BARO, multi-source BARO, chance). The labels, answers, scores and verdicts are
random, the bootstrap settings, c* and the judge order are placeholders for timing only, and nothing
is read from configs/eval.toml, the store, the splits or the labels.

    python scripts/time_bootstrap.py                    # B = 10,000
    python scripts/time_bootstrap.py --resamples 500    # a quick look

Prints the time per model (that model's arms, with BARO, multi-source BARO and chance overlaid) and
the time for all models in one run.
"""
from __future__ import annotations

import argparse
import time

import numpy as np

from opspilot.eval import adapters as ad
from opspilot.eval.adapters import Answer
from opspilot.eval.bootstrap import bootstrap_metrics
from opspilot.eval.config import EvalConfig
from opspilot.eval.io import Label
from opspilot.eval.table import RunRow, RunTable

N_CASES, N_GROUPS_OF_2, N_GROUPS_OF_1 = 60, 19, 22      # 19 * 2 + 22 = 60 cases in 41 groups
N_MODELS, N_SERVICES_PER_CASE = 4, 12


def synthetic(seed: int):
    rng = np.random.default_rng(seed)
    cases = [f"t{i:03d}" for i in range(N_CASES)]
    sizes = [2] * N_GROUPS_OF_2 + [1] * N_GROUPS_OF_1
    group_of = [g for g, size in enumerate(sizes) for _ in range(size)]
    pool = [f"svc{k:02d}" for k in range(60)]
    labels, valid = {}, {}
    for c, g in zip(cases, group_of):
        service = f"svc{g:02d}"
        labels[c] = Label(c, "RE2", ["OB", "SS", "TT"][g % 3], service, f"f{g % 4}")
        others = [s for s in pool if s != service]
        valid[c] = frozenset([service] + list(rng.choice(others, N_SERVICES_PER_CASE - 1, replace=False)))

    models = [f"m{k}" for k in range(1, N_MODELS + 1)]
    judges = [f"j-{m}" for m in models]
    rows, answers = [], {}
    for m in models:
        for c in cases:
            lab, rid = labels[c], f"ar-{c}-{m}"
            submitted = rng.random() < 0.9
            conf = round(float(rng.random()), 2)
            if not submitted:
                rows.append(RunRow(c, m, 1, "agent_alone", None, None, rid, 1, "turn_limit", "abstain"))
                for arm in ("opspilot", "baro_filter"):
                    rows.append(RunRow(c, m, 1, arm, None, None, rid, 1, "turn_limit", "abstain"))
                for j in judges:
                    rows.append(RunRow(c, m, 1, "llm_judge", None, j, rid, 1, "turn_limit", "abstain"))
                continue
            wrong = sorted(valid[c] - {lab.root_cause_service})
            service = lab.root_cause_service if rng.random() < 0.6 else str(rng.choice(wrong))
            fault = lab.fault_type if rng.random() < 0.8 else "other"
            cands = [(service, fault)] + [(str(s), "other") for s in rng.choice(wrong, 2, replace=False)]
            answers[rid] = Answer(rid, service, fault, tuple(cands))
            rows.append(RunRow(c, m, 1, "agent_alone", None, None, rid, 1, "submitted", "accept", conf, conf))
            for arm, top in (("opspilot", 3), ("baro_filter", 1)):
                v = str(rng.choice(["accept", "reject", "not_sure"]))
                rows.append(RunRow(c, m, 1, arm, None, None, rid, 1, "submitted", v,
                                   float(rng.integers(0, top + 1)), conf, router_action="final"))
            for j in judges:
                v = str(rng.choice(["accept", "reject", "not_sure"]))
                rows.append(RunRow(c, m, 1, "llm_judge", None, j, rid, 1, "submitted", v,
                                   round(float(rng.random()), 2), conf))
    for ranker in ("baro", "baro_multisource"):
        for c in cases:
            if rng.random() < 0.05:
                rows.append(RunRow(c, "none", 1, ranker, None, None, f"rk-{ranker}-{c}", 1, "no_anomaly", "abstain"))
                continue
            scored = sorted(((s, round(float(rng.random()), 2)) for s in valid[c]), key=lambda t: (-t[1], t[0]))
            rows.append(RunRow(c, "none", 1, ranker, None, None, f"rk-{ranker}-{c}", 1, "ok", "none",
                               scored[0][1], ranked=tuple(scored), n_unscored=0))
    rows += ad.chance_rows(cases, valid, seed=0)
    return RunTable(rows), cases, answers, labels, valid, models, group_of


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--resamples", type=int, default=10_000, help="B (default: %(default)s)")
    ap.add_argument("--data-seed", type=int, default=0, help="seed of the synthetic data only")
    args = ap.parse_args()

    table, cases, answers, labels, valid, models, group_of = synthetic(args.data_seed)
    cfg = EvalConfig({
        "ranking": {"judge_order": "tier_first"},
        "coverage": {"target": 0.5},
        "bootstrap": {"n_resamples": args.resamples, "seed": 0, "percentile_interpolation": "linear",
                      "max_undefined_fraction": 1.0, "min_groups_for_cluster_ci": 1},
    }, "timing script (synthetic placeholders, not decisions)")

    print(f"synthetic sweep: {len(cases)} cases in {len(set(group_of))} groups, {len(models)} models, "
          f"{len(table)} run-table rows, B = {args.resamples}")
    per_model = {}
    for m in models:
        sub = RunTable(r for r in table if r.model_key in (m, "none"))
        t0 = time.perf_counter()
        res = bootstrap_metrics(sub, cases, answers, labels, valid, cfg, scope=m)
        per_model[m] = time.perf_counter() - t0
        print(f"  {m}: {per_model[m]:7.1f} s   ({len(res.estimates)} metrics)")
    print(f"  sum of per-model runs: {sum(per_model.values()):7.1f} s")
    t0 = time.perf_counter()
    res = bootstrap_metrics(table, cases, answers, labels, valid, cfg, scope="all models")
    print(f"  all models in one run: {time.perf_counter() - t0:7.1f} s   ({len(res.estimates)} metrics, "
          f"{res.n_groups} groups, group sizes {res.group_sizes})")


if __name__ == "__main__":
    main()
