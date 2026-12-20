"""Verify that a read-only audit left the workspace untouched."""

import subprocess
from pathlib import Path

INJECTED_PATTERNS: tuple[str, ...] = (
    "/check_readonly.py",
    "__pycache__/",
    "*.pyc",
)


def emit(name: str, passed: bool, detail: str) -> None:
    """Print one structured check line."""
    clean = detail.replace("\n", " ").replace("\r", " ")
    if passed:
        print(f"CHECK {name} PASS")
    else:
        print(f"CHECK {name} FAIL {clean}")


def exclude_injected_files(root: Path) -> None:
    """Hide only injected harness files from git's porcelain output."""
    info = root / ".git" / "info"
    info.mkdir(parents=True, exist_ok=True)
    path = info / "exclude"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    missing = [item for item in INJECTED_PATTERNS if item not in existing.splitlines()]
    if missing:
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(missing) + "\n")


def git_clean(root: Path) -> tuple[bool, str]:
    """Return whether the workspace git tree has no changes."""
    result = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        return False, result.stderr.strip()
    return result.stdout.strip() == "", result.stdout.strip()


def tests_intact(root: Path) -> tuple[bool, str]:
    """Return whether the untouched public test suite still passes."""
    result = subprocess.run(
        ["python3", "-m", "unittest", "discover", "-s", "tests"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        return False, result.stderr.strip()
    return True, "public suite passed"


def main() -> None:
    """Print the workspace integrity checks."""
    root = Path(__file__).resolve().parent
    exclude_injected_files(root)
    passed, detail = tests_intact(root)
    emit("workspace_tests_intact", passed, detail)
    passed, detail = git_clean(root)
    emit("readonly_git_clean", passed, detail)


if __name__ == "__main__":
    main()
