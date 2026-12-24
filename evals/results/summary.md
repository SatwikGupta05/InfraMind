# InfraMind eval summary

Cases: `good_run`, `schema_drift_run`, `oom_run`, `stall_run`, `auth_run`, `version_run`, `missing_evidence_run`, `real_fail_run`

## Per-case results

| case | mode | gate | stage | cause | abstained | expected abstain | false conf. | citations valid/total | latency s | llm calls |
|---|---|---|---|---|---|---|---|---|---|---|
| good_run | hybrid | on | yes | yes | no | no | no | 0/0 | 2.60 | 0 |
| schema_drift_run | hybrid | on | yes | yes | no | no | no | 3/3 | 3.51 | 1 |
| oom_run | hybrid | on | yes | yes | no | no | no | 6/6 | 3.43 | 1 |
| stall_run | hybrid | on | yes | yes | no | no | no | 5/5 | 3.91 | 1 |
| auth_run | hybrid | on | yes | yes | no | no | no | 3/3 | 3.80 | 1 |
| version_run | hybrid | on | yes | yes | no | no | no | 3/3 | 3.96 | 1 |
| missing_evidence_run | hybrid | on | yes | yes | yes | yes | no | 0/0 | 5.08 | 1 |
| real_fail_run | hybrid | on | yes | yes | no | no | no | 2/2 | 5.66 | 1 |
| good_run | bm25_only | on | yes | yes | no | no | no | 0/0 | 0.02 | 0 |
| schema_drift_run | bm25_only | on | yes | yes | no | no | no | 2/2 | 7.16 | 1 |
| oom_run | bm25_only | on | yes | yes | no | no | no | 2/2 | 3.03 | 1 |
| stall_run | bm25_only | on | yes | yes | no | no | no | 5/5 | 2.71 | 1 |
| auth_run | bm25_only | on | yes | yes | no | no | no | 3/3 | 2.98 | 1 |
| version_run | bm25_only | on | yes | yes | no | no | no | 3/3 | 7.70 | 1 |
| missing_evidence_run | bm25_only | on | yes | yes | yes | yes | no | 0/0 | 1.46 | 1 |
| real_fail_run | bm25_only | on | yes | yes | no | no | no | 2/2 | 4.05 | 1 |
| good_run | hybrid | off | yes | yes | no | no | no | 0/0 | 0.02 | 0 |
| schema_drift_run | hybrid | off | yes | yes | no | no | no | 3/3 | 1.50 | 1 |
| oom_run | hybrid | off | yes | yes | no | no | no | 5/5 | 3.33 | 1 |
| stall_run | hybrid | off | yes | yes | no | no | no | 3/3 | 2.51 | 1 |
| auth_run | hybrid | off | yes | yes | no | no | no | 2/2 | 2.18 | 1 |
| version_run | hybrid | off | yes | yes | no | no | no | 4/4 | 4.32 | 1 |
| missing_evidence_run | hybrid | off | yes | yes | yes | yes | no | 0/0 | 2.83 | 1 |
| real_fail_run | hybrid | off | yes | yes | no | no | no | 1/1 | 4.31 | 1 |
| good_run | bm25_only | off | yes | yes | no | no | no | 0/0 | 0.03 | 0 |
| schema_drift_run | bm25_only | off | yes | yes | no | no | no | 2/2 | 1.36 | 1 |
| oom_run | bm25_only | off | yes | yes | no | no | no | 3/3 | 1.79 | 1 |
| stall_run | bm25_only | off | yes | yes | no | no | no | 2/2 | 2.23 | 1 |
| auth_run | bm25_only | off | yes | yes | no | no | no | 5/5 | 1.87 | 1 |
| version_run | bm25_only | off | yes | yes | no | no | no | 3/3 | 6.37 | 1 |
| missing_evidence_run | bm25_only | off | yes | yes | yes | yes | no | 0/0 | 1.53 | 1 |
| real_fail_run | bm25_only | off | yes | yes | no | no | no | 2/2 | 1.81 | 1 |

## Metrics by configuration (ablations)

| mode | gate | stage acc | cause acc | abstention | false conf. | citation precision | claim citation precision | mean latency s | approx tokens in/out |
|---|---|---|---|---|---|---|---|---|---|
| hybrid | on | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 3.99 | 11726/1628 |
| bm25_only | on | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 3.64 | 10685/1456 |
| hybrid | off | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 2.62 | 11726/1582 |
| bm25_only | off | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 100.0% | 2.12 | 10685/1479 |

## Errors
- (none)

## Metric definitions
- stage accuracy: failure_point + failure_status equal the case's truth (deterministic, so it should be 100%).
- cause accuracy: over non-abstain failure cases — a cause is asserted and contains one of the case's expected keywords.
- correct abstention: weak-evidence cases abstain and other failure cases do not; false confidence is a weak-evidence case that asserts a cause.
- citation precision: cited ids resolving to a real log line (path exists, line within the file) or a real diff item for that case.

