"""Contract test for js/exclude.mjs (TS-20 Testing point 2, R-20).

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

import exclude_fakes as fx  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "js" / "exclude.mjs"
REGISTER = Path(__file__).resolve().parent / "fixtures" / "exclude_example" / "js" / "register.mjs"
KEY_MESSAGE = "Set OPAMI_API_KEY first"
GUARD = (
    "if (!process.env.OPAMI_API_KEY) {\n"
    '  console.error("Set OPAMI_API_KEY first");\n'
    "  process.exit(1);\n"
    "}\n"
)
IMPORT = 'import { OpamiProtect } from "opami-protect";'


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
    def __init__(self, code: int, stdout: str, stderr: str, records: list[dict[str, Any]]):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.records = records

    def calls(self, name: str) -> list[dict[str, Any]]:
        return [r for r in self.records if r["call"] == name]


def run_example(key: str | None = "dummy", throw: bool = False) -> Run:
    env = {k: v for k, v in os.environ.items() if k not in ("NODE_OPTIONS", "OPAMI_API_KEY")}
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "record.jsonl"
        env["FAKE_RECORD"] = str(record)
        env["FAKE_PROTECT_RESULT"] = json.dumps(
            {
                "text": fx.PLACEHOLDER_TEXT,
                "placeholders": fx.PLACEHOLDERS,
                "detections": fx.DETECTIONS,
            }
        )
        if throw:
            env["FAKE_PROTECT_THROW"] = "1"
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


class RunTest(NodeCase):
    def test_1_request(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.records[0], {"call": "OpamiProtect", "args": []})
        protects = run.calls("protect")
        self.assertTrue(protects)
        self.assertEqual(protects[0]["args"], [fx.TICKET, {"exclude": ["organization"]}])

    def test_2_what_the_model_got(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        restores = run.calls("restore")
        self.assertTrue(restores)
        self.assertEqual(restores[0]["args"], [fx.STAND_IN_SENTENCE + fx.PLACEHOLDER_TEXT])

    def test_3_printed_output(self) -> None:
        run = run_example()
        self.assertEqual(run.code, 0, run.stderr)
        self.assertTrue(run.stdout.startswith(fx.EXPECTED_PREFIX), run.stdout)
        self.assertIsNone(re.search(fx.TOKEN_RE, fx.ANSWER_BLOCK))
        self.assertIn(fx.VISIBLE, fx.ANSWER_BLOCK)
        for _, value in fx.HIDDEN:
            self.assertIn(value, fx.ANSWER_BLOCK)

    def test_4_missing_or_empty_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example(key=key)
                self.assertEqual(run.code, 1)
                self.assertEqual(run.stderr.removesuffix("\n"), KEY_MESSAGE)
                self.assertEqual(run.stdout, "")
                self.assertEqual(run.records, [])

    def test_5_sdk_error(self) -> None:
        run = run_example(throw=True)
        self.assertNotEqual(run.code, 0)
        self.assertNotIn("Answer:", run.stdout)
        self.assertEqual(run.calls("restore"), [])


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

    def test_imports_and_guard(self) -> None:
        imports = [ln for ln in self.lines if re.match(r"\s*import\b", ln)]
        self.assertEqual(imports, [IMPORT])
        at = self.source.index(IMPORT) + len(IMPORT)
        self.assertTrue(self.source[at:].lstrip("\n").startswith(GUARD))

    def test_ticket_is_the_shared_sample(self) -> None:
        match = re.search(r"const ticket =\n((?:  \".*\"(?: \+|;)\n){3})", self.source)
        assert match is not None
        parts = re.findall(r'^  "(.*)"(?: \+|;)$', match.group(1), re.M)
        self.assertEqual(len(parts), 3)
        self.assertEqual("".join(json.loads(f'"{p}"') for p in parts), fx.TICKET)

    def test_banned_words(self) -> None:
        for word in ("apiKey", "baseURL", "OPAMI_BASE_URL", "output:", "replace"):
            self.assertNotIn(word, self.source)

    def test_one_protect_call(self) -> None:
        pattern = r'\.protect\(ticket,\s*\{\s*exclude:\s*\["organization"\]\s*\}\)'
        self.assertEqual(len(re.findall(pattern, self.source)), 1)
        code = [ln for ln in self.lines if not ln.strip().startswith("//")]
        self.assertEqual(len(re.findall(r"\.protect\(", "\n".join(code))), 1)

    def test_typo_comment_line(self) -> None:
        comments = [i for i, ln in enumerate(self.lines)
                    if ln.lstrip().startswith("//") and ".protect(" in ln]
        self.assertEqual(len(comments), 1)
        first = next(i for i, ln in enumerate(self.lines)
                     if not ln.lstrip().startswith("//") and ".protect(" in ln)
        self.assertEqual(comments[0], first + 1)
        line = self.lines[comments[0]]
        self.assertIn('exclude: ["organisation"]', line)
        self.assertIn("UnknownCategoryError", line)
        self.assertIn("unknown_category", line)

    def test_step_3_shape(self) -> None:
        pattern = r'callModel\("Draft a short reply to this ticket:\\n" \+ result\.text\)'
        self.assertEqual(len(re.findall(pattern, self.source)), 1)

    def test_stand_in_shape(self) -> None:
        match = re.search(
            r'^function callModel\(prompt\) \{\n(?:  //.*\n)*'
            r'  return ("(?:[^"\\\n]|\\.)*") \+ prompt\.slice\(prompt\.indexOf\("\\n"\) \+ 1\);\n\}$',
            self.source,
            re.M,
        )
        assert match is not None
        self.assertEqual(json.loads(match.group(1)), fx.STAND_IN_SENTENCE)

    def test_billed_in_full_comment_on_one_line(self) -> None:
        start = self.lines.index("// 1. Send text")
        end = next(i for i, ln in enumerate(self.lines) if ".protect(" in ln)
        self.assertLess(start, end)
        between = self.lines[start + 1:end]
        self.assertTrue(
            [ln for ln in between if ln.startswith("//") and "billed in full" in ln], between
        )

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


if __name__ == "__main__":
    unittest.main()
