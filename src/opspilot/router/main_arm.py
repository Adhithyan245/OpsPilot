"""Multi-case driver for the main OpsPilot arm (task 2.3/2.6, owner Rohit). Doc: docs/verifier/MAIN_ARM.md.

    python -m opspilot.router.main_arm --sweep-dir data/runs/<sweep> --model-key <key>
        [--cases splits/dev_sweep60.csv | --case <id> [--case <id> ...]] [--root <verifier dir>]
        [--resume] [--include-reserved-for-measurement] [--allow-agent-mismatch]

Runs the reject-and-retry loop (router.run_retry_loop) for every case of a case list, for ONE model key:
attempt 1 is the sweep's stored run (first-pass sharing, task 2.6), attempts 2 and up are new agent runs
on Ollama through Adhi's `agent.integration.make_diagnose`, up to [router].max_retries of
configs/verifier.toml. It also writes the BARO-agreement filter records and BARO ranker output under the
same config, so every main-variant output carries one config hash (#90 check_ranker_config_hashes).

Order. Each step refuses (exit 2) if its input is missing or wrong; nothing is run before step 1:
  1. `load_reserved_case_ids()` (Sonika, rule V4). Fails closed. Reserved cases only with
     --include-reserved-for-measurement; their per-case results are never printed, only counted.
  2. The config must be configs/verifier.toml (same parsed hash). The pilot and full-system copies are refused.
  3. The cases: a dev split CSV (`load_split`), or --case IDs (dev guard). The model key must be in the
     frozen roster and in the sweep manifest; the model folder must hold only <case>.json files (no repeat
     files). Whether pilot cases (splits/pilot_cases.json, read with Sonika's loader) are in the list is
     recorded in the manifest.
  4. Agent version: the sweep's agent_version must equal the current code's AGENT_VERSION. With
     --allow-agent-mismatch exactly one pair is allowed, ALLOWED_AGENT_MISMATCH (sweep 0.7.1, retries 0.8.1),
     recorded in the manifest. Rohit's decision, 2026-11-25: for the D10 test only; the dry run and the
     held-out run use a fresh attempt-1 sweep on the frozen agent (D16 (1)), made with the agent's own sweep
     command in the usual <sweep>/<model>/<case>.json layout. The driver only reads it.
     Then every stored attempt-1 run of the list is checked before any output: interface_version and the
     ollama block (digest, seed, temperature; num_predict too unless the 0.7.1 mismatch is allowed, as 0.7.1
     did not record it).
  5. The output folder <verifier dir>/main_arm/<sweep>-<model_key>-<config sha12>/ and its manifest
     (driver_manifest.json, written once). An existing folder is continued only with --resume, and only if
     every version and input hash in the manifest is unchanged (agent, interface, diagnosis schema, model
     spec, agent.toml, verifier, verifier config, store schema, sweep manifest, case list, reserved and
     pilot files, flags); otherwise refused.
  6. Ollama preflight (only if a case is left to do): the model must be served (GET /api/tags).
  7. Per case, in case-ID order: the reserved list is reloaded and must not have changed; a case with a done
     marker (cases/<case>.json, every listed file's sha256 checked) is skipped with no model call. Then BARO
     ranks the case, the loop runs (make_diagnose is used as is: attempt= is passed through, so each retry
     gets its own seed from run_seed), the baro_filter record is written (submitted attempt 1 only), and last
     the done marker. Before the marker, every retry run record is checked (Adhi, 2026-11-26): agent_version
     and interface_version are the code's; repeat is written as 1 (Sonika, #100); the ollama block has digest, seed, temperature and num_predict;
     the seed is run_seed("agent", case, 1, attempt) and not attempt 1's; there is one cost-log line per
     model request (rule 7.3). A failed check stops the run.
     Re-runs (D16 (5)): the ONLY re-run is a case interrupted by infrastructure: Ollama unreachable (a retry
     ending in api_error ConnectError / ConnectTimeout that made no model request: no prompt_tokens and no
     cost-log line, #119 (B); after a request it is a recorded api_error), Ctrl-C or SIGTERM (written to
     interrupted/<case>.json), or a hard kill (no marker); each is logged with its cause (CAUSES) and action and
     counted in summary.json. On --resume (#119 (A)): if runs/<case>/ holds readable saved retry runs, they are
     kept, re-verified and logged without a model call (run_retry_loop(saved_runs=)) and the case continues at the
     next attempt; only the partial audit log and records move to abandoned/<case>/<stamp>/. Otherwise its partial
     outputs move there (never read again) and the case is run from attempt 1 with the same seeds (checked against
     the abandoned runs). A cost-log line cut off by a kill is moved to cost_log.cutoff-<stamp>.txt and logged in
     resumes.jsonl (#119 (C)).
     A case stopped by anything else (a bug, a failed check) is marked kind "error" and refused on --resume.
     Any other agent status (api_error from the server, invalid_submission, turn_limit, ...) is an outcome
     and kept, as in the sweep.
     R5 (Sonika's OK, #119 and #116 F8, 2026-11-28/29): abandon-and-rerun, the only re-run path (D16 (5)(b)), is
     OK under R5 with #121's fixes A-C (resume from the last saved run; infrastructure only with zero model
     requests; a cut-off cost-log line set aside on resume) and the replay test asserting rep.matches. #121 is on
     dev (13758b6, 2026-11-30). Her condition: the dry run uses a driver with #121 merged.

Held-out mode (--held-out; task 3.1, after M2; #104's pattern, opspilot.verifier.held_out): ticket =
held_out.open_pass() FIRST (Adhi's open_held_out, #101: the M2 freeze check, then the test case IDs only), then the
reserved list (held_out.check_not_reserved); attempt 1 must come from the agent's held-out sweep under the same
freeze record, the folder named in docs/agent/held_out_sweep.json (held_out.held_out_sweep); one folder, <verifier dir>/heldout/main_arm-<model_key>-<sha12>/, claimed
once (its own committed marker docs/verifier/held_out/main_arm-<model_key>.json plus a lock; a marker that git
history shows was ever committed refuses a new claim even if deleted, #127; make_diagnose's
held_out= path skips the agent sweep's marker); retries use make_diagnose(..., held_out=ticket); every check and BARO get the ticket;
the freeze is checked again before every write; no label is ever read. --cases, --case, the reserved flag and
--allow-agent-mismatch are refused. Dev mode is unchanged, except that it refuses a held-out sweep.

Layout (one tree; the harness inputs are marked):
  <out>/driver_manifest.json  resumes.jsonl  summary.json  cost_log.jsonl (agent spend of attempts 2+)
  <out>/records/<case>/<run_id>.a<k>.{opspilot,baro_filter}.json     -> main_study --sweep-verdicts
  <out>/rankers/ranker_output/<case>.ranker_output.json               -> main_study --ranker-dir
  <out>/rankers/ranking/<case>.ranking.json                           BARO's full ranking (not a record)
  <out>/runs/<case>/<run_id>.json   attempts 2+ (the sweep owns attempt 1, R5) -> needs a harness input (Sonika)
  <out>/audit/<case>/<loop_id>.jsonl  <out>/configs/<sha>.toml  <out>/cases/<case>.json  <out>/abandoned/
Never writes into the sweep folder.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

from opspilot.audit.paths import to_portable, verifier_dir
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, config_hash, configured_checks

ROOT = P.ROOT
DEFAULT_CASES = ROOT / "splits" / "dev_sweep60.csv"
AGENT_TOML = ROOT / "configs" / "agent.toml"
DRIVER_VERSION = "1.4.0"   # 1.1.0: repeat required on retries; abandonment causes (#100, Sonika). 1.2.0: Ollama
#   unreachable matched anywhere in the error (pinned-digest path); a missing attempt-1 run refused up front (#100, Adhi)
#   1.3.0: previous_run_id in every retry run record; abandoned/index.jsonl paths relative to the run root
#   1.4.0 (#119, Sonika): resume from saved retry runs; Ollama unreachable only with no request made; a cut-off
#   cost-log line set aside on --resume
MANIFEST_FORMAT = "main_arm_manifest.v1"
SUMMARY_FORMAT = "main_arm_summary.v3"   # v2: abandonments by cause. v3: and by action (#119)
INCLUDE_FLAG = "--include-reserved-for-measurement"
MISMATCH_FLAG = "--allow-agent-mismatch"
# (sweep agent_version, current agent_version): the only pair --allow-agent-mismatch accepts. Rohit,
# 2026-11-25: the a09b6f sweep ran agent 0.7.1, the code is 0.8.1 (per-model reply caps, Ollama error body).
# For the D10 test only; not a tunable value.
ALLOWED_AGENT_MISMATCH = ("0.7.1", "0.8.1")
# api_error messages that mean Ollama could not be reached (httpx exception names): the run stops instead of
# recording an outcome. loop.py writes "<ExceptionName>: <message>", and the exception can be wrapped: with a pinned
# roster digest, OllamaSession._served_digest raises "RuntimeError: Could not read the digest of ... (ConnectError:
# ...)" at the start of a retry (Adhi's #100 review). So the name is matched anywhere, as "<Name>:" on a word boundary.
CONNECTION_ERRORS = ("ConnectError", "ConnectTimeout")
_CONNECTION_RE = re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(CONNECTION_ERRORS) + r"):")


def is_connection_error(error) -> bool:
    """True if a run's api_error message says Ollama could not be reached (directly or wrapped)."""
    return bool(_CONNECTION_RE.search(str(error or "")))
