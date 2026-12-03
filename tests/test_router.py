"""Verdict router and retry loop (task 2.3). Uses only the hand-made fixtures in
tests/fixtures/verifier/; no store, no model calls. The rules under test are PROVISIONAL
(configs/verifier.toml [router], docs/verifier/ROUTER.md)."""
from __future__ import annotations

import copy
import json
import tomllib
from pathlib import Path

import pytest

from opspilot.router import (
    build_feedback,
    decide_verdict,
    load_router_config,
    make_record,
    route,
    run_retry_loop,
)
from opspilot.verifier.record import (
    CONFIG_PATH,
    SCHEMA_VERSION,
    applicable_score,
    config_hash,
    validate_verdict_record,
)

FIX = Path(__file__).parent / "fixtures" / "verifier"
JOIN = FIX / "joinable" / "re2-tt-004"


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _c(check_id: str, status: str, missing: list[str] | None = None) -> dict:
    return {"check_id": check_id, "status": status, "reason": f"hand-made {status}",
            "evidence_ids_used": [], "missing_evidence": missing or []}


# Check 5 is in the main arm (D15 (5)); not applicable here, so neutral for the router.
C5 = _c("check5", "abstain")


P, F = "pass", "fail"


@pytest.fixture(autouse=True)
def _verifier_root(tmp_path, monkeypatch):
    """The retry loop writes run and verdict records as it goes; keep them out of data/verifier."""
    monkeypatch.setenv("OPSPILOT_VERIFIER_DIR", str(tmp_path / "verifier"))
    return tmp_path / "verifier"
MISSING = ["symptom onset for ts-ui-dashboard"]


@pytest.fixture
def cfg():
    return load_router_config()


def _cfg_file(tmp_path: Path, **router) -> Path:
    """A copy of the committed config with [router] keys overridden (None = delete the key)."""
    with open(CONFIG_PATH, "rb") as fh:
        data = tomllib.load(fh)
    for k, v in router.items():
        if v is None:
            data["router"].pop(k, None)
        else:
            data["router"][k] = v

    def key(k):
        return k if k.replace("_", "a").replace("-", "a").isalnum() else json.dumps(k)

    def val(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, dict):      # inline table (no nested tables inside)
            return "{ " + ", ".join(f"{key(k)} = {val(x)}" for k, x in v.items()) + " }"
        if isinstance(v, list):
            return "[" + ", ".join(val(x) for x in v) + "]"
        return json.dumps(v)

    def emit(name, body, lines):
        # Dicts that themselves contain dicts become sub-tables; everything else is key = value.
        sub = {k: v for k, v in body.items() if isinstance(v, dict) and any(isinstance(x, dict) for x in v.values())}
        lines.append(f"[{name}]")
        lines += [f"{key(k)} = {val(v)}" for k, v in body.items() if k not in sub]
        for k, v in sub.items():
            emit(f"{name}.{key(k)}", v, lines)

    lines: list[str] = []
    for table, body in data.items():
        emit(key(table), body, lines)
    p = tmp_path / "verifier.toml"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


# ---------------------------------------------------------------- config


def test_committed_router_config(cfg):
    assert cfg.max_retries == 2 and cfg.max_attempts == 3
    assert cfg.send_back == ("reject",)
    assert (cfg.on_fail, cfg.on_abstain_missing, cfg.on_abstain_not_applicable, cfg.on_all_pass) == \
        ("reject", "not_sure", "neutral", "accept")
    assert cfg.accept_requires_pass is True


def test_config_copy_round_trips(tmp_path):
    p = _cfg_file(tmp_path)
    assert config_hash(p) == config_hash(CONFIG_PATH)
    assert load_router_config(p) == load_router_config()


