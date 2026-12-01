"""Contract test for python/errors.py (TS-24 Testing point 1, R-24).

Runs the real example in process against a fake `opami_protect` and a
recorder in place of `time.sleep`, so nothing waits and nothing goes over the
network. Stdlib only.
"""

import ast
import contextlib
import io
import os
import runpy
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import errors_fakes  # noqa: E402
from errors_fakes import (  # noqa: E402
    API_MESSAGES,
    CONNECTION_LINE,
    EXPECTED_STEPS,
    PRIVATE_VALUES,
    REQUEST_ID,
    TICKET,
    TOP_UP,
    APIConnectionError,
    APIError,
    APITimeoutError,
    Call,
    InsufficientCreditError,
    ModelBusyError,
    OpamiProtectError,
    RateLimitedError,
    TextTooLongError,
    UnauthorizedError,
    error_line,
)

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "python" / "errors.py"
KEY_MESSAGE = "Set OPAMI_API_KEY first"

INIT: Call = ("OpamiProtect", (), {})
PROTECT: Call = ("protect", (TICKET,), {})


class Run:
    """The outcome of one run of the example."""

    def __init__(self) -> None:
        self.calls: list[Call] = []
        self.stdout = ""
        self.stderr = ""
        self.exit: SystemExit | None = None


def run_example(
    outcomes: list[BaseException], key: str | None = "dummy", run: Run | None = None
) -> Run:
    """Run python/errors.py with a fake SDK. Non-SystemExit errors propagate."""
    run = run or Run()
    fake = errors_fakes.make_fake_sdk(run.calls, outcomes)

    def record_sleep(seconds: float) -> None:
        run.calls.append(("sleep", (seconds,), {}))

    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.dict(sys.modules, {"opami_protect": fake}))
            stack.enter_context(mock.patch.dict(os.environ))
            os.environ.pop("OPAMI_API_KEY", None)
            if key is not None:
                os.environ["OPAMI_API_KEY"] = key
            stack.enter_context(mock.patch.object(time, "sleep", record_sleep))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            try:
                runpy.run_path(str(EXAMPLE), run_name="__main__")
            except SystemExit as exc:
                run.exit = exc
    finally:
        run.stdout, run.stderr = out.getvalue(), err.getvalue()
    return run


def busy(cls: type[APIError], code: str, retry_after: float) -> APIError:
    return cls("Too many requests.", code=code, request_id=REQUEST_ID, retry_after=retry_after)


class FakeDataTest(unittest.TestCase):
    def test_detections_match_the_ticket(self) -> None:
        for d in errors_fakes.DETECTIONS:
            self.assertEqual(TICKET[d["start"]:d["end"]], d["text"])
            self.assertIn(d["placeholder"], errors_fakes.PLACEHOLDERS)


class RateLimitBranchTest(unittest.TestCase):
    def assert_waited_and_succeeded(self, error: APIError, code: str, seconds: float) -> None:
        run = run_example([error])
        self.assertEqual(run.calls, [INIT, PROTECT, ("sleep", (seconds,), {}), PROTECT])
        self.assertIsNone(run.exit)
        self.assertEqual(run.stdout, EXPECTED_STEPS)
        lines = run.stderr.splitlines()
        self.assertEqual(len(lines), 1, run.stderr)
        for part in (code, str(seconds), REQUEST_ID):
            self.assertIn(part, lines[0])

    def test_1_rate_limited_waits_2_5(self) -> None:
        self.assert_waited_and_succeeded(
            busy(RateLimitedError, "rate_limited", 2.5), "rate_limited", 2.5
        )

    def test_2_rate_limited_waits_7(self) -> None:
        self.assert_waited_and_succeeded(busy(RateLimitedError, "rate_limited", 7), "rate_limited", 7)

    def test_3_model_busy_waits_3(self) -> None:
        self.assert_waited_and_succeeded(busy(ModelBusyError, "model_busy", 3), "model_busy", 3)

    def test_4_busy_twice_exits_without_third_call(self) -> None:
        run = run_example(
            [busy(RateLimitedError, "rate_limited", 2.5), busy(RateLimitedError, "rate_limited", 2.5)]
        )
        self.assertEqual(run.calls, [INIT, PROTECT, ("sleep", (2.5,), {}), PROTECT])
        self.assertIsNotNone(run.exit)
        assert run.exit is not None
        self.assertIsInstance(run.exit.code, str)
        self.assertTrue(run.exit.code)
        self.assertEqual(run.stdout, "")
        lines = run.stderr.splitlines()
        self.assertEqual(len(lines), 1, run.stderr)
        for part in ("rate_limited", "2.5", REQUEST_ID):
            self.assertIn(part, lines[0])


