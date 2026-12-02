"""Tests for scripts/ci/mock/opami_mock.py (TS-27 part 1). Stdlib only."""

import importlib.util
import json
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load("opami_mock", ROOT / "scripts" / "ci" / "mock" / "opami_mock.py")
sys.path.insert(0, str(HERE))
import exclude_fakes  # noqa: E402

raw = _load("raw_http_contract", HERE / "test_raw_http_example.py")


REPLACED_TEXT = (
    "👋 Joana Pires from Marisol says her tax number 987 654 321 is wrong on "
    "invoice 2041. She wrote from joana.pires@marisol.example and wants "
    "Rui Lopes to call her. Joana also asked Inês Moura to join."
)


class MockTest(unittest.TestCase):
    def setUp(self) -> None:
        self.server = mock_mod.make_server(0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def call(
        self, method: str, path: str, data: bytes | None = None
    ) -> tuple[int, Any, Any]:
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if data is not None:
            req.add_header("Authorization", "Bearer secret")
            req.add_header("Content-Type", "application/json")
        try:
            resp = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            resp = e
        with resp:
            return resp.status if hasattr(resp, "status") else resp.code, resp.headers, json.loads(
                resp.read().decode("utf-8")
            )

    def detect(self, **body: Any) -> tuple[int, Any, Any]:
        return self.call("POST", "/v1/detect", json.dumps(body).encode())

    def test_ticket_placeholders(self) -> None:
        status, headers, out = self.detect(
            model="protect-v1", text=raw.TICKET, output="placeholders"
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(out["placeholder_text"], raw.PLACEHOLDER_TEXT)
        self.assertEqual(
            {p["placeholder"]: p["text"] for p in out["placeholders"]}, raw.ORIGINALS
        )
        anas = [d for d in out["detections"] if d["text"] in ("Ana Silva", "Ana")]
        self.assertEqual(len(anas), 2)
        self.assertEqual(anas[0]["entity_id"], anas[1]["entity_id"])
        self.assertEqual(out["model"], "protect-v1")
        self.assertTrue(out["request_id"].startswith("req_mock_"))

    def test_ticket_detection_types(self) -> None:
        _, _, out = self.detect(model="protect-v1", text=raw.TICKET)
        types = {d["text"]: d["type"] for d in out["detections"]}
        expected = {
            "Ana Silva": "person.name.full",
            "Ana": "person.name.first",
            "Lusomar": "organization",
            "123 456 789": "id.tax",
            "ana.silva@lusomar.example": "contact.email",
        }
        for text, kind in expected.items():
            self.assertEqual(types.get(text), kind, text)

    def test_bad_content_length(self) -> None:
        import socket

        host, port = self.server.server_address[:2]
        with socket.create_connection((host, port)) as s:
            s.sendall(b"POST /v1/detect HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n")
            self.assertIn(b" 400 ", s.recv(4096).split(b"\r\n")[0])

    def test_offsets_are_code_points(self) -> None:
        _, _, out = self.detect(model="m", text=raw.TICKET)
        first = out["detections"][0]
        self.assertEqual((first["start"], first["end"]), (2, 11))
        for d in out["detections"]:
            self.assertEqual(raw.TICKET[d["start"] : d["end"]], d["text"])
        self.assertEqual(out["usage"]["characters"], len(raw.TICKET))
        self.assertEqual(out["usage"]["cost_usd"], f"{len(raw.TICKET) * 0.000001:.8f}")
        self.assertEqual(out["usage"]["cost_eur"], out["usage"]["cost_usd"])

    def test_no_output_no_placeholder_text(self) -> None:
        _, _, out = self.detect(model="m", text=raw.TICKET)
        self.assertNotIn("placeholder_text", out)
        self.assertNotIn("placeholders", out)

    def test_curl_text(self) -> None:
        text = "Write to Zoë Müller at zoe@example.com."
        _, _, out = self.detect(model="protect-v1", text=text)
        spans = [(d["text"], d["start"], d["end"]) for d in out["detections"]]
        self.assertEqual(
            spans, [("Zoë Müller", 9, 19), ("zoe@example.com", 23, 38)]
        )

    def test_400_cases(self) -> None:
        cases = [
            self.detect(model="m"),
            self.detect(text="hi"),
            self.detect(model="m", text=3),
            self.detect(model="m", text="hi", output="bogus"),
            self.call("POST", "/v1/detect", b"not json"),
        ]
        for status, _, out in cases:
            self.assertEqual(status, 400)
            self.assertEqual(out["error"]["code"], "invalid_request")
            self.assertIn("message", out["error"])
            self.assertIn("request_id", out)

    def test_replace_ticket(self) -> None:
        status, _, out = self.detect(model="m", text=raw.TICKET, output="replace")
        self.assertEqual(status, 200)
        self.assertEqual(out["replaced_text"], REPLACED_TEXT)
        for r in out["replacements"]:
            original = raw.TICKET[r["start"] : r["end"]]
            self.assertIn(original, mock_mod.ENTITIES)
            self.assertEqual(r["value"], mock_mod.FAKES[original])
        self.assertNotIn("placeholder_text", out)
        self.assertNotIn("placeholders", out)
        self.assertIn("detections", out)

    def test_replace_round_trip(self) -> None:
        _, _, out = self.detect(model="m", text=raw.TICKET, output="replace")
        seen: dict[str, set[str]] = {}
        for r in out["replacements"]:
            seen.setdefault(r["value"], set()).add(raw.TICKET[r["start"] : r["end"]])
        back = {f: o.pop() for f, o in seen.items() if len(o) == 1}
        pattern = "|".join(re.escape(f) for f in sorted(back, key=len, reverse=True))
        restored = re.sub(pattern, lambda m: back[m.group(0)], out["replaced_text"])
        self.assertEqual(restored, raw.TICKET)
        self.assertIsNone(mock_mod.PLACEHOLDER_RE.search(restored))

    def test_fakes_table(self) -> None:
        fakes = mock_mod.FAKES
        self.assertEqual(set(fakes), set(mock_mod.ENTITIES))
        self.assertEqual(len(set(fakes.values())), len(fakes))
        for v in fakes.values():
            self.assertNotIn(v, mock_mod.ENTITIES)
            self.assertIsNone(mock_mod.PLACEHOLDER_RE.search(v))

    def test_exclude_organization_placeholders(self) -> None:
        _, _, out = self.detect(
            model="m", text=raw.TICKET, output="placeholders", exclude=["organization"]
        )
        self.assertEqual(out["placeholder_text"], exclude_fakes.PLACEHOLDER_TEXT)
        self.assertNotIn("ORGANIZATION", json.dumps(out["placeholders"]))
        self.assertNotIn("organization", [d["type"] for d in out["detections"]])
        self.assertEqual(out["usage"]["characters"], len(raw.TICKET))

    def test_exclude_prefix_is_whole_segment(self) -> None:
        def texts(exclude: Any) -> list[str]:
            _, _, out = self.detect(model="m", text=raw.TICKET, exclude=exclude)
            return [d["text"] for d in out["detections"]]

        self.assertEqual(
            texts(["person.name"]),
            ["Lusomar", "123 456 789", "ana.silva@lusomar.example"],
        )
        _, _, out = self.detect(
            model="m", text=raw.TICKET, output="placeholders", exclude=["person.name"]
        )
        self.assertEqual(
            [p["placeholder"] for p in out["placeholders"]],
            ["[ORGANIZATION_1]", "[TAX_ID_1]", "[EMAIL_1]"],
        )
        all_texts = texts(None)
        first = texts(["person.name.first"])
        self.assertEqual(len(first), len(all_texts) - 1)
        self.assertEqual(first.count("Ana"), 0)
        self.assertEqual(first.count("Ana Silva"), 1)
        self.assertEqual(texts(["person.na"]), all_texts)

    def test_exclude_ignored_entries(self) -> None:
        _, _, base = self.detect(model="m", text=raw.TICKET)
        for value in ("organization", [1], ["nope"]):
            status, _, out = self.detect(model="m", text=raw.TICKET, exclude=value)
            self.assertEqual(status, 200, value)
            self.assertEqual(out["detections"], base["detections"], value)

    def test_exclude_with_replace(self) -> None:
        _, _, out = self.detect(
            model="m", text=raw.TICKET, output="replace", exclude=["organization"]
        )
        self.assertIn("Lusomar", out["replaced_text"])
        self.assertNotIn("organization", [r["type"] for r in out["replacements"]])

    def test_404(self) -> None:
        status, _, out = self.call("GET", "/nope")
        self.assertEqual(status, 404)
        self.assertEqual(out["error"]["code"], "not_found")
        self.assertIn("message", out["error"])
        self.assertIn("request_id", out)

    def test_health(self) -> None:
        self.assertEqual(self.call("GET", "/health")[::2], (200, {"ok": True}))

    def test_requests_log(self) -> None:
        self.call("GET", "/health")
        self.detect(model="m", text="Ana")
        self.call("POST", "/v1/detect", b"not json")
        self.call("GET", "/nope")
        _, _, log = self.call("GET", "/_requests")
        self.assertEqual(
            log,
            [
                {"method": "POST", "path": "/v1/detect", "body": {"model": "m", "text": "Ana"}},
                {"method": "POST", "path": "/v1/detect", "body": "not json"},
                {"method": "GET", "path": "/nope", "body": ""},
            ],
        )
        self.assertNotIn("secret", json.dumps(log))

    def test_bound_address(self) -> None:
        self.assertEqual(self.server.server_address[0], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
