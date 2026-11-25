"""scripts/list_report_placeholders.py: finds every unfilled [RESULT], [PENDING] and [DATE] marker.
The marker texts below are hand-written test inputs, not project results."""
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


def test_finds_a_well_formed_result_with_line_number():
    text = "intro\nPrecision is [RESULT: metric A; Table 1; task 3.2] here.\n"
    found, bad = lrp.scan_text(text, "x.md")
    assert bad == []
    assert [(m.kind, m.file, m.line, m.text) for m in found] == [
        ("RESULT", "x.md", 2, "metric A | Table 1 | task 3.2")]


def test_pending_and_date_are_found_with_their_kind():
    text = "a [PENDING: decoding settings, Adhi and Rohit] b\nDate: [DATE: Sonika to fill].\n"
    found, bad = lrp.scan_text(text)
    assert bad == []
    assert [(m.kind, m.line, m.text) for m in found] == [
        ("PENDING", 1, "decoding settings, Adhi and Rohit"), ("DATE", 2, "Sonika to fill")]


def test_mixed_kinds_on_one_line_and_table_cells():
    text = "| [RESULT: m1; T1; s1] | [PENDING: p] | [DATE: d] |\n"
    found, bad = lrp.scan_text(text)
    assert bad == [] and [m.kind for m in found] == ["RESULT", "PENDING", "DATE"]


def test_fenced_blocks_and_inline_code_are_examples():
    text = ("```\n[RESULT: a; b; c]\n[PENDING: x]\n```\n"
            "Use `[RESULT: a; b; c]`, `[PENDING: x]` and `[DATE: y]` like this.\n"
            "~~~\n[DATE: z]\n~~~\n")
    found, bad = lrp.scan_text(text)
    assert found == [] and bad == []


def test_wrong_number_of_result_parts_is_malformed():
    for text in ("[RESULT: only a metric]", "[RESULT: a; b]", "[RESULT: a; b; c; d]", "[RESULT: a; ; c]"):
        found, bad = lrp.scan_text(text)
        assert found == [] and len(bad) == 1, text


def test_empty_pending_or_date_is_malformed():
    for text in ("[PENDING:]", "[PENDING:   ]", "[DATE: ]"):
        found, bad = lrp.scan_text(text)
        assert found == [] and len(bad) == 1, text


def test_unclosed_or_colonless_is_malformed():
    for text in ("[RESULT: a; b; c", "[RESULT a; b; c]", "[PENDING who", "[DATE Sonika]"):
        found, bad = lrp.scan_text(text)
        assert found == [] and len(bad) == 1, text


def test_a_filled_value_and_ordinary_brackets_are_not_listed():
    found, bad = lrp.scan_text("Accepted precision was 0.5 (example). See [1] and [a link](x.md). [DATES: no]\n")
    assert found == [] and bad == []


def test_main_groups_by_kind_and_exit_codes(tmp_path, capsys):
    (tmp_path / "a.md").write_text("[RESULT: m; T; s]\n[PENDING: p]\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("[DATE: d]\n", encoding="utf-8")
    assert lrp.main(["--dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.index("== RESULT (1 in 1 file(s))") < out.index("== PENDING (1 in 1 file(s))") \
        < out.index("== DATE (1 in 1 file(s))")
    assert "3 unfilled marker(s): 1 RESULT, 1 PENDING, 1 DATE; 0 malformed" in out
    assert lrp.main(["--dir", str(tmp_path), "--fail-if-any"]) == 1


def test_fail_if_any_fails_on_pending_alone_and_on_date_alone(tmp_path):
    (tmp_path / "a.md").write_text("[PENDING: p]\n", encoding="utf-8")
    assert lrp.main(["--dir", str(tmp_path), "--fail-if-any"]) == 1
    (tmp_path / "a.md").write_text("[DATE: d]\n", encoding="utf-8")
    assert lrp.main(["--dir", str(tmp_path), "--fail-if-any"]) == 1


def test_malformed_and_missing_folder_exit_2(tmp_path):
    (tmp_path / "b.md").write_text("[RESULT: broken]\n", encoding="utf-8")
    assert lrp.main(["--dir", str(tmp_path)]) == 2
    assert lrp.main(["--dir", str(tmp_path / "missing")]) == 2


def test_empty_folder_lists_none(tmp_path, capsys):
    assert lrp.main(["--dir", str(tmp_path), "--fail-if-any"]) == 0
    assert "0 unfilled marker(s)" in capsys.readouterr().out
