"""The main-study driver (harness audit row 14): a thin layer over what `gate1_report` already assembles.

    python scripts/main_study.py --sweep data/runs/<sweep_id> --out <folder> \\
        [--judge-dir DIR] [--sweep-verdicts DIR ...] [--retry-runs DIR --retry-cost-log FILE ...] [--ranker-dir DIR] \\
        [--n-resamples B] [--cases ...] [--labels ...]

It reuses the Gate 1 loaders (`load_sweep_inputs`), the run table (`build_sweep`), the cluster bootstrap
(`bootstrap_metrics`, `bootstrap_costs`), the risk-coverage curves (`risk_coverage`) and the file-hash provenance
(`render.provenance`). It adds one thing: a per-(model, arm, variant) summary of the primary analysis (attempt 1,
repeat 1; metrics.md §1) and the paired differences of each OpsPilot series against the LLM judge(s) and the
BARO-agreement filter, on the same bootstrap resamples.

Per (model, arm, variant, judge): AC@1 and AC@1-strict (agent alone; AC@1 of the rankers), coverage, selective
precision (`accepted_precision` for the verdict arms and the judge; `cond_ac1`, the precision over submitted
diagnoses, for agent alone), matched precision at c* with its realised coverage, and time per case, each with a
95% cluster-bootstrap interval (and the case-level sensitivity interval beside it). The coverage-precision curve
points go to a CSV.

Written into `--out`: main_study_report.md, main_study_report.json, main_study_arms.csv,
main_study_differences.csv, main_study_curves.csv.

**Several verdict folders.** `--sweep-verdicts` can be repeated (the main-arm records, the full-system records, ...).
The records of all folders are read together and grouped by their own (arm, variant), so the coverage checks apply
across them. A repeated (arm, variant, case, model, attempt) in two folders is refused (counts only). Provenance
lists each folder's hash. One `--sweep-verdicts` works exactly as before.

**Retry input.** The main-arm driver (`opspilot.router.main_arm`, docs/verifier/MAIN_ARM.md) leaves attempt 1 in the
sweep (`<sweep>/<model>/<case>.json`) and attempts 2+ in `<out>/runs/<case>/<run_id>.json`, with its own
`<out>/cost_log.jsonl`. `--retry-runs <out>/runs --retry-cost-log <out>/cost_log.jsonl` (a pair per driver output;
repeatable) loads them so the chain rules (R3) find every attempt, and adds a `retry_chains` section with the time
per case summed over each chain. `abandoned/` is never read, and an input inside it, a folder holding it, or a chain
linking into it is refused. Without a retry input nothing changes: the primary analysis is attempt 1 only.

**Retry-loop analysis (audit row 4; `retry_analysis`).** With a retry input the report also carries a `retry_loop`
section, separate from and never mixed into the attempt-1 headline (metrics.md §1): for the OpsPilot main arm
(variant null, repeat 1) the row of record per case is the chain's last verdict record, `router.action = "final"`
(metrics.md §10 notes, §9 R3 (d)): the attempt the router accepted, or the last attempt if every one was sent back or
the budget ran out. If the last retry did not submit (R3 (c)(ii)) the row of record is the `abstain` row carrying the
agent's status: no final diagnosis, AC@1 0, not covered, still in N. Reported per model: AC@1 and AC@1-strict of the
final diagnosis, coverage and selective precision of the final verdicts (cluster-bootstrap CIs), cases retried and the
chain-length distribution, time per case summed over the chain, and the paired change from attempt 1 to the final
attempt (corrected, lost, and the differences, on the same resamples). Without a retry input the section says
"not run".

**Dev data by default; `--final-test` is the held-out analysis.** Without the flag nothing changes: dev cases, dev
labels, `final_test` False. With `--final-test` the test labels come only through
`opspilot.eval.sealed.load_sealed_test_labels` (M2 freeze check, run-once ledger, hash check; `load_sealed_inputs`),
the returned keys are the case list, and `--cases` / `--labels` are not read. A second held-out run is refused unless
`--sealed-reread-reason "<why>"` is given (recorded in the ledger). The report then says it is a held-out analysis and
states the labels' SHA-256 and the ledger entry (which read it was, its time, harness commit and reason). The loader
writes the label-free read marker `docs/eval/sealed_read.json` on the first read: commit it. The read is recorded as
soon as the labels are loaded, and that is the last step before the analysis. Before it, in this order: (1)
`opspilot.agent.guards.open_held_out()` (the M2 freeze check, then the test case IDs only, never labels) gives the
ticket; (2) the sweep, every verdict folder, rankers, retry runs, cost logs, the store lookup and all input checks
are loaded and validated; (3) the records' case set (agent and judge records) must equal the ticket's case IDs, no
verdict or ranker record may be for another case, and every input must be a held-out input under the ticket's
freeze record: the sweep manifest's `held_out.freeze_record_sha256`, and for each verdict, ranker and retry folder
the `held_out_manifest.json` (verifier producers) or `driver_manifest.json` `held_out` block (main-arm driver) of
the folder or of one of its two parents (messages give counts and folder numbers, never case IDs); (4) with
`--final-test`, any failed input check refuses (exit 2, nothing written). So a setup mistake, a failing run or the
wrong inputs never use the read. After the read the ledger entry (returned by the loader) must carry the ticket's
freeze record hash and the manifest's labels hash, and the labels' keys must equal the ticket's case IDs. The case
list is then sorted, so the bootstrap does not depend on the label file's row order.

**Verifier provenance.** The report's provenance lists each (arm, variant)'s verifier version and config hash
(`config_hashes_per_arm_variant`, from the run table's `verifier_provenance`, #90), in dev and held-out runs alike.

**Success criteria (audit row 12).** `success.evaluate_success` applies gate1_rules.md section 5 (D16 (3), (4), (6)) to
the bootstrap results: one verdict per criterion (met / not met / not computable / not run), never a single pass/fail.
Without `--poison-runs` the poisoning criterion reads "not run"; with them it is decided on the pooled point estimate
of the main-study model (`stage34`).

**Tasks 3.3, 3.4, 4.2 and 4.1 (`stage34.py`).** Four optional inputs, each its own report section, never mixed into the
headline: `--baro-onset DIR` (BARO-onset minus main BARO, AC@1 and AC@3, paired CIs), `--hidden-fault DIR` (per
condition: the main arm's accept rate with the type hidden, and the share of those accepts that are wrong),
`--poison-runs ROOT --poison-decoys ROOT` (false-accept rate per payload family and pooled, and the paired rise
against the clean runs), `--path-sanity DIR` (3.4: the pass rate of check 4's path judgement on wrong services). With
`--final-test`: these are loaded before the sealed read, each folder must carry the ticket's freeze record hash and
cover held-out cases only, and the 4.1 decoys are read through `sealed.load_sealed_poison_decoys` (a recorded read
with a reason, after the input checks and before the labels). Each is loaded and validated label-free (`stage34.load_stage34_inputs`) before anything
label-dependent; without one, its section reads "not run". Layouts and open points: docs/eval/stage34_readers.md.

**Reserved cases (D6, D12).** They count normally in every number, as in the Gate 1 report. Only aggregates are
written: the number of reserved cases in the case list, never their IDs, and the provenance hashes fold the
files of reserved cases into one entry (`render.file_hashes`).

Exit code 0: written and the input checks pass; 1: written, but an input check failed; 2: refused or unusable
input (nothing written).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from .bootstrap import (BootstrapResult, Estimate, MetricKey, _bootstrap, _ratio, bootstrap_costs, bootstrap_metrics,
                        percentile_interval)
from .correctness import row_credit
from .config import EVAL_CONFIG, EvalConfig
from .curves import risk_coverage
from .errors import ChainError, ConfigError, CostError, HarnessError, JoinError
from .gate1.inputs import ReservedInfo, SweepInputs, SweepLayoutError, check_output_dir, load_reserved, load_sweep_inputs
from .gate1.render import dumps_json, provenance
from .gate1.validity import AGENT_TOML, Check, build_sweep, run_validity
from .cost import arm_costs, chain_time_per_case
from . import stage34
from .guards import PROJECT_ROOT, SealedPaths
from .io import DEV_LABELS
from .services import valid_services_by_case
from .success import evaluate_success
from .table import RunTable

REPORT_SCHEMA = "main_study_report.v1"
DEFAULT_CASES = PROJECT_ROOT / "splits" / "dev_sweep60.csv"
OUT_FILES = ("main_study_report.md", "main_study_report.json", "main_study_arms.csv",
             "main_study_differences.csv", "main_study_curves.csv")

# (column, harness metric name). Each is read from the bootstrap result when the series has it.
ARM_METRICS = (
    ("ac1", "ac1"),
    ("ac1_strict", "ac1_strict"),
    ("coverage", "coverage"),
    ("selective_precision", "accepted_precision"),
    ("precision_over_submitted", "cond_ac1"),
    ("matched_precision_c_star", "matched_precision_c_star"),
    ("matched_coverage_c_star", "matched_coverage_c_star"),
    ("time_per_case_s", "latency_per_case"),
)
# the quantities compared in the paired differences (OpsPilot series minus the reference series)
DIFF_METRICS = (("coverage", "coverage"), ("selective_precision", "accepted_precision"),
                ("matched_precision_c_star", "matched_precision_c_star"),
                ("matched_precision_c_ops", "matched_precision_c_ops"))
# Gate 1 only: the Gate 1 sign-off, the billing placeholder and the pilot size say nothing about the main study.
GATE1_ONLY_CHECKS = frozenset({"sign_off", "billing", "pilot_size"})


# ---------------------------------------------------------------------------------------------- hooks

@dataclass(frozen=True)
class SealedInputs:
    """What the held-out run gets from the sealed loader: the labels, the case list (the labels' keys, in the
    loader's order) and the record of this read. No label content is ever written into a report."""
    labels: dict
    cases: tuple[str, ...]
    labels_sha256: str
    read_number: int                 # which read this was: 1 = the first
    ledger_entry: dict               # the ledger entry of this read (label-free)


def load_sealed_inputs(*, reread_reason: str | None = None, loader_args: dict | None = None) -> SealedInputs:
    """Audit row 13: the held-out labels, only through `sealed.load_sealed_test_labels` (freeze check, run-once
    ledger, hash check). `reread_reason` is passed as `allow_reread_reason`; without it a second read is refused.
    `loader_args` (root, labels_path, manifest_path, dev_labels_path, ledger_path, commit; decoys_dir goes to the
    decoy loader) is for tests with fake files; the default is the real checkout."""
    from . import sealed as _sealed
    args = dict(loader_args or {})
    args.pop("decoys_dir", None)                   # for load_sealed_poison_decoys only (tests with a fake decoy folder)
    labels = _sealed.load_sealed_test_labels(final_test=True, allow_reread_reason=reread_reason, **args)
    entry = labels.ledger_entry                    # taken by the loader under its lock: no second look at the ledger
    manifest_path = Path(args["manifest_path"]) if args.get("manifest_path") is not None \
        else Path(args.get("root", PROJECT_ROOT)) / _sealed.MANIFEST_REL
    want = json.loads(manifest_path.read_text(encoding="utf-8")).get("sealed_test_labels_sha256")
    if not isinstance(entry.get("labels_sha256"), str) or entry["labels_sha256"] != want:
        raise HarnessError(f"the ledger entry of this read has labels_sha256 {entry.get('labels_sha256')!r}, not the "
                           f"manifest's sealed_test_labels_sha256; refusing (read {labels.read_number} is recorded).")
    return SealedInputs(labels, tuple(sorted(labels)), entry["labels_sha256"], labels.read_number, dict(entry))


# ---------------------------------------------------------------------------------------------- held-out inputs

FOLDER_MANIFESTS = ("held_out_manifest.json", "driver_manifest.json")
# the reason recorded in the ledger for the held-out 4.1 decoy read (opspilot.eval.sealed.load_sealed_poison_decoys)
POISON_DECOY_REASON = "4.1 poisoning analysis in the held-out main-study run (false accepts against the decoys)"


def _paths(x) -> list:
    return [] if x is None else list(x) if isinstance(x, (list, tuple)) else [x]


def _folder_freeze_hash(folder) -> str | None:
    """The freeze record hash a held-out producer's folder was run under: the nearest `held_out_manifest.json`
    (verifier producers: `freeze_record_sha256`) or `driver_manifest.json` (main-arm driver: `held_out.freeze_record_sha256`)
    in the folder or its two parents (`<out>/verdicts/<model>`, `<out>/records`, `<out>/runs`, `<out>/rankers/ranker_output`).
    None if there is none, or it names no freeze record (a dev folder)."""
    d = Path(folder).resolve()
    for cand in (d, d.parent, d.parent.parent):
        for name in FOLDER_MANIFESTS:
            f = cand / name
            if f.is_file():
                try:
                    m = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as e:
                    raise HarnessError(f"{f}: unreadable held-out manifest ({e}); refusing.") from e
                ho = m.get("held_out") if name == "driver_manifest.json" and isinstance(m, dict) else m
                h = ho.get("freeze_record_sha256") if isinstance(ho, dict) else None
                return h if isinstance(h, str) else None
    return None


def main_judge_checks(inputs: SweepInputs, built, config: EvalConfig, checks, *, final_test: bool) -> list[Check]:
    """The main study's judge check (the judge is a Must arm), on top of the Gate 1 checks (`gate1/validity.py` is
    unchanged, so the Gate 1 report is too). Fail: the main judge (`[main_study] judge_model_key`) has no records
    while other judges do (its folder is absent), or, held-out, there are no judge records at all. With no judge
    records at all on dev, nothing is added (Gate 1's 'judge_pass' info row stands). Pass: the judge was included
    in the run table, so every submitted attempt-1 diagnosis has a run by each judge. An existing 'judge_complete'
    fail row from `build_sweep` is kept as it is, not duplicated. Judge keys only in the messages, never case IDs."""
    if any(c.id == "judge_complete" for c in checks):
        return []
    main = config.main_judge_model_key()
    if not inputs.judge_records:
        if not final_test:
            return []
        return [Check("judge_complete", "Judge pass complete", "fail",
                      "No judge records at all: the LLM judge is a Must arm of the held-out analysis, so a held-out "
                      "run needs the judge pass.", ("judge",))]
    if not any(r.data.get("judge_model_key") == main for r in inputs.judge_records):
        return [Check("judge_complete", "Judge pass complete", "fail",
                      f"The main judge {main!r} ([main_study] judge_model_key) has no judge records (judge folders "
                      f"present: {', '.join(inputs.judge_keys) or 'none'}).", ("judge",))]
    if built.judge_included:
        return [Check("judge_complete", "Judge pass complete", "pass",
                      "every submitted attempt-1 diagnosis has a run by each of "
                      f"{', '.join(sorted({r.data.get('judge_model_key') for r in inputs.judge_records}))}.",
                      ("judge",))]
    return []


def check_held_out_inputs(inputs: SweepInputs, ticket, *, sweep_verdicts=None, ranker_dir=None, retry_runs=None) -> None:
    """Before the sealed read: every input is the held-out run under `ticket` (from `open_held_out`). The case set of
    the agent and judge records together equals the ticket's case IDs (so no judge record is for a case outside it;
    a case with no submitted diagnosis has no judge record, so the judge's own case set may be smaller, and an
    incomplete judge pass is the 'judge_complete' check); verdict and ranker records are for ticket cases only;
    the sweep manifest and every verdict, ranker and retry folder carry the ticket's freeze record hash. Counts and
    folder numbers only in the messages, never case IDs. Raises HarnessError."""
    want = set(ticket.case_ids)
    got = set(inputs.cases)
    if got != want:
        raise JoinError(f"held-out inputs refused before the sealed read: the sweep records cover {len(got)} cases, the "
                        f"held-out case list {len(want)}; {len(want - got)} missing from the records, "
                        f"{len(got - want)} not in the held-out list.")
    for what, recs in (("verdict", inputs.verdict_records), ("ranker", inputs.ranker_records)):
        stray = {r.data.get("case_id") for r in recs} - want
        if stray:
            raise JoinError(f"held-out inputs refused before the sealed read: {len(stray)} case(s) of the {what} records "
                            "are not in the held-out case list.")
    ho = (inputs.manifest or {}).get("held_out")
    if not isinstance(ho, dict):
        raise HarnessError("held-out inputs refused before the sealed read: the sweep manifest has no 'held_out' block "
                           "(a dev sweep); a held-out analysis uses the agent's held-out sweep only.")
    if ho.get("freeze_record_sha256") != ticket.freeze_record_sha256:
        raise HarnessError("held-out inputs refused before the sealed read: the sweep ran under another M2 freeze "
                           "record than the one in force.")
    for what, folders in (("--sweep-verdicts", sweep_verdicts), ("--ranker-dir", ranker_dir), ("--retry-runs", retry_runs)):
        for i, f in enumerate(_paths(folders), 1):
            h = _folder_freeze_hash(f)
            if h is None:
                raise HarnessError(f"held-out inputs refused before the sealed read: {what} #{i} is not a held-out "
                                   f"folder (no {' / '.join(FOLDER_MANIFESTS)} naming a freeze record in it or its "
                                   "two parents).")
            if h != ticket.freeze_record_sha256:
                raise HarnessError(f"held-out inputs refused before the sealed read: {what} #{i} was produced under "
                                   "another M2 freeze record than the one in force.")


def config_hashes_per_arm_variant(table: RunTable) -> list[dict]:
    """Audit row 5: the verifier version and config hash of every (arm, variant) verifier group in the run table
    (`RunTable.verifier_provenance`, #90), sorted. Empty when the table has no verifier rows. One version and one
    hash per group, else MixedVersionError."""
    prov = table.verifier_provenance()
    return [{"arm": arm, "variant": variant, "verifier_version": v["verifier_version"],
             "verifier_config_sha256": v["verifier_config_sha256"]}
            for (arm, variant), v in sorted(prov.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))]


