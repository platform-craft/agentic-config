# HY4 Flash IQR · Radiance TP4

- **Host / Hardware:** 4x R9700 · 80 tok/s · 156 Wh
- **Category:** `local-radiance-tp4`
- **Electricity Reference:** `€0.18/kWh`
- **Rig Hardware Capex Metadata:** `€6,000` (tracked separately from marginal energy cost)

## Completed Suites

| Suite | Pass | Pass@1 | Avg Iters | Min / Pass | Total Min | Cost / Pass | Wh / Pass | Avg Reqs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Role-Chain v1 (10 real-repo tasks) | 7/10 (70%) | 7/10 | 1.00 | 3.14m | 22.0m | €0.0073 | 40.7 | 18.3 |
| Hard Synthetic v2 (5 tasks, max-iters 3) | 5/5 | 4/5 | 1.20 | 2.81m | 14.0m | n/a | n/a | 14.0 |
| Agentic v1 (6 tasks) | 5/6 (97.2%) | 5/6 | 1.00 | 2.77m | 13.9m | €0.0056 | 31.2 | 13.3 |

Full over-collected per-task telemetry and UTC windows are stored in [`data.json`](data.json).
