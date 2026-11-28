"""Hidden-fault test, prototype (plan task 4.2; owner Rohit). Doc: docs/verifier/HIDDEN_FAULT.md.

Task 4.2 removes fault types from the signature library and checks what OpsPilot does when check 5
can't judge the fault type. The original proposal (check_definitions_draft.md "Check 5") expected Not
sure. Since #37 (2026-11-27, D5 row, PR #92) a fault type with no library entry makes check 5 NOT
APPLICABLE, so the arm's verdict falls to the other arm checks (checks 1-3). The real test is a Stage 4
run after M2. This module is the mechanism, tested on one dev case:

  1. copy configs/fault_signatures.toml to a temporary directory and delete the chosen
     [signatures.<type>] tables there;
  2. write a temporary copy of configs/verifier.toml whose [check5] points at that copy (library path
     and library_sha256), and load check 5's config from it;
  3. run check 5 with the real library (control) and with the reduced one;
  4. route the FULL main-arm record ([checks].opspilot of the real config: checks 1, 2, 3 and 5 under
     D15 (5)) twice with the real [router] rules: the other checks' results (run once, under the real
     config; they don't read the library) plus the control check 5, then plus the reduced check 5.
     The reduced check 5 is also routed alone, as the prototype did, and reported beside it.

Expected when the diagnosis's fault type was removed, by the config's [check5].no_signature:
  "not_applicable" (the committed main config since #37): check 5 abstains with NO missing evidence,
     and the arm verdict equals the verdict of the other arm checks routed without check 5 (they
     decide; it can be accept). Routed alone, nothing applies, so the router gives not_sure (D9 (c)).
  "abstain" (e.g. the frozen pilot config): check 5 abstains with missing evidence "fault signature
     for <type>", and the arm's verdict is on_abstain_missing (not_sure; router rule 2), or on_fail
     (reject; rule 1) when another arm check fails. Never accept.
When it wasn't removed, check 5 and the arm verdict must equal the control.

`hidden_fault` without `others` keeps the prototype behaviour (check 5 routed alone); the store-backed
`run_hidden_fault` always routes the full arm (task 4.2 runs on the frozen main arm, after M2).

The real config files are only read. Their SHA-256 is taken before and after, and a change is an error.
"""
from __future__ import annotations

import hashlib
import re
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .check5 import REFUTED, Check5Config, load_check5_config
from .record import CONFIG_PATH, PROJECT_ROOT, CheckResult, config_hash

LIBRARY_PATH = PROJECT_ROOT / "configs" / "fault_signatures.toml"

# The Stage 4 conditions, each hidden on its own (docs/verifier/HIDDEN_FAULT.md, "Stage 4 run"). SIGNED OFF by the
# team on issue #37 (Adhi, Pavani, Sonika, Rohit; 2026-11-28): six conditions, cpu, mem, disk, socket, delay and
# loss, one at a time. There is no f1-f5 condition: the team agreed on #37 to drop the f1-f5 entries from the
# library (PR #111), so f1-f5 diagnoses already have no entry (check 5 not applicable) and cannot be "hidden".
# Kept in src/ so the M2 freeze record's src/ tree hash (#89) freezes them; any change after M2 fails the freeze
# check. Reporting rule (#37): per condition, the arm's accept rate on the diagnoses whose claimed fault type was
# hidden; how many of those accepts are wrong comes from Sonika's single sealed read (held_out_runs summary).
CONDITIONS: dict[str, tuple[str, ...]] = {
    "cpu": ("cpu",), "mem": ("mem",), "disk": ("disk",), "socket": ("socket",), "delay": ("delay",),
    "loss": ("loss",),
}
CONDITIONS_SIGNED_OFF = True
_HEADER = re.compile(r"^\s*\[")


class HiddenFaultError(ValueError):
    """Bad input (unknown fault type, nothing to remove) or a real config file changed."""


