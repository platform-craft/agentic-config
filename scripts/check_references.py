"""Gate 6 check: backticked repo paths exist, FLOW **Section** references name real FLOW headings, and every wrapper has a role."""
import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

FIXED = ("core/FLOW.md", "CLAUDE.md", "AGENTS.md", "README.md", ".agentic/profile.md")
GLOBS = ("core/flow/*.md", "core/languages/*.md", "core/roles/*.md", ".claude/agents/*.md")
PATH_REF = re.compile(r"`([\w./-]+\.(?:md|py|toml))`")
SECTION_REF = re.compile(r"(?:FLOW(?:'s)?|under|see|follow) \*\*([^*]+)\*\*")
NAME_FIELD = re.compile(r"^name: *(\S+) *$", re.MULTILINE)
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
ROLE_REF = re.compile(r"roles/+(?:\./+)*([\w.-]+?)(?:\.local)?\.md\b", re.IGNORECASE)
NAME_KEY = re.compile(r"^[ \t]*[\"']?name[\"']?[ \t]*:", re.MULTILINE | re.IGNORECASE)
UNWRAPPED = frozenset({"principal", "director"})
HEADING = re.compile(r"^#+ (.+)$", re.MULTILINE)
SECTIONS_LINE = re.compile(
    r"FLOW sections: (all|none|`core/flow/[a-z-]+\.md`(?:, `core/flow/[a-z-]+\.md`)*)\.",
)
BOLD = re.compile(r"\*\*([^*]+)\*\*")
GATE_REF = re.compile(r"\bGates? \d")
OPTIONAL = re.compile(
    r"(local|coding-style|\.agentic/roles/|<|\{|\*|docs/adr|docs/usage/|docs/internal-design"
    r"|opencode|\.codex|agent-artifacts|principal-plan|-todo|-report|-plan|-summary)",
)


@dataclass(frozen=True)
class Problem:
    """One broken reference: its kind, the document it sits in, and the reference itself."""

    kind: Literal["file", "path", "section", "wrapper", "role"]
    source: str
    ref: str

    def __str__(self) -> str:
        if self.kind == "file":
            return f"MISSING file {self.ref}"
        if self.kind == "wrapper":
            return f"wrapper without role {self.source}"
        if self.kind == "role":
            return f"{self.source}: {self.ref}"
        return f"MISSING {self.kind} {self.source} {self.ref}"


def documents(root: Path, upstream_root: Path | None = None) -> list[str]:
    """Relative paths of every document the check scans, fixed list first."""
    found: list[str] = []
    for pattern in GLOBS:
        owner = upstream_root if upstream_root is not None and pattern.startswith("core/") else root
        found.extend(p.relative_to(owner).as_posix() for p in sorted(owner.glob(pattern)))
    return [*FIXED, *found]


def _activation(root: Path, upstream_root: Path) -> tuple[Path, Problem | None]:
    """The shared tree an upstream activation points at, and the problem that stops the check when it does not."""
    activation = root / ".agentic/upstream"
    try:
        shared = upstream_root.resolve(strict=True)
        if not shared.is_dir() or activation.resolve(strict=True) != shared:
            return upstream_root, Problem("role", ".agentic/upstream", "activation does not match --upstream-root")
    except (OSError, RuntimeError) as exc:
        return upstream_root, Problem("role", ".agentic/upstream", f"invalid activation or upstream root: {exc.__class__.__name__}")
    if (root / ".agentic").is_symlink():
        return upstream_root, Problem("role", ".agentic", "folder is a symlink")
    return shared, None


def _missing_files(root: Path, shared: Path) -> list[Problem]:
    """Fixed-list files missing from the tree; `core/` paths sit in the shared tree."""
    return [
        Problem("file", "", f) for f in FIXED
        if not ((shared if f.startswith("core/") else root) / f).is_file()
    ]


