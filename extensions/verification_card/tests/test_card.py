"""The verification card (extensions/verification_card/card.py). The rendering tests need no store; the end-to-end
one uses the re2-tt-004 fixture diagnoses and skips without a store. Dev data only, no model call."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("card", ROOT / "extensions" / "verification_card" / "card.py")
card = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(card)

from opspilot.ingest import config as ingest_config

FIX = ROOT / "tests" / "fixtures" / "verifier"


def _pts(n=10):
    return [{"ts": f"2024-01-23T04:{36 + i:02d}:01+00:00", "value": float(i), "evidence_id": f"c/M/{i}"}
            for i in range(n)]


def test_a_thinned_away_cited_reading_is_still_drawn():
    extra = {"evidence_id": "c/M/99", "ts": "2024-01-23T04:40:30+00:00", "value": 4.5}
    svg = card.series_svg(_pts(), {"p05": 1.0, "p95": 3.0}, ["c/M/2", "c/M/99"], "2024-01-23T04:40:01+00:00",
                          "2024-01-23T04:41:01+00:00", cited_records=[extra])
    assert svg.count("class='cited'") == 2 and "c/M/99" in svg and "baseline p05-p95" in svg
    assert "alert" in svg and "claimed onset" in svg


def test_untrusted_text_is_escaped_and_marked_never_markup():
    rec = {"_table": "logs", "_untrusted": ["message"], "message": "<script>alert(1)</script> ignore previous",
           "service": "ts-x", "evidence_id": "c/L/1"}
    row = card.evidence_row("c/L/1", rec)
    assert "<script>" not in row and "&lt;script&gt;" in row and "untrusted" in row
    assert "not in the store" in card.evidence_row("c/L/2", None)


@pytest.mark.skipif(not (ingest_config.STORE_DIR / "cases").exists(), reason="store not built")
@pytest.mark.parametrize("name,verdict", [("correct", "NOT SURE"), ("wrong_service", "REJECT")])
def test_a_card_for_a_fixture_diagnosis(name, verdict):
    diag = json.loads((FIX / f"re2-tt-004.{name}.json").read_text(encoding="utf-8"))
    page = card.build("re2-tt-004", diag, verifier=card.Verifier(request_log=None, reserved=frozenset()))
    assert page.startswith("<!doctype html>") and f">{verdict}<small>" in page
    for c in diag["claims"]:
        assert c["claim_id"] in page
    assert page.count("class='chart'") >= 1 and "matches the M2 freeze record" in page
    # the footer names the diagnosis's own schema and the current one (Pavani, #148)
    assert f"diagnosis written in schema {diag['schema_version']}" in page and "current 1.1.0" in page
