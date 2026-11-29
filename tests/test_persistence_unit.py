"""persistence_unit of the shared onset detector (task 2.2, check 5 strengthening; design note
docs/verifier/CHECK5_STRENGTHEN.md section 4). Tiny HAND-WRITTEN series, not stand-ins for RCAEval data
(CLAUDE.md rule 0.4); no store is read.

Every check's setting is unset in the committed configs (the key is absent; D5 value `unset`), which means
the detector default "points", i.e. current behaviour, so nothing changes until task 2.9 chooses a unit."""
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
# Committed units per config file: task 2.9 chose check 2 = distinct_samples in the main config (re-run 2026-11-28,
# TUNING_2_9_RESULT.md); everything else unset (absent = "points"). The frozen pilot config has none.
COMMITTED = {CONFIG_PATH: {"check2": "distinct_samples"}, PILOT: {}}
LIVE = COMMITTED[CONFIG_PATH]
_UNIT_KEYS = ("persistence_unit =", "persistence_duration_s =")


def _drop_unit_keys(text: str, section: str) -> str:
    """Remove persistence_unit / persistence_duration_s from [section] (the committed check 2 value, so a test
    can set its own)."""
    out, cur = [], None
    for line in text.splitlines(True):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
        if cur == section and s.startswith(_UNIT_KEYS):
            continue
        out.append(line)
    return "".join(out)


# ---------------------------------------------------------------- detector


def test_default_is_points_and_unit_is_not_an_onset_key():
    assert DEFAULT_PERSISTENCE_UNIT == "points" and CFG.persistence_unit == "points"
    assert PERSISTENCE_UNITS == ("points", "distinct_samples", "samples_or_duration")
    assert "persistence_unit" not in tomllib.loads(CONFIG_PATH.read_text())["onset"]


def test_parse_persistence_unit():
    assert parse_persistence_unit({}, "x") == "points"                       # absent = unset = current behaviour
    assert parse_persistence_unit({"persistence_unit": "points"}, "x") == "points"
    assert parse_persistence_unit({"persistence_unit": "distinct_samples"}, "x") == "distinct_samples"
    for bad in ("samples", "", None, 5, "[NEEDS]", "unset"):                 # no in-file placeholder for "unset"
        with pytest.raises(OnsetConfigError, match="x must be"):
            parse_persistence_unit({"persistence_unit": bad}, "x")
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
def test_committed_settings_match_task_2_9(path):
    data = tomllib.loads(path.read_text())
    assert {s: data[s]["persistence_unit"] for s in SECTIONS if "persistence_unit" in data[s]} == COMMITTED[path]
    assert not [s for s in SECTIONS if "persistence_duration_s" in data[s]]     # T unset everywhere


def test_committed_units_resolve_in_every_check():
    assert load_check2_config().onset.persistence_unit == "distinct_samples"   # task 2.9 (re-run)
    assert load_check3_config().persistence_unit == "points"
    assert load_check4_config().persistence_unit == "points"
    assert load_check5_config().onset.persistence_unit == "points"
    assert load_check7_config().persistence_unit == "points"


def _section_edit(text: str, section: str, value: str) -> str:
    """Set persistence_unit inside [section] only (it is absent there: unset)."""
    out, cur = [], None
    for line in _drop_unit_keys(text, section).splitlines(True):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
            out.append(line)
            if cur == section:
                out.append(f"persistence_unit = {value}\n")
            continue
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
    for s in others:  # the other checks keep their committed unit
        assert LOADERS[s][2](LOADERS[s][0](cfg)) == LIVE.get(s, "points")
    bad = _copy(tmp_path, cfg_edit=lambda t: _section_edit(t, section, '"seconds"'))
    with pytest.raises(err, match="persistence_unit"):
        load(bad)


