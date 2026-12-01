"""Contract test for python/claude_roundtrip.py (R-18, TS-18 Testing point 1)."""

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
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import openai_fakes as fk  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "python" / "claude_roundtrip.py"
OPAMI_GUARD = 'if not os.environ.get("OPAMI_API_KEY"):\n    sys.exit("Set OPAMI_API_KEY first")\n'
ANTHROPIC_GUARD = (
    'if not os.environ.get("ANTHROPIC_API_KEY"):\n    sys.exit("Set ANTHROPIC_API_KEY first")\n'
)


class FakeError(Exception):
    pass


Calls = list[tuple[str, tuple[Any, ...], dict[str, Any]]]


def thinking() -> Any:
    return types.SimpleNamespace(type="thinking", thinking="", signature="dummy")


def text_block(text: str) -> Any:
    return types.SimpleNamespace(type="text", text=text)


def run_example(
    env: dict[str, str | None],
    calls: Calls,
    protect_raises: bool = False,
    stop_reason: str = "end_turn",
    content: list[Any] | None = None,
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

    class FakeMessages:
        def create(self, *a: Any, **k: Any) -> Any:
            calls.append(("create", a, k))
            blocks = content
            if blocks is None:
                blocks = [thinking(), text_block(fk.fake_answer(k["messages"][-1]["content"]))]
            return types.SimpleNamespace(stop_reason=stop_reason, content=blocks)

    class FakeAnthropic:
        def __init__(self, *a: Any, **k: Any) -> None:
            calls.append(("Anthropic", a, k))
            self.messages = FakeMessages()

    opami_mod = types.ModuleType("opami_protect")
    setattr(opami_mod, "OpamiProtect", FakeOpamiProtect)
    anthropic_mod = types.ModuleType("anthropic")
    setattr(anthropic_mod, "Anthropic", FakeAnthropic)

    if out is None:
        out = io.StringIO()
    with mock.patch.dict(sys.modules, {"opami_protect": opami_mod, "anthropic": anthropic_mod}):
        with mock.patch.dict(os.environ):
            for key, value in env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            with contextlib.redirect_stdout(out):
                g = runpy.run_path(str(EXAMPLE), run_name="__main__")
    return out.getvalue(), g


OK_ENV: dict[str, str | None] = {"OPAMI_API_KEY": "dummy", "ANTHROPIC_API_KEY": "dummy"}


class RoundTripTest(unittest.TestCase):
    def test_calls_and_order(self) -> None:
        calls: Calls = []
        run_example(OK_ENV, calls)
        self.assertEqual([c[0] for c in calls], ["OpamiProtect", "Anthropic", "protect", "create"])
        self.assertEqual(calls[0][1:], ((), {}))
        self.assertEqual(calls[1][1:], ((), {}))
        self.assertEqual(calls[2][1:], ((fk.TICKET,), {}))

    def test_messages_request_has_only_badged_text(self) -> None:
        calls: Calls = []
        _, g = run_example(OK_ENV, calls)
        _, args, kwargs = calls[-1]
        self.assertEqual(args, ())
        self.assertEqual(set(kwargs), {"model", "max_tokens", "messages"})
        self.assertEqual(kwargs["model"], "claude-haiku-5-5")
        self.assertEqual(kwargs["model"], g["MODEL"])
        self.assertEqual(kwargs["max_tokens"], 16000)
        self.assertEqual(
            kwargs["messages"],
            [{"role": "user", "content": fk.INSTRUCTION + fk.PLACEHOLDER_TEXT}],
        )
        body = json.dumps(kwargs, ensure_ascii=False)
        self.assertIn(fk.PLACEHOLDER_TEXT, body)
        for original in fk.ORIGINALS:
            self.assertNotIn(original, body, f"original sent to Claude: {original!r}")

    def test_printed_answer_is_restored(self) -> None:
        stdout, g = run_example(OK_ENV, [])
        lines = stdout.splitlines()
        self.assertEqual(len(lines), 2, stdout)
        self.assertEqual(lines[0], "Sent to Claude: " + fk.PLACEHOLDER_TEXT)
        expected = fk.restore(fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT))
        self.assertEqual(lines[1], "Answer: " + expected)
        self.assertIsNone(re.search(r"\[[^\W\d]+_[1-9]\d*\]", lines[1]))
        for p in fk.PLACEHOLDERS:
            self.assertIn(p["text"], lines[1])
        for original in fk.ORIGINALS:
            self.assertNotIn(original, g["answer"], f"original in raw answer: {original!r}")

    def test_thinking_block_is_skipped(self) -> None:
        _, g = run_example(OK_ENV, [])
        self.assertEqual(g["answer"], fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT))

    def test_several_text_blocks_are_joined(self) -> None:
        content = [thinking(), text_block("Reply: "), text_block("[PERSON_1]")]
        stdout, _ = run_example(OK_ENV, [], content=content)
        self.assertEqual(stdout.splitlines()[-1], "Answer: Reply: Ana Silva")

    def test_stop_reasons(self) -> None:
        for reason in ("refusal", "max_tokens"):
            with self.subTest(reason=reason):
                out = io.StringIO()
                with self.assertRaises(SystemExit) as cm:
                    run_example(OK_ENV, [], stop_reason=reason, out=out)
                self.assertEqual(cm.exception.code, f"Claude stopped early: {reason}")
                self.assertEqual(out.getvalue(), "Sent to Claude: " + fk.PLACEHOLDER_TEXT + "\n")
                self.assertNotIn("Answer:", out.getvalue())

    def test_missing_keys(self) -> None:
        cases = [
            ("OPAMI_API_KEY", None),
            ("OPAMI_API_KEY", ""),
            ("ANTHROPIC_API_KEY", None),
            ("ANTHROPIC_API_KEY", ""),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                calls: Calls = []
                with self.assertRaises(SystemExit) as cm:
                    run_example({**OK_ENV, key: value}, calls)
                self.assertEqual(cm.exception.code, f"Set {key} first")
                self.assertEqual(calls, [])

    def test_opami_error_stops_before_claude(self) -> None:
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
        imports = [n for n in self.tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = [n.names[0].name if isinstance(n, ast.Import) else str(n.module) for n in imports]
        self.assertEqual(names, ["os", "sys", "anthropic", "opami_protect"])
        self.assertEqual(self.text.count(OPAMI_GUARD), 1)
        self.assertEqual(self.text.count(ANTHROPIC_GUARD), 1)
        self.assertIn(OPAMI_GUARD + ANTHROPIC_GUARD, self.text)
        self.assertLess(self.text.index(ANTHROPIC_GUARD), self.text.index("from anthropic"))
        self.assertLess(self.text.index(ANTHROPIC_GUARD), self.text.index("from opami_protect"))

    def test_forbidden_words(self) -> None:
        for word in ("api_key", "base_url", "ANTHROPIC_BASE_URL", "OPAMI_BASE_URL", "content[0]"):
            self.assertNotIn(word, self.text)

    def test_model_constant(self) -> None:
        assigns = [n for n in self.tree.body if isinstance(n, ast.Assign)]
        models = [n for n in assigns if getattr(n.targets[0], "id", "") == "MODEL"]
        self.assertEqual(len(models), 1)
        self.assertEqual(ast.literal_eval(models[0].value), "claude-haiku-5-5")
        self.assertIs(assigns[0], models[0])
        self.assertLessEqual(models[0].lineno, 20)
        create_kwargs: list[ast.expr] = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "create":
                create_kwargs = [k.value for k in node.keywords if k.arg == "model"]
        self.assertEqual(len(create_kwargs), 1)
        self.assertIsInstance(create_kwargs[0], ast.Name)
        self.assertEqual(getattr(create_kwargs[0], "id", ""), "MODEL")
        literals = [
            n.value
            for n in ast.walk(self.tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("claude-")
        ]
        self.assertEqual(literals, ["claude-haiku-5-5"])


if __name__ == "__main__":
    unittest.main()