@dataclass(frozen=True)
class HiddenFaultReport:
    removed: tuple[str, ...]
    fault_type: str
    control: CheckResult
    reduced: CheckResult
    verdict: str
    expected: str  # "not applicable + <verdict> (the other arm checks decide)", "not applicable (check 5
                   # alone: <verdict>)"; with no_signature = "abstain": "abstain + not_sure", "abstain + reject
                   # (another check fails)"; or "unchanged" / "unchanged (refuted claim)"
    ok: bool
    notes: tuple[str, ...]
    # Full main-arm routing (None in the prototype mode, where check 5 is routed alone).
    arm_checks: tuple[str, ...] | None = None
    others: tuple[CheckResult, ...] | None = None      # the other arm checks, in arm order
    arm_verdict_control: str | None = None
    arm_verdict_reduced: str | None = None
    arm_verdict_without_check5: str | None = None    # the other arm checks routed alone (#37: they decide)

    def to_dict(self) -> dict:
        out = {"removed": list(self.removed), "fault_type": self.fault_type, "expected": self.expected,
               "ok": self.ok, "verdict_on_check5_alone": self.verdict,
               "control": self.control.model_dump(), "reduced": self.reduced.model_dump(),
               "notes": list(self.notes)}
        if self.arm_checks is not None:
            out["arm"] = {"checks": list(self.arm_checks), "verdict_control": self.arm_verdict_control,
                          "verdict_reduced": self.arm_verdict_reduced,
                          "verdict_without_check5": self.arm_verdict_without_check5,
                          "others": [c.model_dump() for c in self.others or ()]}
        return out


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def remove_signatures(text: str, remove: list[str] | tuple[str, ...]) -> str:
    """The library text without the [signatures.<type>] tables named in `remove` (each table runs to
    the next table header). Checked by parsing: the result has exactly the other entries, unchanged."""
    before = tomllib.loads(text)
    known = set(before.get("signatures", {}))
    if not remove:
        raise HiddenFaultError("name at least one fault type to remove")
    if unknown := sorted(set(remove) - known):
        raise HiddenFaultError(f"not in the signature library: {unknown} (library has {sorted(known)})")
    drop = {f"[signatures.{ft}]" for ft in remove}
    out, skipping = [], False
    for line in text.splitlines(keepends=True):
        if _HEADER.match(line):
            skipping = line.strip() in drop
        if not skipping:
            out.append(line)
    new = "".join(out)
    after = tomllib.loads(new)
    want = {k: v for k, v in before["signatures"].items() if k not in remove}
    if after.get("signatures") != want or {k: v for k, v in after.items() if k != "signatures"} != \
            {k: v for k, v in before.items() if k != "signatures"}:
        raise HiddenFaultError("removing the tables changed something else in the library (refusing)")
    return new


_SECTION = re.compile(r"^\s*\[([^\[\]]+)\]\s*(#.*)?$")
_KEY = re.compile(r"^(\s*)(library|library_sha256)(\s*=\s*)")


def point_check5_at(text: str, library: str, library_sha256: str) -> str:
    """verifier.toml text with [check5].library and [check5].library_sha256 replaced, and nothing else.
    Only lines inside the [check5] table are touched (Adhi's PR #25 review, point 3). Both configs are
    then parsed: anything outside those two keys that differs is an error."""
    out, section, done = [], None, set()
    for line in text.splitlines(keepends=True):
        if m := _SECTION.match(line):
            section = m.group(1).strip()
        elif section == "check5" and (k := _KEY.match(line)):
            key = k.group(2)
            if key in done:
                raise HiddenFaultError(f"[check5].{key} appears twice in verifier.toml")
            value = f"'{library}'" if key == "library" else f'"{library_sha256}"'  # literal: no escapes
            line = f"{k.group(1)}{key}{k.group(3)}{value}\n"
            done.add(key)
        out.append(line)
    if missing := {"library", "library_sha256"} - done:
        raise HiddenFaultError(f"[check5] has no {sorted(missing)} line to point at the reduced library")
    new = "".join(out)
    before, after = tomllib.loads(text), tomllib.loads(new)
    if (after["check5"]["library"], after["check5"]["library_sha256"]) != (library, library_sha256):
        raise HiddenFaultError("could not point the temporary verifier.toml at the reduced library")
    rest = lambda d: {**d, "check5": {k: v for k, v in d["check5"].items()
                                      if k not in ("library", "library_sha256")}}
    if rest(before) != rest(after):
        raise HiddenFaultError("editing [check5] changed something else in verifier.toml (refusing)")
    return new


def write_reduced_config(remove, directory: Path, *, config_path: Path = CONFIG_PATH,
                         library_path: Path = LIBRARY_PATH) -> Path:
    """Write <directory>/fault_signatures.toml (reduced) and <directory>/verifier.toml (pointing at it,
    with the matching library_sha256). Returns the verifier.toml copy. The real files are only read."""
    directory = Path(directory)
    lib = directory / "fault_signatures.toml"
    lib.write_text(remove_signatures(Path(library_path).read_text(encoding="utf-8"), remove), encoding="utf-8")
    text = Path(config_path).read_text(encoding="utf-8")
    cfg = directory / "verifier.toml"
    cfg.write_text(point_check5_at(text, lib.as_posix(), config_hash(lib)), encoding="utf-8")
    return cfg


