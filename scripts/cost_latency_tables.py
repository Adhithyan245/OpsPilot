"""Section 8's tables (docs/report/08_cost_and_latency.md) from a sweep folder and the main-study report.

    python scripts/cost_latency_tables.py --sweep data/runs/<sweep_id> [--report reports/<name>/main_study_report.json]
                                          [--out reports/<name>/section8_tables.md]

Table 8.1 (what was spent) is counted here, from the sweep's own files. It covers EVERY call logged in the folder
(attempt 1, retries logged there, abandoned runs), for the whole folder, not only the report's case list; its
"model-call time" is model calls alone (no tool time), so it is not comparable with 8.2's time per case:
  <sweep>/cost_log.jsonl and <sweep>/judge/cost_log.jsonl (one line per model call, rule 7.3),
  <sweep>[/judge]/abandoned/index.jsonl (runs set aside on resume, D16 (5)(b)) and cost_log.cutoff-*.txt files.
Tables 8.2 and 8.3 are not recomputed: they are read from the frozen harness's report (scripts/main_study.py), so
the numbers come from one place.
  8.2 time per case: the report's `time_per_case_s` per arm, with its 95% cluster CI.
  8.3 time per accepted diagnosis: the harness computes it with an interval, but the frozen report does not export
      it, so its point estimate is derived exactly as time per case / coverage (= total time / N divided by
      accepted / N; metrics.md §12.4). Point estimates only.
      An arm that accepts nothing has no value, not 0.

It reads no label, makes no model call and writes only --out. It works on a dev or a held-out sweep folder; for a
held-out one it reads only the files the agent wrote, never splits/ or data/sealed/.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

CUT_SENTINEL = "cut_cost_line"


def read_jsonl(path: Path) -> list[dict]:
    """Every complete line; a cut-off LAST line is skipped (CostLog.entries' rule), any other bad line raises."""
    if not path.is_file():
        return []
    lines = [ln for ln in path.read_text(encoding="utf-8").split("\n") if ln.strip()]
    out = []
    for i, ln in enumerate(lines):
        try:
            out.append(json.loads(ln))
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                break
            raise
    return out


def spend(folder: Path, role: str) -> dict:
    """One row of Table 8.1 for one cost log (the agent's or the judge's)."""
    calls = read_jsonl(folder / "cost_log.jsonl")
    idx = read_jsonl(folder / "abandoned" / "index.jsonl")
    costs = [c.get("cost_usd") for c in calls]
    lat = [c.get("latency_s") for c in calls]
    return {"role": role, "folder": folder.as_posix(), "model_calls": len(calls),
            "runs": len({c.get("run_id") for c in calls if c.get("run_id")}),
            "spend_usd": None if any(c is None for c in costs) else round(sum(costs), 6),
            "unpriced_calls": sum(c is None for c in costs),
            "model_call_time_s": None if any(v is None for v in lat) else round(sum(lat), 1),
            "by_model": _by_model(calls),
            "abandoned_runs": sum(1 for e in idx if e.get("run_id") != CUT_SENTINEL),
            "abandoned_model_calls": sum(int(e.get("n_model_calls") or 0) for e in idx if e.get("run_id") != CUT_SENTINEL),
            "cut_cost_lines": _unique_cuts(idx),
            "cutoff_files": len(list(folder.glob("cost_log.cutoff-*.txt")))}


def _unique_cuts(idx: list[dict]) -> int:
    """Cut-off cost-log fragments, one per distinct SHA-256 (a crash between logging a fragment and cutting it logs
    the same fragment again on the next resume); an entry without a hash counts on its own."""
    seen, n = set(), 0
    for e in idx:
        if e.get("run_id") != CUT_SENTINEL:
            continue
        h = e.get("sha256")
        if h is None:
            n += 1
        elif h not in seen:
            seen.add(h)
            n += 1
    return n


def _by_model(calls: list[dict]) -> dict:
    out: dict[str, int] = {}
    for c in calls:
        k = c.get("model_key") or "?"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


# What the report's "coverage" means per arm (adapters.py): the agent alone accepts every submitted diagnosis, and a
# ranker or chance "accepts" every case it ranks.
COVERAGE_MEANS = {"agent_alone": ("share submitted", "time per submitted diagnosis"),
                  "baro": ("share ranked", "time per ranked case"),
                  "baro_multisource": ("share ranked", "time per ranked case"),
                  "chance": ("share ranked", "time per ranked case")}


def arm_times(report: dict) -> list[dict]:
    """Tables 8.2 and 8.3 rows from the report's arms (no recomputation)."""
    rows = []
    for a in report.get("arms", []):
        m = a.get("metrics", {})
        t, cov = m.get("time_per_case_s") or {}, m.get("coverage") or {}
        tp, cp = t.get("point"), cov.get("point")
        per_acc = None if tp is None or not cp else tp / cp
        cov_label, per_label = COVERAGE_MEANS.get(a.get("arm"), ("coverage", "time per accepted diagnosis"))
        rows.append({"coverage_means": cov_label, "per_accepted_means": per_label,
                     "model_key": a.get("model_key"), "arm": a.get("arm"), "variant": a.get("variant"),
                     "judge_model_key": a.get("judge_model_key"),
                     "time_per_case_s": tp, "ci_lo": t.get("ci_lo"), "ci_hi": t.get("ci_hi"), "time_note": t.get("note"),
                     "coverage": cp, "time_per_accepted_s": per_acc,
                     "per_accepted_note": None if per_acc is not None else
                     ("the arm accepted nothing" if cp == 0 else "time per case or coverage not computed")})
    return rows


def _f(v, d=1):
    return "n/a" if v is None else f"{v:,.{d}f}"


def render(spends: list[dict], times: list[dict] | None, report_path: Path | None, final_test) -> str:
    L = ["# Section 8 tables", "",
         "Generated by `scripts/cost_latency_tables.py` from the sweep's cost logs and abandoned index"
         + (f" and `{report_path.as_posix()}`" if report_path else "") + ". No label was read.", ""]
    if final_test is not None:
        L += [f"Report: `final_test = {final_test}` ({'held-out' if final_test else 'dev'}).", ""]
    L += ["## Table 8.1: what was spent", "",
          ("| Role | Model calls | Runs | Spend (USD) | Model-call time (s) | Abandoned runs (their calls) | "
           "Cut-off cost lines | Calls by model |"),
          "|---|---:|---:|---:|---:|---:|---:|---|"]
    for s in spends:
        spend_txt = _f(s["spend_usd"], 2) + (f" ({s['unpriced_calls']} unpriced)" if s["unpriced_calls"] else "")
        L.append(f"| {s['role']} | {s['model_calls']:,} | {s['runs']:,} | {spend_txt} | {_f(s['model_call_time_s'])} | "
                 f"{s['abandoned_runs']} ({s['abandoned_model_calls']}) | {s['cut_cost_lines']} | "
                 + ", ".join(f"{k} {v:,}" for k, v in s["by_model"].items()) + " |")
    L += ["", ("**Scope:** every model call logged in the folder (attempt 1, any retries logged there, and abandoned "
               "runs), for the whole folder, not only the report's case list. **Model-call time** is the model calls "
               "alone (no tool time), so it is not comparable with Table 8.2's time per case. Every roster model is "
               "priced at $0 (D8), so the spend is $0 by construction; a non-zero or unpriced figure would be a "
               "finding. Abandoned runs (interrupted, or stopped by the budget; D16 (5)(b)) keep their calls in the "
               "count (rule 7.3). Cut-off cost lines are counted once per distinct fragment (SHA-256)."), ""]
    if times is None:
        L += ["Tables 8.2 and 8.3 need `--report` (the main-study report).", ""]
        return "\n".join(L) + "\n"
    L += ["## Table 8.2: time per case (s), per arm", "",
          "| Model | Arm | Variant | Judge | Time per case | 95% CI | Note |", "|---|---|---|---|---:|---|---|"]
    for r in times:
        ci = "n/a" if r["ci_lo"] is None else f"[{_f(r['ci_lo'])}, {_f(r['ci_hi'])}]"
        L.append(f"| {r['model_key']} | {r['arm']} | {r['variant'] or ''} | {r['judge_model_key'] or ''} | "
                 f"{_f(r['time_per_case_s'])} | {ci} | {r['time_note'] or ''} |")
    L += ["", ("Times are `latency_s`, measured with `time.perf_counter()`, which on macOS does not advance while the "
               "machine sleeps: any sleep during the runs is not in these times. The judge arm's time per case is the "
               "agent's plus the judge's (the frozen report has no judge-only figure)."), ""]
    L += ["## Table 8.3: time per accepted diagnosis (s), per arm (point estimates)", "",
          "| Model | Arm | Variant | Judge | Coverage (meaning) | Time per accepted (meaning) | Note |",
          "|---|---|---|---|---:|---:|---|"]
    for r in times:
        L.append(f"| {r['model_key']} | {r['arm']} | {r['variant'] or ''} | {r['judge_model_key'] or ''} | "
                 f"{_f(r['coverage'], 3)} ({r['coverage_means']}) | {_f(r['time_per_accepted_s'])} "
                 f"({r['per_accepted_means']}) | {r['per_accepted_note'] or ''} |")
    L += ["", ("Time per accepted = time per case / coverage (metrics.md §12.4). Point estimates only: the harness "
               "computes an interval for it, but the frozen report does not export it. For the agent-alone arm the "
               "denominator is the submitted diagnoses; for BARO and chance, the ranked cases. OpsPilot's and the BARO "
               "filter's times are the agent's alone (the verifier's time is not recorded); the judge arm adds the "
               "judge's own time, as the harness counts it."), ""]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sweep", required=True, help="the agent sweep folder (holds cost_log.jsonl and judge/)")
    ap.add_argument("--report", default=None, help="main_study_report.json for Tables 8.2 and 8.3")
    ap.add_argument("--out", default=None, help="write the Markdown here (default: print it)")
    ap.add_argument("--json", action="store_true", help="print the numbers as JSON instead")
    a = ap.parse_args(argv)
    sweep = Path(a.sweep)
    if not (sweep / "cost_log.jsonl").is_file():
        print(f"{sweep}: no cost_log.jsonl; pass an agent sweep folder", file=sys.stderr)
        return 2
    spends = [spend(sweep, "agent")]
    if (sweep / "judge" / "cost_log.jsonl").is_file():
        spends.append(spend(sweep / "judge", "judge"))
    times = final_test = None
    report_path = Path(a.report) if a.report else None
    if report_path:
        rep = json.loads(report_path.read_text(encoding="utf-8"))
        times, final_test = arm_times(rep), rep.get("final_test")
    if a.json:
        print(json.dumps({"spend": spends, "times": times, "final_test": final_test}, indent=2))
        return 0
    md = render(spends, times, report_path, final_test)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(md, encoding="utf-8")
        print(f"wrote {a.out}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
