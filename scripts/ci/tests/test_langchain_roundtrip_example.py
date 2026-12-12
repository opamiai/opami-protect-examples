"""Contract test for python/langchain_roundtrip.py (R-19, TS-19 Testing point 2)."""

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
EXAMPLE = ROOT / "python" / "langchain_roundtrip.py"
OPENAI_EXAMPLE = ROOT / "python" / "openai_roundtrip.py"
OPAMI_GUARD = 'if not os.environ.get("OPAMI_API_KEY"):\n    sys.exit("Set OPAMI_API_KEY first")\n'
OPENAI_GUARD = 'if not os.environ.get("OPENAI_API_KEY"):\n    sys.exit("Set OPENAI_API_KEY first")\n'
DENY = re.compile(
    r"callback|customlogger|runnable|with_config|\.bind\(|\.pipe\(|middleware|wrapper|decorator",
    re.IGNORECASE,
)


class FakeError(Exception):
    pass


Calls = list[tuple[str, tuple[Any, ...], dict[str, Any]]]


def run_example(
    env: dict[str, str | None],
    calls: Calls,
    protect_raises: bool = False,
    out: io.StringIO | None = None,
) -> tuple[str, dict[str, Any]]:
    """Run the example with fake modules; fill `calls`; return (stdout, globals)."""

    def restore(answer: str) -> str:
        calls.append(("restore", (answer,), {}))
        return fk.restore(answer)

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
                restore=restore,
            )

    class FakeChatOpenAI:
        def __init__(self, *a: Any, **k: Any) -> None:
            calls.append(("ChatOpenAI", a, k))

        def invoke(self, *a: Any, **k: Any) -> Any:
            calls.append(("invoke", a, k))
            return types.SimpleNamespace(content=fk.fake_answer(a[0]))

    opami_mod = types.ModuleType("opami_protect")
    setattr(opami_mod, "OpamiProtect", FakeOpamiProtect)
    langchain_mod = types.ModuleType("langchain_openai")
    setattr(langchain_mod, "ChatOpenAI", FakeChatOpenAI)

    if out is None:
        out = io.StringIO()
    with mock.patch.dict(sys.modules, {"opami_protect": opami_mod, "langchain_openai": langchain_mod}):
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
        self.assertEqual(
            [c[0] for c in calls],
            ["OpamiProtect", "ChatOpenAI", "protect", "invoke", "restore"],
        )
        self.assertEqual(calls[0][1:], ((), {}))
        self.assertEqual(calls[1][1], ())
        self.assertEqual(set(calls[1][2]), {"model"})
        self.assertEqual(calls[2][1:], ((fk.TICKET,), {}))
        self.assertEqual(calls[3][1:], ((fk.INSTRUCTION + fk.PLACEHOLDER_TEXT,), {}))
        raw = fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT)
        self.assertEqual(calls[4][1:], ((raw,), {}))

    def test_invoke_has_only_badged_text(self) -> None:
        calls: Calls = []
        _, g = run_example(OK_ENV, calls)
        self.assertEqual(calls[1][2], {"model": g["MODEL"]})
        args, kwargs = calls[3][1], calls[3][2]
        self.assertEqual(kwargs, {})
        self.assertEqual(args, (fk.INSTRUCTION + fk.PLACEHOLDER_TEXT,))
        body = json.dumps(args, ensure_ascii=False)
        self.assertIn(fk.PLACEHOLDER_TEXT, body)
        for original in fk.ORIGINALS:
            self.assertNotIn(original, body, f"original sent to LangChain: {original!r}")

    def test_printed_answer_is_restored(self) -> None:
        stdout, _ = run_example(OK_ENV, [])
        lines = stdout.splitlines()
        self.assertEqual(len(lines), 2, stdout)
        self.assertEqual(lines[0], "Sent to LangChain: " + fk.PLACEHOLDER_TEXT)
        expected = fk.restore(fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT))
        self.assertEqual(lines[1], "Answer: " + expected)
        self.assertIsNone(re.search(r"\[[^\W\d]+_[1-9]\d*\]", lines[1]))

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
                out = io.StringIO()
                with self.assertRaises(SystemExit) as cm:
                    run_example({**OK_ENV, key: value}, calls, out=out)
                self.assertEqual(cm.exception.code, f"Set {key} first")
                self.assertEqual(calls, [])
                self.assertEqual(out.getvalue(), "")

    def test_opami_error_stops_before_invoke(self) -> None:
        calls: Calls = []
        out = io.StringIO()
        with self.assertRaises(FakeError):
            run_example(OK_ENV, calls, protect_raises=True, out=out)
        self.assertEqual(out.getvalue(), "")
        names = [c[0] for c in calls]
        self.assertIn("protect", names)
        self.assertNotIn("invoke", names)
        self.assertNotIn("restore", names)


