"""Valid services per case, derived from the evidence store (docs/eval/metrics.md §2, D-7).

`valid_services(case) = {service in the store's valid_services view for the case}
- valid_services.exclude[dataset]` (configs/eval.toml).
The view (store v1.3.0, Pavani's PR #20) is `cases.services` restricted to entities observed as a pod, log source
or span service in the case's system (docs/data/observed_services.json), so no hard-coded entity list is needed.
The `cases` table is still read, for `schema_version`, `dataset` and the "case missing from the store" check.
The only names removed here are the ones the config lists (D-7: `loadgenerator` in RE2). A case with no row in
the view stops the harness: an empty view (a missing observed_services.json) must never pass as "no services". Nothing here reads a label, except `assert_labels_valid`, which takes
labels as an argument and is called only after the run table is built.
"""
from __future__ import annotations

from typing import Iterable, Mapping

from .config import EvalConfig
from .errors import JoinError, RecordError, StoreVersionError
from .io import Label, assert_dev_cases


def derive_valid_services(case_services: Iterable[str], exclude: Iterable[str]) -> frozenset[str]:
    return frozenset(case_services) - frozenset(exclude)


def valid_services_by_case(case_ids: Iterable[str], *, config: EvalConfig, con=None,
                           final_test: bool = False) -> dict[str, frozenset[str]]:
    """Valid services for each case in `case_ids`, read from the store.

    Only the listed cases are queried, and outside the final test every one must be a dev case.
    `con` is an open DuckDB connection from `opspilot.ingest.store.connect()`; if omitted, the
    default store is opened and closed here.
    """
    ids = list(case_ids)
    if len(set(ids)) != len(ids):
        raise RecordError("duplicate case_id in the list of cases to read from the store.")
    assert_dev_cases(ids, final_test=final_test)
    want_version = config.store_schema_version()

    own = con is None
    if own:
        from opspilot.ingest.store import connect   # imported here: only needed with the default store
        con = connect()
    try:
        rows = con.execute("SELECT case_id, dataset, schema_version FROM cases "
                           "WHERE list_contains(?, case_id)", [ids]).fetchall()
        view_rows = con.execute("SELECT case_id, service FROM valid_services "
                                "WHERE list_contains(?, case_id)", [ids]).fetchall()
        groups = con.execute("SELECT DISTINCT case_id, entity FROM metrics "
                             "WHERE entity_type = 'network_group' AND list_contains(?, case_id)",
                             [ids]).fetchall()
    finally:
        if own:
            con.close()

    seen: dict[str, tuple] = {}
    for r in rows:
        if r[0] in seen:
            raise StoreVersionError(f"store lists case {r[0]!r} more than once in `cases`.")
        seen[r[0]] = r
    absent = [c for c in ids if c not in seen]
    if absent:
        raise JoinError(f"{len(absent)} split case(s) are not in the store (e.g. {absent[:3]}).")

    in_view: dict[str, set[str]] = {}
    for c, service in view_rows:
        in_view.setdefault(c, set()).add(service)
    unserved = [c for c in ids if not in_view.get(c)]
    if unserved:
        raise StoreVersionError(f"{len(unserved)} case(s) have no row in the store's `valid_services` view "
                                f"(e.g. {unserved[:3]}); is docs/data/observed_services.json missing or stale? "
                                "Refusing to treat an empty view as 'no valid services'.")

    out: dict[str, frozenset[str]] = {}
    for c in ids:
        _, dataset, version = seen[c]
        if version != want_version:
            raise StoreVersionError(f"case {c!r} has store schema_version {version!r}; the harness needs "
                                    f"{want_version!r} (configs/eval.toml [store]).")
        if not isinstance(dataset, str):
            raise StoreVersionError(f"case {c!r} has no usable dataset in the store.")
        out[c] = derive_valid_services(in_view[c], config.valid_services_exclusions(dataset))

    for c, entity in groups:   # a network_group entity must never be listed as a service
        if entity in out[c]:
            raise StoreVersionError(f"case {c!r}: entity {entity!r} is a network_group in `metrics` but is "
                                    "in the derived valid services; the store breaks its v1.1.0 rule.")
    return out


def assert_labels_valid(labels: Mapping[str, Label], valid: Mapping[str, frozenset[str]]) -> None:
    """Every label's root-cause service must be a valid service of its case, or the harness stops
    (so the exclusion can never remove a correct answer)."""
    bad = [(c, labels[c].root_cause_service) for c in sorted(valid)
           if c in labels and labels[c].root_cause_service not in valid[c]]
    if bad:
        raise JoinError(f"{len(bad)} label(s) name a service outside the case's valid services "
                        f"(e.g. {bad[:3]}).")
