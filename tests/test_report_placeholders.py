"""scripts/list_report_placeholders.py: finds every unfilled [RESULT: ...] in the report.
The placeholder texts below are hand-written test inputs, not project results."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("list_report_placeholders",
                                               ROOT / "scripts" / "list_report_placeholders.py")
lrp = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = lrp
_spec.loader.exec_module(lrp)


def test_finds_a_well_formed_placeholder_with_line_number():
    text = "intro\nPrecision is [RESULT: metric A; Table 1; task 3.2] here.\n"
    found, bad = lrp.scan_text(text, "x.md")
    assert bad == []
    assert [(p.file, p.line, p.metric, p.where, p.source) for p in found] == [
        ("x.md", 2, "metric A", "Table 1", "task 3.2")]


def test_two_on_one_line_and_table_cells():
    text = "| a | [RESULT: m1; T1; s1] | [RESULT: m2; T2; s2] |\n"
    found, bad = lrp.scan_text(text)
    assert bad == [] and [p.metric for p in found] == ["m1", "m2"]


def test_fenced_blocks_and_inline_code_are_examples():
    text = "```\n[RESULT: a; b; c]\n```\nUse `[RESULT: a; b; c]` like this.\n~~~\n[RESULT: x; y; z]\n~~~\n"
    found, bad = lrp.scan_text(text)
    assert found == [] and bad == []


def test_wrong_number_of_parts_is_malformed():
    for text in ("[RESULT: only a metric]", "[RESULT: a; b]", "[RESULT: a; b; c; d]", "[RESULT: a; ; c]"):
        found, bad = lrp.scan_text(text)
        assert found == [] and len(bad) == 1, text


def test_unclosed_or_colonless_is_malformed():
    for text in ("[RESULT: a; b; c", "[RESULT a; b; c]"):
        found, bad = lrp.scan_text(text)
        assert found == [] and len(bad) == 1, text


def test_a_filled_number_is_not_listed():
    found, bad = lrp.scan_text("Accepted precision was 0.5 (example text only).\n")
    assert found == [] and bad == []


def test_main_exit_codes(tmp_path, capsys):
    (tmp_path / "a.md").write_text("[RESULT: m; T; s]\n", encoding="utf-8")
    assert lrp.main(["--dir", str(tmp_path)]) == 0
    assert lrp.main(["--dir", str(tmp_path), "--fail-if-any"]) == 1
    out = capsys.readouterr().out
    assert "a.md (1)" in out and "1 unfilled placeholder(s) in 1 file(s)" in out
    (tmp_path / "b.md").write_text("[RESULT: broken]\n", encoding="utf-8")
    assert lrp.main(["--dir", str(tmp_path)]) == 2
    assert lrp.main(["--dir", str(tmp_path / "missing")]) == 2


def test_empty_folder_lists_none(tmp_path, capsys):
    assert lrp.main(["--dir", str(tmp_path), "--fail-if-any"]) == 0
    assert "0 unfilled" in capsys.readouterr().out
