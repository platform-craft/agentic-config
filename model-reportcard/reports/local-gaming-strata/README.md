# Qwen4-35B-A3B · Strata Q4_K_M

- **Host / Hardware:** 4070 Ti Super · spec 2/MTP 3
- **Category:** `local-strata`
- **Electricity Reference:** `€0.18/kWh`

## Completed Suites

| Suite | Pass | Pass@1 | Avg Iters | Min / Pass | Total Min | Cost / Pass | Wh / Pass | Avg Reqs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Role-Chain v1 (10 real-repo tasks) | 8/10 (80%) | 8/10 | 1.00 | 2.09m | 16.7m | n/a | n/a | 16.9 |
| Hard Synthetic v2 (5 tasks, max-iters 3) | 5/5 | 4/5 | 1.20 | 1.61m | 8.1m | n/a | n/a | 14.2 |
| Agentic v1 (6 tasks) | 5/6 (97.2%) | 5/6 | 1.00 | 1.11m | 5.5m | n/a | n/a | 10.2 |

Full over-collected per-task telemetry and UTC windows are stored in [`data.json`](data.json).
