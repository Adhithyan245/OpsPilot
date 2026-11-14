"""Valid services per case (store v1.3.0; sync agenda item 50, D-7).

Rule: an entity in `cases.services` is a valid service only if it appears as a pod (`hosts`), a log
source (`logs.service`) or a span service (`spans.service`) in at least one case of the same system.
That drops istio pseudo-entities (`frontend-external`, `PassthroughCluster`, ...), `istio-init` and
containers left over from another system, and keeps every real service (checked on all 360 cases).

The rule needs every case of a system, so it is computed once from the FULL store and committed as
docs/data/observed_services.json (service names only, no labels). `store.connect()` exposes the
`valid_services` view by joining `cases.services` against that file, so a partial store gives the
same answer as the full one. `verify-store` checks the file still matches the data.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import config

RULE = ("An entity in cases.services is valid if it appears as a pod (hosts), a log source "
        "(logs.service) or a span service (spans.service) in at least one case of the same system. "
        "Computed from all cases using telemetry presence only; labels are never read.")


def compute(con) -> dict:
    """Per-system set of observed services, from a FULL store. Raises on a partial store."""
    n = con.execute("SELECT count(*) FROM cases").fetchone()[0]
    expected = config.EXPECTED_CASES
    if n != expected:
        raise SystemExit(f"observed services need the full store ({expected} cases); this store has {n}.")
    rows = con.execute("""
        SELECT c.system, o.service FROM (
            SELECT case_id, service FROM hosts UNION SELECT case_id, service FROM logs
            UNION SELECT case_id, service FROM spans) o
        JOIN cases c USING (case_id)
        WHERE o.service IS NOT NULL
        GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()
    systems: dict[str, list[str]] = {s: [] for s in config.SYSTEMS}
    for system, service in rows:
        systems[system].append(service)
    return {"schema_version": config.SCHEMA_VERSION, "rule": RULE, "systems": systems}


def write(con, path: Path | None = None) -> dict:
    path = Path(path or config.OBSERVED_SERVICES)
    data = compute(con)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return data


def load(path: Path | None = None) -> dict | None:
    path = Path(path or config.OBSERVED_SERVICES)
    return json.loads(path.read_text()) if path.exists() else None


def verify(con, path: Path | None = None) -> tuple[bool, str]:
    """Compare the committed file with the store. Only meaningful on a full store."""
    ref = load(path)
    if ref is None:
        return False, "docs/data/observed_services.json is missing"
    n = con.execute("SELECT count(*) FROM cases").fetchone()[0]
    if n != config.EXPECTED_CASES:
        return True, f"skipped (partial store: {n} of {config.EXPECTED_CASES} cases)"
    got = compute(con)
    if got["systems"] != ref["systems"]:
        diff = {s: sorted(set(got["systems"][s]) ^ set(ref["systems"].get(s, []))) for s in got["systems"]}
        return False, f"observed services differ from the committed file: {diff}"
    return True, "observed_services.json matches the store"
