"""The demo page's results data, read from the committed held-out reports (no recomputation, no labels).

Sources (all committed, aggregates only, no case IDs):
- docs/eval/results/heldout-20261204/: main_study_arms.csv and main_study_curves.csv (the held-out analysis, #152);
- docs/eval/results/heldout-20261205-4_1/main_study_report.md: the same headline plus the separate analyses (retry
  loop, BARO-onset, hidden fault, poisoning with exposure, path sanity), #159.
Every number the page shows comes from these files; this module only parses them.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MAIN = REPO / "docs" / "eval" / "results" / "heldout-20261204"
ROBUST = REPO / "docs" / "eval" / "results" / "heldout-20261205-4_1"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _est(row: dict, metric: str) -> dict | None:
    p = _num(row.get(f"{metric}.point"))
    if p is None:
        return None
    return {"point": p, "lo": _num(row.get(f"{metric}.ci_lo")), "hi": _num(row.get(f"{metric}.ci_hi"))}


def _rows(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def arms() -> list[dict]:
    out = []
    for r in _rows(MAIN / "main_study_arms.csv"):
        out.append({"arm": r["arm"], "variant": r["variant"] or None, "model": r["model_key"],
                    "judge": r["judge_model_key"] or None,
                    **{m: _est(r, m) for m in ("ac1", "coverage", "selective_precision", "precision_over_submitted",
                                                "time_per_case_s")}})
    return out


def curves() -> list[dict]:
    series: dict[tuple, list] = {}
    for r in _rows(MAIN / "main_study_curves.csv"):
        key = (r["arm"], r["variant"] or None)
        series.setdefault(key, []).append({"coverage": _num(r["coverage"]), "precision": _num(r["precision"]),
                                           "accepted": int(float(r["n_accepted"]))})
    return [{"arm": a, "variant": v, "points": sorted(pts, key=lambda p: p["coverage"])}
            for (a, v), pts in series.items()]


def _section(md: str, heading: str) -> str:
    """The text from a heading (any level) to the next heading of the same or a higher level."""
    m = re.search(rf"^(#+) {re.escape(heading)}.*$", md, flags=re.MULTILINE)
    if not m:
        return ""
    level = len(m.group(1))
    rest = md[m.end():]
    nxt = re.search(rf"^#{{1,{level}}} ", rest, flags=re.MULTILINE)
    return rest[: nxt.start()] if nxt else rest


def _tables(text: str) -> list[list[dict]]:
    """Every Markdown table in `text`, as rows of {header: cell}."""
    out, lines = [], text.splitlines()
    i = 0
    while i < len(lines):
        if lines[i].startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1]):
            head = [c.strip() for c in lines[i].strip("|").split("|")]
            rows, i = [], i + 2
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip().replace("**", "") for c in lines[i].strip("|").split("|")]
                rows.append(dict(zip(head, cells)))
                i += 1
            out.append(rows)
        else:
            i += 1
    return out


def robustness() -> dict:
    md = (ROBUST / "main_study_report.md").read_text(encoding="utf-8")
    pick = lambda heading, n=0: (_tables(_section(md, heading)) or [[]])[n]
    poisoning = _tables(_section(md, "Poisoning evaluation"))
    return {"criteria": pick("Success criteria"),
            "retry": pick("Retry loop"),
            "baro_onset": pick("BARO-onset ablation"),
            "hidden_fault": pick("Hidden fault types"),
            "poisoning_rates": poisoning[0] if poisoning else [],
            "poisoning_exposure": poisoning[1] if len(poisoning) > 1 else [],
            "path_sanity": pick("Path-check sanity")}


def results() -> dict:
    return {"arms": arms(), "curves": curves(), **robustness(),
            "cases": 216, "model": "gpt-oss-20b",
            "sources": {"main": MAIN.relative_to(REPO).as_posix(), "robustness": ROBUST.relative_to(REPO).as_posix()}}