# ---------------------------------------------------------------------------------------------- results

@dataclass(frozen=True)
class SeriesKey:
    model_key: str
    arm: str
    variant: str | None
    judge_model_key: str | None

    def sort_key(self):
        return (self.model_key, self.arm, self.variant or "", self.judge_model_key or "")


def _est(e: Estimate | None, why: str | None = None) -> dict:
    if e is None:
        return {"point": None, "ci_lo": None, "ci_hi": None, "case_lo": None, "case_hi": None,
                "n_undefined": None, "note": why or "not computed for this series"}
    return {"point": e.point,
            "ci_lo": None if e.cluster is None else e.cluster.lo, "ci_hi": None if e.cluster is None else e.cluster.hi,
            "case_lo": None if e.case_level is None else e.case_level.lo,
            "case_hi": None if e.case_level is None else e.case_level.hi,
            "n_undefined": None if e.cluster is None else e.cluster.n_undefined, "note": e.note}


def _key(k: SeriesKey, metric: str) -> MetricKey:
    return MetricKey(k.model_key, k.arm, k.variant, k.judge_model_key, metric)


def series_keys(table) -> list[SeriesKey]:
    """Every (model, arm, variant, judge) series of the primary analysis (attempt 1, repeat 1)."""
    return sorted({SeriesKey(r.model_key, r.arm, r.variant, r.judge_model_key) for r in table.primary()},
                  key=SeriesKey.sort_key)