CASE_DIRS = ("audit", "records", "runs")


class MainArmError(P.PilotError):
    """The driver cannot run as asked; nothing further is done."""


class Terminated(KeyboardInterrupt):
    """SIGTERM, raised by main()'s handler; told apart from Ctrl-C (SIGINT) in the abandonment log."""


# Causes of an infrastructure interruption (Sonika's #100 request 2). Only these lead to a re-run (D16 (5) (b)).
CAUSES = ("ollama_unreachable", "sigint", "sigterm", "hard_kill")


def interruption_cause(e: BaseException) -> str:
    if isinstance(e, OllamaUnreachable):
        return "ollama_unreachable"
    if isinstance(e, Terminated):
        return "sigterm"
    if isinstance(e, KeyboardInterrupt):
        return "sigint"
    raise TypeError(f"not an infrastructure interruption: {type(e).__name__}")


class OllamaUnreachable(MainArmError):
    """A retry could not reach Ollama; the run stops and the case is redone on --resume."""


# ---------------------------------------------------------------- small helpers


def _sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _parsed_sha(p: Path) -> str:
    """Hash of a TOML file's parsed contents (comment-only edits don't change it), as config_hash does."""
    with open(p, "rb") as fh:
        data = tomllib.load(fh)
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False) + "\n"


