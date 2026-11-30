"""scripts/check_provisional_values.py: the two-way check of D5's provisional-values table.
The synthetic tables and configs below are hand-written test inputs, not project values."""
from __future__ import annotations

import importlib.util
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_provisional_values",
                                               ROOT / "scripts" / "check_provisional_values.py")
cpv = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = cpv  # dataclasses look the module up
_spec.loader.exec_module(cpv)

DOC = """
<!-- provisional-values:begin -->
| file | section | key | value | kind | pr | what it does |
|---|---|---|---|---|---|---|
| verifier.toml | router | max_retries | `2` | number | dev | retries |
| verifier.toml | router | send_back | `["reject"]` | behaviour | dev | what goes back |
| verifier.toml | checkx | rule | `"abstain"` | behaviour | 42 | a rule on an open PR |
| verifier.toml | checkx | threshold | unset | number | 42 | a [NEEDS] value, tuned later |
| verifier.toml | checkx.map | (table) | `{ A = "ts" }` | behaviour | 42 | a whole-section row |
| fault_signatures.toml | signatures.cpu | metrics | `[{ signal = "cpu", direction = "up" }]` | behaviour | 42 | cpu |
<!-- provisional-values:end -->

<!-- provisional-scope:begin -->
| file | section | key | scope | why |
|---|---|---|---|---|
| verifier.toml | checks | * | excluded | plan |
| verifier.toml | router | * | covered | router |
| verifier.toml | checkx | * | covered | check x |
| verifier.toml | checkx | pin | excluded | a pin |
| verifier.toml | checkx.map | * | covered | table row |
| fault_signatures.toml | signatures | * | covered | container |
| fault_signatures.toml | signatures.* | * | covered | entries |
| fault_signatures.toml | signatures.* | reason | excluded | text |
<!-- provisional-scope:end -->
"""

DEV = """
[checks]
opspilot = ["check1"]
[router]
max_retries = 2
send_back = ["reject"]
"""
PR42 = DEV + """
[checkx]
rule = "abstain"
pin = "abc"
[checkx.map]
A = "ts"
"""
LIB = """
[signatures.cpu]
metrics = [{ signal = "cpu", direction = "up" }]
reason = "text"
"""


def _src(verifier: str, lib: str | None = None) -> dict:
    return {"verifier.toml": tomllib.loads(verifier), "fault_signatures.toml": tomllib.loads(lib) if lib else None}


def test_ok_on_dev_tree_reports_unmerged_rows_as_absent():
    res = cpv.check(DOC, {"tree": _src(DEV)})
    assert res.ok, res.errors
    assert len(res.absent) == 3 and all("pr 42" in a for a in res.absent)


def test_ok_with_the_pr_branch_given():
    res = cpv.check(DOC, {"tree": _src(DEV), "42": _src(PR42, LIB)})
    assert res.ok, res.errors
    assert res.absent == []


def test_unset_row_needs_the_key_absent():
    assert cpv.check(DOC, {"tree": _src(DEV), "42": _src(PR42, LIB)}).ok          # absent: fine
    res = cpv.check(DOC, {"tree": _src(DEV), "42": _src(PR42.replace('pin = "abc"\n', 'pin = "abc"\nthreshold = 0.5\n'), LIB)})
    assert any("mismatch" in e and "threshold" in e and "unset" in e for e in res.errors)


def test_unset_row_absent_is_not_reported_as_absent():
    res = cpv.check(DOC, {"tree": _src(DEV)})
    assert not any("threshold" in a for a in res.absent)


def test_value_mismatch_fails():
    res = cpv.check(DOC, {"tree": _src(DEV.replace("max_retries = 2", "max_retries = 3"))})
    assert any("mismatch" in e and "max_retries" in e for e in res.errors)


def test_covered_key_without_a_row_fails():
    res = cpv.check(DOC, {"tree": _src(DEV + "on_fail = \"reject\"\n")})
    assert any("[router] on_fail" in e and "no row" in e for e in res.errors)


def test_brand_new_section_is_flagged():
    res = cpv.check(DOC, {"tree": _src(DEV + "[check8]\nk = 1\n")})
    assert any("[check8]" in e and "doesn't name" in e for e in res.errors)


def test_brand_new_signature_entry_needs_a_row():
    lib = LIB + '[signatures.mem]\nmetrics = [{ signal = "mem", direction = "up" }]\nreason = "t"\n'
    res = cpv.check(DOC, {"tree": _src(DEV), "42": _src(PR42, lib)})
    assert any("[signatures.mem] metrics" in e and "no row" in e for e in res.errors)


