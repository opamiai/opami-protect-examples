"""Contract test for js/claude-roundtrip.mjs (R-18, TS-18 Testing point 2)."""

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

import openai_fakes as fk  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "js" / "claude-roundtrip.mjs"
REGISTER = Path(__file__).resolve().parent / "fixtures" / "claude_roundtrip_js" / "register.mjs"
OPAMI_GUARD = (
    "if (!process.env.OPAMI_API_KEY) {\n"
    '  console.error("Set OPAMI_API_KEY first");\n'
    "  process.exit(1);\n"
    "}\n"
)
ANTHROPIC_GUARD = (
    "if (!process.env.ANTHROPIC_API_KEY) {\n"
    '  console.error("Set ANTHROPIC_API_KEY first");\n'
    "  process.exit(1);\n"
    "}\n"
)
IMPORTS = 'import Anthropic from "@anthropic-ai/sdk";\nimport { OpamiProtect } from "opami-protect";\n'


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


OK_ENV: dict[str, str | None] = {"OPAMI_API_KEY": "dummy", "ANTHROPIC_API_KEY": "dummy"}
THINKING = {"type": "thinking", "thinking": "", "signature": "dummy"}


class Run:
    def __init__(self, code: int, stdout: str, stderr: str, records: list[dict[str, Any]]):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.records = records


