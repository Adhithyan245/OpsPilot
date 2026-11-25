"""persistence_unit of the shared onset detector (task 2.2, check 5 strengthening; design note
docs/verifier/CHECK5_STRENGTHEN.md section 4). Tiny HAND-WRITTEN series, not stand-ins for RCAEval data
(CLAUDE.md rule 0.4); no store is read.

Every check's setting is "[NEEDS]" (not chosen) in the committed configs, which means the detector
default "points", so nothing changes until task 2.9 chooses a unit."""
from __future__ import annotations

import dataclasses
import tomllib

import pytest

from opspilot.verifier import check7 as C7
from opspilot.verifier.check2 import (
    Check2ConfigError,
    check2,
    load_check2_config,
    parse_check2_config,
)
from opspilot.verifier.check3 import (
    Check3ConfigError,
    load_check3_config,
    parse_check3_config,
)
from opspilot.verifier.check4 import Check4ConfigError, load_check4_config
from opspilot.verifier.check5 import Check5ConfigError, load_check5_config
from opspilot.verifier.check7 import Check7ConfigError, load_check7_config
from opspilot.verifier.onset import (
    DEFAULT_PERSISTENCE_UNIT,
    PERSISTENCE_UNITS,
    UNSET,
    OnsetConfigError,
    SignalData,
    collapse_repeats,
    detect_onset,
    parse_persistence_unit,
    scan_signals,
    with_unit,
)
from opspilot.verifier.record import CONFIG_PATH, PROJECT_ROOT
from tests.test_check5 import _copy
from tests.test_onset import CFG, WIN, b, pts

PILOT = PROJECT_ROOT / "configs" / "verifier_pilot.toml"
SECTIONS = ("check2", "check3", "check4", "check5", "check7")
DS = with_unit(CFG, "distinct_samples")


# ---------------------------------------------------------------- detector


def test_default_is_points_and_unit_is_not_an_onset_key():
    assert DEFAULT_PERSISTENCE_UNIT == "points" and CFG.persistence_unit == "points"
    assert PERSISTENCE_UNITS == ("points", "distinct_samples")
    assert "persistence_unit" not in tomllib.loads(CONFIG_PATH.read_text())["onset"]


def test_parse_persistence_unit():
    assert parse_persistence_unit(UNSET, "x") == "points"
    assert parse_persistence_unit("points", "x") == "points"
    assert parse_persistence_unit("distinct_samples", "x") == "distinct_samples"
    for bad in ("samples", "", None, 5, "[needs]"):
        with pytest.raises(OnsetConfigError, match="x must be"):
            parse_persistence_unit(bad, "x")
    with pytest.raises(OnsetConfigError):
        with_unit(CFG, "seconds")


def test_collapse_repeats_keeps_the_first_point_of_each_held_value():
    got = collapse_repeats(pts([10, 50, 50, 50, 60, 60, 50, None, None]))
    assert [p.value for p in got] == [10, 50, 60, 50, None]
    assert [p.evidence_id for p in got] == ["x-001/M/0", "x-001/M/1", "x-001/M/4", "x-001/M/6", "x-001/M/7"]


def test_one_held_value_is_an_onset_in_points_but_not_in_distinct_samples():
    data = pts([10] * 3 + [50] * 8, start=0)
    o = detect_onset(data, b(), WIN, CFG)
    assert o is not None and not o.cut_off and o.ts == data[3].ts
    assert detect_onset(data, b(), WIN, DS) is None


def test_distinct_samples_onset_and_evidence():
    data = pts([10, 10] + [50, 50, 51, 52, 52, 53, 54])
    o = detect_onset(data, b(), WIN, DS)
    assert o is not None and o.ts == data[2].ts and not o.cut_off
    # baseline row, then the first point of each of the 5 samples
    assert o.evidence_ids == ("x-001/B/1", "x-001/M/2", "x-001/M/4", "x-001/M/5", "x-001/M/7", "x-001/M/8")


def test_distinct_samples_keeps_the_cut_off_rule():
    s = scan_signals("svc", {"s": SignalData(b(), tuple(pts([50, 51, 52, 53, 54])))}, WIN, DS)
    assert s.cut_off == ["s"] and not s.onsets


