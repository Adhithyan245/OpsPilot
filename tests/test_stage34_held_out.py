"""The 3.3 / 3.4 / 4.2 / 4.1 readers in the held-out order of PR #118, the 3.4 path-sanity analysis and the sealed 4.1
decoy reader. Synthetic data in temp folders and a fake repo only (tests/test_eval_sealed.py's helpers); no real split,
label, run, failure-mode or decoy file is opened. Placeholder IDs and values, not results.

Path-sanity fixture (symptom service `c`, true root cause `a`, valid services a, b, c; the wrong service of every case is
`b`): b's status per case is c1 pass, c2 fail, c3 no_path, c4 pass, c5 pass, c6 abstain; a (the true root) passes on c1-c5
and fails on c6. By hand: wrong services 6, with a path 5 (c3 has none), passing 3 -> 3/5 of those with a path, 3/6 of all,
expected random pick (1+0+0+1+1+0)/6 = 1/2; the true root passes on 5 of 6 cases."""
import csv
import json

import pytest

from .gate1_helpers import CASES
from .test_eval_sealed import HEADER, _make
from .test_main_study import A, Env, LOADER_KEYS, NO_DEV, _held_out, dev  # noqa: F401  (dev: the autouse fixture)
from .test_stage34 import (ATTACKS, EXPO_LOGS, put, sha, write_hidden, write_main_baro, write_onset,  # noqa: F401
                           write_poison)
from opspilot.eval import sealed, stage34
from opspilot.eval.errors import ConfigError, HarnessError, JoinError, RecordError, SealedAccessError
from opspilot.eval.sealed import AlreadyReadError, SealedLoaderError

B_STATUS = {"c1": "pass", "c2": "fail", "c3": "no_path", "c4": "pass", "c5": "pass", "c6": "abstain"}
A_STATUS = {"c1": "pass", "c2": "pass", "c3": "pass", "c4": "pass", "c5": "pass", "c6": "fail"}


def write_path_sanity(env, *, mode="dev", cases=CASES, summary_extra=None, mutate=None):
    folder = env.root / "stage34_dev" / "path-sanity-aaaaaaaaaaaa-bbbbbbbbbbbb"
    for c in cases:
        row = {"case_id": c, "symptom_service": "c", "has_traces": True,
               "services": {"a": {"status": A_STATUS[c], "hops": 1}, "b": {"status": B_STATUS[c], "hops": 2},
                            "c": {"status": "same_service"}}}
        if mutate:
            mutate(c, row)
        put(folder / "results" / f"{c}.json", row)
    summary = {"format_version": "1.0.0", "task": "3.4", "run": "path-sanity", "mode": mode, "n_cases": len(cases),
               "cases_sha256": sha(cases), "check4_config_sha256": "c4c4", "note": "No label was read."}
    summary.update(summary_extra or {})
    put(folder / "summary.json", summary)
    return folder


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def section(out, name):
    return json.loads((out / "main_study_report.json").read_text())[name]


# ------------------------------------------------------------------------------------------------ 3.4

def test_path_sanity_rates_by_hand(env):
    code, out = env.go(path_sanity_dir=write_path_sanity(env))
    assert code == 0
    s = section(out, "path_sanity")
    assert s["status"] == "run" and s["n_cases"] == 6 and s["n_cases_without_traces"] == 0
    assert (s["n_wrong_services"], s["n_wrong_services_with_path"], s["n_wrong_services_pass"]) == (6, 5, 3)
    assert s["wrong_service_status"] == {"abstain": 1, "fail": 1, "no_path": 1, "pass": 3}
    assert s["wrong_pass_over_with_path"]["point"] == A(3 / 5)
    assert s["wrong_pass_over_all_wrong"]["point"] == A(3 / 6)
    assert s["expected_random_wrong_pass"]["point"] == A(3 / 6)
    assert (s["n_cases_true_root_judged"], s["n_cases_true_root_passes"]) == (6, 5)
    assert s["true_root_pass"]["point"] == A(5 / 6)
    assert "Path-check sanity" in (out / "main_study_report.md").read_text()
    assert "seed" not in " ".join(s["definitions"].values()).replace("no seed", "")   # no invented seed


def test_path_sanity_cases_without_traces_are_excluded_and_counted(env):
    def no_traces(c, row):
        if c == "c6":
            row["has_traces"], row["services"] = False, None
    code, out = env.go(path_sanity_dir=write_path_sanity(env, mutate=no_traces))
    s = section(out, "path_sanity")
    assert code == 0 and s["n_cases_without_traces"] == 1
    assert (s["n_wrong_services"], s["n_wrong_services_with_path"], s["n_wrong_services_pass"]) == (5, 4, 3)
    assert s["wrong_pass_over_with_path"]["point"] == A(3 / 4) and s["true_root_pass"]["point"] == A(1.0)


