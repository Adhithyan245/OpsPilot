"""HTTP layer over `service.Verifier`, on the standard library only (`http.server`), so the extension adds no
dependency to install. Endpoints: POST /v1/verify, GET /v1/health, GET /v1/schemas/diagnosis.

Errors keep their status and return only a message (and, for 422, the validation errors). Anything unexpected is a
plain 500 whose details stay in the server log, as sweep_verdicts keeps them out of its records. Requests are served
one at a time (`HTTPServer`, not threaded), which also keeps the single DuckDB connection safe."""
from __future__ import annotations

import json
import logging
import tomllib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import API_VERSION
from .service import Verifier, VerifyError

SETTINGS_FILE = Path(__file__).resolve().parents[1] / "settings.toml"
DEMO_PAGE = Path(__file__).resolve().parent / "demo.html"
DEMO_STATIC = Path(__file__).resolve().parent / "demo_static"     # the demo page's own CSS and JavaScript
STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".svg": "image/svg+xml"}
REPO = Path(__file__).resolve().parents[3]
# The demo's ready-made diagnoses (dev cases only). The first three are the verifier's own fixtures for re2-tt-004
# (tests/fixtures/verifier/). The fourth was assembled by the demo's rule-based builder (workspace.build) for dev case
# re2-tt-019, the same fault as re2-tt-004's supported diagnosis on another Train Ticket run, where check 3 can time the
# onset; it needs the full store (docs/data/DATA_SETUP.md). The verifier decides every verdict live; none is stored here.
FIXTURE_DIR = REPO / "tests" / "fixtures" / "verifier"
DEMO_FIXTURE_DIR = Path(__file__).resolve().parent / "demo_fixtures"
DEMO_FIXTURES = (
    ("correct", "A supported diagnosis", "Right service, but check 3 can't time the onset on this case",
     "re2-tt-004", FIXTURE_DIR / "re2-tt-004.correct.json"),
    ("wrong_service", "The wrong root cause", "Confident, but blames a service whose data shows nothing",
     "re2-tt-004", FIXTURE_DIR / "re2-tt-004.wrong_service.json"),
    ("nonexistent_evidence", "Made-up evidence", "Cites an evidence ID that doesn't exist",
     "re2-tt-004", FIXTURE_DIR / "re2-tt-004.nonexistent_evidence.json"),
    ("accepted", "Every check can confirm it", "Same fault on another run, where all four checks can decide",
     "re2-tt-019", DEMO_FIXTURE_DIR / "re2-tt-019.accepted.json"),
)


def demo_fixtures() -> list[dict]:
    """The demo page's ready-made choices (dev cases re2-tt-004 and re2-tt-019)."""
    return [{"name": name, "label": label, "hint": hint, "case_id": case_id,
             "diagnosis": json.loads(path.read_text(encoding="utf-8"))}
            for name, label, hint, case_id, path in DEMO_FIXTURES]


def _card_module():
    """extensions/verification_card/card.py, loaded by path (it is a script, not a package)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("verification_card", REPO / "extensions" / "verification_card" / "card.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def card(verifier: Verifier, req: dict) -> dict:
    """The verification card's HTML for one diagnosis, built by extensions/verification_card (the same verify call as
    POST /v1/verify, so the same refusals apply), with the verdict and score for the page's status line."""
    if req.get("variant", "main") != "main" or req.get("attempt", 1) != 1:
        raise VerifyError(422, "the card shows attempt 1 of the main arm only")
    html, out = _card_module().build(req["case_id"], req["diagnosis"], verifier=verifier, with_result=True)
    return {"verdict": out["verdict"], "score": out["score"], "html": html}
log = logging.getLogger("opspilot_api")
VERIFY_FIELDS = {"case_id", "diagnosis", "attempt", "variant", "run_context"}


def load_settings(path: Path = SETTINGS_FILE) -> dict:
    with open(path, "rb") as fh:
        return tomllib.load(fh)["server"]


