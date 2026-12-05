"""One command, end to end on dev cases (task 5.1): store check -> agent -> verifier and retry loop ->
LLM judge -> audit replay. Doc: README "Run end to end".

    python scripts/run_end_to_end.py                      # dev case re2-tt-004, gpt-oss-20b on Ollama
    python scripts/run_end_to_end.py --case re2-ob-068 --case re2-tt-004
    python scripts/run_end_to_end.py --dry-run            # print the commands, run nothing

It only chains the project's own commands, in order, and stops at the first one that fails:

  1. python -m opspilot.ingest verify-store              the evidence store matches its fingerprint
  2. python -m opspilot.agent sweep                       the agent diagnoses each case (attempt 1)
  3. python -m opspilot.router.main_arm                   OpsPilot's checks, verdict and retry loop
  4. python -m opspilot.agent judge                       the LLM-judge baseline on the same diagnoses
  5. python scripts/replay.py                             every verdict rebuilt from its audit log

Every model runs locally through Ollama ($0; --max-cost-usd 0), and the agent's dev-split guard refuses
any test case, so this never touches the held-out set. Outputs go to one new folder,
data/e2e/<stamp>/ (sweep/ and verifier/), so a run never overwrites an earlier one. The statistics
(accepted precision at matched coverage, bootstrap CIs) need many cases: run scripts/main_study.py on a
full dev sweep for those (README, usage example 5).

Exit codes: 0 all steps passed; 1 a step failed (its name and exit code are printed);
2 bad arguments or a missing prerequisite (the store, or Ollama not serving the model).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_CASE = "re2-tt-004"
DEFAULT_MODEL = "gpt-oss-20b"
OLLAMA_TAGS = "http://localhost:11434/api/tags"


class StepFailed(RuntimeError):
    def __init__(self, name: str, code: int):
        super().__init__(f"step '{name}' failed with exit code {code}")
        self.name, self.code = name, code


def plan(cases: list[str], model: str, out: Path, py: str = sys.executable) -> list[tuple[str, list[str]]]:
    """The steps before replay, as (name, argv). Replay is added after step 3, once its logs exist."""
    sweep, verifier = out / "sweep", out / "verifier"
    case_args = [a for c in cases for a in ("--case", c)]
    return [
        ("store", [py, "-m", "opspilot.ingest", "verify-store"]),
        ("agent", [py, "-m", "opspilot.agent", "sweep", "--models", model, *case_args,
                   "--out", str(sweep), "--max-cost-usd", "0"]),
        ("verifier", [py, "-m", "opspilot.router.main_arm", "--sweep-dir", str(sweep),
                      "--model-key", model, *case_args, "--root", str(verifier)]),
        ("judge", [py, "-m", "opspilot.agent", "judge", "--sweep-dir", str(sweep),
                   "--judge-models", model, "--max-cost-usd", "0"]),
    ]


def replay_steps(verifier: Path, py: str = sys.executable) -> list[tuple[str, list[str]]]:
    """One replay per audit log the driver wrote (<verifier>/main_arm/<run>/audit/**.jsonl)."""
    steps = []
    for run in sorted((verifier / "main_arm").glob("*/")):
        for log in sorted((run / "audit").rglob("*.jsonl")):
            steps.append((f"replay {log.relative_to(run / 'audit')}",
                          [py, str(REPO / "scripts" / "replay.py"), "--audit", str(log), "--root", str(run)]))
    return steps


def ollama_serves(model_id: str, url: str = OLLAMA_TAGS) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            names = {m.get("name") for m in json.load(r).get("models", [])}
    except (OSError, ValueError):
        return False
    return model_id in names or f"{model_id}:latest" in names


def store_dir() -> Path:
    """The evidence store the ingest code uses: data/store, or OPSPILOT_STORE_DIR (ingest/config.py)."""
    from opspilot.ingest import config
    return Path(config.STORE_DIR)


def model_id_of(key: str) -> str:
    from opspilot.agent import config
    return config.MODELS[key].model_id


def run(steps, runner=subprocess.run) -> None:
    for name, argv in steps:
        print(f"\n== {name}: {' '.join(argv)}", flush=True)
        code = runner(argv, cwd=REPO).returncode
        if code != 0:
            raise StepFailed(name, code)


def summarize(verifier: Path) -> list[str]:
    lines = []
    for run_dir in sorted((verifier / "main_arm").glob("*/")):
        for rec in sorted((run_dir / "records").rglob("*.json")):
            try:
                r = json.loads(rec.read_text())
            except (OSError, ValueError):
                continue
            if r.get("arm") == "opspilot" and (r.get("router") or {}).get("action") == "final":
                att = (r.get("diagnosis") or {}).get("attempt", "?")
                lines.append(f"{r.get('case_id')}: {r.get('verdict')} (score {r.get('score')}, attempt {att})")
    return lines


def main(argv: list[str] | None = None, runner=subprocess.run, serves=ollama_serves) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--case", action="append", dest="cases", help=f"a dev case ID (repeat; default {DEFAULT_CASE})")
    ap.add_argument("--model", default=DEFAULT_MODEL, help=f"agent and judge roster key (default {DEFAULT_MODEL})")
    ap.add_argument("--out", help="output folder (default data/e2e/<UTC stamp>); must not exist")
    ap.add_argument("--dry-run", action="store_true", help="print the commands and run nothing")
    a = ap.parse_args(argv)
    cases = a.cases or [DEFAULT_CASE]
    out = Path(a.out) if a.out else REPO / "data" / "e2e" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    steps = plan(cases, a.model, out)
    if a.dry_run:
        for name, cmd in steps:
            print(f"{name}: {' '.join(cmd)}")
        print(f"replay: python scripts/replay.py --audit <each audit log under {out / 'verifier' / 'main_arm'}>")
        return 0
    if out.exists():
        print(f"REFUSED: {out} already exists (outputs are write-once; pick a new --out)", file=sys.stderr)
        return 2
    store = store_dir()
    if not store.exists():
        print(f"REFUSED: no evidence store at {store}; build it first (README, 'Data and evidence store'), "
              "or set OPSPILOT_STORE_DIR", file=sys.stderr)
        return 2
    try:
        mid = model_id_of(a.model)
    except KeyError:
        print(f"REFUSED: {a.model!r} is not in the model roster (configs/agent.toml)", file=sys.stderr)
        return 2
    if not serves(mid):
        print(f"REFUSED: Ollama is not serving {mid}; start it and run `ollama pull {mid}`", file=sys.stderr)
        return 2
    out.mkdir(parents=True)
    try:
        run(steps, runner)
        run(replay_steps(out / "verifier"), runner)
    except StepFailed as e:
        print(f"\nFAILED: {e}. Outputs so far are in {out}", file=sys.stderr)
        return 1
    print(f"\nAll steps passed. Outputs: {out}")
    for line in summarize(out / "verifier"):
        print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
