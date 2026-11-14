"""G1a on a verdict-record set: the pilot (task 1.7) or the re-measurement set (gate1_rules.md §2).

The diagnoses are one model's sweep diagnoses for the set's cases; the verdict records are OpsPilot's and the
BARO-agreement filter's on them. Agreement is over the submitted attempt-1 diagnoses, with the non-submitted
count reported apart (`agreement.g1a_agreement`). The separate P2 proposal (OpsPilot minus the filter in
accepted precision at OpsPilot's accept coverage, with the upper bound of the 95% interval) is computed too,
when an interval can be reported. A set whose verdict records do not cover its cases is not computable: the
reason is kept, nothing is dropped or guessed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .. import adapters as ad
from ..agreement import Agreement, g1a_agreement
from ..bootstrap import MetricKey, bootstrap_metrics
from ..build import build_run_table
from ..config import EvalConfig
from ..errors import HarnessError, MissingRecordError, MixedVersionError
from .inputs import AgreementSetInputs, SweepInputs
from .metrics import Num, num_from_estimate


@dataclass(frozen=True)
class AgreementSet:
    label: str
    model_key: str
    n_cases: int
    agreement: Agreement | None          # None if the set could not be computed
    p2_difference: Num | None            # OpsPilot minus the filter, accepted precision at c_ops (0..1)
    reason: str | None                   # why agreement could not be computed
    verifier_config_sha256: str | None = None   # the one config hash of the set's verdict records (versions.verifier_config_sha256)


def compute_agreement_set(aset: AgreementSetInputs, inputs: SweepInputs, model_key: str,
                          valid: Mapping[str, frozenset[str]], config: EvalConfig) -> AgreementSet:
    cases = list(aset.cases)
    in_set = set(cases)
    records = [r for r in inputs.agent_records
               if r.data.get("model_key") == model_key and r.data.get("case_id") in in_set]
    # keep only the verdict records on this model's diagnoses: a folder may hold several models' records
    run_ids = {r.run_id for r in ad.parse_agent_runs(records)}
    verdicts = [v for v in aset.verdict_records if v.data.get("diagnosis", {}).get("run_id") in run_ids]
    hashes = {v.data.get("versions", {}).get("verifier_config_sha256") for v in verdicts}
    if len(hashes) > 1:
        raise MixedVersionError(f"{aset.label}: the verdict records carry more than one verifier_config_sha256 "
                                f"{sorted(map(str, hashes))}; one set must be produced with one config.")
    cfg_hash = next(iter(hashes), None)
    try:
        built = build_run_table(cases, records, config, verdict_records=verdicts,
                                verifier_arms=("opspilot", "baro_filter"))
    except MissingRecordError as e:
        return AgreementSet(aset.label, model_key, len(cases), None, None, str(e), cfg_hash)
    (agree,) = g1a_agreement(built.table, cases)
    labels = {c: inputs.labels[c] for c in cases}
    p2 = None
    try:
        res = bootstrap_metrics(built.table, cases, built.answers, labels, {c: valid[c] for c in cases}, config,
                                scope=aset.label)
        a = MetricKey(model_key, "opspilot", None, None, "matched_precision_c_ops")
        b = MetricKey(model_key, "baro_filter", None, None, "matched_precision_c_ops")
        p2 = num_from_estimate(res.difference(a, b)) if a in res.estimates and b in res.estimates else None
    except (HarnessError, ValueError) as e:                  # P2 is a side proposal: it never stops G1a
        p2 = Num(None, note=f"P2 not computed: {e}")
    return AgreementSet(aset.label, model_key, len(cases), agree, p2, None, cfg_hash)
