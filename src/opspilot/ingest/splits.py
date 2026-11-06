"""Grouped, stratified dev/test split and sealed label hand-off.

Groups  = (dataset, system, root-cause service, fault type). All repetitions of the same
          injected fault stay on the same side, so near-duplicate runs never straddle the split.
Strata  = (dataset, system, fault type). Within each stratum, groups are shuffled
          (seeded) and assigned greedily so each side gets close to its target share,
          while keeping the global dev share on target.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

import pandas as pd

from . import config
from .catalog import load_catalog

LABEL_COLS = ["case_id", "dataset", "system", "root_cause_service", "fault_type",
              "fault_label", "repetition", "raw_key", "root_cause_note"]


def label_frame() -> pd.DataFrame:
    import zipfile
    rows = []
    for c in load_catalog():
        note = ""
        if c.has("root_cause.txt"):
            with zipfile.ZipFile(c.zip_path) as zf:
                note = zf.read(c.prefix + "root_cause.txt").decode(errors="replace").strip()
        rows.append({"case_id": c.case_id, "dataset": c.dataset, "system": c.system,
                     "root_cause_service": c.root_cause_service, "fault_type": c.fault_type,
                     "fault_label": c.fault_label, "repetition": c.repetition,
                     "raw_key": c.raw_key, "root_cause_note": note})
    return pd.DataFrame(rows, columns=LABEL_COLS)


def assign_split(labels: pd.DataFrame, dev_frac: float, seed: int) -> pd.Series:
    rng = random.Random(seed)
    labels = labels.copy()
    labels["group"] = list(zip(labels.dataset, labels.system, labels.root_cause_service, labels.fault_type))
    sizes = labels.groupby("group").size().to_dict()
    strata = defaultdict(list)
    for g in sorted(sizes):
        strata[(g[0], g[1], g[3])].append(g)
    side: dict[tuple, str] = {}
    tot = {"dev": 0, "test": 0}
    for key in sorted(strata):
        groups = strata[key][:]
        rng.shuffle(groups)
        st = {"dev": 0, "test": 0}
        n_stratum = sum(sizes[g] for g in groups)
        for g in groups:
            n = sizes[g]
            # deficit of each side relative to its target, within stratum and globally
            def deficit(s):
                frac = dev_frac if s == "dev" else 1 - dev_frac
                done = sum(tot.values())
                return (frac * n_stratum - st[s]) + 0.25 * (frac * (done + n) - tot[s])
            choice = "dev" if deficit("dev") >= deficit("test") else "test"
            side[g] = choice
            st[choice] += n
            tot[choice] += n
    return labels["group"].map(side)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_splits(dev_frac: float = config.SPLIT_DEV_FRAC, seed: int = config.SPLIT_SEED,
                sweep_n: int = config.SWEEP_N) -> dict:
    labels = label_frame()
    labels["split"] = assign_split(labels, dev_frac, seed)
    for d in (config.SPLITS_DIR, config.LABELS_DIR, config.SEALED_DIR):
        d.mkdir(parents=True, exist_ok=True)

    public = ["case_id", "dataset", "system"]
    dev = labels[labels.split == "dev"].sort_values("case_id")
    test = labels[labels.split == "test"].sort_values("case_id")
    dev[public].to_csv(config.SPLITS_DIR / "dev.csv", index=False)
    test[public].to_csv(config.SPLITS_DIR / "test.csv", index=False)
    dev[LABEL_COLS].to_csv(config.LABELS_DIR / "dev_labels.csv", index=False)
    sealed = config.SEALED_DIR / "test_labels.csv"
    test[LABEL_COLS].to_csv(sealed, index=False)

    # Stratified ~60-case subset of dev for Adhi's Stage 1 frontier sweep.
    rng = random.Random(seed + 1)
    frac = min(1.0, sweep_n / len(dev))
    picks = []
    for _, g in dev.groupby(["dataset", "system", "fault_type"], sort=True):
        ids = sorted(g.case_id)
        rng.shuffle(ids)
        picks += ids[:max(1, round(len(ids) * frac))]
    rng.shuffle(picks)
    picks = picks[:sweep_n]
    rest = sorted(set(dev.case_id) - set(picks))
    rng.shuffle(rest)
    picks = sorted(picks + rest[:max(0, sweep_n - len(picks))])
    dev[dev.case_id.isin(picks)][public].to_csv(config.SPLITS_DIR / "dev_sweep60.csv", index=False)

    strata = (labels.groupby(["dataset", "system", "fault_type", "split"]).size()
              .unstack(fill_value=0).reset_index())
    leak = set(map(tuple, dev[["dataset", "system", "root_cause_service", "fault_type"]].values)) & \
        set(map(tuple, test[["dataset", "system", "root_cause_service", "fault_type"]].values))
    manifest = {
        "seed": seed, "dev_frac_target": dev_frac,
        "group_key": ["dataset", "system", "root_cause_service", "fault_type"],
        "strata_key": ["dataset", "system", "fault_type"],
        "n_cases": len(labels), "n_dev": len(dev), "n_test": len(test),
        "n_dev_sweep": len(picks),
        "group_leakage_between_dev_and_test": len(leak),
        "sealed_test_labels_sha256": _sha256(sealed),
        "by_stratum": strata.to_dict(orient="records"),
        "by_system": labels.groupby(["dataset", "system", "split"]).size().unstack(fill_value=0)
                           .reset_index().to_dict(orient="records"),
    }
    (config.SPLITS_DIR / "split_manifest.json").write_text(json.dumps(manifest, indent=2))
    (config.SEALED_DIR / "README.txt").write_text(
        "SEALED TEST LABELS - FOR SONIKA ONLY\n\n"
        "1. Pavani sends test_labels.csv to Sonika privately (not via the shared repo/drive).\n"
        "2. Sonika checks: shasum -a 256 test_labels.csv matches\n"
        f"   splits/split_manifest.json -> sealed_test_labels_sha256 = {manifest['sealed_test_labels_sha256']}\n"
        "3. Pavani then deletes this folder. Nobody else opens it. Tuning uses dev only.\n")
    return manifest