def main_arm_checks(config_path: Path = CONFIG_PATH) -> list[str]:
    """[checks].opspilot of the config. Must include check5 (the check whose library is reduced)."""
    from .record import configured_checks

    arm = configured_checks(Path(config_path)).get("opspilot") or []
    if "check5" not in arm:
        raise HiddenFaultError(f"[checks].opspilot of {config_path} is {arm}: no check5, nothing to hide")
    return list(arm)


def _arm_order(others: Mapping[str, CheckResult], config_path: Path) -> list[str]:
    arm = main_arm_checks(config_path)
    want = set(arm) - {"check5"}
    if set(others) != want:
        raise HiddenFaultError(f"`others` must hold exactly the other main-arm checks {sorted(want)}, "
                               f"got {sorted(others)}")
    return arm


def hidden_fault(diagnosis: dict, remove, run: Callable[[Check5Config], CheckResult], *,
                 others: Mapping[str, CheckResult] | None = None,
                 config_path: Path = CONFIG_PATH, library_path: Path = LIBRARY_PATH) -> HiddenFaultReport:
    """Run check 5 (via `run`, given a Check5Config) with the real and the reduced library. `run` is
    check5() on hand-made data in tests, run_check5() on a case.

    `others` ({check_id: CheckResult} for every other check of [checks].opspilot) routes the full
    main-arm record, control and reduced, and the expectation is judged on the arm verdict. Without it
    (prototype mode) the reduced check 5 is routed alone."""
    from opspilot.router import decide_verdict, load_router_config

    remove = tuple(dict.fromkeys(remove))
    arm = _arm_order(others, Path(config_path)) if others is not None else None
    real = {p: _sha(p) for p in (Path(config_path), Path(library_path))}
    control = run(load_check5_config(config_path))
    with tempfile.TemporaryDirectory(prefix="opspilot-hidden-fault-") as d:
        reduced_cfg = load_check5_config(write_reduced_config(remove, Path(d), config_path=config_path,
                                                              library_path=library_path))
        if set(reduced_cfg.signatures) & set(remove):
            raise HiddenFaultError(f"the reduced library still has {sorted(set(reduced_cfg.signatures) & set(remove))}")
        reduced = run(reduced_cfg)
    rcfg = load_router_config(Path(config_path))
    verdict = decide_verdict([reduced], rcfg)
    arm_control = arm_reduced = arm_without_check5 = None
    other_fails = False
    if arm is not None:
        def record(c5: CheckResult) -> list[CheckResult]:
            return [c5 if c == "check5" else others[c] for c in arm]
        arm_control, arm_reduced = decide_verdict(record(control), rcfg), decide_verdict(record(reduced), rcfg)
        arm_without_check5 = decide_verdict([others[c] for c in arm if c != "check5"], rcfg)
        other_fails = any(o.status == "fail" for o in others.values())
    if changed := [str(p) for p, h in real.items() if _sha(p) != h]:
        raise HiddenFaultError(f"real config file(s) changed during the run: {changed}")
    ft = diagnosis["root_cause"]["fault_type"]
    notes = []
    if ft in remove and control.status == "fail" and control.reason.startswith(REFUTED):
        # The claim rule (check 5 strengthening, 2026-11-24) fails a refuted fault_signature claim before the
        # library is consulted, so removing the fault type must change nothing.
        expected = "unchanged (refuted claim)"
        ok = reduced == control and arm_reduced == arm_control
        notes.append("check 5 failed on a refuted fault_signature claim, which doesn't depend on the library")
    elif ft in remove and reduced_cfg.no_signature == "not_applicable":
        # #37: no library entry -> not applicable (no missing evidence): the router ignores check 5, so the arm
        # verdict is the other arm checks' verdict. Accept is possible: what task 4.2 now measures is how the arm
        # decides when check 5 is blind, not that it says not_sure.
        not_applicable = reduced.status == "abstain" and not reduced.missing_evidence
        if arm is None:
            expected = f"not applicable (check 5 alone: {verdict})"
            ok = not_applicable
        else:
            expected = f"not applicable + {arm_without_check5} (the other arm checks decide)"
            ok = not_applicable and arm_reduced == arm_without_check5
        if control.status == "abstain" and not control.missing_evidence:
            notes.append(f"check 5 is not applicable with the real library too, so removing {ft} changes nothing")
    elif ft in remove:
        abstains = reduced.status == "abstain" and f"fault signature for {ft}" in reduced.missing_evidence
        if arm is None:
            expected = "abstain + not_sure"
            ok = abstains and verdict == "not_sure"
        else:
            # Router rule 1 (any fail -> on_fail) decides before rule 2 (abstain with missing -> on_abstain_missing).
            want = rcfg.on_fail if other_fails else rcfg.on_abstain_missing
            expected = f"abstain + {want}" + (" (another check fails)" if other_fails else "")
            ok = abstains and arm_reduced == want and arm_reduced != "accept"
        if control.status == "abstain" and f"fault signature for {ft}" in control.missing_evidence:
            notes.append(f"{ft} has no entry in the real library either, so removing it changes nothing")
    else:
        expected = "unchanged"
        ok = reduced == control and arm_reduced == arm_control
        notes.append(f"the diagnosis's fault type {ft!r} was not removed")
    return HiddenFaultReport(remove, ft, control, reduced, verdict, expected, ok, tuple(notes),
                             arm_checks=tuple(arm) if arm else None,
                             others=tuple(others[c] for c in arm if c != "check5") if arm else None,
                             arm_verdict_control=arm_control, arm_verdict_reduced=arm_reduced,
                             arm_verdict_without_check5=arm_without_check5)


