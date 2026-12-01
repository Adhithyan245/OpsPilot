"""The one place that builds the run table from loaded records (docs/eval/metrics.md §10).

Callers pass the records they loaded; this runs the adapters in order and the checks that need more
than one source, so none of them depends on the caller remembering it:

* the cases must be dev cases, unless `final_test` is true (CLAUDE.md §7.1), checked before anything else;
* every agent and judge record's `store_schema_version` equals the config's `[store] schema_version`
  (one single value, else MixedVersionError);
* the verdict records are validated against the config their own hash names (inside `verdict_rows`), and
  each (arm, variant) group has exactly one verifier version and one config hash; groups may differ (the main
  OpsPilot arm and the full-system variant use different configs), and each group's hash is in
  `RunInputs.verifier_provenance` / `RunTable.verifier_provenance()`;
* when ranker records and verdict records are both given, the ranker records of a variant carry one
  `config_sha256`, equal to the `verifier_config_sha256` of each verdict group of that variant
  (`check_ranker_config_hashes`);
* the primary rows must cover every split case exactly once for each series.

Labels are not read here; correctness is joined afterwards.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from opspilot.verifier.record import CONFIG_PATH as VERIFIER_CONFIG

from . import adapters as ad
from .config import EvalConfig
from .errors import JoinError
from .io import Record, assert_dev_cases
from .table import RunTable


@dataclass(frozen=True)
class RunInputs:
    table: RunTable
    runs: list[ad.AgentRun]
    answers: dict[str, ad.Answer]                      # for scoring; kept apart so the table stays label-free
    judge_costs: dict[tuple[str, str], ad.JudgeCost]   # for cost and latency per arm

    @property
    def verifier_provenance(self) -> dict[tuple[str, str | None], dict[str, str]]:
        """{(arm, variant): {verifier_version, verifier_config_sha256}}: each verifier group's own hash."""
        return self.table.verifier_provenance()


def build_run_table(case_ids: Iterable[str], agent_records: Iterable[Record], config: EvalConfig, *,
                    judge_records: Iterable[Record] | None = None,
                    verdict_records: Iterable[Record] | None = None,
                    ranker_records: Iterable[Record] | None = None,
                    valid_services: Mapping[str, Iterable[str]] | None = None,
                    chance_seed: int | None = None,
                    assume_first_repeat: bool = False,
                    verifier_arms: Iterable[str] = ad.VERIFIER_ARMS,
                    verdict_model_keys: Iterable[str] | None = None,
                    final_test: bool = False,
                    config_archive_dir: Path | None = None,
                    verifier_config: Path = VERIFIER_CONFIG,
                    attempt1_only: bool = False) -> RunInputs:
    """Run table (attempt and repeat rows included) from the records of one input set.

    A source that is None is left out. Ranker records and the chance arm need `valid_services`.
    `verdict_model_keys` limits the verdict-record checks (completeness, chains) to those models'
    diagnoses, for a sweep where only some models were verified; the other models get no verifier rows.
    `attempt1_only` (task 4.1 poisoned folders): see `adapters.verdict_rows`; R3 is skipped.
    """
    cases = list(case_ids)
    assert_dev_cases(cases, final_test=final_test)     # first: nothing is read for a case outside the dev split
    agent_records = list(agent_records)
    if judge_records is not None:
        judge_records = list(judge_records)
    # every agent and judge record was produced on the store version the harness is configured for
    ad.check_store_versions(agent_records + (judge_records or []), config.store_schema_version())
    if (ranker_records is not None or chance_seed is not None) and valid_services is None:
        raise JoinError("valid_services is required for ranker records and for the chance arm.")

    runs = ad.parse_agent_runs(agent_records, assume_first_repeat=assume_first_repeat)
    answers = ad.parse_agent_answers(agent_records)
    rows = ad.agent_alone_rows(runs, cases)

    judge_costs: dict = {}
    if judge_records is not None:
        rows += ad.judge_rows(judge_records, runs, cases)
        judge_costs = ad.parse_judge_costs(judge_records)

    verdict_part = None
    if verdict_records is not None:
        vkeys = None if verdict_model_keys is None else sorted(set(verdict_model_keys))
        vruns = runs if vkeys is None else [r for r in runs if r.model_key in vkeys]
        verdict_part = ad.verdict_rows(verdict_records, vruns, cases, arms=verifier_arms, model_keys=vkeys,
                                       config_archive_dir=config_archive_dir, verifier_config=verifier_config,
                                       attempt1_only=attempt1_only)
        rows += verdict_part

    if ranker_records is not None:
        ranker_records = list(ranker_records)
        rows += ad.ranker_rows(ranker_records, cases, valid_services)
        if verdict_part is not None:                   # always, when both are loaded
            ad.check_ranker_config_hashes(ranker_records, verdict_part)

    if chance_seed is not None:
        rows += ad.chance_rows(cases, valid_services, seed=chance_seed)

    table = RunTable(rows)
    table.check_primary_complete(cases)
    return RunInputs(table, runs, answers, judge_costs)
