"""scripts/draw_reserved_groups.py (decision D4) on synthetic labels and splits. The real labels, splits and
reserved file are never read or created; every path is a throwaway file."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from opspilot.eval import io
from opspilot.eval.config import EvalConfig
from opspilot.eval.errors import ConfigUnsetError
from opspilot.eval.reserved import load_reserved_case_ids

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("draw_reserved_groups", ROOT / "scripts" / "draw_reserved_groups.py")
drg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drg)

# group -> (dataset, system, service, fault, cases, which cases are in the sweep)
GROUPS = {
    "G1": ("RE2", "OB", "a", "cpu", ["zz-g1-1", "zz-g1-2", "zz-g1-3"], ["zz-g1-1"]),          # in the sweep
    "G2": ("RE2", "OB", "b", "mem", ["zz-g2-1", "zz-g2-2", "zz-g2-3"], []),                    # outside the sweep
    "G3": ("RE2", "SS", "c", "cpu", ["zz-g3-1", "zz-g3-2"], []),                               # outside the sweep
    "G4": ("RE2", "TT", "d", "disk", ["zz-g4-1", "zz-g4-2", "zz-g4-3"], ["zz-g4-1"]),          # holds the excluded case
    "G5": ("RE3", "OB", "e", "f1", ["zz-g5-1", "zz-g5-2", "zz-g5-3"], ["zz-g5-1", "zz-g5-2"]),
    "G6": ("RE3", "OB", "e", "f2", ["zz-g6-1", "zz-g6-2", "zz-g6-3"], ["zz-g6-1"]),
    "G7": ("RE3", "SS", "g", "f1", ["zz-g7-1", "zz-g7-2", "zz-g7-3"], ["zz-g7-1"]),
    "G8": ("RE3", "TT", "h", "f3", ["zz-g8-1", "zz-g8-2", "zz-g8-3"], ["zz-g8-1"]),
    "G9": ("RE3", "TT", "h", "f4", ["zz-g9-1", "zz-g9-2", "zz-g9-3"], ["zz-g9-1"]),
    "G10": ("RE3", "SS", "i", "f2", ["zz-g10-1", "zz-g10-2", "zz-g10-3"], ["zz-g10-1"]),       # only 1 of 3 in the sweep
    "G11": ("RE3", "SS", "j", "f5", ["zz-g11-1", "zz-g11-2", "zz-g11-3"], []),                 # outside the sweep (RE3)
}
EXCLUDED_CASE = "zz-g4-1"
ALL_IDS = sorted(c for g in GROUPS.values() for c in g[4])
SWEEP = sorted(c for g in GROUPS.values() for c in g[5])
POOL = ["G5", "G6", "G7", "G8", "G9", "G10"]            # RE3 groups with a sweep case (G11 is outside, G4 is excluded)
OUTSIDE = ["G2", "G3", "G11"]


@pytest.fixture(autouse=True)
def dev(monkeypatch):
    monkeypatch.setattr(io, "dev_case_ids", lambda: frozenset(ALL_IDS))


def toml(path, seed=20261114, pilot_seed=20261115, pilot_min=3):
    path.write_text("[reserved]\n" + (f"seed = {seed}\n" if seed is not None else "")
                    + f"[pilot]\nseed = {pilot_seed}\nmin_cases = {pilot_min}\n", encoding="utf-8")
    return path


class Env:
    def __init__(self, root):
        self.root = root
        (root / "splits").mkdir()
        self.labels, self.dev, self.sweep = root / "labels.csv", root / "splits" / "dev.csv", root / "splits" / "sweep.csv"
        self.pilot = root / "splits" / "pilot_cases.json"
        self.out, self.config = root / "splits" / "reserved_remeasure.json", toml(root / "eval.toml")
        self.labels.write_text("case_id,dataset,system,root_cause_service,fault_type\n" + "".join(
            f"{c},{g[0]},{g[1]},{g[2]},{g[3]}\n" for g in GROUPS.values() for c in g[4]))
        self.dev.write_text("case_id\n" + "".join(f"{c}\n" for c in ALL_IDS))
        self.sweep.write_text("case_id\n" + "".join(f"{c}\n" for c in SWEEP))

    def sealed(self):
        """A throwaway project tree's sealed paths: its splits/test.csv and data/sealed/. The real ones are never used."""
        from opspilot.eval.guards import SealedPaths
        return SealedPaths(self.root)

    def argv(self, *extra, out=None, pilot=None):
        return ["--labels", str(self.labels), "--dev-cases", str(self.dev), "--sweep-cases", str(self.sweep),
                "--config", str(self.config), "--out", str(out or self.out), "--pilot-out", str(pilot or self.pilot),
                "--exclude-case", EXCLUDED_CASE, *extra]

    def run(self, *extra, **kw):
        return drg.main(self.argv(*extra, **kw), sealed=self.sealed())


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def expected_draw(seed, n=4):
    """The documented rule, written out independently: rank the pool groups by SHA-256 of [seed, dataset,
    system, service, fault], smallest first, take n."""
    def rank(g):
        key = [GROUPS[g][0], GROUPS[g][1], GROUPS[g][2], GROUPS[g][3]]
        return int.from_bytes(hashlib.sha256(json.dumps([seed, *key]).encode()).digest(), "big")
    return sorted(POOL, key=rank)[:n]


