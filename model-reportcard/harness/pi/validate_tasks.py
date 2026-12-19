"""Check reportcard task structure with the standard library only."""

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

DIMENSIONS: tuple[str, ...] = (
    "one-off",
    "long-run",
    "agentic-flow",
    "broad-spectrum",
    "tool-use",
)
EXPECTED_CHECKS = 4
EXPECTED_TASKS = 18
LABEL_RE = re.compile(r"^Dimension: ([a-z][a-z-]*)$")
CANDIDATE_RE = re.compile(r"^## Candidate$")
GRADING_RE = re.compile(r"^## Grading$")
CHECK_RE = re.compile(r"^(\d+)\. \S")


@dataclass(frozen=True)
class ValidationResult:
    """The structural problems found in one task file."""

    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Whether the file has no structural problem."""
        return not self.problems


def find_headings(lines: list[str]) -> tuple[list[int], list[int], list[str]]:
    """Return Candidate and Grading positions and any heading problems."""
    candidates = [i for i, line in enumerate(lines) if CANDIDATE_RE.fullmatch(line)]
    gradings = [i for i, line in enumerate(lines) if GRADING_RE.fullmatch(line)]
    problems: list[str] = []
    if len(candidates) != 1:
        problems.append(f"expected one '## Candidate' heading, found {len(candidates)}")
    if len(gradings) != 1:
        problems.append(f"expected one '## Grading' heading, found {len(gradings)}")
    return candidates, gradings, problems


def check_label(lines: list[str], candidate_at: int) -> list[str]:
    """Check the single known dimension label directly above Candidate."""
    problems: list[str] = []
    label_match = LABEL_RE.fullmatch(lines[candidate_at - 1])
    if label_match is None:
        problems.append("line above '## Candidate' is not a dimension label")
    elif label_match.group(1) not in DIMENSIONS:
        problems.append(f"unknown dimension label {label_match.group(1)!r}")
    if sum(1 for line in lines if LABEL_RE.fullmatch(line)) != 1:
        problems.append("expected exactly one dimension label line")
    return problems


def check_checks(lines: list[str], grading_at: int) -> list[str]:
    """Check that Grading holds exactly four numbered checks."""
    checks: list[int] = []
    for line in lines[grading_at + 1 :]:
        if line.startswith("#"):
            break
        found = CHECK_RE.match(line)
        if found is not None:
            checks.append(int(found.group(1)))
    if checks != list(range(1, EXPECTED_CHECKS + 1)):
        return [f"expected checks 1 to {EXPECTED_CHECKS}, found {checks}"]
    return []


def validate_task(text: str) -> ValidationResult:
    """Check one task for one label, two headings and four numbered checks."""
    lines = text.splitlines()
    candidates, gradings, problems = find_headings(lines)
    if problems:
        return ValidationResult(tuple(problems))
    candidate_at = candidates[0]
    grading_at = gradings[0]
    if grading_at <= candidate_at:
        problems.append("'## Grading' must come after '## Candidate'")
    if candidate_at == 0:
        problems.append("no label line above '## Candidate'")
        return ValidationResult(tuple(problems))
    problems.extend(check_label(lines, candidate_at))
    problems.extend(check_checks(lines, grading_at))
    return ValidationResult(tuple(problems))


def discover_task_files(tasks_dir: Path) -> tuple[Path, ...]:
    """Regular Markdown files directly under the task folder, in name order."""
    if not tasks_dir.is_dir():
        return ()
    return tuple(
        sorted(
            path
            for path in tasks_dir.iterdir()
            if path.is_file() and not path.is_symlink() and path.suffix == ".md"
        ),
    )


def validate_task_file(path: Path) -> ValidationResult:
    """Read one task file with explicit encoding and check its structure."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return ValidationResult((f"unreadable task file: {exc.__class__.__name__}",))
    return validate_task(text)


def main(argv: list[str] | None = None) -> int:
    """Validate every task file and print one line for each problem."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tasks-dir",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "tasks",
    )
    args = parser.parse_args(argv)
    paths = discover_task_files(args.tasks_dir)
    if len(paths) != EXPECTED_TASKS:
        print(f"expected {EXPECTED_TASKS} task files, found {len(paths)}")
        return 1
    failures = 0
    for path in paths:
        result = validate_task_file(path)
        if not result.ok:
            failures += 1
            for problem in result.problems:
                print(f"{path.name}: {problem}")
    print(f"task structure: {len(paths)} files, {failures} invalid")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
