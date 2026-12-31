"""Tests for the fail-closed fleet queue safety checks."""

import contextlib
import http.client
import http.server
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch
from urllib import parse

import fleet_queue
import relay
from suites import long_context

SECOND_THREAD_CALL = 2


def fleet_doc(*models: tuple[str, str, int, int, bool]) -> dict:
    return {
        "models": [
            {
                "id": model,
                "state": state,
                "in_flight": active,
                "waiting": queued,
                "pinned": pinned,
                "loads": 0 if state in {"cold", "failed"} else 1,
                "unloads": 0,
                "parks": 0,
            }
            for model, state, active, queued, pinned in models
        ],
        "cards": [{"card": 0, "queues": 0, "free_bytes": 10**10}],
    }


class FakeClient:
    def __init__(self, docs: list[dict[str, object]]) -> None:
        self.docs = list(docs)
        self.posts: list[str] = []

    def fleet(self) -> dict[str, object]:
        return self.docs[min(len(self.posts), len(self.docs) - 1)]

    def request(self, method: str, path: str, timeout: int | None = None) -> tuple[int, str]:
        del method, timeout
        self.posts.append(path)
        if path.endswith("/load"):
            return 200, "{}"
        if path.endswith("/unload"):
            return 200, "{}"
        return 404, ""