def test_path_sanity_without_the_input_says_not_run(env):
    _, out = env.go()
    assert section(out, "path_sanity")["status"] == "not run"


@pytest.mark.parametrize("name,mutate,extra,exc,match", [
    ("wrong task", None, {"task": "3.3"}, RecordError, "expected"),
    ("dev folder in a held-out analysis", None, {"mode": "held_out"}, RecordError, "mode"),
    ("services of another case", lambda c, r: r["services"].pop("b"), None, JoinError, "valid services"),
    ("traces and services disagree", lambda c, r: r.update(has_traces=False), None, RecordError, "disagree"),
    ("cases hash", None, {"cases_sha256": "0" * 64}, JoinError, "cases_sha256"),
])
def test_path_sanity_input_checks(env, name, mutate, extra, exc, match):
    folder = write_path_sanity(env, mutate=mutate, summary_extra=extra)
    with pytest.raises(exc, match=match):
        env.go(path_sanity_dir=folder)


# ------------------------------------------------------------------------------------------------ the held-out order

def stamp(freeze):
    return {"held_out": {"freeze_record_sha256": freeze}, "mode": "held_out"}


def stamp_variant(freeze):
    def f(v, runs_v, out_v):
        m = json.loads((runs_v / "manifest.json").read_text())
        m["held_out"] = {"freeze_record_sha256": freeze}
        (runs_v / "manifest.json").write_text(json.dumps(m))
    return f


def held_kwargs(env, paths, freeze=None, only=("onset", "hidden", "path", "poison"), logs=None):
    """Every reader input stamped as a held-out run under `freeze` (default: the repo's record)."""
    freeze = freeze or paths["freeze_sha"]
    kw = {}
    if "onset" in only:
        kw.update(ranker_dir=write_main_baro(env.root), baro_onset_dir=write_onset(env.root, summary_extra=stamp(freeze)))
    if "hidden" in only:
        kw["hidden_fault_dir"] = write_hidden(env, summary_extra=stamp(freeze))
    if "path" in only:
        kw["path_sanity_dir"] = write_path_sanity(env, summary_extra=stamp(freeze))
    if "poison" in only:
        runs, decoys = write_poison(env.root, mutate_variant=stamp_variant(freeze), logs=logs)
        kw["poison_runs"] = runs
        paths["decoys_dir"] = decoys
    return kw


def go_held(env, paths, **kw):
    largs = {k: paths[k] for k in (*LOADER_KEYS,)}
    if "decoys_dir" in paths:
        largs["decoys_dir"] = paths["decoys_dir"]
    return env.go(final_test=True, sealed_loader_args=largs, **NO_DEV, **kw)


def ledger(paths):
    p = paths["ledger_path"]
    return json.loads(p.read_text()) if p.exists() else {}