def handle(verifier: Verifier, method: str, path: str, body: bytes | None, *, max_body_bytes: int,
           max_evidence_ids: int = 50) -> tuple[int, dict]:
    """(status, JSON body) for one request. Framework-free, so the tests call it directly as well as over HTTP."""
    from urllib.parse import parse_qs, urlsplit
    parts = urlsplit(path)
    path, query = parts.path, parse_qs(parts.query)
    try:
        if method == "GET" and path == "/v1/openapi.json":
            return 200, openapi()
        if method == "GET" and path == "/v1/evidence":
            case = (query.get("case_id") or [None])[0]
            ids = [x.strip() for v in query.get("ids", []) for x in v.split(",") if x.strip()]
            return 200, verifier.evidence(case, ids, max_ids=max_evidence_ids)
        if method == "GET" and path == "/v1/demo/fixtures":
            return 200, demo_fixtures()
        if method == "GET" and path == "/v1/demo/results":
            from .results import results
            return 200, results()
        if method == "GET" and path in ("/v1/demo/cases", "/v1/demo/incident", "/v1/demo/service"):
            from . import workspace
            case = (query.get("case_id") or [None])[0]
            if path == "/v1/demo/cases":
                return 200, workspace.cases(verifier)
            if path == "/v1/demo/incident":
                return 200, workspace.incident(verifier, case)
            return 200, workspace.service(verifier, case, (query.get("name") or [None])[0])
        if method == "POST" and path in ("/v1/demo/tool", "/v1/demo/build"):
            if body is not None and len(body) > max_body_bytes:
                return 413, {"error": f"request body over {max_body_bytes} bytes"}
            try:
                req = json.loads(body or b"")
            except (json.JSONDecodeError, UnicodeDecodeError):
                return 422, {"error": "the body is not valid JSON"}
            if not isinstance(req, dict):
                return 422, {"error": "the body must be a JSON object"}
            from . import workspace
            return 200, (workspace.tool if path.endswith("tool") else workspace.build)(verifier, req)
        if method == "GET" and path == "/v1/health":
            return 200, {"api_version": API_VERSION, **verifier.health()}
        if method == "GET" and path == "/v1/schemas/diagnosis":
            return 200, verifier.diagnosis_schema()
        if method == "POST" and path == "/v1/verify":
            if body is not None and len(body) > max_body_bytes:
                return 413, {"error": f"request body over {max_body_bytes} bytes"}
            try:
                req = json.loads(body or b"")
            except (json.JSONDecodeError, UnicodeDecodeError):
                return 422, {"error": "the body is not valid JSON"}
            if not isinstance(req, dict):
                return 422, {"error": "the body must be a JSON object"}
            extra = sorted(set(req) - VERIFY_FIELDS)
            if extra:
                return 422, {"error": f"unknown field(s): {', '.join(extra)}"}
            if "diagnosis" not in req or "case_id" not in req:
                return 422, {"error": "case_id and diagnosis are required"}
            return 200, verifier.verify(req["case_id"], req["diagnosis"], attempt=req.get("attempt", 1),
                                        variant=req.get("variant", "main"), run_context=req.get("run_context"))
        if method == "POST" and path == "/v1/demo/console":
            if body is not None and len(body) > max_body_bytes:
                return 413, {"error": f"request body over {max_body_bytes} bytes"}
            try:
                req = json.loads(body or b"")
            except (json.JSONDecodeError, UnicodeDecodeError):
                return 422, {"error": "the body is not valid JSON"}
            if not isinstance(req, dict) or "diagnosis" not in req or "case_id" not in req:
                return 422, {"error": "case_id and diagnosis are required"}
            from .console import console
            return 200, console(verifier, req["case_id"], req["diagnosis"])
        if method == "POST" and path == "/v1/card":
            if body is not None and len(body) > max_body_bytes:
                return 413, {"error": f"request body over {max_body_bytes} bytes"}
            try:
                req = json.loads(body or b"")
            except (json.JSONDecodeError, UnicodeDecodeError):
                return 422, {"error": "the body is not valid JSON"}
            if not isinstance(req, dict) or "diagnosis" not in req or "case_id" not in req:
                return 422, {"error": "case_id and diagnosis are required"}
            extra = sorted(set(req) - VERIFY_FIELDS)
            if extra:
                return 422, {"error": f"unknown field(s): {', '.join(extra)}"}
            return 200, card(verifier, req)
        return 404, {"error": f"no endpoint {method} {path}"}
    except VerifyError as e:
        out = {"error": e.message}
        if e.errors:
            out["errors"] = e.errors
        return e.status, out
    except Exception:
        log.exception("verification failed")
        return 500, {"error": "verification failed; see the server log"}


