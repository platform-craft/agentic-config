"""Gate 9 voice check: the measured Simplified Technical English rules on agent and human Markdown files.

V1 sentence over 25 words, V2 prose unit over 6 sentences, V3 dash, V4 semicolon,
V5 passive voice with a named agent, V6 made-up term. Exit 0 clean, 1 problems, 2 input error.
"""
import argparse
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

MAX_WORDS = 25
MAX_SENTENCES = 6
GLOSSARY = ".agentic/glossary.md"
MAX_BYTES = 1024 * 1024

Rule = Literal["V1", "V2", "V3", "V4", "V5", "V6"]

# (list key, pattern, plain replacement). Multi-word keys come before the single words they contain.
TERMS = (
    ("unit", r"\bunits?\b(?!\s+tests?\b)", "task"),
    ("layer", r"\blayer(s|ed)?\b", "configuration level"),
    ("defender", r"(?<![\w-])defenders?\b", "review-defender"),
    ("adjudicate", r"\badjudicat\w*", "judge"),
    ("scope brief", r"\bscope[- ]briefs?\b", "brief"),
    ("circuit breaker", r"\bcircuit[- ]breakers?\b", "growth limit"),
    ("removal list", r"\bremoval lists?\b", "list of items to remove"),
    ("merge train", r"\bmerge trains?\b", "pull request series"),
    ("train", r"\btrains?\b", "series"),
    ("trace table", r"\btrace tables?\b", "citation table"),
    ("sink", r"\bsinks?\b", "where work goes"),
    ("hub-and-spoke", r"\bhub[- ]and[- ]spoke\b", "one central agent"),
    ("routing authority", r"\brouting authority\b", "sets the process"),
    ("switchboard", r"\bswitchboards?\b", "machine-readable settings"),
    ("materialize", r"\bmateriali[sz]\w*", "write"),
    ("overlay", r"\boverlays?\b", "local file"),
    ("finder", r"\bfinders?\b", "the reviewer whose findings it checks"),
    ("lens", r"\blens(es)?\b", "focus"),
    ("anti-inflation", r"\banti-inflation\b", "the rule against growth"),
    ("fold-versus-split", r"\bfold[- ]versus[- ]split\b", "merge or split"),
    ("re-baseline", r"\bre-?baselin\w*", "change the brief"),
    ("blast radius", r"\bblast radius\b", "how much it can damage"),
    ("work order", r"\bwork orders?\b", "an order to change code"),
    ("canonical", r"\bcanonical\b", "example to follow"),
)
TERM_PATTERNS = tuple((key, re.compile(pattern, re.IGNORECASE), plain) for key, pattern, plain in TERMS)

DASH = re.compile(r"[–—]|\s--\s")  # noqa: RUF001 - the en dash and em dash literals are the voice rule's data
SEMICOLON = re.compile(";")
PASSIVE = re.compile(
    r"\b(is|are|was|were|be|been|being)\s+(\w+ly\s+)?(\w+ed|\w+en|built|done|found|given|held|kept|known"
    r"|left|made|put|read|run|said|seen|sent|set|shown|taken|told|written)\s+by\b",
    re.IGNORECASE,
)
CODE_SPAN = re.compile(r"(`+).+?\1")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
EMPHASIS = re.compile(r"\*+|(?<!\w)_+|_+(?!\w)")
SPLIT = re.compile(r"[.!?][)\"']?\s+(?=[A-Z0-9(\"'])")
NO_SPLIT = re.compile(r"\b(e\.g|i\.e|etc|vs|cf)$", re.IGNORECASE)
WORD = re.compile(r"[A-Za-z0-9]")

FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^\s{0,3}#{1,6}(\s|$)")
LINK_DEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s")
TABLE_DELIMITER = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
LIST_MARKER = re.compile(r"^\s*([-*+]|\d+[.)])\s+")


class InputError(Exception):
    """A file the check cannot read, or a malformed glossary; the check exits 2."""


@dataclass(frozen=True)
class Problem:
    """One voice problem: the file, the line where it starts, the rule, and the message."""

    path: str
    line: int
    rule: Rule
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule} {self.message}"


@dataclass(frozen=True)
class Unit:
    """One prose unit (paragraph, list item, or table cell) as cleaned lines with their line numbers."""

    lines: tuple[tuple[int, str], ...]


def clean(text: str) -> str:
    """Replace code spans with CODE, links with their text, and drop emphasis markers."""
    return EMPHASIS.sub("", LINK.sub(r"\1", CODE_SPAN.sub("CODE", text)))


def _body_start(lines: list[str]) -> int:
    """The index of the first line after a leading front matter block, or 0 when there is none."""
    if not (lines and lines[0].strip() == "---"):
        return 0
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    return 0 if end is None else end + 1


def _closes_unit(raw: str, stripped: str) -> bool:
    """A blank line, a heading, or a link definition ends the prose unit before it."""
    return not stripped or HEADING.match(raw) is not None or LINK_DEF.match(raw) is not None