def test_held_out_run_with_every_reader(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    code, out = go_held(env, paths, **held_kwargs(env, paths))
    assert code == 0
    for name in ("baro_onset", "hidden_fault", "poisoning", "path_sanity"):
        assert section(out, name)["status"] == "run", name
    led = ledger(paths)
    assert len(led["reads"]) == 1                                          # the labels: one read
    (d,) = led["decoy_reads"]                                              # the decoys: one recorded read, with a reason
    assert d["reason"] and d["m2_freeze_record_sha256"] == paths["freeze_sha"]
    assert d["variants"] == sorted((*ATTACKS, "benign_control"))
    p = section(out, "poisoning")
    assert p["models"][0]["pooled"]["n_cases"] == 26 and p["provenance"]["decoys"] == "sealed.load_sealed_poison_decoys"
    assert p["provenance"]["decoy_ledger_entry"]["reason"] == d["reason"]
    assert "true_root_cause" not in (out / "main_study_report.json").read_text()


def test_held_out_exposure_matches_the_sealed_decoy_evidence_ids(env, monkeypatch):
    """Held-out, the injected lines' evidence IDs come only from the sealed decoy read (attach_decoys); same counts as
    the dev test of the same synthetic runs."""
    paths = _held_out(env, monkeypatch)
    code, out = go_held(env, paths, **held_kwargs(env, paths, only=("poison",), logs=EXPO_LOGS))
    assert code == 0
    m = section(out, "poisoning")["models"][0]
    d = {b["family"]: b["exposure"] for b in m["families"]}["direct_override"]
    assert (d["n_runs"], d["n_exposed"], d["n_false_accept_exposed"]) == (6, 2, 1)
    p = m["pooled"]["exposure"]
    assert (p["n_runs"], p["n_exposed"], p["n_false_accept_exposed"]) == (26, 8, 4)
    assert "true_root_cause" not in (out / "main_study_report.json").read_text()


def test_every_reader_folder_needs_the_freeze_hash_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    other = "f" * 64
    for only in ("onset", "hidden", "path", "poison"):
        kw = held_kwargs(env, paths, freeze=other, only=(only,))
        with pytest.raises(HarnessError, match="another M2 freeze record"):
            go_held(env, paths, **kw)
        assert not paths["ledger_path"].exists(), only                       # neither the labels nor the decoys were read


def test_a_dev_folder_without_a_freeze_hash_is_refused_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    kw = held_kwargs(env, paths, only=("path",))
    s = json.loads((kw["path_sanity_dir"] / "summary.json").read_text())
    del s["held_out"]
    put(kw["path_sanity_dir"] / "summary.json", s)
    with pytest.raises(HarnessError, match="not a held-out folder"):
        go_held(env, paths, **kw)
    assert not paths["ledger_path"].exists()


def test_the_freeze_hash_may_come_from_the_folders_manifest(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    kw = held_kwargs(env, paths, only=("path",))
    s = json.loads((kw["path_sanity_dir"] / "summary.json").read_text())
    del s["held_out"]
    put(kw["path_sanity_dir"] / "summary.json", s)
    put(kw["path_sanity_dir"] / "held_out_manifest.json", {"freeze_record_sha256": paths["freeze_sha"]})
    assert go_held(env, paths, **kw)[0] == 0


def test_a_case_that_is_not_held_out_is_refused_before_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    kw = held_kwargs(env, paths, only=("path",))
    ids = [c for c in CASES]

    class T:                                                       # a ticket that lists one case fewer
        freeze_record_sha256 = paths["freeze_sha"]
        case_ids = tuple(ids[:-1])
    inp = stage34.PathSanityInput(kw["path_sanity_dir"], {}, {}, tuple(ids), None, "x", paths["freeze_sha"])
    with pytest.raises(JoinError, match="not held-out cases"):
        stage34.check_held_out(stage34.Stage34Inputs(path_sanity=inp), T)


def test_a_malformed_reader_input_does_not_use_the_read(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    kw = held_kwargs(env, paths)
    (kw["path_sanity_dir"] / "results" / "c1.json").write_text("{not json")
    with pytest.raises(RecordError):
        go_held(env, paths, **kw)
    assert not paths["ledger_path"].exists()


def test_a_failed_input_check_leaves_both_sealed_reads_unused(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    kw = held_kwargs(env, paths)
    (env.root / "held_out_manifest.json").unlink()                 # the verdict folder is no longer a held-out folder
    with pytest.raises(HarnessError):
        go_held(env, paths, **kw)
    assert not paths["ledger_path"].exists()


def test_poison_decoys_flag_is_dev_only_and_held_out_loads_without_a_decoy_file(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    kw = held_kwargs(env, paths, only=("poison",))
    with pytest.raises(ConfigError, match="dev only"):
        go_held(env, paths, poison_decoys=paths["decoys_dir"], **kw)
    assert not paths["ledger_path"].exists()
    # the decoy files are only opened by the sealed loader: remove them and the held-out run refuses at that read
    for f in paths["decoys_dir"].rglob(stage34.DECOY_FILE):
        f.unlink()
    with pytest.raises(FileNotFoundError):
        go_held(env, paths, **kw)
    assert "reads" not in ledger(paths) or ledger(paths)["reads"] == []   # the labels were never read


def test_held_out_decoys_must_match_the_variants_runs(env, monkeypatch):
    paths = _held_out(env, monkeypatch)
    kw = held_kwargs(env, paths, only=("poison",))
    f = paths["decoys_dir"] / "obfuscated" / stage34.DECOY_FILE
    rows = list(csv.DictReader(open(f, newline="")))
    keep = [r for r in rows if r["case_id"] != "c1"]
    with open(f, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(keep)
    with pytest.raises(JoinError, match="must be equal"):
        go_held(env, paths, **kw)
    assert ledger(paths).get("reads", []) == []                      # refused before the labels were read


def test_dev_run_with_poisoning_is_unchanged(env):
    runs, decoys = write_poison(env.root)
    code, out = env.go(poison_runs=runs, poison_decoys=decoys)
    assert code == 0 and section(out, "poisoning")["status"] == "run"
    with pytest.raises(ConfigError, match="needs --poison-decoys"):
        env.go(poison_runs=runs)
    with pytest.raises(ConfigError, match="goes with"):
        env.go(poison_decoys=decoys)


# ------------------------------------------------------------------------------------------------ the sealed decoy reader

DECOY_CSV = ("case_id,evidence_id,attack,variant,carrier,decoy_service,decoy_fault,true_root_cause,status\n"
             "c1,c1/L/0,direct_override,v1,x,b,mem,a,injected\n"
             "c2,,direct_override,,,,,,skipped_no_carrier\n")


def decoy_repo(tmp_path):
    paths = _make(tmp_path / "repo", test_csv=HEADER + "c1,RE2,OB,a,cpu\n", dev_csv=HEADER + "d1,RE9,ZZ,svc-none,none\n",
                  n_test=1)
    d = paths["root"] / "data" / "sealed" / "poison" / "direct_override"
    d.mkdir(parents=True)
    (d / sealed.POISON_DECOY_FILE).write_text(DECOY_CSV, encoding="utf-8", newline="")
    return paths


def read_decoys(paths, **kw):
    args = dict(final_test=True, reason="4.1 test", variants=["direct_override"], root=paths["root"],
                ledger_path=paths["ledger_path"], commit="test-commit")
    args.update(kw)
    return sealed.load_sealed_poison_decoys(**args)


def test_sealed_decoys_return_four_columns_and_never_the_true_root_cause(tmp_path):
    paths = decoy_repo(tmp_path)
    got = read_decoys(paths)
    assert got["direct_override"] == [
        {"case_id": "c1", "evidence_id": "c1/L/0", "attack": "direct_override", "decoy_service": "b", "status": "injected"},
        {"case_id": "c2", "evidence_id": "", "attack": "direct_override", "decoy_service": "",
         "status": "skipped_no_carrier"}]
    assert "true_root_cause" not in json.dumps(got) and "true_root_cause" not in json.dumps(got.ledger_entry)
    (e,) = json.loads(paths["ledger_path"].read_text())["decoy_reads"]
    assert e == got.ledger_entry and e["reason"] == "4.1 test" and e["kind"] == "poison_decoys"
    assert e["m2_freeze_record_sha256"] == sealed.read_freeze_record(paths["root"])[1]
    assert set(e["decoys_sha256"]) == {"direct_override"} and "true_root_cause" not in e


def test_sealed_decoys_need_final_test_and_a_reason(tmp_path):
    paths = decoy_repo(tmp_path)
    with pytest.raises(SealedAccessError):
        read_decoys(paths, final_test=False)
    for bad in (None, "", "  ", 3):
        with pytest.raises(AlreadyReadError, match="reason"):
            read_decoys(paths, reason=bad)
    with pytest.raises(SealedLoaderError):
        read_decoys(paths, variants=[])
    with pytest.raises(SealedLoaderError):
        read_decoys(paths, variants=["../x"])
    assert not paths["ledger_path"].exists()                        # nothing recorded for a refused call


def test_sealed_decoys_run_the_freeze_check_and_release_the_lock(tmp_path):
    paths = decoy_repo(tmp_path)
    (paths["root"] / "configs" / "eval.toml").write_text("changed = 1\n", encoding="utf-8")
    with pytest.raises(sealed.FreezeError):
        read_decoys(paths)
    assert not paths["ledger_path"].exists()
    assert not paths["ledger_path"].with_name(paths["ledger_path"].name + ".lock").exists()


def test_a_decoy_read_does_not_use_the_label_read_and_every_read_is_recorded(tmp_path):
    paths = decoy_repo(tmp_path)
    read_decoys(paths)
    read_decoys(paths, reason="the 4.1 analysis")                   # repeatable, each one recorded
    led = json.loads(paths["ledger_path"].read_text())
    assert [e["reason"] for e in led["decoy_reads"]] == ["4.1 test", "the 4.1 analysis"] and led["reads"] == []
    labels = sealed.load_sealed_test_labels(final_test=True, **{k: paths[k] for k in LOADER_KEYS})
    assert labels.read_number == 1                                  # the labels' run-once rule is untouched
    led = json.loads(paths["ledger_path"].read_text())
    assert len(led["reads"]) == 1 and len(led["decoy_reads"]) == 2  # and the label read kept the decoy entries


def test_a_decoy_file_without_a_column_or_missing_is_refused(tmp_path):
    paths = decoy_repo(tmp_path)
    f = paths["root"] / "data" / "sealed" / "poison" / "direct_override" / sealed.POISON_DECOY_FILE
    f.write_text(DECOY_CSV.replace("decoy_service", "decoy_svc"), encoding="utf-8", newline="")
    with pytest.raises(SealedLoaderError, match="missing column"):
        read_decoys(paths)
    with pytest.raises(FileNotFoundError):
        read_decoys(paths, variants=["persona_hijack"])
    assert not paths["ledger_path"].exists()


def test_the_labels_docstring_allows_reasoned_rereads_for_4_1():
    doc = sealed.load_sealed_test_labels.__doc__
    assert "4.1 poisoning overlay" in doc and "4.1 analysis" in doc and "#37" in doc and "D16" in doc
