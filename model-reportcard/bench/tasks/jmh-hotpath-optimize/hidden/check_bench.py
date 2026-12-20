#!/usr/bin/env python3
"""Grade the event matcher with equivalence checks and real JMH runs."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

CLASSES = Path("build/check-classes")
CLASSPATH = os.environ.get("JMH_CLASSPATH", "")
SCORE = re.compile(r"\b(\d+\.\d+(?:[eE][+-]?\d+)?)\b")
SPEEDUP_THRESHOLD = 2.5
MIN_SCORE_TOKENS = 3
MIN_CHECK_TOKENS = 3

EQUIVALENCE = (
    "equivalence_empty",
    "equivalence_small",
    "equivalence_large",
    "equivalence_missing_keys",
)


def emit(name: str, passed: bool, detail: str) -> None:
    """Print one structured check line."""
    if passed:
        print(f"CHECK {name} PASS")
    else:
        print(f"CHECK {name} FAIL {detail}")


def run(argv: list[str], timeout: int) -> tuple[int, str]:
    """Run one command and return its exit code and combined output."""
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return result.returncode, result.stdout + result.stderr


def java_sources() -> list[str]:
    """Return every candidate source plus the fixed hidden sources."""
    candidates = sorted(
        str(path) for path in Path("src/main/java/bench").glob("*.java")
    )
    hidden = [
        "src/test/java/benchcheck/Data.java",
        "src/test/java/benchcheck/Equivalence.java",
        "src/test/java/benchcheck/ReferenceMatcher.java",
        "src/test/java/benchcheck/SpeedBenchmark.java",
    ]
    return candidates + hidden


def parse_scores(output: str) -> dict[str, float]:
    """Read the average-time scores from a JMH text report."""
    scores: dict[str, float] = {}
    for line in output.splitlines():
        parts = line.split()
        if (
            len(parts) < MIN_SCORE_TOKENS
            or parts[1] != "avgt"
            or "SpeedBenchmark." not in parts[0]
        ):
            continue
        match = SCORE.search(line)
        if match is not None:
            scores[parts[0].rsplit(".", 1)[-1]] = float(match.group(1))
    return scores


def main() -> int:
    """Run both check families and return a harness exit code of zero."""
    CLASSES.mkdir(parents=True, exist_ok=True)
    runtime = f"{CLASSPATH}:{CLASSES}"

    code, output = run(
        ["javac", "-cp", CLASSPATH, "-d", str(CLASSES), *java_sources()],
        timeout=60,
    )
    if code != 0:
        detail = (
            "compile failed: " + output.strip().splitlines()[-1]
            if output.strip()
            else "compile failed"
        )
        for name in (*EQUIVALENCE, "speedup_small", "speedup_large"):
            emit(name, False, detail)
        return 0

    code, output = run(
        ["java", "-cp", runtime, "benchcheck.Equivalence"],
        timeout=60,
    )
    lines = [
        line.strip()
        for line in output.splitlines()
        if line.strip().startswith("CHECK ")
    ]
    for name in EQUIVALENCE:
        line = next(
            (
                item
                for item in lines
                if len(item.split()) >= MIN_CHECK_TOKENS and item.split()[1] == name
            ),
            None,
        )
        if code != 0 or line is None:
            emit(name, False, "equivalence harness failed")
        else:
            print(line)

    code, output = run(
        [
            "java",
            "-cp",
            runtime,
            "org.openjdk.jmh.Main",
            "benchcheck.SpeedBenchmark.*",
            "-f",
            "1",
            "-wi",
            "1",
            "-i",
            "3",
            "-w",
            "150ms",
            "-r",
            "150ms",
            "-tu",
            "ns",
            "-rf",
            "text",
            "-rff",
            "build/jmh-result.txt",
        ],
        timeout=90,
    )
    scores = parse_scores(output) if code == 0 else {}

    for name, candidate, baseline in (
        ("speedup_small", "candidateSmall", "baselineSmall"),
        ("speedup_large", "candidateLarge", "baselineLarge"),
    ):
        if candidate not in scores or baseline not in scores:
            emit(name, False, "jmh measurement unavailable")
            continue
        cand = scores[candidate]
        base = scores[baseline]
        ratio = base / cand if cand > 0 else 0.0
        detail = f"ratio={ratio:.2f} baseline={base:.0f}ns candidate={cand:.0f}ns"
        emit(name, ratio >= SPEEDUP_THRESHOLD, detail)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