def _write_atomic(obj, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(_dump(obj), encoding="utf-8")
    os.replace(tmp, path)
    return path


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _git_head() -> dict:
    def run(*a):
        try:
            return subprocess.run(["git", *a], check=False, cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
    status = run("status", "--porcelain")
    return {"head": run("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}


def _redact(e: BaseException, cid: str) -> str:
    return f"{type(e).__name__}: {str(e).replace(cid, '<reserved case>')}"


# ---------------------------------------------------------------- inputs


def load_case_ids(cases_path: Path | str | None, case_ids: list[str] | None) -> tuple[list[str], dict]:
    """(sorted case IDs, provenance). Either a dev split CSV (Sonika's load_split) or explicit IDs."""
    from opspilot.eval.io import assert_dev_cases, load_split
    if case_ids:
        if cases_path is not None:
            raise MainArmError("give either a case list file or --case IDs, not both")
        if len(set(case_ids)) != len(case_ids):
            raise MainArmError("--case IDs must be distinct")
        assert_dev_cases(list(case_ids))
        ids = sorted(case_ids)
        return ids, {"path": None, "ids_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest()}
    path = Path(cases_path or DEFAULT_CASES)
    ids = sorted(load_split(path))
    if not ids:
        raise MainArmError(f"{path}: the case list is empty; refusing.")
    return ids, {"path": to_portable(path), "sha256": _sha256_file(path),
                 "ids_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest()}


def check_agent_versions(sweep_version: str, current: str, allow_mismatch: bool) -> dict | None:
    """None if equal. The allowed pair (with the flag) -> its record. Anything else -> refuse."""
    if sweep_version == current:
        if allow_mismatch:
            raise MainArmError(f"{MISMATCH_FLAG} was given but the sweep's agent_version equals the code's "
                               f"({current}); refusing an unneeded override")
        return None
    if allow_mismatch and (sweep_version, current) == ALLOWED_AGENT_MISMATCH:
        return {"sweep_agent_version": sweep_version, "retry_agent_version": current,
                "allowed_pair": list(ALLOWED_AGENT_MISMATCH),
                "note": "attempt 1 (from the sweep) and attempts 2+ (this run) were made by different agent "
                        "versions; allowed for the D10 test only (Rohit, 2026-11-25)"}
    hint = (f" Only {ALLOWED_AGENT_MISMATCH[0]} (sweep) + {ALLOWED_AGENT_MISMATCH[1]} (retries) may be allowed, "
            f"with {MISMATCH_FLAG}." if not allow_mismatch else f" {MISMATCH_FLAG} allows only "
            f"{ALLOWED_AGENT_MISMATCH[0]} (sweep) + {ALLOWED_AGENT_MISMATCH[1]} (retries).")
    raise MainArmError(f"the sweep ran agent {sweep_version}, the code is agent {current}: attempt 1 and the "
                       f"retries would come from different agents; refusing.{hint}")


def agent_block(spec) -> dict:
    """What decides how a retry is made: versions, the model spec, the agent config (parsed hash)."""
    from opspilot.agent import config as acfg
    from opspilot.agent.diagnosis import SCHEMA_VERSION as DIAG
    from opspilot.tools.interface import INTERFACE_VERSION
    return {"agent_version": acfg.AGENT_VERSION, "interface_version": INTERFACE_VERSION,
            "diagnosis_schema_version": DIAG, "model_spec": dataclasses.asdict(spec),
            "agent_caps": dataclasses.asdict(acfg.AGENT_CAPS), "ollama": dict(acfg.OLLAMA),
            "agent_toml_parsed_sha256": _parsed_sha(AGENT_TOML)}


def verifier_block(config_path: Path, sha: str, check_ids: list[str], router_cfg) -> dict:
    from opspilot.ingest import config as icfg
    from opspilot.verifier import VERIFIER_VERSION
    from opspilot.verifier.record import SCHEMA_VERSION as REC
    return {"verifier_version": VERIFIER_VERSION, "verdict_record_schema_version": REC,
            "config_path": to_portable(config_path), "config_sha256": sha, "checks": check_ids,
            "router": dataclasses.asdict(router_cfg), "store_schema_version": icfg.SCHEMA_VERSION}


# Manifest keys that must be identical on --resume (everything except when/where it was made).
FROZEN_MANIFEST_KEYS = ("format", "driver_version", "model_key", "agent", "agent_mismatch", "verifier", "sweep",
                        "cases", "reserved", "pilot", "flags", "held_out")


def ollama_preflight(spec) -> dict:
    """The model must be served by the configured Ollama (GET /api/tags, the endpoint models.py reads)."""
    import httpx

    from opspilot.agent import config as acfg
    base = acfg.OLLAMA.get("base_url")
    if not base:
        raise MainArmError("configs/agent.toml [ollama] has no base_url; refusing")
    try:
        r = httpx.get(f"{base}/api/tags", timeout=10)
        r.raise_for_status()
        models = (r.json() or {}).get("models", [])
    except Exception as e:
        raise OllamaUnreachable(f"Ollama at {base} is not reachable ({type(e).__name__}: {e}); start it and "
                                "run again (nothing was run)") from e
    hit = next((m for m in models if spec.model_id in (m.get("name"), m.get("model"))), None)
    if hit is None:
        raise MainArmError(f"Ollama at {base} does not serve {spec.model_id!r}; refusing")
    return {"base_url": base, "model": spec.model_id, "digest": hit.get("digest"), "checked_at": _now()}


def check_model_folder(sweep_dir: Path, model_key: str) -> None:
    """The sweep's model folder holds only <case_id>.json files (attempt 1, repeat 1): a repeat file (.rN),
    a subfolder or any other JSON is refused. Unlike sweep_verdicts' check, files of cases not in this run's
    list are allowed (e.g. --case for the D10 test). Only counts are printed (a name could be a reserved case)."""
    import re
    folder = Path(sweep_dir) / model_key
    if not folder.is_dir():
        raise MainArmError(f"{folder} does not exist: the sweep has no folder for model key {model_key!r}")
    ok = re.compile(r"^[A-Za-z0-9_-]+\.json$")
    if bad := [f for f in folder.rglob("*.json") if f.parent != folder or not ok.match(f.name)]:
        raise MainArmError(f"{folder} holds {len(bad)} JSON file(s) that are not an attempt-1, repeat-1 run "
                           "(<case_id>.json); only repeat 1 and attempt 1 are read. Refusing.")


# ---------------------------------------------------------------- per-case state


def done_marker(out: Path, cid: str) -> Path:
    return out / "cases" / f"{cid}.json"


def case_paths(out: Path, cid: str) -> list[Path]:
    return [out / d / cid for d in CASE_DIRS]


def verify_done(out: Path, cid: str) -> dict:
    """A done marker whose files all exist with the recorded sha256. Anything else -> refuse."""
    m = json.loads(done_marker(out, cid).read_text(encoding="utf-8"))
    for rel, sha in m["files"].items():
        p = out / rel
        if not p.is_file() or _sha256_file(p) != sha:
            raise MainArmError(f"case marker {done_marker(out, cid)} lists {rel}, which is missing or changed; "
                               "refusing (outputs of a finished case are never rewritten)")
    return m


def interrupted_marker(out: Path, cid: str) -> Path:
    return out / "interrupted" / f"{cid}.json"


def mark_interrupted(out: Path, cid: str, kind: str, detail: str, cause: str | None = None) -> None:
    """Why a case stopped mid-way: kind 'infrastructure' (Ollama unreachable, Ctrl-C / SIGTERM) or 'error'
    (anything else: a bug, a failed integrity check). A hard kill leaves no marker and counts as
    infrastructure (the process was interrupted from outside)."""
    if kind == "infrastructure" and cause not in CAUSES:
        raise ValueError(f"an infrastructure interruption needs a cause in {CAUSES}, got {cause!r}")
    _write_atomic({"case_id": cid, "kind": kind, "cause": cause, "detail": detail, "at": _now()},
                  interrupted_marker(out, cid))


def _seeds_by_attempt(runs_dir: Path) -> dict[int, int | None]:
    seeds = {}
    for f in sorted(runs_dir.glob("*.json")) if runs_dir.is_dir() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue                                   # a cut-off file from a kill
        seeds[r.get("attempt")] = (r.get("ollama") or {}).get("seed")
    return seeds


def made_no_request(run: dict, cost_lines: list[dict]) -> bool:
    """#119 (B): a retry that ended because Ollama could not be reached AND made no model request: an
    api_error with a connection error, no ollama.prompt_tokens and no cost-log line for its run_id. Only such a
    run is an infrastructure interruption; one that made a request is a recorded api_error (an outcome)."""
    o = run.get("ollama") if isinstance(run.get("ollama"), dict) else {}
    return (run.get("status") == "api_error" and is_connection_error(run.get("error"))
            and not o.get("prompt_tokens") and not any(e.get("run_id") == run.get("run_id") for e in cost_lines))


def _read_saved_runs(runs_dir: Path) -> tuple[list[tuple[Path, dict]], list[Path]]:
    """(readable retry runs sorted by attempt, unreadable files) in <out>/runs/<case>/."""
    ok, bad = [], []
    for f in sorted(runs_dir.glob("*.json")) if runs_dir.is_dir() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            bad.append(f)                              # a cut-off file from a kill
            continue
        if isinstance(r, dict) and isinstance(r.get("attempt"), int) and not isinstance(r["attempt"], bool):
            ok.append((f, r))
        else:
            bad.append(f)
    return sorted(ok, key=lambda x: x[1]["attempt"]), bad


def abandon(out: Path, cid: str, cost_lines: list[dict] | None = None) -> dict | None:
    """D16 (5): the only re-run is a case interrupted by infrastructure. A case stopped by an error is refused.
    None if the case has no partial outputs. Otherwise one of (logged in abandoned/index.jsonl with its cause):
      - "resumed" (#119 (A)): runs/<case>/ holds readable saved retry runs (attempts 2, 3, ... in order). They
        stay where they are; only the partial audit log and verdict records (and a last run that made no request,
        or an unreadable file) move to abandoned/<case>/<stamp>/. The caller passes the kept runs to
        run_retry_loop(saved_runs=), which re-verifies and logs them without calling diagnose and continues at
        the next attempt. D16 (5)(b) allows redoing only what has no saved record.
      - "rerun_from_attempt_1": no readable saved retry run. All partial outputs move to abandoned/<case>/<stamp>/
        (never read again) and the case runs again from attempt 1, with the same seeds (they derive from case,
        repeat and attempt)."""
    im = interrupted_marker(out, cid)
    present = [p for p in case_paths(out, cid) if p.exists()]
    info = json.loads(im.read_text(encoding="utf-8")) if im.is_file() else None
    if info is not None and info.get("kind") != "infrastructure":
        raise MainArmError(f"a case stopped by an error ({info.get('detail')}), not by infrastructure; it is not "
                           "re-run (D16 (5)). Fix the cause and raise it with the team; refusing.")
    if not present:
        if im.is_file():
            im.unlink()
        return None
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = out / "abandoned" / cid / stamp
    run_ids = sorted(f.stem for f in (out / "runs" / cid).glob("*.json")) if (out / "runs" / cid).is_dir() else []
    seeds = _seeds_by_attempt(out / "runs" / cid)
    readable, unreadable = _read_saved_runs(out / "runs" / cid)
    kept = list(readable)
    set_aside = list(unreadable)
    if kept and made_no_request(kept[-1][1], cost_lines or []):
        set_aside.append(kept.pop()[0])                # Ollama unreachable, no request made: redo that attempt
    if [r["attempt"] for _, r in kept] != list(range(2, 2 + len(kept))) \
            or any(made_no_request(r, cost_lines or []) for _, r in kept):
        raise MainArmError(f"the saved retry runs of a case are not attempts 2, 3, ... in order "
                           f"({[r['attempt'] for _, r in kept]}); refusing (fail closed). Raise it with the team.")
    moved = []
    if kept:
        for p in [*(q for q in present if q.parent.name != "runs"), *set_aside]:
            target = dest / p.parent.name if p.is_dir() else dest / "runs" / p.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(target))
            moved.append(target.relative_to(out).as_posix())
    else:
        for p in present:
            target = dest / p.parent.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(target))
            moved.append(target.relative_to(out).as_posix())
    # paths relative to the run root (#100 review): no home folder, valid on another machine
    entry = {"case_id": cid, "moved_at": _now(), "to": dest.relative_to(out).as_posix(), "moved": moved,
             "retry_run_ids": run_ids, "retry_seeds": {str(k): v for k, v in seeds.items()},
             "action": "resumed" if kept else "rerun_from_attempt_1",
             "kept_run_ids": [r["run_id"] for _, r in kept],
             "resumed_at_attempt": 2 + len(kept) if kept else None,
             "cause": (info or {}).get("cause") or "hard_kill",
             "interruption": info or {"kind": "infrastructure", "cause": "hard_kill",
                                      "detail": "no marker: the process was killed"},
             "reason": ("infrastructure-interrupted case (D16 (5), #119): its saved retry runs are kept, re-verified "
                        "and logged without a model call; it continues at the next attempt. " if kept else
                        "infrastructure-interrupted case (D16 (5)); run again from attempt 1 with the same seeds. ")
                       + "Its cost-log lines stay in cost_log.jsonl (the spend happened)."}
    if im.is_file():
        shutil.move(str(im), str(dest / "interrupted.json"))
    with open(out / "abandoned" / "index.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return entry


def cut_cost_log_fragment(out: Path, before_cut: Callable[[dict], None] | None = None) -> dict | None:
    """#119 (C), on --resume only: a kill mid-write can leave the last cost-log line without its newline. The
    next append would be glued onto it and every later read would fail. The fragment (the bytes after the last
    newline) is saved to cost_log.cutoff-<stamp>.txt first, then cut from the log; complete lines are never
    touched. Returns {bytes, sha256, moved_to} (moved_to relative to <out>) for resumes.jsonl, or None.
    `before_cut(info)` is called with that dict before anything is saved or cut (Sonika, #121): the caller logs it
    in resumes.jsonl first, so a crash in between can never leave an unlogged cutoff file. If the process dies
    after the log line and before the cut, the log still ends in the fragment and the next --resume logs and cuts
    it again (a logged moved_to with no file means exactly that).
    #114 (Adhi) makes CostLog.entries() skip a cut-off LAST line; that does not help here, because the next
    append makes it a middle line."""
    p = out / "cost_log.jsonl"
    if not p.is_file():
        return None
    data = p.read_bytes()
    if not data or data.endswith(b"\n"):
        return None
    keep = data.rfind(b"\n") + 1
    frag = data[keep:]
    dest = out / f"cost_log.cutoff-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.txt"
    info = {"bytes": len(frag), "sha256": hashlib.sha256(frag).hexdigest(), "moved_to": dest.name}
    if before_cut is not None:
        before_cut(info)                               # logged before the file is saved or the log is cut
    with open(dest, "xb") as fh:                       # saved before the log is cut
        fh.write(frag)
    with open(p, "r+b") as fh:
        fh.truncate(keep)
    return info


OLLAMA_FIELDS = ("digest", "seed", "temperature", "num_predict")     # Adhi's requirement (2026-11-26), rule 7.6


def check_retry_run(run: dict, *, case_id: str, agent: dict, cost_lines: list[dict], attempt1_seed,
                    previous_run_id: str) -> list[str]:
    """Adhi's agent-side requirements for a run this driver made (attempt >= 2). Problems, or []."""
    from opspilot.agent.loop import run_seed
    errs = []
    k = run.get("attempt")
    # the chain is in the run record itself (#100 review), naming the attempt before it
    if run.get("previous_run_id") is None or run.get("previous_run_id") != previous_run_id:
        errs.append(f"previous_run_id {run.get('previous_run_id', '<missing>')!r}, expected {previous_run_id!r}")
    if "repeat" not in run or run["repeat"] != 1 or isinstance(run["repeat"], bool):
        errs.append(f"repeat must be written as 1, got {run.get('repeat', '<missing>')!r} (Sonika's #100 request 1)")
    for key in ("agent_version", "interface_version"):
        if run.get(key) != agent[key]:
            errs.append(f"{key} {run.get(key)!r}, expected {agent[key]!r}")
    o = run.get("ollama")
    if not isinstance(o, dict):
        errs.append("no ollama block")
        o = {}
    if miss := [f for f in OLLAMA_FIELDS if o.get(f) is None]:
        errs.append(f"ollama block lacks {miss}")
    want = run_seed("agent", case_id, 1, k)        # apply_run_seed(session, spec, "agent", case, repeat, attempt)
    if o.get("seed") is not None and o.get("seed") != want:
        errs.append(f"seed {o.get('seed')} is not run_seed('agent', case, 1, {k}) = {want}")
    if o.get("seed") is not None and o.get("seed") == attempt1_seed:
        errs.append("seed equals attempt 1's seed (attempt= was not passed through)")
    # rule 7.3: one cost-log line per model request (ollama.prompt_tokens has one entry per request)
    n_req = len(o["prompt_tokens"]) if isinstance(o.get("prompt_tokens"), list) else None
    n_lines = sum(1 for e in cost_lines if e.get("run_id") == run.get("run_id"))
    if n_req is not None and n_lines != n_req:
        errs.append(f"{n_lines} cost-log line(s) for {n_req} model request(s)")
    elif n_req is None and (run.get("turns") or 0) > 0 and n_lines == 0:
        errs.append("model calls made but no cost-log line")
    return errs


def check_attempt1_run(run: dict, *, num_predict_required: bool) -> list[str]:
    """The sweep's attempt-1 run must carry the ollama facts too (num_predict only from agent 0.8.0 on)."""
    o = run.get("ollama") if isinstance(run.get("ollama"), dict) else {}
    need = OLLAMA_FIELDS if num_predict_required else tuple(f for f in OLLAMA_FIELDS if f != "num_predict")
    if not run.get("interface_version"):
        return ["no interface_version"]
    return [f"ollama block lacks {miss}"] if (miss := [f for f in need if o.get(f) is None]) else []


# ---------------------------------------------------------------- run


@dataclass
class MainArmResult:
    out_dir: Path
    summary: dict
    done_now: list[str] = field(default_factory=list)       # never printed for reserved cases
    skipped: list[str] = field(default_factory=list)
    abandoned: list[str] = field(default_factory=list)      # re-run from attempt 1
    resumed: list[str] = field(default_factory=list)        # continued from saved retry runs (#119 (A))

    @property
    def records_dir(self) -> Path:
        return self.out_dir / "records"

    @property
    def ranker_output_dir(self) -> Path:
        return self.out_dir / "rankers" / "ranker_output"


DiagnoseFactory = Callable[[str, object, object], Callable]


def _real_diagnose_factory(case_id: str, spec, cost_log, held_out=None):
    from opspilot.agent.integration import make_diagnose
    # max_cost_usd None: $0 budget, Ollama (D8). A cap of 0.0 would make make_diagnose raise before attempt 2.
    # held_out: the HeldOutPass (#101); None in dev runs, so run_agent keeps the dev-only guard.
    return make_diagnose(case_id, spec=spec, max_cost_usd=None, cost_log=cost_log, held_out=held_out)


# ---------------------------------------------------------------- held-out run once (rule 7.5)
# make_diagnose(held_out=...) skips the agent sweep's run-once marker and lock (#101: they guard run_sweep only), so
# the driver claims its own, as strongly as #101 does (#101/#103 review): a marker in the repo, committed by the
# operator right after the run starts, so a fresh clone cannot start a second run; it names the folder only
# (portable). Resume needs the marker committed and the folder's manifest under the marker's freeze record. No marker
# but git history of one (`git log --all`) refuses a new claim, naming the commit (#127). A lock
# file allows one held-out driver run per model key at a time on this machine.
HELD_OUT_MARKER_DIR = ROOT / "docs" / "verifier" / "held_out"


def held_out_marker(model_key: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", model_key or ""):
        raise MainArmError(f"bad model key {model_key!r}")
    return HELD_OUT_MARKER_DIR / f"main_arm-{model_key}.json"


def marker_committed(path: Path, repo: Path | None = None) -> bool:
    """True if `path` is committed in HEAD of the repo with exactly its current content."""
    repo = Path(repo or ROOT)
    try:
        rel = Path(path).resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return False
    r = subprocess.run(["git", "-C", str(repo), "show", f"HEAD:{rel}"], capture_output=True, check=False)
    return r.returncode == 0 and Path(path).is_file() and r.stdout == Path(path).read_bytes()


def refuse_if_claimed_before(marker: Path, model_key: str) -> None:
    """#127: no marker here, but git history shows one was committed -> refuse a new claim, naming the commit
    (held_out.refuse_if_claimed_before, in held_out.REPO_ROOT, which is ROOT; fails closed on a git error)."""
    from opspilot.verifier import held_out as H
    H.refuse_if_claimed_before(marker, f"main-arm ({model_key})")


def _marker_rel(path: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(ROOT).resolve()).as_posix()
    except ValueError:
        return Path(path).name


@contextmanager
def held_out_lock(root, model_key: str):
    """One held-out driver run per model key at a time on this machine. A hard kill leaves the lock: delete it by
    hand after checking no run is going, then --resume (MAIN_ARM.md)."""
    held_out_marker(model_key)                                  # validates the key (used in a file name)
    lock = verifier_dir(root) / f"held_out_main_arm-{model_key}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise MainArmError(f"another held-out main-arm run for {model_key} is going ({lock} exists). If none is, a "
                           "killed run left it: delete it by hand, then --resume.") from None
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": _now()}).encode())
        os.close(fd)
        yield lock
    finally:
        lock.unlink(missing_ok=True)


def run_main_arm(**kw) -> MainArmResult:
    """The whole run (keyword arguments of _run_main_arm). held_out=True runs under held_out_lock."""
    if kw.get("held_out") is True:
        with held_out_lock(kw.get("root"), kw.get("model_key")):
            return _run_main_arm(**kw)
    return _run_main_arm(**kw)


def _run_main_arm(*, model_key: str, sweep_dir: Path | str, cases_path: Path | str | None = None,
                 case_ids: list[str] | None = None, root: Path | str | None = None, resume: bool = False,
                 include_reserved: bool = False, allow_agent_mismatch: bool = False,
                 config_path: Path | str = CONFIG_PATH, base_config_path: Path | str = CONFIG_PATH,
                 eval_config_path=None, reserved_path=None, pilot_path=None,
                 checks: dict[str, P.CheckFn] | None = None, baro: Callable | None = None,
                 store: P.StoreContext | None = None, baro_config=None,
                 diagnose_factory: DiagnoseFactory | None = None, preflight: Callable | None = None,
                 spec=None, log: Callable[[str], None] = lambda s: None, held_out: bool = False) -> MainArmResult:
    """The whole run. checks, baro, store, baro_config, diagnose_factory, preflight and spec are injectable
    for tests only (the real ones read the store, run BARO, and call Ollama through make_diagnose).
    held_out=True: the held-out mode (task 3.1, after M2; module docstring, "Held-out mode")."""
    from opspilot.agent import config as acfg
    from opspilot.agent.cost import CostLog
    from opspilot.audit.config_archive import archive_config
    from opspilot.audit.log import AuditLog, parse_audit
    from opspilot.audit.records import write_records
    from opspilot.router.router import load_router_config, run_retry_loop
    from opspilot.verifier import held_out as H
    from opspilot.verifier.baro import load_baro_config
    from opspilot.verifier.sweep_verdicts import _Judge

    ticket = None
    if held_out is not True and held_out is not False:
        raise MainArmError(f"held_out must be True or False, got {held_out!r}")
    if held_out:
        if cases_path is not None or case_ids:
            raise MainArmError("--held-out runs every test case (the case IDs come from open_held_out); "
                               "--cases and --case are not allowed.")
        if include_reserved or allow_agent_mismatch:
            raise MainArmError(f"{INCLUDE_FLAG} and {MISMATCH_FLAG} are never allowed with --held-out.")
        # 0. Held-out: the M2 freeze check FIRST (Adhi's open_held_out, #101), then the test case IDs only.
        ticket = H.open_pass()
        # 1. Reserved groups next (rule V4); no held-out case may be reserved.
        reserved = H.check_not_reserved(ticket, eval_config_path, reserved_path)
    else:
        # 1. Reserved groups first (rule V4). Fails closed.
        reserved = P.load_reserved(eval_config_path, reserved_path)

    def recheck_freeze(when: str) -> None:
        """#104's pattern: the freeze check again before writing (held-out only)."""
        if ticket is not None and H.open_pass(ticket.case_ids).freeze_record_sha256 != ticket.freeze_record_sha256:
            raise H.HeldOutError(f"the M2 freeze record changed during the held-out run ({when}); refusing to write")

    # 2. The config: configs/verifier.toml itself (main arm).
    config_path = Path(config_path)
    sha = config_hash(config_path)
    if sha != config_hash(Path(base_config_path)):
        raise MainArmError(f"the main arm runs with {base_config_path} only; {config_path} has another hash "
                           "(the pilot and full-system copies are made by opspilot.verifier.sweep_verdicts)")
    router_cfg = load_router_config(config_path)
    check_ids = configured_checks(config_path)["opspilot"]
    registry = P.CHECKS if checks is None else checks
    if missing := [c for c in check_ids if c not in registry]:
        raise MainArmError(f"[checks].opspilot lists {missing}, which the driver has no code for; refusing")
    bcfg = baro_config or load_baro_config(config_path)
    if bcfg.config_sha256 != sha:
        raise MainArmError(f"the BARO config hash {bcfg.config_sha256[:12]} differs from {sha[:12]}; refusing")

    # 3. Cases, model key, sweep. Held-out: the pass's test cases (no case-list file).
    if ticket is None:
        cases, cases_prov = load_case_ids(cases_path, case_ids)
    else:
        cases = sorted(ticket.case_ids)
        cases_prov = {"path": None, "source": "opspilot.agent.guards.open_held_out",
                      "ids_sha256": H.cases_sha256(cases)}
    n_res = len(set(cases) & reserved)
    if n_res and not include_reserved:
        raise MainArmError(f"{n_res} of the {len(cases)} cases are in the reserved re-measurement groups (D6). "
                           f"They are run only for measurement, with {INCLUDE_FLAG}; refusing.")
    if spec is None:
        if not acfg.in_frozen_roster(model_key):
            raise MainArmError(f"model key {model_key!r} is not in the frozen roster {list(acfg.FROZEN_KEYS)}")
        spec = acfg.MODELS[model_key]
    if spec.key != model_key:
        raise MainArmError(f"model spec {spec.key!r} is not model key {model_key!r}")
    sweep_dir = Path(sweep_dir)
    if not sweep_dir.is_dir():
        raise MainArmError(f"sweep directory {sweep_dir} does not exist")
    manifest = P.load_sweep_manifest(sweep_dir, [model_key])
    if ticket is not None:     # attempt 1 must be Adhi's held-out sweep, under the same freeze record
        held_sweep = H.held_out_sweep(sweep_dir, ticket)
    elif H.is_held_out_sweep(sweep_dir):
        raise MainArmError(f"{sweep_dir} is a held-out sweep; run it with --held-out only (dev and held-out runs "
                           "never mix).")
    check_model_folder(sweep_dir, model_key)
    # Pilot cases (G1a's 30) are allowed; the manifest records whether any are in the list (Adhi, 2026-11-26).
    pilot_ids, pilot_sha = P.load_pilot_cases(pilot_path or P.PILOT_CASES, P.load_eval_config(eval_config_path))
    n_pilot = len(set(cases) & set(pilot_ids))

    # 4. Agent versions, then every stored attempt-1 run (before any output is written).
    agent = agent_block(spec)
    mismatch = check_agent_versions(manifest["agent_version"], agent["agent_version"], allow_agent_mismatch)
    missing: list[str] = []
    for i, cid in enumerate(cases, start=1):
        p = P.run_path(sweep_dir, model_key, cid)
        if not p.is_file():
            missing.append(cid)
            continue
        try:
            run1 = P._check_run(json.loads(p.read_text(encoding="utf-8")), p, cid, model_key, manifest["agent_version"])
            if errs := check_attempt1_run(run1, num_predict_required=mismatch is None):
                raise MainArmError(f"{p}: {'; '.join(errs)}")
        except Exception as e:
            if cid in reserved:
                raise MainArmError(f"the stored run of a reserved case (case {i} of {len(cases)}) is refused: "
                                   f"{_redact(e, cid)}") from None
            raise
    # A case with no stored attempt-1 run is refused up front, never marked done (Adhi's #100 point C): the
    # sweep is incomplete, so complete it (the agent's sweep command) and run the driver again.
    if missing:
        named = sorted(c for c in missing if c not in reserved)
        n_res_missing = len(missing) - len(named)
        raise MainArmError(
            f"{len(missing)} of the {len(cases)} cases have no stored attempt-1 run in {sweep_dir / model_key}"
            + (f": {named}" if named else "") + (f" ({n_res_missing} reserved, not named)" if n_res_missing else "")
            + ". Complete the sweep first; refusing.")

    # 5. Output folder and manifest. Held-out: one folder per producer, derived, not chosen (#104).
    producer = f"main_arm-{model_key}"
    if ticket is None:
        out = verifier_dir(root) / "main_arm" / f"{sweep_dir.name}-{model_key}-{sha[:12]}"
    else:
        out = H.held_out_root(root) / f"{producer}-{sha[:12]}"
    reserved_file = Path(reserved_path) if reserved_path is not None else ROOT / "splits" / "reserved_remeasure.json"
    new_manifest = {
        "format": MANIFEST_FORMAT, "driver_version": DRIVER_VERSION, "model_key": model_key,
        "agent": agent, "agent_mismatch": mismatch,
        "verifier": verifier_block(config_path, sha, check_ids, router_cfg),
        "sweep": {"dir": to_portable(sweep_dir), "manifest_sha256": manifest["sha256"],
                  "agent_version": manifest["agent_version"]},
        "cases": {**cases_prov, "n": len(cases), "n_reserved": n_res},
        "reserved": {"file_sha256": _sha256_file(reserved_file)},
        "pilot": {"file_sha256": pilot_sha, "n_in_cases": n_pilot, "included": n_pilot > 0},
        "flags": {"include_reserved": include_reserved, "allow_agent_mismatch": allow_agent_mismatch,
                  "held_out": held_out},
        "held_out": None,
    }
    # 6. Ollama preflight, only if a case is left; before anything is written, so a refusal leaves nothing.
    todo = [c for c in cases if not done_marker(out, c).is_file()]
    served = (preflight or ollama_preflight)(spec) if todo else None

    mpath = out / "driver_manifest.json"
    marker, claim = None, None
    if ticket is not None:
        recheck_freeze("before claiming the folder")
        marker = held_out_marker(model_key)
        old_manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.is_file() else None
        old_ho = (old_manifest or {}).get("held_out") or {}
        if marker.exists():
            try:
                claim = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as e:
                raise H.HeldOutError(f"held-out marker {marker} is unreadable ({e}); refusing (fail closed).") from e
            if not isinstance(claim, dict) or claim.get("folder") != out.name:
                got = claim.get("folder") if isinstance(claim, dict) else None
                raise H.HeldOutError(f"a held-out main-arm run for {model_key} already exists ({got}, "
                                     f"{_marker_rel(marker)}); the held-out set runs once (rule 7.5). Complete "
                                     "that folder instead of starting another.")
            if claim.get("freeze_record_sha256") != ticket.freeze_record_sha256:
                raise H.HeldOutError("the M2 freeze record changed since this held-out run started; refusing.")
            if old_manifest is None:
                raise H.HeldOutError(f"{_marker_rel(marker)} claims folder {out.name}, but it has no "
                                     "driver_manifest.json here; the held-out set runs once (rule 7.5), so it is not "
                                     "started again. Resume on the machine that holds the folder.")
            if old_ho.get("freeze_record_sha256") != claim["freeze_record_sha256"]:
                raise H.HeldOutError(f"{out.name}'s manifest is not under the marker's freeze record; refusing.")
            if not marker_committed(marker):
                raise H.HeldOutError(f"commit {_marker_rel(marker)} (unchanged) before resuming (rule 7.5); refusing.")
            started = claim.get("started_at")
        else:
            refuse_if_claimed_before(marker, model_key)          # a deleted marker is not a fresh start (#127)
            started = old_ho.get("started_at") or _now()
        new_manifest["held_out"] = {**H.provenance(ticket, {"started_at": started}), "sweep": held_sweep,
                                    "marker": _marker_rel(marker)}
    new_manifest = json.loads(json.dumps(new_manifest))     # as it reads back (tuples become lists)
    if mpath.exists():
        if not resume:
            raise MainArmError(f"{out} already exists; pass --resume to continue it (nothing was run)")
        old = json.loads(mpath.read_text(encoding="utf-8"))
        if changed := [k for k in FROZEN_MANIFEST_KEYS if old.get(k) != new_manifest.get(k)]:
            raise MainArmError(f"refusing to resume {out}: {changed} changed since it was started "
                               "(e.g. agent or verifier version, a config, the sweep or the case list). "
                               "Start a new output folder instead.")
        with open(out / "resumes.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"resumed_at": _now(), "git": _git_head()}) + "\n")

            def log_fragment(fragment: dict) -> None:  # on disk before the fragment moves (Sonika, #121)
                fh.write(json.dumps({"cost_log_fragment": fragment, "at": _now()}) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            cut_cost_log_fragment(out, before_cut=log_fragment)    # #119 (C): before CostLog appends to it
    else:
        if resume:
            raise MainArmError(f"--resume given but {out} has no driver_manifest.json; refusing")
        if out.exists() and any(out.iterdir()):
            raise MainArmError(f"{out} exists without a driver_manifest.json; refusing")
        new_manifest.update(created_at=_now(), git=_git_head())
        _write_atomic(new_manifest, mpath)
    # The config archive the loop writes (<out>/configs) and one at <verifier dir>/configs, as the
    # sweep_verdicts Stage 2 modes do, so OPSPILOT_VERIFIER_DIR=<verifier dir> resolves every hash.
    for where in (out, verifier_dir(root)):
        if archive_config(config_path, where) != sha:
            raise MainArmError("the archived config hash differs; refusing")
    if marker is not None and claim is None:
        # Claimed after the manifest is written, so a claimed folder always has one. A manifest with no marker (a
        # crash in between) is claimed on --resume.
        entry = {"producer": producer, "folder": out.name, "freeze_record_sha256": ticket.freeze_record_sha256,
                 "driver_version": DRIVER_VERSION, "model_key": model_key, "n_cases": len(ticket.case_ids),
                 "cases_sha256": H.cases_sha256(ticket.case_ids),
                 "started_at": new_manifest["held_out"]["started_at"]}
        marker.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(marker, "x", encoding="utf-8") as fh:      # two processes cannot both claim
                fh.write(json.dumps(entry, indent=2) + "\n")
        except FileExistsError:
            raise H.HeldOutError(f"{marker} appeared while claiming; another held-out run started. Refusing.") from None
        log(f"Held-out main-arm run claimed: commit {_marker_rel(marker)} now (rule 7.5), so no clone can start "
            "another. --resume needs it committed.")

    if served is not None:
        with open(out / "resumes.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"preflight": served}) + "\n")

    ctx = store or P.StoreContext()
    if ticket is not None:
        ctx.held_out = ticket             # every check and BARO accept the test cases with this pass only
    judge = _Judge(sha=sha, bcfg=bcfg, config_path=config_path, registry=registry, check_ids=[], ctx=ctx,
                   baro_fn=baro or P._real_baro, rankers_dir=out / "rankers", what="main-arm")
    cost_log = CostLog(out / "cost_log.jsonl")
    factory = diagnose_factory or _real_diagnose_factory
    res = MainArmResult(out_dir=out, summary={})

    def verify_for(cid):
        def verify(run):
            recheck_freeze("before an attempt's checks and verdict record")
            return [registry[c](cid, run, config_path, ctx) for c in check_ids]
        return verify

    def guarded(diagnose):
        """Held-out: the freeze is checked again after each agent run returns, before the loop saves its run
        record or logs it, so nothing the loop writes postdates a failed freeze check."""
        def wrapped(attempt, feedback, previous_diagnosis):
            run = diagnose(attempt, feedback, previous_diagnosis)
            recheck_freeze("before a retry's run record")
            return run
        return wrapped

    # 7. Per case.
    for i, cid in enumerate(cases, start=1):
        is_res = cid in reserved
        name = "<reserved case>" if is_res else cid
        again = (P.load_reserved(eval_config_path, reserved_path) if ticket is None
                 else H.check_not_reserved(ticket, eval_config_path, reserved_path))   # the same loader as at the start
        if again != reserved:
            raise MainArmError("the reserved list changed during the run; refusing")
        if done_marker(out, cid).is_file():
            verify_done(out, cid)
            res.skipped.append(cid)
            continue
        try:
            abandoned = abandon(out, cid, cost_log.entries())
        except MainArmError as e:                       # Sonika (#121): name the case and say what to do
            raise MainArmError(
                f"[{i}/{len(cases)}] {name}: cannot resume this case. {e} Nothing of this case was moved or "
                f"deleted: its partial outputs are still under {out} (runs/, audit/, records/, interrupted/). "
                "Do not delete them to force a re-run; look at them and abandoned/index.jsonl, then raise it with "
                "the team.") from None
        saved_runs = None
        if abandoned is not None and abandoned["action"] == "resumed":
            res.resumed.append(cid)
            saved_runs = [json.loads((out / "runs" / cid / f"{rid}.json").read_text(encoding="utf-8"))
                          for rid in abandoned["kept_run_ids"]]
            log(f"[{i}/{len(cases)}] {name}: interrupted; {len(saved_runs)} saved retry run(s) kept, continuing at "
                f"attempt {abandoned['resumed_at_attempt']}")
        elif abandoned is not None:
            res.abandoned.append(cid)
            log(f"[{i}/{len(cases)}] {name}: infrastructure-interrupted outputs moved to abandoned/; run again")
        try:
            p = P.run_path(sweep_dir, model_key, cid)
            if not p.is_file():                               # checked in step 4; the sweep changed since
                raise MainArmError(f"the stored attempt-1 run {p} disappeared during the run")
            run1 = json.loads(p.read_text(encoding="utf-8"))     # checked in step 4
            judge.rank(cid)
            bf = judge.judge_baro_filter(cid, run1) if run1.get("status") == "submitted" and run1.get("diagnosis") \
                else None
            audit = AuditLog(cid, root=out, config_path=config_path)
            recheck_freeze("before the case")
            diagnose = (factory(cid, spec, cost_log) if ticket is None
                        else guarded(factory(cid, spec, cost_log, held_out=ticket)))
            records = run_retry_loop(cid, diagnose, verify_for(cid), config_path=config_path,
                                     audit=audit, root=out, repeat=1, sweep_run=p, saved_runs=saved_runs)
            events = parse_audit(audit.path).events
            runs = [e["run_record"] for e in events if e["event"] == "attempt"]
            attempts = [{"attempt": r.get("attempt"), "run_id": r.get("run_id"), "status": r.get("status"),
                         "agent_version": r.get("agent_version"), "seed": (r.get("ollama") or {}).get("seed"),
                         "saved_by": e.get("saved_by"), "error": r.get("error")}
                        for e, r in zip([e for e in events if e["event"] == "attempt"], runs)]
            seed1 = (run1.get("ollama") or {}).get("seed")
            entries = cost_log.entries()
            for prev, r in pairwise(runs):
                saved = out / "runs" / cid / f"{r.get('run_id')}.json"       # the saved file, not only the audit
                if not saved.is_file() or json.loads(saved.read_text(encoding="utf-8")) != r:
                    raise MainArmError(f"the saved run {saved.name} is missing or differs from the audit log's "
                                       "attempt record")
                if made_no_request(r, entries):            # #119 (B): a run that made a request is kept
                    raise OllamaUnreachable(f"attempt {r['attempt']} could not reach Ollama ({r['error']}). The run "
                                            "stopped; start Ollama and run again with --resume (this case is redone).")
                if errs := check_retry_run(r, case_id=cid, agent=agent, cost_lines=entries, attempt1_seed=seed1,
                                           previous_run_id=prev.get("run_id")):
                    raise MainArmError(f"attempt {r.get('attempt')} run {r.get('run_id')}: {'; '.join(errs)}")
                old = (abandoned or {}).get("retry_seeds", {}).get(str(r.get("attempt")))
                if old is not None and old != (r.get("ollama") or {}).get("seed"):
                    raise MainArmError(f"the re-run's attempt {r.get('attempt')} seed differs from the abandoned "
                                       f"run's ({old}); D16 (5) needs the same seed")
            recheck_freeze("before the case's records and done marker")
            if bf is not None:
                write_records([bf], out / "records")
            judge.write_rankers()
            files = sorted(f for d in case_paths(out, cid) if d.is_dir() for f in d.rglob("*") if f.is_file())
            files += [out / "rankers" / "ranker_output" / f"{cid}.ranker_output.json",
                      out / "rankers" / "ranking" / f"{cid}.ranking.json"]
            end = events[-1].get("reason") if events and events[-1]["event"] == "loop_end" else None
            _write_atomic({"case_id": cid, "model_key": model_key, "loop_id": audit.loop_id, "end_reason": end,
                           "attempts": attempts,
                           "verdicts": [{"attempt": r.diagnosis.attempt, "verdict": r.verdict,
                                         "router_action": r.router.action} for r in records],
                           "baro_filter_verdict": None if bf is None else bf["verdict"],
                           "rerun_of": abandoned["to"] if abandoned and abandoned["action"] != "resumed" else None,
                           "resumed_from": abandoned["to"] if abandoned and abandoned["action"] == "resumed" else None,
                           "resumed_at_attempt": (abandoned or {}).get("resumed_at_attempt"),
                           "files": {f.relative_to(out).as_posix(): _sha256_file(f) for f in files},
                           "completed_at": _now()}, done_marker(out, cid))
            res.done_now.append(cid)
            if not is_res:
                chain = " -> ".join(f"{r.verdict}/{r.router.action}" for r in records) or end
                log(f"[{i}/{len(cases)}] {cid}: {len(attempts)} attempt(s); {chain}")
        except (OllamaUnreachable, KeyboardInterrupt) as e:
            mark_interrupted(out, cid, "infrastructure", _redact(e, cid) if is_res else f"{type(e).__name__}: {e}",
                             cause=interruption_cause(e))
            if is_res and not isinstance(e, KeyboardInterrupt):
                raise OllamaUnreachable(f"a reserved case (case {i} of {len(cases)}): Ollama unreachable") from None
            raise
        except Exception as e:
            mark_interrupted(out, cid, "error", _redact(e, cid) if is_res else f"{type(e).__name__}: {e}")
            if is_res:
                raise MainArmError(f"a reserved case (case {i} of {len(cases)}) failed: {_redact(e, cid)}") from None
            raise

    recheck_freeze("before the summary")
    res.summary = write_summary(out, cases, reserved, model_key, sha,
                                held_out=None if ticket is None else new_manifest["held_out"])
    return res


def write_summary(out: Path, cases: list[str], reserved: frozenset[str], model_key: str, sha: str,
                  held_out: dict | None = None) -> dict:
    """Counts over every done case; rows for non-reserved cases only. Rewritten after every run."""
    c = Counter()
    rows, n_res_done = [], 0
    for cid in cases:
        mp = done_marker(out, cid)
        if not mp.is_file():
            c["not_done"] += 1
            continue
        m = json.loads(mp.read_text(encoding="utf-8"))
        c[f"end_{m['end_reason']}"] += 1
        c["agent_runs_made"] += max(0, len(m["attempts"]) - 1)
        v = m.get("verdicts") or []
        if v:
            c[f"attempt1_{v[0]['verdict']}"] += 1
            c[f"final_{v[-1]['verdict']}"] += 1
            c["sent_back"] += sum(1 for x in v if x["router_action"] == "sent_back")
        if cid in reserved:
            n_res_done += 1
            continue
        rows.append({"case_id": cid, "end_reason": m["end_reason"], "n_attempts": len(m["attempts"]),
                     "verdicts": [x["verdict"] for x in v], "baro_filter_verdict": m.get("baro_filter_verdict")})
    idx_path = out / "abandoned" / "index.jsonl"
    idx = [json.loads(line) for line in idx_path.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if idx_path.is_file() else []
    actions = ("rerun_from_attempt_1", "resumed")
    abandonments = {"total": len(idx), "by_cause": {k: sum(1 for e in idx if e.get("cause") == k) for k in CAUSES},
                    "by_action": {a: sum(1 for e in idx if e.get("action", actions[0]) == a) for a in actions},
                    "n_cases": len({e["case_id"] for e in idx}),
                    "note": "infrastructure interruptions (D16 (5) (b), the only re-run path): re-run from attempt 1 "
                            "when no retry run was saved, else resumed from the saved runs (#119); details in "
                            "abandoned/index.jsonl"}
    summary = {"format": SUMMARY_FORMAT, "model_key": model_key, "config_sha256": sha, "n_cases": len(cases),
               "counts": dict(sorted(c.items())), "abandonments": abandonments,
               "reserved": {"n_cases": len(set(cases) & reserved), "n_done": n_res_done,
                            "note": "counted above; no per-case row for a reserved case"},
               "harness_inputs": {"sweep_verdicts": to_portable(out / "records"),
                                  "ranker_dir": to_portable(out / "rankers" / "ranker_output"),
                                  "retry_runs": to_portable(out / "runs"),
                                  "retry_cost_log": to_portable(out / "cost_log.jsonl")},
               "held_out": held_out, "rows": rows, "written_at": _now()}
    _write_atomic(summary, out / "summary.json")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.router.main_arm", description=__doc__.split("\n\n")[0])
    ap.add_argument("--sweep-dir", required=True, help="the attempt-1 sweep folder (read only)")
    ap.add_argument("--model-key", required=True)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--cases", help=f"dev split CSV with case_id (default {to_portable(DEFAULT_CASES)})")
    g.add_argument("--case", action="append", dest="case_ids", help="a dev case ID (repeat); e.g. for the D10 test")
    ap.add_argument("--root", help="verifier output root (default data/verifier or OPSPILOT_VERIFIER_DIR)")
    ap.add_argument("--resume", action="store_true", help="continue an existing output folder")
    ap.add_argument(INCLUDE_FLAG, action="store_true", dest="include_reserved")
    ap.add_argument("--held-out", action="store_true", dest="held_out",
                    help="task 3.1, after M2 only: the agent's held-out sweep, every test case, after the M2 freeze "
                         "check (open_held_out); no --cases/--case")
    ap.add_argument(MISMATCH_FLAG, action="store_true", dest="allow_agent_mismatch",
                    help=f"allow sweep agent {ALLOWED_AGENT_MISMATCH[0]} + retries on {ALLOWED_AGENT_MISMATCH[1]} "
                         "only (D10 test)")
    a = ap.parse_args(argv)
    from opspilot.eval.errors import HarnessError

    def _term(signum, frame):                       # SIGTERM counts as an infrastructure interruption
        raise Terminated(f"signal {signum}")
    signal.signal(signal.SIGTERM, _term)
    # A process started in the background by a non-interactive shell inherits SIGINT as ignored, so Ctrl-C /
    # kill -INT would do nothing (found in the D10 test, 2026-11-26). Restore Python's handler explicitly.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        res = run_main_arm(model_key=a.model_key, sweep_dir=a.sweep_dir, cases_path=a.cases, case_ids=a.case_ids,
                           root=a.root, resume=a.resume, include_reserved=a.include_reserved,
                           allow_agent_mismatch=a.allow_agent_mismatch, held_out=a.held_out,
                           log=lambda s: print(s, file=sys.stderr, flush=True))
    except OllamaUnreachable as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("STOPPED: interrupted; run again with --resume (the interrupted case is redone)", file=sys.stderr)
        return 130
    except (P.PilotError, HarnessError, OSError, ValueError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    s = res.summary
    print(json.dumps({"out_dir": to_portable(res.out_dir), "counts": s["counts"], "reserved": s["reserved"],
                      "done_now": len(res.done_now), "skipped": len(res.skipped), "abandoned": len(res.abandoned),
                      "resumed": len(res.resumed),
                      "harness_inputs": s["harness_inputs"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
