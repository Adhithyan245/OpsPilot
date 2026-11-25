"""Hidden-fault test, prototype (plan task 4.2; owner Rohit). Doc: docs/verifier/HIDDEN_FAULT.md.

Task 4.2 removes fault types from the signature library and checks that OpsPilot answers Not sure
rather than accepting (proposal, quoted in check_definitions_draft.md "Check 5"). The real test is a
Stage 4 run after M2. This module is the mechanism, tested on one dev case:

  1. copy configs/fault_signatures.toml to a temporary directory and delete the chosen
     [signatures.<type>] tables there;
  2. write a temporary copy of configs/verifier.toml whose [check5] points at that copy (library path
     and library_sha256), and load check 5's config from it;
  3. run check 5 with the real library (control) and with the reduced one;
  4. route the reduced check 5 result alone with the real [router] rules.

Expected when the diagnosis's fault type was removed: check 5 abstains with missing evidence
"fault signature for <type>", and the router gives not_sure (rule 2: an abstain with missing
evidence). When it wasn't removed, the result must equal the control.

Check 5 is routed on its own because [checks].opspilot is still check1-3: check 5 joins the arm after
Gate 1 (rule G1c). In a full record, any other check's fail would decide first (router rule 1).

The real config files are only read. Their SHA-256 is taken before and after, and a change is an error.
"""
from __future__ import annotations

import hashlib
import re
import tempfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .check5 import REFUTED, Check5Config, load_check5_config
from .record import CONFIG_PATH, PROJECT_ROOT, CheckResult, config_hash

LIBRARY_PATH = PROJECT_ROOT / "configs" / "fault_signatures.toml"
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
    expected: str  # "abstain + not_sure", "unchanged" or "unchanged (refuted claim)"
    ok: bool
    notes: tuple[str, ...]

    def to_dict(self) -> dict:
        return {"removed": list(self.removed), "fault_type": self.fault_type, "expected": self.expected,
                "ok": self.ok, "verdict_on_check5_alone": self.verdict,
                "control": self.control.model_dump(), "reduced": self.reduced.model_dump(),
                "notes": list(self.notes)}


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


def hidden_fault(diagnosis: dict, remove, run: Callable[[Check5Config], CheckResult], *,
                 config_path: Path = CONFIG_PATH, library_path: Path = LIBRARY_PATH) -> HiddenFaultReport:
    """Run check 5 (via `run`, given a Check5Config) with the real and the reduced library, and route
    the reduced result alone. `run` is check5() on hand-made data in tests, run_check5() on a case."""
    from opspilot.router import decide_verdict, load_router_config

    remove = tuple(dict.fromkeys(remove))
    real = {p: _sha(p) for p in (Path(config_path), Path(library_path))}
    control = run(load_check5_config(config_path))
    with tempfile.TemporaryDirectory(prefix="opspilot-hidden-fault-") as d:
        reduced_cfg = load_check5_config(write_reduced_config(remove, Path(d), config_path=config_path,
                                                              library_path=library_path))
        if set(reduced_cfg.signatures) & set(remove):
            raise HiddenFaultError(f"the reduced library still has {sorted(set(reduced_cfg.signatures) & set(remove))}")
        reduced = run(reduced_cfg)
    verdict = decide_verdict([reduced], load_router_config(Path(config_path)))
    if changed := [str(p) for p, h in real.items() if _sha(p) != h]:
        raise HiddenFaultError(f"real config file(s) changed during the run: {changed}")
    ft = diagnosis["root_cause"]["fault_type"]
    notes = []
    if ft in remove and control.status == "fail" and control.reason.startswith(REFUTED):
        # The claim rule (check 5 strengthening, 2026-11-24) fails a refuted fault_signature claim before the
        # library is consulted, so removing the fault type must change nothing.
        expected = "unchanged (refuted claim)"
        ok = reduced == control
        notes.append("check 5 failed on a refuted fault_signature claim, which doesn't depend on the library")
    elif ft in remove:
        expected = "abstain + not_sure"
        ok = (reduced.status == "abstain" and f"fault signature for {ft}" in reduced.missing_evidence
              and verdict == "not_sure")
        if control.status == "abstain" and f"fault signature for {ft}" in control.missing_evidence:
            notes.append(f"{ft} has no entry in the real library either, so removing it changes nothing")
    else:
        expected = "unchanged"
        ok = reduced == control
        notes.append(f"the diagnosis's fault type {ft!r} was not removed")
    return HiddenFaultReport(remove, ft, control, reduced, verdict, expected, ok, tuple(notes))


def run_hidden_fault(case_id: str, diagnosis: dict, remove, *, tools=None) -> HiddenFaultReport:
    """The hidden-fault test on ONE dev case, reading the store (read-only)."""
    from .check5 import run_check5

    if not isinstance(case_id, str):
        raise TypeError("run_hidden_fault takes one case_id")
    return hidden_fault(diagnosis, remove, lambda cfg: run_check5(case_id, diagnosis, tools=tools, cfg=cfg))
