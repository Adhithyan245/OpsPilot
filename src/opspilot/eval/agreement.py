"""G1a agreement rate (docs/eval/gate1_rules.md, G1a): how often the OpsPilot prototype and the
BARO-agreement filter make the same accept decision.

The rate is over the **submitted attempt-1 diagnoses** only (repeat 1, variant null). A case with no
submitted diagnosis (any non-submitted status, or no agent record) has no verdict from either arm, so
both abstain trivially; counting those as agreement would raise the rate for a reason that has nothing to
do with the checks. They are reported separately, and are not in the rate: a case whose agent run was stored but did
not submit is in `n_not_submitted`; a case with no stored run at all (a `missing` row) is in `n_no_stored_run`, as in
the pilot runner's summary.json (#30).
"Same" means both `accept`, or both not `accept` (`reject` and `not_sure` alike). Label-free.
The 90% threshold is the plan's and is applied by the reader of the result, not here.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

from .errors import JoinError
from .table import MISSING, RunRow, RunTable

ARMS = ("opspilot", "baro_filter")


@dataclass(frozen=True)
class Agreement:
    model_key: str
    n_cases: int
    n_submitted: int            # the denominator: submitted attempt-1 diagnoses
    n_not_submitted: int        # reported separately: not in the rate
    n_agree: int
    n_both_accept: int
    n_both_not_accept: int
    n_opspilot_only: int        # OpsPilot accepts, the filter does not
    n_filter_only: int          # the filter accepts, OpsPilot does not
    rate: float | None          # n_agree / n_submitted; None if nothing was submitted
    n_no_stored_run: int = 0    # reported separately (not in n_not_submitted, not in the rate): no stored agent run


def g1a_agreement(table: RunTable, case_ids: Iterable[str]) -> list[Agreement]:
    """The agreement per model over the given cases (the pilot, or the re-measurement set)."""
    cases = list(case_ids)
    table.check_primary_complete(cases)
    by_model: dict[str, dict[str, dict[str, RunRow]]] = defaultdict(lambda: defaultdict(dict))
    for r in table.primary():
        if r.arm in ARMS and r.variant is None:
            by_model[r.model_key][r.case_id][r.arm] = r
    out = []
    for model_key in sorted(by_model):
        per_case = by_model[model_key]
        counts = dict(agree=0, both_accept=0, both_not=0, ops_only=0, filter_only=0, not_submitted=0, no_run=0)
        n_submitted = 0
        for case in cases:
            rows = per_case.get(case, {})
            missing = [a for a in ARMS if a not in rows]
            if missing:
                raise JoinError(f"model {model_key!r}, case {case!r}: no {missing} row; G1a needs both arms.")
            ops, flt = rows["opspilot"], rows["baro_filter"]
            if ops.status != flt.status:
                raise JoinError(f"model {model_key!r}, case {case!r}: the two arms disagree on the agent run's "
                                f"status ({ops.status!r} vs {flt.status!r}).")
            if ops.status == MISSING:
                counts["no_run"] += 1
                continue
            if ops.status != "submitted":
                counts["not_submitted"] += 1
                continue
            n_submitted += 1
            a, b = ops.decision == "accept", flt.decision == "accept"
            if a and b:
                counts["both_accept"] += 1
            elif not a and not b:
                counts["both_not"] += 1
            elif a:
                counts["ops_only"] += 1
            else:
                counts["filter_only"] += 1
        agree = counts["both_accept"] + counts["both_not"]
        out.append(Agreement(model_key, len(cases), n_submitted, counts["not_submitted"], agree,
                             counts["both_accept"], counts["both_not"], counts["ops_only"],
                             counts["filter_only"], agree / n_submitted if n_submitted else None,
                             counts["no_run"]))
    return out
