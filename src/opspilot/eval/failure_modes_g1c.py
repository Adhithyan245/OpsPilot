"""G1c, stage 2 (task 1.8): from the coded failure-mode CSV to the check order. Codebook and plan:
docs/eval/failure_modes.md sections 1, 4 and 5. Owner: Sonika.

Input is `failure_modes/coding_v1.csv` (the output of `failure_modes.reveal`). Nothing here reads
splits/test*, data/sealed/ or a run record; the CSV goes through the harness guard. The CSV is **refused**
(RecordError, naming row numbers, never case IDs) if a row fails the stage 1 validation, is not coded yet, names a
reserved (D6) case, or names a case outside the sweep split; or if a second-coded row disagrees with the primary
and has no `final_mode`.

What is computed (every number is a count of coded runs; nothing is a population estimate if the runs were a sample):

* counts per effective mode (`final_mode` if set, else `primary_mode`) over rows with `codable = 1`; per check = the
  sum over the modes whose primary check it is (the `also` checks of a mode are not counted); M7 and M8 are the
  residual. Pooled, per model, and without the `strict_only` runs.
* distinct cases and groups per mode and per check.
* group-bootstrap 95% CIs (the existing `bootstrap.draw_weights` and `percentile_interval`; settings from
  configs/eval.toml [bootstrap], which stop the run with ConfigUnsetError while unset). The bootstrap unit is
  (dataset, system, root_cause_service, fault_type), as in metrics.md section 7. Groups with no coded wrong run are not in
  the file, so the resampling is conditional on a group having at least one coded run. One set of draws serves every
  count, so pooled and per-model numbers use the same resamples.
* the order of the checks: descending count; ties broken by the number of wrong-but-confident runs (service-level wrong,
  `auto_confidence >= tau`, G1b's definition); anything still tied is left `[TBD: team]`. `tau` is
  `gate1.tau`, the value G1b uses, which is not set on this branch until PR #22 adds it, so until then no
  tie-break is applied and every tie is `[TBD: team]`. Two orders: the six-way order and the actionable order among checks 4, 5, 7.
* rank stability: under the bootstrap (share of resamples with the same ranks, the share where each check is first,
  pairwise ahead / tied / behind), and with every ambiguous run switched to its `alt_mode` (also one run at a time).
* the same counts and orders without the runs no check can catch (RE3 f1-f5 strict-only runs counted toward check 5; M3 runs
  on RE3 Train Ticket counted toward check 3; failure_modes.md says why), as `uncatchable` and
  `pooled.all_wrong_runs_excluding_uncatchable`. The main count keeps every run and decides.
* the cross-tab of effective mode by `auto_check*_status`.
* second-coder agreement: raw and Cohen's kappa on the primary mode and on the mapped check (`none` for M7 and M8),
  with group-bootstrap CIs. The acceptance threshold is `[TBD: team]` and is not applied.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

from .bootstrap import draw_weights, percentile_interval
from .config import BootstrapSettings, EvalConfig
from .errors import ConfigUnsetError, HarnessError, RecordError
from .failure_modes import (CHECK_IDS, CODEBOOK_VERSION, FINAL_COLS, GROUP_COLS, KEY_COLS, MODE_BY_NAME,
                            MODE_NAMES, MODES, WRONG_SERVICE, WRONG_STRICT_ONLY, _read_csv,
                            is_calibration, second_coder_size, validate_manual)
from .guards import assert_not_sealed

SUMMARY_VERSION = 2                           # 2: adds the counts and orders without the uncatchable runs (Rohit's note, #67)
TBD = "[TBD: team]"
ACTIONABLE = ("check4", "check5", "check7")
RESIDUAL = ("plausible_neighbor", "scope_or_label_issue")
# Runs no check can catch (failure_modes.md, "limits of each check"). Reported beside the main count; the main count
# decides (every run stays in it). A run is matched by the check its effective mode counts toward.
RE3_FAULT_TYPES = ("f1", "f2", "f3", "f4", "f5")          # share one signature ("error up"): check 5 cannot tell them apart
UNCATCHABLE_RULES = (
    {"id": "check5_re3_f_strict_only", "check": "check5",
     "description": "RE3 f1-f5 strict-only runs (right service, wrong f-type), counted toward check 5: the f-types share "
                    "one signature, so check 5 cannot catch them"},
    {"id": "check3_re3_train_ticket", "check": "check3",
     "description": "M3 runs on RE3 Train Ticket, counted toward check 3: check 3 always abstains there (the symptom "
                    "service has none of the five istio symptom signals)"},
)
RE3, TRAIN_TICKET = "RE3", "TT"                            # `dataset` and `system` values of the labels file
UNCODABLE = "uncodable"                       # the second coder's value for a run they cannot code
STATUSES = ("pass", "fail", "abstain")
NO_STATUS = "(none)"
CHECK_OF = {m.name: m.check for m in MODES}
MODE_IDX = {n: i for i, n in enumerate(MODE_NAMES)}
CHECK_IDX = {c: i for i, c in enumerate(CHECK_IDS)}
# mode x check indicator: a mode counts toward its primary check only
MAP = np.zeros((len(MODES), len(CHECK_IDS)))
for _m in MODES:
    if _m.check is not None:
        MAP[MODE_IDX[_m.name], CHECK_IDX[_m.check]] = 1.0


# ---------------------------------------------------------------------------------------------
# Loading and refusing
# ---------------------------------------------------------------------------------------------

def _rows_phrase(rows: list[int]) -> str:
    shown = ", ".join(map(str, rows[:10])) + (", ..." if len(rows) > 10 else "")
    return f"{len(rows)} row(s) (CSV row numbers {shown})"


def load_coded(path, reserved: frozenset[str], split_cases: frozenset[str]) -> list[dict]:
    """The validated rows of the coded CSV. Raises RecordError on anything stage 2 must refuse."""
    if not Path(path).is_file():
        raise RecordError(f"{path} does not exist (build it with `failure_mode_sheet.py reveal`).")
    rows = _read_csv(path, FINAL_COLS)
    if not rows:
        raise RecordError(f"{path}: no rows.")
    numbered = list(enumerate(rows, start=2))
    hit = [i for i, r in numbered if r["case_id"] in reserved]
    if hit:
        raise RecordError(f"{path}: {_rows_phrase(hit)} name reserved (D6) cases. Failure-mode coding skips the "
                          "reserved groups; remove those rows and rebuild the file. Nothing is counted.")
    outside = [i for i, r in numbered if r["case_id"] not in split_cases]
    if outside:
        raise RecordError(f"{path}: {_rows_phrase(outside)} name cases that are not in the sweep split. Refusing.")
    uncoded = [i for i, r in numbered if not validate_manual(r, f"row {i}")]
    if uncoded:
        raise RecordError(f"{path}: {_rows_phrase(uncoded)} not coded yet (blank primary_mode and codable). "
                          "Stage 2 counts only a fully coded file.")
    seen: set[tuple] = set()
    for i, r in numbered:
        where = f"row {i}"
        key = tuple(r[c] for c in KEY_COLS)
        if key in seen:
            raise RecordError(f"{where}: the same run appears twice.")
        seen.add(key)
        if r["attempt"] != "1" or r["repeat"] != "1":
            raise RecordError(f"{where}: only first-pass runs (attempt 1, repeat 1) are coded.")
        if r["wrongness_level"] not in (WRONG_SERVICE, WRONG_STRICT_ONLY):
            raise RecordError(f"{where}: wrongness_level must be {WRONG_SERVICE!r} or {WRONG_STRICT_ONLY!r}.")
        if any(not r[c].strip() for c in GROUP_COLS):
            raise RecordError(f"{where}: a group column is empty (the bootstrap unit needs all of {GROUP_COLS}).")
        if r["codebook_version"] != CODEBOOK_VERSION:
            raise RecordError(f"{where}: codebook_version {r['codebook_version']!r}, expected {CODEBOOK_VERSION!r}.")
        if r["auto_non_service"] not in ("0", "1"):
            raise RecordError(f"{where}: the auto columns are empty for a coded row; run `reveal` again.")
        for c in CHECK_IDS:
            if r[f"auto_{c}_status"] not in ("",) + STATUSES:
                raise RecordError(f"{where}: auto_{c}_status must be empty or one of {STATUSES}.")
        r["_cal"] = is_calibration(r, where)
        _validate_second(r, where)
        r["_eff"] = r["final_mode"].strip() or r["primary_mode"].strip()
        r["_alt"] = r["alt_mode"].strip() if r["ambiguous"].strip() == "1" else ""
    return [r for _, r in numbered]


def _validate_second(r: dict, where: str) -> None:
    p2, c2 = r["primary_mode_2"].strip(), r["coder_2"].strip()
    if not p2:
        if c2:
            raise RecordError(f"{where}: coder_2 is set without primary_mode_2.")
        return
    if p2 != UNCODABLE and p2 not in MODE_BY_NAME:
        raise RecordError(f"{where}: primary_mode_2 {p2!r} is not one of {MODE_NAMES} or {UNCODABLE!r}.")
    if not c2:
        raise RecordError(f"{where}: coder_2 is empty.")
    if c2 == r["coder"].strip():
        raise RecordError(f"{where}: coder_2 is the same person as coder; the second coding must be blind and independent.")
    if r["codable"] != "1":
        raise RecordError(f"{where}: a second coding on a row that is not codable.")
    if r["unblinded_excluded"].strip():
        return                       # not a blind second coding: left out of the agreement, so no adjudication needed
    if p2 != r["primary_mode"].strip() and not r["final_mode"].strip():
        raise RecordError(f"{where}: the two coders disagree and there is no final_mode (adjudicate first).")


# ---------------------------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------------------------

def _f(x) -> float | None:
    x = float(x)
    return None if math.isnan(x) else x


def _ratio(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    out = np.full(len(num), np.nan)
    np.divide(num, den, out=out, where=den > 0)
    return out


def _ci(values: np.ndarray | None, settings: BootstrapSettings, note_if_none: str | None) -> dict | None:
    if values is None:
        return {"lo": None, "hi": None, "note": note_if_none}
    iv, note = percentile_interval(values, settings)
    if iv is None:
        return {"lo": None, "hi": None, "note": note}
    return {"lo": float(iv.lo), "hi": float(iv.hi), "n_undefined": iv.n_undefined, "n_resamples": iv.n_resamples}


def _ranks(counts: np.ndarray, tie: np.ndarray | None) -> np.ndarray:
    """(B, k) competition ranks, 1 = most. Ahead = more runs, or equal runs and more tie-break runs."""
    ahead = counts[:, None, :] > counts[:, :, None]            # [b, i, j]: check j is ahead of check i
    if tie is not None:
        ahead |= (counts[:, None, :] == counts[:, :, None]) & (tie[:, None, :] > tie[:, :, None])
    return 1 + ahead.sum(axis=2)


def _same_order(a: list[dict], b: list[dict]) -> bool:
    """Same checks in the same rank groups (counts may differ)."""
    return [(o["rank"], tuple(o["checks"])) for o in a] == [(o["rank"], tuple(o["checks"])) for o in b]


def _order(ranks: np.ndarray, cols: list[int], counts: np.ndarray, tie: np.ndarray | None) -> list[dict]:
    out = []
    for rk in sorted(set(ranks.tolist())):
        members = [c for c, r in zip(cols, ranks.tolist()) if r == rk]
        j = members[0]
        item = {"rank": rk, "checks": [CHECK_IDS[c] for c in members], "count": int(counts[j]),
                "wrong_but_confident": None if tie is None else int(tie[j]), "tied": len(members) > 1}
        if len(members) > 1:
            item["order_within_tie"] = TBD
        out.append(item)
    return out


# Claimed fault types check 5 cannot judge: f1-f5 (no library entry since #111) and "unknown" (no entry on purpose,
# configs/fault_signatures.toml). Used on the claimed side of the check 5 uncatchable rule only.
CLAIMED_NO_SIGNATURE = RE3_FAULT_TYPES + ("unknown",)

UPPER_BOUND_LABEL = "upper bound: every RE3 f-label strict-only run"


def _rule_text(rule: dict, info: dict) -> dict:
    d = dict(rule)
    if rule["id"] == "check5_re3_f_strict_only":
        if info["check5_rule"] == "label_only_upper_bound":
            d["description"] = (f"{UPPER_BOUND_LABEL} counted toward check 5 (no claimed fault type for "
                                f"{info['check5_n_without_claimed_fault_type']} such run(s): the auto file has no "
                                "auto_claimed_fault_type; regenerate it with `auto`)")
        else:
            d["description"] = ("RE3 strict-only runs counted toward check 5 where the label's and the claimed fault type are "
                                "both f1-f5, which share one signature, or the claim is unknown (no library entry), so check 5 cannot "
                        "catch them")
    return d


def uncatchable_mask(rows: list[dict]) -> tuple[np.ndarray, dict[str, int], dict]:
    """Which coded runs no check can catch, how many each rule removed, and how the check 5 rule was applied.
    A run counts toward one check only, so each run matches at most one rule.

    Check 5 (RE3 strict-only): the run is uncatchable only when the label's fault type and the claimed fault type
    (`auto_claimed_fault_type`, the diagnosis's root_cause.fault_type) are both f1-f5, which share one signature.
    A claimed type of `unknown` counts like f1-f5 on the claimed side: it has no check 5 library entry, so check 5
    cannot judge it (added after Gate 1, Rohit on #68; f1-f5 have had no entry since #111).
    A row with no claimed fault type (an old auto file has no such column) falls back to the label-only rule, which
    over-counts: the side count is then an upper bound ("every RE3 f-label strict-only run")."""
    out = np.zeros(len(rows), dtype=bool)
    per = {r["id"]: 0 for r in UNCATCHABLE_RULES}
    n_fallback = 0
    for i, r in enumerate(rows):
        chk = CHECK_OF[r["_eff"]]
        if chk == "check5" and r["dataset"] == RE3 and r["fault_type"] in RE3_FAULT_TYPES \
                and r["wrongness_level"] == WRONG_STRICT_ONLY:
            claimed = (r.get("auto_claimed_fault_type") or "").strip()
            if claimed and claimed not in CLAIMED_NO_SIGNATURE:
                continue                       # the claim has its own signature: check 5 can tell it apart
            if not claimed:
                n_fallback += 1
            out[i] = True
            per["check5_re3_f_strict_only"] += 1
        elif chk == "check3" and r["dataset"] == RE3 and r["system"] == TRAIN_TICKET:
            out[i] = True
            per["check3_re3_train_ticket"] += 1
    info = {"check5_rule": "label_only_upper_bound" if n_fallback else "label_and_claimed",
            "check5_n_without_claimed_fault_type": n_fallback}
    return out, per, info


# ---------------------------------------------------------------------------------------------
# The analysis table
# ---------------------------------------------------------------------------------------------

class _Table:
    def __init__(self, rows: list[dict], tau: float | None):
        self.rows = rows
        self.n = len(rows)
        self.mode = np.array([MODE_IDX[r["_eff"]] for r in rows])
        self.alt = np.array([MODE_IDX[r["_alt"]] if r["_alt"] else -1 for r in rows])
        self.model = np.array([r["model_key"] for r in rows])
        self.service_wrong = np.array([r["wrongness_level"] == WRONG_SERVICE for r in rows])
        keys = [tuple(r[c] for c in GROUP_COLS) for r in rows]
        order = {g: i for i, g in enumerate(sorted(set(keys)))}
        self.group = np.array([order[k] for k in keys])
        self.n_groups = len(order)
        self.confident: np.ndarray | None = None
        self.tie_reason: str
        if tau is None:
            self.tie_reason = "gate1.tau is not set (G1b's tau; proposed on PR #22, not on this branch until it merges)"
        else:
            conf = []
            for r in rows:
                try:
                    v = float(r["auto_confidence"])
                except ValueError:
                    v = float("nan")
                conf.append(v)
            if any(math.isnan(v) or math.isinf(v) for v in conf):
                self.tie_reason = "some coded rows have no usable auto_confidence"
            else:
                self.confident = np.array([v >= tau for v in conf])
                self.tie_reason = ""
        self.tau = tau

    def onehot(self, mode_idx: np.ndarray) -> np.ndarray:
        m = np.zeros((len(mode_idx), len(MODES)))
        m[np.arange(len(mode_idx)), mode_idx] = 1.0
        return m

    def tie_rows(self, K: np.ndarray, sel: np.ndarray) -> np.ndarray | None:
        """Per run, the check it counts for, kept only for service-level wrong runs that are confident."""
        if self.confident is None:
            return None
        return K * (self.service_wrong & self.confident)[sel][:, None]

    def draws(self, settings: BootstrapSettings) -> np.ndarray | None:
        if self.n_groups < settings.min_groups:
            return None
        return draw_weights(settings, self.group, self.n_groups)[0]


def _distinct(t: _Table, sel: np.ndarray, member: np.ndarray) -> dict:
    idx = sel[member]
    return {"runs": int(len(idx)), "distinct_cases": len({t.rows[i]["case_id"] for i in idx}),
            "distinct_groups": len({int(t.group[i]) for i in idx}),
            "distinct_models": len({str(t.model[i]) for i in idx})}


def _scenario(t: _Table, sel: np.ndarray, mode_idx: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    K = t.onehot(mode_idx) @ MAP
    tie = t.tie_rows(K, sel)
    return K.sum(0), None if tie is None else tie.sum(0)


def _rank_pair(counts, tie):
    full = _ranks(counts[None, :], None if tie is None else tie[None, :])[0]
    cols = [CHECK_IDX[c] for c in ACTIONABLE]
    act = _ranks(counts[None, cols], None if tie is None else tie[None, cols])[0]
    return full, act


def _stability(Ck, Tk, point_full, point_act) -> dict:
    cols = [CHECK_IDX[c] for c in ACTIONABLE]

    def one(C, T, point, names):
        rk = _ranks(C, T)
        pairs = []
        for a in range(len(names)):
            for b in range(a + 1, len(names)):
                pairs.append({"a": names[a], "b": names[b], "p_a_ahead": float((rk[:, a] < rk[:, b]).mean()),
                              "p_tied": float((rk[:, a] == rk[:, b]).mean()),
                              "p_b_ahead": float((rk[:, a] > rk[:, b]).mean())})
        return {"p_same_ranks_as_point": float((rk == point[None, :]).all(axis=1).mean()),
                "p_first_or_tied_first": {n: float((rk[:, i] == 1).mean()) for i, n in enumerate(names)},
                "pairwise": pairs}

    return {"full": one(Ck, Tk, point_full, list(CHECK_IDS)),
            "actionable": one(Ck[:, cols], None if Tk is None else Tk[:, cols], point_act, list(ACTIONABLE))}


def _alt_block(t: _Table, sel: np.ndarray, base_full, base_act) -> dict:
    amb = [k for k, i in enumerate(sel) if t.alt[i] >= 0]
    base_modes = t.mode[sel]
    alt_modes = np.where(t.alt[sel] >= 0, t.alt[sel], base_modes)
    cnt, tie = _scenario(t, sel, alt_modes)
    full, act = _rank_pair(cnt, tie)
    changed_full = changed_act = 0
    for k in amb:
        one = base_modes.copy()
        one[k] = t.alt[sel[k]]
        c1, t1 = _scenario(t, sel, one)
        f1, a1 = _rank_pair(c1, t1)
        changed_full += int(not np.array_equal(f1, base_full))
        changed_act += int(not np.array_equal(a1, base_act))
    return {"n_ambiguous": len(amb),
            "all_to_alt": {"check_counts": {c: int(cnt[CHECK_IDX[c]]) for c in CHECK_IDS},
                           "order_full": _order(full, list(range(len(CHECK_IDS))), cnt, tie),
                           "order_actionable": _order(act, [CHECK_IDX[c] for c in ACTIONABLE], cnt, tie),
                           "same_ranks_as_base_full": bool(np.array_equal(full, base_full)),
                           "same_ranks_as_base_actionable": bool(np.array_equal(act, base_act))},
            "one_at_a_time": {"n_flips_changing_full_ranks": changed_full,
                              "n_flips_changing_actionable_ranks": changed_act}}


def _block(t: _Table, sel: np.ndarray, W: np.ndarray | None, settings: BootstrapSettings, no_ci_note: str | None, *,
           stability: bool, alt: bool) -> dict:
    n = len(sel)
    if n == 0:
        return {"n_runs": 0, "note": "no runs in this subset"}
    M = t.onehot(t.mode[sel])
    K = M @ MAP
    tie_rows = t.tie_rows(K, sel)
    cnt_m, cnt_k = M.sum(0), K.sum(0)
    tie = None if tie_rows is None else tie_rows.sum(0)
    if W is not None:
        Ws = W[:, sel]
        Nb, Cm, Ck = Ws.sum(1), Ws @ M, Ws @ K
        Tk = None if tie_rows is None else Ws @ tie_rows
    cols_act = [CHECK_IDX[c] for c in ACTIONABLE]

    modes, checks = {}, {}
    for name, i in MODE_IDX.items():
        modes[name] = {"code": MODES[i].code, "check": CHECK_OF[name], "count": int(cnt_m[i]), "share": float(cnt_m[i] / n),
                       **_distinct(t, sel, t.mode[sel] == i),
                       "ci_count": _ci(None if W is None else Cm[:, i], settings, no_ci_note),
                       "ci_share": _ci(None if W is None else _ratio(Cm[:, i], Nb), settings, no_ci_note)}
    for c, j in CHECK_IDX.items():
        in_check = K[:, j] > 0
        checks[c] = {"count": int(cnt_k[j]), "share": float(cnt_k[j] / n),
                     "wrong_but_confident": None if tie is None else int(tie[j]),
                     **_distinct(t, sel, in_check),
                     "ci_count": _ci(None if W is None else Ck[:, j], settings, no_ci_note),
                     "ci_share": _ci(None if W is None else _ratio(Ck[:, j], Nb), settings, no_ci_note)}
    r_cols = [MODE_IDX[m] for m in RESIDUAL]
    resid_n = int(cnt_m[r_cols].sum())
    residual = {"modes": list(RESIDUAL), "count": resid_n, "share": resid_n / n,
                **_distinct(t, sel, np.isin(t.mode[sel], r_cols)),
                "ci_count": _ci(None if W is None else Cm[:, r_cols].sum(1), settings, no_ci_note),
                "ci_share": _ci(None if W is None else _ratio(Cm[:, r_cols].sum(1), Nb), settings, no_ci_note),
                "note": "no check addresses these modes (failure_modes.md section 1)"}

    full, act = _rank_pair(cnt_k, tie)
    out = {"n_runs": n, "modes": modes, "checks": checks, "residual": residual,
           "order_full": _order(full, list(range(len(CHECK_IDS))), cnt_k, tie),
           "order_actionable": _order(act, cols_act, cnt_k, tie),
           "tie_break": {"rule": "more wrong-but-confident runs first (sync agenda item 9); service-level wrong runs "
                                 "with auto_confidence >= tau; anything still tied is left [TBD: team]",
                         "tau": t.tau, "applied": tie is not None,
                         "reason_not_applied": None if tie is not None else t.tie_reason}}
    if stability:
        out["rank_stability_bootstrap"] = (
            _stability(Ck, Tk, full, act) if W is not None else {"note": no_ci_note})
    if alt:
        out["alt_mode_sensitivity"] = _alt_block(t, sel, full, act)
    return out


# ---------------------------------------------------------------------------------------------
# Cross-tab
# ---------------------------------------------------------------------------------------------

def _crosstab(rows: list[dict]) -> dict:
    tab = {}
    for c in CHECK_IDS:
        per = {m: Counter() for m in MODE_NAMES}
        for r in rows:
            per[r["_eff"]][r[f"auto_{c}_status"] or NO_STATUS] += 1
        tab[c] = {m: {s: per[m].get(s, 0) for s in STATUSES + (NO_STATUS,)} for m in MODE_NAMES}
    mapped = {}
    for m in MODES:
        if m.check is None:
            mapped[m.name] = None
            continue
        cnt = tab[m.check][m.name]
        n = sum(cnt.values())
        mapped[m.name] = {"check": m.check, "runs": n, "status_counts": cnt,
                          "pass_share": (cnt["pass"] / n) if n else None}
    return {"by_check": tab, "mapped_check_status": mapped,
            "note": "reported, not corrected: a mapped check that mostly passes means a weak mapping or a weak prototype. "
                    "Statuses are those a verdict record listed; '(none)' = no record listed that check."}


# ---------------------------------------------------------------------------------------------
# Second-coder agreement
# ---------------------------------------------------------------------------------------------

def _agreement_arrays(a: np.ndarray, b: np.ndarray, k: int, W: np.ndarray):
    """Raw agreement and Cohen's kappa for each row of the (B, n) weight matrix W (NaN where undefined)."""
    A = np.zeros((len(a), k)); A[np.arange(len(a)), a] = 1.0
    B = np.zeros((len(b), k)); B[np.arange(len(b)), b] = 1.0
    nb = W.sum(1)
    po = _ratio(W @ (a == b).astype(float), nb)
    pa, pb = _ratio_rows(W @ A, nb), _ratio_rows(W @ B, nb)
    pe = (pa * pb).sum(1)
    kappa = np.full(len(W), np.nan)
    np.divide(po - pe, 1 - pe, out=kappa, where=(1 - pe) > 1e-12)
    return po, kappa


def _ratio_rows(num: np.ndarray, den: np.ndarray) -> np.ndarray:
    out = np.full(num.shape, np.nan)
    np.divide(num, den[:, None], out=out, where=den[:, None] > 0)
    return out


def calibration_ids_sha256(run_ids) -> str:
    """SHA-256 (hex) of the sorted calibration run IDs joined by newlines. Recorded in the stage 2 summary so the
    record shows which set was excluded; marking is refused once the second sheet is drawn, so the set was fixed
    before the agreement was computed."""
    return hashlib.sha256("\n".join(sorted(run_ids)).encode("utf-8")).hexdigest()


def _agreement(rows: list[dict], settings: BootstrapSettings, config: EvalConfig, n_codable: int) -> dict:
    # calibration rows were coded jointly, so they are no independent second coding: left out of the agreement
    # and of the size the rule expects
    all_rows = rows
    n_cal = sum(1 for r in rows if r["_cal"])
    n_cal_second = sum(1 for r in rows if r["_cal"] and r["primary_mode_2"].strip())
    rows = [r for r in rows if not r["_cal"]]
    # second-coder rows whose first code was shown to the second coder (replaced by the next seeded run) are no
    # blind second coding either: left out, with their number and reasons reported
    unblinded = [r for r in rows if r["unblinded_excluded"].strip()]
    n_unb_second = sum(1 for r in unblinded if r["primary_mode_2"].strip())
    reasons = Counter(r["unblinded_excluded"].strip() for r in unblinded)
    rows = [r for r in rows if not r["unblinded_excluded"].strip()]
    sec = [r for r in rows if r["primary_mode_2"].strip()]
    expected = second_coder_size(n_codable - n_cal, config)
    cal_ids = sorted(r["run_id"] for r in all_rows if r["_cal"])
    out = {"n_calibration_excluded": n_cal, "calibration_run_ids_sha256": calibration_ids_sha256(cal_ids), "n_calibration_excluded_with_second_coding": n_cal_second,
           "n_unblinded_excluded": len(unblinded), "n_unblinded_excluded_with_second_coding": n_unb_second,
           "unblinded_excluded_reasons": dict(sorted(reasons.items())),
           "n_second_coded": len(sec), "n_expected_by_rule": expected, "complete": len(sec) >= expected,
           "acceptance_threshold": TBD, "levels": {}}
    if not sec:
        out["note"] = "no second-coded rows"
        return out
    keys = [tuple(r[c] for c in GROUP_COLS) for r in sec]
    order = {g: i for i, g in enumerate(sorted(set(keys)))}
    grp = np.array([order[k] for k in keys])
    G = len(order)
    W = None
    note = None
    if G >= settings.min_groups:
        W = draw_weights(settings, grp, G)[0]
    else:
        note = f"{G} groups among second-coded rows, fewer than {settings.min_groups}: point estimate only"
    out["n_groups"] = G
    cats_mode = list(MODE_NAMES) + [UNCODABLE]
    levels = {
        "mode": (cats_mode, [r["primary_mode"].strip() for r in sec], [r["primary_mode_2"].strip() for r in sec]),
        "check": (list(CHECK_IDS) + ["none", UNCODABLE],
                  [CHECK_OF[r["primary_mode"].strip()] or "none" for r in sec],
                  [UNCODABLE if r["primary_mode_2"].strip() == UNCODABLE else (CHECK_OF[r["primary_mode_2"].strip()] or "none")
                   for r in sec]),
    }
    for name, (cats, c1, c2) in levels.items():
        ix = {c: i for i, c in enumerate(cats)}
        a, b = np.array([ix[c] for c in c1]), np.array([ix[c] for c in c2])
        po, kappa = _agreement_arrays(a, b, len(cats), np.ones((1, len(a))))
        if W is not None:
            po_b, k_b = _agreement_arrays(a, b, len(cats), W)
        pairs = Counter(f"{x}|{y}" for x, y in zip(c1, c2) if x != y)
        out["levels"][name] = {
            "n_agree": int((a == b).sum()), "raw_agreement": _f(po[0]),
            "raw_agreement_ci": _ci(None if W is None else po_b, settings, note),
            "cohens_kappa": _f(kappa[0]),
            "cohens_kappa_ci": _ci(None if W is None else k_b, settings, note),
            "kappa_note": None if not np.isnan(kappa[0]) else "undefined: both coders used one category throughout",
            "disagreement_pairs": dict(sorted(pairs.items()))}
    return out


# ---------------------------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------------------------

def g1c_summary(coded_csv, config: EvalConfig, reserved: frozenset[str], split_cases: frozenset[str]) -> dict:
    """Validate the coded CSV and compute everything. `reserved` and `split_cases` have no defaults on purpose.
    Unset [bootstrap] settings stop here (ConfigUnsetError, naming the key)."""
    settings = config.bootstrap_settings()
    try:
        tau = config.gate1_tau()
    except ConfigUnsetError:
        tau = None
    path = assert_not_sealed(coded_csv)
    all_rows = load_coded(path, reserved, split_cases)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    codable = [r for r in all_rows if r["codable"] == "1"]
    if not codable:
        raise RecordError(f"{path}: no codable rows; nothing to count.")
    hashes = sorted({r["verifier_config_sha256"] for r in codable if r["verifier_config_sha256"].strip()})
    if len(hashes) > 1:
        raise RecordError(f"{path}: the coded runs were checked under {len(hashes)} different verifier configs "
                          "(verifier_config_sha256); one count must come from one frozen config. Code and count "
                          "runs from one verifier config only.")
    t = _Table(codable, tau)
    W = t.draws(settings)
    no_ci = None if W is not None else (f"{t.n_groups} groups, fewer than {settings.min_groups} "
                                       "(bootstrap.min_groups_for_cluster_ci): point estimate only")
    everyone = np.arange(t.n)
    service_only = np.flatnonzero(t.service_wrong)
    pooled = {"all_wrong_runs": _block(t, everyone, W, settings, no_ci, stability=True, alt=True),
              "service_wrong_only": _block(t, service_only, W, settings, no_ci, stability=True, alt=True)}
    models = sorted(set(t.model.tolist()))
    per_model = {m: _block(t, np.flatnonzero(t.model == m), W, settings, no_ci, stability=False, alt=False)
                 for m in models}
    head = pooled["all_wrong_runs"]
    drop, dropped_by_rule, rule_info = uncatchable_mask(t.rows)
    kept = np.flatnonzero(~drop)
    pooled["all_wrong_runs_excluding_uncatchable"] = _block(t, kept, W, settings, no_ci, stability=True, alt=True)
    excl = pooled["all_wrong_runs_excluding_uncatchable"]
    return {
        "summary_version": SUMMARY_VERSION,
        "kind": "g1c_failure_mode_counts",
        "codebook_version": CODEBOOK_VERSION,
        "status": "computed from the coded CSV named by csv_sha256; the mode -> check mapping, sample sizes, tie-break "
                  "and agreement threshold are still pending team sign-off (failure_modes.md section 7)",
        "input": {"csv_sha256": sha, "n_rows": len(all_rows), "n_codable": len(codable),
                  "n_uncodable": len(all_rows) - len(codable), "n_strict_only": int((~t.service_wrong).sum()),
                  "n_ambiguous": int((t.alt >= 0).sum()), "n_cases": len({r["case_id"] for r in codable}),
                  "n_groups": t.n_groups, "models": models,
                  "verifier_config_sha256": sorted({r["verifier_config_sha256"] for r in codable}),
                  "store_schema_version": sorted({r["store_schema_version"] for r in codable})},
        "settings": {"bootstrap": {"n_resamples": settings.n_resamples, "seed": settings.seed,
                                   "percentile_interpolation": settings.interpolation,
                                   "max_undefined_fraction": settings.max_undefined_fraction,
                                   "min_groups_for_cluster_ci": settings.min_groups, "unit": list(GROUP_COLS)},
                     "gate1_tau": tau},
        "mode_to_check": {name: CHECK_OF[name] for name in MODE_NAMES},
        "headline": {"order_full": head["order_full"], "order_actionable": head["order_actionable"],
                     "tie_break": head["tie_break"],
                     "residual_share": head["residual"]["share"], "residual_ci_share": head["residual"]["ci_share"]},
        "uncatchable": {
            "note": "Runs no check can catch (failure_modes.md). The main count (headline) keeps every run and decides; this "
                    "is the same count with those runs removed, reported beside it, with the same bootstrap draws.",
            "rules": [_rule_text(r, rule_info) for r in UNCATCHABLE_RULES],
            "check5_rule": rule_info["check5_rule"],
            "check5_n_without_claimed_fault_type": rule_info["check5_n_without_claimed_fault_type"],
            "n_excluded": int(drop.sum()), "n_excluded_by_rule": dropped_by_rule, "n_kept": int(len(kept)),
            "check_counts_main": {c: head["checks"][c]["count"] for c in CHECK_IDS},
            "check_counts_excluding": ({c: excl["checks"][c]["count"] for c in CHECK_IDS} if len(kept) else None),
            "order_full": None if not len(kept) else excl["order_full"],
            "order_actionable": None if not len(kept) else excl["order_actionable"],
            "residual_share": None if not len(kept) else excl["residual"]["share"],
            "same_order_as_main_full": None if not len(kept) else _same_order(head["order_full"], excl["order_full"]),
            "same_order_as_main_actionable": None if not len(kept) else _same_order(head["order_actionable"],
                                                                                    excl["order_actionable"])},
        "pooled": pooled,
        "per_model": per_model,
        "crosstab_mode_by_auto_check_status": _crosstab(codable),
        "second_coder_agreement": _agreement(codable, settings, config, len(codable)),
        "notes": [
            "Counts are of coded runs, pooled over models, with per-model blocks beside. If the eligible runs were "
            "sampled (more than failure_modes.census_max), they are sample counts, not population counts.",
            "Bootstrap unit: (dataset, system, root_cause_service, fault_type). Groups with no coded wrong run are not in "
            "the file, so the resampling is conditional on a group having at least one coded run.",
            "A check's count is the sum over the modes whose primary check it is; the 'also' checks of a mode (M2 -> "
            "check7) are not counted.",
            "alt_mode sensitivity switches every ambiguous run to its alt_mode, whatever final_mode says.",
        ],
    }


def write_summary(summary: dict, out_path, *, overwrite: bool = False) -> Path:
    out = Path(out_path)
    if out.exists() and not overwrite:
        raise HarnessError(f"{out} already exists; pass overwrite to replace it.")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out
