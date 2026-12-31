"""Subprocess helpers that clean up model-spawned evaluation process groups."""

from __future__ import annotations

import os
import signal
import subprocess
from typing import Any


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def run_with_timeout(
    argv: list[str],
    *,
    cwd: Any = None,
    env: dict[str, str] | None = None,
    timeout: float = 0,
    **kwargs: Any,
) -> subprocess.CompletedProcess[str]:
    """Run a child in its own session and kill its group on timeout."""
    options: dict[str, Any] = {
        "cwd": cwd,
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "start_new_session": True,
    }
    options.update(kwargs)
    proc = subprocess.Popen(argv, **options)
    try:
        out, err = proc.communicate(
            timeout=timeout if timeout and timeout > 0 else None
        )
    except subprocess.TimeoutExpired as exc:
        partial_out = _text(exc.stdout)
        partial_err = _text(exc.stderr)
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            out, err = proc.communicate()
        out = partial_out + (out or "")
        err = partial_err + (err or "")
        return subprocess.CompletedProcess(
            args=argv,
            returncode=124,
            stdout=out,
            stderr=(err + f"\ncommand timed out after {timeout}s").strip(),
        )
    return subprocess.CompletedProcess(
        args=argv,
        returncode=proc.returncode,
        stdout=out or "",
        stderr=err or "",
    )