class OtherOutcomesTest(unittest.TestCase):
    def test_5_other_error_first_exits_without_wait(self) -> None:
        error = APIError("Missing or invalid credentials.", code="unauthorized", request_id=REQUEST_ID)
        run = run_example([error])
        self.assertEqual(run.calls, [INIT, PROTECT])
        self.assertIsNotNone(run.exit)
        assert run.exit is not None
        self.assertIsInstance(run.exit.code, str)
        self.assertTrue(run.exit.code)
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.stderr, "")

    def test_5_non_sdk_error_propagates(self) -> None:
        bug = RuntimeError("bug")
        run = Run()
        with self.assertRaises(RuntimeError) as caught:
            run_example([bug], run=run)
        self.assertIs(caught.exception, bug)
        self.assertEqual(run.calls, [INIT, PROTECT])
        self.assertEqual(run.stdout, "")

    def test_6_no_error(self) -> None:
        run = run_example([])
        self.assertEqual(run.calls, [INIT, PROTECT])
        self.assertIsNone(run.exit)
        self.assertEqual(run.stdout, EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_7_missing_or_empty_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example([], key=key)
                self.assertIsNotNone(run.exit)
                assert run.exit is not None
                self.assertEqual(run.exit.code, KEY_MESSAGE)
                self.assertEqual(run.calls, [])
                self.assertEqual(run.stdout, "")


class ErrorLineTest(unittest.TestCase):
    """Cases 9 to 15 (TS-25): one error line, nothing on stdout, no model call."""

    def assert_error(self, run: Run, expected: str, calls: list[Call], wait: str = "") -> None:
        self.assertEqual(run.calls, calls)
        self.assertIsNotNone(run.exit)
        assert run.exit is not None
        # sys.exit(str) writes the string and a newline to stderr after the run.
        self.assertIsInstance(run.exit.code, str)
        self.assertEqual(run.exit.code, expected)
        self.assertEqual(run.stderr, wait)
        self.assertEqual(run.stdout, "")
        shown = run.stdout + run.stderr + str(run.exit.code)
        self.assertNotIn("Traceback", shown)
        for value in ["dummy", *PRIVATE_VALUES]:
            self.assertNotIn(value, shown)

    def api_error(self, cls: type[APIError], code: str, request_id: str) -> APIError:
        return cls(API_MESSAGES[code], code=code, request_id=request_id)

    def check_api(self, cls: type[APIError], code: str, request_id: str) -> None:
        run = run_example([self.api_error(cls, code, request_id)])
        expected = error_line(code, API_MESSAGES[code], request_id)
        self.assert_error(run, expected, [INIT, PROTECT])

    def test_9_insufficient_credit(self) -> None:
        self.check_api(InsufficientCreditError, "insufficient_credit", "req_fake_2")
        self.assertIn(TOP_UP, error_line("insufficient_credit", "m", "r"))

    def test_10_unauthorized(self) -> None:
        self.check_api(UnauthorizedError, "unauthorized", "req_fake_3")

    def test_11_text_too_long(self) -> None:
        self.check_api(TextTooLongError, "text_too_long", "req_fake_4")

    def test_12_connection_error(self) -> None:
        run = run_example([APIConnectionError("Connection reset.", may_have_run=True)])
        self.assert_error(run, CONNECTION_LINE["py"], [INIT, PROTECT])
        self.assertNotIn("request_id", CONNECTION_LINE["py"])

    def test_13_timeout_error(self) -> None:
        run = run_example([APITimeoutError("Timed out.", may_have_run=True)])
        self.assert_error(run, CONNECTION_LINE["py"], [INIT, PROTECT])

    def test_13b_connection_not_sent(self) -> None:
        message = "Could not connect to Opami Protect (ConnectError). The request was not sent."
        run = run_example([APIConnectionError(message)])
        self.assert_error(run, message, [INIT, PROTECT])
        self.assertEqual(run.calls, [INIT, PROTECT])
        shown = run.stdout + run.stderr + str(run.exit.code if run.exit else "")
        for text in ("may have run", "retry.py", "retry.mjs"):
            self.assertNotIn(text, shown)

    def test_14_rate_limit_then_402(self) -> None:
        run = run_example([
            busy(RateLimitedError, "rate_limited", 2.5),
            self.api_error(InsufficientCreditError, "insufficient_credit", "req_fake_2"),
        ])
        wait = f"rate_limited: waiting 2.5 s (request_id {REQUEST_ID})\n"
        expected = error_line("insufficient_credit", API_MESSAGES["insufficient_credit"], "req_fake_2")
        self.assert_error(run, expected, [INIT, PROTECT, ("sleep", (2.5,), {}), PROTECT], wait=wait)

    def test_15_bare_sdk_error(self) -> None:
        run = run_example([OpamiProtectError("Fake failure.")])
        self.assert_error(run, "Opami Protect error: Fake failure.", [INIT, PROTECT])


def is_name(node: ast.AST | None, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


class SourceContractTest(unittest.TestCase):
    """Case 8: the shape of python/errors.py, checked with ast and text."""

    source: str
    tree: ast.Module
    parents: dict[ast.AST, ast.AST]

    @classmethod
    def setUpClass(cls) -> None:
        cls.source = EXAMPLE.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.parents = {
            child: parent for parent in ast.walk(cls.tree) for child in ast.iter_child_nodes(parent)
        }

    def ancestors(self, node: ast.AST) -> list[ast.AST]:
        chain = []
        while node in self.parents:
            node = self.parents[node]
            chain.append(node)
        return chain

    def sleep_call(self) -> ast.Call:
        calls = [
            n for n in ast.walk(self.tree)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "sleep"
            and is_name(n.func.value, "time")
        ]
        self.assertEqual(len(calls), 1)
        return calls[0]

    def busy_handler(self) -> ast.ExceptHandler:
        handlers = [a for a in self.ancestors(self.sleep_call()) if isinstance(a, ast.ExceptHandler)]
        self.assertTrue(handlers, "time.sleep is not inside an except handler")
        return handlers[0]

    def protect_calls(self) -> list[ast.Call]:
        return [
            n for n in ast.walk(self.tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "protect"
        ]

    def test_size_and_pseudonymisation(self) -> None:
        lines = self.source.splitlines()
        self.assertLess(len(lines), 60)
        self.assertIn("pseudonymisation", "\n".join(lines[:5]))

    def test_ticket_is_the_shared_sample(self) -> None:
        values = [
            ast.literal_eval(n.value) for n in self.tree.body
            if isinstance(n, ast.Assign) and any(is_name(t, "ticket") for t in n.targets)
        ]
        self.assertEqual(values, [TICKET])

    def test_imports_and_guard(self) -> None:
        body = self.tree.body
        guards = [i for i, n in enumerate(body) if isinstance(n, ast.If)]
        self.assertTrue(guards)
        guard_at = guards[0]
        guard = body[guard_at]
        assert isinstance(guard, ast.If)
        self.assertEqual(ast.unparse(guard.test), "not os.environ.get('OPAMI_API_KEY')")
        self.assertEqual(ast.unparse(guard.body[0]), "sys.exit('Set OPAMI_API_KEY first')")

        before = [n for n in body[:guard_at] if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = []
        for node in before:
            self.assertIsInstance(node, ast.Import)
            names += [(a.name, a.asname) for a in node.names]
        self.assertEqual(sorted(names), [("os", None), ("sys", None), ("time", None)])

        after = [n for n in body[guard_at + 1:] if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertEqual(len(after), 1)
        self.assertIsInstance(after[0], ast.ImportFrom)
        assert isinstance(after[0], ast.ImportFrom)
        self.assertEqual(after[0].module, "opami_protect")
        self.assertEqual(after[0].level, 0)

    def test_sleep_waits_retry_after_of_the_busy_handler(self) -> None:
        call = self.sleep_call()
        handler = self.busy_handler()
        self.assertEqual(call.keywords, [])
        self.assertEqual(len(call.args), 1)
        arg = call.args[0]
        self.assertIsInstance(arg, ast.Attribute)
        assert isinstance(arg, ast.Attribute)
        self.assertEqual(arg.attr, "retry_after")
        self.assertIsNotNone(handler.name)
        self.assertTrue(is_name(arg.value, handler.name or ""))

    def test_no_other_sleep(self) -> None:
        sleeps = [
            n for n in ast.walk(self.tree)
            if (isinstance(n, ast.Attribute) and n.attr == "sleep")
            or (isinstance(n, ast.Name) and n.id == "sleep")
            or (isinstance(n, ast.alias) and "sleep" in (n.name, n.asname))
        ]
        self.assertEqual(len(sleeps), 1)
        self.assertNotIn("asyncio", self.source)

    def test_busy_handler_catches_both_and_has_no_number(self) -> None:
        handler = self.busy_handler()
        self.assertIsInstance(handler.type, ast.Tuple)
        assert isinstance(handler.type, ast.Tuple)
        names = [e.id for e in handler.type.elts if isinstance(e, ast.Name)]
        self.assertEqual(len(handler.type.elts), 2)
        self.assertEqual(sorted(names), ["ModelBusyError", "RateLimitedError"])
        numbers = [
            n for stmt in handler.body for n in ast.walk(stmt)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, (int, float, complex))
            and not isinstance(n.value, bool)
        ]
        self.assertEqual(numbers, [])

    def test_two_protect_calls_second_after_the_sleep(self) -> None:
        calls = sorted(self.protect_calls(), key=lambda n: (n.lineno, n.col_offset))
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertEqual(len(call.args), 1)
            self.assertTrue(is_name(call.args[0], "ticket"))
            self.assertEqual(call.keywords, [])
        handler = self.busy_handler()
        first, second = calls
        self.assertNotIn(handler, self.ancestors(first))
        self.assertIn(handler, self.ancestors(second))
        self.assertGreater(second.lineno, self.sleep_call().lineno)

    def test_enclosing_opami_protect_error_handler(self) -> None:
        handler = self.busy_handler()
        path = [handler, *self.ancestors(handler)]
        found = False
        for child, node in zip(path, path[1:]):
            if isinstance(node, ast.Try) and any(child is s or child in ast.walk(s) for s in node.body):
                found = found or any(is_name(h.type, "OpamiProtectError") for h in node.handlers)
        self.assertTrue(found, "no enclosing try catches OpamiProtectError")

    def outer_try(self) -> ast.Try:
        tries = [n for n in ast.walk(self.tree) if isinstance(n, ast.Try)]
        outer = [t for t in tries if not any(isinstance(a, ast.Try) for a in self.ancestors(t))]
        self.assertEqual(len(outer), 1)
        return outer[0]

    def test_16_four_handlers_in_order(self) -> None:
        handlers = self.outer_try().handlers
        self.assertEqual(len(handlers), 4)
        self.assertTrue(is_name(handlers[0].type, "InsufficientCreditError"))
        conn = handlers[1].type
        self.assertIsInstance(conn, ast.Tuple)
        assert isinstance(conn, ast.Tuple)
        self.assertEqual(
            sorted(e.id for e in conn.elts if isinstance(e, ast.Name)),
            ["APIConnectionError", "APITimeoutError"],
        )
        self.assertEqual(len(conn.elts), 2)
        self.assertTrue(is_name(handlers[2].type, "APIError"))
        self.assertTrue(is_name(handlers[3].type, "OpamiProtectError"))
        for handler in handlers:
            self.assertEqual(len(handler.body), 1)
            stmt = handler.body[0]
            self.assertIsInstance(stmt, ast.Expr)
            assert isinstance(stmt, ast.Expr)
            call = stmt.value
            self.assertIsInstance(call, ast.Call)
            assert isinstance(call, ast.Call)
            self.assertEqual(ast.unparse(call.func), "sys.exit")
            names = {n.id for n in ast.walk(handler) if isinstance(n, ast.Name)}
            self.assertFalse(names & {"ticket", "result", "os", "client"}, names)

    def test_16_fixed_strings_appear(self) -> None:
        self.assertIn("Top up at console.opami.ai", self.source)
        self.assertIn(CONNECTION_LINE["py"], self.source)

    def test_banned_tokens(self) -> None:
        banned = (
            "idempotency_key", "max_retries", "timeout=", "api_key", "base_url",
            "OPAMI_BASE_URL", "output=", "replace",
        )
        for token in banned:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)


if __name__ == "__main__":
    unittest.main()
