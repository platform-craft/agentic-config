"""Unmodified upstream Aider Polyglot community benchmark runner (up to 126 offline exercises: 39 Go, 34 Python, 27 Rust, 26 C++).

- Copies each exercise verbatim from $BENCH_POLYGLOT_SRC (omitting .meta/ and example solutions)
- Feeds the verbatim upstream .docs/instructions.md (+ introduction.md / instructions.append.md)
- Restores pristine upstream test files before every grading check (anti-cheating)
- Supports --suite full (126 offline exercises) or --suite slice18, --parallel N concurrency, and auto-resume
"""

import argparse
import concurrent.futures
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

try:
    from . import scoring
    from .process import run_with_timeout
except ImportError:
    import scoring
    from process import run_with_timeout

REPO_ROOT = Path(__file__).resolve().parents[3]
LAUNCH_SCRIPT = REPO_ROOT / "model-reportcard" / "harness" / "pi" / "launch.py"
_OPENCODE_TMP = Path(tempfile.gettempdir()) / "opencode"
TMP_BASE = _OPENCODE_TMP / "polyglot-community"
DEFAULT_ITER_TIMEOUT_S = 1200
_EVAL_VERSION = 2


@dataclass(frozen=True)
class PolyExercise:
    lang: str
    slug: str

    @property
    def id(self) -> str:
        return f"{self.lang}-{self.slug}"


SLICE_18: tuple[PolyExercise, ...] = (
    PolyExercise("rust", "doubly-linked-list"),
    PolyExercise("rust", "xorcism"),
    PolyExercise("rust", "macros"),
    PolyExercise("rust", "forth"),
    PolyExercise("rust", "react"),
    PolyExercise("rust", "poker"),
    PolyExercise("python", "sgf-parsing"),
    PolyExercise("python", "zebra-puzzle"),
    PolyExercise("python", "dominoes"),
    PolyExercise("python", "pov"),
    PolyExercise("python", "paasio"),
    PolyExercise("python", "rest-api"),
    PolyExercise("cpp", "zebra-puzzle"),
    PolyExercise("cpp", "knapsack"),
    PolyExercise("cpp", "linked-list"),
    PolyExercise("cpp", "parallel-letter-frequency"),
    PolyExercise("cpp", "circular-buffer"),
    PolyExercise("cpp", "binary-search-tree"),
)


HARD_24: tuple[PolyExercise, ...] = (
    *SLICE_18,
    PolyExercise("go", "forth"),
    PolyExercise("go", "poker"),
    PolyExercise("go", "zebra-puzzle"),
    PolyExercise("go", "dominoes"),
    PolyExercise("go", "react"),
    PolyExercise("go", "paasio"),
)


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_pi_bin() -> str:
    bins = sorted(glob.glob("/nix/store/*-pi-1.10.0/bin"))
    if not bins:
        msg = "pi-1.10.0 not found in /nix/store"
        raise RuntimeError(msg)
    return bins[-1]


def resolve_go_bin() -> str:
    bins = sorted(
        p for p in glob.glob("/nix/store/*-go-1.*/bin") if os.path.isfile(f"{p}/go")
    )
    if not bins:
        msg = "go not found in /nix/store"
        raise RuntimeError(msg)
    return bins[-1]


def resolve_polyglot_src() -> Path:
    if os.environ.get("BENCH_POLYGLOT_SRC"):
        return Path(os.environ["BENCH_POLYGLOT_SRC"])
    out = subprocess.check_output(
        [
            "nix",
            "develop",
            ".#bench-external",
            "--command",
            "bash",
            "-c",
            'echo -n "$BENCH_POLYGLOT_SRC"',
        ],
        cwd=REPO_ROOT,
        text=True,
    ).strip()
    return Path(out)


