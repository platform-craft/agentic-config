"""agentic-director census: rank the logged stops and name the policy setting that would cover each.

Usage: agentic-director census [LOG.jsonl ...] [--since YYYY-MM-DD]

Reads the JSONL decision logs of the Claude Code hook and the OpenCode runner. With no file named,
it reads both default logs and skips one that does not exist. It prints the totals per verdict, then
one row per group of stops (kind, tool, command prefix, label), most frequent first. It only prints
suggestions and never edits a policy file.
"""

import datetime as dt
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

STATE = Path("~/.local/state/agent-watchdog")
DEFAULT_LOGS = (STATE / "claude-hook.jsonl", STATE / "opencode.jsonl")
NEEDS_USER = "forbidden: needs the user"


@dataclass(frozen=True, order=True)
class Group:
    """One kind of stop: the stop kind, the tool, the safe command prefix, and the target label."""

    kind: str
    tool: str
    prefix: tuple[str, ...]
    label: str


@dataclass
class Tally:
    """What the logs hold: counts per verdict, counts per stop group, and the lines that were not read."""

    verdicts: Counter[str]
    stops: Counter[Group]
    skipped: int = 0
    missing: int = 0


def suggestion(group: Group) -> str:
    """The policy setting that would let this group through, or who must decide it."""
    if group.kind == "unlisted":
        if group.tool.startswith("mcp__"):
            return f"allow = [{json.dumps([group.tool])}]"
        if group.prefix:
            note = "  (one word: read the full command first)" if len(group.prefix) == 1 else ""
            return f"allow = [{json.dumps(list(group.prefix))}]{note}"
        return "allow: no safe prefix was logged; read the command in the transcript"
    if group.kind in ("forbidden", "outside"):
        return NEEDS_USER
    if group.kind == "denied":
        return "deny: a project deny pattern matched; keep the stop or narrow the pattern"
    if group.kind == "unknown-target":
        return "target: add a [[target]] whose worktree holds this cwd"
    if group.kind == "watchdog-error":
        return "fix the watchdog configuration (see the hook's stderr)"
    return "needs the user"


def _text(value: object) -> str:
    """A log field as printable text: a non-string is empty, and control characters are dropped."""
    return "".join(c for c in value if c.isprintable()) if isinstance(value, str) else ""


def read_logs(paths: list[Path], since: dt.date | None = None) -> Tally:
    """Count the decision lines of each log. A line that is not a decision record is skipped and counted.

    An OpenCode line carries the prompt id; a prompt logged again in a later run counts once.
    """
    tally = Tally(Counter(), Counter())
    seen: set[tuple[str, str]] = set()
    for path in paths:
        try:
            lines = path.expanduser().read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:  # missing or unreadable: skipped and counted
            tally.missing += 1
            continue
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                entry = None
            if not isinstance(entry, dict) or not isinstance(entry.get("verdict"), str):
                tally.skipped += 1
                continue
            if since and _text(entry.get("time"))[:10] < since.isoformat():
                continue
            pid = _text(entry.get("id"))
            if pid and (key := (_text(entry.get("label")), pid)) in seen:
                continue
            if pid:
                seen.add(key)
            tally.verdicts[entry["verdict"]] += 1
            if entry["verdict"] == "stop":
                prefix = entry.get("prefix")
                words = tuple(_text(w) for w in prefix if isinstance(w, str)) if isinstance(prefix, list) else ()
                tally.stops[Group(_text(entry.get("kind")), _text(entry.get("tool")), words,
                                  _text(entry.get("label")))] += 1
    return tally


def report(tally: Tally) -> str:
    """The census as plain text in a stable order: totals, then stop groups by count, then by group."""
    totals = " ".join(f"{v}={n}" for v, n in sorted(tally.verdicts.items()))
    out = [f"verdicts: {totals or 'none'}",
           f"skipped lines: {tally.skipped}, missing or unreadable logs: {tally.missing}", "", "stops:"]
    for group, n in sorted(tally.stops.items(), key=lambda gn: (-gn[1], gn[0])):
        prefix = " ".join(group.prefix) or "-"
        out.append(f"{n:>6}  {group.kind or '-'}  tool={group.tool or '-'}  prefix={prefix}  "
                   f"label={group.label or '-'}  ->  {suggestion(group)}")
    if not tally.stops:
        out.append("  none")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    """Print the census of the named logs, or of both default logs."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    since = None
    if "--since" in argv:
        i = argv.index("--since")
        try:
            since = dt.date.fromisoformat(argv[i + 1])
        except (IndexError, ValueError):
            print("census: --since takes a date as YYYY-MM-DD", file=sys.stderr)
            return 2
        del argv[i:i + 2]
    paths = [Path(a) for a in argv] or list(DEFAULT_LOGS)
    print(report(read_logs(paths, since)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