def ids_of(groups):
    return sorted(c for g in groups for c in GROUPS[g][4])


def test_the_reserved_set_is_the_outside_groups_plus_four_whole_re3_groups_from_the_sweep(env, capsys):
    assert env.run() == 0
    got = json.loads(env.out.read_text())
    drawn = expected_draw(20261114)
    assert got == ids_of(OUTSIDE + drawn) and got == sorted(set(got))             # sorted, distinct, nothing else
    # whole groups: every case of a drawn group is in, including those that are not in the sweep (G10, G5 partly)
    for g in drawn:
        assert set(GROUPS[g][4]) <= set(got)
        assert GROUPS[g][0] == "RE3" and GROUPS[g][5]                              # RE3, with a case in the sweep
    # the group holding the excluded case, the sweep-only RE2 group and the outside RE3 group's neighbours
    assert not set(GROUPS["G4"][4]) & set(got) and EXCLUDED_CASE not in got
    assert not set(GROUPS["G1"][4]) & set(got)
    # the three outside groups (RE2 OB, RE2 SS and RE3 SS) are all there: 3 + 2 + 3 cases
    assert set(ids_of(OUTSIDE)) <= set(got) and len(ids_of(OUTSIDE)) == 8
    assert len(drawn) == 4 and len(got) == 8 + sum(len(GROUPS[g][4]) for g in drawn)


def test_the_output_matches_what_load_reserved_case_ids_expects(env, capsys):
    assert env.run() == 0
    out = capsys.readouterr().out
    sha = hashlib.sha256(env.out.read_bytes()).hexdigest()
    assert f"sha256 {sha}" in out
    cfg = EvalConfig({"reserved": {"sha256": sha, "seed": 20261114}}, "t")
    assert load_reserved_case_ids(cfg, env.out) == frozenset(json.loads(env.out.read_text()))


def test_counts_per_dataset_and_system_and_no_case_id_is_printed(env, capsys):
    assert env.run() == 0
    out = capsys.readouterr().out
    # outside the sweep: RE2 OB 1 group / 3 cases (G2), RE2 SS 1 / 2 (G3), RE3 SS 1 / 3 (G11)
    lines = {tuple(l.split()[:2]): l.split()[2:] for l in out.splitlines() if l.startswith(("RE2", "RE3"))}
    assert lines[("RE2", "OB")][:2] == ["1", "3"] and lines[("RE2", "SS")][:2] == ["1", "2"]
    # RE3 SS: outside G11 (1 group, 3 cases) plus whatever the draw took from G7 and G10 (3 cases each)
    drawn = expected_draw(20261114)
    ss_drawn = [g for g in drawn if GROUPS[g][:2] == ("RE3", "SS")]
    cells = lines[("RE3", "SS")]
    assert cells[:2] == ["1", "3"] and cells[2:4] == [str(len(ss_drawn)), str(3 * len(ss_drawn))]
    assert "seed 20261114" in out and "3 group(s) outside the sweep, 4 drawn" in out
    assert not any(c in out for c in ALL_IDS)                                   # never case IDs


def test_dry_run_prints_only_counts_and_writes_nothing(env, capsys):
    assert env.run("--dry-run") == 0
    out = capsys.readouterr().out
    assert not env.out.exists() and "dry run: nothing written" in out
    assert not any(c in out for c in ALL_IDS) and "sha256" not in out
    assert "outside the sweep groups" in out and "total" in out
    # a dry run when the file exists says a real run would refuse, and still touches nothing
    env.out.write_text("[]")
    assert env.run("--dry-run") == 0
    assert "a real run would refuse" in capsys.readouterr().out and env.out.read_text() == "[]"


