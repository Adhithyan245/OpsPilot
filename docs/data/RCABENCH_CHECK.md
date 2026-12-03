# RCABench check (decision D1, step 1)

**Owner:** Pavani. **Date:** 2026-11-06. **Question from D1:** is RCABench available and usable as
the replacement for OpenRCA 2.0 in task 4.3, and does it have verified propagation paths?

**Short answer:** It is available and usable as data. It does **not** have propagation-path labels,
so it cannot replace OpenRCA 2.0 for the task 4.3 path check without us writing the paths
ourselves, which D1 rules out.

**Outcome (2026-11-06):** Adhi accepted the recommendation. OpenRCA 2.0 is cut (D1 step 3).

## Which "RCABench"

The name is used by more than one project:

| Project | What it is | Relevant? |
|---|---|---|
| Fang et al., "Rethinking the Evaluation of Microservice RCA with a Fault Propagation-Aware Benchmark", FSE'26 (arXiv 2510.04711) | 1,430 Train Ticket failure cases. Its own platform and files are named `rcabench-*`. | **Yes.** This is the one checked below. |
| Nishimura et al., "RCABench: Open Benchmarking Platform for Root Cause Analysis", NDSS BAR 2023 (arXiv 2303.05029) | Root cause of fuzzing crashes in programs | No, it isn't microservices |
| Alibaba Cloud "RCA Benchmark" (blog, June 2026) | E-commerce system on Kubernetes, over 200 cases, causal chains claimed | No public dataset link found, and part of the test set is deliberately non-public |

The Revised Proposal isn't in the repo, so I can't confirm which one it names. The FSE'26 dataset is
the only public microservice candidate.

## Access

- Zenodo record 10.5281/zenodo.17105974. The arXiv paper links it as its dataset.
- **Open access, CC-BY-4.0**, with no approval step.
- The data archive is `rcabench-absolute_anomaly.tar.gz` (13.4 GB compressed). Two small code zips
  come with it.
- **Disk:** the Mac has 71 GB free, so it fits.

## Format, from inspecting the real archive

I streamed the first part of the archive and read 5 cases; I didn't download the whole thing. One
folder per case, named `<namespace>-<service>-<fault>-<suffix>`, for example
`ts5-ts-route-plan-service-response-abort-vw2dh4`.

| File | Contents |
|---|---|
| `normal_{logs,metrics,metrics_histogram,metrics_sum,traces}.parquet` | Telemetry for the normal window |
| `abnormal_{...}.parquet` | The same files for the fault window |
| `env.json` | `NORMAL_START/END` and `ABNORMAL_START/END` as epoch seconds, plus `TIMEZONE` |
| `injection.json` | The fault spec and `ground_truth` |
| `conclusion.parquet` | Entry-point SLI per span: per-endpoint duration, success rate, p90/p95/p99 for normal vs abnormal, and an `Issues` field with z-test results and `slo_violated` |

It is Parquet with explicit time windows and traces, so an adapter into our store is
straightforward.

## Labels: the deciding point

`injection.json` → `ground_truth` has the keys `service`, `pod`, `container`, `function`, `metric`
and `span`.

- These are **root-cause labels at several granularities**. They come from the injection parameters.
- In the cases I read, `span` was `null` for stress faults. For a `response-abort` fault it listed
  the two services of the injected call (`ts-route-plan-service`, `ts-travel-service`). That is the
  injection target, not a propagation path.
- **There is no field with an ordered propagation path.**
- The paper says the same: labels are hierarchical root-cause labels taken from injection
  parameters, and its experiments use only service-level labels. Its validation checks that a fault
  has a visible effect at the entry point (the SLIs in `conclusion.parquet`). It doesn't verify a
  propagation path.
- "Fault propagation-aware" in the title refers to keeping only injections that propagate to
  user-facing SLIs.

## What this means for D1

- RCABench **fails the D1 criterion** "has verified propagation paths".
- Paths could be derived from its traces, but they would be our own derivation, not verified ground
  truth. That is the same problem D1 rejects for synthetic OpenRCA data.
- **Recommendation:** follow D1 step 3 and cut OpenRCA 2.0 for task 4.3. It is a Should item and
  first in the scope-cut order.
- **Optional, team decision:** RCABench could still be a root-cause generalisation set (a third
  system build of Train Ticket with different fault types), but that is new scope. I won't start it
  unless the team decides to, and the plans are updated in the same PR.
- If OpenRCA 2.0 is released later, the decision can be revisited.