def _discover_rust_offline(poly_src: Path) -> list[PolyExercise]:
    exercises: list[PolyExercise] = []
    for d in sorted((poly_src / "rust" / "exercises" / "practice").iterdir()):
        if not d.is_dir():
            continue
        ct = (d / "Cargo.toml").read_text(encoding="utf-8")
        secs = re.split(r"^\[", ct, flags=re.MULTILINE)
        deps = ""
        for sec in secs:
            if sec.startswith(("dependencies]", "dev-dependencies]")):
                deps += "\n".join(
                    line.strip()
                    for line in sec.splitlines()[1:]
                    if line.strip() and not line.strip().startswith("#")
                )
        if not deps.strip():
            exercises.append(PolyExercise("rust", d.name))
    return exercises


def _discover_go_offline(poly_src: Path) -> list[PolyExercise]:
    exercises: list[PolyExercise] = []
    for d in sorted((poly_src / "go" / "exercises" / "practice").iterdir()):
        if not d.is_dir():
            continue
        gm = (d / "go.mod").read_text(encoding="utf-8") if (d / "go.mod").exists() else ""
        if "require " not in gm and "require(" not in gm:
            exercises.append(PolyExercise("go", d.name))
    return exercises


def discover_full_offline(poly_src: Path) -> list[PolyExercise]:
    exercises: list[PolyExercise] = []
    exercises.extend(_discover_rust_offline(poly_src))
    exercises.extend(
        PolyExercise("python", d.name)
        for d in sorted((poly_src / "python" / "exercises" / "practice").iterdir())
        if d.is_dir()
    )
    exercises.extend(
        PolyExercise("cpp", d.name)
        for d in sorted((poly_src / "cpp" / "exercises" / "practice").iterdir())
        if d.is_dir()
    )
    exercises.extend(_discover_go_offline(poly_src))
    return exercises


def seed_exercise(poly_src: Path, ex: PolyExercise, ws: Path) -> str:
    src = poly_src / ex.lang / "exercises" / "practice" / ex.slug
    shutil.copytree(
        src,
        ws,
        ignore=shutil.ignore_patterns(
            ".meta",
            "example.rs",
            "example.py",
            "example.cpp",
            "example.h",
            "example.go",
        ),
    )
    for root, _, files in os.walk(ws):
        os.chmod(root, 0o700)
        for f in files:
            os.chmod(Path(root) / f, 0o644)

    parts: list[str] = []
    for fname in ("introduction.md", "instructions.md", "instructions.append.md"):
        fp = ws / ".docs" / fname
        if fp.exists():
            parts.append(fp.read_text(encoding="utf-8").strip())
    instructions = "\n\n".join(parts)
    if ex.lang == "rust":
        instructions += "\n\nImplement the solution in `src/lib.rs` (and modules if needed) so `cargo test --offline -- --include-ignored` passes."
    elif ex.lang == "python":
        instructions += '\n\nImplement the solution in the exercise Python module so `python3 -m unittest discover -p "*_test.py"` passes.'
    elif ex.lang == "cpp":
        instructions += "\n\nImplement the solution in the exercise C++ header/source files so `cmake -DEXERCISM_RUN_ALL_TESTS=1 -B build && cmake --build build` passes."
    elif ex.lang == "go":
        instructions += "\n\nImplement the solution in the exercise Go package so `go test ./...` passes."
    return instructions


def apply_reference_solution(poly_src: Path, ex: PolyExercise, ws: Path) -> list[str]:
    meta = poly_src / ex.lang / "exercises" / "practice" / ex.slug / ".meta"
    copied: list[str] = []
    if ex.lang == "python":
        source = meta / "example.py"
        if source.is_file():
            candidates = sorted(
                path for path in ws.glob("*.py") if not path.name.endswith("_test.py")
            )
            target = (
                candidates[0] if candidates else ws / f"{ex.slug.replace('-', '_')}.py"
            )
            target.write_bytes(source.read_bytes())
            copied.append(str(target.relative_to(ws)))
    elif ex.lang == "rust":
        source = meta / "example.rs"
        if source.is_file():
            target = ws / "src" / "lib.rs"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
            copied.append(str(target.relative_to(ws)))
    elif ex.lang == "go":
        source = meta / "example.go"
        if source.is_file():
            candidates = sorted(
                path for path in ws.glob("*.go") if not path.name.endswith("_test.go")
            )
            target = candidates[0] if candidates else ws / f"{ex.slug}.go"
            target.write_bytes(source.read_bytes())
            copied.append(str(target.relative_to(ws)))
    else:
        for ext in (".h", ".cpp"):
            source = meta / f"example{ext}"
            if source.is_file():
                candidates = sorted(ws.glob(f"*{ext}"))
                target = candidates[0] if candidates else ws / f"{ex.slug}{ext}"
                target.write_bytes(source.read_bytes())
                copied.append(str(target.relative_to(ws)))
    return copied