def arm_summaries(keys, boot: BootstrapResult, cost_boot: BootstrapResult | None, cost_reason: str | None) -> list[dict]:
    rows = []
    for k in keys:
        metrics = {}
        for col, name in ARM_METRICS:
            if name == "latency_per_case":
                est = None if cost_boot is None else cost_boot.estimates.get(_key(k, name))
                why = cost_reason or ("time not recorded for this arm" if cost_boot is not None else None)
            else:
                est, why = boot.estimates.get(_key(k, name)), None
            metrics[col] = _est(est, why)
        rows.append({"model_key": k.model_key, "arm": k.arm, "variant": k.variant,
                     "judge_model_key": k.judge_model_key, "metrics": metrics})
    return rows


def paired_differences(keys, boot: BootstrapResult) -> list[dict]:
    """OpsPilot (every variant) minus each judge and minus the BARO-agreement filter, per model, on the same
    resamples (the interval is that of the per-resample differences)."""
    out = []
    for o in (k for k in keys if k.arm == "opspilot"):
        refs = [k for k in keys if k.model_key == o.model_key
                and (k.arm == "llm_judge" or (k.arm == "baro_filter" and k.variant is None))]
        for r in refs:
            diffs = {}
            for col, name in DIFF_METRICS:
                a, b = _key(o, name), _key(r, name)
                if a not in boot.estimates or b not in boot.estimates:
                    diffs[col] = _est(None, "metric not computed for one of the two series")
                else:
                    diffs[col] = _est(boot.difference(a, b))
            out.append({"model_key": o.model_key, "opspilot_variant": o.variant, "reference_arm": r.arm,
                        "reference_variant": r.variant, "reference_judge_model_key": r.judge_model_key,
                        "difference": "opspilot minus reference", "metrics": diffs})
    return out


