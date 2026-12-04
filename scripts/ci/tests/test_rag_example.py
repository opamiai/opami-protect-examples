"""Contract test for python/rag.py (TS-66 section 1, T-118).

Runs the real example in process against a fake `opami_protect`. The fake
badges whatever text it is given, so the test checks what the example sends
and prints. Stdlib only, no network, no SDK install.
"""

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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import exclude_fakes as fx  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "python" / "rag.py"
KEY_MESSAGE = "Set OPAMI_API_KEY first"
TOKEN_RE = r"\[[A-Z][A-Z0-9_]*_[1-9]\d*\]"

# Longest values first, so "Ana Silva" is badged before the lone "Ana".
MAP = [
    ("ana.silva@lusomar.example", "[EMAIL_1]"),
    ("rui.matos@portocal.example", "[EMAIL_2]"),
    ("ines.duarte@mail.example", "[EMAIL_3]"),
    ("123 456 789", "[TAX_ID_1]"),
    ("Ana Silva", "[PERSON_1]"),
    ("Bruno Costa", "[PERSON_2]"),
    ("Marta Reis", "[PERSON_3]"),
    ("Rui Matos", "[PERSON_4]"),
    ("Inês Duarte", "[PERSON_5]"),
    ("Ana", "[PERSON_1]"),
]
BACK = {
    "[EMAIL_1]": "ana.silva@lusomar.example",
    "[EMAIL_2]": "rui.matos@portocal.example",
    "[EMAIL_3]": "ines.duarte@mail.example",
    "[TAX_ID_1]": "123 456 789",
    "[PERSON_1]": "Ana Silva",
    "[PERSON_2]": "Bruno Costa",
    "[PERSON_3]": "Marta Reis",
    "[PERSON_4]": "Rui Matos",
    "[PERSON_5]": "Inês Duarte",
}


def badge(text: str) -> str:
    for value, token in MAP:
        text = text.replace(value, token)
    return text


class FakeAPIError(Exception):
    pass


class Run:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.stdout = ""
        self.error: BaseException | None = None


def make_fake_sdk(calls: list[Any], bad_count: bool) -> types.ModuleType:
    class Result:
        def __init__(self, text: str) -> None:
            self.text = badge(text)
            if bad_count:
                self.text = self.text.replace("\n\n", "\n")

        def restore(self, *args: Any, **kwargs: Any) -> str:
            calls.append(("restore", args, kwargs))
            text = args[0]
            for token, original in BACK.items():
                text = text.replace(token, original)
            return str(text)

    class OpamiProtect:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.append(("OpamiProtect", args, kwargs))

        def protect(self, *args: Any, **kwargs: Any) -> Result:
            calls.append(("protect", args, kwargs))
            return Result(args[0])

    module = types.ModuleType("opami_protect")
    setattr(module, "OpamiProtect", OpamiProtect)
    setattr(module, "APIError", FakeAPIError)
    return module


def run_example(key: str | None = "dummy", bad_count: bool = False) -> Run:
    run = Run()
    fake = make_fake_sdk(run.calls, bad_count)
    out = io.StringIO()
    with mock.patch.dict(sys.modules, {"opami_protect": fake}), mock.patch.dict(os.environ):
        os.environ.pop("OPAMI_API_KEY", None)
        if key is not None:
            os.environ["OPAMI_API_KEY"] = key
        with contextlib.redirect_stdout(out):
            try:
                runpy.run_path(str(EXAMPLE), run_name="__main__")
            except BaseException as exc:  # noqa: BLE001
                run.error = exc
    run.stdout = out.getvalue()
    return run


class RunTest(unittest.TestCase):
    def test_one_protect_call_with_the_joined_corpus(self) -> None:
        run = run_example()
        self.assertIsNone(run.error)
        protects = [c for c in run.calls if c[0] == "protect"]
        self.assertEqual(len(protects), 1)
        _, args, kwargs = protects[0]
        self.assertEqual(kwargs, {})
        self.assertEqual(len(args), 1)
        parts = args[0].split("\n\n")
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[0], fx.TICKET)
        for part in parts:
            self.assertNotIn("\n", part)
            self.assertTrue(part.strip())

    def test_stored_chunks_are_badged(self) -> None:
        run = run_example()
        self.assertIsNone(run.error)
        stored, _, _ = run.stdout.partition("Answer:")
        self.assertTrue(stored.startswith("Stored in the vector store:\n"), stored)
        self.assertTrue(re.findall(TOKEN_RE, stored))
        for _, value in fx.HIDDEN:
            self.assertNotIn(value, stored)
        for _, value in BACK.items():
            self.assertNotIn(value, stored)

    def test_answer_is_restored(self) -> None:
        run = run_example()
        self.assertIsNone(run.error)
        _, _, block = run.stdout.partition("Answer:")
        self.assertIn("Ana Silva", block)
        self.assertIsNone(re.search(TOKEN_RE, block), block)
        self.assertEqual(run.stdout.count("Answer:"), 1)

    def test_top_two_chunks_reach_the_model(self) -> None:
        run = run_example()
        self.assertIsNone(run.error)
        _, _, block = run.stdout.partition("Answer:")
        self.assertIn("Ana Silva", block)  # best match: the ticket about invoice 2041
        self.assertIn("Rui Matos", block)  # second chunk, so k=2 is in effect
        self.assertNotIn("Inês Duarte", block)  # third chunk is cut off
        self.assertIn("What is wrong with invoice 2041?", EXAMPLE.read_text(encoding="utf-8"))

    def test_wrong_chunk_count_exits(self) -> None:
        run = run_example(bad_count=True)
        self.assertIsInstance(run.error, SystemExit)
        assert isinstance(run.error, SystemExit)
        self.assertNotEqual(run.error.code, 0)
        self.assertIsInstance(run.error.code, str)
        self.assertEqual([c for c in run.calls if c[0] == "restore"], [])
        self.assertNotIn("Answer:", run.stdout)

    def test_missing_or_empty_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(key=key)
                self.assertIsInstance(run.error, SystemExit)
                assert run.error is not None
                self.assertEqual(run.error.args, (KEY_MESSAGE,))
                self.assertEqual(run.calls, [])
                self.assertEqual(run.stdout, "")


class SourceContractTest(unittest.TestCase):
    source: str
    lines: list[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.source = EXAMPLE.read_text(encoding="utf-8")
        cls.lines = cls.source.splitlines()

    def test_size_and_pseudonymisation(self) -> None:
        self.assertLess(len(self.lines), 60)
        self.assertIn("pseudonymisation", "\n".join(self.lines[:5]))

    def test_only_the_sdk_is_imported(self) -> None:
        tree = ast.parse(self.source)
        names = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names += [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                names.append(n.module or "")
        self.assertEqual(sorted(names), ["opami_protect", "os", "sys"])

    def test_comments(self) -> None:
        for phrase in (
            "20,000",
            "restart in each call",
            "protected in the same call",
            "only badged text",
            "swap",
        ):
            self.assertIn(phrase, self.source.lower() if phrase.islower() else self.source, phrase)

    def test_four_markers_once_in_order(self) -> None:
        markers = [
            "# 1. Send text", "# 2. Get badges back", "# 3. Call your model",
            "# 4. Put real details back",
        ]
        positions = []
        for marker in markers:
            hits = [i for i, ln in enumerate(self.lines) if ln.startswith(marker)]
            self.assertEqual(len(hits), 1, marker)
            positions.append(hits[0])
        self.assertEqual(positions, sorted(positions))


if __name__ == "__main__":
    unittest.main()
