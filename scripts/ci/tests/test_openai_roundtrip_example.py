"""Contract test for python/openai_roundtrip.py (R-17, TS-17 Testing point 1)."""

import ast
import contextlib
import io
import json
import os
import re
import runpy
import sys
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import openai_fakes as fk  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "python" / "openai_roundtrip.py"
OPAMI_GUARD = 'if not os.environ.get("OPAMI_API_KEY"):\n    sys.exit("Set OPAMI_API_KEY first")\n'
OPENAI_GUARD = 'if not os.environ.get("OPENAI_API_KEY"):\n    sys.exit("Set OPENAI_API_KEY first")\n'


class FakeError(Exception):
    pass


Calls = list[tuple[str, tuple[Any, ...], dict[str, Any]]]


def run_example(
    env: dict[str, str | None],
    calls: Calls,
    protect_raises: bool = False,
    out: io.StringIO | None = None,
) -> tuple[str, dict[str, Any]]:
    """Run the example with fake modules; fill `calls`; return (stdout, globals).

    Pass `out` to keep the stdout buffer when the example raises.
    """
    class FakeOpamiProtect:
        def __init__(self, *a: Any, **k: Any) -> None:
            calls.append(("OpamiProtect", a, k))

        def protect(self, *a: Any, **k: Any) -> Any:
            calls.append(("protect", a, k))
            if protect_raises:
                raise FakeError("boom")
            return types.SimpleNamespace(
                text=fk.PLACEHOLDER_TEXT,
                placeholders=fk.PLACEHOLDERS,
                detections=fk.DETECTIONS,
                restore=fk.restore,
            )

    class FakeCompletions:
        def create(self, *a: Any, **k: Any) -> Any:
            calls.append(("create", a, k))
            content = fk.fake_answer(k["messages"][-1]["content"])
            message = types.SimpleNamespace(role="assistant", content=content)
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])

    class FakeOpenAI:
        def __init__(self, *a: Any, **k: Any) -> None:
            calls.append(("OpenAI", a, k))
            self.chat = types.SimpleNamespace(completions=FakeCompletions())

    opami_mod = types.ModuleType("opami_protect")
    setattr(opami_mod, "OpamiProtect", FakeOpamiProtect)
    openai_mod = types.ModuleType("openai")
    setattr(openai_mod, "OpenAI", FakeOpenAI)

    if out is None:
        out = io.StringIO()
    with mock.patch.dict(sys.modules, {"opami_protect": opami_mod, "openai": openai_mod}):
        with mock.patch.dict(os.environ):
            for key, value in env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            with contextlib.redirect_stdout(out):
                g = runpy.run_path(str(EXAMPLE), run_name="__main__")
    return out.getvalue(), g


OK_ENV: dict[str, str | None] = {"OPAMI_API_KEY": "dummy", "OPENAI_API_KEY": "dummy"}


