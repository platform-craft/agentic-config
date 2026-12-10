"""agentic-director: director tools for agent principals.

Usage: agentic-director COMMAND [ARGS...]

Commands:
  watch        poll OpenCode targets and approve routine prompts once: watch CONFIG.toml [--slice SECONDS]
  herdr        watch Claude Code and Codex targets through herdr: herdr CONFIG.toml [--slice SECONDS]
  claude-hook  Claude Code PreToolUse hook: reads the event on stdin, configured by AGENTIC_DIRECTOR_* variables
  census       rank the logged stops and name the setting that would allow each: census [LOG.jsonl ...] [--since YYYY-MM-DD]

Each command keeps its own arguments and exit codes. STOP exits 10.
"""

import argparse
import sys
from types import ModuleType

from agentic_director import census
from agentic_director.adapters import claude_hook, opencode
from agentic_director.liveness import herdr

COMMANDS: dict[str, ModuleType] = {"watch": opencode, "herdr": herdr, "claude-hook": claude_hook,
                                    "census": census}


def main(argv: list[str] | None = None) -> int | None:
    """Run the command named by the first word and pass the rest to it unchanged."""
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(prog="agentic-director", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=COMMANDS)
    command = parser.parse_args(argv[:1]).command
    code: int | None = COMMANDS[command].main(argv[1:])
    return code
