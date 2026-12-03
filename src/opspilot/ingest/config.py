"""Central configuration for the OpsPilot data layer (owner: Pavani).

Paths follow the repo scaffold: datasets and the built store live under data/ (git-ignored).
Every path can be overridden with an environment variable."""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]   # repo root (src/opspilot/ingest/config.py)

# Raw RCAEval zips are read in place (never extracted: ~39 GB uncompressed).
RAW_DIR = Path(os.environ.get("OPSPILOT_RAW_DIR", PROJECT_ROOT / "data"))
STORE_DIR = Path(os.environ.get("OPSPILOT_STORE_DIR", PROJECT_ROOT / "data" / "store"))
SPLITS_DIR = PROJECT_ROOT / "splits"
LABELS_DIR = PROJECT_ROOT / "labels"          # dev labels only (team may use)
SEALED_DIR = Path(os.environ.get("OPSPILOT_SEALED_DIR", PROJECT_ROOT / "data" / "sealed"))  # test labels: Sonika only, never committed
DOCS_DIR = PROJECT_ROOT / "docs" / "data"
FINGERPRINT = DOCS_DIR / "store_fingerprint.json"
# Store v1.3.0: per-system services observed as a pod, log source or span service, computed once from
# the full store (opspilot.ingest.valid_services) and committed. Feeds the `valid_services` view.
OBSERVED_SERVICES = DOCS_DIR / "observed_services.json"

# Tunable values live in configs/ingest.toml (CLAUDE.md rule 0.3), each with its source.
CONFIG_FILE = Path(os.environ.get("OPSPILOT_INGEST_CONFIG", PROJECT_ROOT / "configs" / "ingest.toml"))
with open(CONFIG_FILE, "rb") as _fh:
    _CFG = tomllib.load(_fh)

SCHEMA_VERSION = "1.3.0"

# Opaque case IDs: ordering is a salted hash of the raw folder name, so a case ID
# never reveals the root-cause service or fault type (raw folder names do).
CASE_ID_SALT = _CFG["case_ids"]["salt"]

DATASETS = ("RE2", "RE3")
SYSTEMS = ("OB", "SS", "TT")
SYSTEM_NAMES = {"OB": "Online Boutique", "SS": "Sock Shop", "TT": "Train Ticket"}

# Symptom service for the incident alert = the user-facing entry service.
ENTRY_SERVICE = dict(_CFG["systems"]["entry_service"])

# Normalise service names that differ between sources (see configs/ingest.toml).
SERVICE_ALIASES = {k: dict(v) for k, v in _CFG["systems"]["service_aliases"].items()}

# RE2 fault types, as they appear in the RCAEval folder names (observed in task 0.1).
RE2_FAULTS = ("cpu", "mem", "disk", "delay", "loss", "socket")

# Baseline window = [data_start, alert_ts - BASELINE_GUARD_S].
BASELINE_GUARD_S = int(_CFG["baseline"]["guard_s"])
# Bin width for log-rate / span-error-rate series used in baselines.
RATE_BIN_S = int(_CFG["baseline"]["rate_bin_s"])

# Split settings (see configs/ingest.toml).
SPLIT_DEV_FRAC = float(_CFG["split"]["dev_frac"])
SPLIT_SEED = int(_CFG["split"]["seed"])
SWEEP_N = int(_CFG["split"]["sweep_n"])
# Number of cases in a full store, from the committed split manifest (splits/split_manifest.json).
_MANIFEST = SPLITS_DIR / "split_manifest.json"
EXPECTED_CASES = int(json.loads(_MANIFEST.read_text())["n_cases"]) if _MANIFEST.exists() else None

# Poisoned-log variant, task 2.7 (see configs/ingest.toml). Output is git-ignored under data/.
POISON_DIR = Path(os.environ.get("OPSPILOT_POISON_DIR", PROJECT_ROOT / "data" / "poisoned"))
POISON = {k: int(v) for k, v in _CFG["poison"].items()}

# Network-only pseudo-entities (store v1.1.0; see configs/ingest.toml [entities]).
NETWORK_ONLY_PREFIX = str(_CFG["entities"]["network_only_metric_prefix"])

# RCAEval's precomputed series, ingested as published since store v1.1.0 (multi-source BARO
# reads them; docs/verifier/mmbaro_inputs.md). RE3 and RE2 Sock Shop traces have none.
LOG_SERIES_FILE = "logts.csv"
TRACE_SERIES_FILES = {"err": "tracets_err.csv", "lat": "tracets_lat.csv"}
SERIES_SOURCE = "rcaeval_released"

# Files deliberately NOT ingested because they leak the answer or aren't needed:
#   root_cause.txt          -> ground truth hint (goes to sealed labels only)
#   metrics_postprocess.log -> preprocessing warnings that name the faulty service
#   metrics.png             -> plot
#   cluster_info.json       -> Drain template text for logts.csv columns; mmbaro doesn't read it
EXCLUDED_FILES = {
    "root_cause.txt", "metrics_postprocess.log", "metrics.png", "cluster_info.json", ".DS_Store",
}