class RoundTripTest(unittest.TestCase):
    def test_calls_and_order(self) -> None:
        calls: Calls = []
        run_example(OK_ENV, calls)
        self.assertEqual([c[0] for c in calls], ["OpamiProtect", "OpenAI", "protect", "create"])
        self.assertEqual(calls[0][1:], ((), {}))
        self.assertEqual(calls[1][1:], ((), {}))
        self.assertEqual(calls[2][1:], ((fk.TICKET,), {}))

    def test_openai_request_has_only_badged_text(self) -> None:
        calls: Calls = []
        _, g = run_example(OK_ENV, calls)
        _, args, kwargs = calls[-1]
        self.assertEqual(args, ())
        self.assertEqual(set(kwargs), {"model", "messages"})
        self.assertEqual(kwargs["model"], g["MODEL"])
        self.assertEqual(
            kwargs["messages"],
            [{"role": "user", "content": fk.INSTRUCTION + fk.PLACEHOLDER_TEXT}],
        )
        body = json.dumps(kwargs, ensure_ascii=False)
        self.assertIn(fk.PLACEHOLDER_TEXT, body)
        for original in fk.ORIGINALS:
            self.assertNotIn(original, body, f"original sent to OpenAI: {original!r}")

    def test_printed_answer_is_restored(self) -> None:
        stdout, g = run_example(OK_ENV, [])
        lines = stdout.splitlines()
        self.assertEqual(len(lines), 2, stdout)
        self.assertEqual(lines[0], "Sent to OpenAI: " + fk.PLACEHOLDER_TEXT)
        expected = fk.restore(fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT))
        self.assertEqual(lines[1], "Answer: " + expected)
        self.assertIsNone(re.search(r"\[[^\W\d]+_[1-9]\d*\]", lines[1]))
        for p in fk.PLACEHOLDERS:
            self.assertIn(p["text"], lines[1])
        for original in fk.ORIGINALS:
            self.assertNotIn(original, g["answer"], f"original in raw answer: {original!r}")

    def test_missing_keys(self) -> None:
        cases = [
            ("OPAMI_API_KEY", None),
            ("OPAMI_API_KEY", ""),
            ("OPENAI_API_KEY", None),
            ("OPENAI_API_KEY", ""),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                calls: Calls = []
                with self.assertRaises(SystemExit) as cm:
                    run_example({**OK_ENV, key: value}, calls)
                self.assertEqual(cm.exception.code, f"Set {key} first")
                self.assertEqual(calls, [])

    def test_opami_error_stops_before_openai(self) -> None:
        calls: Calls = []
        out = io.StringIO()
        with self.assertRaises(FakeError):
            run_example(OK_ENV, calls, protect_raises=True, out=out)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("protect", [c[0] for c in calls])
        self.assertNotIn("create", [c[0] for c in calls])


class SourceContractTest(unittest.TestCase):
    text = EXAMPLE.read_text(encoding="utf-8")
    tree = ast.parse(text)

    def test_size_and_disclaimer(self) -> None:
        lines = self.text.splitlines()
        self.assertLess(len(lines), 60)
        self.assertIn("pseudonymisation", "\n".join(lines[:5]))

    def test_ticket_matches_shared_sample(self) -> None:
        value = None
        for node in self.tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "ticket":
                value = ast.literal_eval(node.value)
        self.assertEqual(value, fk.TICKET)

    def test_imports_and_guards(self) -> None:
        imports = [
            n for n in self.tree.body if isinstance(n, (ast.Import, ast.ImportFrom))
        ]
        names = [
            n.names[0].name if isinstance(n, ast.Import) else str(n.module) for n in imports
        ]
        self.assertEqual(names, ["os", "sys", "opami_protect", "openai"])
        self.assertEqual(self.text.count(OPAMI_GUARD), 1)
        self.assertEqual(self.text.count(OPENAI_GUARD), 1)
        self.assertIn(OPAMI_GUARD + OPENAI_GUARD, self.text)
        self.assertLess(self.text.index(OPENAI_GUARD), self.text.index("from opami_protect"))

    def test_no_keys_or_base_urls(self) -> None:
        for word in ("api_key", "base_url", "OPENAI_BASE_URL", "OPAMI_BASE_URL"):
            self.assertNotIn(word, self.text)

    def test_model_constant_and_comment(self) -> None:
        models = [
            n
            for n in self.tree.body
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "MODEL"
        ]
        self.assertEqual(len(models), 1)
        model = ast.literal_eval(models[0].value)
        self.assertIsInstance(model, str)
        self.assertRegex(model, r"^[a-z0-9][a-z0-9.:-]*$")
        self.assertNotIn("<", model)
        lines = self.text.splitlines()
        above = "\n".join(lines[models[0].lineno - 4 : models[0].lineno - 1])
        self.assertIn("platform.openai.com/docs/models", above)
        match = re.search(r"\b20\d\d-\d\d-\d\d\b", above)
        self.assertIsNotNone(match)
        assert match is not None
        checked = date.fromisoformat(match.group(0))
        self.assertLessEqual(
            checked, datetime.now(timezone.utc).date() + timedelta(days=1)
        )


if __name__ == "__main__":
    unittest.main()