def run_eval(
    ex: PolyExercise, ws: Path, timeout: int = 180,
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if ex.lang == "rust":
        argv = [
            "nix",
            "develop",
            ".#bench-rust",
            "--command",
            "bash",
            "-c",
            f'cd "{ws}" && cargo test --offline -- --include-ignored',
        ]
        run_env = env
    elif ex.lang == "python":
        argv = [
            "nix",
            "develop",
            ".#bench-python",
            "--command",
            "bash",
            "-c",
            f'cd "{ws}" && python3 -m unittest discover -p *_test.py',
        ]
        run_env = env
    elif ex.lang == "go":
        env["PATH"] = f"{resolve_go_bin()}:{env.get('PATH', '')}"
        env["GOPATH"] = str(_OPENCODE_TMP / "gopath")
        env["GOCACHE"] = str(_OPENCODE_TMP / "gocache")
        argv = ["bash", "-c", f'cd "{ws}" && go test -v ./...']
        run_env = env
    else:
        if ws.is_symlink() or any(p.is_symlink() for p in ws.rglob("*")):
            return subprocess.CompletedProcess(["cmake"], 1, "", "FAIL-CLOSED: symlink in candidate C++ workspace")
        with tempfile.TemporaryDirectory(prefix="poly-cpp-eval-") as eval_tmp:
            src_dir, build_dir = Path(eval_tmp) / "src", Path(eval_tmp) / "build"
            shutil.copytree(ws, src_dir, ignore=shutil.ignore_patterns("build", "CMakeCache.txt", "CMakeFiles"))
            cmd = f"cmake -DEXERCISM_RUN_ALL_TESTS=1 -S {shlex.quote(str(src_dir))} -B {shlex.quote(str(build_dir))} && cmake --build {shlex.quote(str(build_dir))}"
            return run_with_timeout(["nix", "develop", ".#bench-external", "--command", "bash", "-c", cmd], cwd=REPO_ROOT, env=env, timeout=timeout)
    return run_with_timeout(
        argv,
        cwd=REPO_ROOT,
        env=run_env,
        timeout=timeout,
    )


def parse_test_results(lang: str, output: str, exit_code: int) -> dict[str, object]:
    """Extract deterministic passed/failed test counts from upstream output."""
    passed = 0
    failed = 0
    found = False
    if lang == "rust":
        for match in re.finditer(
            r"test result: \w+\. (\d+) passed; (\d+) failed;", output,
        ):
            passed += int(match.group(1))
            failed += int(match.group(2))
            found = True
    elif lang == "python":
        match = re.search(r"Ran (\d+) tests? in", output)
        if match:
            total = int(match.group(1))
            fail_match = re.search(r"FAILED \(([^)]*)\)", output)
            failures = 0
            errors = 0
            if fail_match:
                f_m = re.search(r"failures=(\d+)", fail_match.group(1))
                e_m = re.search(r"errors=(\d+)", fail_match.group(1))
                failures = int(f_m.group(1)) if f_m else 0
                errors = int(e_m.group(1)) if e_m else 0
            matched_failed = failures + errors
            passed = max(0, total - matched_failed)
            failed = matched_failed
            found = True
    elif lang == "go":
        passed = len(re.findall(r"(?m)^--- PASS:", output))
        failed = len(re.findall(r"(?m)^--- FAIL:", output))
        found = bool(re.search(r"(?m)^--- (?:PASS|FAIL):", output))
    else:
        match = re.search(r"test cases: (\d+) \| (\d+) passed \| (\d+) failed", output)
        if match:
            passed = int(match.group(2))
            failed = int(match.group(3))
            found = True
        else:
            match = re.search(
                r"All tests passed \((\d+) assertions in (\d+) test cases\)", output,
            )
            if match:
                passed = int(match.group(2))
                failed = 0
                found = True
    total = passed + failed
    if not found and exit_code == 0:
        # Some harnesses emit only a success exit; keep zero total so this is
        # flagged rather than manufactured as a full pass.
        total = 0
    return {"passed": passed, "failed": failed, "total": total, "parsed": found}


def classify_iteration(
    lang: str,
    *,
    launch_rc: int,
    launch_status: object,
    stop_reason: object,
    eval_rc: int,
    eval_output: str,
) -> dict[str, object]:
    """Combine launch status and deterministic test output into one outcome."""
    counts = parse_test_results(lang, eval_output, eval_rc)
    launch_completed = (
        launch_rc == 0 and launch_status == "completed" and stop_reason != "error"
    )
    if launch_status in ("launch-timeout", "turn-limit"):
        return {
            "counts": counts,
            "eval_rc": eval_rc,
            "outcome": "non_convergence",
            "pass": False,
        }
    if not launch_completed:
        return {
            "counts": counts,
            "eval_rc": eval_rc,
            "outcome": "infrastructure_failure",
            "pass": False,
        }
    ok = (
        eval_rc == 0
        and bool(counts["parsed"])
        and int(counts["total"]) > 0
        and int(counts["failed"]) == 0
    )
    return {
        "counts": counts,
        "eval_rc": eval_rc,
        "outcome": "solved" if ok else "failed_checks",
        "pass": ok,
    }


def apply_expected_count(
    result: dict[str, object], expected_count: int | None,
) -> dict[str, object]:
    if expected_count is None:
        return result
    if expected_count <= 0:
        result["outcome"] = "infrastructure_failure"
        result["pass"] = False
        return result
    counts = result["counts"]
    if not isinstance(counts, dict):
        msg = "expected counts to be a dict"
        raise TypeError(msg)
    eval_rc = int(result.get("eval_rc") or 0)
    if (not bool(counts["parsed"]) and eval_rc == 0) or (bool(counts["parsed"]) and int(counts["total"]) != int(expected_count)):
        result["outcome"] = "infrastructure_failure"
        result["pass"] = False
    return result


def validate_expected_manifest(
    selected: list[PolyExercise], expected_counts: dict[str, int],
) -> list[str]:
    errors: list[str] = []
    for exercise in selected:
        count = expected_counts.get(exercise.id)
        if count is None:
            errors.append(f"missing expected count for {exercise.id}")
        elif count <= 0:
            errors.append(f"non-positive expected count for {exercise.id}: {count}")
    return errors


def _load_cached_polyglot(
    run_out: Path,
    ex: PolyExercise,
    model: str,
    expected_count: int | None,
) -> dict | None:
    if not (run_out / "eval.json").exists():
        return None
    cached = json.loads((run_out / "eval.json").read_text(encoding="utf-8"))
    profile = cached.get("score_profile")
    compatible = (
        cached.get("task") == ex.id
        and cached.get("model") == model
        and cached.get("eval_version") == _EVAL_VERSION
        and isinstance(profile, dict)
        and profile.get("schema_version") == scoring.SCHEMA_VERSION
        and cached.get("execution_mode")
        == os.environ.get("BENCH_EXECUTION_MODE", "unrecorded")
        and cached.get("expected_test_count") == expected_count
    )
    if compatible:
        return cached
    stale = run_out / "eval.stale.json"
    os.replace(run_out / "eval.json", stale)
    print(
        f"polyglot {ex.id}: ignoring incompatible cached eval.json "
        f"(moved to {stale.name})",
        flush=True,
    )
    return None


def _build_polyglot_launch_argv(
    ex: PolyExercise,
    *,
    pfile: Path,
    iter_dir: Path,
    base_url: str,
    model: str,
    ws: Path,
    max_turns: int,
    iter_timeout: int,
) -> list[str]:
    base_argv = [
        str(LAUNCH_SCRIPT),
        "--task",
        str(pfile),
        "--out",
        str(iter_dir),
        "--base-url",
        base_url,
        "--model",
        model,
        "--tools",
        "read,write,edit,bash",
        "--workspace",
        str(ws),
        "--max-turns",
        str(max_turns),
        "--timeout",
        str(iter_timeout),
        "--max-tokens",
        "32768",
    ]
    if ex.lang == "go":
        return ["python3", *base_argv]
    shell_name = (
        "bench-rust"
        if ex.lang == "rust"
        else ("bench-python" if ex.lang == "python" else "bench-external")
    )
    return ["nix", "develop", f".#{shell_name}", "--command", "python3", *base_argv]


def _snapshot_orig_tests(ws: Path, lang: str) -> dict[str, bytes]:
    test_globs = {
        "rust": ("tests/*.rs",),
        "python": ("*_test.py",),
        "go": ("*_test.go",),
    }.get(lang, ("*_test.cpp", "test/*"))
    return {
        str(tp.relative_to(ws)): tp.read_bytes()
        for g in test_globs
        for tp in ws.glob(g)
        if tp.is_file()
    }


def run_one(
    poly_src: Path,
    ex: PolyExercise,
    run_out: Path,
    base_url: str,
    model: str,
    max_iters: int,
    max_turns: int,
    iter_timeout: int = DEFAULT_ITER_TIMEOUT_S,
    expected_count: int | None = None,
) -> dict:
    if (cached := _load_cached_polyglot(run_out, ex, model, expected_count)) is not None:
        return cached
    TMP_BASE.mkdir(parents=True, exist_ok=True)
    run_out.mkdir(parents=True, exist_ok=True, mode=0o700)
    pi_bin = resolve_pi_bin()
    env = dict(os.environ)
    env["PATH"] = f"{pi_bin}:{env.get('PATH', '')}"
    if ex.lang == "go":
        env["PATH"] = f"{resolve_go_bin()}:{env['PATH']}"
        env["GOPATH"] = str(_OPENCODE_TMP / "gopath")
        env["GOCACHE"] = str(_OPENCODE_TMP / "gocache")

    history = []
    tot_elapsed = tot_reqs = tot_tc = tot_err = tot_in = tot_out = tot_cr = tot_cw = 0
    tot_total = tot_reasoning = tot_dur = 0
    tot_cost = 0.0
    started_utc = utc_now()
    passed = False
    last_tail = ""
    cumulative_wall_ms = 0
    profile_iterations: list[dict[str, object]] = []

    with tempfile.TemporaryDirectory(dir=TMP_BASE, prefix=f"poly-{ex.id}-") as tmp:
        ws = Path(tmp) / ex.slug
        base_prompt = seed_exercise(poly_src, ex, ws)
        orig_tests = _snapshot_orig_tests(ws, ex.lang)

        feedback = ""
        for it in range(1, max_iters + 1):
            iter_start = time.monotonic()
            iter_dir = run_out / f"iter-{it}"
            iter_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
            prompt_body = base_prompt
            if feedback:
                prompt_body += f"\n\n## Repair Iteration {it}/{max_iters}\nPrevious attempt failed upstream tests:\n```\n{feedback}\n```\n"
            pfile = Path(tmp) / f"prompt-{it}.md"
            pfile.write_text(
                f"# {ex.id}\n\nDimension: polyglot-{ex.lang}\n## Candidate\n\n{prompt_body}\n\n## Grading\n\n1. Auto.\n2. Auto.\n3. Auto.\n4. Auto.\n",
                encoding="utf-8",
            )
            argv = _build_polyglot_launch_argv(
                ex,
                pfile=pfile,
                iter_dir=iter_dir,
                base_url=base_url,
                model=model,
                ws=ws,
                max_turns=max_turns,
                iter_timeout=iter_timeout,
            )
            rc = subprocess.run(
                argv, cwd=REPO_ROOT, env=env, stdin=subprocess.DEVNULL, check=False,
            ).returncode
            md = (
                json.loads((iter_dir / "metadata.json").read_text(encoding="utf-8"))
                if (iter_dir / "metadata.json").exists()
                else {}
            )
            launch_status = md.get("status") if md else "missing-metadata"
            tot_elapsed += int(md.get("elapsed_ms") or 0)
            tot_reqs += int(md.get("turns") or 0)
            tot_tc += int(md.get("tool_calls") or 0)
            tot_err += int(md.get("tool_errors") or 0)
            tot_in += int(md.get("input_tokens") or 0)
            tot_out += int(md.get("output_tokens") or 0)
            tot_cr += int(md.get("cache_read_tokens") or 0)
            tot_cw += int(md.get("cache_write_tokens") or 0)
            tot_total += int(md.get("total_tokens") or 0)
            tot_reasoning += int(md.get("reasoning_tokens") or 0)
            tot_dur += int(md.get("duration_ms") or 0)
            tot_cost += float(md.get("cost_usd") or 0.0)

            for rel, content in orig_tests.items():
                (ws / rel).write_bytes(content)
            ev_res = run_eval(ex, ws)
            ev_output = ev_res.stdout + "\n" + ev_res.stderr
            stop_reason = md.get("stop_reason")
            classified = apply_expected_count(
                classify_iteration(
                    ex.lang,
                    launch_rc=rc,
                    launch_status=launch_status,
                    stop_reason=stop_reason,
                    eval_rc=ev_res.returncode,
                    eval_output=ev_output,
                ),
                expected_count,
            )
            counts = classified["counts"]
            outcome = str(classified["outcome"])
            ok = bool(classified["pass"])
            if outcome == "infrastructure_failure" and expected_count is not None:
                last_tail = (
                    f"upstream test count {counts['total']} != expected "
                    f"{expected_count}\n" + last_tail
                )[-1500:]
            last_tail = ev_output.strip()[-1500:]
            iter_wall_ms = int((time.monotonic() - iter_start) * 1000)
            cumulative_wall_ms += iter_wall_ms
            progress = {
                "upstream_tests": {
                    "passed": int(counts["passed"]),
                    "total": int(counts["total"]),
                    "credit": round(int(counts["passed"]) / int(counts["total"]), 4)
                    if int(counts["total"]) > 0
                    else 0.0,
                },
            }
            profile_iterations.append(
                {
                    "iter": it,
                    "requirement_progress": progress,
                    "integrity_ok": True,
                    "outcome": outcome,
                    "pass": ok,
                    "elapsed_ms": iter_wall_ms,
                    "cumulative_elapsed_ms": cumulative_wall_ms,
                },
            )
            history.append(
                {
                    "iter": it,
                    "pass": ok,
                    "outcome": outcome,
                    "exit_code": ev_res.returncode,
                    "eval_exit_code": ev_res.returncode,
                    "tests_passed": int(counts["passed"]),
                    "tests_total": int(counts["total"]),
                    "requirement_progress": progress,
                    "turns": int(md.get("turns") or 0),
                    "tool_calls": int(md.get("tool_calls") or 0),
                    "reqs": int(md.get("turns") or 0),
                    "elapsed_ms": int(md.get("elapsed_ms") or 0),
                    "wall_ms": iter_wall_ms,
                    "cumulative_wall_ms": cumulative_wall_ms,
                    "cost_usd": float(md.get("cost_usd") or 0.0),
                    "launch_rc": rc,
                    "launch_status": launch_status,
                    "stop_reason": stop_reason,
                    "timeout_s": iter_timeout,
                },
            )
            print(
                f"polyglot {ex.id:34s} iter {it}/{max_iters}: pass={ok} turns={md.get('turns', 0)} {int(md.get('elapsed_ms') or 0) / 1000:.1f}s status={launch_status}",
                flush=True,
            )
            if ok:
                passed = True
                break
            if outcome in {"infrastructure_failure", "integrity_violation"}:
                break
            feedback = last_tail

    finished_utc = utc_now()
    agg_md = {
        "task": ex.id,
        "lang": ex.lang,
        "model": model,
        "base_url": base_url,
        "started_utc": started_utc,
        "finished_utc": finished_utc,
        "elapsed_ms": tot_elapsed,
        "duration_ms": tot_dur,
        "turns": tot_reqs,
        "tool_calls": tot_tc,
        "tool_errors": tot_err,
        "input_tokens": tot_in,
        "output_tokens": tot_out,
        "reasoning_tokens": tot_reasoning,
        "cache_read_tokens": tot_cr,
        "cache_write_tokens": tot_cw,
        "total_tokens": tot_total,
        "cost_usd": round(tot_cost, 6),
        "iters": len(history),
        "repair_cycles": max(0, len(history) - 1),
        "iteration_timeout_s": iter_timeout,
    }
    (run_out / "metadata.json").write_text(
        json.dumps(agg_md, indent=2) + "\n", encoding="utf-8",
    )
    rec = {
        "task": ex.id,
        "lang": ex.lang,
        "model": model,
        "base_url": base_url,
        "source": "aider-polyglot-upstream",
        "fixture_version": "aider-polyglot-upstream",
        "pass": passed,
        "pass_at_1": bool(history and history[0]["pass"]),
        "pass_at_n": passed,
        "iters": len(history),
        "repair_cycles": max(0, len(history) - 1),
        "iteration_budget": max_iters,
        "iteration_timeout_s": iter_timeout,
        "iteration_history": history,
        "hidden_passed": int(history[-1].get("tests_passed", 0)) if history else 0,
        "hidden_total": int(history[-1].get("tests_total", 0)) if history else 0,
        "auto_score": round(
            (
                int(history[-1].get("tests_passed", 0))
                / int(history[-1].get("tests_total", 1))
            )
            if history and int(history[-1].get("tests_total", 0)) > 0
            else 0.0,
            4,
        ),
        "outcome": history[-1].get("outcome", "not_run") if history else "not_run",
        "execution_mode": os.environ.get("BENCH_EXECUTION_MODE", "unrecorded"),
        "host": os.environ.get("BENCH_HOST", "unrecorded"),
        "run_id": os.environ.get("BENCH_RUN_ID", "unrecorded"),
        "server_version": os.environ.get("BENCH_SERVER_VERSION", "").strip() or "unrecorded",
        "eval_version": 2,
        "expected_test_count": expected_count,
    }
    profile = scoring.summarize_run(
        profile_iterations,
        max_iters=max_iters,
        task_kind="polyglot",
        elapsed_ms=cumulative_wall_ms,
        telemetry={
            "turns": tot_reqs,
            "tool_calls": tot_tc,
            "total_tokens": tot_total,
            "cost_usd": round(tot_cost, 6),
        },
    )
    scoring.add_profile_fields(rec, profile)
    (run_out / "eval.json").write_text(
        json.dumps(rec, indent=2) + "\n", encoding="utf-8",
    )
    return rec


def _verify_polyglot_seeds(poly_src: Path, selected: list[PolyExercise]) -> int:
    TMP_BASE.mkdir(parents=True, exist_ok=True)
    bad = 0
    unverified = 0
    verified = 0
    for e in selected:
        with tempfile.TemporaryDirectory(
            dir=TMP_BASE, prefix=f"verify-seed-{e.id}-",
        ) as tmp:
            ws = Path(tmp) / e.slug
            seed_exercise(poly_src, e, ws)
            seed_res = run_eval(e, ws, timeout=180)
        with tempfile.TemporaryDirectory(
            dir=TMP_BASE, prefix=f"verify-ref-{e.id}-",
        ) as tmp:
            ws = Path(tmp) / e.slug
            seed_exercise(poly_src, e, ws)
            copied = apply_reference_solution(poly_src, e, ws)
            if not copied:
                unverified += 1
                print(f"UNVERIFIED {e.id:34s} no reference solution")
                continue
            ref_res = run_eval(e, ws, timeout=180)
        if seed_res.returncode == 0 or ref_res.returncode != 0:
            bad += 1
            print(
                f"BAD  {e.id:34s} seed_exit={seed_res.returncode} "
                f"reference_exit={ref_res.returncode}",
            )
        else:
            verified += 1
            print(f"OK   {e.id:34s} seed_fail reference_pass")
    print(
        f"Verified {verified}/{len(selected)} exercises; "
        f"bad={bad} unverified={unverified}",
    )
    return 0 if bad == 0 and unverified == 0 else 1


def _load_expected_counts(
    manifest_path: Path | None,
    selected: list[PolyExercise],
) -> dict[str, int] | None:
    expected_counts: dict[str, int] = {}
    if not manifest_path:
        return expected_counts
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for eid, info in (manifest.get("reference_counts") or {}).items():
        if isinstance(info, dict) and isinstance(info.get("count"), int):
            expected_counts[str(eid)] = int(info["count"])
    manifest_errors = validate_expected_manifest(selected, expected_counts)
    if manifest_errors:
        print(
            "expected manifest invalid: " + "; ".join(manifest_errors),
            file=sys.stderr,
        )
        return None
    return expected_counts


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--suite", choices=["full", "hard24", "slice18"], default="full")
    p.add_argument("--list", action="store_true")
    p.add_argument("--verify-seeds", action="store_true")
    p.add_argument("--exercises")
    p.add_argument("--out", type=Path)
    p.add_argument("--base-url")
    p.add_argument("--model")
    p.add_argument("--max-iters", type=int, default=5)
    p.add_argument("--max-turns", type=int, default=0)
    p.add_argument("--iter-timeout", type=int, default=DEFAULT_ITER_TIMEOUT_S)
    p.add_argument("--parallel", type=int, default=1)
    p.add_argument("--expected-manifest", type=Path)
    args = p.parse_args()
    poly_src = resolve_polyglot_src()
    pool = (
        discover_full_offline(poly_src)
        if args.suite == "full"
        else (list(HARD_24) if args.suite == "hard24" else list(SLICE_18))
    )
    by_id = {e.id: e for e in pool}
    selected = (
        [by_id[n.strip()] for n in args.exercises.split(",") if n.strip()]
        if args.exercises
        else pool
    )
    if args.list:
        by_lang: dict[str, int] = {}
        for e in selected:
            by_lang[e.lang] = by_lang.get(e.lang, 0) + 1
        print(f"Total exercises: {len(selected)} -> {by_lang}")
        return 0
    if args.verify_seeds:
        return _verify_polyglot_seeds(poly_src, selected)
    if not (args.out and args.base_url and args.model):
        msg = "--out, --base-url, and --model are required unless --list or --verify-seeds is set"
        raise SystemExit(msg)
    expected_counts = _load_expected_counts(args.expected_manifest, selected)
    if expected_counts is None:
        return 2

    def expected_for(exercise: PolyExercise) -> int | None:
        return expected_counts.get(exercise.id) if args.expected_manifest else None

    if args.parallel <= 1:
        for e in selected:
            run_one(
                poly_src,
                e,
                (args.out / e.id).resolve(),
                args.base_url,
                args.model,
                args.max_iters,
                args.max_turns,
                args.iter_timeout,
                expected_for(e),
            )
    else:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=args.parallel,
        ) as ex_pool:
            futs = [
                ex_pool.submit(
                    run_one,
                    poly_src,
                    e,
                    (args.out / e.id).resolve(),
                    args.base_url,
                    args.model,
                    args.max_iters,
                    args.max_turns,
                    args.iter_timeout,
                    expected_for(e),
                )
                for e in selected
            ]
            for f in concurrent.futures.as_completed(futs):
                f.result()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
