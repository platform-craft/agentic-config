"""Tests for the reportcard task-structure validator."""

import unittest
from pathlib import Path

from validate_tasks import (
    DIMENSIONS,
    EXPECTED_CHECKS,
    EXPECTED_TASKS,
    discover_task_files,
    validate_task,
    validate_task_file,
)

TASKS_DIR = Path(__file__).resolve().parents[3] / "tasks"
VALID_TASK = (
    "# Sample task\n\n"
    "Dimension: one-off\n"
    "## Candidate\n\n"
    "Do the work.\n\n"
    "## Grading\n\n"
    "1. First check.\n"
    "2. Second check.\n"
    "3. Third check.\n"
    "4. Fourth check.\n"
)


def with_label(label: str) -> str:
    """Return the valid task with its dimension label replaced."""
    return VALID_TASK.replace("Dimension: one-off", f"Dimension: {label}", 1)


class ValidateTaskTest(unittest.TestCase):
    """The validator accepts the required structure and rejects each defect."""

    def test_accepts_valid_task(self) -> None:
        """A task with one label, two headings and four checks passes."""
        self.assertTrue(validate_task(VALID_TASK).ok)

    def test_accepts_every_dimension(self) -> None:
        """All five dimension labels are accepted."""
        for label in DIMENSIONS:
            with self.subTest(label=label):
                self.assertTrue(validate_task(with_label(label)).ok)

    def test_rejects_missing_label(self) -> None:
        """No label above the Candidate heading fails."""
        text = VALID_TASK.replace("Dimension: one-off\n", "", 1)
        self.assertFalse(validate_task(text).ok)

    def test_rejects_label_away_from_candidate(self) -> None:
        """A label separated from the Candidate heading fails."""
        text = VALID_TASK.replace(
            "Dimension: one-off\n## Candidate",
            "Dimension: one-off\n\n## Candidate",
            1,
        )
        self.assertFalse(validate_task(text).ok)

    def test_rejects_unknown_label(self) -> None:
        """A label outside the five dimensions fails."""
        self.assertFalse(validate_task(with_label("unknown")).ok)

    def test_rejects_two_labels(self) -> None:
        """A second label line fails."""
        text = VALID_TASK.replace(
            "Dimension: one-off\n",
            "Dimension: one-off\nDimension: long-run\n",
            1,
        )
        self.assertFalse(validate_task(text).ok)

    def test_rejects_missing_candidate(self) -> None:
        """A missing Candidate heading fails."""
        text = VALID_TASK.replace("## Candidate\n", "", 1)
        self.assertFalse(validate_task(text).ok)

    def test_rejects_two_candidates(self) -> None:
        """Two Candidate headings fail."""
        text = VALID_TASK.replace("Do the work.\n", "## Candidate\n\nDo the work.\n", 1)
        self.assertFalse(validate_task(text).ok)

    def test_rejects_missing_grading(self) -> None:
        """A missing Grading heading fails."""
        text = VALID_TASK.replace("## Grading\n\n", "", 1)
        self.assertFalse(validate_task(text).ok)

    def test_rejects_two_gradings(self) -> None:
        """Two Grading headings fail."""
        text = VALID_TASK.replace(
            "4. Fourth check.\n",
            "4. Fourth check.\n\n## Grading\n",
            1,
        )
        self.assertFalse(validate_task(text).ok)

    def test_rejects_grading_before_candidate(self) -> None:
        """Grading before Candidate fails."""
        text = (
            "# Sample task\n\nDimension: one-off\n## Grading\n\n"
            "1. First check.\n2. Second check.\n3. Third check.\n4. Fourth check.\n\n"
            "## Candidate\n\nDo the work.\n"
        )
        self.assertFalse(validate_task(text).ok)

    def test_rejects_too_few_checks(self) -> None:
        """Three checks fail."""
        text = VALID_TASK.replace("4. Fourth check.\n", "", 1)
        self.assertFalse(validate_task(text).ok)

    def test_rejects_too_many_checks(self) -> None:
        """Five checks fail."""
        text = VALID_TASK.replace(
            "4. Fourth check.\n",
            "4. Fourth check.\n5. Fifth check.\n",
            1,
        )
        self.assertFalse(validate_task(text).ok)

    def test_discovery_lists_all_tasks(self) -> None:
        """Discovery lists every regular task file directly under the folder."""
        paths = discover_task_files(TASKS_DIR)
        self.assertEqual(len(paths), EXPECTED_TASKS)
        self.assertTrue(all(path.suffix == ".md" for path in paths))
        self.assertTrue(all(path.parent == TASKS_DIR for path in paths))

    def test_every_repository_task_is_valid(self) -> None:
        """Every checked-in task passes the structure check."""
        for path in discover_task_files(TASKS_DIR):
            with self.subTest(task=path.name):
                self.assertTrue(validate_task_file(path).ok)

    def test_exactly_four_checks_are_required(self) -> None:
        """The validator requires four checks, not another count."""
        self.assertEqual(EXPECTED_CHECKS, 4)


if __name__ == "__main__":
    unittest.main()