def model_and_date(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    models = [
        n
        for n in tree.body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "MODEL"
    ]
    assert len(models) == 1, path
    lines = text.splitlines()
    above = "\n".join(lines[models[0].lineno - 4 : models[0].lineno - 1])
    match = re.search(r"\b20\d\d-\d\d-\d\d\b", above)
    assert match, path
    return ast.literal_eval(models[0].value), match.group(0)


def call_target(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            return f"{f.value.id}.{f.attr}"
    return None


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
        shown = [
            f"import {n.names[0].name}"
            if isinstance(n, ast.Import)
            else f"from {n.module} import {n.names[0].name}"
            for n in imports
        ]
        self.assertEqual(
            shown,
            [
                "import os",
                "import sys",
                "from langchain_openai import ChatOpenAI",
                "from opami_protect import OpamiProtect",
            ],
        )
        self.assertEqual(self.text.count(OPAMI_GUARD), 1)
        self.assertEqual(self.text.count(OPENAI_GUARD), 1)
        self.assertIn(OPAMI_GUARD + OPENAI_GUARD, self.text)
        self.assertLess(self.text.index(OPENAI_GUARD), self.text.index("from langchain_openai"))

    def test_no_wrapper(self) -> None:
        for n in ast.walk(self.tree):
            self.assertNotIsInstance(
                n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
            )
            if isinstance(n, ast.BinOp):
                self.assertNotIsInstance(n.op, ast.BitOr)

    def test_direct_calls_in_order(self) -> None:
        wanted = ["client.protect", "chat.invoke", "result.restore"]
        total = {w: 0 for w in wanted}
        for n in ast.walk(self.tree):
            t = call_target(n)
            if t in total:
                total[t] += 1
        self.assertEqual(total, {w: 1 for w in wanted})
        lines: list[int] = []
        for w in wanted:
            found = [
                stmt.lineno
                for stmt in self.tree.body
                if any(call_target(n) == w for n in ast.walk(stmt))
            ]
            self.assertEqual(len(found), 1, f"{w} is not in one module-level statement")
            lines.append(found[0])
        self.assertEqual(lines, sorted(set(lines)))

    def test_deny_list(self) -> None:
        for number, line in enumerate(self.text.splitlines(), start=1):
            for m in DENY.finditer(line):
                if number <= 2 and m.group(0).lower() in ("callback", "runnable"):
                    continue
                if number <= 4 and m.group(0).lower() == "middleware":
                    continue  # header comment points to langchain-opami
                self.fail(f"line {number}: denied word {m.group(0)!r}")

    def test_no_keys_or_base_urls(self) -> None:
        for word in ("api_key", "base_url", "OPENAI_BASE_URL", "OPENAI_API_BASE", "OPAMI_BASE_URL"):
            self.assertNotIn(word, self.text)

    def test_same_model_as_openai_example(self) -> None:
        model, checked = model_and_date(EXAMPLE)
        self.assertRegex(model, r"^[a-z0-9][a-z0-9.:-]*$")
        self.assertEqual((model, checked), model_and_date(OPENAI_EXAMPLE))


if __name__ == "__main__":
    unittest.main()