def _cell_units(number: int, raw: str, stripped: str) -> list[Unit]:
    """One unit per non-empty cell of a table row; a delimiter row has no cells."""
    if TABLE_DELIMITER.match(raw):
        return []
    return [Unit(((number, cell.strip()),)) for cell in clean(stripped).strip("|").split("|") if cell.strip()]


def prose_units(text: str) -> list[Unit]:
    """Split Markdown into prose units, skipping front matter, code, headings, comments, and link definitions."""
    lines = text.splitlines()
    start = _body_start(lines)
    units: list[Unit] = []
    current: list[tuple[int, str]] = []
    fence = ""
    comment = False

    def close() -> None:
        if current:
            units.append(Unit(tuple(current)))
            current.clear()

    for number, raw in enumerate(lines[start:], start + 1):
        stripped = raw.strip()
        if fence:
            fence = "" if stripped.startswith(fence) else fence
            continue
        if comment or stripped.startswith("<!--"):
            comment = "-->" not in stripped
            close()
            continue
        if match := FENCE.match(raw):
            close()
            fence = match.group(1)
            continue
        if _closes_unit(raw, stripped):
            close()
            continue
        if stripped.startswith("|"):
            close()
            units.extend(_cell_units(number, raw, stripped))
            continue
        body = raw
        if marker := LIST_MARKER.match(raw):
            close()
            body = raw[marker.end():]
        current.append((number, clean(body.strip())))
    close()
    return units


def joined(unit: Unit) -> tuple[str, list[tuple[int, int]]]:
    """The unit as one string, and (offset, line) pairs for each source line."""
    text, starts = "", []
    for number, line in unit.lines:
        if text:
            text += " "
        starts.append((len(text), number))
        text += line
    return text, starts


def line_at(starts: list[tuple[int, int]], offset: int) -> int:
    """The source line that holds an offset of the joined text."""
    return next(number for begin, number in reversed(starts) if begin <= offset)


def sentences(text: str) -> list[tuple[int, str]]:
    """The sentences of a unit with their start offsets."""
    found, begin = [], 0
    for match in SPLIT.finditer(text):
        if NO_SPLIT.search(text, max(begin, match.start() - 4), match.start()):
            continue
        found.append((begin, text[begin:match.start() + 1]))
        begin = match.end()
    if text[begin:].strip():
        found.append((begin, text[begin:]))
    return found


def _overlap(span: tuple[int, int], taken: list[tuple[int, int]]) -> bool:
    """Whether a term match overlaps a term match the loop has already seen."""
    begin, end = span
    return any(begin < stop and start < end for start, stop in taken)


def _term_problems(text: str, in_core: bool, glossary: frozenset[str], add: Callable[[int, Rule, str], None]) -> None:
    """Every made-up term in the text: each key once per span, and a glossary term stays silent outside core/."""
    taken: list[tuple[int, int]] = []
    for key, pattern, plain in TERM_PATTERNS:
        for match in pattern.finditer(text):
            if _overlap(match.span(), taken):
                continue
            taken.append(match.span())
            if not in_core and key in glossary:
                continue
            hint = "" if in_core else f", or define it in {GLOSSARY}"
            add(match.start(), "V6", f'made-up term "{key}": write "{plain}"{hint}')


def check_unit(path: str, unit: Unit, glossary: frozenset[str]) -> list[Problem]:
    """Every rule on one prose unit."""
    text, starts = joined(unit)
    problems: list[Problem] = []

    def add(offset: int, rule: Rule, message: str) -> None:
        problems.append(Problem(path, line_at(starts, offset), rule, message))

    parts = sentences(text)
    for offset, sentence in parts:
        count = sum(1 for token in sentence.split() if WORD.search(token))
        if count > MAX_WORDS:
            add(offset, "V1", f"sentence has {count} words (max {MAX_WORDS})")
    if len(parts) > MAX_SENTENCES:
        add(0, "V2", f"paragraph has {len(parts)} sentences (max {MAX_SENTENCES})")
    for match in DASH.finditer(text):
        add(match.start(), "V3", f'dash "{match.group().strip()}": write two sentences, or use a colon or a comma')
    for match in SEMICOLON.finditer(text):
        add(match.start(), "V4", "semicolon: write two sentences")
    for match in PASSIVE.finditer(text):
        phrase = " ".join(match.group().split())
        add(match.start(), "V5", f'passive voice with an agent "{phrase}": make the agent the subject')
    _term_problems(text, path.startswith("core/"), glossary, add)
    return problems


