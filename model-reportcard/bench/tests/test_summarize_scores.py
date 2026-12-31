"""Tests for profile collection and summary."""

import csv
import http.client
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import URLError

import render_scores
import summarize_scores
from suites import scoring


def eval_doc(model: str, mode: str, task: str, passed: bool) -> dict:
    profile = scoring.profile_from_checks(
        {"check": passed}, task_kind="coding", max_iters=1
    )
    return {
        "task": task,
        "model": model,
        "mode": mode,
        "kind": "replay",
        "outcome": "solved" if passed else "failed_checks",
        "score_profile": profile,
    }


class SummarizeScoresTests(unittest.TestCase):
    def test_groups_profiles_without_blending_and_reports_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            one = root / "a" / "eval.json"
            one.parent.mkdir(parents=True)
            one.write_text(json.dumps(eval_doc("m", "raw", "t1", True)))
            two = root / "b" / "eval.json"
            two.parent.mkdir(parents=True)
            two.write_text(json.dumps(eval_doc("m", "raw", "t2", False)))
            records = summarize_scores.load_records(root)
            summary = summarize_scores.summarize(records)
        self.assertEqual(len(summary["groups"]), 1)
        group = summary["groups"][0]
        self.assertEqual(group["aggregate"]["delivered_acceptance"], 50.0)
        self.assertEqual(group["aggregate"]["pass_at_n_rate"], 50.0)
        self.assertEqual(group["aggregate"]["valid_tasks"], 2)
        self.assertEqual(group["tasks"][0]["evidence"], str(one))
        self.assertEqual(group["flat_score"], 50.0)
        self.assertEqual(len(summary["points"]), 2)


    def test_suite_host_execution_mode_split_planned_coverage_and_points(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for model, host, mode in (
                ("m-rad", "radiance", "packed"),
                ("m-strata", "strata", "solo"),
            ):
                directory = root / model / "raw" / "polyglot"
                directory.mkdir(parents=True)
                profile = scoring.summarize_run(
                    [
                        {
                            "iter": 1,
                            "requirement_progress": {"t": {"passed": 1, "total": 2}},
                            "integrity_ok": True,
                            "outcome": "failed_checks",
                            "pass": False,
                            "elapsed_ms": 1500,
                            "cumulative_elapsed_ms": 1500,
                        }
                    ],
                    max_iters=1,
                    task_kind="polyglot",
                    elapsed_ms=1500,
                )
                doc = {
                    "task": "rust-macros",
                    "model": model,
                    "host": host,
                    "execution_mode": mode,
                    "run_id": "run-1",
                    "outcome": "failed_checks",
                    "score_profile": profile,
                }
                (directory / "eval.json").write_text(json.dumps(doc))
            planned = {
                ("m-rad", "default", "polyglot", "radiance", "packed"): 8,
                ("m-strata", "default", "polyglot", "strata", "solo"): 8,
            }
            summary = summarize_scores.summarize(
                summarize_scores.load_records(root), planned=planned
            )
        self.assertEqual(len(summary["groups"]), 2)
        by_host = {group["host"]: group for group in summary["groups"]}
        self.assertEqual(by_host["radiance"]["execution_mode"], "packed")
        self.assertEqual(by_host["radiance"]["suite"], "polyglot")
        self.assertEqual(by_host["radiance"]["aggregate"]["planned_tasks"], 8)
        self.assertEqual(by_host["radiance"]["aggregate"]["coverage"], 0.125)
        self.assertEqual(by_host["strata"]["flat_score"], 50.0)
        point = summary["points"][0]
        self.assertEqual(point["host"], "radiance")
        self.assertEqual(point["execution_mode"], "packed")
        self.assertEqual(point["run_id"], "run-1")
        self.assertTrue(point["timing_valid"])
        self.assertEqual(point["x_seconds"], 1.5)

    def test_planned_groups_materialize_missing_suites_with_zero_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "m1" / "raw" / "pm_meeting"
            directory.mkdir(parents=True)
            profile = scoring.summarize_run(
                [
                    {
                        "iter": 1,
                        "requirement_progress": {"a": True},
                        "integrity_ok": True,
                        "outcome": "solved",
                        "pass": True,
                        "elapsed_ms": 100,
                        "cumulative_elapsed_ms": 100,
                    }
                ],
                max_iters=1,
                task_kind="workbench-pm",
                elapsed_ms=100,
            )
            (directory / "eval.json").write_text(
                json.dumps(
                    {
                        "task": "wb-pm-000",
                        "model": "m1",
                        "host": "radiance",
                        "execution_mode": "packed",
                        "run_id": "r1",
                        "outcome": "solved",
                        "score_profile": profile,
                    }
                )
            )
            planned = {
                ("m1", "default", "workbench", "radiance", "packed"): 4,
                ("m1", "default", "polyglot", "radiance", "packed"): 8,
                ("m2", "raw", "csharp", "strata", "solo"): 1,
            }
            summary = summarize_scores.summarize(
                summarize_scores.load_records(root), planned=planned
            )
        by_key = {
            (group["model"], group["suite"], group["host"], group["execution_mode"]): group
            for group in summary["groups"]
        }
        self.assertEqual(len(by_key), 3)
        workbench = by_key[("m1", "workbench", "radiance", "packed")]
        self.assertEqual(workbench["aggregate"]["covered_tasks"] if False else workbench["aggregate"]["valid_tasks"], 1)
        self.assertEqual(workbench["aggregate"]["planned_tasks"], 4)
        self.assertEqual(workbench["aggregate"]["coverage"], 0.25)
        missing_poly = by_key[("m1", "polyglot", "radiance", "packed")]
        self.assertIsNone(missing_poly["flat_score"])
        self.assertEqual(missing_poly["aggregate"]["valid_tasks"], 0)
        self.assertEqual(missing_poly["aggregate"]["coverage"], 0.0)
        self.assertTrue(missing_poly["aggregate"]["incomplete"])
        none = by_key[("m2", "csharp", "strata", "solo")]
        self.assertEqual(none["aggregate"]["valid_tasks"], 0)
        self.assertEqual(none["aggregate"]["planned_tasks"], 1)
        self.assertIsNone(none["flat_score"])

    def test_scatter_trajectories_do_not_join_distinct_runs_or_hosts(self) -> None:
        from pathlib import Path as _Path

        import render_scores

        base = {
            "model": "m",
            "mode": "raw",
            "suite": "csharp",
            "kind": "csharp",
            "task": "t",
            "fixture_version": "v4",
            "prompt_sha256": "abc",
        }
        points = [
            dict(base, host="radiance", execution_mode="packed", run_id="r1", iteration=1, x_seconds=1.0, y_score=10.0, valid=True),
            dict(base, host="radiance", execution_mode="packed", run_id="r1", iteration=2, x_seconds=2.0, y_score=20.0, valid=True),
            dict(base, host="strata", execution_mode="solo", run_id="r2", iteration=1, x_seconds=1.0, y_score=10.0, valid=True),
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = _Path(temp) / "scatter.svg"
            render_scores.render_scatter(points, path)
            svg = path.read_text()
        self.assertEqual(svg.count("<polyline"), 1)
        self.assertEqual(svg.count("<circle"), 3 + 1)  # 3 points + legend

    def test_workflow_metadata_is_final_and_mixed_currency_guard(self) -> None:
        self.assertEqual((summarize_scores.workflow_for_suite("workbench"), summarize_scores.workflow_for_suite("pm_meeting"), summarize_scores.workflow_for_suite("polyglot")), ("pm", "pm", "engineering"))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            t1_dir, t2_dir = root / "t1", root / "t2"
            for d in (t1_dir / "iter-1", t1_dir / "iter-2", t2_dir):
                d.mkdir(parents=True)
            prof1 = scoring.summarize_run(
                [{"iter": 1, "requirements": {"a": False}, "integrity_ok": True, "outcome": "failed_checks", "pass": False, "elapsed_ms": 1000, "cumulative_elapsed_ms": 1000}, {"iter": 2, "requirements": {"a": True}, "integrity_ok": True, "outcome": "solved", "pass": True, "elapsed_ms": 2000, "cumulative_elapsed_ms": 3000}],
                max_iters=2, task_kind="polyglot", elapsed_ms=3000,
            )
            (t1_dir / "iter-1" / "metadata.json").write_text(json.dumps({"model": "m1", "prompt_sha256": "p1", "total_tokens": 100, "turns": 2, "cost_usd": 0.0}), encoding="utf-8")
            (t1_dir / "iter-2" / "metadata.json").write_text(json.dumps({"total_tokens": 250, "turns": 3, "cost_usd": 0.0}), encoding="utf-8")
            (t1_dir / "eval.json").write_text(json.dumps({"task": "t1", "energy_wh": 50.0, "outcome": "solved", "score_profile": prof1}), encoding="utf-8")
            (t2_dir / "metadata.json").write_text(json.dumps({"model": "m1", "total_tokens": 400, "turns": 4, "cost_usd": 0.25}), encoding="utf-8")
            (t2_dir / "eval.json").write_text(json.dumps({"task": "t2", "outcome": "solved", "score_profile": scoring.profile_from_checks({"a": True}, task_kind="polyglot", max_iters=1)}), encoding="utf-8")
            records = summarize_scores.load_records(root)
            self.assertNotIn("_iter_metadata", records[0][1])
            calls: list[tuple[str | None, str | None]] = []
            summary = summarize_scores.summarize(records, energy_lookup=lambda s, e: (calls.append((s, e)), 99.0)[1])
        self.assertEqual(len(calls), 1)
        group = summary["groups"][0]
        self.assertEqual((group["workflow"], group["total_tokens"], group["mean_iterations"], group["cost_total"], group["cost_currency"]), ("engineering", 750, 1.5, None, None))
        self.assertAlmostEqual(group["cost_usd_total"], 0.25)
        t1_pts = sorted((p for p in summary["points"] if p["task"] == "t1"), key=lambda p: p["iteration"])
        self.assertNotIn("iterations", t1_pts[0])
        self.assertEqual((t1_pts[0]["total_tokens"], t1_pts[0]["energy_wh"], t1_pts[0]["cost"]), (100, None, None))
        self.assertEqual((t1_pts[1]["total_tokens"], t1_pts[1]["energy_wh"], t1_pts[1]["cost_currency"], group["tasks"][0]["energy_wh"]), (350, 50.0, "EUR", 50.0))
        self.assertAlmostEqual(t1_pts[1]["cost"], 0.009)

    def test_query_vm_energy_wh_trapezoid_single_sample_and_errors(self) -> None:
        class _Opener:
            def __init__(self, body: bytes | Exception) -> None: self.body = body
            def open(self, _req: object, **_kw: object) -> io.BytesIO:
                if isinstance(self.body, Exception):
                    raise self.body
                return io.BytesIO(self.body)
        qvm, t0, t1 = summarize_scores.query_vm_energy_wh, "2026-01-01T00:00:00Z", "2026-01-01T01:00:00Z"
        trap = json.dumps({"status": "success", "data": {"result": [{"values": [[0, "100"], [1800, "200"], [3600, "200"]]}]}}).encode()
        single = json.dumps({"status": "success", "data": {"result": [{"values": [[10, "360"]]}]}}).encode()
        self.assertAlmostEqual(qvm("http://vm.local", "q", t0, t1, opener=_Opener(trap)), 175.0)
        self.assertAlmostEqual(qvm("http://vm.local", "q", t0, "2026-01-01T00:10:00Z", opener=_Opener(single)), 60.0)
        for bad in (_Opener(URLError("down")), _Opener(http.client.HTTPException("bad")), _Opener(b"x" * (1024 * 1024 + 5)), _Opener(b'{"status":"success","data":[]}')):
            self.assertIsNone(qvm("http://vm.local", "q", t0, t1, opener=bad))
        self.assertEqual((qvm("file:///etc/passwd", "q", t0, t1), qvm("http://vm.local", "q", None, t1)), (None, None))
        with mock.patch.object(summarize_scores, "query_vm_energy_wh", side_effect=AssertionError("network")) as mocked:
            summarize_scores.summarize([(Path("a/eval.json"), eval_doc("m", "raw", "t1", True))])
            mocked.assert_not_called()

    def test_render_interactive_scatter_offline_xss_and_axes(self) -> None:
        hostile = "</script><img src=x onerror=alert(1)>"
        with tempfile.TemporaryDirectory() as temp:
            root, out = Path(temp) / "in", Path(temp) / "out"
            for sub, doc in (("eng", {"task": hostile, "model": hostile, "energy_wh": 25.0, "total_tokens": 500, "turns": 3, "outcome": "solved", "score_profile": scoring.profile_from_checks({"a": True}, task_kind="polyglot", max_iters=1)}), ("pm", {"task": "pm-1", "model": "m2", "cost_usd": 0.05, "total_tokens": 300, "outcome": "solved", "score_profile": scoring.profile_from_checks({"a": True}, task_kind="workbench-pm", max_iters=1)})):
                (root / sub).mkdir(parents=True)
                (root / sub / "eval.json").write_text(json.dumps(doc), encoding="utf-8")
            self.assertEqual(render_scores.main(["--root", str(root), "--out-dir", str(out)]), 0)
            html = (out / "scatter.html").read_text(encoding="utf-8")
            with self.assertRaises(ValueError):
                render_scores.render_interactive_scatter({"groups": [], "points": [{"y_score": float("nan")}]}, out / "nan.html")
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                render_scores.main(["--root", str(root), "--out-dir", str(out), "--kwh-price", "-1"])
            with (out / "flat-scores.csv").open(encoding="utf-8") as fh:
                flat_hdr = next(csv.reader(fh))
        for col in ("workflow", "iterations", "total_tokens", "energy_wh", "cost_usd", "cost", "cost_currency"):
            self.assertIn(col, flat_hdr)
        for bad in ("http://", "https://", "<script src", "<link", "innerHTML"):
            self.assertNotIn(bad, html)
        for must in ('http-equiv="Content-Security-Policy"', "rawMax>0?rawMax:1", '<input id="logX" type="checkbox" checked>', '<input id="hideSmoke" type="checkbox"> Hide smoke tests', '<input id="showVerLinks" type="checkbox" checked> Show version arrows', 'id="fVer"', '<option value="models" selected>Model overall</option>', "Shape: ● Engineering   ■ PM", "Fill: Solid = pass  ○ = fail", "| pass: ", 'value="x_seconds"', 'value="total_tokens"', 'value="iteration"', 'value="energy_wh"', 'value="cost"', 'value="bb_c1_tps"', 'value="bb_c8_tps"', 'value="bb_pp128k_tps"', 'id="bbMode"', 'id="bbChart"', 'id="bbTable"'):
            self.assertIn(must, html)
        match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', html, re.DOTALL)
        payload = match.group(1) if match else ""
        self.assertTrue(payload and "</script>" not in payload and "<\\/script>" in payload and json.loads(payload)["groups"][0]["model"] == hostile)
        js_match = re.search(r"</script><script>(.*?)</script>", html, re.DOTALL)
        self.assertIsNotNone(js_match)
        if js_match is not None and (node_bin := shutil.which("node")):
            js_src = js_match.group(1)
            with tempfile.TemporaryDirectory() as js_tmp:
                js_path = Path(js_tmp) / "scatter.js"
                js_path.write_text(js_src, encoding="utf-8")
                res = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(res.returncode, 0, res.stderr)
            fmt_m = re.search(r"const fmt=[^\n]+\nconst fmtTick=[^\n]+\nconst verNorm=[^\n]+\nconst cmpVer=[^\n]+\nconst taskKey=[^\n]+\nconst computeSmokeKeys=[^\n]+", js_src)
            intel_m = re.search(r"const intelScore=[^\n]+\nconst mRows=[^\n]+", js_src)
            self.assertIsNotNone(fmt_m)
            self.assertIsNotNone(intel_m)
            if fmt_m is not None and intel_m is not None:
                check_js = fmt_m.group(0) + "\nconst withBB=r=>({...r,server_version:verNorm(r.server_version),bb_c1_tps:null,bb_c8_tps:null,bb_pp128k_tps:null});\n" + intel_m.group(0) + (
                    '\nconst checks=['
                    '[fmtTick(45,"x_seconds",[]),"45s"],'
                    '[fmtTick(300,"x_seconds",[]),"5m"],'
                    '[fmtTick(7200,"x_seconds",[]),"2.0h"],'
                    '[fmtTick(500,"total_tokens",[]),"500"],'
                    '[fmtTick(250000,"total_tokens",[]),"250k"],'
                    '[fmtTick(15000000,"total_tokens",[]),"15.0M"],'
                    '[fmtTick(250,"energy_wh",[]),"250 Wh"],'
                    '[fmtTick(1500,"energy_wh",[]),"1.50 kWh"],'
                    '[fmtTick(0.18,"cost",["EUR"]),"€0.18"],'
                    '[fmtTick(0.0042,"cost",["EUR"]),"€0.0042"],'
                    '[fmtTick(0.25,"cost",["USD"]),"$0.25"],'
                    '[fmtTick(2.5,"iteration",[]),"2.5"],'
                    '[fmtTick(128.4,"bb_c1_tps",[]),"128 tok/s"],'
                    '[fmtTick(1500,"bb_pp128k_tps",[]),"1.5k tok/s"]'
                    '];'
                    'for(const[a,b]of checks)if(a!==b)throw new Error(`${a}!==${b}`);'
                    'const spts=['
                    '{model:"m1",suite:"poly",task:"easy",mode:"raw",is_final:true,valid:true,pass:true,y_score:100},'
                    '{model:"m2",suite:"poly",task:"easy",mode:"raw",is_final:true,valid:true,pass:true,y_score:100},'
                    '{model:"m1",suite:"poly",task:"hard",mode:"raw",is_final:true,valid:true,pass:true,y_score:100},'
                    '{model:"m2",suite:"poly",task:"hard",mode:"raw",is_final:true,valid:true,pass:false,y_score:80,outcome:"failed_checks"},'
                    '{model:"m2",suite:"poly",task:"timeout",mode:"raw",is_final:true,valid:true,pass:false,y_score:100,outcome:"non_convergence"}'
                    '];'
                    'const sk=computeSmokeKeys(spts);'
                    'if(!sk.has(taskKey("poly","easy","raw")))throw new Error("missing smoke task");'
                    'if(sk.has(taskKey("poly","hard","raw")))throw new Error("false smoke task");'
                    'const mr=mRows(spts.filter(p=>p.model==="m2"&&!sk.has(taskKey(p.suite,p.task,p.mode))));'
                    'if(mr.length!==1||mr[0].y_score!==65||mr[0].outcome!=="strict 0/2"||mr[0].task!=="0/2 solved")throw new Error("bad intel mRows: "+JSON.stringify(mr));'
                )
                tick_res = subprocess.run([node_bin, "-e", check_js], capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(tick_res.returncode, 0, tick_res.stderr)

    def test_power_series_lookup_interpolation_host_filter_and_packed_sharing(
        self,
    ) -> None:
        base_ts = 1767225600  # 2026-01-01T00:00:00Z
        series_doc = {
            "status": "success",
            "data": {
                "result": [
                    {
                        "values": [
                            [base_ts, "100"],
                            [base_ts + 60, "220"],
                            [base_ts + 120, "220"],
                            [base_ts + 180, "100"],
                        ],
                    },
                ],
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            series_path = root / "tapo.json"
            series_path.write_text(json.dumps(series_doc), encoding="utf-8")
            lookup = summarize_scores.load_power_series_lookup(series_path)
            short_wh = lookup("2026-01-01T00:00:15Z", "2026-01-01T00:00:45Z")
            self.assertIsNotNone(short_wh)
            self.assertAlmostEqual(short_wh or 0.0, 1.3333, places=4)
            self.assertIsNone(lookup("2026-01-01T00:10:00Z", "2026-01-01T00:11:00Z"))
            self.assertIsNone(lookup("2025-12-31T23:00:00Z", "2026-01-01T00:01:00Z"))
            self.assertIsNone(lookup("2026-01-01T00:01:00Z", "2026-01-01T01:03:00Z"))

            def rec(
                sub: str,
                model: str,
                host: str,
                exec_mode: str,
                start: str,
                end: str,
            ) -> tuple[Path, dict]:
                doc = eval_doc(model, "raw", sub, True)
                doc.update(
                    host=host,
                    execution_mode=exec_mode,
                    run_id="pack-1",
                    started_utc=start,
                    finished_utc=end,
                )
                return root / sub / "eval.json", doc

            records = [
                rec("m1-overlap", "m1", "radiance", "packed", "2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z"),
                rec("m2-overlap", "m2", "radiance", "packed", "2026-01-01T00:00:20Z", "2026-01-01T00:01:20Z"),
                rec("m1-solo-tail", "m1", "radiance", "packed", "2026-01-01T00:02:00Z", "2026-01-01T00:03:00Z"),
                rec("m3-strata", "m3", "strata", "solo", "2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z"),
            ]
            summary = summarize_scores.summarize(
                records,
                power_series=series_path,
                power_host="radiance",
            )
        by_task = {pt["task"]: pt for pt in summary["points"]}
        # [0, 60] trapezoid = 0.5*(100+220)*60/3600 = 2.6667 Wh; shared across 2 overlapping packed models -> 1.3333 Wh.
        self.assertAlmostEqual(by_task["m1-overlap"]["energy_wh"], 1.3333, places=3)
        # [120, 180] trapezoid = 0.5*(220+100)*60/3600 = 2.6667 Wh; no overlapping partner -> full 2.6667 Wh.
        self.assertAlmostEqual(by_task["m1-solo-tail"]["energy_wh"], 2.6667, places=3)
        # m2-overlap [20, 80] overlaps m1-overlap -> halved.
        full_m2 = lookup("2026-01-01T00:00:20Z", "2026-01-01T00:01:20Z") or 0.0
        self.assertAlmostEqual(by_task["m2-overlap"]["energy_wh"], round(full_m2 / 2, 4), places=4)
        # Strata excluded by power_host="radiance".
        self.assertIsNone(by_task["m3-strata"]["energy_wh"])

    def test_power_series_gap_guard_and_multi_host_cli(self) -> None:
        base_ts = 1767225600  # 2026-01-01T00:00:00Z
        gap_doc = {
            "status": "success",
            "data": {
                "result": [
                    {
                        "values": [
                            [base_ts, "100"],
                            [base_ts + 60, "100"],
                            [base_ts + 7260, "200"],
                            [base_ts + 7320, "200"],
                        ],
                    },
                ],
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            gap_path = root / "gap.json"
            gap_path.write_text(json.dumps(gap_doc), encoding="utf-8")
            gap_lookup = summarize_scores.load_power_series_lookup(gap_path)
            self.assertIsNone(gap_lookup("2026-01-01T00:00:00Z", "2026-01-01T02:02:00Z"))
            self.assertIsNone(gap_lookup("2026-01-01T01:00:00Z", "2026-01-01T01:01:00Z"))
            self.assertAlmostEqual(
                gap_lookup("2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z") or 0.0,
                1.6667,
                places=4,
            )
            self.assertAlmostEqual(
                gap_lookup("2026-01-01T02:01:00Z", "2026-01-01T02:02:00Z") or 0.0,
                3.3333,
                places=4,
            )

            rad_path, str_path = root / "radiance.json", root / "strata.json"
            for p, watts in ((rad_path, "360"), (str_path, "120")):
                p.write_text(
                    json.dumps(
                        {
                            "status": "success",
                            "data": {"result": [{"values": [[base_ts, watts], [base_ts + 60, watts]]}]},
                        },
                    ),
                    encoding="utf-8",
                )
            parser = summarize_scores.argparse.ArgumentParser()
            summarize_scores.add_vm_cli_args(parser)
            args = parser.parse_args(
                ["--power-series", f"radiance={rad_path}", "--power-series", f"strata={str_path}"],
            )
            summarize_scores.validate_cli_options(parser, args)
            records = []
            for host, model in (("radiance", "m-rad"), ("strata", "m-str"), ("basalt", "m-bas")):
                doc = eval_doc(model, "raw", f"t-{host}", True)
                doc.update(
                    host=host,
                    execution_mode="solo",
                    started_utc="2026-01-01T00:00:00Z",
                    finished_utc="2026-01-01T00:01:00Z",
                )
                records.append((root / host / "eval.json", doc))
            summary = summarize_scores.summarize(
                records,
                **summarize_scores.vm_kwargs_from_args(args),
            )
        by_host = {pt["host"]: pt for pt in summary["points"]}
        self.assertAlmostEqual(by_host["radiance"]["energy_wh"], 6.0, places=4)
        self.assertAlmostEqual(by_host["strata"]["energy_wh"], 2.0, places=4)
        self.assertIsNone(by_host["basalt"]["energy_wh"])

    def test_power_series_per_model_no_packed_division_and_duplicate_key_error(
        self,
    ) -> None:
        base_ts = 1767225600  # 2026-01-01T00:00:00Z
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pair_a, pair_b, wall = root / "pairA.json", root / "pairB.json", root / "wall.json"
            for p, watts in ((pair_a, "180"), (pair_b, "240"), (wall, "600")):
                p.write_text(
                    json.dumps(
                        {
                            "status": "success",
                            "data": {"result": [{"values": [[base_ts, watts], [base_ts + 60, watts]]}]},
                        },
                    ),
                    encoding="utf-8",
                )
            records = []
            for model, task in (("m1", "t-m1"), ("m2", "t-m2")):
                doc = eval_doc(model, "raw", task, True)
                doc.update(
                    host="radiance",
                    execution_mode="packed",
                    run_id="pack-gpu-1",
                    started_utc="2026-01-01T00:00:00Z",
                    finished_utc="2026-01-01T00:01:00Z",
                )
                records.append((root / model / "eval.json", doc))

            # Per-model bindings (m1=pairA, m2=pairB) are NOT divided by 2.
            parser = summarize_scores.argparse.ArgumentParser()
            summarize_scores.add_vm_cli_args(parser)
            args = parser.parse_args(
                ["--power-series", f"m1={pair_a}", "--power-series", f"m2={pair_b}"],
            )
            summarize_scores.validate_cli_options(parser, args)
            per_model_summary = summarize_scores.summarize(
                records,
                **summarize_scores.vm_kwargs_from_args(args),
            )
            by_model = {pt["model"]: pt for pt in per_model_summary["points"]}
            self.assertAlmostEqual(by_model["m1"]["energy_wh"], 3.0, places=4)
            self.assertAlmostEqual(by_model["m2"]["energy_wh"], 4.0, places=4)

            # Shared host-level binding (radiance=wall) still divides 10.0 Wh by 2 -> 5.0 Wh.
            args_shared = parser.parse_args(["--power-series", f"radiance={wall}"])
            summarize_scores.validate_cli_options(parser, args_shared)
            shared_summary = summarize_scores.summarize(
                records,
                **summarize_scores.vm_kwargs_from_args(args_shared),
            )
            by_model_shared = {pt["model"]: pt for pt in shared_summary["points"]}
            self.assertAlmostEqual(by_model_shared["m1"]["energy_wh"], 5.0, places=4)
            self.assertAlmostEqual(by_model_shared["m2"]["energy_wh"], 5.0, places=4)

            # Duplicate KEY in --power-series raises parser.error.
            args_dup = parser.parse_args(
                ["--power-series", f"m1={pair_a}", "--power-series", f"m1={pair_b}"],
            )
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                summarize_scores.validate_cli_options(parser, args_dup)

    def test_load_betterbench_summaries_and_scatter_panel(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bb_dir, ev_dir, out_dir = root / "bb", root / "evals", root / "out"
            iso_dir = bb_dir / "glm-tp4-iso"
            sim_dir = bb_dir / "glm-tp4-sim"
            bad_dir = bb_dir / "malformed"
            non_bb_dir = bb_dir / "not-bb"
            for d in (iso_dir, sim_dir, bad_dir, non_bb_dir, ev_dir / "t1"):
                d.mkdir(parents=True)
            iso_doc = {
                "schema": 2,
                "env": {"model": "glm5.3-flash", "max_model_len": 262144},
                "notes": {"host": "radiance", "shape": "tp4", "mode": "isolated", "cards": "0,1,2,3"},
                "concurrency": [
                    {"level": 1, "ok": 12, "requests": 12, "aggregate_tps": 90.0, "ttft_ms": [100.0, 200.0, 150.0], "decode_tps": [88.0, 92.0, 90.0]},
                    {"level": 2, "ok": 12, "requests": 12, "aggregate_tps": 160.0, "ttft_ms": [180.0, 220.0], "decode_tps": [78.0, 82.0]},
                    {"level": 4, "ok": 12, "requests": 12, "aggregate_tps": 280.0, "ttft_ms": [300.0], "decode_tps": [70.0]},
                    {"level": 8, "ok": 12, "requests": 12, "aggregate_tps": 400.0, "ttft_ms": [500.0, 700.0, 600.0], "decode_tps": [48.0, 52.0, 50.0]},
                ],
                "prefill": [
                    {"target_depth": 2000, "pp_tps": [3000.0, 3200.0], "ttft_ms": [600.0, 650.0]},
                    {"target_depth": 32000, "pp_tps": [2400.0, 2600.0, 2500.0], "ttft_ms": [12000.0, 13000.0]},
                    {"target_depth": 128000, "pp_tps": [1700.0, 1900.0, 1800.0], "ttft_ms": [70000.0, 72000.0]},
                ],
            }
            sim_doc = {
                "schema": 2,
                "env": {"model": "glm5.3-flash", "max_model_len": 262144},
                "notes": {"host": "radiance", "shape": "tp2", "mode": "simultaneous-concurrency", "cards": "0,1"},
                "concurrency": [
                    {"level": 1, "ok": 12, "requests": 12, "aggregate_tps": 55.0, "ttft_ms": [200.0], "decode_tps": [55.0]},
                    {"level": 8, "ok": 12, "requests": 12, "aggregate_tps": 210.0, "ttft_ms": [900.0], "decode_tps": [26.0]},
                ],
                "prefill": [],
            }
            (iso_dir / "results.json").write_text(json.dumps(iso_doc), encoding="utf-8")
            (sim_dir / "results.json").write_text(json.dumps(sim_doc), encoding="utf-8")
            (bad_dir / "results.json").write_text("{not valid json", encoding="utf-8")
            (non_bb_dir / "results.json").write_text(json.dumps({"status": "not-run"}), encoding="utf-8")

            summaries = render_scores.load_betterbench_summaries(bb_dir)
            self.assertEqual([s["label"] for s in summaries], ["glm-tp4-iso", "glm-tp4-sim"])
            iso = summaries[0]
            self.assertEqual(iso["model"], "glm5.3-flash")
            self.assertEqual(iso["host"], "radiance")
            self.assertEqual(iso["shape"], "tp4")
            self.assertEqual(iso["cards"], "0,1,2,3")
            self.assertEqual(iso["max_model_len"], 262144)
            self.assertEqual(
                (iso["c1_tps"], iso["c2_tps"], iso["c4_tps"], iso["c8_tps"], iso["c8_ttft_ms"], iso["pp32k_tps"], iso["pp128k_tps"]),
                (90.0, 160.0, 280.0, 400.0, 600.0, 2500.0, 1800.0),
            )
            self.assertEqual(iso["concurrency"][3]["per_stream_tps"], 50.0)
            self.assertEqual(iso["concurrency"][0]["ttft_p50_ms"], 150.0)
            self.assertEqual(iso["concurrency"][0]["decode_p50_tps"], 90.0)

            ev_doc = eval_doc("glm5.3-flash", "raw", "t1", True)
            ev_doc["host"] = "radiance"
            (ev_dir / "t1" / "eval.json").write_text(json.dumps(ev_doc), encoding="utf-8")
            rc = render_scores.main(
                ["--root", str(ev_dir), "--out-dir", str(out_dir), "--betterbench-dir", str(bb_dir)],
            )
            self.assertEqual(rc, 0)
            html = (out_dir / "scatter.html").read_text(encoding="utf-8")
            match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', html, re.DOTALL)
            self.assertIsNotNone(match)
            embedded = json.loads(match.group(1)) if match else {}
            self.assertEqual(len(embedded.get("betterbench", [])), 2)
            js_match = re.search(r"</script><script>(.*?)</script>", html, re.DOTALL)
            self.assertIsNotNone(js_match)
            if js_match is not None and (node_bin := shutil.which("node")):
                js_src = js_match.group(1)
                with tempfile.TemporaryDirectory() as js_tmp:
                    js_path = Path(js_tmp) / "scatter_bb.js"
                    js_path.write_text(js_src, encoding="utf-8")
                    res = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(res.returncode, 0, res.stderr)
                ver_m = re.search(r"const verNorm=[^\n]+\nconst cmpVer=[^\n]+", js_src)
                bb_m = re.search(r"const bbBetter=[^\n]+\nBB\.forEach[^\n]+\nconst bbFor=[^\n]+\nconst withBB=[^\n]+", js_src)
                self.assertIsNotNone(ver_m)
                self.assertIsNotNone(bb_m)
                if ver_m is not None and bb_m is not None:
                    # Feed simultaneous first, isolated second to confirm isolated wins.
                    bb_check = (
                        ver_m.group(0)
                        + f"\nconst BB={json.dumps([summaries[1], summaries[0]])},bbMapV=new Map(),bbMap=new Map(),bbAny=new Map();\n"
                        + bb_m.group(0)
                        + '\nconst joined=withBB({model:"glm5.3-flash",host:"radiance",server_version:"unrecorded"});'
                        'if(joined.bb_c1_tps!==90||joined.bb_c8_tps!==400||joined.bb_pp128k_tps!==1800)throw new Error("bad join: "+JSON.stringify(joined));'
                    )
                    join_res = subprocess.run([node_bin, "-e", bb_check], capture_output=True, text=True, timeout=10, check=False)
                    self.assertEqual(join_res.returncode, 0, join_res.stderr)

    def test_checkpoint_server_version_inference(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packed_dir = root / "packed-run" / "m-pack" / "polyglot"
            solo_dir = root / "solo-run" / "m-solo" / "polyglot"
            int_only_dir = root / "int-only" / "m-int" / "polyglot"
            explicit_dir = root / "explicit-run" / "m-exp" / "polyglot"
            for d in (packed_dir, solo_dir, int_only_dir, explicit_dir):
                d.mkdir(parents=True)
            (root / "packed-run" / "checkpoint.json").write_text(
                json.dumps({"version": 2, "fleet_before": {"version": "2.13.0"}}),
                encoding="utf-8",
            )
            (root / "solo-run" / "checkpoint.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "models": {"m-solo": {"fleet_loaded": {"version": "2.14.0"}}},
                    },
                ),
                encoding="utf-8",
            )
            (root / "int-only" / "checkpoint.json").write_text(
                json.dumps({"version": 1, "fleet_before": {"version": 1}}),
                encoding="utf-8",
            )
            (root / "explicit-run" / "checkpoint.json").write_text(
                json.dumps({"version": 2, "fleet_before": {"version": "2.13.0"}}),
                encoding="utf-8",
            )
            (packed_dir / "eval.json").write_text(
                json.dumps(eval_doc("m-pack", "raw", "t-pack", True)),
                encoding="utf-8",
            )
            (solo_dir / "eval.json").write_text(
                json.dumps(eval_doc("m-solo", "raw", "t-solo", True)),
                encoding="utf-8",
            )
            (int_only_dir / "eval.json").write_text(
                json.dumps(eval_doc("m-int", "raw", "t-int", True)),
                encoding="utf-8",
            )
            exp_doc = eval_doc("m-exp", "raw", "t-exp", True)
            exp_doc["server_version"] = "2.15.0"
            (explicit_dir / "eval.json").write_text(json.dumps(exp_doc), encoding="utf-8")

            records = summarize_scores.load_records(root)
        by_task = {doc["task"]: doc for _p, doc in records}
        self.assertEqual(by_task["t-pack"].get("server_version"), "2.13.0")
        self.assertEqual(by_task["t-solo"].get("server_version"), "2.14.0")
        self.assertNotIn("server_version", by_task["t-int"])
        self.assertEqual(by_task["t-exp"].get("server_version"), "2.15.0")

    def test_version_map_precedence_errors_and_multi_version_grouping(self) -> None:
        parser = summarize_scores.argparse.ArgumentParser()
        summarize_scores.add_vm_cli_args(parser)
        for bad_argv in (
            ["--version-map", "=2.13.0"],
            ["--version-map", "radiance="],
            ["--version-map", "radiance=2.13.0", "--version-map", "radiance=2.14.0"],
            ["--version-map", "2.13.0", "--version-map", "2.14.0"],
        ):
            args_bad = parser.parse_args(bad_argv)
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                summarize_scores.validate_cli_options(parser, args_bad)

        args = parser.parse_args(
            [
                "--version-map", "run-a=2.14.0",
                "--version-map", "radiance/m-hm=2.13.5",
                "--version-map", "m-mod=2.13.2",
                "--version-map", "radiance=2.13.0",
                "--version-map", "2.12.0",
            ],
        )
        summarize_scores.validate_cli_options(parser, args)

        def make_rec(
            task: str,
            model: str,
            host: str,
            run_id: str,
            explicit: str | None = None,
        ) -> tuple[Path, dict]:
            doc = eval_doc(model, "raw", task, True)
            doc.update(host=host, execution_mode="solo", run_id=run_id)
            if explicit is not None:
                doc["server_version"] = explicit
            return Path(f"{task}/eval.json"), doc

        records = [
            make_rec("t-explicit", "m-a", "radiance", "run-a", explicit="2.15.0"),
            make_rec("t-run", "m-hm", "radiance", "run-a"),
            make_rec("t-hm", "m-hm", "radiance", "run-b"),
            make_rec("t-mod", "m-mod", "radiance", "run-b"),
            make_rec("t-host", "m-other", "radiance", "run-b"),
            make_rec("t-def", "m-other", "strata", "run-b"),
        ]
        summary = summarize_scores.summarize(
            records,
            **summarize_scores.vm_kwargs_from_args(args),
        )
        by_task = {pt["task"]: pt["server_version"] for pt in summary["points"]}
        self.assertEqual(
            by_task,
            {
                "t-explicit": "2.15.0",
                "t-run": "2.14.0",
                "t-hm": "2.13.5",
                "t-mod": "2.13.2",
                "t-host": "2.13.0",
                "t-def": "2.12.0",
            },
        )

        # Multi-version grouping with backward-compatible 5-tuple planned.
        v_recs = [
            make_rec("t1", "m-x", "radiance", "r-old", explicit="2.13.0"),
            make_rec("t1", "m-x", "radiance", "r-new", explicit="2.14.0"),
        ]
        planned_total = 4
        planned = {("m-x", "raw", "coding", "radiance", "solo"): planned_total}
        v_summary = summarize_scores.summarize(v_recs, planned=planned)
        self.assertEqual(
            sorted(g["server_version"] for g in v_summary["groups"]),
            ["2.13.0", "2.14.0"],
        )
        self.assertTrue(
            all(g["aggregate"]["planned_tasks"] == planned_total for g in v_summary["groups"]),
        )

    def test_betterbench_server_version_and_cross_version_scatter_js(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bb_dir, ev_dir, out_dir = root / "bb", root / "evals", root / "out"
            for sub in ("v213", "v214", "vmap"):
                (bb_dir / sub).mkdir(parents=True)
            for sub, ver, c1, c8 in (
                ("v213", "2.13.0", 80.0, 320.0),
                ("v214", "2.14.0", 95.0, 410.0),
            ):
                (bb_dir / sub / "results.json").write_text(
                    json.dumps(
                        {
                            "schema": 2,
                            "env": {"model": "glm5.3-flash"},
                            "notes": {"host": "radiance", "server_version": ver, "mode": "isolated"},
                            "concurrency": [
                                {"level": 1, "ok": 8, "requests": 8, "aggregate_tps": c1, "ttft_ms": [120.0], "decode_tps": [c1]},
                                {"level": 8, "ok": 8, "requests": 8, "aggregate_tps": c8, "ttft_ms": [400.0], "decode_tps": [c8 / 8]},
                            ],
                            "prefill": [],
                        },
                    ),
                    encoding="utf-8",
                )
            (bb_dir / "vmap" / "results.json").write_text(
                json.dumps(
                    {
                        "schema": 2,
                        "env": {"model": "other-m"},
                        "notes": {"host": "strata"},
                        "concurrency": [{"level": 1, "ok": 4, "requests": 4, "aggregate_tps": 60.0, "ttft_ms": [90.0], "decode_tps": [60.0]}],
                        "prefill": [],
                    },
                ),
                encoding="utf-8",
            )
            bb_list = render_scores.load_betterbench_summaries(
                bb_dir,
                server_version_by_key={"vmap": "2.14.1"},
            )
            self.assertEqual(
                {b["label"]: b["server_version"] for b in bb_list},
                {"v213": "2.13.0", "v214": "2.14.0", "vmap": "2.14.1"},
            )
            for sub, ver, passed in (("r1", "2.13.0", False), ("r2", "2.14.0", True)):
                (ev_dir / sub).mkdir(parents=True)
                doc = eval_doc("glm5.3-flash", "raw", "t1", passed)
                doc.update(host="radiance", execution_mode="solo", run_id=sub, server_version=ver)
                (ev_dir / sub / "eval.json").write_text(json.dumps(doc), encoding="utf-8")
            rc = render_scores.main(
                ["--root", str(ev_dir), "--out-dir", str(out_dir), "--betterbench-dir", str(bb_dir)],
            )
            self.assertEqual(rc, 0)
            with (out_dir / "flat-scores.csv").open(encoding="utf-8") as fh:
                self.assertIn("server_version", next(csv.reader(fh)))
            with (out_dir / "scatter-points.csv").open(encoding="utf-8") as fh:
                self.assertIn("server_version", next(csv.reader(fh)))
            html = (out_dir / "scatter.html").read_text(encoding="utf-8")
            self.assertIn("vArrow", html)
            js_match = re.search(r"</script><script>(.*?)</script>", html, re.DOTALL)
            self.assertIsNotNone(js_match)
            if js_match is not None and (node_bin := shutil.which("node")):
                js_src = js_match.group(1)
                ver_m = re.search(r"const verNorm=[^\n]+\nconst cmpVer=[^\n]+", js_src)
                bb_m = re.search(r"const bbBetter=[^\n]+\nBB\.forEach[^\n]+\nconst bbFor=[^\n]+\nconst withBB=[^\n]+", js_src)
                intel_m = re.search(r"const intelScore=[^\n]+\nconst mRows=[^\n]+", js_src)
                self.assertIsNotNone(ver_m)
                self.assertIsNotNone(bb_m)
                self.assertIsNotNone(intel_m)
                if ver_m is not None and bb_m is not None and intel_m is not None:
                    js_check = (
                        ver_m.group(0)
                        + f"\nconst BB={json.dumps(bb_list)},bbMapV=new Map(),bbMap=new Map(),bbAny=new Map();\n"
                        + bb_m.group(0)
                        + "\n"
                        + intel_m.group(0)
                        + "\n"
                        + 'if(!(cmpVer("2.9.0","2.13.0")<0&&cmpVer("2.13.0","2.14.0")<0&&cmpVer("unrecorded","2.13.0")<0))throw new Error("cmpVer failed");'
                        + 'const j13=withBB({model:"glm5.3-flash",host:"radiance",server_version:"2.13.0"});'
                        + 'const j14=withBB({model:"glm5.3-flash",host:"radiance",server_version:"2.14.0"});'
                        + 'if(j13.bb_c1_tps!==80||j14.bb_c1_tps!==95)throw new Error("versioned bbFor failed");'
                        + "const rows=mRows(["
                        + '{model:"glm5.3-flash",host:"radiance",execution_mode:"solo",server_version:"2.13.0",run_id:"r1",workflow:"engineering",suite:"spec",is_final:true,valid:true,pass:false,y_score:50,x_seconds:100},'
                        + '{model:"glm5.3-flash",host:"radiance",execution_mode:"solo",server_version:"2.14.0",run_id:"r2",workflow:"engineering",suite:"spec",is_final:true,valid:true,pass:true,y_score:100,x_seconds:80}'
                        + "]);"
                        + 'if(rows.length!==2||rows[0].bb_c1_tps!==80||rows[1].bb_c1_tps!==95)throw new Error("mRows multi-version failed: "+JSON.stringify(rows));'
                    )
                    res = subprocess.run([node_bin, "-e", js_check], capture_output=True, text=True, timeout=10, check=False)
                    self.assertEqual(res.returncode, 0, res.stderr)

            # Verify --server-version filter restricts outputs to 2.14.0.
            out_filt = root / "out-214"
            rc2 = render_scores.main(
                ["--root", str(ev_dir), "--out-dir", str(out_filt), "--betterbench-dir", str(bb_dir), "--server-version", "2.14.0"],
            )
            self.assertEqual(rc2, 0)
            filt_scores = json.loads((out_filt / "scores.json").read_text(encoding="utf-8"))
            self.assertEqual([g["server_version"] for g in filt_scores["groups"]], ["2.14.0"])

    def test_kv_capacity_loader_cli_and_js_math(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ev_dir, out_dir = root / "evals", root / "out"
            ev_dir.mkdir(parents=True)
            doc = eval_doc("mistral-5-nano", "raw", "t1", True)
            doc.update(host="radiance", execution_mode="solo", run_id="r1", server_version="2.14.0")
            (ev_dir / "eval.json").write_text(json.dumps(doc), encoding="utf-8")

            # Missing & invalid JSON files return [].
            self.assertEqual(render_scores.load_kv_capacity(root / "missing.json"), [])
            bad_json = root / "bad.json"
            bad_json.write_text("{not json", encoding="utf-8")
            self.assertEqual(render_scores.load_kv_capacity(bad_json), [])

            raw_entries = [
                {
                    "model": "mistral-5-nano",
                    "host": "radiance",
                    "shape": "tp2",
                    "server_version": "2.14.0",
                    "kv_max_tokens": 1_048_848,
                    "kv_max_bytes": 17_179_869_184,
                    "max_num_seqs": 8,
                    "max_model_len": 262_144,
                    "kv_dtype": "fp8",
                },
                {
                    "model": "muse",
                    "host": "radiance",
                    "shape": "tp2",
                    "kv_max_tokens": 5_045_408,
                    "max_num_seqs": 8,
                },
                {
                    "model": "hy4.1-tp2",
                    "host": "radiance",
                    "label": "hy-special",
                    "kv_max_tokens": 301_704,
                    "max_num_seqs": 8,
                },
                {
                    "model": "qwen3.8",
                    "host": "strata",
                    "kv_max_tokens": 1_600_000,
                    "max_num_seqs": 8,
                    "max_model_len": 200_000,
                    "kv_dtype": "bf16",
                },
                # Malformed entries that must be skipped cleanly.
                {"model": "", "kv_max_tokens": 100_000, "max_num_seqs": 4},
                {"model": "bad-zero", "kv_max_tokens": 0, "max_num_seqs": 4},
                {"model": "bad-bool", "kv_max_tokens": True, "max_num_seqs": 4},
                {"model": "bad-seqs", "kv_max_tokens": 100_000, "max_num_seqs": -1},
                "not-a-dict",
            ]
            list_path = root / "kv-list.json"
            list_path.write_text(json.dumps(raw_entries), encoding="utf-8")
            wrapped_path = root / "kv-wrapped.json"
            wrapped_path.write_text(json.dumps({"models": raw_entries}), encoding="utf-8")

            vmap = {"hy-special": "2.13.5", "radiance/muse": "2.13.0"}
            loaded_list = render_scores.load_kv_capacity(
                list_path,
                server_version_by_key=vmap,
                default_server_version="2.12.0",
            )
            loaded_wrapped = render_scores.load_kv_capacity(
                wrapped_path,
                server_version_by_key=vmap,
                default_server_version="2.12.0",
            )
            self.assertEqual(loaded_list, loaded_wrapped)
            self.assertEqual(
                {e["model"]: e["server_version"] for e in loaded_list},
                {
                    "mistral-5-nano": "2.14.0",
                    "muse": "2.13.0",
                    "hy4.1-tp2": "2.13.5",
                    "qwen3.8": "2.12.0",
                },
            )

            rc = render_scores.main(
                [
                    "--root", str(ev_dir),
                    "--out-dir", str(out_dir),
                    "--kv-capacity-json", str(wrapped_path),
                    "--version-map", "hy-special=2.13.5",
                    "--version-map", "radiance/muse=2.13.0",
                    "--version-map", "2.12.0",
                ],
            )
            self.assertEqual(rc, 0)
            html = (out_dir / "scatter.html").read_text(encoding="utf-8")
            for token in (
                'value="kv_sessions_at_ctx"',
                'value="kv_max_tokens"',
                'id="targetCtx"',
                'id="kvSection"',
                'id="kvChart"',
                'id="kvTable"',
                "Hover or click any model in legend or table to spotlight",
                "function applyKVFocus()",
                "const placeTip=",
                "Shared at ",
                "Overlapping (",
            ):
                self.assertIn(token, html)
            data_m = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', html, re.DOTALL)
            self.assertIsNotNone(data_m)
            if data_m is not None:
                payload = json.loads(data_m.group(1))
                self.assertEqual([e["model"] for e in payload["kv_capacity"]], ["mistral-5-nano", "muse", "hy4.1-tp2", "qwen3.8"])

            # Verify --server-version filters embedded kv_capacity entries.
            out_v14 = root / "out-v14"
            rc_filt = render_scores.main(
                [
                    "--root", str(ev_dir),
                    "--out-dir", str(out_v14),
                    "--kv-capacity-json", str(wrapped_path),
                    "--server-version", "2.14.0",
                ],
            )
            self.assertEqual(rc_filt, 0)
            filt_html = (out_v14 / "scatter.html").read_text(encoding="utf-8")
            filt_m = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', filt_html, re.DOTALL)
            self.assertIsNotNone(filt_m)
            if filt_m is not None:
                filt_payload = json.loads(filt_m.group(1))
                self.assertEqual([e["model"] for e in filt_payload["kv_capacity"]], ["mistral-5-nano"])

            # Validate JS syntax with node --check and verify KV math & ticks with node -e.
            js_m = re.search(r"</script><script>(.*?)</script>", html, re.DOTALL)
            self.assertIsNotNone(js_m)
            if js_m is not None and (node_bin := shutil.which("node")):
                js_src = js_m.group(1)
                js_path = root / "scatter_kv.js"
                js_path.write_text(js_src, encoding="utf-8")
                chk = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(chk.returncode, 0, chk.stderr)

                fmt_m = re.search(r"const fmt=[^\n]+\nconst fmtTick=[^\n]+", js_src)
                ver_m = re.search(r"const verNorm=[^\n]+", js_src)
                kv_m = re.search(
                    r"KV\.forEach[^\n]+\nconst kvFor=[^\n]+\nconst sessionsAtCtx=[^\n]+\nconst ctxAtFullC=[^\n]+\nconst withKV=[^\n]+",
                    js_src,
                )
                self.assertIsNotNone(fmt_m)
                self.assertIsNotNone(ver_m)
                self.assertIsNotNone(kv_m)
                if fmt_m is not None and ver_m is not None and kv_m is not None:
                    kv_script = (
                        fmt_m.group(0)
                        + "\n"
                        + ver_m.group(0)
                        + f"\nconst KV={json.dumps(loaded_list)},kvMapV=new Map(),kvMap=new Map(),kvAny=new Map();\n"
                        + kv_m.group(0)
                        + "\n"
                        + "const byM=Object.fromEntries(KV.map(k=>[k.model,k]));"
                        + 'if(sessionsAtCtx(byM["mistral-5-nano"],200000)!==5)throw new Error("mistral @200k");'
                        + 'if(ctxAtFullC(byM["mistral-5-nano"])!==131106)throw new Error("mistral fullC");'
                        + 'if(sessionsAtCtx(byM["muse"],200000)!==8)throw new Error("muse @200k cap");'
                        + 'if(sessionsAtCtx(byM["hy4.1-tp2"],200000)!==1)throw new Error("hy4.1 @200k");'
                        + 'if(sessionsAtCtx(byM["qwen3.8"],262144)!==0)throw new Error("qwen max_model_len cutoff");'
                        + 'if(sessionsAtCtx(byM["qwen3.8"],200000)!==8)throw new Error("qwen @200k");'
                        + 'if(ctxAtFullC(byM["qwen3.8"])!==200000)throw new Error("qwen fullC clamp");'
                        + 'const en=withKV({model:"mistral-5-nano",host:"radiance",server_version:"2.14.0"},200000);'
                        + 'if(en.kv_sessions_at_ctx!==5||en.kv_max_tokens!==1048848||en.kv_ctx_full_c!==131106)throw new Error("withKV: "+JSON.stringify(en));'
                        + 'const fallback=kvFor({model:"qwen3.8",host:"unrecorded",server_version:"unrecorded"});'
                        + 'if(!fallback||fallback.model!=="qwen3.8")throw new Error("kvFor unrecorded fallback");'
                        + 'if(fmtTick(5,"kv_sessions_at_ctx",[])!=="5 sess")throw new Error("fmtTick sess");'
                        + 'if(fmtTick(1000000,"kv_max_tokens",[])!=="1.0M"||fmtTick(780000,"kv_max_tokens",[])!=="780k")throw new Error("fmtTick pool");'
                    )
                    ev_res = subprocess.run([node_bin, "-e", kv_script], capture_output=True, text=True, timeout=10, check=False)
                    self.assertEqual(ev_res.returncode, 0, ev_res.stderr)

if __name__ == "__main__":
    unittest.main()
