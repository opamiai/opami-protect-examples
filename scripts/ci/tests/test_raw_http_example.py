"""Contract test for python/raw_http.py (R-13, TS-13). Stdlib only, no network."""

import ast
import contextlib
import io
import os
import re
import runpy
import sys
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "python" / "raw_http.py"
URL = "https://api-protect.opami.ai/v1/detect"

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
PLACEHOLDER_TEXT = (
    "👋 [PERSON_1] from [ORGANIZATION_1] says her tax number [TAX_ID_1] is "
    "wrong on invoice 2041. She wrote from [EMAIL_1] and wants [PERSON_2] to "
    "call her. [PERSON_1] also asked [PERSON_3] to join."
)
ORIGINALS = {
    "[PERSON_1]": "Ana Silva",
    "[ORGANIZATION_1]": "Lusomar",
    "[TAX_ID_1]": "123 456 789",
    "[EMAIL_1]": "ana.silva@lusomar.example",
    "[PERSON_2]": "Bruno Costa",
    "[PERSON_3]": "Marta Reis",
}
SHARED_LINES = [
    "import os",
    "import requests",
    'URL = "https://api-protect.opami.ai/v1/detect"',
    "HEADERS = {\"Authorization\": f\"Bearer {os.environ['OPAMI_API_KEY']}\"}",
    'body = {"model": "protect-v1", "text": ticket, "output": "placeholders"}',
    "reply = requests.post(URL, headers=HEADERS, json=body, timeout=65)",
    "reply.raise_for_status()",
    "result = reply.json()",
    'safe_text = result["placeholder_text"]',
    'real = {p["placeholder"]: p["text"] for p in result["placeholders"]}',
    "def call_model(prompt):",
    "def restore(answer, real):",
    "for badge, original in real.items():",
    "answer = answer.replace(badge, original)",
    "return answer",
    'answer = call_model("Draft a short reply to this ticket:\\n" + safe_text)',
]
MARKERS = [
    "# 1. Send text",
    "# 2. Get badges back",
    "# 3. Call your model",
    "# 4. Put real details back",
]


class FakeHTTPError(Exception):
    pass


class FakeResponse:
    def __init__(self, status: int, events: list[str]) -> None:
        self.status_code = status
        self.events = events

    def raise_for_status(self) -> None:
        self.events.append("raise_for_status")
        if self.status_code >= 400:
            raise FakeHTTPError(str(self.status_code))

    def json(self) -> dict[str, Any]:
        self.events.append("json")
        return {
            "model": "protect-v1",
            "request_id": "req_example",
            "placeholder_text": PLACEHOLDER_TEXT,
            "placeholders": [
                {"placeholder": k, "entity_id": i, "type": "X", "text": v}
                for i, (k, v) in enumerate(ORIGINALS.items())
            ],
            "detections": [],
            "usage": {},
        }


def make_fake(status: int = 200) -> tuple[types.ModuleType, list[Any], list[str]]:
    calls: list[Any] = []
    events: list[str] = []

    def post(*args: Any, **kwargs: Any) -> FakeResponse:
        calls.append((args, kwargs))
        return FakeResponse(status, events)

    fake = types.ModuleType("requests")
    setattr(fake, "post", post)
    setattr(fake, "HTTPError", FakeHTTPError)
    return fake, calls, events


def run_script(
    status: int = 200, key: str | None = "dummy"
) -> tuple[dict[str, Any], str, list[Any], list[str]]:
    fake, calls, events = make_fake(status)
    env = {k: v for k, v in os.environ.items() if k != "OPAMI_API_KEY"}
    if key is not None:
        env["OPAMI_API_KEY"] = key
    out = io.StringIO()
    with mock.patch.dict(sys.modules, {"requests": fake}):
        with mock.patch.dict(os.environ, env, clear=True):
            with contextlib.redirect_stdout(out):
                g = runpy.run_path(str(SCRIPT), run_name="__main__")
    return g, out.getvalue(), calls, events


def run_expect_error(
    exc: type[BaseException], status: int = 200, key: str | None = "dummy"
) -> tuple[BaseException, str, list[Any]]:
    fake, calls, _ = make_fake(status)
    env = {k: v for k, v in os.environ.items() if k != "OPAMI_API_KEY"}
    if key is not None:
        env["OPAMI_API_KEY"] = key
    out = io.StringIO()
    with mock.patch.dict(sys.modules, {"requests": fake}):
        with mock.patch.dict(os.environ, env, clear=True):
            with contextlib.redirect_stdout(out):
                try:
                    runpy.run_path(str(SCRIPT), run_name="__main__")
                except exc as e:
                    return e, out.getvalue(), calls
    raise AssertionError("no exception raised")


