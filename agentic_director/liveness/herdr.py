"""Liveness for Claude Code and Codex principals, from Herdr's pane status.

Usage: agentic-director herdr CONFIG.toml [--slice SECONDS]

Each `[[target]]` with `harness = "claude"` or `"codex"` and a `pane` (a Herdr pane id such as
`w2Z:p2`, or an agent name) is checked with `herdr agent list`:

  STOP blocked   the pane waits on a prompt; the director answers it, never with keys into Codex
  STOP idle      idle or done for idle_stop_seconds: the turn ended and waits for instruction
  STOP gone      the pane is no longer listed
  STOP herdr-unreachable  `herdr agent list` failed or printed output of the wrong shape
  STOP policy    the configuration is invalid, for example an unknown `harness`

OpenCode targets are skipped: after a server restart the TUI keeps its old screen and Herdr keeps
reporting it, so OpenCode liveness comes from the server's GET /session/status (the `watch` command).
STOP exits 10, a quiet slice prints SLICE END and exits 0, as the core watchdog does.
"""

import json
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentic_director.liveness import (
    harness_of,
    non_negative,
    require_idle_within_slice,
)

WAITING = ("idle", "done")
STATUSES = ("working", "blocked", *WAITING)
STOP_EXIT = 10


@dataclass(frozen=True)
class Target:
    label: str
    pane: str
    harness: str


def targets_from(cfg: dict[str, Any]) -> list[Target]:
    out = []
    for t in cfg.get("target", []):
        harness = harness_of(t)
        if harness == "opencode":
            continue  # the `watch` command polls the OpenCode server for it
        if not t.get("pane") or not t.get("label"):
            msg = f"target {t.get('label')}: a {harness} target needs label and pane"
            raise ValueError(msg)
        out.append(Target(t["label"], t["pane"], harness))
    return out


def herdr_agents(runner: Callable[[], str] | None = None) -> list[dict[str, Any]]:
    run = runner or (lambda: subprocess.run(["herdr", "agent", "list"], capture_output=True,
                                            text=True, check=True, timeout=30).stdout)
    agents = json.loads(run())["result"]["agents"]
    if not isinstance(agents, list) or not all(isinstance(a, dict) for a in agents):
        msg = "herdr agent list: expected a list of objects"
        raise ValueError(msg)
    for a in agents:
        if not isinstance(a.get("pane_id"), str) or not a["pane_id"]:
            msg = "herdr agent list: pane_id must be a non-empty string"
            raise ValueError(msg)
        if not isinstance(a.get("name"), (str, type(None))):  # Herdr omits `name` for unnamed agents
            msg = "herdr agent list: name must be a string or null"
            raise ValueError(msg)  # noqa: TRY004 - ValueError is this module's invalid-input contract; TypeError would change it
    return agents


def check(targets: list[Target], agents: list[dict[str, Any]], state: dict[str, float], now: float,
          idle_stop_seconds: float) -> tuple[str, str] | None:
    """The first stop among `targets`, or None. `state` keeps when each target started waiting."""
    for t in targets:
        pane = next((a for a in agents if t.pane in (a.get("pane_id"), a.get("name"))), None)
        if pane is None:
            return "gone", f"label={t.label} pane={t.pane}"
        status = pane.get("agent_status")
        if status not in STATUSES:  # only a matched pane: a new status elsewhere is not our stop
            return "herdr-unreachable", f"label={t.label} error=unknown agent_status {status!r}"
        if status == "blocked":
            return "blocked", f"label={t.label} pane={pane['pane_id']} harness={t.harness}"
        if status in WAITING:
            since = state.setdefault(t.label, now)
            if idle_stop_seconds and now - since >= idle_stop_seconds:
                return "idle", f"label={t.label} pane={pane['pane_id']} status={status} idle_for={int(now - since)}s"
        else:
            state.pop(t.label, None)
    return None


def main(argv: list[str] | None = None, runner: Callable[[], str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        sys.exit(__doc__)
    try:
        cfg = tomllib.loads(Path(argv[0]).read_text())
        slice_s = int(argv[argv.index("--slice") + 1]) if "--slice" in argv else 480
        targets, poll = targets_from(cfg), non_negative(cfg, "poll_seconds", 15, float)
        idle_stop = non_negative(cfg, "idle_stop_seconds", 180, float)
        require_idle_within_slice(idle_stop, slice_s)
    except Exception as e:  # noqa: BLE001 - process boundary: a bad configuration is a stop
        print(f"STOP policy error={e!r}", flush=True)
        return STOP_EXIT
    state: dict[str, float] = {}
    deadline = time.time() + slice_s
    while time.time() < deadline:
        try:
            agents = herdr_agents(runner)
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError) as e:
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
