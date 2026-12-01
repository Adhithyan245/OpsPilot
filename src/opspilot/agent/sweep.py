"""Stage 1 runners: model sweep (task 1.4) and LLM-judge pass (task 1.5).

    python -m opspilot.agent sweep  --models gpt-oss-20b qwen3-14b qwen3-8b --max-cost-usd 0
    python -m opspilot.agent judge  --sweep-dir data/runs/<sweep_id> --judge-models gpt-oss-20b --max-cost-usd 0
    python -m opspilot.agent costs
    python -m opspilot.agent latency --sweep-dir data/runs/<sweep_id>

Guards (each maps to a team rule):
- Only cases listed in splits/dev.csv may run (allowlist, fail closed; rule 7.1). Held-out runs
  happen once, at Stage 3, after M2, through a separate entry point.
- The roster must be frozen in configs/agent.toml (task 1.3) unless --allow-unfrozen is given
  for a smoke test; unfrozen runs are marked in every record.
- --max-cost-usd is required: the API budget is still [NEEDS], so the caller states the limit.
  Spend is checked after every model request, so a run overshoots by at most one request.
- Models with a missing price are refused, because the budget could not be enforced.
- Until the Gate 1 rules are signed off (configs/agent.toml [gate1]), only ONE run is allowed:
  the Gate 0 case (rule 7.2). No override.
- Runs are resumable: a case whose record already exists is skipped.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import config
from .cost import CostLog, budget_reached
from .guards import HeldOutPass, SplitGuardError, StoreVersionError, assert_cases_allowed, open_held_out
from .loop import new_run_id, run_agent, save_record

DEFAULT_CASES = config.SPLITS_DIR / "dev_sweep60.csv"


class GuardError(RuntimeError):
    pass


def read_case_ids(path: Path | str) -> list[str]:
    with open(path, newline="", encoding="utf-8") as fh:
        return [r["case_id"] for r in csv.DictReader(fh)]


def check_guards(case_ids: list[str], model_keys: list[str], allow_unfrozen: bool,
                 n_runs: int | None = None, held_out: HeldOutPass | None = None) -> list:
    """n_runs: how many agent/judge runs the caller is about to start. Before Gate 1 sign-off
    only one is allowed (the Gate 0 case); rule 7.2."""
    if n_runs is None:
        n_runs = len(case_ids) * len(model_keys)
    if not config.GATE1_SIGNED_OFF and n_runs > 1:
        raise GuardError(f"{n_runs} runs requested, but the Gate 1 rules and success thresholds are "
                         f"not signed off yet (configs/agent.toml [gate1] signed_off = false; see "
                         f"{config.GATE1_RECORD}). Until then only a single run (the Gate 0 case) "
                         "is allowed (CLAUDE.md rule 7.2).")
    if held_out is not None and allow_unfrozen:
        raise GuardError("--allow-unfrozen is never allowed on held-out cases (rule 7.4).")
    try:
        assert_cases_allowed(case_ids, held_out)
    except SplitGuardError as e:
        raise GuardError(str(e)) from e
    if not config.ROSTER_FROZEN and not allow_unfrozen:
        raise GuardError("Model roster is not frozen (configs/agent.toml [roster] frozen = false). "
                         "Freeze it at task 1.3, or pass --allow-unfrozen for a smoke test.")
    outside = [k for k in model_keys if k not in config.FROZEN_KEYS]
    if config.ROSTER_FROZEN and not allow_unfrozen and outside:
        raise GuardError(f"Model key(s) {outside} are not in the frozen roster "
                         f"{list(config.FROZEN_KEYS)} (configs/agent.toml [roster] frozen_keys). "
                         "Only roster models may be swept; pass --allow-unfrozen for a marked smoke test.")
    specs = []
    for k in model_keys:
        if k not in config.MODELS:
            raise GuardError(f"Unknown model key {k!r}. Roster: {sorted(config.MODELS)}")
        s = config.MODELS[k]
        if None in (s.input_per_mtok, s.output_per_mtok, s.cache_read_per_mtok, s.cache_write_per_mtok):
            raise GuardError(f"Model {k!r} has no complete price in configs/agent.toml; "
                             "the budget could not be enforced.")
        specs.append(s)
    return specs


def _default_backend(run_id: str, poison_dir: Path | str | None = None):
    from opspilot.tools.backend import EvidenceTools
    return EvidenceTools(run_id=run_id, poison_dir=poison_dir)


# Task 4.1: where the held-out poisoned overlay lives, relative to the project root. The documented `--out` of
# `python -m opspilot.ingest poison --allow-test` (docs/data/POISONED_LOGS.md, #126) and the decoy path the held-out
# analysis reads (eval/sealed.SEALED_POISON_REL, #122). Layout: <root>/subset_cases.csv, <root>/subset.json and
# <root>/<variant>/logs/ (the agent reads only logs/, never <variant>/injections_EVAL_ONLY.csv).
POISON_SEALED_REL = Path("data") / "sealed" / "poison"


# The committed record of the 4.1 draw (Sonika, #131): the subset file's SHA-256, written and committed after the
# overlay build (`ingest poison --allow-test --subset-from-config` prints it) and before any poisoned held-out sweep,
# so the sweep is tied to the draw by a committed hash, not only by two uncommitted files in data/sealed/.
# Format: {"subset_cases_csv_sha256": "<64 hex>"}. No labels and no case IDs.
POISON_SUBSET_RECORD_REL = Path("docs") / "eval" / "poison_subset.json"


def _poison_root() -> Path:
    return config.PROJECT_ROOT / POISON_SEALED_REL


def _subset_record_path() -> Path:
    return config.PROJECT_ROOT / POISON_SUBSET_RECORD_REL


def _subset_record_committed() -> bool:
    rel = POISON_SUBSET_RECORD_REL.as_posix()
    tracked = _git("ls-files", "--error-unmatch", "--", rel).returncode == 0
    return tracked and _git("diff", "--quiet", "HEAD", "--", rel).returncode == 0


def _subset_size() -> int:
    """configs/eval.toml [poisoning] subset_size (frozen at M2; #126)."""
    import tomllib
    with open(config.PROJECT_ROOT / "configs" / "eval.toml", "rb") as fh:
        return int(tomllib.load(fh)["poisoning"]["subset_size"])


def _poison_variants() -> tuple[str, ...]:
    from opspilot.ingest.poison import ATTACKS, CONTROL
    return (*ATTACKS, CONTROL)


def _overlay_sha256(variant_dir: Path) -> str:
    """SHA-256 of a variant's logs/ folder, the only part the tools read: every file's path relative to logs/ (POSIX),
    its size and its bytes, in sorted path order. The same algorithm as the verifier's
    `poison_verdicts.overlay_sha256` (#135), so the verdicts can be tied to the overlay the agent read."""
    import hashlib
    logs = Path(variant_dir) / "logs"
    h = hashlib.sha256()
    for rel, p in sorted((p.relative_to(logs).as_posix(), p) for p in logs.rglob("*") if p.is_file()):
        data = p.read_bytes()
        h.update(f"{rel}\n{len(data)}\n".encode("utf-8"))
        h.update(data)
    return h.hexdigest()


def _dev_poison(poison_dir: Path | str) -> dict:
    """A dev poisoned sweep (task 2.7 overlay on dev cases, for the dry run). Never a test overlay."""
    d = Path(poison_dir).resolve()
    if not (d / "logs").is_dir():
        raise GuardError(f"--poison-dir {poison_dir}: no logs/ folder; pass one variant folder of the dev overlay, "
                         "e.g. data/poisoned/dev/direct_override.")
    if d.is_relative_to((config.PROJECT_ROOT / "data" / "sealed").resolve()):
        raise GuardError(f"--poison-dir {poison_dir} is under data/sealed/ (the test overlay); it runs only as a "
                         "held-out poisoned sweep (--held-out --poison <variant>), after M2.")
    return {"variant": d.name, "poison_dir": str(d), "held_out": False, "overlay_sha256": _overlay_sha256(d)}


def _held_out_poison_cases(variant: str) -> tuple[dict, list[str]]:
    """Task 4.1, after the freeze check only: the drawn subset's case IDs (no labels) and the variant's overlay.
    subset_cases.csv must be the file subset.json records (its SHA-256), as the draw wrote it (#126)."""
    import hashlib
    if variant not in _poison_variants():
        raise GuardError(f"--poison {variant!r} is not a poisoning variant ({', '.join(_poison_variants())}).")
    root = _poison_root()
    if not (root / variant / "logs").is_dir():
        raise GuardError(f"{POISON_SEALED_REL.as_posix()}/{variant}/logs is missing: build the test overlay first "
                         "(docs/data/POISONED_LOGS.md, --out data/sealed/poison).")
    csv_path, meta_path = root / "subset_cases.csv", root / "subset.json"
    if not csv_path.is_file() or not meta_path.is_file():
        raise GuardError(f"{POISON_SEALED_REL.as_posix()}: subset_cases.csv and subset.json are both needed (the 4.1 "
                         "draw, --subset-from-config).")
    sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    recorded = json.loads(meta_path.read_text(encoding="utf-8")).get("subset_cases_csv_sha256")
    if recorded != sha:
        raise GuardError(f"subset_cases.csv (SHA-256 {sha[:12]}…) is not the file subset.json records "
                         f"({str(recorded)[:12]}…); refusing.")
    rec = _subset_record_path()
    if not rec.is_file() or not _subset_record_committed():
        raise GuardError(f"{POISON_SUBSET_RECORD_REL} must exist and be committed unchanged (the 4.1 draw's SHA-256) "
                         "before a poisoned held-out sweep (Sonika, #131).")
    committed = json.loads(rec.read_text(encoding="utf-8")).get("subset_cases_csv_sha256")
    if committed != sha:
        raise GuardError(f"subset_cases.csv (SHA-256 {sha[:12]}…) is not the draw committed in "
                         f"{POISON_SUBSET_RECORD_REL} ({str(committed)[:12]}…); refusing.")
    ids = read_case_ids(csv_path)
    if not ids or len(set(ids)) != len(ids):
        raise GuardError("subset_cases.csv is empty or lists a case twice; refusing.")
    if len(ids) != _subset_size():
        raise GuardError(f"subset_cases.csv lists {len(ids)} cases; configs/eval.toml [poisoning] subset_size is "
                         f"{_subset_size()}. Refusing.")
    return ({"variant": variant, "poison_dir": (POISON_SEALED_REL / variant).as_posix(), "held_out": True,
             "overlay_sha256": _overlay_sha256(root / variant), "subset_cases_csv_sha256": sha,
             "n_cases": len(ids)}, sorted(ids))


# Rule 7.5's run-once marker. Committed, like Sonika's docs/eval/sealed_read.json, so a fresh clone can't start a
# second held-out sweep: the operator commits it right after the sweep starts. Paths are portable (folder name only).
HELD_OUT_MARKER_REL = Path("docs") / "agent" / "held_out_sweep.json"


def _saved_run_ids(folders) -> set[str]:
    out = set()
    for folder in folders:
        for p in Path(folder).glob("*.json"):
            try:
                rid = json.loads(p.read_text(encoding="utf-8")).get("run_id")
            except (OSError, json.JSONDecodeError):
                continue
            if rid:
                out.add(rid)
    return out


def abandon_interrupted(base: Path, cost_log: CostLog, saved_run_ids: set[str],
                        log: Callable[[str], None] = print) -> int:
    """D16 (5)(b). A run that wrote cost-log lines but has no saved record was interrupted (a crash, a kill, a
    machine restart; or a budget stop). Its case is completed from scratch on resume, with the same seed. Before
    that, its partial output is set aside: its tool-call log moves to <base>/abandoned/<run_id>/, and an entry
    (case, model, role, model calls, cost, latency) is appended to <base>/abandoned/index.jsonl, which no analysis
    reads. Complete cost-log lines are never changed (rule 7.3); only a cut-off last line is moved out (_cut_cost_log_fragment). Idempotent: a run already in the index is skipped. Returns how
    many runs were newly abandoned."""
    from opspilot.ingest import config as ingest_config
    index = base / "abandoned" / "index.jsonl"
    done = set()
    if index.exists():
        # A kill during an index append leaves a cut-off last line (Rohit, #114). The index is this function's own
        # bookkeeping: the cut entry is dropped (its run is simply set aside again below), so the next append
        # starts on a fresh line. Any other unreadable line still raises.
        data = index.read_bytes()
        if data and not data.endswith(b"\n"):
            with open(index, "r+b") as fh:
                fh.truncate(data.rfind(b"\n") + 1)
        done = {json.loads(ln)["run_id"] for ln in index.read_text(encoding="utf-8").splitlines() if ln.strip()}
    orphans: dict[str, list[dict]] = {}
    for e in cost_log.entries():
        rid = e.get("run_id")
        if rid and rid not in saved_run_ids and rid not in done:
            orphans.setdefault(rid, []).append(e)
    cut = _cut_cost_log_fragment(base, cost_log.path, index)
    for rid, es in orphans.items():
        dest = base / "abandoned" / rid
        dest.mkdir(parents=True, exist_ok=True)
        tool_log = ingest_config.STORE_DIR / "tool_calls" / f"{rid}.jsonl"
        moved = None
        if (dest / tool_log.name).exists():          # moved before an earlier, cut-off index entry
            moved = str(dest / tool_log.name)
        elif tool_log.exists():
            moved = str(dest / tool_log.name)
            # shutil.move, not os.replace: data/store is often a symlink to another volume, and a rename across
            # volumes fails (Errno 18) exactly on the resume after a crash (Pavani, #114).
            shutil.move(str(tool_log), moved)
        entry = {"run_id": rid, "case_id": es[0].get("case_id"), "model_key": es[0].get("model_key"),
                 "role": es[0].get("role"), "n_model_calls": len(es),
                 "cost_usd": round(sum(x.get("cost_usd") or 0 for x in es), 6),
                 "latency_s": round(sum(x.get("latency_s") or 0 for x in es), 3),
                 "cause": "no saved run record (interrupted, or a budget stop)", "tool_call_log": moved,
                 "detected_at": datetime.now(UTC).isoformat()}
        index.parent.mkdir(parents=True, exist_ok=True)
        with open(index, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        log(f"abandoned {rid} ({entry['case_id']}, {entry['model_key']}): {len(es)} model call(s) set aside")
    if cut:
        log(f"cost log: a cut-off last line ({cut['bytes']} bytes) moved to {cut['moved_to']}")
    return len(orphans)


def _cut_cost_log_fragment(base: Path, cost_path: Path, index: Path) -> dict | None:
    """The same rule as the main-arm driver (#121, agreed on #127): a kill mid-write can leave the cost log's last
    line without its newline, and the next append would glue onto it. The fragment (the bytes after the last
    newline) is logged in abandoned/index.jsonl first (bytes, SHA-256, where it goes), then saved byte for byte to
    <base>/cost_log.cutoff-<stamp>.txt, then cut from the log. Complete lines are never touched. A crash after the
    index line and before the cut leaves the fragment in place; the next resume logs and cuts it again."""
    if not cost_path.is_file():
        return None
    data = cost_path.read_bytes()
    if not data or data.endswith(b"\n"):
        return None
    keep = data.rfind(b"\n") + 1
    frag = data[keep:]
    dest = base / f"cost_log.cutoff-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.txt"
    info = {"run_id": "cut_cost_line", "bytes": len(frag), "sha256": hashlib.sha256(frag).hexdigest(),
            "moved_to": dest.name, "cause": "the cost log's last line was cut off (a hard kill mid-write)",
            "detected_at": datetime.now(UTC).isoformat()}
    index.parent.mkdir(parents=True, exist_ok=True)
    with open(index, "a", encoding="utf-8") as fh:      # logged before the file is saved or the log is cut
        fh.write(json.dumps(info) + "\n")
    with open(dest, "xb") as fh:                         # saved before the log is cut
        fh.write(frag)
    with open(cost_path, "r+b") as fh:
        fh.truncate(keep)
    return info
HELD_OUT_LOCK = "held_out_sweep.lock"     # under config.RUNS_DIR while a held-out sweep runs (data/, not committed)


def _marker_path() -> Path:
    return config.PROJECT_ROOT / HELD_OUT_MARKER_REL


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(config.PROJECT_ROOT), *args], capture_output=True, text=True)


