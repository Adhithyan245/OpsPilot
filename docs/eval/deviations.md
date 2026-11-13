# Deviations from upstream methods and from the plan

Owner: Sonika. Status: **DRAFT.** A deviation is a place where an arm, a metric or an input differs
from what the upstream method (RCAEval, BARO) or the plan would do by default, and the difference could
change a result. Each entry says what differs, why, where it is pinned, and who decided. Nothing here is
a result.

Entry IDs follow the team's existing numbering for the item. D-6 is the ID used in
[docs/verifier/mmbaro_inputs.md](../verifier/mmbaro_inputs.md) §6. It is not the same series as
`D1`–`D3` in [docs/DECISIONS.md](../DECISIONS.md).

## D-6: multi-source BARO trace columns use Pavani's service alias

| Field | Value |
|---|---|
| Arm affected | `baro_multisource` (verifier workstream, Rohit) |
| Decided | 2026-11-10. Rohit proposed it; Pavani confirmed (mmbaro_inputs.md §6, HANDOFF_verifier.md) |
| Upstream behaviour | RCAEval maps a column name to a service as the text before the first `_` (with `-db` removed). For the OB trace columns this gives `frontendservice`, which is not in `cases.services`, so the frontend's trace evidence would be dropped as an unknown service. |
| Deviation | For **trace columns only**, a name in `mmbaro`'s `ranks` is matched on `trace_op_series.column_name` (raw) and mapped to a service through `trace_op_series.service`. That column has Pavani's alias applied: `frontendservice` → `frontend` (RE2-OB). Metric and log columns still use RCAEval's rule. |
| How the alias is applied | A whole-name replacement: the service prefix is replaced only if it equals the alias key exactly (`pandas.Series.replace` with a dict, `src/opspilot/ingest/pipeline.py:175` and `:238`). Not a substring or regex replacement. `column_name` stays raw. |
| Where the alias is configured | `configs/ingest.toml`, `[systems.service_aliases]`, `OB = { frontendservice = "frontend" }` |
| Pinned in `configs/verifier.toml` | **Not pinned yet: implemented in Rohit's PR #11 (open, not merged); mark "pinned" only after #11 merges.** On `dev` today `configs/verifier.toml` has only `[checks]`; the alias lives in `configs/ingest.toml`. Per #11's description, `configs/verifier.toml` gets a copy of `configs/ingest.toml [systems.service_aliases]`, and the code refuses to load it if the copy differs from what ingestion loads (D-6b). The alias table is the top-level `[service_aliases]` in `configs/verifier.toml` (PR #11), not `[baro.service_aliases]`. I read the PR description and diff only; I have not run it. `configs/verifier.toml` belongs to Rohit, so this file does not change it. |
| Related, not part of D-6 | OB trace columns whose service is `health` or `traceservice` are never in `cases.services` (Pavani: 0 of 90 RE2-OB cases; Rohit has not inspected them), so the valid-services filter drops them. The valid-services question after store v1.1.0 is D-7 (open, Sonika). |
| Why it matters to evaluation | Without the alias the frontend's trace evidence would not count towards the multi-source ranking, which could lower AC@k for cases where the frontend is the root cause. With it, the arm departs from RCAEval's published scoring on those columns. Report the arm as "multi-source BARO with D-6", never as unmodified RCAEval. |
| Verified | Rohit confirmed on store v1.1.0: `frontend` is in `cases.services` for all 90 RE2-OB and all 30 RE3-OB cases, and the alias is a whole-name replacement that can never produce `front` (`front` is a Sock Shop `network_group` entity, not a service). Reported by Rohit; I have not re-run the check on the store myself. |
| Status | Verified as above. `mmbaro` itself has not been executed on any case (mmbaro_inputs.md §7). |

## D-7: `loadgenerator` stays excluded from `valid_services` in RE2

| Field | Value |
|---|---|
| Arms affected | All: agent answers, BARO and multi-source BARO rankings, chance, and the label check |
| Decided | 2026-11-10, Sonika (owner of D-7 in mmbaro_inputs.md §6). Team sign-off pending. |
| Default behaviour | From store v1.1.0, `cases.services` excludes `entity_type = 'network_group'` entities. `loadgenerator` is a `network_group` in RE3 OB and SS only. In RE2 it is a real pod and stays in `cases.services` (STORE_SCHEMA.md, Known data quirks). |
| Deviation | `valid_services(case) = cases.services` minus an explicit exclusion list in `configs/eval.toml`. The list holds `loadgenerator`, so it is excluded in RE2 as well. |
| Why | It is a load generator, not a service under diagnosis. The earlier rule (metrics.md §2) already excluded it, and no label in `labels/dev_labels.csv` names it. |
| Pinned | `configs/eval.toml`, `[valid_services] exclude` (`RE2 = ["loadgenerator"]`, source comment "Sonika's proposal, team sign-off pending (D-7)"). If the key is unset the harness fails and names D-7. `schemas/ranker_output.v1.json` no longer has a name list (dropped after Rohit's review of PR #4): valid services come only from the store plus this key, and the harness refuses any other name in `ranked`. The schema stays at 1.0.0 (PR #4, Sonika's, is unmerged). The other entities: answered by Pavani; her store view is merged (the `valid_services` view, store v1.3.0, PR #20) but the harness does not read it yet (sync_agenda.md item 50, below). Rohit's PR #11 (open) also carries a pinned copy of this rule in `configs/verifier.toml [baro.valid_services]` and refuses to run if it differs from `configs/eval.toml [valid_services] exclude`, so the name and shape of that key must not change without telling him. Rohit's `mmbaro` wrapper must drop `loadgenerator` in RE2 too, because adapter D requires `ranked` to equal `valid_services` exactly (mmbaro_inputs.md §5 step 3 currently relies on `cases.services` membership alone). |
| Test-set leakage check (Pavani's view) | Pavani's `valid_services` view (store v1.3.0) uses a committed metadata file that was computed once from all 360 cases, test cases included, from telemetry presence only: whether an entity appears as a pod, a log source or a span service. It uses no labels. This is not test-set leakage, because that telemetry is model input at test time too: the agent and the rankers see it for every test case, and nothing in the file says which service is the root cause. (Source: Pavani, store v1.3.0; also `split_spec.md` §6.) |
| Other entities (answered; view merged in store v1.3.0, harness not switched yet) | Pavani checked all 360 cases and proposes one rule: an entity is dropped from `valid_services` if it never appears as a pod, a log source or a span service in any case of its system. It is applied per system, not per dataset, through the `valid_services` view she added (store v1.3.0). Her finding behind "per system": `frontend` is a leftover Online Boutique container in one RE3 SS case but the real entry service in RE3 OB, so the rule drops it in SS and keeps it in OB. `loadgenerator` stays a separate judgment exclusion in `configs/eval.toml`: the rule does not cover it, because in RE2 it is a real pod. Until a separate change switches the harness to the view (now in store v1.3.0, PR #20), `frontend-external`, `PassthroughCluster`, `InboundPassthroughClusterIpv4`, `istio-init` and the cross-system containers stay in `valid_services`, and the harness still reads `cases.services` and the dataset-keyed `exclude` list. When that change is made the harness will read valid services from it (per system) and `exclude` will keep `loadgenerator` only; it is not made yet. Source: Pavani's report on all 360 cases (sync_agenda.md item 50). |
