"""Contract test for js/langchain-roundtrip.mjs (R-19, TS-19 Testing point 3)."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import openai_fakes as fk  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "js" / "langchain-roundtrip.mjs"
PY_EXAMPLE = ROOT / "python" / "openai_roundtrip.py"
REGISTER = Path(__file__).resolve().parent / "fixtures" / "langchain_roundtrip_js" / "register.mjs"
OPAMI_GUARD = (
    'if (!process.env.OPAMI_API_KEY) {\n'
    '  console.error("Set OPAMI_API_KEY first");\n'
    "  process.exit(1);\n"
    "}\n"
)
OPENAI_GUARD = (
    'if (!process.env.OPENAI_API_KEY) {\n'
    '  console.error("Set OPENAI_API_KEY first");\n'
    "  process.exit(1);\n"
    "}\n"
)
IMPORTS = 'import { ChatOpenAI } from "@langchain/openai";\nimport { OpamiProtect } from "opami-protect";\n'
DOCS_URL = "platform.openai.com/docs/models"
DENY = re.compile(
    r"callback|runnable|withConfig|\.bind\(|\.pipe\(|withListeners|middleware|wrapper|decorator",
    re.IGNORECASE,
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


OK_ENV: dict[str, str | None] = {"OPAMI_API_KEY": "dummy", "OPENAI_API_KEY": "dummy"}


class Run:
    def __init__(self, code: int, stdout: str, stderr: str, records: list[dict[str, Any]]):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.records = records


def run_example(env: dict[str, str | None], throw: bool = False) -> Run:
    full = {k: v for k, v in os.environ.items() if k not in ("NODE_OPTIONS", "OPAMI_CI_RECORD_DIR")}
    for key in ("OPAMI_API_KEY", "OPENAI_API_KEY"):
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
            [r["call"] for r in run.records], ["OpamiProtect", "ChatOpenAI", "protect", "invoke", "restore"]
        )
        model = model_of(EXAMPLE.read_text(encoding="utf-8"))[0]
        self.assertEqual(run.records[0]["args"], [])
        self.assertEqual(run.records[1]["args"], [{"model": model}])
        self.assertEqual(run.records[2]["args"], [fk.TICKET])
        self.assertEqual(run.records[3]["args"], [fk.INSTRUCTION + fk.PLACEHOLDER_TEXT])
        self.assertEqual(
            run.records[4]["args"],
            [fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT)],
        )

    def test_invoke_has_only_badged_text(self) -> None:
        run = run_example(OK_ENV)
        invoke = [r for r in run.records if r["call"] == "invoke"]
        self.assertEqual(len(invoke), 1)
        dumped = json.dumps(invoke[0]["args"], ensure_ascii=False)
        self.assertIn(fk.PLACEHOLDER_TEXT, dumped)
        for original in fk.ORIGINALS:
            self.assertNotIn(original, dumped, f"original sent to LangChain: {original!r}")

    def test_printed_answer_is_restored(self) -> None:
        run = run_example(OK_ENV)
        lines = run.stdout.splitlines()
        self.assertEqual(len(lines), 2, run.stdout)
        self.assertEqual(lines[0], "Sent to LangChain: " + fk.PLACEHOLDER_TEXT)
        expected = fk.restore(fk.fake_answer(fk.INSTRUCTION + fk.PLACEHOLDER_TEXT))
        self.assertEqual(lines[1], "Answer: " + expected)
        self.assertIsNone(re.search(r"\[[^\W\d]+_[1-9]\d*\]", lines[1]))
        for p in fk.PLACEHOLDERS:
            self.assertIn(p["text"], lines[1])

    def test_missing_keys(self) -> None:
        cases = [
            ("OPAMI_API_KEY", None),
            ("OPAMI_API_KEY", ""),
            ("OPENAI_API_KEY", None),
            ("OPENAI_API_KEY", ""),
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
                self.assertEqual(run.stdout, "")
                self.assertEqual(run.records, [])

    def test_opami_error_stops_before_invoke(self) -> None:
        run = run_example(OK_ENV, throw=True)
        self.assertNotEqual(run.code, 0)
        self.assertNotIn("Answer:", run.stdout)
        calls = [r["call"] for r in run.records]
        self.assertIn("protect", calls)
        self.assertNotIn("invoke", calls)
        self.assertNotIn("restore", calls)


def model_of(text: str) -> tuple[str, str]:
    """Return (model id, date) from the MODEL line and the comment above it."""
    lines = text.splitlines()
    idx = [
        i
        for i, line in enumerate(lines)
        if re.match(r'^(const )?MODEL = "[^"]*";?$', line)
    ]
    assert len(idx) == 1, "expected exactly one MODEL assignment"
    i = idx[0]
    match = re.search(r'"([^"]*)"', lines[i])
    assert match is not None
    above = "\n".join(lines[max(0, i - 3) : i])
    found = re.search(r"\b20\d\d-\d\d-\d\d\b", above)
    assert found is not None and DOCS_URL in above, "MODEL needs a docs-page and date comment"
    return match.group(1), found.group(0)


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
        self.assertEqual(self.text.count(OPENAI_GUARD), 1)
        self.assertIn(IMPORTS + "\n" + OPAMI_GUARD + OPENAI_GUARD, self.text)

    def test_no_keys_or_base_urls(self) -> None:
        for word in (
            "apiKey",
            "baseURL",
            "configuration",
            "OPENAI_BASE_URL",
            "OPENAI_API_BASE",
            "OPAMI_BASE_URL",
        ):
            self.assertNotIn(word, self.text)

    def test_no_wrapper_and_deny_list(self) -> None:
        for word in ("function", "=>", "class ", "new Proxy"):
            self.assertNotIn(word, self.text)
        for n, line in enumerate(self.text.splitlines(), 1):
            for m in DENY.finditer(line):
                if n <= 2 and m.group(0).lower() in ("callback", "runnable"):
                    continue
                if n <= 4 and m.group(0).lower() == "middleware":
                    continue  # header comment points to langchain-opami
                self.fail(f"line {n}: denied word {m.group(0)!r}")

    def test_steps_and_calls(self) -> None:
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
        self.assertIn("new ChatOpenAI({ model: MODEL })", self.text)
        self.assertEqual(self.text.count("new ChatOpenAI("), 1)
        self.assertEqual(self.text.count("new OpamiProtect()"), 1)
        calls = [
            "await client.protect(ticket)",
            'await chat.invoke("Draft a short reply to this ticket:\\n" + result.text)',
            'console.log("Answer:", result.restore(answer));',
        ]
        lines = self.text.splitlines()
        at = []
        for call in calls:
            hits = [i for i, line in enumerate(lines) if call in line]
            self.assertEqual(len(hits), 1, call)
            self.assertFalse(lines[hits[0]].startswith((" ", "\t")), call)
            at.append(hits[0])
        self.assertEqual(self.text.count("chat.invoke("), 1)
        self.assertEqual(self.text.count("client.protect("), 1)
        self.assertEqual(self.text.count("result.restore("), 1)
        self.assertEqual(at, sorted(at))
        self.assertIn("const answer = reply.content;", self.text)
        self.assertLess(at[0], at[1])
        step3 = next(i for i, line in enumerate(lines) if line.startswith(markers[2]))
        self.assertLess(step3, at[1])


    def test_model_constant_and_comment(self) -> None:
        model, checked = model_of(self.text)
        self.assertRegex(model, r"^[a-z0-9][a-z0-9.:-]*$")
        self.assertLessEqual(
            date.fromisoformat(checked), datetime.now(timezone.utc).date() + timedelta(days=1)
        )

    def test_model_matches_python_example(self) -> None:
        py_text = PY_EXAMPLE.read_text(encoding="utf-8")
        py = re.search(r'^MODEL = "([^"]*)"$', py_text, re.M)
        self.assertIsNotNone(py)
        assert py is not None
        py_lines = py_text.splitlines()
        i = py_lines.index(py.group(0))
        py_date = re.search(r"\b20\d\d-\d\d-\d\d\b", "\n".join(py_lines[i - 3 : i]))
        self.assertIsNotNone(py_date)
        assert py_date is not None
        self.assertEqual(model_of(self.text), (py.group(1), py_date.group(0)))


if __name__ == "__main__":
    unittest.main()