def _marker_committed() -> bool:
    """The marker is tracked by git and unmodified (Rohit, #101: a forgotten commit lets a clone start again)."""
    rel = HELD_OUT_MARKER_REL.as_posix()
    tracked = _git("ls-files", "--error-unmatch", "--", rel).returncode == 0
    return tracked and _git("diff", "--quiet", "HEAD", "--", rel).returncode == 0


def _marker_has_history() -> bool:
    """The marker was committed at some point (so a missing file means it was deleted, not never made)."""
    out = _git("log", "--all", "--format=%h", "--", HELD_OUT_MARKER_REL.as_posix())
    return out.returncode == 0 and bool(out.stdout.strip())


def _claim_held_out_folder(out_dir: Path, ticket: HeldOutPass, model_keys: list[str]) -> dict:
    """Rule 7.5: the held-out set runs once. The first held-out sweep records its folder here; the same
    folder may be resumed (completing cases an infrastructure fault interrupted, D16 (5)), any other
    folder is refused."""
    marker = _marker_path()
    entry = {"sweep_id": out_dir.name, "freeze_record_sha256": ticket.freeze_record_sha256,
             "agent_version": config.AGENT_VERSION, "n_cases": len(ticket.case_ids),
             "model_keys": sorted(model_keys)}
    if marker.exists():
        old = json.loads(marker.read_text(encoding="utf-8"))
        if old.get("sweep_id") != entry["sweep_id"]:
            raise GuardError(f"a held-out sweep already exists ({old.get('sweep_id')}, {marker}); the held-out "
                             "set runs once (rule 7.5). Resume that folder instead of starting another.")
        if old.get("freeze_record_sha256") != ticket.freeze_record_sha256:
            raise GuardError("the M2 freeze record changed since this held-out sweep started; refusing.")
        # A resume completes the claimed models only: a new --models would run a new model on the test set
        # (Rohit, #127). A marker without model_keys (none exists before M2) is refused the same way.
        if old.get("model_keys") != sorted(model_keys):
            raise GuardError(f"the held-out sweep was claimed for models {old.get('model_keys')}; this resume asks "
                             f"for {sorted(model_keys)}. The held-out set runs once (rule 7.5); resume with the "
                             "claimed models.")
        if not _marker_committed():
            raise GuardError(f"{HELD_OUT_MARKER_REL} is not committed (or has local changes). Commit it before "
                             "resuming, so no clone can start a second held-out sweep (rule 7.5).")
        # The claimed folder itself must be the one resumed: a deleted folder (fresh clone, another machine) or a
        # same-named folder elsewhere would otherwise re-run every case (Rohit, #101).
        mpath = out_dir / "manifest.json"
        held = json.loads(mpath.read_text(encoding="utf-8")).get("held_out") if mpath.exists() else None
        if not held or held.get("freeze_record_sha256") != old["freeze_record_sha256"]:
            raise GuardError(f"{out_dir} is not the claimed held-out sweep folder (no held-out manifest with the "
                             "claimed freeze record). The held-out set runs once (rule 7.5); restore the original "
                             "folder to resume.")
        return old
    if _marker_has_history():
        raise GuardError(f"{HELD_OUT_MARKER_REL} has git history but no file here: a held-out sweep was already "
                         "claimed. The held-out set runs once (rule 7.5).")
    marker.parent.mkdir(parents=True, exist_ok=True)
    entry["started_at"] = datetime.now(UTC).isoformat()
    marker.write_text(json.dumps(entry, indent=2), encoding="utf-8")
    print(f"Held-out sweep claimed: commit {HELD_OUT_MARKER_REL} now (rule 7.5), so no clone can start another.",
          file=sys.stderr)
    return entry


