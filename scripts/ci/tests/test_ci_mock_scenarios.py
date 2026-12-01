"""Tests for the TS-33 error scenarios of scripts/ci/mock/opami_mock.py. Stdlib only."""

import importlib.util
import json
import socket
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MOCK_PATH = ROOT / "scripts" / "ci" / "mock" / "opami_mock.py"


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load("opami_mock", MOCK_PATH)

# scenario -> (status, code, message, retry_after), typed in from api/src/error.rs.
EXPECTED: dict[str, tuple[int, str, str, str | None]] = {
    "unauthorized": (401, "unauthorized", "Missing or invalid credentials.", None),
    "rate_limited": (
        429,
        "rate_limited",
        "Too many requests. Slow down and retry shortly.",
        "1",
    ),
    "text_too_long": (
        413,
        "text_too_long",
        "The text is over the character limit (counted in Unicode code points).",
        None,
    ),
    "unknown_category": (
        400,
        "unknown_category",
        'An "exclude" entry is not a category, sub-category or type of this model. '
        'Entry: "organisation".',
        None,
    ),
    "insufficient_credit": (
        402,
        "insufficient_credit",
        "The available credit cannot cover this request. Add credit and retry.",
        None,
    ),
    "idempotency_key_reused": (
        409,
        "idempotency_key_reused",
        "This Idempotency-Key was already used in the last 24 hours. "
        "Use a new key for a new request.",
        None,
    ),
    "model_busy": (
        429,
        "model_busy",
        "The model is busy. Nothing was charged. Retry after the time in Retry-After.",
        "1",
    ),
}

VALID = {"model": "m", "text": "Hello Ana", "exclude": ["organisation"]}


class ScenarioTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = mock_mod.make_server(0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.n = 0

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def post(
        self,
        path: str,
        data: bytes,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any, Any]:
        req = urllib.request.Request(self.base + path, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            resp = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            resp = e
        with resp:
            return resp.status, resp.headers, json.loads(resp.read().decode("utf-8"))

    def detect(
        self, body: Any = None, key: str | None = "auto", raw: bytes | None = None
    ) -> tuple[int, Any, Any]:
        headers: dict[str, str] = {}
        if key == "auto":
            self.n += 1
            key = f"key-{self.n}"
        if key is not None:
            headers["Idempotency-Key"] = key
        data = raw if raw is not None else json.dumps(VALID if body is None else body).encode()
        return self.post("/v1/detect", data, headers)

    def scenario(self, **body: Any) -> tuple[int, Any, Any]:
        return self.post("/_scenario", json.dumps(body).encode())

    def requests_log(self) -> list[Any]:
        with urllib.request.urlopen(self.base + "/_requests") as r:
            return json.loads(r.read().decode("utf-8"))  # type: ignore[no-any-return]

    # 1
    def test_coverage(self) -> None:
        self.assertEqual(
            set(mock_mod.SCENARIOS), set(EXPECTED) | {"dropped_connection"}
        )

    # 2
    def test_each_scenario_once(self) -> None:
        for name, (status, code, message, retry) in EXPECTED.items():
            with self.subTest(name):
                self.assertEqual(self.scenario(scenario=name, count=1)[0], 200)
                st, headers, body = self.detect()
                self.assertEqual(st, status)
                self.assertEqual(set(body), {"error", "request_id"})
                self.assertEqual(set(body["error"]), {"code", "message"})
                self.assertEqual(body["error"]["code"], code)
                self.assertEqual(body["error"]["message"], message)
                self.assertTrue(body["request_id"].startswith("req_mock_"))
                self.assertEqual(headers["x-request-id"], body["request_id"])
                self.assertEqual(headers.get("Retry-After"), retry)
                self.assertEqual(self.detect()[0], 200)

    # 3
    def test_429_count(self) -> None:
        for name in ("rate_limited", "model_busy"):
            for count, expected in ((None, 3), (1, 1), (5, 5)):
                with self.subTest(name=name, count=count):
                    if count is None:
                        self.scenario(scenario=name)
                    else:
                        self.scenario(scenario=name, count=count)
                    codes = [self.detect()[0] for _ in range(expected + 2)]
                    self.assertEqual(codes, [429] * expected + [200, 200])

    # 4
    def test_reset(self) -> None:
        self.scenario(scenario="rate_limited")
        self.assertEqual([self.detect()[0] for _ in range(2)], [429, 429])
        self.scenario(scenario="rate_limited")
        self.assertEqual([self.detect()[0] for _ in range(4)], [429, 429, 429, 200])

    # 5
    def test_no_scenario(self) -> None:
        st, headers, body = self.detect()
        self.assertEqual(st, 200)
        self.assertEqual(set(body), {"request_id", "model", "detections", "usage"})
        self.assertEqual(headers["x-request-id"], body["request_id"])
        self.scenario(scenario="rate_limited")
        self.scenario(scenario=None)
        self.assertEqual(self.detect()[0], 200)

    # 6
    def test_stages(self) -> None:
        for name in ("rate_limited", "unauthorized"):
            with self.subTest(name):
                self.scenario(scenario=name, count=1)
                self.assertEqual(self.detect(raw=b"not json")[0], EXPECTED[name][0])
                self.assertEqual(self.detect()[0], 200)
        for name in ("model_busy", "insufficient_credit", "text_too_long"):
            with self.subTest(name):
                self.scenario(scenario=name, count=1)
                st, _, body = self.detect(raw=b"not json")
                self.assertEqual(st, 400)
                self.assertEqual(body["error"]["code"], "invalid_request")
                self.assertEqual(self.detect()[0], EXPECTED[name][0])

    # 7
    def test_cannot_get_error(self) -> None:
        self.scenario(scenario="idempotency_key_reused", count=1)
        self.assertEqual(self.detect(key=None)[0], 200)
        self.assertEqual(self.detect()[0], 409)
        self.scenario(scenario="unknown_category", count=1)
        self.assertEqual(self.detect({"model": "m", "text": "x"})[0], 200)
        self.assertEqual(self.detect({"model": "m", "text": "x", "exclude": []})[0], 200)
        self.assertEqual(self.detect({"model": "m", "text": "x", "exclude": [1]})[0], 200)
        st, _, body = self.detect({"model": "m", "text": "x", "exclude": ['Zoë"x']})
        self.assertEqual(st, 400)
        self.assertTrue(
            body["error"]["message"].endswith('Entry: "Zo\\u{eb}\\"x".'),
            body["error"]["message"],
        )
        self.scenario(scenario="unknown_category", count=1)
        _, _, body = self.detect({"model": "m", "text": "x", "exclude": ["a" * 70]})
        self.assertTrue(body["error"]["message"].endswith(f'Entry: "{"a" * 64}".'))

    # 8
    def test_drop(self) -> None:
        self.scenario(scenario="dropped_connection", count=1)
        payload = json.dumps(VALID).encode()
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
            s.sendall(
                b"POST /v1/detect HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(payload)}\r\n\r\n".encode()
                + payload
            )
            try:
                data = s.recv(4096)
            except ConnectionResetError:
                data = b""
        self.assertEqual(data, b"")
        log = self.requests_log()
        self.assertEqual(
            log, [{"method": "POST", "path": "/v1/detect", "body": VALID}]
        )
        self.assertEqual(self.detect()[0], 200)

    # 9
    def test_scope(self) -> None:
        self.scenario(scenario="rate_limited", count=3)
        st, _, _ = self.post(
            "/v1/chat/completions",
            json.dumps({"model": "m", "messages": [{"role": "user", "content": "hi"}]}).encode(),
        )
        self.assertEqual(st, 200)
        self.assertEqual([self.detect()[0] for _ in range(4)], [429, 429, 429, 200])
        self.assertNotIn("/_scenario", [r["path"] for r in self.requests_log()])

    # 10
    def test_control_route_errors(self) -> None:
        self.scenario(scenario="rate_limited", count=2)
        bad: list[bytes] = [
            b'{"scenario": "nope"}',
            b'{"scenario": "rate_limited", "count": 0}',
            b'{"scenario": "rate_limited", "count": "3"}',
            b'{"scenario": "rate_limited", "count": true}',
            b"not json",
            b"{}",
        ]
        for data in bad:
            with self.subTest(data=data):
                st, _, body = self.post("/_scenario", data)
                self.assertEqual(st, 400)
                self.assertEqual(body["error"]["code"], "invalid_request")
        self.assertEqual([self.detect()[0] for _ in range(3)], [429, 429, 200])

    # 11
    def test_startup(self) -> None:
        server = mock_mod.make_server(0, scenario="model_busy", count=2)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            codes = []
            for _ in range(3):
                req = urllib.request.Request(
                    base + "/v1/detect", data=json.dumps(VALID).encode(), method="POST"
                )
                try:
                    with urllib.request.urlopen(req) as r:
                        codes.append(r.status)
                except urllib.error.HTTPError as e:
                    codes.append(e.code)
            self.assertEqual(codes, [429, 429, 200])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_startup_bad_scenario_flag(self) -> None:
        r = subprocess.run(
            [sys.executable, str(MOCK_PATH), "--scenario", "nope"],
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
