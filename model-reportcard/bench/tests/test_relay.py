"""Offline unit and loopback HTTP tests for the scoped benchmark relay."""
from __future__ import annotations

import contextlib
import http.client
import http.server
import io
import json
import threading
import unittest
from http import HTTPStatus
from urllib import parse

import relay
from suites import long_context

_UP_TOK, _WK_TOK = "admin-tok", "worker-tok"
class _DropStream(io.BytesIO):
    status, _n = 200, 0
    def readline(self, _cap: int | None = -1) -> bytes:
        self._n += 1
        return b'data: {"model":"m","choices":[{"delta":{"content":"hi"}}]}\n\n' if self._n == 1 else (_ for _ in ()).throw(TimeoutError)
def _req(url: str, tok: str, data: bytes | None = None) -> tuple[int, bytes]:
    p = parse.urlsplit(url)
    with contextlib.closing(http.client.HTTPConnection(p.hostname or "127.0.0.1", p.port, timeout=5)) as c:
        c.request("POST" if data is not None else "GET", p.path, body=data, headers={"Authorization": f"Bearer {tok}", "Content-Length": str(len(data))} if data is not None else {"X-Api-Key": tok})
        return (r := c.getresponse()).status, r.read()
class RelayUnitTests(unittest.TestCase):
    def test_validation_and_reencode(self) -> None:
        raw = json.dumps({"model": "m", "messages": [{"role": "user", "content": "hi"}], "stream": True, "max_completion_tokens": 64, "temperature": 0.1, "extra": 1}).encode()
        payload, is_stream = relay.reencode_chat_request(raw, "m", relay.validate_sampler_overrides({"temperature": 1.0, "top_p": 0.95, "reasoning_effort": "low", "seed": 7}))
        self.assertEqual((is_stream, (d := json.loads(payload))["stream_options"], d["temperature"], d["max_completion_tokens"], "extra" in d), (True, {"include_usage": True}, 1.0, 64, False))
        for fn, arg in ((relay.validate_sampler_overrides, {"unknown": 1}), (relay.validate_sampler_overrides, {"top_k": True}), (relay.validate_sampler_overrides, {"temperature": float("nan")}), (relay.validate_sampler_overrides, {"reasoning_effort": ""}), (lambda m: relay.reencode_chat_request(raw, m), "other"), (relay.upstream_root, "http://u:p@127.0.0.1:80/v1")):
            self.assertRaises(relay.RelayError, fn, arg)
    def test_loopback_relay_auth_fleet_and_sse_drop(self) -> None:
        seen, fbody, fst = [], [b'{"models":[{"id":"m","state":"resident","tp":2,"cards":[0,1],"secret":"x"},{"id":"cold","state":"cold"}]}'], [200]
        class _Up(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return
            def _reply(self, body: bytes, status: int = 200) -> None:
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_GET(self) -> None:
                self._reply(fbody[0], fst[0])
            def do_POST(self) -> None:
                seen.append((dict(self.headers), self.rfile.read(int(self.headers["Content-Length"]))))
                self._reply(b'data: {"model":"m","choices":[{"delta":{"content":"ok"}}]}\n\ndata: {"choices":[],"usage":{"total_tokens":9}}\n\ndata: [DONE]\n\n' if json.loads(seen[-1][1])["stream"] else b'{"model":"m","choices":[{"message":{"content":"ok"}}]}')
        srv = http.server.HTTPServer(("127.0.0.1", 0), _Up)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        with relay.ScopedRelay(relay.RelayConfig(up_url, _UP_TOK, "m", _WK_TOK, (("temperature", 0.5),), expose_fleet_guard=True)) as r:
            res = [_req(r.base_url + "/chat/completions", _WK_TOK, json.dumps({"model": "m", "messages": [{"role": "user", "content": "hi"}], "stream": s}).encode()) for s in (False, True)]
            (st_f, raw_f), hdrs = _req(r.root_url + "/admin/fleet", _WK_TOK), seen[0][0]
            self.assertEqual((_req(r.base_url + "/chat/completions", "bad", b"{}")[0], res[0][0], b'"ok"' in res[0][1], res[1][0], b'"total_tokens":9' in res[1][1], st_f, (f := json.loads(raw_f)["models"][0])["id"], "secret" in f, hdrs.get("Authorization"), hdrs.get("X-Api-Key"), _WK_TOK in str(hdrs), json.loads(seen[1][1])["stream_options"], [_req(r.root_url + "/admin/fleet", _WK_TOK)[0] for fbody[0], fst[0] in ((b'{"models":"bad"}', 200), (b"err", 500))]), (HTTPStatus.FORBIDDEN, 200, True, 200, True, 200, "m", False, f"Bearer {_UP_TOK}", _UP_TOK, False, {"include_usage": True}, [503, 502]))
        with relay.ScopedRelay(relay.RelayConfig(up_url, "", "m", _WK_TOK), opener_fn=type("O", (), {"open": lambda *_a, **_k: _DropStream()})) as r2:
            self.assertEqual((*(r := _req(r2.base_url + "/chat/completions", _WK_TOK, b'{"model":"m","messages":[{"role":"user","content":"hi"}],"stream":true}'))[:1], b'"hi"' in r[1], b"502" in r[1], _req(r2.root_url + "/admin/fleet", _WK_TOK)[0]), (200, True, False, HTTPStatus.FORBIDDEN))

    def test_fleet_guard_allows_idle_virtual_aliases_and_rejects_busy_or_concrete(self) -> None:
        base_target = {"id": "deepseek-v4.1-flash", "state": "resident", "tp": 4, "file": "deepseek.rad", "cards": [0, 1, 2, 3], "in_flight": 0, "waiting": 0}
        fleet_payload = [json.dumps({"models": [base_target, {"id": "architect", "state": "resident", "in_flight": 0, "waiting": 0}, {"id": "coder", "state": "resident", "in_flight": 0, "waiting": 0}]}).encode()]

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                body = fleet_payload[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        with relay.ScopedRelay(relay.RelayConfig(up_url, _UP_TOK, "deepseek-v4.1-flash", _WK_TOK, expose_fleet_guard=True)) as r:
            status_ok, body_ok = _req(r.root_url + "/admin/fleet", _WK_TOK)
            self.assertEqual(status_ok, HTTPStatus.OK)
            self.assertEqual([m["id"] for m in json.loads(body_ok)["models"]], ["deepseek-v4.1-flash"])
            reject_cases = (
                [base_target, {"id": "architect", "state": "resident", "in_flight": 1, "waiting": 0}],
                [base_target, {"id": "architect", "state": "resident", "pinned": True, "in_flight": 0, "waiting": 0}],
                [base_target, {"id": "architect", "state": "resident", "cards": [0], "in_flight": 0, "waiting": 0}],
                [base_target, {"id": "architect", "state": "loading", "in_flight": 0, "waiting": 0}],
                [base_target, {"id": "other-concrete", "state": "resident", "tp": 2, "in_flight": 0, "waiting": 0}],
                [base_target, {"id": "file-only", "state": "resident", "tp": None, "file": "x.rad", "in_flight": 0, "waiting": 0}],
                [{"id": "deepseek-v4.1-flash", "state": "resident", "tp": 0}, {"id": "architect", "state": "resident"}],
                [{"id": "deepseek-v4.1-flash", "state": "resident", "tp": False}, {"id": "architect", "state": "resident"}],
                [{"id": "deepseek-v4.1-flash", "state": "resident", "tp": ""}, {"id": "architect", "state": "resident"}],
                [{"id": "deepseek-v4.1-flash", "state": "resident"}, {"id": "architect", "state": "resident"}],
            )
            for models_list in reject_cases:
                fleet_payload[0] = json.dumps({"models": models_list}).encode()
                status_bad, _ = _req(r.root_url + "/admin/fleet", _WK_TOK)
                self.assertEqual(status_bad, HTTPStatus.SERVICE_UNAVAILABLE)

    def test_fleet_guard_allow_resident_disjoint_and_fail_closed(self) -> None:
        p2 = {"id": "p2", "state": "resident", "tp": 1, "file": "p2.rad", "cards": [2], "in_flight": 0, "waiting": 0}
        p3 = {"id": "p3", "state": "resident", "tp": 1, "file": "p3.rad", "cards": [3], "in_flight": 0, "waiting": 0}
        nemo_ok = {"id": "nemochonk-nano-95b-a7b", "state": "resident", "tp": 2, "file": "nemo.rad", "cards": [0, 1], "in_flight": 2, "waiting": 1, "pinned": True}
        fleet_payload = [json.dumps({"models": [nemo_ok, p2, p3]}).encode()]

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                body = fleet_payload[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"

        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "p2",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("p2", "p3"),
                allow_resident=("nemochonk-nano-95b-a7b",),
            ),
        ) as r:
            status_ok, body_ok = _req(r.root_url + "/admin/fleet", _WK_TOK)
            self.assertEqual(status_ok, HTTPStatus.OK)
            returned_ids = [m["id"] for m in json.loads(body_ok)["models"]]
            self.assertEqual(returned_ids, ["p2", "p3"])

            reject_cases = (
                # Card overlap on card 2.
                [{**nemo_ok, "cards": [0, 2]}, p2, p3],
                # Resident allowed model with empty or missing cards fails closed.
                [{**nemo_ok, "cards": []}, p2, p3],
                [{k: v for k, v in nemo_ok.items() if k != "cards"}, p2, p3],
                # Expected resident model with empty cards while allowed resident is loaded fails closed.
                [nemo_ok, {**p2, "cards": []}, p3],
                # Unhandled state on allowed resident model.
                [{**nemo_ok, "state": "loading"}, p2, p3],
                # Unlisted resident model.
                [nemo_ok, p2, p3, {"id": "rogue", "state": "resident", "tp": 1, "file": "rogue.rad", "cards": [1], "in_flight": 0, "waiting": 0}],
            )
            for models_list in reject_cases:
                fleet_payload[0] = json.dumps({"models": models_list}).encode()
                status_bad, _ = _req(r.root_url + "/admin/fleet", _WK_TOK)
                self.assertEqual(status_bad, HTTPStatus.SERVICE_UNAVAILABLE)

        # Target overlap between expected_models and allow_resident fails closed.
        fleet_payload[0] = json.dumps({"models": [nemo_ok, p2, p3]}).encode()
        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "p2",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("p2", "p3"),
                allow_resident=("p2",),
            ),
        ) as r_overlap:
            status_overlap, _ = _req(r_overlap.root_url + "/admin/fleet", _WK_TOK)
            self.assertEqual(status_overlap, HTTPStatus.SERVICE_UNAVAILABLE)

    def test_fleet_guard_exposes_scoped_cards_and_load_counters_for_long_context(self) -> None:
        gb = 1024**3
        payload = {
            "models": [
                {
                    "id": "nemochonk-nano-95b-a7b",
                    "state": "resident",
                    "tp": 2,
                    "file": "nemo.rad",
                    "cards": [0, 1],
                    "in_flight": 1,
                    "waiting": 0,
                    "pinned": True,
                    "loads": 3,
                    "unloads": 1,
                    "parks": 0,
                },
                {
                    "id": "bench-tp2",
                    "state": "resident",
                    "tp": 2,
                    "file": "bench.rad",
                    "cards": [2, 3],
                    "in_flight": 0,
                    "waiting": 0,
                    "pinned": False,
                    "loads": 2,
                    "unloads": 1,
                    "parks": 0,
                },
            ],
            "cards": [
                {"card": 0, "free_bytes": 12 * gb, "vram_free_gb": 12.0, "queues": 1, "secret": "drop"},
                {"card": 1, "free_bytes": 14 * gb, "vram_free_gb": 14.0, "queues": 0},
                {"card": 2, "free_bytes": 44 * gb, "vram_free_gb": 44.0, "vram_total_gb": 96.0, "vram_used_gb": 52.0, "queues": 0, "secret": "drop"},
                {"card": 3, "free_bytes": 40 * gb, "queues": True, "vram_free_gb": float("nan")},
            ],
        }
        body = json.dumps(payload, allow_nan=True).replace("NaN", "null").encode()

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"

        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "bench-tp2",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("bench-tp2",),
                allow_resident=("nemochonk-nano-95b-a7b",),
            ),
        ) as r:
            status, raw = _req(r.root_url + "/admin/fleet", _WK_TOK)
            self.assertEqual(status, HTTPStatus.OK)
            doc = json.loads(raw)
            self.assertEqual([c["card"] for c in doc["cards"]], [2, 3])
            self.assertNotIn("secret", doc["cards"][0])
            self.assertNotIn("queues", doc["cards"][1])
            self.assertEqual(doc["models"][0]["loads"], 2)
            self.assertEqual(doc["models"][0]["unloads"], 1)
            self.assertEqual(doc["models"][0]["parks"], 0)

            snap = long_context.get_radiance_fleet_snapshot(r.root_url, _WK_TOK, "bench-tp2")
            self.assertIsNotNone(snap)
            if snap is not None:
                self.assertEqual(snap["min_free_gb"], 40.0)
                self.assertEqual(sorted(snap["card_free_gb"]), ["2", "3"])
                self.assertEqual(snap["busy_other_models"], [])

    def test_long_context_missing_or_invalid_card_vram_fails_closed(self) -> None:
        gb = 1024**3
        target = {
            "id": "bench-tp2",
            "state": "resident",
            "tp": 2,
            "file": "bench.rad",
            "cards": [2, 3],
            "in_flight": 0,
            "waiting": 0,
            "pinned": False,
            "loads": 1,
            "unloads": 0,
            "parks": 0,
        }
        fleet_payload = [b"{}"]

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                body = fleet_payload[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"

        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "bench-tp2",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("bench-tp2",),
            ),
        ) as r:
            bad_card_sets = (
                # Card 3 completely missing.
                [{"card": 2, "free_bytes": 44 * gb}],
                # Card 3 present with null/unusable free reading.
                [{"card": 2, "free_bytes": 44 * gb}, {"card": 3, "vram_free_gb": None, "free_bytes": None}],
                # Card 3 present with boolean or negative free reading.
                [{"card": 2, "free_bytes": 44 * gb}, {"card": 3, "vram_free_gb": True}],
                [{"card": 2, "free_bytes": 44 * gb}, {"card": 3, "vram_free_gb": -1.0}],
            )
            for cards_list in bad_card_sets:
                fleet_payload[0] = json.dumps({"models": [target], "cards": cards_list}).encode()
                snap = long_context.get_radiance_fleet_snapshot(r.root_url, _WK_TOK, "bench-tp2")
                self.assertIsNotNone(snap)
                if snap is not None:
                    self.assertIsNone(snap["min_free_gb"])

    def test_multi_expected_requires_pairwise_disjoint_cards_and_disjoint_siblings(self) -> None:
        gb = 1024**3
        p1 = {"id": "p1", "state": "resident", "tp": 2, "file": "p1.rad", "cards": [0, 1], "in_flight": 1, "waiting": 0}
        p2 = {"id": "p2", "state": "resident", "tp": 2, "file": "p2.rad", "cards": [2, 3], "in_flight": 1, "waiting": 0}
        cards = [
            {"card": 0, "free_bytes": 38 * gb},
            {"card": 1, "free_bytes": 34 * gb},
            {"card": 2, "free_bytes": 46 * gb},
            {"card": 3, "free_bytes": 42 * gb},
        ]
        fleet_payload = [json.dumps({"models": [p1, p2], "cards": cards}).encode()]

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                body = fleet_payload[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"

        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "p1",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("p1", "p2"),
            ),
        ) as r:
            snap_disjoint = long_context.get_radiance_fleet_snapshot(
                r.root_url,
                _WK_TOK,
                "p1",
                allow_disjoint_siblings=True,
            )
            self.assertIsNotNone(snap_disjoint)
            if snap_disjoint is not None:
                self.assertEqual(snap_disjoint["busy_other_models"], [])
                self.assertEqual(snap_disjoint["min_free_gb"], 34.0)

            snap_strict = long_context.get_radiance_fleet_snapshot(
                r.root_url,
                _WK_TOK,
                "p1",
                allow_disjoint_siblings=False,
            )
            self.assertIsNotNone(snap_strict)
            if snap_strict is not None:
                self.assertEqual(snap_strict["busy_other_models"], ["p2"])

            # Overlapping expected cards or missing expected cards fail closed at the relay.
            for bad_models in (
                [p1, {**p2, "cards": [1, 2]}],
                [p1, {**p2, "cards": []}],
                [{**p1, "cards": []}, p2],
            ):
                fleet_payload[0] = json.dumps({"models": bad_models, "cards": cards}).encode()
                status_bad, _ = _req(r.root_url + "/admin/fleet", _WK_TOK)
                self.assertEqual(status_bad, HTTPStatus.SERVICE_UNAVAILABLE)

        # Direct long_context fail-closed checks on overlapping or empty sibling cards.
        fleet_payload[0] = json.dumps({"models": [p1, {**p2, "cards": [1, 2]}], "cards": cards}).encode()
        snap_overlap = long_context.get_radiance_fleet_snapshot(
            up_url,
            _UP_TOK,
            "p1",
            allow_disjoint_siblings=True,
        )
        self.assertIsNotNone(snap_overlap)
        if snap_overlap is not None:
            self.assertEqual(snap_overlap["busy_other_models"], ["p2"])

        fleet_payload[0] = json.dumps({"models": [p1, {**p2, "cards": []}], "cards": cards}).encode()
        snap_empty = long_context.get_radiance_fleet_snapshot(
            up_url,
            _UP_TOK,
            "p1",
            allow_disjoint_siblings=True,
        )
        self.assertIsNotNone(snap_empty)
        if snap_empty is not None:
            self.assertEqual(snap_empty["busy_other_models"], ["p2"])

    def test_strict_card_ids_tp_placement_and_expected_cards_fail_closed(self) -> None:
        gb = 1024**3
        p1 = {"id": "p1", "state": "resident", "tp": 2, "file": "p1.rad", "cards": [0, 1], "in_flight": 1, "waiting": 0}
        p2 = {"id": "p2", "state": "resident", "tp": 2, "file": "p2.rad", "cards": [2, 3], "in_flight": 1, "waiting": 0}
        cards = [{"card": i, "free_bytes": 40 * gb} for i in range(4)]
        fleet_payload = [b"{}"]

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                body = fleet_payload[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"

        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "p1",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("p1", "p2"),
                expected_cards=(("p1", (0, 1)), ("p2", (2, 3))),
            ),
        ) as r:
            fleet_payload[0] = json.dumps({"models": [p1, p2], "cards": cards}).encode()
            status_ok, _ = _req(r.root_url + "/admin/fleet", _WK_TOK)
            self.assertEqual(status_ok, HTTPStatus.OK)

            bad_cases = (
                # None in cards must never coerce to card 0.
                [{**p1, "cards": [None, 1]}, p2],
                # Partial TP placement (TP2 with only 1 card).
                [{**p1, "cards": [1]}, p2],
                # Duplicate card IDs.
                [{**p1, "cards": [1, 1]}, p2],
                # Mismatched expected_cards (disjoint from p2 on [1, 3] vs [0, 2], still != manifest [0, 1]).
                [{**p1, "cards": [0, 2]}, {**p2, "cards": [1, 3]}],
            )
            for bad_models in bad_cases:
                fleet_payload[0] = json.dumps({"models": bad_models, "cards": cards}).encode()
                status_bad, _ = _req(r.root_url + "/admin/fleet", _WK_TOK)
                self.assertEqual(status_bad, HTTPStatus.SERVICE_UNAVAILABLE)

        # Direct long_context checks: invalid/partial/duplicate cards fail closed.
        for bad_own in ([None, 1], [1], [1, 1]):
            fleet_payload[0] = json.dumps({"models": [{**p1, "cards": bad_own}, p2], "cards": cards}).encode()
            snap = long_context.get_radiance_fleet_snapshot(
                up_url, _UP_TOK, "p1", allow_disjoint_siblings=True,
            )
            self.assertIsNotNone(snap)
            if snap is not None:
                self.assertIsNone(snap["min_free_gb"])
                self.assertEqual(snap["busy_other_models"], ["p2"])

    def test_ambiguous_or_null_card_id_telemetry_fails_closed(self) -> None:
        gb = 1024**3
        target = {
            "id": "bench-tp2",
            "state": "resident",
            "tp": 2,
            "file": "bench.rad",
            "cards": [0, 1],
            "in_flight": 0,
            "waiting": 0,
            "pinned": False,
            "loads": 1,
            "unloads": 0,
            "parks": 0,
        }
        fleet_payload = [b"{}"]

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                body = fleet_payload[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"

        ambiguous_card_sets: tuple[list[object], ...] = (
            # Null-ID row in array position 0 of missing assigned card 0 must NEVER fabricate card 0.
            [{"card": None, "free_bytes": 40 * gb}, {"card": 1, "free_bytes": 40 * gb}],
            # Duplicate card IDs in telemetry.
            [
                {"card": 0, "free_bytes": 40 * gb},
                {"card": 0, "free_bytes": 5 * gb},
                {"card": 1, "free_bytes": 40 * gb},
            ],
            # Extra null-ID row alongside [0, 1].
            [
                {"card": 0, "free_bytes": 40 * gb},
                {"card": 1, "free_bytes": 40 * gb},
                {"card": None, "free_bytes": 1 * gb},
            ],
            # Non-dict item in telemetry list.
            [{"card": 0, "free_bytes": 40 * gb}, {"card": 1, "free_bytes": 40 * gb}, "bad"],
        )

        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "bench-tp2",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("bench-tp2",),
            ),
        ) as r:
            for cards_list in ambiguous_card_sets:
                fleet_payload[0] = json.dumps({"models": [target], "cards": cards_list}).encode()
                snap_relay = long_context.get_radiance_fleet_snapshot(r.root_url, _WK_TOK, "bench-tp2")
                self.assertIsNotNone(snap_relay)
                if snap_relay is not None:
                    self.assertIsNone(snap_relay["min_free_gb"])
                snap_direct = long_context.get_radiance_fleet_snapshot(up_url, _UP_TOK, "bench-tp2")
                self.assertIsNotNone(snap_direct)
                if snap_direct is not None:
                    self.assertIsNone(snap_direct["min_free_gb"])

    def test_duplicate_or_malformed_fleet_model_ids_fail_closed(self) -> None:
        gb = 1024**3
        target = {
            "id": "bench-tp2",
            "state": "resident",
            "tp": 2,
            "file": "bench.rad",
            "cards": [0, 1],
            "in_flight": 0,
            "waiting": 0,
            "pinned": False,
            "loads": 1,
            "unloads": 0,
            "parks": 0,
        }
        cards = [{"card": 0, "free_bytes": 40 * gb}, {"card": 1, "free_bytes": 40 * gb}]
        fleet_payload = [b"{}"]

        class _FleetUp(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def do_GET(self) -> None:
                body = fleet_payload[0]
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _FleetUp)
        (t := threading.Thread(target=srv.serve_forever, daemon=True)).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        up_url = f"http://127.0.0.1:{srv.server_address[1]}/v1"

        bad_fleet_docs: tuple[dict[str, object], ...] = (
            # Duplicate model IDs (first busy/overlapping, second clean).
            {"models": [{**target, "in_flight": 2}, target], "cards": cards},
            # Non-dict model row.
            {"models": [target, "bad-row"], "cards": cards},
            # Missing / empty id.
            {"models": [target, {"state": "cold"}], "cards": cards},
            # Dict with non-dict value.
            {"models": {"bench-tp2": target, "rogue": "not-a-dict"}, "cards": cards},
            # Explicit null models field.
            {"models": None, "cards": cards},
            # Missing models field entirely.
            {"cards": cards},
        )

        raw_dup_json_payloads: tuple[bytes, ...] = (
            (
                b'{"models":{'
                b'"nemo":{"state":"resident","tp":2,"file":"nemo.rad","cards":[0,1],"in_flight":1,"waiting":0,"pinned":true},'
                b'"nemo":{"state":"resident","tp":2,"file":"nemo.rad","cards":[0,3],"in_flight":0,"waiting":0,"pinned":true},'
                b'"bench-tp2":{"state":"resident","tp":2,"file":"bench.rad","cards":[1,2],"in_flight":0,"waiting":0,"pinned":false}'
                b'},"cards":[{"card":0,"free_bytes":42949672960},{"card":1,"free_bytes":42949672960},{"card":2,"free_bytes":42949672960}]}'
            ),
            (
                b'{"models":{"bench-tp2":{"state":"resident","tp":2,"file":"bench.rad","cards":[0,1],"in_flight":1,"waiting":0,"pinned":false}},'
                b'"models":{"bench-tp2":{"state":"resident","tp":2,"file":"bench.rad","cards":[0,1],"in_flight":0,"waiting":0,"pinned":false}},'
                b'"cards":[{"card":0,"free_bytes":42949672960},{"card":1,"free_bytes":42949672960}]}'
            ),
        )

        with relay.ScopedRelay(
            relay.RelayConfig(
                up_url,
                _UP_TOK,
                "bench-tp2",
                _WK_TOK,
                expose_fleet_guard=True,
                expected_models=("bench-tp2",),
            ),
        ) as r:
            for bad_doc in bad_fleet_docs:
                fleet_payload[0] = json.dumps(bad_doc).encode()
                status_bad, _ = _req(r.root_url + "/admin/fleet", _WK_TOK)
                self.assertEqual(status_bad, HTTPStatus.SERVICE_UNAVAILABLE)
                self.assertIsNone(
                    long_context.get_radiance_fleet_snapshot(up_url, _UP_TOK, "bench-tp2"),
                )
            for raw_dup in raw_dup_json_payloads:
                fleet_payload[0] = raw_dup
                status_dup, _ = _req(r.root_url + "/admin/fleet", _WK_TOK)
                self.assertEqual(status_dup, HTTPStatus.SERVICE_UNAVAILABLE)
                self.assertIsNone(
                    long_context.get_radiance_fleet_snapshot(up_url, _UP_TOK, "bench-tp2"),
                )
