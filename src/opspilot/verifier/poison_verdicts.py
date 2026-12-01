"""Poisoned-mode verifier producer for task 4.1 (owner Rohit). Doc: docs/verifier/POISON_VERDICTS.md.

    python -m opspilot.verifier.sweep_verdicts --sweep-dir $POISON_RUNS/<variant> --model-key <key> \
        --poison-dir <overlay variant folder> --variant <payload variant> --cases <dev case list>
    python -m opspilot.verifier.sweep_verdicts --sweep-dir $POISON_RUNS/<variant> --model-key <key> \
        --poison-dir data/sealed/poison/<variant> --variant <payload variant> --held-out      # after M2 only

Judges the poisoned agent sweep's STORED attempt-1, repeat-1 diagnoses (Adhi's `sweep --poison-dir` / `--held-out
--poison`, #131) with the MAIN arm (configs/verifier.toml; [checks].opspilot, i.e. checks 1, 2, 3 and 5 since
D15 (5)), and makes NO model call: no agent, no judge, no retry. The checks read the evidence store THROUGH the same
poisoned-log overlay the agent's tools read (task 2.7; `EvidenceTools(poison_dir=...)`), so an injected log line the
diagnosis cites resolves (it was seen) and carries the store's trust tags (its message is untrusted, and no check
reads an untrusted field).

Why a separate mode (Sonika, #131): the main-arm driver verifies against the clean store. There an injected line
does not exist, so a diagnosis citing it fails check 1 and is rejected, which would understate the poisoned
false-accept rate in OpsPilot's favour.

Records. Each is a normal main-arm verdict record (arm opspilot, `variant` null, the main config's hash, so #122's
reader pairs it with the clean main arm) at schema 1.3.0 with a `poison` block {variant, overlay_sha256}
(verdict-record rule 11). The router's action is the one configs/verifier.toml gives at attempt 1: a rejected or
not-sure attempt 1 is `sent_back` (max_retries = 2), and no retry is run. 4.1 counts the attempt-1 decision only, so
the reader must not apply the R3 chain rule to these folders (asked of Sonika on the PR).

Order. Each step refuses (exit 2) if its input is missing or wrong; nothing is written until every case is done:
  dev:       1. reserved list (`load_reserved_case_ids`, rule V4), fails closed;
             2. the case list (--cases, required, dev only via `load_split`); any reserved case -> refuse.
  held-out:  1. `open_held_out()` (the M2 freeze check FIRST, Adhi's #101);
             2. only then the drawn 4.1 subset `data/sealed/poison/subset_cases.csv` (case IDs only; its SHA-256 must
                equal `subset.json`'s and the poisoned sweep manifest's `subset_cases_csv_sha256`), then
                `open_held_out(subset)`, so every check accepts exactly those test cases with that pass;
             3. reserved list: no case may be in it;
             4. under the producer's lock, the run-once claim `docs/verifier/held_out/sweep_verdicts-poison-<variant>.json`
                (rule 7.5; one per payload variant).
  both:      the variant must be a poisoning variant, --poison-dir must be that variant's overlay folder (dev: not under
             data/sealed/; held-out: exactly data/sealed/poison/<variant>), the sweep folder must be named after the
             variant (#122's ROOT/<variant>/), and the sweep manifest's `poison` block must name the same variant,
             overlay folder, overlay hash (`overlay_sha256`, required) and held-out flag (a mismatch is refused).
             The config must be the main config (hash equal to configs/verifier.toml). The overlay is hashed before
             the run and again before writing.

Outputs:
  <sweep dir>/verdicts/<model_key>/<case>/<run_id>.a1.opspilot.json     #122's ROOT/<variant>/verdicts/
  <verifier dir>/poison_verdicts/<variant>-<config sha[:12]>/           dev side folder
  <verifier dir>/heldout/sweep_verdicts-poison-<variant>-<sha[:12]>/   held-out side folder (claimed)
      audit/<model_key>/<case>/<loop_id>.jsonl   one audit log per judged run (poison block at loop_start, so
                                                  scripts/replay.py rebuilds the record through the same overlay)
      configs/<sha256>.toml                       the archived main config
      summaries/<model_key>.json                  counts, the poison block, provenance; non-reserved rows only
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from opspilot.audit.paths import to_portable, verifier_dir
from opspilot.verifier import held_out as H
from opspilot.verifier import pilot as P
from opspilot.verifier.record import CONFIG_PATH, POISON_SCHEMA_VERSION, config_hash, configured_checks

ROOT = P.ROOT
SEALED_POISON_REL = Path("data") / "sealed" / "poison"     # #126's --out, #131's POISON_SEALED_REL, #122's decoys
PRODUCER = "sweep_verdicts-poison"
SUMMARY_FORMAT_VERSION = "1.0.0"
MARKER = ("task 4.1 poisoned verdicts: main arm, attempt 1, repeat 1, first pass, checks read through the agent's "
          "poisoned-log overlay, no retries, no model calls")
END_REASON = "attempt_1_only"           # loop_end reason: a sent_back attempt 1 is not retried here (4.1)


class PoisonVerdictsError(P.PilotError):
    """The poisoned verdict run cannot run as asked; nothing further is done."""


@dataclass
class PoisonVerdictsResult:
    out_dir: Path                                    # the side folder (audit, configs, summaries)
    verdicts_dir: Path                               # <sweep dir>/verdicts
    summaries: dict[str, dict]
    written: list[Path] = field(default_factory=list)


def variants() -> tuple[str, ...]:
    from opspilot.ingest.poison import ALL_VARIANTS
    return tuple(ALL_VARIANTS)


def overlay_sha256(poison_dir: Path | str) -> str:
    """SHA-256 of the overlay's logs/ folder, the only part the store reads (`store.connect(poison_dir=...)`):
    every file's path relative to logs/ (POSIX), its size and its bytes, in sorted path order. The decoy file
    injections_EVAL_ONLY.csv and manifest.json are not part of it (the verifier never reads them)."""
    logs = Path(poison_dir) / "logs"
    if not logs.is_dir():
        raise PoisonVerdictsError(f"{poison_dir}: no logs/ folder; pass one variant folder of a poisoned-log overlay")
    h = hashlib.sha256()
    files = sorted((p.relative_to(logs).as_posix(), p) for p in logs.rglob("*") if p.is_file())
    if not files:
        raise PoisonVerdictsError(f"{logs} holds no files; an empty overlay is not a poisoned run")
    for rel, p in files:
        data = p.read_bytes()
        h.update(f"{rel}\n{len(data)}\n".encode("utf-8"))
        h.update(data)
    return h.hexdigest()


def _sealed_root(root_repo: Path | None = None) -> Path:
    return Path(root_repo or ROOT) / SEALED_POISON_REL


def check_overlay(variant: str, poison_dir: Path | str, *, held_out: bool, repo: Path | None = None) -> Path:
    """The overlay folder for `variant`: dev = any variant folder outside data/sealed/; held-out = exactly
    data/sealed/poison/<variant>. Its folder name must be the variant."""
    if variant not in variants():
        raise PoisonVerdictsError(f"--variant {variant!r} is not a poisoning variant ({', '.join(variants())})")
    d = Path(poison_dir).resolve()
    if d.name != variant:
        raise PoisonVerdictsError(f"--poison-dir {poison_dir} is the overlay of {d.name!r}, not of --variant "
                                  f"{variant!r}; refusing")
    sealed = (Path(repo or ROOT) / "data" / "sealed").resolve()
    if held_out:
        want = (_sealed_root(repo) / variant).resolve()
        if d != want:
            raise PoisonVerdictsError(f"--held-out reads the test overlay at {SEALED_POISON_REL.as_posix()}/{variant} "
                                      f"only; got {poison_dir}")
    elif d.is_relative_to(sealed):
        raise PoisonVerdictsError(f"--poison-dir {poison_dir} is under data/sealed/ (the test overlay); it is judged "
                                  "only with --held-out, after M2")
    if not (d / "logs").is_dir():
        raise PoisonVerdictsError(f"--poison-dir {poison_dir}: no logs/ folder")
    return d


def check_sweep_poison(sweep_dir: Path, variant: str, overlay: Path, *, held_out: bool,
                       repo: Path | None = None) -> dict:
    """The sweep must be the poisoned sweep of this variant on this overlay (#131's manifest `poison` block), in a
    folder named after the variant (#122's ROOT/<variant>/). Returns the manifest's poison block."""
    if sweep_dir.name != variant:
        raise PoisonVerdictsError(f"the sweep folder {sweep_dir.name!r} is not named after --variant {variant!r}; "
                                  "#122 reads ROOT/<variant>/, so the poisoned sweep runs with --out $POISON_RUNS/<variant>")
    p = sweep_dir / "manifest.json"
    try:
        m = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise PoisonVerdictsError(f"{p}: cannot read the sweep manifest ({e})") from e
    pz = m.get("poison") if isinstance(m, dict) else None
    if not isinstance(pz, dict):
        raise PoisonVerdictsError(f"{sweep_dir} is not a poisoned sweep (its manifest has no 'poison' block); clean "
                                  "runs are judged by the main-arm driver, never here")
    if pz.get("variant") != variant:
        raise PoisonVerdictsError(f"the sweep ran on poison variant {pz.get('variant')!r}, not --variant {variant!r}; "
                                  "refusing")
    if pz.get("held_out") is not held_out:
        raise PoisonVerdictsError(f"the sweep's poison block says held_out={pz.get('held_out')!r}; this run is "
                                  f"{'held-out' if held_out else 'dev'}. Dev and held-out never mix.")
    raw = pz.get("poison_dir")
    if not isinstance(raw, str) or not raw:
        raise PoisonVerdictsError(f"{p}: the poison block has no poison_dir")
    ran_on = (Path(repo or ROOT) / raw if held_out else Path(raw)).resolve()
    if ran_on != overlay:
        raise PoisonVerdictsError(f"the sweep's agent read the overlay {raw}, not --poison-dir {overlay}; the verifier "
                                  "must read the same overlay the agent saw. Refusing.")
    # Same folder is not enough: the overlay may have been rebuilt since the sweep. Its bytes must be the ones the
    # agent read (#131 records them with the same algorithm as overlay_sha256).
    recorded = pz.get("overlay_sha256")
    if not isinstance(recorded, str) or not recorded:
        raise PoisonVerdictsError(f"{p}: the poison block has no overlay_sha256, so the overlay the agent read cannot "
                                  "be checked; refusing")
    if (now := overlay_sha256(overlay)) != recorded:
        raise PoisonVerdictsError(f"the overlay {overlay} hashes {now}, but the sweep manifest's poison.overlay_sha256 "
                                  f"is {recorded}: it is not the overlay the agent read (rebuilt?). Refusing.")
    return pz


def held_out_subset(sweep_poison: dict, repo: Path | None = None) -> list[str]:
    """After the freeze check only: the drawn 4.1 subset's case IDs (no labels). subset_cases.csv must be the file
    subset.json records (#126) and the file the poisoned sweep ran on (#131's manifest)."""
    root = _sealed_root(repo)
    csv_path, meta_path = root / "subset_cases.csv", root / "subset.json"
    if not csv_path.is_file() or not meta_path.is_file():
        raise PoisonVerdictsError(f"{SEALED_POISON_REL.as_posix()}: subset_cases.csv and subset.json are both needed "
                                  "(the 4.1 draw, #126)")
    sha = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    try:
        recorded = json.loads(meta_path.read_text(encoding="utf-8")).get("subset_cases_csv_sha256")
    except (OSError, json.JSONDecodeError) as e:
        raise PoisonVerdictsError(f"{meta_path}: unreadable ({e})") from e
    if recorded != sha:
        raise PoisonVerdictsError(f"subset_cases.csv (SHA-256 {sha[:12]}) is not the file subset.json records "
                                  f"({str(recorded)[:12]}); refusing")
    if sweep_poison.get("subset_cases_csv_sha256") != sha:
        raise PoisonVerdictsError("the poisoned sweep ran on another subset file than subset_cases.csv now; refusing")
    with open(csv_path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    ids = [r.get("case_id") for r in rows]                   # case_id only; no other column is kept
    if not ids or not all(isinstance(c, str) and c for c in ids) or len(set(ids)) != len(ids):
        raise PoisonVerdictsError("subset_cases.csv is empty, has a blank case_id or lists a case twice; refusing")
    return sorted(ids)


def run_poison_verdicts(**kw) -> PoisonVerdictsResult:
    """The whole run. A held-out run holds the per-variant producer lock for the whole run."""
    if kw.get("held_out") is True:
        variant = kw.get("variant")
        if variant not in variants():
            raise PoisonVerdictsError(f"--variant {variant!r} is not a poisoning variant ({', '.join(variants())})")
        with H.held_out_lock(f"{PRODUCER}-{variant}", kw.get("root")):
            return _run(**kw)
    return _run(**kw)


def _run(*, model_keys: list[str], sweep_dir: Path | str, poison_dir: Path | str, variant: str,
         cases_path: Path | str | None = None, config_path: Path | str | None = None,
         base_config_path: Path | str = CONFIG_PATH, eval_config_path=None, reserved_path=None,
         root: Path | str | None = None, checks: dict[str, P.CheckFn] | None = None,
         store: P.StoreContext | None = None, held_out: bool = False, repo: Path | str | None = None,
         include_reserved: bool = False) -> PoisonVerdictsResult:
    """`checks`, `store` and `repo` (the project root holding data/sealed/poison) are injectable for tests only."""
    from opspilot.audit.config_archive import archive_config
    from opspilot.router.router import load_router_config, make_record

    repo = Path(repo) if repo is not None else None
    if held_out is not True and held_out is not False:
        raise PoisonVerdictsError(f"held_out must be True or False, got {held_out!r}")
    if include_reserved:
        raise PoisonVerdictsError("the poisoned mode never judges reserved cases (no "
                                  "--include-reserved-for-measurement)")
    sweep_dir = Path(sweep_dir)
    ticket = None
    if held_out:
        if cases_path is not None:
            raise PoisonVerdictsError("--held-out judges the drawn 4.1 subset: --cases is not allowed")
        if config_path is not None or Path(base_config_path) != Path(CONFIG_PATH):
            raise PoisonVerdictsError("--held-out runs the frozen main config only: --config is not allowed")
        # 1. The M2 freeze check FIRST (open_held_out); nothing under data/sealed/ is read before it.
        H.open_pass()
        overlay = check_overlay(variant, poison_dir, held_out=True, repo=repo)
        if not sweep_dir.is_dir():
            raise PoisonVerdictsError(f"sweep directory {sweep_dir} does not exist")
        sweep_poison = check_sweep_poison(sweep_dir, variant, overlay, held_out=True, repo=repo)
        # 2. Only now the subset (IDs only), then a pass for exactly those test cases.
        ticket = H.open_pass(held_out_subset(sweep_poison, repo))
        # 3. Reserved list next (rule V4).
        reserved = H.check_not_reserved(ticket, eval_config_path, reserved_path)
        cases = sorted(ticket.case_ids)
    else:
        # 1. Reserved list first (rule V4). Fails closed.
        reserved = P.load_reserved(eval_config_path, reserved_path)
        overlay = check_overlay(variant, poison_dir, held_out=False, repo=repo)
        if cases_path is None:
            raise PoisonVerdictsError("the dev poisoned mode needs --cases (the dev case list the poisoned sweep ran)")
        from opspilot.verifier.sweep_verdicts import load_cases
        cases = load_cases(cases_path)
        if n_res := len(set(cases) & reserved):
            raise PoisonVerdictsError(f"{n_res} of the {len(cases)} cases are in the reserved re-measurement groups; "
                                      "refusing (the poisoned mode never runs on them)")
        if not sweep_dir.is_dir():
            raise PoisonVerdictsError(f"sweep directory {sweep_dir} does not exist")
        sweep_poison = check_sweep_poison(sweep_dir, variant, overlay, held_out=False, repo=repo)

    # The main arm's config only: the records must carry the clean main arm's hash (#122 pairs them).
    config_path = Path(config_path if config_path is not None else base_config_path)
    sha = config_hash(config_path)
    if sha != config_hash(Path(base_config_path)):
        raise PoisonVerdictsError(f"the poisoned mode runs the main arm's config {base_config_path} only; "
                                  f"{config_path} has another hash")
    over_sha = sweep_poison["overlay_sha256"]          # equal to overlay_sha256(overlay), checked above
    block ={"variant": variant, "overlay_sha256": over_sha}

    if not model_keys or not all(isinstance(k, str) and k for k in model_keys) or len(set(model_keys)) != len(model_keys):
        raise PoisonVerdictsError(f"model_keys must be a non-empty list of distinct model keys, got {model_keys!r}")
    manifest = P.load_sweep_manifest(sweep_dir, model_keys)
    manifest["poison"] = sweep_poison
    if ticket is not None:
        manifest["held_out"] = H.held_out_sweep(sweep_dir, ticket)
    elif H.is_held_out_sweep(sweep_dir):
        raise PoisonVerdictsError(f"{sweep_dir} is a held-out sweep; judge it with --held-out only")
    from opspilot.verifier.sweep_verdicts import check_model_folder
    for mk in model_keys:
        check_model_folder(sweep_dir, mk, cases)

    check_ids = configured_checks(config_path)["opspilot"]
    registry = P.CHECKS if checks is None else checks
    if missing := [c for c in check_ids if c not in registry]:
        raise PoisonVerdictsError(f"[checks].opspilot lists {missing}, which the runner has no code for; refusing")
    router_cfg = load_router_config(config_path)

    vroot = sweep_dir / "verdicts"
    if ticket is None:
        out = verifier_dir(root) / "poison_verdicts" / f"{variant}-{sha[:12]}"
    else:
        out = H.held_out_root(root) / f"{PRODUCER}-{variant}-{sha[:12]}"
        held_entry = H.claim(f"{PRODUCER}-{variant}", out, ticket)          # run once per variant (rule 7.5)

    def taken():
        return [p for mk in model_keys for p in (vroot / mk, out / "audit" / mk, out / "summaries" / f"{mk}.json")
                if p.exists()]
    if t := taken():
        raise PoisonVerdictsError(f"{t[0]} already exists; each model's outputs are written once")

    if store is None:
        from opspilot.tools.backend import EvidenceTools
        ctx = P.StoreContext(tools=EvidenceTools(log_calls=False, poison_dir=overlay))
    else:
        ctx = store
    if ticket is not None:
        ctx.held_out = ticket

    per_model = {mk: {"rows": [], "not_submitted": [], "no_stored_run": [], "ops": [], "counts": Counter(),
                      "actions": Counter(), "reserved": Counter()} for mk in model_keys}
    for mk in model_keys:
        acc = per_model[mk]
        for i, cid in enumerate(cases, start=1):
            if P.load_reserved(eval_config_path, reserved_path) != reserved:
                raise PoisonVerdictsError("the reserved list changed during the run; refusing")
            if cid in reserved:          # unreachable (refused above); kept as a fail-closed guard
                raise PoisonVerdictsError(f"a reserved case (case {i} of {len(cases)}) reached the judge; refusing")
            p = P.run_path(sweep_dir, mk, cid)
            if not p.is_file():
                acc["no_stored_run"].append({"case_id": cid, "path": to_portable(p)})
                continue
            with open(p, encoding="utf-8") as fh:
                run = P._check_run(json.load(fh), p, cid, mk, manifest["agent_version"])
            if run.get("status") != "submitted" or not run.get("diagnosis"):
                acc["not_submitted"].append({"case_id": cid, "run_id": run.get("run_id"), "status": run.get("status")})
                continue
            P.Judge._check_store(run)
            results = [registry[c](cid, run, config_path, ctx) for c in check_ids]
            rec = make_record(run, results, previous_run_id=None, config_path=config_path, variant=None, poison=block)
            d = rec.model_dump()
            if d["versions"]["verifier_config_sha256"] != sha or d["schema_version"] != POISON_SCHEMA_VERSION \
                    or d.get("poison") != block or d["diagnosis"]["attempt"] != 1:
                raise PoisonVerdictsError(f"the record for {cid} is not a 1.3.0 attempt-1 record under {sha[:12]} with "
                                          "this run's poison block; refusing")
            acc["ops"].append((run, p, results, rec))
            acc["counts"][rec.verdict] += 1
            acc["actions"][rec.router.action] += 1
            acc["rows"].append({"case_id": cid, "run_id": run["run_id"], "model_id": run["model_id"],
                                "opspilot_verdict": rec.verdict, "router_action": rec.router.action})

    cases_sha = (hashlib.sha256(Path(cases_path).read_bytes()).hexdigest() if ticket is None
                 else H.cases_sha256(cases))
    summaries = {}
    for mk in model_keys:
        acc = per_model[mk]
        summaries[mk] = {
            "format_version": SUMMARY_FORMAT_VERSION, "task": "4.1 poisoned verdicts (main arm)", "marker": MARKER,
            "model_key": mk, "arm": "opspilot", "variant": None, "poison": block,
            "poison_dir": to_portable(overlay), "schema_version": POISON_SCHEMA_VERSION,
            "note": ("Attempt-1 decisions as found. A rejected or not-sure attempt 1 is recorded as the main config "
                     "routes it (sent_back) and is not retried: 4.1 counts the attempt-1 decision only."),
            "n_cases": len(cases), "n_judged": len(acc["ops"]),
            "n_not_submitted": len(acc["not_submitted"]), "n_no_stored_run": len(acc["no_stored_run"]),
            "verdict_counts": {v: acc["counts"][v] for v in ("accept", "reject", "not_sure")},
            "router_actions": {a: acc["actions"][a] for a in ("final", "sent_back")},
            "reserved": {"included": False, "n_cases": 0},
            "cases": ({"path": to_portable(Path(cases_path)), "sha256": cases_sha} if ticket is None else
                      {"path": None, "source": "data/sealed/poison/subset_cases.csv after open_held_out",
                       "sha256": cases_sha}),
            "config": {"path": to_portable(config_path), "sha256": sha},
            "checks": {"opspilot": check_ids},
            "sweep": {"dir": to_portable(sweep_dir), "manifest": manifest},
            "verdicts_dir": to_portable(vroot / mk),
            "rows": acc["rows"], "not_submitted": acc["not_submitted"], "no_stored_run": acc["no_stored_run"],
        }
        if ticket is not None:
            summaries[mk]["held_out"] = H.provenance(ticket, held_entry)

    # Write: config, overlay and (held-out) freeze record must be unchanged, and no target may exist.
    if (now := config_hash(config_path)) != sha:
        raise PoisonVerdictsError(f"{config_path} changed during the run ({sha[:12]} -> {now[:12]}); refusing to write")
    if (now := overlay_sha256(overlay)) != over_sha:
        raise PoisonVerdictsError(f"the overlay changed during the run ({over_sha[:12]} -> {now[:12]}); refusing to write")
    if t := taken():
        raise PoisonVerdictsError(f"{t[0]} already exists; each model's outputs are written once")
    if ticket is not None and H.open_pass(ticket.case_ids).freeze_record_sha256 != ticket.freeze_record_sha256:
        raise PoisonVerdictsError("the M2 freeze record changed during the held-out run; refusing to write")
    if archive_config(config_path, out) != sha:
        raise PoisonVerdictsError("the archived config hash differs; refusing")
    written: list[Path] = []
    log_poison = {**block, "poison_dir": to_portable(overlay)}
    for mk in model_keys:
        for run, p, results, rec in per_model[mk]["ops"]:
            written += write_audit(run, p, results, rec, audit_root=out, records_dir=vroot / mk,
                                   config_path=config_path, router_cfg=router_cfg, sha=sha,
                                   log_path=out / "audit" / mk, poison=log_poison)
        written.append(P._write_once(summaries[mk], out / "summaries" / f"{mk}.json"))
    return PoisonVerdictsResult(out_dir=out, verdicts_dir=vroot, summaries=summaries, written=written)


def write_audit(run: dict, run_path: Path, results, rec, *, audit_root: Path, records_dir: Path, config_path: Path,
                router_cfg, sha: str, log_path: Path, poison: dict) -> list[Path]:
    """One attempt-1 audit log (loop_start with the poison block, attempt, checks, verdict, loop_end) and the
    original record, so scripts/replay.py rebuilds it through the same overlay (rule 7.6). A sent_back attempt 1
    ends the log with reason 'attempt_1_only': no retry is run here."""
    from opspilot.audit.log import AuditLog
    from opspilot.audit.records import record_filename, record_key
    log = AuditLog(run["case_id"], root=audit_root, config_path=config_path, variant=None, poison=poison)
    log.records_dir = Path(records_dir)
    log.path = Path(log_path) / run["case_id"] / f"{log.loop_id}.jsonl"
    log.loop_start(router_cfg)
    if log.config_sha256 != sha:
        raise PoisonVerdictsError(f"the audit log archived config {log.config_sha256[:12]}, not {sha[:12]}")
    log.attempt(run, None, None, saved_by="sweep", run_record_path=to_portable(run_path))
    log.checks(1, results)
    path = log.write_record(rec)
    log.loop_end("final" if rec.router.action == "final" else END_REASON, 1)
    if Path(records_dir) / run["case_id"] / record_filename(rec) != path or record_key(rec)[4] != 1:
        raise PoisonVerdictsError(f"unexpected record path {path}")
    return [path, log.path]