def curve_rows(comparisons) -> list[dict]:
    """The coverage-precision points of every arm's curve (original sample), each series once."""
    seen, rows = set(), []
    for cmp_ in comparisons:
        for a in cmp_.arms:
            sk = SeriesKey(a.model_key, a.arm, a.variant, a.judge_model_key)
            if a.curve is None or sk in seen:
                continue
            seen.add(sk)
            for i, p in enumerate(a.curve.points, 1):
                rows.append({"model_key": a.model_key, "arm": a.arm, "variant": a.variant,
                             "judge_model_key": a.judge_model_key, "point": i, "coverage": p.coverage,
                             "precision": p.precision, "n_accepted": p.n_accepted, "n_correct": p.n_correct})
    return sorted(rows, key=lambda r: (r["model_key"], r["arm"], r["variant"] or "", r["judge_model_key"] or "", r["point"]))


def retry_chain_summary(ri, inputs: SweepInputs, cases) -> list[dict]:
    """Per model, the main OpsPilot arm's retry chains and the time per case summed over each chain (#90's
    `chain_time_per_case`, attempts = the chain's length). Counts and times only; the retry-loop metrics themselves
    are `retry_analysis`. None where a latency or an attempt is missing (never 0)."""
    n_retry_runs = Counter(r.data.get("model_key") for r in inputs.retry_records)
    out = []
    for m in inputs.model_keys:
        length = chain_lengths(ri.table, m, cases)
        out.append({"model_key": m, "arm": "opspilot", "variant": None, "n_cases": len(cases),
                    "n_retry_runs_loaded": n_retry_runs.get(m, 0),
                    "n_cases_retried": sum(v > 1 for v in length.values()),
                    "time_per_case_attempt_1_s": chain_time_per_case(ri.runs, cases, m, attempts=1),
                    "time_per_case_chain_s": chain_time_per_case(ri.runs, cases, m, attempts=length)})
    return out


RETRY_TITLE = "Retry loop (separate analysis; not the headline)"
# (column, harness metric name, arm); the four quantities compared between attempt 1 and the final attempt
RETRY_METRICS = (("ac1", "ac1", "agent_alone"), ("ac1_strict", "ac1_strict", "agent_alone"),
                 ("coverage", "coverage", "opspilot"), ("selective_precision", "accepted_precision", "opspilot"))


def chain_lengths(table, model_key: str, cases) -> dict[str, int]:
    """Attempts per case in the main OpsPilot arm's chain (repeat 1): the highest attempt with a verdict row, the
    abstain row of a retry that did not submit included (R3 (c)(ii)); 1 where there is no retry."""
    length = {c: 1 for c in cases}
    for row in table.rows(model_key=model_key, arm="opspilot", variant=None, repeat=1):
        length[row.case_id] = max(length.get(row.case_id, 1), row.attempt)
    return length


def _paired(final: BootstrapResult, kf: MetricKey, first: BootstrapResult, k1: MetricKey) -> Estimate:
    """Final minus attempt 1 on the same resamples (both bootstraps use one seed, case list and grouping)."""
    ef, e1 = final.estimates[kf], first.estimates[k1]
    point = None if ef.point is None or e1.point is None else ef.point - e1.point
    if kf not in final.samples or k1 not in first.samples:
        return Estimate(point, None, None, "no resamples (too few groups)")
    (cf, nf), (c1, n1) = final.samples[kf], first.samples[k1]
    cluster, note = percentile_interval(cf - c1, final.settings)
    case, note2 = percentile_interval(nf - n1, final.settings)
    return Estimate(point, cluster, case, note or note2)


def retry_analysis(ri, inputs: SweepInputs, cases, valid, config: EvalConfig, attempt1: BootstrapResult) -> dict:
    """Audit row 4: the retry-loop (final attempt) analysis of the main OpsPilot arm, separate from the primary
    attempt-1 analysis (module docstring; metrics.md §1, §9 R3, §10 notes). `attempt1` is the primary bootstrap of
    the same cases, so the attempt-1 numbers and the paired changes use its resamples. Without a retry input:
    {"status": "not run"}. A chain whose last record is not `final` is a ChainError (R3 should have caught it)."""
    if not inputs.retry_records:
        return {"title": RETRY_TITLE, "status": "not run", "models": [],
                "reason": "no retry input (--retry-runs with --retry-cost-log)"}
    cases, labels, models = list(cases), inputs.labels, []
    for m in inputs.model_keys:
        last = {}
        for r in ri.table.rows(model_key=m, arm="opspilot", variant=None, repeat=1):
            if r.case_id not in last or r.attempt > last[r.case_id].attempt:
                last[r.case_id] = r
        if not last:
            continue                                   # no main-arm verdicts for this model: nothing to analyse
        agent = {(r.case_id, r.attempt): r for r in ri.table.rows(model_key=m, arm="agent_alone", repeat=1)}
        final_rows, first_credit, final_credit = [], [], []
        for c in cases:
            v = last[c]
            if v.attempt > 1 and v.router_action != "final":
                raise ChainError(f"retry analysis: the last record of a chain (model {m!r}, attempt {v.attempt}) is "
                                 f"{v.router_action!r}, not 'final'.")
            a1, af = agent.get((c, 1)), agent.get((c, v.attempt))
            if a1 is None or af is None:
                raise JoinError(f"retry analysis: no agent run row for attempt {1 if a1 is None else v.attempt} "
                                f"of a chain (model {m!r}).")
            first_credit.append(row_credit(a1, ri.answers, labels, valid)[0].ac1)
            final_credit.append(row_credit(af, ri.answers, labels, valid)[0].ac1)
            # re-keyed as attempt 1 of a table of final rows, so the one set of metric definitions scores it
            final_rows += [replace(af, attempt=1), replace(v, attempt=1)]
        final_boot = bootstrap_metrics(RunTable(final_rows), cases, ri.answers, labels, valid, config,
                                       scope="retry loop, final attempt")
        first, fin = np.array(first_credit) == 1, np.array(final_credit) == 1
        corrected, lost = ~first & fin, first & ~fin

        def counts(W):
            nb = W.sum(axis=1)
            return {MetricKey(m, "opspilot", None, None, k): _ratio(W @ x.astype(float), nb)
                    for k, x in (("corrected_share", corrected), ("lost_share", lost))}
        moves = _bootstrap("retry loop, attempt 1 to final", cases, labels, config.bootstrap_settings(), counts)

        length = chain_lengths(ri.table, m, cases)
        ends = [last[c] for c in cases if length[c] > 1]
        key = lambda col, name, arm, res: res.estimates[MetricKey(m, arm, None, None, name)]    # noqa: E731
        models.append({
            "model_key": m, "arm": "opspilot", "variant": None, "n_cases": len(cases),
            "n_cases_retried": len(ends),
            "chain_length_distribution": {str(k): v for k, v in sorted(Counter(length.values()).items())},
            "n_chains_ending_not_accepted": sum(v.decision != "accept" for v in ends),
            "n_chains_ending_unsubmitted": sum(v.decision == "abstain" for v in ends),
            "time_per_case_attempt_1_s": chain_time_per_case(ri.runs, cases, m, attempts=1),
            "time_per_case_chain_s": chain_time_per_case(ri.runs, cases, m, attempts=length),
            "attempt_1": {col: _est(key(col, name, arm, attempt1)) for col, name, arm in RETRY_METRICS},
            "final": {col: _est(key(col, name, arm, final_boot)) for col, name, arm in RETRY_METRICS},
            "change": {**{col: _est(_paired(final_boot, MetricKey(m, arm, None, None, name), attempt1,
                                            MetricKey(m, arm, None, None, name))) for col, name, arm in RETRY_METRICS},
                       "corrected_share": _est(moves.estimates[MetricKey(m, "opspilot", None, None, "corrected_share")]),
                       "lost_share": _est(moves.estimates[MetricKey(m, "opspilot", None, None, "lost_share")])},
            "moves": {"n_wrong_at_attempt_1": int((~first).sum()), "n_right_at_attempt_1": int(first.sum()),
                      "n_corrected": int(corrected.sum()), "n_lost": int(lost.sum()),
                      "n_still_wrong": int((~first & ~fin).sum()), "n_still_right": int((first & fin).sum())},
        })
    return {"title": RETRY_TITLE, "status": "run", "models": models,
            "bootstrap": {"n_resamples": attempt1.settings.n_resamples, "seed": attempt1.settings.seed},
            "note": ("Separate analysis of the full retry loop; the headline numbers above are attempt 1 only. Final "
                     "attempt = the chain's last verdict record (router.action 'final', metrics.md section 10 notes). "
                     "A chain whose last retry did not submit counts as no diagnosis (AC@1 0, not covered, still in N). "
                     "Time per case is a point value, summed over every attempt of the chain.")}


