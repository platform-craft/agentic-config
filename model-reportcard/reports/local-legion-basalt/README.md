# Qwen4-35B-A3B · Basalt NVFP4

- **Host / Hardware:** RTX 5060 · spec 0 · 35 Wh
- **Category:** `local-basalt`
- **Electricity Reference:** `€0.18/kWh`

## Completed Suites

| Suite | Pass | Pass@1 | Avg Iters | Min / Pass | Total Min | Cost / Pass | Wh / Pass | Avg Reqs |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Role-Chain v1 (10 real-repo tasks) | 7/10 (70%) | 7/10 | 1.00 | 10.08m | 70.6m | €0.0015 | 8.3 | 17.1 |
| Hard Synthetic v2 (5 tasks, max-iters 3) | 5/5 | 4/5 | 1.20 | 10.25m | 51.3m | €0.0015 | 8.1 | 23.4 |
| Agentic v1 (6 tasks) | 5/6 (97.2%) | 5/6 | 1.00 | 8.61m | 43.0m | €0.0012 | 6.9 | 13.8 |

Full over-collected per-task telemetry and UTC windows are stored in [`data.json`](data.json).
