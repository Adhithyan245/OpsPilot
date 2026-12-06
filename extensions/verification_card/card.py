"""Verification card: one diagnosis of one dev case, on one page (the plan's Could-tier "incident timeline").

    python extensions/verification_card/card.py --case re2-tt-004 --diagnosis tests/fixtures/verifier/re2-tt-004.correct.json
                                                [--out data/cards/re2-tt-004-correct.html]

The page shows:
- the alert;
- each claim of the diagnosis, with the evidence it cites resolved from the store and, for a claim naming a metric,
  that metric's series on a timeline (baseline p05-p95 band, cited points, alert time, the claim's onset);
- each check's result;
- the verdict.

The verdict comes from the verification API's service (extensions/rest_api), so it is the frozen verifier's own
verdict (its parity test).

Dev cases only (the API refuses others), read-only, no model call. Untrusted text (a record's `_untrusted` fields,
e.g. log messages) is shown escaped and marked, never as markup. The output is one self-contained HTML file under
data/ by default (never committed).
"""
from __future__ import annotations

import argparse
import html
import json
import math
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "extensions" / "rest_api"), str(ROOT / "src")]

from opspilot_api.service import Verifier

from opspilot.agent.diagnosis import SCHEMA_VERSION as DIAGNOSIS_SCHEMA_VERSION

VERDICT_COLOR = {"accept": "var(--ok)", "reject": "var(--bad)", "not_sure": "var(--warn)"}
STATUS_COLOR = {"pass": "var(--ok)", "fail": "var(--bad)", "abstain": "var(--muted)"}


def _ts(v) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v))
    except ValueError:
        return None


def e(v) -> str:
    return html.escape(str(v), quote=True)


def series_svg(points, baseline, cited, alert_ts, onset_ts, *, cited_records=None, w=760, h=170) -> str:
    """A small timeline of one metric: the series, its baseline p05-p95 band, the cited points, alert and onset."""
    pts = [(_ts(p["ts"]), float(p["value"]), p["evidence_id"]) for p in points if _ts(p["ts"]) and p.get("value") is not None]
    # The series is thinned (query_metrics' stride), so a cited reading may not be among its points: add it from its
    # own resolved record, so every cited reading is drawn where it is.
    have = {p[2] for p in pts}
    for r in cited_records or []:
        if r["evidence_id"] not in have and _ts(r.get("ts")) and r.get("value") is not None:
            pts.append((_ts(r["ts"]), float(r["value"]), r["evidence_id"]))
    pts.sort(key=lambda p: p[0])
    if len(pts) < 2:
        return "<p class='muted'>No series to draw.</p>"
    t0, t1 = min(p[0] for p in pts), max(p[0] for p in pts)
    vals = [p[1] for p in pts] + ([baseline["p05"], baseline["p95"]] if baseline else [])
    lo, hi = min(vals), max(vals)
    log = lo >= 0 and hi > 0 and (hi / max(lo, 1e-9)) > 1e3            # values spanning orders of magnitude
    f = (lambda v: math.log10(max(v, 1e-9) + 1)) if log else (lambda v: v)
    flo, fhi = f(lo), f(hi)
    pad_l, pad_r, pad_t, pad_b = 8, 8, 10, 22
    span_t = (t1 - t0).total_seconds() or 1.0
    X = lambda t: pad_l + (t - t0).total_seconds() / span_t * (w - pad_l - pad_r)
    Y = lambda v: pad_t + (1 - (f(v) - flo) / ((fhi - flo) or 1)) * (h - pad_t - pad_b)
    out = [f"<svg viewBox='0 0 {w} {h}' role='img' class='chart'>"]
    if baseline:
        y1, y2 = Y(baseline["p95"]), Y(baseline["p05"])
        out.append(f"<rect x='{pad_l}' y='{y1:.1f}' width='{w - pad_l - pad_r}' height='{max(y2 - y1, 1):.1f}' "
                   "class='band'><title>baseline p05-p95</title></rect>")
    d = " ".join(f"{'M' if i == 0 else 'L'}{X(t):.1f},{Y(v):.1f}" for i, (t, v, _) in enumerate(pts))
    out.append(f"<path d='{d}' class='line'/>")
    for row, (name, ts, cls) in enumerate((("alert", alert_ts, "alert"), ("claimed onset", onset_ts, "onset"))):
        t = _ts(ts)
        if t and t0 <= t <= t1:
            x = X(t)
            anchor = "end" if x > w * 0.75 else "start"                 # keep labels inside the chart
            tx = x - 3 if anchor == "end" else x + 3
            out.append(f"<line x1='{x:.1f}' x2='{x:.1f}' y1='{pad_t}' y2='{h - pad_b}' class='{cls}'/>"
                       f"<text x='{tx:.1f}' y='{pad_t + 9 + 13 * row}' class='lbl' text-anchor='{anchor}'>{name}</text>")
    by_id = {eid: (t, v) for t, v, eid in pts}
    for eid in cited:
        if eid in by_id:
            t, v = by_id[eid]
            out.append(f"<circle cx='{X(t):.1f}' cy='{Y(v):.1f}' r='4' class='cited'><title>{e(eid)}: {v:.4g}"
                       "</title></circle>")
    out.append(f"<text x='{pad_l}' y='{h - 6}' class='lbl'>{e(t0.strftime('%H:%M:%S'))} UTC</text>"
               f"<text x='{w - pad_r}' y='{h - 6}' class='lbl' text-anchor='end'>{e(t1.strftime('%H:%M:%S'))}"
               f"{' (log scale)' if log else ''}</text></svg>")
    return "".join(out)