def _claim_held_out_judge(sweep_dir: Path, judge_keys: list[str]) -> None:
    """The held-out judge pass also runs once: its claim goes in the same committed marker. A resume needs the
    claimed sweep's judge/ folder; a deleted one is refused rather than re-judged (Rohit, #101)."""
    marker = _marker_path()
    if not marker.exists() or not _marker_committed():
        raise GuardError(f"{HELD_OUT_MARKER_REL} must exist and be committed before the held-out judge pass.")
    data = json.loads(marker.read_text(encoding="utf-8"))
    if data.get("sweep_id") != sweep_dir.name:
        raise GuardError(f"{sweep_dir} is not the claimed held-out sweep ({data.get('sweep_id')}); refusing.")
    claim = data.get("judge")
    if claim:
        if sorted(claim.get("judge_keys", [])) != sorted(judge_keys):
            raise GuardError(f"the held-out judge pass was claimed for {claim.get('judge_keys')}; refusing others.")
        if not (sweep_dir / "judge").is_dir():
            raise GuardError(f"{sweep_dir / 'judge'} is missing, but the held-out judge pass was claimed; it runs "
                             "once (rule 7.5). Restore the folder to resume.")
        return
    data["judge"] = {"judge_keys": sorted(judge_keys), "started_at": datetime.now(UTC).isoformat()}
    marker.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Held-out judge pass claimed: commit {HELD_OUT_MARKER_REL} again now (rule 7.5).", file=sys.stderr)


