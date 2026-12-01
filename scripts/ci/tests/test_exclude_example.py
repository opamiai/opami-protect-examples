"""Contract test for python/exclude.py (TS-20 Testing point 1, R-20).

Runs the real example in process against a fake `opami_protect`. A test-local
profile hook records the prompt the stand-in `call_model` gets. Stdlib only,
no network, no SDK install.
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
EXAMPLE = ROOT / "python" / "exclude.py"
KEY_MESSAGE = "Set OPAMI_API_KEY first"

Call = tuple[str, tuple[Any, ...], dict[str, Any]]


class FakeAPIError(Exception):
    pass


class Run:
    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.prompts: list[str] = []
        self.stdout = ""
        self.globals: dict[str, Any] = {}
        self.error: BaseException | None = None


def make_fake_sdk(calls: list[Call], fail: bool) -> types.ModuleType:
    class Result:
        def __init__(self) -> None:
            self.text = fx.PLACEHOLDER_TEXT
            self.placeholders = dict(fx.PLACEHOLDERS)
            self.detections = [dict(d) for d in fx.DETECTIONS]

        def restore(self, *args: Any, **kwargs: Any) -> str:
            calls.append(("restore", args, kwargs))
            return fx.restore(args[0])

    class OpamiProtect:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.append(("OpamiProtect", args, kwargs))

        def protect(self, *args: Any, **kwargs: Any) -> Result:
            calls.append(("protect", args, kwargs))
            if fail:
                raise FakeAPIError("boom")
            return Result()

    module = types.ModuleType("opami_protect")
    setattr(module, "OpamiProtect", OpamiProtect)
    setattr(module, "APIError", FakeAPIError)
    return module


def run_example(key: str | None = "dummy", fail: bool = False) -> Run:
    """Run python/exclude.py with a fake SDK. Any exception is kept in run.error."""
    run = Run()
    fake = make_fake_sdk(run.calls, fail)
    example = EXAMPLE.resolve()

    def hook(frame: types.FrameType, event: str, arg: Any) -> None:
        code = frame.f_code
        if (
            event == "call"
            and code.co_name == "call_model"
            and Path(code.co_filename).resolve() == example
        ):
            run.prompts.append(frame.f_locals["prompt"])

    out = io.StringIO()
    previous = sys.getprofile()
    try:
        with mock.patch.dict(sys.modules, {"opami_protect": fake}), mock.patch.dict(os.environ):
            os.environ.pop("OPAMI_API_KEY", None)
            if key is not None:
                os.environ["OPAMI_API_KEY"] = key
            with contextlib.redirect_stdout(out):
                sys.setprofile(hook)
                try:
                    run.globals = runpy.run_path(str(EXAMPLE), run_name="__main__")
                except BaseException as exc:  # noqa: BLE001
                    run.error = exc
                finally:
                    sys.setprofile(previous)
    finally:
        run.stdout = out.getvalue()
    return run


class FakeDataTest(unittest.TestCase):
    def test_detections_match_the_ticket(self) -> None:
        for d in fx.DETECTIONS:
            self.assertEqual(fx.TICKET[d["start"]:d["end"]], d["text"])
            self.assertIn(d["placeholder"], fx.PLACEHOLDERS)

    def test_placeholder_text_is_the_ticket_with_hidden_values_replaced(self) -> None:
        # The second mention is just "Ana", which restore turns into the full name.
        self.assertEqual(
            fx.restore(fx.PLACEHOLDER_TEXT),
            fx.TICKET.replace("Ana also", "Ana Silva also"),
        )

    def test_numbering_has_no_gaps(self) -> None:
        self.assertEqual(
            list(fx.PLACEHOLDERS),
            ["[PERSON_1]", "[TAX_ID_1]", "[EMAIL_1]", "[PERSON_2]", "[PERSON_3]"],
        )


class RunTest(unittest.TestCase):
    def test_1_request(self) -> None:
        run = run_example()
        self.assertIsNone(run.error)
        self.assertEqual(run.calls[0], ("OpamiProtect", (), {}))
        protects = [c for c in run.calls if c[0] == "protect"]
        self.assertTrue(protects)
        _, args, kwargs = protects[0]
        self.assertEqual(args, (fx.TICKET,))
        self.assertEqual(kwargs, {"exclude": fx.EXCLUDE})
        self.assertIs(type(kwargs["exclude"]), list)

    def test_2_what_the_model_got(self) -> None:
        run = run_example()
        self.assertIsNone(run.error)
        self.assertTrue(run.prompts)
        prompt = run.prompts[0]
        self.assertEqual(prompt, fx.INSTRUCTION + fx.PLACEHOLDER_TEXT)
        self.assertIn(fx.VISIBLE, prompt)
        for token in fx.PLACEHOLDERS:
            self.assertIn(token, prompt)
        for _, value in fx.HIDDEN:
            self.assertNotIn(value, prompt)
        self.assertNotIn("Ana", prompt)
        restores = [c for c in run.calls if c[0] == "restore"]
        self.assertTrue(restores)
        expected = fx.STAND_IN_SENTENCE + fx.PLACEHOLDER_TEXT
        self.assertEqual(restores[0][1], (expected,))
        self.assertEqual(run.globals["answer"], expected)

    def test_3_printed_output(self) -> None:
        run = run_example()
        self.assertIsNone(run.error)
        self.assertTrue(run.stdout.startswith(fx.EXPECTED_PREFIX), run.stdout)
        self.assertIsNone(re.search(fx.TOKEN_RE, fx.ANSWER_BLOCK))
        self.assertIn(fx.VISIBLE, fx.ANSWER_BLOCK)
        for _, value in fx.HIDDEN:
            self.assertIn(value, fx.ANSWER_BLOCK)

    def test_4_missing_or_empty_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(key=key)
                self.assertIsInstance(run.error, SystemExit)
                assert run.error is not None
                self.assertEqual(run.error.args, (KEY_MESSAGE,))
                self.assertEqual(run.calls, [])
                self.assertEqual(run.prompts, [])
                self.assertEqual(run.stdout, "")

    def test_5_sdk_error_propagates(self) -> None:
        run = run_example(fail=True)
        self.assertIsInstance(run.error, FakeAPIError)
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.prompts, [])
        self.assertFalse([c for c in run.calls if c[0] == "restore"])

    def test_profile_hook_is_removed(self) -> None:
        before = sys.getprofile()
        run_example()
        self.assertIs(sys.getprofile(), before)


def is_name(node: ast.AST | None, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


class SourceContractTest(unittest.TestCase):
    source: str
    lines: list[str]
    tree: ast.Module

    @classmethod
    def setUpClass(cls) -> None:
        cls.source = EXAMPLE.read_text(encoding="utf-8")
        cls.lines = cls.source.splitlines()
        cls.tree = ast.parse(cls.source)

    def protect_calls(self) -> list[ast.Call]:
        return [
            n for n in ast.walk(self.tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "protect"
        ]

    def test_size_and_pseudonymisation(self) -> None:
        self.assertLess(len(self.lines), 60)
        self.assertIn("pseudonymisation", "\n".join(self.lines[:5]))

    def test_ticket_is_the_shared_sample(self) -> None:
        values = [
            ast.literal_eval(n.value) for n in self.tree.body
            if isinstance(n, ast.Assign) and any(is_name(t, "ticket") for t in n.targets)
        ]
        self.assertEqual(values, [fx.TICKET])

    def test_imports_and_guard(self) -> None:
        body = self.tree.body
        guards = [i for i, n in enumerate(body) if isinstance(n, ast.If)]
        self.assertTrue(guards)
        at = guards[0]
        guard = body[at]
        assert isinstance(guard, ast.If)
        self.assertEqual(ast.unparse(guard.test), "not os.environ.get('OPAMI_API_KEY')")
        self.assertEqual(ast.unparse(guard.body[0]), "sys.exit('Set OPAMI_API_KEY first')")
        before = [n for n in body[:at] if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual(
            [a.name for n in before if isinstance(n, ast.Import) for a in n.names], ["os", "sys"]
        )
        self.assertEqual(len(before), 2)
        after = [n for n in body[at + 1:] if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual(len(after), 1)
        node = after[0]
        assert isinstance(node, ast.ImportFrom)
        self.assertEqual(node.module, "opami_protect")
        self.assertEqual([a.name for a in node.names], ["OpamiProtect"])

    def test_banned_words(self) -> None:
        for word in ("api_key", "base_url", "OPAMI_BASE_URL", "output=", "replace"):
            self.assertNotIn(word, self.source)

    def test_one_protect_call_with_list_literal(self) -> None:
        calls = self.protect_calls()
        self.assertEqual(len(calls), 1)
        call = calls[0]
        self.assertEqual(len(call.args), 1)
        self.assertTrue(is_name(call.args[0], "ticket"))
        self.assertEqual(len(call.keywords), 1)
        kw = call.keywords[0]
        self.assertEqual(kw.arg, "exclude")
        self.assertIsInstance(kw.value, ast.List)
        assert isinstance(kw.value, ast.List)
        self.assertEqual([ast.literal_eval(e) for e in kw.value.elts], ["organization"])

    def test_typo_comment_line(self) -> None:
        comments = [i for i, ln in enumerate(self.lines)
                    if ln.lstrip().startswith("#") and ".protect(" in ln]
        self.assertEqual(len(comments), 1)
        first = next(i for i, ln in enumerate(self.lines)
                     if not ln.lstrip().startswith("#") and ".protect(" in ln)
        self.assertEqual(comments[0], first + 1)
        line = self.lines[comments[0]]
        self.assertIn('exclude=["organisation"]', line)
        self.assertIn("UnknownCategoryError", line)
        self.assertIn("unknown_category", line)

    def test_step_3_shape(self) -> None:
        calls = self.protect_calls()
        assigned = [
            n.targets[0].id for n in self.tree.body
            if isinstance(n, ast.Assign) and n.value is calls[0]
            and isinstance(n.targets[0], ast.Name)
        ]
        self.assertEqual(len(assigned), 1)
        name = assigned[0]
        expected = f"call_model('Draft a short reply to this ticket:\\n' + {name}.text)"
        steps = [
            ast.unparse(n.value) for n in self.tree.body
            if isinstance(n, ast.Assign) and any(is_name(t, "answer") for t in n.targets)
        ]
        self.assertEqual(steps, [expected])

    def test_billed_in_full_comment_on_one_line(self) -> None:
        start = self.lines.index("# 1. Send text")
        end = next(i for i, ln in enumerate(self.lines) if ".protect(" in ln)
        self.assertLess(start, end)
        between = self.lines[start + 1:end]
        self.assertTrue(
            [ln for ln in between if ln.startswith("#") and "billed in full" in ln], between
        )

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
        self.assertEqual(len([ln for ln in self.lines if re.match(r"# \d\.", ln)]), 4)


if __name__ == "__main__":
    unittest.main()