def run_example(
    env: dict[str, str | None],
    throw: bool = False,
    stop_reason: str | None = None,
    content: list[dict[str, str]] | None = None,
) -> Run:
    full = {k: v for k, v in os.environ.items() if k not in ("NODE_OPTIONS", "OPAMI_CI_RECORD_DIR")}
    for key in ("OPAMI_API_KEY", "ANTHROPIC_API_KEY"):
        full.pop(key, None)
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "record.jsonl"
        full["FAKE_RECORD"] = str(record)
        full["FAKE_PROTECT_RESULT"] = json.dumps(
            {
                "text": fk.PLACEHOLDER_TEXT,
                "placeholders": fk.PLACEHOLDERS,
                "detections": fk.DETECTIONS,
            }
        )
        if throw:
            full["FAKE_PROTECT_THROW"] = "1"
        if stop_reason is not None:
            full["FAKE_STOP_REASON"] = stop_reason
        if content is not None:
            full["FAKE_CONTENT_JSON"] = json.dumps(content)
        for key, value in env.items():
            if value is not None:
                full[key] = value
        proc = subprocess.run(
            ["node", "--import", str(REGISTER), str(EXAMPLE.relative_to(ROOT))],
            cwd=ROOT,
            env=full,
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


class RoundTripTest(NodeCase):
    def test_calls_and_order(self) -> None:
        run = run_example(OK_ENV)
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(
            [r["call"] for r in run.records], ["OpamiProtect", "Anthropic", "protect", "create"]
        )
        self.assertEqual(run.records[0]["args"], [])
        self.assertEqual(run.records[1]["args"], [])
        self.assertEqual(run.records[2]["args"], [fk.TICKET])

    def test_messages_request_has_only_badged_text(self) -> None:
        run = run_example(OK_ENV)
        args = run.records[-1]["args"]
        self.assertEqual(len(args), 1)
        body = args[0]
        self.assertEqual(set(body), {"model", "max_tokens", "messages"})
        self.assertEqual(body["model"], "claude-haiku-5-5")
        self.assertEqual(body["max_tokens"], 16000)
        self.assertEqual(
            body["messages"],
            [{"role": "user", "content": fk.INSTRUCTION + fk.PLACEHOLDER_TEXT}],
        )
        dumped = json.dumps(body, ensure_ascii=False)
        self.assertIn(fk.PLACEHOLDER_TEXT, dumped)
        for original in fk.ORIGINALS:
            self.assertNotIn(original, dumped, f"original sent to Claude: {original!r}")

    def test_printed_answer_is_restored(self) -> None:
        run = run_example(OK_ENV)
        lines = run.stdout.splitlines()
        self.assertEqual(len(lines), 2, run.stdout)
        self.assertEqual(lines[0], "Sent to Claude: " + fk.PLACEHOLDER_TEXT)
        expected = fk.restore(fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT))
        self.assertEqual(lines[1], "Answer: " + expected)
        self.assertIsNone(re.search(r"\[[^\W\d]+_[1-9]\d*\]", lines[1]))
        for p in fk.PLACEHOLDERS:
            self.assertIn(p["text"], lines[1])

    def test_thinking_block_is_skipped(self) -> None:
        run = run_example(OK_ENV)
        # The default fake puts a thinking block first; its empty text must not show.
        expected = fk.restore(fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT))
        self.assertEqual(run.stdout.splitlines()[-1], "Answer: " + expected)

    def test_several_text_blocks_are_joined(self) -> None:
        content = [
            THINKING,
            {"type": "text", "text": "Reply: "},
            {"type": "text", "text": "[PERSON_1]"},
        ]
        run = run_example(OK_ENV, content=content)
        self.assertEqual(run.stdout.splitlines()[-1], "Answer: Reply: Ana Silva")

    def test_stop_reasons(self) -> None:
        for reason in ("refusal", "max_tokens"):
            with self.subTest(reason=reason):
                run = run_example(OK_ENV, stop_reason=reason)
                self.assertEqual(run.code, 1)
                self.assertEqual(run.stderr, f"Claude stopped early: {reason}")
                self.assertNotIn("Answer:", run.stdout)

    def test_missing_keys(self) -> None:
        cases = [
            ("OPAMI_API_KEY", None),
            ("OPAMI_API_KEY", ""),
            ("ANTHROPIC_API_KEY", None),
            ("ANTHROPIC_API_KEY", ""),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                env = dict(OK_ENV)
                env[key] = value
                if value is None:
                    env.pop(key)
                run = run_example(env)
                self.assertEqual(run.code, 1)
                self.assertEqual(run.stderr, f"Set {key} first")
                self.assertEqual(run.records, [])

    def test_opami_error_stops_before_claude(self) -> None:
        run = run_example(OK_ENV, throw=True)
        self.assertNotEqual(run.code, 0)
        self.assertNotIn("Answer:", run.stdout)
        calls = [r["call"] for r in run.records]
        self.assertIn("protect", calls)
        self.assertNotIn("create", calls)


class SourceContractTest(unittest.TestCase):
    text = EXAMPLE.read_text(encoding="utf-8")

    def test_size_and_disclaimer(self) -> None:
        lines = self.text.splitlines()
        self.assertLess(len(lines), 60)
        self.assertIn("pseudonymisation", "\n".join(lines[:5]))

    def test_ticket_matches_shared_sample(self) -> None:
        match = re.search(r"const ticket =\n((?:  \".*\"(?: \+|;)\n?){3})", self.text)
        self.assertIsNotNone(match)
        assert match is not None
        parts = re.findall(r'^  "(.*)"(?: \+|;)$', match.group(1), re.M)
        self.assertEqual("".join(parts), fk.TICKET)

    def test_imports_and_guards(self) -> None:
        import_lines = [x for x in self.text.splitlines() if x.startswith("import ")]
        self.assertEqual(import_lines, IMPORTS.splitlines())
        self.assertEqual(self.text.count(OPAMI_GUARD), 1)
        self.assertEqual(self.text.count(ANTHROPIC_GUARD), 1)
        self.assertIn(IMPORTS + "\n" + OPAMI_GUARD + ANTHROPIC_GUARD, self.text)

    def test_forbidden_words(self) -> None:
        words = ("apiKey", "baseURL", "ANTHROPIC_BASE_URL", "OPAMI_BASE_URL", "content[0]", "fetch(")
        for word in words:
            self.assertNotIn(word, self.text)

    def test_model_constant(self) -> None:
        line = 'const MODEL = "claude-haiku-5-5";'
        self.assertEqual(self.text.count(line), 1)
        self.assertLessEqual(self.text.splitlines().index(line) + 1, 20)
        self.assertEqual(re.findall(r'"claude-[^"]*"', self.text), ['"claude-haiku-5-5"'])
        self.assertEqual(self.text.count("model: MODEL"), 1)

    def test_clients_and_steps(self) -> None:
        markers = [
            "// 1. Send text",
            "// 2. Get badges back",
            "// 3. Call your model",
            "// 4. Put real details back",
        ]
        positions = [self.text.index(m) for m in markers]
        for m in markers:
            self.assertEqual(self.text.count(m), 1)
        self.assertEqual(positions, sorted(positions))
        self.assertLess(self.text.index("new OpamiProtect()"), positions[0])
        self.assertLess(self.text.index("new Anthropic()"), positions[0])
        self.assertEqual(self.text.count("await client.protect(ticket)"), 1)
        self.assertEqual(self.text.count("messages.create("), 1)
        self.assertIn('console.log("Answer:", result.restore(answer));', self.text)


if __name__ == "__main__":
    unittest.main()