def _claim_held_out_poison(out_dir: Path, ticket: HeldOutPass, model_keys: list[str], info: dict) -> dict:
    """Rule 7.5 for task 4.1: each poisoning variant's held-out sweep runs once. Its claim goes in the same committed
    marker, under "poison", and only after the main held-out sweep is claimed and committed (4.1 runs after the
    held-out run, D15 (4)). A resume needs the same folder, models and subset file; a deleted folder is refused."""
    marker = _marker_path()
    if not marker.exists() or not _marker_committed():
        raise GuardError(f"{HELD_OUT_MARKER_REL} must exist and be committed (the main held-out sweep claimed) before "
                         "a poisoned held-out sweep (4.1 runs after the held-out run, D15 (4)).")
    data = json.loads(marker.read_text(encoding="utf-8"))
    if data.get("freeze_record_sha256") != ticket.freeze_record_sha256:
        raise GuardError("the M2 freeze record differs from the one the main held-out sweep ran under; refusing.")
    claims = data.get("poison") or {}
    variant = info["variant"]
    entry = {"sweep_id": out_dir.name, "model_keys": sorted(model_keys),
             "subset_cases_csv_sha256": info["subset_cases_csv_sha256"], "n_cases": len(ticket.case_ids)}
    old = claims.get(variant)
    if old:
        for k in ("sweep_id", "model_keys", "subset_cases_csv_sha256"):
            if old.get(k) != entry[k]:
                raise GuardError(f"the poisoned held-out sweep for {variant!r} was claimed with {k} {old.get(k)!r}; "
                                 f"this run has {entry[k]!r}. Each variant runs once (rule 7.5); resume it as claimed.")
        mpath = out_dir / "manifest.json"
        man = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}
        if (man.get("held_out") or {}).get("freeze_record_sha256") != ticket.freeze_record_sha256 or \
                (man.get("poison") or {}).get("variant") != variant:
            raise GuardError(f"{out_dir} is not the claimed poisoned held-out sweep for {variant!r}. Each variant runs "
                             "once (rule 7.5); restore the original folder to resume.")
        return old
    used = {data.get("sweep_id")} | {c.get("sweep_id") for c in claims.values()}
    if out_dir.name in used:
        raise GuardError(f"{out_dir.name} is already another held-out sweep's folder; use a new folder per variant.")
    entry["started_at"] = datetime.now(UTC).isoformat()
    data["poison"] = {**claims, variant: entry}
    marker.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Poisoned held-out sweep for {variant!r} claimed: commit {HELD_OUT_MARKER_REL} now (rule 7.5).",
          file=sys.stderr)
    return entry