class SafetyTests(unittest.TestCase):
    def test_idle_rejects_busy_and_pinned(self) -> None:
        fleet_queue.assert_fleet_idle(fleet_doc(("m", "cold", 0, 0, False)))
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.assert_fleet_idle(fleet_doc(("m", "cold", 1, 0, False)))
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.assert_fleet_idle(fleet_doc(("m", "cold", 0, 1, False)))
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.assert_fleet_idle(fleet_doc(("m", "cold", 0, 0, True)))

    def test_can_load_rejects_other_resident_models(self) -> None:
        doc = fleet_doc(
            ("a", "cold", 0, 0, False),
            ("b", "resident", 0, 0, False),
        )
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.assert_can_load(doc, "a")
        self.assertEqual(
            fleet_queue.assert_can_load(fleet_doc(("a", "cold", 0, 0, False)), "a"),
            "cold",
        )

    def test_assert_can_load_allows_idle_virtual_alias_and_rejects_busy_or_concrete(
        self,
    ) -> None:
        base_target = {
            "id": "deepseek-v4.1-flash",
            "state": "resident",
            "tp": 4,
            "file": "deepseek.rad",
            "cards": [0, 1, 2, 3],
            "in_flight": 0,
            "waiting": 0,
            "pinned": False,
        }
        doc = {
            "models": [
                base_target,
                {"id": "architect", "state": "resident", "in_flight": 0, "waiting": 0},
                {"id": "coder", "state": "resident", "in_flight": 0, "waiting": 0},
            ],
            "cards": [],
        }
        self.assertEqual(
            fleet_queue.assert_can_load(doc, "deepseek-v4.1-flash"),
            "resident",
        )
        for bad_extra in (
            {"id": "architect", "state": "resident", "in_flight": 1, "waiting": 0},
            {"id": "architect", "state": "resident", "pinned": True, "in_flight": 0, "waiting": 0},
            {"id": "architect", "state": "resident", "cards": [0], "in_flight": 0, "waiting": 0},
            {"id": "architect", "state": "loading", "in_flight": 0, "waiting": 0},
            {"id": "file-only", "state": "resident", "tp": None, "file": "x.rad", "in_flight": 0, "waiting": 0},
            {"id": "other-concrete", "state": "resident", "tp": 2, "in_flight": 0, "waiting": 0},
        ):
            with self.assertRaises(fleet_queue.QueueError):
                fleet_queue.assert_can_load(
                    {"models": [base_target, bad_extra], "cards": []},
                    "deepseek-v4.1-flash",
                )
        for bad_tp in (0, False, ""):
            bad_target = {**base_target, "tp": bad_tp}
            with self.assertRaises(fleet_queue.QueueError):
                fleet_queue.assert_can_load(
                    {
                        "models": [
                            bad_target,
                            {"id": "architect", "state": "resident", "in_flight": 0, "waiting": 0},
                        ],
                        "cards": [],
                    },
                    "deepseek-v4.1-flash",
                )

    def test_load_and_unload_refuse_conflicts_and_unpin(self) -> None:
        cold = fleet_doc(("m", "cold", 0, 0, False))
        resident = fleet_doc(("m", "resident", 0, 0, False))
        client = FakeClient([cold, resident])
        doc, loaded = fleet_queue.load_model(client, "m")
        self.assertTrue(loaded)
        self.assertEqual(client.posts, ["/admin/models/m/load"])
        self.assertEqual(doc["models"][0]["state"], "resident")

        resident_client = FakeClient([resident])
        _, loaded = fleet_queue.load_model(resident_client, "m")
        self.assertFalse(loaded)
        self.assertEqual(resident_client.posts, [])

        busy_resident = fleet_doc(("m", "resident", 1, 0, False))
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.unload_model(FakeClient([busy_resident]), "m")
        pinned_resident = fleet_doc(("m", "resident", 0, 0, True))
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.unload_model(FakeClient([pinned_resident]), "m")

        unload_client = FakeClient([resident, cold])
        _, unloaded = fleet_queue.unload_model(unload_client, "m")
        self.assertTrue(unloaded)
        self.assertEqual(unload_client.posts, ["/admin/models/m/unload"])

    def test_disk_guard_and_clean_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            usage = type("Usage", (), {"free": 10 * 1024**3})()
            with (
                patch.object(fleet_queue.shutil, "disk_usage", return_value=usage),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
            ):
                (root / "sandbox").mkdir()
                report = fleet_queue.check_disk(
                    [root / "out"], min_free_gb=1, min_tmp_mb=1,
                )
                self.assertIn(str(Path("/", "tmp")), report)
                (root / "sandbox" / "leftover").mkdir()
                with self.assertRaises(fleet_queue.QueueError):
                    fleet_queue.check_disk([root / "out"], min_free_gb=1, min_tmp_mb=1)

    def test_queue_checkpoints_and_skips_completed_models(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            checkpoint = root / "checkpoint.json"
            client = FakeClient(
                [
                    fleet_doc(("m", "cold", 0, 0, False)),
                    fleet_doc(("m", "resident", 0, 0, False)),
                    fleet_doc(("m", "cold", 0, 0, False)),
                ],
            )
            def commands(_model: str, _out: Path) -> list[tuple[str, list[str]]]:
                return [("suite", ["true"])]
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "run_command", return_value=0),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
            ):
                (root / "sandbox").mkdir()
                rc = fleet_queue.queue(
                    client=client,
                    models=["m"],
                    out_dir=root / "out",
                    commands_for_model=commands,
                    checkpoint_path=checkpoint,
                    env_base={},
                    scratch_root=root / "scratch",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertEqual(rc, 0)
            saved = checkpoint.read_text(encoding="utf-8")
            self.assertIn('"completed": true', saved)
            self.assertEqual(
                client.posts,
                ["/admin/models/m/load", "/admin/models/m/unload"],
            )

            second_client = FakeClient([fleet_doc(("m", "cold", 0, 0, False))])
            with patch.object(fleet_queue, "check_disk", return_value={}):
                rc = fleet_queue.queue(
                    client=second_client,
                    models=["m"],
                    out_dir=root / "out",
                    commands_for_model=commands,
                    checkpoint_path=checkpoint,
                    env_base={},
                    scratch_root=root / "scratch",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(second_client.posts, [])

    def test_load_oom_is_model_unavailable_and_card_queue_counter_is_not_busy(
        self,
    ) -> None:
        doc = fleet_doc(("m", "cold", 0, 0, False))
        doc["cards"][0]["queues"] = 3
        fleet_queue.assert_fleet_idle(doc)

        class OomClient(FakeClient):
            def request(self, method: str, path: str, timeout: int | None = None) -> tuple[int, str]:
                del method, timeout
                self.posts.append(path)
                return 503, '{"error":{"code":"insufficient_memory"}}'

        with self.assertRaises(fleet_queue.ModelUnavailable):
            fleet_queue.load_model(OomClient([doc]), "m")

    def test_queue_unloads_after_failed_command(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            checkpoint = root / "checkpoint.json"
            client = FakeClient(
                [
                    fleet_doc(("m", "cold", 0, 0, False)),
                    fleet_doc(("m", "resident", 0, 0, False)),
                    fleet_doc(("m", "cold", 0, 0, False)),
                ],
            )
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "run_command", return_value=1),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
            ):
                (root / "sandbox").mkdir()
                with self.assertRaises(fleet_queue.QueueError):
                    fleet_queue.queue(
                        client=client,
                        models=["m"],
                        out_dir=root / "out",
                        commands_for_model=lambda _model, _out: [("suite", ["false"])],
                        checkpoint_path=checkpoint,
                        env_base={},
                        scratch_root=root / "scratch",
                        min_free_gb=1,
                        min_tmp_mb=1,
                        command_timeout_s=10,
                    )
            self.assertEqual(
                client.posts,
                ["/admin/models/m/load", "/admin/models/m/unload"],
            )
            saved = checkpoint.read_text(encoding="utf-8")
            self.assertIn('"state": "failed"', saved)
            self.assertIn('"failure"', saved)

    def test_queue_isolates_per_model_output_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            out_dir = root / "out"
            client = FakeClient(
                [
                    fleet_doc(("m1", "cold", 0, 0, False), ("m2", "cold", 0, 0, False)),
                    fleet_doc(("m1", "resident", 0, 0, False), ("m2", "cold", 0, 0, False)),
                    fleet_doc(("m1", "cold", 0, 0, False), ("m2", "cold", 0, 0, False)),
                    fleet_doc(("m1", "cold", 0, 0, False), ("m2", "resident", 0, 0, False)),
                    fleet_doc(("m1", "cold", 0, 0, False), ("m2", "cold", 0, 0, False)),
                ],
            )
            seen_model_dirs: list[tuple[str, Path]] = []
            ran_argvs: list[list[str]] = []

            def commands(model: str, model_out: Path) -> list[tuple[str, list[str]]]:
                seen_model_dirs.append((model, model_out))
                return [("suite", ["true", "--out", str(model_out)])]

            def fake_run(
                argv: list[str],
                _env: dict[str, str],
                **_kwargs: object,
            ) -> int:
                ran_argvs.append(list(argv))
                return 0

            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "run_command", side_effect=fake_run),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
            ):
                (root / "sandbox").mkdir()
                rc = fleet_queue.queue(
                    client=client,
                    models=["m1", "m2"],
                    out_dir=out_dir,
                    commands_for_model=commands,
                    checkpoint_path=root / "checkpoint.json",
                    env_base={},
                    scratch_root=root / "scratch",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(
                seen_model_dirs,
                [("m1", out_dir / "m1"), ("m2", out_dir / "m2")],
            )
            self.assertEqual(
                ran_argvs,
                [
                    ["true", "--out", str(out_dir / "m1")],
                    ["true", "--out", str(out_dir / "m2")],
                ],
            )

    def test_queue_exports_bench_server_version_and_respects_preset(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            docs = [
                {**fleet_doc(("m", "cold", 0, 0, False)), "version": "2.14.0"},
                {**fleet_doc(("m", "resident", 0, 0, False)), "version": "2.14.0"},
                {**fleet_doc(("m", "cold", 0, 0, False)), "version": "2.14.0"},
            ]
            seen_envs: list[dict[str, str]] = []

            def capture_env(
                _argv: list[str],
                env: dict[str, str],
                **_kwargs: object,
            ) -> int:
                seen_envs.append(dict(env))
                return 0

            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "run_command", side_effect=capture_env),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
            ):
                (root / "sandbox").mkdir()
                rc1 = fleet_queue.queue(
                    client=FakeClient(docs),
                    models=["m"],
                    out_dir=root / "out1",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp1.json",
                    env_base={},
                    scratch_root=root / "sc1",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
                rc2 = fleet_queue.queue(
                    client=FakeClient(docs),
                    models=["m"],
                    out_dir=root / "out2",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp2.json",
                    env_base={"BENCH_SERVER_VERSION": "custom-1.0"},
                    scratch_root=root / "sc2",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
                packed_client = ScriptedPackedClient()
                orig_fleet = packed_client.fleet

                def versioned_fleet() -> dict:
                    return {**orig_fleet(), "version": "2.14.0"}

                packed_client.fleet = versioned_fleet
                rc3 = fleet_queue.packed_queue(
                    client=packed_client,
                    manifest=packed_manifest(),
                    out_dir=root / "out3",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp3.json",
                    env_base={},
                    scratch_root=root / "sc3",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                )
            self.assertEqual((rc1, rc2, rc3), (0, 0, 0))
            self.assertEqual(seen_envs[0].get("BENCH_SERVER_VERSION"), "2.14.0")
            self.assertEqual(seen_envs[1].get("BENCH_SERVER_VERSION"), "custom-1.0")
            self.assertTrue(
                all(e.get("BENCH_SERVER_VERSION") == "2.14.0" for e in seen_envs[2:]),
            )


def packed_manifest() -> dict[str, object]:
    return {
        "version": 1,
        "run_id": "pack-test-1",
        "host": "radiance",
        "execution_mode": "packed",
        "min_headroom_gb": 0.5,
        "models": [
            {"id": "m1", "tp": 2, "cards": [0, 1]},
            {"id": "m2", "tp": 1, "cards": [2]},
            {"id": "m3", "tp": 1, "cards": [3]},
        ],
    }


class ScriptedPackedClient:
    def __init__(
        self,
        *,
        fail_load: dict[str, tuple[int, str]] | None = None,
        fail_unload: set[str] | None = None,
        fixed_cards: dict[str, list[int]] | None = None,
        card_free_gb: dict[int, float] | None = None,
        other_busy: bool = False,
    ) -> None:
        self.models = {
            "m1": {
                "state": "cold",
                "cards": [],
                "loads": 0,
                "unloads": 0,
                "parks": 0,
                "in_flight": 0,
                "waiting": 0,
                "pinned": False,
                "tp": 2,
            },
            "m2": {
                "state": "cold",
                "cards": [],
                "loads": 0,
                "unloads": 0,
                "parks": 0,
                "in_flight": 0,
                "waiting": 0,
                "pinned": False,
                "tp": 1,
            },
            "m3": {
                "state": "cold",
                "cards": [],
                "loads": 0,
                "unloads": 0,
                "parks": 0,
                "in_flight": 0,
                "waiting": 0,
                "pinned": False,
                "tp": 1,
            },
            "other": {
                "state": "cold",
                "cards": [],
                "loads": 0,
                "unloads": 0,
                "parks": 0,
                "in_flight": 1 if other_busy else 0,
                "waiting": 0,
                "pinned": False,
                "tp": 1,
            },
        }
        self.fail_load = fail_load or {}
        self.fail_unload = fail_unload or set()
        self.fixed_cards = fixed_cards or {}
        self.card_free_gb = card_free_gb or {0: 8.0, 1: 8.0, 2: 8.0, 3: 8.0}
        self.posts: list[str] = []
        self.requested_cards = {"m1": [0, 1], "m2": [2], "m3": [3]}

    def fleet(self) -> dict:
        return {
            "version": 1,
            "models": [{"id": mid, **dict(info)} for mid, info in self.models.items()],
            "cards": [
                {"card": card, "free_bytes": int(free * 1024**3), "queues": 0}
                for card, free in self.card_free_gb.items()
            ],
        }

    def request(self, method: str, path: str, timeout: int | None = None) -> tuple[int, str]:
        del method, timeout
        self.posts.append(path)
        mid = path.split("/")[-2]
        if path.endswith("/load"):
            if mid in self.fail_load:
                return self.fail_load[mid]
            self.models[mid].update(
                state="resident",
                cards=list(self.fixed_cards.get(mid, self.requested_cards[mid])),
                loads=int(self.models[mid]["loads"]) + 1,
            )
            return 200, "{}"
        if path.endswith("/unload"):
            if mid in self.fail_unload:
                return 409, "busy"
            self.models[mid].update(
                state="cold",
                cards=[],
                unloads=int(self.models[mid]["unloads"]) + 1,
            )
            return 200, "{}"
        return 404, ""


class PackedQueueTests(unittest.TestCase):
    def _run(
        self,
        client: ScriptedPackedClient,
        root: Path,
        commands: object = None,
        *,
        run_command: object = None,
        timeout: int = 10,
        manifest: dict[str, object] | None = None,
    ) -> int:
        manifest = manifest or packed_manifest()
        checkpoint = root / "checkpoint.json"
        out = root / "out"
        out.mkdir(parents=True, exist_ok=True)
        (root / "sandbox").mkdir(exist_ok=True)
        commands = commands or (lambda _model, _path: [("suite", ["true"])])
        patches = [
            patch.object(fleet_queue, "check_disk", return_value={}),
            patch.object(fleet_queue, "process_leftovers", return_value=[]),
            patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
        ]
        runner = run_command or (lambda *_args, **_kwargs: 0)
        patches.append(patch.object(fleet_queue, "run_command", side_effect=runner))
        for item in patches:
            item.start()
        try:
            return fleet_queue.packed_queue(
                client=client,
                manifest=manifest,
                out_dir=out,
                commands_for_model=commands,
                checkpoint_path=checkpoint,
                env_base={},
                scratch_root=root / "scratch",
                min_free_gb=1,
                min_tmp_mb=1,
                command_timeout_s=timeout,
                drain_timeout_s=2,
            )
        finally:
            for item in reversed(patches):
                item.stop()

    def test_manifest_validation_disjoint_and_tp(self) -> None:
        manifest = packed_manifest()
        self.assertEqual(
            fleet_queue.validate_batch_manifest(manifest)["models"][0]["cards"],
            [0, 1],
        )
        overlap = packed_manifest()
        overlap["models"][2]["cards"] = [1]
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.validate_batch_manifest(overlap)
        bad_tp = packed_manifest()
        bad_tp["models"][0]["tp"] = 1
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.validate_batch_manifest(bad_tp)

    def test_packed_happy_path_loads_concurrently_and_unloads_reverse(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()
            started: list[str] = []
            barrier = threading.Barrier(3, timeout=5)
            envs: list[dict[str, str]] = []

            def fake_command(
                argv: list[str],
                env: dict[str, str],
                *,
                timeout_s: int,
                **kwargs: object,
            ) -> int:
                del argv, timeout_s, kwargs
                envs.append(dict(env))
                barrier.wait()
                started.append(env["BENCH_REAL_ISSUES_SCRATCH"])
                return 0

            rc = self._run(client, root, run_command=fake_command)
            self.assertEqual(rc, 0)
            self.assertEqual(len(started), 3)
            self.assertEqual(
                client.posts,
                [
                    "/admin/models/m1/load",
                    "/admin/models/m2/load",
                    "/admin/models/m3/load",
                    "/admin/models/m3/unload",
                    "/admin/models/m2/unload",
                    "/admin/models/m1/unload",
                ],
            )
            saved = (root / "checkpoint.json").read_text()
            self.assertIn('"execution_mode": "packed"', saved)
            self.assertNotIn('"owned_models": [\n', saved)
            for mid in ("m1", "m2", "m3"):
                self.assertIn(f'"{mid}"', saved)
            for env in envs:
                self.assertEqual(env["BENCH_EXECUTION_MODE"], "packed")
                self.assertEqual(env["BENCH_HOST"], "radiance")
                self.assertEqual(env["BENCH_RUN_ID"], "pack-test-1")
                self.assertEqual(env["BENCH_PACK_MODELS"], "m1,m2,m3")

    def test_packed_cleanup_removes_empty_run_sandbox_dirs_for_solo_preflight(
        self,
    ) -> None:
        usage = type("Usage", (), {"free": 10 * 1024**3})()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sandbox = root / "sandbox"
            rc = self._run(ScriptedPackedClient(), root)
            self.assertEqual(rc, 0)
            self.assertFalse((sandbox / "runs").exists())
            self.assertEqual(list(sandbox.iterdir()), [])
            solo_client = FakeClient(
                [
                    fleet_doc(("m", "cold", 0, 0, False)),
                    fleet_doc(("m", "resident", 0, 0, False)),
                    fleet_doc(("m", "cold", 0, 0, False)),
                ],
            )
            with (
                patch.object(fleet_queue.shutil, "disk_usage", return_value=usage),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "run_command", return_value=0),
                patch.object(fleet_queue, "SANDBOX_ROOT", sandbox),
            ):
                report = fleet_queue.check_disk(
                    [root / "out"],
                    min_free_gb=1,
                    min_tmp_mb=1,
                    require_clean_sandbox=True,
                )
                self.assertIn(str(root / "out"), report)
                solo_rc = fleet_queue.queue(
                    client=solo_client,
                    models=["m"],
                    out_dir=root / "solo-out",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "solo-cp.json",
                    env_base={},
                    scratch_root=root / "solo-scratch",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertEqual(solo_rc, 0)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sibling = root / "sandbox" / "runs" / "other-run"
            sibling.mkdir(parents=True)
            rc = self._run(ScriptedPackedClient(), root)
            self.assertEqual(rc, 0)
            self.assertFalse((root / "sandbox" / "runs" / "pack-test-1").exists())
            self.assertTrue(sibling.is_dir())

    def test_packed_cleanup_records_rmdir_oserror_without_aborting_save(self) -> None:
        orig_rmdir = Path.rmdir

        def flaky_rmdir(path_self: Path) -> None:
            if path_self.name == "pack-test-1":
                msg = "permission denied"
                raise PermissionError(msg)
            orig_rmdir(path_self)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()
            with (
                patch.object(Path, "rmdir", autospec=True, side_effect=flaky_rmdir),
                self.assertRaises(fleet_queue.QueueError) as ctx,
            ):
                self._run(client, root)
            self.assertIn("packed cleanup failed", str(ctx.exception))
            self.assertIn("failed to remove run sandbox", str(ctx.exception))
            self.assertTrue(
                all(client.models[mid]["state"] == "cold" for mid in ("m1", "m2", "m3")),
            )
            saved = json.loads((root / "checkpoint.json").read_text(encoding="utf-8"))
            self.assertIn("fleet_final", saved)
            self.assertIn("finished_utc", saved)
            self.assertTrue(
                any(
                    "failed to remove run sandbox" in err
                    for err in saved["cleanup_errors"]
                ),
            )

    def test_packed_rollback_removes_empty_run_sandbox_dirs_for_solo_preflight(
        self,
    ) -> None:
        usage = type("Usage", (), {"free": 10 * 1024**3})()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sandbox = root / "sandbox"
            client = ScriptedPackedClient(fail_load={"m2": (409, "busy")})
            with self.assertRaises(fleet_queue.QueueError):
                self._run(client, root)
            self.assertFalse((sandbox / "runs").exists())
            self.assertEqual(list(sandbox.iterdir()), [])
            with (
                patch.object(fleet_queue.shutil, "disk_usage", return_value=usage),
                patch.object(fleet_queue, "SANDBOX_ROOT", sandbox),
            ):
                report = fleet_queue.check_disk(
                    [root / "out"],
                    min_free_gb=1,
                    min_tmp_mb=1,
                    require_clean_sandbox=True,
                )
            self.assertIn(str(root / "out"), report)

    def test_packed_rollback_on_oom_and_409(self) -> None:
        for failure in (
            (503, '{"error":{"code":"insufficient_memory"}}'),
            (409, "busy"),
        ):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                client = ScriptedPackedClient(fail_load={"m2": failure})
                with self.assertRaises(fleet_queue.QueueError):
                    self._run(client, root)
                self.assertEqual(
                    client.posts,
                    [
                        "/admin/models/m1/load",
                        "/admin/models/m2/load",
                        "/admin/models/m1/unload",
                    ],
                )
                self.assertEqual(client.models["m1"]["state"], "cold")
                self.assertEqual(client.models["m3"]["state"], "cold")

    def test_packed_rollback_on_card_overlap_and_low_headroom(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient(fixed_cards={"m2": [1]})
            with self.assertRaises(fleet_queue.QueueError):
                self._run(client, root)
            self.assertEqual(
                client.posts[-2:],
                ["/admin/models/m2/unload", "/admin/models/m1/unload"],
            )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient(card_free_gb={0: 8.0, 1: 8.0, 2: 0.1, 3: 8.0})
            with self.assertRaises(fleet_queue.QueueError):
                self._run(client, root)
            self.assertEqual(client.models["m1"]["state"], "cold")
            self.assertEqual(client.models["m2"]["state"], "cold")

    def test_per_model_headroom_override_validation_and_boundary(self) -> None:

        manifest = packed_manifest()
        manifest["models"][0]["min_headroom_gb"] = 0.25
        normalized = fleet_queue.validate_batch_manifest(manifest)
        self.assertEqual(normalized["models"][0]["min_headroom_gb"], 0.25)
        for bad in (True, 0, -0.1, float("nan"), float("inf")):
            bad_manifest = packed_manifest()
            bad_manifest["models"][0]["min_headroom_gb"] = bad
            with self.assertRaises(fleet_queue.QueueError):
                fleet_queue.validate_batch_manifest(bad_manifest)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient(
                card_free_gb={0: 0.309, 1: 0.309, 2: 8.0, 3: 8.0},
            )
            rc = self._run(client, root, manifest=manifest)
            self.assertEqual(rc, 0)
            self.assertEqual(
                json.loads((root / "checkpoint.json").read_text())["owned_models"], [],
            )
        # A lower Mistral reading still aborts and rolls back in reverse order.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient(
                card_free_gb={0: 0.24, 1: 0.24, 2: 8.0, 3: 8.0},
            )
            with self.assertRaises(fleet_queue.QueueError) as ctx:
                self._run(client, root, manifest=manifest)
            self.assertIn("below 0.250 GB for m1", str(ctx.exception))
            self.assertEqual(client.posts[-1], "/admin/models/m1/unload")
            saved = json.loads((root / "checkpoint.json").read_text())
            self.assertIn(
                "failed_residency_snapshot", saved["models"]["m1"],
            )
            self.assertIn(
                "cards_free_bytes",
                saved["models"]["m1"]["failed_residency_snapshot"],
            )
        # Other models retain the global 0.5 GiB requirement.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient(
                card_free_gb={0: 0.309, 1: 0.309, 2: 0.40, 3: 8.0},
            )
            with self.assertRaises(fleet_queue.QueueError) as ctx:
                self._run(client, root, manifest=manifest)
            self.assertIn("below 0.500 GB for m2", str(ctx.exception))
            self.assertEqual(
                client.posts[-2:],
                ["/admin/models/m2/unload", "/admin/models/m1/unload"],
            )

    def test_external_busy_and_resident_fail_before_load(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient(other_busy=True)
            with self.assertRaises(fleet_queue.QueueError):
                self._run(client, root)
            self.assertEqual(client.posts, [])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()
            client.models["other"]["state"] = "resident"
            with self.assertRaises(fleet_queue.QueueError):
                self._run(client, root)
            self.assertEqual(client.posts, [])

    def test_pack_residency_allows_idle_virtual_alias_and_rejects_busy_or_concrete(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()
            client.models["m1"]["file"] = "m1.rad"
            client.models["qwen4-35b-a3b"] = {
                "state": "cold",
                "in_flight": 0,
                "waiting": 0,
            }
            client.models["architect"] = {
                "state": "resident",
                "in_flight": 0,
                "waiting": 0,
            }

            def flip_alias(
                _argv: list[str],
                _env: dict[str, str],
                **_kwargs: object,
            ) -> int:
                client.models["qwen4-35b-a3b"]["state"] = "resident"
                return 0

            rc = self._run(client, root, run_command=flip_alias)
            self.assertEqual(rc, 0)
            saved = json.loads((root / "checkpoint.json").read_text(encoding="utf-8"))
            packed_models = saved["fleet_packed"]["models"]
            self.assertEqual(packed_models["m1"]["tp"], 2)
            self.assertEqual(packed_models["m1"]["file"], "m1.rad")
            self.assertIsNone(packed_models["qwen4-35b-a3b"]["tp"])

        for bad_id, bad_entry in (
            ("qwen4-35b-a3b", {"state": "resident", "in_flight": 1, "waiting": 0}),
            ("qwen4-35b-a3b", {"state": "resident", "pinned": True, "in_flight": 0, "waiting": 0}),
            ("qwen4-35b-a3b", {"state": "resident", "cards": [2], "in_flight": 0, "waiting": 0}),
            ("qwen4-35b-a3b", {"state": "loading", "in_flight": 0, "waiting": 0}),
            ("file-only", {"state": "resident", "tp": None, "file": "x.rad", "in_flight": 0, "waiting": 0}),
            ("other-concrete", {"state": "resident", "tp": 2, "in_flight": 0, "waiting": 0}),
        ):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                client = ScriptedPackedClient()
                client.models[bad_id] = bad_entry
                with self.assertRaises(fleet_queue.QueueError):
                    self._run(client, root)
                self.assertEqual(client.posts, [])

        for bad_tp in (0, False, ""):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                client = ScriptedPackedClient()
                for info in client.models.values():
                    info["tp"] = bad_tp
                client.models["architect"] = {
                    "state": "resident",
                    "in_flight": 0,
                    "waiting": 0,
                }
                with self.assertRaises(fleet_queue.QueueError):
                    self._run(client, root)
                self.assertEqual(client.posts, [])

    def test_ttl_reload_during_suite_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()

            def fake_command(
                argv: list[str],
                env: dict[str, str],
                *,
                timeout_s: int,
                **kwargs: object,
            ) -> int:
                del argv, env, timeout_s, kwargs
                client.models["m1"]["loads"] += 1
                return 0

            with self.assertRaises(fleet_queue.QueueError) as ctx:
                self._run(client, root, run_command=fake_command)
            self.assertIn("residency changed", str(ctx.exception))
            self.assertEqual(client.models["m1"]["state"], "resident")
            self.assertEqual(client.models["m1"]["unloads"], 0)
            self.assertEqual(client.models["m2"]["state"], "cold")
            self.assertEqual(client.models["m3"]["state"], "cold")
            saved = json.loads((root / "checkpoint.json").read_text())
            self.assertIn("cleanup_error", saved["models"]["m1"])

    def test_cleanup_failure_is_reported_and_other_models_still_unloaded(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient(fail_unload={"m2"})
            with self.assertRaises(fleet_queue.QueueError) as ctx:
                self._run(client, root)
            self.assertIn("cleanup failed", str(ctx.exception))
            self.assertEqual(client.models["m1"]["state"], "cold")
            self.assertEqual(client.models["m3"]["state"], "cold")
            self.assertEqual(client.models["m2"]["state"], "resident")
            saved = (root / "checkpoint.json").read_text()
            self.assertIn("cleanup_error", saved)


    def test_run_command_timeout_returns_queue_error(self) -> None:
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.run_command(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                {},
                timeout_s=1,
            )
        self.assertIn("timeout", str(ctx.exception))

    def test_sibling_failure_kills_running_sibling_command(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()
            out = root / "out"
            out.mkdir()
            (root / "sandbox").mkdir()

            def commands(model: str, _model_out: Path) -> list[tuple[str, list[str]]]:
                if model == "m1":
                    code = "import time; time.sleep(0.5); raise SystemExit(1)"
                else:
                    code = "import time; time.sleep(30)"
                return [("suite", [sys.executable, "-c", code])]

            started = time.monotonic()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
                self.assertRaises(fleet_queue.QueueError),
            ):
                fleet_queue.packed_queue(
                        client=client,
                        manifest=packed_manifest(),
                        out_dir=out,
                        commands_for_model=commands,
                        checkpoint_path=root / "checkpoint.json",
                        env_base={},
                        scratch_root=root / "scratch",
                        min_free_gb=1,
                        min_tmp_mb=1,
                        command_timeout_s=60,
                        drain_timeout_s=2,
                    )
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 10.0)
            self.assertTrue(
                all(client.models[mid]["state"] == "cold" for mid in ("m1", "m2", "m3")),
            )
            saved = json.loads((root / "checkpoint.json").read_text())
            self.assertIn("failure", saved["models"]["m1"])

    def test_result_validation_gates_model_completion(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()
            invalid_mode = {"invalid": False}

            def commands(_model: str, model_out: Path) -> list[tuple[str, list[str]]]:
                return [
                    (
                        "real_issues",
                        [
                            "cmd",
                            "--tasks",
                            "csharp-utils-sql-cache",
                            "--out",
                            str(model_out / "real_issues"),
                        ],
                    ),
                ]

            def fake_command(
                argv: list[str],
                env: dict[str, str],
                *,
                timeout_s: int,
                **kwargs: object,
            ) -> int:
                del env, timeout_s, kwargs
                out = Path(argv[argv.index("--out") + 1])
                path = out / "csharp-utils-sql-cache" / "eval.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                profile = {
                    "schema_version": 2,
                    "valid": not invalid_mode["invalid"],
                    "incomplete": invalid_mode["invalid"],
                    "outcome": "infrastructure_failure"
                    if invalid_mode["invalid"]
                    else "failed_checks",
                    "delivered_acceptance": None if invalid_mode["invalid"] else 50.0,
                }
                path.write_text(
                    json.dumps({"task": "csharp-utils-sql-cache", "score_profile": profile}),
                )
                return 0

            rc = self._run(client, root, commands=commands, run_command=fake_command)
            self.assertEqual(rc, 0)
            saved = json.loads((root / "checkpoint.json").read_text())
            self.assertTrue(saved["models"]["m1"]["completed"])
            self.assertTrue(
                saved["models"]["m1"]["commands"]["00:real_issues"]["validation"]["ok"],
            )

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = ScriptedPackedClient()
            invalid_mode["invalid"] = True
            with self.assertRaises(fleet_queue.QueueError) as ctx:
                self._run(client, root, commands=commands, run_command=fake_command)
            self.assertIn("result validation failed", str(ctx.exception))
            saved = json.loads((root / "checkpoint.json").read_text())
            self.assertFalse(saved["models"]["m1"].get("completed", False))
            self.assertTrue(
                all(client.models[mid]["state"] == "cold" for mid in ("m1", "m2", "m3")),
            )


class ResumeValidationTests(unittest.TestCase):
    """Resume trusts only currently requested, revalidated records."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _checkpoint(
        self,
        root: Path,
        models: dict[str, object],
        version: int = 1,
        **extra: object,
    ) -> Path:
        path = root / "cp.json"
        path.write_text(json.dumps({"version": version, "models": models, **extra}))
        return path

    def _run_solo(
        self,
        root: Path,
        commands: object,
        client: FakeClient,
        validation: object,
        runner: object = None,
    ) -> int:
        with (
            patch.object(fleet_queue, "check_disk", return_value={}),
            patch.object(fleet_queue, "process_leftovers", return_value=[]),
            patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
            patch.object(
                fleet_queue.validate_results,
                "validate_command_results",
                side_effect=validation,
            ),
            patch.object(
                fleet_queue,
                "run_command",
                side_effect=runner or (lambda *_a, **_k: 0),
            ),
        ):
            (root / "sandbox").mkdir(exist_ok=True)
            return fleet_queue.queue(
                client=client, models=["m"], out_dir=root / "out", commands_for_model=commands,
                checkpoint_path=root / "cp.json", env_base={}, scratch_root=root / "scratch",
                min_free_gb=1, min_tmp_mb=1, command_timeout_s=10)

    def test_solo_completed_model_revalidates_before_load(self) -> None:
        root = self.root
        self._checkpoint(root, {"m": {"completed": True, "commands": {"00:role_chain": {"state": "completed"}}}})
        client = FakeClient([fleet_doc(("m", "cold", 0, 0, False))])
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            self._run_solo(
                root,
                lambda _m, _o: [("role_chain", ["cmd", "--new"])],
                client,
                lambda _s, _a: {"ok": False, "errors": ["stale approval"]},
            )
        self.assertIn("stale approval", str(ctx.exception))
        self.assertEqual(client.posts, [])

    def test_solo_partial_resume_reruns_only_missing_command(self) -> None:
        root = self.root
        self._checkpoint(root, {"m": {"commands": {"00:role_chain": {"state": "completed"}}}})
        client = FakeClient([fleet_doc(("m", state, 0, 0, False)) for state in ("cold", "resident", "cold")])
        ran, checked = [], []

        def commands(_m: str, _o: Path) -> list[tuple[str, list[str]]]:
            return [("role_chain", ["cmd", "1"]), ("role_chain", ["cmd", "2"])]

        rc = self._run_solo(
            root,
            commands,
            client,
            lambda _s, a: checked.append(a) or {"ok": True, "errors": []},
            runner=lambda argv, _e, **_kw: ran.append(argv) or 0,
        )
        self.assertEqual((rc, ran, ["cmd", "1"] in checked), (0, [["cmd", "2"]], True))
        self.assertTrue(json.loads((root / "cp.json").read_text())["models"]["m"]["completed"])

    def test_packed_resume_rejects_invalid_completed_model_before_load(self) -> None:
        root = self.root
        manifest = packed_manifest()
        cp = self._checkpoint(root, {
            "m1": {"completed": True, "commands": {"00:role_chain": {"state": "completed"}}},
            "m2": {"commands": {}}, "m3": {"commands": {}}}, version=2, run_id=manifest["run_id"],
            execution_mode="packed", host=manifest["host"], manifest=manifest,
            manifest_sha256=fleet_queue.manifest_fingerprint(manifest), owned_models=[])
        client = ScriptedPackedClient()
        with (patch.object(fleet_queue.validate_results, "validate_command_results",
                           return_value={"ok": False, "errors": ["bad proof"]}),
              self.assertRaises(fleet_queue.QueueError) as ctx):
            fleet_queue.packed_queue(
                client=client,
                manifest=manifest,
                out_dir=root / "out",
                commands_for_model=lambda _m, _o: [("role_chain", ["cmd", "--current"])],
                checkpoint_path=cp,
                env_base={},
                scratch_root=root / "scratch",
                min_free_gb=1,
                min_tmp_mb=1,
                command_timeout_s=10,
            )
        self.assertIn("m1 00:role_chain", str(ctx.exception))
        self.assertEqual(client.posts, [])
        self.assertTrue(all(client.models[mid]["state"] == "cold" for mid in ("m1", "m2", "m3")))


class RadianceClientLoopbackTests(unittest.TestCase):
    """Real loopback socket tests for RadianceClient bounds and isolation."""

    def _serve_once(self, handler: Callable[[socket.socket], None]) -> tuple[str, threading.Event]:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        port = srv.getsockname()[1]
        done = threading.Event()

        def run() -> None:
            try:
                srv.settimeout(5.0)
                conn, _ = srv.accept()
                with conn:
                    conn.settimeout(5.0)
                    with contextlib.suppress(OSError):
                        conn.recv(4096)
                    handler(conn)
            except OSError:
                pass
            finally:
                done.set()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(srv.close)
        return f"http://127.0.0.1:{port}", done

    def test_slow_headers_and_slow_body_timeout_and_reap(self) -> None:
        def slow_headers(conn: socket.socket) -> None:
            conn.sendall(b"HTTP/1.1 200 ")
            for _ in range(20):
                try:
                    conn.sendall(b"X-Pad: a\r\n")
                except OSError:
                    break
                time.sleep(0.1)

        url, _ = self._serve_once(slow_headers)
        client = fleet_queue.RadianceClient(url, "secret-tok-123", timeout=1)
        client.deadline = time.monotonic() + 0.35
        started = time.monotonic()
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            client.request("GET", "/admin/fleet")
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn("secret-tok-123", str(ctx.exception))

        def slow_body(conn: socket.socket) -> None:
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nhi")
            for _ in range(20):
                try:
                    conn.sendall(b"a")
                except OSError:
                    break
                time.sleep(0.1)

        url2, _ = self._serve_once(slow_body)
        client2 = fleet_queue.RadianceClient(url2, "secret-tok-456", timeout=1)
        client2.deadline = time.monotonic() + 0.35
        errors: list[fleet_queue.QueueError] = []

        def worker() -> None:
            try:
                client2.request("GET", "/admin/fleet")
            except fleet_queue.QueueError as exc:
                errors.append(exc)

        started2 = time.monotonic()
        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=3.0)
        self.assertLess(time.monotonic() - started2, 1.5)
        self.assertFalse(t.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertNotIn("secret-tok-456", str(errors[0]))

    def test_premature_eof_and_non_finite_bounds(self) -> None:
        def short_body(conn: socket.socket) -> None:
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nshort")

        url, _ = self._serve_once(short_body)
        client = fleet_queue.RadianceClient(url, "tok", timeout=5)
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            client.request("GET", "/admin/fleet")
        self.assertIn("IncompleteRead", str(ctx.exception))
        for bad in (float("nan"), float("inf"), True, 0):
            with self.assertRaises(fleet_queue.QueueError):
                fleet_queue.RadianceClient(url, "tok", timeout=bad)
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.RadianceClient(url, "tok", deadline=float("nan"))

    def test_overflow_on_200_and_500_without_body_disclosure(self) -> None:
        oversize = b"X" * (1024 * 1024 + 64)
        for status_line in (b"HTTP/1.1 200 OK", b"HTTP/1.1 500 Internal Server Error"):
            def send_big(conn: socket.socket, sl: bytes = status_line) -> None:
                hdr = (
                    sl
                    + f"\r\nContent-Length: {len(oversize)}\r\nConnection: close\r\n\r\n".encode()
                )
                with contextlib.suppress(OSError):
                    conn.sendall(hdr + oversize)

            url, _ = self._serve_once(send_big)
            client = fleet_queue.RadianceClient(url, "secret-tok", timeout=5)
            with self.assertRaises(fleet_queue.QueueError) as ctx:
                client.request("GET", "/admin/fleet")
            self.assertIn("1 MiB", str(ctx.exception))
            self.assertNotIn("XXXX", str(ctx.exception))
            self.assertNotIn("secret-tok", str(ctx.exception))

    def test_503_oom_and_no_redirect(self) -> None:
        def send_503(conn: socket.socket) -> None:
            body = b'{"error":{"code":"insufficient_memory"}}'
            conn.sendall(
                b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\nConnection: close\r\n\r\n"
                + body,
            )

        url, _ = self._serve_once(send_503)
        client = fleet_queue.RadianceClient(url, "secret-tok", timeout=5)
        with patch.object(
            client,
            "fleet",
            return_value={
                "models": [
                    {
                        "id": "m",
                        "state": "cold",
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                ],
            },
        ), self.assertRaises(fleet_queue.ModelUnavailable):
            fleet_queue.load_model(client, "m")

        def send_redirect(conn: socket.socket) -> None:
            conn.sendall(
                b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:9/evil\r\n"
                b"Content-Length: 0\r\nConnection: close\r\n\r\n",
            )

        url_redir, _ = self._serve_once(send_redirect)
        redir_client = fleet_queue.RadianceClient(url_redir, "secret-tok", timeout=5)
        code, _ = redir_client.request("GET", "/admin/fleet")
        self.assertEqual(code, 302)


class PackedSafetyAndDeadlineTests(unittest.TestCase):
    """Tests for load_pending, lost POST ack, unsafe resume, and phase deadlines."""

    def test_lost_load_ack_marks_ambiguous_without_retry_or_force_unload(self) -> None:
        class LostAckClient(ScriptedPackedClient):
            def request(self, method: str, path: str, timeout: int | None = None) -> tuple[int, str]:
                if path == "/admin/models/m2/load":
                    self.posts.append(path)
                    msg = "fleet request timed out"
                    raise fleet_queue.QueueError(msg)
                return super().request(method, path, timeout=timeout)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = LostAckClient()
            out = root / "out"
            out.mkdir()
            (root / "sandbox").mkdir()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
                self.assertRaises(fleet_queue.QueueError) as ctx,
            ):
                fleet_queue.packed_queue(
                    client=client,
                    manifest=packed_manifest(),
                    out_dir=out,
                    commands_for_model=lambda _m, _p: [("suite", ["true"])],
                    checkpoint_path=root / "checkpoint.json",
                    env_base={},
                    scratch_root=root / "scratch",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                )
            self.assertIn("outcome uncertain", str(ctx.exception))
            self.assertEqual(
                client.posts,
                [
                    "/admin/models/m1/load",
                    "/admin/models/m2/load",
                    "/admin/models/m1/unload",
                ],
            )
            saved = json.loads((root / "checkpoint.json").read_text())
            self.assertEqual(saved["ambiguous_ownership"], ["m2"])
            self.assertTrue(saved["models"]["m2"]["ambiguous_ownership"])
            self.assertFalse(saved["models"]["m2"]["load_pending"])
            self.assertIn("fleet_after_uncertain_load", saved["models"]["m2"])

    def test_checkpoint_refuses_unsafe_resume_states(self) -> None:
        manifest = packed_manifest()
        fp = fleet_queue.manifest_fingerprint(manifest)
        for bad_patch in (
            {"load_pending": "m1"},
            {"ambiguous_ownership": ["m2"]},
            {"owned_models": ["m1"]},
            {"cleanup_errors": ["unload failed"]},
            {"rollback_failure": "boom"},
            {"models": {"m1": {"load_pending": True}}},
            {"models": {"m2": {"ambiguous_ownership": True}}},
            {"models": {"m1": {"cleanup_error": "stuck"}}},
        ):
            with tempfile.TemporaryDirectory() as temp:
                cp = Path(temp) / "cp.json"
                doc = {
                    "version": 2,
                    "run_id": manifest["run_id"],
                    "manifest_sha256": fp,
                    "models": {},
                    "owned_models": [],
                }
                doc.update(bad_patch)
                cp.write_text(json.dumps(doc))
                with self.assertRaises(fleet_queue.QueueError) as ctx:
                    vars(fleet_queue)["_load_pack_checkpoint"](cp, manifest, fp)
                self.assertIn("refusing unsafe resume", str(ctx.exception))

    def test_phase_deadlines_swap_and_restore_client_deadline_and_join_threads(self) -> None:
        class DeadlineClient(ScriptedPackedClient):
            def __init__(self) -> None:
                super().__init__()
                self.deadline: float | None = time.monotonic() + 120.0
                self.seen_deadlines: list[tuple[str, float | None]] = []

            def request(self, method: str, path: str, timeout: int | None = None) -> tuple[int, str]:
                self.seen_deadlines.append((path, self.deadline))
                return super().request(method, path, timeout=timeout)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = DeadlineClient()
            prior = client.deadline
            out = root / "out"
            out.mkdir()
            (root / "sandbox").mkdir()
            active_workers: list[str] = []
            queue_end = time.monotonic() + 40.0
            reserve = 10.0

            def fake_cmd(
                argv: list[str],
                env: dict[str, str],
                *,
                timeout_s: int,
                **kwargs: object,
            ) -> int:
                del argv, env, timeout_s, kwargs
                active_workers.append(threading.current_thread().name)
                return 0

            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
                patch.object(fleet_queue, "run_command", side_effect=fake_cmd),
            ):
                rc = fleet_queue.packed_queue(
                    client=client,
                    manifest=packed_manifest(),
                    out_dir=out,
                    commands_for_model=lambda _m, _p: [("suite", ["true"])],
                    checkpoint_path=root / "checkpoint.json",
                    env_base={},
                    scratch_root=root / "scratch",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                    deadline=queue_end,
                    restore_reserve_s=reserve,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(client.deadline, prior)
            load_deadlines = [d for p, d in client.seen_deadlines if p.endswith("/load")]
            unload_deadlines = [d for p, d in client.seen_deadlines if p.endswith("/unload")]
            self.assertTrue(all(d == queue_end - reserve for d in load_deadlines))
            self.assertTrue(all(d == queue_end for d in unload_deadlines))
            self.assertEqual(len(active_workers), 3)
            self.assertFalse(
                any(t.name.startswith("pack-") for t in threading.enumerate()),
            )

        # Restores prior client.deadline even when work budget is already exhausted.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            client = DeadlineClient()
            prior = client.deadline
            with self.assertRaises(fleet_queue.QueueError):
                fleet_queue.packed_queue(
                    client=client,
                    manifest=packed_manifest(),
                    out_dir=root / "out",
                    commands_for_model=lambda _m, _p: [("suite", ["true"])],
                    checkpoint_path=root / "checkpoint.json",
                    env_base={},
                    scratch_root=root / "scratch",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    deadline=time.monotonic() + 1.0,
                    restore_reserve_s=5.0,
                )
            self.assertEqual(client.deadline, prior)

    def _run_packed(
        self,
        client: ScriptedPackedClient,
        root: Path,
        **extra: object,
    ) -> int:
        out = root / "out"
        out.mkdir(exist_ok=True)
        (root / "sandbox").mkdir(exist_ok=True)
        with (
            patch.object(fleet_queue, "check_disk", return_value={}),
            patch.object(fleet_queue, "process_leftovers", return_value=[]),
            patch.object(fleet_queue, "SANDBOX_ROOT", root / "sandbox"),
            patch.object(fleet_queue, "run_command", return_value=0),
        ):
            return fleet_queue.packed_queue(
                client=client,
                manifest=packed_manifest(),
                out_dir=out,
                commands_for_model=lambda _m, _p: [("suite", ["true"])],
                checkpoint_path=root / "checkpoint.json",
                env_base={},
                scratch_root=root / "scratch",
                min_free_gb=1,
                min_tmp_mb=1,
                command_timeout_s=10,
                drain_timeout_s=2,
                **extra,
            )

    def test_unload_generation_check_and_missing_evidence_and_prior_deadline(self) -> None:
        client = ScriptedPackedClient()
        client.models["m1"].update(state="resident", loads=2)
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.unload_model(client, "m1", expected_generation=(1, 0, 0))
        self.assertIn("generation changed", str(ctx.exception))
        self.assertEqual(client.posts, [])

        class NoLoadsClient(ScriptedPackedClient):
            def request(self, method: str, path: str, timeout: int | None = None) -> tuple[int, str]:
                rc, body = super().request(method, path, timeout=timeout)
                if path == "/admin/models/m1/load":
                    self.models["m1"]["loads"] = None
                return rc, body

        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(fleet_queue.QueueError) as ctx:
                self._run_packed(
                    NoLoadsClient(),
                    Path(temp),
                    deadline=time.monotonic() + 30.0,
                    restore_reserve_s=5.0,
                )
            self.assertIn("missing generation evidence", str(ctx.exception))

        class EarlyClient(ScriptedPackedClient):
            def __init__(self) -> None:
                super().__init__()
                self.deadline = time.monotonic() + 15.0
                self.seen: list[float | None] = []

            def request(self, method: str, path: str, timeout: int | None = None) -> tuple[int, str]:
                self.seen.append(self.deadline)
                return super().request(method, path, timeout=timeout)

        with tempfile.TemporaryDirectory() as temp:
            e_client = EarlyClient()
            prior = e_client.deadline
            rc = self._run_packed(
                e_client, Path(temp), deadline=prior + 100.0, restore_reserve_s=10.0,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(e_client.deadline, prior)
            self.assertTrue(all(d == prior for d in e_client.seen))

    def test_worker_startup_error_joins_started_threads_before_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            client = ScriptedPackedClient()
            real_thread = threading.Thread
            count = {"n": 0}

            def flaky_thread(*args: object, **kwargs: object) -> threading.Thread:
                count["n"] += 1
                if count["n"] == SECOND_THREAD_CALL:
                    msg = "thread start failed"
                    raise RuntimeError(msg)
                return real_thread(*args, **kwargs)

            with (
                patch.object(fleet_queue.threading, "Thread", side_effect=flaky_thread),
                self.assertRaises(fleet_queue.QueueError),
            ):
                self._run_packed(client, Path(temp))
            self.assertTrue(
                all(client.models[mid]["state"] == "cold" for mid in ("m1", "m2", "m3")),
            )
            self.assertFalse(
                any(t.name.startswith("pack-") for t in threading.enumerate()),
            )

    def test_shortlist_samplers_solo_host_and_relay_wiring(self) -> None:
        cfg = Path(__file__).resolve().parents[1] / "matrix.toml"
        self.assertEqual(("glm5.3-flash" in fleet_queue.load_default_models(cfg), fleet_queue.load_default_models(cfg, host="strata"), ("reasoning_effort", "low") in fleet_queue.load_samplers(cfg)["glm5.3-flash"], fleet_queue.main(["--host", "strata", "--batch-manifest", "x.json", "--out-dir", str(Path("/", "tmp", "o"))])), (True, ["Qwen4-35B-A3B"], True, 2))
        serve_once = vars(RadianceClientLoopbackTests)["_serve_once"]
        url, _ = serve_once(self, lambda c: c.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 33\r\nConnection: close\r\n\r\n{"data":[{"id":"Qwen4-35B-A3B"}]}'))
        fleet_queue.verify_solo_endpoint(url + "/v1", "Qwen4-35B-A3B")
        url2, _ = serve_once(self, lambda c: c.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 11\r\nConnection: close\r\n\r\n{"data":[]}'))
        self.assertRaises(fleet_queue.QueueError, fleet_queue.verify_solo_endpoint, url2 + "/v1", "Qwen4-35B-A3B")
        seen_env, seen_argv, closed = {}, [], []
        fake_relay = type("R", (), {"base_url": "http://127.0.0.1:9999/v1", "config": type("C", (), {"worker_token": "ephem-tok"})(), "close": lambda _s: closed.append(True)})()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            with patch.object(fleet_queue, "check_disk", return_value={}), patch.object(fleet_queue, "process_leftovers", return_value=[]), patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"), patch.object(fleet_queue, "verify_solo_endpoint"), patch.object(fleet_queue, "run_command", side_effect=lambda a, e, **_k: (seen_argv.extend(a), seen_env.update(e), 0)[2]):
                rc = fleet_queue.queue(client=None, models=["Qwen4-35B-A3B"], out_dir=root / "out", commands_for_model=lambda _m, _o: [("suite", ["cmd", "--base-url", url])], checkpoint_path=root / "cp.json", env_base={"BENCH_FLEET_GUARD": "radiance"}, scratch_root=root / "sc", min_free_gb=1, min_tmp_mb=1, command_timeout_s=10, relay_factory=lambda _m: fake_relay, host="strata", solo_base_url=url)
                p_closed, p_seen, c1, c2 = [], [], ScriptedPackedClient(), ScriptedPackedClient()
                p_relay = type("R", (), {"base_url": "http://127.0.0.1:8888/v1", "config": type("C", (), {"worker_token": "pk-tok"})(), "close": lambda _s: p_closed.append(True)})()
                with patch.object(fleet_queue, "run_command", side_effect=lambda a, e, **_k: (p_seen.append((a[-1], e["PI_API_KEY"])), 0)[1]):
                    rc_p = fleet_queue.packed_queue(client=c1, manifest=packed_manifest(), out_dir=root / "p1", commands_for_model=lambda _m, _o: [("suite", ["cmd", "--base-url", url])], checkpoint_path=root / "p1.json", env_base={}, scratch_root=root / "sc1", min_free_gb=1, min_tmp_mb=1, command_timeout_s=10, drain_timeout_s=2, relay_factory=lambda _m: p_relay)
                    self.assertRaises(fleet_queue.QueueError, fleet_queue.packed_queue, client=c2, manifest=packed_manifest(), out_dir=root / "p2", commands_for_model=lambda _m, _o: [("suite", ["cmd", "--base-url", url])], checkpoint_path=root / "p2.json", env_base={}, scratch_root=root / "sc2", min_free_gb=1, min_tmp_mb=1, command_timeout_s=10, drain_timeout_s=2, relay_factory=lambda m: (_ for _ in ()).throw(RuntimeError("bind")) if m == "m2" else p_relay)
        self.assertEqual((rc, seen_argv[-1], seen_env["PI_API_KEY"], seen_env["BENCH_HOST"], "BENCH_FLEET_GUARD" in seen_env, closed, rc_p, len(p_closed), set(p_seen), all(c2.models[m]["state"] == "cold" for m in ("m1", "m2", "m3"))), (0, "http://127.0.0.1:9999/v1", "ephem-tok", "strata", False, [True], 0, 5, {("http://127.0.0.1:8888/v1", "pk-tok")}, True))


class AllowResidentModelsTests(unittest.TestCase):
    def _fleet_doc(self, models: dict[str, dict[str, object]]) -> dict[str, object]:
        return {
            "version": "2.14.0",
            "cards": [
                {"card": idx, "free_gb": 48.0, "queues": 0}
                for idx in range(4)
            ],
            "models": models,
        }

    def test_sequential_allow_resident_disjoint_and_fail_closed(self) -> None:
        allow = frozenset({"nemochonk-nano-95b-a7b"})
        disjoint_doc = self._fleet_doc(
            {
                "nemochonk-nano-95b-a7b": {
                    "state": "resident",
                    "tp": 2,
                    "file": "nemo.rad",
                    "cards": [0, 1],
                    "in_flight": 2,
                    "waiting": 1,
                    "pinned": True,
                },
                "bench-tp2": {
                    "state": "cold",
                    "tp": 2,
                    "file": "bench.rad",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                },
            },
        )
        # Without allow_resident, fails closed on busy/pinned.
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.assert_fleet_idle(disjoint_doc)
        # With allow_resident, disjoint pinned/busy model is tolerated.
        fleet_queue.assert_fleet_idle(disjoint_doc, allow_resident=allow)
        self.assertEqual(
            fleet_queue.assert_can_load(disjoint_doc, "bench-tp2", allow_resident=allow),
            "cold",
        )

        # Target overlap fails closed.
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.assert_can_load(
                disjoint_doc, "nemochonk-nano-95b-a7b", allow_resident=allow,
            )

        # Unlisted resident model still fails closed.
        unlisted_doc = self._fleet_doc(
            {
                "nemochonk-nano-95b-a7b": {
                    "state": "resident",
                    "tp": 2,
                    "file": "nemo.rad",
                    "cards": [0, 1],
                    "in_flight": 1,
                    "waiting": 0,
                    "pinned": True,
                },
                "rogue-model": {
                    "state": "resident",
                    "tp": 1,
                    "file": "rogue.rad",
                    "cards": [2],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                },
                "bench-tp2": {
                    "state": "cold",
                    "tp": 2,
                    "file": "bench.rad",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                },
            },
        )
        with self.assertRaises(fleet_queue.QueueError):
            fleet_queue.assert_can_load(unlisted_doc, "bench-tp2", allow_resident=allow)

        # Pre-load card overlap on already-resident target fails closed.
        overlap_pre = self._fleet_doc(
            {
                "nemochonk-nano-95b-a7b": {
                    "state": "resident",
                    "tp": 2,
                    "file": "nemo.rad",
                    "cards": [0, 1],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": True,
                },
                "bench-tp2": {
                    "state": "resident",
                    "tp": 2,
                    "file": "bench.rad",
                    "cards": [1, 2],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                },
            },
        )
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.assert_can_load(overlap_pre, "bench-tp2", allow_resident=allow)
        self.assertIn("card overlap", str(ctx.exception))

        # Empty cards on resident allowed model or resident target fails closed.
        empty_allow_cards = self._fleet_doc(
            {
                "nemochonk-nano-95b-a7b": {
                    "state": "resident",
                    "tp": 2,
                    "file": "nemo.rad",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": True,
                },
                "bench-tp2": {
                    "state": "cold",
                    "tp": 2,
                    "file": "bench.rad",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                },
            },
        )
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.assert_can_load(empty_allow_cards, "bench-tp2", allow_resident=allow)
        self.assertIn("reported no cards", str(ctx.exception))

        empty_target_cards = self._fleet_doc(
            {
                "nemochonk-nano-95b-a7b": {
                    "state": "resident",
                    "tp": 2,
                    "file": "nemo.rad",
                    "cards": [0, 1],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": True,
                },
                "bench-tp2": {
                    "state": "resident",
                    "tp": 2,
                    "file": "bench.rad",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                },
            },
        )
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.assert_can_load(empty_target_cards, "bench-tp2", allow_resident=allow)
        self.assertIn("reported no cards", str(ctx.exception))

        # End-to-end sequential queue with disjoint [2, 3] succeeds, and post-load overlap fails closed.
        class SeqClient:
            def __init__(
                self,
                target_cards: list[int],
                *,
                initial_loads: object = 0,
                initial_unloads: object = 0,
                initial_parks: object = 0,
                post_load_patch: dict[str, object] | None = None,
            ) -> None:
                self.target_cards = target_cards
                self.post_load_patch = dict(post_load_patch or {})
                self.unloads: list[str] = []
                self.models: dict[str, dict[str, object]] = {
                    "nemochonk-nano-95b-a7b": {
                        "state": "resident",
                        "tp": 2,
                        "file": "nemo.rad",
                        "cards": [0, 1],
                        "in_flight": 1,
                        "waiting": 1,
                        "pinned": True,
                    },
                    "bench-tp2": {
                        "state": "cold",
                        "tp": 2,
                        "file": "bench.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": initial_loads,
                        "unloads": initial_unloads,
                        "parks": initial_parks,
                    },
                }

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [{"card": i, "free_gb": 48.0, "queues": 0} for i in range(4)],
                    "models": {k: dict(v) for k, v in self.models.items()},
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                if path == "/admin/models/bench-tp2/load":
                    self.models["bench-tp2"]["state"] = "resident"
                    self.models["bench-tp2"]["cards"] = list(self.target_cards)
                    cur_loads = self.models["bench-tp2"].get("loads")
                    if isinstance(cur_loads, int) and not isinstance(cur_loads, bool):
                        self.models["bench-tp2"]["loads"] = cur_loads + 1
                    self.models["bench-tp2"].update(self.post_load_patch)
                    return 200, "{}"
                if path == "/admin/models/bench-tp2/unload":
                    self.unloads.append(path)
                    self.models["bench-tp2"]["state"] = "cold"
                    self.models["bench-tp2"]["cards"] = []
                    self.models["bench-tp2"]["unloads"] = (
                        int(self.models["bench-tp2"]["unloads"]) + 1
                    )
                    return 200, "{}"
                return 404, "{}"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            ok_client = SeqClient([2, 3])
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                patch.object(fleet_queue, "run_command", return_value=0),
                patch.object(
                    fleet_queue.validate_results,
                    "validate_command_results",
                    return_value={"ok": True, "errors": []},
                ),
            ):
                rc = fleet_queue.queue(
                    client=ok_client,
                    models=["bench-tp2"],
                    out_dir=root / "out",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp.json",
                    env_base={},
                    scratch_root=root / "sc",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    allow_resident=allow,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(ok_client.models["bench-tp2"]["state"], "cold")
            self.assertEqual(
                ok_client.models["nemochonk-nano-95b-a7b"]["state"], "resident",
            )

            # Target overlapping allow_resident fails closed in queue().
            with self.assertRaises(fleet_queue.QueueError):
                fleet_queue.queue(
                    client=SeqClient([2, 3]),
                    models=["nemochonk-nano-95b-a7b"],
                    out_dir=root / "out2",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp2.json",
                    env_base={},
                    scratch_root=root / "sc2",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    allow_resident=allow,
                )

        # Direct unload_model guard rejects unloading an allowed resident model.
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.unload_model(
                SeqClient([2, 3]), "nemochonk-nano-95b-a7b", allow_resident=allow,
            )
        self.assertIn("refusing to unload allowed resident model", str(ctx.exception))

        # Post-load card overlap inside load_model rolls back unload when ownership matches.
        bad_client = SeqClient([1, 2])
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.load_model(bad_client, "bench-tp2", allow_resident=allow)
        self.assertIn("card overlap on card 1", str(ctx.exception))
        self.assertEqual(bad_client.unloads, ["/admin/models/bench-tp2/unload"])
        self.assertEqual(bad_client.models["bench-tp2"]["state"], "cold")
        self.assertEqual(
            bad_client.models["nemochonk-nano-95b-a7b"]["state"], "resident",
        )

        # Post-load empty target cards while allowed resident is loaded rolls back and fails closed.
        empty_post_client = SeqClient([])
        with self.assertRaises(fleet_queue.QueueError) as ctx:
            fleet_queue.load_model(empty_post_client, "bench-tp2", allow_resident=allow)
        self.assertIn("reported no cards", str(ctx.exception))
        self.assertEqual(empty_post_client.unloads, ["/admin/models/bench-tp2/unload"])
        self.assertEqual(empty_post_client.models["bench-tp2"]["state"], "cold")

        # Guarded rollback refuses to unload when post-load target is busy, pinned, or generation mismatches/missing/non-int.
        for label, client_case in (
            ("busy", SeqClient([1, 2], post_load_patch={"waiting": 1})),
            ("pinned", SeqClient([1, 2], post_load_patch={"pinned": True})),
            ("gen_mismatch", SeqClient([1, 2], post_load_patch={"loads": 2})),
            ("gen_missing_loads", SeqClient([1, 2], post_load_patch={"loads": None})),
            ("gen_missing_unloads", SeqClient([1, 2], post_load_patch={"unloads": None})),
            ("gen_missing_parks", SeqClient([1, 2], post_load_patch={"parks": None})),
            ("gen_float_unloads", SeqClient([1, 2], post_load_patch={"unloads": 0.0})),
            ("gen_bool_parks", SeqClient([1, 2], post_load_patch={"parks": False})),
            ("gen_bool_loads", SeqClient([1, 2], post_load_patch={"loads": False})),
        ):
            with self.subTest(rollback_refusal=label):
                with self.assertRaises(fleet_queue.QueueError) as ctx:
                    fleet_queue.load_model(client_case, "bench-tp2", allow_resident=allow)
                self.assertIn("rollback refused:", str(ctx.exception))
                self.assertEqual(client_case.unloads, [])
                self.assertEqual(client_case.models["bench-tp2"]["state"], "resident")

    def test_unload_model_recheck_rejects_non_int_and_none_generation(self) -> None:
        allow = frozenset({"nemochonk-nano-95b-a7b"})
        recheck_call = 3

        class MutatingUnloadRecheckClient:
            def __init__(self, recheck_gen: tuple[object, object, object]) -> None:
                self._fleet_calls = 0
                self._recheck_gen = recheck_gen
                self.unloads: list[str] = []
                self.models: dict[str, dict[str, object]] = {
                    "nemochonk-nano-95b-a7b": {
                        "state": "resident",
                        "tp": 2,
                        "file": "nemo.rad",
                        "cards": [0, 1],
                        "in_flight": 1,
                        "waiting": 0,
                        "pinned": True,
                    },
                    "bench-tp2": {
                        "state": "cold",
                        "tp": 2,
                        "file": "bench.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                }

            def fleet(self) -> dict[str, object]:
                self._fleet_calls += 1
                models_copy = {k: dict(v) for k, v in self.models.items()}
                if self._fleet_calls == recheck_call:
                    models_copy["bench-tp2"].update(
                        loads=self._recheck_gen[0],
                        unloads=self._recheck_gen[1],
                        parks=self._recheck_gen[2],
                    )
                return {
                    "version": "2.14.0",
                    "cards": [{"card": i, "free_gb": 48.0, "queues": 0} for i in range(4)],
                    "models": models_copy,
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                if path == "/admin/models/bench-tp2/load":
                    self.models["bench-tp2"].update(state="resident", cards=[1, 2], loads=1)
                    return 200, "{}"
                if path == "/admin/models/bench-tp2/unload":
                    self.unloads.append(path)
                    return 200, "{}"
                return 404, "{}"

        for label, bad_recheck in (
            ("bool_float_eq", (True, 0.0, False)),
            ("none_unloads", (1, None, 0)),
        ):
            with self.subTest(unload_recheck=label):
                mut_client = MutatingUnloadRecheckClient(bad_recheck)
                with self.assertRaises(fleet_queue.QueueError) as ctx:
                    fleet_queue.load_model(mut_client, "bench-tp2", allow_resident=allow)
                self.assertIn("invalid generation evidence", str(ctx.exception))
                self.assertEqual(mut_client.unloads, [])
                self.assertEqual(mut_client.models["bench-tp2"]["state"], "resident")

    def test_packed_allow_resident_disjoint_and_fail_closed(self) -> None:
        allow = frozenset({"nemochonk-nano-95b-a7b"})
        manifest = {
            "version": 1,
            "run_id": "pack-coexist-1",
            "host": "radiance",
            "execution_mode": "packed",
            "min_headroom_gb": 10.0,
            "models": [
                {"id": "p2", "tp": 1, "cards": [2], "min_headroom_gb": 10.0},
                {"id": "p3", "tp": 1, "cards": [3], "min_headroom_gb": 10.0},
            ],
        }

        class CoexistPackedClient:
            def __init__(
                self,
                nemo_cards: list[int],
                extra_models: dict[str, dict[str, object]] | None = None,
            ) -> None:
                self.models: dict[str, dict[str, object]] = {
                    "nemochonk-nano-95b-a7b": {
                        "state": "resident",
                        "tp": 2,
                        "file": "nemo.rad",
                        "cards": list(nemo_cards),
                        "in_flight": 2,
                        "waiting": 1,
                        "pinned": True,
                    },
                    "p2": {
                        "state": "cold",
                        "tp": 1,
                        "file": "p2.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                    "p3": {
                        "state": "cold",
                        "tp": 1,
                        "file": "p3.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                }
                if extra_models:
                    self.models.update(extra_models)
                self.card_map = {"p2": [2], "p3": [3]}

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [
                        {"card": idx, "free_bytes": 32 * 1024**3, "queues": 0}
                        for idx in range(4)
                    ],
                    "models": {k: dict(v) for k, v in self.models.items()},
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                parts = path.strip("/").split("/")
                mid, action = parts[2], parts[3]
                if action == "load":
                    self.models[mid]["state"] = "resident"
                    self.models[mid]["cards"] = list(self.card_map[mid])
                    self.models[mid]["loads"] = int(self.models[mid]["loads"]) + 1
                    return 200, "{}"
                if action == "unload":
                    self.models[mid]["state"] = "cold"
                    self.models[mid]["cards"] = []
                    self.models[mid]["unloads"] = int(self.models[mid]["unloads"]) + 1
                    return 200, "{}"
                return 404, "{}"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                patch.object(fleet_queue, "run_command", return_value=0),
                patch.object(
                    fleet_queue.validate_results,
                    "validate_command_results",
                    return_value={"ok": True, "errors": []},
                ),
            ):
                # Disjoint [0, 1] vs [2], [3] succeeds cleanly.
                ok_client = CoexistPackedClient([0, 1])
                rc = fleet_queue.packed_queue(
                    client=ok_client,
                    manifest=manifest,
                    out_dir=root / "ok-out",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "ok.json",
                    env_base={},
                    scratch_root=root / "ok-sc",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                    allow_resident=allow,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(ok_client.models["p2"]["state"], "cold")
                self.assertEqual(ok_client.models["p3"]["state"], "cold")
                self.assertEqual(
                    ok_client.models["nemochonk-nano-95b-a7b"]["state"], "resident",
                )

                # Card overlap with [2] fails closed.
                overlap_client = CoexistPackedClient([0, 2])
                with self.assertRaises(fleet_queue.QueueError) as ctx:
                    fleet_queue.packed_queue(
                        client=overlap_client,
                        manifest=manifest,
                        out_dir=root / "ov-out",
                        commands_for_model=lambda _m, _o: [("suite", ["true"])],
                        checkpoint_path=root / "ov.json",
                        env_base={},
                        scratch_root=root / "ov-sc",
                        min_free_gb=1,
                        min_tmp_mb=1,
                        command_timeout_s=10,
                        drain_timeout_s=2,
                        allow_resident=allow,
                    )
                self.assertIn("card overlap on card 2", str(ctx.exception))

                # Unlisted resident model fails closed.
                unlisted_client = CoexistPackedClient(
                    [0, 1],
                    extra_models={
                        "rogue": {
                            "state": "resident",
                            "tp": 1,
                            "file": "rogue.rad",
                            "cards": [3],
                            "in_flight": 0,
                            "waiting": 0,
                            "pinned": False,
                        },
                    },
                )
                with self.assertRaises(fleet_queue.QueueError) as ctx:
                    fleet_queue.packed_queue(
                        client=unlisted_client,
                        manifest=manifest,
                        out_dir=root / "un-out",
                        commands_for_model=lambda _m, _o: [("suite", ["true"])],
                        checkpoint_path=root / "un.json",
                        env_base={},
                        scratch_root=root / "un-sc",
                        min_free_gb=1,
                        min_tmp_mb=1,
                        command_timeout_s=10,
                        drain_timeout_s=2,
                        allow_resident=allow,
                    )
                self.assertIn("unexpected resident model rogue", str(ctx.exception))

                # Empty cards on resident allowed model fails closed in packed_queue.
                with self.assertRaises(fleet_queue.QueueError) as ctx:
                    fleet_queue.packed_queue(
                        client=CoexistPackedClient([]),
                        manifest=manifest,
                        out_dir=root / "ec-out",
                        commands_for_model=lambda _m, _o: [("suite", ["true"])],
                        checkpoint_path=root / "ec.json",
                        env_base={},
                        scratch_root=root / "ec-sc",
                        min_free_gb=1,
                        min_tmp_mb=1,
                        command_timeout_s=10,
                        drain_timeout_s=2,
                        allow_resident=allow,
                    )
                self.assertIn("reported no cards", str(ctx.exception))

                # Overlap with manifest target fails closed.
                with self.assertRaises(fleet_queue.QueueError) as ctx:
                    fleet_queue.packed_queue(
                        client=CoexistPackedClient([0, 1]),
                        manifest=manifest,
                        out_dir=root / "to-out",
                        commands_for_model=lambda _m, _o: [("suite", ["true"])],
                        checkpoint_path=root / "to.json",
                        env_base={},
                        scratch_root=root / "to-sc",
                        min_free_gb=1,
                        min_tmp_mb=1,
                        command_timeout_s=10,
                        drain_timeout_s=2,
                        allow_resident=frozenset({"p2"}),
                    )
                self.assertIn("overlap", str(ctx.exception))

    def test_cli_allow_resident_models_parsing_and_target_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            parsed = fleet_queue.build_parser().parse_args(
                [
                    "--out-dir",
                    str(root / "out"),
                    "--allow-resident-models",
                    " nemochonk-nano-95b-a7b , extra-m ",
                ],
            )
            self.assertEqual(
                parsed.allow_resident_models,
                " nemochonk-nano-95b-a7b , extra-m ",
            )
            rc_ok = fleet_queue.main(
                [
                    "--out-dir",
                    str(root / "out"),
                    "--models",
                    "bench-tp2",
                    "--suites",
                    "polyglot",
                    "--allow-resident-models",
                    "nemochonk-nano-95b-a7b",
                    "--dry-run",
                ],
            )
            self.assertEqual(rc_ok, 0)
            rc_overlap_seq = fleet_queue.main(
                [
                    "--out-dir",
                    str(root / "out"),
                    "--models",
                    "nemochonk-nano-95b-a7b",
                    "--suites",
                    "polyglot",
                    "--allow-resident-models",
                    "nemochonk-nano-95b-a7b",
                    "--dry-run",
                ],
            )
            self.assertEqual(rc_overlap_seq, 2)
            manifest_path = root / "pack.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "run_id": "pack-cli-1",
                        "host": "radiance",
                        "execution_mode": "packed",
                        "min_headroom_gb": 10.0,
                        "models": [
                            {"id": "p2", "tp": 1, "cards": [2]},
                            {"id": "p3", "tp": 1, "cards": [3]},
                        ],
                    },
                ),
                encoding="utf-8",
            )
            rc_overlap_pack = fleet_queue.main(
                [
                    "--out-dir",
                    str(root / "out"),
                    "--batch-manifest",
                    str(manifest_path),
                    "--suites",
                    "polyglot",
                    "--allow-resident-models",
                    "p2",
                    "--dry-run",
                ],
            )
            self.assertEqual(rc_overlap_pack, 2)

    def test_partial_packed_resume_uses_active_expected_models_in_real_relay(self) -> None:
        manifest = {
            "version": 1,
            "run_id": "pack-resume-relay-1",
            "host": "radiance",
            "execution_mode": "packed",
            "min_headroom_gb": 10.0,
            "models": [
                {"id": "p2", "tp": 1, "cards": [2], "min_headroom_gb": 10.0},
                {"id": "p3", "tp": 1, "cards": [3], "min_headroom_gb": 10.0},
            ],
        }
        state_lock = threading.Lock()
        models_state: dict[str, dict[str, object]] = {
            "p2": {
                "state": "cold",
                "tp": 1,
                "file": "p2.rad",
                "cards": [],
                "in_flight": 0,
                "waiting": 0,
                "pinned": False,
                "loads": 0,
                "unloads": 0,
                "parks": 0,
            },
            "p3": {
                "state": "cold",
                "tp": 1,
                "file": "p3.rad",
                "cards": [],
                "in_flight": 0,
                "waiting": 0,
                "pinned": False,
                "loads": 0,
                "unloads": 0,
                "parks": 0,
            },
        }
        card_map = {"p2": [2], "p3": [3]}

        class _Up(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def _send_json(self, doc: dict[str, object], status: int = HTTPStatus.OK) -> None:
                body = json.dumps(doc).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                with state_lock:
                    snap = {
                        "version": "2.14.0",
                        "cards": [
                            {"card": i, "free_bytes": 32 * 1024**3, "queues": 0}
                            for i in range(4)
                        ],
                        "models": {k: dict(v) for k, v in models_state.items()},
                    }
                self._send_json(snap)

            def do_POST(self) -> None:
                parts = self.path.strip("/").split("/")
                mid, action = parts[2], parts[3]
                with state_lock:
                    if action == "load":
                        models_state[mid]["state"] = "resident"
                        models_state[mid]["cards"] = list(card_map[mid])
                        models_state[mid]["loads"] = int(models_state[mid]["loads"]) + 1
                        self._send_json({"ok": True})
                        return
                    if action == "unload":
                        models_state[mid]["state"] = "cold"
                        models_state[mid]["cards"] = []
                        models_state[mid]["unloads"] = int(models_state[mid]["unloads"]) + 1
                        self._send_json({"ok": True})
                        return
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _Up)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        root_url = f"http://127.0.0.1:{srv.server_address[1]}"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            out_dir = root / "out"
            out_dir.mkdir()
            (root / "sb").mkdir()
            manifest_path = root / "pack.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            cp_path = root / "checkpoint.json"
            cp_path.write_text(
                json.dumps(
                    {
                        "version": 2,
                        "run_id": manifest["run_id"],
                        "execution_mode": "packed",
                        "host": "radiance",
                        "manifest": manifest,
                        "manifest_sha256": fleet_queue.manifest_fingerprint(manifest),
                        "owned_models": [],
                        "models": {
                            "p2": {
                                "completed": True,
                                "commands": {"00:polyglot": {"state": "completed"}},
                            },
                            "p3": {"commands": {}},
                        },
                    },
                ),
                encoding="utf-8",
            )

            relay_checks: list[tuple[int, dict[str, object]]] = []

            def fake_run_command(
                argv: list[str],
                env: dict[str, str],
                **_kwargs: object,
            ) -> int:
                base_idx = argv.index("--base-url") + 1
                relay_root = argv[base_idx].removesuffix("/v1")
                parsed = parse.urlsplit(relay_root)
                with contextlib.closing(
                    http.client.HTTPConnection(
                        parsed.hostname or "127.0.0.1",
                        parsed.port,
                        timeout=5,
                    ),
                ) as conn:
                    conn.request(
                        "GET",
                        "/admin/fleet",
                        headers={"X-Api-Key": env["PI_API_KEY"]},
                    )
                    resp = conn.getresponse()
                    relay_checks.append((resp.status, json.loads(resp.read().decode("utf-8"))))
                return 0

            with (
                patch.object(
                    fleet_queue,
                    "load_radiance_endpoint",
                    return_value=(root_url, "up-tok"),
                ),
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                patch.object(fleet_queue, "run_command", side_effect=fake_run_command),
                patch.object(
                    fleet_queue.validate_results,
                    "validate_command_results",
                    return_value={"ok": True, "errors": []},
                ),
            ):
                rc = fleet_queue.main(
                    [
                        "--batch-manifest",
                        str(manifest_path),
                        "--out-dir",
                        str(out_dir),
                        "--checkpoint",
                        str(cp_path),
                        "--bank",
                        "b",
                        "--suites",
                        "polyglot",
                    ],
                )
            self.assertEqual(rc, 0)
            self.assertEqual(len(relay_checks), 1)
            status, fleet_body = relay_checks[0]
            self.assertEqual(status, HTTPStatus.OK)
            self.assertEqual([m["id"] for m in fleet_body["models"]], ["p3"])
            self.assertEqual(models_state["p2"]["loads"], 0)
            self.assertEqual(models_state["p3"]["loads"], 1)
            self.assertEqual(models_state["p3"]["state"], "cold")

    def _start_packed_mock_server(
        self,
        state_lock: threading.Lock,
        models_state: dict[str, dict[str, object]],
        card_map: dict[str, list[int]],
        card_free: dict[int, int],
    ) -> str:
        class _Up(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def _send_json(self, doc: dict[str, object], status: int = HTTPStatus.OK) -> None:
                body = json.dumps(doc).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                with state_lock:
                    snap = {
                        "version": "2.14.0",
                        "cards": [
                            {"card": i, "free_bytes": card_free[i], "queues": 0}
                            for i in range(4)
                        ],
                        "models": {k: dict(v) for k, v in models_state.items()},
                    }
                self._send_json(snap)

            def do_POST(self) -> None:
                parts = self.path.strip("/").split("/")
                mid, action = parts[2], parts[3]
                with state_lock:
                    if action == "load":
                        models_state[mid]["state"] = "resident"
                        models_state[mid]["cards"] = list(card_map[mid])
                        models_state[mid]["loads"] = int(models_state[mid]["loads"]) + 1
                        self._send_json({"ok": True})
                        return
                    if action == "unload":
                        models_state[mid]["state"] = "cold"
                        models_state[mid]["cards"] = []
                        models_state[mid]["unloads"] = int(models_state[mid]["unloads"]) + 1
                        self._send_json({"ok": True})
                        return
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _Up)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def test_packed_two_busy_siblings_long_context_flag_and_relay(self) -> None:
        gb = 1024**3
        manifest = {
            "version": 1,
            "run_id": "pack-siblings-1",
            "host": "radiance",
            "execution_mode": "packed",
            "min_headroom_gb": 10.0,
            "models": [
                {"id": "p1", "tp": 2, "cards": [0, 1], "min_headroom_gb": 10.0},
                {"id": "p2", "tp": 2, "cards": [2, 3], "min_headroom_gb": 10.0},
            ],
        }
        state_lock = threading.Lock()
        models_state: dict[str, dict[str, object]] = {
            mid: {
                "state": "cold",
                "tp": 2,
                "file": f"{mid}.rad",
                "cards": [],
                "in_flight": 0,
                "waiting": 0,
                "pinned": False,
                "loads": 0,
                "unloads": 0,
                "parks": 0,
            }
            for mid in ("p1", "p2")
        }
        root_url = self._start_packed_mock_server(
            state_lock,
            models_state,
            {"p1": [0, 1], "p2": [2, 3]},
            {0: 36 * gb, 1: 32 * gb, 2: 44 * gb, 3: 40 * gb},
        )
        up_auth = f"auth-{manifest['run_id']}"
        barrier = threading.Barrier(2, timeout=5.0)
        snaps: dict[str, dict[str, object] | None] = {}
        seen_argvs: dict[str, list[str]] = {}

        def fake_run_command(
            argv: list[str],
            env: dict[str, str],
            **_kwargs: object,
        ) -> int:
            mid = argv[argv.index("--model") + 1]
            seen_argvs[mid] = list(argv)
            with state_lock:
                models_state[mid]["in_flight"] = 1
            barrier.wait()
            base_url = argv[argv.index("--base-url") + 1]
            snaps[mid] = long_context.get_radiance_fleet_snapshot(
                base_url,
                env["PI_API_KEY"],
                mid,
                allow_disjoint_siblings="--allow-disjoint-siblings" in argv,
            )
            barrier.wait()
            with state_lock:
                models_state[mid]["in_flight"] = 0
            return 0

        seen_expected_cards: list[tuple[tuple[str, tuple[int, ...]], ...]] = []

        def make_relay(
            mid: str,
            expected_models: tuple[str, ...] | None = None,
            expected_cards: tuple[tuple[str, tuple[int, ...]], ...] = (),
        ) -> relay.ScopedRelay:
            seen_expected_cards.append(expected_cards)
            return relay.ScopedRelay(
                relay.RelayConfig(
                    upstream_url=root_url + "/v1",
                    upstream_token=up_auth,
                    allowed_model=mid,
                    worker_token=f"wk-{mid}",
                    expose_fleet_guard=True,
                    expected_models=expected_models or (mid,),
                    expected_cards=expected_cards,
                ),
            )

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                patch.object(fleet_queue, "run_command", side_effect=fake_run_command),
                patch.object(
                    fleet_queue.validate_results,
                    "validate_command_results",
                    return_value={"ok": True, "errors": []},
                ),
            ):
                rc = fleet_queue.packed_queue(
                    client=fleet_queue.RadianceClient(root_url, up_auth),
                    manifest=manifest,
                    out_dir=root / "out",
                    commands_for_model=lambda m, _o: [
                        (
                            "long_context",
                            [
                                "python3",
                                "model-reportcard/bench/suites/long_context.py",
                                "--model",
                                m,
                                "--base-url",
                                root_url + "/v1",
                            ],
                        ),
                    ],
                    checkpoint_path=root / "cp.json",
                    env_base={},
                    scratch_root=root / "sc",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                    relay_factory=make_relay,
                )
        self.assertEqual(rc, 0)
        self.assertEqual(
            seen_expected_cards,
            [(("p1", (0, 1)), ("p2", (2, 3))), (("p1", (0, 1)), ("p2", (2, 3)))],
        )
        for mid, expected_min_gb in (("p1", 32.0), ("p2", 40.0)):
            self.assertIn("--allow-disjoint-siblings", seen_argvs[mid])
            snap = snaps[mid]
            self.assertIsNotNone(snap)
            if snap is not None:
                self.assertEqual(snap["busy_other_models"], [])
                self.assertEqual(snap["min_free_gb"], expected_min_gb)

    def test_packed_preflight_rejects_bad_placements_before_any_load(self) -> None:
        allow = frozenset({"nemo"})
        manifest = {
            "version": 1,
            "run_id": "pack-preflight-f7",
            "host": "radiance",
            "execution_mode": "packed",
            "min_headroom_gb": 10.0,
            "models": [
                {"id": "p1", "tp": 1, "cards": [1], "min_headroom_gb": 10.0},
                {"id": "p2", "tp": 1, "cards": [2], "min_headroom_gb": 10.0},
            ],
        }

        class BadPreflightClient:
            def __init__(
                self,
                *,
                nemo_cards: object = None,
                nemo_tp: object = 2,
                p1_tp: object = 1,
            ) -> None:
                self.posts: list[str] = []
                self.models: dict[str, dict[str, object]] = {
                    "nemo": {
                        "state": "resident",
                        "tp": nemo_tp,
                        "file": "nemo.rad",
                        "cards": [0] if nemo_cards is None else nemo_cards,
                        "in_flight": 1,
                        "waiting": 0,
                        "pinned": True,
                    },
                    "p1": {
                        "state": "cold",
                        "tp": p1_tp,
                        "file": "p1.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                    "p2": {
                        "state": "cold",
                        "tp": 1,
                        "file": "p2.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                }

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [
                        {"card": i, "free_bytes": 32 * 1024**3, "queues": 0}
                        for i in range(4)
                    ],
                    "models": {k: dict(v) for k, v in self.models.items()},
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                self.posts.append(path)
                return 200, "{}"

        cases: tuple[tuple[str, dict[str, object]], ...] = (
            ("partial_tp2_cards", {"nemo_cards": [0], "nemo_tp": 2}),
            ("bool_cards", {"nemo_cards": [True], "nemo_tp": 1}),
            ("float_cards", {"nemo_cards": [0.5], "nemo_tp": 1}),
            ("none_cards", {"nemo_cards": [None, 0], "nemo_tp": 2}),
            ("duplicate_cards", {"nemo_cards": [0, 0], "nemo_tp": 2}),
            ("target_mismatched_tp", {"nemo_cards": [0, 3], "nemo_tp": 2, "p1_tp": 3}),
            ("target_bool_tp", {"nemo_cards": [0, 3], "nemo_tp": 2, "p1_tp": True}),
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            for label, kwargs in cases:
                with self.subTest(preflight_case=label):
                    client = BadPreflightClient(**kwargs)
                    with (
                        patch.object(fleet_queue, "check_disk", return_value={}),
                        patch.object(fleet_queue, "process_leftovers", return_value=[]),
                        patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                        self.assertRaises(fleet_queue.QueueError),
                    ):
                        fleet_queue.packed_queue(
                            client=client,
                            manifest=manifest,
                            out_dir=root / f"out-{label}",
                            commands_for_model=lambda _m, _o: [("suite", ["true"])],
                            checkpoint_path=root / f"cp-{label}.json",
                            env_base={},
                            scratch_root=root / f"sc-{label}",
                            min_free_gb=1,
                            min_tmp_mb=1,
                            command_timeout_s=10,
                            drain_timeout_s=2,
                            allow_resident=allow,
                        )
                    self.assertEqual(client.posts, [])

    def test_unbounded_packed_rollback_refuses_unload_without_generation_evidence(self) -> None:
        class TransientReadAfterLoadClient(ScriptedPackedClient):
            def __init__(self) -> None:
                super().__init__()
                self._fail_next_fleet = False

            def request(
                self, method: str, path: str, timeout: int | None = None,
            ) -> tuple[int, str]:
                rc, body = super().request(method, path, timeout=timeout)
                if path == "/admin/models/m1/load":
                    self._fail_next_fleet = True
                return rc, body

            def fleet(self) -> dict[str, object]:
                if self._fail_next_fleet:
                    self._fail_next_fleet = False
                    msg = "transient fleet read failure"
                    raise fleet_queue.QueueError(msg)
                return super().fleet()

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            cp = root / "cp.json"
            client = TransientReadAfterLoadClient()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                self.assertRaises(fleet_queue.QueueError) as ctx,
            ):
                fleet_queue.packed_queue(
                    client=client,
                    manifest=packed_manifest(),
                    out_dir=root / "out",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=cp,
                    env_base={},
                    scratch_root=root / "sc",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                )
            self.assertIn("missing generation evidence", str(ctx.exception))
            self.assertEqual(client.posts, ["/admin/models/m1/load"])
            saved = json.loads(cp.read_text(encoding="utf-8"))
            self.assertEqual(saved["owned_models"], ["m1"])
            self.assertIn("missing generation evidence", saved["models"]["m1"]["cleanup_error"])

    def test_fleet_card_free_bytes_fails_closed_on_ambiguous_or_duplicate_cards(self) -> None:
        gb = 1024**3
        for bad_doc in (
            {"cards": [{"card": None, "free_bytes": 40 * gb}, {"card": 1, "free_bytes": 40 * gb}]},
            {"cards": [{"card": 0, "free_bytes": 40 * gb}, "bad-row"]},
            {"cards": [{"card": 0, "free_bytes": 40 * gb}, {"card": 0, "free_bytes": 5 * gb}]},
            {"cards": "not-a-list"},
        ):
            self.assertEqual(fleet_queue.fleet_card_free_bytes(bad_doc), {})

        class AmbiguousCardsPackedClient(ScriptedPackedClient):
            def fleet(self) -> dict[str, object]:
                doc = super().fleet()
                doc["cards"] = [
                    {"card": None, "free_bytes": 40 * gb},
                    {"card": 1, "free_bytes": 40 * gb},
                    {"card": 2, "free_bytes": 40 * gb},
                    {"card": 3, "free_bytes": 40 * gb},
                ]
                return doc

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            client = AmbiguousCardsPackedClient()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                self.assertRaises(fleet_queue.QueueError) as ctx,
            ):
                fleet_queue.packed_queue(
                    client=client,
                    manifest=packed_manifest(),
                    out_dir=root / "out",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp.json",
                    env_base={},
                    scratch_root=root / "sc",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                )
            self.assertIn("did not report free memory", str(ctx.exception))

    def test_solo_cleanup_refuses_unload_on_changed_or_missing_generation(self) -> None:
        class SoloGenClient:
            def __init__(self, *, post_load_loads: object) -> None:
                self.post_load_loads = post_load_loads
                self.unloads: list[str] = []
                self.model_info: dict[str, object] = {
                    "id": "m1",
                    "state": "cold",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                    "loads": 0,
                    "unloads": 0,
                    "parks": 0,
                }

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [{"card": 0, "free_bytes": 32 * 1024**3, "queues": 0}],
                    "models": [dict(self.model_info)],
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                if path == "/admin/models/m1/load":
                    self.model_info.update(state="resident", cards=[0], loads=self.post_load_loads)
                    return 200, "{}"
                if path == "/admin/models/m1/unload":
                    self.unloads.append(path)
                    return 200, "{}"
                return 404, "{}"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()

            # Case 1: generation changes mid-run (reloaded by another actor: loads 1 -> 2).
            changed_client = SoloGenClient(post_load_loads=1)
            cp1 = root / "cp1.json"

            def bump_gen(*_a: object, **_k: object) -> int:
                changed_client.model_info["loads"] = 2
                return 0

            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                patch.object(fleet_queue, "run_command", side_effect=bump_gen),
                patch.object(
                    fleet_queue.validate_results,
                    "validate_command_results",
                    return_value={"ok": True, "errors": []},
                ),
                self.assertRaises(fleet_queue.QueueError) as ctx1,
            ):
                fleet_queue.queue(
                    client=changed_client,
                    models=["m1"],
                    out_dir=root / "out1",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=cp1,
                    env_base={},
                    scratch_root=root / "sc1",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertIn("generation changed", str(ctx1.exception))
            self.assertEqual(changed_client.unloads, [])
            saved1 = json.loads(cp1.read_text(encoding="utf-8"))
            self.assertIn("generation changed", saved1["models"]["m1"]["cleanup_error"])

            # Case 2: generation evidence missing after load (loads=None) fails closed inside load_model().
            missing_client = SoloGenClient(post_load_loads=None)
            cp2 = root / "cp2.json"
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                patch.object(fleet_queue, "run_command", return_value=0) as mock_run,
                patch.object(
                    fleet_queue.validate_results,
                    "validate_command_results",
                    return_value={"ok": True, "errors": []},
                ),
                self.assertRaises(fleet_queue.QueueError) as ctx2,
            ):
                fleet_queue.queue(
                    client=missing_client,
                    models=["m1"],
                    out_dir=root / "out2",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=cp2,
                    env_base={},
                    scratch_root=root / "sc2",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertIn("unowned or invalid generation", str(ctx2.exception))
            self.assertEqual(missing_client.unloads, [])
            mock_run.assert_not_called()
            saved2 = json.loads(cp2.read_text(encoding="utf-8"))
            self.assertIn("unowned or invalid generation", saved2["models"]["m1"]["failure"])

    def test_first_post_load_replacement_refuses_unload_in_packed_and_solo(self) -> None:
        # Packed mode: (0, 0, 0) -> (2, 1, 0) on first post-load read refuses unload and preserves owned_models.
        class ReplacedPackedClient(ScriptedPackedClient):
            def request(
                self, method: str, path: str, timeout: int | None = None,
            ) -> tuple[int, str]:
                rc, body = super().request(method, path, timeout=timeout)
                if path == "/admin/models/m1/load":
                    self.models["m1"].update(loads=2, unloads=1, parks=0)
                return rc, body

        class ReplacedSoloClient:
            def __init__(self) -> None:
                self.unloads: list[str] = []
                self.model_info: dict[str, object] = {
                    "id": "m1",
                    "state": "cold",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                    "loads": 0,
                    "unloads": 0,
                    "parks": 0,
                }

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [{"card": 0, "free_bytes": 32 * 1024**3, "queues": 0}],
                    "models": [dict(self.model_info)],
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                if path == "/admin/models/m1/load":
                    self.model_info.update(state="resident", cards=[0], loads=2, unloads=1, parks=0)
                    return 200, "{}"
                if path == "/admin/models/m1/unload":
                    self.unloads.append(path)
                    return 200, "{}"
                return 404, "{}"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            cp_pack = root / "cp-pack.json"
            p_client = ReplacedPackedClient()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                self.assertRaises(fleet_queue.QueueError) as ctx_p,
            ):
                fleet_queue.packed_queue(
                    client=p_client,
                    manifest=packed_manifest(),
                    out_dir=root / "out-pack",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=cp_pack,
                    env_base={},
                    scratch_root=root / "sc-pack",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                )
            self.assertIn("ownership generation mismatch", str(ctx_p.exception))
            self.assertEqual(p_client.posts, ["/admin/models/m1/load"])
            saved_p = json.loads(cp_pack.read_text(encoding="utf-8"))
            self.assertEqual(saved_p["owned_models"], ["m1"])
            self.assertIn("missing generation evidence", saved_p["models"]["m1"]["cleanup_error"])

            cp_solo = root / "cp-solo.json"
            s_client = ReplacedSoloClient()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                self.assertRaises(fleet_queue.QueueError) as ctx_s,
            ):
                fleet_queue.queue(
                    client=s_client,
                    models=["m1"],
                    out_dir=root / "out-solo",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=cp_solo,
                    env_base={},
                    scratch_root=root / "sc-solo",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertIn("unowned or invalid generation", str(ctx_s.exception))
            self.assertEqual(s_client.unloads, [])
            saved_s = json.loads(cp_solo.read_text(encoding="utf-8"))
            self.assertIn("unowned or invalid generation", saved_s["models"]["m1"]["failure"])

    def test_load_model_ownership_transition_and_pre_load_cycle(self) -> None:
        class DirectGenClient:
            def __init__(self, post_patch: dict[str, object]) -> None:
                self.post_patch = post_patch
                self.unloads: list[str] = []
                self.model_info: dict[str, object] = {
                    "id": "m1",
                    "state": "cold",
                    "cards": [],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                    "loads": 0,
                    "unloads": 0,
                    "parks": 0,
                }

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [{"card": 0, "free_bytes": 32 * 1024**3, "queues": 0}],
                    "models": [dict(self.model_info)],
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                if path == "/admin/models/m1/load":
                    self.model_info.update(state="resident", cards=[0], **self.post_patch)
                    return 200, "{}"
                if path == "/admin/models/m1/unload":
                    self.unloads.append(path)
                    self.model_info.update(state="cold", cards=[], unloads=int(self.model_info["unloads"]) + 1)
                    return 200, "{}"
                return 404, "{}"

        # Direct load_model() fails closed with zero /unload posts on replacement or missing generation.
        for patch_case in (
            {"loads": 2, "unloads": 1, "parks": 0},
            {"loads": None, "unloads": 0, "parks": 0},
        ):
            direct_client = DirectGenClient(patch_case)
            with self.assertRaises(fleet_queue.QueueError) as ctx:
                fleet_queue.load_model(direct_client, "m1")
            self.assertIn("unowned or invalid generation", str(ctx.exception))
            self.assertEqual(direct_client.unloads, [])

        # Solo queue() succeeds cleanly when fleet cycles (0,0,0) -> (1,1,0) between before_doc and load_model().
        class CycledSoloClient(DirectGenClient):
            PRE_LOAD_READ = 2

            def __init__(self) -> None:
                super().__init__({"loads": 2, "unloads": 1, "parks": 0})
                self.fleet_calls = 0

            def fleet(self) -> dict[str, object]:
                self.fleet_calls += 1
                if self.fleet_calls == self.PRE_LOAD_READ:
                    self.model_info.update(loads=1, unloads=1, parks=0)
                return super().fleet()

        cycled_client = CycledSoloClient()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            cp = root / "cp-cycle.json"
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                patch.object(fleet_queue, "run_command", return_value=0),
                patch.object(
                    fleet_queue.validate_results,
                    "validate_command_results",
                    return_value={"ok": True, "errors": []},
                ),
            ):
                rc = fleet_queue.queue(
                    client=cycled_client,
                    models=["m1"],
                    out_dir=root / "out-cycle",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=cp,
                    env_base={},
                    scratch_root=root / "sc-cycle",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                )
            self.assertEqual(rc, 0)
            self.assertEqual(cycled_client.unloads, ["/admin/models/m1/unload"])
            self.assertEqual(cycled_client.model_info["state"], "cold")

    def test_packed_preflight_rejects_duplicate_fleet_model_ids_before_load(self) -> None:
        allow = frozenset({"nemo"})
        manifest = {
            "version": 1,
            "run_id": "pack-dup-ids",
            "host": "radiance",
            "execution_mode": "packed",
            "min_headroom_gb": 10.0,
            "models": [
                {"id": "p1", "tp": 1, "cards": [1], "min_headroom_gb": 10.0},
                {"id": "p2", "tp": 1, "cards": [2], "min_headroom_gb": 10.0},
            ],
        }

        class DupModelsClient:
            def __init__(self) -> None:
                self.posts: list[str] = []

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [
                        {"card": i, "free_bytes": 32 * 1024**3, "queues": 0}
                        for i in range(4)
                    ],
                    "models": [
                        {
                            "id": "nemo",
                            "state": "resident",
                            "tp": 2,
                            "file": "nemo.rad",
                            "cards": [0, 1],
                            "in_flight": 1,
                            "waiting": 0,
                            "pinned": True,
                        },
                        {
                            "id": "nemo",
                            "state": "resident",
                            "tp": 2,
                            "file": "nemo.rad",
                            "cards": [0, 3],
                            "in_flight": 0,
                            "waiting": 0,
                            "pinned": True,
                        },
                        {
                            "id": "p1",
                            "state": "cold",
                            "tp": 1,
                            "file": "p1.rad",
                            "cards": [],
                            "in_flight": 0,
                            "waiting": 0,
                            "pinned": False,
                            "loads": 0,
                            "unloads": 0,
                            "parks": 0,
                        },
                        {
                            "id": "p2",
                            "state": "cold",
                            "tp": 1,
                            "file": "p2.rad",
                            "cards": [],
                            "in_flight": 0,
                            "waiting": 0,
                            "pinned": False,
                            "loads": 0,
                            "unloads": 0,
                            "parks": 0,
                        },
                    ],
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                self.posts.append(path)
                return 200, "{}"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            client = DupModelsClient()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                self.assertRaises(fleet_queue.QueueError) as ctx,
            ):
                fleet_queue.packed_queue(
                    client=client,
                    manifest=manifest,
                    out_dir=root / "out",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp.json",
                    env_base={},
                    scratch_root=root / "sc",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                    allow_resident=allow,
                )
            self.assertIn("duplicate fleet model id", str(ctx.exception))
            self.assertEqual(client.posts, [])

    def test_duplicate_json_object_keys_in_fleet_and_manifest_fail_closed(self) -> None:
        raw_fleet = (
            b'{"version":"2.14.0","cards":['
            b'{"card":0,"free_bytes":34359738368,"queues":0},'
            b'{"card":1,"free_bytes":34359738368,"queues":0},'
            b'{"card":2,"free_bytes":34359738368,"queues":0},'
            b'{"card":3,"free_bytes":34359738368,"queues":0}'
            b'],"models":{'
            b'"nemo":{"state":"resident","tp":2,"file":"nemo.rad","cards":[0,1],"in_flight":1,"waiting":0,"pinned":true},'
            b'"nemo":{"state":"resident","tp":2,"file":"nemo.rad","cards":[0,3],"in_flight":0,"waiting":0,"pinned":true},'
            b'"p1":{"state":"cold","tp":1,"file":"p1.rad","cards":[],"in_flight":0,"waiting":0,"pinned":false,"loads":0,"unloads":0,"parks":0},'
            b'"p2":{"state":"cold","tp":1,"file":"p2.rad","cards":[],"in_flight":0,"waiting":0,"pinned":false,"loads":0,"unloads":0,"parks":0}'
            b"}}"
        )
        seen_posts: list[str] = []

        class _DupJsonHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw_fleet)))
                self.end_headers()
                self.wfile.write(raw_fleet)

            def do_POST(self) -> None:
                seen_posts.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        srv = http.server.HTTPServer(("127.0.0.1", 0), _DupJsonHandler)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), thread.join(timeout=2)))

        manifest = {
            "version": 1,
            "run_id": "pack-dup-json-keys",
            "host": "radiance",
            "execution_mode": "packed",
            "min_headroom_gb": 10.0,
            "models": [
                {"id": "p1", "tp": 1, "cards": [1], "min_headroom_gb": 10.0},
                {"id": "p2", "tp": 1, "cards": [2], "min_headroom_gb": 10.0},
            ],
        }
        client = fleet_queue.RadianceClient(
            f"http://127.0.0.1:{srv.server_address[1]}", "tok", timeout=5,
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            with (
                patch.object(fleet_queue, "check_disk", return_value={}),
                patch.object(fleet_queue, "process_leftovers", return_value=[]),
                patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                self.assertRaises(fleet_queue.QueueError) as ctx,
            ):
                fleet_queue.packed_queue(
                    client=client,
                    manifest=manifest,
                    out_dir=root / "out",
                    commands_for_model=lambda _m, _o: [("suite", ["true"])],
                    checkpoint_path=root / "cp.json",
                    env_base={},
                    scratch_root=root / "sc",
                    min_free_gb=1,
                    min_tmp_mb=1,
                    command_timeout_s=10,
                    drain_timeout_s=2,
                    allow_resident=frozenset({"nemo"}),
                )
            self.assertIn("duplicate JSON object key", str(ctx.exception))
            self.assertEqual(seen_posts, [])

            dup_manifest = root / "dup-manifest.json"
            dup_manifest.write_text(
                '{"version":1,"run_id":"r","host":"radiance","host":"strata","models":[]}',
                encoding="utf-8",
            )
            with self.assertRaises(fleet_queue.QueueError) as mctx:
                fleet_queue.load_batch_manifest(dup_manifest)
            self.assertIn("duplicate JSON object key", str(mctx.exception))

    def test_invalid_preload_generation_refuses_load_in_solo_and_packed(self) -> None:
        bad_baselines: tuple[tuple[str, dict[str, object]], ...] = (
            ("missing_parks", {"loads": 0, "unloads": 0}),
            ("none_parks", {"loads": 0, "unloads": 0, "parks": None}),
            ("bool_loads", {"loads": True, "unloads": 0, "parks": 0}),
        )

        class BadPreGenClient:
            def __init__(self, gen_fields: dict[str, object]) -> None:
                self.posts: list[str] = []
                self.models: dict[str, dict[str, object]] = {
                    "m1": {
                        "id": "m1",
                        "state": "cold",
                        "tp": 2,
                        "file": "m1.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        **gen_fields,
                    },
                    "m2": {
                        "id": "m2",
                        "state": "cold",
                        "tp": 1,
                        "file": "m2.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                    "m3": {
                        "id": "m3",
                        "state": "cold",
                        "tp": 1,
                        "file": "m3.rad",
                        "cards": [],
                        "in_flight": 0,
                        "waiting": 0,
                        "pinned": False,
                        "loads": 0,
                        "unloads": 0,
                        "parks": 0,
                    },
                }

            def fleet(self) -> dict[str, object]:
                return {
                    "version": "2.14.0",
                    "cards": [
                        {"card": i, "free_bytes": 32 * 1024**3, "queues": 0}
                        for i in range(4)
                    ],
                    "models": [dict(v) for v in self.models.values()],
                }

            def request(
                self, _method: str, path: str, timeout: float | None = None,
            ) -> tuple[int, str]:
                del timeout
                self.posts.append(path)
                return 200, "{}"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sb").mkdir()
            for label, fields in bad_baselines:
                with self.subTest(baseline=label):
                    # Direct load_model() fails before POST /load.
                    direct = BadPreGenClient(fields)
                    with self.assertRaises(fleet_queue.QueueError) as dctx:
                        fleet_queue.load_model(direct, "m1")
                    self.assertIn("invalid pre-load generation evidence", str(dctx.exception))
                    self.assertEqual(direct.posts, [])
                    self.assertEqual(direct.models["m1"]["state"], "cold")

                    # Solo queue() fails before POST /load.
                    solo = BadPreGenClient(fields)
                    with (
                        patch.object(fleet_queue, "check_disk", return_value={}),
                        patch.object(fleet_queue, "process_leftovers", return_value=[]),
                        patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                        self.assertRaises(fleet_queue.QueueError) as sctx,
                    ):
                        fleet_queue.queue(
                            client=solo,
                            models=["m1"],
                            out_dir=root / f"out-solo-{label}",
                            commands_for_model=lambda _m, _o: [("suite", ["true"])],
                            checkpoint_path=root / f"cp-solo-{label}.json",
                            env_base={},
                            scratch_root=root / f"sc-solo-{label}",
                            min_free_gb=1,
                            min_tmp_mb=1,
                            command_timeout_s=10,
                        )
                    self.assertIn("invalid pre-load generation evidence", str(sctx.exception))
                    self.assertEqual(solo.posts, [])

                    # Packed queue() fails before POST /load and leaves owned_models empty.
                    packed = BadPreGenClient(fields)
                    cp_pack = root / f"cp-pack-{label}.json"
                    with (
                        patch.object(fleet_queue, "check_disk", return_value={}),
                        patch.object(fleet_queue, "process_leftovers", return_value=[]),
                        patch.object(fleet_queue, "SANDBOX_ROOT", root / "sb"),
                        self.assertRaises(fleet_queue.QueueError) as pctx,
                    ):
                        fleet_queue.packed_queue(
                            client=packed,
                            manifest=packed_manifest(),
                            out_dir=root / f"out-pack-{label}",
                            commands_for_model=lambda _m, _o: [("suite", ["true"])],
                            checkpoint_path=cp_pack,
                            env_base={},
                            scratch_root=root / f"sc-pack-{label}",
                            min_free_gb=1,
                            min_tmp_mb=1,
                            command_timeout_s=10,
                            drain_timeout_s=2,
                        )
                    self.assertIn("invalid pre-load generation evidence", str(pctx.exception))
                    self.assertEqual(packed.posts, [])
                    saved_pack = json.loads(cp_pack.read_text(encoding="utf-8"))
                    self.assertEqual(saved_pack["owned_models"], [])


if __name__ == "__main__":
    unittest.main()
