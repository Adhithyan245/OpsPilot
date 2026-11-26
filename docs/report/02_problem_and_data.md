# 2. Problem and data

Owner: Pavani. Status: **outline with pointers.** No result is stated here.

## Outline

1. **Incident-diagnosis task.** Input (an alert and the case's telemetry), output (a structured diagnosis), the
   symptom service and the root-cause label.
2. **RCAEval RE2 and RE3.** 360 cases (RE2: 90 per system; RE3: 30 per system), three systems (Online Boutique,
   Sock Shop, Train Ticket), fault types including the opaque RE3 code-level faults `f1` to `f5`. Which systems have
   traces (Sock Shop has none). Details come from inspecting the real data (task 0.1), not from memory.
3. **Common UTC schema, evidence IDs and trust tags.** What each evidence kind is (`A`, `B`, `C`, `E`, `G`, `H`, `K`, `L`,
   `M`, `O`, `S` as in the store), which fields are trusted and which are untrusted (log text).
4. **Evidence store.** Parquet plus DuckDB, schema v1.3.0, per-service baselines, the `valid_services` view and its
   leakage argument.
5. **Ingestion.** Time per case and total, size, checks passed.
   [RESULT: ingestion time per case and in total, and stored size; Table 2.1; Pavani, INGESTION_REPORT.md]
6. **Group split and labels.** Summarised from [section 4.2](04_evaluation_design.md#42-data-the-split-and-the-sealed-test-set);
   do not repeat the sealed-label procedure here.
7. **Poisoned-log variant.** Pointer to section 7 and the threat model.

## Draws from

[docs/data/README.md](../data/README.md) · [STORE_SCHEMA.md](../data/STORE_SCHEMA.md) ·
[INGESTION_REPORT.md](../data/INGESTION_REPORT.md) · [DATA_SETUP.md](../data/DATA_SETUP.md) ·
[POISONED_LOGS.md](../data/POISONED_LOGS.md) · [deviations.md](../eval/deviations.md) (D-6, D-7) ·
[CLAUDE.md](../../CLAUDE.md) §4.
