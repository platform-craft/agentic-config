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

## Exact CLI contract

The supervisor accepts these arguments.

| Argument | Meaning |
|---|---|
| `--task` | Path to one task Markdown file. |
| `--out` | Directory for the two evidence files. |
| `--base-url` | Non-secret inference endpoint URL. |
| `--model` | Model id sent to Pi. |
| `--limit` | Maximum JSONL events written. Default is 50000. |

Pi JSON mode emits one event per token delta, so long tasks need a high cap to retain the final answer.

Each dispatch uses this exact argv shape.

```text
pi --mode json --no-session --no-tools --no-builtin-tools --no-approve \
   --provider student --model MODEL --agent-dir DIR -- PROMPT
```

`--session-dir` is never used.
`--no-session` keeps each dispatch in memory.
`settings.json` is exactly `{}`.
`models.json` holds one provider named `student`.

Its `apiKey` is the literal `${PI_API_KEY}` reference.
No command form, extra field, or secret value is allowed.
`validate_config.py` rejects all of them.

The prompt is the body of the `## Candidate` section only.
Text before that section and every later section stay out.
The supervisor writes a fresh agent config for each run.
It keeps the non-secret endpoint URL and model id from the arguments.
It keeps the env reference in place of the key.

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

## Evidence

The supervisor captures stdout and stderr in memory.
It checks both streams for the resolved key before any write.
If the key appears, it writes nothing and exits with code 3.
Otherwise it writes two files with mode `0600`.

`evidence.jsonl` holds only valid JSON object lines from stdout.
`metadata.json` holds one record with the argv, env names, hashes, and status.
The record never holds an env value or captured stderr text.

## Open risks

These items are open risks.
They are not accepted and they do not gate work in this ephemeral VM.

- Host-root breakout under rootful Docker is possible.
- The egress allowlist is unverified.
- No container enforcement is implemented.
- Runtime proof is not captured.

The user directed that validation drives this work.
Security hardening is not the driver in this ephemeral VM.
