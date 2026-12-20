"""List and sample the external benchmark sources pinned by the flake."""

import argparse
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

EXIT_USAGE = 2
MIN_SAMPLE = 1
SOURCE_ENV_VARS: tuple[tuple[str, str], ...] = (
    ("aa-agentperf", "BENCH_AA_AGENTPERF_SRC"),
    ("repoagentbench", "BENCH_REPOAGENTBENCH_SRC"),
    ("polyglot", "BENCH_POLYGLOT_SRC"),
    ("local-llm", "BENCH_LOCAL_LLM_SRC"),
)
POLYGLOT_LANGUAGES: tuple[str, ...] = (
    "cpp",
    "go",
    "java",
    "javascript",
    "python",
    "rust",
)


@dataclass(frozen=True)
class ExternalSource:
    """One pinned external benchmark source and its exported path."""

    name: str
    env_var: str
    path: Path | None

    @property
    def available(self) -> bool:
        """Whether the exported path exists as a directory."""
        return self.path is not None and self.path.is_dir()


def discover_sources(environ: Mapping[str, str]) -> tuple[ExternalSource, ...]:
    """Return every benchmark source named by one environment mapping."""
    return tuple(
        ExternalSource(
            name=name,
            env_var=env_var,
            path=Path(value) if (value := environ.get(env_var)) else None,
        )
        for name, env_var in SOURCE_ENV_VARS
    )


def find_polyglot(sources: tuple[ExternalSource, ...]) -> Path:
    """Return the available polyglot root or raise a clear error."""
    for source in sources:
        if source.name == "polyglot" and source.available and source.path is not None:
            return source.path
    message = (
        "polyglot source is unavailable; enter a flake shell that exports "
        "BENCH_POLYGLOT_SRC"
    )
    raise ValueError(message)


def polyglot_exercises(root: Path, language: str) -> tuple[Path, ...]:
    """Return sorted exercise directories for one known polyglot language."""
    if language not in POLYGLOT_LANGUAGES:
        choices = ", ".join(POLYGLOT_LANGUAGES)
        message = f"unknown polyglot language {language!r}; choose from {choices}"
        raise ValueError(message)
    base = root / language / "exercises"
    practice = base / "practice"
    if practice.is_dir():
        base = practice
    return tuple(sorted(child for child in base.iterdir() if child.is_dir()))


def sample_polyglot(
    root: Path,
    language: str,
    count: int,
    out: Path,
) -> tuple[Path, ...]:
    """Copy the first count exercises of one language into the output tree."""
    if count < MIN_SAMPLE:
        message = "count must be at least one"
        raise ValueError(message)
    exercises = polyglot_exercises(root, language)
    if count > len(exercises):
        message = f"requested {count} exercises but {language} has {len(exercises)}"
        raise ValueError(message)
    destination_root = out / language
    destination_root.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    for exercise in exercises[:count]:
        destination = destination_root / exercise.name
        shutil.copytree(exercise, destination, dirs_exist_ok=True)
        copied.append(destination)
    return tuple(copied)


def list_text(sources: tuple[ExternalSource, ...]) -> str:
    """Return a readable listing of all pinned sources and polyglot languages."""
    lines = ["External benchmark sources:"]
    for source in sources:
        shown = source.path if source.path is not None else Path("<unset>")
        state = "available" if source.available else "unavailable"
        lines.append(f"- {source.name}: {source.env_var}={shown} [{state}]")
    for source in sources:
        if source.name != "polyglot" or source.path is None or not source.available:
            continue
        for language in POLYGLOT_LANGUAGES:
            if not (source.path / language / "exercises").is_dir():
                continue
            total = len(polyglot_exercises(source.path, language))
            lines.append(f"  polyglot/{language}: {total} exercises")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Return the command-line parser for the helper."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="list the pinned sources")
    mode.add_argument(
        "--polyglot-sample",
        nargs=2,
        metavar=("LANGUAGE", "COUNT"),
        help="copy COUNT exercises of one language into --out",
    )
    parser.add_argument("--out", type=Path, help="destination for a sampled corpus")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one external benchmark helper command."""
    parser = build_parser()
    args = parser.parse_args(argv)
    sources = discover_sources(os.environ)
    if args.list:
        print(list_text(sources))
        return 0
    if args.out is None:
        parser.error("--out is required with --polyglot-sample")
    language, raw_count = args.polyglot_sample
    try:
        count = int(raw_count)
    except ValueError:
        parser.error(f"count must be an integer, got {raw_count!r}")
    try:
        root = find_polyglot(sources)
        copied = sample_polyglot(root, language, count, args.out)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}")
        return EXIT_USAGE
    for destination in copied:
        print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