@pytest.mark.parametrize("override, fragment", [
    ({"on_fail": "rejected"}, "on_fail must be one of"),
    ({"on_abstain_not_applicable": "ignore"}, "on_abstain_not_applicable must be one of"),
    ({"send_back": ["reject", "accept"]}, "must not hold 'accept'"),
    ({"send_back": ["maybe"]}, "unknown verdicts"),
    ({"max_retries": -1}, "max_retries must be an integer >= 0"),
    ({"max_retries": True}, "max_retries must be an integer >= 0"),
    ({"accept_requires_pass": "yes"}, "accept_requires_pass must be true or false"),
    ({"on_all_pass": None}, "missing ['on_all_pass']"),
    ({"extra_key": 1}, "unknown keys ['extra_key']"),
])
def test_bad_router_config_is_refused(tmp_path, override, fragment):
    with pytest.raises(ValueError, match=fragment.replace("[", r"\[").replace("]", r"\]")):
        load_router_config(_cfg_file(tmp_path, **override))


def test_missing_router_table_is_refused(tmp_path):
    p = tmp_path / "verifier.toml"
    p.write_text('[checks]\nopspilot = ["check1"]\nbaro_filter = ["baro_agreement"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="missing \\[router\\] table"):
        load_router_config(p)


# ---------------------------------------------------------------- verdict rules


@pytest.mark.parametrize("checks, verdict", [
    ([_c("check1", F), _c("check2", P), _c("check3", P)], "reject"),
    ([_c("check1", F), _c("check2", P), _c("check3", "abstain", MISSING)], "reject"),  # fail first
    ([_c("check1", P), _c("check2", P), _c("check3", "abstain", MISSING)], "not_sure"),
    ([_c("check1", P), _c("check2", P), _c("check3", "abstain")], "accept"),  # N/A is neutral
    ([_c("check1", P), _c("check2", P), _c("check3", P)], "accept"),
    ([_c("check1", "abstain"), _c("check2", "abstain"), _c("check3", "abstain")], "not_sure"),  # none applies
    ([_c("check1", "abstain"), _c("check2", "abstain", MISSING), _c("check3", "abstain")], "not_sure"),
])
def test_verdict_rules(cfg, checks, verdict):
    assert decide_verdict(checks, cfg) == verdict


def test_all_abstain_not_applicable_needs_accept_requires_pass(tmp_path):
    """Every check abstains as not applicable (score 0): not_sure while accept_requires_pass is
    true (committed, provisional); accept only when it is set false."""
    checks = [_c("check1", "abstain"), _c("check2", "abstain"), _c("check3", "abstain")]
    assert decide_verdict(checks, load_router_config()) == "not_sure"
    off = load_router_config(_cfg_file(tmp_path, accept_requires_pass=False))
    assert decide_verdict(checks, off) == "accept"


def test_not_applicable_abstain_can_be_made_strict(tmp_path):
    strict = load_router_config(_cfg_file(tmp_path, on_abstain_not_applicable="not_sure"))
    assert decide_verdict([_c("check1", P), _c("check2", P), _c("check3", "abstain")], strict) == "not_sure"


def test_empty_checks_refused(cfg):
    with pytest.raises(ValueError, match="at least one check"):
        decide_verdict([], cfg)


# ---------------------------------------------------------------- routing and the retry cap


# ---------------------------------------------------------------- rule 4a: "no check passed" -> "no check applies"
# D9 (c) changed rule 4a's wording from "no check passed" (pass_count == 0, router 0.1.0) to "no check
# applies" (applicable_count == 0). Once rules 1-3 have not matched, no check failed and every abstain
# is a not-applicable one, so every applicable check passed and the two conditions coincide. The
# tests below check that the change gives identical verdicts and router actions.


def _decide_verdict_v010(checks, cfg):
    """decide_verdict as it was before D9 (c) (verifier 0.1.0), kept verbatim as the reference."""
    from opspilot.verifier.record import CheckResult, pass_count
    results = [c if isinstance(c, CheckResult) else CheckResult.model_validate(c) for c in checks]
    if not results:
        raise ValueError("decide_verdict needs at least one check result")
    if any(c.status == "fail" for c in results):
        return cfg.on_fail
    if any(c.status == "abstain" and c.missing_evidence for c in results):
        return cfg.on_abstain_missing
    if cfg.on_abstain_not_applicable != "neutral" and any(c.status == "abstain" for c in results):
        return cfg.on_abstain_not_applicable
    verdict = cfg.on_all_pass
    if verdict == "accept" and cfg.accept_requires_pass and pass_count(results) == 0:
        return "not_sure"
    return verdict


def _action(verdict, attempt, cfg):
    return "sent_back" if verdict in cfg.send_back and attempt <= cfg.max_retries else "final"


# decide_verdict reads only each check's status and whether its missing_evidence is empty, so these
# five kinds cover every possible check result, and so every check list any test or fixture uses.
_KINDS = {"pass": ("pass", None), "fail": ("fail", None), "fail+missing": ("fail", ["m"]),
          "abstain+missing": ("abstain", ["m"]), "abstain_na": ("abstain", None)}


def _all_check_lists(max_len=4):
    import itertools
    for n in range(1, max_len + 1):
        for combo in itertools.product(_KINDS, repeat=n):
            yield [_c(f"check{i + 1}", *_KINDS[k]) for i, k in enumerate(combo)]


def _all_router_configs():
    import itertools

    from opspilot.router.router import VERDICTS, RouterConfig
    for on_fail, on_miss, on_na, on_all, arp, sb in itertools.product(
            VERDICTS, VERDICTS, (*VERDICTS, "neutral"), VERDICTS, (True, False),
            ((), ("reject",), ("not_sure",), ("reject", "not_sure"))):
        yield RouterConfig(max_retries=2, send_back=sb, on_fail=on_fail, on_abstain_missing=on_miss,
                           on_abstain_not_applicable=on_na, on_all_pass=on_all, accept_requires_pass=arp)


def test_rule_4a_change_is_identical_on_every_check_list_and_router_config():
    """Exhaustive: every check list of 1-4 checks over every kind of check result, under every value
    of every [router] verdict key (plus the committed config), at every attempt: same verdict and
    same router action as the 0.1.0 rule."""
    from opspilot.verifier.record import CheckResult
    cfgs = [load_router_config(), *_all_router_configs()]
    # Validated once up front (both functions accept CheckResults as they are), to keep this fast.
    lists = [[CheckResult.model_validate(c) for c in checks] for checks in _all_check_lists()]
    n = 0
    for cfg in cfgs:
        for checks in lists:
            old, new = _decide_verdict_v010(checks, cfg), decide_verdict(checks, cfg)
            assert new == old, (cfg, checks)
            for attempt in range(1, cfg.max_attempts + 1):
                assert route(checks, attempt, cfg).router.action == _action(old, attempt, cfg)
            n += 1
    assert n == len(cfgs) * (5 + 25 + 125 + 625)


def _fixture_check_lists():
    """Every check list in a committed fixture (all JSON under tests/fixtures holding checks[])."""
    root = Path(__file__).parent / "fixtures"
    out = []
    for path in sorted(root.rglob("*.json")):
        d = _read(path)
        if isinstance(d, dict) and isinstance(d.get("checks"), list) and d["checks"] \
                and all(isinstance(c, dict) and "status" in c for c in d["checks"]):
            out.append((path.relative_to(root).as_posix(), d))
    return out


def test_rule_4a_change_is_identical_on_every_fixture(cfg):
    """Every committed fixture's checks, routed by the committed config: same verdict and router
    action as the 0.1.0 rule, and (for opspilot records) as stored in the fixture."""
    found = _fixture_check_lists()
    names = {n for n, _ in found}
    assert {"verifier/joinable/re2-tt-004/verdict_record.opspilot.a1.json",
            "verifier/joinable/re2-tt-004/verdict_record.opspilot.a2.json",
            "verifier/verdict_record.valid.json"} <= names
    for name, d in found:
        checks = d["checks"]
        try:
            old = _decide_verdict_v010(checks, cfg)
        except ValueError:               # the deliberately invalid example (check6): both refuse it
            with pytest.raises(ValueError):
                decide_verdict(checks, cfg)
            continue
        assert decide_verdict(checks, cfg) == old, name
        attempt = (d.get("diagnosis") or {}).get("attempt", 1)
        assert route(checks, attempt, cfg).router.action == _action(old, attempt, cfg), name
        if d.get("arm") == "opspilot" and name.startswith("verifier/joinable/"):
            assert (old, _action(old, attempt, cfg)) == (d["verdict"], d["router"]["action"]), name


def test_rule_4a_change_is_identical_on_every_check_list_in_this_file(cfg):
    """The check lists the other router tests use (the parametrized verdict-rule cases), checked
    directly as well as through the exhaustive enumeration above."""
    import inspect
    import sys
    for name, fn in inspect.getmembers(sys.modules[__name__], inspect.isfunction):
        for mark in getattr(fn, "pytestmark", []):
            if mark.name != "parametrize" or "checks" not in mark.args[0]:
                continue
            for case in mark.args[1]:
                checks = case[0] if isinstance(case, tuple) else case
                assert decide_verdict(checks, cfg) == _decide_verdict_v010(checks, cfg), name


def test_reject_is_sent_back_until_the_last_attempt(cfg):
    checks = [_c("check1", F), _c("check2", P), _c("check3", P)]
    for attempt in (1, 2):
        d = route(checks, attempt, cfg)
        assert d.verdict == "reject" and d.router.action == "sent_back"
        assert "check1 failed: hand-made fail" in d.router.feedback
    d = route(checks, 3, cfg)
    assert d.verdict == "reject" and d.router.action == "final" and d.router.feedback is None


@pytest.mark.parametrize("checks", [
    [_c("check1", P), _c("check2", P), _c("check3", "abstain", MISSING)],  # not_sure
    [_c("check1", P), _c("check2", P), _c("check3", P)],                    # accept
])
def test_not_sure_and_accept_are_final(cfg, checks):
    d = route(checks, 1, cfg)
    assert d.router.action == "final" and d.router.feedback is None


@pytest.mark.parametrize("attempt", [0, 4, True])
def test_attempt_outside_the_cap_raises(cfg, attempt):
    with pytest.raises(ValueError, match="attempt"):
        route([_c("check1", P)], attempt, cfg)


def test_feedback_is_deterministic_and_names_missing_evidence():
    checks = [_c("check1", F), _c("check2", P), _c("check3", "abstain", MISSING)]
    fb = build_feedback("reject", checks)
    assert fb == build_feedback("reject", copy.deepcopy(checks))
    assert fb.splitlines() == [
        "Verifier verdict on your previous diagnosis: reject.",
        "- check1 failed: hand-made fail",
        "- check3 could not run; missing evidence: symptom onset for ts-ui-dashboard",
    ]


# ---------------------------------------------------------------- negative findings in feedback (#41 NB3)

# Check 3's real items on re2-tt-004 `wrong_service` (local store): a negative finding and a cut-off gap.
NEG = ("root-cause onset for ts-route-service (signals ['container-cpu-usage-seconds-total']) in "
       "[2024-01-23T04:47:46+00:00, 2024-01-23T04:58:01+00:00]: data present, no onset (negative finding) "
       "for ['container-cpu-usage-seconds-total']")
GAP = ("onset for ts-ui-dashboard istio-latency-99: cut off at window start (anomalous from the first point "
       "in [2024-01-23T04:47:46+00:00, 2024-01-23T04:58:01+00:00]; the true onset may be earlier)")
QUIET7 = ("quiet families ['logs'] for ts-route-service (signals ['log_rate']) in [w]: data present, "
          "no onset (negative finding) for ['log_rate']")


def _build_feedback_v010(verdict, checks):
    """build_feedback before NB3 (dev at 9c1c515), kept verbatim as the reference."""
    from opspilot.verifier.record import CheckResult
    lines = [f"Verifier verdict on your previous diagnosis: {verdict}."]
    for c in [c if isinstance(c, CheckResult) else CheckResult.model_validate(c) for c in checks]:
        if c.status == "fail":
            lines.append(f"- {c.check_id} failed: {c.reason}")
        elif c.status == "abstain" and c.missing_evidence:
            lines.append(f"- {c.check_id} could not run; missing evidence: {'; '.join(c.missing_evidence)}")
    return "\n".join(lines)


def test_feedback_puts_negative_findings_on_their_own_line():
    checks = [_c("check1", P), _c("check2", F), _c("check3", "abstain", [NEG, GAP])]
    assert build_feedback("reject", checks).splitlines() == [
        "Verifier verdict on your previous diagnosis: reject.",
        "- check2 failed: hand-made fail",
        f"- check3 could not run; missing evidence: {GAP}",
        f"- check3 checked, no supporting evidence found: {NEG}",
    ]


def test_feedback_negative_only_abstain_has_no_could_not_run_line():
    checks = [_c("check1", F), _c("check3", "abstain", [NEG]), _c("check7", "abstain", [QUIET7, GAP])]
    assert build_feedback("reject", checks).splitlines() == [
        "Verifier verdict on your previous diagnosis: reject.",
        "- check1 failed: hand-made fail",
        f"- check3 checked, no supporting evidence found: {NEG}",
        f"- check7 could not run; missing evidence: {GAP}",
        f"- check7 checked, no supporting evidence found: {QUIET7}",
    ]


def test_feedback_keeps_item_order_within_each_line():
    a, b = NEG.replace("ts-route-service", "a"), NEG.replace("ts-route-service", "b")
    fb = build_feedback("reject", [_c("check3", "abstain", ["g1", b, "g2", a])]).splitlines()
    assert fb[1:] == ["- check3 could not run; missing evidence: g1; g2",
                      f"- check3 checked, no supporting evidence found: {b}; {a}"]


def test_feedback_unchanged_without_negative_findings_and_on_fails():
    """No negative item: byte-identical to the old text. A fail's missing_evidence (negative or not)
    was never printed and still isn't."""
    cases = [
        [_c("check1", F), _c("check2", P), _c("check3", "abstain", MISSING)],
        [_c("check1", "abstain", ["x", "y"]), _c("check2", "abstain"), _c("check3", P)],
        [{**_c("check2", F), "missing_evidence": [NEG]}, _c("check3", P)],
        [_c("check1", P), _c("check2", P), _c("check3", P)],
    ]
    for checks in cases:
        assert build_feedback("reject", checks) == _build_feedback_v010("reject", checks)


def test_negative_findings_never_change_verdict_or_router_action(cfg, monkeypatch):
    """The split is text only: every list of 1-3 checks whose abstains/fails carry gap, negative or
    mixed items gets the same verdict and router action as with the old feedback builder."""
    import itertools

    import opspilot.router.router as R
    kinds = [("pass", []), ("fail", []), ("fail", [NEG]), ("abstain", []), ("abstain", [GAP]),
             ("abstain", [NEG]), ("abstain", [NEG, GAP])]
    lists = [[_c(f"check{i + 1}", *k) for i, k in enumerate(combo)]
             for n in (1, 2, 3) for combo in itertools.product(kinds, repeat=n)]
    new = [(d.verdict, d.router.action) for d in (route(x, a, cfg) for x in lists for a in (1, 2, 3))]
    monkeypatch.setattr(R, "build_feedback", _build_feedback_v010)
    old = [(d.verdict, d.router.action) for d in (route(x, a, cfg) for x in lists for a in (1, 2, 3))]
    assert new == old and len(new) == 3 * (7 + 49 + 343)


def test_negative_finding_mark_matches_the_checks_and_the_coding():
    """The router splits on the same marker the checks write and failure-mode coding reads."""
    from opspilot.eval.failure_modes import NEGATIVE_MARK
    from opspilot.router.router import NEGATIVE_FINDING_MARK, is_negative_finding
    from opspilot.verifier import check2, check7
    assert NEGATIVE_FINDING_MARK == NEGATIVE_MARK
    assert NEGATIVE_FINDING_MARK in check2._NEGATIVE and NEGATIVE_FINDING_MARK in check7._NEGATIVE
    assert is_negative_finding(NEG) and is_negative_finding(QUIET7) and not is_negative_finding(GAP)


# ---------------------------------------------------------------- joinable fixtures


def test_router_reproduces_the_joinable_verdicts(cfg):
    """The joinable records' check results are illustrative, but their verdict and router action
    agree with the provisional rules: a1 reject + sent_back, a2 accept + final."""
    for name, attempt, verdict, action in [("verdict_record.opspilot.a1.json", 1, "reject", "sent_back"),
                                           ("verdict_record.opspilot.a2.json", 2, "accept", "final")]:
        rec = _read(JOIN / name)
        d = route(rec["checks"], attempt, cfg)
        assert (d.verdict, d.router.action) == (verdict, action) == (rec["verdict"], rec["router"]["action"])


def test_make_record_from_joinable_runs():
    a1, a2 = _read(JOIN / "agent_run.a1.json"), _read(JOIN / "agent_run.a2.json")
    v1, v2 = _read(JOIN / "verdict_record.opspilot.a1.json"), _read(JOIN / "verdict_record.opspilot.a2.json")
    r1 = make_record(a1, v1["checks"], previous_run_id=None, produced_at=v1["produced_at"])
    r2 = make_record(a2, v2["checks"], previous_run_id=a1["run_id"], produced_at=v2["produced_at"])
    for made, fixture in [(r1, v1), (r2, v2)]:
        d = made.model_dump()
        assert validate_verdict_record(d) == []
        # Same as the hand-made record except the router's own feedback text and the store version
        # (current_versions() reads it in code). Both are v1.2.0: score = passes over the applicable
        # checks (D9 (c)), and verifier 0.2.0.
        for k in ("schema_version", "case_id", "arm", "diagnosis", "verdict", "score", "checks",
                  "missing_evidence"):
            assert d[k] == fixture[k], k
        assert d["schema_version"] == SCHEMA_VERSION == "1.2.0"
        assert d["score"] == applicable_score(fixture["checks"])
        assert d["versions"]["verifier_version"] == fixture["versions"]["verifier_version"]
        assert d["router"]["action"] == fixture["router"]["action"]
        assert d["versions"]["verifier_config_sha256"] == config_hash()
    assert r1.router.feedback.startswith("Verifier verdict on your previous diagnosis: reject.")


def test_make_record_refuses_baro_filter():
    a1, v = _read(JOIN / "agent_run.a1.json"), _read(JOIN / "verdict_record.baro_filter.a1.json")
    with pytest.raises(ValueError, match="only handles arm 'opspilot'"):
        make_record(a1, v["checks"], previous_run_id=None, arm="baro_filter")


# ---------------------------------------------------------------- retry loop (fake agent)


class FakeAgent:
    """diagnose() stand-in: returns hand-made run records, one per attempt, and records the calls."""

    def __init__(self, runs: list[dict]):
        self.runs, self.calls = runs, []

    def __call__(self, attempt, feedback, previous_diagnosis):
        self.calls.append((attempt, feedback, previous_diagnosis))
        run = copy.deepcopy(self.runs[min(attempt, len(self.runs)) - 1])
        run["attempt"] = attempt
        run["run_id"] = f"{run['run_id']}-try{attempt}" if attempt > len(self.runs) else run["run_id"]
        return run


def test_retry_loop_on_joinable_runs():
    a1, a2 = _read(JOIN / "agent_run.a1.json"), _read(JOIN / "agent_run.a2.json")
    checks = {a1["run_id"]: _read(JOIN / "verdict_record.opspilot.a1.json")["checks"],
              a2["run_id"]: _read(JOIN / "verdict_record.opspilot.a2.json")["checks"]}
    agent = FakeAgent([a1, a2])
    recs = run_retry_loop("re2-tt-004", agent, lambda run: checks[run["run_id"]])
    assert [(r.diagnosis.attempt, r.verdict, r.router.action) for r in recs] == \
        [(1, "reject", "sent_back"), (2, "accept", "final")]
    assert recs[0].diagnosis.previous_run_id is None
    assert recs[1].diagnosis.previous_run_id == a1["run_id"]
    assert all(validate_verdict_record(r.model_dump()) == [] for r in recs)
    # Attempt 2 got attempt 1's feedback and diagnosis.
    assert agent.calls[0] == (1, None, None)
    assert agent.calls[1] == (2, recs[0].router.feedback, a1["diagnosis"])


def test_retry_loop_always_reject_stops_after_three_attempts():
    a1 = _read(JOIN / "agent_run.a1.json")
    agent = FakeAgent([a1])
    recs = run_retry_loop("re2-tt-004", agent, lambda run: [_c("check1", F), _c("check2", P), _c("check3", P), C5])
    assert [(r.diagnosis.attempt, r.verdict, r.router.action) for r in recs] == \
        [(1, "reject", "sent_back"), (2, "reject", "sent_back"), (3, "reject", "final")]
    assert len(agent.calls) == 3
    assert [r.diagnosis.previous_run_id for r in recs] == [None, recs[0].diagnosis.run_id,
                                                           recs[1].diagnosis.run_id]


def test_retry_loop_not_sure_is_not_retried():
    agent = FakeAgent([_read(JOIN / "agent_run.a1.json")])
    recs = run_retry_loop("re2-tt-004", agent,
                          lambda run: [_c("check1", P), _c("check2", P), _c("check3", "abstain", MISSING), C5])
    assert [(r.verdict, r.router.action) for r in recs] == [("not_sure", "final")]
    assert len(agent.calls) == 1


def test_retry_loop_stops_on_a_run_without_diagnosis():
    a1 = _read(JOIN / "agent_run.a1.json")
    failed = dict(a1, status="turn_limit", diagnosis=None)
    agent = FakeAgent([failed])
    assert run_retry_loop("re2-tt-004", agent, lambda run: pytest.fail("verify must not run")) == []


def test_retry_loop_takes_one_case_only():
    with pytest.raises(ValueError, match="exactly one case_id"):
        run_retry_loop(["re2-tt-004"], FakeAgent([]), lambda run: [])  # type: ignore[arg-type]


def test_retry_loop_refuses_a_run_for_another_case():
    a1 = dict(_read(JOIN / "agent_run.a1.json"), case_id="re2-tt-005")
    with pytest.raises(ValueError, match="expected 're2-tt-004' attempt 1"):
        run_retry_loop("re2-tt-004", FakeAgent([a1]), lambda run: [])


# ---------------------------------------------------------------- Sonika's PR #10 follow-ups


def _runs(root: Path) -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text()) for p in sorted((root / "runs" / "re2-tt-004").glob("*.json"))}