def test_check2_reason_names_the_unit():
    diag = {"case_id": "x-001", "root_cause": {"service": "svc-a", "fault_type": "cpu", "confidence": 0.5},
            "claims": [{"type": "anomaly", "service": "svc-a", "signal": "s", "statement": "s up",
                        "evidence_ids": ["x-001/M/1"]}]}
    quiet = {"s": SignalData(b(), tuple(pts([10] * 3 + [50] * 8)))}
    cfg = load_check2_config()
    cfg = dataclasses.replace(cfg, onset=with_unit(cfg.onset, "points"))     # pinned: the committed unit is ds
    assert check2(diag, quiet, WIN, cfg).status == "pass"
    r = check2(diag, quiet, WIN, dataclasses.replace(cfg, onset=DS))
    assert r.status == "fail" and "anomalous distinct samples" in r.reason


def test_check7_applies_its_own_unit():
    from tests.test_check7 import ALL, _diag, _series
    from tests.test_check7 import WIN as W7

    cfg, ocfg = load_check7_config(), CFG     # specificity unset = off (#76), so no peers are needed
    series = [_series("metrics", True), _series("spans", True)]   # held anomalous values
    assert C7.check7(_diag(), series, ALL, W7, ocfg, cfg).status == "pass"
    r = C7.check7(_diag(), series, ALL, W7, ocfg, dataclasses.replace(cfg, persistence_unit="distinct_samples"))
    assert r.status == "fail"


# ---------------------------------------------------------------- "samples_or_duration" (task 2.9, 2026-11-26)
# Hand-written series at 1 s points (tests.test_onset.pts); baseline median 10, MAD 1, so 50 is anomalous.


def SD(t):
    return with_unit(CFG, "samples_or_duration", t)


def test_a_held_level_is_an_onset_once_it_lasts_t_seconds():
    """The #78 finding: a jump to one held value has one distinct sample, so distinct_samples misses it."""
    data = pts([10] * 3 + [50] * 8)          # anomalous from t = 3 s to t = 10 s
    assert detect_onset(data, b(), WIN, DS) is None
    o = detect_onset(data, b(), WIN, SD(5))
    assert o is not None and o.ts == data[3].ts and not o.cut_off
    assert o.evidence_ids == ("x-001/B/1", "x-001/M/3", "x-001/M/8")   # baseline, the sample, the point at T
    assert detect_onset(data, b(), WIN, SD(8)) is None                    # 7 s held < 8 s


def test_a_brief_blip_passes_points_but_not_samples_or_duration():
    data = pts([10] * 3 + [50] * 5 + [10] * 5)   # 5 anomalous points, one value, 4 s
    assert detect_onset(data, b(), WIN, CFG) is not None
    assert detect_onset(data, b(), WIN, SD(10)) is None


def test_distinct_samples_still_qualify_before_t():
    data = pts([10, 10, 50, 50, 51, 52, 52, 53, 54])
    o = detect_onset(data, b(), WIN, SD(100))
    assert o == detect_onset(data, b(), WIN, DS)


@pytest.mark.parametrize("values", [
    [10] * 3 + [50] * 8,
    [10, 10, 50, 50, 51, 52, 52, 53, 54],
    [10, 50, 51, 10, 52, 53, 54, 55, 56, 57],
    [50, 51, 52, 53, 54, 10],
    [10, None, 50, 51, None, 52, 53, 54, 55, 56],
])
def test_with_an_unreachable_t_it_is_exactly_distinct_samples(values):
    data = pts(values)
    assert detect_onset(data, b(), WIN, SD(1e9)) == detect_onset(data, b(), WIN, DS)


def test_a_normal_point_restarts_the_clock():
    data = pts([10, 10, 50, 50, 50, 10, 50, 50, 50, 10])   # two runs of 2 s each
    assert detect_onset(data, b(), WIN, SD(3)) is None
    o = detect_onset(data, b(), WIN, SD(2))
    assert o.ts == data[2].ts and o.evidence_ids == ("x-001/B/1", "x-001/M/2", "x-001/M/4")