def test_it_refuses_to_overwrite_an_existing_file(env, capsys):
    env.out.write_text('["keep-me"]')
    assert env.run() == 2
    assert "already exists; refusing to overwrite" in capsys.readouterr().err
    assert env.out.read_text() == '["keep-me"]'
    # a second real run after a first one is refused too, and the file is unchanged
    env.out.unlink()
    assert env.run() == 0
    first = env.out.read_bytes()
    assert env.run() == 2 and env.out.read_bytes() == first


def test_the_draw_depends_on_the_seed_and_not_on_python(env, tmp_path):
    other = toml(tmp_path / "other.toml", seed=7)
    assert env.run() == 0
    a = env.out.read_bytes()
    out2 = tmp_path / "splits" / "second.json"
    assert drg.main(env.argv(out=out2, pilot=tmp_path / 'splits' / 'p2.json'), sealed=env.sealed()) == 0 and out2.read_bytes() == a   # same seed: identical file
    env.config = other
    out3 = tmp_path / "splits" / "third.json"
    assert drg.main(env.argv(out=out3, pilot=tmp_path / 'splits' / 'p3.json'), sealed=env.sealed()) == 0
    assert json.loads(out3.read_text()) == ids_of(OUTSIDE + expected_draw(7))
    assert expected_draw(7) != expected_draw(20261114)                               # the seed matters here


def test_a_missing_seed_or_too_small_a_pool_stops_clearly(env, capsys):
    env.config = toml(env.root / "noseed.toml", seed=None)
    assert env.run() == 2 and "reserved.seed" in capsys.readouterr().err and not env.out.exists()
    env.config = toml(env.root / "eval2.toml")
    assert env.run("--n-draw", "7") == 2
    assert "only 6 RE3 group(s) in the sweep are available" in capsys.readouterr().err and not env.out.exists()


def test_the_excluded_case_is_checked_and_can_be_changed(env, capsys):
    assert env.run("--exclude-case", "zz-nope") == 2 and "not a dev case" in capsys.readouterr().err
    # excluding an RE3 group's case removes that group from the pool: 5 left, so a draw of 5 takes all of them
    assert env.run("--exclude-case", "zz-g5-1", "--n-draw", "5") == 0
    got = json.loads(env.out.read_text())
    assert not set(GROUPS["G5"][4]) & set(got) and set(ids_of(["G6", "G7", "G8", "G9", "G10"])) <= set(got)


def test_sealed_output_and_non_dev_inputs_are_refused(env, capsys):
    sealed = env.root / "splits" / "test.csv"                  # the throwaway tree's sealed file, by name; never written
    assert env.run(out=sealed) == 2 and "SealedAccessError" in capsys.readouterr().err and not sealed.exists()
    inside = env.root / "data" / "sealed" / "reserved.json"
    assert env.run(out=inside) == 2 and "SealedAccessError" in capsys.readouterr().err and not inside.exists()
    env.sweep.write_text("case_id\n" + "".join(f"{c}\n" for c in SWEEP) + "zz-not-dev\n")
    assert env.run() == 2 and "not in the dev split" in capsys.readouterr().err and not env.out.exists()


def expected_pilot(seed, reserved_groups, min_cases):
    """The documented rule, written out independently: rank the non-reserved sweep groups, add them until at least
    `min_cases` sweep cases are held; each group contributes only its sweep cases."""
    def rank(g):
        return int.from_bytes(hashlib.sha256(json.dumps([seed, *GROUPS[g][:4]]).encode()).digest(), "big")
    pool = [g for g, v in GROUPS.items() if v[5] and g not in reserved_groups]
    out, n = [], 0
    for g in sorted(pool, key=rank):
        if n >= min_cases:
            break
        out.append(g)
        n += len(GROUPS[g][5])
    return out


def sweep_ids_of(groups):
    return sorted(c for g in groups for c in GROUPS[g][5])


def test_the_pilot_is_the_sweep_cases_of_whole_non_reserved_groups_disjoint_from_the_reserved_set(env, capsys):
    assert env.run() == 0
    reserved_groups = OUTSIDE + expected_draw(20261114)
    pilot_groups = expected_pilot(20261115, reserved_groups, 3)
    got = json.loads(env.pilot.read_text())
    assert got == sweep_ids_of(pilot_groups) and got == sorted(set(got)) and len(got) >= 3
    assert set(got) <= set(SWEEP)                                                      # every pilot case is in the sweep
    assert not set(got) & set(json.loads(env.out.read_text()))                         # disjoint by case ...
    reserved_ids = set(json.loads(env.out.read_text()))
    for g in GROUPS:                                                                   # ... and by group
        assert not (set(GROUPS[g][4]) & reserved_ids and set(GROUPS[g][4]) & set(got))
    out = capsys.readouterr().out
    assert f"pilot sha256 {hashlib.sha256(env.pilot.read_bytes()).hexdigest()}" in out
    assert "pilot: seed 20261115" in out and not any(c in out for c in ALL_IDS)


