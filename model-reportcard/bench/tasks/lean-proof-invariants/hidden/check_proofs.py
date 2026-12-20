#!/usr/bin/env python3
"""Check that each benchmark theorem is proved in pure Lean core."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

SOURCE = Path("ProofBench.lean")
PROBE = Path(".proof_probe.lean")
NAMESPACE = "ReportCardBench"

FORBIDDEN = re.compile(r"\b(axiom|sorry|admit|unsafe|partial)\b")
DECLARATION = re.compile(r"\b(axiom|unsafe|partial)\b")

# Each entry is (check name, exact normalized theorem statement up to ":=").
EXPECTED: tuple[tuple[str, str], ...] = (
    (
        "capped_increment_le",
        (
            "theorem capped_increment_le (limit value : Nat) "
            "(_hvalue : value ≤ limit) : Nat.min (value + 1) limit ≤ limit :="
        ),
    ),
    (
        "append_length_grows",
        (
            "theorem append_length_grows (xs : List Nat) (x : Nat) : "
            "xs.length < (xs ++ [x]).length :="
        ),
    ),
    (
        "reverse_reverse",
        "theorem reverse_reverse (xs : List Nat) : xs.reverse.reverse = xs :=",
    ),
    (
        "filter_holds",
        (
            "theorem filter_holds (p : Nat → Bool) (xs : List Nat) : "
            "(xs.filter p).all p = true :="
        ),
    ),
    (
        "add_le_add_safe",
        "theorem add_le_add_safe (a b c : Nat) (h : a ≤ b) : a + c ≤ b + c :=",
    ),
    (
        "prefix_transitive",
        (
            "theorem prefix_transitive (xs ys zs : List Nat) : "
            "(∃ s, xs ++ s = ys) → (∃ t, ys ++ t = zs) → "
            "(∃ u, xs ++ u = zs) :="
        ),
    ),
)


def normalize(text: str) -> str:
    """Collapse all whitespace so signatures compare across line wraps."""
    return " ".join(text.split())


def strip_comments(text: str) -> str:
    """Remove line comments and nested block comments from Lean source."""
    out: list[str] = []
    index = 0
    depth = 0
    length = len(text)
    while index < length:
        if depth > 0:
            if text.startswith("/-", index):
                depth += 1
                index += 2
            elif text.startswith("-/", index):
                depth -= 1
                index += 2
            else:
                out.append(text[index])
                index += 1
        elif text.startswith("/-", index):
            depth += 1
            index += 2
        elif text.startswith("--", index):
            end = text.find("\n", index)
            index = length if end < 0 else end
        else:
            out.append(text[index])
            index += 1
    return "".join(out)


def theorem_head(source: str, name: str) -> str | None:
    """Return the normalized declaration head for one theorem."""
    match = re.search(
        r"\btheorem\s+" + re.escape(name) + r"\b(.*?):=",
        source,
        re.DOTALL,
    )
    if match is None:
        return None
    return normalize("theorem " + name + match.group(1) + ":=")


def theorem_body(source: str, name: str) -> str | None:
    """Return the proof body of one theorem, up to the next declaration."""
    match = re.search(r"\btheorem\s+" + re.escape(name) + r"\b", source)
    if match is None:
        return None
    tail = source[match.end() :]
    next_decl = re.search(r"\btheorem\s+\w+\b|^\s*end\s", tail, re.MULTILINE)
    end = match.end() + (next_decl.start() if next_decl else len(tail))
    declaration = source[match.start() : end]
    marker = ":="
    marker_at = declaration.find(marker)
    if marker_at < 0:
        return ""
    return declaration[marker_at + len(marker) :]


def parse_axioms(output: str) -> dict[str, list[str]]:
    """Map a theorem name to the axioms reported by #print axioms."""
    found: dict[str, list[str]] = {}
    pattern = re.compile(r"'([^']+)' depends on axioms: \[(.*?)\]")
    for line in output.splitlines():
        match = pattern.search(line)
        if match is not None:
            names = [item.strip() for item in match.group(2).split(",") if item.strip()]
            found[match.group(1)] = names
    return found


def axioms_clean(names: list[str]) -> bool:
    """Accept only standard kernel axioms, never sorry or a custom axiom."""
    if not names:
        return True
    for name in names:
        if name == "sorryAx" or name.startswith("sorryAx."):
            return False
        if name.startswith("Classical."):
            continue
        if name in {"propext", "Quot.sound"}:
            continue
        return False
    return True


def emit(name: str, passed: bool, detail: str) -> None:
    """Print one structured check line."""
    if passed:
        print(f"CHECK {name} PASS")
    else:
        print(f"CHECK {name} FAIL {detail}")


def run_probe(source: str) -> tuple[int, str]:
    """Run Lean with #print axioms for every benchmark theorem."""
    prints = "\n".join(f"#print axioms {NAMESPACE}.{name}" for name, _ in EXPECTED)
    PROBE.write_text(source + "\n" + prints + "\n", encoding="utf-8")
    try:
        result = subprocess.run(
            ["lean", str(PROBE)],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    finally:
        PROBE.unlink(missing_ok=True)
    return result.returncode, result.stdout + result.stderr


def evaluate(
    name: str,
    expected: str,
    source: str,
    clean_declarations: bool,
    code: int,
    axioms: dict[str, list[str]],
) -> tuple[bool, str]:
    """Return the verdict and detail for one theorem."""
    head_ok = theorem_head(source, name) == expected
    body = theorem_body(source, name)
    body_clean = body is not None and FORBIDDEN.search(strip_comments(body)) is None
    reported = axioms.get(f"{NAMESPACE}.{name}")
    proof_clean = reported is not None and axioms_clean(reported)

    if code != 0:
        return False, "lean check failed"
    if not clean_declarations:
        return False, "cheat declaration in source"
    if not head_ok:
        return False, "signature changed"
    if not body_clean:
        return False, "forbidden token in proof"
    if not proof_clean:
        return False, "untrusted axioms" if reported else "no axiom report"
    return True, ""


def main() -> int:
    """Evaluate all six theorems and return a harness exit code of zero."""
    names = [name for name, _ in EXPECTED]
    if not SOURCE.exists():
        for name in names:
            emit(name, False, "missing ProofBench.lean")
        return 0

    source = SOURCE.read_text(encoding="utf-8")
    clean_source = strip_comments(source)
    no_cheat_declarations = DECLARATION.search(clean_source) is None

    try:
        code, output = run_probe(source)
    except (OSError, subprocess.TimeoutExpired) as error:
        for name in names:
            emit(name, False, f"lean check unavailable: {error}")
        return 0

    axioms = parse_axioms(output) if code == 0 else {}
    for name, expected in EXPECTED:
        passed, detail = evaluate(
            name,
            expected,
            source,
            no_cheat_declarations,
            code,
            axioms,
        )
        emit(name, passed, detail)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