def with_resamples(config: EvalConfig, n_resamples: int | None) -> EvalConfig:
    """The config with B replaced (a smoke-test run). Everything else, the seed included, is the signed-off value."""
    if n_resamples is None:
        return config
    if isinstance(n_resamples, bool) or not isinstance(n_resamples, int) or n_resamples < 1:
        raise ConfigError(f"--n-resamples must be an integer >= 1, got {n_resamples!r}.")
    data = {**config.data, "bootstrap": {**config.data.get("bootstrap", {}), "n_resamples": n_resamples}}
    return EvalConfig(data, config.source)


# ---------------------------------------------------------------------------------------------- the driver

def run_main_study(*, sweep, out, cases_file=DEFAULT_CASES, labels_file=DEV_LABELS, config_path=EVAL_CONFIG,
                   judge_dir=None, cost_log=None, judge_cost_log=None, ranker_dir=None, sweep_verdicts=None,
                   retry_runs=None, retry_cost_log=None, n_resamples=None, store=None, con=None, agent_toml=AGENT_TOML, reserved_file=None,
                   sealed: SealedPaths | None = None, commit: str | None = None, now: str | None = None,
                   config_archive_dir=None, final_test: bool = False, sealed_reread_reason: str | None = None,
                   sealed_loader_args: dict | None = None, baro_onset_dir=None, hidden_fault_dir=None,
                   path_sanity_dir=None, poison_runs=None, poison_decoys=None, poison_tool_calls=None) -> int:
    if final_test is not True and final_test is not False:
        raise ConfigError(f"final_test must be the boolean True or False, got {final_test!r}.")
    if sealed_reread_reason is not None and not final_test:
        raise ConfigError("--sealed-reread-reason only goes with --final-test.")
    if sealed_loader_args and not final_test:
        raise ConfigError("sealed_loader_args only goes with final_test=True.")
    out_dir = check_output_dir(out, sealed)      # first: a refused output folder must not use up the sealed read
    ticket = None
    if final_test:
        # The M2 freeze check, then the test case IDs only (never labels), before any input is read.
        from opspilot.agent.guards import SplitGuardError, open_held_out
        try:
            ticket = open_held_out(root=(sealed_loader_args or {}).get("root"))
        except SplitGuardError as e:
            raise HarnessError(f"held-out analysis refused: {e}") from e
    base_config = EvalConfig.load(config_path)
    config = with_resamples(base_config, n_resamples)
    # Held-out: everything that does not need the sealed labels is loaded and validated first (labels pending: the
    # case list is that of the records), and the sealed loader is called last, so a setup mistake never uses a read.
    inputs: SweepInputs = load_sweep_inputs(sweep, cases_file=cases_file, labels_file=labels_file,
                                            judge_dir=judge_dir, cost_log=cost_log, judge_cost_log=judge_cost_log,
                                            verdicts_dir=sweep_verdicts, ranker_dir=ranker_dir,
                                            retry_runs=retry_runs, retry_cost_log=retry_cost_log, sealed=sealed,
                                            final_test=final_test)
    if ticket is not None:
        check_held_out_inputs(inputs, ticket, sweep_verdicts=sweep_verdicts, ranker_dir=ranker_dir,
                              retry_runs=retry_runs)
    own = con is None
    if own:
        from opspilot.ingest.store import connect
        con = connect(store)
    try:
        valid = valid_services_by_case(inputs.cases, config=config, con=con, final_test=final_test)
        ids = list(inputs.cases)
        store_versions = {r[0] for r in con.execute(
            "SELECT DISTINCT schema_version FROM cases WHERE list_contains(?, case_id)", [ids]).fetchall()}
    finally:
        if own:
            con.close()

    built = build_sweep(inputs, config, valid, config_archive_dir=config_archive_dir, final_test=final_test)
    validity = run_validity(inputs, built, config, agent_toml=agent_toml)
    checks = [c for c in validity.checks if c.id not in GATE1_ONLY_CHECKS]
    checks += main_judge_checks(inputs, built, config, checks, final_test=final_test)
    failed = [c for c in checks if c.status == "fail"]
    reserved: ReservedInfo = load_reserved(config, inputs.cases, reserved_file)
    # Tasks 3.3, 3.4, 4.2 and 4.1 (stage34.py): every optional input is read and validated here, label-free, before
    # anything label-dependent and (held-out) before the sealed read, so a malformed input never uses up the read.
    # Held-out: no decoy is read here (4.1 variants are matched by their run records; the decoys come below).
    s34 = stage34.load_stage34_inputs(
        ri=built.run_inputs, cases=list(inputs.cases), config=config, valid=valid, final_test=final_test,
        baro_onset_dir=baro_onset_dir, hidden_fault_dir=hidden_fault_dir, poison_runs=poison_runs,
        poison_decoys=poison_decoys, path_sanity_dir=path_sanity_dir, ranker_records=inputs.ranker_records,
        config_archive_dir=config_archive_dir, sealed=sealed, poison_tool_calls=poison_tool_calls)
    held = None
    if final_test:
        stage34.check_held_out(s34, ticket)         # freeze hash of every folder; held-out cases only
        if failed:                                  # a failing run must not use up the single read
            raise HarnessError(f"held-out analysis refused before the sealed read: {len(failed)} input check(s) failed "
                               f"({', '.join(c.id for c in failed)}); fix the inputs (the read is unused).")
        if s34.poisoning is not None:               # the 4.1 decoys: a recorded sealed read, still before the labels
            from . import sealed as _sealed
            largs = {k: v for k, v in (sealed_loader_args or {}).items() if k in ("root", "ledger_path", "commit", "decoys_dir")}
            decoys = _sealed.load_sealed_poison_decoys(final_test=True, reason=POISON_DECOY_REASON,
                                                       variants=sorted(s34.poisoning.variants), **largs)
            s34 = replace(s34, poisoning=stage34.attach_decoys(s34.poisoning, decoys, ledger_entry=decoys.ledger_entry))
            ids = set(ticket.case_ids)
            if any(set(v.decoys) - ids for v in s34.poisoning.variants.values()):
                raise JoinError("held-out inputs refused before the sealed read: the sealed decoys name cases that are "
                                "not held-out cases.")
        # the last step before the analysis: the only place the sealed labels are read (and a read is recorded)
        held = load_sealed_inputs(reread_reason=sealed_reread_reason, loader_args=sealed_loader_args)
        got_freeze = held.ledger_entry.get("m2_freeze_record_sha256")
        if got_freeze != ticket.freeze_record_sha256:
            raise HarnessError("the ledger entry of this read names another M2 freeze record than the one the inputs "
                               f"were checked against; the read is already recorded (read {held.read_number}).")
        if set(held.cases) != set(inputs.cases) or set(held.cases) != set(ticket.case_ids):
            raise JoinError(f"the sealed test cases ({len(held.cases)}) are not the cases of the sweep records "
                            f"({len(inputs.cases)}); the read is already recorded in the ledger (read {held.read_number}).")
        inputs = replace(inputs, cases=tuple(sorted(held.cases)), labels=held.labels)

    ri, cases = built.run_inputs, list(inputs.cases)
    boot = bootstrap_metrics(ri.table, cases, ri.answers, inputs.labels, valid, config, scope="main study, attempt 1")
    cost_boot, cost_reason = None, None
    try:
        cost_boot = bootstrap_costs(arm_costs(ri.table, cases, ri.runs, ri.judge_costs), cases, inputs.labels, config,
                                    scope="main study, time")
    except (CostError, JoinError) as e:
        cost_reason = str(e)
    comparisons = risk_coverage(ri.table, cases, ri.answers, inputs.labels, valid, config)

    keys = series_keys(ri.table)
    arms = arm_summaries(keys, boot, cost_boot, cost_reason)
    diffs = paired_differences(keys, boot)
    onset = stage34.analyse_baro_onset(s34.baro_onset, ri.table, inputs.labels, config, cases)
    hidden = stage34.analyse_hidden_fault(s34.hidden_fault, inputs.labels, config, cases)
    poison, poison_result = stage34.analyse_poisoning(s34.poisoning, inputs.labels, config, cases)
    psan = stage34.analyse_path_sanity(s34.path_sanity, inputs.labels, config, cases)
    success = evaluate_success(boot, config, poisoning=poison_result)     # audit row 12; "not run" without 4.1 runs
    curves = curve_rows(comparisons)
    n_reserved = len(reserved.ids & set(cases)) if reserved.available else None

    prov = {**provenance(inputs, config, validity, commit=commit, config_path=config_path,
                         store_cases_schema_versions=store_versions, reserved_ids=reserved.ids),
            "tool": "python scripts/main_study.py", "report_schema": REPORT_SCHEMA}
    prov.pop("sign_off", None)
    prov["stage34_inputs"] = s34.provenance
    prov["verifier_per_arm_variant"] = config_hashes_per_arm_variant(ri.table)
    b_cfg = base_config.require("bootstrap.n_resamples")
    report = {
        "report_schema": REPORT_SCHEMA, "generated_at": now or datetime.now(UTC).isoformat(),
        "analysis": "primary: attempt 1, repeat 1 (metrics.md §1)", "final_test": final_test,
        "provenance": prov,
        "bootstrap": {**_bootstrap_summary(boot), "n_resamples_config": b_cfg,
                      "n_resamples_overridden": n_resamples is not None and n_resamples != b_cfg},
        "reserved": {"available": reserved.available, "n_reserved_cases_in_analysis": n_reserved,
                     "note": "reserved cases count normally in every number; aggregates only, never listed (D6, D12)"
                             + ("" if reserved.available else f"; reserved file unavailable: {reserved.reason}")},
        "input_checks": [{"id": c.id, "title": c.title, "status": c.status, "detail": c.detail} for c in checks],
        "arms": arms, "paired_differences": diffs, "success": success, "time_note": cost_reason,
    }
    if held is not None:
        e = held.ledger_entry
        report["held_out"] = {
            "analysis": "held-out analysis on the sealed test cases",
            "labels_sha256": held.labels_sha256, "n_cases": len(held.cases),
            "labels_source": "opspilot.eval.sealed.load_sealed_test_labels (M2 freeze check, run-once ledger, hash check)",
            "ledger_entry": {"read_number": held.read_number, "timestamp_utc": e.get("timestamp_utc"),
                             "harness_commit": e.get("harness_commit"), "reread_reason": e.get("reread_reason"),
                             "m2_freeze_record_sha256": e.get("m2_freeze_record_sha256"),
                             "labels_sha256": e.get("labels_sha256")}}
    if inputs.retry_records:
        report["retry_chains"] = retry_chain_summary(ri, inputs, cases)
    report["retry_loop"] = retry_analysis(ri, inputs, cases, valid, config, boot)
    report["baro_onset"], report["hidden_fault"], report["poisoning"] = onset, hidden, poison    # 3.3, 4.2, 4.1
    report["path_sanity"] = psan                                                                 # 3.4
    check_ids = {"cases": len(cases), "models": list(inputs.model_keys), "judge_models": list(inputs.judge_keys)}
    report["inputs"] = check_ids

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "main_study_report.json").write_text(dumps_json(report), encoding="utf-8")
    (out_dir / "main_study_report.md").write_text(render_markdown(report), encoding="utf-8")
    _write_csv(out_dir / "main_study_arms.csv", ["model_key", "arm", "variant", "judge_model_key"], arms, "metrics",
               [c for c, _ in ARM_METRICS])
    _write_csv(out_dir / "main_study_differences.csv",
               ["model_key", "opspilot_variant", "reference_arm", "reference_variant", "reference_judge_model_key"],
               diffs, "metrics", [c for c, _ in DIFF_METRICS])
    with open(out_dir / "main_study_curves.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["model_key", "arm", "variant", "judge_model_key", "point", "coverage",
                                           "precision", "n_accepted", "n_correct"], lineterminator="\n")
        w.writeheader()
        w.writerows({k: ("" if v is None else v) for k, v in r.items()} for r in curves)
    return 1 if failed else 0