class RequestTest(unittest.TestCase):
    def test_request_args(self) -> None:
        _, _, calls, events = run_script()
        self.assertEqual(len(calls), 1)
        args, kwargs = calls[0]
        self.assertEqual(args, (URL,))
        self.assertEqual(sorted(kwargs), ["headers", "json", "timeout"])
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer dummy"})
        self.assertEqual(
            kwargs["json"],
            {"model": "protect-v1", "text": TICKET, "output": "placeholders"},
        )
        self.assertEqual(kwargs["timeout"], 65)
        self.assertEqual(events.count("raise_for_status"), 1)
        self.assertLess(events.index("raise_for_status"), events.index("json"))


class OutputTest(unittest.TestCase):
    def test_stdout(self) -> None:
        g, out, _, _ = run_script()
        self.assertIn("Sent to the model: " + PLACEHOLDER_TEXT, out)
        sentence = g["call_model"]("x\n")
        restored = PLACEHOLDER_TEXT
        for badge, original in ORIGINALS.items():
            restored = restored.replace(badge, original)
        # The second "Ana" is the first mention [PERSON_1] again: Ana Silva.
        expected = sentence + restored
        lines = [ln for ln in out.splitlines() if ln.startswith("Answer: ")]
        self.assertEqual(len(lines), 1)
        answer_part = out[out.index("Answer: ") :]
        self.assertEqual(answer_part.rstrip("\n"), "Answer: " + expected)
        self.assertIsNone(re.search(r"\[[^\W\d]+_[1-9]\d*\]", answer_part))
        self.assertIn("\n👋 ", answer_part)
        for original in ORIGINALS.values():
            self.assertIn(original, answer_part)

    def test_only_badged_text_reaches_model(self) -> None:
        g, _, _, _ = run_script()
        for original in ORIGINALS.values():
            self.assertNotIn(original, g["answer"])
        self.assertIn("[PERSON_1]", g["call_model"]("x\n[PERSON_1] hi"))
        sentence = g["call_model"]("x\n")
        instruction = "Draft a short reply to this ticket:"
        for original in list(ORIGINALS.values()) + ["Ana"]:
            self.assertNotIn(original, sentence)
            self.assertNotIn(original, instruction)


class ErrorTest(unittest.TestCase):
    def test_http_error(self) -> None:
        _, out, calls = run_expect_error(FakeHTTPError, status=401)
        self.assertEqual(out, "")
        self.assertEqual(len(calls), 1)

    def test_missing_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                e, out, calls = run_expect_error(SystemExit, key=key)
                self.assertIsInstance(e, SystemExit)
                self.assertEqual(getattr(e, "code", None), "Set OPAMI_API_KEY first")
                self.assertEqual(calls, [])
                self.assertEqual(out, "")


class SourceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.source = SCRIPT.read_text(encoding="utf-8")
        self.lines = self.source.splitlines()

    def test_shared_lines(self) -> None:
        stripped = {ln.strip() for ln in self.lines}
        for line in SHARED_LINES:
            self.assertIn(line, stripped)

    def test_ticket(self) -> None:
        g, _, _, _ = run_script()
        self.assertEqual(g["ticket"], TICKET)

    def test_size_and_warning(self) -> None:
        self.assertLess(len(self.lines), 60)
        self.assertIn("pseudonymisation", "\n".join(self.lines[:5]))

    def test_imports(self) -> None:
        names = []
        for node in ast.walk(ast.parse(self.source)):
            if isinstance(node, ast.Import):
                names += [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names.append((node.module or "").split(".")[0])
        for name in names:
            self.assertTrue(name in sys.stdlib_module_names or name == "requests", name)
        self.assertNotIn("opami_protect", names)
        self.assertIn("requests", names)

    def test_import_after_guard(self) -> None:
        guard = self.lines.index('if not os.environ.get("OPAMI_API_KEY"):')
        self.assertEqual(self.lines[guard + 1], '    sys.exit("Set OPAMI_API_KEY first")')
        self.assertGreater(self.lines.index("import requests"), guard + 1)

    def test_markers_in_order(self) -> None:
        positions = []
        for marker in MARKERS:
            hits = [i for i, ln in enumerate(self.lines) if ln.startswith(marker)]
            self.assertEqual(len(hits), 1, marker)
            positions.append(hits[0])
        self.assertEqual(positions, sorted(positions))

    def test_forbidden(self) -> None:
        for bad in ("Content-Type", "Session", "api_key", "apiKey", "noqa"):
            self.assertNotIn(bad, self.source)


if __name__ == "__main__":
    unittest.main()
