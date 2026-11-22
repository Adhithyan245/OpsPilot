"""G1c in the Gate 1 report: read the Stage 2 summary JSON that `scripts/g1c_failure_modes.py` writes
(src/opspilot/eval/failure_modes_g1c.py) and turn it into the rule's inputs.

The summary is a file of counts: no case IDs, run IDs or labels. Its path and SHA-256 go into the report's provenance.
The check order is the summary's own (overall and among checks 4, 5 and 7), with its bootstrap stability and its
alt-mode stability. This module does not recount or reorder anything.

G1c is valid for decisions only if the second coders' agreement at the check level meets
`failure_modes.agreement_kappa_min` (Cohen's kappa; D13 (a)); otherwise the rule reads "not valid" and says why. The
residual share (runs coded M7/M8, which no check addresses) is carried beside the order and shown prominently.

The main count keeps every coded run and decides. The same count without the runs no check can catch (RE3 f1-f5
strict-only runs for check 5, M3 runs on RE3 Train Ticket for check 3) is shown beside it (Rohit's note on #67).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from ..errors import RecordError
from ..guards import PROJECT_ROOT, SealedPaths, assert_not_sealed, open_text
from .inputs import _rel

KIND = "g1c_failure_mode_counts"
SUPPORTED_VERSIONS = (1, 2)
KAPPA_KEY = "failure_modes.agreement_kappa_min"
TBD = "[TBD: team]"


class G1cSummaryError(RecordError):
    """The --g1c-summary file is not a stage 2 summary this report can read."""


@dataclass(frozen=True)
class G1cSummary:
    path: str                 # repository-relative where possible
    sha256: str               # of the file's bytes
    data: dict


def load_g1c_summary(path, *, sealed: SealedPaths | None = None) -> G1cSummary:
    p = assert_not_sealed(path, sealed=sealed)
    if not p.is_file():
        raise G1cSummaryError(f"{p}: the G1c summary file was not found (write it with scripts/g1c_failure_modes.py).")
    with open_text(p, sealed=sealed, newline="") as fh:          # one guarded read; no newline translation
        text = fh.read()
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise G1cSummaryError(f"{p}: not valid JSON ({e}).") from e
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise G1cSummaryError(f"{p}: not a G1c summary (expected kind {KIND!r}).")
    if data.get("summary_version") not in SUPPORTED_VERSIONS:
        raise G1cSummaryError(f"{p}: summary_version {data.get('summary_version')!r} is not one of {SUPPORTED_VERSIONS}.")
    need = {"input": dict, "headline": dict, "pooled": dict, "second_coder_agreement": dict}
    for key, typ in need.items():
        if not isinstance(data.get(key), typ):
            raise G1cSummaryError(f"{p}: the summary has no {key!r} object.")
    head = data["headline"]
    for key in ("order_full", "order_actionable", "tie_break", "residual_share"):
        if key not in head:
            raise G1cSummaryError(f"{p}: headline.{key} is missing.")
    if not isinstance(data["pooled"].get("all_wrong_runs"), dict):
        raise G1cSummaryError(f"{p}: pooled.all_wrong_runs is missing.")
    return G1cSummary(_rel(p.resolve(), PROJECT_ROOT), sha, data)


def show_order(order: list[dict] | None) -> str:
    """`1. check5 (12); 2. check3 = check1 [TBD: team] (7)`: a tie inside a rank keeps its [TBD: team]."""
    if not order:
        return "—"
    parts = []
    for o in order:
        names = " = ".join(o["checks"]) + (f" {TBD}" if o.get("tied") else "")
        parts.append(f"{o['rank']}. {names} ({o['count']})")
    return "; ".join(parts)


def _kappa(summary: dict) -> tuple[float | None, dict | None, str | None]:
    """Cohen's kappa at the check level, its CI, and why it is missing if it is."""
    sec = summary["second_coder_agreement"]
    lvl = (sec.get("levels") or {}).get("check")
    if lvl is None:
        return None, None, sec.get("note") or "no second-coded rows"
    return lvl.get("cohens_kappa"), lvl.get("cohens_kappa_ci"), lvl.get("kappa_note")