def _held_out_kw(held_out) -> dict:
    """`held_out=` only for a held-out run, so a dev call is exactly the call it was before."""
    return {} if held_out is None else {"held_out": held_out}


def other_arm_results(case_id: str, diagnosis: dict, run_record: dict | None, ctx, *,
                      config_path: Path = CONFIG_PATH) -> dict[str, CheckResult]:
    # ctx.held_out (a HeldOutPass, or None on dev) reaches every check through pilot.CHECKS and below.
    """Every main-arm check except check 5, run once under the REAL config (none of them reads the
    signature library), exactly as the pilot / sweep-verdicts runners call them (`pilot.CHECKS`).
    Check 1 gets the agent run record when there is one (its tool-call log), else none."""
    from .check1 import load_check1_config, run_check1
    from .pilot import CHECKS

    run = run_record if run_record is not None else {"case_id": case_id, "diagnosis": diagnosis}
    out = {}
    for c in main_arm_checks(config_path):
        if c == "check5":
            continue
        if c == "check1" and run_record is None:
            out[c] = run_check1(case_id, diagnosis, None, tools=ctx.tools, cfg=load_check1_config(config_path),
                                **_held_out_kw(getattr(ctx, "held_out", None)))
        else:
            out[c] = CHECKS[c](case_id, run, Path(config_path), ctx)
    return out


def run_hidden_fault(case_id: str, diagnosis: dict, remove, *, tools=None,
                     run_record: dict | None = None, held_out=None) -> HiddenFaultReport:
    """The hidden-fault test on ONE dev case, reading the store (read-only), routing the full main arm.

    The reserved list (D6) is loaded first, before any case data, with Sonika's `load_reserved_case_ids()`
    (via `pilot.load_reserved`, the same loader the pilot and sweep runners use). It fails closed: a missing
    file or a different hash raises. A reserved case is refused (Adhi's and Pavani's reviews on #93).
    `held_out`: a HeldOutPass (opspilot.agent.guards.open_held_out, #101) for a test case; None = dev only."""
    from .check5 import run_check5
    from .pilot import StoreContext, load_reserved

    reserved = load_reserved()
    if not isinstance(case_id, str):
        raise TypeError("run_hidden_fault takes one case_id")
    if case_id in reserved:
        raise HiddenFaultError("the case is in the reserved re-measurement list (D6); refusing, no case data read")
    if run_record is not None and run_record.get("diagnosis") != diagnosis:
        raise HiddenFaultError("the run record carries a different diagnosis")
    ctx = StoreContext(tools, **_held_out_kw(held_out))
    others = other_arm_results(case_id, diagnosis, run_record, ctx)   # each check refuses a case the pass doesn't cover
    return hidden_fault(diagnosis, remove,
                        lambda cfg: run_check5(case_id, diagnosis, tools=ctx.tools, cfg=cfg, **_held_out_kw(held_out)),
                        others=others)
