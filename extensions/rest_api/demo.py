"""Demo: start the verification API on a free localhost port and verify three dev diagnoses of re2-tt-004.

    python extensions/rest_api/demo.py                  (from the repo root, with the store built)
    python extensions/rest_api/demo.py --url http://127.0.0.1:8765    (against a server you already started)

The three diagnoses are the verifier's fixtures (tests/fixtures/verifier/): one supported by the evidence, one that
names the wrong service, and one that cites an evidence ID that doesn't exist. Dev case, no model call, $0.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "src")]

CASE = "re2-tt-004"
FIXTURES = {"supported diagnosis": "correct", "wrong root-cause service": "wrong_service",
            "cites evidence that doesn't exist": "nonexistent_evidence"}


def call(base: str, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=None, help="a running server; default: start one in this process")
    a = ap.parse_args(argv)
    server = None
    base = a.url
    if base is None:
        from opspilot_api.app import make_server
        server = make_server(host="127.0.0.1", port=0)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        _, h = call(base, "GET", "/v1/health")
        print(f"OpsPilot verification API {h['api_version']} at {base}")
        print(f"  verifier {h['verifier_version']}, checks {', '.join(h['checks'])}, "
              f"config {h['verifier_config_sha256'][:12]}..., "
              f"matches the M2 freeze record: {h['frozen']['matches_m2_record']}\n")
        for label, name in FIXTURES.items():
            diag = json.loads((ROOT / "tests" / "fixtures" / "verifier" / f"{CASE}.{name}.json").read_text("utf-8"))
            status, out = call(base, "POST", "/v1/verify", {
                "case_id": CASE, "diagnosis": diag,
                "run_context": {"run_id": f"demo-{name}", "model_id": "demo", "cited_but_unseen_evidence_ids": []}})
            if status != 200:
                print(f"{label}: HTTP {status}: {out}")
                continue
            checks = ", ".join(f"{c['check_id']} {c['status']}" for c in out["checks"])
            print(f"{label} (blames {diag['root_cause']['service']}):")
            print(f"  verdict {out['verdict'].upper()}  score {out['score']:.2f}  [{checks}]")
            if out["router"]["action"] == "sent_back":
                print("  sent back to the agent with feedback:")
                for line in out["router"]["feedback"].splitlines()[:4]:
                    print(f"    {line}")
            print()
        status, out = call(base, "POST", "/v1/verify", {"case_id": "re2-xx-000", "diagnosis": {}})
        print(f"a case outside the dev split: HTTP {status}: {out['error']}")
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