def read_text(root: Path, path: str) -> str:
    """A file's text, or an InputError when it is outside root, missing, not a regular file, too large, or not UTF-8."""
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        msg = f"ERROR {path}: outside the repository"
        raise InputError(msg)
    try:
        if not resolved.exists():
            msg = f"ERROR {path}: no such file"
            raise InputError(msg)
        if not resolved.is_file():
            msg = f"ERROR {path}: not a regular file"
            raise InputError(msg)
        if resolved.stat().st_size > MAX_BYTES:
            msg = f"ERROR {path}: larger than {MAX_BYTES} bytes"
            raise InputError(msg)
        return resolved.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        msg = f"ERROR {path}: not UTF-8"
        raise InputError(msg) from None
    except OSError as error:
        msg = f"ERROR {path}: {error.strerror}"
        raise InputError(msg) from None


MIN_TABLE_COLUMNS = 2  # a glossary row must hold a term column and a meaning column


def load_glossary(root: Path) -> frozenset[str]:
    """The case-folded terms of the repository glossary; empty when the file is absent."""
    if not (root / GLOSSARY).is_file():
        return frozenset()
    terms: set[str] = set()
    header = True
    fence = ""
    for number, line in enumerate(read_text(root, GLOSSARY).splitlines(), 1):
        stripped = line.strip()
        if fence:
            fence = "" if stripped.startswith(fence) else fence
            continue
        if match := FENCE.match(line):
            fence, header = match.group(1), True
            continue
        if not stripped.startswith("|"):
            header = True
            continue
        if TABLE_DELIMITER.match(line):
            continue
        if header:
            header = False
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        term = " ".join(cells[0].replace("`", "").replace("*", "").casefold().split())
        if not term or len(cells) < MIN_TABLE_COLUMNS or not cells[1]:
            msg = f"ERROR {GLOSSARY}: row {number} needs a term and a meaning"
            raise InputError(msg)
        if term in terms:
            msg = f"ERROR {GLOSSARY}: row {number} lists {term!r} twice"
            raise InputError(msg)
        terms.add(term)
    return frozenset(terms)


def relative(root: Path, path: str) -> str:
    """A named path in normal form, relative to root when it lies under root."""
    normal = Path(os.path.normpath(root / path))
    return normal.relative_to(root).as_posix() if normal.is_relative_to(root) else normal.as_posix()


def full_scope(root: Path) -> list[str]:
    """Every file in the Gate 9 scope, relative to root."""
    found = set(root.glob("core/**/*.md"))
    shared = (root / ".agentic/upstream").resolve()
    if (root / ".agentic").resolve().is_relative_to(shared):
        msg = f"ERROR .agentic/upstream: points at {shared}, which holds this repository's .agentic"
        raise InputError(msg)
    if (root / ".agentic/upstream").is_symlink() and shared.is_relative_to(root):
        msg = f"ERROR .agentic/upstream: points at {shared}, inside this repository"
        raise InputError(msg)
    found |= {
        p for p in root.glob(".agentic/**/*.md")
        if not p.name.endswith(".local.md") and not p.resolve().is_relative_to(shared)
    }
    found |= {p for p in root.glob("docs/**/*.md") if p.relative_to(root).parts[:2] != ("docs", "adr")}
    for readme in root.rglob("README.md"):
        parts = readme.relative_to(root).parts[:-1]
        if not any(part.startswith(".") or part == "agent-artifacts" for part in parts):
            found.add(readme)
    found |= {root / name for name in ("CLAUDE.md", "AGENTS.md") if (root / name).is_file()}
    return sorted(p.relative_to(root).as_posix() for p in found)


def main(argv: list[str] | None = None) -> int:
    """Run the check on the named paths, or on the full scope with none."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None, help="folder to check; default and limit: the current folder")
    parser.add_argument("paths", nargs="*", help="files relative to --root; default: the full scope")
    args = parser.parse_args(argv)
    cwd = Path.cwd().resolve()
    root: Path = (args.root or cwd).resolve()
    if not root.is_relative_to(cwd) or not root.is_dir():
        print(f"ERROR --root {args.root}: not a folder inside the current folder {cwd}", file=sys.stderr)
        return 2
    if not args.paths and not (root / ".agentic").is_dir():
        print(f"ERROR --root {root}: no .agentic folder", file=sys.stderr)
        return 2
    errors: list[str] = []
    problems: list[Problem] = []
    try:
        paths = sorted({relative(root, p) for p in args.paths}) or full_scope(root)
        glossary = load_glossary(root)
    except InputError as error:
        print(error, file=sys.stderr)
        return 2
    for path in paths:
        try:
            text = read_text(root, path)
        except InputError as error:
            errors.append(str(error))
            continue
        for unit in prose_units(text):
            problems.extend(check_unit(path, unit, glossary))
    for problem in sorted(problems, key=lambda p: (p.path, p.line)):
        print(problem)
    for err in errors:
        print(err, file=sys.stderr)
    summary = f"{len(problems)} problems" if problems else "ok"
    if errors:
        summary += f", {len(errors)} input errors"
    print(f"voice check: {len(paths)} files, {summary}")
    return 2 if errors else 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