def openapi() -> dict:
    """A hand-written OpenAPI 3.1 description of the endpoints (no framework generates it)."""
    obj = {"type": "object"}
    err = {"description": "refused", "content": {"application/json": {"schema": {
        "type": "object", "properties": {"error": {"type": "string"}, "errors": {"type": "array"}}}}}}
    run_context = {"type": "object", "properties": {
        "run_id": {"type": "string"}, "model_id": {"type": "string"},
        "previous_run_id": {"type": ["string", "null"]},
        "cited_but_unseen_evidence_ids": {"type": "array", "items": {"type": "string"}}}}
    verify_body = {"type": "object", "required": ["case_id", "diagnosis"],
                   "properties": {"case_id": {"type": "string"},
                                  "diagnosis": {"$ref": "#/components/schemas/Diagnosis"},
                                  "attempt": {"type": "integer", "minimum": 1, "default": 1},
                                  "variant": {"type": "string", "enum": ["main"], "default": "main"},
                                  "run_context": run_context}}

    def ok(text):
        return {"description": text, "content": {"application/json": {"schema": obj}}}

    return {
        "openapi": "3.1.0",
        "info": {"title": "OpsPilot verification API", "version": API_VERSION,
                 "description": "Verifies one LLM root-cause diagnosis with OpsPilot's frozen deterministic checks. "
                                "Dev cases only; no model calls. An extension, not part of the measured study."},
        "servers": [{"url": "http://127.0.0.1:8765"}],
        "paths": {
            "/v1/verify": {"post": {
                "summary": "Verify one diagnosis",
                "requestBody": {"required": True, "content": {"application/json": {"schema": verify_body}}},
                "responses": {"200": ok("the verdict, per-check results, router feedback, the full verdict record, "
                                        "versions and the freeze match"),
                              **{c: err for c in ("403", "404", "409", "411", "413", "422", "500")}}}},
            "/v1/evidence": {"get": {
                "summary": "Stored records for evidence IDs of one dev case, untrusted fields masked",
                "parameters": [{"name": "case_id", "in": "query", "required": True, "schema": {"type": "string"}},
                               {"name": "ids", "in": "query", "required": True,
                                "description": "comma-separated evidence IDs of that case",
                                "schema": {"type": "string"}}],
                "responses": {"200": ok("records by evidence ID (null if not found)"),
                              **{c: err for c in ("403", "404", "422", "500")}}}},
            "/v1/health": {"get": {"summary": "Versions, config hash, and whether the M2 freeze record matches",
                                   "responses": {"200": ok("health")}}},
            "/v1/schemas/diagnosis": {"get": {"summary": "The diagnosis schema an agent must produce",
                                              "responses": {"200": ok("JSON Schema")}}},
            "/v1/openapi.json": {"get": {"summary": "This description", "responses": {"200": ok("OpenAPI 3.1")}}}},
        "components": {"schemas": {"Diagnosis": {
            "type": "object", "description": "schemas/diagnosis.v1.json (see /v1/schemas/diagnosis)"}}}}


def make_handler(verifier: Verifier, max_body_bytes: int, max_evidence_ids: int = 50):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"opspilot-api/{API_VERSION}"

        def handle(self):
            # A client that hangs up mid-request (a port probe such as GET /json/version, a closed tab) is not an
            # error: one quiet log line instead of a traceback (Pavani, #148).
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as e:
                log.info("client disconnected (%s)", type(e).__name__)

        def _send(self, status: int, payload: dict) -> None:
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_page(self) -> None:
            data = DEMO_PAGE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                             "frame-src 'self' about:; img-src 'self' data:")
            self.end_headers()
            self.wfile.write(data)

        def _send_static(self, name: str) -> None:
            f = (DEMO_STATIC / name).resolve()
            if f.parent != DEMO_STATIC.resolve() or f.suffix not in STATIC_TYPES or not f.is_file():
                return self._send(404, {"error": "not found"})
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", STATIC_TYPES[f.suffix])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            route = self.path.split("?")[0]
            if route in ("/", "/demo"):
                return self._send_page()
            if route.startswith("/static/"):
                return self._send_static(route[len("/static/"):])
            self._send(*handle(verifier, "GET", self.path, None, max_body_bytes=max_body_bytes,
                               max_evidence_ids=max_evidence_ids))

        def do_POST(self):
            n = self.headers.get("Content-Length")
            if n is None or not n.isdigit():
                return self._send(411, {"error": "Content-Length is required"})
            if int(n) > max_body_bytes:                         # refuse before reading the body
                return self._send(413, {"error": f"request body over {max_body_bytes} bytes"})
            self._send(*handle(verifier, "POST", self.path, self.rfile.read(int(n)), max_body_bytes=max_body_bytes))

        def log_message(self, fmt, *args):                      # no request bodies or paths with data in the log
            log.info("%s %s", self.command, self.path)

    return Handler


def make_server(verifier: Verifier | None = None, *, host: str | None = None, port: int | None = None,
                max_body_bytes: int | None = None) -> HTTPServer:
    s = load_settings()
    from opspilot.agent.config import PROJECT_ROOT
    v = verifier or Verifier(request_log=PROJECT_ROOT / s["request_log"])   # relative to the repo root
    cap = int(max_body_bytes if max_body_bytes is not None else s["max_body_bytes"])
    return HTTPServer((host or s["host"], int(s["port"] if port is None else port)),
                      make_handler(v, cap, int(s["max_evidence_ids"])))
