"""Gate 6 check: backticked repo paths exist, FLOW **Section** references name real FLOW headings, and every wrapper has a role."""
import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

FIXED = ("core/FLOW.md", "CLAUDE.md", "AGENTS.md", "README.md", ".agentic/profile.md")
GLOBS = ("core/languages/*.md", "core/roles/*.md", ".claude/agents/*.md")
PATH_REF = re.compile(r"`([\w./-]+\.(?:md|py|toml))`")
SECTION_REF = re.compile(r"(?:FLOW(?:'s)?|under|see|follow) \*\*([^*]+)\*\*")
HEADING = re.compile(r"^#+ (.+)$", re.M)
OPTIONAL = re.compile(
    r"(local|coding-style|\.agentic/roles/|<|\{|\*|docs/adr|docs/usage/|docs/internal-design"
    r"|opencode|\.codex|agent-artifacts|principal-plan|-todo|-report|-plan|-summary)"
)


@dataclass(frozen=True)
class Problem:
    """One broken reference: its kind, the document it sits in, and the reference itself."""

    kind: Literal["file", "path", "section", "wrapper"]
    source: str
    ref: str

    def __str__(self) -> str:
        if self.kind == "file":
            return f"MISSING file {self.ref}"
        if self.kind == "wrapper":
            return f"wrapper without role {self.source}"
        return f"MISSING {self.kind} {self.source} {self.ref}"


def documents(root: Path) -> list[str]:
    """Relative paths of every document the check scans, fixed list first."""
    found = [p.relative_to(root).as_posix() for g in GLOBS for p in sorted(root.glob(g))]
    return [*FIXED, *found]


def find_problems(root: Path) -> list[Problem]:
    """Every broken reference under root; a missing fixed-list file is a problem, never skipped."""
    problems = [Problem("file", "", f) for f in FIXED if not (root / f).is_file()]
    flow = root / "core/FLOW.md"
    if not flow.is_file():
        return problems
    heads = {h.strip() for h in HEADING.findall(flow.read_text(encoding="utf-8"))}
    for doc in documents(root):
        path = root / doc
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for ref in PATH_REF.findall(text):
            if "/" in ref and not OPTIONAL.search(ref) and not (root / ref).exists():
                problems.append(Problem("path", doc, ref))
        for name in SECTION_REF.findall(text):
            if name not in heads:
                problems.append(Problem("section", doc, repr(name)))
    for wrapper in sorted(root.glob(".claude/agents/*.md")):
        if not (root / "core/roles" / wrapper.name).exists():
            problems.append(Problem("wrapper", wrapper.relative_to(root).as_posix(), ""))
    return problems


def main(argv: list[str] | None = None) -> int:
    """Run the check; exit 0 when clean, 1 on any problem."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    root = parser.parse_args(argv).root
    problems = find_problems(root)
    for p in problems:
        print(p, file=sys.stderr if p.kind == "file" else sys.stdout)
    if not (root / "core/FLOW.md").is_file():
        return 1
    count = len(documents(root))
    print(f"reference check: {count} files,", f"{len(problems)} problems" if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
