"""Failure-mode coding of wrong sweep runs (task 1.8, rule G1c). Codebook: docs/eval/failure_modes.md.

Owner: Sonika. Dev data only; nothing here reads splits/test* or data/sealed/ (every read goes through the
harness guards), and the D6 reserved cases are skipped before their records are read.

Stage 1 (this module): the mode table, which runs are eligible, which of them are coded (census or seeded
sample), and the coding sheet. The sheet holds only what the coder may see while coding. Everything computed
from the records (check statuses, unseen citations, ...) goes to a separate auto file and is merged in by
`reveal` only for rows whose manual coding has been saved.

Console output of the script built on this is counts only; error messages are redacted of reserved case IDs.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from . import adapters as ad
from .config import EvalConfig
from .correctness import agent_credit
from .errors import ConfigError, HarnessError, RecordError
from .guards import assert_not_sealed, open_text
from .io import Label, Record

CODEBOOK_VERSION = "1"

# ---------------------------------------------------------------------------------------------
# The modes (docs/eval/failure_modes.md section 1). `check` is the check that could catch the mode by
# design; `also` are checks that could catch it in part. Mode -> check mapping: Sonika's draft, Rohit to
# confirm before any coded run is counted (gate1_rules.md G1c).
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Mode:
    code: str
    name: str
    check: str | None            # primary check, or None: no check is expected to catch it
    also: tuple[str, ...] = ()


MODES: tuple[Mode, ...] = (
    Mode("M1", "unsupported_citation", "check1"),
    Mode("M2", "cause_not_anomalous", "check2", ("check7",)),
    Mode("M3", "onset_after_symptom", "check3"),
    Mode("M4", "broken_path", "check4"),
    Mode("M5", "fault_type_mismatch", "check5"),
    Mode("M6", "single_source_only", "check7"),
    Mode("M7", "plausible_neighbor", None),
    Mode("M8", "scope_or_label_issue", None),
)
MODE_NAMES = tuple(m.name for m in MODES)
MODE_BY_NAME = {m.name: m for m in MODES}
CHECK_IDS = ("check1", "check2", "check3", "check4", "check5", "check7")

WRONG_SERVICE = "service"          # service-level AC@1 = 0 (metrics.md section 2), non-service answers included
WRONG_STRICT_ONLY = "strict_only"  # right service, wrong fault type
MAX_SECONDARY = 2

KEY_COLS = ("case_id", "model_key", "repeat", "attempt", "run_id")
GROUP_COLS = ("dataset", "system", "root_cause_service", "fault_type")
MANUAL_COLS = ("primary_mode", "secondary_modes", "ambiguous", "alt_mode", "codable", "coder", "coded_at",
               "evidence_note", "final_mode")
# `calibration` = 1 marks a row coded jointly by both coders while settling the codebook. Such rows are left out
# of the second coder's seeded subset and of the agreement check (docs/eval/failure_modes.md section 4). The
# column is optional on read (a sheet made before it existed has none: every row counts as not calibration).
# `auto_claimed_fault_type` is optional the same way: an auto file made before it existed has none (the uncatchable count
# then falls back to the label-only rule and says so).
# `unblinded_excluded` (a reason, empty = counted) marks a second-coder row whose first code was revealed to the second
# coder before second coding; the agreement check leaves it out (docs/eval/failure_modes.md section 4). `replacement_for`
# (second sheet only) names the run a row was drawn to replace. Both are optional on read: older files have neither.
OPTIONAL_COLS = ("calibration", "auto_claimed_fault_type", "unblinded_excluded", "replacement_for")
SHEET_COLS = KEY_COLS + GROUP_COLS + ("wrongness_level", "calibration") + MANUAL_COLS
AUTO_COLS = ("auto_confidence", "auto_tool_calls_n", "auto_unseen_n", "auto_non_service") + tuple(
    f"auto_{c}_status" for c in CHECK_IDS) + (
    "auto_missing_negative_n", "auto_missing_negative_other_n", "auto_missing_gap_n", "auto_m6_candidate",
    "auto_claimed_fault_type")
SECOND_COLS = ("primary_mode_2", "coder_2", "unblinded_excluded")
VERSION_COLS = ("codebook_version", "verifier_config_sha256", "store_schema_version")
FINAL_COLS = SHEET_COLS + SECOND_COLS + AUTO_COLS + VERSION_COLS
NEGATIVE_MARK = "(negative finding)"        # metrics.md section 12.5: appears inside the item, not at its end
ROOT_CAUSE_SIDE = "root-cause "             # check 3 starts a root-cause-side item with "root-cause onset for ..."


def classify_missing(item: str) -> str:
    """'negative' (root-cause side: evidence for M2), 'negative_other' (a quiet symptom or an item with no
    side: says nothing about whether the blamed service was anomalous, so not M2 evidence) or 'gap'."""
    if NEGATIVE_MARK not in item:
        return "gap"
    return "negative" if item.lstrip().startswith(ROOT_CAUSE_SIDE) else "negative_other"


QUIET_FAMILIES = "quiet families "         # check 7's single item for its quiet families (check7.py, negative())
ONE_SUPPORTING = ", besides the onset in ["  # check 7 writes this only when some family supports


def m2_evidence_present(row: dict) -> bool | None:
    """M2 (cause not anomalous) evidence is present or absent, never a count: check 2's and check 7's items
    can repeat the same quiet metric (metrics.md section 12.5). None when there was no verdict record."""
    n = row.get("auto_missing_negative_n", "")
    return None if n == "" else int(n) > 0


def m6_candidate(check7_status: str | None, missing_evidence: Iterable) -> bool | None:
    """M6 (single source only) evidence from check 7, read together with its status. Only a check 7 abstain
    whose one "quiet families [...] for X ... besides the onset in [...]" item is present is a candidate: it
    means one family supports and at least one other is quiet. A pass with a quiet family (two or more
    families support) is not, nor is an abstain with no support (the item has no "besides"), nor a fail.
    None when there is no check 7 status."""
    if not check7_status:
        return None
    items = [i for i in missing_evidence if isinstance(i, str) and i.lstrip().startswith(QUIET_FAMILIES)]
    return check7_status == "abstain" and len(items) == 1 and ONE_SUPPORTING in items[0]


# ---------------------------------------------------------------------------------------------
# Reading records, with the D6 reserved cases skipped before they are read
# ---------------------------------------------------------------------------------------------

def redact(message: str, reserved: Iterable[str]) -> str:
    """Remove reserved case IDs from a message (file names carry case IDs)."""
    for cid in sorted(reserved, key=len, reverse=True):
        message = message.replace(cid, "<reserved>")
    return message


@dataclass
class Loaded:
    records: list[Record]
    skipped_reserved_files: int = 0      # skipped by file name or case folder, never opened
    skipped_reserved_records: int = 0    # opened, but the record's case is reserved: dropped
    skipped_not_agent: int = 0           # other JSON (manifest, judge runs, ...): not agent runs
    skipped_not_in_split: int = 0


def _files(path) -> list[Path]:
    p = assert_not_sealed(path)
    if p.is_dir():
        files = sorted(f for f in p.rglob("*.json") if f.is_file())
    elif p.is_file():
        files = [p]
    else:
        raise RecordError(f"{path} does not exist.")
    for f in files:
        assert_not_sealed(f)
    return files


def load_non_reserved(paths, reserved: frozenset[str], split_cases: frozenset[str], *,
                      want: str) -> Loaded:
    """Records of `want` ('agent_run' or 'verdict') for cases in the split and not reserved.

    A file is not opened if its name starts with a reserved case ID (`<case_id>.json`, `<case_id>.r2.json`) or if
    any folder between the given path and the file is named for one (`<case_id>/<run_id>.a1.opspilot.json`).
    A record that still names a reserved case is dropped after reading. Nothing is printed.
    """
    if isinstance(paths, (str, Path)):
        paths = [paths]
    out = Loaded([])
    for path in paths:
        for f in _files(path):
            base = Path(path)
            rel = f.relative_to(base) if base.is_dir() else Path(f.name)
            if f.name.split(".")[0] in reserved or any(part in reserved for part in rel.parts[:-1]):
                out.skipped_reserved_files += 1
                continue
            try:
                with open_text(f) as fh:
                    data = json.load(fh)
            except json.JSONDecodeError as e:
                raise RecordError(f"{f}: not valid JSON ({e}).") from e
            if not isinstance(data, dict):
                out.skipped_not_agent += 1
                continue
            is_agent = data.get("record_type") == "agent_run"
            is_verdict = {"arm", "verdict", "checks", "diagnosis"} <= data.keys()
            if (want == "agent_run" and not is_agent) or (want == "verdict" and not is_verdict):
                out.skipped_not_agent += 1
                continue
            case = data.get("case_id")
            if case in reserved:
                out.skipped_reserved_records += 1
                continue
            if case not in split_cases:
                out.skipped_not_in_split += 1
                continue
            out.records.append(Record(str(f), data))
    return out


# ---------------------------------------------------------------------------------------------
# Eligible runs
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class EligibleRun:
    case_id: str
    model_key: str
    repeat: int
    attempt: int
    run_id: str
    dataset: str
    system: str
    root_cause_service: str
    fault_type: str
    wrongness_level: str
    non_service: bool

    def key(self) -> tuple:
        return (self.case_id, self.model_key, self.repeat, self.attempt, self.run_id)


@dataclass
class Eligibility:
    eligible: list[EligibleRun]
    not_submitted: dict[str, int]        # status -> count (first-pass runs that are not diagnoses)
    n_first_pass: int
    n_correct: int                       # submitted, right service and right fault type


def eligible_runs(runs: list[ad.AgentRun], answers: Mapping[str, ad.Answer], labels: Mapping[str, Label],
                  valid: Mapping[str, frozenset[str]]) -> Eligibility:
    """Wrong first-pass runs: attempt 1, repeat 1, submitted, service-level AC@1 = 0, or right service with the
    wrong fault type (tagged strict_only). Non-submitted runs are counted by status, not coded."""
    elig: list[EligibleRun] = []
    not_sub: dict[str, int] = {}
    n_first = n_correct = 0
    for r in sorted(runs, key=lambda r: (r.case_id, r.model_key, r.run_id)):
        if r.attempt != 1 or r.repeat != 1:
            continue
        n_first += 1
        if r.status != "submitted":
            not_sub[r.status] = not_sub.get(r.status, 0) + 1
            continue
        lab = labels[r.case_id]
        credit = agent_credit(answers[r.run_id], lab, valid[r.case_id])
        if credit.ac1 == 1.0 and credit.ac1_strict == 1.0:
            n_correct += 1
            continue
        level = WRONG_STRICT_ONLY if credit.ac1 == 1.0 else WRONG_SERVICE
        elig.append(EligibleRun(r.case_id, r.model_key, r.repeat, r.attempt, r.run_id, lab.dataset, lab.system,
                                lab.root_cause_service, lab.fault_type, level, credit.non_service))
    return Eligibility(elig, not_sub, n_first, n_correct)


# ---------------------------------------------------------------------------------------------
# Census or seeded sample
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SelectionSettings:
    census_max: int       # code every eligible run if there are at most this many
    sample_size: int      # otherwise a seeded sample of this size, stratified by model_key


def selection_settings(config: EvalConfig) -> SelectionSettings:
    def pos_int(key):
        v = config.require(key)
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ConfigError(f"{config.source}: {key} must be an integer >= 1, got {v!r}.")
        return v
    return SelectionSettings(pos_int("failure_modes.census_max"), pos_int("failure_modes.sample_size"))


def _rank(seed: int, *parts) -> int:
    """SHA-256 of the JSON encoding, read as an integer: the same rule as the D6 draw (the order of the
    input and the Python version do not matter)."""
    return int.from_bytes(hashlib.sha256(json.dumps([seed, *parts]).encode("ascii")).digest(), "big")


def allocate(sizes: Mapping[str, int], n: int) -> dict[str, int]:
    """Proportional allocation of `n` over strata (largest remainder; ties by stratum name), each at most its size."""
    total = sum(sizes.values())
    if n >= total:
        return dict(sizes)
    quota = {k: v * n // total for k, v in sizes.items()}
    rem = sorted(sizes, key=lambda k: (-(sizes[k] * n % total), k))
    for k in rem[: n - sum(quota.values())]:
        quota[k] += 1
    return quota


def select_runs(eligible: list[EligibleRun], config: EvalConfig) -> tuple[list[EligibleRun], str]:
    """(runs to code, 'census' | 'sample'). The seed (`failure_modes.seed`) is read only when sampling."""
    s = selection_settings(config)
    if len(eligible) <= s.census_max:
        return list(eligible), "census"
    seed = config.require("failure_modes.seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ConfigError(f"{config.source}: failure_modes.seed must be a non-negative integer, got {seed!r}.")
    by_model: dict[str, list[EligibleRun]] = {}
    for r in eligible:
        by_model.setdefault(r.model_key, []).append(r)
    quota = allocate({k: len(v) for k, v in by_model.items()}, s.sample_size)
    chosen: list[EligibleRun] = []
    for model, rs in by_model.items():
        ranked = sorted(rs, key=lambda r: (_rank(seed, model, r.case_id), r.case_id))
        chosen.extend(ranked[: quota[model]])
    return sorted(chosen, key=lambda r: r.key()), "sample"


# ---------------------------------------------------------------------------------------------
# Auto columns (records only; hidden from the coder until the manual coding is saved)
# ---------------------------------------------------------------------------------------------

def auto_values(run: EligibleRun, run_rec: dict, verdict_rec: dict | None) -> dict[str, str]:
    """Everything the coder must not see while coding. Check 4, 5 and 7 statuses are read from a verdict
    record when one lists them; nothing is run here, so a missing check is an empty cell."""
    diag = run_rec.get("diagnosis") or {}
    conf = (diag.get("root_cause") or {}).get("confidence")
    calls = run_rec.get("tool_calls_used")
    if calls is None:
        calls = len(run_rec.get("tool_calls") or [])
    row = {"auto_confidence": "" if conf is None else repr(float(conf)),
           "auto_tool_calls_n": str(calls),
           "auto_unseen_n": str(len(run_rec.get("cited_but_unseen_evidence_ids") or [])),
           "auto_non_service": "1" if run.non_service else "0"}
    statuses = {c["check_id"]: c["status"] for c in (verdict_rec or {}).get("checks", [])}
    for c in CHECK_IDS:
        row[f"auto_{c}_status"] = statuses.get(c, "")
    # record level (the union, once per item; metrics.md section 12.5), never the per-check lists
    items = (verdict_rec or {}).get("missing_evidence") or []
    kinds = [classify_missing(i) if isinstance(i, str) else "gap" for i in items]
    for col, kind in (("auto_missing_negative_n", "negative"), ("auto_missing_negative_other_n", "negative_other"),
                      ("auto_missing_gap_n", "gap")):
        row[col] = str(kinds.count(kind)) if verdict_rec is not None else ""
    m6 = m6_candidate(statuses.get("check7"), items)
    row["auto_m6_candidate"] = "" if m6 is None else ("1" if m6 else "0")
    # the diagnosis's own root_cause.fault_type (run record); hidden while coding like the other auto values
    claimed = (diag.get("root_cause") or {}).get("fault_type")
    row["auto_claimed_fault_type"] = "" if claimed is None else str(claimed)
    return row


def verdict_for_run(verdicts: Iterable[Record]) -> dict[str, dict]:
    """Opspilot-arm main-variant verdict record by diagnosis run_id. Two records for one run is an error."""
    out: dict[str, dict] = {}
    for rec in verdicts:
        d = rec.data
        if d.get("arm") != "opspilot" or d.get("variant") not in (None, ""):
            continue
        rid = (d.get("diagnosis") or {}).get("run_id")
        if rid in out:
            raise RecordError("two opspilot verdict records for one agent run_id.")
        out[rid] = d
    return out


# ---------------------------------------------------------------------------------------------
# Sheet files
# ---------------------------------------------------------------------------------------------

def _write_csv(path: Path, cols: tuple[str, ...], rows: Iterable[Mapping[str, str]], *, overwrite=False) -> int:
    path = Path(path)
    if path.exists() and not overwrite:
        raise HarnessError(f"{path} already exists; refusing to overwrite (it may hold coding work).")
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="raise")
        w.writeheader()
        for r in rows:
            w.writerow(r)
            n += 1
    return n


def _read_csv(path, cols: tuple[str, ...]) -> list[dict[str, str]]:
    with open_text(path, newline="") as fh:
        rd = csv.DictReader(fh)
        missing = [c for c in cols if c not in (rd.fieldnames or []) and c not in OPTIONAL_COLS]
        if missing:
            raise RecordError(f"{path}: missing column(s) {missing}.")
        rows = list(rd)
    for r in rows:
        for c in OPTIONAL_COLS:
            if c in cols:                      # only the columns this file is meant to have
                r.setdefault(c, "")
    return rows


def _key_of(row: Mapping[str, str]) -> tuple:
    return tuple(row[c] for c in KEY_COLS)


def sheet_row(r: EligibleRun) -> dict[str, str]:
    row = {"case_id": r.case_id, "model_key": r.model_key, "repeat": str(r.repeat), "attempt": str(r.attempt),
           "run_id": r.run_id, "dataset": r.dataset, "system": r.system,
           "root_cause_service": r.root_cause_service, "fault_type": r.fault_type,
           "wrongness_level": r.wrongness_level, "calibration": ""}
    row.update({c: "" for c in MANUAL_COLS})
    return row


AUTO_FILE_COLS = KEY_COLS + AUTO_COLS + ("verifier_config_sha256", "store_schema_version")


def auto_file_rows(chosen: list[EligibleRun], run_recs: Mapping[str, dict],
                   verdicts: Mapping[str, dict]) -> list[dict[str, str]]:
    rows = []
    for r in chosen:
        a = auto_values(r, run_recs[r.run_id], verdicts.get(r.run_id))
        a.update(dict(zip(KEY_COLS, map(str, r.key()))))
        a["verifier_config_sha256"] = ((verdicts.get(r.run_id) or {}).get("versions") or {}).get(
            "verifier_config_sha256", "")
        a["store_schema_version"] = str(run_recs[r.run_id].get("store_schema_version", ""))
        rows.append(a)
    return rows


def write_sheets(chosen: list[EligibleRun], run_recs: Mapping[str, dict], verdicts: Mapping[str, dict],
                 sheet_path, auto_path) -> int:
    """The coding sheet (manual columns only) and the auto file. Neither is overwritten."""
    _write_csv(sheet_path, SHEET_COLS, (sheet_row(r) for r in chosen))
    return _write_csv(auto_path, AUTO_FILE_COLS, auto_file_rows(chosen, run_recs, verdicts))


def write_auto_only(chosen: list[EligibleRun], run_recs: Mapping[str, dict], verdicts: Mapping[str, dict],
                    sheet_path, auto_path, *, overwrite=False) -> int:
    """Regenerate the auto file alone (e.g. once verdict records exist), for the rows already in the coding sheet.

    The coding sheet is only read for its run keys, never written, and nothing from it is printed. The sampling is
    seeded, so `chosen` must be exactly the sheet's rows; if it is not (a different sweep directory, split, seed or
    config), nothing is written. The message gives counts only, never case or run IDs."""
    sheet_keys = {_key_of(r) for r in _read_csv(sheet_path, KEY_COLS)}
    new_keys = {tuple(map(str, r.key())) for r in chosen}
    if sheet_keys != new_keys:
        raise HarnessError(
            f"the sample drawn now ({len(new_keys)} runs) is not the sheet's ({len(sheet_keys)} runs): "
            f"{len(new_keys - sheet_keys)} drawn now are not in the sheet, {len(sheet_keys - new_keys)} in the sheet "
            "were not drawn. Refusing to write the auto file; check --sweep, --split, the seed and the config.")
    rows = auto_file_rows(chosen, run_recs, verdicts)          # built before the file is opened
    return _write_csv(auto_path, AUTO_FILE_COLS, rows, overwrite=overwrite)


DEFAULT_SECOND_NAME = "second_sheet_v1.csv"


def second_sheet_drawn(sheet_path, second_path=None) -> bool:
    """True once the second coder's sheet has been drawn: its file exists (default: next to the sheet), or any row of
    the sheet carries primary_mode_2 or coder_2."""
    sheet_path = Path(sheet_path)
    second = Path(second_path) if second_path is not None else sheet_path.parent / DEFAULT_SECOND_NAME
    if second.exists():
        return True
    with open_text(sheet_path, newline="") as fh:
        return any((r.get(c) or "").strip() for r in csv.DictReader(fh) for c in SECOND_COLS)


def mark_calibration(sheet_path, run_ids: Iterable[str], second_path=None) -> int:
    """Set calibration = 1 on the sheet rows with these run IDs (adds the column if the sheet has none), in place.
    Every other cell is kept as it is. An ID that is not in the sheet stops everything (nothing is written); the
    message gives the count only. Refuses, writing nothing, once the second coder's sheet has been drawn (the
    calibration set must be fixed before the second draw). Returns the number of rows now marked."""
    if second_sheet_drawn(sheet_path, second_path):
        raise HarnessError("the second coder's sheet has already been drawn (its file exists, or a row has "
                           "primary_mode_2 or coder_2); calibration rows must be marked before it. Nothing written.")
    ids = set(run_ids)
    rows = _read_csv(sheet_path, SHEET_COLS)
    present = {r["run_id"] for r in rows}
    if ids - present:
        raise HarnessError(f"{len(ids - present)} of the {len(ids)} run ID(s) given are not in the sheet; nothing written.")
    for i, r in enumerate(rows, start=2):
        is_calibration(r, f"sheet row {i}")                    # an invalid value stops here, before any write
        if r["run_id"] in ids:
            r["calibration"] = "1"
    _write_csv(sheet_path, SHEET_COLS, rows, overwrite=True)
    return sum(1 for r in rows if r["calibration"].strip() == "1")


def is_calibration(row: Mapping[str, str], where: str) -> bool:
    v = (row.get("calibration") or "").strip()
    if v not in ("", "0", "1"):
        raise RecordError(f"{where}: calibration must be empty, 0 or 1 (got {v!r}).")
    return v == "1"


# ---------------------------------------------------------------------------------------------
# Validating saved coding, and the reveal
# ---------------------------------------------------------------------------------------------

def _split_modes(text: str) -> list[str]:
    return [t.strip() for t in text.split(";") if t.strip()]


def validate_manual(row: Mapping[str, str], where: str) -> bool:
    """True if the row's manual coding is saved (valid), False if it is still blank. Anything half-done or
    invalid raises, naming the row number, never the case."""
    primary = row["primary_mode"].strip()
    codable = row["codable"].strip()
    if not primary and not codable:
        return False
    if codable not in ("0", "1"):
        raise RecordError(f"{where}: codable must be 0 or 1 once a row is coded (got {codable!r}).")
    if not row["coder"].strip():
        raise RecordError(f"{where}: coder is empty.")
    if codable == "0":
        if primary:
            raise RecordError(f"{where}: codable = 0 but primary_mode is set.")
        if not row["evidence_note"].strip():
            raise RecordError(f"{where}: codable = 0 needs an evidence_note saying why.")
        return True
    if primary not in MODE_BY_NAME:
        raise RecordError(f"{where}: primary_mode {primary!r} is not one of {MODE_NAMES}.")
    sec = _split_modes(row["secondary_modes"])
    if len(sec) > MAX_SECONDARY or any(s not in MODE_BY_NAME or s == primary for s in sec) or len(set(sec)) != len(sec):
        raise RecordError(f"{where}: secondary_modes must be at most {MAX_SECONDARY} distinct modes from the list, "
                          "not the primary.")
    amb = row["ambiguous"].strip()
    if amb not in ("0", "1"):
        raise RecordError(f"{where}: ambiguous must be 0 or 1.")
    alt = row["alt_mode"].strip()
    if amb == "1" and (alt not in MODE_BY_NAME or alt == primary):
        raise RecordError(f"{where}: ambiguous = 1 needs an alt_mode that is a different mode.")
    if amb == "0" and alt:
        raise RecordError(f"{where}: alt_mode is set but ambiguous = 0.")
    if not row["coded_at"].strip():
        raise RecordError(f"{where}: coded_at is empty.")
    final = row["final_mode"].strip()
    if final and final not in MODE_BY_NAME:
        raise RecordError(f"{where}: final_mode {final!r} is not one of {MODE_NAMES}.")
    return True


def reveal(sheet_path, auto_path, out_path, second_path=None, *, overwrite=False) -> dict[str, int]:
    """coding_v1.csv: the sheet, with the auto columns filled in **only for rows whose manual coding is saved**.
    Rows still blank keep empty auto cells, so the file can be rebuilt as coding goes on (`overwrite=True`)."""
    sheet = _read_csv(sheet_path, SHEET_COLS)
    auto = {_key_of(r): r for r in _read_csv(auto_path, KEY_COLS + AUTO_COLS)}
    second: dict[tuple, dict] = {}
    if second_path is not None:
        for i, r in enumerate(_read_csv(second_path, KEY_COLS + SECOND_COLS), start=2):
            p2 = r["primary_mode_2"].strip()
            if p2 and p2 not in MODE_BY_NAME and p2 != "uncodable":
                raise RecordError(f"second sheet row {i}: primary_mode_2 {p2!r} is not one of {MODE_NAMES}.")
            if p2 and not r["coder_2"].strip():
                raise RecordError(f"second sheet row {i}: coder_2 is empty.")
            second[_key_of(r)] = r
    if len({_key_of(r) for r in sheet}) != len(sheet):
        raise RecordError(f"{sheet_path}: duplicate run in the sheet.")
    out_rows, n_saved = [], 0
    for i, row in enumerate(sheet, start=2):
        saved = validate_manual(row, f"sheet row {i}")
        k = _key_of(row)
        if k not in auto:
            raise RecordError(f"sheet row {i}: no matching row in the auto file.")
        out = {c: row[c] for c in SHEET_COLS}
        out.update({c: "" for c in SECOND_COLS + AUTO_COLS + VERSION_COLS})
        if saved:
            n_saved += 1
            out.update({c: auto[k][c] for c in AUTO_COLS})
            out["codebook_version"] = CODEBOOK_VERSION
            out["verifier_config_sha256"] = auto[k].get("verifier_config_sha256", "")
            out["store_schema_version"] = auto[k].get("store_schema_version", "")
            if k in second:
                out["primary_mode_2"] = second[k]["primary_mode_2"].strip()
                out["coder_2"] = second[k]["coder_2"].strip()
                out["unblinded_excluded"] = second[k]["unblinded_excluded"].strip()
        out_rows.append(out)
    _write_csv(Path(out_path), FINAL_COLS, out_rows, overwrite=overwrite)
    return {"rows": len(out_rows), "saved": n_saved, "pending": len(out_rows) - n_saved}


def second_coder_size(n_coded: int, config: EvalConfig) -> int:
    """Rule: ceil(second_coder_fraction * n_coded), at least second_coder_min, never more than n_coded."""
    frac = config.require("failure_modes.second_coder_fraction")
    mn = config.require("failure_modes.second_coder_min")
    if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not 0 < frac <= 1:
        raise ConfigError(f"{config.source}: failure_modes.second_coder_fraction must be in (0, 1], got {frac!r}.")
    if isinstance(mn, bool) or not isinstance(mn, int) or mn < 1:
        raise ConfigError(f"{config.source}: failure_modes.second_coder_min must be an integer >= 1, got {mn!r}.")
    return min(n_coded, max(mn, math.ceil(frac * n_coded)))


def _second_coder_order(sheet_path, config: EvalConfig) -> tuple[list[dict[str, str]], int]:
    """(the saved, codable, non-calibration rows in the seeded second-coder order, the subset size n). The first n are
    the draw; `replace_second_coder_row` takes later ones in this same order. The rank depends on the seed and the run
    ID only, so the order of any two rows does not change if other rows are coded or left out."""
    seed = config.require("failure_modes.seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ConfigError(f"{config.source}: failure_modes.seed must be a non-negative integer, got {seed!r}.")
    rows = _read_csv(sheet_path, SHEET_COLS)
    saved = [r for i, r in enumerate(rows, start=2)
             if validate_manual(r, f"sheet row {i}") and r["codable"] == "1" and not is_calibration(r, f"sheet row {i}")]
    n = second_coder_size(len(saved), config)
    saved.sort(key=lambda r: (_rank(seed, "second", r["run_id"]), r["run_id"]))
    return saved, n


def _second_row(r: Mapping[str, str], replacement_for: str = "") -> dict[str, str]:
    return {**{c: r[c] for c in KEY_COLS + GROUP_COLS + ("wrongness_level",)},
            "primary_mode_2": "", "coder_2": "", "unblinded_excluded": "", "replacement_for": replacement_for}


def second_coder_rows(sheet_path, config: EvalConfig) -> list[dict[str, str]]:
    """The rows for the second coder: a seeded random subset of the saved, codable rows that are not calibration
    rows (size by `second_coder_size` over those rows, seed `failure_modes.seed`), with key, group and wrongness
    only: no mode, no note, no auto column."""
    saved, n = _second_coder_order(sheet_path, config)
    return [_second_row(r) for r in sorted(saved[:n], key=_key_of)]


SECOND_SHEET_COLS = KEY_COLS + GROUP_COLS + ("wrongness_level",) + SECOND_COLS + ("replacement_for",)


def count_calibration(sheet_path) -> int:
    """Calibration rows in the sheet (saved or not), for reporting how many a draw leaves out."""
    return sum(1 for i, r in enumerate(_read_csv(sheet_path, SHEET_COLS), start=2)
               if is_calibration(r, f"sheet row {i}"))


def write_second_sheet(sheet_path, out_path, config: EvalConfig) -> int:
    return _write_csv(out_path, SECOND_SHEET_COLS, second_coder_rows(sheet_path, config))


def replace_second_coder_row(sheet_path, second_path, run_id: str, reason: str, config: EvalConfig) -> dict[str, int]:
    """Replace a second-coder row that is no longer blind (its first code was revealed to the second coder before
    second coding). Two things, written together or not at all:

    1. the row `run_id` gets `unblinded_excluded = reason`: the agreement check leaves it out (its cells are kept);
    2. the next run in the seeded second-coder order (the same seed and ranking as the original draw, calibration
       rows and every run already in the second sheet skipped) is appended, so the number of counted rows stays at
       the drawn size.

    Refuses, writing nothing, if the reason is empty or contains the run ID, if the run is not in the second sheet, if
    it is already excluded (its replacement exists; the message says whether that replacement is coded), or if no
    run is left to draw. Messages and the return value hold counts only, never run IDs."""
    if not reason.strip():
        raise HarnessError("replace needs a non-empty --reason.")
    if run_id in reason:
        raise HarnessError("the reason must not contain the run ID (stage 2 reports reasons, and reports hold no IDs).")
    rows = _read_csv(second_path, SECOND_SHEET_COLS)
    target = next((r for r in rows if r["run_id"] == run_id), None)
    if target is None:
        raise HarnessError(f"the run given is not in the second sheet ({len(rows)} rows); nothing written.")
    if target["unblinded_excluded"].strip():
        done = any(r["replacement_for"] == run_id and r["primary_mode_2"].strip() for r in rows)
        raise HarnessError("the run given is already excluded and replaced"
                           + ("; its replacement has already been coded" if done else "")
                           + "; nothing written.")
    saved, _ = _second_coder_order(sheet_path, config)
    drawn = {r["run_id"] for r in rows}
    nxt = next((r for r in saved if r["run_id"] not in drawn), None)
    if nxt is None:
        raise HarnessError("no run is left in the seeded second-coder order to replace it; nothing written.")
    target["unblinded_excluded"] = reason.strip()
    new_rows = rows + [_second_row(nxt, replacement_for=run_id)]
    _write_csv(second_path, SECOND_SHEET_COLS, new_rows, overwrite=True)
    return {"rows": len(new_rows), "excluded": sum(1 for r in new_rows if r["unblinded_excluded"].strip()),
            "counted": sum(1 for r in new_rows if not r["unblinded_excluded"].strip())}