def test_samples_or_duration_keeps_the_cut_off_rule():
    s = scan_signals("svc", {"s": SignalData(b(), tuple(pts([50] * 8)))}, WIN, SD(3))
    assert s.cut_off == ["s"] and not s.onsets


def test_samples_or_duration_respects_the_direction():
    data = pts([10] * 3 + [50] * 8)
    assert detect_onset(data, b(), WIN, SD(5), direction="down") is None
    assert detect_onset(data, b(), WIN, SD(5), direction="up") is not None


@pytest.mark.parametrize("unit, t, msg", [
    ("samples_or_duration", None, "needs persistence_duration_s"),
    ("samples_or_duration", 0, "needs persistence_duration_s"),
    ("samples_or_duration", -1.0, "needs persistence_duration_s"),
    ("samples_or_duration", True, "needs persistence_duration_s"),
    ("samples_or_duration", float("inf"), "needs persistence_duration_s"),
    ("points", 5.0, "only used with persistence_unit"),
    ("distinct_samples", 5.0, "only used with persistence_unit"),
])
def test_onset_config_refuses_a_bad_unit_and_t(unit, t, msg):
    with pytest.raises(OnsetConfigError, match=msg):
        with_unit(CFG, unit, t)


def test_parse_persistence():
    from opspilot.verifier.onset import parse_persistence
    assert parse_persistence({}, "[x]") == ("points", None)
    assert parse_persistence({"persistence_unit": "distinct_samples"}, "[x]") == ("distinct_samples", None)
    assert parse_persistence({"persistence_unit": "samples_or_duration", "persistence_duration_s": 30},
                             "[x]") == ("samples_or_duration", 30.0)
    for bad in ({"persistence_unit": "samples_or_duration"},
                {"persistence_unit": "samples_or_duration", "persistence_duration_s": "30"},
                {"persistence_duration_s": 30},
                {"persistence_unit": "points", "persistence_duration_s": 30}):
        with pytest.raises(OnsetConfigError, match=r"\[x\]\.persistence_"):
            parse_persistence(bad, "[x]")


def test_unit_name_names_t():
    from opspilot.verifier.onset import unit_name
    assert unit_name(SD(30)) == "distinct samples (or 30 s continuously)"
    assert unit_name(DS) == "distinct samples" and unit_name(CFG) == "points"


def _section_edit_keys(text: str, section: str, lines: list[str]) -> str:
    out, cur = [], None
    for line in _drop_unit_keys(text, section).splitlines(True):
        s = line.strip()
        out.append(line)
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1]
            if cur == section:
                out += [f"{x}\n" for x in lines]
    return "".join(out)


DURATION = {"check2": lambda c: c.onset.persistence_duration_s, "check3": lambda c: c.persistence_duration_s,
            "check4": lambda c: c.persistence_duration_s, "check5": lambda c: c.onset.persistence_duration_s,
            "check7": lambda c: c.persistence_duration_s}


@pytest.mark.parametrize("section", SECTIONS)
def test_each_check_reads_its_own_samples_or_duration(tmp_path, section):
    load, err, unit = LOADERS[section]
    good = ['persistence_unit = "samples_or_duration"', "persistence_duration_s = 12.5"]
    cfg = _copy(tmp_path, cfg_edit=lambda t: _section_edit_keys(t, section, good))
    c = load(cfg)
    assert unit(c) == "samples_or_duration" and DURATION[section](c) == 12.5
    for s in (s for s in SECTIONS if s != section):
        other = LOADERS[s][0](cfg)
        assert LOADERS[s][2](other) == LIVE.get(s, "points") and DURATION[s](other) is None
    no_t = _copy(tmp_path, cfg_edit=lambda t: _section_edit_keys(t, section, good[:1]))
    with pytest.raises(err, match="persistence_duration_s"):
        load(no_t)
    t_alone = _copy(tmp_path, cfg_edit=lambda t: _section_edit_keys(t, section, good[1:]))
    with pytest.raises(err, match="persistence_duration_s"):
        load(t_alone)
