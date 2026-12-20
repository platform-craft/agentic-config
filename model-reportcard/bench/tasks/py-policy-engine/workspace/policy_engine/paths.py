"""Containment checks for policy grant roots."""

from pathlib import Path


def contains(root: Path, target: Path) -> bool:
    """Return whether one target path stays inside one root path."""
    # Seed defect: string prefixes accept siblings such as /repo-evil.
    return str(target).startswith(str(root))