def _stability(block: dict) -> dict:
    boot = block.get("rank_stability_bootstrap") or {}
    alt = (block.get("alt_mode_sensitivity") or {})
    base = alt.get("all_to_alt") or {}
    one = alt.get("one_at_a_time") or {}
    return {
        "bootstrap_same_ranks_full": (boot.get("full") or {}).get("p_same_ranks_as_point"),
        "bootstrap_same_ranks_actionable": (boot.get("actionable") or {}).get("p_same_ranks_as_point"),
        "bootstrap_first_actionable": (boot.get("actionable") or {}).get("p_first_or_tied_first"),
        "bootstrap_note": boot.get("note"),
        "alt_mode_n_ambiguous": alt.get("n_ambiguous"),
        "alt_mode_same_ranks_full": base.get("same_ranks_as_base_full"),
        "alt_mode_same_ranks_actionable": base.get("same_ranks_as_base_actionable"),
        "alt_mode_flips_changing_full": one.get("n_flips_changing_full_ranks"),
        "alt_mode_flips_changing_actionable": one.get("n_flips_changing_actionable_ranks"),
    }


def g1c_inputs(g: G1cSummary, kappa_min) -> dict:
    """Everything the rule shows, from the summary alone (nothing is recomputed)."""
    d = g.data
    main = d["pooled"]["all_wrong_runs"]
    resid = main.get("residual") or {}
    kappa, kappa_ci, kappa_note = _kappa(d)
    sec = d["second_coder_agreement"]
    unc = d.get("uncatchable")
    out = {
        "summary": {"path": g.path, "sha256": g.sha256, "summary_version": d["summary_version"],
                    "codebook_version": d.get("codebook_version"), "csv_sha256": d["input"].get("csv_sha256")},
        "n_codable": d["input"].get("n_codable"), "n_strict_only": d["input"].get("n_strict_only"),
        "n_ambiguous": d["input"].get("n_ambiguous"), "n_cases": d["input"].get("n_cases"),
        "n_groups": d["input"].get("n_groups"), "models": d["input"].get("models"),
        "residual_m7_m8": {"count": resid.get("count"), "share": d["headline"]["residual_share"],
                           "ci_share": d["headline"].get("residual_ci_share"), "of_runs": main.get("n_runs")},
        "order_full": d["headline"]["order_full"], "order_actionable": d["headline"]["order_actionable"],
        "check_counts": {c: v.get("count") for c, v in (main.get("checks") or {}).items()},
        "tie_break": d["headline"]["tie_break"],
        "stability": _stability(main),
        "second_coder": {"kappa_check_level": kappa, "kappa_check_level_ci": kappa_ci, "kappa_note": kappa_note,
                         "kappa_min": kappa_min, "n_second_coded": sec.get("n_second_coded"),
                         "n_expected_by_rule": sec.get("n_expected_by_rule"), "complete": sec.get("complete"),
                         "n_calibration_excluded": sec.get("n_calibration_excluded"),
                         "calibration_run_ids_sha256": sec.get("calibration_run_ids_sha256")},
        "excluding_uncatchable": None,
    }
    if unc is not None:
        excl = (d["pooled"].get("all_wrong_runs_excluding_uncatchable") or {})
        out["excluding_uncatchable"] = {
            "n_excluded": unc.get("n_excluded"), "n_excluded_by_rule": unc.get("n_excluded_by_rule"),
            "n_kept": unc.get("n_kept"), "rules": unc.get("rules"),
            "check_counts": unc.get("check_counts_excluding"), "order_full": unc.get("order_full"),
            "order_actionable": unc.get("order_actionable"), "residual_share": unc.get("residual_share"),
            "same_order_as_main_full": unc.get("same_order_as_main_full"),
            "same_order_as_main_actionable": unc.get("same_order_as_main_actionable"),
            "check5_rule": unc.get("check5_rule"),
            "stability": _stability(excl) if excl.get("n_runs") else None}
    return out


def why_not_valid(g: G1cSummary, kappa_min) -> str | None:
    """None if second-coder agreement meets the threshold; otherwise the reason G1c is not valid for decisions."""
    kappa, _, note = _kappa(g.data)
    sec = g.data["second_coder_agreement"]
    if sec.get("complete") is False:           # the second coding is the validity condition: an incomplete one fails it
        return f"second coding incomplete ({sec.get('n_second_coded')} of {sec.get('n_expected_by_rule')})"
    if kappa_min is None:
        return f"{KAPPA_KEY} is unset, so the second coders' agreement cannot be judged"
    if kappa is None:
        return (f"Cohen's kappa at the check level is undefined ({note or 'no reason given'}), so agreement cannot be "
                f"judged against {KAPPA_KEY} = {kappa_min}")
    if kappa < kappa_min:
        return f"second-coder agreement is too low: Cohen's kappa at the check level is {kappa:.3f}, below {KAPPA_KEY} = {kappa_min}"
    return None