def evidence_row(eid: str, rec: dict | None) -> str:
    if rec is None:
        return f"<tr><td><code>{e(eid)}</code></td><td colspan='2' class='bad'>not in the store</td></tr>"
    untrusted = set(rec.get("_untrusted") or [])
    shown = []
    for k, v in rec.items():
        if k.startswith("_") or k in ("case_id", "seq", "evidence_id"):
            continue
        txt = e(v if not isinstance(v, float) else f"{v:.4g}")
        shown.append(f"<span class='u' title='untrusted: user-influenced text'>{k}: {txt}</span>" if k in untrusted
                     else f"{e(k)}: {txt}")
    return (f"<tr><td><code>{e(eid)}</code></td><td>{e(rec.get('_table', ''))}</td>"
            f"<td>{'; '.join(shown)}</td></tr>")


def build(case_id: str, diagnosis: dict, *, verifier: Verifier | None = None, title: str | None = None,
          with_result: bool = False):
    v = verifier or Verifier(request_log=None)
    result = v.verify(case_id, diagnosis, run_context={"run_id": "card", "model_id": "card",
                                                       "cited_but_unseen_evidence_ids": []})
    tools = v._get_state().ctx.tools                                   # the same read-only connection
    alert = tools.get_alert(case_id)["alert"]
    cited_all = [x for c in diagnosis.get("claims", []) for x in c.get("evidence_ids", [])]
    records = tools.get_evidence(sorted(set(cited_all)))
    rc = diagnosis.get("root_cause", {})
    verdict = result["verdict"]
    parts = [(f"<header><div><h1>{e(title or 'Verification card')}</h1>"
             f"<p class='muted'>case <code>{e(case_id)}</code> · alert on <b>{e(alert['symptom_service'])}</b> at "
             f"{e(alert['alert_ts'])} · diagnosis blames <b>{e(rc.get('service'))}</b> ({e(rc.get('fault_type'))}, "
             f"confidence {e(rc.get('confidence'))})</p></div>"
             f"<div class='badge' style='background:{VERDICT_COLOR[verdict]}'>{e(verdict.replace('_', ' ').upper())}"
             f"<small>score {result['score']:.2f}</small></div></header>")]
    parts.append("<section><h2>Checks</h2><table><tr><th>Check</th><th>Result</th><th>Why</th></tr>")
    for c in result["checks"]:
        parts.append(f"<tr><td>{e(c['check_id'])}</td><td><span class='pill' style='background:"
                     f"{STATUS_COLOR[c['status']]}'>{e(c['status'])}</span></td><td>{e(c['reason'])}</td></tr>")
    parts.append("</table>")
    if result["router"]["action"] == "sent_back":
        parts.append(f"<details><summary>Feedback the agent would get for a retry</summary><pre>"
                     f"{e(result['router']['feedback'])}</pre></details>")
    parts.append("</section><section><h2>Claims and their evidence</h2>")
    for c in diagnosis.get("claims", []):
        ids = c.get("evidence_ids", [])
        parts.append(f"<article><h3><code>{e(c['claim_id'])}</code> {e(c['type'])} · {e(c.get('service'))}"
                     f"{' · ' + e(c['signal']) if c.get('signal') else ''}</h3><p>{e(c.get('statement'))}</p>")
        metric = c.get("signal") or next((records[i].get("metric") for i in ids
                                          if records.get(i) and records[i].get("_table") == "metrics"), None)
        if metric and c.get("service"):
            q = tools.query_metrics(case_id, c["service"], metric=metric, max_points=300)
            base = next((b for b in q["baseline"] if b.get("metric") == metric), None)
            series = [p for p in q["points"] if p.get("metric") == metric]
            if series:
                mine = [records[i] for i in ids if records.get(i) and records[i].get("_table") == "metrics"
                        and records[i].get("metric") == metric and records[i].get("entity") == c["service"]]
                parts.append(series_svg(series, base, ids, alert["alert_ts"], c.get("onset_ts"), cited_records=mine))
        parts.append("<table class='ev'>" + "".join(evidence_row(i, records.get(i)) for i in ids) + "</table></article>")
    ver = result["versions"]
    fz = result["frozen"]
    parts.append(f"</section><footer>verifier {e(ver['verifier_version'])} · config "
                 f"<code>{e(ver['verifier_config_sha256'][:12])}</code> · store schema {e(ver['store_schema_version'])}"
                 f" · diagnosis written in schema {e(ver['diagnosis_schema_version'])} (the API accepts 1.0.0 and "
                 f"1.1.0; current {e(DIAGNOSIS_SCHEMA_VERSION)}) · matches the M2 freeze record: "
                 f"{e(fz['matches_m2_record'])}<br>{'<br>'.join(e(n) for n in result['notes'])}"
                 "<br>Generated from stored evidence by the frozen verifier; no model call. Dev case.</footer>")
    page = PAGE.replace("{TITLE}", e(title or f"Verification card {case_id}")).replace("{BODY}", "".join(parts))
    return (page, result) if with_result else page


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{TITLE}</title><style>
:root{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#77736b;--card:#ffffff;--line:#e4e0d7;--ok:#2f7d4f;--bad:#b23b3b;
--warn:#b7791f;--series:#3d5a80;--band:rgba(61,90,128,.14);--accent:#7a3e9d}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--fg:#ecebe6;--muted:#9c978d;--card:#1f1f1c;--line:#34322d;
--series:#8fb3de;--band:rgba(143,179,222,.16);--accent:#c69ae0}}
body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;margin:0;padding:24px 16px}
main{max-width:820px;margin:0 auto}header{display:flex;gap:16px;justify-content:space-between;align-items:flex-start}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
h3{font-size:15px;margin:0 0 4px}.muted{color:var(--muted)}code{font-size:13px}
.badge{color:#fff;border-radius:10px;padding:10px 14px;font-weight:700;text-align:center;min-width:110px}
.badge small{display:block;font-weight:400;opacity:.9}.pill{color:#fff;border-radius:999px;padding:1px 9px;font-size:13px}
table{width:100%;border-collapse:collapse;margin:6px 0}td,th{border-top:1px solid var(--line);padding:6px 6px;text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:13px}.ev td{font-size:13px}article{background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:12px 14px;margin:10px 0}.chart{width:100%;height:auto;margin:6px 0}
.line{fill:none;stroke:var(--series);stroke-width:1.6}.band{fill:var(--band)}.alert{stroke:var(--bad);stroke-dasharray:4 3}
.onset{stroke:var(--accent);stroke-dasharray:2 2}.cited{fill:var(--accent);stroke:var(--card);stroke-width:1.5}
.lbl{fill:var(--muted);font-size:11px}.u{border-bottom:1px dashed var(--warn)}.bad{color:var(--bad)}
pre{white-space:pre-wrap;font-size:13px;background:var(--card);border:1px solid var(--line);padding:10px;border-radius:8px}
footer{margin-top:28px;color:var(--muted);font-size:12px}@media (max-width:560px){header{flex-direction:column}}
</style></head><body><main>{BODY}</main></body></html>"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="One verification card (HTML) for one diagnosis of one dev case.")
    ap.add_argument("--case", required=True)
    ap.add_argument("--diagnosis", required=True, help="a diagnosis JSON file (schemas/diagnosis.v1.json)")
    ap.add_argument("--title", default=None)
    ap.add_argument("--out", default=None, help="default: data/cards/<case>-<diagnosis file stem>.html")
    a = ap.parse_args(argv)
    diag = json.loads(Path(a.diagnosis).read_text(encoding="utf-8"))
    out = Path(a.out) if a.out else ROOT / "data" / "cards" / f"{a.case}-{Path(a.diagnosis).stem.split('.')[-1]}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(a.case, diag, title=a.title), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