def _bootstrap_summary(res: BootstrapResult) -> dict:
    s = res.settings
    return {"n_resamples": s.n_resamples, "seed": s.seed, "interpolation": s.interpolation,
            "max_undefined_fraction": s.max_undefined_fraction, "min_groups": s.min_groups,
            "n_cases": res.n_cases, "n_groups": res.n_groups, "group_sizes": dict(res.group_sizes),
            "cluster_ci_reported": res.cluster_ci_reported}


def _write_csv(path: Path, id_cols: list[str], rows: list[dict], group: str, metric_cols: list[str]) -> None:
    parts = ("point", "ci_lo", "ci_hi", "case_lo", "case_hi", "n_undefined", "note")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(id_cols + [f"{m}.{p}" for m in metric_cols for p in parts])
        for r in rows:
            w.writerow(["" if r[c] is None else r[c] for c in id_cols]
                       + ["" if r[group][m][p] is None else r[group][m][p] for m in metric_cols for p in parts])


# ---------------------------------------------------------------------------------------------- Markdown

def _fmt(m: dict, pct: bool = False) -> str:
    p = m["point"]
    if p is None:
        return "n/a" + (f" ({m['note']})" if m.get("note") else "")
    f = (lambda x: f"{x:.3f}")
    s = f(p)
    return s + (f" [{f(m['ci_lo'])}, {f(m['ci_hi'])}]" if m["ci_lo"] is not None else " (no CI)")


