# Pi student harness

This folder holds the minimal Pi student harness for reportcard validation.
It runs one task, captures the JSONL stream, and writes evidence.
It uses the Python standard library only.

## Run a validation task

Install the dev shell with `nix develop`.
The shell adds Pi from the flake input pinned at `v1.10.0`.
Set `PI_API_KEY` in the supervisor environment before you start.
The supervisor passes the key into the Pi process environment only.
It never writes the key to a file, a prompt, or evidence.

Run the supervisor from the repository root:

```sh
python3 model-reportcard/harness/pi/launch.py \
  --task model-reportcard/tasks/following-instructions.md \
  --out /tmp/opencode/pi-run-1 \
  --base-url https://inference.example.invalid/v1 \
  --model student-model \
  --max-tokens 32768 \
  --limit 1000
```

Check the config templates before a run:

```sh
python3 model-reportcard/harness/pi/validate_config.py
```

Run the harness tests from the repository root:

```sh
python3 -m unittest discover -s model-reportcard/harness/pi/tests \
  -t model-reportcard/harness/pi
```

## Charts

The chart tool renders the leaderboard and the two-panel frontier from one
summary file. The frontier uses log ticks on both x axes and numbered bubbles
with a model legend. Run it from the repository root with the checked-in baseline:

```sh
python3 model-reportcard/harness/pi/render_charts.py \
  model-reportcard/reports/baseline-qwen4-35b-a3b/baseline-summary.json \
  /tmp/opencode/charts --svg-only
```

The tool writes `leaderboard.svg`, `leaderboard.png`, `frontier.svg`, `frontier.png` and `frontier.html`.
The optional `render_categories_svg` function draws dimension bars when a summary has dimensions.
The `--svg-only` flag skips PNG rendering and needs no `rsvg-convert`.
Without that flag the tool finds `rsvg-convert` on `PATH` or takes its path from `--rsvg-bin`.
If no converter is found, the tool writes the SVG and HTML files and prints a skip note.
Both renderers use the standard library only.

## Exact CLI contract

The supervisor accepts these arguments.

| Argument | Meaning |
|---|---|
| `--task` | Path to one task Markdown file. |
| `--out` | Directory for the two evidence files. |
| `--base-url` | Non-secret inference endpoint URL. |
| `--model` | Model id sent to Pi. |
| `--max-tokens` | Token limit written to the run config. Default is 32768. Must be at least 1. |
| `--limit` | Maximum JSONL events written. Default is 50000. |
| `--tools` | Tool allowlist, or `none` to disable all tools. Default is `none`. |
| `--workspace` | Existing directory for the run. Default is an empty temporary directory. |
| `--timeout` | Wall-time limit in seconds. Zero means no cap. Default is zero. |
| `--max-turns` | Stop after this many turns. Zero means no cap. Default is zero. |
| `--no-mcp` | Disable MCP servers when `--tools` is active. Always active for `none`. |
| `--lean-spec` | Set `LEAN_STACK_SIZE_KB=131072` in the sandbox environment. |

Pi JSON mode emits one event per token delta, so long tasks need a high cap to retain the final answer.

The value `none` sends `--no-tools`, `--no-builtin-tools`, and `--no-mcp` to Pi.
The system prompt then tells the model that no tools are available.
Any other value sends `--tools` with the value as an allowlist.
The system prompt then tells the model to use the tools in the workspace.
Both modes keep the same flags for sessions and config files.

With `--workspace`, Pi runs from that directory instead of a temporary directory.
The directory must exist before the run starts.
Without `--workspace`, the supervisor creates an empty temporary directory.

Each run creates one directory at `/tmp/model-reportcard/<uuid>`.
The supervisor starts a bubblewrap sandbox and bind-mounts the workspace at that path.
The sandbox hides the host home, `/tmp`, private fixtures and other checkouts.
The supervisor removes the attempt directory when the run ends.
If bubblewrap is unavailable, the run stops before Pi starts.

A positive `--timeout` stops the child process group after the limit.
The process group includes any tools or tests started by the child.
A positive `--max-turns` stops the child when that many `turn_end` events appear.
The captured streams stay in the evidence files in both cases.
The run status becomes `launch-timeout` or `turn-limit`.

Each dispatch uses this argv shape.

```text
pi --mode json --no-session --no-approve --no-context-files \
   --no-prompt-templates --system-prompt SYSTEM_PROMPT --provider student \
   --model MODEL --agent-dir DIR \
   [--no-tools --no-builtin-tools --no-mcp | [--no-mcp] --tools TOOLS] -- PROMPT
```

`--session-dir` is never used.
`--no-session` keeps each dispatch in memory.
`--no-context-files` stops Pi from reading a parent `AGENTS.md`.
`--no-mcp` blocks MCP servers for `none` and is opt-in when `--tools` is active.
`--no-prompt-templates` keeps prompt templates from loading.
`--system-prompt` holds a short, neutral text-only instruction.

