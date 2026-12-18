# Hardware and run record

Template only. Record the inference host for each engine. Mark missing values with the reason.

| Field | Observation and source |
|---|---|
| Run ID, UTC interval, status | |
| Requested and served provider/model IDs | |
| Hugging Face repository and full revision hash | |
| Local weight SHA-256, format, parameter count and licence | |
| Quantization method, precision, tool and calibration source | |
| Tokenizer and chat template revisions | |
| Engine and physical host aliases | |
| CPU, RAM, storage, GPUs, accelerators and memory | |
| OS, drivers and compute runtime | |
| Inference server, build, image digest and endpoint alias | |
| Launch settings, batching, concurrency and other load | |
| Context limits for model, server and client, effective window | |
| Cache policy, warm-up, reasoning settings and parser | |
| Temperature, seed, top-p, top-k and output limit | |
| Candidate client and version, restricted profile | |
| Teacher and two sibling clients, versions and model IDs | |
| Task and role revisions, order and repeat policy | |
| Trial limits in seconds, tokens and dispatches | |
| Restricted profile IDs, effective permission evidence and allowed inference destinations | |
| Energy source, host and meter mapping, coverage and uncertainty | |

## Schedule and outcomes

List all trials before starting. Link the task report for each row and retain failures.

| Trial and task | Mode or role | Report link | Final mean / 4 | Outcome | Dispatches to approval | Elapsed s | Candidate tokens | Gross Wh |
|---|---|---|---|---|---|---|---|---|

## External benchmarks

| Tool | Status | Files beside this report |
|---|---|---|
| BetterBench | not-run | [JSON](betterbench.json) and [HTML](betterbench.html). Publish HTML only after sanitization. |
| QualityBench | not-run | [JSON](qualitybench.json). Link `qualitybench.html` only after sanitization. |

Keep placeholders for skipped benchmarks. If you withhold HTML after a BetterBench run, remove its HTML placeholder and link from the run directory.
Update the status for each attempt. Record tool revision, dataset and settings, UTC interval and sanitized options.
Identify input and output token counts, throughput, latency, score and units where available.