@pytest.mark.parametrize("status", ["cost_limit", "turn_limit", "invalid_submission"])
def test_every_attempt_run_record_is_saved_even_without_a_diagnosis(_verifier_root, status):
    a1 = _read(JOIN / "agent_run.a1.json")
    attempt2 = dict(a1, run_id="example-agent-run-a1-try2", status=status, diagnosis=None)
    agent = FakeAgent([a1, attempt2])
    recs = run_retry_loop("re2-tt-004", agent, lambda run: [_c("check1", F), _c("check2", P), _c("check3", P), C5])
    assert [(r.diagnosis.attempt, r.router.action) for r in recs] == [(1, "sent_back")]   # attempt 2: no record
    saved = _runs(_verifier_root)
    assert set(saved) == {a1["run_id"], "example-agent-run-a1-try2"}
    assert saved["example-agent-run-a1-try2"]["status"] == status and saved["example-agent-run-a1-try2"]["attempt"] == 2


def test_records_are_written_as_they_are_made(_verifier_root):
    a1 = _read(JOIN / "agent_run.a1.json")

    def crashing(attempt, feedback, previous):
        if attempt == 2:
            raise RuntimeError("agent crashed")
        return copy.deepcopy(a1)
    with pytest.raises(RuntimeError, match="agent crashed"):
        run_retry_loop("re2-tt-004", crashing, lambda run: [_c("check1", F), _c("check2", P), _c("check3", P), C5])
    assert set(_runs(_verifier_root)) == {a1["run_id"]}
    (rec,) = list((_verifier_root / "records" / "re2-tt-004").glob("*.json"))
    assert json.loads(rec.read_text())["router"]["action"] == "sent_back"