`settings.json` is exactly `{}`.
`models.json` holds one provider named `student`.
Its `apiKey` is the literal `${PI_API_KEY}` reference.
Its optional `maxTokens` is an integer of at least 1.
No command form, extra field, or secret value is allowed.
`validate_config.py` rejects all of them.

The prompt is the body of the `## Candidate` section only.
Extraction stops at the `## Grading` section.
Subsections inside Candidate, such as `## Architect Brief` and `## Repair Iteration`, stay in the prompt.
Text before `## Candidate` and `## Grading` itself stay out.

The supervisor appends each linked `assets/...` file as an inline attachment.
Links keep first-appearance order, and duplicates appear once.
Each path must resolve inside the task `assets` folder as a regular file.
A symlink or an escaping path stops the run.

The supervisor writes a fresh agent config for each run.
It keeps the non-secret endpoint URL and model id from the arguments.
It keeps the env reference in place of the key.
Pi runs from the workspace given by `--workspace`, or from an empty temporary directory.
Pi never runs from the output folder.

## Environment variable names

The supervisor records names only.
It never records values.

| Name | Use |
|---|---|
| `PI_API_KEY` | Reference that Pi resolves at config load. |
| `PATH` | Process search path. |
| `HOME` | Clean process home. |
| `LANG` | Language setting. |
| `LC_ALL` | Locale setting. |
| `TZ` | Time zone setting. |
| `XDG_RUNTIME_DIR` | Sandbox runtime directory. |
| `GRADLE_USER_HOME` | Sandbox Gradle home. |
| `NUGET_PACKAGES` | Read-only package cache path. |
| `LEAN_STACK_SIZE_KB` | Thread stack size set when `--lean-spec` is active. |

## Evidence

The supervisor captures stdout and stderr in memory.
It redacts literal and JSON-escaped `PI_API_KEY` matches from streams and events before writing.
If the key still survives, it writes nothing and exits with code 3.
Otherwise it writes two files with mode `0600`.
An occupied `--out` directory fails closed with exit 2 before dispatch.

`evidence.jsonl` holds only valid JSON object lines from stdout.
`metadata.json` holds one record with the argv, env names, hashes and status.
The record never holds an env value or captured stderr text.

`metadata.json` adds these delivery fields.

| Field | Meaning |
|---|---|
| `started_utc` | UTC start time, ISO-8601 with `Z`. |
| `finished_utc` | UTC finish time, ISO-8601 with `Z`. |
| `elapsed_ms` | Monotonic wall time in milliseconds. |
| `ttft_ms` | Monotonic milliseconds to the first delivery event. |
| `max_tokens` | Token limit written to the run config. |
| `attached_assets` | Relative paths of inline attachments. |
| `turns` | Number of `turn_end` events. |
| `duration_ms` | Sum of reported turn durations. |
| `input_tokens` | Sum of reported input tokens. |
| `output_tokens` | Sum of reported output tokens. |
| `reasoning_tokens` | Sum of reported reasoning tokens. |
| `cache_read_tokens` | Sum of reported cache reads. |
| `cache_write_tokens` | Sum of reported cache writes. |
| `total_tokens` | Sum of reported total tokens. |
| `output_tok_per_s` | Output tokens per second, or null. |
| `stop_reason` | Stop reason from the last turn. |
| `served_model` | Model name from the last turn. |
| `cost_usd` | Sum of reported cost totals, rounded to six decimal places. |
| `tool_calls` | Number of `toolCall` blocks in the turn events. |
| `tool_errors` | Number of tool results with `isError` set. |
| `tools` | Tool mode from the supervisor arguments. |
| `max_turns` | Turn cap from the supervisor arguments. |
| `timeout` | Wall-time limit from the supervisor arguments. |
| `files_modified` | Sorted paths that git reports as changed in the workspace. |
| `model` | Requested model id from the supervisor arguments. |
| `secret_redactions` | Count of redacted `PI_API_KEY` matches across streams and events. |

Time to first delivery counts the first JSON event of type `message_update`, `turn_end` or `message_end`.
Turn totals come from the `message.usage` object in each `turn_end` event.
The cost total comes from `message.usage.cost.total` in each turn.
The supervisor rounds the sum of those totals to six decimal places.
`files_modified` is empty when the workspace has no git repository.

## Open risks

These items are open risks.
They do not gate the supervised pilot.

- The sandbox shares the network with the host.
- Read-only Gradle and NuGet caches are visible at fixed mount paths.
- The sandbox blocks host file access but does not filter outbound traffic.

The sandbox hides private fixtures, source checkouts and historical evidence.
Supervision stays required for fleet state and model loading.