def _flow_sections(shared: Path) -> tuple[dict[str, str], Problem | None]:
    """Each FLOW heading mapped to the file that holds it, and the problem that stops the check when one cannot be read."""
    sections: dict[str, str] = {}
    for rel in ("core/FLOW.md", *(p.relative_to(shared).as_posix() for p in sorted(shared.glob("core/flow/*.md")))):
        try:
            text = (shared / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            return {}, Problem("role", rel, f"unreadable document: {exc.__class__.__name__}")
        sections.update({h.strip(): rel for h in HEADING.findall(text)})
    return sections, None


def _document_problems(owner: Path, doc: str, heads: dict[str, str]) -> list[Problem]:
    """The path and section references in one document that point at nothing."""
    try:
        text = (owner / doc).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return [Problem("role", doc, f"unreadable document: {exc.__class__.__name__}")]
    return [
        Problem("path", doc, ref) for ref in PATH_REF.findall(text)
        if "/" in ref and not OPTIONAL.search(ref) and not (owner / ref).exists()
    ] + [
        Problem("section", doc, repr(name)) for name in SECTION_REF.findall(text) if name not in heads
    ]


def _reference_problems(root: Path, shared: Path, upstream_root: Path | None, heads: dict[str, str]) -> list[Problem]:
    """The path and section problems in every scanned document, each read from the tree that owns it."""
    problems: list[Problem] = []
    for doc in documents(root, shared if upstream_root is not None else None):
        owner = shared if doc.startswith("core/") else root
        if (owner / doc).is_file():
            problems.extend(_document_problems(owner, doc, heads))
    return problems


def _folder_problems(root: Path, shared: Path) -> list[Problem]:
    """The tool and role folders that are symlinks instead of real folders."""
    return [
        Problem("role", folder, "folder is a symlink")
        for folder in (".claude", ".claude/agents", "core", "core/roles")
        if ((shared if folder.startswith("core") else root) / folder).is_symlink()
    ]


def _wrapper_tree_problems(root: Path, shared: Path, upstream_root: Path | None) -> list[Problem]:
    """Every wrapper without its role file, plus the problems inside each wrapper that has one."""
    problems: list[Problem] = []
    for wrapper in sorted(root.glob(".claude/agents/*.md")):
        if not (shared / "core/roles" / wrapper.name).exists():
            problems.append(Problem("wrapper", wrapper.relative_to(root).as_posix(), ""))
        else:
            problems += wrapper_problems(root, wrapper, shared if upstream_root is not None else None)
    return problems


def _role_problems(root: Path, shared: Path) -> list[Problem]:
    """Every role file that is a symlink, or has no wrapper in .claude/agents."""
    problems: list[Problem] = []
    for role in sorted(shared.glob("core/roles/*.md")):
        if role.is_symlink():
            problems.append(Problem("role", role.relative_to(shared).as_posix(), "role file is a symlink"))
        if role.stem not in UNWRAPPED and not (root / ".claude/agents" / role.name).is_file():
            problems.append(Problem("role", role.relative_to(shared).as_posix(), "no wrapper in .claude/agents"))
    return problems


def _role_list_problems(shared: Path, sections: dict[str, str]) -> list[Problem]:
    """Each role file needs one FLOW sections line that lists the file of every section it cites."""
    problems: list[Problem] = []
    for role in sorted(shared.glob("core/roles/*.md")):
        rel = role.relative_to(shared).as_posix()
        try:
            text = role.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        prefixed = re.findall(r"^FLOW sections:.*$", text, re.MULTILINE)
        match = SECTIONS_LINE.fullmatch(prefixed[0]) if len(prefixed) == 1 else None
        if match is None:
            problems.append(Problem("role", rel, "needs exactly one FLOW sections line"))
            continue
        listed = match.group(1)
        if listed == "all":
            continue
        cited = {name for name in (*BOLD.findall(text), *SECTION_REF.findall(text)) if name in sections}
        if GATE_REF.search(text):
            if "Gates" in sections:
                cited.add("Gates")
            else:
                problems.append(Problem("role", rel, "cites a Gate but no Gates heading exists"))
        problems.extend(
            Problem("role", rel, f"cites {name!r} but does not list {sections[name]}")
            for name in sorted(cited)
            if sections[name] != "core/FLOW.md" and f"`{sections[name]}`" not in listed
        )
    return problems


def find_problems(root: Path, upstream_root: Path | None = None) -> list[Problem]:
    """Every broken reference under root; a missing fixed-list file is a problem, never skipped."""
    shared = root
    if upstream_root is not None:
        shared, problem = _activation(root, upstream_root)
        if problem is not None:
            return [problem]
    problems = _missing_files(root, shared)
    if not (shared / "core/FLOW.md").is_file():
        return problems
    heads, unreadable = _flow_sections(shared)
    if unreadable is not None:
        return [*problems, unreadable]
    if upstream_root is not None and not (shared / "core/roles").is_dir():
        problems.append(Problem("file", "", "core/roles"))
    problems.extend(_reference_problems(root, shared, upstream_root, heads))
    problems.extend(_role_list_problems(shared, heads))
    problems.extend(_folder_problems(root, shared))
    problems.extend(_wrapper_tree_problems(root, shared, upstream_root))
    problems.extend(_role_problems(root, shared))
    return problems


def wrapper_problems(root: Path, wrapper: Path, upstream_root: Path | None = None) -> list[Problem]:
    """A wrapper is a regular file whose frontmatter `name:` and every role reference name its own role.

    A role reference is any `roles/<x>.md` path in the file (extra slashes, `./`, any case, `.local`), backticked or
    not. The set of referenced roles must be exactly the wrapper's own, and the body after the frontmatter must name
    `core/roles/<stem>.md` itself, with or without `.agentic/upstream/`; an overlay reference alone fails. The
    frontmatter holds exactly one `name` key, in any quoting, and its value is the stem.
    """
    rel, stem = wrapper.relative_to(root).as_posix(), wrapper.stem
    if wrapper.is_symlink() or not wrapper.is_file():
        return [Problem("role", rel, "wrapper is not a regular file")]
    try:
        text = wrapper.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return [Problem("role", rel, f"unreadable wrapper: {exc.__class__.__name__}")]
    front = FRONTMATTER.match(text)
    if not front:
        return [Problem("role", rel, "no frontmatter")]
    problems = []
    refs = set(ROLE_REF.findall(text))
    own = re.compile(rf"(?:\.agentic/upstream/)?core/roles/{re.escape(stem)}\.md")
    if refs != {stem} or not own.search(text, front.end()):
        problems.append(Problem("role", rel, f"does not name core/roles/{stem}.md alone (names {sorted(refs)})"))
    if upstream_root is not None:
        shared_path = re.compile(
            rf"(?<![\w./-])[\w./-]*core/+(?:\./+)*{ROLE_REF.pattern}", ROLE_REF.flags,
        )
        shared_refs = [match.group(0) for match in shared_path.finditer(text[front.end():])]
        try:
            expected = (upstream_root / "core/roles" / wrapper.name).resolve(strict=True)
            if not shared_refs or any((root / ref).resolve(strict=True) != expected for ref in shared_refs):
                problems.append(Problem("role", rel, "shared role reference does not resolve to selected upstream role"))
        except (OSError, RuntimeError) as exc:
            problems.append(Problem("role", rel, f"invalid shared role reference: {exc.__class__.__name__}"))
    if len(NAME_KEY.findall(front.group(1))) != 1 or NAME_FIELD.findall(front.group(1)) != [stem]:
        problems.append(Problem("role", rel, f"name field is not {stem}"))
    return problems


def main(argv: list[str] | None = None) -> int:
    """Run the check; exit 0 when clean, 1 on any problem."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--upstream-root", type=Path, help="activated upstream tree at <root>/.agentic/upstream")
    args = parser.parse_args(argv)
    root = args.root
    problems = find_problems(root, args.upstream_root)
    for p in problems:
        print(p, file=sys.stderr if p.kind == "file" else sys.stdout)
    shared = args.upstream_root if args.upstream_root is not None else root
    if not (shared / "core/FLOW.md").is_file():
        return 1
    count = len(documents(root, args.upstream_root))
    print(f"reference check: {count} files,", f"{len(problems)} problems" if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