def test_points_unit_is_unchanged_from_before():
    """The default path gives exactly what the detector gave before the unit existed (no collapse)."""
    data = pts([10, 10, 50, 50, 50, 50, 50, 10])
    assert detect_onset(data, b(), WIN, CFG) == detect_onset(data, b(), WIN, dataclasses.replace(CFG))


# ---------------------------------------------------------------- per-check settings


@pytest.mark.parametrize("path", [CONFIG_PATH, PILOT])
def test_committed_settings_are_unset(path):
    data = tomllib.loads(path.read_text())
    assert {s: data[s]["persistence_unit"] for s in SECTIONS} == {s: UNSET for s in SECTIONS}


def test_unset_resolves_to_points_in_every_check():
    assert load_check2_config().onset.persistence_unit == "points"
    assert load_check3_config().persistence_unit == "points"
    assert load_check4_config().persistence_unit == "points"
    assert load_check5_config().onset.persistence_unit == "points"
    assert load_check7_config().persistence_unit == "points"


def _section_edit(text: str, section: str, value: str) -> str:
    """Replace persistence_unit inside [section] only."""
    out, cur = [], None
    for line in text.splitlines(True):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
        if cur == section and line.startswith("persistence_unit ="):
            line = f"persistence_unit = {value}\n"
        out.append(line)
    return "".join(out)


LOADERS = {
    "check2": (lambda p: parse_check2_config(tomllib.loads(p.read_text()), p), Check2ConfigError,
               lambda c: c.onset.persistence_unit),
    "check3": (lambda p: parse_check3_config(tomllib.loads(p.read_text()), p), Check3ConfigError,
               lambda c: c.persistence_unit),
    "check4": (load_check4_config, Check4ConfigError, lambda c: c.persistence_unit),
    "check5": (load_check5_config, Check5ConfigError, lambda c: c.onset.persistence_unit),
    "check7": (load_check7_config, Check7ConfigError, lambda c: c.persistence_unit),
}


@pytest.mark.parametrize("section", SECTIONS)
def test_each_check_reads_its_own_setting(tmp_path, section):
    load, err, unit = LOADERS[section]
    cfg = _copy(tmp_path, cfg_edit=lambda t: _section_edit(t, section, '"distinct_samples"'))
    assert unit(load(cfg)) == "distinct_samples"
    others = [s for s in SECTIONS if s != section]
    for s in others:  # the other checks keep the default
        assert LOADERS[s][2](LOADERS[s][0](cfg)) == "points"
    bad = _copy(tmp_path, cfg_edit=lambda t: _section_edit(t, section, '"seconds"'))
    with pytest.raises(err, match="persistence_unit"):
        load(bad)


def test_check2_reason_names_the_unit():
    diag = {"case_id": "x-001", "root_cause": {"service": "svc-a", "fault_type": "cpu", "confidence": 0.5},
            "claims": [{"type": "anomaly", "service": "svc-a", "signal": "s", "statement": "s up",
                        "evidence_ids": ["x-001/M/1"]}]}
    quiet = {"s": SignalData(b(), tuple(pts([10] * 3 + [50] * 8)))}
    cfg = load_check2_config()
    assert check2(diag, quiet, WIN, cfg).status == "pass"
    r = check2(diag, quiet, WIN, dataclasses.replace(cfg, onset=DS))
    assert r.status == "fail" and "anomalous distinct samples" in r.reason


def test_check7_applies_its_own_unit():
    from tests.test_check7 import ALL, _diag, _peers, _series
    from tests.test_check7 import WIN as W7

    # TEST VALUES ONLY for the specificity keys (#76; unset in the committed config, where a would-be pass
    # raises): fractions of 1.0 make every ranked service specific, so this sees the unit's effect alone.
    cfg = dataclasses.replace(load_check7_config(), specificity_rule="either", specificity_onset_fraction=1.0,
                              specificity_magnitude_fraction=1.0, not_specific="abstain")
    ocfg = CFG
    series = [_series("metrics", True), _series("spans", True)]   # held anomalous values
    assert C7.check7(_diag(), series, ALL, W7, ocfg, cfg, _peers()).status == "pass"
    r = C7.check7(_diag(), series, ALL, W7, ocfg, dataclasses.replace(cfg, persistence_unit="distinct_samples"))
    assert r.status == "fail"
