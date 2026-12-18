"""Render one sanitized schedule as a model report card."""

import argparse
import json
import sys
from dataclasses import asdict
from html import escape
from pathlib import Path

from .evidence import Mode, Stop, read_run
from .score import Observation, Result, score

MAX_LABEL = 23


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.6g}"


def _unit(card: Result) -> str:
    return "approval" if card.profile.mode == Mode.WORKFLOW else "pass"


def _summary(card: Result) -> str:
    profile = card.profile
    started = card.counts["started"]
    status = "INCOMPLETE" if card.incomplete else "complete"
    lines = [
        f"{profile.run} | {profile.mode} | {status}",
        " ".join(f"{key}={value}" for key, value in profile.lineup.items()),
        f"Energy scope: {profile.energy_scope}",
        " ".join(f"{key}={value}" for key, value in card.counts.items()),
        "", f"Cost per autonomous {_unit(card)} across all started trials",
    ]
    for key, cost in card.costs.items():
        note = f" ({cost.reason})" if cost.reason else ""
        lines.append(f"{key:<21} {_number(cost.per_success)}{note}   known {_number(cost.known)}"
                     f"   coverage {cost.coverage}/{started}   unsuccessful share {_number(cost.unsuccessful_share)}"
                     f"   exhausted share {_number(cost.exhausted_share)}")
    if card.successes_by_round:
        lines.extend(["", "Approved by round " + "  ".join(
            f"{k}: {n}/{started}" for k, n in enumerate(card.successes_by_round, 1)),
            f"Rounds on autonomous approval: median {_number(card.median_rounds)}, range {card.round_range or 'n/a'}"])
    lines.extend(["", "Trial | stop | assistance | seconds | Wh | tokens | dispatches | peak/window | reasoning/output"])
    for row in card.trials:
        trial = row.trial
        values = (trial.metrics.get("seconds"), trial.metrics.get("wh"), row.tokens,
                  row.rounds, row.peak_fraction, row.reasoning_share)
        lines.append(f"{trial.id} | {trial.stop} | {trial.assisted} | " + " | ".join(map(_number, values)))
    lines.extend(["", card.missing_reason, json.dumps(profile.metadata, sort_keys=True, indent=2)])
    return "\n".join(lines) + "\n"


def _series(rows: list[Observation]) -> dict[str, list[float | None]]:
    return {
        "Seconds": [r.trial.metrics.get("seconds") for r in rows],
        "Gross Wh": [r.trial.metrics.get("wh") for r in rows],
        "Candidate tokens": [r.tokens for r in rows],
        "Dispatches": [r.rounds for r in rows],
    }


def _svg(card: Result) -> str:
    rows = [r for r in card.trials if r.trial.stop != Stop.BLOCKED]
    total = len(rows)
    height = 228 + total * 44 + len(card.successes_by_round) * 23
    parts = [
        (f'<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="{height}" '
        f'viewBox="0 0 1040 {height}" role="img" aria-labelledby="name">'),
        f'<title id="name">{escape(card.profile.run)}: cost and outcomes by trial</title>',
        '<rect width="100%" height="100%" fill="#f3f6f7"/>',
        '<g fill="#132f44" font-family="sans-serif" font-size="14">',
    ]

    def label(x: int, y: int, text: str, size: int = 14) -> None:
        parts.append(f'<text x="{x}" y="{y}" font-size="{size}">{escape(text)}</text>')

    status = "  /  INCOMPLETE" if card.incomplete else ""
    label(22, 32, f"Cost per autonomous {_unit(card)}   /   {card.counts['autonomous']} of {total}{status}", 22)
    label(22, 60, "     ".join(f"{k}  {_number(v.per_success)}" for k, v in card.costs.items()
                              if k in {"seconds", "wh", "tokens", "rounds"}), 18)
    label(22, 87, f"Energy scope   /   {card.profile.energy_scope}")
    label(22, 111, f"Context exhausted   {card.counts['exhausted']}/{total}     "
          "Teal = autonomous success     Orange = other     Each column starts at zero.")
    label(22, 149, "Trial / outcome")
    for index, row in enumerate(rows):
        y = 175 + index * 44
        label(22, y, row.trial.id if len(row.trial.id) <= MAX_LABEL else row.trial.id[:MAX_LABEL - 3] + "...", 12)
        label(22, y + 16, row.trial.stop + (" (assisted)" if row.trial.assisted else ""), 12)
    for column, (key, values) in enumerate(_series(rows).items()):
        x = 225 + column * 201
        label(x, 149, key)
        maximum = max((value or 0 for value in values), default=0) or 1
        for index, value in enumerate(values):
            y = 175 + index * 44
            label(x, y, _number(value))
            if value is not None:
                color = "#006c68" if rows[index].trial.success else "#b54b13"
                parts.extend([f'<rect x="{x}" y="{y + 8}" width="176" height="4" fill="#d0dbe0"/>',
                              f'<circle cx="{x + 176 * value / maximum:.2f}" cy="{y + 10}" r="5" fill="{color}"/>'])
    if card.successes_by_round:
        y = 193 + total * 44
        label(22, y, "Autonomous approvals by round", 17)
        for k, n in enumerate(card.successes_by_round, 1):
            y += 23
            label(22, y, f"Round {k}     {n}/{total}")
            width = 766 * n / total if total else 0
            parts.append(f'<rect x="225" y="{y - 11}" width="{width:.2f}" height="12" fill="#006c68"/>')
    return "".join([*parts, "</g></svg>"])


def render(source: Path, destination: Path) -> None:
    """Validate all evidence before creating a private output directory."""
    card = score(*read_run(source))
    svg, summary = _svg(card), _summary(card)
    page = ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'">'
            '<title>Model report card</title><body><h1>Model report card</h1>'
            f'{svg}<pre>{escape(summary)}</pre></body></html>')
    result = json.dumps(asdict(card), allow_nan=False, sort_keys=True, indent=2)
    destination.mkdir(mode=0o700)
    for name, content in (("result.json", result), ("summary.txt", summary), ("report.svg", svg), ("report.html", page)):
        with (destination / name).open("x", encoding="utf-8") as file:
            file.write(content)


def main(argv: list[str] | None = None) -> int:
    """Build the report or return a nonzero exit status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, help="new directory")
    args = parser.parse_args(argv)
    try:
        render(args.input, args.output)
    except (OSError, ValueError, RecursionError) as error:
        print(f"reportcard: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