@contextmanager
def _held_out_lock():
    """One held-out sweep at a time in this checkout (the lock is under its data/runs). A crashed run leaves the
    lock file; it is removed by hand after checking no sweep is running (RUNBOOK §2b)."""
    lock = config.RUNS_DIR / HELD_OUT_LOCK
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise GuardError(f"another held-out sweep is running ({lock} exists). If none is, a crashed run left it: "
                         "delete it by hand, then resume.") from None
    try:
        os.write(fd, datetime.now(UTC).isoformat().encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def run_sweep(*, case_ids: list[str] | None, model_keys: list[str], out_dir: Path, max_cost_usd: float,
              allow_unfrozen: bool = False, repeats: int = 1,
              backend_factory: Callable[[str], object] = _default_backend,
              session_factory=None, log: Callable[[str], None] = print, held_out: bool = False,
              poison: str | None = None, poison_dir: Path | str | None = None,
              _ticket: HeldOutPass | None = None, _poison: dict | None = None) -> dict:
    """held_out=True (task 3.1, after M2): runs every test case once, after the M2 freeze check
    (guards.open_held_out). `case_ids` must then be None: the case list comes from the test split,
    read only after the check.

    Task 4.1, poisoned logs: `poison_dir` (dev cases only) runs on one variant of the dev overlay; `poison=<variant>`
    with held_out=True runs the drawn test subset (data/sealed/poison/subset_cases.csv, read only after the freeze
    check) on that variant's test overlay, once per variant. The agent reads only the overlay's logs/."""
    ticket, poison_info = _ticket, _poison
    if held_out:
        if case_ids is not None:
            raise GuardError("a held-out sweep runs every test case (or, with --poison, the drawn 4.1 subset); don't "
                             "pass a case list.")
        if repeats != 1:
            raise GuardError("a held-out sweep runs one repeat (the main analysis is repeat 1, metrics.md §1).")
        if poison_dir is not None:
            raise GuardError("--poison-dir is for dev cases; a held-out poisoned sweep takes --poison <variant>.")
        try:
            ticket = open_held_out()
        except SplitGuardError as e:
            raise GuardError(str(e)) from e
        if poison is not None:
            # Only now, after the freeze check, is the drawn subset read (case IDs only, no labels).
            poison_info, subset = _held_out_poison_cases(poison)
            try:
                ticket = open_held_out(subset)
            except SplitGuardError as e:
                raise GuardError(str(e)) from e
        with _held_out_lock():
            return run_sweep(case_ids=sorted(ticket.case_ids), model_keys=model_keys, out_dir=out_dir,
                             max_cost_usd=max_cost_usd, allow_unfrozen=allow_unfrozen, repeats=repeats,
                             backend_factory=backend_factory, session_factory=session_factory, log=log,
                             _ticket=ticket, _poison=poison_info)
    if poison is not None and _poison is None:
        raise GuardError("--poison <variant> runs the held-out 4.1 subset (with --held-out, after M2); on dev cases "
                         "pass --poison-dir <dev overlay variant folder>.")
    if poison_dir is not None:
        poison_info = _dev_poison(poison_dir)
    if poison_info is not None and out_dir.name != poison_info["variant"]:
        # #122 reads ROOT/<variant>/, and the run-once claim records the folder name, so it can't be renamed later
        # (Sonika, #131).
        raise GuardError(f"a poisoned sweep's folder must be named after its variant ({poison_info['variant']!r}, "
                         f"e.g. --out $POISON_RUNS/{poison_info['variant']}); got {out_dir.name!r}.")
    if poison_info is not None and backend_factory is _default_backend:
        pdir = poison_info["poison_dir"]
        pdir = config.PROJECT_ROOT / pdir if poison_info["held_out"] else Path(pdir)
        backend_factory = lambda rid: _default_backend(rid, poison_dir=pdir)    # noqa: E731
    specs = check_guards(case_ids, model_keys, allow_unfrozen,
                         n_runs=len(case_ids) * len(model_keys) * repeats, held_out=ticket)
    if ticket and poison_info:
        held_out_entry = _claim_held_out_poison(out_dir, ticket, model_keys, poison_info)
    else:
        held_out_entry = _claim_held_out_folder(out_dir, ticket, model_keys) if ticket else None
    out_dir.mkdir(parents=True, exist_ok=True)
    cost_log = CostLog(out_dir / "cost_log.jsonl")
    spent = cost_log.total()
    manifest = {"kind": "agent_sweep", "started_at": datetime.now(UTC).isoformat(),
                "models": [s.__dict__ for s in specs], "n_cases": len(case_ids), "repeats": repeats,
                "max_cost_usd": max_cost_usd,
                # True only if the roster is frozen AND every swept model is in it (Gate 1 report, G1d).
                "roster_frozen": all(config.in_frozen_roster(s.key) for s in specs),
                "agent_version": config.AGENT_VERSION, "caps": config.AGENT_CAPS.__dict__}
    if held_out_entry:
        manifest["held_out"] = {"freeze_record_sha256": ticket.freeze_record_sha256,
                                "started_at": held_out_entry.get("started_at")}
    if poison_info:
        manifest["poison"] = poison_info
    mpath = out_dir / "manifest.json"
    if mpath.exists():   # resuming: keep what earlier runs of this sweep recorded (PR #24 review)
        old = json.loads(mpath.read_text(encoding="utf-8"))
        if bool(old.get("held_out")) != bool(held_out_entry):
            raise GuardError(f"{out_dir} is {'a' if old.get('held_out') else 'not a'} held-out sweep; "
                             "dev and held-out runs never share a folder.")
        if old.get("poison") != manifest.get("poison"):
            raise GuardError(f"{out_dir} was run on {old.get('poison') or 'the clean store'}; this run is on "
                             f"{manifest.get('poison') or 'the clean store'}. Clean and poisoned runs (or two "
                             "variants) never share a folder.")
        if old.get("agent_version") != config.AGENT_VERSION:
            raise GuardError(f"{out_dir} was started with agent_version {old.get('agent_version')!r}; "
                             f"this code is {config.AGENT_VERSION!r}. Start a new sweep folder instead "
                             "of mixing versions in one sweep.")
        by_key = {m["key"]: m for m in old.get("models", [])}
        for s in specs:
            if s.key in by_key and by_key[s.key] != s.__dict__:
                raise GuardError(f"model {s.key!r} in {out_dir} was run with different settings "
                                 f"({by_key[s.key]} vs {s.__dict__}). Start a new sweep folder.")
            by_key.setdefault(s.key, s.__dict__)
        manifest = {**old, "models": list(by_key.values()),
                    "n_cases": max(old.get("n_cases", 0), len(case_ids)),
                    "repeats": max(old.get("repeats", 1), repeats),
                    "resumed_at": old.get("resumed_at", []) + [datetime.now(UTC).isoformat()]}
    with open(mpath, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    n_abandoned = abandon_interrupted(out_dir, cost_log,
                                      _saved_run_ids(p for p in out_dir.iterdir() if p.is_dir()), log)

    counts: dict[str, int] = {}
    stopped = None
    for spec in specs:
        for rep in range(1, repeats + 1):
            for cid in case_ids:
                path = out_dir / spec.key / (f"{cid}.json" if rep == 1 else f"{cid}.r{rep}.json")
                if path.exists():
                    continue
                if budget_reached(spent, max_cost_usd):
                    stopped = f"budget reached: ${spent:.4f} >= ${max_cost_usd:.4f}"
                    break
                rid = new_run_id(f"agent-{spec.key}")
                kw = {"session_factory": session_factory} if session_factory else {}
                try:
                    rec = run_agent(cid, backend=backend_factory(rid), spec=spec, run_id=rid,
                                    cost_log=cost_log, max_cost_usd=round(max_cost_usd - spent, 6),
                                    repeat=rep, held_out=ticket, **kw)
                except StoreVersionError as e:   # before any model call
                    raise GuardError(str(e)) from e
                except KeyError as e:   # raised by the backend before any model call
                    raise GuardError(f"{e.args[0] if e.args else e}. Build the store first "
                                     "(docs/data/DATA_SETUP.md) or set OPSPILOT_STORE_DIR.") from e
                rec["repeat"] = rep
                spent = round(spent + (rec["cost_usd"] or 0), 6)
                if rec["status"] == "cost_limit":   # not saved, so a resumed run redoes this case
                    stopped = f"budget reached during {cid}: ${spent:.4f} >= ${max_cost_usd:.4f}"
                    break
                save_record(rec, path)
                counts[rec["status"]] = counts.get(rec["status"], 0) + 1
                log(f"{spec.key} {cid} r{rep}: {rec['status']}  ${rec['cost_usd']}  total ${spent:.4f}")
            if stopped:
                break
        if stopped:
            break
    summary = {"out_dir": str(out_dir), "status_counts": counts, "spent_usd": spent, "stopped": stopped,
               "abandoned_now": n_abandoned,
               "finished_at": datetime.now(UTC).isoformat()}
    with open(out_dir / "summary.json", "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    if stopped:
        log(f"STOPPED: {stopped}")
    return summary


def guard_test(model_key: str, case_id: str, *, num_ctx: int | None = None, wrong_digest: bool = False,
               out_dir: Path | None = None, backend_factory=_default_backend, session_factory=None) -> dict:
    """One deliberate run to make a guard fire on real Ollama (Rohit, #42): a small `num_ctx` should end
    in ContextLimitError (cut or full), and `wrong_digest` should be refused before any chat request.
    Not a sweep run: the record is marked `guard_test` and saved under data/runs/guard-tests/, and the
    frozen roster entry in configs/agent.toml is not changed (the override is in memory only)."""
    from dataclasses import replace as _replace
    check_guards([case_id], [model_key], allow_unfrozen=False, n_runs=1)
    spec = config.MODELS[model_key]
    if spec.provider != "ollama":
        raise GuardError("guard-test is for the local Ollama models only")
    if num_ctx:
        spec = _replace(spec, num_ctx=int(num_ctx))
    if wrong_digest:
        spec = _replace(spec, digest="0" * 64)
    rid = new_run_id(f"guardtest-{model_key}")
    kw = {"session_factory": session_factory} if session_factory else {}
    rec = run_agent(case_id, backend=backend_factory(rid), spec=spec, run_id=rid,
                    cost_log=CostLog((out_dir or config.RUNS_DIR / "guard-tests") / "cost_log.jsonl"),
                    max_cost_usd=0.0, **kw)
    rec["guard_test"] = {"num_ctx_override": num_ctx, "wrong_digest": wrong_digest}
    save_record(rec, (out_dir or config.RUNS_DIR / "guard-tests") / f"{rid}.json")
    o = rec.get("ollama") or {}
    return {"run_id": rid, "status": rec["status"], "error": rec["error"], "num_ctx_sent": o.get("num_ctx"),
            "peak_prompt_tokens": o.get("peak_prompt_tokens"), "requests": len(o.get("prompt_tokens") or [])}


def latency_table(sweep_dir: Path, repeat: int = 1) -> dict:
    """Wall-clock time per saved run, per model_key (agent runs) and per judge model (judge runs).

    Cost and latency analysis for RQ3 (Adhi, TEAM_PLAN). Under D8 every roster model costs $0, so
    D9 (e) (as corrected on #48, 2026-11-19) makes G1d's tie-break **time per case = the sum of
    `latency_s` over all N saved repeat-1 agent runs, whatever their status, divided by N**. A missing
    repeat-1 run is neither 0 nor dropped: the time is "not computable" until that run is rerun (the
    Gate 1 report treats such a sweep as not valid). D9 (f) uses time per accepted diagnosis for RQ3. The Gate 1
    report computes the official figure; this is the cross-check D9 names. N is the sweep's case
    count from manifest.json (`n_cases`). Next to it, as suggested on #48, it shows the cases with no
    saved run and the saved runs that did not submit, so a model that is "fast" because it fails is
    visible. Times are comparable across models only on the same machine, one model at a time, under
    the same load (D9 condition).
    """
    import statistics

    def stats(times: list[float]) -> dict:
        return {"runs": len(times), "total_s": round(sum(times), 3),
                "mean_s": round(statistics.fmean(times), 3) if times else None,
                "median_s": round(statistics.median(times), 3) if times else None,
                "max_s": round(max(times), 3) if times else None}

    agent: dict[str, dict] = {}
    for p in sorted(sweep_dir.glob("*/*.json")):
        if p.parent.name == "judge":
            continue
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("record_type") != "agent_run" or rec.get("repeat", 1) != repeat:
            continue
        a = agent.setdefault(rec["model_key"], {"times": [], "status_counts": {}, "submitted_times": []})
        a["times"].append(float(rec.get("latency_s") or 0.0))
        a["status_counts"][rec["status"]] = a["status_counts"].get(rec["status"], 0) + 1
        if rec["status"] == "submitted":
            a["submitted_times"].append(float(rec.get("latency_s") or 0.0))
    judge: dict[str, list[float]] = {}
    for p in sorted((sweep_dir / "judge").glob("*/*.json")):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("record_type") == "judge_run":
            judge.setdefault(rec["judge_model_key"], []).append(float(rec.get("latency_s") or 0.0))
    manifest = sweep_dir / "manifest.json"
    n_cases = None
    if manifest.is_file():
        n_cases = json.loads(manifest.read_text(encoding="utf-8")).get("n_cases")
    out = {"sweep_dir": str(sweep_dir), "repeat": repeat, "n_cases": n_cases, "agent": {}, "judge": {}}
    for k, a in sorted(agent.items()):
        out["agent"][k] = stats(a["times"]) | {
            "status_counts": a["status_counts"],
            # time per submitted diagnosis = all saved runs' time / number submitted (time spent on
            # runs that did not submit still counts, as cost would)
            "seconds_per_submitted": round(sum(a["times"]) / len(a["submitted_times"]), 3)
            if a["submitted_times"] else None,
            # D9 (e), corrected on #48: total / N over all N saved repeat-1 runs; None ("not computable")
            # while any case has no saved run, never 0 for it. The counts stay beside it.
            "d9_seconds_per_case": (round(sum(a["times"]) / n_cases, 3)
                                    if n_cases and len(a["times"]) == n_cases else None),
            "cases_without_saved_run": (n_cases - len(a["times"])) if n_cases else None,
            "saved_runs_not_submitted": len(a["times"]) - len(a["submitted_times"])}
    for k, t in sorted(judge.items()):
        out["judge"][k] = stats(t)
    out["note"] = ("Wall-clock seconds from saved run records (latency_s). d9_seconds_per_case is D9 (e)'s "
                   "G1d tie-break (total over all N saved repeat-1 runs / N); it is None, not computable, while "
                   "cases_without_saved_run > 0, until those runs are rerun. The Gate 1 report's figure is the "
                   "official one. Comparable across models only on the same machine, one model at a time, under "
                   "the same load (D9).")
    return out


def load_diagnoses(sweep_dir: Path, model_key: str | None = None) -> list[dict]:
    """Stored first-pass diagnoses (task 2.6: every arm verifies the same ones)."""
    out = []
    for p in sorted(sweep_dir.glob("*/*.json")):
        if p.parent.name == "judge":
            continue
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("record_type") == "agent_run" and rec.get("diagnosis") and \
                (model_key is None or rec["model_key"] == model_key):
            out.append(rec["diagnosis"])
    return out


def run_judges(*, sweep_dir: Path, judge_keys: list[str], max_cost_usd: float,
               allow_unfrozen: bool = False, backend_factory=_default_backend,
               session_factory=None, log: Callable[[str], None] = print, held_out: bool = False) -> dict:
    """held_out=True: judge a held-out sweep (one started with held_out=True), after the same M2
    freeze check, which must name the same freeze record the sweep ran under."""
    from .judge import run_judge
    manifest = json.loads((sweep_dir / "manifest.json").read_text(encoding="utf-8"))         if (sweep_dir / "manifest.json").exists() else {}
    if bool(manifest.get("held_out")) != held_out:
        raise GuardError(f"{sweep_dir} is {'a' if manifest.get('held_out') else 'not a'} held-out sweep; "
                         f"judge it {'with' if manifest.get('held_out') else 'without'} --held-out.")
    ticket = None
    if held_out:
        # The freeze check comes before any held-out diagnosis is read (Rohit, #127); then the diagnoses' cases
        # must all be covered by the pass.
        try:
            ticket = open_held_out()
        except SplitGuardError as e:
            raise GuardError(str(e)) from e
        if ticket.freeze_record_sha256 != manifest["held_out"].get("freeze_record_sha256"):
            raise GuardError("the M2 freeze record differs from the one the held-out sweep ran under; refusing.")
    diags = load_diagnoses(sweep_dir)
    if held_out:
        try:
            assert_cases_allowed([d["case_id"] for d in diags], ticket)
        except SplitGuardError as e:
            raise GuardError(str(e)) from e
        _claim_held_out_judge(sweep_dir, judge_keys)
    specs = check_guards([d["case_id"] for d in diags], judge_keys, allow_unfrozen,
                         n_runs=len(diags) * len(judge_keys), held_out=ticket)
    cost_log = CostLog(sweep_dir / "judge" / "cost_log.jsonl")
    n_abandoned = abandon_interrupted(sweep_dir / "judge", cost_log,
                                      _saved_run_ids(p for p in (sweep_dir / "judge").iterdir() if p.is_dir())
                                      if (sweep_dir / "judge").is_dir() else set(), log)
    spent, counts, stopped = cost_log.total(), {}, None
    for spec in specs:
        for d in diags:
            # Keyed by the judged run's ID, so repeats and roster keys sharing a model are all judged.
            path = sweep_dir / "judge" / spec.key / f"{d['produced_by']['run_id']}.json"
            if path.exists():
                continue
            if budget_reached(spent, max_cost_usd):
                stopped = f"budget reached: ${spent:.4f} >= ${max_cost_usd:.4f}"
                break
            rid = new_run_id(f"judge-{spec.key}")
            kw = {"session_factory": session_factory} if session_factory else {}
            rec = run_judge(d, backend=backend_factory(rid), spec=spec, run_id=rid, cost_log=cost_log,
                            max_cost_usd=round(max_cost_usd - spent, 6), held_out=ticket, **kw)
            spent = round(spent + (rec["cost_usd"] or 0), 6)
            if rec["status"] == "cost_limit":
                stopped = f"budget reached during judge run: ${spent:.4f} >= ${max_cost_usd:.4f}"
                break
            save_record(rec, path)
            counts[rec["status"]] = counts.get(rec["status"], 0) + 1
            log(f"judge {spec.key} on {d['produced_by']['run_id']}: {rec['status']}  total ${spent:.4f}")
        if stopped:
            break
    if stopped:
        log(f"STOPPED: {stopped}")
    return {"status_counts": counts, "spent_usd": spent, "stopped": stopped, "abandoned_now": n_abandoned}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m opspilot.agent")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sweep", help="Task 1.4: run agents on dev cases")
    s.add_argument("--models", nargs="+", required=True, help=f"roster keys: {sorted(config.MODELS)}")
    s.add_argument("--cases", default=str(DEFAULT_CASES), help="CSV with a case_id column")
    s.add_argument("--case", action="append", default=None,
                   help="run only this dev case ID (repeatable); overrides --cases")
    s.add_argument("--out", default=None, help="output dir (default data/runs/<sweep_id>)")
    s.add_argument("--max-cost-usd", type=float, required=True)
    s.add_argument("--repeats", type=int, default=1)
    s.add_argument("--limit", type=int, default=None, help="only the first N cases (smoke test)")
    s.add_argument("--allow-unfrozen", action="store_true")
    s.add_argument("--held-out", action="store_true",
                   help="task 3.1, after M2 only: every test case, once, after the M2 freeze check")
    s.add_argument("--poison", default=None, metavar="VARIANT",
                   help="task 4.1, with --held-out: the drawn subset on this variant of data/sealed/poison, once")
    s.add_argument("--poison-dir", default=None,
                   help="task 2.7/4.1 dev form: one variant folder of the dev overlay (data/poisoned/dev/<variant>)")

    j = sub.add_parser("judge", help="Task 1.5: run LLM judges on a sweep's diagnoses")
    j.add_argument("--sweep-dir", required=True)
    j.add_argument("--judge-models", nargs="+", required=True)
    j.add_argument("--max-cost-usd", type=float, required=True)
    j.add_argument("--allow-unfrozen", action="store_true")
    j.add_argument("--held-out", action="store_true", help="judge a held-out sweep (after M2 only)")

    c = sub.add_parser("costs", help="Cost totals (rule 7.3)")
    c.add_argument("--log", default=None, help="cost_log.jsonl (default: all under data/runs)")

    g = sub.add_parser("guard-test", help="One run that should trip a guard (small num_ctx or a wrong digest)")
    g.add_argument("--model", required=True)
    g.add_argument("--case", required=True)
    g.add_argument("--num-ctx", type=int, default=None, help="in-memory override, e.g. 8192")
    g.add_argument("--wrong-digest", action="store_true", help="pretend the roster pins another digest")

    lt = sub.add_parser("latency", help="Wall-clock time per run and per model (RQ3 analysis; D8)")
    lt.add_argument("--sweep-dir", required=True)
    lt.add_argument("--repeat", type=int, default=1)

    a = ap.parse_args(argv)
    try:
        if a.cmd == "sweep" and a.held_out:
            if a.case or a.limit is not None or a.cases != str(DEFAULT_CASES):
                raise GuardError("--held-out runs every test case: --case, --cases and --limit are not allowed.")
            out = Path(a.out) if a.out else (config.RUNS_DIR / new_run_id("heldout-poison") / a.poison
                                             if a.poison else config.RUNS_DIR / new_run_id("heldout"))
            print(json.dumps(run_sweep(case_ids=None, model_keys=a.models, out_dir=out,
                                       max_cost_usd=a.max_cost_usd, allow_unfrozen=a.allow_unfrozen,
                                       repeats=a.repeats, held_out=True, poison=a.poison,
                                       poison_dir=a.poison_dir), indent=2))
        elif a.cmd == "sweep":
            cases = a.case if a.case else read_case_ids(a.cases)
            if a.limit is not None:
                if a.limit < 1:
                    raise GuardError("--limit must be at least 1")
                cases = cases[: a.limit]
            out = Path(a.out) if a.out else (config.RUNS_DIR / new_run_id("sweep-poison") / Path(a.poison_dir).name
                                             if a.poison_dir else config.RUNS_DIR / new_run_id("sweep"))
            print(json.dumps(run_sweep(case_ids=cases, model_keys=a.models, out_dir=out,
                                       max_cost_usd=a.max_cost_usd, allow_unfrozen=a.allow_unfrozen,
                                       repeats=a.repeats, poison=a.poison, poison_dir=a.poison_dir), indent=2))
        elif a.cmd == "judge":
            print(json.dumps(run_judges(sweep_dir=Path(a.sweep_dir), judge_keys=a.judge_models,
                                        max_cost_usd=a.max_cost_usd, allow_unfrozen=a.allow_unfrozen,
                                        held_out=a.held_out), indent=2))
        elif a.cmd == "guard-test":
            print(json.dumps(guard_test(a.model, a.case, num_ctx=a.num_ctx, wrong_digest=a.wrong_digest), indent=2))
        elif a.cmd == "latency":
            print(json.dumps(latency_table(Path(a.sweep_dir), repeat=a.repeat), indent=2))
        elif a.cmd == "costs":
            logs = [Path(a.log)] if a.log else sorted(config.RUNS_DIR.rglob("cost_log.jsonl"))
            print(json.dumps({str(p): CostLog(p).summary() for p in logs}, indent=2))
    except GuardError as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2
    return 0