def test_excluded_keys_and_sections_are_skipped():
    # [checks] and [checkx].pin and signature reason text are excluded: changing them is fine
    v = PR42.replace('opspilot = ["check1"]', 'opspilot = ["check1", "check9"]').replace('pin = "abc"', 'pin = "x"')
    assert cpv.check(DOC, {"tree": _src(DEV), "42": _src(v, LIB.replace('"text"', '"other"'))}).ok


def test_absent_row_on_a_given_branch_fails():
    res = cpv.check(DOC, {"tree": _src(DEV), "42": _src(PR42.replace('rule = "abstain"\n', ""), LIB)})
    assert any("absent" in e and "[checkx] rule" in e for e in res.errors)


def test_absent_dev_row_fails():
    res = cpv.check(DOC, {"tree": _src(DEV.replace('send_back = ["reject"]\n', ""))})
    assert any("absent" in e and "send_back" in e for e in res.errors)


def test_row_in_excluded_scope_fails():
    doc = DOC.replace("| verifier.toml | router | max_retries |", "| verifier.toml | checks | opspilot |", 1)
    doc = doc.replace("`2` | number | dev | retries", '`["check1"]` | behaviour | dev | lists')
    res = cpv.check(doc, {"tree": _src(DEV)})
    assert any("row verifier.toml [checks] opspilot" in e and "excluded" in e for e in res.errors)


@pytest.mark.parametrize("bad", ["| number | dev | retries", "| `2` | count | dev | retries"])
def test_malformed_table_raises(bad):
    doc = DOC.replace("| `2` | number | dev | retries", bad, 1)
    with pytest.raises(cpv.TableError):
        cpv.check(doc, {"tree": _src(DEV)})


# ---------------------------------------------------------------- the real D5 entry


def test_real_d5_matches_this_checkout():
    """D5 in docs/DECISIONS.md against this checkout's configs (rows of unmerged PRs are absent)."""
    sources = {"tree": cpv._load_tree(ROOT)}
    res = cpv.check(cpv.DECISIONS.read_text(encoding="utf-8"), sources)
    assert res.ok, res.errors
    assert res.rows > 0


def test_onset_search_start_is_a_behaviour_rule():
    rows = cpv.parse_values(cpv.DECISIONS.read_text(encoding="utf-8"))
    (r,) = [r for r in rows if (r.section, r.key) == ("onset", "onset_search_start")]
    assert r.kind == "behaviour"  # a string rule, not a number (Sonika's PR #19 review, ask 2)


def test_cli_exit_codes(tmp_path, capsys):
    assert cpv.main([]) == 0
    bad = tmp_path / "D.md"
    bad.write_text("no tables here")
    assert cpv.main(["--decisions", str(bad)]) == 2


def test_the_full_system_copy_is_checked_and_its_max_retries_is_a_row():
    # PR #92 (D15 (5)): verifier_full_system.toml is walked like the pilot copy; its max_retries is a row.
    assert cpv.CONFIG_FILES["verifier_full_system.toml"] == "configs/verifier_full_system.toml"
    text = cpv.DECISIONS.read_text(encoding="utf-8")
    (r,) = [r for r in cpv.parse_values(text) if r.file == "verifier_full_system.toml"]
    assert (r.section, r.key, r.value, r.kind) == ("router", "max_retries", 0, "number")
    sources = {"tree": cpv._load_tree(ROOT)}
    sources["tree"]["verifier_full_system.toml"]["router"]["max_retries"] = 1
    res = cpv.check(text, sources)
    assert not res.ok and any("verifier_full_system.toml" in e and "max_retries" in e for e in res.errors), res.errors


def test_a_todo_pr_is_accepted_and_listed(tmp_path, capsys):
    """A row whose change isn't in a PR yet says pr TODO (task 2.9, 2026-11-26); every run lists it.
    On a copy of D5: the real rows now carry their PR number (#107)."""
    text = cpv.DECISIONS.read_text(encoding="utf-8")
    real = "| verifier.toml | check2 | persistence_duration_s | unset | number | 107 |"
    assert real in text
    d = tmp_path / "D.md"
    d.write_text(text.replace(real, real.replace("| 107 |", f"| {cpv.PR_TODO} |")), encoding="utf-8")
    rows = [r for r in cpv.parse_values(d.read_text(encoding="utf-8")) if r.pr == cpv.PR_TODO]
    assert [(r.section, r.key) for r in rows] == [("check2", "persistence_duration_s")]   # only the planted row
    assert cpv.main(["--decisions", str(d)]) == 0
    assert "(TODO: pr not yet known" in capsys.readouterr().out