def test_a_chosen_group_lists_only_its_sweep_cases_and_groups_stop_at_the_minimum(env):
    assert env.run() == 0
    reserved_groups = OUTSIDE + expected_draw(20261114)
    got = set(json.loads(env.pilot.read_text()))
    chosen = expected_pilot(20261115, reserved_groups, 3)
    assert any(set(GROUPS[g][4]) - got for g in chosen)                                # non-sweep members are left out
    assert len(got) >= 3 and len(got) - len(GROUPS[chosen[-1]][5]) < 3                 # last group was needed


def test_the_pilot_depends_on_its_own_seed_and_not_on_the_reserved_draw(env, tmp_path):
    reserved_groups = OUTSIDE + expected_draw(20261114)
    seeds = [s for s in range(1, 60) if expected_pilot(s, reserved_groups, 3) != expected_pilot(20261115, reserved_groups, 3)]
    assert seeds                                              # the seed matters in this fixture
    env.config = toml(tmp_path / "p.toml", pilot_seed=seeds[0])
    assert env.run() == 0
    assert json.loads(env.pilot.read_text()) == sweep_ids_of(expected_pilot(seeds[0], reserved_groups, 3))
    assert json.loads(env.out.read_text()) == ids_of(reserved_groups)                 # reserved set unchanged


def test_a_pilot_minimum_the_pool_cannot_meet_stops_and_writes_nothing(env, capsys):
    env.config = toml(env.root / "big.toml", pilot_min=100)
    assert env.run() == 2 and "the pilot needs at least 100" in capsys.readouterr().err
    assert not env.out.exists() and not env.pilot.exists()


def test_an_existing_pilot_file_stops_the_run_before_the_reserved_file_is_written(env, capsys):
    env.pilot.write_text('["keep-me"]')
    assert env.run() == 2 and "already exists; refusing to overwrite" in capsys.readouterr().err
    assert env.pilot.read_text() == '["keep-me"]' and not env.out.exists()


def test_pilot_only_writes_just_the_pilot_and_needs_the_matching_reserved_file(env, capsys):
    assert env.run("--pilot-only") == 2 and "missing or differs" in capsys.readouterr().err and not env.pilot.exists()
    assert env.run() == 0
    reserved = env.out.read_bytes()
    env.pilot.unlink()
    assert env.run("--pilot-only") == 0 and env.pilot.exists() and env.out.read_bytes() == reserved
    assert "pilot sha256" in capsys.readouterr().out
    env.pilot.unlink()
    env.out.write_text('["other"]')
    assert env.run("--pilot-only") == 2 and not env.pilot.exists() and env.out.read_text() == '["other"]'


def test_the_pilot_output_may_not_be_sealed_and_a_dry_run_writes_no_pilot(env, capsys):
    sealed = env.root / "splits" / "test_pilot.json"          # splits/test* is refused by name
    assert env.run(pilot=sealed) == 2 and "SealedAccessError" in capsys.readouterr().err and not sealed.exists()
    assert env.run("--dry-run") == 0
    out = capsys.readouterr().out
    assert not env.pilot.exists() and "pilot: seed 20261115" in out and "sha256" not in out


def test_the_committed_config_and_files_agree(monkeypatch):
    monkeypatch.undo()                                       # the real dev split, not the synthetic one (dev IDs only)
    cfg = EvalConfig.load(ROOT / "configs" / "eval.toml")
    assert cfg.reserved_seed() == 20261114 and cfg.pilot_seed() == 20261115 and cfg.pilot_min_cases() == 30
    reserved, pilot = ROOT / "splits" / "reserved_remeasure.json", ROOT / "splits" / "pilot_cases.json"
    assert hashlib.sha256(reserved.read_bytes()).hexdigest() == cfg.require("reserved.sha256")
    assert hashlib.sha256(pilot.read_bytes()).hexdigest() == cfg.require("pilot.sha256")
    r, p = json.loads(reserved.read_text()), json.loads(pilot.read_text())
    assert load_reserved_case_ids(cfg) == frozenset(r) and len(p) >= 30 and not set(r) & set(p)
    sweep = set(io.load_split(ROOT / "splits" / "dev_sweep60.csv"))
    assert set(p) <= sweep                                   # every pilot case has a sweep diagnosis
