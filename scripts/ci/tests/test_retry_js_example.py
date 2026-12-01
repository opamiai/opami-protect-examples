"""Contract test for js/retry.mjs (TS-23 Testing point 2, R-23).

Runs the real example under Node with only a resolve hook that maps
`opami-protect` to a fake. No network, no SDK install.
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

import retry_fakes as fx  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "js" / "retry.mjs"
REGISTER = Path(__file__).resolve().parent / "fixtures" / "retry_example" / "js" / "register.mjs"
KEY_MESSAGE = "Set OPAMI_API_KEY first"
IMPORT = (
    'import { APIConnectionError, APITimeoutError, IdempotencyKeyReusedError, '
    'OpamiProtect } from "opami-protect";'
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
    return "\n".join(keep)


class Run:
    def __init__(self, code: int, stdout: str, stderr: str, raw_stderr: str,
                 records: list[dict[str, Any]], has_record: bool):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.raw_stderr = raw_stderr
        self.records = records
        self.has_record = has_record

    @property
    def protects(self) -> list[dict[str, Any]]:
        return [r for r in self.records if r["call"] == "protect"]

    @property
    def keys(self) -> list[str]:
        return [r["args"][1]["idempotencyKey"] for r in self.protects]


def run_example(script: list[str], key: str | None = "dummy") -> Run:
    env = {
        k: v for k, v in os.environ.items()
        if k not in ("NODE_OPTIONS", "OPAMI_API_KEY", "FAKE_RECORD", "FAKE_SCRIPT", "PYTHONPATH")
    }
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "record.jsonl"
        env["FAKE_RECORD"] = str(record)
        env["FAKE_SCRIPT"] = json.dumps(script)
        if key is not None:
            env["OPAMI_API_KEY"] = key
        proc = subprocess.run(
            ["node", "--import", str(REGISTER), "js/retry.mjs"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        exists = record.exists()
        text = record.read_text(encoding="utf-8") if exists else ""
        records = [json.loads(line) for line in text.splitlines() if line.strip()]
    return Run(proc.returncode, proc.stdout, strip_warnings(proc.stderr), proc.stderr,
              records, exists)


class NodeCase(unittest.TestCase):
    def setUp(self) -> None:
        if not NODE_OK:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("node >= 22.15 is required in CI")
            self.skipTest("node >= 22.15 not available")

    def assert_same_key(self, run: Run, count: int) -> None:
        self.assertEqual(len(run.protects), count, run.raw_stderr)
        for call in run.protects:
            self.assertEqual(len(call["args"]), 2)
            self.assertEqual(call["args"][0], fx.TICKET)
            self.assertEqual(set(call["args"][1]), {"idempotencyKey"})
        keys = run.keys
        self.assertEqual(len(set(keys)), 1)
        self.assertRegex(keys[0], fx.KEY_RE)


class RunTest(NodeCase):
    def test_1_ok(self) -> None:
        run = run_example(["ok"])
        self.assertEqual(run.records[0], {"call": "OpamiProtect", "args": []})
        self.assert_same_key(run, 1)
        self.assertEqual(run.code, 0, run.raw_stderr)
        self.assertEqual(run.stdout, fx.EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_2_drop_then_ok(self) -> None:
        run = run_example(["drop", "ok"])
        self.assert_same_key(run, 2)
        self.assertEqual(run.code, 0, run.raw_stderr)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n" + fx.EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_3_timeout_then_ok(self) -> None:
        run = run_example(["timeout", "ok"])
        self.assert_same_key(run, 2)
        self.assertEqual(run.code, 0, run.raw_stderr)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n" + fx.EXPECTED_STEPS)
        self.assertEqual(run.stderr, "")

    def test_4_drop_then_reused(self) -> None:
        run = run_example(["drop", "reused"])
        self.assert_same_key(run, 2)
        self.assertEqual(run.code, 1)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n")
        self.assertEqual(run.raw_stderr, fx.REUSED_MESSAGE + "\n")

    def test_5_drop_then_drop(self) -> None:
        run = run_example(["drop", "drop"])
        self.assert_same_key(run, 2)
        self.assertNotEqual(run.code, 0)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n")

    def test_6_drop_then_credit(self) -> None:
        run = run_example(["drop", "credit"])
        self.assert_same_key(run, 2)
        self.assertNotEqual(run.code, 0)
        self.assertIn("InsufficientCreditError", run.raw_stderr)
        self.assertEqual(run.stdout, fx.RETRY_LINE + "\n")

    def test_7_first_call_errors_are_not_retried(self) -> None:
        for script in (["credit"], ["reused"]):
            with self.subTest(script=script):
                run = run_example(script)
                self.assertEqual(len(run.protects), 1)
                self.assertNotEqual(run.code, 0)
                self.assertEqual(run.stdout, "")

    def test_8_fresh_key_per_run(self) -> None:
        a = run_example(["ok"]).keys
        b = run_example(["ok"]).keys
        self.assertEqual(len(a), 1)
        self.assertEqual(len(b), 1)
        self.assertNotEqual(a[0], b[0])

    def test_9_missing_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(["ok"], key=key)
                self.assertEqual(run.code, 1)
                err = run.raw_stderr.replace("\r\n", "\n")
                if err.endswith("\n"):
                    err = err[:-1]
                self.assertEqual(err, KEY_MESSAGE)
                self.assertEqual(run.stdout, "")
                self.assertFalse(run.has_record)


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

    def test_import_before_guard(self) -> None:
        imports = [ln for ln in self.lines if re.match(r"\s*import\b", ln)]
        self.assertEqual(imports, [IMPORT])
        self.assertLess(self.source.index(IMPORT), self.source.index("process.env.OPAMI_API_KEY"))

    def test_ticket_is_the_shared_sample(self) -> None:
        match = re.search(r"const ticket =\n((?:  \".*\"(?: \+|;)\n){3})", self.source)
        assert match is not None
        parts = re.findall(r'^  "(.*)"(?: \+|;)$', match.group(1), re.M)
        self.assertEqual(len(parts), 3)
        self.assertEqual("".join(json.loads(f'"{p}"') for p in parts), fx.TICKET)

    def test_banned_words(self) -> None:
        for word in ("apiKey", "baseURL", "OPAMI_BASE_URL", "output:", "replace", "exclude",
                     "while (", "for ("):
            self.assertNotIn(word, self.source)

    def test_key_once_before_step_1(self) -> None:
        line = 'const key = "ticket-2041-" + crypto.randomUUID();'
        self.assertEqual(self.lines.count(line), 1)
        self.assertEqual(self.source.count("randomUUID"), 1)
        self.assertLess(self.lines.index(line), self.lines.index("// 1. Send text"))

    def test_two_protect_calls(self) -> None:
        pattern = r"\.protect\(ticket, \{ idempotencyKey: key \}\)"
        self.assertEqual(len(re.findall(pattern, self.source)), 2)
        self.assertEqual(len(re.findall(r"\.protect\(", self.source)), 2)

    def test_409_is_caught_after_second_protect(self) -> None:
        hits = [m.start() for m in re.finditer(r"instanceof IdempotencyKeyReusedError", self.source)]
        self.assertEqual(len(hits), 1)
        protects = [m.start() for m in re.finditer(r"\.protect\(", self.source)]
        self.assertGreater(hits[0], protects[1])

    def test_strings_and_exit(self) -> None:
        self.assertIn(fx.RETRY_LINE, self.source)
        self.assertIn(fx.REUSED_MESSAGE, self.source)
        at = next(i for i, ln in enumerate(self.lines) if fx.REUSED_MESSAGE in ln)
        self.assertTrue(any("process.exit(1);" in ln for ln in self.lines[at:at + 3]))

    def test_comment_phrases(self) -> None:
        start = self.lines.index("// 1. Send text")
        first = next(i for i, ln in enumerate(self.lines) if ".protect(" in ln)
        head = [ln for ln in self.lines[start + 1:first] if ln.lstrip().startswith("//")]
        for phrase in ("429 and 503", "one key per call"):
            self.assertEqual(sum(phrase in ln for ln in head), 1, phrase)
        at = next(i for i, ln in enumerate(self.lines) if "instanceof IdempotencyKeyReusedError" in ln)
        block = [ln for ln in self.lines[at + 1:at + 4] if ln.lstrip().startswith("//")]
        self.assertEqual(
            sum("loses the first result" in ln and "keeps nothing" in ln for ln in block), 1)

    def test_step_3_and_4_shape(self) -> None:
        pattern = r'callModel\("Draft a short reply to this ticket:\\n" \+ result\.text\)'
        self.assertEqual(len(re.findall(pattern, self.source)), 1)
        self.assertIn('console.log("Answer:", result.restore(answer));', self.source)
        match = re.search(
            r'^function callModel\(prompt\) \{\n(?:  //.*\n)*'
            r'  return ("(?:[^"\\\n]|\\.)*") \+ prompt\.slice\(prompt\.indexOf\("\\n"\) \+ 1\);\n\}$',
            self.source,
            re.M,
        )
        assert match is not None
        self.assertEqual(json.loads(match.group(1)), fx.STAND_IN_SENTENCE)

    def test_markers_once_in_order(self) -> None:
        markers = [
            "// 1. Send text", "// 2. Get badges back", "// 3. Call your model",
            "// 4. Put real details back",
        ]
        positions = []
        for marker in markers:
            hits = [i for i, ln in enumerate(self.lines) if ln == marker]
            self.assertEqual(len(hits), 1, marker)
            positions.append(hits[0])
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(len([ln for ln in self.lines if re.match(r"\s*// \d", ln)]), 4)
        for i, ln in enumerate(self.lines):
            if ".protect(" in ln or fx.RETRY_LINE in ln or fx.REUSED_MESSAGE in ln:
                self.assertTrue(positions[0] < i < positions[1], ln)


if __name__ == "__main__":
    unittest.main()
