"""Unit tests for render_scores dashboard themes, 4-tab layout, TCO engine, shape filtering, and sanitization."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import render_scores
from suites import scoring


def _eval_doc(model: str, task: str, *, host: str = "radiance", passed: bool = True) -> dict:
    return {
        "schema": 1,
        "kind": "coding",
        "model": model,
        "mode": "raw",
        "task": task,
        "host": host,
        "execution_mode": "solo",
        "run_id": f"run-{model}",
        "server_version": "2.14.0",
        "duration_s": 3600.0,
        "total_tokens": 10_000_000,
        "turns": 12,
        "outcome": "solved" if passed else "failed_checks",
        "score_profile": scoring.profile_from_checks(
            {"check": passed},
            task_kind="coding",
            max_iters=1,
        ),
    }


class RenderScoresDashboardTests(unittest.TestCase):
    def test_shape_filter_enrichment_legend_tco_and_kv_key(self) -> None:
        summary = {
            "groups": [
                {
                    "model": "very-long-model-name-quantized-experimental-v99-tp2",
                    "mode": "raw",
                    "suite": "coding",
                    "kind": "coding",
                    "workflow": "engineering",
                    "host": "radiance",
                    "execution_mode": "packed",
                    "server_version": "2.14.0",
                    "flat_score": 82.0,
                    "strict_pass_rate": 80.0,
                    "mean_tokens": 12000.0,
                    "mean_iterations": 1.5,
                    "cost_currency": None,
                    "aggregate": {"valid_tasks": 4, "planned_tasks": 5, "coverage": 0.8},
                    "tasks": [],
                },
                {
                    "model": "big-tp4-model",
                    "mode": "raw",
                    "suite": "coding",
                    "kind": "coding",
                    "workflow": "engineering",
                    "host": "radiance",
                    "execution_mode": "solo",
                    "server_version": "2.14.0",
                    "flat_score": 91.0,
                    "strict_pass_rate": 90.0,
                    "mean_tokens": 15000.0,
                    "mean_iterations": 1.2,
                    "cost_currency": None,
                    "aggregate": {"valid_tasks": 5, "planned_tasks": 5, "coverage": 1.0},
                    "tasks": [],
                },
            ],
            "points": [
                {
                    "model": "very-long-model-name-quantized-experimental-v99-tp2",
                    "mode": "raw",
                    "suite": "coding",
                    "kind": "coding",
                    "workflow": "engineering",
                    "host": "radiance",
                    "execution_mode": "packed",
                    "server_version": "2.14.0",
                    "run_id": "run-1",
                    "task": "t1",
                    "iteration": 1,
                    "x_seconds": 3600.0,
                    "total_tokens": 10_000_000,
                    "energy_wh": 500.0,
                    "y_score": 82.0,
                    "pass": True,
                    "integrity_ok": True,
                    "is_final": True,
                    "valid": True,
                    "outcome": "passed",
                },
                {
                    "model": "big-tp4-model",
                    "mode": "raw",
                    "suite": "coding",
                    "kind": "coding",
                    "workflow": "engineering",
                    "host": "radiance",
                    "execution_mode": "solo",
                    "server_version": "2.14.0",
                    "run_id": "run-2",
                    "task": "t1",
                    "iteration": 1,
                    "x_seconds": 3600.0,
                    "total_tokens": 10_000_000,
                    "energy_wh": 500.0,
                    "y_score": 82.0,
                    "pass": True,
                    "integrity_ok": True,
                    "is_final": True,
                    "valid": True,
                    "outcome": "passed",
                },
                {
                    "model": "bb-only-shape-model",
                    "mode": "raw",
                    "suite": "coding",
                    "kind": "coding",
                    "workflow": "engineering",
                    "host": "basalt",
                    "execution_mode": "solo",
                    "server_version": "2.14.0",
                    "run_id": "run-3",
                    "task": "t1",
                    "iteration": 1,
                    "x_seconds": 90.0,
                    "y_score": 70.0,
                    "pass": False,
                    "integrity_ok": True,
                    "is_final": True,
                    "valid": True,
                    "outcome": "failed_checks",
                },
            ],
        }
        betterbench = [
            {
                "label": "bb-basalt",
                "model": "bb-only-shape-model",
                "host": "basalt",
                "server_version": "2.14.0",
                "shape": "solo 4070 Ti S",
                "mode": "isolated",
                "c1_tps": 55.0,
                "c8_tps": 190.0,
                "pp128k_tps": None,
                "concurrency": [],
                "prefill": [],
            },
            {
                "label": "bb-tp2",
                "model": "very-long-model-name-quantized-experimental-v99-tp2",
                "host": "radiance",
                "server_version": "2.14.0",
                "shape": "TP2 [2,3]",
                "mode": "isolated",
                "c1_tps": 90.0,
                "c8_tps": 350.0,
                "pp128k_tps": 1200.0,
                "concurrency": [],
                "prefill": [],
            },
        ]
        kv_capacity = [
            {
                "model": "very-long-model-name-quantized-experimental-v99-tp2",
                "host": "radiance",
                "shape": "tp2 [0,1]",
                "server_version": "2.14.0",
                "kv_max_tokens": 1_048_848,
                "kv_max_bytes": None,
                "max_num_seqs": 8,
                "max_model_len": 262_144,
                "kv_dtype": "fp8",
            },
            {
                "model": "big-tp4-model",
                "host": "radiance",
                "shape": "tp4 [0..3]",
                "server_version": "2.14.0",
                "kv_max_tokens": 2_000_000,
                "kv_max_bytes": None,
                "max_num_seqs": 8,
                "max_model_len": 262_144,
                "kv_dtype": "fp8",
            },
        ]
        model_metadata = {
            "fleet": {"Radiance": {"gpus": "4x 96GB", "cpu": "EPYC"}},
            "models": {
                "big-tp4-model": {
                    "family": "BigFamily",
                    "quant": "FP8",
                    "params": "120B",
                    "notes": "Flagship TP4 run",
                    "tags": ["reasoning", "tp4"],
                },
            },
        }

        with tempfile.TemporaryDirectory() as temp:
            out_html = Path(temp) / "scatter.html"
            render_scores.render_interactive_scatter(
                summary,
                out_html,
                betterbench=betterbench,
                kv_capacity=kv_capacity,
                model_metadata=model_metadata,
            )
            html = out_html.read_text(encoding="utf-8")
            self.assertNotIn("innerHTML", html)
            self.assertNotIn("http://", html)
            self.assertNotIn("https://", html)
            for token in (
                'data-theme="mocha"',
                'data-theme="tokyonight"',
                'id="themeSel"',
                'data-tab="about"',
                'data-tab="suite"',
                'data-tab="betterbench"',
                'data-tab="models"',
                'id="tab-about"',
                'id="tab-suite"',
                'id="tab-betterbench"',
                'id="tab-models"',
                'id="costBase"',
                'id="costGpu"',
                'id="costKwh"',
                'id="costYears"',
                'id="costUtil"',
                'id="costStrata" type="number" min="0" step="50" value="0"',
                'id="costBasalt" type="number" min="0" step="50" value="0"',
                'id="costOverheadW"',
                'id="costReset"',
                "/hr TP4",
                "/hr TP2",
                "(paid off)",
                'addEventListener("change",renderAll)',
                'id="amortChart"',
                'id="amortShape"',
                'id="amortMetric"',
                "Est. Monthly Electricity",
                "Amortization Rate",
                'value="tco_total"',
                'value="elec_cost"',
                'value="tco_per_1m"',
                'id="fShape"',
                'id="bbShape"',
                'id="modelSearch"',
                '["shape","Shape"',
                "| shape: ",
                "g.parentNode.lastChild!==g",
                "T+100+models.length*20",
            ):
                self.assertIn(token, html)

            js_match = re.search(r"</script><script>(.*?)</script>", html, re.DOTALL)
            self.assertIsNotNone(js_match)
            if js_match is not None and (node_bin := shutil.which("node")):
                js_src = js_match.group(1)
                js_path = Path(temp) / "scatter_dashboard.js"
                js_path.write_text(js_src, encoding="utf-8")
                chk = subprocess.run(
                    [node_bin, "--check", str(js_path)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(chk.returncode, 0, chk.stderr)

                ver_m = re.search(r"const verNorm=[^\n]+", js_src)
                bb_m = re.search(
                    r"const bbBetter=[^\n]+\nBB\.forEach[^\n]+\nconst bbFor=[^\n]+\nconst withBB=[^\n]+",
                    js_src,
                )
                kv_m = re.search(
                    r"KV\.forEach[^\n]+\nconst kvFor=[^\n]+\nconst sessionsAtCtx=[^\n]+\nconst ctxAtFullC=[^\n]+\nconst withKV=[^\n]+\nconst shapeOf=[^\n]+\nconst shapeGroup=[^\n]+\nconst legendLabel=[^\n]+",
                    js_src,
                )
                tco_m = re.search(
                    r"const COST_DEF=[^\n]+\nconst gpuShare=[^\n]+\nconst computeTco=[^\n]+\nconst AMORT_SHAPES=[^\n]+\nconst shapePowerWatts=[^\n]+\nconst amortPoint=[^\n]+",
                    js_src,
                )
                kv_key_m = re.search(r"const kvHostShape=[^\n]+", js_src)
                self.assertIsNotNone(ver_m)
                self.assertIsNotNone(bb_m)
                self.assertIsNotNone(kv_m)
                self.assertIsNotNone(tco_m)
                self.assertIsNotNone(kv_key_m)
                if ver_m and bb_m and kv_m and tco_m and kv_key_m:
                    script = (
                        ver_m.group(0)
                        + f"\nconst BB={json.dumps(betterbench)},bbMapV=new Map(),bbMap=new Map(),bbAny=new Map();\n"
                        + bb_m.group(0)
                        + f"\nconst KV={json.dumps(kv_capacity)},kvMapV=new Map(),kvMap=new Map(),kvAny=new Map();\n"
                        + kv_m.group(0)
                        + "\n"
                        + tco_m.group(0)
                        + "\n"
                        + kv_key_m.group(0)
                        + "\n"
                        + "const near=(a,b,e=1e-6)=>{if(Math.abs(a-b)>e)throw new Error(`${a}!=${b}`);};"
                        + 'if(shapeGroup("tp2 [0,1]")!=="tp2")throw new Error("tp2 [0,1]");'
                        + 'if(shapeGroup("tp2 [2,3]")!=="tp2")throw new Error("tp2 [2,3]");'
                        + 'if(shapeGroup("tp4 [0..3]")!=="tp4")throw new Error("tp4 [0..3]");'
                        + 'if(shapeGroup("tp1 [3]")!=="tp1")throw new Error("tp1 [3]");'
                        + 'if(shapeGroup("solo 4070 Ti S")!=="solo 4070 Ti S")throw new Error("solo");'
                        + 'if(shapeGroup("")!=="unrecorded")throw new Error("empty");'
                        + f"const pts={json.dumps(summary['points'])};"
                        + "const enriched=pts.map(r=>withKV(r,200000));"
                        + 'if(enriched[0].shape!=="tp2 [0,1]")throw new Error("kv shape");'
                        + 'if(enriched[1].shape!=="tp4 [0..3]")throw new Error("tp4 shape");'
                        + 'if(enriched[2].shape!=="solo 4070 Ti S")throw new Error("bb fallback shape");'
                        + 'const f="tp2";'
                        + "const fPts=pts.filter(r=>shapeGroup(shapeOf(r)).toLowerCase()===f.toLowerCase());"
                        + "const fBB=BB.filter(b=>shapeGroup(b.shape).toLowerCase()===f.toLowerCase());"
                        + "const fKV=KV.filter(k=>shapeGroup(k.shape).toLowerCase()===f.toLowerCase());"
                        + 'if(fPts.length!==1||fBB.length!==1||fKV.length!==1)throw new Error("shape filter counts");'
                        + 'const lbl=legendLabel("very-long-model-name-quantized-experimental-v99-tp2","tp2");'
                        + 'if(!lbl.endsWith(" [tp2]")||lbl.length>36)throw new Error("bad legendLabel: "+lbl);'
                        + 'const lbl4=legendLabel("very-long-model-name-quantized-experimental-v99-tp4","tp4");'
                        + 'if(!lbl4.endsWith(" [tp4]")||lbl4.length>36)throw new Error("bad legendLabel tp4: "+lbl4);'
                        + 'const kA=kvKey({model:"m",host:"radiance",server_version:"2.14.0",shape:"tp2 [0,1]"});'
                        + 'const kB=kvKey({model:"m",host:"radiance",server_version:"2.14.0",shape:"tp4 [0..3]"});'
                        + 'if(kA===kB)throw new Error("kvKey collision across shapes");'
                        + 'const tp4=computeTco({host:"radiance",shape:"tp4 [0..3]",x_seconds:3600,energy_wh:500,total_tokens:10_000_000});'
                        + "near(tp4.allocated_capex,7900);near(tp4.active_hours,13149);near(tp4.elec_cost,0.09);"
                        + "near(tp4.hw_cost,7900/13149);near(tp4.tco_total,0.09+7900/13149);near(tp4.tco_per_1m,(0.09+7900/13149)/10);"
                        + 'const tp2=computeTco({host:"radiance",shape:"tp2 [0,1]",x_seconds:3600,energy_wh:500,total_tokens:10_000_000});'
                        + "near(tp2.allocated_capex,3950);near(tp2.hw_cost,3950/13149);"
                        + 'const tp1=computeTco({host:"radiance",shape:"tp1 [3]",x_seconds:3600,energy_wh:250,total_tokens:5_000_000});'
                        + "near(tp1.allocated_capex,1975);near(tp1.hw_cost,1975/13149);"
                        + 'const st=computeTco({host:"strata",shape:"solo",x_seconds:3600,energy_wh:300});near(st.allocated_capex,0);near(st.hw_cost,0);near(st.tco_total,st.elec_cost);'
                        + 'const ba=computeTco({host:"basalt",shape:"solo",x_seconds:3600,energy_wh:150});near(ba.allocated_capex,0);near(ba.hw_cost,0);near(ba.tco_total,ba.elec_cost);'
                        + 'const stCustom=computeTco({host:"strata",shape:"solo",x_seconds:3600,energy_wh:300},{strata:2300});near(stCustom.allocated_capex,2300);near(stCustom.hw_cost,2300/13149);'
                        + 'const a10=amortPoint("tp4",3,10,COST_DEF,420,52),a50=amortPoint("tp4",3,50,COST_DEF,420,52),a100=amortPoint("tp4",3,100,COST_DEF,420,52);'
                        + 'const a5y=amortPoint("tp4",5,50,COST_DEF,420,52);'
                        + 'if(!(a10.hwHourly>a50.hwHourly&&a50.hwHourly>a100.hwHourly))throw new Error("higher load must lower hwHourly");'
                        + 'if(!(a10.elecMonthly<a50.elecMonthly&&a50.elecMonthly<a100.elecMonthly))throw new Error("higher load must raise elecMonthly");'
                        + 'if(!(a50.hwHourly>a5y.hwHourly&&a50.hwMonthly>a5y.hwMonthly))throw new Error("longer horizon must lower hw rate");'
                        + "near(a50.totalMonthly,a50.hwMonthly+a50.elecMonthly);near(a50.totalHourly,a50.hwHourly+a50.elecPerActiveHr);"
                        + 'const pwMeas=shapePowerWatts("tp4",[{host:"radiance",shape:"tp4 [0..3]",energy_wh:500,x_seconds:3600}],COST_DEF);near(pwMeas.activeW,500);near(pwMeas.idleW,52);'
                        + 'const pwDef=shapePowerWatts("tp2",[],COST_DEF);near(pwDef.activeW,220);near(pwDef.idleW,26);'
                        + 'const recalc=computeTco({host:"radiance",shape:"tp2 [0,1]",x_seconds:3600,energy_wh:500,total_tokens:10_000_000},{util:25,kwh:0.36,overheadW:120});'
                        + "near(recalc.hw_cost,tp2.hw_cost*2);near(recalc.elec_wh,560);near(recalc.elec_cost,0.56*0.36);"
                    )
                    res = subprocess.run(
                        [node_bin, "-e", script],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        check=False,
                    )
                    self.assertEqual(res.returncode, 0, res.stderr)

    def test_sanitize_redact_task_and_model_metadata_cli(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ev_dir = root / "secret_user_path" / "evals" / "m1"
            bb_dir = root / "bb" / "m1"
            out_dir = root / "out"
            ev_dir.mkdir(parents=True)
            bb_dir.mkdir(parents=True)

            doc = _eval_doc("m1", "private-customer-repo")
            doc["fixture_version"] = "private-customer-repo-2026-12-23-v4"
            (ev_dir / "eval.json").write_text(
                json.dumps(doc),
                encoding="utf-8",
            )
            (bb_dir / "results.json").write_text(
                json.dumps(
                    {
                        "schema": 2,
                        "env": {"model": "m1"},
                        "notes": {"host": "radiance", "shape": "tp4 [0..3]", "server_version": "2.14.0"},
                        "concurrency": [{"level": 1, "ok": 4, "requests": 4, "aggregate_tps": 95.0, "ttft_ms": [80.0], "decode_tps": [95.0]}],
                        "prefill": [],
                    },
                ),
                encoding="utf-8",
            )
            kv_path = root / "kv.json"
            kv_path.write_text(
                json.dumps(
                    {
                        "models": [
                            {
                                "model": "m1",
                                "host": "radiance",
                                "shape": "tp4 [0..3]",
                                "server_version": "2.14.0",
                                "kv_max_tokens": 2_000_000,
                                "max_num_seqs": 8,
                                "source_path": "/home/alice/private/kv.log",
                                "endpoint": "http://127.0.0.1:8000",
                            },
                        ],
                    },
                ),
                encoding="utf-8",
            )
            meta_path = root / "meta.json"
            meta_path.write_text(
                json.dumps(
                    {
                        "fleet": {
                            "Radiance": {"gpus": "4x 96GB", "endpoint": "http://192.168.1.50:8000"},
                            "ai-server.internal.lan": {"label": "GPU Box", "notes": "at [::1]:9885"},
                            "gpu-worker-17": {"label": "Worker 17", "notes": "internal worker"},
                            "source_path": "/home/alice/fleet.toml",
                        },
                        "models": {
                            "m1": {
                                "family": "Alpha",
                                "quant": "FP8",
                                "params": "70B",
                                "notes": (
                                    "Fast coding model via http://192.168.1.50:9885 "
                                    "file:///secret/path "
                                    "Bearer tok_super_secret sk-proj-abc12345 "
                                    "api_key=mysecretkey /home/alice/secret "
                                    "git.infra.lan.animus.design ipv6 ::1 fd12:3456:789a::1 "
                                    "fe80::1 [::1]:9885 for private-customer-repo"
                                ),
                                "tags": ["coding", "tp4", "private-customer-repo"],
                                "unknown_secret_key": "should-be-dropped",
                            },
                            "m-structured": {
                                "family": "Beta",
                                "notes": {"endpoint": "short-box"},
                            },
                            "http://192.168.1.50/evil-model": {
                                "family": "Leak",
                                "notes": "drop me",
                            },
                        },
                    },
                ),
                encoding="utf-8",
            )

            # Invalid --redact-task specs must exit via parser.error.
            for bad_spec in ("missing-equals", "=new", "old="):
                with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                    render_scores.main(
                        ["--root", str(ev_dir), "--out-dir", str(out_dir), "--redact-task", bad_spec],
                    )

            rc = render_scores.main(
                [
                    "--root", str(ev_dir),
                    "--out-dir", str(out_dir),
                    "--betterbench-dir", str(bb_dir.parent),
                    "--kv-capacity-json", str(kv_path),
                    "--model-metadata-json", str(meta_path),
                    "--redact-task", "private-customer-repo=redacted-coding-task",
                    "--sanitize",
                ],
            )
            self.assertEqual(rc, 0)

            for fname in (
                "scores.json",
                "flat-scores.csv",
                "scatter-points.csv",
                "flat-scores.svg",
                "score-vs-time-scatter.svg",
                "scatter.html",
            ):
                content = (out_dir / fname).read_text(encoding="utf-8")
                for forbidden in (
                    "private-customer-repo",
                    "secret_user_path",
                    "/home/alice",
                    "192.168.1.50",
                    "127.0.0.1:8000",
                    "tok_super_secret",
                    "sk-proj-abc12345",
                    "mysecretkey",
                    "animus.design",
                    "ai-server.internal.lan",
                    "gpu-worker-17",
                    "Worker 17",
                    "short-box",
                    "file:///secret/path",
                    "::1",
                    "fd12:3456:789a::1",
                    "fe80::1",
                    "evil-model",
                    "should-be-dropped",
                ):
                    self.assertNotIn(forbidden, content, f"{forbidden} leaked in {fname}")

            scores_doc = json.loads((out_dir / "scores.json").read_text(encoding="utf-8"))
            self.assertEqual(scores_doc["points"][0]["task"], "redacted-coding-task")
            self.assertEqual(scores_doc["points"][0]["fixture_version"], "redacted-coding-task-2026-12-23-v4")
            self.assertEqual(scores_doc["points"][0]["evidence"], "")
            self.assertEqual(scores_doc["groups"][0]["tasks"][0]["task"], "redacted-coding-task")
            self.assertEqual(scores_doc["groups"][0]["tasks"][0]["evidence"], "")

            points_csv = (out_dir / "scatter-points.csv").read_text(encoding="utf-8")
            self.assertIn("redacted-coding-task-2026-12-23-v4", points_csv)

            html = (out_dir / "scatter.html").read_text(encoding="utf-8")
            data_m = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', html, re.DOTALL)
            self.assertIsNotNone(data_m)
            if data_m is not None:
                payload = json.loads(data_m.group(1))
                self.assertEqual(payload["points"][0]["fixture_version"], "redacted-coding-task-2026-12-23-v4")
                m1_meta = payload["model_metadata"]["models"]["m1"]
                self.assertEqual(m1_meta["family"], "Alpha")
                self.assertIn("[redacted]", m1_meta["notes"])
                self.assertIn("redacted-coding-task", m1_meta["notes"])
                self.assertIn("redacted-coding-task", m1_meta["tags"])
                self.assertNotIn("unknown_secret_key", m1_meta)
                self.assertNotIn("http://192.168.1.50/evil-model", payload["model_metadata"]["models"])
                self.assertIn("Radiance", payload["model_metadata"]["fleet"])
                self.assertNotIn("ai-server.internal.lan", payload["model_metadata"]["fleet"])
                self.assertNotIn("gpu-worker-17", payload["model_metadata"]["fleet"])
                self.assertNotIn("endpoint", payload["model_metadata"]["fleet"]["Radiance"])
                self.assertNotIn("source_path", payload["model_metadata"]["fleet"])
                self.assertEqual(payload["model_metadata"]["models"]["m-structured"]["notes"], "")

            # Direct sanitize_report_data enforces allowlists, public fleet keys, strict types, IPv6, and nested dict keys.
            raw_meta: dict[str, object] = {
                "fleet": {
                    "Radiance": {"gpus": "4x", "secret_key": "x", "notes": "10.0.0.9 fd00::1", "vram_gb": True},
                    "ai-server.internal.lan": {"label": "drop"},
                    "gpu-worker-17": {"label": "drop"},
                },
                "models": {
                    "m1": {
                        "family": "F",
                        "notes": "password=abc fe80::1 file:///etc/hosts",
                        "extra": "drop",
                    },
                    "m2": {"family": "G", "notes": {"endpoint": "short-box"}},
                },
                "extra_top": "drop",
            }
            raw_bb: list[dict[str, object]] = [
                {
                    "label": "bb1",
                    "nested": {"http://192.168.1.50:9885": "drop-key", "ok": "at [::1]:9885"},
                },
            ]
            raw_kv: list[dict[str, object]] = [
                {
                    "model": "m1",
                    "nested": {"http://192.168.1.50:9885": "drop-key", "note": "fe80::1"},
                },
            ]
            render_scores.sanitize_report_data(
                {"groups": [], "points": []},
                betterbench=raw_bb,
                kv_capacity=raw_kv,
                model_metadata=raw_meta,
            )
            self.assertEqual(set(raw_meta), {"fleet", "models"})
            self.assertEqual(set(raw_meta["fleet"]), {"Radiance"})
            self.assertNotIn("secret_key", raw_meta["fleet"]["Radiance"])
            self.assertNotIn("vram_gb", raw_meta["fleet"]["Radiance"])
            self.assertEqual(raw_meta["fleet"]["Radiance"]["notes"], "[redacted] [redacted]")
            self.assertNotIn("extra", raw_meta["models"]["m1"])
            self.assertEqual(raw_meta["models"]["m1"]["notes"], "[redacted] [redacted] [redacted]")
            self.assertNotIn("notes", raw_meta["models"]["m2"])
            self.assertEqual(raw_bb[0]["nested"], {"ok": "at [redacted]"})
            self.assertEqual(raw_kv[0]["nested"], {"note": "[redacted]"})

            # Missing or malformed metadata JSON returns {}.
            self.assertEqual(render_scores.load_model_metadata(root / "no-such.json"), {})
            bad_meta = root / "bad-meta.json"
            bad_meta.write_text("{bad", encoding="utf-8")
            self.assertEqual(render_scores.load_model_metadata(bad_meta), {})

    def test_build_run_rollups_preserves_run_id_and_cli_maps(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ev1 = root / "ev" / "batch1"
            ev2 = root / "ev" / "batch2"
            ev3 = root / "ev" / "distinct"
            for d in (ev1, ev2, ev3):
                d.mkdir(parents=True)

            d1 = _eval_doc("m1", "task-a")
            d1["run_id"], d1["execution_mode"] = "wave-1a", "packed"
            (ev1 / "eval.json").write_text(json.dumps(d1), encoding="utf-8")

            d2 = _eval_doc("m1", "task-b")
            d2["run_id"], d2["execution_mode"] = "wave-1b", "solo"
            (ev2 / "eval.json").write_text(json.dumps(d2), encoding="utf-8")

            d3 = _eval_doc("m1", "task-c")
            d3["run_id"], d3["execution_mode"] = "wave-2", "packed"
            (ev3 / "eval.json").write_text(json.dumps(d3), encoding="utf-8")

            out_raw = root / "out_raw"
            self.assertEqual(
                render_scores.main(["--root", str(root / "ev"), "--out-dir", str(out_raw)]),
                0,
            )
            html = (out_raw / "scatter.html").read_text(encoding="utf-8")
            js_match = re.search(r"</script><script>(.*?)</script>", html, re.DOTALL)
            self.assertIsNotNone(js_match)
            if js_match is not None and (node_bin := shutil.which("node")):
                js_src = js_match.group(1)
                ver_m = re.search(r"const verNorm=[^\n]+", js_src)
                intel_m = re.search(r"const intelScore=[^\n]+", js_src)
                bb_m = re.search(
                    r"const bbBetter=[^\n]+\nBB\.forEach[^\n]+\nconst bbFor=[^\n]+\nconst withBB=[^\n]+",
                    js_src,
                )
                kv_m = re.search(
                    r"KV\.forEach[^\n]+\nconst kvFor=[^\n]+\nconst sessionsAtCtx=[^\n]+\nconst ctxAtFullC=[^\n]+\nconst withKV=[^\n]+\nconst shapeOf=[^\n]+\nconst shapeGroup=[^\n]+\nconst legendLabel=[^\n]+",
                    js_src,
                )
                tco_m = re.search(
                    r"const COST_DEF=[^\n]+\nconst gpuShare=[^\n]+\nconst computeTco=[^\n]+",
                    js_src,
                )
                rollup_m = re.search(r"const buildRunRollups=[^\n]+", js_src)
                self.assertTrue(all((ver_m, intel_m, bb_m, kv_m, tco_m, rollup_m)))
                if ver_m and intel_m and bb_m and kv_m and tco_m and rollup_m:
                    two_runs = [
                        {
                            "model": "m1",
                            "host": "radiance",
                            "execution_mode": "packed",
                            "server_version": "2.14.0",
                            "run_id": "run-alpha",
                            "workflow": "engineering",
                            "is_final": True,
                            "valid": True,
                            "pass": True,
                            "y_score": 100.0,
                            "x_seconds": 100.0,
                            "total_tokens": 1000,
                            "energy_wh": 10.0,
                        },
                        {
                            "model": "m1",
                            "host": "radiance",
                            "execution_mode": "packed",
                            "server_version": "2.14.0",
                            "run_id": "run-beta",
                            "workflow": "engineering",
                            "is_final": True,
                            "valid": True,
                            "pass": False,
                            "y_score": 50.0,
                            "x_seconds": 200.0,
                            "total_tokens": 2000,
                            "energy_wh": 20.0,
                        },
                    ]
                    node_code = (
                        f"const D={{points:{json.dumps(two_runs)}}};\n"
                        + ver_m.group(0)
                        + "\n"
                        + intel_m.group(0)
                        + "\nconst BB=[],bbMapV=new Map(),bbMap=new Map(),bbAny=new Map();\n"
                        + bb_m.group(0)
                        + "\nconst KV=[],kvMapV=new Map(),kvMap=new Map(),kvAny=new Map();\n"
                        + kv_m.group(0)
                        + "\n"
                        + tco_m.group(0)
                        + "\n"
                        + rollup_m.group(0)
                        + "\nconst r=buildRunRollups(COST_DEF,200000);"
                        + 'if(r.length!==2)throw new Error("expected 2 rollups, got "+r.length);'
                        + "const ids=r.map(x=>x.run_id).sort();"
                        + 'if(ids[0]!=="run-alpha"||ids[1]!=="run-beta")throw new Error("bad run_ids: "+ids);'
                    )
                    res = subprocess.run(
                        [node_bin, "-e", node_code],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        check=False,
                    )
                    self.assertEqual(res.returncode, 0, res.stderr)

            # Invalid/duplicate map flags must fail via parser.error.
            for bad_args in (
                ["--run-id-map", "=canon"],
                ["--run-id-map", "k="],
                ["--run-id-map", "k=a", "--run-id-map", "k=b"],
                ["--run-id-map", "a", "--run-id-map", "b"],
                ["--execution-mode-map", "k="],
                ["--execution-mode-map", "k=solo", "--execution-mode-map", "k=packed"],
            ):
                with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                    render_scores.main(
                        ["--root", str(root / "ev"), "--out-dir", str(out_raw), *bad_args],
                    )

            # Canonicalize wave-1a and wave-1b into one run_id + execution_mode while preserving wave-2.
            out_mapped = root / "out_mapped"
            rc = render_scores.main(
                [
                    "--root", str(root / "ev"),
                    "--out-dir", str(out_mapped),
                    "--run-id-map", "wave-1a=wave-1-canon",
                    "--run-id-map", "wave-1b=wave-1-canon",
                    "--execution-mode-map", "wave-1b=packed",
                ],
            )
            self.assertEqual(rc, 0)
            scores_doc = json.loads((out_mapped / "scores.json").read_text(encoding="utf-8"))
            by_task = {pt["task"]: pt for pt in scores_doc["points"]}
            self.assertEqual(by_task["task-a"]["run_id"], "wave-1-canon")
            self.assertEqual(by_task["task-b"]["run_id"], "wave-1-canon")
            self.assertEqual(by_task["task-b"]["execution_mode"], "packed")
            self.assertEqual(by_task["task-c"]["run_id"], "wave-2")
            self.assertEqual(len(scores_doc["groups"]), 1)
            self.assertEqual(scores_doc["groups"][0]["execution_mode"], "packed")

    def test_sanitize_unapproved_host_across_all_inputs_and_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ev_private = root / "ev" / "priv"
            ev_public = root / "ev" / "pub"
            bb_dir = root / "bb" / "gpu-worker-17-sweep"
            out_dir = root / "out"
            for d in (ev_private, ev_public, bb_dir):
                d.mkdir(parents=True)

            doc_priv = _eval_doc("m-priv", "task-priv")
            doc_priv["host"] = "gpu-worker-17"
            doc_priv["run_id"] = "gpu-worker-17-wave1"
            doc_priv["fixture_version"] = "task-priv-gpu-worker-17-v1"
            (ev_private / "eval.json").write_text(json.dumps(doc_priv), encoding="utf-8")

            doc_pub = _eval_doc("m-pub", "task-pub")
            doc_pub["host"] = "radiance"
            doc_pub["run_id"] = "radiance-wave1"
            (ev_public / "eval.json").write_text(json.dumps(doc_pub), encoding="utf-8")

            (bb_dir / "results.json").write_text(
                json.dumps(
                    {
                        "schema": 2,
                        "env": {"model": "m-priv"},
                        "notes": {"host": "gpu-worker-17", "shape": "tp2 [0,1]", "server_version": "2.14.0"},
                        "concurrency": [
                            {"level": 1, "ok": 4, "requests": 4, "aggregate_tps": 88.0, "ttft_ms": [90.0], "decode_tps": [88.0]},
                        ],
                        "prefill": [],
                    },
                ),
                encoding="utf-8",
            )
            kv_path = root / "kv.json"
            kv_path.write_text(
                json.dumps(
                    {
                        "models": [
                            {
                                "model": "m-priv",
                                "host": "gpu-worker-17",
                                "shape": "tp2 [0,1]",
                                "server_version": "2.14.0",
                                "kv_max_tokens": 1_000_000,
                                "max_num_seqs": 8,
                            },
                            {
                                "model": "m-pub",
                                "host": "radiance",
                                "shape": "tp4 [0..3]",
                                "server_version": "2.14.0",
                                "kv_max_tokens": 2_000_000,
                                "max_num_seqs": 8,
                            },
                        ],
                    },
                ),
                encoding="utf-8",
            )
            meta_path = root / "meta.json"
            meta_path.write_text(
                json.dumps(
                    {
                        "fleet": {
                            "Radiance": {"gpus": "4x 96GB"},
                            "gpu-worker-17": {"label": "Worker 17", "gpus": "2x"},
                        },
                        "models": {
                            "m-priv": {"family": "Alpha", "notes": "benchmarked on gpu-worker-17"},
                            "m-pub": {"family": "Beta", "notes": "benchmarked on radiance"},
                            "m1-gpu-worker-17": {"family": "Gamma", "notes": "drop host-derived key"},
                        },
                    },
                ),
                encoding="utf-8",
            )

            rc = render_scores.main(
                [
                    "--root", str(root / "ev"),
                    "--out-dir", str(out_dir),
                    "--betterbench-dir", str(root / "bb"),
                    "--kv-capacity-json", str(kv_path),
                    "--model-metadata-json", str(meta_path),
                    "--sanitize",
                ],
            )
            self.assertEqual(rc, 0)
            for fname in (
                "scores.json",
                "flat-scores.csv",
                "scatter-points.csv",
                "flat-scores.svg",
                "score-vs-time-scatter.svg",
                "scatter.html",
            ):
                text = (out_dir / fname).read_text(encoding="utf-8")
                self.assertNotIn("gpu-worker-17", text, f"unapproved host leaked in {fname}")
                if fname != "score-vs-time-scatter.svg":
                    self.assertIn("radiance", text.lower(), f"approved host missing in {fname}")

            scores_doc = json.loads((out_dir / "scores.json").read_text(encoding="utf-8"))
            by_model = {g["model"]: g["host"] for g in scores_doc["groups"]}
            self.assertEqual(by_model, {"m-priv": "[redacted]", "m-pub": "radiance"})
            pt_by_model = {p["model"]: p for p in scores_doc["points"]}
            self.assertEqual(pt_by_model["m-priv"]["host"], "[redacted]")
            self.assertEqual(pt_by_model["m-priv"]["run_id"], "[redacted]-wave1")
            self.assertEqual(pt_by_model["m-priv"]["fixture_version"], "task-priv-[redacted]-v1")
            self.assertEqual(pt_by_model["m-pub"]["host"], "radiance")
            html_out = (out_dir / "scatter.html").read_text(encoding="utf-8")
            data_m = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', html_out, re.DOTALL)
            self.assertIsNotNone(data_m)
            if data_m is not None:
                embedded = json.loads(data_m.group(1))
                self.assertNotIn("m1-gpu-worker-17", embedded["model_metadata"]["models"])

            # Invalid --public-fleet-host values must fail via parser.error (exit code 2).
            for bad_host in ("", "   ", "ai-server.internal.lan", "http://10.0.0.1", "endpoint"):
                with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as ctx:
                    render_scores.main(
                        [
                            "--root", str(root / "ev"),
                            "--out-dir", str(out_dir),
                            "--sanitize",
                            "--public-fleet-host", bad_host,
                        ],
                    )
                self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