def test_attempt_may_not_reuse_a_run_id():
    a1 = _read(JOIN / "agent_run.a1.json")
    with pytest.raises(ValueError, match="reuses run_id"):
        run_retry_loop("re2-tt-004", lambda attempt, fb, prev: dict(copy.deepcopy(a1), attempt=attempt),
                       lambda run: [_c("check1", F), _c("check2", P), _c("check3", P), C5])


def test_model_key_must_not_change_across_attempts():
    a1 = _read(JOIN / "agent_run.a1.json")
    other = dict(a1, run_id="x-try2", model_key="another-model")
    with pytest.raises(ValueError, match="model_key"):
        run_retry_loop("re2-tt-004", FakeAgent([a1, other]), lambda run: [_c("check1", F), _c("check2", P), _c("check3", P), C5])


def test_repeat_is_stamped_on_every_attempt_and_must_match(_verifier_root):
    a1, a2 = _read(JOIN / "agent_run.a1.json"), _read(JOIN / "agent_run.a2.json")
    checks = {a1["run_id"]: _read(JOIN / "verdict_record.opspilot.a1.json")["checks"],
              a2["run_id"]: _read(JOIN / "verdict_record.opspilot.a2.json")["checks"]}
    run_retry_loop("re2-tt-004", FakeAgent([a1, a2]), lambda run: checks[run["run_id"]], repeat=3)
    assert {r["repeat"] for r in _runs(_verifier_root).values()} == {3}
    with pytest.raises(ValueError, match="repeat"):
        run_retry_loop("re2-tt-004", FakeAgent([dict(a1, run_id="r2-a1", repeat=2)]), lambda run: [], repeat=1)
    with pytest.raises(ValueError, match="repeat must be"):
        run_retry_loop("re2-tt-004", FakeAgent([a1]), lambda run: [], repeat=0)


def test_make_record_reads_its_config_only_from_config_path(tmp_path):
    a1, v = _read(JOIN / "agent_run.a1.json"), _read(JOIN / "verdict_record.opspilot.a1.json")
    with pytest.raises(TypeError):
        make_record(a1, v["checks"], previous_run_id=None, cfg=object())     # no separate routing config
    # A config with a different router rule routes differently AND stamps its own hash.
    text = CONFIG_PATH.read_text(encoding="utf-8")
    other = tmp_path / "verifier.toml"
    import re
    other.write_text(re.sub(r"max_retries = \d+", "max_retries = 0", text, count=1), encoding="utf-8")
    rec = make_record(a1, v["checks"], previous_run_id=None, config_path=other)
    assert rec.router.action == "final" and rec.versions.verifier_config_sha256 == config_hash(other)
