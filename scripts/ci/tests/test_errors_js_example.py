"""Contract test for js/errors.mjs (TS-24 Testing point 2, R-24).

Runs the real example under Node with one resolve hook that maps
`opami-protect` and `node:timers/promises` to fakes. No network, no SDK
install, nothing waits.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import errors_fakes as fx  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "js" / "errors.mjs"
REGISTER = Path(__file__).resolve().parent / "fixtures" / "errors_example" / "js" / "register.mjs"
KEY_MESSAGE = "Set OPAMI_API_KEY first"
SLEEP_IMPORT = 'import { setTimeout as sleep } from "node:timers/promises";'
GUARD = (
    "if (!process.env.OPAMI_API_KEY) {\n"
    '  console.error("Set OPAMI_API_KEY first");\n'
    "  process.exit(1);\n"
    "}\n"
)


def node_ok() -> bool:
    node = shutil.which("node")
    if node is None:
        return False
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout
        major, minor = (int(x) for x in out.strip().lstrip("v").split(".")[:2])
    except (OSError, ValueError):
        return False
    return (major, minor) >= (22, 15)


NODE_OK = node_ok()


def strip_warnings(stderr: str) -> str:
    keep = [
        line
        for line in stderr.splitlines()
        if not re.match(r"^\(node:\d+\) ", line) and "node --trace-warnings" not in line
    ]
    return "".join(line + "\n" for line in keep)


class Run:
    def __init__(self, code: int, stdout: str, stderr: str, records: list[dict[str, Any]]):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.records = records

    def calls(self, name: str) -> list[dict[str, Any]]:
        return [r for r in self.records if r["call"] == name]

    def sequence(self) -> list[tuple[str, list[Any]]]:
        return [(r["call"], r["args"]) for r in self.records]


def fail(
    cls: str,
    code: str | None,
    message: str,
    retry_after: float | None = None,
    request_id: str = fx.REQUEST_ID,
    may_have_run: bool = False,
) -> dict[str, Any]:
    return {
        "class": cls,
        "code": code,
        "message": message,
        "request_id": request_id,
        "retry_after": retry_after,
        "may_have_run": may_have_run,
    }


def busy(cls: str, code: str, retry_after: float) -> dict[str, Any]:
    return fail(cls, code, "Too many requests.", retry_after)


def run_example(fails: list[dict[str, Any]], key: str | None = "dummy") -> Run:
    env = {k: v for k, v in os.environ.items() if k not in ("NODE_OPTIONS", "OPAMI_API_KEY")}
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "record.jsonl"
        env["FAKE_RECORD"] = str(record)
        env["FAKE_FAIL"] = json.dumps(fails)
        env["FAKE_PROTECT_RESULT"] = json.dumps(
            {
                "text": fx.PLACEHOLDER_TEXT,
                "placeholders": fx.PLACEHOLDERS,
                "detections": fx.DETECTIONS,
                "request_id": fx.REQUEST_ID,
            }
        )
        if key is not None:
            env["OPAMI_API_KEY"] = key
        proc = subprocess.run(
            ["node", "--import", str(REGISTER), str(EXAMPLE.relative_to(ROOT))],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        text = record.read_text(encoding="utf-8") if record.exists() else ""
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    return Run(proc.returncode, proc.stdout, strip_warnings(proc.stderr), records)


class NodeCase(unittest.TestCase):
    def setUp(self) -> None:
        if not NODE_OK:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("node >= 22.15 is required in CI")
            self.skipTest("node >= 22.15 not available")


INIT: tuple[str, list[Any]] = ("OpamiProtect", [])
PROTECT: tuple[str, list[Any]] = ("protect", [fx.TICKET])


class RateLimitBranchTest(NodeCase):
    def assert_waited_and_succeeded(self, error: dict[str, Any], ms: int) -> None:
        run = run_example([error])
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.sequence(), [INIT, PROTECT, ("sleep", [ms]), PROTECT])
        self.assertEqual(run.stdout, fx.EXPECTED_STEPS)
        lines = run.stderr.splitlines()
        self.assertEqual(len(lines), 1, run.stderr)
        for part in (error["code"], str(error["retry_after"]), fx.REQUEST_ID):
            self.assertIn(part, lines[0])

    def test_1_rate_limited_waits_2_5(self) -> None:
        self.assert_waited_and_succeeded(busy("RateLimitedError", "rate_limited", 2.5), 2500)

    def test_2_rate_limited_waits_7(self) -> None:
        self.assert_waited_and_succeeded(busy("RateLimitedError", "rate_limited", 7), 7000)

    def test_3_model_busy_waits_3(self) -> None:
        self.assert_waited_and_succeeded(busy("ModelBusyError", "model_busy", 3), 3000)

    def test_4_busy_twice_exits_without_third_call(self) -> None:
        run = run_example(
            [
                busy("RateLimitedError", "rate_limited", 2.5),
                busy("RateLimitedError", "rate_limited", 2.5),
            ]
        )
        self.assertEqual(run.code, 1)
        self.assertEqual(run.sequence(), [INIT, PROTECT, ("sleep", [2500]), PROTECT])
        self.assertEqual(run.stdout, "")
        lines = run.stderr.splitlines()
        self.assertEqual(len(lines), 2, run.stderr)
        self.assertTrue(all(line.strip() for line in lines))
        for part in ("rate_limited", "2.5", fx.REQUEST_ID):
            self.assertIn(part, lines[0])


class OtherOutcomesTest(NodeCase):
    def test_5_other_error_first_exits_without_wait(self) -> None:
        run = run_example([fail("APIError", "unauthorized", "Missing or invalid credentials.")])
        self.assertEqual(run.code, 1)
        self.assertEqual(run.sequence(), [INIT, PROTECT])
        self.assertEqual(run.stdout, "")
        lines = run.stderr.splitlines()
        self.assertEqual(len(lines), 1, run.stderr)
        self.assertTrue(lines[0].strip())

    def test_5_non_sdk_error_is_rethrown(self) -> None:
        run = run_example([fail("Error", None, "bug")])
        self.assertNotEqual(run.code, 0)
        self.assertEqual(run.sequence(), [INIT, PROTECT])
        self.assertEqual(run.stdout, "")
        self.assertNotIn("Opami Protect error", run.stderr)

    def test_6_no_error(self) -> None:
        run = run_example([])
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.sequence(), [INIT, PROTECT])
        self.assertEqual(run.stdout, fx.EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_7_missing_or_empty_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example([], key=key)
                self.assertEqual(run.code, 1)
                self.assertEqual(run.stderr.replace("\r\n", "\n").removesuffix("\n"), KEY_MESSAGE)
                self.assertEqual(run.stdout, "")
                self.assertEqual(run.records, [])


class ErrorLineTest(NodeCase):
    """Cases 9 to 15 (TS-25): one error line, nothing on stdout, no model call."""

    def assert_error(self, run: Run, expected: str, sequence: list[Any]) -> None:
        self.assertEqual(run.code, 1, run.stderr)
        self.assertEqual(run.sequence(), sequence)
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.stderr.replace("\r\n", "\n"), expected + "\n")
        shown = run.stdout + run.stderr
        self.assertNotIn("Traceback", shown)
        for value in ["dummy", *fx.PRIVATE_VALUES]:
            self.assertNotIn(value, shown)

    def check_api(self, cls: str, code: str, request_id: str) -> None:
        message = fx.API_MESSAGES[code]
        run = run_example([fail(cls, code, message, request_id=request_id)])
        self.assert_error(run, fx.error_line(code, message, request_id), [INIT, PROTECT])

    def test_9_insufficient_credit(self) -> None:
        self.check_api("InsufficientCreditError", "insufficient_credit", "req_fake_2")
        self.assertIn(fx.TOP_UP, fx.error_line("insufficient_credit", "m", "r"))

    def test_10_unauthorized(self) -> None:
        self.check_api("UnauthorizedError", "unauthorized", "req_fake_3")

    def test_11_text_too_long(self) -> None:
        self.check_api("TextTooLongError", "text_too_long", "req_fake_4")

    def test_12_connection_error(self) -> None:
        run = run_example([fail("APIConnectionError", None, "Connection reset.", may_have_run=True)])
        self.assert_error(run, fx.CONNECTION_LINE["js"], [INIT, PROTECT])
        self.assertNotIn("request_id", fx.CONNECTION_LINE["js"])

    def test_13_timeout_error(self) -> None:
        run = run_example([fail("APITimeoutError", None, "Timed out.", may_have_run=True)])
        self.assert_error(run, fx.CONNECTION_LINE["js"], [INIT, PROTECT])

    def test_13b_connection_not_sent(self) -> None:
        message = "Could not connect to Opami Protect (ConnectError). The request was not sent."
        run = run_example([fail("APIConnectionError", None, message)])
        self.assert_error(run, message, [INIT, PROTECT])
        self.assertEqual(len(run.calls("protect")), 1)
        for text in ("may have run", "retry.py", "retry.mjs"):
            self.assertNotIn(text, run.stdout + run.stderr)

    def test_14_rate_limit_then_402(self) -> None:
        message = fx.API_MESSAGES["insufficient_credit"]
        run = run_example([
            busy("RateLimitedError", "rate_limited", 2.5),
            fail("InsufficientCreditError", "insufficient_credit", message, request_id="req_fake_2"),
        ])
        wait = f"rate_limited: waiting 2.5 s (request_id {fx.REQUEST_ID})\n"
        line = fx.error_line("insufficient_credit", message, "req_fake_2")
        self.assertEqual(run.code, 1, run.stderr)
        self.assertEqual(run.sequence(), [INIT, PROTECT, ("sleep", [2500]), PROTECT])
        self.assertEqual(run.stdout, "")
        self.assertEqual(run.stderr.replace("\r\n", "\n"), wait + line + "\n")
        for value in ["dummy", *fx.PRIVATE_VALUES]:
            self.assertNotIn(value, run.stdout + run.stderr)

    def test_15_bare_sdk_error(self) -> None:
        run = run_example([fail("OpamiProtectError", None, "Fake failure.")])
        self.assert_error(run, "Opami Protect error: Fake failure.", [INIT, PROTECT])


class SourceContractTest(unittest.TestCase):
    """Case 8: the shape of js/errors.mjs, checked with regexes."""

    source: str
    lines: list[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.source = EXAMPLE.read_text(encoding="utf-8")
        cls.lines = cls.source.splitlines()

    def test_size_and_pseudonymisation(self) -> None:
        self.assertLess(len(self.lines), 60)
        self.assertIn("pseudonymisation", "\n".join(self.lines[:5]))

    def test_ticket_is_the_shared_sample(self) -> None:
        match = re.search(r"const ticket =\n((?:  \".*\"(?: \+|;)\n){3})", self.source)
        assert match is not None
        parts = re.findall(r'^  "(.*)"(?: \+|;)$', match.group(1), re.M)
        self.assertEqual(len(parts), 3)
        self.assertEqual("".join(json.loads(f'"{p}"') for p in parts), fx.TICKET)

    def test_imports_and_guard(self) -> None:
        self.assertEqual(self.source.count(SLEEP_IMPORT), 1)
        self.assertEqual(len(re.findall(r"\bsetTimeout\b", self.source)), 1)
        sdk = re.search(r'^import \{([^}]*)\} from "opami-protect";$', self.source, re.M)
        assert sdk is not None
        names = {n.strip() for n in sdk.group(1).split(",")}
        self.assertTrue({"RateLimitedError", "ModelBusyError", "OpamiProtectError"} <= names)
        imports = [ln for ln in self.lines if re.match(r"\s*import\b", ln)]
        self.assertEqual(len(imports), 2)
        end = max(self.source.index(ln) + len(ln) for ln in imports)
        end = max(end, sdk.end())
        self.assertTrue(self.source[end:].lstrip("\n").startswith(GUARD))

    def test_sleep_waits_retry_after_of_the_busy_catch(self) -> None:
        sleeps = re.findall(r"await sleep\((\w+)\.retryAfter \* 1000\)", self.source)
        self.assertEqual(len(sleeps), 1)
        var = sleeps[0]
        pattern = (
            r"catch \(" + var + r"\) \{\n\s*if \(!\(" + var + r" instanceof (\w+) \|\| "
            + var + r" instanceof (\w+)\)\) throw " + var + r";"
        )
        match = re.search(pattern, self.source)
        assert match is not None
        self.assertEqual(sorted(match.groups()), ["ModelBusyError", "RateLimitedError"])
        block = self.source[match.end():]
        self.assertLess(block.index("await sleep("), block.index("client.protect(ticket)"))

    def test_16_error_ladder(self) -> None:
        sdk = re.search(r'^import \{([^}]*)\} from "opami-protect";$', self.source, re.M)
        assert sdk is not None
        names = {n.strip() for n in sdk.group(1).split(",")}
        self.assertTrue(
            {"InsufficientCreditError", "APIConnectionError", "APITimeoutError", "APIError",
             "RateLimitedError", "ModelBusyError", "OpamiProtect", "OpamiProtectError"} <= names
        )
        start = self.source.rindex("} catch (err) {", 0, self.source.index("// 2. Get badges back"))
        block = self.source[start:self.source.index("// 2. Get badges back")].rstrip()
        self.assertTrue(block.endswith("process.exit(1);\n}"), block)
        body = block[len("} catch (err) {"):-1]
        order = [
            "instanceof InsufficientCreditError",
            "instanceof APIConnectionError || err instanceof APITimeoutError",
            "instanceof APIError",
        ]
        positions = [body.index(o) for o in order]
        self.assertEqual(positions, sorted(positions))
        for token in ("ticket", "result", "process.env", "client"):
            self.assertNotIn(token, body)
        self.assertIn(fx.CONNECTION_LINE["js"], self.source)
        self.assertLess(len(self.lines), 60)

    def test_two_protect_calls(self) -> None:
        self.assertEqual(len(re.findall(r"client\.protect\(ticket\)", self.source)), 2)
        self.assertNotIn("protect(ticket,", self.source)

    def test_a_catch_tests_opami_protect_error(self) -> None:
        self.assertRegex(
            self.source, r"catch \((\w+)\) \{\n\s*if \(!\(\1 instanceof OpamiProtectError\)\) throw \1;"
        )

    def test_banned_tokens(self) -> None:
        banned = (
            "idempotencyKey", "maxRetries", "timeout:", "apiKey", "baseURL",
            "OPAMI_BASE_URL", "output:", "replace",
        )
        for token in banned:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)

    def test_four_markers_once_in_order(self) -> None:
        markers = [
            "// 1. Send text", "// 2. Get badges back", "// 3. Call your model",
            "// 4. Put real details back",
        ]
        positions = []
        for marker in markers:
            hits = [i for i, ln in enumerate(self.lines) if ln.startswith(marker)]
            self.assertEqual(len(hits), 1, marker)
            positions.append(hits[0])
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(len([ln for ln in self.lines if re.match(r"// \d\.", ln)]), 4)

    def test_stand_in_shape(self) -> None:
        match = re.search(
            r'^function callModel\(prompt\) \{\n(?:  //.*\n)*'
            r'  return ("(?:[^"\\\n]|\\.)*") \+ prompt\.slice\(prompt\.indexOf\("\\n"\) \+ 1\);\n\}$',
            self.source,
            re.M,
        )
        assert match is not None
        self.assertEqual(json.loads(match.group(1)), fx.STAND_IN_SENTENCE)


if __name__ == "__main__":
    unittest.main()