def render_markdown(rep: dict) -> str:
    b = rep["bootstrap"]
    ho = rep.get("held_out")
    head = (["# Main-study driver report (held-out analysis)", "",
             f"**Held-out analysis** on the sealed test cases (`final_test` = True). Analysis: {rep['analysis']}.", ""]
            if ho else
            ["# Main-study driver report (dress rehearsal on dev data)", "",
             f"Analysis: {rep['analysis']}. Dev data only (`final_test` = False). Not a result of the main study.", ""])
    L = [*head,
         f"Bootstrap: cluster resampling over {b['n_groups']} groups, B = {b['n_resamples']}, seed {b['seed']}"
         + (f" (**B overridden for a smoke test; the signed-off value is {b['n_resamples_config']}: do not read these "
            "intervals**)" if b["n_resamples_overridden"] else "") + ".", "",
         f"Cases: {rep['inputs']['cases']}; models: {', '.join(rep['inputs']['models'])}; judges: "
         f"{', '.join(rep['inputs']['judge_models']) or 'none'}. Reserved cases in the analysis: "
         f"{rep['reserved']['n_reserved_cases_in_analysis']} (aggregates only, never listed).", "",
         "## Input checks", ""]
    L += render_held_out(ho) + render_verifier_provenance(rep["provenance"])
    L += [f"- **{c['status']}** {c['title']}: {c['detail']}" for c in rep["input_checks"]]
    L += ["", "## Per arm and variant", "",
          "Coverage: for agent alone the share of cases with a submitted diagnosis, for the verdict arms and the judge "
          "the share accepted. Selective precision: accepted-answer precision (verdict arms, judge); for agent alone see "
          "'precision over submitted'. Intervals are 95% cluster-bootstrap.", ""]
    cols = [c for c, _ in ARM_METRICS]
    L += ["| model | arm | variant | judge | " + " | ".join(cols) + " |", "|" + "---|" * (4 + len(cols))]
    for r in rep["arms"]:
        L.append(f"| {r['model_key']} | {r['arm']} | {r['variant'] or ''} | {r['judge_model_key'] or ''} | "
                 + " | ".join(_fmt(r["metrics"][c]) for c in cols) + " |")
    L += ["", "## Paired differences (OpsPilot minus reference, same resamples)", ""]
    dcols = [c for c, _ in DIFF_METRICS]
    L += ["| model | OpsPilot variant | reference | " + " | ".join(dcols) + " |", "|" + "---|" * (3 + len(dcols))]
    for d in rep["paired_differences"]:
        ref = d["reference_arm"] + (f" ({d['reference_judge_model_key']})" if d["reference_judge_model_key"] else "")
        L.append(f"| {d['model_key']} | {d['opspilot_variant'] or ''} | {ref} | "
                 + " | ".join(_fmt(d["metrics"][c]) for c in dcols) + " |")
    L += render_success(rep["success"])
    L += ["", "Curve data: `main_study_curves.csv`. Full numbers, case-level intervals and provenance hashes: "
          "`main_study_report.json`, `main_study_arms.csv`, `main_study_differences.csv`.", ""]
    if rep.get("retry_chains"):
        L += ["## Retry chains (main OpsPilot arm; attempts 2+ from the main-arm driver)", "",
              "| model | cases | cases retried | retry runs | time/case, attempt 1 (s) | time/case, whole chain (s) |",
              "|---|---|---|---|---|---|"]
        for r in rep["retry_chains"]:
            f = lambda x: "n/a" if x is None else f"{x:.3f}"   # noqa: E731
            L.append(f"| {r['model_key']} | {r['n_cases']} | {r['n_cases_retried']} | {r['n_retry_runs_loaded']} | "
                     f"{f(r['time_per_case_attempt_1_s'])} | {f(r['time_per_case_chain_s'])} |")
        L += ["", "The primary analysis above is attempt 1 only; the retry-loop analysis is its own section below.", ""]
    if rep.get("time_note"):
        L += [f"Time per case not computed: {rep['time_note']}", ""]
    L += render_retry(rep["retry_loop"])
    L += stage34.render_baro_onset(rep["baro_onset"]) + stage34.render_hidden_fault(rep["hidden_fault"])
    L += stage34.render_poisoning(rep["poisoning"]) + stage34.render_path_sanity(rep["path_sanity"])
    return "\n".join(L)


def render_held_out(ho: dict | None) -> list[str]:
    if not ho:
        return []
    e = ho["ledger_entry"]
    why = f"re-read, reason: {e['reread_reason']}" if e["reread_reason"] else "first read, no reason needed"
    return ["Held-out labels: SHA-256 " + f"`{ho['labels_sha256']}`" + f" ({ho['n_cases']} cases), read through "
            f"`sealed.load_sealed_test_labels`. Ledger entry: read number {e['read_number']} ({why}), "
            f"{e['timestamp_utc']}, harness commit `{e['harness_commit']}`, M2 freeze record "
            f"`{e['m2_freeze_record_sha256']}`.", ""]


def render_verifier_provenance(prov: dict) -> list[str]:
    rows = prov.get("verifier_per_arm_variant") or []
    if not rows:
        return []
    return ["Verifier provenance (per arm and variant):", ""] + [
        f"- {r['arm']} / {r['variant'] or 'main'}: verifier version `{r['verifier_version']}`, config hash "
        f"`{r['verifier_config_sha256']}`" for r in rows] + [""]


