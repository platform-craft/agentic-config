"""Liveness for Claude Code and Codex principals, from Herdr's pane status.

Usage: python3 -m agentic_watchdog.liveness.herdr CONFIG.toml [--slice SECONDS]

Each `[[target]]` with `harness = "claude"` or `"codex"` and a `pane` (a Herdr pane id such as
`w2Z:p2`, or an agent name) is checked with `herdr agent list`:

  STOP blocked   the pane waits on a prompt; the director answers it, never with keys into Codex
  STOP idle      idle or done for idle_stop_seconds: the turn ended and waits for instruction
  STOP gone      the pane is no longer listed

OpenCode targets are refused: after a server restart the TUI keeps its old screen and Herdr keeps
reporting it, so OpenCode liveness comes from the server's GET /session/status instead.
STOP exits 10, a quiet slice prints SLICE END and exits 0, as the core watchdog does.
"""

import json
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

HARNESSES = ("claude", "codex")
WAITING = ("idle", "done")
STOP_EXIT = 10


@dataclass(frozen=True)
class Target:
    label: str
    pane: str
    harness: str


def targets_from(cfg: dict) -> list[Target]:
    out = []
    for t in cfg.get("target", []):
        harness = t.get("harness")
        if harness == "opencode":
            raise ValueError(f"target {t.get('label')}: OpenCode liveness comes from the server's "
                             "GET /session/status, not Herdr; use the OpenCode adapter")
        if harness is None:
            continue  # not a Herdr-watched target
        if harness not in HARNESSES or not t.get("pane") or not t.get("label"):
            raise ValueError(f"target {t.get('label')}: needs label, pane, and harness in {HARNESSES}")
        out.append(Target(t["label"], t["pane"], harness))
    return out


def herdr_agents(runner=None) -> list[dict]:
    run = runner or (lambda: subprocess.run(["herdr", "agent", "list"], capture_output=True,
                                            text=True, check=True, timeout=30).stdout)
    return json.loads(run())["result"]["agents"]


def check(targets: list[Target], agents: list[dict], state: dict, now: float,
          idle_stop_seconds: int) -> tuple[str, str] | None:
    """The first stop among `targets`, or None. `state` keeps when each target started waiting."""
    for t in targets:
        pane = next((a for a in agents if t.pane in (a.get("pane_id"), a.get("name"))), None)
        if pane is None:
            return "gone", f"label={t.label} pane={t.pane}"
        status = pane.get("agent_status")
        if status == "blocked":
            return "blocked", f"label={t.label} pane={pane['pane_id']} harness={t.harness}"
        if status in WAITING:
            since = state.setdefault(t.label, now)
            if now - since >= idle_stop_seconds:
                return "idle", f"label={t.label} pane={pane['pane_id']} status={status} idle_for={int(now - since)}s"
        else:
            state.pop(t.label, None)
    return None


def main(argv: list[str] | None = None, runner=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        sys.exit(__doc__)
    cfg = tomllib.loads(Path(argv[0]).read_text())
    slice_s = int(argv[argv.index("--slice") + 1]) if "--slice" in argv else 480
    targets, poll = targets_from(cfg), cfg.get("poll_seconds", 15)
    idle_stop, state = cfg.get("idle_stop_seconds", 180), {}
    deadline = time.time() + slice_s
    while time.time() < deadline:
        try:
            agents = herdr_agents(runner)
        except (subprocess.SubprocessError, OSError, ValueError, KeyError) as e:
            print(f"STOP herdr-unreachable error={e}", flush=True)
            return STOP_EXIT
        if found := check(targets, agents, state, time.time(), idle_stop):
            print(f"STOP {found[0]} {found[1]}", flush=True)
            return STOP_EXIT
        time.sleep(poll)
    print(f"SLICE END targets={[t.label for t in targets]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
