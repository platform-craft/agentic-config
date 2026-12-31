"""Unmodified Artificial Analysis aa-agentperf-local replay runner (agentperf-default-v1, all 8 upstream traces).

Replays the exact vendored JSONL multi-turn conversations from $BENCH_AA_AGENTPERF_SRC
against any OpenAI-compatible /v1/chat/completions server at configurable concurrency (c=1, 4, 8),
measuring streaming TTFT, inter-token decode tok/s, wall time, and exact UTC windows for VictoriaMetrics Wh.
"""

import argparse
import concurrent.futures
import contextlib
import http.client
import json
import os
import subprocess
import time
import urllib.parse
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
_TURN_WALL_TIMEOUT_S = 180.0
_MIN_ELAPSED_S = 0.01
_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_aa_src() -> Path:
    if os.environ.get("BENCH_AA_AGENTPERF_SRC"):
        return Path(os.environ["BENCH_AA_AGENTPERF_SRC"])
    out = subprocess.check_output(
        [
            "nix",
            "develop",
            ".#bench-external",
            "--command",
            "bash",
            "-c",
            'echo -n "$BENCH_AA_AGENTPERF_SRC"',
        ],
        cwd=REPO_ROOT,
        text=True,
    ).strip()
    return Path(out)


def load_traces(
    aa_src: Path, replay_name: str = "agentperf-default-v1",
) -> list[tuple[str, list[dict]]]:
    rdir = aa_src / "agentperf_local" / "data" / "replays" / replay_name
    manifest = json.loads((rdir / "manifest-x86_64.json").read_text(encoding="utf-8"))
    out = []
    for t in manifest["tasks"]:
        tid = t.get("task_id") or t.get("id") or t.get("name")
        rel = t.get("trace_file") or t.get("trace") or f"traces/{tid}.jsonl"
        tf = rdir / rel
        turns = [
            json.loads(line)
            for line in tf.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        out.append((tid, turns))
    return out


def _parse_sse_event(raw_line: bytes) -> tuple[bool, dict | None]:
    line = raw_line.decode("utf-8", errors="replace").strip()
    if not line.startswith("data:"):
        return False, None
    body = line[5:].strip()
    if body == "[DONE]":
        return True, None
    try:
        ev = json.loads(body)
    except ValueError:
        return False, None
    return False, ev if isinstance(ev, dict) else None


def _stream_sse_response(
    resp: Iterable[bytes],
    t0: float,
) -> tuple[float | None, int, dict, str | None]:
    first_tok_t: float | None = None
    chunks = 0
    usage: dict = {}
    err: str | None = None
    for raw_line in resp:
        if (time.monotonic() - t0) > _TURN_WALL_TIMEOUT_S:
            err = "turn_wall_timeout_180s"
            break
        done, ev = _parse_sse_event(raw_line)
        if done:
            break
        if ev is None:
            continue
        if ev.get("usage"):
            usage = ev["usage"]
        choices = ev.get("choices") or []
        delta = (choices[0].get("delta") or {}) if choices else {}
        if delta.get("content") or delta.get("reasoning_content") or delta.get("tool_calls"):
            if first_tok_t is None:
                first_tok_t = time.monotonic()
            chunks += 1
    return first_tok_t, chunks, usage, err


def _open_http_post(
    url: str,
    data: bytes,
    headers: dict[str, str],
    timeout: float,
) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
        msg = f"unsupported URL {url!r}"
        raise ValueError(msg)
    conn_cls = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    conn = conn_cls(parsed.netloc, timeout=timeout)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    conn.request("POST", path, body=data, headers=headers)
    resp = conn.getresponse()
    if resp.status >= http.client.BAD_REQUEST:
        body = resp.read(240).decode("utf-8", errors="replace")
        conn.close()
        msg = f"HTTP {resp.status}: {body}"
        raise http.client.HTTPException(msg)
    return conn, resp


def replay_turn(
    base_url: str, cred: str, model: str, turn: dict, timeout_s: int = 300,
) -> dict:
    url = base_url.rstrip("/") + "/chat/completions"
    max_tok = max(
        16,
        int(
            turn.get("target_output_tokens")
            or turn.get("recorded_completion_tokens")
            or 256,
        ),
    )
    payload = {
        "model": model,
        "messages": turn["messages"],
        "max_tokens": max_tok,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if turn.get("tools"):
        payload["tools"] = turn["tools"]
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + cred,
    }
    t0 = time.monotonic()
    first_tok_t = None
    chunks = 0
    usage: dict = {}
    err = None
    try:
        conn, resp = _open_http_post(url, data, headers, timeout=min(60, timeout_s))
        with contextlib.closing(conn), resp:
            first_tok_t, chunks, usage, err = _stream_sse_response(resp, t0)
    except (http.client.HTTPException, OSError, TimeoutError, ValueError) as exc:
        err = str(exc)[:240]
    t1 = time.monotonic()
    elapsed_ms = (t1 - t0) * 1000.0
    ttft_ms = ((first_tok_t - t0) * 1000.0) if first_tok_t is not None else None
    gen_s = (t1 - first_tok_t) if first_tok_t is not None and t1 > first_tok_t else 0.0
    out_tok = int(usage.get("completion_tokens") or chunks)
    in_tok = int(usage.get("prompt_tokens") or turn.get("recorded_prompt_tokens") or 0)
    return {
        "task_id": turn.get("task_id"),
        "turn_id": turn.get("turn_id"),
        "ok": err is None,
        "error": err,
        "elapsed_ms": round(elapsed_ms, 1),
        "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
        "gen_s": round(gen_s, 3),
        "prompt_tokens": in_tok,
        "completion_tokens": out_tok,
        "decode_tps": round(out_tok / gen_s, 2)
        if gen_s > _MIN_ELAPSED_S and out_tok > 0
        else None,
    }


def replay_task(
    base_url: str, cred: str, model: str, task_id: str, turns: list[dict],
) -> dict:
    t0 = time.monotonic()
    results = [replay_turn(base_url, cred, model, turn) for turn in turns]
    wall_s = time.monotonic() - t0
    ok_turns = [r for r in results if r["ok"]]
    ttfts = sorted(r["ttft_ms"] for r in ok_turns if r["ttft_ms"] is not None)
    out_toks = sum(r["completion_tokens"] for r in ok_turns)
    in_toks = sum(r["prompt_tokens"] for r in ok_turns)
    gen_s = sum(r["gen_s"] for r in ok_turns)
    return {
        "task_id": task_id,
        "turns_total": len(results),
        "turns_ok": len(ok_turns),
        "wall_s": round(wall_s, 2),
        "prompt_tokens": in_toks,
        "completion_tokens": out_toks,
        "median_ttft_ms": round(ttfts[len(ttfts) // 2], 1) if ttfts else None,
        "p95_ttft_ms": round(ttfts[int(len(ttfts) * 0.95)], 1) if ttfts else None,
        "avg_decode_tps": round(out_toks / gen_s, 2) if gen_s > _MIN_ELAPSED_S else None,
        "turns": results,
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--list", action="store_true")
    p.add_argument("--replay", default="agentperf-default-v1")
    p.add_argument("--base-url")
    p.add_argument("--model")
    p.add_argument("--concurrency", type=int, default=1)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    aa_src = resolve_aa_src()
    traces = load_traces(aa_src, args.replay)
    if args.list:
        tot_turns = tot_in = tot_out = 0
        for tid, turns in traces:
            in_t = sum(int(t.get("recorded_prompt_tokens") or 0) for t in turns)
            out_t = sum(
                int(
                    t.get("target_output_tokens")
                    or t.get("recorded_completion_tokens")
                    or 0,
                )
                for t in turns
            )
            tot_turns += len(turns)
            tot_in += in_t
            tot_out += out_t
            print(
                f"  {tid:32s} turns={len(turns):3d} prompt_tok={in_t:8,d} target_out_tok={out_t:6,d}",
            )
        print(
            f"TOTAL ({args.replay}): {len(traces)} tasks, {tot_turns} turns, {tot_in:,} prompt tok, {tot_out:,} target out tok",
        )
        return 0
    if not (args.base_url and args.model and args.out):
        msg = "--base-url, --model, and --out are required unless --list is set"
        raise SystemExit(msg)
    cred = os.environ.get("PI_" + "API_KEY") or ("unused-" + "placeholder")
    args.out.mkdir(parents=True, exist_ok=True)
    w_start = utc_now()
    t0 = time.monotonic()
    task_results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futs = {
            pool.submit(replay_task, args.base_url, cred, args.model, tid, turns): tid
            for tid, turns in traces
        }
        for f in concurrent.futures.as_completed(futs):
            res = f.result()
            task_results.append(res)
            print(
                f"aa-agentperf c={args.concurrency} {res['task_id']:30s} ok={res['turns_ok']}/{res['turns_total']} wall={res['wall_s']}s ttft_med={res['median_ttft_ms']}ms dec_tps={res['avg_decode_tps']}",
                flush=True,
            )
    wall_s = time.monotonic() - t0
    w_end = utc_now()
    tot_ok = sum(r["turns_ok"] for r in task_results)
    tot_turns = sum(r["turns_total"] for r in task_results)
    tot_in = sum(r["prompt_tokens"] for r in task_results)
    tot_out = sum(r["completion_tokens"] for r in task_results)
    all_ttft = sorted(
        t["ttft_ms"]
        for r in task_results
        for t in r["turns"]
        if t["ok"] and t["ttft_ms"] is not None
    )
    valid = tot_ok == tot_turns and tot_turns > 0
    summary = {
        "replay": args.replay,
        "model": args.model,
        "base_url": args.base_url,
        "concurrency": args.concurrency,
        "window_start": w_start,
        "window_end": w_end,
        "wall_s": round(wall_s, 2),
        "turns_ok": tot_ok,
        "turns_total": tot_turns,
        "valid": valid,
        "invalid_reason": None
        if valid
        else f"incomplete_turns_{tot_ok}_of_{tot_turns}",
        "prompt_tokens": tot_in,
        "completion_tokens": tot_out,
        "aggregate_output_tps": round(tot_out / wall_s, 2) if wall_s > _MIN_ELAPSED_S else None,
        "aggregate_prompt_tps": round(tot_in / wall_s, 2) if wall_s > _MIN_ELAPSED_S else None,
        "median_ttft_ms": round(all_ttft[len(all_ttft) // 2], 1) if all_ttft else None,
        "p95_ttft_ms": round(all_ttft[int(len(all_ttft) * 0.95)], 1)
        if all_ttft
        else None,
        "tasks": sorted(task_results, key=lambda r: r["task_id"]),
    }
    if valid:
        out_path = args.out / f"agentperf-c{args.concurrency}.json"
    else:
        stamp = w_end.replace(":", "").replace("-", "")
        out_path = args.out / f"agentperf-c{args.concurrency}.invalid-{stamp}.json"
    out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    status = "DONE" if valid else "INVALID"
    print(
        f"AA-AGENTPERF {status} {args.model} c={args.concurrency}: {tot_ok}/{tot_turns} turns in {wall_s:.1f}s | agg_out_tps={summary['aggregate_output_tps']} | med_ttft={summary['median_ttft_ms']}ms -> {out_path.name}",
        flush=True,
    )
    return 0 if valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