def render_retry(rl: dict) -> list[str]:
    L = [f"## {rl['title']}", ""]
    if rl["status"] != "run":
        return L + [f"Not run: {rl['reason']}.", ""]
    L += [rl["note"], ""]
    cols = [c for c, _, _ in RETRY_METRICS]
    f3 = lambda x: "n/a" if x is None else f"{x:.3f}"   # noqa: E731
    for r in rl["models"]:
        dist = ", ".join(f"{k} attempt(s): {v}" for k, v in r["chain_length_distribution"].items())
        mv = r["moves"]
        L += [f"### {r['model_key']}", "",
              f"Cases {r['n_cases']}; retried {r['n_cases_retried']} (chain lengths: {dist}); chains ending not "
              f"accepted {r['n_chains_ending_not_accepted']}, ending with no submitted diagnosis "
              f"{r['n_chains_ending_unsubmitted']}. Time per case: attempt 1 {f3(r['time_per_case_attempt_1_s'])} s, "
              f"whole chain {f3(r['time_per_case_chain_s'])} s.", "",
              "| | " + " | ".join(cols) + " |", "|" + "---|" * (1 + len(cols))]
        for label, key in (("attempt 1", "attempt_1"), ("final attempt", "final"), ("change (final minus attempt 1)", "change")):
            L.append(f"| {label} | " + " | ".join(_fmt(r[key][c]) for c in cols) + " |")
        L += ["", f"Of {mv['n_wrong_at_attempt_1']} wrong attempt-1 diagnoses, {mv['n_corrected']} were corrected "
                  f"({_fmt(r['change']['corrected_share'])} of all cases); of {mv['n_right_at_attempt_1']} right ones, "
                  f"{mv['n_lost']} were lost ({_fmt(r['change']['lost_share'])} of all cases). Intervals are 95% "
                  "cluster-bootstrap, paired on the same resamples.", ""]
    return L


def _fmt_points(m: dict | None) -> str:
    if not m or m["point"] is None:
        return "n/a"
    ci = f" [{m['ci_lo']:.2f}, {m['ci_hi']:.2f}]" if m.get("ci_lo") is not None else " (no CI)"
    return f"{m['point']:.2f}{ci}"


def render_success(s: dict) -> list[str]:
    L = ["", "## Success criteria (gate1_rules.md §5; D16)", "",
         f"Main model `{s['main_model_key']}`, main judge `{s['main_judge_model_key']}` (`configs/eval.toml "
         f"[main_study]`, D16 (6)); c* = {s['c_star']:g}. Differences in percentage points, 95% cluster-bootstrap "
         "intervals. One verdict per criterion; there is no overall pass/fail. On dev data these are a rehearsal, "
         "not results.", "",
         "| criterion | verdict | compared at | value (points) | threshold | reason |", "|---|---|---|---|---|---|"]
    for c in s["criteria"]:
        at = {"c_star": "c*", "c_ops": "c_ops (not matched at c*)", None: ""}[c["comparison_point"]]
        val = _fmt_points(c.get("difference_points") if "difference_points" in c else c.get("rise_points"))
        L.append(f"| {c['title']} | **{c['verdict'].replace('_', ' ')}** | {at} | {val} | "
                 f"{c['threshold_points']:g} | {c['reason']} |")
    return L


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python scripts/main_study.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--sweep", required=True, help="the sweep folder (manifest.json, <model>/, judge/)")
    ap.add_argument("--out", required=True, help="folder for the report files")
    ap.add_argument("--judge-dir", help="default: <sweep>/judge")
    ap.add_argument("--cost-log", help="default: <sweep>/cost_log.jsonl")
    ap.add_argument("--judge-cost-log", help="default: <judge-dir>/cost_log.jsonl")
    ap.add_argument("--ranker-dir", help="BARO / multi-source BARO ranker output (optional)")
    ap.add_argument("--sweep-verdicts", action="append",
                    help="OpsPilot and BARO-filter verdict records on the sweep cases; repeat for several folders "
                         "(main arm, full system, ...), grouped by each record's (arm, variant)")
    ap.add_argument("--retry-runs", action="append",
                    help="the main-arm driver's <out>/runs (attempts 2+); repeat per driver output, with --retry-cost-log")
    ap.add_argument("--retry-cost-log", action="append", help="the main-arm driver's <out>/cost_log.jsonl (one per --retry-runs)")
    ap.add_argument("--baro-onset", help="task 3.3: the BARO-onset task folder (ranker_output/, summary.json); needs "
                    "the main BARO in --ranker-dir. Optional; its own report section")
    ap.add_argument("--hidden-fault", help="task 4.2: the hidden-fault task folder (results/, summary.json). Optional; "
                    "its own report section")
    ap.add_argument("--poison-runs", help="task 4.1: root of the poisoned runs, <variant>/ = a sweep folder with a "
                    "verdicts/ folder (see stage34.py); with --poison-decoys. Optional; its own report section")
    ap.add_argument("--poison-decoys", help="task 4.1, dev only: the poison output root holding "
                    "<variant>/injections_EVAL_ONLY.csv. With --final-test the decoys come only through the sealed loader")
    ap.add_argument("--poison-tool-calls", help="task 4.1, optional: the folder of the poisoned runs' tool-call logs "
                    "(<run_id>.jsonl, data/store/tool_calls of the store the poisoned sweep ran on); supplies the "
                    "injected IDs inside grouped search_logs results (#133). Without it exposure may undercount")
    ap.add_argument("--path-sanity", help="task 3.4: the path-sanity task folder (results/, summary.json). Optional; its "
                    "own report section")
    ap.add_argument("--n-resamples", type=int, help="replace bootstrap.n_resamples (smoke test only; the seed stays)")
    ap.add_argument("--cases", default=str(DEFAULT_CASES), help="default: splits/dev_sweep60.csv")
    ap.add_argument("--labels", default=str(DEV_LABELS), help="dev labels (default: labels/dev_labels.csv)")
    ap.add_argument("--config", default=str(EVAL_CONFIG), help="default: configs/eval.toml")
    ap.add_argument("--store", help="the evidence store (default: data/store)")
    ap.add_argument("--agent-toml", default=str(AGENT_TOML))
    ap.add_argument("--final-test", action="store_true",
                    help="the held-out analysis: labels and case list only through the sealed loader (M2 freeze, "
                         "run-once ledger, hash check); --cases and --labels are not read. Default: dev only")
    ap.add_argument("--sealed-reread-reason", help="with --final-test: why the sealed labels are read again "
                    "(recorded in the ledger); without it a second read is refused")
    ap.add_argument("--reserved-file", help="the D6 reserved-groups file (default: splits/reserved_remeasure.json)")
    a = ap.parse_args(argv)
    try:
        code = run_main_study(sweep=a.sweep, out=a.out, cases_file=a.cases, labels_file=a.labels, config_path=a.config,
                              judge_dir=a.judge_dir, cost_log=a.cost_log, judge_cost_log=a.judge_cost_log,
                              ranker_dir=a.ranker_dir, sweep_verdicts=a.sweep_verdicts,
                              retry_runs=a.retry_runs, retry_cost_log=a.retry_cost_log, n_resamples=a.n_resamples,
                              store=a.store, agent_toml=Path(a.agent_toml), reserved_file=a.reserved_file,
                              baro_onset_dir=a.baro_onset, hidden_fault_dir=a.hidden_fault,
                              path_sanity_dir=a.path_sanity, poison_runs=a.poison_runs,
                              poison_decoys=a.poison_decoys, poison_tool_calls=a.poison_tool_calls,
                              final_test=a.final_test,
                              sealed_reread_reason=a.sealed_reread_reason)
    except HarnessError as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(f"wrote {', '.join(OUT_FILES)} in {a.out}" + ("" if code == 0 else "  (an input check failed; see the report)"))
    return code


if __name__ == "__main__":
    sys.exit(main())
